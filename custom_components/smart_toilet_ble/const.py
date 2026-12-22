"""Constants for Smart Toilet BLE integration."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .hegii import (
    HEGII_CMD_AMBIENT_LIGHT,
    HEGII_CMD_AUTO_DEODORIZER,
    HEGII_CMD_AUTO_FLUSH,
    HEGII_CMD_AUTO_FOAM,
    HEGII_CMD_AUTO_NIGHT_LIGHT,
    HEGII_CMD_AUTO_OPEN_COVER,
    HEGII_CMD_BLOW_DRY,
    HEGII_CMD_BUTT_WASH,
    HEGII_CMD_BUZZER,
    HEGII_CMD_CLOSE_COVER,
    HEGII_CMD_CLOSE_COVER_FLUSH,
    HEGII_CMD_COMFORT_WASH,
    HEGII_CMD_COVER,
    HEGII_CMD_ELECTROLYZED_WATER,
    HEGII_CMD_EMPTY_CLEAN_TUBE,
    HEGII_CMD_ENERGY_SAVING,
    HEGII_CMD_FLUSH,
    HEGII_CMD_FOAM,
    HEGII_CMD_FOOT_SENSOR,
    HEGII_CMD_HOLIDAY_MODE,
    HEGII_CMD_MALE_URINE_FLUSH,
    HEGII_CMD_MOISTURIZE,
    HEGII_CMD_MOVE_CLEAN,
    HEGII_CMD_NIGHT_LIGHT,
    HEGII_CMD_NOZZLE_CLEAN,
    HEGII_CMD_POSITION,
    HEGII_CMD_POWER_WASH,
    HEGII_CMD_RADAR_LEVEL,
    HEGII_CMD_RING,
    HEGII_CMD_SEAT_TEMP,
    HEGII_CMD_SMALL_FLUSH,
    HEGII_CMD_SMART_SEAT_TEMP,
    HEGII_CMD_STOP,
    HEGII_CMD_WATER_PRESSURE,
    HEGII_CMD_WATER_TEMP,
    HEGII_CMD_WIND_TEMP,
    HEGII_CMD_WOMEN_WASH,
    HEGII_NOTIFY_UUID,
    HEGII_SERVICE_UUID,
    HEGII_WRITE_UUID,
)


DOMAIN = "smart_toilet_ble"
MANUFACTURER = "Smart Toilet"

# BLE Configuration
SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
WRITE_CHAR_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"
WRITE_CHAR_UUIDS = [
    "0000ffe1-0000-1000-8000-00805f9b34fb",
    "0000ffa1-0000-1000-8000-00805f9b34fb",
]
NOTIFY_CHAR_UUID = "0000ffe2-0000-1000-8000-00805f9b34fb"

# BLE Discovery names from DM app (FILTER_NAME in ble/robot.js)
DM_FILTER_NAMES = ["VCX-Knob", "HJK_LE", "HJK_LE_1M", "mxc.toilet.toilet", "HH_", "toilet remote"]

# Connection settings
CONNECT_TIMEOUT = 10.0
COMMAND_TIMEOUT = 5.0
RECONNECT_INTERVAL = 30
MAX_RECONNECT_ATTEMPTS = 3

# ============================================================================
# PROTOCOL DEFINITIONS
# ============================================================================

# DM Protocol (DM-Toilet-Control v1.0.6, reverse-engineered from app source)
# Trame fixe 8 octets : [0xAA, 0x08, type, function, p1, p2, p3, sum]
#   type 0x02 = commandes WC
#   type 0x03 = lumière ambiante
PROTOCOL_DM = "dm"
DM_SYNC = 0xAA
DM_LENGTH = 0x08
DM_TYPE_TOILET = 0x02
DM_TYPE_LIGHT = 0x03

# SKS Protocol (com.sks.toilet)
PROTOCOL_SKS = "sks"
SKS_SYNC = 0x33
SKS_RESPONSE_SYNC = 0x55
SKS_FUNC_BUTTON = 0x02
SKS_FUNC_SETTING = 0x04
SKS_FUNC_QUERY = 0x33
SKS_FUNC_JICUN_READ = 0x05
SKS_FUNC_JICUN_WRITE = 0x06

# Hegii Protocol (恒洁云 mini-program, 0x2E00/0x2E10/0x2E11)
PROTOCOL_HEGII = "hegii"
HEGII_POLL_INTERVAL_DEFAULT = 300
HEGII_POST_WRITE_DELAY = 0.8
HEGII_QUERY_WAIT_TIMEOUT = 2.5
HEGII_CONNECT_TIMEOUT = 15.0

# DM ambient light (type 0x03) — l'app envoie une seule trame:
#   [0xAA, 0x08, 0x03, mode|0x80, R*lightness/100, G*lightness/100, B*lightness/100, sum]
# Bit 7 (0x80) du mode = light ON. Sans ce bit = light OFF.
DM_LIGHT_MODE_OFF = 0x00
DM_LIGHT_MODE_STATIC = 1
DM_LIGHT_MODE_FLASHING = 2
DM_LIGHT_MODE_BREATHING = 3
DM_LIGHT_MODE_RUNNING = 4
DM_LIGHT_MODE_COLORFUL_RUNNING = 5
DM_LIGHT_MODE_COLORFUL_GRADIENT = 6
DM_LIGHT_MODE_WELCOME = 7
DM_LIGHT_ON_BIT = 0x80

LIGHT_MODES = {
    "static": DM_LIGHT_MODE_STATIC,
    "flashing": DM_LIGHT_MODE_FLASHING,
    "breathing": DM_LIGHT_MODE_BREATHING,
    "running_water": DM_LIGHT_MODE_RUNNING,
    "colorful_running": DM_LIGHT_MODE_COLORFUL_RUNNING,
    "colorful_gradient": DM_LIGHT_MODE_COLORFUL_GRADIENT,
    "welcome": DM_LIGHT_MODE_WELCOME,
}

LIGHT_MODE_LABELS = {
    "static": "Static",
    "flashing": "Flashing",
    "breathing": "Breathing",
    "running_water": "Running Water",
    "colorful_running": "Colorful Running",
    "colorful_gradient": "Colorful Gradient",
    "welcome": "Welcome",
}


# ============================================================================
# DATA CLASSES
# ============================================================================

@dataclass
class ToiletCommand:
    name: str
    label: str
    function: int
    param: int | None
    category: str = "basic"


@dataclass
class SwitchDefinition:
    id: str
    name: str
    on_command: str
    off_command: str
    has_state: bool = True
    is_config: bool = False


@dataclass
class ToiletModel:
    id: str
    name: str
    description: str
    commands: dict[str, ToiletCommand]
    features: list[str] = field(default_factory=list)
    manufacturer: str = "Generic"
    protocol: str = PROTOCOL_DM
    service_uuid: str = SERVICE_UUID
    write_char_uuid: str = WRITE_CHAR_UUID
    notify_char_uuid: str = NOTIFY_CHAR_UUID
    switch_definitions: list[SwitchDefinition] | None = None
    button_definitions: list[tuple] | None = None
    number_definitions: list[tuple] | None = None
    sensor_definitions: list[tuple] | None = None


# ============================================================================
# COMMAND BUILDERS
# ============================================================================

def build_dm_command(cmd_type: int, function: int, param1: int = 0, param2: int = 0, param3: int = 0) -> bytes:
    cmd = [DM_SYNC, DM_LENGTH, cmd_type, function, param1, param2, param3]
    cmd.append(sum(cmd) & 0xFF)
    return bytes(cmd)


def build_sks_command(function: int, params: list[int] | None = None) -> bytes:
    if params is None:
        params = []
    cmd = [SKS_SYNC, function, len(params)] + params
    cmd.append(sum(cmd) & 0xFF)
    return bytes(cmd)


# ============================================================================
# DM PROTOCOL — codes function reverse-engineered from DM Toilet Control v1.0.6
# ============================================================================
#
# L'app utilise `createCommond(value, p1, p2, p3)` qui produit la trame
# [0xAA, 0x08, 0x02, value, p1, p2, p3, sum].
#
# - Pour les sliders (water_temp, wind_temp, water_pressure, position, seat_temp):
#   `value` = le code function du slider, `p1` = level demandé, p2/p3 = 0
# - Pour tous les autres boutons/toggles :
#   `value` = le code function de l'action, p1/p2/p3 = état des températures
#   (envoyé en piggyback ; les passer à 0 est OK pour les actions ponctuelles)

# Codes pour les sliders (bytes 3 + 4 = function + level)
DM_FUNC_WATER_TEMP = 16        # shuiwen
DM_FUNC_WIND_TEMP = 32         # fengwen
DM_FUNC_WATER_PRESSURE = 33    # shuiya
DM_FUNC_POSITION = 34          # guanwei
DM_FUNC_SEAT_TEMP = 48         # zuowen

# Codes pour les boutons/actions (byte 3 = code, params = ignorés)
DM_FUNC_WOMEN_WASH = 1         # fuxi
DM_FUNC_BUTT_WASH = 2          # tunxi
DM_FUNC_CHILD_WASH = 3         # tongxi
DM_FUNC_BLOW_DRY = 4           # chuifeng
DM_FUNC_COVER = 5              # fangai
DM_FUNC_RING = 6               # fanquan
DM_FUNC_FLUSH = 7              # chongshui
DM_FUNC_AUTO_MODE = 8          # zidong
DM_FUNC_STOP = 9               # stop
DM_FUNC_POWER = 14             # power
DM_FUNC_LIGHT = 15             # light (toilet illumination, distinct from ambient)
DM_FUNC_SELF_CLEAN = 17        # zijie
DM_FUNC_FOAM = 18              # paomou
DM_FUNC_ECO = 19               # jieneng
DM_FUNC_MASSAGE = 20           # anmo

# Réglages avancés — paires de codes +/- (incrémentent/décrémentent une valeur interne)
DM_FUNC_LID_OPEN_FORCE_PLUS = 65       # fangai-kai +
DM_FUNC_LID_OPEN_FORCE_MINUS = 66      # fangai-kai -
DM_FUNC_LID_CLOSE_FORCE_PLUS = 81      # fangai-guan +
DM_FUNC_LID_CLOSE_FORCE_MINUS = 82     # fangai-guan -
DM_FUNC_RING_OPEN_FORCE_PLUS = 97      # fanquan-kai +
DM_FUNC_RING_OPEN_FORCE_MINUS = 98     # fanquan-kai -
DM_FUNC_RING_CLOSE_FORCE_PLUS = 113    # fanquan-guan +
DM_FUNC_RING_CLOSE_FORCE_MINUS = 114   # fanquan-guan -
DM_FUNC_VOLUME_PLUS = 129              # yinliang +
DM_FUNC_VOLUME_MINUS = 130             # yinliang -
DM_FUNC_FLUSH_TIME_PLUS = 145          # chongshui-time +
DM_FUNC_FLUSH_TIME_MINUS = 146         # chongshui-time -
DM_FUNC_RADAR_PLUS = 177               # leida +
DM_FUNC_RADAR_MINUS = 178              # leida -
DM_FUNC_AUTO_CLOSE_PLUS = 209          # zidong-guangai +
DM_FUNC_AUTO_CLOSE_MINUS = 210         # zidong-guangai -

# Réglages avancés — toggles ON/OFF (codes distincts pour ON et OFF)
DM_FUNC_AUTO_FLUSH_ON = 193            # zidong-chongshui ON
DM_FUNC_AUTO_FLUSH_OFF = 194           # zidong-chongshui OFF
DM_FUNC_AUTO_FOAM_ON = 225             # zidong-paomo ON
DM_FUNC_AUTO_FOAM_OFF = 226            # zidong-paomo OFF
DM_FUNC_AGING_MODE_ON = 241            # laohua ON
DM_FUNC_AGING_MODE_OFF = 242           # laohua OFF
DM_FUNC_VIRTUAL_SEAT_ON = 70           # xuni-zhaozuo ON
DM_FUNC_VIRTUAL_SEAT_OFF = 71          # xuni-zhaozuo OFF
DM_FUNC_AUTO_NIGHT_LIGHT_ON = 161      # zidong-yedeng ON
DM_FUNC_AUTO_NIGHT_LIGHT_OFF = 162     # zidong-yedeng OFF
DM_FUNC_USER_1_ON = 243                # yuliu-1 ON
DM_FUNC_USER_1_OFF = 244               # yuliu-1 OFF
DM_FUNC_USER_2_ON = 245                # yuliu-2 ON
DM_FUNC_USER_2_OFF = 246               # yuliu-2 OFF


DM_SMART_TOILET_COMMANDS = {
    # Boutons (actions ponctuelles, sans état)
    "power": ToiletCommand("power", "Power", DM_FUNC_POWER, 0, "basic"),
    "light": ToiletCommand("light", "Toilet Light", DM_FUNC_LIGHT, 0, "basic"),
    "eco": ToiletCommand("eco", "Energy Saving", DM_FUNC_ECO, 0, "basic"),
    "foam": ToiletCommand("foam", "Foam Shield", DM_FUNC_FOAM, 0, "basic"),
    "auto_mode": ToiletCommand("auto_mode", "Auto Mode", DM_FUNC_AUTO_MODE, 0, "basic"),
    "stop": ToiletCommand("stop", "Stop All", DM_FUNC_STOP, 0, "basic"),
    "self_clean": ToiletCommand("self_clean", "Self Clean", DM_FUNC_SELF_CLEAN, 0, "cleaning"),
    "flush": ToiletCommand("flush", "Flush", DM_FUNC_FLUSH, 0, "cleaning"),
    "blow_dry": ToiletCommand("blow_dry", "Blow Dry", DM_FUNC_BLOW_DRY, 0, "cleaning"),
    "women_wash": ToiletCommand("women_wash", "Women's Wash", DM_FUNC_WOMEN_WASH, 0, "wash"),
    "butt_wash": ToiletCommand("butt_wash", "Butt Wash", DM_FUNC_BUTT_WASH, 0, "wash"),
    "child_wash": ToiletCommand("child_wash", "Child Wash", DM_FUNC_CHILD_WASH, 0, "wash"),
    "massage": ToiletCommand("massage", "Massage", DM_FUNC_MASSAGE, 0, "wash"),
    "cover": ToiletCommand("cover", "Toilet Cover", DM_FUNC_COVER, 0, "cover"),
    "ring": ToiletCommand("ring", "Toilet Ring", DM_FUNC_RING, 0, "cover"),

    # Réglages +/- (paires de boutons distincts)
    "lid_open_force_plus": ToiletCommand("lid_open_force_plus", "Lid Open Force +", DM_FUNC_LID_OPEN_FORCE_PLUS, 0, "advanced"),
    "lid_open_force_minus": ToiletCommand("lid_open_force_minus", "Lid Open Force -", DM_FUNC_LID_OPEN_FORCE_MINUS, 0, "advanced"),
    "lid_close_force_plus": ToiletCommand("lid_close_force_plus", "Lid Close Force +", DM_FUNC_LID_CLOSE_FORCE_PLUS, 0, "advanced"),
    "lid_close_force_minus": ToiletCommand("lid_close_force_minus", "Lid Close Force -", DM_FUNC_LID_CLOSE_FORCE_MINUS, 0, "advanced"),
    "ring_open_force_plus": ToiletCommand("ring_open_force_plus", "Ring Open Force +", DM_FUNC_RING_OPEN_FORCE_PLUS, 0, "advanced"),
    "ring_open_force_minus": ToiletCommand("ring_open_force_minus", "Ring Open Force -", DM_FUNC_RING_OPEN_FORCE_MINUS, 0, "advanced"),
    "ring_close_force_plus": ToiletCommand("ring_close_force_plus", "Ring Close Force +", DM_FUNC_RING_CLOSE_FORCE_PLUS, 0, "advanced"),
    "ring_close_force_minus": ToiletCommand("ring_close_force_minus", "Ring Close Force -", DM_FUNC_RING_CLOSE_FORCE_MINUS, 0, "advanced"),
    "volume_plus": ToiletCommand("volume_plus", "Volume +", DM_FUNC_VOLUME_PLUS, 0, "advanced"),
    "volume_minus": ToiletCommand("volume_minus", "Volume -", DM_FUNC_VOLUME_MINUS, 0, "advanced"),
    "flush_time_plus": ToiletCommand("flush_time_plus", "Flush Time +", DM_FUNC_FLUSH_TIME_PLUS, 0, "advanced"),
    "flush_time_minus": ToiletCommand("flush_time_minus", "Flush Time -", DM_FUNC_FLUSH_TIME_MINUS, 0, "advanced"),
    "radar_plus": ToiletCommand("radar_plus", "Radar Sensitivity +", DM_FUNC_RADAR_PLUS, 0, "advanced"),
    "radar_minus": ToiletCommand("radar_minus", "Radar Sensitivity -", DM_FUNC_RADAR_MINUS, 0, "advanced"),
    "auto_close_plus": ToiletCommand("auto_close_plus", "Auto Close Delay +", DM_FUNC_AUTO_CLOSE_PLUS, 0, "advanced"),
    "auto_close_minus": ToiletCommand("auto_close_minus", "Auto Close Delay -", DM_FUNC_AUTO_CLOSE_MINUS, 0, "advanced"),

    # Toggles ON/OFF (vrais switches, codes distincts)
    "auto_flush_on": ToiletCommand("auto_flush_on", "Auto Flush On", DM_FUNC_AUTO_FLUSH_ON, 0, "advanced"),
    "auto_flush_off": ToiletCommand("auto_flush_off", "Auto Flush Off", DM_FUNC_AUTO_FLUSH_OFF, 0, "advanced"),
    "auto_foam_on": ToiletCommand("auto_foam_on", "Auto Foam On", DM_FUNC_AUTO_FOAM_ON, 0, "advanced"),
    "auto_foam_off": ToiletCommand("auto_foam_off", "Auto Foam Off", DM_FUNC_AUTO_FOAM_OFF, 0, "advanced"),
    "auto_night_light_on": ToiletCommand("auto_night_light_on", "Auto Night Light On", DM_FUNC_AUTO_NIGHT_LIGHT_ON, 0, "advanced"),
    "auto_night_light_off": ToiletCommand("auto_night_light_off", "Auto Night Light Off", DM_FUNC_AUTO_NIGHT_LIGHT_OFF, 0, "advanced"),
    "aging_mode_on": ToiletCommand("aging_mode_on", "Aging Mode On", DM_FUNC_AGING_MODE_ON, 0, "advanced"),
    "aging_mode_off": ToiletCommand("aging_mode_off", "Aging Mode Off", DM_FUNC_AGING_MODE_OFF, 0, "advanced"),
    "virtual_seat_on": ToiletCommand("virtual_seat_on", "Virtual Seat On", DM_FUNC_VIRTUAL_SEAT_ON, 0, "advanced"),
    "virtual_seat_off": ToiletCommand("virtual_seat_off", "Virtual Seat Off", DM_FUNC_VIRTUAL_SEAT_OFF, 0, "advanced"),
    "user_1_on": ToiletCommand("user_1_on", "User Preset 1 On", DM_FUNC_USER_1_ON, 0, "advanced"),
    "user_1_off": ToiletCommand("user_1_off", "User Preset 1 Off", DM_FUNC_USER_1_OFF, 0, "advanced"),
    "user_2_on": ToiletCommand("user_2_on", "User Preset 2 On", DM_FUNC_USER_2_ON, 0, "advanced"),
    "user_2_off": ToiletCommand("user_2_off", "User Preset 2 Off", DM_FUNC_USER_2_OFF, 0, "advanced"),
}


# ============================================================================
# DM-specific entity definitions
# ============================================================================

# Tous les boutons / actions ponctuelles → ButtonEntity (pas SwitchEntity)
# car le firmware ne renvoie aucun état, donc un toggle serait toujours faux.
DM_BUTTON_DEFINITIONS = [
    # Basic
    ("power", "Power", "power"),
    ("light", "Toilet Light", "light"),
    ("eco", "Energy Saving", "eco"),
    ("foam", "Foam Shield", "foam"),
    ("auto_mode", "Auto Mode", "auto_mode"),
    ("stop", "Stop All", "stop"),
    # Cleaning
    ("self_clean", "Self Clean", "self_clean"),
    ("flush", "Flush", "flush"),
    ("blow_dry", "Blow Dry", "blow_dry"),
    # Wash
    ("women_wash", "Women's Wash", "women_wash"),
    ("butt_wash", "Butt Wash", "butt_wash"),
    ("child_wash", "Child Wash", "child_wash"),
    ("massage", "Massage", "massage"),
    # Cover
    ("cover", "Toilet Cover", "cover"),
    ("ring", "Toilet Ring", "ring"),
    # Advanced +/-  (4ᵉ élément True = entity_category=config dans HA)
    ("lid_open_force_plus", "Lid Open Force +", "lid_open_force_plus", True),
    ("lid_open_force_minus", "Lid Open Force -", "lid_open_force_minus", True),
    ("lid_close_force_plus", "Lid Close Force +", "lid_close_force_plus", True),
    ("lid_close_force_minus", "Lid Close Force -", "lid_close_force_minus", True),
    ("ring_open_force_plus", "Ring Open Force +", "ring_open_force_plus", True),
    ("ring_open_force_minus", "Ring Open Force -", "ring_open_force_minus", True),
    ("ring_close_force_plus", "Ring Close Force +", "ring_close_force_plus", True),
    ("ring_close_force_minus", "Ring Close Force -", "ring_close_force_minus", True),
    ("volume_plus", "Volume +", "volume_plus", True),
    ("volume_minus", "Volume -", "volume_minus", True),
    ("flush_time_plus", "Flush Time +", "flush_time_plus", True),
    ("flush_time_minus", "Flush Time -", "flush_time_minus", True),
    ("radar_plus", "Radar Sensitivity +", "radar_plus", True),
    ("radar_minus", "Radar Sensitivity -", "radar_minus", True),
    ("auto_close_plus", "Auto Close Delay +", "auto_close_plus", True),
    ("auto_close_minus", "Auto Close Delay -", "auto_close_minus", True),
]

# Vrais switches : codes ON et OFF distincts → l'utilisateur garde le contrôle de l'état
# Tous sont des réglages avancés → is_config=True (rangés dans la section "Configuration" de HA)
DM_SWITCH_DEFINITIONS = [
    SwitchDefinition("auto_flush", "Auto Flush", "auto_flush_on", "auto_flush_off", is_config=True),
    SwitchDefinition("auto_foam", "Auto Foam", "auto_foam_on", "auto_foam_off", is_config=True),
    SwitchDefinition("auto_night_light", "Auto Night Light", "auto_night_light_on", "auto_night_light_off", is_config=True),
    SwitchDefinition("aging_mode", "Aging Mode", "aging_mode_on", "aging_mode_off", is_config=True),
    SwitchDefinition("virtual_seat", "Virtual Seat", "virtual_seat_on", "virtual_seat_off", is_config=True),
    SwitchDefinition("user_1", "User Preset 1", "user_1_on", "user_1_off", is_config=True),
    SwitchDefinition("user_2", "User Preset 2", "user_2_on", "user_2_off", is_config=True),
]

# Sliders DM (function code → level 0-3 dans l'app DM)
DM_NUMBER_DEFINITIONS = [
    ("seat_temp", "Seat Temperature", DM_FUNC_SEAT_TEMP, 0, 3, 1, "level"),
    ("water_temp", "Water Temperature", DM_FUNC_WATER_TEMP, 0, 3, 1, "level"),
    ("wind_temp", "Wind Temperature", DM_FUNC_WIND_TEMP, 0, 3, 1, "level"),
    ("pressure", "Water Pressure", DM_FUNC_WATER_PRESSURE, 0, 3, 1, "level"),
    ("position", "Nozzle Position", DM_FUNC_POSITION, 0, 3, 1, "level"),
]


# ============================================================================
# SKS PROTOCOL MODEL (com.sks.toilet v1.1.3)
# ============================================================================

SKS_TOILET_COMMANDS = {
    "stop": ToiletCommand("stop", "Stop All", SKS_FUNC_BUTTON, 5, "basic"),
    "foam_on": ToiletCommand("foam_on", "Foam Shield On", SKS_FUNC_BUTTON, 28, "basic"),
    "foam_off": ToiletCommand("foam_off", "Foam Shield Off", SKS_FUNC_BUTTON, 28, "basic"),
    "self_clean": ToiletCommand("self_clean", "Self Clean", SKS_FUNC_BUTTON, 17, "cleaning"),
    "butt_wash": ToiletCommand("butt_wash", "Butt Wash", SKS_FUNC_BUTTON, 9, "wash"),
    "women_wash": ToiletCommand("women_wash", "Women's Wash", SKS_FUNC_BUTTON, 11, "wash"),
    "child_wash": ToiletCommand("child_wash", "Child Wash", SKS_FUNC_BUTTON, 31, "wash"),
    "assisted_wash": ToiletCommand("assisted_wash", "Assisted Wash", SKS_FUNC_BUTTON, 30, "wash"),
    "one_click_clean": ToiletCommand("one_click_clean", "One-Click Clean", SKS_FUNC_BUTTON, 10, "wash"),
    "moving_wash": ToiletCommand("moving_wash", "Moving Wash", SKS_FUNC_BUTTON, 32, "wash"),
    "massage": ToiletCommand("massage", "Massage", SKS_FUNC_BUTTON, 20, "wash"),
    "water_pattern": ToiletCommand("water_pattern", "Water Pattern Change", SKS_FUNC_BUTTON, 58, "wash"),
    "flush": ToiletCommand("flush", "Full Flush", SKS_FUNC_BUTTON, 2, "cleaning"),
    "small_flush": ToiletCommand("small_flush", "Small Flush", SKS_FUNC_BUTTON, 4, "cleaning"),
    "dry_on": ToiletCommand("dry_on", "Blow Dry On", SKS_FUNC_BUTTON, 15, "cleaning"),
    "dry_off": ToiletCommand("dry_off", "Blow Dry Off", SKS_FUNC_BUTTON, 15, "cleaning"),
    "cover_open": ToiletCommand("cover_open", "Cover Open", SKS_FUNC_BUTTON, 35, "cover"),
    "cover_close": ToiletCommand("cover_close", "Cover Close", SKS_FUNC_BUTTON, 35, "cover"),
    "ring_open": ToiletCommand("ring_open", "Ring Open", SKS_FUNC_BUTTON, 36, "cover"),
    "ring_close": ToiletCommand("ring_close", "Ring Close", SKS_FUNC_BUTTON, 36, "cover"),
    "night_light": ToiletCommand("night_light", "Night Light", SKS_FUNC_BUTTON, 34, "basic"),
    "ambient_light": ToiletCommand("ambient_light", "Ambient Light", SKS_FUNC_BUTTON, 33, "basic"),
    "aromatherapy": ToiletCommand("aromatherapy", "Aromatherapy", SKS_FUNC_BUTTON, 42, "basic"),
    "sterilization": ToiletCommand("sterilization", "Sterilization", SKS_FUNC_BUTTON, 47, "basic"),
    "infrared_therapy": ToiletCommand("infrared_therapy", "Infrared Therapy", SKS_FUNC_BUTTON, 45, "basic"),
    "user_1": ToiletCommand("user_1", "User Preset 1", SKS_FUNC_BUTTON, 48, "basic"),
    "user_2": ToiletCommand("user_2", "User Preset 2", SKS_FUNC_BUTTON, 50, "basic"),
    "auto_aroma_on": ToiletCommand("auto_aroma_on", "Auto Aroma On", SKS_FUNC_SETTING, 1, "advanced"),
    "auto_aroma_off": ToiletCommand("auto_aroma_off", "Auto Aroma Off", SKS_FUNC_SETTING, 1, "advanced"),
    "timed_aroma_on": ToiletCommand("timed_aroma_on", "Timed Aroma On", SKS_FUNC_SETTING, 2, "advanced"),
    "timed_aroma_off": ToiletCommand("timed_aroma_off", "Timed Aroma Off", SKS_FUNC_SETTING, 2, "advanced"),
    "auto_ambient_light_on": ToiletCommand("auto_ambient_light_on", "Auto Ambient Light On", SKS_FUNC_SETTING, 3, "advanced"),
    "auto_ambient_light_off": ToiletCommand("auto_ambient_light_off", "Auto Ambient Light Off", SKS_FUNC_SETTING, 3, "advanced"),
    "auto_foam_on": ToiletCommand("auto_foam_on", "Auto Foam On", SKS_FUNC_SETTING, 4, "advanced"),
    "auto_foam_off": ToiletCommand("auto_foam_off", "Auto Foam Off", SKS_FUNC_SETTING, 4, "advanced"),
    "auto_deodorizer_on": ToiletCommand("auto_deodorizer_on", "Auto Deodorizer On", SKS_FUNC_SETTING, 5, "advanced"),
    "auto_deodorizer_off": ToiletCommand("auto_deodorizer_off", "Auto Deodorizer Off", SKS_FUNC_SETTING, 5, "advanced"),
    "flush_on_leave_on": ToiletCommand("flush_on_leave_on", "Flush on Leave On", SKS_FUNC_SETTING, 6, "advanced"),
    "flush_on_leave_off": ToiletCommand("flush_on_leave_off", "Flush on Leave Off", SKS_FUNC_SETTING, 6, "advanced"),
    "all_season_heat_on": ToiletCommand("all_season_heat_on", "All-Season Heating On", SKS_FUNC_SETTING, 7, "advanced"),
    "all_season_heat_off": ToiletCommand("all_season_heat_off", "All-Season Heating Off", SKS_FUNC_SETTING, 7, "advanced"),
    "moisturize_on": ToiletCommand("moisturize_on", "Moisturize On", SKS_FUNC_SETTING, 9, "advanced"),
    "moisturize_off": ToiletCommand("moisturize_off", "Moisturize Off", SKS_FUNC_SETTING, 9, "advanced"),
    "radar_on": ToiletCommand("radar_on", "Radar On", SKS_FUNC_SETTING, 10, "advanced"),
    "radar_off": ToiletCommand("radar_off", "Radar Off", SKS_FUNC_SETTING, 10, "advanced"),
    "foot_sensor_on": ToiletCommand("foot_sensor_on", "Foot Sensor On", SKS_FUNC_SETTING, 11, "advanced"),
    "foot_sensor_off": ToiletCommand("foot_sensor_off", "Foot Sensor Off", SKS_FUNC_SETTING, 11, "advanced"),
    "foot_sensor_cover_on": ToiletCommand("foot_sensor_cover_on", "Foot Sensor Cover/Ring On", SKS_FUNC_SETTING, 12, "advanced"),
    "foot_sensor_cover_off": ToiletCommand("foot_sensor_cover_off", "Foot Sensor Cover/Ring Off", SKS_FUNC_SETTING, 12, "advanced"),
    "energy_saving_on": ToiletCommand("energy_saving_on", "Energy Saving On", SKS_FUNC_SETTING, 13, "advanced"),
    "energy_saving_off": ToiletCommand("energy_saving_off", "Energy Saving Off", SKS_FUNC_SETTING, 13, "advanced"),
    "commercial_mode_on": ToiletCommand("commercial_mode_on", "Commercial Mode On", SKS_FUNC_SETTING, 14, "advanced"),
    "commercial_mode_off": ToiletCommand("commercial_mode_off", "Commercial Mode Off", SKS_FUNC_SETTING, 14, "advanced"),
    "buzzer_on": ToiletCommand("buzzer_on", "Buzzer On", SKS_FUNC_SETTING, 15, "advanced"),
    "buzzer_off": ToiletCommand("buzzer_off", "Buzzer Off", SKS_FUNC_SETTING, 15, "advanced"),
    "display_on": ToiletCommand("display_on", "Display On", SKS_FUNC_SETTING, 16, "advanced"),
    "display_off": ToiletCommand("display_off", "Display Off", SKS_FUNC_SETTING, 16, "advanced"),
    "lid_flush_on": ToiletCommand("lid_flush_on", "Close Lid & Flush On", SKS_FUNC_SETTING, 17, "advanced"),
    "lid_flush_off": ToiletCommand("lid_flush_off", "Close Lid & Flush Off", SKS_FUNC_SETTING, 17, "advanced"),
    "lid_first_flush_on": ToiletCommand("lid_first_flush_on", "Lid First Then Flush On", SKS_FUNC_SETTING, 18, "advanced"),
    "lid_first_flush_off": ToiletCommand("lid_first_flush_off", "Lid First Then Flush Off", SKS_FUNC_SETTING, 18, "advanced"),
    "auto_ceramic_sterilize_on": ToiletCommand("auto_ceramic_sterilize_on", "Auto Ceramic Sterilize On", SKS_FUNC_SETTING, 19, "advanced"),
    "auto_ceramic_sterilize_off": ToiletCommand("auto_ceramic_sterilize_off", "Auto Ceramic Sterilize Off", SKS_FUNC_SETTING, 19, "advanced"),
    "auto_nozzle_sterilize_on": ToiletCommand("auto_nozzle_sterilize_on", "Auto Nozzle Sterilize On", SKS_FUNC_SETTING, 20, "advanced"),
    "auto_nozzle_sterilize_off": ToiletCommand("auto_nozzle_sterilize_off", "Auto Nozzle Sterilize Off", SKS_FUNC_SETTING, 20, "advanced"),
    "auto_water_sterilize_on": ToiletCommand("auto_water_sterilize_on", "Auto Water Sterilize On", SKS_FUNC_SETTING, 21, "advanced"),
    "auto_water_sterilize_off": ToiletCommand("auto_water_sterilize_off", "Auto Water Sterilize Off", SKS_FUNC_SETTING, 21, "advanced"),
}

SKS_SWITCH_DEFINITIONS = [
    SwitchDefinition("foam", "Foam Shield", "foam_on", "foam_off", has_state=False),
    SwitchDefinition("dry", "Blow Dry", "dry_on", "dry_off", has_state=False),
    SwitchDefinition("cover", "Toilet Cover", "cover_open", "cover_close", has_state=False),
    SwitchDefinition("ring", "Toilet Ring", "ring_open", "ring_close", has_state=False),
    SwitchDefinition("auto_aroma", "Auto Aroma", "auto_aroma_on", "auto_aroma_off"),
    SwitchDefinition("timed_aroma", "Timed Aroma", "timed_aroma_on", "timed_aroma_off"),
    SwitchDefinition("auto_ambient_light", "Auto Ambient Light", "auto_ambient_light_on", "auto_ambient_light_off"),
    SwitchDefinition("auto_foam", "Auto Foam", "auto_foam_on", "auto_foam_off"),
    SwitchDefinition("auto_deodorizer", "Auto Deodorizer", "auto_deodorizer_on", "auto_deodorizer_off"),
    SwitchDefinition("flush_on_leave", "Flush on Leave", "flush_on_leave_on", "flush_on_leave_off"),
    SwitchDefinition("all_season_heat", "All-Season Heating", "all_season_heat_on", "all_season_heat_off"),
    SwitchDefinition("moisturize", "Moisturize", "moisturize_on", "moisturize_off"),
    SwitchDefinition("radar", "Radar", "radar_on", "radar_off"),
    SwitchDefinition("foot_sensor", "Foot Sensor", "foot_sensor_on", "foot_sensor_off"),
    SwitchDefinition("foot_sensor_cover", "Foot Sensor Cover/Ring", "foot_sensor_cover_on", "foot_sensor_cover_off"),
    SwitchDefinition("energy_saving", "Energy Saving", "energy_saving_on", "energy_saving_off"),
    SwitchDefinition("commercial_mode", "Commercial Mode", "commercial_mode_on", "commercial_mode_off"),
    SwitchDefinition("buzzer", "Buzzer", "buzzer_on", "buzzer_off"),
    SwitchDefinition("display", "Display", "display_on", "display_off"),
    SwitchDefinition("lid_flush", "Close Lid & Flush", "lid_flush_on", "lid_flush_off"),
    SwitchDefinition("lid_first_flush", "Lid First Then Flush", "lid_first_flush_on", "lid_first_flush_off"),
    SwitchDefinition("auto_ceramic_sterilize", "Auto Ceramic Sterilize", "auto_ceramic_sterilize_on", "auto_ceramic_sterilize_off"),
    SwitchDefinition("auto_nozzle_sterilize", "Auto Nozzle Sterilize", "auto_nozzle_sterilize_on", "auto_nozzle_sterilize_off"),
    SwitchDefinition("auto_water_sterilize", "Auto Water Sterilize", "auto_water_sterilize_on", "auto_water_sterilize_off"),
]

SKS_BUTTON_DEFINITIONS = [
    ("flush", "Full Flush", "flush"),
    ("small_flush", "Small Flush", "small_flush"),
    ("stop", "Stop All", "stop"),
    ("self_clean", "Self Clean", "self_clean"),
    ("user_1", "User Preset 1", "user_1"),
    ("user_2", "User Preset 2", "user_2"),
    ("butt_wash", "Butt Wash", "butt_wash"),
    ("women_wash", "Women's Wash", "women_wash"),
    ("child_wash", "Child Wash", "child_wash"),
    ("assisted_wash", "Assisted Wash", "assisted_wash"),
    ("one_click_clean", "One-Click Clean", "one_click_clean"),
    ("moving_wash", "Moving Wash", "moving_wash"),
    ("massage", "Massage", "massage"),
    ("water_pattern", "Water Pattern", "water_pattern"),
    ("night_light", "Night Light", "night_light"),
    ("ambient_light", "Ambient Light", "ambient_light"),
    ("aromatherapy", "Aromatherapy", "aromatherapy"),
    ("sterilization", "Sterilization", "sterilization"),
    ("infrared_therapy", "Infrared Therapy", "infrared_therapy"),
]

SKS_NUMBER_DEFINITIONS = [
    # Contrôles (8e élément non-fourni → False)
    ("position", "Nozzle Position", 7, 0, 4, 1, "level"),
    ("pressure", "Water Pressure", 13, 0, 2, 1, "level"),
    ("seat_temp", "Seat Temperature", 22, 0, 2, 1, "level"),
    ("water_temp", "Water Temperature", 19, 0, 2, 1, "level"),
    ("wind_temp", "Wind Temperature", 23, 0, 2, 1, "level"),
    ("wind_speed", "Wind Speed", 57, 0, 4, 1, "level"),
    # Réglages (8e élément True = config)
    ("radar_level", "Radar Level", 28, 1, 5, 1, "level", True),
    ("flush_level", "Flush Level", 29, 1, 5, 1, "level", True),
    ("cover_force", "Cover Force", 30, 1, 5, 1, "level", True),
    ("ring_force", "Ring Force", 31, 1, 5, 1, "level", True),
    ("post_leave_flush_time", "Post-Leave Flush Time", 32, 3, 60, 1, "s", True),
    ("auto_close_delay", "Auto Close Delay", 33, 1, 5, 1, "level", True),
]


# ============================================================================
# HEGII PROTOCOL MODEL (0x2E00/0x2E10/0x2E11, best-effort across all models)
# ============================================================================

HEGII_TOILET_COMMANDS = {
    # Actions / buttons
    "refresh": ToiletCommand("refresh", "Refresh Status", -1, 0, "diagnostic"),
    "stop": ToiletCommand("stop", "Stop All", HEGII_CMD_STOP, 1, "basic"),
    "flush": ToiletCommand("flush", "Full Flush", HEGII_CMD_FLUSH, 1, "cleaning"),
    "small_flush": ToiletCommand("small_flush", "Small Flush", HEGII_CMD_SMALL_FLUSH, 1, "cleaning"),
    "cover": ToiletCommand("cover", "Open Cover", HEGII_CMD_COVER, 1, "cover"),
    "ring": ToiletCommand("ring", "Toggle Ring", HEGII_CMD_RING, 1, "cover"),
    "close_cover": ToiletCommand("close_cover", "Close Cover", HEGII_CMD_CLOSE_COVER, 1, "cover"),
    "butt_wash": ToiletCommand("butt_wash", "Butt Wash", HEGII_CMD_BUTT_WASH, None, "wash"),
    "women_wash": ToiletCommand("women_wash", "Women's Wash", HEGII_CMD_WOMEN_WASH, None, "wash"),
    "comfort_wash": ToiletCommand("comfort_wash", "Comfort Wash", HEGII_CMD_COMFORT_WASH, None, "wash"),
    "power_wash": ToiletCommand("power_wash", "Power Wash", HEGII_CMD_POWER_WASH, None, "wash"),
    "moving_wash": ToiletCommand("moving_wash", "Moving Wash", HEGII_CMD_MOVE_CLEAN, 1, "wash"),
    "blow_dry": ToiletCommand("blow_dry", "Blow Dry", HEGII_CMD_BLOW_DRY, None, "cleaning"),
    "night_light": ToiletCommand("night_light", "Night Light Trigger", HEGII_CMD_NIGHT_LIGHT, 1, "basic"),
    "foam": ToiletCommand("foam", "Foam Shield", HEGII_CMD_FOAM, 1, "basic"),
    "nozzle_clean": ToiletCommand("nozzle_clean", "Nozzle Clean", HEGII_CMD_NOZZLE_CLEAN, 1, "cleaning"),
    # Switches (real state backed by 0xA6 0x05 AutoSetBits)
    "ambient_light_on": ToiletCommand("ambient_light_on", "Ambient Light On", HEGII_CMD_AMBIENT_LIGHT, 1, "basic"),
    "ambient_light_off": ToiletCommand("ambient_light_off", "Ambient Light Off", HEGII_CMD_AMBIENT_LIGHT, 0, "basic"),
    "energy_saving_on": ToiletCommand("energy_saving_on", "Energy Saving On", HEGII_CMD_ENERGY_SAVING, 1, "basic"),
    "energy_saving_off": ToiletCommand("energy_saving_off", "Energy Saving Off", HEGII_CMD_ENERGY_SAVING, 0, "basic"),
    "auto_night_light_on": ToiletCommand("auto_night_light_on", "Auto Night Light On", HEGII_CMD_AUTO_NIGHT_LIGHT, 1, "basic"),
    "auto_night_light_off": ToiletCommand("auto_night_light_off", "Auto Night Light Off", HEGII_CMD_AUTO_NIGHT_LIGHT, 0, "basic"),
    "auto_open_cover_on": ToiletCommand("auto_open_cover_on", "Auto Open Cover On", HEGII_CMD_AUTO_OPEN_COVER, 1, "advanced"),
    "auto_open_cover_off": ToiletCommand("auto_open_cover_off", "Auto Open Cover Off", HEGII_CMD_AUTO_OPEN_COVER, 0, "advanced"),
    "auto_flush_on": ToiletCommand("auto_flush_on", "Auto Flush On", HEGII_CMD_AUTO_FLUSH, 1, "advanced"),
    "auto_flush_off": ToiletCommand("auto_flush_off", "Auto Flush Off", HEGII_CMD_AUTO_FLUSH, 0, "advanced"),
    "smart_seat_temp_on": ToiletCommand("smart_seat_temp_on", "Smart Seat Temp On", HEGII_CMD_SMART_SEAT_TEMP, 1, "advanced"),
    "smart_seat_temp_off": ToiletCommand("smart_seat_temp_off", "Smart Seat Temp Off", HEGII_CMD_SMART_SEAT_TEMP, 0, "advanced"),
    "electrolyzed_water_on": ToiletCommand("electrolyzed_water_on", "Electrolyzed Water On", HEGII_CMD_ELECTROLYZED_WATER, 1, "advanced"),
    "electrolyzed_water_off": ToiletCommand("electrolyzed_water_off", "Electrolyzed Water Off", HEGII_CMD_ELECTROLYZED_WATER, 0, "advanced"),
    "auto_deodorizer_on": ToiletCommand("auto_deodorizer_on", "Auto Deodorizer On", HEGII_CMD_AUTO_DEODORIZER, 1, "advanced"),
    "auto_deodorizer_off": ToiletCommand("auto_deodorizer_off", "Auto Deodorizer Off", HEGII_CMD_AUTO_DEODORIZER, 0, "advanced"),
    # Silent mode is inverted relative to AutoSetBits bit 10 (Buzzer)
    "silent_mode_on": ToiletCommand("silent_mode_on", "Silent Mode On", HEGII_CMD_BUZZER, 0, "advanced"),
    "silent_mode_off": ToiletCommand("silent_mode_off", "Silent Mode Off", HEGII_CMD_BUZZER, 1, "advanced"),
    "foot_sensor_on": ToiletCommand("foot_sensor_on", "Foot Sensor On", HEGII_CMD_FOOT_SENSOR, 1, "advanced"),
    "foot_sensor_off": ToiletCommand("foot_sensor_off", "Foot Sensor Off", HEGII_CMD_FOOT_SENSOR, 0, "advanced"),
    "moisturize_on": ToiletCommand("moisturize_on", "Moisturize On", HEGII_CMD_MOISTURIZE, 1, "advanced"),
    "moisturize_off": ToiletCommand("moisturize_off", "Moisturize Off", HEGII_CMD_MOISTURIZE, 0, "advanced"),
    "holiday_mode_on": ToiletCommand("holiday_mode_on", "Holiday Mode On", HEGII_CMD_HOLIDAY_MODE, 1, "advanced"),
    "holiday_mode_off": ToiletCommand("holiday_mode_off", "Holiday Mode Off", HEGII_CMD_HOLIDAY_MODE, 0, "advanced"),
    "close_cover_flush_on": ToiletCommand("close_cover_flush_on", "Close Lid Flush On", HEGII_CMD_CLOSE_COVER_FLUSH, 1, "advanced"),
    "close_cover_flush_off": ToiletCommand("close_cover_flush_off", "Close Lid Flush Off", HEGII_CMD_CLOSE_COVER_FLUSH, 0, "advanced"),
    "auto_foam_on": ToiletCommand("auto_foam_on", "Auto Foam On", HEGII_CMD_AUTO_FOAM, 1, "advanced"),
    "auto_foam_off": ToiletCommand("auto_foam_off", "Auto Foam Off", HEGII_CMD_AUTO_FOAM, 0, "advanced"),
    "empty_clean_tube_on": ToiletCommand("empty_clean_tube_on", "Anti-Scale Tube On", HEGII_CMD_EMPTY_CLEAN_TUBE, 1, "advanced"),
    "empty_clean_tube_off": ToiletCommand("empty_clean_tube_off", "Anti-Scale Tube Off", HEGII_CMD_EMPTY_CLEAN_TUBE, 0, "advanced"),
    "male_urine_flush_on": ToiletCommand("male_urine_flush_on", "Urine Flush On", HEGII_CMD_MALE_URINE_FLUSH, 1, "advanced"),
    "male_urine_flush_off": ToiletCommand("male_urine_flush_off", "Urine Flush Off", HEGII_CMD_MALE_URINE_FLUSH, 0, "advanced"),
}

HEGII_BUTTON_DEFINITIONS = [
    ("refresh", "Refresh Status", "refresh", "diagnostic"),
    ("stop", "Stop All", "stop"),
    ("flush", "Full Flush", "flush"),
    ("small_flush", "Small Flush", "small_flush"),
    ("cover", "Open Cover", "cover"),
    ("ring", "Toggle Ring", "ring"),
    ("close_cover", "Close Cover", "close_cover"),
    ("butt_wash", "Butt Wash", "butt_wash"),
    ("women_wash", "Women's Wash", "women_wash"),
    ("comfort_wash", "Comfort Wash", "comfort_wash"),
    ("power_wash", "Power Wash", "power_wash"),
    ("moving_wash", "Moving Wash", "moving_wash"),
    ("blow_dry", "Blow Dry", "blow_dry"),
    ("night_light", "Night Light Trigger", "night_light"),
    ("foam", "Foam Shield", "foam"),
    ("nozzle_clean", "Nozzle Clean", "nozzle_clean", True),
]

HEGII_SWITCH_DEFINITIONS = [
    SwitchDefinition("ambient_light", "Ambient Light", "ambient_light_on", "ambient_light_off", has_state=True, is_config=False),
    SwitchDefinition("energy_saving", "Energy Saving", "energy_saving_on", "energy_saving_off", has_state=True, is_config=False),
    SwitchDefinition("auto_night_light", "Auto Night Light", "auto_night_light_on", "auto_night_light_off", has_state=True, is_config=False),
    SwitchDefinition("auto_open_cover", "Auto Open Cover", "auto_open_cover_on", "auto_open_cover_off", has_state=True, is_config=True),
    SwitchDefinition("auto_flush", "Auto Flush", "auto_flush_on", "auto_flush_off", has_state=True, is_config=True),
    SwitchDefinition("smart_seat_temp", "Smart Seat Temp", "smart_seat_temp_on", "smart_seat_temp_off", has_state=True, is_config=True),
    SwitchDefinition("electrolyzed_water", "Electrolyzed Water", "electrolyzed_water_on", "electrolyzed_water_off", has_state=True, is_config=True),
    SwitchDefinition("auto_deodorizer", "Auto Deodorizer", "auto_deodorizer_on", "auto_deodorizer_off", has_state=True, is_config=True),
    SwitchDefinition("silent_mode", "Silent Mode", "silent_mode_on", "silent_mode_off", has_state=True, is_config=True),
    SwitchDefinition("foot_sensor", "Foot Sensor", "foot_sensor_on", "foot_sensor_off", has_state=True, is_config=True),
    SwitchDefinition("moisturize", "Moisturize", "moisturize_on", "moisturize_off", has_state=True, is_config=True),
    SwitchDefinition("holiday_mode", "Holiday Mode", "holiday_mode_on", "holiday_mode_off", has_state=True, is_config=True),
    SwitchDefinition("close_cover_flush", "Close Lid Flush", "close_cover_flush_on", "close_cover_flush_off", has_state=True, is_config=True),
    SwitchDefinition("auto_foam", "Auto Foam", "auto_foam_on", "auto_foam_off", has_state=True, is_config=True),
    SwitchDefinition("empty_clean_tube", "Anti-Scale Tube", "empty_clean_tube_on", "empty_clean_tube_off", has_state=True, is_config=True),
    SwitchDefinition("male_urine_flush", "Urine Flush", "male_urine_flush_on", "male_urine_flush_off", has_state=True, is_config=True),
]

HEGII_NUMBER_DEFINITIONS = [
    ("seat_temp", "Seat Temperature", HEGII_CMD_SEAT_TEMP, 0, 5, 1, "level"),
    ("water_temp", "Water Temperature", HEGII_CMD_WATER_TEMP, 0, 5, 1, "level"),
    ("wind_temp", "Wind Temperature", HEGII_CMD_WIND_TEMP, 0, 5, 1, "level"),
    ("pressure", "Water Pressure", HEGII_CMD_WATER_PRESSURE, 1, 5, 1, "level"),
    ("position", "Nozzle Position", HEGII_CMD_POSITION, 1, 5, 1, "level"),
    ("radar_level", "Radar Level", HEGII_CMD_RADAR_LEVEL, 1, 5, 1, "level", True),
]

# Tuple: (id, name, state_key, device_class, unit, state_class, is_diagnostic, enabled_default)
HEGII_SENSOR_DEFINITIONS = [
    ("connection", "Connection Status", "connection", None, None, None, True, True),
    ("seat_temp_actual", "Seat Temperature (Actual)", "seat_temp_actual", "temperature", "°C", "measurement", False, True),
    ("in_water_temp", "Inlet Water Temperature", "in_water_temp", "temperature", "°C", "measurement", False, True),
    ("out_water_temp", "Outlet Water Temperature", "out_water_temp", "temperature", "°C", "measurement", False, True),
    ("dry_temp_actual", "Dryer Temperature", "dry_temp_actual", "temperature", "°C", "measurement", False, True),
    ("env_temp", "Ambient Temperature", "env_temp", "temperature", "°C", "measurement", False, True),
    ("power_on_days", "Power-On Days", "power_on_days", None, "d", "total_increasing", True, True),
    ("flush_count", "Flush Count", "flush_count", None, None, "total_increasing", True, True),
    ("error_code", "Error Code", "error_code", None, None, None, True, True),
    ("detected_model", "Detected Model", "detected_model", None, None, None, True, True),
    ("butt_wash_count", "Butt Wash Count", "butt_wash_count", None, None, "total_increasing", True, False),
    ("women_wash_count", "Women's Wash Count", "women_wash_count", None, None, "total_increasing", True, False),
    ("dry_count", "Dry Count", "dry_count", None, None, "total_increasing", True, False),
    ("radar_distance", "Radar Distance", "radar_distance", None, None, "measurement", True, False),
    ("cover_ring_state", "Cover/Ring State", "cover_ring_state", None, None, None, True, False),
    ("seat_status_raw", "Seat Status (Raw)", "seat_status_raw", None, None, None, True, False),
    ("flush_state_raw", "Flush State (Raw)", "flush_state_raw", None, None, None, True, False),
]


# ============================================================================
# TOILET MODELS REGISTRY
# ============================================================================

TOILET_MODELS: dict[str, ToiletModel] = {
    "dm_smart_toilet": ToiletModel(
        id="dm_smart_toilet",
        name="DM Smart Toilet",
        description="DM-Toilet-Control protocol (fixed 8-byte packets, header 0xAA)",
        commands=DM_SMART_TOILET_COMMANDS,
        features=["light", "rgb", "wash", "cover", "flush", "blow_dry",
                  "auto_flush", "auto_foam", "aging_mode", "virtual_seat",
                  "user_presets", "advanced_settings", "light_mode"],
        manufacturer="DM",
        protocol=PROTOCOL_DM,
        switch_definitions=DM_SWITCH_DEFINITIONS,
        button_definitions=DM_BUTTON_DEFINITIONS,
        number_definitions=DM_NUMBER_DEFINITIONS,
    ),
    "sks_toilet": ToiletModel(
        id="sks_toilet",
        name="SKS Smart Toilet",
        description="SKS protocol (variable-length packets, header 0x33)",
        commands=SKS_TOILET_COMMANDS,
        features=["wash", "cover", "flush", "small_flush", "dry", "foam",
                  "night_light", "ambient_light", "aromatherapy", "sterilization",
                  "infrared_therapy", "self_clean", "user_presets",
                  "auto_aroma", "timed_aroma", "auto_ambient_light", "auto_foam",
                  "auto_deodorizer", "flush_on_leave", "all_season_heat",
                  "moisturize", "radar", "foot_sensor", "energy_saving",
                  "buzzer", "display", "advanced_settings"],
        manufacturer="SKS",
        protocol=PROTOCOL_SKS,
        switch_definitions=SKS_SWITCH_DEFINITIONS,
        button_definitions=SKS_BUTTON_DEFINITIONS,
        number_definitions=SKS_NUMBER_DEFINITIONS,
    ),
    "hegii_toilet": ToiletModel(
        id="hegii_toilet",
        name="Hegii Smart Toilet",
        description=(
            "Hegii (恒洁) 0x2E00/0x2E10/0x2E11 protocol with real state feedback "
            "(hardware-verified on H5_HCE890A01; best-effort for other models)"
        ),
        commands=HEGII_TOILET_COMMANDS,
        features=[
            "wash", "cover", "flush", "small_flush", "dry", "foam",
            "night_light", "ambient_light", "auto_night_light", "auto_flush",
            "auto_open_cover", "smart_seat_temp", "electrolyzed_water",
            "auto_deodorizer", "silent_mode", "foot_sensor", "moisturize",
            "holiday_mode", "close_cover_flush", "auto_foam",
            "empty_clean_tube", "male_urine_flush", "energy_saving",
            "notify_state", "on_demand_ble",
        ],
        manufacturer="Hegii",
        protocol=PROTOCOL_HEGII,
        service_uuid=HEGII_SERVICE_UUID,
        write_char_uuid=HEGII_WRITE_UUID,
        notify_char_uuid=HEGII_NOTIFY_UUID,
        switch_definitions=HEGII_SWITCH_DEFINITIONS,
        button_definitions=HEGII_BUTTON_DEFINITIONS,
        number_definitions=HEGII_NUMBER_DEFINITIONS,
        sensor_definitions=HEGII_SENSOR_DEFINITIONS,
    ),
}

DEFAULT_MODEL = "dm_smart_toilet"


# ============================================================================
# SLIDER FUNCTION → KEY MAP (used to remember last-set values)
# ============================================================================

DM_SLIDER_FUNCTION_TO_KEY = {
    DM_FUNC_SEAT_TEMP: "seat_temp",
    DM_FUNC_WATER_TEMP: "water_temp",
    DM_FUNC_WIND_TEMP: "wind_temp",
    DM_FUNC_WATER_PRESSURE: "pressure",
    DM_FUNC_POSITION: "position",
}

SKS_SLIDER_FUNCTION_TO_KEY = {
    7: "position",
    13: "pressure",
    19: "water_temp",
    22: "seat_temp",
    23: "wind_temp",
    57: "wind_speed",
    28: "radar_level",
    29: "flush_level",
    30: "cover_force",
    31: "ring_force",
    32: "post_leave_flush_time",
    33: "auto_close_delay",
}


# Temperature/pressure shortcuts (for service calls)
TEMP_FUNCTIONS = {
    "seat": DM_FUNC_SEAT_TEMP,
    "water": DM_FUNC_WATER_TEMP,
    "wind": DM_FUNC_WIND_TEMP,
}
HEGII_TEMP_FUNCTIONS = {
    "seat": HEGII_CMD_SEAT_TEMP,
    "water": HEGII_CMD_WATER_TEMP,
    "wind": HEGII_CMD_WIND_TEMP,
}
SKS_TEMP_FUNCTIONS = {
    "seat": 22,
    "water": 19,
    "wind": 23,
}
PRESSURE_FUNCTION = DM_FUNC_WATER_PRESSURE
POSITION_FUNCTION = DM_FUNC_POSITION

MIN_LEVEL = 0
MAX_LEVEL = 5

# Entity icons
ICONS = {
    "light": "mdi:lightbulb",
    "power": "mdi:power",
    "eco": "mdi:leaf",
    "foam": "mdi:chart-bubble",
    "auto_mode": "mdi:autorenew",
    "women_wash": "mdi:shower",
    "butt_wash": "mdi:water",
    "child_wash": "mdi:baby-carriage",
    "massage": "mdi:spa",
    "blow_dry": "mdi:hair-dryer",
    "cover": "mdi:toilet",
    "ring": "mdi:circle-outline",
    "flush": "mdi:water-pump",
    "small_flush": "mdi:water-pump-off",
    "stop": "mdi:stop",
    "self_clean": "mdi:brush",
    "seat_temp": "mdi:thermometer",
    "water_temp": "mdi:thermometer-water",
    "wind_temp": "mdi:thermometer-chevron",
    "pressure": "mdi:gauge",
    "position": "mdi:axis-arrow",
    "connection": "mdi:bluetooth-connect",
    "auto_flush": "mdi:water-sync",
    "auto_foam": "mdi:chart-bubble",
    "aging_mode": "mdi:cog-outline",
    "virtual_seat": "mdi:seat",
    "auto_night_light": "mdi:lightbulb-night",
    "user_1": "mdi:account",
    "user_2": "mdi:account-outline",
    "lid_open_force_plus": "mdi:plus",
    "lid_open_force_minus": "mdi:minus",
    "lid_close_force_plus": "mdi:plus",
    "lid_close_force_minus": "mdi:minus",
    "ring_open_force_plus": "mdi:plus",
    "ring_open_force_minus": "mdi:minus",
    "ring_close_force_plus": "mdi:plus",
    "ring_close_force_minus": "mdi:minus",
    "volume_plus": "mdi:volume-plus",
    "volume_minus": "mdi:volume-minus",
    "flush_time_plus": "mdi:plus",
    "flush_time_minus": "mdi:minus",
    "radar_plus": "mdi:plus",
    "radar_minus": "mdi:minus",
    "auto_close_plus": "mdi:plus",
    "auto_close_minus": "mdi:minus",
    "light_mode": "mdi:lightbulb-multiple",
    # SKS-specific
    "night_light": "mdi:weather-night",
    "ambient_light": "mdi:lightbulb-group",
    "aromatherapy": "mdi:spa",
    "sterilization": "mdi:shield-bug-outline",
    "infrared_therapy": "mdi:radiator",
    "assisted_wash": "mdi:hand-wash",
    "one_click_clean": "mdi:auto-fix",
    "moving_wash": "mdi:swap-horizontal",
    "water_pattern": "mdi:waves",
    "auto_aroma": "mdi:spa-outline",
    "timed_aroma": "mdi:timer-sand",
    "auto_ambient_light": "mdi:lightbulb-auto",
    "auto_deodorizer": "mdi:air-filter",
    "flush_on_leave": "mdi:exit-run",
    "all_season_heat": "mdi:thermometer-check",
    "moisturize": "mdi:water-opacity",
    "radar": "mdi:radar",
    "foot_sensor": "mdi:foot-print",
    "foot_sensor_cover": "mdi:foot-print",
    "energy_saving": "mdi:leaf",
    "commercial_mode": "mdi:store",
    "buzzer": "mdi:bell",
    "display": "mdi:monitor",
    "lid_flush": "mdi:toilet",
    "lid_first_flush": "mdi:toilet",
    "auto_ceramic_sterilize": "mdi:shield-check",
    "auto_nozzle_sterilize": "mdi:shield-check",
    "auto_water_sterilize": "mdi:shield-check",
    "wind_speed": "mdi:fan",
    "radar_level": "mdi:radar",
    "flush_level": "mdi:water-pump",
    "cover_force": "mdi:rotate-right",
    "ring_force": "mdi:rotate-left",
    "post_leave_flush_time": "mdi:timer-outline",
    "auto_close_delay": "mdi:timer-lock-outline",
    # Hegii-specific
    "refresh": "mdi:refresh",
    "close_cover": "mdi:toilet",
    "comfort_wash": "mdi:shower-head",
    "power_wash": "mdi:water-plus",
    "nozzle_clean": "mdi:spray",
    "auto_open_cover": "mdi:motion-sensor",
    "smart_seat_temp": "mdi:thermometer-auto",
    "electrolyzed_water": "mdi:water-check",
    "silent_mode": "mdi:volume-off",
    "holiday_mode": "mdi:beach",
    "close_cover_flush": "mdi:toilet",
    "empty_clean_tube": "mdi:pipe-wrench",
    "male_urine_flush": "mdi:water-sync",
    "seat_temp_actual": "mdi:thermometer",
    "in_water_temp": "mdi:thermometer-water",
    "out_water_temp": "mdi:thermometer-water",
    "dry_temp_actual": "mdi:thermometer",
    "env_temp": "mdi:home-thermometer",
    "power_on_days": "mdi:calendar-clock",
    "flush_count": "mdi:counter",
    "butt_wash_count": "mdi:counter",
    "women_wash_count": "mdi:counter",
    "dry_count": "mdi:counter",
    "error_code": "mdi:alert-circle-outline",
    "detected_model": "mdi:identifier",
    "radar_distance": "mdi:radar",
    "cover_ring_state": "mdi:toilet",
    "seat_status_raw": "mdi:seat",
    "flush_state_raw": "mdi:water-pump",
}


# Default fallbacks (used if a model doesn't override)
SWITCH_DEFINITIONS = DM_SWITCH_DEFINITIONS
BUTTON_DEFINITIONS = DM_BUTTON_DEFINITIONS
NUMBER_DEFINITIONS = DM_NUMBER_DEFINITIONS
SENSOR_DEFINITIONS = [
    ("connection", "Connection Status", "connection", None, None, None),
]


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def get_model(model_id: str | None = None) -> ToiletModel:
    if model_id and model_id in TOILET_MODELS:
        return TOILET_MODELS[model_id]
    return TOILET_MODELS[DEFAULT_MODEL]


def get_model_commands(model_id: str | None = None) -> dict[str, ToiletCommand]:
    return get_model(model_id).commands


def get_model_features(model_id: str | None = None) -> list[str]:
    return get_model(model_id).features


def get_model_switch_definitions(model_id: str | None = None) -> list[SwitchDefinition]:
    model = get_model(model_id)
    return model.switch_definitions if model.switch_definitions is not None else SWITCH_DEFINITIONS


def get_model_button_definitions(model_id: str | None = None) -> list[tuple]:
    model = get_model(model_id)
    return model.button_definitions if model.button_definitions is not None else BUTTON_DEFINITIONS


def get_model_number_definitions(model_id: str | None = None) -> list[tuple]:
    model = get_model(model_id)
    return model.number_definitions if model.number_definitions is not None else NUMBER_DEFINITIONS


def get_model_sensor_definitions(model_id: str | None = None) -> list[tuple]:
    model = get_model(model_id)
    return model.sensor_definitions if model.sensor_definitions is not None else SENSOR_DEFINITIONS


def command_exists(command_name: str, model_id: str | None = None) -> bool:
    return command_name in get_model_commands(model_id)
