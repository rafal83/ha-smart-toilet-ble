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
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType
from homeassistant.components.bluetooth import async_ble_device_from_address
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    COMMAND_TIMEOUT,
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
    get_model_number_definitions,
)
from .hegii import (
    HEGII_CMD_BLOW_DRY,
    HEGII_CMD_BUTT_WASH,
    HEGII_CMD_COMFORT_WASH,
    HEGII_CMD_POWER_WASH,
    HEGII_CMD_STOP,
    HEGII_CMD_WATER_PRESSURE,
    HEGII_CMD_WOMEN_WASH,
    HEGII_LEVEL_CMD_TO_KEY,
    HEGII_MANDATORY_SUBS,
    HEGII_NOTIFY_UUID,
    HEGII_QUERY_SEQUENCE,
    HEGII_SUB_AUTO_SET,
    HEGII_SUB_LEVEL,
    HEGII_SUB_VERSION,
    HEGII_SWITCH_CMD_BITS,
    HegiiCommandOutcome,
    HegiiCommandResult,
    HegiiState,
    build_hegii_frame,
    clear_hegii_sub,
    clear_hegii_volatile_state,
)
from .hegii_session import HegiiSession, HegiiSessionManager, safe_is_connected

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

# Command scheduling priorities (lower number runs first).
PRIORITY_STOP = 0
PRIORITY_MANUAL = 1
PRIORITY_POLL = 2


class _PriorityLockContext:
    """Async context manager returned by :meth:`_PriorityLock.priority`."""

    __slots__ = ("_lock", "_priority")

    def __init__(self, lock: _PriorityLock, priority: int) -> None:
        self._lock = lock
        self._priority = priority

    async def __aenter__(self) -> _PriorityLock:
        await self._lock.acquire(self._priority)
        return self._lock

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self._lock.release()
        return False


class _PriorityLock:
    """Small asyncio priority lock with FIFO ordering per priority level.

    Default acquisition uses normal (PRIORITY_MANUAL) priority so it remains a
    drop-in replacement for asyncio.Lock in DM/SKS paths and existing tests.
    """

    def __init__(self) -> None:
        self._locked = False
        self._waiters: list[tuple[int, int, asyncio.Future[None]]] = []
        self._seq = 0

    def locked(self) -> bool:
        return self._locked

    async def acquire(self, priority: int = PRIORITY_MANUAL) -> bool:
        if not self._locked and not self._waiters:
            self._locked = True
            return True
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[None] = loop.create_future()
        waiter = (priority, self._seq, fut)
        self._seq += 1
        self._waiters.append(waiter)
        self._waiters.sort(key=lambda item: (item[0], item[1]))
        try:
            await fut
        except BaseException:
            try:
                self._waiters.remove(waiter)
            except ValueError:
                pass
            if fut.done() and not fut.cancelled():
                # Ownership was handed to us just as we were cancelled; pass
                # it on so other waiters are not starved.
                self._wake_next()
            raise
        try:
            self._waiters.remove(waiter)
        except ValueError:
            pass
        self._locked = True
        return True

    def release(self) -> None:
        if not self._locked:
            raise RuntimeError("Lock is not acquired.")
        self._locked = False
        self._wake_next()

    def _wake_next(self) -> None:
        while self._waiters:
            _priority, _seq, fut = self._waiters.pop(0)
            if fut.done():
                continue
            self._locked = True
            fut.set_result(None)
            return
        self._locked = False

    async def __aenter__(self) -> _PriorityLock:
        await self.acquire(PRIORITY_MANUAL)
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.release()
        return False

    def priority(self, priority: int) -> _PriorityLockContext:
        return _PriorityLockContext(self, priority)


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


