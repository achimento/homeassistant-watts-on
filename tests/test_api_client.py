"""Tests for the pure API helpers and HTTP client."""

from __future__ import annotations

import importlib
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pywatts = importlib.import_module("custom_components.watts-on.pywatts_on")
exceptions = importlib.import_module("custom_components.watts-on.pywatts_on.exceptions")


class FakeResponse:
    """Minimal requests.Response stand-in."""

    def __init__(
        self,
        status_code: int = 200,
        *,
        json_data: Any = None,
        text: str = "",
        headers: dict[str, str] | None = None,
        url: str = "https://example.test/",
    ) -> None:
        self.status_code = status_code
        self._json_data = json_data
        self.text = text
        self.headers = headers or {}
        self.url = url

    def json(self) -> Any:
        if self._json_data is None:
            raise ValueError("No JSON")
        return self._json_data


class FakeCookies:
    """Minimal cookie jar."""

    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    def get(self, key: str) -> str | None:
        return self.values.get(key)


class FakeSession:
    """Record requests and return queued responses."""

    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.cookies = FakeCookies({"x-ms-cpim-csrf": "csrf-token"})

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        if not self.responses:
            raise AssertionError(f"Unexpected request: {method} {url}")
        return self.responses.pop(0)


def make_api(
    responses: list[FakeResponse] | None = None,
    *,
    tokens: dict[str, Any] | None = None,
) -> tuple[Any, FakeSession]:
    session = FakeSession(responses or [])
    api = pywatts.WattsOnApi("user@example.test", "secret", tokens=tokens, session=session)
    return api, session


LOGIN_RESPONSES = [
    FakeResponse(200, url="https://login.test/?StateProperties=state123"),
    FakeResponse(200, text=""),
    FakeResponse(
        302,
        headers={"Location": "msauth.com.seasnve.watts://auth?code=AUTHCODE"},
    ),
    FakeResponse(
        200,
        json_data={
            "access_token": "access-1",
            "refresh_token": "refresh-1",
            "expires_in": 3600,
        },
    ),
]


def test_parse_readings_sorts_and_skips_bad_values() -> None:
    now = datetime(2024, 1, 3, tzinfo=UTC)
    data = [
        {"sd": "2024-01-02T00:00:00Z", "vol": "0.2"},
        {"sd": "2024-01-01T00:00:00Z", "vol": 0},
        {"sd": "2024-01-01T01:00:00Z", "vol": -0.1},
        {"sd": "2024-01-01T02:00:00Z", "vol": None},
        {"sd": "2024-01-01T03:00:00Z", "vol": "bad"},
        {"sd": "2024-02-01T00:00:00Z", "vol": 5},
        {"En": 1, "vol": 0.5},
        {"sd": "2024-01-01T04:00:00", "En": "0.3"},
    ]
    readings = pywatts.parse_readings(data, now=now)
    assert [(dt.isoformat(), value) for dt, value in readings] == [
        ("2024-01-01T00:00:00+00:00", 0.0),
        ("2024-01-01T04:00:00+00:00", 0.3),
        ("2024-01-02T00:00:00+00:00", 0.2),
    ]


def test_parse_readings_preserves_zero_and_numeric_timestamps() -> None:
    now = datetime(2024, 1, 3, tzinfo=UTC)
    data = [
        {"sd": 1704067200, "vol": 0},
        {"sd": "2024-01-01T01:00:00Z", "vol": 0},
    ]
    readings = pywatts.parse_readings(data, now=now)
    assert len(readings) == 2
    assert sum(value for _, value in readings) == 0


