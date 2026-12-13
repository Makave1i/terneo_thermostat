"""Terneo thermostats over the local network."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import Discovered, TerneoClient, TerneoError, discover
from .const import CONF_SERIAL, DOMAIN
from .coordinator import TerneoConfigEntry, TerneoCoordinator
from .services import async_setup_services

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.DATETIME,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TIME,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_LOGGER = logging.getLogger(__name__)


async def _async_find(serial: str) -> Discovered | None:
    """Listen briefly for the device's UDP broadcast."""
    try:
        return (await discover(20)).get(serial)
    except OSError as err:
        _LOGGER.debug("Discovery unavailable: %s", err)
        return None


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register services."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TerneoConfigEntry) -> bool:
    """Set up a device."""
    client = TerneoClient(
        async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_SERIAL]
    )
    try:
        await client.get_params()
    except TerneoError as err:
        # The device may have come back from a power cut with a new DHCP address:
        # look for its broadcast and follow it. Otherwise HA retries with backoff.
        found = await _async_find(entry.data[CONF_SERIAL])
        if found is None or found.host == client.host:
            raise ConfigEntryNotReady(str(err)) from err
        _LOGGER.info("%s moved from %s to %s", entry.title, client.host, found.host)
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_HOST: found.host}
        )
        client.host = found.host
        try:
            await client.get_params()
        except TerneoError as err2:
            raise ConfigEntryNotReady(str(err2)) from err2

    coordinator = TerneoCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TerneoConfigEntry) -> bool:
    """Unload a device."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
