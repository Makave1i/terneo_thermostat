"""Climate entity."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.climate import (
    PLATFORM_SCHEMA as CLIMATE_PLATFORM_SCHEMA,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import SOURCE_IMPORT
from homeassistant.const import (
    ATTR_TEMPERATURE,
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from .api import (
    ControlType,
    Mode,
    Par,
    par_to_celsius,
    telemetry_flag,
    telemetry_int,
    telemetry_temperature,
)
from .const import CONF_SERIAL, DEFAULT_NAME, DOMAIN, ISSUE_YAML
from .coordinator import TerneoConfigEntry, TerneoCoordinator
from .entity import TerneoEntity

_LOGGER = logging.getLogger(__name__)

# 1.x YAML configuration; imported into a config entry on startup.
PLATFORM_SCHEMA = CLIMATE_PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_SERIAL): cv.string,
        vol.Required(CONF_HOST): cv.string,
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
        vol.Optional(CONF_PORT, default=80): cv.port,
        vol.Optional(CONF_USERNAME): cv.string,
        vol.Optional(CONF_PASSWORD): cv.string,
    }
)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Import YAML configuration into a config entry."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_YAML,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="deprecated_yaml",
    )
    hass.async_create_task(
        hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_IMPORT},
            data={k: config[k] for k in (CONF_SERIAL, CONF_HOST, CONF_NAME, CONF_PORT) if k in config},
        )
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TerneoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the climate entity."""
    async_add_entities([TerneoClimate(entry.runtime_data)])


class TerneoClimate(TerneoEntity, ClimateEntity):
    """The thermostat."""

    _attr_name = None
    _attr_translation_key = "thermostat"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator: TerneoCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, None)

    # --- helpers ---------------------------------------------------------------

    @property
    def _params(self):
        return self.coordinator.data.params

    @property
    def _telemetry(self):
        return self.coordinator.data.telemetry

    def _int(self, num: int) -> int | None:
        p = self._params.get(num)
        return int(p[1]) if p else None

    def _celsius(self, num: int) -> float | None:
        p = self._params.get(num)
        return par_to_celsius(num, p[0], p[1]) if p else None

    @property
    def _control_type(self) -> int:
        value = telemetry_int(self._telemetry, "m.0")
        if value is None:
            value = self._int(Par.CONTROL_TYPE)
        return value or ControlType.FLOOR

    @property
    def _by_air(self) -> bool:
        return self._control_type in (ControlType.AIR, ControlType.EXTENDED)

    @property
    def _is_off(self) -> bool:
        flag = telemetry_flag(self._telemetry, "f.16")
        if flag is not None:
            return flag
        return self._int(Par.POWER_OFF) == 1

    @property
    def _cooling(self) -> bool:
        if (m5 := telemetry_int(self._telemetry, "m.5")) is not None:
            return m5 == 1
        return self._int(Par.COOLING_CONTROL_WAY) == 1

    @property
    def _manual_par(self) -> int:
        return Par.MANUAL_AIR if self._by_air else Par.MANUAL_FLOOR

    # --- state -----------------------------------------------------------------

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Off, manual (heat or cool) and schedule (auto)."""
        return [HVACMode.OFF, HVACMode.COOL if self._cooling else HVACMode.HEAT, HVACMode.AUTO]

    @property
    def hvac_mode(self) -> HVACMode:
        """Current mode."""
        if self._is_off:
            return HVACMode.OFF
        if self._int(Par.MODE) == Mode.SCHEDULE:
            return HVACMode.AUTO
        return HVACMode.COOL if self._cooling else HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction:
        """Relay state."""
        if self._is_off:
            return HVACAction.OFF
        if telemetry_flag(self._telemetry, "f.0"):
            return HVACAction.COOLING if self._cooling else HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def current_temperature(self) -> float | None:
        """Floor or air temperature, depending on the control type."""
        return telemetry_temperature(self._telemetry, "t.2" if self._by_air else "t.1")

    @property
    def target_temperature(self) -> float | None:
        """Setpoint of the active mode (absent from telemetry while off)."""
        value = telemetry_temperature(self._telemetry, "t.5")
        if value is None:
            value = self._celsius(self._manual_par)
        return value

    @property
    def target_temperature_step(self) -> float:
        """Device-reported step; whole degrees on old firmware."""
        try:
            return float(self._telemetry["setPointStep"])
        except (KeyError, TypeError, ValueError):
            p = self._params.get(self._manual_par)
            return 0.1 if p and p[0] in (3, 4) else 1.0

    @property
    def min_temp(self) -> float:
        """Lower limit configured on the device."""
        num = Par.LOWER_AIR_LIMIT if self._by_air else Par.LOWER_LIMIT
        value = self._celsius(num)
        if value is None and not self._by_air:
            value = telemetry_int(self._telemetry, "par.27")
        return float(value) if value is not None else 5.0

    @property
    def max_temp(self) -> float:
        """Upper limit configured on the device."""
        num = Par.UPPER_AIR_LIMIT if self._by_air else Par.UPPER_LIMIT
        value = self._celsius(num)
        if value is None and not self._by_air:
            value = telemetry_int(self._telemetry, "par.26")
        return float(value) if value is not None else (35.0 if self._by_air else 45.0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Schedule in a readable form."""
        schedule = self.coordinator.data.schedule
        if not schedule:
            return {}
        days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
        return {
            "schedule": {
                days[day]: [f"{m // 60:02d}:{m % 60:02d} {t:g}" for m, t in periods]
                for day, periods in sorted(schedule.items())
                if 0 <= day <= 6
            }
        }

    # --- actions ---------------------------------------------------------------

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the manual setpoint and switch to manual mode.

        Does not power the device on, so a temperature change can't undo an
        automation that turned the thermostat off.
        """
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        if (hvac_mode := kwargs.get("hvac_mode")) is not None:
            await self.async_set_hvac_mode(hvac_mode)
        await self.coordinator.async_write_celsius(
            self._manual_par, float(temperature), extra=[(Par.MODE, Mode.MANUAL)]
        )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Off / manual / schedule."""
        if hvac_mode == HVACMode.OFF:
            await self.coordinator.async_write([(Par.POWER_OFF, True)])
        elif hvac_mode == HVACMode.AUTO:
            await self.coordinator.async_write([(Par.POWER_OFF, False), (Par.MODE, Mode.SCHEDULE)])
        else:
            await self.coordinator.async_write([(Par.POWER_OFF, False), (Par.MODE, Mode.MANUAL)])

    async def async_turn_on(self) -> None:
        """Power on, keeping the mode."""
        await self.coordinator.async_write([(Par.POWER_OFF, False)])

    async def async_turn_off(self) -> None:
        """Power off."""
        await self.coordinator.async_write([(Par.POWER_OFF, True)])
