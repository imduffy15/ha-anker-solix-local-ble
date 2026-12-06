# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Zero-calibration directional power sensors**: Added native `Battery charge power`, `Battery discharge power`, `Grid import power`, `Grid export power`, and sign-exact `Battery power` (`+charging / -discharging`) derived directly from the inverter's unsigned power-flow registers, removing the need for manual battery-sign calibration or Energy dashboard wrapper templates.
- **Full entity translations & icon map**: Migrated all 6 platforms (`sensor`, `binary_sensor`, `select`, `number`, `switch`, `text`, including dynamic per-pack sensors with `{pack_id}` placeholders) to Home Assistant `translation_key`, `EntityDescription`, and `icons.json`.
- **Typed state & unified field registry**: Introduced `fields.py`, immutable `X1State` / `FieldSample` snapshots, and typed `ElectricalReadings` / `PackElectrical` dataclasses (eliminating string-keyed pack parsing and special-cased grid-profile plumbing).
- **Bluetooth auto-discovery, Reauth & Reconfigure**: Automatic discovery (`manifest.json` matchers + `async_step_bluetooth`), native `CountrySelector` in cloud login, single-source-of-truth `proxy_source` in entry options, open-network Wi-Fi support, and `OptionsFlowWithReload`.
- **Home Assistant Download Diagnostics**: Added `async_get_config_entry_diagnostics` with automatic redaction of owner `user_id`, Bluetooth MAC addresses, proxy sources, Wi-Fi SSID, Modbus IP, and battery pack serial numbers.
- **Real Home Assistant integration test suite**: Built end-to-end offline tests on `pytest-homeassistant-custom-component` (>95% branch coverage) covering config/options/reauth/reconfigure flows, full platform setup/unload, real HA service calls, entity/device registries, diagnostics redaction, and BLE protocol codecs.

### Changed

- **Honest Home Assistant availability**: Live telemetry sensors now transition to `unavailable` on BLE disconnect or staleness (>20 s) instead of retaining stale values indefinitely, simplifying `examples/packages/anker_local_energy.yaml` to 5 direct `integration` sensors. Coordinator counters (`BLE sample count`, `BLE connection count`, `BLE failure count`) and sample timestamps remain available during outages.
- **Priority-tiered, time-budgeted field polling**: Configuration control registers and enabled diagnostic sensors are prioritized (up to 6 fields per cycle within a 3.5 s budget), cutting control warm-up time from ~2 minutes to ~20–30 s; enabling any disabled raw register sensor automatically promotes it to normal polling.
- **No duplicate diagnostic sensors**: Settings already exposed as first-class Configuration controls are no longer duplicated as read-only diagnostic sensors on the device page.
- **Startup ordering & logging**: Switched manifest dependency to `bluetooth_adapters`, declared `CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)` and `bleak_retry_connector` under `loggers`, and implemented log-once unavailability with recovery logging.

### Fixed

- **Double reload on reauth/reconfigure**: Switched to `OptionsFlowWithReload` and removed the redundant `add_update_listener` reload hook so reauth and reconfigure trigger exactly one reload.
- **Wall-clock NTP jump immunity**: Replaced `datetime.now(UTC)` staleness comparisons with `time.monotonic()` across coordinator and entity availability checks.
- **Enforced `SolixClient.connect_timeout` & no-op write optimization**: `SolixClient.connect()` now enforces its configured `connect_timeout`, and `set_verified_settings()` skips redundant verification reads when all target properties already match.
- **Preserved `ProtocolError` diagnostics in `Transport.notify`**, guarded malformed TZif footers without trailing newlines in `timezone.py`, added IPv4 regex pattern validation to `X1Text`, and differentiated read vs. write error messaging in `async_control()`.
- **Case-insensitive proxy pinning & dynamic `BleakClientWithServiceCache` lookup** in `pinned.py` and `coordinator.py`, plus strongest-RSSI automatic proxy selection.

## [0.4.4] - 2026-12-06

### Added

- Appliance-ready GL.iNet GL-S10 ESPHome configurations (`gl-s10-bt-proxy.yaml` for Ethernet, `gl-s10-bt-proxy-wifi.yaml` for Wi-Fi) with Improv Serial, Improv BLE, Captive Portal, offline v3 Web UI, browser OTA, and `dashboard_import`.
- Documentation for GL-S10 v2.x (`IP101`) vs v1.0 (`LAN8720`) board revisions and official flashing guides.

## [0.4.3] - 2026-12-06

### Added

- Anker SOLIX brand assets (`icon.png`, `logo.png`, `@2x` variants), entity and service icons (`icons.json`), and branded README.

## [0.4.2] - 2026-12-06

### Fixed

- Restored `SolixClient.read_properties` required by the coordinator polling loop.

## [0.4.1] - 2026-12-06

### Added

- Automatic Bluetooth proxy option and **Configure → Bluetooth proxy** options flow.
- Drop-in Home Assistant Energy dashboard package (`examples/packages/anker_local_energy.yaml`) with 5 kW power templates and 5 Riemann sum `kWh` sensors.

## [0.4.0] - 2026-12-06

### Added

- One-time Anker cloud sign-in (`cloud_auth.py`) to retrieve owner `user_id` without persisting email, password, or cloud tokens.
- Discovered BLE device and Bluetooth proxy dropdown selectors in the config flow.

## [0.3.2] - 2026-12-06

### Changed

- Removed dead code, generalized EU grid-profile and country lookups, and simplified the GL-S10 ESPHome configuration.

## [0.3.1] - 2026-12-06

### Added

- Initial open-source release of Anker SOLIX Local BLE integration for Home Assistant (Marketplace category `energy.solar_batteries` and HACS compatible), vendored ECDH/AES-GCM BLE client, 110+ sensors, 25 configuration controls, freshness watchdog, value retention, strict Bluetooth proxy pinning, and GL-S10 ESPHome proxy configuration.

[Unreleased]: https://github.com/imduffy15/ha-anker-solix-local-ble/compare/v0.4.4...HEAD
[0.4.4]: https://github.com/imduffy15/ha-anker-solix-local-ble/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/imduffy15/ha-anker-solix-local-ble/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/imduffy15/ha-anker-solix-local-ble/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/imduffy15/ha-anker-solix-local-ble/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/imduffy15/ha-anker-solix-local-ble/compare/v0.3.2...v0.4.0
[0.3.2]: https://github.com/imduffy15/ha-anker-solix-local-ble/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/imduffy15/ha-anker-solix-local-ble/releases/tag/v0.3.1
