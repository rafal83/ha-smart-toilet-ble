"""Clean-room Hegii (恒洁) BLE protocol implementation.

Pure-Python module with no Home Assistant dependency so frame encoding,
decoding, advertisement parsing, and model lookup can be unit-tested standalone.

Only H5_HCE890A01 (main_type=28, sub_type=8; MainBrd V115 / RecvBrd V108) has
been verified on physical hardware. Other models in HEGII_MODELS are provided
on a best-effort basis because they share the same 0x2E00/0x2E10/0x2E11 GATT
service and 0xAA frame protocol.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

# GATT UUIDs
HEGII_SERVICE_UUID = "00002e00-0000-1000-8000-00805f9b34fb"
HEGII_NOTIFY_UUID = "00002e10-0000-1000-8000-00805f9b34fb"
HEGII_WRITE_UUID = "00002e11-0000-1000-8000-00805f9b34fb"

# Advertisement identifiers
HEGII_ADV_PREFIXES = ("HG_",)
HEGII_MFG_ID = 0xABCD  # Little-endian CD AB in raw advertisements

# Frame constants
HEGII_FRAME_HEADER = 0xAA
HEGII_PROTO_VER = 0x01
HEGII_FRAME_CONST_2 = 0x20
HEGII_FRAME_CONST_3 = 0x01
HEGII_DIR_REQUEST = 0x0C
HEGII_DIR_RESPONSE = 0x0B

# System / query command and subcommands
HEGII_CMD_SYSTEM = 0xA6
HEGII_SUB_STATUS = 0x03
HEGII_SUB_LEVEL = 0x04
HEGII_SUB_AUTO_SET = 0x05
HEGII_SUB_TRIG = 0x06
HEGII_SUB_VERSION = 0x07
HEGII_SUB_STATS = 0x08
HEGII_SUB_ERROR = 0x09
HEGII_SUB_UUID_SN = 0x0A
HEGII_SUB_TIME_SYNC = 0x0B

# Default read-only query sequence (0x0A omitted: no reply observed on V115)
HEGII_QUERY_SEQUENCE: tuple[int, ...] = (
    HEGII_SUB_VERSION,
    HEGII_SUB_LEVEL,
    HEGII_SUB_AUTO_SET,
    HEGII_SUB_STATUS,
    HEGII_SUB_ERROR,
    HEGII_SUB_STATS,
)

# Full refresh requires levels and auto settings; missing status/version/stats/
# error replies are tolerated so models that do not implement every subcommand
# still report Standby instead of Disconnected.
HEGII_MANDATORY_SUBS: frozenset[int] = frozenset({
    HEGII_SUB_LEVEL,
    HEGII_SUB_AUTO_SET,
})
HEGII_OPTIONAL_SUBS: frozenset[int] = frozenset({
    HEGII_SUB_VERSION,
    HEGII_SUB_STATUS,
    HEGII_SUB_ERROR,
    HEGII_SUB_STATS,
})

# Control command opcodes (level sliders)
HEGII_CMD_POSITION = 0x0F
HEGII_CMD_WATER_TEMP = 0x15
HEGII_CMD_SEAT_TEMP = 0x16
HEGII_CMD_WIND_TEMP = 0x18
HEGII_CMD_WATER_PRESSURE = 0x19
HEGII_CMD_RADAR_LEVEL = 0x1B

# Control command opcodes (actions / buttons)
HEGII_CMD_STOP = 0x00
HEGII_CMD_FLUSH = 0x01
HEGII_CMD_SMALL_FLUSH = 0x02
HEGII_CMD_COVER = 0x04
HEGII_CMD_RING = 0x05
HEGII_CMD_CLOSE_COVER = 0x06
HEGII_CMD_POWER_WASH = 0x0B
HEGII_CMD_BUTT_WASH = 0x0D
HEGII_CMD_WOMEN_WASH = 0x0E
HEGII_CMD_MOVE_CLEAN = 0x10
HEGII_CMD_FOAM = 0x13
HEGII_CMD_COMFORT_WASH = 0x14
HEGII_CMD_BLOW_DRY = 0x17
HEGII_CMD_NIGHT_LIGHT = 0x1F
HEGII_CMD_NOZZLE_CLEAN = 0x29

# One-shot physical actions: never automatically retry after transmission.
HEGII_NON_IDEMPOTENT_CMDS: frozenset[int] = frozenset({
    HEGII_CMD_FLUSH,
    HEGII_CMD_SMALL_FLUSH,
    HEGII_CMD_COVER,
    HEGII_CMD_RING,
    HEGII_CMD_CLOSE_COVER,
    HEGII_CMD_POWER_WASH,
    HEGII_CMD_BUTT_WASH,
    HEGII_CMD_WOMEN_WASH,
    HEGII_CMD_MOVE_CLEAN,
    HEGII_CMD_FOAM,
    HEGII_CMD_COMFORT_WASH,
    HEGII_CMD_BLOW_DRY,
    HEGII_CMD_NIGHT_LIGHT,
    HEGII_CMD_NOZZLE_CLEAN,
})


class HegiiCommandOutcome(str, Enum):
    """Result classification for a Hegii command attempt."""

    CONFIRMED = "confirmed"
    TRANSMITTED = "transmitted"
    UNCONFIRMED = "unconfirmed"
    FAILED = "failed"


@dataclass(frozen=True)
class HegiiCommandResult:
    """Outcome of a single Hegii command attempt."""

    function: int | None
    outcome: HegiiCommandOutcome
    transmitted: bool
    confirmed: bool
    reason: str | None = None


# Control command opcodes (settings / switches)
HEGII_CMD_AUTO_OPEN_COVER = 0x20
HEGII_CMD_AUTO_FLUSH = 0x22
HEGII_CMD_SMART_SEAT_TEMP = 0x23
HEGII_CMD_ELECTROLYZED_WATER = 0x24
HEGII_CMD_AUTO_NIGHT_LIGHT = 0x25
HEGII_CMD_ENERGY_SAVING = 0x26
HEGII_CMD_AUTO_DEODORIZER = 0x27
HEGII_CMD_BUZZER = 0x28  # Note: inverted relative to silent_mode (0=silent ON, 1=silent OFF)
HEGII_CMD_FOOT_SENSOR = 0x2A
HEGII_CMD_MOISTURIZE = 0x2B
HEGII_CMD_HOLIDAY_MODE = 0x2C
HEGII_CMD_CLOSE_COVER_FLUSH = 0x2D
HEGII_CMD_AUTO_FOAM = 0x2E
HEGII_CMD_AMBIENT_LIGHT = 0x2F
HEGII_CMD_EMPTY_CLEAN_TUBE = 0x30
HEGII_CMD_MALE_URINE_FLUSH = 0x34

# Switch entity id -> (AutoSetBits bit index, inverted)
HEGII_SWITCH_BITS: dict[str, tuple[int, bool]] = {
    "auto_open_cover": (0, False),
    "auto_flush": (2, False),
    "smart_seat_temp": (3, False),
    "electrolyzed_water": (4, False),
    "auto_night_light": (7, False),
    "energy_saving": (8, False),
    "auto_deodorizer": (9, False),
    "silent_mode": (10, True),  # bit 10 is Buzzer
    "moisturize": (12, False),
    "holiday_mode": (13, False),
    "foot_sensor": (14, False),
    "male_urine_flush": (15, False),
    "close_cover_flush": (16, False),
    "auto_foam": (17, False),
    "ambient_light": (18, False),
    "empty_clean_tube": (19, False),
}

# Level command opcode -> HegiiState attribute key
HEGII_LEVEL_CMD_TO_KEY: dict[int, str] = {
    HEGII_CMD_WATER_TEMP: "water_temp",
    HEGII_CMD_WIND_TEMP: "wind_temp",
    HEGII_CMD_SEAT_TEMP: "seat_temp",
    HEGII_CMD_WATER_PRESSURE: "pressure",
    HEGII_CMD_POSITION: "position",
    HEGII_CMD_RADAR_LEVEL: "radar_level",
}

HEGII_LEVEL_BOUNDS: dict[str, tuple[int, int]] = {
    "water_temp": (0, 5),
    "wind_temp": (0, 5),
    "seat_temp": (0, 5),
    "pressure": (1, 5),
    "position": (1, 5),
    "flush_pwr": (1, 5),
    "radar_level": (1, 5),
}

# Commands that modify AutoSetBits (poll 0xA6 0x05 afterwards to confirm)
# Mapping: command opcode -> AutoSetBits bit index
HEGII_SWITCH_CMD_BITS: dict[int, int] = {
    HEGII_CMD_AUTO_OPEN_COVER: 0,
    HEGII_CMD_AUTO_FLUSH: 2,
    HEGII_CMD_SMART_SEAT_TEMP: 3,
    HEGII_CMD_ELECTROLYZED_WATER: 4,
    HEGII_CMD_AUTO_NIGHT_LIGHT: 7,
    HEGII_CMD_ENERGY_SAVING: 8,
    HEGII_CMD_AUTO_DEODORIZER: 9,
    HEGII_CMD_BUZZER: 10,  # Raw bit: 1=buzzer ON (silent OFF), 0=buzzer OFF (silent ON)
    HEGII_CMD_MOISTURIZE: 12,
    HEGII_CMD_HOLIDAY_MODE: 13,
    HEGII_CMD_FOOT_SENSOR: 14,
    HEGII_CMD_MALE_URINE_FLUSH: 15,
    HEGII_CMD_CLOSE_COVER_FLUSH: 16,
    HEGII_CMD_AUTO_FOAM: 17,
    HEGII_CMD_AMBIENT_LIGHT: 18,
    HEGII_CMD_EMPTY_CLEAN_TUBE: 19,
}

HEGII_AUTO_SET_CMDS: frozenset[int] = frozenset(HEGII_SWITCH_CMD_BITS.keys())

# Fault bit definitions (Error1, Error2, Error3)
HEGII_ERROR_BITS: tuple[tuple[int, int, str], ...] = (
    (0, 0x01, "in_water_temp_sensor"),
    (0, 0x02, "out_water_temp_sensor"),
    (0, 0x04, "env_temp_sensor"),
    (0, 0x08, "out_water_over_temp"),
    (0, 0x10, "no_flow_signal"),
    (0, 0x20, "clean_no_temp_change"),
    (0, 0x40, "seat_temp_sensor"),
    (0, 0x80, "explode_valve"),
    (1, 0x01, "comm_main_recv"),
    (1, 0x02, "comm_recv_disp"),
    (1, 0x04, "comm_recv_rotary"),
    (1, 0x08, "comm_recv_touch"),
    (1, 0x10, "comm_touch_seat"),
    (1, 0x20, "error2_reserved_b5"),
    (1, 0x40, "cover_motor"),
    (1, 0x80, "ring_motor"),
    (2, 0x01, "dry_fan"),
    (2, 0x02, "seat_over_temp"),
)


@dataclass(frozen=True)
class HegiiModelInfo:
    """Metadata for a Hegii (main_type, sub_type) hardware identifier."""

    main_type: int
    sub_type: int
    name: str
    series: str = ""
    verified: bool = False

    @property
    def display_name(self) -> str:
        if self.series and not self.name.startswith(self.series):
            return f"{self.series}_{self.name}"
        return self.name


# Best-effort catalog of Hegii BLE toilet identifiers sharing the 0x2E00 protocol.
# Only (28, 8) H5_HCE890A01 has been verified on physical hardware.
HEGII_MODELS: dict[tuple[int, int], HegiiModelInfo] = {
    (12, 0): HegiiModelInfo(12, 0, 'Q5A_HE860A', 'Q5'),
    (12, 1): HegiiModelInfo(12, 1, 'Q5_HE860B', 'Q5'),
    (12, 2): HegiiModelInfo(12, 2, 'Q5P_HE860C', 'Q5'),
    (25, 1): HegiiModelInfo(25, 1, 'HCE895A'),
    (25, 2): HegiiModelInfo(25, 2, 'HCE896A'),
    (25, 3): HegiiModelInfo(25, 3, 'HCE895B01'),
    (25, 4): HegiiModelInfo(25, 4, 'HCE899A01'),
    (25, 5): HegiiModelInfo(25, 5, 'HCE899B01'),
    (25, 6): HegiiModelInfo(25, 6, 'HCE711A01'),
    (28, 1): HegiiModelInfo(28, 1, 'HCE862A01'),
    (28, 2): HegiiModelInfo(28, 2, 'HCE889A01'),
    (28, 3): HegiiModelInfo(28, 3, 'HCE889B01'),
    (28, 6): HegiiModelInfo(28, 6, 'HCE898A01'),
    (28, 7): HegiiModelInfo(28, 7, 'HCE898B01'),
    (28, 8): HegiiModelInfo(28, 8, 'HCE890A01', 'H5', verified=True),
    (28, 9): HegiiModelInfo(28, 9, 'HCE891A01'),
    (28, 10): HegiiModelInfo(28, 10, 'HCE710A01'),
    (28, 11): HegiiModelInfo(28, 11, 'HCE710B01'),
    (28, 12): HegiiModelInfo(28, 12, 'HCE750A'),
    (28, 13): HegiiModelInfo(28, 13, 'HCE750B'),
    (28, 14): HegiiModelInfo(28, 14, 'DCE716A', 'H5'),
    (28, 15): HegiiModelInfo(28, 15, 'DCE716B'),
    (28, 16): HegiiModelInfo(28, 16, 'DCE716C'),
    (28, 17): HegiiModelInfo(28, 17, 'LCE721A', 'H5'),
    (28, 19): HegiiModelInfo(28, 19, 'DCE717A'),
    (28, 20): HegiiModelInfo(28, 20, 'DCE717B'),
    (28, 21): HegiiModelInfo(28, 21, 'DCE717C'),
    (28, 22): HegiiModelInfo(28, 22, 'JCE723A', 'H5'),
    (28, 23): HegiiModelInfo(28, 23, 'JCE726A', 'H5'),
    (28, 24): HegiiModelInfo(28, 24, 'DCE733A', 'H35'),
    (28, 25): HegiiModelInfo(28, 25, 'DCE733B', 'H35'),
    (28, 26): HegiiModelInfo(28, 26, 'DCE733C', 'H35'),
    (28, 27): HegiiModelInfo(28, 27, 'DCE733D', 'H35'),
    (28, 28): HegiiModelInfo(28, 28, 'LCE302A', 'H5'),
    (28, 29): HegiiModelInfo(28, 29, 'LCE302B', 'H5'),
    (28, 30): HegiiModelInfo(28, 30, 'LCE719B', 'H5'),
    (28, 31): HegiiModelInfo(28, 31, 'DCE732A', 'H35'),
    (28, 32): HegiiModelInfo(28, 32, 'DCE732B', 'H35'),
    (28, 33): HegiiModelInfo(28, 33, 'LCE819A02', 'H5'),
    (28, 34): HegiiModelInfo(28, 34, 'FCE754A', 'H5'),
    (28, 35): HegiiModelInfo(28, 35, 'FCE755A', 'H5'),
    (28, 36): HegiiModelInfo(28, 36, 'DCE898B02', 'H5'),
    (28, 37): HegiiModelInfo(28, 37, 'DCE944D', 'H35'),
    (28, 38): HegiiModelInfo(28, 38, 'DCE943B', 'H35'),
    (28, 39): HegiiModelInfo(28, 39, 'DCE954B', 'H35'),
    (28, 40): HegiiModelInfo(28, 40, 'JCE723A_JD', 'H5'),
    (28, 41): HegiiModelInfo(28, 41, 'DCE716A02', 'H5'),
    (28, 42): HegiiModelInfo(28, 42, 'DCE716B02', 'H5'),
    (28, 43): HegiiModelInfo(28, 43, 'DCE716C02', 'H5'),
    (28, 44): HegiiModelInfo(28, 44, 'DCE734A'),
    (28, 45): HegiiModelInfo(28, 45, 'DCE734B'),
    (28, 46): HegiiModelInfo(28, 46, 'DCE734C'),
    (28, 47): HegiiModelInfo(28, 47, 'DCE945B'),
    (28, 48): HegiiModelInfo(28, 48, 'DCE945C'),
    (28, 49): HegiiModelInfo(28, 49, 'DCE956C'),
    (28, 50): HegiiModelInfo(28, 50, 'JCE725A'),
    (28, 51): HegiiModelInfo(28, 51, 'GCE715A02'),
    (28, 52): HegiiModelInfo(28, 52, 'DCE735A'),
    (28, 53): HegiiModelInfo(28, 53, 'DCE735B'),
    (28, 54): HegiiModelInfo(28, 54, 'DCE735C'),
    (28, 55): HegiiModelInfo(28, 55, 'LCE719A02'),
    (28, 56): HegiiModelInfo(28, 56, 'LCE719B02'),
    (28, 57): HegiiModelInfo(28, 57, 'JCE723A02'),
    (28, 58): HegiiModelInfo(28, 58, 'FCE752A02'),
    (28, 59): HegiiModelInfo(28, 59, 'FCE752B02'),
    (28, 60): HegiiModelInfo(28, 60, 'DCE956B'),
    (28, 61): HegiiModelInfo(28, 61, 'DCE733D01'),
    (28, 62): HegiiModelInfo(28, 62, 'DCE944D01'),
    (28, 63): HegiiModelInfo(28, 63, 'DCE733E'),
    (28, 64): HegiiModelInfo(28, 64, 'DCE944E'),
    (28, 65): HegiiModelInfo(28, 65, 'DCE733E01'),
    (28, 66): HegiiModelInfo(28, 66, 'DCE944E01'),
    (28, 67): HegiiModelInfo(28, 67, 'LCE771A'),
    (28, 68): HegiiModelInfo(28, 68, 'LCE772A'),
    (28, 69): HegiiModelInfo(28, 69, 'JCE773A'),
    (28, 70): HegiiModelInfo(28, 70, 'DCE774A'),
    (28, 71): HegiiModelInfo(28, 71, 'GCE775A'),
    (28, 72): HegiiModelInfo(28, 72, 'GCE775B'),
    (28, 73): HegiiModelInfo(28, 73, 'DCE956D'),
    (28, 74): HegiiModelInfo(28, 74, 'JCE723A02(01)'),
    (28, 75): HegiiModelInfo(28, 75, 'DCE732A02'),
    (28, 76): HegiiModelInfo(28, 76, 'DCE732B02'),
    (28, 77): HegiiModelInfo(28, 77, 'DCE943B02'),
    (28, 78): HegiiModelInfo(28, 78, 'DCE954B02'),
    (28, 79): HegiiModelInfo(28, 79, 'DCE733A02'),
    (28, 80): HegiiModelInfo(28, 80, 'DCE733B02'),
    (28, 81): HegiiModelInfo(28, 81, 'DCE733C02'),
    (28, 82): HegiiModelInfo(28, 82, 'DCE733D02'),
    (28, 83): HegiiModelInfo(28, 83, 'DCE944D02'),
    (28, 84): HegiiModelInfo(28, 84, 'DCE733E02'),
    (28, 85): HegiiModelInfo(28, 85, 'DCE944E02'),
    (28, 86): HegiiModelInfo(28, 86, 'DCE733D02T'),
    (28, 87): HegiiModelInfo(28, 87, 'DCE944D02T'),
    (28, 88): HegiiModelInfo(28, 88, 'DCE733E02T'),
    (28, 89): HegiiModelInfo(28, 89, 'DCE944E02T'),
    (28, 90): HegiiModelInfo(28, 90, 'LCE771B'),
    (28, 91): HegiiModelInfo(28, 91, 'LCE719C02'),
    (28, 92): HegiiModelInfo(28, 92, 'JCE723B02'),
    (28, 93): HegiiModelInfo(28, 93, 'JCE723C02'),
    (28, 99): HegiiModelInfo(28, 99, 'HealthSmart', 'Health'),
    (28, 100): HegiiModelInfo(28, 100, '717TS'),
    (44, 1): HegiiModelInfo(44, 1, 'HCE860D', 'Q5'),
    (44, 2): HegiiModelInfo(44, 2, 'HCE860E', 'Q5'),
    (54, 1): HegiiModelInfo(54, 1, 'LCQ690A', 'Q7-2'),
    (54, 2): HegiiModelInfo(54, 2, 'LCQ686A'),
    (54, 52): HegiiModelInfo(54, 52, 'LCE712B', 'Q7-2'),
    (54, 53): HegiiModelInfo(54, 53, 'LCE712C', 'Q7-2'),
    (55, 1): HegiiModelInfo(55, 1, 'GCE713B'),
    (55, 2): HegiiModelInfo(55, 2, 'GCE713A'),
    (55, 3): HegiiModelInfo(55, 3, 'HCE312B01'),
    (55, 4): HegiiModelInfo(55, 4, 'HCE312P'),
    (55, 5): HegiiModelInfo(55, 5, 'HCE316A01'),
    (55, 6): HegiiModelInfo(55, 6, 'HCE315A01'),
    (55, 7): HegiiModelInfo(55, 7, 'HCE315B01'),
    (55, 8): HegiiModelInfo(55, 8, 'HCE722A'),
    (55, 20): HegiiModelInfo(55, 20, 'DCQ611A', 'M2-2'),
    (55, 21): HegiiModelInfo(55, 21, 'DCQ611B', 'M2-2'),
    (55, 22): HegiiModelInfo(55, 22, 'DCQ611C', 'M2-2'),
    (55, 23): HegiiModelInfo(55, 23, 'JCQ673A', 'M2-2'),
    (55, 24): HegiiModelInfo(55, 24, 'LCQ633A', 'M2-2'),
    (55, 25): HegiiModelInfo(55, 25, 'LCQ682A', 'M2-2'),
    (55, 26): HegiiModelInfo(55, 26, 'LCQ682B', 'M2-2'),
    (55, 27): HegiiModelInfo(55, 27, 'LCQ622A', 'M2-2'),
    (55, 28): HegiiModelInfo(55, 28, 'FCQ632A', 'M2-2'),
    (55, 29): HegiiModelInfo(55, 29, 'JCQ672A', 'M2-2'),
    (55, 30): HegiiModelInfo(55, 30, 'JCQ672B', 'M2-2'),
    (55, 31): HegiiModelInfo(55, 31, 'GCQ652A', 'M2-2'),
    (55, 32): HegiiModelInfo(55, 32, 'DCQ612A', 'M2-2'),
    (55, 33): HegiiModelInfo(55, 33, 'DCQ612B', 'M2-2'),
    (55, 34): HegiiModelInfo(55, 34, 'DCQ207A', 'M2-2'),
    (55, 35): HegiiModelInfo(55, 35, 'DCQ207B', 'M2-2'),
    (55, 36): HegiiModelInfo(55, 36, 'DCQ613A', 'M2-2'),
    (55, 37): HegiiModelInfo(55, 37, 'DCQ613B', 'M2-2'),
    (55, 38): HegiiModelInfo(55, 38, 'DCQ613C', 'M2-2'),
    (55, 39): HegiiModelInfo(55, 39, 'DCQ208B', 'M2-2'),
    (55, 40): HegiiModelInfo(55, 40, 'FCQ692B', 'M2-2'),
    (55, 41): HegiiModelInfo(55, 41, 'LCQ685A', 'I5'),
    (55, 42): HegiiModelInfo(55, 42, 'FCQ635A', 'I5'),
    (55, 43): HegiiModelInfo(55, 43, 'JCQ675A', 'I5'),
    (55, 44): HegiiModelInfo(55, 44, 'DCQ615A', 'I5'),
    (55, 45): HegiiModelInfo(55, 45, 'DCQ615B', 'I5'),
    (55, 46): HegiiModelInfo(55, 46, 'DCQ615C', 'I5'),
    (55, 47): HegiiModelInfo(55, 47, 'DCQ210C', 'I5'),
    (55, 48): HegiiModelInfo(55, 48, 'GCQ655A', 'I5'),
    (55, 49): HegiiModelInfo(55, 49, 'LCQ682C'),
    (55, 50): HegiiModelInfo(55, 50, 'GCQ652Z'),
    (55, 51): HegiiModelInfo(55, 51, 'LCQ683A'),
    (55, 52): HegiiModelInfo(55, 52, 'DCQ613C(01)'),
    (55, 53): HegiiModelInfo(55, 53, 'DCQ612A02'),
    (55, 54): HegiiModelInfo(55, 54, 'DCQ207A02'),
    (55, 55): HegiiModelInfo(55, 55, 'DCQ612A(01)'),
    (55, 56): HegiiModelInfo(55, 56, 'DCQ207A(01)'),
    (55, 57): HegiiModelInfo(55, 57, 'DCQ612B02'),
    (55, 58): HegiiModelInfo(55, 58, 'DCQ207B02'),
    (55, 59): HegiiModelInfo(55, 59, 'DCQ613A02'),
    (55, 60): HegiiModelInfo(55, 60, 'DCQ613B02'),
    (55, 61): HegiiModelInfo(55, 61, 'DCQ208B02'),
    (55, 62): HegiiModelInfo(55, 62, 'DCQ613C02'),
    (55, 63): HegiiModelInfo(55, 63, 'DCQ208C02'),
    (55, 64): HegiiModelInfo(55, 64, 'DCQ199C'),
    (55, 65): HegiiModelInfo(55, 65, 'DCQ613B(01)'),
    (55, 66): HegiiModelInfo(55, 66, 'DCQ208B(01)'),
    (55, 67): HegiiModelInfo(55, 67, 'DCQ199B(01)'),
    (55, 69): HegiiModelInfo(55, 69, 'DCQ613C(02)'),
    (55, 70): HegiiModelInfo(55, 70, 'DCQ208C(01)'),
    (55, 71): HegiiModelInfo(55, 71, 'DCQ199C(01)'),
    (55, 72): HegiiModelInfo(55, 72, 'LCQ684A'),
    (55, 73): HegiiModelInfo(55, 73, 'JCQ674A'),
    (55, 74): HegiiModelInfo(55, 74, 'LCQ624A'),
    (55, 75): HegiiModelInfo(55, 75, 'FCQ633B'),
    (55, 76): HegiiModelInfo(55, 76, 'FCQ633C'),
    (55, 78): HegiiModelInfo(55, 78, 'LCQ685P'),
    (61, 1): HegiiModelInfo(61, 1, 'HQ603P'),
    (61, 2): HegiiModelInfo(61, 2, 'HQ606P'),
    (61, 3): HegiiModelInfo(61, 3, 'HQ606A'),
    (63, 1): HegiiModelInfo(63, 1, 'DCE734D'),
    (63, 2): HegiiModelInfo(63, 2, 'DCE945D'),
    (63, 3): HegiiModelInfo(63, 3, 'DCE735D'),
    (63, 4): HegiiModelInfo(63, 4, 'DCE735E'),
    (63, 5): HegiiModelInfo(63, 5, 'DCE736A'),
    (63, 6): HegiiModelInfo(63, 6, 'DCE736B'),
    (63, 7): HegiiModelInfo(63, 7, 'DCE736C'),
    (64, 1): HegiiModelInfo(64, 1, 'BM0002'),
    (100, 1): HegiiModelInfo(100, 1, 'RadarZone'),
    (108, 44): HegiiModelInfo(108, 44, 'DCE734A'),
    (108, 45): HegiiModelInfo(108, 45, 'DCE734B'),
    (108, 46): HegiiModelInfo(108, 46, 'DCE734C'),
    (108, 47): HegiiModelInfo(108, 47, 'DCE945B'),
    (108, 48): HegiiModelInfo(108, 48, 'DCE945C'),
    (108, 49): HegiiModelInfo(108, 49, 'DCE956C'),
    (108, 52): HegiiModelInfo(108, 52, 'DCE735A'),
    (108, 53): HegiiModelInfo(108, 53, 'DCE735B'),
    (108, 54): HegiiModelInfo(108, 54, 'DCE735C'),
    (108, 60): HegiiModelInfo(108, 60, 'DCE956B'),
    (108, 73): HegiiModelInfo(108, 73, 'DCE956D'),
}

HEGII_MAIN_TYPES: frozenset[int] = frozenset(m for m, _ in HEGII_MODELS)


def resolve_hegii_model(main_type: int, sub_type: int) -> HegiiModelInfo:
    """Resolve a (main_type, sub_type) pair, falling back cleanly if unknown."""
    sub = sub_type & 0x7F
    if (main_type, sub) in HEGII_MODELS:
        return HEGII_MODELS[(main_type, sub)]
    return HegiiModelInfo(main_type, sub, f"Hegii ({main_type}/{sub})", verified=False)


@dataclass(frozen=True)
class HegiiFrame:
    """Parsed Hegii protocol frame."""

    version: int
    msg_id: int
    direction: int
    cmd: int
    sub: int
    body: bytes


@dataclass(frozen=True)
class HegiiAdvInfo:
    """Parsed Hegii BLE advertisement metadata."""

    name: str
    mac: str | None = None
    main_type: int | None = None
    sub_type: int | None = None
    main_brd_ver: int | None = None
    model_info: HegiiModelInfo | None = None


def build_hegii_frame(
    cmd: int,
    sub: int,
    extra: bytes = b"",
    msg_id: int = 1,
    direction: int = HEGII_DIR_REQUEST,
) -> bytes:
    """Build a valid Hegii BLE frame with 8-bit additive checksum."""
    if not (0 <= cmd <= 0xFF and 0 <= sub <= 0xFF):
        raise ValueError(f"cmd and sub must be uint8, got cmd={cmd}, sub={sub}")
    if len(extra) > 242:
        raise ValueError(f"extra payload too long ({len(extra)} bytes; max 242)")
    total_len = 13 + len(extra)
    payload_len = (
        total_len - 12 if direction == HEGII_DIR_RESPONSE else total_len - 11
    )
    frame = bytearray([
        HEGII_FRAME_HEADER,
        HEGII_PROTO_VER,
        HEGII_FRAME_CONST_2,
        HEGII_FRAME_CONST_3,
        msg_id & 0xFF,
        0x00,
        total_len,
        0x00,
        direction & 0xFF,
        payload_len,
        cmd,
        sub,
    ])
    frame.extend(extra)
    frame.append(sum(frame) & 0xFF)
    return bytes(frame)


def parse_hegii_frame(data: bytes | bytearray) -> HegiiFrame | None:
    """Validate and parse a Hegii BLE notification frame.

    Returns None when the packet is not a valid Hegii frame or fails checksum.
    """
    if len(data) < 13:
        return None
    if data[0] != HEGII_FRAME_HEADER:
        return None
    total_len = data[6]
    if total_len != len(data):
        return None
    direction = data[8]
    payload_len = data[9]
    expected_payload_len = (
        total_len - 12 if direction == HEGII_DIR_RESPONSE else total_len - 11
    )
    if payload_len != expected_payload_len:
        return None
    if (sum(data[:-1]) & 0xFF) != data[-1]:
        return None
    return HegiiFrame(
        version=data[1],
        msg_id=data[4],
        direction=direction,
        cmd=data[10],
        sub=data[11],
        body=bytes(data[12:-1]),
    )


def parse_hegii_advertisement(
    name: str | None,
    manufacturer_data: dict[int, bytes] | None = None,
) -> HegiiAdvInfo | None:
    """Identify a Hegii toilet from BLE advertisement name and manufacturer data."""
    adv_name = name or ""
    has_hg_name = any(adv_name.upper().startswith(p.upper()) for p in HEGII_ADV_PREFIXES)

    raw_mfg = manufacturer_data.get(HEGII_MFG_ID) if manufacturer_data else None
    if raw_mfg is not None and len(raw_mfg) >= 8:
        mac = ":".join(f"{b:02X}" for b in reversed(raw_mfg[0:6]))
        main_type = raw_mfg[6]
        sub_raw = raw_mfg[7]
        sub_type = sub_raw & 0x7F
        main_brd = raw_mfg[8] if len(raw_mfg) >= 9 else None
        # Filter out invalid/pairing-state packets (matches Hegii scanner rules)
        valid_ids = (
            0 < main_type <= 128
            and (sub_type != 0 or main_type == 12)
        )
        if valid_ids and (has_hg_name or (main_type, sub_type) in HEGII_MODELS):
            info = resolve_hegii_model(main_type, sub_type)
            return HegiiAdvInfo(
                name=adv_name,
                mac=mac,
                main_type=main_type,
                sub_type=sub_type,
                main_brd_ver=main_brd,
                model_info=info,
            )

    if has_hg_name:
        return HegiiAdvInfo(name=adv_name)
    return None


@dataclass
class HegiiState:
    """Decoded real-time state from Hegii 0xA6 notify frames."""

    # 0xA6 0x07 version
    main_type: int | None = None
    sub_type: int | None = None
    main_brd: int | None = None
    recv_brd: int | None = None
    rotary: int | None = None
    remoter: int | None = None
    disp_brd: int | None = None
    touch_brd: int | None = None
    ble_module: int | None = None
    model_info: HegiiModelInfo | None = None

    # 0xA6 0x04 levels
    current_setting: int | None = None
    levels: dict[str, int] = field(default_factory=dict)
    close_cover_flush_time: int | None = None

    # 0xA6 0x05 auto settings bitmask (uint32 LE)
    auto_set_mask: int | None = None
    invalid_switch_bits: set[int] = field(default_factory=set)

    # 0xA6 0x06 trigger bitmask (uint32 LE)
    trig_mask: int | None = None

    # 0xA6 0x03 live status
    work_mode: int | None = None
    in_water_temp: int | None = None
    out_water_temp: int | None = None
    dry_temp_actual: int | None = None
    seat_temp_actual: int | None = None
    env_temp: int | None = None
    water_box_state: int | None = None
    water_box_volume: int | None = None
    radar_distance: int | None = None
    seat_status_raw: int | None = None
    flush_state_raw: int | None = None
    flush_motor_speed: int | None = None
    cover_ring_state: int | None = None
    cover_angle_adc: int | None = None
    ring_angle_adc: int | None = None
    touch_hall_adc: int | None = None
    water_flow: int | None = None

    # 0xA6 0x08 usage statistics
    power_on_days: int | None = None
    butt_wash_count: int | None = None
    women_wash_count: int | None = None
    tongbian_count: int | None = None
    move_wash_count: int | None = None
    dry_count: int | None = None
    flush_count: int | None = None
    massage_count: int | None = None
    open_cover_count: int | None = None
    open_ring_count: int | None = None

    # 0xA6 0x09 error flags
    errors: tuple[int, int, int] | None = None
    active_errors: list[str] = field(default_factory=list)

    @property
    def sw_version(self) -> str | None:
        parts = []
        if self.main_brd is not None:
            parts.append(f"Main V{self.main_brd}")
        if self.recv_brd is not None:
            parts.append(f"Recv V{self.recv_brd}")
        if self.ble_module is not None:
            parts.append(f"BLE V{self.ble_module}")
        return " / ".join(parts) if parts else None

    @property
    def model_label(self) -> str | None:
        if self.model_info is not None:
            return self.model_info.display_name
        return None

    def get_switch_state(self, switch_id: str) -> bool | None:
        """Return real boolean state for a switch id, or None if not yet polled."""
        spec = HEGII_SWITCH_BITS.get(switch_id)
        if spec is None:
            return None
        bit_idx, inverted = spec
        if bit_idx in self.invalid_switch_bits or self.auto_set_mask is None:
            return None
        raw = bool(self.auto_set_mask & (1 << bit_idx))
        return (not raw) if inverted else raw

    def get_level(self, key: str) -> int | None:
        val = self.levels.get(key)
        if val is None or isinstance(val, bool) or not isinstance(val, int):
            return None
        bounds = HEGII_LEVEL_BOUNDS.get(key)
        if bounds is not None and not (bounds[0] <= val <= bounds[1]):
            return None
        return val

    def get_error_hex(self) -> str | None:
        if self.errors is None:
            return None
        e1, e2, e3 = self.errors
        if e1 == 0 and e2 == 0 and e3 == 0:
            return "none"
        return f"0x{e1:02X}{e2:02X}{e3:02X}"


def apply_hegii_frame(state: HegiiState, frame: HegiiFrame) -> bool:
    """Update HegiiState from a parsed frame. Returns True if recognized."""
    if frame.cmd != HEGII_CMD_SYSTEM:
        return False

    body = frame.body
    sub = frame.sub

    if sub == HEGII_SUB_STATUS and len(body) >= 17:
        state.work_mode = body[0]
        state.in_water_temp = body[1]
        state.out_water_temp = body[2]
        state.dry_temp_actual = body[3]
        state.seat_temp_actual = body[4]
        state.env_temp = body[5]
        state.water_box_state = body[6]
        state.water_box_volume = body[7]
        state.radar_distance = body[8]
        # Preserved raw because idle values on H5_HCE890A01 V115 (0x1D / 0x22)
        # do not match simple 0/1 flags.
        state.seat_status_raw = body[9]
        state.flush_state_raw = body[10]
        state.flush_motor_speed = body[11]
        state.cover_ring_state = body[12]
        state.cover_angle_adc = body[13] | (body[14] << 8)
        state.ring_angle_adc = body[15] | (body[16] << 8)
        if len(body) >= 21:
            state.touch_hall_adc = body[17] | (body[18] << 8)
            state.water_flow = body[19] | (body[20] << 8)
        return True

    if sub == HEGII_SUB_LEVEL and len(body) >= 8:
        state.current_setting = body[0]
        raw_levels = {
            "water_temp": body[1],
            "wind_temp": body[2],
            "seat_temp": body[3],
            "pressure": body[4],
            "position": body[5],
            "flush_pwr": body[6],
            "radar_level": body[7],
        }
        for key, value in raw_levels.items():
            min_val, max_val = HEGII_LEVEL_BOUNDS[key]
            if min_val <= value <= max_val:
                state.levels[key] = value
            else:
                state.levels.pop(key, None)
        if len(body) >= 10:
            state.close_cover_flush_time = body[9]
        return True

    if sub == HEGII_SUB_AUTO_SET and len(body) >= 4:
        state.auto_set_mask = (
            body[0] | (body[1] << 8) | (body[2] << 16) | (body[3] << 24)
        )
        state.invalid_switch_bits.clear()
        return True

    if sub == HEGII_SUB_TRIG and len(body) >= 4:
        state.trig_mask = (
            body[0] | (body[1] << 8) | (body[2] << 16) | (body[3] << 24)
        )
        return True

    if sub == HEGII_SUB_VERSION and len(body) >= 9:
        state.main_type = body[0]
        state.sub_type = body[1] & 0x7F
        state.main_brd = body[2]
        state.recv_brd = body[3]
        state.rotary = body[4]
        state.remoter = body[5]
        state.disp_brd = body[6]
        state.touch_brd = body[7]
        state.ble_module = body[8]
        state.model_info = resolve_hegii_model(state.main_type, state.sub_type)
        return True

    if sub == HEGII_SUB_STATS and len(body) >= 20:
        vals = [body[i] | (body[i + 1] << 8) for i in range(0, 20, 2)]
        state.power_on_days = vals[0]
        state.butt_wash_count = vals[1]
        state.women_wash_count = vals[2]
        state.tongbian_count = vals[3]
        state.move_wash_count = vals[4]
        state.dry_count = vals[5]
        state.flush_count = vals[6]
        state.massage_count = vals[7]
        state.open_cover_count = vals[8]
        state.open_ring_count = vals[9]
        return True

    if sub == HEGII_SUB_ERROR and len(body) >= 3:
        errs = (body[0], body[1], body[2])
        state.errors = errs
        state.active_errors = [
            label for idx, mask, label in HEGII_ERROR_BITS if errs[idx] & mask
        ]
        return True

    return False


_HEGII_STATUS_FIELDS: tuple[str, ...] = (
    "work_mode",
    "in_water_temp",
    "out_water_temp",
    "dry_temp_actual",
    "seat_temp_actual",
    "env_temp",
    "water_box_state",
    "water_box_volume",
    "radar_distance",
    "seat_status_raw",
    "flush_state_raw",
    "flush_motor_speed",
    "cover_ring_state",
    "cover_angle_adc",
    "ring_angle_adc",
    "touch_hall_adc",
    "water_flow",
)

_HEGII_STATS_FIELDS: tuple[str, ...] = (
    "power_on_days",
    "butt_wash_count",
    "women_wash_count",
    "tongbian_count",
    "move_wash_count",
    "dry_count",
    "flush_count",
    "massage_count",
    "open_cover_count",
    "open_ring_count",
)

_HEGII_VOLATILE_SUBS: tuple[int, ...] = (
    HEGII_SUB_STATUS,
    HEGII_SUB_LEVEL,
    HEGII_SUB_AUTO_SET,
    HEGII_SUB_TRIG,
    HEGII_SUB_STATS,
    HEGII_SUB_ERROR,
)


def clear_hegii_sub(state: HegiiState, sub: int) -> None:
    """Clear cached fields populated by a single Hegii subcommand.

    HEGII_SUB_VERSION is intentionally preserved so Device Registry metadata
    (model/firmware) is not overwritten during transient communication errors.
    """
    if sub == HEGII_SUB_STATUS:
        for field_name in _HEGII_STATUS_FIELDS:
            setattr(state, field_name, None)
    elif sub == HEGII_SUB_LEVEL:
        state.current_setting = None
        state.levels.clear()
        state.close_cover_flush_time = None
    elif sub == HEGII_SUB_AUTO_SET:
        state.auto_set_mask = None
        state.invalid_switch_bits.clear()
    elif sub == HEGII_SUB_TRIG:
        state.trig_mask = None
    elif sub == HEGII_SUB_STATS:
        for field_name in _HEGII_STATS_FIELDS:
            setattr(state, field_name, None)
    elif sub == HEGII_SUB_ERROR:
        state.errors = None
        state.active_errors.clear()


def clear_hegii_volatile_state(state: HegiiState) -> None:
    """Clear all non-version cached Hegii state after a communication failure."""
    for sub in _HEGII_VOLATILE_SUBS:
        clear_hegii_sub(state, sub)


def format_hegii_sensor_value(state: HegiiState, key: str) -> Any:
    """Return sensor value from HegiiState for the given sensor key."""
    if key == "error_code":
        return state.get_error_hex()
    if key == "detected_model":
        return state.model_label
    if key == "firmware_version":
        return state.sw_version
    return getattr(state, key, None)
