"""Exceptions raised by the Watts On API client."""

from __future__ import annotations


class WattsOnError(Exception):
    """Base exception for Watts On errors."""


class WattsOnAuthError(WattsOnError):
    """The Watts On account credentials or access token were rejected."""


class WattsOnConnectionError(WattsOnError):
    """Watts On could not be reached."""


class WattsOnLoginFlowError(WattsOnError):
    """The reverse-engineered Watts On login flow no longer matches."""


class WattsOnApiError(WattsOnError):
    """The Watts On API returned an unexpected error response."""


class WattsOnDataError(WattsOnError):
    """The Watts On API returned data in an unexpected format."""


class WattsOnNoDevicesError(WattsOnDataError):
    """No water or heating device was found for the Watts On account."""
