"""Unit tests for the clean-room Hegii BLE protocol module and repo consistency."""
from __future__ import annotations

import ast
import asyncio
import json
import pathlib
import sys
import types
import unittest
from unittest.mock import patch

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
COMPONENT_DIR = REPO_ROOT / "custom_components" / "smart_toilet_ble"
sys.path.insert(0, str(COMPONENT_DIR))

import hegii  # noqa: E402


class TestHegiiFrames(unittest.TestCase):
    def test_build_query_frames_match_hardware_verified_vectors(self) -> None:
        self.assertEqual(
            hegii.build_hegii_frame(0xA6, 0x03, msg_id=1).hex(" ").upper(),
            "AA 01 20 01 01 00 0D 00 0C 02 A6 03 91",
        )
        self.assertEqual(
            hegii.build_hegii_frame(0xA6, 0x04, msg_id=1).hex(" ").upper(),
            "AA 01 20 01 01 00 0D 00 0C 02 A6 04 92",
        )
        self.assertEqual(
            hegii.build_hegii_frame(0xA6, 0x05, msg_id=1).hex(" ").upper(),
            "AA 01 20 01 01 00 0D 00 0C 02 A6 05 93",
        )
        self.assertEqual(
            hegii.build_hegii_frame(0xA6, 0x07, msg_id=1).hex(" ").upper(),
            "AA 01 20 01 01 00 0D 00 0C 02 A6 07 95",
        )
        self.assertEqual(
            hegii.build_hegii_frame(0xA6, 0x08, msg_id=1).hex(" ").upper(),
            "AA 01 20 01 01 00 0D 00 0C 02 A6 08 96",
        )
        self.assertEqual(
            hegii.build_hegii_frame(0xA6, 0x09, msg_id=1).hex(" ").upper(),
            "AA 01 20 01 01 00 0D 00 0C 02 A6 09 97",
        )

    def test_build_control_frames(self) -> None:
        self.assertEqual(
            hegii.build_hegii_frame(hegii.HEGII_CMD_SEAT_TEMP, 0, msg_id=1).hex(" ").upper(),
            "AA 01 20 01 01 00 0D 00 0C 02 16 00 FE",
        )
        self.assertEqual(
            hegii.build_hegii_frame(hegii.HEGII_CMD_ENERGY_SAVING, 1, msg_id=1).hex(" ").upper(),
            "AA 01 20 01 01 00 0D 00 0C 02 26 01 0F",
        )
        self.assertEqual(
            hegii.build_hegii_frame(hegii.HEGII_CMD_AMBIENT_LIGHT, 0, msg_id=1).hex(" ").upper(),
            "AA 01 20 01 01 00 0D 00 0C 02 2F 00 17",
        )

    def test_extra_payload_roundtrip_and_bounds(self) -> None:
        extra = bytes([30, 45, 22, 2, 22, 12, 26])
        raw = hegii.build_hegii_frame(0xA6, 0x0B, extra=extra, msg_id=0xFF)
        self.assertEqual(len(raw), 20)
        parsed = hegii.parse_hegii_frame(raw)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.msg_id, 0xFF)
        self.assertEqual(parsed.body, extra)

        with self.assertRaises(ValueError):
            hegii.build_hegii_frame(256, 0)
        with self.assertRaises(ValueError):
            hegii.build_hegii_frame(0, -1)
        with self.assertRaises(ValueError):
            hegii.build_hegii_frame(0, 0, extra=b"\x00" * 243)

    def test_parse_rejects_invalid_packets(self) -> None:
        valid = bytearray(hegii.build_hegii_frame(0xA6, 0x07, direction=hegii.HEGII_DIR_RESPONSE))
        self.assertIsNotNone(hegii.parse_hegii_frame(valid))
        self.assertIsNone(hegii.parse_hegii_frame(b"\xAA\x01"))
        bad_hdr = bytearray(valid)
        bad_hdr[0] = 0x55
        self.assertIsNone(hegii.parse_hegii_frame(bad_hdr))
        bad_chk = bytearray(valid)
        bad_chk[-1] ^= 0x01
        self.assertIsNone(hegii.parse_hegii_frame(bad_chk))
        bad_len = bytearray(valid)
        bad_len[6] += 1
        bad_len[-1] = sum(bad_len[:-1]) & 0xFF
        self.assertIsNone(hegii.parse_hegii_frame(bad_len))
        bad_plen = bytearray(valid)
        bad_plen[9] += 1
        bad_plen[-1] = sum(bad_plen[:-1]) & 0xFF
        self.assertIsNone(hegii.parse_hegii_frame(bad_plen))


class TestHegiiAdvertisement(unittest.TestCase):
    def test_parse_valid_advertisement_with_fw_version(self) -> None:
        mfg = {0xABCD: bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x1C, 0x08, 0x73])}
        info = hegii.parse_hegii_advertisement("HG_111c08", mfg)
        self.assertIsNotNone(info)
        assert info is not None
        self.assertEqual(info.mac, "66:55:44:33:22:11")
        self.assertEqual(info.main_type, 28)
        self.assertEqual(info.sub_type, 8)
        self.assertEqual(info.main_brd_ver, 115)
        self.assertIsNotNone(info.model_info)
        assert info.model_info is not None
        self.assertEqual(info.model_info.display_name, "H5_HCE890A01")
        self.assertTrue(info.model_info.verified)

    def test_parse_subtype_high_bit_masked(self) -> None:
        mfg = {0xABCD: bytes([1, 2, 3, 4, 5, 6, 55, 0x96])}  # 0x96 & 0x7F == 22 (DCQ611C)
        info = hegii.parse_hegii_advertisement("HG_013716", mfg)
        assert info is not None and info.model_info is not None
        self.assertEqual(info.sub_type, 22)
        self.assertEqual(info.model_info.name, "DCQ611C")

    def test_parse_legacy_q5a_subtype_zero(self) -> None:
        mfg = {0xABCD: bytes([1, 2, 3, 4, 5, 6, 12, 0])}
        info = hegii.parse_hegii_advertisement("HG_010c00", mfg)
        assert info is not None and info.model_info is not None
        self.assertEqual(info.model_info.name, "Q5A_HE860A")

    def test_reject_unrelated_device(self) -> None:
        self.assertIsNone(hegii.parse_hegii_advertisement("RandomSensor", {0x004C: b"\x10\x02"}))
        # Ensure prefix matching only (do not false-match CHG_* chargers)
        self.assertIsNone(hegii.parse_hegii_advertisement("CHG_1234", None))
        # Reject sub_raw == 0x80 (masked sub_type == 0) for non-Q5A main_type
        self.assertIsNone(
            hegii.parse_hegii_advertisement(
                "OtherDevice", {0xABCD: bytes([1, 2, 3, 4, 5, 6, 28, 0x80])}
            )
        )
        self.assertIsNone(
            hegii.parse_hegii_advertisement(
                "OtherDevice", {0xABCD: bytes([1, 2, 3, 4, 5, 6, 200, 1])}
            )
        )
        self.assertIsNone(
            hegii.parse_hegii_advertisement(
                "OtherDevice", {0xABCD: bytes([1, 2, 3, 4, 5, 6, 99, 99])}
            )
        )


