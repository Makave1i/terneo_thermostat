"""Night brightness start/end (minutes from midnight)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from homeassistant.components.time import TimeEntity, TimeEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Par
from .coordinator import TerneoConfigEntry, TerneoCoordinator
from .entity import TerneoEntity


@dataclass(frozen=True, kw_only=True)
class TerneoTimeDescription(TimeEntityDescription):
    """Time description."""

    par: int


TIMES = (
    TerneoTimeDescription(
        key="night_brightness_start",
        translation_key="night_brightness_start",
        par=Par.NIGHT_BRIGHT_START,
        entity_category=EntityCategory.CONFIG,
    ),
    TerneoTimeDescription(
        key="night_brightness_end",
        translation_key="night_brightness_end",
        par=Par.NIGHT_BRIGHT_END,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerneoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up time entities the device supports."""
    coordinator = entry.runtime_data
    async_add_entities(
        TerneoTime(coordinator, d) for d in TIMES if coordinator.has_param(d.par)
    )


class TerneoTime(TerneoEntity, TimeEntity):
    """Time of day parameter."""

    entity_description: TerneoTimeDescription

    def __init__(
        self, coordinator: TerneoCoordinator, description: TerneoTimeDescription
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> time | None:
        """Current value."""
        p = self.coordinator.data.params.get(self.entity_description.par)
        if p is None:
            return None
        minutes = int(p[1]) % 1440
        return time(minutes // 60, minutes % 60)

    async def async_set_value(self, value: time) -> None:
        """Write the value."""
        await self.coordinator.async_write(
            [(self.entity_description.par, value.hour * 60 + value.minute)]
        )
