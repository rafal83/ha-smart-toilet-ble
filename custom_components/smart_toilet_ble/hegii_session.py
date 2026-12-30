"""On-demand BLE session manager for the Hegii (恒洁) protocol.

Pure-asyncio module with no Home Assistant dependency so session lifecycle,
cancellation, timeout, and frame-routing invariants live in one place.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
import logging
from typing import Any

from bleak import BleakClient

from .hegii import (
    HEGII_CMD_SYSTEM,
    HEGII_DIR_RESPONSE,
    HEGII_NOTIFY_UUID,
    HEGII_SUB_VERSION,
    HEGII_WRITE_UUID,
    HegiiState,
    apply_hegii_frame,
    build_hegii_frame,
    parse_hegii_frame,
)

_LOGGER = logging.getLogger(__name__)


def safe_is_connected(client: Any) -> bool | None:
    """Read client.is_connected safely; return None if missing or unreadable."""
    try:
        return bool(client.is_connected)
    except Exception as err:
        _LOGGER.warning("Could not read BLE client is_connected state: %s", err)
        return None


def find_hegii_chars(client: Any) -> tuple[str | None, bool, str | None]:
    """Locate Hegii write (0x2E11) and notify (0x2E10) characteristics."""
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


class HegiiSession:
    """Represents one active on-demand Hegii BLE session."""

    def __init__(
        self,
        manager: HegiiSessionManager,
        client: Any,
        write_uuid: str,
        use_response: bool,
        notify_uuid: str | None,
        session_id: int,
    ) -> None:
        self._manager = manager
        self.client = client
        self.write_uuid = write_uuid
        self.use_response = use_response
        self.notify_uuid = notify_uuid
        self.session_id = session_id
        self.aborted = False
        self.close_ok = True

    def is_active(self) -> bool:
        """Return True while the session is open, unaborted, and connected."""
        return (
            not self._manager.is_shutting_down()
            and not self.aborted
            and safe_is_connected(self.client) is True
        )

    async def write_command(self, frame: bytes) -> None:
        """Write a raw frame bounded by the configured command timeout."""
        await asyncio.wait_for(
            self.client.write_gatt_char(
                self.write_uuid, frame, response=self.use_response
            ),
            timeout=self._manager.command_timeout(),
        )

    async def query_sub(self, sub: int, timeout: float | None = None) -> bool:
        """Send a 0xA6 query and wait for a valid response frame."""
        if not self.is_active():
            return False
        effective_timeout = (
            self._manager.query_timeout() if timeout is None else timeout
        )
        loop = asyncio.get_running_loop()
        deadline = loop.time() + effective_timeout
        ev = asyncio.Event()
        self._manager.reply_events[sub] = ev
        try:
            frame = build_hegii_frame(
                HEGII_CMD_SYSTEM, sub, msg_id=self._manager.next_msg_id()
            )
            remaining = deadline - loop.time()
            if remaining <= 0:
                _LOGGER.debug("Hegii query timed out before write for 0xA6 0x%02X", sub)
                return False
            await asyncio.wait_for(
                self.client.write_gatt_char(
                    self.write_uuid, frame, response=self.use_response
                ),
                timeout=min(self._manager.command_timeout(), remaining),
            )
            _LOGGER.debug("Hegii query sent (0xA6 0x%02X): %s", sub, frame.hex())
            remaining = deadline - loop.time()
            if remaining <= 0:
                _LOGGER.debug("Hegii query timed out waiting for 0xA6 0x%02X", sub)
                return False
            await asyncio.wait_for(ev.wait(), timeout=remaining)
            return self.is_active()
        except asyncio.TimeoutError:
            _LOGGER.debug("Hegii query timed out for 0xA6 0x%02X", sub)
            return False
        finally:
            if self._manager.reply_events.get(sub) is ev:
                self._manager.reply_events.pop(sub, None)


class HegiiSessionManager:
    """Owns Hegii session lifecycle, notification routing, and teardown."""

    def __init__(
        self,
        *,
        address: str,
        state: HegiiState,
        establish_fn: Callable[..., Any],
        device_lookup: Callable[[str], Any],
        disconnect_client: Callable[[Any], Any],
        drain_and_retry: Callable[[], Any],
        is_shutting_down: Callable[[], bool],
        get_current_client: Callable[[], Any],
        on_session_opened: Callable[[Any, str], None],
        on_version_updated: Callable[[], None],
        notify_state: Callable[[], None],
        connect_timeout: Callable[[], float],
        command_timeout: Callable[[], float],
        query_timeout: Callable[[], float],
    ) -> None:
        self._address = address
        self.state = state
        self._establish_fn = establish_fn
        self._device_lookup = device_lookup
        self._disconnect_client = disconnect_client
        self._drain_and_retry = drain_and_retry
        self.is_shutting_down = is_shutting_down
        self._get_current_client = get_current_client
        self._on_session_opened = on_session_opened
        self._on_version_updated = on_version_updated
        self._notify_state = notify_state
        self._connect_timeout = connect_timeout
        self.command_timeout = command_timeout
        self.query_timeout = query_timeout

        self.reply_events: dict[int, asyncio.Event] = {}
        self.active_session_id: int | None = None
        self._abort_event: asyncio.Event | None = None
        self._current_session: HegiiSession | None = None
        self._session_seq = 0
        self._msg_id = 1

    def next_msg_id(self) -> int:
        msg_id = self._msg_id
        self._msg_id = (msg_id % 255) + 1
        return msg_id

    def handle_disconnect(self, client: Any, session_id: int | None = None) -> bool:
        """Handle a disconnect callback; return True if it matched the active session."""
        if session_id is not None:
            if session_id != self.active_session_id:
                return False
        elif client is not self._get_current_client():
            return False
        _LOGGER.debug("Hegii BLE session closed for %s", self._address)
        if self._current_session is not None and (
            session_id is None or self._current_session.session_id == session_id
        ):
            self._current_session.aborted = True
        self.active_session_id = None
        if self._abort_event is not None:
            self._abort_event.set()
        for ev in list(self.reply_events.values()):
            ev.set()
        return True

    def handle_notify(
        self, session_id: int, _characteristic: Any, data: bytearray
    ) -> None:
        """Parse and apply an incoming notification bound to session_id."""
        if session_id != self.active_session_id:
            _LOGGER.debug(
                "Ignoring stale Hegii notify for session %s (active=%s)",
                session_id,
                self.active_session_id,
            )
            return
        frame = parse_hegii_frame(data)
        if frame is None:
            _LOGGER.debug("Ignoring invalid Hegii notify frame: %s", bytes(data).hex())
            return
        if frame.direction != HEGII_DIR_RESPONSE:
            _LOGGER.debug(
                "Ignoring non-response Hegii frame dir=0x%02X cmd=0x%02X sub=0x%02X",
                frame.direction,
                frame.cmd,
                frame.sub,
            )
            return
        updated = apply_hegii_frame(self.state, frame)
        _LOGGER.debug(
            "Hegii notify session=%s cmd=0x%02X sub=0x%02X len=%d updated=%s",
            session_id,
            frame.cmd,
            frame.sub,
            len(frame.body),
            updated,
        )
        if updated and frame.sub == HEGII_SUB_VERSION:
            self._on_version_updated()
        if frame.cmd == HEGII_CMD_SYSTEM and updated:
            ev = self.reply_events.get(frame.sub)
            if ev is not None:
                ev.set()

    async def _subscribe_with_abort(
        self,
        client: Any,
        notify_uuid: str,
        session_id: int,
        abort_ev: asyncio.Event,
    ) -> bool:
        def _on_notify(ch: Any, data: bytearray) -> None:
            self.handle_notify(session_id, ch, data)

        notify_task = asyncio.create_task(client.start_notify(notify_uuid, _on_notify))
        abort_task = asyncio.create_task(abort_ev.wait())
        try:
            done, pending = await asyncio.wait(
                {notify_task, abort_task},
                timeout=self.command_timeout(),
                return_when=asyncio.FIRST_COMPLETED,
            )
            for pending_task in pending:
                pending_task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            if notify_task in done:
                try:
                    notify_task.result()
                except asyncio.CancelledError:
                    _LOGGER.warning(
                        "Hegii start_notify was cancelled by backend for session %s",
                        session_id,
                    )
                    return False
                return True
            if abort_ev.is_set():
                _LOGGER.debug(
                    "Hegii start_notify aborted by disconnect for session %s",
                    session_id,
                )
            else:
                _LOGGER.warning(
                    "Timed out subscribing to Hegii notify after %.1fs",
                    self.command_timeout(),
                )
            return False
        finally:
            for sub_task in (notify_task, abort_task):
                if not sub_task.done():
                    sub_task.cancel()
            leftover = [t for t in (notify_task, abort_task) if not t.done()]
            if leftover:
                await asyncio.gather(*leftover, return_exceptions=True)

    async def _close_client(self, client: Any, notify_uuid: str | None) -> bool:
        close_ok = True
        try:
            if notify_uuid and safe_is_connected(client) is True:
                try:
                    await asyncio.wait_for(
                        client.stop_notify(notify_uuid), timeout=1.5
                    )
                except Exception as err:
                    _LOGGER.debug("Failed to stop Hegii notify: %s", err)
        finally:
            close_ok = bool(await self._disconnect_client(client))
        return close_ok

    @asynccontextmanager
    async def open_session(
        self,
        on_disconnect_cb: Callable[[Any, int], None],
        *,
        max_attempts: int = 3,
    ) -> AsyncIterator[HegiiSession | None]:
        """Open a single on-demand Hegii BLE session with guaranteed cleanup.

        ``max_attempts`` only retries establishing the BLE connection before
        any frame is sent; GATT writes are never retried after transmission.
        Callers must hold the coordinator command lock.
        """
        if self.is_shutting_down():
            yield None
            return
        if not await self._drain_and_retry():
            _LOGGER.warning(
                "Aborting Hegii session open for %s: previous BLE client still connected",
                self._address,
            )
            yield None
            return
        if self.is_shutting_down():
            yield None
            return
        ble_device = self._device_lookup(self._address)
        if ble_device is None:
            _LOGGER.debug("Hegii BLE device %s not discovered yet", self._address)
            yield None
            return

        self._session_seq += 1
        session_id = self._session_seq
        abort_ev = asyncio.Event()
        self._abort_event = abort_ev
        client: Any = None
        notify_started = False
        notify_uuid: str | None = None
        session: HegiiSession | None = None
        try:
            client = await self._establish_fn(
                BleakClient,
                ble_device,
                self._address,
                disconnected_callback=lambda c, sid=session_id: on_disconnect_cb(c, sid),
                max_attempts=max(1, int(max_attempts)),
                timeout=self._connect_timeout(),
            )
            if self.is_shutting_down():
                yield None
                return

            write_uuid, use_resp, notify_uuid = find_hegii_chars(client)
            if not write_uuid:
                _LOGGER.error("Hegii write characteristic %s not found", HEGII_WRITE_UUID)
                yield None
                return

            # Bind session id BEFORE start_notify so an immediate auto-pushed
            # 0xA6 0x07 frame is accepted while stale callbacks remain rejected.
            self.active_session_id = session_id
            session = HegiiSession(
                manager=self,
                client=client,
                write_uuid=write_uuid,
                use_response=use_resp,
                notify_uuid=notify_uuid,
                session_id=session_id,
            )
            self._current_session = session
            if not session.is_active():
                yield None
                return

            if notify_uuid:
                notify_started = await self._subscribe_with_abort(
                    client, notify_uuid, session_id, abort_ev
                )
                if not notify_started:
                    yield None
                    return

            if not session.is_active():
                yield None
                return

            self._on_session_opened(client, write_uuid)
            yield session
        finally:
            if self._abort_event is abort_ev:
                self._abort_event = None
            if self.active_session_id == session_id:
                self.active_session_id = None
            if self._current_session is session:
                self._current_session = None
            if client is not None:
                close_ok = await self._close_client(
                    client, notify_uuid if notify_started else None
                )
                if session is not None:
                    session.close_ok = close_ok
            else:
                self._notify_state()