class TestHegiiStateAndModels(unittest.TestCase):
    def test_unknown_initial_state(self) -> None:
        state = hegii.HegiiState()
        self.assertIsNone(state.get_switch_state("ambient_light"))
        self.assertIsNone(state.get_level("seat_temp"))
        self.assertIsNone(state.get_error_hex())
        self.assertIsNone(state.sw_version)
        self.assertIsNone(state.model_label)

    def test_model_catalog_and_fallback(self) -> None:
        self.assertEqual(len(hegii.HEGII_MODELS), 195)
        for (main_t, sub_t), info in hegii.HEGII_MODELS.items():
            self.assertEqual((main_t, sub_t), (info.main_type, info.sub_type))
        verified = [m for m in hegii.HEGII_MODELS.values() if m.verified]
        self.assertEqual(len(verified), 1)
        self.assertEqual((verified[0].main_type, verified[0].sub_type), (28, 8))
        # No double series prefixes or non-ASCII vendor strings
        self.assertEqual(hegii.resolve_hegii_model(12, 0).display_name, "Q5A_HE860A")
        self.assertEqual(hegii.resolve_hegii_model(12, 2).display_name, "Q5P_HE860C")
        self.assertEqual(hegii.resolve_hegii_model(28, 99).display_name, "HealthSmart")
        self.assertEqual(hegii.resolve_hegii_model(28, 40).series, "H5")
        self.assertEqual(hegii.resolve_hegii_model(55, 41).series, "I5")
        for info in hegii.HEGII_MODELS.values():
            self.assertTrue(all(ord(c) < 128 for c in info.name), f"Non-ASCII name: {info}")
            self.assertTrue(all(ord(c) < 128 for c in info.series), f"Non-ASCII series: {info}")
        unknown = hegii.resolve_hegii_model(250, 13)
        self.assertEqual(unknown.display_name, "Hegii (250/13)")
        self.assertFalse(unknown.verified)

    def test_apply_version_levels_autoset_status_stats_errors(self) -> None:
        state = hegii.HegiiState()

        # 0xA6 0x07 version
        ver = hegii.build_hegii_frame(
            0xA6, 0x07, bytes([28, 8, 115, 108, 116, 0, 0, 0, 126]),
            direction=hegii.HEGII_DIR_RESPONSE,
        )
        self.assertTrue(hegii.apply_hegii_frame(state, hegii.parse_hegii_frame(ver)))
        self.assertEqual(state.model_label, "H5_HCE890A01")
        self.assertEqual(state.sw_version, "Main V115 / Recv V108 / BLE V126")

        # 0xA6 0x04 levels
        lvl = hegii.build_hegii_frame(
            0xA6, 0x04, bytes([0, 4, 3, 1, 5, 1, 2, 3, 0]),
            direction=hegii.HEGII_DIR_RESPONSE,
        )
        self.assertTrue(hegii.apply_hegii_frame(state, hegii.parse_hegii_frame(lvl)))
        self.assertEqual(state.get_level("water_temp"), 4)
        self.assertEqual(state.get_level("wind_temp"), 3)
        self.assertEqual(state.get_level("seat_temp"), 1)
        self.assertEqual(state.get_level("pressure"), 5)
        self.assertEqual(state.get_level("position"), 1)
        self.assertEqual(state.get_level("radar_level"), 3)

        # 0xA6 0x05 auto set bits (bit 8=energy_saving, bit 10=buzzer, bit 18=ambient_light)
        mask_val = (1 << 18) | (1 << 10)  # ambient ON, buzzer ON => silent OFF, energy OFF
        autoset = hegii.build_hegii_frame(
            0xA6, 0x05, mask_val.to_bytes(4, "little"),
            direction=hegii.HEGII_DIR_RESPONSE,
        )
        self.assertTrue(hegii.apply_hegii_frame(state, hegii.parse_hegii_frame(autoset)))
        self.assertTrue(state.get_switch_state("ambient_light"))
        self.assertFalse(state.get_switch_state("energy_saving"))
        self.assertFalse(state.get_switch_state("silent_mode"))

        # Flip bit 10 off => silent mode ON; flip bit 8 on => energy_saving ON
        mask_val2 = 1 << 8
        autoset2 = hegii.build_hegii_frame(
            0xA6, 0x05, mask_val2.to_bytes(4, "little"),
            direction=hegii.HEGII_DIR_RESPONSE,
        )
        hegii.apply_hegii_frame(state, hegii.parse_hegii_frame(autoset2))
        self.assertFalse(state.get_switch_state("ambient_light"))
        self.assertTrue(state.get_switch_state("energy_saving"))
        self.assertTrue(state.get_switch_state("silent_mode"))

        # 0xA6 0x03 status (17-byte V115 payload)
        body_17 = bytes([1, 20, 21, 20, 33, 20, 0, 0, 0, 0x1D, 0x22, 0, 3, 0, 0, 0, 0])
        st17 = hegii.build_hegii_frame(0xA6, 0x03, body_17, direction=hegii.HEGII_DIR_RESPONSE)
        self.assertTrue(hegii.apply_hegii_frame(state, hegii.parse_hegii_frame(st17)))
        self.assertEqual(state.seat_temp_actual, 33)
        self.assertEqual(state.in_water_temp, 20)
        self.assertEqual(state.seat_status_raw, 0x1D)
        self.assertIsNone(state.touch_hall_adc)

        # 0xA6 0x03 status (extended 21-byte payload)
        body_21 = body_17 + bytes([0x34, 0x12, 0x78, 0x56])
        st21 = hegii.build_hegii_frame(0xA6, 0x03, body_21, direction=hegii.HEGII_DIR_RESPONSE)
        hegii.apply_hegii_frame(state, hegii.parse_hegii_frame(st21))
        self.assertEqual(state.touch_hall_adc, 0x1234)
        self.assertEqual(state.water_flow, 0x5678)

        # 0xA6 0x08 synthetic stats
        stats_body = b"".join(v.to_bytes(2, "little") for v in [10, 20, 30, 40, 50, 60, 70, 80, 90, 100])
        st_frame = hegii.build_hegii_frame(0xA6, 0x08, stats_body, direction=hegii.HEGII_DIR_RESPONSE)
        self.assertTrue(hegii.apply_hegii_frame(state, hegii.parse_hegii_frame(st_frame)))
        self.assertEqual(state.power_on_days, 10)
        self.assertEqual(state.flush_count, 70)
        self.assertEqual(state.open_ring_count, 100)

        # 0xA6 0x09 errors (none + active)
        err_ok = hegii.build_hegii_frame(0xA6, 0x09, bytes([0, 0, 0]), direction=hegii.HEGII_DIR_RESPONSE)
        hegii.apply_hegii_frame(state, hegii.parse_hegii_frame(err_ok))
        self.assertEqual(state.get_error_hex(), "none")
        self.assertEqual(state.active_errors, [])

        err_bad = hegii.build_hegii_frame(0xA6, 0x09, bytes([0x40, 0x00, 0x02]), direction=hegii.HEGII_DIR_RESPONSE)
        hegii.apply_hegii_frame(state, hegii.parse_hegii_frame(err_bad))
        self.assertEqual(state.get_error_hex(), "0x400002")
        self.assertEqual(state.active_errors, ["seat_temp_sensor", "seat_over_temp"])
        self.assertEqual(hegii.format_hegii_sensor_value(state, "error_code"), "0x400002")


