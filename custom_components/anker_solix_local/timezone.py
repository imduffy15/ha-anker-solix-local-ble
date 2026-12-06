"""Use installed IANA timezone data for matching names and DST rules."""

from importlib.resources import files
from pathlib import Path
from zoneinfo import TZPATH, ZoneInfo, available_timezones

from .ble.properties import Property


def timezone_names() -> list[str]:
    return sorted(name for name in available_timezones() if name != "localtime")


def timezone_settings(name: str) -> dict[str, tuple[Property, bytes]]:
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
    rule = data.rsplit(b"\n", 2)[-2]
    if not rule or len(rule) > 128 or len(name.encode()) > 128:
        raise ValueError("Unsupported timezone rule")
    rule.decode("ascii")
    return {
        "time_zone_setting": (Property(0xF009, 0), name.encode()),
        "posix": (Property(0xF00A, 0), rule),
    }
