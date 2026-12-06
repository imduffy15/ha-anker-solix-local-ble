# Entities, Controls, and Services Reference

All entities belong to the **Anker X1 BLE** device (`has_entity_name: true`), giving predictable entity IDs prefixed with `anker_x1_ble_`.

## Binary Sensor

| Entity | Device Class | Description |
| --- | --- | --- |
| `Telemetry available` | `connectivity` | `on` while BLE is connected and a battery sample arrived within the last 20 s; `off` otherwise. Includes `proxy_source`, `rssi_at_connect`, `connection_count`, `failure_count`, `sample_count`, and `last_error` attributes. Gate automations and Energy templates on this entity. |

## Core Telemetry Sensors (~5 s Poll)

All sensors retain their last valid reading across transient BLE dropouts and expose `telemetry_fresh` (`true`/`false`) and `value_retained` (`true`/`false`) attributes.

| Category | Sensors | Units / Notes |
| --- | --- | --- |
| **Battery** | `Battery level` (`%`), `Battery power` (`W`), `Battery power raw` (`W`), `Battery sample time` (timestamp) | `Battery power` requires sign calibration under **Configure → Battery power direction** (+charging / -discharging). |
| **Core Power & Energy** | `Solar power` (`W`), `Grid power raw` (`W`), `Load power` (`W`), `Solar energy today` (`Wh`), `Solar energy total` (`Wh`) | Use [examples/packages/anker_local_energy.yaml](../examples/packages/anker_local_energy.yaml) for Energy dashboard `kWh` integration gated on `Telemetry available`. |
| **Power Flows (11)** | `Solar to load power`, `Solar to battery power`, `Solar to grid power`, `Battery to load power`, `Battery to grid power`, `Grid to battery power`, `Grid to load power`, `EV charger power`, `Solar to EV charger power`, `Grid to EV charger power`, `Battery to EV charger power` | Watts (`W`), `state_class: measurement`. |
| **PCS Electrical** | `Inverter AC voltage` (`V`), `Inverter AC current raw` (`A`), `PV1 voltage` (`V`), `PV1 current` (`A`), `PV2 voltage` (`V`), `PV2 current` (`A`), `Electrical sample time` (timestamp) | Read from device-card query `0x0132` (A5102 PCS). |
| **Battery Packs (Dynamic)** | `Battery <LAST4> voltage` (`V`), `Battery <LAST4> current raw` (`A`) | Created automatically per pack serial so packet order never swaps histories. |

## Diagnostic Sensors

| Group | Enabled by Default | Examples |
| --- | --- | --- |
| **Connection & Network** | Yes | `BLE RSSI at connection` (`dBm`), `BLE sample count`, `BLE connection count`, `BLE failure count`, `Wi-Fi SSID`, `Grid profile` |
| **Key Status & Config Readouts** | Yes | `Operating mode`, `Grid charging`, `Battery reserve`, `Configured country`, `Modbus mode`, `Modbus IP`, `Timezone`, `Manual backup schedule`, `System status code`, `Battery status code`, `Solar status code`, `Grid state code`, `System grid state code`, `System fault count raw`, `Fast stop status code`, `Self check status code`, `Minimum pack SOC raw`, `Anker EV chargers online` |
| **Low-Level Raw Registers (~55)** | No (enable on demand) | Undocumented/raw firmware registers (e.g., `Config flag1..4 raw`, `Support function raw`, `Grid sensitivity raw`). Always captured in **Download diagnostics**. |

## Configuration Controls (Device → Configuration)

Every control reads the current inverter value first, skips unchanged writes, sends once without retrying, and verifies readback.

### Selects (6)
- **Operating mode**: `Self consumption`, `Time of use`, `Off grid`, `Bill saving`, `Time slots`, `Smart`
- **Modbus mode**: `Disabled`, `TCP`, `RTU`
- **Modbus baud rate**: `9600`, `14400`, `19200`, `38400`, `57600`, `115200`
- **Heat pump mode**: `Manual`, `Automatic`, `Schedule`
- **Country and grid profile**: EU hardware catalogue only (refuses writes on non-EU hardware)
- **Timezone**: IANA timezone name + matching POSIX DST rule

### Numbers (9)
- **Battery reserve** (`0–100 %`)
- **Peak shaving limit** (`0–60000 W`)
- **Modbus TCP port** (`1–65535`)
- **Modbus slave ID** (`1–247`)
- **Heat pump activation power** (`500–30000 W`)
- **Heat pump active time** (`5–300 min`)
- **Heat pump restart delay** (`5–60 min`)
- **Software export limit** (`0–100 %`, step `0.1`)
- **Hardware export limit** (`0–100 %`, step `0.1`)

### Switches (9)
- **Allow grid charging**, **Peak shaving**, **Scheduled backup**, **Storm guard**, **Heat pump SG Ready**, **Heat pump manual output**, **Software export limiting**, **Hardware export limiting**, **System power**

### Text (1)
- **Modbus IP** (validated IPv4 address)

## Services (Actions)

### `anker_solix_local.scan_wifi`

Response-only action that asks the inverter over Bluetooth to scan nearby Wi-Fi networks without changing its current connection.

```yaml
action: anker_solix_local.scan_wifi
response_variable: result
```

- `entry_id` is **optional** when a single Anker SOLIX Local BLE integration is configured, and required when multiple inverters are configured.
- To update the inverter's Wi-Fi credentials, use **Settings → Devices & services → Anker SOLIX Local BLE → Configure → Change inverter Wi-Fi** (passwords are never saved in Home Assistant).
