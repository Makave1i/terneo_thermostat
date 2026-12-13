"""Polling coordinator for one terneo device."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    BlockState,
    Params,
    Schedule,
    TerneoBlockedError,
    TerneoClient,
    TerneoError,
    celsius_to_par,
    encode_value,
    telemetry_int,
)
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN, ISSUE_LAN_BLOCK, SCHEDULE_REFRESH

_LOGGER = logging.getLogger(__name__)

type TerneoConfigEntry = ConfigEntry[TerneoCoordinator]


@dataclass
class TerneoData:
    """Everything known about the device."""

    params: Params = field(default_factory=dict)
    telemetry: dict[str, Any] = field(default_factory=dict)
    schedule: Schedule | None = None


class TerneoCoordinator(DataUpdateCoordinator[TerneoData]):
    """Fetches parameters + telemetry; applies writes."""

    config_entry: TerneoConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: TerneoConfigEntry, client: TerneoClient
    ) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {client.host}",
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.client = client
        self._schedule_fetched: datetime | None = None

    @property
    def serial(self) -> str:
        """Device serial number."""
        assert self.client.serial
        return self.client.serial

    async def _async_update_data(self) -> TerneoData:
        try:
            params = await self.client.get_params()
            telemetry = await self.client.get_telemetry()
            schedule = self.data.schedule if self.data else None
            now = dt_util.utcnow()
            if (
                self._schedule_fetched is None
                or now - self._schedule_fetched > SCHEDULE_REFRESH
            ):
                try:
                    schedule = await self.client.get_schedule()
                    self._schedule_fetched = now
                except TerneoError as err:
                    _LOGGER.debug("Schedule fetch failed: %s", err)
        except TerneoError as err:
            raise UpdateFailed(str(err)) from err

        self._update_block_issue(telemetry)
        return TerneoData(params=params, telemetry=telemetry, schedule=schedule)

    def _update_block_issue(self, telemetry: dict[str, Any]) -> None:
        issue_id = ISSUE_LAN_BLOCK.format(self.serial)
        if telemetry_int(telemetry, "m.3") in (BlockState.LAN, BlockState.BOTH):
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="lan_block",
                translation_placeholders={"name": self.config_entry.title},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    # --- helpers for entities ------------------------------------------------

    def has_param(self, num: int) -> bool:
        """Whether the device reports this parameter."""
        return self.data is not None and num in self.data.params

    def param_type(self, num: int) -> int:
        """Reported data type of a parameter."""
        return self.data.params[num][0]

    async def async_write(self, changes: list[tuple[int, Any]]) -> None:
        """Write [(par, python value)] using the device's reported types."""
        await self._async_write_raw(
            [(n, self.param_type(n), encode_value(self.param_type(n), v)) for n, v in changes]
        )

    async def async_write_celsius(
        self, num: int, celsius: float, extra: list[tuple[int, Any]] | None = None
    ) -> None:
        """Write a temperature parameter (plus optional extra values)."""
        raw = [(num, self.param_type(num), celsius_to_par(num, self.param_type(num), celsius))]
        raw += [
            (n, self.param_type(n), encode_value(self.param_type(n), v))
            for n, v in (extra or [])
        ]
        await self._async_write_raw(raw)

    async def _async_write_raw(self, changes: list[tuple[int, int, str]]) -> None:
        try:
            params = await self.client.set_params(changes)
        except TerneoBlockedError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="blocked",
                translation_placeholders={"error": str(err)},
            ) from err
        except TerneoError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        if params is not None and self.data is not None:
            self.data.params = params
            self.async_set_updated_data(self.data)
        # telemetry (relay, setpoint, mode) changes follow the parameters
        await self.async_request_refresh()

    async def async_set_schedule_day(
        self, weekday: int, periods: list[tuple[int, float]]
    ) -> None:
        """Replace one day of the schedule."""
        try:
            await self.client.set_schedule_day(weekday, periods)
            schedule = await self.client.get_schedule()
        except TerneoBlockedError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="blocked",
                translation_placeholders={"error": str(err)},
            ) from err
        except TerneoError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        expected = [(int(m), round(t, 1)) for m, t in periods]
        if [(m, round(t, 1)) for m, t in schedule.get(weekday, [])] != expected:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="blocked",
                translation_placeholders={"error": "schedule did not change"},
            )
        self._schedule_fetched = dt_util.utcnow()
        if self.data is not None:
            self.data.schedule = schedule
            self.async_set_updated_data(self.data)
