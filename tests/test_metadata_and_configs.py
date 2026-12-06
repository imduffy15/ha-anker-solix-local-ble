"""Integrity tests for manifest.json, hacs.json, translations, icons, services, and YAML files."""

from __future__ import annotations

import json
from pathlib import Path
import re

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "anker_solix_local"


def test_manifest_json_hassfest_compliance() -> None:
    manifest = json.loads((INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8"))
    keys = list(manifest.keys())
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:]), "manifest.json keys after domain/name must be sorted"
    assert manifest["domain"] == "anker_solix_local"
    assert manifest["config_flow"] is True
    assert "bluetooth_adapters" in manifest["dependencies"]
    assert manifest["bluetooth"], "manifest.json should declare bluetooth discovery matchers"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])


def test_hacs_json_valid() -> None:
    hacs = json.loads((REPO_ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["name"] == "Anker SOLIX Local BLE"
    assert hacs["render_readme"] is True


def test_strings_and_english_translations_exact_parity() -> None:
    strings = json.loads((INTEGRATION_DIR / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((INTEGRATION_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
    assert strings == en

    # Verify all config flow steps, errors, and aborts exist
    for step in (
        "user",
        "cloud_login",
        "manual",
        "device",
        "reauth_confirm",
        "reconfigure",
        "reconfigure_device",
    ):
        assert step in strings["config"]["step"], f"Missing config step {step}"
    for err in (
        "invalid_auth",
        "captcha_required",
        "cannot_connect",
        "invalid_user_id",
        "invalid_address",
    ):
        assert err in strings["config"]["error"], f"Missing config error {err}"
    for abort in (
        "already_configured",
        "invalid_address",
        "reauth_successful",
        "reconfigure_successful",
    ):
        assert abort in strings["config"]["abort"], f"Missing config abort {abort}"

    for step in ("init", "battery_direction", "bluetooth_proxy", "wifi"):
        assert step in strings["options"]["step"], f"Missing options step {step}"
    for err in ("invalid_ssid", "invalid_password", "not_loaded", "wifi_outcome_unknown"):
        assert err in strings["options"]["error"], f"Missing options error {err}"
    assert "wifi_submitted" in strings["options"]["abort"]


def test_icons_and_services_yaml_valid() -> None:
    icons = json.loads((INTEGRATION_DIR / "icons.json").read_text(encoding="utf-8"))
    assert icons["services"]["scan_wifi"]["service"].startswith("mdi:")

    services = yaml.safe_load((INTEGRATION_DIR / "services.yaml").read_text(encoding="utf-8"))
    assert "scan_wifi" in services
    assert "entry_id" in services["scan_wifi"]["fields"]


def test_esphome_and_example_yaml_files_parse_cleanly() -> None:
    class _Loader(yaml.SafeLoader):
        pass

    _Loader.add_constructor("!lambda", lambda loader, node: loader.construct_scalar(node))

    yaml_paths = (
        list((REPO_ROOT / "esphome").rglob("*.yaml"))
        + list((REPO_ROOT / "examples").rglob("*.yaml"))
        + list(INTEGRATION_DIR.rglob("*.yaml"))
        + list((REPO_ROOT / ".github").rglob("*.yml"))
        + list((REPO_ROOT / ".github").rglob("*.yaml"))
    )
    assert yaml_paths
    for path in yaml_paths:
        parsed = yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)
        assert isinstance(parsed, dict), f"Expected mapping in {path}"


def test_energy_package_references_real_entity_ids() -> None:
    from homeassistant.util import slugify

    from custom_components.anker_solix_local.binary_sensor import X1Available
    from custom_components.anker_solix_local.const import DEFAULT_DEVICE_NAME
    from custom_components.anker_solix_local.sensor import DESCRIPTIONS
    from tests.conftest import make_fake_entry

    fake_coord = type("C", (), {"entry": make_fake_entry()})()
    prefix = slugify(DEFAULT_DEVICE_NAME)
    known_sensors = {f"sensor.{prefix}_{slugify(name)}" for _, name, _, _ in DESCRIPTIONS}
    binary_name = X1Available(fake_coord).name  # type: ignore[arg-type]
    assert isinstance(binary_name, str)
    known_binary = {f"binary_sensor.{prefix}_{slugify(binary_name)}"}
    known_entities = known_sensors | known_binary

    energy_yaml = (REPO_ROOT / "examples" / "packages" / "anker_local_energy.yaml").read_text(
        encoding="utf-8"
    )
    referenced = set(re.findall(r"(?:binary_)?sensor\.anker_x1_ble_[a-z0-9_]+", energy_yaml))
    assert referenced, "Expected energy package to reference anker_x1_ble entities"
    missing = referenced - known_entities
    assert not missing, f"Energy package references unknown entities: {missing}"
