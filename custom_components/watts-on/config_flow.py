"""Config flow for the Watts On integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers import selector

from .const import DEFAULT_NAME, DOMAIN, account_unique_id
from .pywatts_on import (
    WattsOnApi,
    WattsOnAuthError,
    WattsOnConnectionError,
    WattsOnDataError,
    WattsOnError,
    WattsOnLoginFlowError,
    WattsOnNoDevicesError,
)

CREDENTIALS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    }
)


class WattsOnConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Watts On."""

    VERSION = 2

    async def _async_validate(
        self,
        username: str,
        password: str,
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Validate credentials and device discovery."""
        api = WattsOnApi(username=username, password=password)
        try:
            tokens = await self.hass.async_add_executor_job(api.validate_credentials)
        except WattsOnAuthError:
            return None, "invalid_auth"
        except WattsOnConnectionError:
            return None, "cannot_connect"
        except WattsOnNoDevicesError:
            return None, "no_devices"
        except WattsOnLoginFlowError:
            return None, "login_flow_changed"
        except WattsOnDataError:
            return None, "unknown"
        except WattsOnError:
            return None, "unknown"
        return tokens, None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial setup step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            if not username or not user_input[CONF_PASSWORD]:
                errors["base"] = "invalid_auth"
            else:
                await self.async_set_unique_id(account_unique_id(username))
                self._abort_if_unique_id_configured()
                tokens, error = await self._async_validate(username, user_input[CONF_PASSWORD])
                if error:
                    errors["base"] = error
                elif tokens is not None:
                    return self.async_create_entry(
                        title=DEFAULT_NAME,
                        data={
                            CONF_USERNAME: username,
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                            "tokens": tokens,
                        },
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA,
                {CONF_USERNAME: user_input[CONF_USERNAME] if user_input else ""},
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start reauthentication when stored credentials stop working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for updated credentials during reauthentication."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            unique_id = account_unique_id(username)
            if entry.unique_id and entry.unique_id != unique_id:
                errors["base"] = "wrong_account"
            else:
                tokens, error = await self._async_validate(username, user_input[CONF_PASSWORD])
                if error:
                    errors["base"] = error
                elif tokens is not None:
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=unique_id,
                        data_updates={
                            CONF_USERNAME: username,
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                            "tokens": tokens,
                        },
                    )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA,
                user_input
                or {
                    CONF_USERNAME: entry.data.get(CONF_USERNAME, ""),
                },
            ),
            errors=errors,
            description_placeholders={
                "username": entry.data.get(CONF_USERNAME, ""),
            },
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow the user to update stored credentials."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            unique_id = account_unique_id(username)
            if entry.unique_id and entry.unique_id != unique_id:
                errors["base"] = "wrong_account"
            else:
                tokens, error = await self._async_validate(username, user_input[CONF_PASSWORD])
                if error:
                    errors["base"] = error
                elif tokens is not None:
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=unique_id,
                        data_updates={
                            CONF_USERNAME: username,
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                            "tokens": tokens,
                        },
                    )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA,
                user_input
                or {
                    CONF_USERNAME: entry.data.get(CONF_USERNAME, ""),
                },
            ),
            errors=errors,
        )
