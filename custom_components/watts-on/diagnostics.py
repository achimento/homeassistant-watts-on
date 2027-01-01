"""Diagnostics support for the Watts On integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .model import WattsOnConfigEntry

TO_REDACT = {
    CONF_USERNAME,
    CONF_PASSWORD,
    "tokens",
    "access_token",
    "refresh_token",
    "id_token",
    "water_device_id",
    "heating_device_id",
    "deviceId",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: WattsOnConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry."""
    runtime = getattr(entry, "runtime_data", None)
    coordinator = runtime.coordinator if runtime else None
    api = runtime.api if runtime else None

    data_summary: dict[str, Any] = {}
    if coordinator and isinstance(coordinator.data, dict):
        for utility in ("water", "heating"):
            section = coordinator.data.get(utility)
            if not isinstance(section, dict):
                continue
            data_summary[utility] = {
                "total": section.get("total"),
                "last_reading": section.get("last_reading"),
                "device_available": section.get("device_available"),
                "series_lengths": {
                    key: len(value) for key, value in section.items() if isinstance(value, list)
                },
            }

    tokens = api.tokens if api and api.tokens else {}
    return {
        "entry": {
            "title": entry.title,
            "version": entry.version,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "api": async_redact_data(
            {
                "water_device_id": api.water_device_id if api else None,
                "heating_device_id": api.heating_device_id if api else None,
                "tokens_present": bool(tokens),
                "token_expires_on": tokens.get("expires_on"),
            },
            TO_REDACT,
        ),
        "coordinator": {
            "last_update_success": (coordinator.last_update_success if coordinator else None),
            "last_exception": (
                type(coordinator.last_exception).__name__
                if coordinator and coordinator.last_exception
                else None
            ),
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds()
                if coordinator and coordinator.update_interval
                else None
            ),
            "data": data_summary,
        },
    }
