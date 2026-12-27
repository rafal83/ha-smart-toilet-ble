# Smart Toilet BLE - Home Assistant 集成

[Français README](./README.md) · [Hegii Protocol (EN)](./docs/HEGII_PROTOCOL.md) · [恒洁 BLE 协议文档（中文）](./docs/HEGII_PROTOCOL.zh-CN.md)

通过本地蓝牙 BLE 将智能马桶接入 Home Assistant，无需云端，支持本机蓝牙适配器或 **ESPHome Bluetooth Proxy**，并提供多语言界面（`en` / `fr` / `zh-Hans`）。

[![HACS Badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg?style=for-the-badge)](https://github.com/hacs/integration)
[![Version](https://img.shields.io/github/v/release/rafal83/ha-smart-toilet-ble?style=for-the-badge&color=green)](https://github.com/rafal83/ha-smart-toilet-ble/releases)
[![License](https://img.shields.io/github/license/rafal83/ha-smart-toilet-ble?style=for-the-badge)](LICENSE)

## 核心功能

- **界面化配置**：通过 UI 添加、自动发现并支持多台马桶同时接入（无需 YAML）。
- **自动重连与蓝牙代理**：基于 `bleak-retry-connector`，兼容本机蓝牙适配器与 ESPHome `bluetooth_proxy`。
- **支持 3 种 BLE 协议**：DM、SKS 和 Hegii（恒洁）。
- **多语言界面**：内置英文（`en`）、法文（`fr`）和简体中文（`zh-Hans`）。
- **分类清晰的实体**：常用控制与配置类选项（`EntityCategory.CONFIG`）及诊断传感器分离。

## 支持协议与机型

| 协议 / 品牌 | 通信特征 | 状态反馈 | 实体概览 |
|---|---|---|---|
| **DM Smart Toilet** | `0xAA` 固定 8 字节 | 无回传（`assumed_state`） | 1 氛围灯（RGB/亮度/7 模式）、1 灯效选择、15 动作按钮、16 配置按钮、6 配置开关、5 档位、1 连接传感器 |
| **SKS Smart Toilet** | `0x33` 变长帧 | 无回传（`assumed_state`） | 19 动作按钮、4 控制开关、20 配置开关、6 控制档位、6 配置档位、1 连接传感器 |
| **Hegii Smart Toilet（恒洁）** | `0x2E00 / 0x2E10 / 0x2E11`（`0xAA` 头 + 累加和） | **真实状态回传**（Notify + 写后延时回查 + 按需断连） | 16 按钮、3 控制开关、13 配置开关、6 档位、17 传感器（7 个诊断传感器默认禁用） |

### 恒洁（Hegii）说明

- **已真机验证**：`H5_HCE890A01`（`mainType=28, subType=8`，主板 `V115` / 接收 `V108`），已验证只读查询（`0xA6 0x03 / 0x04 / 0x05 / 0x07 / 0x08 / 0x09`）及写入回查（装饰灯 `0x2F`、节能模式 `0x26`、座温档位 `0x16`）。
- **Best-effort 机型表**：内置 **195 个** `(mainType, subType)` 识别条目（覆盖 H3 / H5 / H35 / H360 / Q5 / Q6 / Q7 / M2-2 / DCE / LCE / DCQ 等系列），未收录型号会自动回退为通用 `Hegii (mainType/subType)`。不同机型与固件可能存在功能差异，欢迎反馈实测结果。
- **自动发现与解析**：HA 自动发现匹配广播名 `HG_*` 或服务 UUID `00002e00-...`；发现与手动扫描列表同时解析 `0xABCD` 厂商数据以提取 MAC、机型和固件版本。
- **按需短连接**：每次查询或控制后立即断开释放 BLE 单连接，手机小程序仍可随时使用；后台轮询 `poll_interval` 默认 `300` 秒（可在集成「选项」中设为 `0` 关闭）。
- **连接状态传感器**：仅在稳态 **`Standby`（最近通信正常）⇄ `Disconnected`（失败）** 之间切换，避免短轮询在活动记录里反复刷 `Connected`。

## 已知限制

- **DM 协议为单向通信**：固件不发送 BLE 通知，动作类功能使用按钮表示，开关与滑块采用 `assumed_state`（无法感知物理遥控器修改）。
- **BLE 单连接限制**：使用时请关闭手机 App/小程序，避免占用蓝牙连接。
- **系统要求**：Home Assistant `2024.11.0+`（兼容 HA `2026.12+` 的 `async_get_device_by_identifier` API）。

## 安装与配置

### 通过 HACS（推荐）
1. 进入 **HACS → Integrations → 右上角 `...` → Custom repositories**。
2. 添加 `https://github.com/rafal83/ha-smart-toilet-ble`，类别选择 **Integration**。
3. 安装 **Smart Toilet BLE** 并重启 Home Assistant。

### 手动安装
将 `custom_components/smart_toilet_ble/` 复制到 `/config/custom_components/smart_toilet_ble/`，重启 Home Assistant。

### 添加设备
1. 前往 **设置 → 设备与服务 → 添加集成 → Smart Toilet BLE**（被自动发现时直接点击确认）。
2. 选择协议模型（**DM Smart Toilet**、**SKS Smart Toilet** 或 **Hegii Smart Toilet**）。
3. 选择扫描到的设备，或手动输入 MAC 地址。
4. 恒洁机型可在集成「选项」中调整后台轮询间隔 `poll_interval`（0–3600 秒）。

## 安全与自动化建议

- **严禁**使用智能插座定时给智能马桶断电。
- **不建议**对冲水、清洗、烘干动作做无人自动化。
- **推荐定时示例**（如夜间关闭座圈加热、早晨提前开启；实体 ID 以实际命名为准）：

```yaml
automation:
  - alias: "马桶夜间节能降温"
    trigger:
      - platform: time
        at: "23:30:00"
    action:
      - service: number.set_value
        target:
          entity_id: number.hegii_smart_toilet_seat_temperature
        data:
          value: 0
      - service: switch.turn_on
        target:
          entity_id: switch.hegii_smart_toilet_energy_saving

  - alias: "马桶早晨预热座圈"
    trigger:
      - platform: time
        at: "07:00:00"
    action:
      - service: switch.turn_off
        target:
          entity_id: switch.hegii_smart_toilet_energy_saving
      - service: number.set_value
        target:
          entity_id: number.hegii_smart_toilet_seat_temperature
        data:
          value: 2
```

## 文档

- [安装指南](./INSTALLATION_GUIDE.md)
- [DM / SKS BLE 协议文档](./BLE_PROTOCOL_DOCUMENTATION.md)
- [恒洁 BLE 协议文档（中文）](./docs/HEGII_PROTOCOL.zh-CN.md) · [Hegii Protocol (EN)](./docs/HEGII_PROTOCOL.md)
- [帧格式速查](./QUICK_REFERENCE.md)

## 支持与许可

- **问题反馈**：[GitHub Issues](https://github.com/rafal83/ha-smart-toilet-ble/issues)
- **开源许可**：MIT License
