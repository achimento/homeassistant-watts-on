"""Type definitions for the Watts On integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.components.sensor import SensorEntityDescription
from homeassistant.config_entries import ConfigEntry

if TYPE_CHECKING:
    from .coordinator import WattsOnUpdateCoordinator
    from .pywatts_on import WattsOnApi


@dataclass
class WattsOnSensorDescription(SensorEntityDescription):
    """Class describing Watts On sensor entities."""

    sensor_type: str | None = None


@dataclass
class WattsOnRuntimeData:
    """Runtime data stored on the config entry."""

    coordinator: WattsOnUpdateCoordinator
    api: WattsOnApi


type WattsOnConfigEntry = ConfigEntry[WattsOnRuntimeData]
