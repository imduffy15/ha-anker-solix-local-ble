# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Bluetooth auto-discovery**: Home Assistant automatically discovers nearby Anker SOLIX X1 inverters (`manifest.json` Bluetooth matchers and `async_step_bluetooth`).
- **Reauthentication & Reconfigure flows**: Authentication rejections from the inverter automatically trigger Home Assistant's reauthentication flow without losing entity history; users can also update the Bluetooth address, proxy pin, or owner account ID via **Reconfigure**.
- **Home Assistant Download Diagnostics**: Added `async_get_config_entry_diagnostics` with automatic redaction of owner `user_id`, Bluetooth MAC addresses, Wi-Fi SSID, Modbus IP, and battery pack serial numbers.
- **Startup ordering**: Switched manifest dependency from `bluetooth` to `bluetooth_adapters` so ESPHome and USB Bluetooth proxies initialize before the integration starts connecting, and declared `bleak_retry_connector` under `loggers` for one-click debug logging.
- **Long-term statistics**: Added `state_class: measurement` for BLE RSSI and `state_class: total_increasing` for BLE sample/connection/failure counters, plus connection health attributes on `binary_sensor.anker_x1_ble_telemetry_available`.
- **Single-entry service ergonomics**: `entry_id` is now optional on `anker_solix_local.scan_wifi` when a single inverter is configured, and services register at domain setup (`async_setup`).
- **Full engineering suite**: Added `pyproject.toml`, `ruff` linting/formatting, `mypy` strict type checking, `pytest` test suite with ≥90% branch coverage enforced in CI, Dependabot, issue/PR templates, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `docs/troubleshooting.md`, and `docs/entities.md`.

### Changed

- **Cleaner default device page**: Low-level undocumented `*_raw` diagnostic registers now default to disabled in the entity registry on fresh installs (while remaining one click away to enable and always included in downloadable diagnostics). Existing installations keep their current entity registry states.
- **Log-once unavailability**: Repeated BLE connection failures log a single `WARNING` when telemetry becomes unavailable, downgrade retries to `DEBUG`, and log a single `INFO` when telemetry recovers.
- **Consistent `DeviceInfo`**: All entity platforms share full `DeviceInfo` including the `bluetooth` device registry connection.
- **Entity input validation**: Invalid values passed to number/select/text/switch controls and Wi-Fi provisioning now raise clean `ServiceValidationError` / form validation errors before touching BLE.

### Fixed

- **Case-insensitive proxy pinning**: Fixed proxy matching in `pinned.py` and `coordinator.py` when scanner sources are lowercase (such as `hci0` or lowercase ESPHome proxy MACs) and resolved `BleakClientWithServiceCache` dynamically so `habluetooth` patching order cannot bypass pinning.
- **NumberEntity `@final` attribute collision**: Renamed internal `X1Control.value` property to `_control_value` to avoid overriding `NumberEntity.value`.
- **Automatic proxy selection**: When proxy pinning is set to Automatic, the coordinator now picks the connectable scanner with the strongest RSSI instead of the first scanner returned.
- **BLE teardown error masking**: Secondary disconnect errors during a failed `SolixClient.connect()` no longer mask the underlying `AuthenticationError` or `ProtocolError`.
- **Watchdog/partial-update consistency**: Secondary reads and failed writes no longer temporarily flip `last_update_success` to `True`, and `X1Sensor.extra_state_attributes` evaluates `telemetry_fresh` once to eliminate boundary races.
- **Hardened codecs & cloud auth**: Guarded non-dict JSON responses and empty credentials in `cloud_auth.py`, non-ASCII battery pack serials in `voltage.py`, unknown measurement codes in `readings.py`, boolean rejection in `Property.encode_value`, and `tzdata` lookup errors in `timezone.py`.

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
