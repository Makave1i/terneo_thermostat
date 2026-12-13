"""Sensors from telemetry (cmd 4) and read-only parameters."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import BlockState, OperatingMode, Par, telemetry_int, telemetry_temperature
from .coordinator import TerneoConfigEntry, TerneoCoordinator, TerneoData
from .entity import TerneoEntity

OPERATING_MODES = {m.value: m.name.lower() for m in OperatingMode}
BLOCK_STATES = {b.value: b.name.lower() for b in BlockState}


@dataclass(frozen=True, kw_only=True)
class TerneoSensorDescription(SensorEntityDescription):
    """Sensor description."""

    value_fn: Callable[[TerneoData], Any]
    exists_fn: Callable[[TerneoData], bool]


def _temp(key: str, translation_key: str, **kw: Any) -> TerneoSensorDescription:
    return TerneoSensorDescription(
        key=translation_key,
        translation_key=translation_key,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda d: telemetry_temperature(d.telemetry, key),
        exists_fn=lambda d: key in d.telemetry,
        **kw,
    )


def _enum(key: str, translation_key: str, mapping: dict[int, str], **kw: Any):
    return TerneoSensorDescription(
        key=translation_key,
        translation_key=translation_key,
        device_class=SensorDeviceClass.ENUM,
        options=list(mapping.values()),
        value_fn=lambda d: mapping.get(telemetry_int(d.telemetry, key)),
        exists_fn=lambda d: key in d.telemetry,
        **kw,
    )


SENSORS: tuple[TerneoSensorDescription, ...] = (
    _temp("t.1", "floor_temperature"),
    _temp("t.2", "air_temperature"),
    _temp(
        "t.0",
        "overheat_sensor_temperature",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    _temp(
        "t.7",
        "mcu_temperature",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    _enum("m.1", "operating_mode", OPERATING_MODES),
    _enum("m.3", "network_block", BLOCK_STATES, entity_category=EntityCategory.DIAGNOSTIC),
    TerneoSensorDescription(
        key="wifi_signal",
        translation_key="wifi_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: telemetry_int(d.telemetry, "o.0"),
        exists_fn=lambda d: "o.0" in d.telemetry,
    ),
    TerneoSensorDescription(
        key="reset_reason",
        translation_key="reset_reason",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: telemetry_int(d.telemetry, "o.1"),
        exists_fn=lambda d: "o.1" in d.telemetry,
    ),
    TerneoSensorDescription(
        key="schedule_period",
        translation_key="schedule_period",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: telemetry_int(d.telemetry, "m.2"),
        exists_fn=lambda d: "m.2" in d.telemetry,
    ),
    TerneoSensorDescription(
        key="max_schedule_periods",
        translation_key="max_schedule_periods",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: int(d.params[Par.MAX_SCHEDULE_PERIOD][1]),
        exists_fn=lambda d: Par.MAX_SCHEDULE_PERIOD in d.params,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerneoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensors the device supports."""
    coordinator = entry.runtime_data
    async_add_entities(
        TerneoSensor(coordinator, d) for d in SENSORS if d.exists_fn(coordinator.data)
    )


class TerneoSensor(TerneoEntity, SensorEntity):
    """Telemetry sensor."""

    entity_description: TerneoSensorDescription

    def __init__(
        self, coordinator: TerneoCoordinator, description: TerneoSensorDescription
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Unavailable when the device stops reporting the value (e.g. broken sensor)."""
        return super().available and self.entity_description.exists_fn(self.coordinator.data)

    @property
    def native_value(self) -> Any:
        """Current value."""
        return self.entity_description.value_fn(self.coordinator.data)
