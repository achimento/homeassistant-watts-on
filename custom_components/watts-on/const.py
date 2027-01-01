"""Constants for the Watts On integration."""

from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import Final

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import UnitOfEnergy, UnitOfVolume

from .model import WattsOnSensorDescription

DOMAIN = "watts-on"
DEFAULT_NAME = "Watts On"


def account_unique_id(username: str) -> str:
    """Return a stable, non-reversible unique ID for a Watts On account."""
    return hashlib.sha256(username.strip().lower().encode()).hexdigest()


UPDATE_INTERVAL: Final = timedelta(minutes=30)

# Keep entity attribute payloads well below Home Assistant's 16 KB
# recorder limit while retaining enough history for the dashboards.
HISTORY_LIMITS: Final[dict[str, int]] = {
    "hourly": 96,
    "daily": 35,
    "weekly": 13,
    "monthly": 24,
    "yearly": 5,
}

_WATER = {
    "native_unit_of_measurement": UnitOfVolume.CUBIC_METERS,
    "suggested_display_precision": 3,
    "device_class": SensorDeviceClass.WATER,
    "icon": "mdi:water",
}
_HEATING = {
    "native_unit_of_measurement": UnitOfEnergy.MEGA_WATT_HOUR,
    "suggested_display_precision": 3,
    "device_class": SensorDeviceClass.ENERGY,
    "icon": "mdi:heat-wave",
}


def _sensor_descriptions(
    sensor_type: str,
    defaults: dict[str, object],
) -> tuple[WattsOnSensorDescription, ...]:
    """Build the common sensor set for one utility."""
    prefix = "Water" if sensor_type == "water" else "Heating"
    translation_prefix = sensor_type
    return (
        WattsOnSensorDescription(
            sensor_type=sensor_type,
            key="statistics",
            name=f"{prefix} total",
            translation_key=f"{translation_prefix}_total",
            state_class=SensorStateClass.TOTAL_INCREASING,
            entity_registry_enabled_default=True,
            **defaults,
        ),
        WattsOnSensorDescription(
            sensor_type=sensor_type,
            key="statistics_hourly",
            name=f"{prefix} hourly",
            translation_key=f"{translation_prefix}_hourly",
            state_class=None,
            entity_registry_enabled_default=True,
            **defaults,
        ),
        WattsOnSensorDescription(
            sensor_type=sensor_type,
            key="statistics_day",
            name=f"{prefix} day",
            translation_key=f"{translation_prefix}_day",
            state_class=None,
            entity_registry_enabled_default=True,
            **defaults,
        ),
        WattsOnSensorDescription(
            sensor_type=sensor_type,
            key="statistics_week",
            name=f"{prefix} week",
            translation_key=f"{translation_prefix}_week",
            state_class=None,
            entity_registry_enabled_default=True,
            **defaults,
        ),
        WattsOnSensorDescription(
            sensor_type=sensor_type,
            key="statistics_month",
            name=f"{prefix} month",
            translation_key=f"{translation_prefix}_month",
            state_class=None,
            entity_registry_enabled_default=True,
            **defaults,
        ),
        WattsOnSensorDescription(
            sensor_type=sensor_type,
            key="statistics_year",
            name=f"{prefix} year",
            translation_key=f"{translation_prefix}_year",
            state_class=None,
            entity_registry_enabled_default=True,
            **defaults,
        ),
    )


WATER_SENSOR_TYPES: Final[tuple[WattsOnSensorDescription, ...]] = _sensor_descriptions(
    "water", _WATER
)
HEATING_SENSOR_TYPES: Final[tuple[WattsOnSensorDescription, ...]] = _sensor_descriptions(
    "heating", _HEATING
)
SENSOR_TYPES: Final[tuple[WattsOnSensorDescription, ...]] = (
    WATER_SENSOR_TYPES + HEATING_SENSOR_TYPES
)
