<p align="center">
  <img src="custom_components/anker_solix_local/brand/logo.png" alt="Anker SOLIX Local BLE" width="280">
</p>

<h1 align="center">Anker SOLIX Local BLE for Home Assistant</h1>

<p align="center">
  <a href="https://github.com/imduffy15/ha-anker-solix-local-ble/releases/latest"><img src="https://img.shields.io/github/v/release/imduffy15/ha-anker-solix-local-ble?color=00A9E0&style=flat-square" alt="Latest Release"></a>
  <a href="https://github.com/imduffy15/ha-anker-solix-local-ble/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/imduffy15/ha-anker-solix-local-ble/ci.yml?branch=main&style=flat-square" alt="CI"></a>
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img src="https://img.shields.io/badge/Home%20Assistant-Marketplace-00A9E0?style=flat-square" alt="Home Assistant Marketplace"></a>
  <a href="https://hacs.xyz/"><img src="https://img.shields.io/badge/HACS-Custom-00A9E0?style=flat-square" alt="HACS"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/imduffy15/ha-anker-solix-local-ble?color=00A9E0&style=flat-square" alt="MIT License"></a>
</p>

Local Bluetooth Low Energy (BLE) telemetry and configuration for the **Anker SOLIX X1** hybrid inverter/battery system (tested on A5102 PCS + battery packs), together with appliance-ready **GL.iNet GL-S10** ESPHome Bluetooth proxy configurations.

**No Anker cloud polling or MQTT is required at runtime.**

## Highlights

- **~5-second encrypted local telemetry** over one persistent P-256 ECDH + AES-GCM BLE session via Home Assistant Bluetooth or an ESPHome Bluetooth Proxy.
- **Bluetooth auto-discovery, Reconfigure & Reauth**: Home Assistant discovers nearby X1 inverters automatically, triggers reauthentication cleanly if the inverter rejects an owner ID, and supports in-place reconfiguration without losing history.
- **110+ sensors** (with clean defaults — low-level raw registers stay disabled by default until enabled on demand):
  - Battery SOC, raw & sign-normalized battery power, solar power, grid power, load power, daily/total solar energy.
  - 11 power-flow sensors (`solar→load/battery/grid`, `battery→load/grid`, `grid→battery/load`, and Anker EV charger flows).
  - Inverter PCS AC voltage/current, PV1/PV2 MPPT voltage/current, and per-battery-pack voltage/current keyed by pack serial.
  - EU grid profile & country, Wi-Fi SSID, BLE RSSI (with long-term statistics), connection/sample/failure counters, and status diagnostics.
- **Freshness watchdog & value retention**:
  - `binary_sensor.anker_x1_ble_telemetry_available` drops to `off` immediately on disconnect or after 20 s without a battery sample.
  - Sensors retain their last valid reading across transient BLE dropouts (`telemetry_fresh` and `value_retained` attributes) so UI graphs stay continuous, while automations and Energy templates gate on `telemetry_available`.
- **25 verified configuration controls** (under Device → Configuration):
  - **Selects**: Operating mode, Modbus mode, Modbus baud rate, heat-pump mode, EU country/grid profile, timezone (IANA + POSIX DST rule).
  - **Numbers**: Battery reserve (%), peak-shaving limit, Modbus TCP port, Modbus slave ID, heat-pump activation power/active time/restart delay, software & hardware export limits (%).
  - **Switches**: Allow grid charging, peak shaving, scheduled backup, Storm Guard, heat-pump SG Ready, heat-pump manual output, software/hardware export limiting, system power.
  - **Text**: Modbus IPv4 address.
  - **Wi-Fi**: `anker_solix_local.scan_wifi` action and a `Change inverter Wi-Fi` options flow (passwords are never persisted or logged).
- **Strict Bluetooth proxy pinning**: Optionally pin the connection to one proxy (`proxy_source`) so Home Assistant never routes the X1 to an unreliable AP or weaker proxy.
- **Redacted Download Diagnostics**: Built-in Home Assistant diagnostics download automatically redacts your owner `user_id`, MAC addresses, Wi-Fi SSID, Modbus IP, and battery pack serials.

## Requirements & Compatibility

