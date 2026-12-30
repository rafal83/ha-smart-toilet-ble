# Hegii (恒洁) BLE Protocol Documentation

> Clean-room protocol specification documented for Home Assistant local interoperability. Contains **no** vendor app source code, assets, or personal device identifiers.

## Hardware Verification Status

| Scope | Status |
|---|---|
| `H5_HCE890A01` (`mainType=28 / 0x1C`, `subType=8 / 0x08`), MainBrd `V115`, RecvBrd `V108`, Rotary `V116`, BLE `V126` | **Verified on real hardware** (read-only queries + `0x16` / `0x26` / `0x2F` write & read-back) |
| Remaining 194 `(mainType, subType)` entries in `hegii.py` (`H3`, `H5`, `H35`, `H360`, `Q5`, `Q6`, `Q7`, `M2-2`, `DCE*`, `LCE*`, `DCQ*`, etc.) | **Best-effort** (share the same `0x2E00` GATT service and `0xAA` framing; individual features/payload lengths may vary by firmware) |

## 1. BLE Discovery & Advertisement

- **Pairing / Encryption**: None. No application-layer handshake is required before issuing queries or commands.
- **Local Name**: Starts with `HG_` (pattern: `HG_<mac_lsb><mainType><subType>`).
- **Manufacturer Data** (key `0xABCD`, little-endian bytes `CD AB` on wire):
  - Bytes `0..5`: reversed 6-byte device MAC address (`bytes[0:6][::-1]`)
  - Byte `6`: `mainType` (expected `1..128`; `0x1C` = 28 for `H5_HCE890A01`)
  - Byte `7`: `subType` (masked with `& 0x7F`; `0x08` = 8 for `H5_HCE890A01`)
  - Byte `8` (optional): mainboard firmware version (e.g., `0x73` = `115` → `V115`)

## 2. GATT Service & Characteristics

| Role | UUID | Observed Properties |
|---|---|---|
| Service | `00002e00-0000-1000-8000-00805f9b34fb` | Vendor-specific primary service |
| Notify | `00002e10-0000-1000-8000-00805f9b34fb` | `notify` (pushes `0xA6 0x07` automatically after subscribe) |
| Write | `00002e11-0000-1000-8000-00805f9b34fb` | `write-without-response` (`response=False`) |

> Secondary characteristics `0x2e12..0x2e14` and service `02f00000-0000-0000-0000-00000000fe00` exist on the device (likely OTA/DFU) and are not used.

## 3. Frame Format & Checksum

```text
Offset  Len  Field        Value / Formula
------  ---  -----------  -----------------------------------------------
0       1    header       0xAA
1       1    version      0x01
2       1    const2       0x20
3       1    const3       0x01
4       1    msg_id       uint8 incrementing sequence number
5       1    reserved     0x00
6       1    total_len    Total frame length in bytes (13 + len(extra))
7       1    reserved     0x00
8       1    direction    0x0C = request, 0x0B = response
9       1    payload_len  request (0x0C): total_len - 11 (= 2 + len(extra)); response (0x0B): total_len - 12 (= 1 + len(body))
10      1    cmd          Main opcode (0xA6 for system queries)
11      1    sub / val    Subcommand (for 0xA6) or value/level (for writes)
12..n   var  extra        Optional extra payload bytes
n+1     1    checksum     sum(frame[0..n]) & 0xFF
```

```python
def build_frame(cmd: int, sub: int, extra: bytes = b"", msg_id: int = 1) -> bytes:
    frame = bytearray([
        0xAA, 0x01, 0x20, 0x01,
        msg_id & 0xFF, 0x00,
        13 + len(extra), 0x00,
        0x0C, 2 + len(extra),
        cmd & 0xFF, sub & 0xFF,
    ])
    frame.extend(extra)
    frame.append(sum(frame) & 0xFF)
    return bytes(frame)
```

## 4. Read-Only Queries (`cmd = 0xA6`)

