"""Diagnostics download."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_SERIAL
from .coordinator import TerneoConfigEntry

TO_REDACT = {CONF_HOST, CONF_SERIAL, "sn"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TerneoConfigEntry
) -> dict[str, Any]:
    """Raw device data, serial and host removed."""
    coordinator = entry.runtime_data
    data = asdict(coordinator.data) if coordinator.data else {}
    data["params"] = {str(k): list(v) for k, v in data.get("params", {}).items()}
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "data": async_redact_data(data, TO_REDACT),
    }