def test_build_timeseries_respects_local_timezone_and_intervals() -> None:
    tz = ZoneInfo("Europe/Copenhagen")
    now = datetime(2024, 3, 3, tzinfo=UTC)
    data = [
        {"sd": "2024-01-31T23:30:00Z", "vol": 1.0},
        {"sd": "2024-02-29T22:30:00Z", "vol": 2.0},
        {"sd": "2024-03-01T00:00:00Z", "vol": 3.0},
    ]
    # 23:30 UTC on Jan 31 is Feb 1 local (CET). 22:30 UTC Feb 29 is Feb 29
    # local, and midnight UTC March 1 is 01:00 local.
    daily = pywatts.build_timeseries(data, "daily", tz, now=now)
    assert daily == [
        {"date": "2024-02-01", "value": 1.0},
        {"date": "2024-02-29", "value": 2.0},
        {"date": "2024-03-01", "value": 3.0},
    ]
    monthly = pywatts.build_timeseries(data, "monthly", tz, now=now)
    assert monthly == [
        {"date": "2024-02-01", "value": 3.0, "month": "February"},
        {"date": "2024-03-01", "value": 3.0, "month": "March"},
    ]
    yearly = pywatts.build_timeseries(data, "yearly", tz, now=now)
    assert yearly == [{"date": "2024-01-01", "value": 6.0, "year": "2024"}]
    weekly = pywatts.build_timeseries(data, "weekly", tz, now=now)
    assert weekly[0]["date"] == "2024-01-29"
    hourly = pywatts.build_timeseries(data, "hourly", tz, now=now)
    assert hourly[0] == {"hour": "2024-02-01T00:00:00+01:00", "value": 1.0}


def test_build_summary_limits_and_totals() -> None:
    tz = ZoneInfo("Europe/Copenhagen")
    now = datetime(2024, 4, 1, tzinfo=UTC)
    data = [{"sd": f"2024-03-{day:02d}T12:00:00Z", "vol": 0.5} for day in range(1, 32)]
    data.extend(
        [
            {"sd": "2024-02-15T12:00:00Z", "vol": 1.0},
            {"sd": "2023-12-15T12:00:00Z", "vol": 2.0},
        ]
    )
    summary = pywatts.build_summary(
        data,
        tz=tz,
        now=now,
        limits={"hourly": 2, "daily": 3, "weekly": 2, "monthly": 2, "yearly": 2},
    )
    assert summary["total"] == 18.5
    assert summary["last_reading"] == "2024-03-31T14:00:00+02:00"
    assert len(summary["statistics_hourly"]) == 2
    assert len(summary["statistics_day"]) == 3
    assert len(summary["statistics_week"]) == 2
    assert len(summary["statistics_month"]) == 2
    assert len(summary["statistics_year"]) == 2
    assert summary["statistics_day"][-1] == {"date": "2024-03-31", "value": 0.5}
    assert summary["statistics_month"][0]["month"] == "February"
    assert summary["statistics_year"][0]["year"] == "2023"


def test_build_summary_empty_data() -> None:
    summary = pywatts.build_summary([], now=datetime(2024, 1, 1, tzinfo=UTC))
    assert summary["total"] is None
    assert summary["last_reading"] is None
    assert summary["statistics_day"] == []


def test_login_success_normalises_tokens() -> None:
    api, session = make_api(LOGIN_RESPONSES)
    tokens = api.login()
    assert tokens["access_token"] == "access-1"
    assert tokens["refresh_token"] == "refresh-1"
    assert int(tokens["expires_on"]) > 0
    assert [call[0] for call in session.calls] == ["GET", "POST", "GET", "POST"]


def test_login_invalid_credentials_raises_auth_error() -> None:
    api, _ = make_api(
        [
            FakeResponse(200, url="https://login.test/?StateProperties=state123"),
            FakeResponse(400, text="invalid credentials"),
        ]
    )
    with pytest.raises(exceptions.WattsOnAuthError):
        api.login()


def test_login_json_auth_error_raises_auth_error() -> None:
    api, _ = make_api(
        [
            FakeResponse(200, url="https://login.test/?StateProperties=state123"),
            FakeResponse(
                200,
                text='{"status":"400","message":"Invalid password"}',
                json_data={"status": "400", "message": "Invalid password"},
            ),
        ]
    )
    with pytest.raises(exceptions.WattsOnAuthError):
        api.login()


def test_login_missing_state_properties_raises_flow_error() -> None:
    api, _ = make_api([FakeResponse(200, url="https://login.test/")])
    with pytest.raises(exceptions.WattsOnLoginFlowError):
        api.login()