| Sub | Name | Example Request (`msg_id=0x01`) | Hardware Verified (H5 V115) |
|---|---|---|---|
| `0x03` | Live status (`DevStatus`) | `AA 01 20 01 01 00 0D 00 0C 02 A6 03 91` | Yes (17-byte body) |
| `0x04` | Levels (`Level`) | `AA 01 20 01 01 00 0D 00 0C 02 A6 04 92` | Yes (9-byte body) |
| `0x05` | Feature bitmask (`AutoSetBits`) | `AA 01 20 01 01 00 0D 00 0C 02 A6 05 93` | Yes (4-byte LE uint32) |
| `0x06` | Trigger bitmask (`TrigBits`) | Passive | Not observed |
| `0x07` | Model & versions (`DevVersion`) | `AA 01 20 01 01 00 0D 00 0C 02 A6 07 95` | Yes (also auto-pushed on subscribe) |
| `0x08` | Usage statistics (`Statis`) | `AA 01 20 01 01 00 0D 00 0C 02 A6 08 96` | Yes (20-byte body, 10 × uint16 LE) |
| `0x09` | Error flags (`Error`) | `AA 01 20 01 01 00 0D 00 0C 02 A6 09 97` | Yes (3-byte bitmask) |
| `0x0A` | UUID / SN | `AA 01 20 01 01 00 0D 00 0C 02 A6 0A 98` | No reply within 1.2s on V115 |
| `0x0B` | Time sync | Extra 7 bytes: `[sec, min, hour, week, day, month, year-2000]` | Untested |

## 5. Control Opcodes

> **No immediate ACK**: Hegii toilets do **not** emit a confirmation notify after a write. Follow up with `0xA6 0x05` (settings) or `0xA6 0x04` (levels) after ~0.8s to confirm the updated state.

### 5.1 Action Commands (Buttons)

| Action | `cmd` | `val` | Safety Note |
|---|---|---|---|
| Stop All | `0x00` | `0x01` | Safe |
| Full Flush | `0x01` | `0x01` | Do not automate |
| Small Flush | `0x02` | `0x01` | Do not automate |
| Open Cover | `0x04` | `0x01` | Use caution |
| Toggle Ring | `0x05` | `0x01` | Use caution |
| Close Cover | `0x06` | `0x01` | Use caution |
| Power Wash | `0x0B` | `1..5` (pressure) | Do not automate |
| Butt Wash | `0x0D` | `1..5` (pressure) | Do not automate |
| Women's Wash | `0x0E` | `1..5` (pressure) | Do not automate |
| Moving Wash | `0x10` | `0x01` | Do not automate |
| Foam Shield | `0x13` | `0x01` | Model-dependent |
| Comfort Wash | `0x14` | `1..5` (pressure) | Do not automate |
| Blow Dry | `0x17` | `0..5` (wind temp) | Do not automate |
| Night Light Trigger | `0x1F` | `0x01` | Untested (toggle vs on-only TBD) |
| Nozzle Clean | `0x29` | `0x01` | Stop via `0x00 0x01` |

### 5.2 Level Commands (`0xA6 0x04` feedback)

| Parameter | `cmd` | Range | Hardware Verified |
|---|---|---|---|
| Nozzle Position | `0x0F` | `1..5` | Read verified |
| Water Temperature | `0x15` | `0..5` | Read verified |
| Seat Temperature | `0x16` | `0..5` | **Write verified** (`1 → 2 → 1`) |
| Wind Temperature | `0x18` | `0..5` | Read verified |
| Water Pressure | `0x19` | `1..5` | Read verified |
| Radar Level | `0x1B` | `1..5` | Model-dependent (read verified) |

### 5.3 Setting Switches (`0xA6 0x05` `AutoSetBits`, uint32 LE)

| Switch | `cmd` | `val` | `AutoSetBits` bit | Notes |
|---|---|---|---|---|
| Auto Open Cover | `0x20` | `0/1` | `b0` | Model-dependent |
| Auto Flush | `0x22` | `0/1` | `b2` | |
| Smart Seat Temp | `0x23` | `0/1` | `b3` | Model-dependent |
| Electrolyzed Water | `0x24` | `0/1` | `b4` | |
| Auto Night Light | `0x25` | `0/1` | `b7` | Model-dependent |
| Energy Saving | `0x26` | `0/1` | `b8` | **Write verified** (`0 → 1 → 0`) |
| Auto Deodorizer | `0x27` | `0/1` | `b9` | |
| Silent Mode (Buzzer inverted) | `0x28` | `0`=silent ON, `1`=OFF | `!b10` | **Inverted polarity** |
| Foot Sensor | `0x2A` | `0/1` | `b14` | |
| Moisturize (Auto Wet) | `0x2B` | `0/1` | `b12` | |
| Holiday Mode | `0x2C` | `0/1` | `b13` | |
| Close Lid Flush | `0x2D` | `0/1` | `b16` | |
| Auto Foam Shield | `0x2E` | `0/1` | `b17` | Model-dependent |
| Ambient / Decorative Light | `0x2F` | `0/1` | `b18` | **Write verified** (`1 → 0 → 1`) |
| Anti-Scale Tube | `0x30` | `0/1` | `b19` | |
| Male Urine Flush | `0x34` | `0/1` | `b15` | Model-dependent |

