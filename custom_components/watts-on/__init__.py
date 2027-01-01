"""The Watts On integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import account_unique_id
from .coordinator import WattsOnUpdateCoordinator
from .model import WattsOnConfigEntry, WattsOnRuntimeData
from .pywatts_on import WattsOnApi

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_migrate_entry(hass: HomeAssistant, entry: WattsOnConfigEntry) -> bool:
    """Migrate a Watts On config entry."""
    if entry.version > 2:
        return False
    if entry.version == 1:
        changes: dict[str, object] = {"version": 2}
        username = entry.data.get("username")
        if entry.unique_id is None and isinstance(username, str) and username.strip():
            changes["unique_id"] = account_unique_id(username)
        hass.config_entries.async_update_entry(entry, **changes)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: WattsOnConfigEntry) -> bool:
    """Set up Watts On from a config entry."""
    api = WattsOnApi(
        username=entry.data["username"],
        password=entry.data["password"],
        tokens=entry.data.get("tokens"),
    )
    coordinator = WattsOnUpdateCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = WattsOnRuntimeData(coordinator=coordinator, api=api)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WattsOnConfigEntry) -> bool:
    """Unload a Watts On config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
