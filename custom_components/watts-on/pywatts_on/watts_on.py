"""API client for the Watts On integration."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import logging
import os
import re
import time
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .exceptions import (
    WattsOnApiError,
    WattsOnAuthError,
    WattsOnConnectionError,
    WattsOnDataError,
    WattsOnLoginFlowError,
    WattsOnNoDevicesError,
)

_LOGGER = logging.getLogger(__name__)

TENANT = "wattsenergyassistant.onmicrosoft.com"
POLICY = "b2c_1a_jitmigraion_signup_signin"
CLIENT_ID = "a19dc71d-697e-451a-86c4-cc112b202c90"
REDIRECT_URI = "msauth.com.seasnve.watts://auth"
SCOPES = (
    "https://wattsenergyassistant.onmicrosoft.com/"
    "a19dc71d-697e-451a-86c4-cc112b202c90/Watts.API openid profile offline_access"
)
BASE_B2C = f"https://wattsenergyassistant.b2clogin.com/{TENANT}/{POLICY}"
TOKEN_URL = f"{BASE_B2C}/oauth2/v2.0/token"
AUTH_URL = f"{BASE_B2C}/oauth2/v2.0/authorize"
SELFASSERTED_URL = f"{BASE_B2C}/SelfAsserted"
CONFIRMED_URL = f"{BASE_B2C}/api/CombinedSigninAndSignup/confirmed"

LOCATIONS_URL = "https://p.watts-energy.dk/provisioning/api/v1/locations"
WATER_URL = "https://p.watts-energy.dk/water/api/data/{device_id}"
HEATING_URL = "https://p.watts-energy.dk/heating/api/v1/devices/{device_id}/data"

DEFAULT_TIMEOUT = 30

INTERVALS: tuple[str, ...] = ("hourly", "daily", "weekly", "monthly", "yearly")
SERIES_KEYS: dict[str, str] = {
    "hourly": "statistics_hourly",
    "daily": "statistics_day",
    "weekly": "statistics_week",
    "monthly": "statistics_month",
    "yearly": "statistics_year",
}
DEFAULT_HISTORY_LIMITS: dict[str, int] = {
    "hourly": 96,
    "daily": 35,
    "weekly": 13,
    "monthly": 24,
    "yearly": 5,
}


def _parse_timestamp(value: Any) -> datetime | None:
    """Parse an API timestamp into an aware UTC datetime."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            timestamp = float(value)
        except (TypeError, ValueError):
            return None
        # Some APIs return epoch milliseconds; normalise these defensively.
        if timestamp > 100_000_000_000:
            timestamp /= 1000
        try:
            return datetime.fromtimestamp(timestamp, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith(("Z", "z")):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    return None


def _extract_value(reading: Mapping[str, Any]) -> float | None:
    """Return the consumption value from a raw reading."""
    for key in ("vol", "En", "en", "value"):
        if key not in reading:
            continue
        raw = reading[key]
        if raw is None or raw == "":
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        return value
    return None


def parse_readings(
    data: Any,
    *,
    now: datetime | None = None,
) -> list[tuple[datetime, float]]:
    """Normalise raw API readings into sorted UTC (datetime, value) pairs."""
    if not isinstance(data, list):
        return []

    cutoff = (now or datetime.now(UTC)).astimezone(UTC) + timedelta(hours=1)
    readings: list[tuple[datetime, float]] = []
    for item in data:
        if not isinstance(item, Mapping):
            continue
        timestamp = item.get("sd") or item.get("SD")
        if timestamp is None:
            continue
        parsed_dt = _parse_timestamp(timestamp)
        value = _extract_value(item)
        if parsed_dt is None or value is None:
            continue
        # Negative values are corrupt readings; future values are API noise.
        if value < 0 or parsed_dt > cutoff:
            continue
        readings.append((parsed_dt, value))
    readings.sort(key=lambda item: item[0])
    return readings


def _bucket_key(local_dt: datetime, interval: str) -> datetime:
    """Return the bucket start for a local-aware datetime."""
    if interval == "hourly":
        return local_dt.replace(minute=0, second=0, microsecond=0)
    if interval == "daily":
        return local_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if interval == "weekly":
        start = local_dt - timedelta(days=local_dt.weekday())
        return start.replace(hour=0, minute=0, second=0, microsecond=0)
    if interval == "monthly":
        return local_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if interval == "yearly":
        return local_dt.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    raise ValueError(f"Unknown interval: {interval}")


def _format_series(
    buckets: Mapping[datetime, float],
    interval: str,
) -> list[dict[str, Any]]:
    """Format aggregated buckets for entity attributes."""
    entries: list[dict[str, Any]] = []
    for key in sorted(buckets):
        value = round(buckets[key], 3)
        if interval == "hourly":
            entries.append({"hour": key.isoformat(), "value": value})
            continue
        entry: dict[str, Any] = {
            "date": key.strftime("%Y-%m-%d"),
            "value": value,
        }
        if interval == "monthly":
            entry["month"] = key.strftime("%B")
        if interval == "yearly":
            entry["year"] = key.strftime("%Y")
        entries.append(entry)
    return entries


def build_timeseries(
    data: Any,
    interval: str = "daily",
    tz: tzinfo = UTC,
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Build one time-series aggregation from raw API readings."""
    if interval not in INTERVALS:
        raise ValueError(f"Unknown interval: {interval}")
    buckets: defaultdict[datetime, float] = defaultdict(float)
    for parsed_dt, value in parse_readings(data, now=now):
        local_dt = parsed_dt.astimezone(tz)
        buckets[_bucket_key(local_dt, interval)] += value
    return _format_series(buckets, interval)


def build_summary(
    data: Any,
    *,
    tz: tzinfo = UTC,
    now: datetime | None = None,
    limits: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Build totals and recent time-series attributes in a single pass."""
    readings = parse_readings(data, now=now)
    buckets: dict[str, defaultdict[datetime, float]] = {
        interval: defaultdict(float) for interval in INTERVALS
    }
    total = 0.0
    last_reading: datetime | None = None
    for parsed_dt, value in readings:
        local_dt = parsed_dt.astimezone(tz)
        total += value
        last_reading = local_dt
        for interval in INTERVALS:
            buckets[interval][_bucket_key(local_dt, interval)] += value

    effective_limits = limits if limits is not None else DEFAULT_HISTORY_LIMITS
    summary: dict[str, Any] = {
        "total": round(total, 3) if readings else None,
        "last_reading": last_reading.isoformat() if last_reading else None,
    }
    for interval in INTERVALS:
        entries = _format_series(buckets[interval], interval)
        limit = effective_limits.get(interval)
        if limit is not None and limit > 0:
            entries = entries[-limit:]
        summary[SERIES_KEYS[interval]] = entries
    return summary


class WattsOnApi:
    """Watts On API client with token persistence support."""

    def __init__(
        self,
        username: str,
        password: str,
        tokens: dict[str, Any] | None = None,
        *,
        session: requests.Session | None = None,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialise the client."""
        self.username = username
        self.password = password
        self.water_device_id: str | None = None
        self.heating_device_id: str | None = None
        self.tokens: dict[str, Any] | None = dict(tokens) if tokens else None
        self.session = session or self._create_session()
        self.timeout = timeout
        self._devices_loaded = False

    @staticmethod
    def _create_session() -> requests.Session:
        """Create a session with retries for idempotent GET requests."""
        session = requests.Session()
        retry = Retry(
            total=3,
            connect=3,
            read=3,
            status=3,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        session.mount("https://", adapter)
        return session

    def _send(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        """Send a request and translate transport errors."""
        kwargs.setdefault("timeout", self.timeout)
        try:
            return self.session.request(method, url, **kwargs)
        except requests.RequestException as err:
            raise WattsOnConnectionError("Unable to reach the Watts On service") from err

    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    @staticmethod
    def _normalise_tokens(payload: Any) -> dict[str, Any]:
        """Validate and normalise an OAuth token response."""
        if not isinstance(payload, Mapping) or not payload.get("access_token"):
            raise WattsOnLoginFlowError("Watts On returned an unexpected token response")
        tokens = dict(payload)
        if not tokens.get("expires_on") and tokens.get("expires_in"):
            with contextlib.suppress(TypeError, ValueError):
                tokens["expires_on"] = str(int(time.time()) + int(tokens["expires_in"]))
        return tokens

    def _is_token_valid(self) -> bool:
        """Return whether the stored access token is still usable."""
        if not self.tokens:
            return False
        if not self.tokens.get("access_token"):
            return False
        try:
            expires_on = float(self.tokens.get("expires_on") or 0)
        except (TypeError, ValueError):
            return False
        return time.time() < expires_on - 60

    def ensure_token(self, *, force_refresh: bool = False) -> str:
        """Return a valid access token, refreshing or logging in if needed."""
        if not force_refresh and self._is_token_valid():
            assert self.tokens is not None
            return self.tokens["access_token"]

        if self.tokens and self.tokens.get("refresh_token"):
            _LOGGER.debug("Refreshing Watts On access token")
            refresh = self._send(
                "POST",
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": CLIENT_ID,
                    "scope": SCOPES,
                    "refresh_token": self.tokens["refresh_token"],
                    "redirect_uri": REDIRECT_URI,
                },
            )
            if refresh.status_code == 200:
                try:
                    payload = refresh.json()
                except ValueError as err:
                    raise WattsOnLoginFlowError(
                        "Watts On token refresh returned invalid JSON"
                    ) from err
                self.tokens = self._normalise_tokens(payload)
                _LOGGER.info("Watts On access token refreshed")
                return self.tokens["access_token"]
            _LOGGER.warning(
                "Watts On token refresh failed with HTTP %s; logging in again",
                refresh.status_code,
            )

        return self.login()["access_token"]

    def _pkce_pair(self) -> tuple[str, str]:
        verifier = base64.urlsafe_b64encode(os.urandom(64)).decode().rstrip("=")
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        return verifier, challenge

    @staticmethod
    def _first_match(pattern: str, text: str, group: int = 1) -> str | None:
        match = re.search(pattern, text)
        return match.group(group) if match else None

    @staticmethod
    def _require(value: Any, what: str) -> None:
        if not value:
            raise WattsOnLoginFlowError(
                f"Could not find {what}; the Watts On login flow may have changed"
            )

    def _login_response(self, response: Any) -> None:
        """Detect login rejection in Azure AD B2C's SelfAsserted response."""
        body_text = (getattr(response, "text", "") or "").strip()
        if response.status_code in (400, 401, 403):
            raise WattsOnAuthError("Watts On rejected the username or password")
        if response.status_code not in (200, 204):
            raise WattsOnLoginFlowError(
                f"Watts On login step failed with HTTP {response.status_code}"
            )
        if not body_text.startswith("{"):
            return
        try:
            payload = response.json()
        except ValueError:
            return
        if not isinstance(payload, Mapping):
            return
        status = str(payload.get("status", "")).strip()
        if not status or status in ("200", "204"):
            return
        message = str(payload.get("message", "")).lower()
        if any(
            term in message for term in ("password", "account", "credential", "invalid", "sign in")
        ):
            raise WattsOnAuthError("Watts On rejected the username or password")
        raise WattsOnLoginFlowError(
            "Watts On login returned an error; the login flow may have changed"
        )

    def login(self) -> dict[str, Any]:
        """Perform the full PKCE login flow and return fresh tokens."""
        code_verifier, code_challenge = self._pkce_pair()

        auth_params = {
            "client_id": CLIENT_ID,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "response_mode": "query",
            "scope": SCOPES,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
            "client_info": "1",
        }
        response = self._send("GET", AUTH_URL, params=auth_params, allow_redirects=True)
        if response.status_code >= 400:
            raise WattsOnApiError(
                f"Watts On authentication start failed with HTTP {response.status_code}"
            )

        tx_val = self._first_match(
            r"StateProperties=([^&\"'<> ]+)", response.url
        ) or self._first_match(r"StateProperties=([^&\"'<> ]+)", response.text)
        self._require(tx_val, "StateProperties")

        csrf_cookie = self.session.cookies.get("x-ms-cpim-csrf")
        self._require(csrf_cookie, "x-ms-cpim-csrf cookie")

        sa_params = {"tx": f"StateProperties={tx_val}", "p": POLICY}
        sa_headers = {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
            "X-CSRF-TOKEN": csrf_cookie,
            "Origin": "https://wattsenergyassistant.b2clogin.com",
            "Referer": response.url.split("#")[0],
        }
        sa_payload = {
            "request_type": "RESPONSE",
            "signInName": self.username,
            "password": self.password,
        }
        self_asserted = self._send(
            "POST",
            SELFASSERTED_URL,
            params=sa_params,
            data=sa_payload,
            headers=sa_headers,
        )
        self._login_response(self_asserted)

        conf_params = {
            "rememberMe": "false",
            "csrf_token": csrf_cookie,
            "tx": f"StateProperties={tx_val}",
            "p": POLICY,
        }
        confirmed = self._send(
            "GET",
            CONFIRMED_URL,
            params=conf_params,
            allow_redirects=False,
        )
        if confirmed.status_code not in (302, 303):
            raise WattsOnLoginFlowError(
                f"Watts On login expected a redirect, got HTTP {confirmed.status_code}"
            )

        redirect_url = confirmed.headers.get("Location", "")
        self._require(redirect_url, "redirect URL with authorization code")
        auth_code = self._first_match(r"[?&]code=([^&\s\"'>]+)", redirect_url)
        self._require(auth_code, "authorization code")

        token_response = self._send(
            "POST",
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "client_id": CLIENT_ID,
                "scope": SCOPES,
                "code": auth_code,
                "redirect_uri": REDIRECT_URI,
                "code_verifier": code_verifier,
            },
        )
        if token_response.status_code in (400, 401, 403):
            raise WattsOnLoginFlowError(
                f"Watts On token exchange failed with HTTP {token_response.status_code}"
            )
        if token_response.status_code >= 400:
            raise WattsOnApiError(
                f"Watts On token exchange failed with HTTP {token_response.status_code}"
            )
        try:
            payload = token_response.json()
        except ValueError as err:
            raise WattsOnLoginFlowError("Watts On token exchange returned invalid JSON") from err
        self.tokens = self._normalise_tokens(payload)
        return self.tokens

    def validate_credentials(self) -> dict[str, Any]:
        """Validate credentials and device discovery for a config flow."""
        tokens = self.login()
        self.fetch_devices(tokens["access_token"])
        return tokens

    def fetch_devices(self, token: str | None = None) -> None:
        """Discover the water and heating device IDs for this account."""
        token = token or self.ensure_token()
        response = self._send("GET", LOCATIONS_URL, headers=self._headers(token))
        if response.status_code in (401, 403):
            raise WattsOnAuthError("Watts On rejected the access token")
        if response.status_code >= 400:
            raise WattsOnApiError(
                f"Watts On locations request failed with HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except ValueError as err:
            raise WattsOnDataError("Watts On locations request returned invalid JSON") from err
        if not isinstance(payload, list):
            raise WattsOnDataError("Watts On locations response was not a list")

        devices: list[Mapping[str, Any]] = []
        for location in payload:
            if not isinstance(location, Mapping):
                continue
            location_devices = location.get("devices")
            if isinstance(location_devices, list):
                devices.extend(device for device in location_devices if isinstance(device, Mapping))

        water_device = next(
            (device for device in devices if "water" in str(device.get("utilityType", "")).lower()),
            None,
        )
        heating_device = next(
            (
                device
                for device in devices
                if "heating" in str(device.get("utilityType", "")).lower()
            ),
            None,
        )
        self.water_device_id = (
            str(water_device["deviceId"]) if water_device and water_device.get("deviceId") else None
        )
        self.heating_device_id = (
            str(heating_device["deviceId"])
            if heating_device and heating_device.get("deviceId")
            else None
        )
        if not self.water_device_id and not self.heating_device_id:
            raise WattsOnNoDevicesError(
                "No water or heating device found for this Watts On account"
            )
        self._devices_loaded = True

    @staticmethod
    def _extract_readings(payload: Any) -> list[Mapping[str, Any]]:
        """Normalise the two API payload shapes into a list of readings."""
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, Mapping)]
        if isinstance(payload, Mapping):
            for key in ("data", "values", "readings"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, Mapping)]
            if not payload:
                return []
        raise WattsOnDataError("Watts On API returned an unexpected data payload")

    def _fetch_readings(
        self,
        url: str,
        params: Mapping[str, str],
        token: str,
    ) -> list[Mapping[str, Any]]:
        response = self._send("GET", url, headers=self._headers(token), params=dict(params))
        if response.status_code in (401, 403):
            raise WattsOnAuthError("Watts On rejected the access token")
        if response.status_code >= 400:
            raise WattsOnApiError(f"Watts On data request failed with HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as err:
            raise WattsOnDataError("Watts On data request returned invalid JSON") from err
        return self._extract_readings(payload)

    def fetch_water(self, token: str | None = None) -> list[Mapping[str, Any]]:
        """Fetch raw water readings from the API."""
        token = token or self.ensure_token()
        if not self._devices_loaded:
            self.fetch_devices(token)
        if not self.water_device_id:
            return []
        return self._fetch_readings(
            WATER_URL.format(device_id=self.water_device_id),
            {
                "startDate": "1900-01-01 00:00:00 +0000",
                "endDate": "2100-01-01 00:00:00 +0000",
            },
            token,
        )

    def fetch_heating(self, token: str | None = None) -> list[Mapping[str, Any]]:
        """Fetch raw heating readings from the API."""
        token = token or self.ensure_token()
        if not self._devices_loaded:
            self.fetch_devices(token)
        if not self.heating_device_id:
            return []
        return self._fetch_readings(
            HEATING_URL.format(device_id=self.heating_device_id),
            {
                "fromDate": "1900-01-01 00:00:00 +0000",
                "toDate": "2100-01-01 00:00:00 +0000",
            },
            token,
        )

    def _fetch_both(self, token: str) -> tuple[list[Any], list[Any]]:
        if not self._devices_loaded:
            self.fetch_devices(token)
        water_data = self.fetch_water(token) if self.water_device_id else []
        heating_data = self.fetch_heating(token) if self.heating_device_id else []
        return water_data, heating_data

    def fetch_data(
        self,
        tz: tzinfo = UTC,
        *,
        limits: Mapping[str, int] | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Fetch and summarise water and heating consumption."""
        token = self.ensure_token()
        try:
            water_data, heating_data = self._fetch_both(token)
        except WattsOnAuthError:
            _LOGGER.warning("Watts On API rejected the access token; refreshing and retrying once")
            token = self.ensure_token(force_refresh=True)
            water_data, heating_data = self._fetch_both(token)

        return {
            "water": {
                **build_summary(water_data, tz=tz, now=now, limits=limits),
                "device_available": bool(self.water_device_id),
            },
            "heating": {
                **build_summary(heating_data, tz=tz, now=now, limits=limits),
                "device_available": bool(self.heating_device_id),
            },
        }