> Factory reset (`0x93`) is intentionally **not** exposed by the integration.

## 6. Response Payload Layouts

### `0xA6 0x03` — Live Status (`DevStatus`)

- `body[0]`: `work_mode`
- `body[1]`: `in_water_temp` (°C)
- `body[2]`: `out_water_temp` (°C)
- `body[3]`: `dry_temp_actual` (°C)
- `body[4]`: `seat_temp_actual` (°C)
- `body[5]`: `env_temp` (°C)
- `body[6]`: `water_box_state`
- `body[7]`: `water_box_volume`
- `body[8]`: `radar_distance`
- `body[9]`: `seat_status_raw` (observed `0x1D` / `29` while idle on V115; kept raw until occupancy delta is verified)
- `body[10]`: `flush_state_raw` (observed `0x22` / `34` while idle on V115)
- `body[11]`: `flush_motor_speed`
- `body[12]`: `cover_ring_state`
- `body[13..14]`: `cover_angle_adc` (uint16 LE)
- `body[15..16]`: `ring_angle_adc` (uint16 LE)
- `body[17..18]`: `touch_hall_adc` (uint16 LE, **absent on H5 V115**)
- `body[19..20]`: `water_flow` (uint16 LE, **absent on H5 V115**)

### `0xA6 0x04` — Levels (`Level`)

`body[0]` `current_setting`, `body[1]` `water_temp`, `body[2]` `wind_temp`, `body[3]` `seat_temp`, `body[4]` `pressure`, `body[5]` `position`, `body[6]` `flush_pwr`, `body[7]` `radar_level`, optional `body[9]` `close_cover_flush_time`.

### `0xA6 0x07` — Model & Firmware (`DevVersion`)

`body[0]` `main_type`, `body[1] & 0x7F` `sub_type`, `body[2]` `main_brd`, `body[3]` `recv_brd`, `body[4]` `rotary`, `body[5]` `remoter`, `body[6]` `disp_brd`, `body[7]` `touch_brd`, `body[8]` `ble_module`.

### `0xA6 0x08` — Usage Statistics (`Statis`, 10 × uint16 LE)

`power_on_days`, `butt_wash_count`, `women_wash_count`, `tongbian_count`, `move_wash_count`, `dry_count`, `flush_count`, `massage_count`, `open_cover_count`, `open_ring_count`.

### `0xA6 0x09` — Fault Flags (`Error`, 3 bytes)

- `body[0]` (`Error1`): `b0` inlet temp sensor, `b1` outlet temp sensor, `b2` ambient temp sensor, `b3` outlet over-temp, `b4` no flow signal, `b5` clean no temp change, `b6` seat temp sensor, `b7` explode valve
- `body[1]` (`Error2`): `b0` main-recv comm, `b1` recv-disp comm, `b2` recv-rotary comm, `b3` recv-touch comm, `b4` touch-seat comm, `b5` reserved, `b6` cover motor, `b7` ring motor
- `body[2]` (`Error3`): `b0` dry fan, `b1` seat over-temp

## 7. Single-Connection BLE Strategy

Hegii toilets accept only **one active BLE connection** at a time. To avoid blocking the official mobile app/mini-program, the integration uses **on-demand sessions**:

1. Connect → subscribe `0x2e10` → send command/queries (plus delayed read-back for state-changing commands).
2. Stop notify → disconnect immediately.
3. Optional background polling (`poll_interval`, default `300s`, set `0` to disable) briefly opens a session to refresh telemetry without holding the link.

## 8. Safety Recommendations

- **Never** cut power to a smart toilet with a smart plug for scheduling.
- **Do not** automate flush (`0x01`/`0x02`), wash (`0x0B`/`0x0D`/`0x0E`/`0x10`/`0x14`), or blow dry (`0x17`) commands.
- Safe automation targets: seat temperature (`0x16`), ambient/decorative light (`0x2F`), auto night light (`0x25`), energy saving (`0x26`), silent mode (`0x28`), holiday mode (`0x2C`).
