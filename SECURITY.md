# Security Policy

## Reporting a Vulnerability

If you discover a security or privacy vulnerability (for example, credential leakage in logs, diagnostics, config entries, or unsafe protocol handling), please **do not** open a public issue with sensitive details.

Instead, report it privately via [GitHub Security Advisories](https://github.com/imduffy15/ha-anker-solix-local-ble/security/advisories/new) on this repository. Include:

- A description of the vulnerability and its potential impact.
- Steps to reproduce or a minimal proof of concept.
- Affected integration version(s).

We aim to acknowledge reports within 72 hours and coordinate a fix before public disclosure.

## Security & Privacy Architecture

This integration is designed to minimize credential exposure and external network reliance:

- **100% local runtime**: All ongoing telemetry and configuration runs locally over Bluetooth Low Energy using an ephemeral P-256 ECDH key exchange and AES-128-GCM authenticated encryption.
- **One-time cloud lookup**: If you choose *Sign in with Anker account* during onboarding or reauthentication, your email, password (encrypted in transit using Anker's P-256 ECDH + AES-CBC login scheme), and returned cloud token are discarded immediately after extracting `user_id`. Only `user_id` is stored in the Home Assistant config entry.
- **Zero Wi-Fi credential persistence**: Wi-Fi passwords submitted through *Configure → Change inverter Wi-Fi* exist only for the duration of the BLE provisioning call and are never written to config entries, options, entity states, events, or logs.
- **Fail-closed transport**: Any framing error, checksum mismatch, AES-GCM authentication tag failure, or timeout invalidates and closes the BLE transport immediately.
- **Redacted diagnostics**: Home Assistant's **Download diagnostics** output automatically redacts `user_id`, Bluetooth MAC addresses, proxy sources, Wi-Fi SSID, Modbus IP, and battery pack serial numbers.
- **No arbitrary register writes**: Only explicitly schema-validated configuration controls are exposed; EU grid profile writes are refused on non-EU hardware.
