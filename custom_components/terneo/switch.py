"""Switches for boolean parameters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Par
from .coordinator import TerneoConfigEntry, TerneoCoordinator
from .entity import TerneoEntity


@dataclass(frozen=True, kw_only=True)
class TerneoSwitchDescription(SwitchEntityDescription):
    """Switch description."""

    par: int
    inverted: bool = False


SWITCHES: tuple[TerneoSwitchDescription, ...] = (
    TerneoSwitchDescription(key="power", translation_key="power", par=Par.POWER_OFF, inverted=True),
    TerneoSwitchDescription(
        key="children_lock",
        translation_key="children_lock",
        par=Par.CHILDREN_LOCK,
        entity_category=EntityCategory.CONFIG,
    ),
    TerneoSwitchDescription(
        key="preheat",
        translation_key="preheat",
        par=Par.PRE_CONTROL,
        entity_category=EntityCategory.CONFIG,
    ),
    TerneoSwitchDescription(
        key="open_window_control",
        translation_key="open_window_control",
        par=Par.WINDOW_OPEN_CONTROL,
        entity_category=EntityCategory.CONFIG,
    ),
    TerneoSwitchDescription(
        key="night_brightness",
        translation_key="night_brightness",
        par=Par.USE_NIGHT_BRIGHT,
        entity_category=EntityCategory.CONFIG,
    ),
    TerneoSwitchDescription(
        key="cooling_mode",
        translation_key="cooling_mode",
        par=Par.COOLING_CONTROL_WAY,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
    ),
    TerneoSwitchDescription(
        key="inverted_relay",
        translation_key="inverted_relay",
        par=Par.NC_CONTACT_CONTROL,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
    ),
    # Turning the cloud block on is harmless for local control. The LAN block (114)
    # is deliberately read-only (binary sensor): switching it on would lock HA out.
    TerneoSwitchDescription(
        key="cloud_block",
        translation_key="cloud_block",
        par=Par.CLOUD_BLOCK,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerneoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up switches the device supports."""
    coordinator = entry.runtime_data
    async_add_entities(
        TerneoSwitch(coordinator, d) for d in SWITCHES if coordinator.has_param(d.par)
    )


class TerneoSwitch(TerneoEntity, SwitchEntity):
    """Boolean parameter."""

    entity_description: TerneoSwitchDescription

    def __init__(
        self, coordinator: TerneoCoordinator, description: TerneoSwitchDescription
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Current value."""
        p = self.coordinator.data.params.get(self.entity_description.par)
        if p is None:
            return None
        return (p[1] == "1") != self.entity_description.inverted

    async def _write(self, on: bool) -> None:
        await self.coordinator.async_write(
            [(self.entity_description.par, on != self.entity_description.inverted)]
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self._write(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self._write(False)
