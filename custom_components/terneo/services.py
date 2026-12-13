"""Schedule services."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .const import DOMAIN
from .coordinator import TerneoCoordinator

SERVICE_GET_SCHEDULE = "get_schedule"
SERVICE_SET_SCHEDULE = "set_schedule"
ATTR_DAY = "day"
ATTR_PERIODS = "periods"
ATTR_TIME = "time"
ATTR_TEMPERATURE = "temperature"

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

PERIOD_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_TIME): cv.time,
        vol.Required(ATTR_TEMPERATURE): vol.All(vol.Coerce(float), vol.Range(0, 99)),
    }
)
GET_SCHEMA = vol.Schema({vol.Required(ATTR_ENTITY_ID): cv.entity_id})
SET_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Required(ATTR_DAY): vol.All(cv.ensure_list, [vol.In(DAYS)]),
        vol.Required(ATTR_PERIODS): vol.All(cv.ensure_list, vol.Length(min=1), [PERIOD_SCHEMA]),
    }
)


def _coordinator(hass: HomeAssistant, entity_id: str) -> TerneoCoordinator:
    entry = er.async_get(hass).async_get(entity_id)
    if (
        entry is None
        or entry.platform != DOMAIN
        or entry.domain != CLIMATE_DOMAIN
        or entry.config_entry_id is None
    ):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="not_terneo",
            translation_placeholders={"entity_id": entity_id},
        )
    config_entry = hass.config_entries.async_get_entry(entry.config_entry_id)
    if config_entry is None or not hasattr(config_entry, "runtime_data"):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="not_loaded",
            translation_placeholders={"entity_id": entity_id},
        )
    return config_entry.runtime_data


def async_setup_services(hass: HomeAssistant) -> None:
    """Register services."""

    async def get_schedule(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass, call.data[ATTR_ENTITY_ID])
        await coordinator.async_request_refresh()
        schedule = await coordinator.client.get_schedule()
        result: dict[str, Any] = {}
        for day, periods in sorted(schedule.items()):
            if 0 <= day <= 6:
                result[DAYS[day]] = [
                    {ATTR_TIME: f"{m // 60:02d}:{m % 60:02d}", ATTR_TEMPERATURE: t}
                    for m, t in periods
                ]
        return {"schedule": result}

    async def set_schedule(call: ServiceCall) -> None:
        coordinator = _coordinator(hass, call.data[ATTR_ENTITY_ID])
        periods: list[tuple[int, float]] = sorted(
            (p[ATTR_TIME].hour * 60 + p[ATTR_TIME].minute, p[ATTR_TEMPERATURE])
            for p in call.data[ATTR_PERIODS]
        )
        if len({m for m, _ in periods}) != len(periods):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="duplicate_period"
            )
        limit = coordinator.data.params.get(28)
        if limit is not None and len(periods) > int(limit[1]):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="too_many_periods",
                translation_placeholders={"max": limit[1]},
            )
        # the device accepts one day per request
        for day in call.data[ATTR_DAY]:
            await coordinator.async_set_schedule_day(DAYS.index(day), periods)

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_SCHEDULE,
        get_schedule,
        schema=GET_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(DOMAIN, SERVICE_SET_SCHEDULE, set_schedule, schema=SET_SCHEMA)



