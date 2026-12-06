# Entities, Controls, and Services Reference

All entities belong to the **Anker X1 BLE** device (`has_entity_name: true` with full `translation_key` support in `strings.json` and icons in `icons.json`), giving predictable entity IDs prefixed with `anker_x1_ble_`.

## Binary Sensor (Diagnostic)

| Entity | Device Class | Description |
| --- | --- | --- |
| `Telemetry available` | `connectivity` | `on` while BLE is connected and a battery sample arrived within the last 20 s; `off` otherwise. Includes `proxy_source`, `rssi_at_connect`, `connection_count`, `failure_count`, `sample_count`, `last_error`, and `read_duration_s` attributes. |

## Core Telemetry Sensors (~5 s Poll)

Live telemetry sensors go `unavailable` automatically when BLE disconnects or the latest sample exceeds 20 s (`STALE_SECONDS`), so Energy dashboard integral helpers and automations never act on stale data.

| Category | Sensors | Units / Notes |
| --- | --- | --- |
| **Battery & Grid Power** | `Battery level` (`%`), `Battery power` (`W`), `Battery charge power` (`W`), `Battery discharge power` (`W`), `Grid import power` (`W`), `Grid export power` (`W`) | Derived directly from the inverter's unsigned directional power-flow registers — sign-exact out of the box (`+charging / -discharging`) with zero manual calibration. |
| **Solar, Load & Energy** | `Solar power` (`W`), `Load power` (`W`), `Solar energy today` (`Wh`), `Solar energy total` (`Wh`) | Wire `Solar power`, `Grid import/export power`, and `Battery charge/discharge power` directly to Home Assistant Integral helpers or [examples/packages/anker_local_energy.yaml](../examples/packages/anker_local_energy.yaml). |
| **Power Flows (11)** | `Solar to load power`, `Solar to battery power`, `Solar to grid power`, `Battery to load power`, `Battery to grid power`, `Grid to battery power`, `Grid to load power`, `EV charger power`, `Solar to EV charger power`, `Grid to EV charger power`, `Battery to EV charger power` | Watts (`W`), `state_class: measurement`. |
| **PCS Electrical** | `Inverter AC voltage` (`V`), `Inverter AC current raw` (`A`), `PV1 voltage` (`V`), `PV1 current` (`A`), `PV2 voltage` (`V`), `PV2 current` (`A`) | Read from device-card query `0x0132` (A5102 PCS). |
| **Battery Packs (Dynamic)** | `Battery <LAST4> voltage` (`V`), `Battery <LAST4> current raw` (`A`) | Created automatically per pack serial so packet order never swaps histories. |

## Diagnostic Sensors

Settings that already have a first-class Configuration entity are not duplicated as diagnostic sensors (they remain captured in **Download diagnostics**).

| Group | Enabled by Default | Examples |
| --- | --- | --- |
| **Connection & Health** | Yes | `BLE RSSI at connection` (`dBm`), `BLE sample count`, `BLE connection count`, `BLE failure count` (always available, even during outages), `Battery sample time`, `Electrical sample time`, `Wi-Fi SSID` |
| **Key Status & Readouts** | Yes | `Grid profile`, `Configured country`, `Manual backup schedule`, `System status code`, `Battery status code`, `Solar status code`, `Grid state code`, `System grid state code`, `System fault count raw`, `Fast stop status code`, `Self check status code`, `Minimum pack SOC raw`, `Anker EV chargers online` |
| **Raw Signed Power & Undocumented Registers** | No (enable on demand) | `Battery power raw` (`0x003A`), `Grid power raw` (`0x0040`), and low-level firmware registers (`Config flag1..4 raw`, `Support function raw`, `Grid sensitivity raw`, etc.). Enabling any disabled register sensor automatically promotes it to normal polling cadence; all registers are also captured in **Download diagnostics**. |

## Configuration Controls (Device → Configuration)

Every control reads the current inverter value first, skips unchanged writes (and skips redundant verification reads when unchanged), sends once without retrying, and verifies readback.

### Selects (6)
- **Operating mode**: `Self consumption`, `Time of use`, `Off grid`, `Bill saving`, `Time slots`, `Smart`
- **Modbus mode**: `Disabled`, `TCP`, `RTU`
- **Modbus baud rate**: `9600`, `14400`, `19200`, `38400`, `57600`, `115200`
- **Heat pump mode**: `Manual`, `Automatic`, `Schedule`
- **Country and grid profile**: EU hardware catalogue only (refuses writes on non-EU hardware)
- **Timezone**: IANA timezone name + matching POSIX DST rule

### Numbers (9)
- **Battery reserve** (`0–100 %`)
- **Peak shaving limit** (`0–60000 W`, `device_class: power`)
- **Modbus TCP port** (`1–65535`)
- **Modbus slave ID** (`1–247`)
- **Heat pump activation power** (`500–30000 W`, `device_class: power`)
- **Heat pump active time** (`5–300 min`, `device_class: duration`)
- **Heat pump restart delay** (`5–60 min`, `device_class: duration`)
- **Software export limit** (`0–100 %`, step `0.1`)
- **Hardware export limit** (`0–100 %`, step `0.1`)

### Switches (9)
- **Allow grid charging**, **Peak shaving**, **Scheduled backup**, **Storm guard**, **Heat pump SG Ready**, **Heat pump manual output**, **Software export limiting**, **Hardware export limiting**, **System power**

### Text (1)
- **Modbus IP** (validated IPv4 address with client-side regex pattern and server-side `IPv4Address` check)

## Services (Actions)

### `anker_solix_local.scan_wifi`

Response-only action that asks the inverter over Bluetooth to scan nearby Wi-Fi networks without changing its current connection.

```yaml
action: anker_solix_local.scan_wifi
response_variable: result
```

- `entry_id` is **optional** when a single Anker SOLIX Local BLE integration is configured, and required when multiple inverters are configured.
- To update the inverter's Wi-Fi credentials (including open networks with a blank password), use **Settings → Devices & services → Anker SOLIX Local BLE → Configure → Change inverter Wi-Fi** (passwords are never saved in Home Assistant).
