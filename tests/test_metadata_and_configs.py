"""Integrity tests for manifest.json, hacs.json, translations, icons, services, and YAML files."""

from __future__ import annotations

import json
from pathlib import Path
import re

import yaml

from custom_components.anker_solix_local.controls import CONTROLS
from custom_components.anker_solix_local.fields import FIELD_LIST, FIELDS
from custom_components.anker_solix_local.sensor import DIAGNOSTIC_FIELDS, SENSOR_DESCRIPTIONS

REPO_ROOT = Path(__file__).resolve().parent.parent
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "anker_solix_local"


def test_manifest_json_hassfest_compliance() -> None:
    from homeassistant.components.bluetooth.match import BluetoothMatcher, BluetoothMatcherIndex

    manifest = json.loads((INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8"))
    keys = list(manifest.keys())
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:]), "manifest.json keys after domain/name must be sorted"
    assert manifest["domain"] == "anker_solix_local"
    assert manifest["config_flow"] is True
    assert "bluetooth_adapters" in manifest["dependencies"]
    assert manifest["bluetooth"], "manifest.json should declare bluetooth discovery matchers"
    matcher_index = BluetoothMatcherIndex()
    for matcher in manifest["bluetooth"]:
        matcher_index.add(BluetoothMatcher(domain=manifest["domain"], **matcher))
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])


def test_hacs_json_valid() -> None:
    hacs = json.loads((REPO_ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["name"] == "Anker SOLIX Local BLE"
    assert hacs["render_readme"] is True


def test_field_registry_unique() -> None:
    assert len(FIELDS) == len(FIELD_LIST)
    assert len({(f.code, f.mode) for f in FIELD_LIST}) == len(FIELD_LIST)


def test_strings_translations_and_icons_exact_parity() -> None:
    strings = json.loads((INTEGRATION_DIR / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((INTEGRATION_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
    icons = json.loads((INTEGRATION_DIR / "icons.json").read_text(encoding="utf-8"))
    assert strings == en

    for step in (
        "user",
        "cloud_login",
        "manual",
        "device",
        "reauth_confirm",
        "reconfigure",
        "reconfigure_device",
    ):
        assert step in strings["config"]["step"]
    for err in (
        "invalid_auth",
        "captcha_required",
        "cannot_connect",
        "invalid_user_id",
        "invalid_address",
    ):
        assert err in strings["config"]["error"]
    for abort in (
        "already_configured",
        "invalid_address",
        "reauth_successful",
        "reconfigure_successful",
    ):
        assert abort in strings["config"]["abort"]

    for step in ("init", "bluetooth_proxy", "wifi"):
        assert step in strings["options"]["step"]
    for err in ("invalid_ssid", "invalid_password", "not_loaded", "wifi_outcome_unknown"):
        assert err in strings["options"]["error"]
    assert "wifi_submitted" in strings["options"]["abort"]

    ent = strings["entity"]
    sensor_keys = (
        {d.translation_key for d in SENSOR_DESCRIPTIONS}
        | {f.key for f in DIAGNOSTIC_FIELDS}
        | {"pack_voltage", "pack_current_raw"}
    )
    assert sensor_keys == set(ent["sensor"])
    assert set(ent["binary_sensor"]) == {"telemetry_available"}
    for plat in ("select", "number", "switch", "text"):
        expected = {c.key for c in CONTROLS if c.platform == plat}
        if plat == "select":
            expected |= {"grid_profile", "time_zone_setting"}
        assert expected == set(ent[plat])

    # Every icon key must correspond to a real translated entity or service
    for plat, plat_icons in icons["entity"].items():
        assert set(plat_icons) <= set(ent[plat])
        for icon_spec in plat_icons.values():
            assert icon_spec["default"].startswith("mdi:")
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

    from custom_components.anker_solix_local.const import DEFAULT_DEVICE_NAME

    strings = json.loads((INTEGRATION_DIR / "strings.json").read_text(encoding="utf-8"))
    prefix = slugify(DEFAULT_DEVICE_NAME)
    known_sensors = {
        f"sensor.{prefix}_{slugify(meta['name'])}" for meta in strings["entity"]["sensor"].values()
    }
    energy_yaml = (REPO_ROOT / "examples" / "packages" / "anker_local_energy.yaml").read_text(
        encoding="utf-8"
    )
    referenced = set(re.findall(r"sensor\.anker_x1_ble_[a-z0-9_]+", energy_yaml))
    assert referenced == {
        "sensor.anker_x1_ble_solar_power",
        "sensor.anker_x1_ble_grid_import_power",
        "sensor.anker_x1_ble_grid_export_power",
        "sensor.anker_x1_ble_battery_charge_power",
        "sensor.anker_x1_ble_battery_discharge_power",
    }
    assert referenced <= known_sensors
