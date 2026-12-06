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

- `custom_components/anker_solix_local/` — Home Assistant custom integration (HACS-compatible) and vendored async `ble/` library.
- `esphome/gl-s10-bt-proxy.yaml` — Companion ESPHome configuration for the **GL.iNet GL-S10** Ethernet Bluetooth proxy.
- `examples/packages/anker_local_energy.yaml` — Optional Home Assistant package providing kW template sensors gated on `telemetry_available` for the Energy dashboard.
- `docs/protocol.md` — Wire protocol, handshake, telemetry, control safety, and proxy-pinning notes.
- `tests/` — Offline unit/regression tests covering controls, proxy pinning, voltage/profile decoding, value retention, and the staleness watchdog.

## Installation

### Via HACS (Recommended)

1. Open **HACS → Integrations → ⋮ → Custom repositories**.
2. Add `https://github.com/imduffy15/ha-anker-solix-local-ble` with category **Integration**.
3. Install **Anker SOLIX Local BLE** and restart Home Assistant.

### Manual

Copy `custom_components/anker_solix_local` into your Home Assistant `config/custom_components/` directory and restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & services → Add integration → Anker SOLIX Local BLE**.
2. Enter:
   - **Inverter Bluetooth address**: The X1's BLE MAC address (e.g. `30:76:F5:XX:XX:XX`).
   - **Anker owner account ID**: Your Anker owner `user_id` (not your email address, cloud password, or inverter serial). If you previously used the cloud `anker_solix` integration, this is the account ID stored in its auth cache.
   - **Bluetooth proxy source address (optional)**: The scanner source MAC of the specific Bluetooth proxy to pin to (e.g. your GL-S10's Bluetooth scanner MAC). Leave blank to let Home Assistant choose automatically.

> **Important:** The X1 only allows one active BLE client at a time. Close the official Anker mobile app's local Bluetooth connection while this integration is running.

### Calibrating Battery Power Sign

The raw battery power sign (`sensor.anker_x1_ble_battery_power_raw`) can differ across firmware/installations. After setup:

1. Observe `battery_power_raw` during a known discharge (e.g. boiling a kettle) and a known charge.
2. Open **Settings → Devices & services → Anker SOLIX Local BLE → Configure → Battery power direction** and select whether positive raw values mean charging (`+1`) or discharging (`-1`).
3. Once set, `sensor.anker_x1_ble_battery_power` exposes normalized **+charging / -discharging** watts.

## GL.iNet GL-S10 ESPHome Bluetooth Proxy

`esphome/gl-s10-bt-proxy.yaml` is the ESPHome configuration for the wired Ethernet **GL.iNet GL-S10** Bluetooth proxy used with this integration.

- It imports the official `github://esphome/bluetooth-proxies/gl-inet/gl-s10.yaml@main` package (IP101 Ethernet + 4 active Bluetooth connection slots) and enables `web_server`.
- It also includes an optional `myhomeiot/esphome-components` `ble_gateway` block for forwarding passive BLE advertisements; remove those sections if you only need the standard ESPHome Bluetooth proxy.
- **Finding `proxy_source` for pinning**: The GL-S10's Bluetooth scanner source MAC is typically its Ethernet MAC + 2 (for example, Ethernet `:38` → Bluetooth scanner `:3A`). You can confirm the exact source address in Home Assistant under **Settings → Devices & services → Bluetooth → Advertisement monitor** or ESPHome diagnostics.
- **Placement**: Aim for **-75 dBm or better** RSSI at the X1 to avoid transient BLE dropouts.

## Energy Dashboard Helpers

`examples/packages/anker_local_energy.yaml` converts the local watt sensors into kW template sensors (`Anker X1 Local Solar Power`, `Grid Import/Export Power`, `Battery Charge/Discharge Power`) gated on `binary_sensor.anker_x1_ble_telemetry_available`. Because they become `unavailable` during BLE dropouts instead of emitting stale retained values, Riemann sum integral helpers will not integrate stale power readings across outages.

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
