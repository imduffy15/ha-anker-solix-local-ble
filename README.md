# Anker SOLIX Local BLE for Home Assistant

Local Bluetooth Low Energy (BLE) telemetry and configuration for the **Anker SOLIX X1** hybrid inverter/battery system (tested on A5102 PCS + battery packs), together with a ready-to-flash **GL.iNet GL-S10** ESPHome Bluetooth proxy configuration.

No Anker cloud polling or MQTT is required at runtime.

## What You Get

- **~5-second local telemetry** over one persistent, encrypted (P-256 ECDH + AES-GCM) BLE session via Home Assistant Bluetooth or an ESPHome Bluetooth Proxy.
- **110+ sensors**:
  - Battery SOC, raw & sign-normalized battery power, solar power, grid power, load power, daily/total solar energy.
  - 11 power-flow sensors (`solar→load/battery/grid`, `battery→load/grid`, `grid→battery/load`, and Anker EV charger flows).
  - Inverter PCS AC voltage/current, PV1/PV2 MPPT voltage/current, and per-battery-pack voltage/current keyed by pack serial.
  - EU grid profile & country, Wi-Fi SSID, BLE RSSI at connection, connection/sample/failure counters, and 70+ diagnostic registers.
- **Freshness watchdog & value retention**:
  - `binary_sensor.anker_x1_ble_telemetry_available` drops to `off` on disconnect or after 20 s without a battery sample.
  - Sensors retain their last valid reading across transient BLE dropouts (`telemetry_fresh` and `value_retained` attributes) so UI graphs stay continuous, while automations and Energy templates gate on `telemetry_available`.
- **25 configuration controls** (under Device → Configuration):
  - **Selects**: Operating mode, Modbus mode, Modbus baud rate, heat-pump mode, EU country/grid profile, timezone (IANA + POSIX DST rule).
  - **Numbers**: Battery reserve (%), peak-shaving limit, Modbus TCP port, Modbus slave ID, heat-pump activation power/active time/restart delay, software & hardware export limits (%).
  - **Switches**: Allow grid charging, peak shaving, scheduled backup, Storm Guard, heat-pump SG Ready, heat-pump manual output, software/hardware export limiting, system power.
  - **Text**: Modbus IPv4 address.
  - **Wi-Fi**: `anker_solix_local.scan_wifi` action and a `Change inverter Wi-Fi` options flow (passwords are never saved in Home Assistant).
- **Strict Bluetooth proxy pinning**: Optionally pin the connection to one proxy (`proxy_source`) so Home Assistant never routes the X1 to an unreliable AP or weaker proxy.

## Repository Layout

| Path | Purpose |
| --- | --- |
| `custom_components/anker_solix_local/` | Home Assistant custom integration (Marketplace & HACS compatible) and vendored `ble/` client |
| `esphome/gl-s10-bt-proxy.yaml` | Minimal ESPHome config for a wired GL.iNet GL-S10 Bluetooth proxy |
| `examples/packages/anker_local_energy.yaml` | Optional HA package providing kW templates gated on `telemetry_available` for the Energy dashboard |
| `docs/protocol.md` | Wire format, ECDH/AES-GCM handshake, telemetry, controls, and proxy-pinning notes |
| `tests/` | Offline test suite (no real BLE hardware required) |

## Setup Guide

### 1. Set Up a Bluetooth Proxy (Recommended: GL.iNet GL-S10)

Any Home Assistant Bluetooth adapter or ESPHome Bluetooth Proxy in range works, but a wired Ethernet **GL.iNet GL-S10** placed near the inverter gives the most reliable connection:

