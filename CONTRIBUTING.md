# Contributing to Anker SOLIX Local BLE

Thank you for your interest in contributing! This project controls and monitors grid-tied battery storage hardware, so reliability, protocol safety, and testability come first.

## Development Setup

We use [`uv`](https://docs.astral.sh/uv/) and Python 3.13 for local development:

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python \
  homeassistant aiousbwatcher pyserial bleak bleak-retry-connector habluetooth \
  cryptography aiohttp voluptuous tzdata pyyaml pytest pytest-asyncio pytest-cov ruff mypy
```

## Running Checks Locally

All of the checks below run in CI on every push and pull request:

```sh
# Lint and formatting
.venv/bin/ruff check custom_components tests
.venv/bin/ruff format --check custom_components tests

# Static type checking
.venv/bin/mypy

# Offline test suite with branch coverage (enforces >= 90%)
.venv/bin/pytest --cov
```

No real Anker hardware or Bluetooth adapter is required to run the test suite.

## Non-Negotiable Engineering Invariants

When modifying code in `custom_components/anker_solix_local/`, please uphold these rules:

1. **Zero credential or payload leakage**: Never log or persist Anker account passwords, cloud tokens, Wi-Fi passwords, owner `user_id` values, or decrypted BLE payloads. Error messages surfaced to Home Assistant must contain only exception class names or static descriptions.
2. **Never retry writes**: BLE writes (`set_verified_settings`, `configure_wifi`) may have reached the inverter even when the acknowledgement is lost. Always read first, skip unchanged values, send once, verify readback, and invalidate local state on error without retrying or auto-rolling back.
3. **Read-only startup, discovery, and polling**: Never perform register writes during integration setup, Bluetooth discovery, or telemetry polling.
4. **Fail-closed framing and crypto**: Malformed frames, checksum errors, invalid AES-GCM tags, or timeouts must immediately close the transport so stale/late notifications can never satisfy a subsequent request.
5. **Backwards-compatible entity IDs**: Do not rename entity slugs or `unique_id` formats in ways that break existing dashboards, automations, or long-term statistics.
6. **Translation parity**: Keep `custom_components/anker_solix_local/strings.json` and `custom_components/anker_solix_local/translations/en.json` identical and keep `manifest.json` keys sorted (`domain`, `name`, then alphabetical).

## Submitting a Pull Request

1. Fork the repository and create a topic branch from `main`.
2. Add or update unit tests in `tests/` covering your change and edge cases.
3. Run `ruff`, `mypy`, and `pytest --cov`.
4. Update `CHANGELOG.md` under `[Unreleased]` and relevant docs in `docs/` or `README.md`.
5. Open a pull request using the PR template.
