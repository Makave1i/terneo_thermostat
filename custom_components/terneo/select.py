"""Enumerated parameters."""

from __future__ import annotations

from dataclasses import dataclass, replace

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import SENSOR_TYPES, ControlType, Par
from .coordinator import TerneoConfigEntry, TerneoCoordinator
from .entity import TerneoEntity


@dataclass(frozen=True, kw_only=True)
class TerneoSelectDescription(SelectEntityDescription):
    """Select description; option index == parameter value."""

    par: int


SENSOR_TYPE_OPTIONS = [f"r{s.replace('.', '_')}" for s in SENSOR_TYPES]  # r4_7k, r10k...
CONTROL_TYPE_OPTIONS = [c.name.lower() for c in ControlType]

SELECTS: tuple[TerneoSelectDescription, ...] = (
    TerneoSelectDescription(
        key="sensor_type",
        translation_key="sensor_type",
        par=Par.SENSOR_TYPE,
        options=SENSOR_TYPE_OPTIONS,
        entity_category=EntityCategory.CONFIG,
    ),
    TerneoSelectDescription(
        key="control_type",
        translation_key="control_type",
        par=Par.CONTROL_TYPE,
        options=CONTROL_TYPE_OPTIONS,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerneoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up selects the device supports."""
    coordinator = entry.runtime_data
    entities = []
    for d in SELECTS:
        if not coordinator.has_param(d.par):
            continue
        if d.par == Par.CONTROL_TYPE and "t.2" not in coordinator.data.telemetry:
            # no air sensor (e.g. sx): only floor control makes sense; hide by default
            d = replace(d, entity_registry_enabled_default=False)
        entities.append(TerneoSelect(coordinator, d))
    async_add_entities(entities)


class TerneoSelect(TerneoEntity, SelectEntity):
    """Enumerated parameter."""

    entity_description: TerneoSelectDescription

    def __init__(
        self, coordinator: TerneoCoordinator, description: TerneoSelectDescription
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def current_option(self) -> str | None:
        """Current value."""
        p = self.coordinator.data.params.get(self.entity_description.par)
        if p is None:
            return None
        idx = int(p[1])
        options = self.entity_description.options or []
        return options[idx] if 0 <= idx < len(options) else None

    async def async_select_option(self, option: str) -> None:
        """Write the value."""
        options = self.entity_description.options or []
        await self.coordinator.async_write(
            [(self.entity_description.par, options.index(option))]
        )
