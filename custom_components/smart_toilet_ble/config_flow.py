"""Config flow for Smart Toilet BLE integration."""
from __future__ import annotations

import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .const import (
    DOMAIN,
    HEGII_POLL_INTERVAL_DEFAULT,
    PROTOCOL_HEGII,
    TOILET_MODELS,
    DEFAULT_MODEL,
    DM_FILTER_NAMES,
    get_model,
)
from .hegii import HEGII_SERVICE_UUID, parse_hegii_advertisement


def _is_hegii_service_uuid(service_uuids: Any) -> bool:
    return any(
        str(u).lower() == HEGII_SERVICE_UUID.lower()
        for u in (service_uuids or ())
    )

_LOGGER = logging.getLogger(__name__)

# MAC address pattern
MAC_PATTERN = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$")


def validate_mac_address(mac: str) -> bool:
    """Validate MAC address format."""
    if not mac:
        return False
    return bool(MAC_PATTERN.match(mac.strip()))


def normalize_mac_address(mac: str) -> str:
    """Return the MAC address uppercased with ':' separators (the unique id)."""
    return mac.strip().upper().replace("-", ":")


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Smart Toilet BLE."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovered_devices: dict[str, str] = {}
        self._selected_model: str = DEFAULT_MODEL
        self._discovery_info: BluetoothServiceInfoBleak | None = None

    def _get_discovered_devices(self) -> dict[str, str]:
        """Get discovered BLE devices from Home Assistant."""
        self._discovered_devices = {}
        
        try:
            devices = async_discovered_service_info(self.hass, connectable=True)
            matched_devices: dict[str, str] = {}
            other_devices: dict[str, str] = {}

            for device in devices:
                address = device.address
                name = device.name if device.name else "Unknown Device"
                rssi = f" (RSSI: {device.rssi})" if device.rssi else ""

                is_dm_toilet = any(
                    name.lower().startswith(prefix.lower())
                    for prefix in DM_FILTER_NAMES
                )
                hegii_adv = parse_hegii_advertisement(
                    device.name, getattr(device, "manufacturer_data", None)
                )
                is_hegii_uuid = _is_hegii_service_uuid(
                    getattr(device, "service_uuids", None)
                )

                if hegii_adv is not None or is_hegii_uuid:
                    model_hint = (
                        f" ({hegii_adv.model_info.display_name})"
                        if hegii_adv is not None and hegii_adv.model_info is not None
                        else " (Hegii)"
                    )
                    matched_devices[address] = f"🚽 {name}{model_hint} - {address}{rssi}"
                elif is_dm_toilet:
                    matched_devices[address] = f"🚽 {name} - {address}{rssi}"
                elif name != "Unknown Device" or address not in other_devices:
                    other_devices[address] = f"{name} - {address}{rssi}"

            # Matching toilets appear at the top
            self._discovered_devices = {**matched_devices, **other_devices}
            _LOGGER.debug(
                "Discovered %d BLE devices (%d matching toilet)",
                len(self._discovered_devices),
                len(matched_devices),
            )
            
        except Exception as err:
            _LOGGER.warning("Could not get discovered devices: %s", err)
        
        return self._discovered_devices

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step - select model."""
        errors: dict[str, str] = {}
        
        model_options = [
            selector.SelectOptionDict(value=model_id, label=f"{model.name} ({model.manufacturer})")
            for model_id, model in TOILET_MODELS.items()
        ]

        data_schema = vol.Schema({
            vol.Required("model", default=DEFAULT_MODEL): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=model_options,
                    mode="dropdown",
                )
            ),
        })
        
        if user_input is not None:
            self._selected_model = user_input.get("model", DEFAULT_MODEL)

            # Proceed to device selection
            return await self.async_step_device()

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={
                "model_count": str(len(TOILET_MODELS)),
            },
        )

    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle device selection - scan or manual MAC entry."""
        errors: dict[str, str] = {}
        
        discovered = self._get_discovered_devices()
        
        if discovered:
            device_options = [
                selector.SelectOptionDict(value=addr, label=name)
                for addr, name in discovered.items()
            ]
            device_options.insert(0, selector.SelectOptionDict(
                value="manual",
                label="✏️ Enter MAC address manually"
            ))
            
            data_schema = vol.Schema({
                vol.Required("device_selection", default="manual"): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=device_options,
                        mode="dropdown",
                    )
                ),
            })
        else:
            data_schema = vol.Schema({
                vol.Required("mac_address", default=""): str,
            })
        
        if user_input is not None:
            device_selection = user_input.get("device_selection", "manual")
            
            if device_selection == "manual":
                return await self.async_step_manual()
            else:
                mac_address = normalize_mac_address(device_selection)

                if not validate_mac_address(mac_address):
                    errors["device_selection"] = "invalid_mac"
                else:
                    await self.async_set_unique_id(mac_address)
                    self._abort_if_unique_id_configured()

                    model = get_model(self._selected_model)
                    return self.async_create_entry(
                        title=f"{model.name} ({mac_address[-5:]})",
                        data={
                            "name": model.name,
                            "mac_address": mac_address,
                            "model": self._selected_model,
                        },
                    )

        return self.async_show_form(
            step_id="device",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={
                "device_count": str(len(discovered)),
            },
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle manual MAC address entry."""
        errors: dict[str, str] = {}
        
        if user_input is not None:
            mac_address = normalize_mac_address(user_input.get("mac_address", ""))

            if not validate_mac_address(mac_address):
                errors["mac_address"] = "invalid_mac"
            else:
                await self.async_set_unique_id(mac_address)
                self._abort_if_unique_id_configured()

                model = get_model(self._selected_model)
                return self.async_create_entry(
                    title=f"{model.name} ({mac_address[-5:]})",
                    data={
                        "name": user_input.get("name", model.name),
                        "mac_address": mac_address,
                        "model": self._selected_model,
                    },
                )

        data_schema = vol.Schema({
            vol.Required("name", default="Smart Toilet"): str,
            vol.Required("mac_address", default=""): str,
        })
        
        return self.async_show_form(
            step_id="manual",
            data_schema=data_schema,
            errors=errors,
        )

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> FlowResult:
        """Handle a device found by the Home Assistant Bluetooth integration."""
        await self.async_set_unique_id(normalize_mac_address(discovery_info.address))
        self._abort_if_unique_id_configured()

        self._discovery_info = discovery_info
        self.context["title_placeholders"] = {
            "name": discovery_info.name or discovery_info.address
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm a discovered device and pick its model."""
        assert self._discovery_info is not None
        discovery_info = self._discovery_info
        mac_address = normalize_mac_address(discovery_info.address)

        hegii_adv = parse_hegii_advertisement(
            discovery_info.name,
            getattr(discovery_info, "manufacturer_data", None),
        )
        is_hegii = hegii_adv is not None or _is_hegii_service_uuid(
            getattr(discovery_info, "service_uuids", None)
        )
        default_model = "hegii_toilet" if is_hegii else DEFAULT_MODEL
        default_name = (
            hegii_adv.model_info.display_name
            if hegii_adv is not None and hegii_adv.model_info is not None
            else ("Hegii Smart Toilet" if is_hegii else "Smart Toilet")
        )

        if user_input is not None:
            model_id = user_input.get("model", default_model)
            model = get_model(model_id)
            return self.async_create_entry(
                title=f"{model.name} ({mac_address[-5:]})",
                data={
                    "name": user_input.get("name", model.name),
                    "mac_address": mac_address,
                    "model": model_id,
                },
            )

        model_options = [
            selector.SelectOptionDict(value=model_id, label=f"{model.name} ({model.manufacturer})")
            for model_id, model in TOILET_MODELS.items()
        ]
        data_schema = vol.Schema({
            vol.Required("name", default=default_name): str,
            vol.Required("model", default=default_model): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=model_options,
                    mode="dropdown",
                )
            ),
        })
        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=data_schema,
            description_placeholders={
                "name": discovery_info.name or discovery_info.address,
                "address": mac_address,
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> OptionsFlowHandler:
        """Get the options flow for this handler."""
        return OptionsFlowHandler()


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options flow for Smart Toilet BLE.

    Uses async_get_entry(self.handler) for HA 2024.11 compatibility without
    triggering self.config_entry setter deprecations on newer HA releases.
    """

    def _get_entry(self) -> config_entries.ConfigEntry:
        entry = self.hass.config_entries.async_get_entry(self.handler)
        if entry is None:
            raise ValueError(f"Config entry {self.handler} not found")
        return entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        entry = self._get_entry()
        if user_input is not None:
            # The coordinator only reads entry.data: persist the changes there.
            # The update listener registered in async_setup_entry reloads the entry.
            self.hass.config_entries.async_update_entry(
                entry,
                data={**entry.data, **user_input},
            )
            return self.async_create_entry(title="", data={})

        # Build model selector for options
        model_options = [
            selector.SelectOptionDict(value=model_id, label=f"{model.name} ({model.manufacturer})")
            for model_id, model in TOILET_MODELS.items()
        ]

        current_model = entry.data.get("model", DEFAULT_MODEL)
        fields: dict[Any, Any] = {
            vol.Optional(
                "name",
                default=entry.data.get("name", "Smart Toilet")
            ): str,
            vol.Optional(
                "model",
                default=current_model
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=model_options,
                    mode="dropdown",
                )
            ),
        }
        if get_model(current_model).protocol == PROTOCOL_HEGII:
            fields[
                vol.Optional(
                    "poll_interval",
                    default=int(
                        entry.data.get(
                            "poll_interval", HEGII_POLL_INTERVAL_DEFAULT
                        )
                    ),
                )
            ] = vol.All(vol.Coerce(int), vol.Range(min=0, max=3600))
        schema = vol.Schema(fields)

        return self.async_show_form(
            step_id="init",
            data_schema=schema,
        )
