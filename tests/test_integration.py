"""Home Assistant integration tests for Watts On."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

const = importlib.import_module("custom_components.watts-on.const")
coordinator_module = importlib.import_module("custom_components.watts-on.coordinator")
diagnostics_module = importlib.import_module("custom_components.watts-on.diagnostics")
init_module = importlib.import_module("custom_components.watts-on")
pywatts = importlib.import_module("custom_components.watts-on.pywatts_on")
exceptions = importlib.import_module("custom_components.watts-on.pywatts_on.exceptions")

DOMAIN = const.DOMAIN
TOKENS = {
    "access_token": "access-token-value",
    "refresh_token": "refresh-token-value",
    "expires_on": "9999999999",
}


def _series(prefix: str) -> dict[str, Any]:
    return {
        "total": 12.345 if prefix == "water" else 4.567,
        "last_reading": "2024-01-02T13:00:00+01:00",
        "statistics_hourly": [
            {"hour": "2024-01-02T12:00:00+01:00", "value": 0.1},
            {"hour": "2024-01-02T13:00:00+01:00", "value": 0.2},
        ],
        "statistics_day": [
            {"date": "2024-01-01", "value": 0.2},
            {"date": "2024-01-02", "value": 0.3},
        ],
        "statistics_week": [{"date": "2024-01-01", "value": 0.5}],
        "statistics_month": [{"date": "2024-01-01", "value": 0.5, "month": "January"}],
        "statistics_year": [{"date": "2024-01-01", "value": 0.5, "year": "2024"}],
        "device_available": True,
    }


SAMPLE_DATA = {
    "water": _series("water"),
    "heating": _series("heating"),
}


def _make_entry(**kwargs: Any) -> MockConfigEntry:
    data = {
        CONF_USERNAME: "user@example.test",
        CONF_PASSWORD: "password-value",
        "tokens": dict(TOKENS),
    }
    data.update(kwargs.pop("data", {}))
    return MockConfigEntry(
        domain=DOMAIN,
        title="Watts On",
        version=kwargs.pop("version", 2),
        unique_id=kwargs.pop("unique_id", const.account_unique_id("user@example.test")),
        data=data,
        **kwargs,
    )


async def _setup_entry(hass: Any, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    with patch.object(pywatts.WattsOnApi, "fetch_data", return_value=SAMPLE_DATA):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


@pytest.mark.asyncio
async def test_config_flow_creates_entry(hass: Any) -> None:
    with patch.object(pywatts.WattsOnApi, "validate_credentials", return_value=dict(TOKENS)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "User@Example.test ", CONF_PASSWORD: "secret"},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Watts On"
    assert result["data"][CONF_USERNAME] == "User@Example.test"
    assert result["data"][CONF_PASSWORD] == "secret"
    assert result["data"]["tokens"]["access_token"] == "access-token-value"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (exceptions.WattsOnAuthError, "invalid_auth"),
        (exceptions.WattsOnConnectionError, "cannot_connect"),
        (exceptions.WattsOnNoDevicesError, "no_devices"),
        (exceptions.WattsOnLoginFlowError, "login_flow_changed"),
        (exceptions.WattsOnDataError, "unknown"),
    ],
)
async def test_config_flow_errors(hass: Any, error: type[Exception], expected: str) -> None:
    with patch.object(pywatts.WattsOnApi, "validate_credentials", side_effect=error("nope")):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "user@example.test", CONF_PASSWORD: "secret"},
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}


@pytest.mark.asyncio
async def test_config_flow_duplicate_account(hass: Any) -> None:
    entry = _make_entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_USERNAME: "USER@example.test", CONF_PASSWORD: "secret"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.asyncio
async def test_reauth_updates_entry(hass: Any) -> None:
    entry = _make_entry()
    entry.add_to_hass(hass)
    with (
        patch.object(
            pywatts.WattsOnApi,
            "validate_credentials",
            return_value={"access_token": "new-token"},
        ),
        patch.object(pywatts.WattsOnApi, "fetch_data", return_value=SAMPLE_DATA),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": "reauth", "entry_id": entry.entry_id},
            data=entry.data,
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "user@example.test", CONF_PASSWORD: "new-password"},
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new-password"
    assert entry.data["tokens"]["access_token"] == "new-token"


@pytest.mark.asyncio
async def test_reconfigure_updates_entry(hass: Any) -> None:
    entry = _make_entry()
    entry.add_to_hass(hass)
    with (
        patch.object(
            pywatts.WattsOnApi,
            "validate_credentials",
            return_value={"access_token": "reconfigured-token"},
        ),
        patch.object(pywatts.WattsOnApi, "fetch_data", return_value=SAMPLE_DATA),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": "reconfigure", "entry_id": entry.entry_id},
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_USERNAME: "user@example.test",
                CONF_PASSWORD: "reconfigured-password",
            },
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_PASSWORD] == "reconfigured-password"


@pytest.mark.asyncio
async def test_migration_sets_unique_id(hass: Any) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Watts On",
        version=1,
        data={
            CONF_USERNAME: "User@Example.test",
            CONF_PASSWORD: "secret",
        },
    )
    entry.add_to_hass(hass)
    assert await init_module.async_migrate_entry(hass, entry)
    assert entry.version == 2
    assert entry.unique_id == const.account_unique_id("user@example.test")


@pytest.mark.asyncio
async def test_setup_sensors_attributes_and_device(hass: Any) -> None:
    entry = _make_entry()
    await _setup_entry(hass, entry)

    registry = er.async_get(hass)
    entity_ids = {
        entity.unique_id: entity.entity_id
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert "watts on-water-statistics" in entity_ids
    assert "watts on-water-statistics_hourly" in entity_ids
    assert "watts on-water-statistics_day" in entity_ids
    assert "watts on-heating-statistics" in entity_ids
    assert "watts on-heating-statistics_month" in entity_ids
    assert entity_ids["watts on-water-statistics"] == "sensor.watts_on_water_total"

    water_total = hass.states.get(entity_ids["watts on-water-statistics"])
    assert water_total is not None
    assert float(water_total.state) == 12.345
    assert water_total.attributes["state_class"] == "total_increasing"
    assert water_total.attributes["last_reading"] == "2024-01-02T13:00:00+01:00"

    water_day = hass.states.get(entity_ids["watts on-water-statistics_day"])
    assert water_day is not None
    assert float(water_day.state) == 0.3
    assert "state_class" not in water_day.attributes
    assert water_day.attributes["data"] == [
        {"date": "2024-01-01", "value": 0.2},
        {"date": "2024-01-02", "value": 0.3},
    ]

    water_hourly = hass.states.get(entity_ids["watts on-water-statistics_hourly"])
    assert water_hourly is not None
    assert float(water_hourly.state) == 0.2
    assert water_hourly.attributes["data"][-1]["hour"].endswith("+01:00")

    heating_total = hass.states.get(entity_ids["watts on-heating-statistics"])
    assert heating_total is not None
    assert float(heating_total.state) == 4.567
    assert heating_total.attributes["state_class"] == "total_increasing"

    device_registry = dr.async_get(hass)
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    assert device is not None
    assert device.name == "Watts On"


@pytest.mark.asyncio
async def test_diagnostics_redacts_secrets(hass: Any) -> None:
    entry = _make_entry()
    await _setup_entry(hass, entry)
    entry.runtime_data.api.water_device_id = "device-secret"

    result = await diagnostics_module.async_get_config_entry_diagnostics(hass, entry)
    serialized = json.dumps(result)
    assert "user@example.test" not in serialized
    assert "password-value" not in serialized
    assert "access-token-value" not in serialized
    assert "refresh-token-value" not in serialized
    assert "device-secret" not in serialized
    assert result["entry"]["data"]["password"] == "**REDACTED**"
    assert result["coordinator"]["data"]["water"]["total"] == 12.345


@pytest.mark.asyncio
async def test_coordinator_maps_errors_and_persists_tokens(hass: Any) -> None:
    entry = _make_entry()
    entry.add_to_hass(hass)
    api = pywatts.WattsOnApi("user", "password", tokens=dict(TOKENS))
    coordinator = coordinator_module.WattsOnUpdateCoordinator(hass, entry, api)

    with (
        pytest.raises(ConfigEntryAuthFailed),
        patch.object(api, "fetch_data", side_effect=exceptions.WattsOnAuthError("no")),
    ):
        await coordinator._async_update_data()

    with (
        pytest.raises(UpdateFailed),
        patch.object(api, "fetch_data", side_effect=exceptions.WattsOnConnectionError("no")),
    ):
        await coordinator._async_update_data()

    with (
        pytest.raises(UpdateFailed),
        patch.object(api, "fetch_data", side_effect=exceptions.WattsOnLoginFlowError("no")),
    ):
        await coordinator._async_update_data()
    issue_registry = ir.async_get(hass)
    issue = issue_registry.async_get_issue(DOMAIN, f"login_flow_{entry.entry_id}")
    assert issue is not None

    api.tokens = {"access_token": "persisted", "expires_on": "9999999999"}
    with patch.object(api, "fetch_data", return_value=SAMPLE_DATA):
        data = await coordinator._async_update_data()
    assert data == SAMPLE_DATA
    assert entry.data["tokens"]["access_token"] == "persisted"
    assert issue_registry.async_get_issue(DOMAIN, f"login_flow_{entry.entry_id}") is None