- **Home Assistant**: `2026.1.0` or newer with the Bluetooth integration enabled (or an ESPHome Bluetooth Proxy).
- **Hardware**: Tested on **Anker SOLIX X1** (A5102 PCS + battery packs).
- **Bluetooth constraint**: The X1 only accepts **one active BLE client at a time**. Close the official Anker mobile app's local Bluetooth connection while this integration is running.

## Repository Layout

| Path | Purpose |
| --- | --- |
| [`custom_components/anker_solix_local/`](custom_components/anker_solix_local/) | Home Assistant custom integration (Marketplace & HACS compatible) and vendored `ble/` client |
| [`esphome/gl-s10-bt-proxy.yaml`](esphome/gl-s10-bt-proxy.yaml) | Appliance-ready ESPHome config for wired Ethernet GL.iNet GL-S10 (v2.x IP101 native + v1.0 LAN8720 override) |
| [`esphome/gl-s10-bt-proxy-wifi.yaml`](esphome/gl-s10-bt-proxy-wifi.yaml) | Wi-Fi variant for GL.iNet GL-S10 with Improv Serial, Improv BLE, and Captive Portal onboarding |
| [`examples/packages/anker_local_energy.yaml`](examples/packages/anker_local_energy.yaml) | Drop-in HA package providing kW templates gated on `telemetry_available` and 5 `kWh` Energy dashboard sensors |
| [`docs/entities.md`](docs/entities.md) | Complete reference of sensors, binary sensor, configuration controls, and services |
| [`docs/troubleshooting.md`](docs/troubleshooting.md) | Common BLE proxy, RSSI, authentication, calibration, and diagnostic guides |
| [`docs/protocol.md`](docs/protocol.md) | Wire format, ECDH/AES-GCM handshake, telemetry, controls, and proxy-pinning notes |
| [`tests/`](tests/) | Offline `pytest` test suite (≥90% branch coverage, no real BLE hardware required) |

## Setup Guide

### 1. Set Up a Bluetooth Proxy (Recommended: GL.iNet GL-S10)

Any Home Assistant Bluetooth adapter or ESPHome Bluetooth Proxy in range works, but a **GL.iNet GL-S10** placed near the inverter gives the most reliable connection. Adopting it into ESPHome Device Builder is **optional** — both configurations below behave like standalone appliances with an offline-capable v3 Web UI, browser OTA updates, and `dashboard_import`:

1. **Initial flash of a stock GL-S10** (the external USB port is power-only, so the first flash uses a 3.3 V USB-to-TTL serial adapter inside the case):
   - [Blakadder GL-S10 Teardown & Flashing Guide](https://blakadder.com/gl-s10/) — opening the case and wiring TX/RX/GND
   - [Official GL.iNet GL-S10 Flash Guide](https://docs.gl-inet.com/iot/en/ble_proxy/gl-s10/user_manual/flash_guide/) — UART pins and download-mode button
   - [ESPHome Devices: GL.iNet GL-S10](https://devices.esphome.io/devices/gl-inet-gl-s10) — hardware revisions (v2.3+ IP101 vs v1.0 LAN8720)
   - [ESPHome Bluetooth Proxy Web Installer](https://esphome.io/projects/?type=bluetooth) — one-click browser flashing once wired in download mode
2. Choose the ESPHome configuration that fits your wiring:
   - **Wired Ethernet (recommended)**: [esphome/gl-s10-bt-proxy.yaml](esphome/gl-s10-bt-proxy.yaml) — plug in Ethernet and Home Assistant auto-discovers **Anker SOLIX Bluetooth Proxy** via mDNS (4 active BLE slots). Configured for **v2.x (`IP101`)** boards natively (no `gl-s10-idf-patch` needed); older **v1.0 (`LAN8720`)** owners just uncomment the `ethernet:` override at the top of the file.
   - **Wi-Fi (no Ethernet near inverter)**: [esphome/gl-s10-bt-proxy-wifi.yaml](esphome/gl-s10-bt-proxy-wifi.yaml) — zero YAML secrets; configure Wi-Fi via **Improv Serial** (browser over USB), **Improv BLE**, or the fallback **Captive Portal** hotspot (works on all GL-S10 hardware revisions).
3. Accept the discovered **ESPHome** device in Home Assistant (no ESPHome Device Builder required).
4. Aim for **-75 dBm or better** RSSI at the X1 to avoid transient BLE dropouts.

### 2. Install the Integration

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

### 3. Configure the Integration

1. If your inverter is in Bluetooth range, click **Configure** on the discovered **Anker SOLIX Local BLE** card under **Settings → Devices & services** — or click **Add integration → Anker SOLIX Local BLE**.
2. Choose **Sign in with Anker account (recommended)** and enter your Anker email, password, and 2-letter country code (pre-filled from Home Assistant).
   - The integration makes **one** login call to Anker's API to retrieve your owner account ID (`user_id`), then immediately discards your email, password, and cloud token. They are never saved; all runtime communication is strictly local over Bluetooth.
   - If you already have your `user_id` and prefer zero cloud calls, choose **Enter owner account ID manually** instead.
3. Confirm or select your Anker SOLIX X1 from the **Inverter Bluetooth address** dropdown (or enter its MAC manually).
4. Optionally select your GL-S10 from the **Bluetooth proxy source** dropdown to strictly pin the connection to that proxy, or leave it on **Automatic**. You can change or unpin the proxy later under **Configure → Bluetooth proxy**, or update device/account settings via **Reconfigure**.

### 4. Calibrate Battery Power Sign

`sensor.anker_x1_ble_battery_power` stays `unavailable` until you confirm your inverter's sign convention (it can vary across firmware/installations):

1. Watch `sensor.anker_x1_ble_battery_power_raw` during a known discharge (e.g. boiling a kettle) and a known charge.
2. Open **Settings → Devices & services → Anker SOLIX Local BLE → Configure → Battery power direction** and choose whether positive raw values mean charging (`+1`) or discharging (`-1`).
3. `sensor.anker_x1_ble_battery_power` then reports normalized **+charging / -discharging** watts.

### 5. (Optional) Home Assistant Energy Dashboard

[examples/packages/anker_local_energy.yaml](examples/packages/anker_local_energy.yaml) is a drop-in package containing 5 kW power templates (gated on `binary_sensor.anker_x1_ble_telemetry_available` so BLE dropouts never integrate stale power) and 5 Riemann sum `kWh` energy sensors (`Solar`, `Grid Import`, `Grid Export`, `Battery Charge`, `Battery Discharge`).

1. Copy [examples/packages/anker_local_energy.yaml](examples/packages/anker_local_energy.yaml) to `config/packages/anker_local_energy.yaml`.
2. If you do not already use Home Assistant packages, add this to `configuration.yaml`:
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
3. Restart Home Assistant and select the five `Anker X1 Local ... Energy` sensors under **Settings → Dashboards → Energy**.

## Controls & Safety

- Telemetry and general controls work across regions; the **Country and grid profile** selector is EU-region only and safely refuses writes on non-EU hardware.
- Every write reads the current setting first, skips unchanged values, sends once, and verifies readback.
- Multi-property writes (country/grid profile, timezone) are serialized with polling but **not atomic**.
- **Off-grid mode** islands the inverter, **grid profile** changes grid protection behavior, and **system power** toggles system power. Only change settings you understand.
- Most configuration controls are protocol implementations verified via readback and offline tests rather than full hardware certification across every firmware variant.

## Documentation & Support

- [Entities, Controls & Services Reference](docs/entities.md)
- [Troubleshooting Guide](docs/troubleshooting.md)
- [Protocol & Architecture Notes](docs/protocol.md)
- [Changelog](CHANGELOG.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)

## Development & Testing

See [CONTRIBUTING.md](CONTRIBUTING.md) for environment setup. Run all checks offline without BLE hardware:

```sh
.venv/bin/ruff check custom_components tests
.venv/bin/ruff format --check custom_components tests
.venv/bin/mypy
.venv/bin/pytest --cov
```

## License

MIT License — see [LICENSE](LICENSE) and [custom_components/anker_solix_local/ble/LICENSE](custom_components/anker_solix_local/ble/LICENSE).

Not affiliated with or endorsed by Anker Innovations. Use at your own risk.
