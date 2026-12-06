# Anker SOLIX Local BLE for Home Assistant

Local Bluetooth Low Energy (BLE) telemetry and configuration integration for the **Anker SOLIX X1** hybrid inverter/battery system (tested on A5102 PCS + battery packs), plus the companion **GL.iNet GL-S10** ESPHome Bluetooth proxy configuration.

No Anker cloud polling or MQTT is required at runtime once you have your owner account ID.

## Features

- **Fast local telemetry (~5 s cadence)** over a single persistent, encrypted (P-256 ECDH + AES-GCM) BLE session via Home Assistant Bluetooth or an ESPHome Bluetooth Proxy.
- **110+ telemetry and diagnostic sensors**:
  - Battery SOC, raw and sign-normalized battery power, solar power, grid power, load power, and daily/total solar generation.
  - 11 power-flow sensors (`solar→load/battery/grid`, `battery→load/grid`, `grid→battery/load`, and Anker EV charger flows).
  - Inverter PCS AC voltage/current, PV1/PV2 MPPT voltage/current, and dynamically discovered per-battery-pack voltage/current keyed by pack serial.
  - Grid profile, Wi-Fi SSID, BLE RSSI at connection, connection/sample/failure counters, and 70+ read-only diagnostic registers.
- **Explicit freshness & value retention**:
  - `binary_sensor.<device>_telemetry_available` tracks real-time connectivity and enforces a 20-second staleness watchdog.
  - Sensors retain their last valid reading across transient BLE dropouts with `telemetry_fresh` and `value_retained` attributes, while Energy templates and automations can gate on the availability binary sensor.
- **25 configuration controls** (under Device → Configuration):
  - **Selects**: Operating mode, Modbus mode, Modbus baud rate, heat-pump mode, EU country/grid profile, timezone (IANA + POSIX DST rule).
  - **Numbers**: Battery reserve (%), peak-shaving limit, Modbus TCP port, Modbus slave ID, heat-pump activation power/active time/restart delay, software and hardware export limits (%).
  - **Switches**: Allow grid charging, peak shaving, scheduled backup, Storm Guard, heat-pump SG Ready, heat-pump manual output, software/hardware export limiting, system power.
  - **Text**: Modbus IPv4 address.
  - **Wi-Fi**: `anker_solix_local.scan_wifi` action and a `Change inverter Wi-Fi` options flow (credentials are never stored in Home Assistant).
- **Strict Bluetooth proxy pinning**: Optionally pin the connection to a single ESPHome Bluetooth proxy (`proxy_source`) so Home Assistant never routes the X1 through an unreliable proxy or AP.

## Repository Contents

- `custom_components/anker_solix_local/` — Home Assistant custom integration (Marketplace & HACS compatible) and vendored async `ble/` library.
- `esphome/gl-s10-bt-proxy.yaml` — Companion ESPHome configuration for the **GL.iNet GL-S10** Ethernet Bluetooth proxy.
- `examples/packages/anker_local_energy.yaml` — Optional Home Assistant package providing kW template sensors gated on `telemetry_available` for the Energy dashboard.
- `docs/protocol.md` — Wire protocol, handshake, telemetry, control safety, and proxy-pinning notes.
- `tests/` — Offline unit/regression tests covering controls, proxy pinning, voltage/profile decoding, value retention, and the staleness watchdog.

## Reproducing This Setup End-to-End

Follow these steps to reproduce the complete local BLE setup (GL-S10 Ethernet Bluetooth proxy → Home Assistant → Energy dashboard) on your own Anker SOLIX X1.

### 1. Flash and Adopt the GL.iNet GL-S10 Bluetooth Proxy

`esphome/gl-s10-bt-proxy.yaml` is the ESPHome configuration for the wired Ethernet **GL.iNet GL-S10** Bluetooth proxy used with this integration.