def test_ensure_token_uses_valid_cached_token() -> None:
    tokens = {
        "access_token": "cached",
        "refresh_token": "refresh",
        "expires_on": "9999999999",
    }
    api, session = make_api(tokens=tokens)
    assert api.ensure_token() == "cached"
    assert session.calls == []


def test_ensure_token_refreshes() -> None:
    tokens = {
        "access_token": "expired",
        "refresh_token": "refresh-old",
        "expires_on": "1",
    }
    api, session = make_api(
        [
            FakeResponse(
                200,
                json_data={
                    "access_token": "new",
                    "refresh_token": "refresh-new",
                    "expires_in": 3600,
                },
            )
        ],
        tokens=tokens,
    )
    assert api.ensure_token() == "new"
    assert api.tokens is not None
    assert api.tokens["refresh_token"] == "refresh-new"
    token_url = importlib.import_module("custom_components.watts-on.pywatts_on.watts_on").TOKEN_URL
    assert session.calls[0][1] == token_url


def test_ensure_token_falls_back_to_login_after_refresh_failure() -> None:
    tokens = {
        "access_token": "expired",
        "refresh_token": "refresh-old",
        "expires_on": "1",
    }
    api, session = make_api([FakeResponse(400), *LOGIN_RESPONSES], tokens=tokens)
    assert api.ensure_token() == "access-1"
    assert len(session.calls) == 5


def test_fetch_devices_and_no_devices() -> None:
    tokens = {"access_token": "tok", "expires_on": "9999999999"}
    payload = [
        {
            "devices": [
                {"deviceId": "w1", "utilityType": "Water"},
                {"deviceId": "h1", "utilityType": "Heating"},
            ]
        }
    ]
    api, _ = make_api([FakeResponse(200, json_data=payload)], tokens=tokens)
    api.fetch_devices()
    assert api.water_device_id == "w1"
    assert api.heating_device_id == "h1"

    api, _ = make_api([FakeResponse(200, json_data=[{"devices": []}])], tokens=tokens)
    with pytest.raises(exceptions.WattsOnNoDevicesError):
        api.fetch_devices()


def test_fetch_devices_http_errors() -> None:
    tokens = {"access_token": "tok", "expires_on": "9999999999"}
    api, _ = make_api([FakeResponse(401)], tokens=tokens)
    with pytest.raises(exceptions.WattsOnAuthError):
        api.fetch_devices()
    api, _ = make_api([FakeResponse(500)], tokens=tokens)
    with pytest.raises(exceptions.WattsOnApiError):
        api.fetch_devices()


def test_fetch_data_retries_after_unauthorized() -> None:
    tokens = {
        "access_token": "old",
        "refresh_token": "refresh",
        "expires_on": "9999999999",
    }
    responses = [
        FakeResponse(
            200,
            json_data=[
                {
                    "devices": [
                        {"deviceId": "w1", "utilityType": "Water"},
                        {"deviceId": "h1", "utilityType": "Heating"},
                    ]
                }
            ],
        ),
        FakeResponse(401),
        FakeResponse(
            200,
            json_data={
                "access_token": "new",
                "refresh_token": "refresh-new",
                "expires_in": 3600,
            },
        ),
        FakeResponse(200, json_data=[{"sd": "2024-01-01T00:00:00Z", "vol": 1.0}]),
        FakeResponse(200, json_data=[{"sd": "2024-01-01T00:00:00Z", "En": 2.0}]),
    ]
    api, session = make_api(responses, tokens=tokens)
    result = api.fetch_data(
        now=datetime(2024, 1, 2, tzinfo=UTC),
    )
    assert result["water"]["total"] == 1.0
    assert result["heating"]["total"] == 2.0
    assert result["water"]["device_available"] is True
    assert api.tokens is not None
    assert api.tokens["access_token"] == "new"
    assert len(session.calls) == 5


def test_extract_readings_rejects_unknown_shape() -> None:
    with pytest.raises(exceptions.WattsOnDataError):
        pywatts.WattsOnApi._extract_readings({"unexpected": []})
