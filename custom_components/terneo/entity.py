"""Base entity."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_HARDWARE, DOMAIN, MANUFACTURER
from .coordinator import TerneoCoordinator


class TerneoEntity(CoordinatorEntity[TerneoCoordinator]):
    """Common device info and unique id handling."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: TerneoCoordinator, key: str | None) -> None:
        """Initialize. key=None is the device's main (climate) entity."""
        super().__init__(coordinator)
        serial = coordinator.serial
        # The climate entity keeps the bare serial as unique id, as in 1.x (YAML),
        # so existing entity ids survive the migration.
        self._attr_unique_id = serial if key is None else f"{serial}_{key}"
        hardware = coordinator.config_entry.data.get(CONF_HARDWARE)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)},
            name=coordinator.config_entry.title,
            manufacturer=MANUFACTURER,
            model=f"terneo {hardware}" if hardware else None,
            serial_number=serial,
            configuration_url=f"http://{coordinator.client.host}/",
        )
