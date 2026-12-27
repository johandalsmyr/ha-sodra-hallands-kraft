"""Client for the Södra Hallands Kraft customer portal (Mina sidor)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from .const import BASE_URL, TIME_ZONE

CONSUMPTION_PAGE = "/Consumption/Consumption.aspx"
CHUNK_DAYS = 31
TIMEOUT = aiohttp.ClientTimeout(total=60)

LOGIN_WRONG_CREDENTIALS = 1
LOGIN_CAPTCHA = 2
LOGIN_TWO_FACTOR = 3
LOGIN_LOCKED = 7

STATUS_MISSING = 7

_DOTNET_DATE = re.compile(r"/Date\((-?\d+)")


class ShkError(Exception):
    """The portal could not be reached or gave an unexpected answer."""


class ShkAuthError(ShkError):
    """Wrong customer number or password."""


class ShkLoginBlockedError(ShkAuthError):
    """The portal wants something that only a person can do."""

    def __init__(self, reason: str) -> None:
        """Store why: captcha, two_factor or locked."""
        super().__init__(f"Login blocked: {reason}")
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Site:
    """The site (address) that the portal shows by default."""

    name: str
    meter_id: str
    first_day: date | None
    model: dict[str, Any]


@dataclass(frozen=True, slots=True)
class HourValue:
    """Consumption for the hour that begins at start (UTC)."""

    start: datetime
    kwh: float


def _parse_date(value: Any) -> datetime | None:
    match = _DOTNET_DATE.search(value) if isinstance(value, str) else None
    if not match:
        return None
    millis = int(match.group(1))
    # Year 1 is how .NET writes "not set".
    return datetime.fromtimestamp(millis / 1000, UTC) if millis > 0 else None


def _unwrap(text: str) -> Any:
    """Decode a page method reply, which can be JSON inside JSON."""
    try:
        data = json.loads(text)
        if isinstance(data, dict) and "d" in data:
            data = data["d"]
        while isinstance(data, str):
            data = json.loads(data)
    except ValueError as err:
        raise ShkError("The portal did not answer with JSON") from err
    return data


def parse_hours(reply: dict[str, Any]) -> list[HourValue]:
    """Return the hours that have a real value.

    Hours without a reading are sent as 0 kWh. Only the separate status list
    tells them apart from hours with no consumption.
    """
    chart = reply.get("DetailedConsumptionChart") or {}
    series = next((s for s in chart.get("SeriesList") or [] if s.get("id") == "E"), None)
    if series is None:
        return []

    missing = {
        status.get("DateText")
        for status in reply.get("ConsumptionStatuses") or []
        if status.get("StatusKey") == STATUS_MISSING
    }
    zone = ZoneInfo(TIME_ZONE)
    hours: dict[datetime, HourValue] = {}
    for point in series.get("data") or []:
        start = _parse_date(point.get("date"))
        value = point.get("y")
        if start is None or value is None:
            continue
        if start.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S") in missing:
            continue
        hours[start] = HourValue(start, float(value))
    return [hours[start] for start in sorted(hours)]


class ShkClient:
    """Talks to the portal. The session must have its own cookie jar."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str,
        base_url: str = BASE_URL,
    ) -> None:
        """Set up the client."""
        self._session = session
        self._username = username
        self._password = password
        self._base = base_url

    async def _request(self, method: str, path: str, payload: Any = None) -> str:
        try:
            async with self._session.request(
                method, self._base + path, json=payload, timeout=TIMEOUT
            ) as response:
                if response.status != 200:
                    raise ShkError(f"{path} answered with HTTP {response.status}")
                return await response.text()
        except (TimeoutError, aiohttp.ClientError) as err:
            raise ShkError(f"Could not reach the portal: {type(err).__name__}") from err

    async def login(self) -> None:
        """Start a new logged-in session."""
        self._session.cookie_jar.clear()
        await self._request("GET", "/default.aspx")
        reply = _unwrap(
            await self._request(
                "POST",
                "/default.aspx/Authenticate",
                {"user": self._username, "password": self._password, "captcha": ""},
            )
        )
        if not isinstance(reply, dict):
            raise ShkError("Unexpected login answer")
        if reply.get("Result"):
            return
        status = reply.get("LoginResultStatus")
        if status == LOGIN_WRONG_CREDENTIALS:
            raise ShkAuthError("Wrong customer number or password")
        if status == LOGIN_CAPTCHA:
            raise ShkLoginBlockedError("captcha")
        if status == LOGIN_TWO_FACTOR:
            raise ShkLoginBlockedError("two_factor")
        if status == LOGIN_LOCKED:
            raise ShkLoginBlockedError("locked")
        raise ShkError(f"Login failed with status {status}")

    async def get_site(self) -> Site:
        """Return the default site. Call login first."""
        await self._request("GET", CONSUMPTION_PAGE)
        reply = _unwrap(
            await self._request("POST", f"{CONSUMPTION_PAGE}/GetConsumptionViewModelOnLoad", {})
        )
        try:
            model = reply["ConsumptionModel"]
            node = model["SelectedSiteGroupNode"]
            meter = next(m for m in node["ConsumptionResolution"] if m["UtilityId"] == "E")
            meter_id = str(meter["MeterId"]).strip()
        except (KeyError, TypeError, StopIteration) as err:
            raise ShkError("No electricity meter found on the account") from err
        first = _parse_date(model.get("ContractsStartDate")) or _parse_date(
            meter.get("MeasurandFromDate")
        )
        return Site(
            name=str(model.get("SiteName") or meter_id).strip(),
            meter_id=meter_id,
            first_day=first.astimezone(ZoneInfo(TIME_ZONE)).date() if first else None,
            model=model,
        )

    async def get_hours(self, site: Site, first: date, last: date) -> list[HourValue]:
        """Return hourly consumption for first through last, both included."""
        hours: list[HourValue] = []
        start = first
        while start <= last:
            end = min(start + timedelta(days=CHUNK_DAYS - 1), last)
            model = {
                **site.model,
                "Interval": "HOUR",
                "IntervalEnum": 4,
                "StartDate": start.isoformat(),
                "EndDate": end.isoformat(),
            }
            reply = _unwrap(
                await self._request(
                    "POST",
                    f"{CONSUMPTION_PAGE}/GetConsumption",
                    {"data": json.dumps(model), "selectedMeterServiceIds": "[]"},
                )
            )
            if not isinstance(reply, dict):
                raise ShkError("Unexpected consumption answer")
            hours.extend(parse_hours(reply))
            start = end + timedelta(days=1)
        return hours
