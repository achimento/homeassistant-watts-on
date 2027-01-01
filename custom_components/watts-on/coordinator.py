"""Coordinator for the Watts On integration."""

from __future__ import annotations

import logging
from functools import partial
from typing import Any, cast
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, HISTORY_LIMITS, UPDATE_INTERVAL
from .model import WattsOnConfigEntry
from .pywatts_on import (
    WattsOnApi,
    WattsOnApiError,
    WattsOnAuthError,
    WattsOnConnectionError,
    WattsOnDataError,
    WattsOnError,
    WattsOnLoginFlowError,
    WattsOnNoDevicesError,
)

_LOGGER = logging.getLogger(__name__)


class WattsOnUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Manage fetching data from the Watts On API."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: WattsOnConfigEntry,
        api: WattsOnApi,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Watts On Coordinator",
            update_interval=UPDATE_INTERVAL,
        )
        self.api = api
        self.entry = entry

    def _issue_id(self, kind: str) -> str:
        return f"{kind}_{self.entry.entry_id}"

    def _create_issue(self, kind: str, translation_key: str) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id(kind),
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=translation_key,
        )

    def _clear_issue(self, kind: str) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id(kind))

    def _persist_tokens(self) -> None:
        stored_tokens = self.entry.data.get("tokens")
        if self.api.tokens and self.api.tokens != stored_tokens:
            _LOGGER.debug("Persisting refreshed Watts On tokens")
            self.hass.config_entries.async_update_entry(
                self.entry,
                data={**self.entry.data, "tokens": self.api.tokens},
            )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from the API and persist refreshed tokens."""
        tz = ZoneInfo(self.hass.config.time_zone)
        try:
            data = await self.hass.async_add_executor_job(
                partial(self.api.fetch_data, tz, limits=HISTORY_LIMITS)
            )
        except WattsOnAuthError as err:
            raise ConfigEntryAuthFailed("Watts On rejected the username or password") from err
        except WattsOnNoDevicesError as err:
            self._create_issue("no_devices", "no_devices")
            raise UpdateFailed("No water or heating device found") from err
        except WattsOnLoginFlowError as err:
            self._create_issue("login_flow", "login_flow_changed")
            raise UpdateFailed(
                "The Watts On login flow changed and needs an integration update"
            ) from err
        except WattsOnDataError as err:
            self._create_issue("data_format", "data_format_changed")
            raise UpdateFailed("Watts On returned unexpected data") from err
        except WattsOnConnectionError as err:
            raise UpdateFailed("Unable to connect to Watts On") from err
        except WattsOnApiError as err:
            raise UpdateFailed(f"Watts On API error: {err}") from err
        except WattsOnError as err:
            raise UpdateFailed(str(err)) from err

        self._clear_issue("login_flow")
        self._clear_issue("data_format")
        self._clear_issue("no_devices")
        self._persist_tokens()
        return cast(dict[str, Any], data)
