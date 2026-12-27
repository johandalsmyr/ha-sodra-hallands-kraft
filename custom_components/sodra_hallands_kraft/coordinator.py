"""Fetches consumption and stores it as long-term statistics."""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import HourValue, ShkAuthError, ShkClient, ShkError, Site
from .const import DOMAIN, MAX_HISTORY_DAYS, REFETCH_DAYS, TIME_ZONE, UPDATE_INTERVAL

_LOGGER = logging.getLogger(__name__)

type ShkConfigEntry = ConfigEntry[ShkCoordinator]


@dataclass(frozen=True, slots=True)
class ShkData:
    """What the sensors show."""

    site: Site
    latest_day: date | None
    latest_day_kwh: float | None
    month_kwh: float | None
    data_until: datetime | None


def statistic_id(meter_id: str) -> str:
    """Return the id of the statistic for a meter."""
    slug = re.sub(r"[^a-z0-9]+", "_", meter_id.lower()).strip("_")
    return f"{DOMAIN}:energy_{slug}"


class ShkCoordinator(DataUpdateCoordinator[ShkData]):
    """Updates one account."""

    config_entry: ShkConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ShkConfigEntry, client: ShkClient) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=UPDATE_INTERVAL
        )
        self._client = client
        self._zone = ZoneInfo(TIME_ZONE)

    async def _async_update_data(self) -> ShkData:
        today = dt_util.utcnow().astimezone(self._zone).date()
        try:
            await self._client.login()
            site = await self._client.get_site()
            first = await self._first_day(site, today)
            hours = await self._client.get_hours(site, first, today)
        except ShkAuthError as err:
            # Stops polling until the user acts, so the account is not locked.
            raise ConfigEntryAuthFailed(str(err)) from err
        except ShkError as err:
            raise UpdateFailed(str(err)) from err

        await self._store(site, hours)
        return self._summarize(site, hours, today)

    async def _first_day(self, site: Site, today: date) -> date:
        last = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics, self.hass, 1, statistic_id(site.meter_id), True, {"sum"}
        )
        if not last:
            oldest = today - timedelta(days=MAX_HISTORY_DAYS)
            return max(site.first_day or oldest, oldest)
        stored = dt_util.utc_from_timestamp(last[statistic_id(site.meter_id)][0]["start"])
        refetch = stored.astimezone(self._zone).date() - timedelta(days=REFETCH_DAYS)
        # The month sensor needs the whole month.
        return min(refetch, today.replace(day=1))

    async def _store(self, site: Site, hours: list[HourValue]) -> None:
        if not hours:
            return
        stat_id = statistic_id(site.meter_id)
        rows = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            hours[0].start,
            None,
            {stat_id},
            "hour",
            None,
            {"state", "sum"},
        )
        # The total before the first fetched hour, so the sum carries on from there.
        total = 0.0
        if stored := rows.get(stat_id):
            total = (stored[0]["sum"] or 0.0) - (stored[0]["state"] or 0.0)

        statistics = []
        for hour in hours:
            total += hour.kwh
            statistics.append(StatisticData(start=hour.start, state=hour.kwh, sum=total))
        async_add_external_statistics(
            self.hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"Elförbrukning {site.name}",
                source=DOMAIN,
                statistic_id=stat_id,
                unit_class="energy",
                unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            ),
            statistics,
        )

    def _summarize(self, site: Site, hours: list[HourValue], today: date) -> ShkData:
        if not hours:
            return ShkData(site, None, None, None, None)
        days: dict[date, float] = defaultdict(float)
        for hour in hours:
            days[hour.start.astimezone(self._zone).date()] += hour.kwh
        latest = max(days)
        until = hours[-1].start + timedelta(hours=1)
        # Skip a day that has only been partly delivered.
        midnight = datetime.combine(latest + timedelta(days=1), time(), self._zone)
        if until < midnight and (earlier := [day for day in days if day < latest]):
            latest = max(earlier)
        month = sum(
            kwh for day, kwh in days.items() if (day.year, day.month) == (today.year, today.month)
        )
        return ShkData(site, latest, round(days[latest], 3), round(month, 3), until)
