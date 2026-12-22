# Smart Toilet BLE - Home Assistant 集成（含恒洁 Hegii 支持）

[English / Français README](./README.md) · [恒洁 BLE 协议文档（中文）](./docs/HEGII_PROTOCOL.zh-CN.md) · [Hegii Protocol (EN)](./docs/HEGII_PROTOCOL.md)

通过本地蓝牙 BLE 将智能马桶接入 Home Assistant，无需云端，支持本机蓝牙适配器或 **ESPHome Bluetooth Proxy**。

## 支持协议

| 协议 / 品牌 | 状态 | 通信特征 | 状态反馈 |
|---|---|---|---|
| **DM Smart Toilet** | 上游已有 | `0xAA` 固定 8 字节 | 无回传（`assumed_state`） |
| **SKS Smart Toilet** | 上游已有 | `0x33` 变长帧 | 无回传（`assumed_state`） |
| **Hegii（恒洁）** | **新增（分支实现）** | `0x2E00 / 0x2E10 / 0x2E11`（`0xAA` 头 + 累加和） | **真实状态回传**（Notify + 写后延时回查 + 按需断连） |

### 恒洁机型覆盖说明

- **已真机验证**：`H5_HCE890A01`（`mainType=28, subType=8`，主板 `V115` / 接收 `V108`）
  - 已验证只读查询：`0xA6 0x03 / 0x04 / 0x05 / 0x07 / 0x08 / 0x09`
  - 已验证写入与回查复原：装饰灯/氛围灯（`0x2F`）、节能模式（`0x26`）、座温档位（`0x16`）
- **Best-effort（最佳努力支持）**：内置 **195 个** 恒洁 `(mainType, subType)` 识别表（覆盖 H3 / H5 / H35 / H360 / Q5 / Q6 / Q7 / M2-2 / DCE / LCE / DCQ 等系列），未收录的新型号也会自动回退为通用 `Hegii (mainType/subType)` 接入。因各机型功能与固件版本存在差异，个别开关/传感器可能不生效，欢迎提交实测反馈。

## 核心特性（恒洁）

- **自动发现**：HA 自动发现匹配广播名 `HG_*` 或服务 UUID `00002e00-...`；在发现/手动扫描列表里还会解析 `0xABCD` 厂商数据，以提取真实 MAC、机型和主板版本。
- **免配对、免加密**：直接连接即可查询与控制。
- **按需连接不抢手机**：每次查询或控制完成后立即断开释放单连接，手机小程序仍可随时使用；后台轮询 `poll_interval` 默认 `300` 秒（可在「选项」中设为 `0` 关闭）。
- **真实状态实体**：
  - `number`：座温（0–5）、水温（0–5）、风温（0–5）、水压（1–5）、喷头位置（1–5）、雷达档位（1–5，配置类）
  - `switch`：装饰灯/氛围灯、节能模式、人感夜灯，以及配置类开关（感应翻盖、自动冲水、智感座温、电解水、除臭、静音模式、脚感、自动润瓷、度假模式、关盖冲水、自动泡沫盾、管路阻垢、智感即冲）
  - `sensor`：连接状态（`Connected` / `Standby` / `Disconnected`）、座圈/进水/出水/烘干/环境实时温度、通电天数、冲水次数、故障码（含 `active_errors` 属性）、识别型号；另有默认禁用的诊断传感器（各清洗次数、雷达距离、原始状态字节）
  - `button`：刷新状态、停止、大冲/小冲、翻盖/翻圈/关盖、臀洗/妇洗/舒沐洗/劲洗/移动/烘干、夜灯触发、泡沫盾、喷头清洗
- **多语言界面**：内置 `zh-Hans`（简体中文）、`en`（英文）、`fr`（法文）。

## 安装与配置

1. 将 `custom_components/smart_toilet_ble/` 复制到 Home Assistant 的 `/config/custom_components/smart_toilet_ble/`，重启 HA。
2. 前往 **设置 → 设备与服务 → 添加集成 → Smart Toilet BLE**。
3. 选择 **Hegii Smart Toilet (Hegii)**（若被蓝牙代理自动发现会自动预选），选择发现的设备或手动填写 MAC 地址。
4. 可在集成「选项」中调整后台轮询间隔 `poll_interval`（0–3600 秒）。

> **提示**：使用前请关闭手机「恒洁云」小程序（BLE 同一时间仅支持一个连接）。

## 安全与自动化建议

- **严禁**使用智能插座定时给智能马桶断电。
- **不建议**对冲水、清洗、烘干动作做无人自动化。
- **推荐定时示例**（如夜间关闭座圈加热、早晨提前开启）：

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

## 开源许可

MIT License（与上游 `rafal83/ha-smart-toilet-ble` 保持一致）。
