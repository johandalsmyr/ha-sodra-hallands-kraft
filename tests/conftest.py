"""A small fake portal with invented data."""

import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.sodra_hallands_kraft.api import ShkClient, ShkError

ZONE = ZoneInfo("Europe/Stockholm")


def net_date(value: datetime) -> str:
    return f"/Date({int(value.timestamp() * 1000)})/"


class FakePortal:
    def __init__(self) -> None:
        self.login_status = 0
        self.first_day = date(2026, 11, 1)
        self.delivered_until = datetime(2026, 12, 27, tzinfo=ZONE)
        self.values: dict[datetime, float] = {}
        self.logged_in = False
        self.logins = 0
        self.ranges: list[tuple[str, str]] = []

    async def request(self, method, path, payload=None):
        if path == "/default.aspx/Authenticate":
            self.logins += 1
            self.logged_in = self.login_status == 0
            reply = {"Result": self.logged_in, "LoginResultStatus": self.login_status}
            return json.dumps({"d": json.dumps(reply)})
        if method == "GET":
            return "<html></html>"
        if not self.logged_in:
            raise ShkError("HTTP 401")
        if path.endswith("GetConsumptionViewModelOnLoad"):
            start = datetime.combine(self.first_day, datetime.min.time(), ZONE)
            meter = {"MeterId": "12345678", "UtilityId": "E", "MeasurandFromDate": None}
            model = {
                "SiteName": "Testgatan 1",
                "ContractsStartDate": net_date(start),
                "SelectedSiteGroupNode": {"ConsumptionResolution": [meter]},
            }
            return json.dumps({"d": {"ConsumptionModel": model}})
        model = json.loads(payload["data"])
        assert model["Interval"] == "HOUR" and payload["selectedMeterServiceIds"] == "[]"
        self.ranges.append((model["StartDate"], model["EndDate"]))
        return json.dumps({"d": self.chart(model["StartDate"], model["EndDate"])})

    def chart(self, first, last):
        points, statuses = [], [{"DateText": None, "StatusKey": -1}]
        hour = datetime.fromisoformat(first)
        end = datetime.fromisoformat(last) + timedelta(days=1)
        while hour < end:
            local = hour.replace(tzinfo=ZONE)
            ok = local < self.delivered_until
            points.append({"date": net_date(local), "y": self.values.get(local, 1.0) if ok else 0})
            statuses.append(
                {"DateText": hour.strftime("%Y-%m-%d %H:%M:%S"), "StatusKey": 2 if ok else 7}
            )
            hour += timedelta(hours=1)
        return {
            "DetailedConsumptionChart": {"SeriesList": [{"id": "E", "data": points}]},
            "ConsumptionStatuses": statuses,
        }


@pytest.fixture
def portal(monkeypatch):
    fake = FakePortal()

    async def request(self, method, path, payload=None):
        return await fake.request(method, path, payload)

    monkeypatch.setattr(ShkClient, "_request", request)
    return fake
