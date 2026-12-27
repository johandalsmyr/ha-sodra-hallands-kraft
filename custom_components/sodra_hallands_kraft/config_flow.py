"""Config flow for Södra Hallands Kraft."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import ShkAuthError, ShkClient, ShkError, ShkLoginBlockedError, Site
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class ShkConfigFlow(ConfigFlow, domain=DOMAIN):
    """Asks for customer number and password."""

    VERSION = 1

    async def _check(self, username: str, password: str) -> tuple[Site | None, dict[str, str]]:
        client = ShkClient(async_create_clientsession(self.hass), username, password)
        try:
            await client.login()
            return await client.get_site(), {}
        except ShkLoginBlockedError as err:
            return None, {"base": err.reason}
        except ShkAuthError:
            return None, {"base": "invalid_auth"}
        except ShkError as err:
            _LOGGER.warning("Could not fetch data: %s", err)
            return None, {"base": "cannot_connect"}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the first step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(username.lower())
            self._abort_if_unique_id_configured()
            site, errors = await self._check(username, user_input[CONF_PASSWORD])
            if site:
                return self.async_create_entry(
                    title=site.name,
                    data={CONF_USERNAME: username, CONF_PASSWORD: user_input[CONF_PASSWORD]},
                )
        schema = vol.Schema(
            {vol.Required(CONF_USERNAME): str, vol.Required(CONF_PASSWORD): PASSWORD}
        )
        suggested = {CONF_USERNAME: user_input[CONF_USERNAME]} if user_input else {}
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start when the portal no longer accepts the login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the password again."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            site, errors = await self._check(entry.data[CONF_USERNAME], user_input[CONF_PASSWORD])
            if site:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD}),
            errors=errors,
        )
