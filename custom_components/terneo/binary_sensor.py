"""Binary sensors from telemetry bit flags (f.N) and read-only parameters."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Par, telemetry_flag
from .coordinator import TerneoConfigEntry, TerneoCoordinator, TerneoData
from .entity import TerneoEntity


@dataclass(frozen=True, kw_only=True)
class TerneoBinaryDescription(BinarySensorEntityDescription):
    """Binary sensor description."""

    value_fn: Callable[[TerneoData], bool | None]
    exists_fn: Callable[[TerneoData], bool]


def _flag(
    bit: int,
    key: str,
    device_class: BinarySensorDeviceClass | None = None,
    diagnostic: bool = False,
    enabled: bool = True,
) -> TerneoBinaryDescription:
    tkey = f"f.{bit}"
    return TerneoBinaryDescription(
        key=key,
        translation_key=key,
        device_class=device_class,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        entity_registry_enabled_default=enabled,
        value_fn=lambda d: telemetry_flag(d.telemetry, tkey),
        exists_fn=lambda d: tkey in d.telemetry,
    )


def _param(num: int, key: str) -> TerneoBinaryDescription:
    return TerneoBinaryDescription(
        key=key,
        translation_key=key,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.params[num][1] == "1" if num in d.params else None,
        exists_fn=lambda d: num in d.params,
    )


P = BinarySensorDeviceClass.PROBLEM
BINARY_SENSORS: tuple[TerneoBinaryDescription, ...] = (
    _flag(0, "relay", BinarySensorDeviceClass.RUNNING),
    _flag(2, "floor_limit_active"),
    _flag(3, "floor_sensor_open", P, diagnostic=True),
    _flag(4, "floor_sensor_short", P, diagnostic=True),
    _flag(5, "air_sensor_open", P, diagnostic=True),
    _flag(6, "air_sensor_short", P, diagnostic=True),
    _flag(7, "preheat_active"),
    _flag(8, "open_window_active", BinarySensorDeviceClass.WINDOW),
    _flag(9, "overheat", P, diagnostic=True),
    _flag(11, "clock_problem", P, diagnostic=True),
    _flag(12, "no_overheat_control", P, diagnostic=True),
    _flag(13, "proportional_mode_active", diagnostic=True, enabled=False),
    _flag(14, "digital_floor_sensor", diagnostic=True, enabled=False),
    _flag(21, "zero_cross_problem", P, diagnostic=True),
    _param(Par.LAN_BLOCK, "lan_block"),
    _param(Par.OFF_BUTTON_LOCK, "auto_button_lock_disabled"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerneoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up binary sensors the device supports."""
    coordinator = entry.runtime_data
    async_add_entities(
        TerneoBinarySensor(coordinator, d)
        for d in BINARY_SENSORS
        if d.exists_fn(coordinator.data)
    )


class TerneoBinarySensor(TerneoEntity, BinarySensorEntity):
    """Bit flag."""

    entity_description: TerneoBinaryDescription

    def __init__(
        self, coordinator: TerneoCoordinator, description: TerneoBinaryDescription
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Unavailable when the device stops reporting the flag."""
        return super().available and self.entity_description.exists_fn(self.coordinator.data)

    @property
    def is_on(self) -> bool | None:
        """Flag value."""
        return self.entity_description.value_fn(self.coordinator.data)
