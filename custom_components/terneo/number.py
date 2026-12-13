"""Numeric parameters."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory, UnitOfPower, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import (
    CELSIUS_PARAMS,
    DECICELSIUS_PARAMS,
    Par,
    par_to_celsius,
    power_to_watts,
    watts_to_power,
)
from .coordinator import TerneoConfigEntry, TerneoCoordinator
from .entity import TerneoEntity


@dataclass(frozen=True, kw_only=True)
class TerneoNumberDescription(NumberEntityDescription):
    """Number description."""

    par: int


def _temp(par: int, key: str, lo: float, hi: float, enabled: bool = True):
    return TerneoNumberDescription(
        key=key,
        translation_key=key,
        par=par,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=lo,
        native_max_value=hi,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=enabled,
    )


NUMBERS: tuple[TerneoNumberDescription, ...] = (
    _temp(Par.HYSTERESIS, "hysteresis", 0.1, 10.0),
    _temp(Par.FLOOR_CORRECTION, "floor_correction", -9.9, 9.9),
    _temp(Par.AIR_CORRECTION, "air_correction", -9.9, 9.9),
    _temp(Par.UPPER_LIMIT, "upper_limit", 5, 99),
    _temp(Par.LOWER_LIMIT, "lower_limit", 0, 45),
    _temp(Par.UPPER_AIR_LIMIT, "upper_air_limit", 5, 45),
    _temp(Par.LOWER_AIR_LIMIT, "lower_air_limit", 0, 45),
    _temp(Par.MIN_TEMP_ADVANCED, "min_floor_extended", 0, 45),
    _temp(Par.MAX_TEMP_ADVANCED, "max_floor_extended", 5, 99),
    _temp(Par.AWAY_FLOOR, "away_floor_temperature", 0, 45),
    _temp(Par.AWAY_AIR, "away_air_temperature", 0, 45),
    TerneoNumberDescription(
        key="brightness",
        translation_key="brightness",
        par=Par.BRIGHTNESS,
        native_min_value=0,
        native_max_value=9,
        native_step=1,
        entity_category=EntityCategory.CONFIG,
    ),
    TerneoNumberDescription(
        key="proportional_on_time",
        translation_key="proportional_on_time",
        par=Par.PROP_KOEF,
        native_min_value=0,
        native_max_value=30,
        native_step=1,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        entity_category=EntityCategory.CONFIG,
    ),
    TerneoNumberDescription(
        key="connected_power",
        translation_key="connected_power",
        par=Par.POWER,
        device_class=NumberDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        native_min_value=0,
        native_max_value=25000,
        native_step=10,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerneoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up numbers the device supports."""
    coordinator = entry.runtime_data
    async_add_entities(
        TerneoNumber(coordinator, d) for d in NUMBERS if coordinator.has_param(d.par)
    )


class TerneoNumber(TerneoEntity, NumberEntity):
    """Numeric parameter."""

    entity_description: TerneoNumberDescription

    def __init__(
        self, coordinator: TerneoCoordinator, description: TerneoNumberDescription
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def _is_temp(self) -> bool:
        par = self.entity_description.par
        return par in CELSIUS_PARAMS or par in DECICELSIUS_PARAMS

    @property
    def native_step(self) -> float | None:
        """0.1 °C for tenth-degree parameters, else 1."""
        if self.entity_description.native_step is not None:
            return self.entity_description.native_step
        par = self.entity_description.par
        if par in DECICELSIUS_PARAMS or self.coordinator.param_type(par) in (3, 4):
            return 0.1
        return 1.0

    @property
    def native_value(self) -> float | None:
        """Current value."""
        par = self.entity_description.par
        p = self.coordinator.data.params.get(par)
        if p is None:
            return None
        if self._is_temp:
            return par_to_celsius(par, p[0], p[1])
        if par == Par.POWER:
            return power_to_watts(int(p[1]))
        return int(p[1])

    async def async_set_native_value(self, value: float) -> None:
        """Write the value."""
        par = self.entity_description.par
        if self._is_temp:
            await self.coordinator.async_write_celsius(par, value)
        elif par == Par.POWER:
            await self.coordinator.async_write([(par, watts_to_power(value))])
        else:
            await self.coordinator.async_write([(par, int(value))])
