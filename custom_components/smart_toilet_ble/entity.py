"""Base entity for Smart Toilet BLE devices."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SmartToiletCoordinator
from .const import DOMAIN, PROTOCOL_HEGII


class SmartToiletEntity(CoordinatorEntity):
    """Base class for all Smart Toilet entities."""

    def __init__(
        self,
        coordinator: SmartToiletCoordinator,
        entry_id: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)

        self._entry_id = entry_id
        self._attr_has_entity_name = True
        self._attr_should_poll = False

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info without overwriting persisted Hegii metadata."""
        if self.coordinator.protocol == PROTOCOL_HEGII:
            info = DeviceInfo(
                identifiers={(DOMAIN, self.coordinator.mac_address)},
                name=self.coordinator.device_name,
                manufacturer=getattr(self.coordinator.model, "manufacturer", "Hegii"),
            )
            if self.coordinator.hegii_state.model_label:
                info["model"] = self.coordinator.hegii_state.model_label
            if self.coordinator.hegii_state.sw_version:
                info["sw_version"] = self.coordinator.hegii_state.sw_version
            return info
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.mac_address)},
            name=self.coordinator.device_name,
            manufacturer=getattr(self.coordinator.model, "manufacturer", "Smart Toilet"),
            model=getattr(self.coordinator.model, "name", "BLE Smart Toilet"),
            sw_version="1.0",
        )

    @property
    def available(self) -> bool:
        """Return if entity is available.

        Hegii uses on-demand BLE sessions (disconnecting when idle so mobile
        apps are not locked out), so entities remain available between sessions.
        """
        if self.coordinator.protocol == PROTOCOL_HEGII:
            return True
        return self.coordinator.is_connected
