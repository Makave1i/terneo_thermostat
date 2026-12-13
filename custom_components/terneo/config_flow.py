"""Config flow: discovery over UDP broadcast, manual host, YAML import."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    BlockState,
    Discovered,
    TerneoClient,
    TerneoError,
    discover,
    telemetry_int,
)
from .const import CONF_HARDWARE, CONF_SERIAL, DEFAULT_NAME, DOMAIN

_LOGGER = logging.getLogger(__name__)

CONF_DEVICE = "device"
MANUAL = "manual"
DISCOVERY_TIME = 6.0


class TerneoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize."""
        self._discovered: dict[str, Discovered] = {}
        self._host: str | None = None
        self._serial: str | None = None
        self._hardware: str | None = None
        self._lan_blocked = False

    async def _probe(self, host: str) -> None:
        """Read serial + block state from the device; raises TerneoError."""
        client = TerneoClient(async_get_clientsession(self.hass), host)
        await client.get_params()
        telemetry = await client.get_telemetry()
        self._host = host
        self._serial = client.serial
        self._lan_blocked = telemetry_int(telemetry, "m.3") in (
            BlockState.LAN,
            BlockState.BOTH,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Look for devices, then let the user pick one or enter a host."""
        if user_input is None:
            try:
                found = await discover(DISCOVERY_TIME)
            except OSError as err:
                _LOGGER.debug("Discovery unavailable: %s", err)
                found = {}
            configured = self._async_current_ids(include_ignore=False)
            self._discovered = {
                sn: d for sn, d in found.items() if sn not in configured
            }
            if not self._discovered:
                return await self.async_step_manual()

        errors: dict[str, str] = {}
        if user_input is not None:
            choice = user_input[CONF_DEVICE]
            if choice == MANUAL:
                return await self.async_step_manual()
            device = self._discovered[choice]
            self._hardware = device.hardware
            try:
                await self._probe(device.host)
            except TerneoError:
                errors["base"] = "cannot_connect"
            else:
                return await self._async_finish()

        options = {
            sn: f"terneo {d.hardware or ''} {d.host} ({sn[-6:]})".replace("  ", " ")
            for sn, d in self._discovered.items()
        }
        options[MANUAL] = MANUAL
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_DEVICE): vol.In(options)}),
            errors=errors,
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter the IP address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip().removeprefix("http://").strip("/")
            try:
                await self._probe(host)
            except TerneoError:
                errors["base"] = "cannot_connect"
            else:
                return await self._async_finish()
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema({vol.Required(CONF_HOST): str}),
            errors=errors,
        )

    async def _async_finish(self, title: str | None = None) -> ConfigFlowResult:
        assert self._serial and self._host
        await self.async_set_unique_id(self._serial)
        self._abort_if_unique_id_configured(updates={CONF_HOST: self._host})
        if self._lan_blocked and self.source != "import":
            return await self.async_step_blocked()
        return self.async_create_entry(
            title=title or DEFAULT_NAME,
            data={
                CONF_HOST: self._host,
                CONF_SERIAL: self._serial,
                CONF_HARDWARE: self._hardware,
            },
        )

    async def async_step_blocked(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Warn that the device ignores changes until bLc is set to oFF."""
        if user_input is not None:
            return self.async_create_entry(
                title=DEFAULT_NAME,
                data={
                    CONF_HOST: self._host,
                    CONF_SERIAL: self._serial,
                    CONF_HARDWARE: self._hardware,
                },
            )
        return self.async_show_form(step_id="blocked")

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Migrate a 1.x `climate: - platform: terneo` YAML entry."""
        host = str(import_data[CONF_HOST])
        port = import_data.get("port", 80)
        if port and int(port) != 80:
            host = f"{host}:{port}"
        try:
            await self._probe(host)
        except TerneoError:
            # serial from YAML is good enough to create the entry; setup will retry
            self._host = host
            self._serial = str(import_data[CONF_SERIAL])
        return await self._async_finish(title=import_data.get(CONF_NAME, DEFAULT_NAME))
