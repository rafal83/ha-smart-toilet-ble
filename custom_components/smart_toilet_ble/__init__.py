"""Support for Smart Toilet BLE devices."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from bleak import BleakClient
from bleak_retry_connector import establish_connection, BLEDevice

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType
from homeassistant.components.bluetooth import async_ble_device_from_address
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    DM_FUNC_POSITION,
    DM_FUNC_SEAT_TEMP,
    DM_FUNC_WATER_PRESSURE,
    DM_FUNC_WATER_TEMP,
    DM_FUNC_WIND_TEMP,
    DM_LIGHT_ON_BIT,
    DM_SLIDER_FUNCTION_TO_KEY,
    DM_SYNC,
    DM_TYPE_LIGHT,
    DM_TYPE_TOILET,
    DOMAIN,
    HEGII_CONNECT_TIMEOUT,
    HEGII_POLL_INTERVAL_DEFAULT,
    HEGII_POST_WRITE_DELAY,
    HEGII_QUERY_WAIT_TIMEOUT,
    HEGII_TEMP_FUNCTIONS,
    LIGHT_MODES,
    NOTIFY_CHAR_UUID,
    PRESSURE_FUNCTION,
    PROTOCOL_DM,
    PROTOCOL_HEGII,
    PROTOCOL_SKS,
    RECONNECT_INTERVAL,
    SKS_RESPONSE_SYNC,
    SKS_SLIDER_FUNCTION_TO_KEY,
    SKS_TEMP_FUNCTIONS,
    TEMP_FUNCTIONS,
    WRITE_CHAR_UUID,
    WRITE_CHAR_UUIDS,
    build_dm_command,
    build_sks_command,
    get_model,
    get_model_commands,
)
from .hegii import (
    HEGII_AUTO_SET_CMDS,
    HEGII_CMD_BLOW_DRY,
    HEGII_CMD_BUTT_WASH,
    HEGII_CMD_COMFORT_WASH,
    HEGII_CMD_POWER_WASH,
    HEGII_CMD_SYSTEM,
    HEGII_CMD_WATER_PRESSURE,
    HEGII_CMD_WOMEN_WASH,
    HEGII_LEVEL_CMD_TO_KEY,
    HEGII_NOTIFY_UUID,
    HEGII_QUERY_SEQUENCE,
    HEGII_SUB_AUTO_SET,
    HEGII_SUB_LEVEL,
    HEGII_SUB_VERSION,
    HEGII_WRITE_UUID,
    HegiiState,
    apply_hegii_frame,
    build_hegii_frame,
    parse_hegii_frame,
)

_HEGII_WASH_CMDS = frozenset({
    HEGII_CMD_BUTT_WASH,
    HEGII_CMD_WOMEN_WASH,
    HEGII_CMD_COMFORT_WASH,
    HEGII_CMD_POWER_WASH,
})

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["light", "select", "switch", "button", "sensor", "number"]


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

ATTR_CONFIG_ENTRY = "config_entry_id"

SERVICE_BASE_SCHEMA = {vol.Optional(ATTR_CONFIG_ENTRY): cv.string}

SERVICE_SEND_COMMAND = "send_command"
SERVICE_SET_TEMPERATURE = "set_temperature"
SERVICE_SET_PRESSURE = "set_pressure"
SERVICE_FLUSH = "flush"
SERVICE_STOP_ALL = "stop_all"
SERVICE_SET_LIGHT_COLOR = "set_light_color"


def _get_coordinator(hass: HomeAssistant, call: ServiceCall) -> SmartToiletCoordinator:
    """Return the coordinator targeted by a service call.

    The target is the ``config_entry_id`` field. It may only be omitted when a
    single toilet is loaded.
    """
    coordinators: dict[str, SmartToiletCoordinator] = hass.data.get(DOMAIN, {})

    if entry_id := call.data.get(ATTR_CONFIG_ENTRY):
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError(f"Config entry {entry_id} is not a Smart Toilet BLE entry")
        if (coordinator := coordinators.get(entry_id)) is None:
            raise ServiceValidationError(f"Config entry {entry.title} is not loaded")
        return coordinator

    if len(coordinators) == 1:
        return next(iter(coordinators.values()))
    if not coordinators:
        raise ServiceValidationError("No Smart Toilet BLE entry is loaded")
    raise ServiceValidationError(
        f"Several toilets are configured, set {ATTR_CONFIG_ENTRY} to choose one"
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration services once, independently of config entries."""

    async def async_handle_send_command(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        command_name = call.data["command"]
        if command := coordinator.commands.get(command_name):
            await coordinator.send_toilet_command(command.function, command.param)
        else:
            _LOGGER.warning("Unknown command: %s (model: %s)", command_name, coordinator.model_id)

    async def async_handle_set_temperature(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        temp_type = call.data["type"]
        if coordinator.protocol == PROTOCOL_HEGII:
            func_map = HEGII_TEMP_FUNCTIONS
        elif coordinator.protocol == PROTOCOL_SKS:
            func_map = SKS_TEMP_FUNCTIONS
        else:
            func_map = TEMP_FUNCTIONS
        if (function := func_map.get(temp_type)) is not None:
            await coordinator.send_toilet_command(function, call.data["level"])
        else:
            _LOGGER.warning("Unknown temperature type: %s", temp_type)

    async def async_handle_set_pressure(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        level = call.data["level"]
        if coordinator.protocol == PROTOCOL_HEGII:
            if not (1 <= level <= 5):
                raise ServiceValidationError("Hegii water pressure level must be between 1 and 5")
            await coordinator.send_toilet_command(HEGII_CMD_WATER_PRESSURE, level)
        elif coordinator.protocol == PROTOCOL_SKS:
            await coordinator.send_toilet_command(13, level)
        else:
            await coordinator.send_toilet_command(PRESSURE_FUNCTION, level)

    async def async_handle_flush(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        if flush_cmd := coordinator.commands.get("flush"):
            await coordinator.send_toilet_command(flush_cmd.function, flush_cmd.param)

    async def async_handle_stop_all(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        if stop_cmd := coordinator.commands.get("stop"):
            await coordinator.send_toilet_command(stop_cmd.function, stop_cmd.param)

    async def async_handle_set_light_color(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        if coordinator.protocol != PROTOCOL_DM:
            raise ServiceValidationError(
                f"RGB ambient light is only supported on DM toilets (current: {coordinator.protocol})"
            )
        await coordinator.set_light_rgb(
            (call.data["red"], call.data["green"], call.data["blue"])
        )

    channel = vol.All(vol.Coerce(int), vol.Range(min=0, max=255))
    level = vol.All(vol.Coerce(int), vol.Range(min=0, max=5))
    services: dict[str, tuple[Any, dict]] = {
        SERVICE_SEND_COMMAND: (async_handle_send_command, {vol.Required("command"): cv.string}),
        SERVICE_SET_TEMPERATURE: (
            async_handle_set_temperature,
            {vol.Required("type"): cv.string, vol.Required("level"): level},
        ),
        SERVICE_SET_PRESSURE: (async_handle_set_pressure, {vol.Required("level"): level}),
        SERVICE_FLUSH: (async_handle_flush, {}),
        SERVICE_STOP_ALL: (async_handle_stop_all, {}),
        SERVICE_SET_LIGHT_COLOR: (
            async_handle_set_light_color,
            {
                vol.Required("red"): channel,
                vol.Required("green"): channel,
                vol.Required("blue"): channel,
            },
        ),
    }
    for service_name, (handler, fields) in services.items():
        hass.services.async_register(
            DOMAIN,
            service_name,
            handler,
            schema=vol.Schema({**SERVICE_BASE_SCHEMA, **fields}),
        )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Smart Toilet BLE from a config entry."""
    # Entries created before the unique id was introduced: adopt the MAC address.
    if entry.unique_id is None:
        hass.config_entries.async_update_entry(
            entry, unique_id=entry.data["mac_address"].upper()
        )

    coordinator = SmartToiletCoordinator(hass, entry)

    if coordinator.protocol == PROTOCOL_HEGII:
        coordinator.start_hegii_tasks(entry)
    else:
        hass.async_create_background_task(
            coordinator.async_connect(),
            f"smart_toilet_connect_{entry.entry_id}",
        )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its data is updated from the options flow."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_disconnect()
    return unload_ok


class SmartToiletCoordinator(DataUpdateCoordinator):
    """Coordinator for Smart Toilet BLE device."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=entry.data.get("name", "Smart Toilet"),
        )
        self._entry = entry
        self._mac_address = entry.data["mac_address"]
        self._device_name = entry.data.get("name", "Smart Toilet")

        self._model_id = entry.data.get("model", "dm_smart_toilet")
        self._model = get_model(self._model_id)
        self._commands = get_model_commands(self._model_id)
        self._protocol = self._model.protocol

        self._ble_device: BLEDevice | None = None
        self._client: BleakClient | None = None
        self._is_connected = False
        self._reconnect_task = None
        self._connection_lock = asyncio.Lock()
        self._command_lock = asyncio.Lock()
        self._write_char_uuid: str | None = None

        # DM internal state for piggybacked temperature and level parameters
        # Defaults match DM-Toilet app state: shuiwen=1 (34°C), fengwen=0 (off), zuowen=0 (off)
        self._dm_water_temp: int = 1
        self._dm_wind_temp: int = 0
        self._dm_seat_temp: int = 0
        self._dm_pressure: int = 0
        self._dm_position: int = 0

        # Last set values for sliders/sensors (we have no state feedback)
        self._last_values: dict[str, int] = {
            "water_temp": 1,
            "wind_temp": 0,
            "seat_temp": 0,
            "pressure": 0,
            "position": 0,
        }

        # Ambient light state (DM type 0x03)
        self._light_on: bool = False
        self._light_rgb: tuple[int, int, int] = (255, 255, 255)
        self._light_brightness: int = 255   # HA scale 0..255
        self._light_mode: str = "static"

        # Hegii real-time state and on-demand session management
        self._hegii_state = HegiiState()
        self._hegii_msg_id = 1
        self._hegii_last_ok: bool | None = None
        self._hegii_poll_interval = max(
            0, int(entry.data.get("poll_interval", HEGII_POLL_INTERVAL_DEFAULT))
        )
        self._hegii_poll_task: asyncio.Task | None = None
        self._hegii_init_task: asyncio.Task | None = None
        self._hegii_reply_events: dict[int, asyncio.Event] = {}
        self._hegii_session_aborted = False
        self._hegii_last_device_info: tuple[str | None, str | None] = (None, None)

    @property
    def hegii_state(self) -> HegiiState:
        return self._hegii_state

    @property
    def hegii_connection_status(self) -> str:
        if self._is_connected:
            return "Connected"
        if self._hegii_last_ok is True:
            return "Standby"
        return "Disconnected"

    @property
    def protocol(self) -> str:
        return self._protocol

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def model(self) -> Any:
        return self._model

    @property
    def commands(self) -> dict[str, Any]:
        return self._commands

    @property
    def is_connected(self) -> bool:
        return self._is_connected

    @property
    def mac_address(self) -> str:
        return self._mac_address

    @property
    def device_name(self) -> str:
        return self._device_name

    def _handle_disconnect(self, client: BleakClient) -> None:
        """Handle spontaneous BLE disconnect."""
        if self._protocol == PROTOCOL_HEGII:
            if client is not self._client:
                return
            _LOGGER.debug("Hegii BLE session closed for %s", self._mac_address)
            self._hegii_session_aborted = True
            self._is_connected = False
            self._client = None
            self._write_char_uuid = None
            for ev in list(self._hegii_reply_events.values()):
                ev.set()
            self.async_set_updated_data({})
            return
        if self._client is not None and client is not self._client:
            return
        _LOGGER.info("Spontaneous BLE disconnect from %s (%s)", self._model.name, self._mac_address)
        self._is_connected = False
        self._client = None
        self._write_char_uuid = None
        self.async_set_updated_data({})
        self._schedule_reconnect()

    async def async_connect(self) -> None:
        """Connect via bleak-retry-connector with disconnect callback."""
        async with self._connection_lock:
            if self._is_connected and self._client and self._client.is_connected:
                return

            # Clean up any stale client
            if self._client:
                try:
                    await self._client.disconnect()
                except Exception:
                    pass
                self._client = None

            self._ble_device = async_ble_device_from_address(
                self.hass, self._mac_address, connectable=True
            )

            if self._ble_device is None:
                _LOGGER.debug(
                    "BLE device %s not discovered yet, will retry in %ds",
                    self._mac_address,
                    RECONNECT_INTERVAL,
                )
                self._is_connected = False
                self._schedule_reconnect()
                return

            _LOGGER.debug(
                "Connecting to %s (model: %s, protocol: %s)",
                self._mac_address, self._model_id, self._protocol,
            )

            try:
                self._client = await establish_connection(
                    BleakClient,
                    self._ble_device,
                    self._mac_address,
                    disconnected_callback=self._handle_disconnect,
                    max_attempts=3,
                )
                self._is_connected = True
                self._write_char_uuid = self._find_write_char()
                _LOGGER.info(
                    "Connected to %s at %s (model: %s, protocol: %s)",
                    self._model.name, self._mac_address,
                    self._model_id, self._protocol,
                )
                self.async_set_updated_data({})

            except Exception as err:
                _LOGGER.warning(
                    "Failed to connect to toilet (will retry in %ds): %s",
                    RECONNECT_INTERVAL, err,
                )
                self._is_connected = False
                self._client = None
                self._write_char_uuid = None
                self._ble_device = None
                self._schedule_reconnect()

    def _find_write_char(self) -> str | None:
        """Find the writable characteristic, preferring documented UUIDs (ffe1 / ffa1)."""
        if not self._client:
            return None

        # Look specifically for ffe1 or ffa1 first (matching DM app ble/robot.js)
        fallback = None
        for service in self._client.services:
            for char in service.characteristics:
                props = char.properties
                if "write" not in props and "write-without-response" not in props:
                    continue
                char_uuid_lower = char.uuid.lower()
                for known_uuid in WRITE_CHAR_UUIDS:
                    if known_uuid.lower() in char_uuid_lower or known_uuid[:8].lower() in char_uuid_lower:
                        return char.uuid
                if fallback is None:
                    fallback = char.uuid
        return fallback

    def _schedule_reconnect(self) -> None:
        if self._reconnect_task is None or self._reconnect_task.done():
            self._reconnect_task = self.hass.loop.create_task(self._reconnect_loop())

    async def _reconnect_loop(self) -> None:
        while not self._is_connected:
            try:
                await asyncio.sleep(RECONNECT_INTERVAL)
                await self.async_connect()
                if self._is_connected:
                    _LOGGER.info("Reconnected to Smart Toilet")
                    return
            except Exception as err:
                _LOGGER.debug("Reconnect attempt failed: %s", err)

    async def async_disconnect(self) -> None:
        current = asyncio.current_task()
        tasks = [
            t
            for t in (self._reconnect_task, self._hegii_init_task, self._hegii_poll_task)
            if t is not None and t is not current
        ]
        self._reconnect_task = None
        self._hegii_init_task = None
        self._hegii_poll_task = None
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        client = self._client
        self._is_connected = False
        self._client = None
        self._write_char_uuid = None
        self._ble_device = None

        if client:
            try:
                await client.disconnect()
                _LOGGER.info("Disconnected from Smart Toilet")
            except Exception:
                pass
        self.async_set_updated_data({})

    # --------------------------------------------------------------
    # Hegii on-demand BLE session helpers (0x2E00/0x2E10/0x2E11)
    # --------------------------------------------------------------

    def start_hegii_tasks(self, entry: ConfigEntry) -> None:
        """Schedule entry-scoped initial refresh and optional polling."""
        if self._protocol != PROTOCOL_HEGII:
            return
        if self._hegii_init_task is None or self._hegii_init_task.done():
            self._hegii_init_task = entry.async_create_background_task(
                self.hass,
                self.async_refresh_hegii(),
                f"smart_toilet_hegii_init_{entry.entry_id}",
            )
        if self._hegii_poll_interval > 0 and (
            self._hegii_poll_task is None or self._hegii_poll_task.done()
        ):
            self._hegii_poll_task = entry.async_create_background_task(
                self.hass,
                self._hegii_poll_loop(),
                f"smart_toilet_hegii_poll_{entry.entry_id}",
            )

    async def _hegii_poll_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self._hegii_poll_interval)
                await self.async_refresh_hegii()
        except asyncio.CancelledError:
            return

    def _update_hegii_device_registry(self) -> None:
        """Persist dynamically detected Hegii model and firmware to HA Device Registry."""
        model_label = self._hegii_state.model_label
        sw_version = self._hegii_state.sw_version
        current = (model_label, sw_version)
        if current == (None, None) or current == self._hegii_last_device_info:
            return
        try:
            dev_reg = dr.async_get(self.hass)
            device = dev_reg.async_get_device(identifiers={(DOMAIN, self._mac_address)})
            if device is None:
                return
            kwargs: dict[str, Any] = {}
            if model_label:
                kwargs["model"] = model_label
            if sw_version:
                kwargs["sw_version"] = sw_version
            if kwargs:
                dev_reg.async_update_device(device.id, **kwargs)
                self._hegii_last_device_info = current
        except Exception as err:
            _LOGGER.debug("Could not update Hegii device registry entry: %s", err)

    def _next_hegii_msg_id(self) -> int:
        msg_id = self._hegii_msg_id
        self._hegii_msg_id = (msg_id % 255) + 1
        return msg_id

    def _handle_hegii_notify(self, _characteristic: Any, data: bytearray) -> None:
        frame = parse_hegii_frame(data)
        if frame is None:
            _LOGGER.debug("Ignoring invalid Hegii notify frame: %s", bytes(data).hex())
            return
        updated = apply_hegii_frame(self._hegii_state, frame)
        _LOGGER.debug(
            "Hegii notify cmd=0x%02X sub=0x%02X len=%d updated=%s",
            frame.cmd, frame.sub, len(frame.body), updated,
        )
        if updated and frame.sub == HEGII_SUB_VERSION:
            self._update_hegii_device_registry()
        if frame.cmd == HEGII_CMD_SYSTEM:
            ev = self._hegii_reply_events.get(frame.sub)
            if ev is not None:
                ev.set()

    def _find_hegii_chars(self, client: BleakClient) -> tuple[str | None, bool, str | None]:
        write_uuid: str | None = None
        use_response = False
        notify_uuid: str | None = None
        for service in client.services:
            for char in service.characteristics:
                cuuid = char.uuid.lower()
                if cuuid == HEGII_WRITE_UUID.lower():
                    write_uuid = char.uuid
                    use_response = (
                        "write" in char.properties
                        and "write-without-response" not in char.properties
                    )
                elif cuuid == HEGII_NOTIFY_UUID.lower():
                    notify_uuid = char.uuid
        return write_uuid, use_response, notify_uuid

    async def _hegii_open_session(self) -> tuple[BleakClient, str, bool, str | None] | None:
        """Open a temporary Hegii BLE session (caller MUST hold _command_lock)."""
        ble_device = async_ble_device_from_address(
            self.hass, self._mac_address, connectable=True
        )
        if ble_device is None:
            _LOGGER.debug("Hegii BLE device %s not discovered yet", self._mac_address)
            return None

        self._hegii_session_aborted = False
        client = await establish_connection(
            BleakClient,
            ble_device,
            self._mac_address,
            disconnected_callback=self._handle_disconnect,
            max_attempts=3,
            timeout=HEGII_CONNECT_TIMEOUT,
        )
        write_uuid, use_resp, notify_uuid = self._find_hegii_chars(client)
        if not write_uuid:
            try:
                await client.disconnect()
            except Exception:
                pass
            _LOGGER.error("Hegii write characteristic %s not found", HEGII_WRITE_UUID)
            return None

        if notify_uuid:
            try:
                await client.start_notify(notify_uuid, self._handle_hegii_notify)
            except BaseException:
                try:
                    await client.disconnect()
                except Exception:
                    pass
                self._client = None
                self._is_connected = False
                self._write_char_uuid = None
                raise

        if not client.is_connected:
            self._client = None
            self._is_connected = False
            self._write_char_uuid = None
            return None

        self._client = client
        self._is_connected = True
        self._write_char_uuid = write_uuid
        self.async_set_updated_data({})
        return client, write_uuid, use_resp, notify_uuid

    async def _hegii_close_session(
        self, client: BleakClient, notify_uuid: str | None
    ) -> None:
        """Close a temporary Hegii BLE session cleanly."""
        if notify_uuid and client.is_connected:
            try:
                await client.stop_notify(notify_uuid)
            except Exception:
                pass
        try:
            if client.is_connected:
                await client.disconnect()
        except Exception:
            pass
        if self._client is client:
            self._client = None
            self._is_connected = False
            self._write_char_uuid = None

    async def _hegii_query_sub(
        self,
        client: BleakClient,
        write_uuid: str,
        use_resp: bool,
        sub: int,
        timeout: float = HEGII_QUERY_WAIT_TIMEOUT,
    ) -> bool:
        if self._hegii_session_aborted or not client.is_connected:
            return False
        ev = asyncio.Event()
        self._hegii_reply_events[sub] = ev
        try:
            frame = build_hegii_frame(HEGII_CMD_SYSTEM, sub, msg_id=self._next_hegii_msg_id())
            await client.write_gatt_char(write_uuid, frame, response=use_resp)
            _LOGGER.debug("Hegii query sent (0xA6 0x%02X): %s", sub, frame.hex())
            await asyncio.wait_for(ev.wait(), timeout=timeout)
            return not self._hegii_session_aborted and client.is_connected
        except asyncio.TimeoutError:
            _LOGGER.debug("Hegii query timed out for 0xA6 0x%02X", sub)
            return False
        finally:
            if self._hegii_reply_events.get(sub) is ev:
                self._hegii_reply_events.pop(sub, None)

    async def async_refresh_hegii(
        self, subs: tuple[int, ...] = HEGII_QUERY_SEQUENCE
    ) -> bool:
        """Connect on-demand, query Hegii state frames, and disconnect."""
        if self._protocol != PROTOCOL_HEGII:
            return False
        async with self._command_lock:
            session = None
            got_reply = False
            want_ver = HEGII_SUB_VERSION in subs
            # Register version event BEFORE opening session/start_notify so an
            # immediate auto-pushed 0xA6 0x07 frame on CCCD subscribe is never missed.
            ver_ev = asyncio.Event() if want_ver else None
            if ver_ev is not None:
                self._hegii_reply_events[HEGII_SUB_VERSION] = ver_ev
            try:
                session = await self._hegii_open_session()
                if session is None:
                    self._hegii_last_ok = False
                    self.async_set_updated_data({})
                    return False
                client, write_uuid, use_resp, notify_uuid = session

                auto_got_ver = False
                if ver_ev is not None and notify_uuid:
                    try:
                        await asyncio.wait_for(ver_ev.wait(), timeout=0.6)
                        if not self._hegii_session_aborted and client.is_connected:
                            got_reply = True
                            auto_got_ver = True
                    except asyncio.TimeoutError:
                        auto_got_ver = False
                if ver_ev is not None and self._hegii_reply_events.get(HEGII_SUB_VERSION) is ver_ev:
                    self._hegii_reply_events.pop(HEGII_SUB_VERSION, None)

                for sub in subs:
                    if self._hegii_session_aborted or not client.is_connected:
                        break
                    if sub == HEGII_SUB_VERSION and auto_got_ver:
                        continue
                    if notify_uuid:
                        if await self._hegii_query_sub(client, write_uuid, use_resp, sub):
                            got_reply = True
                    else:
                        frame = build_hegii_frame(
                            HEGII_CMD_SYSTEM, sub, msg_id=self._next_hegii_msg_id()
                        )
                        await client.write_gatt_char(write_uuid, frame, response=use_resp)
                    await asyncio.sleep(0.15)

                self._hegii_last_ok = got_reply if notify_uuid else True
                return self._hegii_last_ok
            except Exception as err:
                _LOGGER.warning("Hegii refresh failed for %s: %s", self._mac_address, err)
                self._hegii_last_ok = False
                return False
            finally:
                if ver_ev is not None and self._hegii_reply_events.get(HEGII_SUB_VERSION) is ver_ev:
                    self._hegii_reply_events.pop(HEGII_SUB_VERSION, None)
                if session is not None:
                    await self._hegii_close_session(session[0], session[3])
                self.async_set_updated_data({})

    async def _send_hegii_command(self, function: int, param1: int | None) -> bool:
        if function == -1:
            return await self.async_refresh_hegii()

        if param1 is None:
            if function in _HEGII_WASH_CMDS:
                val = max(1, min(5, int(self._hegii_state.levels.get("pressure", 3))))
            elif function == HEGII_CMD_BLOW_DRY:
                val = max(0, min(5, int(self._hegii_state.levels.get("wind_temp", 3))))
            else:
                val = 1
        else:
            val = int(param1)

        if not (0 <= function <= 0xFF and 0 <= val <= 0xFF):
            _LOGGER.error("Invalid Hegii command/value: cmd=%s val=%s", function, val)
            return False

        async with self._command_lock:
            session = None
            try:
                session = await self._hegii_open_session()
                if session is None:
                    self._hegii_last_ok = False
                    self.async_set_updated_data({})
                    return False
                client, write_uuid, use_resp, notify_uuid = session

                frame = build_hegii_frame(function, val, msg_id=self._next_hegii_msg_id())
                await client.write_gatt_char(write_uuid, frame, response=use_resp)
                _LOGGER.debug("Hegii command sent (0x%02X 0x%02X): %s", function, val, frame.hex())

                # Hegii does not emit an immediate ACK; poll the relevant block to verify.
                follow_sub: int | None = None
                if function in HEGII_AUTO_SET_CMDS:
                    follow_sub = HEGII_SUB_AUTO_SET
                elif function in HEGII_LEVEL_CMD_TO_KEY:
                    follow_sub = HEGII_SUB_LEVEL

                if follow_sub is not None and notify_uuid:
                    await asyncio.sleep(HEGII_POST_WRITE_DELAY)
                    await self._hegii_query_sub(client, write_uuid, use_resp, follow_sub)
                else:
                    await asyncio.sleep(0.2)

                self._hegii_last_ok = True
                return True
            except Exception as err:
                _LOGGER.warning("Hegii command 0x%02X failed for %s: %s", function, self._mac_address, err)
                self._hegii_last_ok = False
                return False
            finally:
                if session is not None:
                    await self._hegii_close_session(session[0], session[3])
                self.async_set_updated_data({})

    async def send_raw_command(self, command: bytes) -> bool:
        """Send a raw frame on the write characteristic with sequential locking."""
        if self._protocol == PROTOCOL_HEGII:
            async with self._command_lock:
                session = None
                try:
                    session = await self._hegii_open_session()
                    if session is None:
                        self._hegii_last_ok = False
                        return False
                    client, write_uuid, use_resp, _notify_uuid = session
                    await client.write_gatt_char(write_uuid, command, response=use_resp)
                    _LOGGER.debug("Hegii raw command sent: %s", command.hex())
                    await asyncio.sleep(0.2)
                    self._hegii_last_ok = True
                    return True
                except Exception as err:
                    _LOGGER.warning("Failed to send Hegii raw command: %s", err)
                    self._hegii_last_ok = False
                    return False
                finally:
                    if session is not None:
                        await self._hegii_close_session(session[0], session[3])
                    self.async_set_updated_data({})

        async with self._command_lock:
            if not self._is_connected or not self._client or not self._client.is_connected:
                _LOGGER.debug("Not connected, attempting to connect before sending command")
                await self.async_connect()
                if not self._is_connected or not self._client or not self._client.is_connected:
                    _LOGGER.warning("Cannot send command: BLE connection failed")
                    return False

            if not self._write_char_uuid:
                self._write_char_uuid = self._find_write_char()
                if not self._write_char_uuid:
                    _LOGGER.error("Client or write characteristic not available")
                    return False

            try:
                await self._client.write_gatt_char(
                    self._write_char_uuid, command, response=False
                )
                _LOGGER.debug("Command sent: %s", command.hex())
                # Small pacing delay matching the toilet MCU buffer processing window
                await asyncio.sleep(0.15)
                return True
            except Exception as err:
                _LOGGER.error("Failed to send command: %s", err)
                self._is_connected = False
                self._client = None
                self._write_char_uuid = None
                self._schedule_reconnect()
                return False

    async def send_toilet_command(
        self,
        function: int,
        param1: int | None = None,
        param2: int | None = None,
        param3: int | None = None,
    ) -> bool:
        """Send a toilet command (type 0x02 for DM, byte1=function for SKS, 0xAA frame for Hegii)."""
        if self._protocol == PROTOCOL_HEGII:
            return await self._send_hegii_command(function, param1)

        if self._protocol == PROTOCOL_SKS:
            p1 = param1 if param1 is not None else 0
            p2 = param2 if param2 is not None else 0
            command = build_sks_command(function, [p1, p2])
            if function in SKS_SLIDER_FUNCTION_TO_KEY:
                self._last_values[SKS_SLIDER_FUNCTION_TO_KEY[function]] = p1
                self.async_set_updated_data({})
        else:
            # DM Protocol: exact behavior reverse-engineered from DM Toilet Control app
            # (ble/manager.js sendCommand)
            if function == DM_FUNC_WATER_PRESSURE:
                if param1 is not None:
                    self._dm_pressure = int(param1)
                p1, p2, p3 = self._dm_pressure, 0, 0
                self._last_values["pressure"] = self._dm_pressure
            elif function == DM_FUNC_POSITION:
                if param1 is not None:
                    self._dm_position = int(param1)
                p1, p2, p3 = self._dm_position, 0, 0
                self._last_values["position"] = self._dm_position
            else:
                # Update temperature if this command is one of the temp sliders
                if function == DM_FUNC_WATER_TEMP and param1 is not None:
                    self._dm_water_temp = int(param1)
                    self._last_values["water_temp"] = self._dm_water_temp
                elif function == DM_FUNC_WIND_TEMP and param1 is not None:
                    self._dm_wind_temp = int(param1)
                    self._last_values["wind_temp"] = self._dm_wind_temp
                elif function == DM_FUNC_SEAT_TEMP and param1 is not None:
                    self._dm_seat_temp = int(param1)
                    self._last_values["seat_temp"] = self._dm_seat_temp

                # All other commands (buttons, toggles, flush, etc.) piggyback current temperatures
                p1 = self._dm_water_temp
                p2 = self._dm_wind_temp
                p3 = self._dm_seat_temp

            command = build_dm_command(DM_TYPE_TOILET, function, p1, p2, p3)
            self.async_set_updated_data({})

        return await self.send_raw_command(command)

    # --------------------------------------------------------------
    # Ambient light (DM type 0x03)
    # --------------------------------------------------------------
    # L'app DM officielle envoie une seule trame contenant TOUT :
    #   [0xAA, 0x08, 0x03, mode | 0x80(if on), R*lightness/100, G*lightness/100, B*lightness/100, sum]
    # Donc on regroupe : un seul write par changement.

    async def _push_ambient_light(self) -> bool:
        if self._protocol != PROTOCOL_DM:
            return False

        mode_byte = LIGHT_MODES.get(self._light_mode, 0)
        if self._light_on:
            mode_byte |= DM_LIGHT_ON_BIT
        else:
            mode_byte = 0  # OFF: on n'allume aucun bit

        # HA brightness 0..255 → device lightness 0..100
        lightness_pct = round(self._light_brightness * 100 / 255)
        lightness_pct = max(0, min(100, lightness_pct))
        scale = lightness_pct / 100.0

        r = int(self._light_rgb[0] * scale)
        g = int(self._light_rgb[1] * scale)
        b = int(self._light_rgb[2] * scale)

        command = build_dm_command(DM_TYPE_LIGHT, mode_byte, r, g, b)
        success = await self.send_raw_command(command)
        if success:
            self.async_set_updated_data({})
        return success

    async def turn_light_on(
        self,
        rgb: tuple[int, int, int] | None = None,
        brightness: int | None = None,
    ) -> bool:
        self._light_on = True
        if rgb is not None:
            self._light_rgb = rgb
        if brightness is not None:
            self._light_brightness = brightness
        return await self._push_ambient_light()

    async def turn_light_off(self) -> bool:
        self._light_on = False
        return await self._push_ambient_light()

    async def set_light_rgb(self, rgb: tuple[int, int, int]) -> bool:
        self._light_rgb = rgb
        return await self._push_ambient_light()

    async def set_light_mode(self, mode: str) -> bool:
        if mode not in LIGHT_MODES:
            return False
        self._light_mode = mode
        return await self._push_ambient_light()
