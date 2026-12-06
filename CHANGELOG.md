# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-06

### Added

- **Local encrypted BLE telemetry for Anker SOLIX X1** (tested on A5102 PCS + battery packs): persistent P-256 ECDH + AES-128-GCM BLE session with ~5-second polling and zero runtime cloud or MQTT dependencies.
- **Zero-calibration directional power & full telemetry**:
  - Battery SOC, sign-exact **Battery power** (`+charging / -discharging`), **Battery charge/discharge power**, **Grid import/export power**, **Solar power**, **Load power**, daily/total solar energy, and 11 unsigned directional power-flow sensors (including EV charger flows).
  - Inverter PCS AC voltage/current, PV1/PV2 MPPT voltage/current, and dynamic per-battery-pack voltage/current sensors keyed stably by pack serial.
  - EU grid profile & country, Wi-Fi SSID, BLE RSSI (long-term statistics), connection/sample/failure counters (available even during outages), and diagnostic status/register readouts (low-level raw registers disabled by default and auto-promoted to normal polling if enabled).
- **Honest availability & monotonic freshness watchdog**: 1-second monotonic watchdog transitions telemetry to `unavailable` and `binary_sensor.anker_x1_ble_telemetry_available` to `off` on BLE disconnect or >20 s staleness.
- **25 verified configuration controls** (6 selects, 9 numbers, 9 switches, 1 IPv4 text entity): read-first, skip-unchanged, single-send, readback-verified writes with priority-tiered polling, EU-only hardware guard for grid profile selection, coupled IANA + POSIX timezone writes, and `anker_solix_local.scan_wifi` + zero-persistence Wi-Fi provisioning options flow.
- **Bluetooth auto-discovery, one-time Anker sign-in, Reauth, Reconfigure & strict proxy pinning**: automatic BLE discovery, optional one-time cloud `user_id` lookup (credentials/tokens immediately discarded) or manual `user_id` entry, automatic reauth on inverter rejection, `OptionsFlowWithReload`, and strict Bluetooth proxy pinning with no silent fallback.
- **Redacted Download Diagnostics**: automatic redaction of `user_id`, Bluetooth MAC addresses, proxy sources, Wi-Fi SSID, Modbus IP, and battery pack serial numbers.
- **Appliance-ready GL.iNet GL-S10 ESPHome Bluetooth Proxy configs**: Ethernet (v2.x IP101 native + v1.0 LAN8720 override) and Wi-Fi (Improv Serial, Improv BLE, Captive Portal) configurations with v3 offline Web UI, browser OTA, and `dashboard_import`.
- **Drop-in Energy dashboard package**: `examples/packages/anker_local_energy.yaml` with 5 Riemann sum `kWh` integral sensors wired directly to the native power sensors.
- **Home Assistant Marketplace & HACS ready**: brand assets, full `translation_key` + `icons.json` coverage, hassfest & HACS CI workflows, `ruff`/`mypy` checks, and a real Home Assistant integration test suite (`pytest-homeassistant-custom-component`, ≥90% branch coverage enforced).

[Unreleased]: https://github.com/imduffy15/ha-anker-solix-local-ble/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/imduffy15/ha-anker-solix-local-ble/releases/tag/v0.1.0