1. For initial serial flashing of a stock GL-S10, see the [Blakadder GL-S10 flashing guide](https://blakadder.com/gl-s10).
2. Add [esphome/gl-s10-bt-proxy.yaml](esphome/gl-s10-bt-proxy.yaml) to your ESPHome dashboard, compile, and flash over OTA/USB.
   - It imports the official `github://esphome/bluetooth-proxies/gl-inet/gl-s10.yaml@main` package (IP101 Ethernet + 4 active Bluetooth connection slots) and enables `web_server`.
   - The `myhomeiot/esphome-components` `ble_gateway` block is optional (used only if you also forward raw advertisements for passive BLE sensors). Remove `external_components`, `ble_gateway`, `binary_sensor`, `text_sensor`, and `switch` if you only want the Bluetooth proxy.
3. Add the GL-S10 to Home Assistant via the **ESPHome** integration.
4. Note the GL-S10's Bluetooth scanner source MAC address (typically its Ethernet MAC + 2, e.g., Ethernet `:38` → Bluetooth scanner `:3A`). You can verify it under **Settings → Devices & services → Bluetooth → Advertisement monitor** or ESPHome diagnostics.
5. **Placement**: Position the GL-S10 near the X1 — aim for **-75 dBm or better** RSSI to avoid transient BLE dropouts.

### 2. Find Your X1 BLE Address and Owner Account ID

- **Inverter Bluetooth address**: Open **Settings → Devices & services → Bluetooth → Advertisement monitor** in Home Assistant and look for the X1 advertising its serial name (e.g. `AK7PER...`) or service UUID `0000ff09-0000-1000-8000-00805f9b34fb`. Note its MAC address (e.g. `30:76:F5:XX:XX:XX`).
- **Anker owner account ID (`user_id`)**: This is your Anker account's internal user ID string — **not** your email address, cloud password, or inverter serial. If you previously used the cloud `anker_solix` integration, it is stored in that integration's diagnostics/auth cache; otherwise you can retrieve it once via an Anker API login (for example with `anker-solix-api`). Once configured, no cloud connection is required.

### 3. Install the Integration

#### Via Home Assistant Marketplace (Recommended, HA 2026.11+)

1. Open **Settings → Marketplace** in Home Assistant.
2. Select **Add from link** in the upper-right corner.
3. Enter `https://github.com/imduffy15/ha-anker-solix-local-ble` (or `imduffy15/ha-anker-solix-local-ble`) and click **Add**.
4. Open **Anker SOLIX Local BLE** from the Marketplace list and click **Install** (restart Home Assistant if prompted).

#### Via HACS (HA < 2026.11)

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

> **Important:** The X1 only allows one active BLE client at a time. Close the official Anker mobile app's local Bluetooth connection while this integration is running.

### 5. Calibrate Battery Power Sign

The raw battery power sign (`sensor.anker_x1_ble_battery_power_raw`) can differ across firmware/installations. After setup:

1. Observe `battery_power_raw` during a known discharge (e.g. boiling a kettle) and a known charge.
2. Open **Settings → Devices & services → Anker SOLIX Local BLE → Configure → Battery power direction** and select whether positive raw values mean charging (`+1`) or discharging (`-1`).
3. Once set, `sensor.anker_x1_ble_battery_power` exposes normalized **+charging / -discharging** watts.

### 6. (Optional) Energy Dashboard Helpers

[examples/packages/anker_local_energy.yaml](examples/packages/anker_local_energy.yaml) converts the local watt sensors into five kW template sensors:

- `sensor.anker_x1_local_solar_power`
- `sensor.anker_x1_local_grid_import_power`
- `sensor.anker_x1_local_grid_export_power`
- `sensor.anker_x1_local_battery_charge_power`
- `sensor.anker_x1_local_battery_discharge_power`

All five are gated on `binary_sensor.anker_x1_ble_telemetry_available`, so they become `unavailable` during BLE dropouts instead of feeding stale retained power readings into energy calculations. Create a **Riemann sum integral** helper (Left Riemann sum, unit `kWh`, time unit `hours`) for each kW sensor and select those helpers in the Home Assistant Energy dashboard.

## Controls & Safety Notes

- All writes read the current setting first, skip unchanged values, write once, and verify readback.
- Multi-setting operations (grid profile, timezone) are serialized with polling but **not atomic**.
- **Off-grid mode** deliberately islands the inverter; **grid profile** changes grid protection behavior; **system power** toggles the inverter power setting. Only change settings you understand.
- Most configuration controls are protocol implementations verified via readback and offline tests rather than full hardware certification across all firmware variants.

## Running Tests

The test scripts in `tests/` run offline against Home Assistant's Python environment (no real BLE hardware is contacted):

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
