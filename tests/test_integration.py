"""Runs the integration in Home Assistant against the fake portal."""

from datetime import datetime, timedelta

import pytest
from freezegun import freeze_time
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntryState
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.sodra_hallands_kraft.api import parse_hours
from custom_components.sodra_hallands_kraft.const import DOMAIN

from .conftest import ZONE, net_date

STAT = f"{DOMAIN}:energy_12345678"
LOGIN = {"username": "1000", "password": "test"}
NOW = "2026-12-27 15:00:00+00:00"


@pytest.fixture(autouse=True)
def setup_ha(recorder_mock, enable_custom_integrations):
    """The recorder must start before hass."""


async def rows(hass):
    await async_wait_recording_done(hass)
    found = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.utc_from_timestamp(0),
        None,
        {STAT},
        "hour",
        None,
        {"state", "sum"},
    )
    return found.get(STAT, [])


async def setup(hass):
    entry = MockConfigEntry(domain=DOMAIN, data=LOGIN, unique_id="1000")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def assert_sums(stored):
    total = 0
    for row in stored:
        total += row["state"]
        assert row["sum"] == pytest.approx(total)


async def test_import_and_sensors(hass, portal):
    with freeze_time(NOW):
        entry = await setup(hass)
        assert entry.state is ConfigEntryState.LOADED
        stored = await rows(hass)
    assert len(stored) == 56 * 24  # 1 Nov to 26 Dec, nothing for the missing 27th
    assert_sums(stored)
    assert portal.ranges == [("2026-11-01", "2026-12-01"), ("2026-12-02", "2026-12-27")]
    states = {s.entity_id: s for s in hass.states.async_all("sensor")}
    values = {k: v.state for k, v in states.items()}
    assert sorted(values.values()) == ["2026-12-26T23:00:00+00:00", "24.0", "624.0"], values
    assert "2026-12-26" in [s.attributes.get("date") for s in states.values()]


async def test_refetch_keeps_sum_and_takes_corrections(hass, portal):
    with freeze_time(NOW) as clock:
        entry = await setup(hass)
        await rows(hass)
        await entry.runtime_data.async_refresh()
        assert len(await rows(hass)) == 56 * 24
        assert_sums(await rows(hass))

        portal.values[datetime(2026, 12, 25, 10, tzinfo=ZONE)] = 5.0
        portal.delivered_until = datetime(2027, 1, 10, tzinfo=ZONE)
        clock.move_to("2027-01-10 15:00:00+00:00")  # 14 days offline
        await entry.runtime_data.async_refresh()
        stored = await rows(hass)
    assert len(stored) == 70 * 24
    assert_sums(stored)
    assert stored[-1]["sum"] == pytest.approx(70 * 24 + 4)


async def test_first_of_month_without_data(hass, portal):
    portal.delivered_until = datetime(2027, 1, 1, tzinfo=ZONE)
    with freeze_time("2027-01-01 08:00:00+00:00"):
        entry = await setup(hass)
        await rows(hass)
        await entry.runtime_data.async_refresh()
    assert entry.runtime_data.data.month_kwh == 0
    assert entry.runtime_data.data.latest_day_kwh == 24


async def test_wrong_password_stops_polling(hass, portal):
    portal.login_status = 1
    entry = await setup(hass)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert portal.logins == 1
    assert [f["step_id"] for f in hass.config_entries.flow.async_progress()] == ["reauth_confirm"]


async def test_reauth(hass, portal):
    entry = await setup(hass)
    flow = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"password": "new"})
    assert result["reason"] == "reauth_successful"
    assert entry.data == {"username": "1000", "password": "new"}
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("status", "error"),
    [(1, "invalid_auth"), (2, "captcha"), (3, "two_factor"), (7, "locked"), (99, "cannot_connect")],
)
async def test_config_flow(hass, portal, status, error):
    portal.login_status = status
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], LOGIN)
    assert result["errors"] == {"base": error}
    portal.login_status = 0
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], LOGIN)
    assert result["title"] == "Testgatan 1"
    await hass.async_block_till_done()


def test_real_zero_is_kept():
    start = datetime(2026, 12, 1, tzinfo=ZONE)
    reply = {
        "DetailedConsumptionChart": {
            "SeriesList": [
                {
                    "id": "E",
                    "data": [
                        {"date": net_date(start), "y": 0},
                        {"date": net_date(start + timedelta(hours=1)), "y": 0},
                    ],
                }
            ]
        },
        "ConsumptionStatuses": [
            {"DateText": "2026-12-01 00:00:00", "StatusKey": 2},
            {"DateText": "2026-12-01 01:00:00", "StatusKey": 7},
        ],
    }
    assert [h.start for h in parse_hours(reply)] == [start]
