"""Sensor platform for the Watts On integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_NAME, DOMAIN, SENSOR_TYPES
from .coordinator import WattsOnUpdateCoordinator
from .model import WattsOnConfigEntry, WattsOnSensorDescription


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WattsOnConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Watts On sensors based on a config entry."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        WattsOnSensor(entry, coordinator, description) for description in SENSOR_TYPES
    )


class WattsOnSensor(CoordinatorEntity[WattsOnUpdateCoordinator], SensorEntity):
    """Representation of a Watts On sensor."""

    entity_description: WattsOnSensorDescription

    def __init__(
        self,
        entry: WattsOnConfigEntry,
        coordinator: WattsOnUpdateCoordinator,
        description: WattsOnSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_has_entity_name = True
        # Preserve the existing unique IDs so entity IDs and dashboards stay stable.
        self._attr_unique_id = f"{DEFAULT_NAME.lower()}-{description.sensor_type}-{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=DEFAULT_NAME,
            manufacturer="Watts",
            model="Watts On",
            entry_type=DeviceEntryType.SERVICE,
        )

    def _utility_data(self) -> dict[str, Any] | None:
        data = self.coordinator.data
        if not data:
            return None
        section = data.get(self.entity_description.sensor_type)
        return section if isinstance(section, dict) else None

    @property
    def native_value(self) -> float | None:
        """Return the sensor value from the coordinator data."""
        section = self._utility_data()
        if section is None:
            return None
        if self.entity_description.key == "statistics":
            total = section.get("total")
            return float(total) if total is not None else None
        series = section.get(self.entity_description.key)
        if not isinstance(series, list) or not series:
            return None
        last = series[-1]
        if not isinstance(last, dict) or last.get("value") is None:
            return None
        return float(last["value"])

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return slim attributes for graphs and period labels."""
        section = self._utility_data()
        if section is None:
            return None
        if self.entity_description.key == "statistics":
            last_reading = section.get("last_reading")
            if last_reading:
                return {"last_reading": last_reading}
            return None
        series = section.get(self.entity_description.key)
        if isinstance(series, list) and series:
            return {"data": series}
        return None
