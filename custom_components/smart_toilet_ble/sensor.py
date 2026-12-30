"""Support for Smart Toilet BLE sensors."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SmartToiletCoordinator
from .const import DOMAIN, ICONS, PROTOCOL_HEGII, get_model_sensor_definitions
from .entity import SmartToiletEntity
from .hegii import format_hegii_sensor_value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Smart Toilet BLE sensors."""
    coordinator: SmartToiletCoordinator = hass.data[DOMAIN][entry.entry_id]

    sensor_defs = get_model_sensor_definitions(coordinator.model_id)
    sensors = [
        SmartToiletSensor(coordinator, entry.entry_id, *sensor_def)
        for sensor_def in sensor_defs
    ]

    async_add_entities(sensors)


class SmartToiletSensor(SmartToiletEntity, SensorEntity):
    """Representation of a Smart Toilet BLE sensor."""

    def __init__(
        self,
        coordinator: SmartToiletCoordinator,
        entry_id: str,
        sensor_id: str,
        name: str,
        key: str | None,
        device_class: str | None,
        unit: str | None,
        state_class: str | None,
        is_diagnostic: bool = False,
        enabled_default: bool = True,
    ) -> None:
        """Initialize the sensor from definition."""
        super().__init__(coordinator, entry_id)

        self._sensor_id = sensor_id
        self._key = key or sensor_id

        self._attr_translation_key = sensor_id
        self._attr_unique_id = f"{entry_id}_sensor_{sensor_id}"
        self._attr_icon = ICONS.get(sensor_id, "mdi:gauge")
        self._attr_device_class = (
            SensorDeviceClass(device_class) if device_class is not None else None
        )
        self._attr_native_unit_of_measurement = unit
        self._attr_state_class = (
            SensorStateClass(state_class) if state_class is not None else None
        )
        if is_diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_entity_registry_enabled_default = enabled_default
        if self._key != "connection" and coordinator.protocol != PROTOCOL_HEGII:
            self._attr_assumed_state = True

    @property
    def native_value(self) -> str | int | None:
        """Return the state of the sensor."""
        if self._key == "connection":
            if self.coordinator.protocol == PROTOCOL_HEGII:
                return self.coordinator.hegii_connection_status
            return "Connected" if self.coordinator.is_connected else "Disconnected"

        if self.coordinator.protocol == PROTOCOL_HEGII:
            return format_hegii_sensor_value(self.coordinator.hegii_state, self._key)

        # For DM/SKS level sensors, return last set value if available
        if hasattr(self.coordinator, '_last_values') and self._key in self.coordinator._last_values:
            return self.coordinator._last_values[self._key]

        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose extra diagnostic attributes for Hegii sensors."""
        if self.coordinator.protocol != PROTOCOL_HEGII:
            return None
        state = self.coordinator.hegii_state
        if self._key == "error_code" and state.errors is not None:
            return {"active_errors": list(state.active_errors)}
        if self._key == "detected_model" and state.model_info is not None:
            return {
                "main_type": state.main_type,
                "sub_type": state.sub_type,
                "verified": state.model_info.verified,
                "series": state.model_info.series,
                "firmware": state.sw_version,
            }
        return None

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        if self.coordinator.protocol == PROTOCOL_HEGII:
            if self._key == "connection":
                return True
            return not self.coordinator.hegii_state_stale
        return True
