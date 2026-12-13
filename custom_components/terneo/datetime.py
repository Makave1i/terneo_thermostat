"""Away period start/end (seconds since 2000-01-01, UTC)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity, DateTimeEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Par, datetime_to_seconds2000, seconds2000_to_datetime
from .coordinator import TerneoConfigEntry, TerneoCoordinator
from .entity import TerneoEntity


@dataclass(frozen=True, kw_only=True)
class TerneoDateTimeDescription(DateTimeEntityDescription):
    """Datetime description."""

    par: int


DATETIMES = (
    TerneoDateTimeDescription(
        key="away_start",
        translation_key="away_start",
        par=Par.START_AWAY_TIME,
        entity_category=EntityCategory.CONFIG,
    ),
    TerneoDateTimeDescription(
        key="away_end",
        translation_key="away_end",
        par=Par.END_AWAY_TIME,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerneoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up datetime entities the device supports."""
    coordinator = entry.runtime_data
    async_add_entities(
        TerneoDateTime(coordinator, d) for d in DATETIMES if coordinator.has_param(d.par)
    )


class TerneoDateTime(TerneoEntity, DateTimeEntity):
    """Away period boundary. 0 means not set."""

    entity_description: TerneoDateTimeDescription

    def __init__(
        self, coordinator: TerneoCoordinator, description: TerneoDateTimeDescription
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> datetime | None:
        """Current value; None when unset."""
        p = self.coordinator.data.params.get(self.entity_description.par)
        if p is None or int(p[1]) == 0:
            return None
        return seconds2000_to_datetime(int(p[1]))

    async def async_set_value(self, value: datetime) -> None:
        """Write the value."""
        await self.coordinator.async_write(
            [(self.entity_description.par, datetime_to_seconds2000(value))]
        )
