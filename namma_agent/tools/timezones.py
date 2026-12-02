"""Offline time conversion using datetime and the IANA timezone database.

Abbreviations are fixed offsets: IST means India Standard Time, and PST means
UTC-08:00 even in summer. Use an IANA name for date-dependent daylight saving.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from namma_agent.core.tools import ToolRegistry, ToolResult

_OFFSETS = {
    "UTC": 0, "GMT": 0, "IST": 330,
    "PST": -480, "PDT": -420, "MST": -420, "MDT": -360,
    "CST": -360, "CDT": -300, "EST": -300, "EDT": -240,
    "CET": 60, "CEST": 120, "JST": 540,
}


def _zone(name: str) -> tzinfo:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Each time zone must be a nonempty IANA name or supported abbreviation.")
    name = name.strip()
    if name.upper() in _OFFSETS:
        return timezone(timedelta(minutes=_OFFSETS[name.upper()]), name.upper())
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        # A known zone distinguishes an unknown name from a missing database.
        try:
            ZoneInfo("UTC")
        except ZoneInfoNotFoundError:
            raise ValueError("Time-zone data is unavailable. Install it with: pip install tzdata") from None
        raise ValueError(f"Unknown time zone {name!r}. Use an IANA name such as Asia/Kolkata.") from None


def _source_time(value: str, zone: tzinfo) -> datetime:
    if not isinstance(value, str):
        raise ValueError("time must be 'now', HH:MM, or an ISO datetime.")
    value = value.strip()
    if value.lower() == "now":
        return datetime.now(zone)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            clock = time.fromisoformat(value)
        except ValueError:
            raise ValueError("Invalid time. Use 'now', HH:MM, or an ISO datetime.") from None
        if clock.tzinfo is not None:
            raise ValueError("For a time with a UTC offset, include the date in an ISO datetime.")
        parsed = datetime.combine(datetime.now(zone).date(), clock)
    if parsed.tzinfo is not None:
        # An explicit ISO offset identifies an instant; display it in from_zone.
        return parsed.astimezone(zone)
    localized = parsed.replace(tzinfo=zone, fold=0)
    roundtrip = localized.astimezone(timezone.utc).astimezone(zone)
    if roundtrip.replace(tzinfo=None) != parsed:
        raise ValueError("That local time does not exist because of a clock change. Choose another time.")
    if localized.utcoffset() != parsed.replace(tzinfo=zone, fold=1).utcoffset():
        raise ValueError("That local time is ambiguous because of a clock change. Supply an ISO datetime with a UTC offset.")
    return localized


def _entry(value: datetime) -> dict:
    return {"zone": getattr(value.tzinfo, "key", str(value.tzinfo)),
            "datetime": value.isoformat(), "abbreviation": value.tzname()}


def _convert_time(args: dict) -> ToolResult:
    try:
        source_zone = _zone(args.get("from_zone"))
        destinations = args.get("to_zones")
        if not isinstance(destinations, list) or not destinations:
            raise ValueError("to_zones must be a nonempty list of time zone names.")
        zones = [_zone(name) for name in destinations]
        source = _source_time(args.get("time", "now"), source_zone)
        conversions = [_entry(source.astimezone(zone)) for zone in zones]
    except (ValueError, OverflowError) as exc:
        return ToolResult(ok=False, content="", error=str(exc))
    data = {"source": _entry(source), "conversions": conversions}
    lines = [f"{item['zone']}: {item['datetime']} ({item['abbreviation']})"
             for item in [data["source"], *conversions]]
    return ToolResult(ok=True, content="\n".join(lines), data=data)


def register(registry: ToolRegistry) -> None:
    registry.register("convert_time", "Convert a time to one or more time zones, offline.", {
        "type": "object",
        "properties": {
            "time": {
                "type": "string", "default": "now",
                "description": ("'now', HH:MM (today in from_zone), or an ISO datetime. "
                                "An explicit UTC offset determines the instant; otherwise "
                                "the time is local to from_zone. Ambiguous times need an offset."),
            },
            "from_zone": {
                "type": "string",
                "description": ("IANA name, e.g. Asia/Kolkata or America/Los_Angeles, "
                                "for daylight-saving rules; or a fixed-offset abbreviation: "
                                "UTC, GMT, IST (India), PST/PDT, MST/MDT, CST/CDT (US), "
                                "EST/EDT, CET/CEST, JST."),
            },
            "to_zones": {
                "type": "array", "items": {"type": "string"}, "minItems": 1,
                "description": "Destination IANA names or fixed-offset abbreviations, as for from_zone.",
            },
        },
        "required": ["from_zone", "to_zones"],
    }, _convert_time)
