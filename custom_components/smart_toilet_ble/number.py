"""Support for Smart Toilet BLE number entities."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode, RestoreNumber
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SmartToiletCoordinator
from .const import DOMAIN, ICONS, PROTOCOL_HEGII, get_model_number_definitions
from .entity import SmartToiletEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Smart Toilet BLE number entities."""
    coordinator: SmartToiletCoordinator = hass.data[DOMAIN][entry.entry_id]

    number_defs = get_model_number_definitions(coordinator.model_id)
    numbers = [
        SmartToiletNumber(coordinator, entry.entry_id, *num_def)
        for num_def in number_defs
    ]

    async_add_entities(numbers)


class SmartToiletNumber(SmartToiletEntity, RestoreNumber, NumberEntity):
    """Representation of a Smart Toilet BLE number entity."""

    def __init__(
        self,
        coordinator: SmartToiletCoordinator,
        entry_id: str,
        number_id: str,
        name: str,
        function: int,
        min_value: int = 0,
        max_value: int = 5,
        step: int = 1,
        unit: str = "level",
        is_config: bool = False,
    ) -> None:
        """Initialize the number entity from definition."""
        super().__init__(coordinator, entry_id)

        self._number_id = number_id
        self._function = function

        self._attr_translation_key = number_id
        self._attr_unique_id = f"{entry_id}_number_{number_id}"
        self._attr_icon = ICONS.get(number_id, "mdi:gauge")
        self._attr_native_min_value = min_value
        self._attr_native_max_value = max_value
        self._attr_native_step = step
        self._attr_mode = NumberMode.SLIDER
        self._attr_native_unit_of_measurement = unit
        self._attr_assumed_state = coordinator.protocol != PROTOCOL_HEGII
        if is_config:
            self._attr_entity_category = EntityCategory.CONFIG

    async def async_added_to_hass(self) -> None:
        """Restore last commanded value for stateless protocols (DM/SKS)."""
        await super().async_added_to_hass()
        if self.coordinator.protocol == PROTOCOL_HEGII:
            return
        if self._number_id in self.coordinator._last_values:
            return
        last_data = await self.async_get_last_number_data()
        if last_data is not None and last_data.native_value is not None:
            self.coordinator._last_values[self._number_id] = int(last_data.native_value)

    @property
    def native_value(self) -> float | None:
        """Return live device level for Hegii, or last commanded value for DM/SKS."""
        if self.coordinator.protocol == PROTOCOL_HEGII:
            if self.coordinator.hegii_state_stale:
                return None
            val = self.coordinator.hegii_state.get_level(self._number_id)
            return float(val) if val is not None else None
        if hasattr(self.coordinator, '_last_values') and self._number_id in self.coordinator._last_values:
            return float(self.coordinator._last_values[self._number_id])
        return None

    async def async_set_native_value(self, value: float) -> None:
        """Set the value."""
        level = int(value)
        success = await self.coordinator.send_toilet_command(self._function, level)
        if success:
            self.async_write_ha_state()
        elif self.coordinator.protocol == PROTOCOL_HEGII:
            self.async_write_ha_state()
            raise HomeAssistantError(f"Failed to set {self._number_id} to {level}")