class TestRepoConsistency(unittest.TestCase):
    def test_all_python_files_compile(self) -> None:
        for path in COMPONENT_DIR.glob("*.py"):
            compile(path.read_text(encoding="utf-8"), str(path), "exec")

    def test_manifest_and_translations_in_sync(self) -> None:
        manifest = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["domain"], "smart_toilet_ble")
        self.assertIn({"service_uuid": hegii.HEGII_SERVICE_UUID}, manifest["bluetooth"])
        self.assertIn({"local_name": "HG_*"}, manifest["bluetooth"])

        strings = json.loads((COMPONENT_DIR / "strings.json").read_text(encoding="utf-8"))
        en = json.loads((COMPONENT_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
        fr = json.loads((COMPONENT_DIR / "translations" / "fr.json").read_text(encoding="utf-8"))
        zh = json.loads((COMPONENT_DIR / "translations" / "zh-Hans.json").read_text(encoding="utf-8"))
        self.assertEqual(strings, en)

        def check_keys(ref: dict, target: dict, lang: str, prefix: str = "") -> None:
            for k, v in ref.items():
                self.assertIn(k, target, f"Missing {prefix}{k} in {lang}")
                if isinstance(v, dict):
                    check_keys(v, target[k], lang, f"{prefix}{k}.")

        check_keys(en, fr, "fr")
        check_keys(en, zh, "zh-Hans")

    def test_const_hegii_definitions_match_translations_and_safety(self) -> None:
        const_src = (COMPONENT_DIR / "const.py").read_text(encoding="utf-8")
        tree = ast.parse(const_src)
        en = json.loads((COMPONENT_DIR / "translations" / "en.json").read_text(encoding="utf-8"))

        # Factory reset 0x93 must never appear in HEGII_TOILET_COMMANDS
        self.assertNotIn("0x93", const_src)
        self.assertNotIn("147", const_src.split("HEGII_TOILET_COMMANDS")[1].split("TOILET_MODELS")[0])

        # Verify silent_mode polarity matches HEGII_SWITCH_BITS
        self.assertEqual(hegii.HEGII_SWITCH_BITS["silent_mode"], (10, True))

        # Check all Hegii entity ids exist in translations
        lists: dict[str, list[str]] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name in ("HEGII_BUTTON_DEFINITIONS", "HEGII_SWITCH_DEFINITIONS", "HEGII_NUMBER_DEFINITIONS", "HEGII_SENSOR_DEFINITIONS"):
                    ids = []
                    assert isinstance(node.value, ast.List)
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Tuple) and isinstance(elt.elts[0], ast.Constant):
                            ids.append(elt.elts[0].value)
                        elif isinstance(elt, ast.Call) and elt.args and isinstance(elt.args[0], ast.Constant):
                            ids.append(elt.args[0].value)
                    lists[name] = ids

        for k in lists["HEGII_BUTTON_DEFINITIONS"]:
            self.assertIn(k, en["entity"]["button"], f"Missing button translation: {k}")
        for k in lists["HEGII_SWITCH_DEFINITIONS"]:
            self.assertIn(k, en["entity"]["switch"], f"Missing switch translation: {k}")
            self.assertIn(k, hegii.HEGII_SWITCH_BITS, f"Missing HEGII_SWITCH_BITS entry: {k}")
        self.assertEqual(set(lists["HEGII_SWITCH_DEFINITIONS"]), set(hegii.HEGII_SWITCH_BITS.keys()))
        for k in lists["HEGII_NUMBER_DEFINITIONS"]:
            self.assertIn(k, en["entity"]["number"], f"Missing number translation: {k}")
        for k in lists["HEGII_SENSOR_DEFINITIONS"]:
            self.assertIn(k, en["entity"]["sensor"], f"Missing sensor translation: {k}")


def _load_component_with_stubs():
    """Import smart_toilet_ble.__init__ using lightweight HA/BLE stubs."""
    import importlib

    fake_modules: dict[str, types.ModuleType] = {}

    def ensure_mod(name: str) -> types.ModuleType:
        mod = types.ModuleType(name)
        fake_modules[name] = mod
        return mod

    vol = ensure_mod("voluptuous")
    vol.Optional = lambda key, **kw: key
    vol.Required = lambda key, **kw: key
    vol.Schema = lambda d: d
    vol.All = lambda *a: a
    vol.Coerce = lambda t: t
    vol.Range = lambda **kw: kw

    bleak = ensure_mod("bleak")
    bleak.BleakClient = type("BleakClient", (), {})

    brc = ensure_mod("bleak_retry_connector")
    brc.BLEDevice = type("BLEDevice", (), {})
    brc.establish_connection = None

    ha = ensure_mod("homeassistant")
    ha_ce = ensure_mod("homeassistant.config_entries")
    ha_ce.ConfigEntry = type("ConfigEntry", (), {})
    ha_core = ensure_mod("homeassistant.core")
    ha_core.HomeAssistant = type("HomeAssistant", (), {})
    ha_core.ServiceCall = type("ServiceCall", (), {})
    ha_exc = ensure_mod("homeassistant.exceptions")
    ha_exc.HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    ha_exc.ServiceValidationError = type("ServiceValidationError", (Exception,), {})
    ha_helpers = ensure_mod("homeassistant.helpers")
    ha_cv = ensure_mod("homeassistant.helpers.config_validation")
    ha_cv.config_entry_only_config_schema = lambda domain: {}
    ha_cv.string = str

    class FakeDevReg:
        def __init__(self):
            self.updates: list[tuple[str, dict]] = []
            self.device = types.SimpleNamespace(id="dev-1")

        def async_get_device(self, identifiers):
            return self.device

        def async_update_device(self, device_id, **kwargs):
            self.updates.append((device_id, kwargs))

    ha_dr = ensure_mod("homeassistant.helpers.device_registry")
    ha_dr._reg = FakeDevReg()
    ha_dr.async_get = lambda hass: ha_dr._reg
    ha_typing = ensure_mod("homeassistant.helpers.typing")
    ha_typing.ConfigType = dict
    ha_comp = ensure_mod("homeassistant.components")
    ha_bt = ensure_mod("homeassistant.components.bluetooth")
    ha_bt.async_ble_device_from_address = lambda hass, addr, connectable=True: object()
    ha_uc = ensure_mod("homeassistant.helpers.update_coordinator")

    class FakeDataUpdateCoordinator:
        def __init__(self, hass, logger, name=""):
            self.hass = hass
            self.logger = logger
            self.name = name

        def async_set_updated_data(self, data):
            self.data = data

    ha_uc.DataUpdateCoordinator = FakeDataUpdateCoordinator
    ha.config_entries = ha_ce
    ha.core = ha_core
    ha.exceptions = ha_exc
    ha.helpers = ha_helpers
    ha.components = ha_comp

    # Drop any cached package modules first so reload picks up stubs cleanly
    saved_sys_path = list(sys.path)
    sys.path.insert(0, str(REPO_ROOT))
    saved_mods = {
        k: sys.modules[k]
        for k in list(sys.modules)
        if k in fake_modules or k.startswith("custom_components")
    }
    try:
        for k in list(saved_mods):
            sys.modules.pop(k, None)
        sys.modules.update(fake_modules)
        pkg = importlib.import_module("custom_components.smart_toilet_ble")
        return pkg, brc, ha_dr._reg
    finally:
        for k in list(sys.modules):
            if k in fake_modules or k.startswith("custom_components"):
                sys.modules.pop(k, None)
        sys.modules.update(saved_mods)
        sys.path[:] = saved_sys_path


class _FakeChar:
    def __init__(self, uuid: str, props: list[str]):
        self.uuid = uuid
        self.properties = props


class _FakeService:
    def __init__(self, chars: list[_FakeChar]):
        self.characteristics = chars


class _FakeBleakClient:
    def __init__(
        self,
        *,
        fail_start_notify: bool = False,
        block_start_notify: asyncio.Event | None = None,
        block_start_notify_release: asyncio.Event | None = None,
        block_stop_notify: asyncio.Event | None = None,
        block_disconnect: asyncio.Event | None = None,
        hang_disconnect: bool = False,
        fail_disconnect_times: int = 0,
        cancel_disconnect_once: bool = False,
        block_write: asyncio.Event | None = None,
        fail_write: bool = False,
        include_notify: bool = True,
        push_ver_on_subscribe: bool = False,
        disconnect_on_query: bool = False,
        disconnect_on_first_query: bool = False,
        disconnect_on_write: bool = False,
        echo_request_only: bool = False,
        silent_no_reply: bool = False,
        level_reply: bytes | None = None,
        autoset_reply: int | None = None,
        disconnected_callback=None,
    ):
        self.is_connected = True
        self.disconnected = False
        self.disconnect_count = 0
        self.disconnect_attempts = 0
        self.stopped_notify = False
        self.written: list[bytes] = []
        chars = [_FakeChar(hegii.HEGII_WRITE_UUID, ["write-without-response"])]
        if include_notify:
            chars.insert(0, _FakeChar(hegii.HEGII_NOTIFY_UUID, ["notify"]))
        self.services = [_FakeService(chars)]
        self._fail_start_notify = fail_start_notify
        self._block_start_notify = block_start_notify
        self._block_start_notify_release = block_start_notify_release
        self._block_stop_notify = block_stop_notify
        self._block_disconnect = block_disconnect
        self._hang_disconnect = hang_disconnect
        self._fail_disconnect_times = fail_disconnect_times
        self._cancel_disconnect_once = cancel_disconnect_once
        self._block_write = block_write
        self._fail_write = fail_write
        self._push_ver_on_subscribe = push_ver_on_subscribe
        self._disconnect_on_query = disconnect_on_query
        self._disconnect_on_first_query = disconnect_on_first_query
        self._disconnect_on_write = disconnect_on_write
        self._echo_request_only = echo_request_only
        self._silent_no_reply = silent_no_reply
        self._level_reply = level_reply
        self._autoset_reply = autoset_reply
        self._disconnected_callback = disconnected_callback
        self._notify_cb = None

    async def start_notify(self, uuid, cb):
        if self._block_start_notify is not None:
            self._block_start_notify.set()
            if self._block_start_notify_release is not None:
                await self._block_start_notify_release.wait()
            else:
                await asyncio.sleep(10)
        if self._fail_start_notify:
            raise RuntimeError("GATT subscribe failed")
        self._notify_cb = cb
        if self._push_ver_on_subscribe:
            ver = hegii.build_hegii_frame(
                0xA6, 0x07, bytes([28, 8, 115, 108, 116, 0, 0, 0, 126]),
                direction=hegii.HEGII_DIR_RESPONSE,
            )
            cb(uuid, bytearray(ver))

    async def stop_notify(self, uuid):
        if self._block_stop_notify is not None:
            self._block_stop_notify.set()
            await asyncio.sleep(10)
        self.stopped_notify = True

    async def disconnect(self):
        self.disconnect_attempts += 1
        if self._hang_disconnect:
            if self._block_disconnect is not None:
                self._block_disconnect.set()
            await asyncio.sleep(10)
        if self._block_disconnect is not None:
            self._block_disconnect.set()
            await asyncio.sleep(0.15)
        if self._fail_disconnect_times > 0:
            self._fail_disconnect_times -= 1
            raise RuntimeError("simulated disconnect failure")
        if self._cancel_disconnect_once:
            self._cancel_disconnect_once = False
            fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            fut.cancel()
            await fut
        self.is_connected = False
        self.disconnected = True
        self.disconnect_count += 1
        if self._disconnected_callback:
            self._disconnected_callback(self)

    async def write_gatt_char(self, uuid, data, response=False):
        if self._block_write is not None:
            self._block_write.set()
            await asyncio.sleep(10)
        if self._fail_write:
            raise RuntimeError("simulated write failure")
        raw = bytes(data)
        self.written.append(raw)
        if self._silent_no_reply:
            return
        parsed = hegii.parse_hegii_frame(raw)
        if self._disconnect_on_write and parsed and parsed.cmd != 0xA6:
            self.is_connected = False
            if self._disconnected_callback:
                self._disconnected_callback(self)
            return
        if (self._disconnect_on_query or self._disconnect_on_first_query) and parsed and parsed.cmd == 0xA6:
            self.is_connected = False
            if self._disconnected_callback:
                self._disconnected_callback(self)
            return
        if self._echo_request_only and self._notify_cb:
            # Echo request packet (direction 0x0C) with no response body
            self._notify_cb(uuid, bytearray(raw))
            return
        if parsed and parsed.cmd == 0xA6 and self._notify_cb:
            if parsed.sub == 0x04:
                body = self._level_reply if self._level_reply is not None else bytes([0, 4, 3, 1, 5, 1, 2, 3, 0])
            elif parsed.sub == 0x05:
                mask = self._autoset_reply if self._autoset_reply is not None else 0x000D5635
                body = mask.to_bytes(4, "little")
            elif parsed.sub == 0x07:
                body = bytes([28, 8, 115, 108, 116, 0, 0, 0, 126])
            else:
                return
            resp = hegii.build_hegii_frame(
                0xA6, parsed.sub, body, direction=hegii.HEGII_DIR_RESPONSE
            )
            self._notify_cb(uuid, bytearray(resp))


class TestHegiiCoordinator(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.pkg, self.brc, self.dev_reg = _load_component_with_stubs()
        self.entry = types.SimpleNamespace(
            entry_id="entry-1",
            data={
                "name": "Hegii",
                "mac_address": "66:55:44:33:22:11",
                "model": "hegii_toilet",
                "poll_interval": 0,
            },
        )
        self.hass = types.SimpleNamespace()

    async def test_start_notify_failure_closes_client_and_clears_state(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(fail_start_notify=True, disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ok = await coord.async_refresh_hegii(subs=(0x04,))

        self.assertFalse(ok)
        self.assertFalse(coord.is_connected)
        self.assertTrue(holder[0].disconnected)
        self.assertEqual(coord.hegii_connection_status, "Disconnected")

    async def test_auto_pushed_version_not_missed_and_updates_registry_once(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(push_ver_on_subscribe=True, disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ok = await coord.async_refresh_hegii(subs=(0x07, 0x04, 0x05))

        self.assertTrue(ok)
        self.assertFalse(coord.is_connected)
        self.assertEqual(coord.hegii_connection_status, "Standby")
        self.assertTrue(holder[0].disconnected)
        self.assertTrue(holder[0].stopped_notify)
        # 0x07 was auto-pushed during start_notify, so only 0x04 and 0x05 should be queried
        queried_subs = [hegii.parse_hegii_frame(w).sub for w in holder[0].written]
        self.assertEqual(queried_subs, [0x04, 0x05])
        # Device registry updated with detected model & firmware version
        self.assertEqual(len(self.dev_reg.updates), 1)
        self.assertEqual(
            self.dev_reg.updates[0][1],
            {"model": "H5_HCE890A01", "sw_version": "Main V115 / Recv V108 / BLE V126"},
        )
        # Second refresh with same version must not re-update registry
        with patch.object(self.pkg, "establish_connection", fake_establish):
            await coord.async_refresh_hegii(subs=(0x07,))
        self.assertEqual(len(self.dev_reg.updates), 1)

    async def test_mid_session_disconnect_aborts_query_promptly(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(disconnect_on_query=True, disconnected_callback=disconnected_callback)

        with patch.object(self.pkg, "establish_connection", fake_establish):
            t0 = asyncio.get_running_loop().time()
            ok = await coord.async_refresh_hegii(subs=(0x04, 0x05))
            elapsed = asyncio.get_running_loop().time() - t0

        self.assertFalse(ok)
        # Must abort promptly instead of waiting 2.5s per query (+0.6s version wait)
        self.assertLess(elapsed, 1.5)
        self.assertFalse(coord.is_connected)

    async def test_cancel_during_start_notify_disconnects_cleanly_once(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        entered = asyncio.Event()
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(block_start_notify=entered, disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            coord._hegii_init_task = asyncio.create_task(coord.async_refresh_hegii(subs=(0x07, 0x04)))
            await asyncio.wait_for(entered.wait(), timeout=1.0)
            await coord.async_disconnect()

        self.assertTrue(holder[0].disconnected)
        self.assertEqual(holder[0].disconnect_count, 1)
        self.assertFalse(coord.is_connected)
        self.assertIsNone(coord._client)

    async def test_partial_refresh_skips_version_wait(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(disconnected_callback=disconnected_callback)

        with patch.object(self.pkg, "establish_connection", fake_establish):
            t0 = asyncio.get_running_loop().time()
            ok = await coord.async_refresh_hegii(subs=(0x04,))
            elapsed = asyncio.get_running_loop().time() - t0

        self.assertTrue(ok)
        # Should complete well below the 0.6s auto-push version wait
        self.assertLess(elapsed, 0.5)
        self.assertEqual(coord.hegii_state.get_level("seat_temp"), 1)
        self.assertIsNone(coord.hegii_state.model_label)

    async def test_m1_unload_cancels_queued_and_blocked_commands(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        entered = asyncio.Event()
        release = asyncio.Event()
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            entered.set()
            await release.wait()
            c = _FakeBleakClient(disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            cmd1 = asyncio.create_task(coord.send_toilet_command(hegii.HEGII_CMD_FLUSH, 1))
            await asyncio.wait_for(entered.wait(), timeout=1.0)
            cmd2 = asyncio.create_task(coord.send_toilet_command(hegii.HEGII_CMD_AMBIENT_LIGHT, 0))
            await asyncio.sleep(0)
            await coord.async_disconnect()
            release.set()
            res = await asyncio.gather(cmd1, cmd2, return_exceptions=True)

        self.assertEqual(holder, [])
        self.assertTrue(all(isinstance(r, asyncio.CancelledError) or r is False for r in res))
        self.assertFalse(await coord.send_toilet_command(hegii.HEGII_CMD_FLUSH, 1))
        self.assertFalse(await coord.send_raw_command(b"\x01\x02"))
        self.assertFalse(await coord.async_refresh_hegii(subs=(0x04,)))

    async def test_m2_cancel_during_stop_notify_still_disconnects(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        in_stop = asyncio.Event()
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(block_stop_notify=in_stop, disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            task = asyncio.create_task(coord.async_refresh_hegii(subs=(0x04,)))
            await asyncio.wait_for(in_stop.wait(), timeout=1.0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertTrue(holder[0].disconnected)
        self.assertEqual(holder[0].disconnect_count, 1)
        self.assertFalse(coord.is_connected)
        self.assertIsNone(coord._client)
        self.assertFalse(coord._command_lock.locked())

    async def test_m3_failed_writes_and_aborted_refresh_report_false(self) -> None:
        # 1. Disconnect during write
        coord1 = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        async def est_disc_write(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(disconnect_on_write=True, disconnected_callback=disconnected_callback)
        with patch.object(self.pkg, "establish_connection", est_disc_write):
            ok = await coord1.send_toilet_command(hegii.HEGII_CMD_FLUSH, 1)
        self.assertFalse(ok)
        self.assertEqual(coord1.hegii_connection_status, "Disconnected")

        # 2. Request seat level 4, read back level 1
        coord2 = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        async def est_mismatch(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(
                level_reply=bytes([0, 4, 3, 1, 5, 1, 2, 3, 0]),
                disconnected_callback=disconnected_callback,
            )
        with patch.object(self.pkg, "establish_connection", est_mismatch), patch.object(
            self.pkg, "HEGII_POST_WRITE_DELAY", 0.01
        ):
            ok = await coord2.send_toilet_command(hegii.HEGII_CMD_SEAT_TEMP, 4)
        self.assertFalse(ok)
        self.assertEqual(coord2.hegii_connection_status, "Disconnected")

        # 3. Auto-pushed version, then disconnect on first query
        coord3 = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        async def est_ver_then_drop(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(
                push_ver_on_subscribe=True,
                disconnect_on_first_query=True,
                disconnected_callback=disconnected_callback,
            )
        with patch.object(self.pkg, "establish_connection", est_ver_then_drop):
            ok = await coord3.async_refresh_hegii(subs=(0x07, 0x04))
        self.assertFalse(ok)
        self.assertEqual(coord3.hegii_connection_status, "Disconnected")

        # 4. Echoed request (direction 0x0C) must not satisfy query AND timeout honors runtime patch
        coord4 = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        async def est_echo(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(echo_request_only=True, disconnected_callback=disconnected_callback)
        with patch.object(self.pkg, "establish_connection", est_echo), patch.object(
            self.pkg, "HEGII_QUERY_WAIT_TIMEOUT", 0.05
        ):
            t0 = asyncio.get_running_loop().time()
            ok = await coord4.async_refresh_hegii(subs=(0x04,))
            elapsed = asyncio.get_running_loop().time() - t0
        self.assertFalse(ok)
        self.assertLess(elapsed, 0.5)
        self.assertEqual(coord4.hegii_connection_status, "Disconnected")

        # 5. Inverted silent_mode (0x28 val=0 confirmed by raw bit10 == 0)
        coord5 = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        async def est_silent(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(autoset_reply=0x00000000, disconnected_callback=disconnected_callback)
        with patch.object(self.pkg, "establish_connection", est_silent), patch.object(
            self.pkg, "HEGII_POST_WRITE_DELAY", 0.01
        ):
            ok = await coord5.send_toilet_command(hegii.HEGII_CMD_BUZZER, 0)
        self.assertTrue(ok)
        self.assertTrue(coord5.hegii_state.get_switch_state("silent_mode"))
        self.assertEqual(coord5.hegii_connection_status, "Standby")

    async def test_m4_queued_wash_uses_updated_pressure_inside_lock(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        coord.hegii_state.levels["pressure"] = 5
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(
                level_reply=bytes([0, 4, 3, 1, 1, 1, 2, 3, 0]),  # pressure=1
                disconnected_callback=disconnected_callback,
            )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish), patch.object(
            self.pkg, "HEGII_POST_WRITE_DELAY", 0.01
        ):
            set_p = asyncio.create_task(
                coord.send_toilet_command(hegii.HEGII_CMD_WATER_PRESSURE, 1)
            )
            await asyncio.sleep(0)
            wash = asyncio.create_task(
                coord.send_toilet_command(hegii.HEGII_CMD_BUTT_WASH, None)
            )
            results = await asyncio.gather(set_p, wash)

        self.assertEqual(results, [True, True])
        wash_frames = [
            hegii.parse_hegii_frame(w)
            for c in holder
            for w in c.written
        ]
        butt_frames = [f for f in wash_frames if f and f.cmd == hegii.HEGII_CMD_BUTT_WASH]
        self.assertEqual(len(butt_frames), 1)
        self.assertEqual(butt_frames[0].sub, 1)

    async def test_m5_options_flow_does_not_require_config_entry_attr(self) -> None:
        cf_src = (COMPONENT_DIR / "config_flow.py").read_text(encoding="utf-8")
        tree = ast.parse(cf_src)
        cls_node = next(
            n for n in tree.body
            if isinstance(n, ast.ClassDef) and n.name == "OptionsFlowHandler"
        )
        attr_names = [
            (n.value.id, n.attr)
            for n in ast.walk(cls_node)
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
        ]
        self.assertNotIn(("self", "config_entry"), attr_names)
        self.assertIn("async_get_entry(self.handler)", cf_src)

    async def test_m4_wash_queries_levels_when_pressure_unknown(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        self.assertNotIn("pressure", coord.hegii_state.levels)
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(
                level_reply=bytes([0, 4, 3, 1, 2, 1, 2, 3, 0]),  # pressure=2
                disconnected_callback=disconnected_callback,
            )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ok = await coord.send_toilet_command(hegii.HEGII_CMD_BUTT_WASH, None)

        self.assertTrue(ok)
        parsed = [hegii.parse_hegii_frame(w) for w in holder[0].written]
        self.assertEqual([f.cmd for f in parsed], [0xA6, hegii.HEGII_CMD_BUTT_WASH])
        self.assertEqual(parsed[0].sub, 0x04)
        self.assertEqual(parsed[1].sub, 2)

    async def test_r2_m1_unload_does_not_cancel_outer_caller_or_deadlock(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        entered = asyncio.Event()
        unload_done = asyncio.Event()
        caller_cancelled = False

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            entered.set()
            await asyncio.sleep(10)

        async def outer_caller():
            nonlocal caller_cancelled
            try:
                return await coord.send_toilet_command(hegii.HEGII_CMD_FLUSH, 1)
            except asyncio.CancelledError:
                caller_cancelled = True
                raise
            finally:
                await asyncio.wait_for(unload_done.wait(), timeout=1.0)

        with patch.object(self.pkg, "establish_connection", fake_establish):
            caller = asyncio.create_task(outer_caller())
            await asyncio.wait_for(entered.wait(), timeout=1.0)
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)
            unload_done.set()
            res = await asyncio.wait_for(caller, timeout=1.0)

        self.assertFalse(caller_cancelled)
        self.assertFalse(res)

    async def test_r2_m2_shielded_disconnect_survives_cancellation_and_concurrent_unload(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        in_disc = asyncio.Event()
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(block_disconnect=in_disc, disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ref = asyncio.create_task(coord.async_refresh_hegii(subs=(0x04,)))
            await asyncio.wait_for(in_disc.wait(), timeout=1.0)
            d1 = asyncio.create_task(coord.async_disconnect())
            await asyncio.sleep(0)
            d1.cancel()
            await asyncio.gather(d1, return_exceptions=True)
            await coord.async_disconnect()
            await asyncio.gather(ref, return_exceptions=True)

        self.assertTrue(holder[0].disconnected)
        self.assertEqual(holder[0].disconnect_count, 1)
        self.assertIsNone(coord._client)
        self.assertFalse(coord.is_connected)

    async def test_r2_m3_refresh_without_notify_char_returns_false(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(include_notify=False, disconnected_callback=disconnected_callback)

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ok = await coord.async_refresh_hegii(subs=(0x04,))

        self.assertFalse(ok)
        self.assertEqual(coord.hegii_connection_status, "Disconnected")

    async def test_r2_m4_failed_level_readback_invalidates_and_wash_dry_requery(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        coord.hegii_state.levels["pressure"] = 5
        coord.hegii_state.levels["wind_temp"] = 5
        calls = {"n": 0}
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            calls["n"] += 1
            if calls["n"] in (1, 3):
                c = _FakeBleakClient(
                    disconnect_on_first_query=True,
                    disconnected_callback=disconnected_callback,
                )
            else:
                c = _FakeBleakClient(
                    level_reply=bytes([0, 4, 1, 1, 1, 1, 2, 3, 0]),  # wind=1, pressure=1
                    disconnected_callback=disconnected_callback,
                )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish), patch.object(
            self.pkg, "HEGII_POST_WRITE_DELAY", 0.01
        ):
            set_p = await coord.send_toilet_command(hegii.HEGII_CMD_WATER_PRESSURE, 1)
            wash = await coord.send_toilet_command(hegii.HEGII_CMD_BUTT_WASH, None)
            set_w = await coord.send_toilet_command(hegii.HEGII_CMD_WIND_TEMP, 1)
            dry = await coord.send_toilet_command(hegii.HEGII_CMD_BLOW_DRY, None)

        self.assertFalse(set_p)
        self.assertTrue(wash)
        self.assertFalse(set_w)
        self.assertTrue(dry)
        butt = [hegii.parse_hegii_frame(w) for w in holder[1].written]
        self.assertEqual([f.cmd for f in butt], [0xA6, hegii.HEGII_CMD_BUTT_WASH])
        self.assertEqual(butt[1].sub, 1)
        dry_f = [hegii.parse_hegii_frame(w) for w in holder[3].written]
        self.assertEqual([f.cmd for f in dry_f], [0xA6, hegii.HEGII_CMD_BLOW_DRY])
        self.assertEqual(dry_f[1].sub, 1)

    async def test_r2_m5_stale_session_notify_and_request_frame_ignored(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(
                silent_no_reply=len(holder) >= 1,
                disconnected_callback=disconnected_callback,
            )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish), patch.object(
            self.pkg, "HEGII_POST_WRITE_DELAY", 0.01
        ), patch.object(self.pkg, "HEGII_QUERY_WAIT_TIMEOUT", 0.08):
            # Session 1 succeeds and captures its notify callback
            self.assertTrue(await coord.async_refresh_hegii(subs=(0x04,)))
            old_cb = holder[0]._notify_cb
            assert old_cb is not None

            # Session 2 tries to set seat_temp=5 with no reply; deliver stale 5 via old_cb
            task = asyncio.create_task(coord.send_toilet_command(hegii.HEGII_CMD_SEAT_TEMP, 5))
            await asyncio.sleep(0.03)
            stale_resp = hegii.build_hegii_frame(
                0xA6, 0x04, bytes([0, 4, 3, 5, 5, 1, 2, 3, 0]),
                direction=hegii.HEGII_DIR_RESPONSE,
            )
            old_cb(hegii.HEGII_NOTIFY_UUID, bytearray(stale_resp))
            # Also inject a forged direction=0x0C request frame through active session cb
            if holder[1]._notify_cb:
                req_frame = hegii.build_hegii_frame(
                    0xA6, 0x04, bytes([0, 4, 3, 5, 5, 1, 2, 3, 0]),
                    direction=hegii.HEGII_DIR_REQUEST,
                )
                holder[1]._notify_cb(hegii.HEGII_NOTIFY_UUID, bytearray(req_frame))
            ok = await task

        self.assertFalse(ok)
        self.assertNotIn("seat_temp", coord.hegii_state.levels)

    async def test_r2_m6_dm_sks_blocked_write_cancelled_on_unload(self) -> None:
        for model_id in ("dm_smart_toilet", "sks_toilet"):
            entry = types.SimpleNamespace(
                entry_id=f"{model_id}-1",
                data={"name": model_id, "mac_address": "AA:BB:CC:DD:EE:11", "model": model_id},
            )
            coord = self.pkg.SmartToiletCoordinator(self.hass, entry)
            in_write = asyncio.Event()
            fake = _FakeBleakClient(block_write=in_write, disconnected_callback=coord._handle_disconnect)
            coord._client = fake
            coord._is_connected = True
            coord._write_char_uuid = hegii.HEGII_WRITE_UUID

            wr = asyncio.create_task(coord.send_raw_command(b"\xAA\x08\x02\x07\x00\x00\x00\xBB"))
            await asyncio.wait_for(in_write.wait(), timeout=1.0)
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)
            res = await asyncio.wait_for(wr, timeout=1.0)
            self.assertFalse(res)
            self.assertTrue(fake.disconnected)

    async def test_r2_minor_reconnect_loop_survives_transient_error(self) -> None:
        dm_entry = types.SimpleNamespace(
            entry_id="dm-retry",
            data={"name": "DM", "mac_address": "AA:BB:CC:DD:EE:22", "model": "dm_smart_toilet"},
        )
        coord = self.pkg.SmartToiletCoordinator(self.hass, dm_entry)
        attempts = {"n": 0}

        async def flaky_connect():
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("transient bluetooth error")
            coord._is_connected = True

        with patch.object(self.pkg, "RECONNECT_INTERVAL", 0.01), patch.object(
            coord, "async_connect", side_effect=flaky_connect
        ):
            await asyncio.wait_for(coord._reconnect_loop(), timeout=1.0)

        self.assertEqual(attempts["n"], 2)
        self.assertTrue(coord.is_connected)

    async def test_r2_minor_unsupported_hegii_service_raises(self) -> None:
        handlers: dict[str, Any] = {}

        class FakeServices:
            def async_register(self, domain, name, handler, schema=None):
                handlers[name] = handler

        hass = types.SimpleNamespace(
            data={self.pkg.DOMAIN: {}},
            services=FakeServices(),
            config_entries=types.SimpleNamespace(async_get_entry=lambda eid: None),
        )
        await self.pkg.async_setup(hass, {})
        coord = self.pkg.SmartToiletCoordinator(hass, self.entry)
        hass.data[self.pkg.DOMAIN][self.entry.entry_id] = coord

        with self.assertRaises(self.pkg.ServiceValidationError):
            await handlers["send_command"](types.SimpleNamespace(data={"command": "eco"}))
        with self.assertRaises(self.pkg.ServiceValidationError):
            await handlers["set_temperature"](types.SimpleNamespace(data={"type": "invalid", "level": 1}))

    async def test_m1_minor_sks_service_level_bounds(self) -> None:
        sks_entry = types.SimpleNamespace(
            entry_id="sks-1",
            data={"name": "SKS", "mac_address": "11:22:33:44:55:66", "model": "sks_toilet"},
        )
        coord = self.pkg.SmartToiletCoordinator(self.hass, sks_entry)
        with self.assertRaises(self.pkg.ServiceValidationError):
            self.pkg._validate_service_level(coord, "seat_temp", 5)
        with self.assertRaises(self.pkg.ServiceValidationError):
            self.pkg._validate_service_level(coord, "pressure", 3)
        self.pkg._validate_service_level(coord, "seat_temp", 2)
        self.pkg._validate_service_level(coord, "pressure", 2)

    async def test_m2_minor_hegii_device_info_omits_unknown_metadata(self) -> None:
        entity_src = (COMPONENT_DIR / "entity.py").read_text(encoding="utf-8")
        self.assertIn('if self.coordinator.hegii_state.model_label:', entity_src)
        self.assertIn('if self.coordinator.hegii_state.sw_version:', entity_src)
        self.assertIn('info["sw_version"]', entity_src)

    async def test_m4_minor_dm_intentional_disconnect_no_reconnect(self) -> None:
        dm_entry = types.SimpleNamespace(
            entry_id="dm-1",
            data={"name": "DM", "mac_address": "AA:BB:CC:DD:EE:FF", "model": "dm_smart_toilet"},
        )
        coord = self.pkg.SmartToiletCoordinator(self.hass, dm_entry)
        fake_client = _FakeBleakClient(disconnected_callback=coord._handle_disconnect)
        coord._client = fake_client
        coord._is_connected = True
        with patch.object(coord, "_schedule_reconnect") as sched:
            await coord.async_disconnect()
        sched.assert_not_called()
        self.assertTrue(fake_client.disconnected)

    async def test_r3_b1_unload_during_active_poll_loop_terminates(self) -> None:
        poll_entry = types.SimpleNamespace(
            entry_id="hegii-poll",
            data={
                "name": "Hegii",
                "mac_address": "66:55:44:33:22:11",
                "model": "hegii_toilet",
                "poll_interval": 1,
            },
        )
        coord = self.pkg.SmartToiletCoordinator(self.hass, poll_entry)
        entered = asyncio.Event()
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(block_start_notify=entered, disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            coord._hegii_poll_interval = 0.01
            coord._hegii_poll_task = asyncio.create_task(coord._hegii_poll_loop())
            await asyncio.wait_for(entered.wait(), timeout=1.0)
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)

        self.assertTrue(holder[0].disconnected)
        self.assertFalse(coord.is_connected)
        self.assertFalse(coord._command_lock.locked())

    async def test_r3_m1_simultaneous_caller_cancel_and_shutdown_keeps_task_tracked(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        in_write = asyncio.Event()
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(block_write=in_write, disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            caller = asyncio.create_task(coord.send_toilet_command(hegii.HEGII_CMD_FLUSH, 1))
            await asyncio.wait_for(in_write.wait(), timeout=1.0)
            shutdown = asyncio.create_task(coord.async_disconnect())
            caller.cancel()
            caller_res = await asyncio.gather(caller, return_exceptions=True)
            await asyncio.wait_for(shutdown, timeout=1.0)

        self.assertIsInstance(caller_res[0], asyncio.CancelledError)
        self.assertTrue(holder[0].disconnected)
        self.assertFalse(coord._active_tasks)
        self.assertFalse(coord._command_lock.locked())

    async def test_r3_m2_disconnect_failure_retains_client_for_shutdown_retry(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(
                fail_disconnect_times=1,
                disconnected_callback=disconnected_callback,
            )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ok = await coord.async_refresh_hegii(subs=(0x04,))
            self.assertFalse(ok)
            self.assertEqual(coord.hegii_connection_status, "Disconnected")
            self.assertTrue(holder[0].is_connected)
            self.assertIn(id(holder[0]), coord._failed_clients)
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)

        self.assertFalse(holder[0].is_connected)
        self.assertEqual(holder[0].disconnect_attempts, 2)
        self.assertFalse(coord._failed_clients)

    async def test_r3_m2_hanging_disconnect_times_out_and_allows_shutdown(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        in_disc = asyncio.Event()
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(
                hang_disconnect=True,
                block_disconnect=in_disc,
                disconnected_callback=disconnected_callback,
            )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish), patch.object(
            self.pkg, "COMMAND_TIMEOUT", 0.05
        ):
            ref = asyncio.create_task(coord.async_refresh_hegii(subs=(0x04,)))
            await asyncio.wait_for(in_disc.wait(), timeout=1.0)
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)
            ok = await asyncio.wait_for(ref, timeout=1.0)

        self.assertFalse(ok)
        self.assertEqual(coord.hegii_connection_status, "Disconnected")
        self.assertFalse(coord._close_tasks)
        self.assertFalse(coord._command_lock.locked())

    async def test_r3_m3_invalid_live_levels_abort_wash_and_dry(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            # wind_temp=0xFF, pressure=0xFF
            c = _FakeBleakClient(
                level_reply=bytes([0, 4, 0xFF, 1, 0xFF, 1, 2, 3, 0]),
                disconnected_callback=disconnected_callback,
            )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            wash_ok = await coord.send_toilet_command(hegii.HEGII_CMD_BUTT_WASH, None)
            dry_ok = await coord.send_toilet_command(hegii.HEGII_CMD_BLOW_DRY, None)

        self.assertFalse(wash_ok)
        self.assertFalse(dry_ok)
        self.assertEqual(coord.hegii_connection_status, "Disconnected")
        sent_cmds = [hegii.parse_hegii_frame(w).cmd for c in holder for w in c.written]
        self.assertEqual(sent_cmds, [0xA6, 0xA6])

    async def test_r3_m4_hegii_blocked_writes_timeout_in_all_paths(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(
                block_write=asyncio.Event(),
                disconnected_callback=disconnected_callback,
            )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish), patch.object(
            self.pkg, "COMMAND_TIMEOUT", 0.05
        ), patch.object(self.pkg, "HEGII_QUERY_WAIT_TIMEOUT", 0.08):
            t0 = asyncio.get_running_loop().time()
            self.assertFalse(await coord.async_refresh_hegii(subs=(0x04,)))
            self.assertFalse(await coord.send_toilet_command(hegii.HEGII_CMD_FLUSH, 1))
            self.assertFalse(await coord.send_raw_command(b"\x01\x02"))
            elapsed = asyncio.get_running_loop().time() - t0

        self.assertLess(elapsed, 1.0)
        self.assertFalse(coord._command_lock.locked())
        self.assertTrue(all(c.disconnected for c in holder))

    async def test_r3_m5_eager_task_factory_close_tasks_clean(self) -> None:
        loop = asyncio.get_running_loop()
        old_factory = loop.get_task_factory()
        loop.set_task_factory(asyncio.eager_task_factory)
        try:
            coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
            fake = _FakeBleakClient(disconnected_callback=coord._handle_disconnect)
            fake.is_connected = False
            coord._client = fake
            coord._is_connected = True
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)
            self.assertFalse(coord._close_tasks)
        finally:
            loop.set_task_factory(old_factory)

    async def test_r3_m1_minor_old_disconnect_callback_cannot_abort_new_session(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        s2_in_start = asyncio.Event()
        s2_release = asyncio.Event()
        holder: list[_FakeBleakClient] = []
        cbs: list[Any] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            cbs.append(disconnected_callback)
            if len(holder) == 0:
                c = _FakeBleakClient(disconnected_callback=disconnected_callback)
            else:
                c = _FakeBleakClient(
                    block_start_notify=s2_in_start,
                    block_start_notify_release=s2_release,
                    disconnected_callback=disconnected_callback,
                )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            self.assertTrue(await coord.async_refresh_hegii(subs=(0x04,)))
            t2 = asyncio.create_task(coord.async_refresh_hegii(subs=(0x04,)))
            await asyncio.wait_for(s2_in_start.wait(), timeout=1.0)
            # Fire session 1's delayed disconnect callback during session 2's start_notify
            cbs[0](holder[0])
            s2_release.set()
            ok2 = await asyncio.wait_for(t2, timeout=1.0)

        self.assertTrue(ok2)
        self.assertEqual(len(holder[1].written), 1)

    async def test_r3_m2_minor_dm_sks_reconnect_scheduled_when_cleanup_cancelled(self) -> None:
        for model_id in ("dm_smart_toilet", "sks_toilet"):
            entry = types.SimpleNamespace(
                entry_id=f"{model_id}-r3",
                data={"name": model_id, "mac_address": "AA:BB:CC:DD:EE:33", "model": model_id},
            )
            hass = types.SimpleNamespace(loop=asyncio.get_running_loop())
            coord = self.pkg.SmartToiletCoordinator(hass, entry)
            in_disc = asyncio.Event()
            fake = _FakeBleakClient(
                fail_write=True,
                block_disconnect=in_disc,
                disconnected_callback=coord._handle_disconnect,
            )
            coord._client = fake
            coord._is_connected = True
            coord._write_char_uuid = hegii.HEGII_WRITE_UUID

            wr = asyncio.create_task(coord.send_raw_command(b"\xAA\x08\x02\x07\x00\x00\x00\xBB"))
            await asyncio.wait_for(in_disc.wait(), timeout=1.0)
            wr.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await wr

            self.assertIsNotNone(coord._reconnect_task)
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)
            self.assertTrue(fake.disconnected)

    async def test_r3_bonus_cancel_level_write_during_readback_clears_cached_level(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        coord.hegii_state.levels["seat_temp"] = 5
        entered_write = asyncio.Event()

        class _SlowReadbackClient(_FakeBleakClient):
            async def write_gatt_char(self, uuid, data, response=False):
                raw = bytes(data)
                self.written.append(raw)
                parsed = hegii.parse_hegii_frame(raw)
                if parsed and parsed.cmd == hegii.HEGII_CMD_SEAT_TEMP:
                    entered_write.set()
                    return
                await super().write_gatt_char(uuid, data, response=response)

        holder: list[_SlowReadbackClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _SlowReadbackClient(disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish), patch.object(
            self.pkg, "HEGII_POST_WRITE_DELAY", 5.0
        ):
            task = asyncio.create_task(coord.send_toilet_command(hegii.HEGII_CMD_SEAT_TEMP, 1))
            await asyncio.wait_for(entered_write.wait(), timeout=1.0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertNotIn("seat_temp", coord.hegii_state.levels)
        self.assertTrue(holder[0].disconnected)

    async def test_r4_m1_blocked_start_notify_aborts_on_disconnect_and_timeout(self) -> None:
        # Case 1: Active disconnect callback unblocks start_notify so queued Stop executes
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        entered = asyncio.Event()
        holder: list[_FakeBleakClient] = []
        cbs: list[Any] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            cbs.append(disconnected_callback)
            if len(holder) == 0:
                c = _FakeBleakClient(block_start_notify=entered, disconnected_callback=disconnected_callback)
            else:
                c = _FakeBleakClient(disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ref = asyncio.create_task(coord.async_refresh_hegii(subs=(0x04,)))
            await asyncio.wait_for(entered.wait(), timeout=1.0)
            stop = asyncio.create_task(coord.send_toilet_command(hegii.HEGII_CMD_STOP, 1))
            await asyncio.sleep(0)
            cbs[0](holder[0])
            ref_ok, stop_ok = await asyncio.wait_for(asyncio.gather(ref, stop), timeout=1.0)

        self.assertFalse(ref_ok)
        self.assertTrue(stop_ok)
        self.assertTrue(holder[0].disconnected)
        self.assertEqual(hegii.parse_hegii_frame(holder[1].written[0]).cmd, hegii.HEGII_CMD_STOP)

        # Case 2: No disconnect callback -> start_notify times out and releases lock
        coord2 = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        holder2: list[_FakeBleakClient] = []

        async def fake_est_timeout(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(block_start_notify=asyncio.Event(), disconnected_callback=disconnected_callback)
            holder2.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_est_timeout), patch.object(
            self.pkg, "COMMAND_TIMEOUT", 0.05
        ):
            ok = await asyncio.wait_for(coord2.async_refresh_hegii(subs=(0x04,)), timeout=1.0)

        self.assertFalse(ok)
        self.assertTrue(holder2[0].disconnected)
        self.assertFalse(coord2._command_lock.locked())

    async def test_r4_m2_backend_cancelled_disconnect_retains_client_for_retry(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(
                cancel_disconnect_once=(len(holder) == 0),
                disconnected_callback=disconnected_callback,
            )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ok1 = await coord.async_refresh_hegii(subs=(0x04,))
            self.assertFalse(ok1)
            self.assertEqual(coord.hegii_connection_status, "Disconnected")
            self.assertIsNone(coord._client)
            self.assertIn(id(holder[0]), coord._failed_clients)
            # Second refresh retries client 0 (which succeeds), then opens client 1
            ok2 = await coord.async_refresh_hegii(subs=(0x04,))
            self.assertTrue(ok2)

        self.assertFalse(holder[0].is_connected)
        self.assertEqual(holder[0].disconnect_attempts, 2)
        self.assertFalse(holder[1].is_connected)
        self.assertFalse(coord._failed_clients)

    async def test_r4_m3_successful_retry_allows_queued_stop(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        in_disc = asyncio.Event()
        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            if len(holder) == 0:
                c = _FakeBleakClient(
                    block_disconnect=in_disc,
                    fail_disconnect_times=1,
                    disconnected_callback=disconnected_callback,
                )
            else:
                c = _FakeBleakClient(disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ref = asyncio.create_task(coord.async_refresh_hegii(subs=(0x04,)))
            await asyncio.wait_for(in_disc.wait(), timeout=1.0)
            ref.cancel()
            await asyncio.gather(ref, return_exceptions=True)
            # Retry of client 0 fails once inside pending close, succeeds on retry, then Stop runs
            stop_ok = await asyncio.wait_for(
                coord.send_toilet_command(hegii.HEGII_CMD_STOP, 1), timeout=1.0
            )

        self.assertTrue(stop_ok)
        self.assertFalse(holder[0].is_connected)
        self.assertEqual(holder[0].disconnect_attempts, 2)
        self.assertEqual(len(holder), 2)
        self.assertEqual(hegii.parse_hegii_frame(holder[1].written[0]).cmd, hegii.HEGII_CMD_STOP)

    async def test_r4_m4_dm_sks_blocks_overlap_and_retries_shutdown_disconnect(self) -> None:
        for model_id in ("dm_smart_toilet", "sks_toilet"):
            entry = types.SimpleNamespace(
                entry_id=f"{model_id}-r4",
                data={"name": model_id, "mac_address": "AA:BB:CC:DD:EE:44", "model": model_id},
            )
            hass = types.SimpleNamespace(loop=asyncio.get_running_loop())
            coord = self.pkg.SmartToiletCoordinator(hass, entry)
            old_client = _FakeBleakClient(
                fail_write=True,
                fail_disconnect_times=2,
                disconnected_callback=coord._handle_disconnect,
            )
            coord._client = old_client
            coord._is_connected = True
            coord._write_char_uuid = hegii.HEGII_WRITE_UUID
            new_clients: list[_FakeBleakClient] = []

            async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
                c = _FakeBleakClient(disconnected_callback=disconnected_callback)
                new_clients.append(c)
                return c

            with patch.object(self.pkg, "establish_connection", fake_establish), patch.object(
                coord, "_schedule_reconnect"
            ):
                self.assertFalse(await coord.send_raw_command(b"\xAA\x08\x02\x07\x00\x00\x00\xBB"))
                self.assertTrue(old_client.is_connected)
                # Second command must NOT establish a new client while old_client still fails disconnect
                self.assertFalse(await coord.send_raw_command(b"\xAA\x08\x02\x07\x00\x00\x00\xBB"))
                self.assertEqual(new_clients, [])

            # Next shutdown retries old_client (3rd attempt succeeds)
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)
            self.assertFalse(old_client.is_connected)
            self.assertEqual(old_client.disconnect_attempts, 3)

        # First-time shutdown failure on current client must be retried once
        dm_entry = types.SimpleNamespace(
            entry_id="dm-r4-shutdown",
            data={"name": "DM", "mac_address": "AA:BB:CC:DD:EE:55", "model": "dm_smart_toilet"},
        )
        coord2 = self.pkg.SmartToiletCoordinator(self.hass, dm_entry)
        flaky = _FakeBleakClient(fail_disconnect_times=1, disconnected_callback=coord2._handle_disconnect)
        coord2._client = flaky
        coord2._is_connected = True
        await asyncio.wait_for(coord2.async_disconnect(), timeout=1.0)
        self.assertFalse(flaky.is_connected)
        self.assertEqual(flaky.disconnect_attempts, 2)

    async def test_r4_m1_minor_cancel_during_stop_notify_publishes_state_update(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        in_stop = asyncio.Event()
        published: list[str] = []
        orig_update = coord.async_set_updated_data

        def spy_update(data):
            published.append(coord.hegii_connection_status)
            return orig_update(data)

        coord.async_set_updated_data = spy_update

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(block_stop_notify=in_stop, disconnected_callback=disconnected_callback)

        with patch.object(self.pkg, "establish_connection", fake_establish):
            task = asyncio.create_task(coord.async_refresh_hegii(subs=(0x04,)))
            await asyncio.wait_for(in_stop.wait(), timeout=1.0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertTrue(published)
        self.assertNotEqual(published[-1], "Connected")

    async def test_r4_m2_minor_unconfirmed_switch_invalidates_only_that_bit(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        coord.hegii_state.auto_set_mask = 0x00000000  # all OFF (except silent_mode inverted)

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(
                disconnect_on_first_query=True,
                disconnected_callback=disconnected_callback,
            )

        with patch.object(self.pkg, "establish_connection", fake_establish), patch.object(
            self.pkg, "HEGII_POST_WRITE_DELAY", 0.01
        ):
            ok = await coord.send_toilet_command(hegii.HEGII_CMD_ENERGY_SAVING, 1)

        self.assertFalse(ok)
        self.assertIsNone(coord.hegii_state.get_switch_state("energy_saving"))
        # Unrelated switch sharing auto_set_mask remains readable until next 0xA6 0x05 poll
        self.assertFalse(coord.hegii_state.get_switch_state("ambient_light"))

        # Subsequent valid 0xA6 0x05 clears invalidation
        frame = hegii.parse_hegii_frame(
            hegii.build_hegii_frame(
                0xA6, 0x05, (1 << 8).to_bytes(4, "little"), direction=hegii.HEGII_DIR_RESPONSE
            )
        )
        hegii.apply_hegii_frame(coord.hegii_state, frame)
        self.assertTrue(coord.hegii_state.get_switch_state("energy_saving"))

    async def test_r4_m3_minor_invalid_levels_filtered_from_state(self) -> None:
        state = hegii.HegiiState()
        state.levels["pressure"] = 3
        state.levels["wind_temp"] = 2
        bad = hegii.parse_hegii_frame(
            hegii.build_hegii_frame(
                0xA6, 0x04, bytes([0, 4, 0xFF, 1, 0xFF, 1, 2, 3, 0]),
                direction=hegii.HEGII_DIR_RESPONSE,
            )
        )
        self.assertTrue(hegii.apply_hegii_frame(state, bad))
        self.assertIsNone(state.get_level("pressure"))
        self.assertIsNone(state.get_level("wind_temp"))
        self.assertEqual(state.get_level("water_temp"), 4)
        self.assertEqual(state.get_level("seat_temp"), 1)
        # Direct injection of out-of-range value is also hidden by get_level
        state.levels["pressure"] = 255
        self.assertIsNone(state.get_level("pressure"))

    async def test_r4_m4_minor_historical_caller_cancel_not_treated_as_new_cancel(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        entered = asyncio.Event()
        caller_cancelled = False

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            entered.set()
            await asyncio.sleep(10)

        async def caller_with_stale_cancel_count():
            nonlocal caller_cancelled
            # Simulate a caller that caught CancelledError earlier without calling uncancel()
            current = asyncio.current_task()
            assert current is not None
            current.cancel()
            try:
                await asyncio.sleep(0)
            except asyncio.CancelledError:
                pass
            try:
                return await coord.send_toilet_command(hegii.HEGII_CMD_FLUSH, 1)
            except asyncio.CancelledError:
                caller_cancelled = True
                raise

        with patch.object(self.pkg, "establish_connection", fake_establish):
            caller = asyncio.create_task(caller_with_stale_cancel_count())
            await asyncio.wait_for(entered.wait(), timeout=1.0)
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)
            res = await asyncio.wait_for(caller, timeout=1.0)

        self.assertFalse(caller_cancelled)
        self.assertFalse(res)

    async def test_r5_m1_pending_caller_cancel_never_executes_write(self) -> None:
        for factory in (None, asyncio.eager_task_factory):
            loop = asyncio.get_running_loop()
            old_factory = loop.get_task_factory()
            loop.set_task_factory(factory)
            try:
                # Hegii pending cancellation while command lock is held
                coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
                holder: list[_FakeBleakClient] = []

                async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
                    c = _FakeBleakClient(disconnected_callback=disconnected_callback)
                    holder.append(c)
                    return c

                with patch.object(self.pkg, "establish_connection", fake_establish):
                    await coord._command_lock.acquire()

                    async def pending_caller():
                        asyncio.current_task().cancel()
                        return await coord.send_toilet_command(hegii.HEGII_CMD_FLUSH, 1)

                    task = asyncio.create_task(pending_caller())
                    await asyncio.sleep(0)
                    coord._command_lock.release()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(task, timeout=1.0)

                self.assertEqual(holder, [])

                # DM and SKS pending cancellation
                for model_id in ("dm_smart_toilet", "sks_toilet"):
                    entry = types.SimpleNamespace(
                        entry_id=f"{model_id}-r5-m1",
                        data={"name": model_id, "mac_address": "AA:BB:CC:DD:EE:66", "model": model_id},
                    )
                    coord_ds = self.pkg.SmartToiletCoordinator(self.hass, entry)
                    fake = _FakeBleakClient(disconnected_callback=coord_ds._handle_disconnect)
                    coord_ds._client = fake
                    coord_ds._is_connected = True
                    coord_ds._write_char_uuid = hegii.HEGII_WRITE_UUID

                    async def pending_raw():
                        asyncio.current_task().cancel()
                        return await coord_ds.send_raw_command(b"\xAA\x08\x02\x07\x00\x00\x00\xBB")

                    task_ds = asyncio.create_task(pending_raw())
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(task_ds, timeout=1.0)
                    self.assertEqual(fake.written, [])
            finally:
                loop.set_task_factory(old_factory)

    async def test_r5_m2_dm_sks_init_exception_disconnects_client(self) -> None:
        for model_id in ("dm_smart_toilet", "sks_toilet"):
            entry = types.SimpleNamespace(
                entry_id=f"{model_id}-r5-m2",
                data={"name": model_id, "mac_address": "AA:BB:CC:DD:EE:77", "model": model_id},
            )
            hass = types.SimpleNamespace(loop=asyncio.get_running_loop())
            coord = self.pkg.SmartToiletCoordinator(hass, entry)
            bad_client = _FakeBleakClient(disconnected_callback=coord._handle_disconnect)
            good_client = _FakeBleakClient(disconnected_callback=coord._handle_disconnect)
            clients = [bad_client, good_client]
            idx = {"n": 0}

            async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
                c = clients[idx["n"]]
                idx["n"] += 1
                return c

            with patch.object(self.pkg, "establish_connection", fake_establish), patch.object(
                coord, "_find_write_char", side_effect=[RuntimeError("services boom"), hegii.HEGII_WRITE_UUID]
            ), patch.object(coord, "_schedule_reconnect"):
                await coord.async_connect()
                self.assertTrue(bad_client.disconnected)
                self.assertFalse(coord.is_connected)
                await coord.async_connect()
                self.assertTrue(coord.is_connected)
                await coord.async_disconnect()

            self.assertTrue(bad_client.disconnected)
            self.assertTrue(good_client.disconnected)

    async def test_r5_m1_minor_dm_sks_write_error_publishes_disconnect(self) -> None:
        for model_id in ("dm_smart_toilet", "sks_toilet"):
            entry = types.SimpleNamespace(
                entry_id=f"{model_id}-r5-minor1",
                data={"name": model_id, "mac_address": "AA:BB:CC:DD:EE:88", "model": model_id},
            )
            coord = self.pkg.SmartToiletCoordinator(self.hass, entry)
            published: list[bool] = []
            orig_update = coord.async_set_updated_data
            coord.async_set_updated_data = lambda d: (published.append(coord.is_connected), orig_update(d))
            fake = _FakeBleakClient(fail_write=True, disconnected_callback=coord._handle_disconnect)
            coord._client = fake
            coord._is_connected = True
            coord._write_char_uuid = hegii.HEGII_WRITE_UUID

            with patch.object(coord, "_schedule_reconnect"):
                self.assertFalse(await coord.send_raw_command(b"\xAA\x08\x02\x07\x00\x00\x00\xBB"))

            self.assertTrue(published)
            self.assertFalse(published[-1])
            self.assertTrue(fake.disconnected)

    async def test_r5_m2_minor_backend_cancelled_start_notify_sets_disconnected(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)

        class _CancelSubscribeClient(_FakeBleakClient):
            async def start_notify(self, uuid, cb):
                fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
                fut.cancel()
                await fut

        holder: list[_FakeBleakClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = (
                _FakeBleakClient(disconnected_callback=disconnected_callback)
                if len(holder) == 0
                else _CancelSubscribeClient(disconnected_callback=disconnected_callback)
            )
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            self.assertTrue(await coord.async_refresh_hegii(subs=(0x04,)))
            self.assertEqual(coord.hegii_connection_status, "Standby")
            self.assertFalse(await coord.async_refresh_hegii(subs=(0x04,)))

        self.assertEqual(coord.hegii_connection_status, "Disconnected")
        self.assertTrue(holder[1].disconnected)

    async def test_r5_m3_minor_is_connected_getter_error_retains_client(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)

        class _BrokenStatusClient(_FakeBleakClient):
            def __init__(self, **kw):
                super().__init__(**kw)
                self._broken = False

            @property
            def is_connected(self):
                if self._broken:
                    raise RuntimeError("status getter failed")
                return self._conn

            @is_connected.setter
            def is_connected(self, val):
                self._conn = val

            async def disconnect(self):
                self._broken = True
                fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
                fut.cancel()
                await fut

        holder: list[_BrokenStatusClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _BrokenStatusClient(disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ok = await coord.async_refresh_hegii(subs=(0x04,))
            self.assertFalse(ok)
            self.assertIn(id(holder[0]), coord._failed_clients)
            # Second refresh must refuse to open a competing session while client 0 status is unreadable
            ok2 = await coord.async_refresh_hegii(subs=(0x04,))
            self.assertFalse(ok2)

        self.assertEqual(len(holder), 1)
        self.assertEqual(coord.hegii_connection_status, "Disconnected")

    async def test_r6_m1_is_connected_attribute_error_still_disconnects_and_retains(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)

        class _AttrErrorStatusClient(_FakeBleakClient):
            def __init__(self, **kw):
                super().__init__(**kw)
                self._broken = False

            @property
            def is_connected(self):
                if self._broken:
                    raise AttributeError("backend attribute lost")
                return self._conn

            @is_connected.setter
            def is_connected(self, val):
                self._conn = val

            async def stop_notify(self, uuid):
                await super().stop_notify(uuid)
                self._broken = True

        holder: list[_AttrErrorStatusClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _AttrErrorStatusClient(disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ok = await coord.async_refresh_hegii(subs=(0x04,))
            self.assertFalse(ok)
            self.assertEqual(holder[0].disconnect_attempts, 1)
            self.assertIn(id(holder[0]), coord._failed_clients)
            self.assertEqual(coord.hegii_connection_status, "Disconnected")

            # Second refresh must refuse to open another client while status stays unreadable
            ok2 = await coord.async_refresh_hegii(subs=(0x04,))
            self.assertFalse(ok2)

        self.assertEqual(len(holder), 1)

    async def test_r6_m2_hegii_listener_error_on_open_still_closes_client(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        holder: list[_FakeBleakClient] = []
        orig_update = coord.async_set_updated_data
        raised = {"done": False}

        def flaky_update(data):
            if not raised["done"]:
                raised["done"] = True
                raise RuntimeError("listener boom")
            return orig_update(data)

        coord.async_set_updated_data = flaky_update

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FakeBleakClient(disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            ok = await coord.async_refresh_hegii(subs=(0x04,))

        self.assertFalse(ok)
        self.assertTrue(holder[0].disconnected)
        self.assertEqual(coord.hegii_connection_status, "Disconnected")
        self.assertIsNone(coord._client)

    async def test_r6_m1_minor_poll_survives_is_connected_getter_error(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        coord._hegii_poll_interval = 0.01

        class _FailStatusAfterStopClient(_FakeBleakClient):
            def __init__(self, **kw):
                super().__init__(**kw)
                self._broken = False

            @property
            def is_connected(self):
                if self._broken:
                    raise RuntimeError("status boom")
                return self._conn

            @is_connected.setter
            def is_connected(self, val):
                self._conn = val

            async def stop_notify(self, uuid):
                await super().stop_notify(uuid)
                self._broken = True

        holder: list[_FailStatusAfterStopClient] = []

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            c = _FailStatusAfterStopClient(disconnected_callback=disconnected_callback)
            holder.append(c)
            return c

        with patch.object(self.pkg, "establish_connection", fake_establish):
            poll_task = asyncio.create_task(coord._hegii_poll_loop())
            await asyncio.sleep(0.05)
            self.assertFalse(poll_task.done())
            coord._hegii_poll_task = poll_task
            await asyncio.wait_for(coord.async_disconnect(), timeout=1.0)

        self.assertTrue(holder[0].disconnected)
        self.assertTrue(poll_task.done())

    async def test_r6_m2_dm_sks_write_error_listener_boom_still_disconnects(self) -> None:
        for model_id in ("dm_smart_toilet", "sks_toilet"):
            entry = types.SimpleNamespace(
                entry_id=f"{model_id}-r6-m2",
                data={"name": model_id, "mac_address": "AA:BB:CC:DD:EE:99", "model": model_id},
            )
            coord = self.pkg.SmartToiletCoordinator(self.hass, entry)
            orig_update = coord.async_set_updated_data
            raised = {"done": False}

            def flaky_update(data):
                if not raised["done"]:
                    raised["done"] = True
                    raise RuntimeError("listener boom")
                return orig_update(data)

            coord.async_set_updated_data = flaky_update
            fake = _FakeBleakClient(fail_write=True, disconnected_callback=coord._handle_disconnect)
            coord._client = fake
            coord._is_connected = True
            coord._write_char_uuid = hegii.HEGII_WRITE_UUID

            with patch.object(coord, "_schedule_reconnect"):
                self.assertFalse(await coord.send_raw_command(b"\xAA\x08\x02\x07\x00\x00\x00\xBB"))

            self.assertTrue(fake.disconnected)
            self.assertFalse(coord.is_connected)

    async def test_r6_m3_cancelled_dm_temp_does_not_leak_into_next_command(self) -> None:
        dm_entry = types.SimpleNamespace(
            entry_id="dm-r6-m3",
            data={"name": "DM", "mac_address": "AA:BB:CC:DD:EE:AA", "model": "dm_smart_toilet"},
        )
        coord = self.pkg.SmartToiletCoordinator(self.hass, dm_entry)
        fake = _FakeBleakClient(disconnected_callback=coord._handle_disconnect)
        coord._client = fake
        coord._is_connected = True
        coord._write_char_uuid = hegii.HEGII_WRITE_UUID

        async def cancelled_seat_temp():
            asyncio.current_task().cancel()
            return await coord.send_toilet_command(self.pkg.DM_FUNC_SEAT_TEMP, 3)

        task = asyncio.create_task(cancelled_seat_temp())
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1.0)

        self.assertEqual(coord._dm_seat_temp, 0)
        self.assertEqual(coord._last_values["seat_temp"], 0)
        self.assertEqual(fake.written, [])

        # Subsequent flush must carry original seat_temp=0, not cancelled 3
        self.assertTrue(await coord.send_toilet_command(0x07))
        self.assertEqual(len(fake.written), 1)
        self.assertEqual(fake.written[0][6], 0)

    async def test_hegii_connection_status_no_transient_connected_on_poll(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        published: list[tuple[str, bool]] = []
        orig_update = coord.async_set_updated_data

        def spy_update(data):
            published.append((coord.hegii_connection_status, coord.is_connected))
            return orig_update(data)

        coord.async_set_updated_data = spy_update

        async def fake_establish(cls, dev, addr, disconnected_callback=None, **kw):
            return _FakeBleakClient(disconnected_callback=disconnected_callback)

        with patch.object(self.pkg, "establish_connection", fake_establish):
            self.assertTrue(await coord.async_refresh_hegii(subs=(0x04,)))
            published.clear()
            self.assertTrue(await coord.async_refresh_hegii(subs=(0x04,)))

        self.assertTrue(published)
        self.assertTrue(any(conn for _, conn in published))
        self.assertEqual({status for status, _ in published}, {"Standby"})

    async def test_update_hegii_device_registry_prefers_by_identifier(self) -> None:
        coord = self.pkg.SmartToiletCoordinator(self.hass, self.entry)
        coord._hegii_state.main_type = 28
        coord._hegii_state.sub_type = 8
        coord._hegii_state.main_brd = 100
        coord._hegii_state.recv_brd = 101
        calls: list[tuple] = []

        class _ModernDevReg:
            def __init__(self):
                self.updates = []
                self.device = types.SimpleNamespace(id="dev-modern")

            def async_get_device_by_identifier(self, identifier, config_entry_id):
                calls.append(("by_identifier", identifier, config_entry_id))
                return self.device

            def async_update_device(self, device_id, **kwargs):
                self.updates.append((device_id, kwargs))

        modern_reg = _ModernDevReg()
        with patch.object(self.pkg.dr, "async_get", return_value=modern_reg):
            coord._update_hegii_device_registry()

        self.assertEqual(
            calls,
            [("by_identifier", (self.pkg.DOMAIN, self.entry.data["mac_address"]), self.entry.entry_id)],
        )
        self.assertEqual(len(modern_reg.updates), 1)
        self.assertEqual(modern_reg.updates[0][0], "dev-modern")


if __name__ == "__main__":
    unittest.main()