def _validate_service_level(
    coordinator: SmartToiletCoordinator, number_id: str, level: int
) -> None:
    """Validate service level against protocol-specific number bounds."""
    if coordinator.protocol not in (PROTOCOL_HEGII, PROTOCOL_SKS):
        return
    for num_def in get_model_number_definitions(coordinator.model_id):
        if num_def[0] == number_id:
            min_val, max_val = num_def[3], num_def[4]
            if not (min_val <= level <= max_val):
                raise ServiceValidationError(
                    f"{coordinator.model.name} {number_id} level must be between {min_val} and {max_val}"
                )
            return


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration services once, independently of config entries."""

    async def async_handle_send_command(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        command_name = call.data["command"]
        if command := coordinator.commands.get(command_name):
            ok = await coordinator.send_toilet_command(command.function, command.param)
            if coordinator.protocol == PROTOCOL_HEGII and not ok:
                raise HomeAssistantError(f"Failed to execute Hegii command: {command_name}")
        elif coordinator.protocol == PROTOCOL_HEGII:
            raise ServiceValidationError(
                f"Unknown command: {command_name} (model: {coordinator.model_id})"
            )
        else:
            _LOGGER.warning("Unknown command: %s (model: %s)", command_name, coordinator.model_id)

    async def async_handle_set_temperature(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        temp_type = call.data["type"]
        level = call.data["level"]
        if coordinator.protocol == PROTOCOL_HEGII:
            func_map = HEGII_TEMP_FUNCTIONS
        elif coordinator.protocol == PROTOCOL_SKS:
            func_map = SKS_TEMP_FUNCTIONS
        else:
            func_map = TEMP_FUNCTIONS
        if (function := func_map.get(temp_type)) is not None:
            _validate_service_level(coordinator, f"{temp_type}_temp", level)
            ok = await coordinator.send_toilet_command(function, level)
            if coordinator.protocol == PROTOCOL_HEGII and not ok:
                raise HomeAssistantError(f"Failed to set Hegii {temp_type} temperature to {level}")
        elif coordinator.protocol == PROTOCOL_HEGII:
            raise ServiceValidationError(f"Unknown temperature type: {temp_type}")
        else:
            _LOGGER.warning("Unknown temperature type: %s", temp_type)

    async def async_handle_set_pressure(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        level = call.data["level"]
        _validate_service_level(coordinator, "pressure", level)
        if coordinator.protocol == PROTOCOL_HEGII:
            ok = await coordinator.send_toilet_command(HEGII_CMD_WATER_PRESSURE, level)
            if not ok:
                raise HomeAssistantError(f"Failed to set Hegii water pressure to {level}")
        elif coordinator.protocol == PROTOCOL_SKS:
            await coordinator.send_toilet_command(13, level)
        else:
            await coordinator.send_toilet_command(PRESSURE_FUNCTION, level)

    async def async_handle_flush(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        if flush_cmd := coordinator.commands.get("flush"):
            ok = await coordinator.send_toilet_command(flush_cmd.function, flush_cmd.param)
            if coordinator.protocol == PROTOCOL_HEGII and not ok:
                raise HomeAssistantError("Failed to trigger Hegii flush")

    async def async_handle_stop_all(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call)
        if stop_cmd := coordinator.commands.get("stop"):
            ok = await coordinator.send_toilet_command(stop_cmd.function, stop_cmd.param)
            if coordinator.protocol == PROTOCOL_HEGII and not ok:
                raise HomeAssistantError("Failed to stop Hegii operation")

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
        coordinator._dm_init_task = entry.async_create_background_task(
            hass,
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
        self._command_lock = _PriorityLock()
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
        self._hegii_last_ok: bool | None = None
        self._hegii_poll_interval = max(
            0, int(entry.data.get("poll_interval", HEGII_POLL_INTERVAL_DEFAULT))
        )
        self._hegii_poll_task: asyncio.Task | None = None
        self._hegii_bg_poll_task: asyncio.Task[bool] | None = None
        self._hegii_manual_waiters = 0
        self._hegii_poll_preempted = False
        self._hegii_stop_epoch = 0
        self._hegii_pending_action_tasks: dict[asyncio.Task[bool], int] = {}
        self._hegii_last_command_result: HegiiCommandResult | None = None
        self._hegii_init_task: asyncio.Task | None = None
        self._hegii_last_device_info: tuple[str | None, str | None] = (None, None)
        self._shutting_down = False
        self._shutdown_task: asyncio.Task[None] | None = None
        self._dm_init_task: asyncio.Task[Any] | None = None
        self._active_tasks: set[asyncio.Task[Any]] = set()
        self._close_tasks: dict[int, asyncio.Task[bool]] = {}
        self._failed_clients: dict[int, BleakClient] = {}
        self._hegii_session_mgr = HegiiSessionManager(
            address=self._mac_address,
            state=self._hegii_state,
            establish_fn=lambda *args, **kwargs: establish_connection(*args, **kwargs),
            device_lookup=lambda addr: async_ble_device_from_address(
                self.hass, addr, connectable=True
            ),
            disconnect_client=self._disconnect_client_shielded,
            drain_and_retry=self._drain_and_retry_clients,
            is_shutting_down=lambda: self._shutting_down,
            get_current_client=lambda: self._client,
            on_session_opened=self._on_hegii_session_opened,
            on_version_updated=self._update_hegii_device_registry,
            notify_state=self._safe_notify,
            connect_timeout=lambda: HEGII_CONNECT_TIMEOUT,
            command_timeout=lambda: COMMAND_TIMEOUT,
            query_timeout=lambda: HEGII_QUERY_WAIT_TIMEOUT,
        )

    @property
    def hegii_state(self) -> HegiiState:
        return self._hegii_state

    @property
    def hegii_state_stale(self) -> bool:
        """True after a communication failure until the next good session."""
        return self._hegii_last_ok is False

    @property
    def hegii_connection_status(self) -> str:
        """Report steady link health without transient short-session churn."""
        if self._hegii_last_ok is True:
            return "Standby"
        return "Disconnected"

    @property
    def last_hegii_command_result(self) -> HegiiCommandResult | None:
        """Return the outcome of the most recent Hegii command/raw write."""
        return self._hegii_last_command_result

    def _mark_hegii_comm_failed(self) -> None:
        """Invalidate cached Hegii state after a communication failure."""
        self._hegii_last_ok = False
        clear_hegii_volatile_state(self._hegii_state)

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

    def _safe_notify(self) -> None:
        """Publish state updates without letting listener exceptions block cleanup."""
        try:
            self.async_set_updated_data({})
        except Exception as err:
            _LOGGER.warning(
                "Listener error during state update for %s: %s",
                self._mac_address,
                err,
            )

    def _on_hegii_session_opened(self, client: BleakClient, write_uuid: str) -> None:
        self._client = client
        self._is_connected = True
        self._write_char_uuid = write_uuid
        self.async_set_updated_data({})

    def _handle_disconnect(
        self, client: BleakClient, session_id: int | None = None
    ) -> None:
        """Handle spontaneous BLE disconnect."""
        if self._protocol == PROTOCOL_HEGII:
            if not self._hegii_session_mgr.handle_disconnect(
                client, session_id=session_id
            ):
                return
            self._is_connected = False
            self._client = None
            self._write_char_uuid = None
            self._safe_notify()
            return
        if self._shutting_down or client is not self._client:
            return
        _LOGGER.info("Spontaneous BLE disconnect from %s (%s)", self._model.name, self._mac_address)
        self._is_connected = False
        self._client = None
        self._write_char_uuid = None
        self._safe_notify()
        self._schedule_reconnect()

    async def _run_owned_op(
        self, coro: Any, *, track_bg_poll: bool = False
    ) -> bool:
        """Run a BLE operation inside a coordinator-owned task.

        Shutdown cancels only coordinator-owned tasks so external HA service
        callers are never cancelled (preventing deadlocks in caller finally blocks).
        """
        if self._shutting_down:
            coro.close()
            return False
        # Deliver any pending caller cancellation before scheduling the owned op
        # (historical already-caught cancellations do not raise on sleep(0)).
        try:
            await asyncio.sleep(0)
        except BaseException:
            coro.close()
            raise
        if self._shutting_down or (
            track_bg_poll and self._hegii_manual_waiters > 0
        ):
            coro.close()
            return False
        caller = asyncio.current_task()
        initial_cancelling = caller.cancelling() if caller is not None else 0
        task = asyncio.create_task(coro)
        if track_bg_poll and not task.done():
            self._hegii_bg_poll_task = task

            def _clear_bg_poll(done_task: asyncio.Task[bool]) -> None:
                if self._hegii_bg_poll_task is done_task:
                    self._hegii_bg_poll_task = None
                    self._hegii_poll_preempted = False

            task.add_done_callback(_clear_bg_poll)
        elif track_bg_poll:
            self._hegii_poll_preempted = False
        if not task.done():
            self._active_tasks.add(task)
            task.add_done_callback(self._active_tasks.discard)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            current_cancelling = caller.cancelling() if caller is not None else 0
            outer_cancelled = current_cancelling > initial_cancelling
            if outer_cancelled:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                raise
            # Only the owned task was cancelled (e.g. by coordinator shutdown);
            # keep caller alive and wait until the owned task has exited.
            await asyncio.gather(task, return_exceptions=True)
            return False

    async def _disconnect_client_shielded(self, client: BleakClient) -> bool:
        """Disconnect a client via a shared bounded shielded task per instance."""
        key = id(client)
        task = self._close_tasks.get(key)
        if task is None or task.done():
            async def _do_close() -> bool:
                ok = True
                cleared = False
                try:
                    if safe_is_connected(client) is not False:
                        await asyncio.wait_for(
                            client.disconnect(), timeout=COMMAND_TIMEOUT
                        )
                except asyncio.TimeoutError:
                    ok = False
                    _LOGGER.warning(
                        "Timed out disconnecting BLE client after %.1fs",
                        COMMAND_TIMEOUT,
                    )
                except asyncio.CancelledError:
                    ok = False
                    _LOGGER.warning("BLE client disconnect was cancelled")
                except Exception as err:
                    ok = False
                    _LOGGER.warning("Failed to disconnect BLE client cleanly: %s", err)
                finally:
                    if safe_is_connected(client) is not False:
                        ok = False
                    if self._client is client:
                        cleared = True
                        self._client = None
                        self._is_connected = False
                        self._write_char_uuid = None
                        self._hegii_session_mgr.active_session_id = None
                    if ok:
                        self._failed_clients.pop(key, None)
                    else:
                        self._failed_clients[key] = client
                        if self._protocol == PROTOCOL_HEGII:
                            self._mark_hegii_comm_failed()
                    if cleared or not ok:
                        self._safe_notify()
                return ok

            task = asyncio.create_task(_do_close())
            self._close_tasks[key] = task

            def _remove_close_task(done_task: asyncio.Task[bool], k: int = key) -> None:
                if self._close_tasks.get(k) is done_task:
                    self._close_tasks.pop(k, None)

            task.add_done_callback(_remove_close_task)
            if task.done():
                _remove_close_task(task)

        return bool(await asyncio.shield(task))

    async def _drain_close_tasks(self) -> bool:
        """Wait for all in-flight close tasks and drop completed entries."""
        all_ok = True
        while True:
            pending: list[asyncio.Task[bool]] = []
            for key, task in list(self._close_tasks.items()):
                if task.done():
                    if self._close_tasks.get(key) is task:
                        self._close_tasks.pop(key, None)
                    if task.cancelled() or task.exception() is not None or not task.result():
                        all_ok = False
                else:
                    pending.append(task)
            if not pending:
                break
            results = await asyncio.gather(
                *(asyncio.shield(t) for t in pending),
                return_exceptions=True,
            )
            for res in results:
                if isinstance(res, BaseException) or res is not True:
                    all_ok = False
        return all_ok

    async def _drain_and_retry_clients(
        self, skip_ids: set[int] | None = None
    ) -> bool:
        """Drain pending close tasks and retry any previously failed live clients.

        Returns True when the final cleanup state has no pending or failed live
        clients (excluding IDs listed in ``skip_ids``).
        """
        initial_ok = await self._drain_close_tasks()
        if not initial_ok:
            _LOGGER.debug(
                "Initial BLE disconnect drain reported failure; retrying failed clients"
            )
        retry_ok = True
        for key, failed_client in list(self._failed_clients.items()):
            if skip_ids and key in skip_ids:
                continue
            if not await self._disconnect_client_shielded(failed_client):
                retry_ok = False
        final_drain_ok = await self._drain_close_tasks()
        remaining = [
            k for k in self._failed_clients if not skip_ids or k not in skip_ids
        ]
        return retry_ok and final_drain_ok and not remaining

    async def async_connect(self) -> None:
        """Connect via bleak-retry-connector with disconnect callback."""
        if self._shutting_down:
            return
        async with self._connection_lock:
            if self._shutting_down:
                return
            if self._is_connected and self._client and self._client.is_connected:
                return

            # Clean up any stale client and drain/retry failed clients before connecting
            stale_ok = True
            stale_id: int | None = None
            if self._client:
                stale = self._client
                stale_id = id(stale)
                self._client = None
                stale_ok = await self._disconnect_client_shielded(stale)

            drain_ok = await self._drain_and_retry_clients(
                skip_ids={stale_id} if stale_id is not None else None
            )
            if self._shutting_down:
                return
            if not stale_ok or not drain_ok:
                _LOGGER.warning(
                    "Delaying BLE connect for %s: previous BLE client still connected",
                    self._mac_address,
                )
                self._is_connected = False
                self._schedule_reconnect()
                return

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

            client: BleakClient | None = None
            try:
                client = await establish_connection(
                    BleakClient,
                    self._ble_device,
                    self._mac_address,
                    disconnected_callback=self._handle_disconnect,
                    max_attempts=3,
                )
                if self._shutting_down:
                    await self._disconnect_client_shielded(client)
                    return
                self._client = client
                self._write_char_uuid = self._find_write_char()
                if self._shutting_down:
                    await self._disconnect_client_shielded(client)
                    return
                self._is_connected = True
                _LOGGER.info(
                    "Connected to %s at %s (model: %s, protocol: %s)",
                    self._model.name, self._mac_address,
                    self._model_id, self._protocol,
                )
                self._safe_notify()

            except Exception as err:
                if client is not None:
                    await self._disconnect_client_shielded(client)
                if self._shutting_down:
                    return
                _LOGGER.warning(
                    "Failed to connect to toilet (will retry in %ds): %s",
                    RECONNECT_INTERVAL, err,
                )
                self._is_connected = False
                if self._client is client:
                    self._client = None
                self._write_char_uuid = None
                self._ble_device = None
                self._schedule_reconnect()
            except BaseException:
                if client is not None:
                    await self._disconnect_client_shielded(client)
                raise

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
        if self._shutting_down:
            return
        if self._reconnect_task is None or self._reconnect_task.done():
            self._reconnect_task = self.hass.loop.create_task(self._reconnect_loop())

    async def _reconnect_loop(self) -> None:
        while not self._is_connected and not self._shutting_down:
            try:
                await asyncio.sleep(RECONNECT_INTERVAL)
                if self._shutting_down:
                    return
                await self.async_connect()
                if self._is_connected:
                    _LOGGER.info("Reconnected to Smart Toilet")
                    return
            except asyncio.CancelledError:
                return
            except Exception as err:
                _LOGGER.debug("Reconnect attempt failed: %s", err)

    async def _perform_shutdown(self) -> None:
        current = asyncio.current_task()
        tracked = [
            self._dm_init_task,
            self._reconnect_task,
            self._hegii_init_task,
            self._hegii_poll_task,
            *list(self._active_tasks),
        ]
        tasks = list({t for t in tracked if t is not None and t is not current})
        self._dm_init_task = None
        self._reconnect_task = None
        self._hegii_init_task = None
        self._hegii_poll_task = None
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        # Wait for any in-flight shielded disconnect tasks started by cancelled ops.
        await self._drain_close_tasks()

        async with self._command_lock:
            client = self._client
            self._is_connected = False
            self._client = None
            self._write_char_uuid = None
            self._hegii_session_mgr.active_session_id = None
            self._ble_device = None

            already_failed_ids = set(self._failed_clients.keys())
            attempted_ids: set[int] = set()
            if client:
                key = id(client)
                ok = await self._disconnect_client_shielded(client)
                if ok or key in already_failed_ids:
                    attempted_ids.add(key)
                _LOGGER.info("Disconnected from Smart Toilet")
            await self._drain_and_retry_clients(skip_ids=attempted_ids)

        self._safe_notify()

    async def async_disconnect(self) -> None:
        self._shutting_down = True
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.create_task(self._perform_shutdown())
        await asyncio.shield(self._shutdown_task)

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
            while not self._shutting_down:
                await asyncio.sleep(self._hegii_poll_interval)
                if self._shutting_down:
                    return
                if self._hegii_manual_waiters > 0:
                    continue
                await self.async_refresh_hegii(is_background_poll=True)
        except asyncio.CancelledError:
            return

    def _preempt_hegii_background_poll(self) -> None:
        """Cancel any in-flight background poll so a manual command can run."""
        task = self._hegii_bg_poll_task
        if task is not None and not task.done():
            self._hegii_poll_preempted = True
            task.cancel()

    async def _run_hegii_manual_op(self, coro: Any) -> bool:
        """Run a manual Hegii operation with background-poll preemption."""
        self._hegii_manual_waiters += 1
        self._preempt_hegii_background_poll()
        try:
            return await self._run_owned_op(coro)
        finally:
            self._hegii_manual_waiters -= 1

    def _update_hegii_device_registry(self) -> None:
        """Persist dynamically detected Hegii model and firmware to HA Device Registry."""
        model_label = self._hegii_state.model_label
        sw_version = self._hegii_state.sw_version
        current = (model_label, sw_version)
        if current == (None, None) or current == self._hegii_last_device_info:
            return
        try:
            dev_reg = dr.async_get(self.hass)
            if hasattr(dev_reg, "async_get_device_by_identifier"):
                device = dev_reg.async_get_device_by_identifier(
                    (DOMAIN, self._mac_address), self._entry.entry_id
                )
            else:
                device = dev_reg.async_get_device(
                    identifiers={(DOMAIN, self._mac_address)}
                )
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

    async def async_refresh_hegii(
        self,
        subs: tuple[int, ...] = HEGII_QUERY_SEQUENCE,
        *,
        is_background_poll: bool = False,
    ) -> bool:
        """Connect on-demand, query Hegii state frames, and disconnect."""
        if self._protocol != PROTOCOL_HEGII or self._shutting_down:
            return False
        if not is_background_poll:
            return await self._run_hegii_manual_op(
                self._async_refresh_hegii_impl(subs, is_background_poll=False)
            )
        self._hegii_poll_preempted = False
        return await self._run_owned_op(
            self._async_refresh_hegii_impl(subs, is_background_poll=True),
            track_bg_poll=True,
        )

    async def _async_refresh_hegii_impl(
        self,
        subs: tuple[int, ...],
        *,
        is_background_poll: bool = False,
    ) -> bool:
        priority = PRIORITY_POLL if is_background_poll else PRIORITY_MANUAL
        try:
            async with self._command_lock.priority(priority):
                if self._shutting_down:
                    return False
                required_subs = (set(subs) & HEGII_MANDATORY_SUBS) or set(subs)
                session_ref: HegiiSession | None = None
                ok = False
                succeeded: set[int] = set()
                want_ver = HEGII_SUB_VERSION in subs
                # Register version event BEFORE opening session/start_notify so an
                # immediate auto-pushed 0xA6 0x07 frame on CCCD subscribe is never missed.
                ver_ev = asyncio.Event() if want_ver else None
                if ver_ev is not None:
                    self._hegii_session_mgr.reply_events[HEGII_SUB_VERSION] = ver_ev
                try:
                    async with self._hegii_session_mgr.open_session(
                        self._handle_disconnect,
                        max_attempts=1 if is_background_poll else 3,
                    ) as session:
                        session_ref = session
                        if session is None:
                            self._mark_hegii_comm_failed()
                        elif not session.notify_uuid:
                            _LOGGER.error(
                                "Hegii notify characteristic %s not found",
                                HEGII_NOTIFY_UUID,
                            )
                            self._mark_hegii_comm_failed()
                        else:
                            auto_got_ver = False
                            if ver_ev is not None:
                                try:
                                    await asyncio.wait_for(ver_ev.wait(), timeout=0.6)
                                    if session.is_active():
                                        succeeded.add(HEGII_SUB_VERSION)
                                        auto_got_ver = True
                                except asyncio.TimeoutError:
                                    auto_got_ver = False
                            if (
                                ver_ev is not None
                                and self._hegii_session_mgr.reply_events.get(HEGII_SUB_VERSION)
                                is ver_ev
                            ):
                                self._hegii_session_mgr.reply_events.pop(HEGII_SUB_VERSION, None)

                            for sub in subs:
                                if not session.is_active():
                                    break
                                if sub == HEGII_SUB_VERSION and auto_got_ver:
                                    continue
                                replied = await session.query_sub(sub)
                                if replied:
                                    succeeded.add(sub)
                                elif sub not in required_subs and session.is_active():
                                    # Optional/model-specific subcommand missing on this
                                    # model: drop stale cached fields and keep polling.
                                    clear_hegii_sub(self._hegii_state, sub)
                                    _LOGGER.debug(
                                        "Optional Hegii query 0xA6 0x%02X did not respond; "
                                        "continuing partial refresh",
                                        sub,
                                    )
                                await asyncio.sleep(0.15)

                            ok = session.is_active() and required_subs.issubset(succeeded)
                            if ok:
                                self._hegii_last_ok = True
                            else:
                                self._mark_hegii_comm_failed()
                except Exception as err:
                    _LOGGER.warning("Hegii refresh failed for %s: %s", self._mac_address, err)
                    ok = False
                    self._mark_hegii_comm_failed()
                finally:
                    if (
                        ver_ev is not None
                        and self._hegii_session_mgr.reply_events.get(HEGII_SUB_VERSION)
                        is ver_ev
                    ):
                        self._hegii_session_mgr.reply_events.pop(HEGII_SUB_VERSION, None)
                    preempted = is_background_poll and self._hegii_poll_preempted
                    if not preempted and session_ref is not None and not session_ref.close_ok:
                        ok = False
                        self._mark_hegii_comm_failed()
                    self._safe_notify()
                return ok
        except asyncio.CancelledError:
            if is_background_poll and self._hegii_poll_preempted:
                return False
            raise

    @staticmethod
    def _is_hegii_action_command(function: int) -> bool:
        """Return True for Hegii action commands that Stop should supersede."""
        return (
            function != HEGII_CMD_STOP
            and function not in HEGII_SWITCH_CMD_BITS
            and function not in HEGII_LEVEL_CMD_TO_KEY
        )

    def _invalidate_pending_hegii_actions(self) -> None:
        """Advance the Stop epoch and cancel queued action tasks submitted earlier."""
        self._hegii_stop_epoch += 1
        epoch = self._hegii_stop_epoch
        for task, submitted_epoch in list(self._hegii_pending_action_tasks.items()):
            if submitted_epoch < epoch and not task.done():
                task.cancel()

    async def _send_hegii_command(self, function: int, param1: int | None) -> bool:
        if function == -1:
            return await self.async_refresh_hegii()
        if self._shutting_down:
            return False
        # Capture submission order synchronously before any await so Stop
        # deterministically supersedes older pending actions while allowing
        # commands submitted after Stop to run.
        if function == HEGII_CMD_STOP:
            self._invalidate_pending_hegii_actions()
        submitted_epoch = self._hegii_stop_epoch
        return await self._run_hegii_manual_op(
            self._send_hegii_command_impl(
                function, param1, submitted_epoch=submitted_epoch
            )
        )

    @staticmethod
    def _validate_hegii_live_level(value: Any, min_val: int, max_val: int) -> int | None:
        if isinstance(value, int) and not isinstance(value, bool) and min_val <= value <= max_val:
            return value
        return None

    async def _send_hegii_command_impl(
        self,
        function: int,
        param1: int | None,
        *,
        submitted_epoch: int | None = None,
    ) -> bool:
        is_action = self._is_hegii_action_command(function)
        if submitted_epoch is None:
            submitted_epoch = self._hegii_stop_epoch
        if is_action and submitted_epoch < self._hegii_stop_epoch:
            _LOGGER.debug(
                "Skipping Hegii action 0x%02X superseded by Stop before queueing",
                function,
            )
            return False

        priority = PRIORITY_STOP if function == HEGII_CMD_STOP else PRIORITY_MANUAL
        current_task = asyncio.current_task()
        lock_ctx = self._command_lock.priority(priority)
        if is_action and current_task is not None:
            self._hegii_pending_action_tasks[current_task] = submitted_epoch
        try:
            await lock_ctx.__aenter__()
        finally:
            if is_action and current_task is not None:
                self._hegii_pending_action_tasks.pop(current_task, None)

        try:
            if self._shutting_down:
                self._hegii_last_command_result = HegiiCommandResult(
                    function,
                    HegiiCommandOutcome.FAILED,
                    False,
                    False,
                    "shutting_down",
                )
                return False
            if is_action and submitted_epoch < self._hegii_stop_epoch:
                _LOGGER.debug(
                    "Skipping Hegii action 0x%02X superseded by Stop",
                    function,
                )
                return False
            session_ref: HegiiSession | None = None
            transmitted = False
            superseded = False
            level_write_pending: str | None = None
            switch_bit_pending: int | None = None
            result: HegiiCommandResult | None = None
            try:
                async with self._hegii_session_mgr.open_session(
                    self._handle_disconnect
                ) as session:
                    session_ref = session
                    if session is None:
                        self._mark_hegii_comm_failed()
                        result = HegiiCommandResult(
                            function,
                            HegiiCommandOutcome.FAILED,
                            False,
                            False,
                            "connect_failed",
                        )
                    elif is_action and submitted_epoch < self._hegii_stop_epoch:
                        superseded = True
                        _LOGGER.debug(
                            "Aborting Hegii action 0x%02X after connect: superseded by Stop",
                            function,
                        )
                    else:
                        # Always re-query 0xA6 0x04 inside this session before implicit
                        # wash/dry actions and strictly validate live bounds.
                        val: int | None = None
                        precheck_reason: str | None = None
                        if param1 is None:
                            if function in _HEGII_WASH_CMDS:
                                if not session.notify_uuid or not await session.query_sub(
                                    HEGII_SUB_LEVEL
                                ):
                                    _LOGGER.warning(
                                        "Cannot run Hegii wash: live pressure read failed"
                                    )
                                    self._mark_hegii_comm_failed()
                                    precheck_reason = "live_level_unavailable"
                                else:
                                    raw_pressure = self._hegii_state.levels.get("pressure")
                                    val = self._validate_hegii_live_level(raw_pressure, 1, 5)
                                    if val is None:
                                        _LOGGER.warning(
                                            "Cannot run Hegii wash: invalid live pressure value %r",
                                            raw_pressure,
                                        )
                                        self._mark_hegii_comm_failed()
                                        precheck_reason = "invalid_live_level"
                            elif function == HEGII_CMD_BLOW_DRY:
                                if not session.notify_uuid or not await session.query_sub(
                                    HEGII_SUB_LEVEL
                                ):
                                    _LOGGER.warning(
                                        "Cannot run Hegii blow dry: live wind temp read failed"
                                    )
                                    self._mark_hegii_comm_failed()
                                    precheck_reason = "live_level_unavailable"
                                else:
                                    raw_wind = self._hegii_state.levels.get("wind_temp")
                                    val = self._validate_hegii_live_level(raw_wind, 0, 5)
                                    if val is None:
                                        _LOGGER.warning(
                                            "Cannot run Hegii blow dry: invalid live wind_temp value %r",
                                            raw_wind,
                                        )
                                        self._mark_hegii_comm_failed()
                                        precheck_reason = "invalid_live_level"
                            else:
                                val = 1
                        else:
                            val = int(param1)

                        if is_action and submitted_epoch < self._hegii_stop_epoch:
                            superseded = True
                            _LOGGER.debug(
                                "Aborting Hegii action 0x%02X before write: superseded by Stop",
                                function,
                            )
                        elif precheck_reason is not None:
                            result = HegiiCommandResult(
                                function,
                                HegiiCommandOutcome.FAILED,
                                False,
                                False,
                                precheck_reason,
                            )
                        elif val is not None:
                            if not (0 <= function <= 0xFF and 0 <= val <= 0xFF):
                                _LOGGER.error(
                                    "Invalid Hegii command/value: cmd=%s val=%s",
                                    function,
                                    val,
                                )
                                self._mark_hegii_comm_failed()
                                result = HegiiCommandResult(
                                    function,
                                    HegiiCommandOutcome.FAILED,
                                    False,
                                    False,
                                    "invalid_command",
                                )
                            else:
                                frame = build_hegii_frame(
                                    function,
                                    val,
                                    msg_id=self._hegii_session_mgr.next_msg_id(),
                                )
                                if function in HEGII_LEVEL_CMD_TO_KEY:
                                    level_write_pending = HEGII_LEVEL_CMD_TO_KEY[function]
                                elif function in HEGII_SWITCH_CMD_BITS:
                                    switch_bit_pending = HEGII_SWITCH_CMD_BITS[function]
                                await session.write_command(frame)
                                transmitted = True
                                _LOGGER.debug(
                                    "Hegii command sent (0x%02X 0x%02X): %s",
                                    function,
                                    val,
                                    frame.hex(),
                                )

                                if function in HEGII_SWITCH_CMD_BITS:
                                    bit_idx = HEGII_SWITCH_CMD_BITS[function]
                                    if not session.is_active():
                                        _LOGGER.warning(
                                            "Hegii disconnected during command 0x%02X",
                                            function,
                                        )
                                        self._mark_hegii_comm_failed()
                                        result = HegiiCommandResult(
                                            function,
                                            HegiiCommandOutcome.UNCONFIRMED,
                                            True,
                                            False,
                                            "session_inactive",
                                        )
                                    elif not session.notify_uuid:
                                        self._mark_hegii_comm_failed()
                                        result = HegiiCommandResult(
                                            function,
                                            HegiiCommandOutcome.UNCONFIRMED,
                                            True,
                                            False,
                                            "no_notify_char",
                                        )
                                    else:
                                        # Hegii does not emit an immediate ACK; poll and verify returned state.
                                        await asyncio.sleep(HEGII_POST_WRITE_DELAY)
                                        queried = await session.query_sub(HEGII_SUB_AUTO_SET)
                                        if queried:
                                            switch_bit_pending = None
                                        mask = self._hegii_state.auto_set_mask
                                        actual = ((mask >> bit_idx) & 1) if mask is not None else None
                                        expected = val & 1
                                        if queried and actual == expected:
                                            self._hegii_last_ok = True
                                            result = HegiiCommandResult(
                                                function,
                                                HegiiCommandOutcome.CONFIRMED,
                                                True,
                                                True,
                                                None,
                                            )
                                        elif queried:
                                            _LOGGER.warning(
                                                "Hegii switch 0x%02X write not confirmed (expected bit%d=%d, actual=%s)",
                                                function,
                                                bit_idx,
                                                expected,
                                                actual,
                                            )
                                            self._hegii_last_ok = True
                                            result = HegiiCommandResult(
                                                function,
                                                HegiiCommandOutcome.UNCONFIRMED,
                                                True,
                                                False,
                                                "state_mismatch",
                                            )
                                        else:
                                            _LOGGER.warning(
                                                "Hegii switch 0x%02X read-back failed",
                                                function,
                                            )
                                            self._mark_hegii_comm_failed()
                                            result = HegiiCommandResult(
                                                function,
                                                HegiiCommandOutcome.UNCONFIRMED,
                                                True,
                                                False,
                                                "readback_failed",
                                            )
                                elif function in HEGII_LEVEL_CMD_TO_KEY:
                                    key = HEGII_LEVEL_CMD_TO_KEY[function]
                                    if not session.is_active():
                                        _LOGGER.warning(
                                            "Hegii disconnected during command 0x%02X",
                                            function,
                                        )
                                        self._mark_hegii_comm_failed()
                                        result = HegiiCommandResult(
                                            function,
                                            HegiiCommandOutcome.UNCONFIRMED,
                                            True,
                                            False,
                                            "session_inactive",
                                        )
                                    elif not session.notify_uuid:
                                        self._mark_hegii_comm_failed()
                                        result = HegiiCommandResult(
                                            function,
                                            HegiiCommandOutcome.UNCONFIRMED,
                                            True,
                                            False,
                                            "no_notify_char",
                                        )
                                    else:
                                        await asyncio.sleep(HEGII_POST_WRITE_DELAY)
                                        queried = await session.query_sub(HEGII_SUB_LEVEL)
                                        if queried:
                                            level_write_pending = None
                                        actual = self._hegii_state.levels.get(key)
                                        if queried and actual == val:
                                            self._hegii_last_ok = True
                                            result = HegiiCommandResult(
                                                function,
                                                HegiiCommandOutcome.CONFIRMED,
                                                True,
                                                True,
                                                None,
                                            )
                                        elif queried:
                                            _LOGGER.warning(
                                                "Hegii level 0x%02X write not confirmed (expected %s=%d, actual=%s)",
                                                function,
                                                key,
                                                val,
                                                actual,
                                            )
                                            self._hegii_last_ok = True
                                            result = HegiiCommandResult(
                                                function,
                                                HegiiCommandOutcome.UNCONFIRMED,
                                                True,
                                                False,
                                                "state_mismatch",
                                            )
                                        else:
                                            _LOGGER.warning(
                                                "Hegii level 0x%02X read-back failed",
                                                function,
                                            )
                                            self._mark_hegii_comm_failed()
                                            result = HegiiCommandResult(
                                                function,
                                                HegiiCommandOutcome.UNCONFIRMED,
                                                True,
                                                False,
                                                "readback_failed",
                                            )
                                else:
                                    # One-shot physical actions have no read-back confirmation.
                                    await asyncio.sleep(0.2)
                                    if session.is_active():
                                        self._hegii_last_ok = True
                                        result = HegiiCommandResult(
                                            function,
                                            HegiiCommandOutcome.TRANSMITTED,
                                            True,
                                            False,
                                            None,
                                        )
                                        _LOGGER.debug(
                                            "Hegii action 0x%02X transmitted (not physically confirmed)",
                                            function,
                                        )
                                    else:
                                        self._mark_hegii_comm_failed()
                                        result = HegiiCommandResult(
                                            function,
                                            HegiiCommandOutcome.FAILED,
                                            True,
                                            False,
                                            "session_inactive",
                                        )
                        else:
                            self._mark_hegii_comm_failed()
                            result = HegiiCommandResult(
                                function,
                                HegiiCommandOutcome.FAILED,
                                transmitted,
                                False,
                                "precheck_failed",
                            )
            except Exception as err:
                _LOGGER.warning(
                    "Hegii command 0x%02X failed for %s: %s",
                    function,
                    self._mac_address,
                    err,
                )
                self._mark_hegii_comm_failed()
                if result is None:
                    stateful = (
                        function in HEGII_SWITCH_CMD_BITS
                        or function in HEGII_LEVEL_CMD_TO_KEY
                    )
                    outcome = (
                        HegiiCommandOutcome.UNCONFIRMED
                        if transmitted and stateful
                        else HegiiCommandOutcome.FAILED
                    )
                    result = HegiiCommandResult(
                        function,
                        outcome,
                        transmitted,
                        False,
                        "exception",
                    )
            finally:
                if level_write_pending is not None:
                    self._hegii_state.levels.pop(level_write_pending, None)
                if switch_bit_pending is not None:
                    self._hegii_state.invalid_switch_bits.add(switch_bit_pending)
                if session_ref is not None and not session_ref.close_ok:
                    self._mark_hegii_comm_failed()
                    result = HegiiCommandResult(
                        function,
                        HegiiCommandOutcome.FAILED,
                        transmitted if result is None else result.transmitted,
                        False,
                        "close_failed",
                    )
                if not superseded:
                    if result is None:
                        self._mark_hegii_comm_failed()
                        result = HegiiCommandResult(
                            function,
                            HegiiCommandOutcome.FAILED,
                            transmitted,
                            False,
                            "unknown",
                        )
                    self._hegii_last_command_result = result
                elif result is not None:
                    self._hegii_last_command_result = result
                self._safe_notify()
            if superseded or result is None:
                return False
            return result.outcome in (
                HegiiCommandOutcome.CONFIRMED,
                HegiiCommandOutcome.TRANSMITTED,
            )
        finally:
            await lock_ctx.__aexit__(None, None, None)

    async def _send_hegii_raw_impl(self, command: bytes) -> bool:
        async with self._command_lock.priority(PRIORITY_MANUAL):
            if self._shutting_down:
                self._hegii_last_command_result = HegiiCommandResult(
                    None,
                    HegiiCommandOutcome.FAILED,
                    False,
                    False,
                    "shutting_down",
                )
                return False
            session_ref: HegiiSession | None = None
            transmitted = False
            result: HegiiCommandResult | None = None
            try:
                async with self._hegii_session_mgr.open_session(
                    self._handle_disconnect
                ) as session:
                    session_ref = session
                    if session is None:
                        self._mark_hegii_comm_failed()
                        result = HegiiCommandResult(
                            None,
                            HegiiCommandOutcome.FAILED,
                            False,
                            False,
                            "connect_failed",
                        )
                    else:
                        await session.write_command(command)
                        transmitted = True
                        _LOGGER.debug("Hegii raw command sent: %s", command.hex())
                        await asyncio.sleep(0.2)
                        if session.is_active():
                            self._hegii_last_ok = True
                            result = HegiiCommandResult(
                                None,
                                HegiiCommandOutcome.TRANSMITTED,
                                True,
                                False,
                                None,
                            )
                            _LOGGER.debug(
                                "Hegii raw command transmitted (not physically confirmed)"
                            )
                        else:
                            self._mark_hegii_comm_failed()
                            result = HegiiCommandResult(
                                None,
                                HegiiCommandOutcome.FAILED,
                                True,
                                False,
                                "session_inactive",
                            )
            except Exception as err:
                _LOGGER.warning("Failed to send Hegii raw command: %s", err)
                self._mark_hegii_comm_failed()
                result = HegiiCommandResult(
                    None,
                    HegiiCommandOutcome.FAILED,
                    transmitted,
                    False,
                    "exception" if transmitted else "write_failed",
                )
            finally:
                if session_ref is not None and not session_ref.close_ok:
                    self._mark_hegii_comm_failed()
                    result = HegiiCommandResult(
                        None,
                        HegiiCommandOutcome.FAILED,
                        transmitted if result is None else result.transmitted,
                        False,
                        "close_failed",
                    )
                if result is None:
                    self._mark_hegii_comm_failed()
                    result = HegiiCommandResult(
                        None,
                        HegiiCommandOutcome.FAILED,
                        transmitted,
                        False,
                        "unknown",
                    )
                self._hegii_last_command_result = result
                self._safe_notify()
            return result.outcome == HegiiCommandOutcome.TRANSMITTED

    async def _send_dm_sks_raw_locked(
        self, command: bytes, on_sent: Any = None
    ) -> bool:
        if self._shutting_down:
            return False
        if not self._is_connected or not self._client or not self._client.is_connected:
            _LOGGER.debug("Not connected, attempting to connect before sending command")
            await self.async_connect()
            if self._shutting_down or not self._is_connected or not self._client or not self._client.is_connected:
                if not self._shutting_down:
                    _LOGGER.warning("Cannot send command: BLE connection failed")
                return False

        if not self._write_char_uuid:
            self._write_char_uuid = self._find_write_char()
            if not self._write_char_uuid:
                _LOGGER.error("Client or write characteristic not available")
                return False

        needs_reconnect = False
        try:
            await asyncio.wait_for(
                self._client.write_gatt_char(
                    self._write_char_uuid, command, response=False
                ),
                timeout=COMMAND_TIMEOUT,
            )
            if self._shutting_down:
                return False
            if on_sent is not None:
                on_sent()
            _LOGGER.debug("Command sent: %s", command.hex())
            # Small pacing delay matching the toilet MCU buffer processing window
            await asyncio.sleep(0.15)
            return not self._shutting_down
        except Exception as err:
            needs_reconnect = True
            _LOGGER.error("Failed to send command: %s", err)
            stale = self._client
            self._client = None
            self._is_connected = False
            self._write_char_uuid = None
            try:
                self._safe_notify()
            finally:
                if stale is not None:
                    await self._disconnect_client_shielded(stale)
            return False
        finally:
            if needs_reconnect and not self._shutting_down:
                self._schedule_reconnect()

    async def _send_dm_sks_raw_impl(self, command: bytes) -> bool:
        async with self._command_lock:
            return await self._send_dm_sks_raw_locked(command)

    async def _send_dm_sks_toilet_command_impl(
        self,
        function: int,
        param1: int | None = None,
        param2: int | None = None,
        param3: int | None = None,
    ) -> bool:
        async with self._command_lock:
            if self._shutting_down:
                return False
            if self._protocol == PROTOCOL_SKS:
                p1 = param1 if param1 is not None else 0
                p2 = param2 if param2 is not None else 0
                command = build_sks_command(function, [p1, p2])

                def _commit_sks() -> None:
                    if function in SKS_SLIDER_FUNCTION_TO_KEY:
                        self._last_values[SKS_SLIDER_FUNCTION_TO_KEY[function]] = p1
                        self._safe_notify()

                return await self._send_dm_sks_raw_locked(command, on_sent=_commit_sks)

            # DM Protocol: exact behavior reverse-engineered from DM Toilet Control app
            # (ble/manager.js sendCommand). Build frame and commit cache only after
            # cancellation checkpoints pass and the write succeeds.
            pressure = self._dm_pressure
            position = self._dm_position
            water_temp = self._dm_water_temp
            wind_temp = self._dm_wind_temp
            seat_temp = self._dm_seat_temp
            updated_keys: dict[str, int] = {}

            if function == DM_FUNC_WATER_PRESSURE:
                if param1 is not None:
                    pressure = int(param1)
                p1, p2, p3 = pressure, 0, 0
                updated_keys["pressure"] = pressure
            elif function == DM_FUNC_POSITION:
                if param1 is not None:
                    position = int(param1)
                p1, p2, p3 = position, 0, 0
                updated_keys["position"] = position
            else:
                if function == DM_FUNC_WATER_TEMP and param1 is not None:
                    water_temp = int(param1)
                    updated_keys["water_temp"] = water_temp
                elif function == DM_FUNC_WIND_TEMP and param1 is not None:
                    wind_temp = int(param1)
                    updated_keys["wind_temp"] = wind_temp
                elif function == DM_FUNC_SEAT_TEMP and param1 is not None:
                    seat_temp = int(param1)
                    updated_keys["seat_temp"] = seat_temp

                # All other commands (buttons, toggles, flush, etc.) piggyback current temperatures
                p1, p2, p3 = water_temp, wind_temp, seat_temp

            command = build_dm_command(DM_TYPE_TOILET, function, p1, p2, p3)

            def _commit_dm() -> None:
                self._dm_pressure = pressure
                self._dm_position = position
                self._dm_water_temp = water_temp
                self._dm_wind_temp = wind_temp
                self._dm_seat_temp = seat_temp
                self._last_values.update(updated_keys)
                self._safe_notify()

            return await self._send_dm_sks_raw_locked(command, on_sent=_commit_dm)

    async def send_raw_command(self, command: bytes) -> bool:
        """Send a raw frame on the write characteristic with sequential locking."""
        if self._protocol == PROTOCOL_HEGII:
            if self._shutting_down:
                return False
            return await self._run_hegii_manual_op(self._send_hegii_raw_impl(command))
        return await self._run_owned_op(self._send_dm_sks_raw_impl(command))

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

        return await self._run_owned_op(
            self._send_dm_sks_toilet_command_impl(function, param1, param2, param3)
        )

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
