"""Anker EU grid-profile catalogue (country, region, and safety profile codes)."""

GRID_PROFILES = {
    "Germany / VDE-AR-N 4105": {"country": 1, "region": 1, "profile": 3},
    "United Kingdom / G99": {"country": 2, "region": 1, "profile": 4},
    "United Kingdom / G99_NI": {"country": 2, "region": 1, "profile": 24},
    "United Kingdom / G98": {"country": 2, "region": 1, "profile": 26},
    "United Kingdom / G100": {"country": 2, "region": 1, "profile": 27},
    "United Kingdom / G98_NI": {"country": 2, "region": 1, "profile": 28},
    "Spain / UNE 217001/UNE 217002/NTS2.1": {"country": 3, "region": 1, "profile": 5},
    "Italy / CEI 0-21": {"country": 4, "region": 1, "profile": 8},
    "Poland / EN 50549-1&-2 / RfG / NC RfG / PTPiREE": {"country": 5, "region": 1, "profile": 16},
    "The Netherlands / NETHERLANDS-50549": {"country": 6, "region": 1, "profile": 7},
    "Austria / Austria OVE Directive R25": {"country": 7, "region": 1, "profile": 6},
    "Belgium / C10/11": {"country": 10, "region": 1, "profile": 13},
    "Sweden / SWEDEN-50549": {"country": 12, "region": 1, "profile": 14},
    "Czech Republic / PPDS:2022_A": {"country": 17, "region": 1, "profile": 19},
    "Switzerland / EEA_NE7": {"country": 18, "region": 1, "profile": 20},
    "Ukraine / VDE-AR-N 4105": {"country": 19, "region": 1, "profile": 3},
    "Ireland / EN50549_1_IRL": {"country": 20, "region": 1, "profile": 22},
    "Romania / EN50549_1_ROU": {"country": 21, "region": 1, "profile": 23},
    "France / EN50549_10_FRA": {"country": 22, "region": 1, "profile": 25},
    "Hungary / VDE-AR-N 4105": {"country": 24, "region": 1, "profile": 3},
    "Philippines / IEC61727(60hz)": {"country": 30, "region": 1, "profile": 30},
    "Vietnam / IEC61727(50hz)": {"country": 31, "region": 1, "profile": 29},
}

_COUNTRY_NAMES = {row["country"]: label.split(" / ", 1)[0] for label, row in GRID_PROFILES.items()}


def country_name(code: int | None) -> str | None:
    """Resolve an Anker country code to its catalogue name, or None if unknown."""
    if code is None:
        return None
    return _COUNTRY_NAMES.get(code)


def profile_info(
    profile_code: int | None, country_code: int | None = None
) -> tuple[str | None, str | None]:
    """Resolve a grid-profile code (and optional country code) to (profile, country)."""
    if profile_code is None:
        return None, None
    matches = [
        (label.split(" / ", 1)[1], label.split(" / ", 1)[0], row["country"])
        for label, row in GRID_PROFILES.items()
        if row["profile"] == profile_code
    ]
    if not matches:
        return None, None
    if country_code is not None:
        for profile, country, code in matches:
            if code == country_code:
                return profile, country
    if len(matches) == 1:
        return matches[0][0], matches[0][1]
    profile_names = {profile for profile, _, _ in matches}
    return (matches[0][0] if len(profile_names) == 1 else None), None