1. For initial serial flashing of a stock GL-S10, follow the [Blakadder GL-S10 guide](https://blakadder.com/gl-s10).
2. Add [esphome/gl-s10-bt-proxy.yaml](esphome/gl-s10-bt-proxy.yaml) to ESPHome, compile, and flash.
3. Add the device to Home Assistant via the **ESPHome** integration.
4. Note its Bluetooth scanner source MAC (typically Ethernet MAC + 2, e.g. `:38` → `:3A`) under **Settings → Devices & services → Bluetooth → Advertisement monitor**.
5. Aim for **-75 dBm or better** RSSI at the X1 to avoid transient BLE dropouts.

### 2. Find Your X1 BLE Address and Owner Account ID

- **Inverter Bluetooth address**: Open **Settings → Devices & services → Bluetooth → Advertisement monitor** in Home Assistant and look for the X1 advertising its serial name (e.g. `AK7PER...`) or service UUID `0000ff09-0000-1000-8000-00805f9b34fb`. Note its MAC address (e.g. `30:76:F5:XX:XX:XX`).
- **Anker owner account ID (`user_id`)**: Your Anker account's internal `user_id` string — **not** your email address, cloud password, or inverter serial. If you previously used the cloud `anker_solix` integration, it is stored in its diagnostics/auth cache; otherwise retrieve it once via an Anker API login (for example with `anker-solix-api`). Once entered, no cloud connection is needed.

### 3. Install the Integration

#### Home Assistant Marketplace (Recommended, HA 2026.11+)

1. Open **Settings → Marketplace**.
2. Click **Add from link** (upper-right).
3. Enter `https://github.com/imduffy15/ha-anker-solix-local-ble` (or `imduffy15/ha-anker-solix-local-ble`) and click **Add**.
4. Open **Anker SOLIX Local BLE** and click **Install** (restart Home Assistant if prompted).

#### HACS (HA < 2026.11)

1. Open **HACS → Integrations → ⋮ → Custom repositories**.
2. Add `https://github.com/imduffy15/ha-anker-solix-local-ble` with category **Integration**.
3. Install **Anker SOLIX Local BLE** and restart Home Assistant.

#### Manual

Copy `custom_components/anker_solix_local` into your Home Assistant `config/custom_components/` directory and restart Home Assistant.

### 4. Configure the Integration

1. Go to **Settings → Devices & services → Add integration → Anker SOLIX Local BLE**.
2. Enter:
   - **Inverter Bluetooth address**: Your X1's BLE MAC address.
   - **Anker owner account ID**: Your owner `user_id`.
   - **Bluetooth proxy source address (optional)**: Your GL-S10's Bluetooth scanner source MAC to strictly pin the connection to that proxy. Leave blank to let Home Assistant choose automatically.

> **Note:** The X1 only accepts one active BLE client at a time. Close the official Anker mobile app's local Bluetooth connection while this integration is running.

### 5. Calibrate Battery Power Sign

The raw battery power sign (`sensor.anker_x1_ble_battery_power_raw`) can vary across firmware/installations:

1. Watch `battery_power_raw` during a known discharge (e.g. boiling a kettle) and a known charge.
2. Open **Settings → Devices & services → Anker SOLIX Local BLE → Configure → Battery power direction** and choose whether positive raw values mean charging (`+1`) or discharging (`-1`).
3. `sensor.anker_x1_ble_battery_power` then reports normalized **+charging / -discharging** watts.

### 6. (Optional) Home Assistant Energy Dashboard

[examples/packages/anker_local_energy.yaml](examples/packages/anker_local_energy.yaml) defines five kW template sensors (`Solar`, `Grid Import`, `Grid Export`, `Battery Charge`, `Battery Discharge`) gated on `binary_sensor.anker_x1_ble_telemetry_available`, so BLE dropouts become `unavailable` rather than integrating stale power values. Add a **Riemann sum integral** helper (Left Riemann sum, `kWh`, `hours`) for each kW sensor and select them in the Energy dashboard.

## Controls & Safety

- Every write reads the current setting first, skips unchanged values, sends once, and verifies readback.
- Multi-property writes (country/grid profile, timezone) are serialized with polling but **not atomic**.
- **Off-grid mode** islands the inverter, **grid profile** changes grid protection behavior, and **system power** toggles system power. Only change settings you understand.
- Most configuration controls are protocol implementations verified via readback and offline tests rather than full hardware certification across every firmware variant.

## Running Tests

Run the offline test suite inside a Home Assistant Python environment (no BLE hardware is contacted):

```sh
python tests/check_anker_controls.py custom_components
python tests/check_anker_profile_voltage.py custom_components
python tests/check_anker_retention.py custom_components
python tests/check_anker_watchdog.py .
python tests/check_anker_pin.py .
```

## License

MIT License — see [LICENSE](LICENSE) and [custom_components/anker_solix_local/ble/LICENSE](custom_components/anker_solix_local/ble/LICENSE).

Not affiliated with or endorsed by Anker Innovations. Use at your own risk.
