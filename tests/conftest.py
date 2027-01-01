"""Test configuration for Watts On."""

from __future__ import annotations

import importlib
from typing import Any

import habluetooth.util as _habluetooth_util
import pytest

# pytest-homeassistant-custom-component 0.13.375 patches this attribute, which
# moved in newer habluetooth releases. Keep the test plugin compatible.
if not hasattr(_habluetooth_util, "recover_adapter"):
    _habluetooth_util.recover_adapter = lambda *args, **kwargs: None


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: Any) -> None:
    """Enable loading custom integrations in all tests."""
    yield


def import_component(module: str) -> Any:
    """Import a module from the hyphenated custom component directory."""
    return importlib.import_module(f"custom_components.watts-on.{module}")
