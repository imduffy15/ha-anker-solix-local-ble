"""IANA timezone and matching POSIX TZ rule encoding for Anker SOLIX X1."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path
from zoneinfo import TZPATH, ZoneInfo, available_timezones

from .ble.properties import Property


def timezone_names() -> list[str]:
    """Return sorted IANA timezone names supported by this host."""
    return sorted(name for name in available_timezones() if name != "localtime")


def timezone_settings(name: str) -> dict[str, tuple[Property, bytes]]:
    """Build the coupled IANA name and POSIX DST rule property writes."""
    if name not in available_timezones() or name == "localtime":
        raise ValueError("Unknown IANA timezone")
    ZoneInfo(name)
    data = None
    for directory in TZPATH:
        path = Path(directory) / name
        if path.is_file():
            data = path.read_bytes()
            break
    if data is None:
        try:
            data = files("tzdata.zoneinfo").joinpath(*name.split("/")).read_bytes()
        except (ModuleNotFoundError, FileNotFoundError) as exc:
            raise ValueError("Timezone data unavailable") from exc
    if data[:5] not in (b"TZif2", b"TZif3", b"TZif4"):
        raise ValueError("Timezone does not contain a POSIX rule")
    parts = data.rsplit(b"\n", 2)
    if len(parts) < 3 or parts[-1] != b"":
        raise ValueError("Timezone does not contain a valid POSIX footer")
    rule = parts[-2]
    if not rule or len(rule) > 128 or len(name.encode("utf-8")) > 128:
        raise ValueError("Unsupported timezone rule")
    rule.decode("ascii")
    return {
        "time_zone_setting": (Property(0xF009, 0), name.encode("utf-8")),
        "posix": (Property(0xF00A, 0), rule),
    }
