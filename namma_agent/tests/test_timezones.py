"""Offline timezone conversion and automatic Toolsets discovery."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfoNotFoundError

import pytest

from namma_agent.core.tools import ToolRegistry
from namma_agent.tools import load_tools, timezones


@pytest.fixture
def registry():
    registry = ToolRegistry()
    timezones.register(registry)
    return registry


def test_fixed_conversion():
    registry = load_tools(ToolRegistry())
    result = registry.execute("convert_time", {
        "time": "2026-01-15T18:00:00",
        "from_zone": "IST",
        "to_zones": ["UTC", "PST"],
    })
    assert result.ok, result.error
    assert result.data["source"]["datetime"] == "2026-01-15T18:00:00+05:30"
    assert [item["datetime"] for item in result.data["conversions"]] == [
        "2026-01-15T12:30:00+00:00", "2026-01-15T04:30:00-08:00",
    ]
    assert "UTC: 2026-01-15T12:30:00+00:00" in result.content


def test_discovered_in_toolsets():
    registry = load_tools(ToolRegistry())
    tool = next(item for item in registry.detail() if item["name"] == "convert_time")
    assert tool["category"] == "timezones"
    assert tool["enabled"] and not tool["destructive"] and not tool["unavailable"]
    assert any(item["name"] == "convert_time" for item in registry.definitions())


@pytest.mark.parametrize("date,expected", [
    ("2026-01-15T18:00:00", "2026-01-15T04:30:00-08:00"),
    ("2026-07-15T18:00:00", "2026-07-15T05:30:00-07:00"),
])
def test_iana_daylight_saving(registry, date, expected):
    result = registry.execute("convert_time", {
        "time": date, "from_zone": "Asia/Kolkata", "to_zones": ["America/Los_Angeles"],
    })
    assert result.ok, result.error
    assert result.data["conversions"][0]["datetime"] == expected


def test_abbreviations_are_fixed_offsets(registry):
    result = registry.execute("convert_time", {
        "time": "2026-07-15T18:00:00", "from_zone": " ist ", "to_zones": ["pst", "CET"],
    })
    assert result.ok, result.error
    assert [item["datetime"] for item in result.data["conversions"]] == [
        "2026-07-15T04:30:00-08:00", "2026-07-15T13:30:00+01:00",
    ]


def test_explicit_offset_determines_instant_and_date_rollover(registry):
    result = registry.execute("convert_time", {
        "time": "2026-01-15T01:00:00+05:30", "from_zone": "UTC", "to_zones": ["PST"],
    })
    assert result.ok, result.error
    assert result.data["source"]["datetime"] == "2026-01-14T19:30:00+00:00"
    assert result.data["conversions"][0]["datetime"] == "2026-01-14T11:30:00-08:00"


@pytest.fixture
def frozen_clock(monkeypatch):
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 1, 15, 1, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(timezones, "datetime", FrozenDatetime)


@pytest.mark.parametrize("value", [None, "now"])
def test_current_time(registry, frozen_clock, value):
    args = {"from_zone": "America/Los_Angeles", "to_zones": ["UTC"]}
    if value is not None:
        args["time"] = value
    result = registry.execute("convert_time", args)
    assert result.ok, result.error
    assert result.data["source"]["datetime"] == "2026-01-14T17:00:00-08:00"
    assert result.data["conversions"][0]["datetime"] == "2026-01-15T01:00:00+00:00"


def test_time_only_uses_date_in_source_zone(registry, frozen_clock):
    result = registry.execute("convert_time", {
        "time": "18:00", "from_zone": "America/Los_Angeles", "to_zones": ["UTC"],
    })
    assert result.ok, result.error
    assert result.data["source"]["datetime"] == "2026-01-14T18:00:00-08:00"
    assert result.data["conversions"][0]["datetime"] == "2026-01-15T02:00:00+00:00"


@pytest.mark.parametrize("value,error", [
    ("2026-03-08T02:30:00", "does not exist"),
    ("2026-11-01T01:30:00", "ambiguous"),
])
def test_clock_change_requires_unambiguous_time(registry, value, error):
    result = registry.execute("convert_time", {
        "time": value, "from_zone": "America/New_York", "to_zones": ["UTC"],
    })
    assert not result.ok and error in result.error


@pytest.mark.parametrize("value,expected", [
    ("2026-11-01T01:30:00-04:00", "2026-11-01T05:30:00+00:00"),
    ("2026-11-01T01:30:00-05:00", "2026-11-01T06:30:00+00:00"),
    ("2026-03-08T07:30:00Z", "2026-03-08T07:30:00+00:00"),
])
def test_offsets_resolve_clock_changes(registry, value, expected):
    result = registry.execute("convert_time", {
        "time": value, "from_zone": "America/New_York", "to_zones": ["UTC"],
    })
    assert result.ok, result.error
    assert result.data["conversions"][0]["datetime"] == expected


@pytest.mark.parametrize("changes,error", [
    ({"from_zone": "Nowhere/Missing"}, "Unknown time zone"),
    ({"to_zones": ["Nowhere/Missing"]}, "Unknown time zone"),
    ({"from_zone": None}, "nonempty"),
    ({"from_zone": ""}, "nonempty"),
    ({"from_zone": 42}, "nonempty"),
    ({"to_zones": []}, "nonempty list"),
    ({"to_zones": "UTC"}, "nonempty list"),
    ({"to_zones": [None]}, "nonempty"),
    ({"time": 42}, "time must be"),
    ({"time": None}, "time must be"),
    ({"time": ""}, "Invalid time"),
    ({"time": "25:00"}, "Invalid time"),
    ({"time": "2026-02-30T12:00:00"}, "Invalid time"),
    ({"time": "18:00+01:00"}, "include the date"),
])
def test_invalid_input_returns_tool_error(registry, changes, error):
    args = {"time": "2026-01-15T18:00:00", "from_zone": "UTC", "to_zones": ["IST"]}
    result = registry.execute("convert_time", {**args, **changes})
    assert not result.ok and error in result.error


@pytest.mark.parametrize("source,destinations", [
    ("Asia/Kolkata", ["UTC"]), ("UTC", ["Asia/Kolkata"]),
])
def test_missing_timezone_database_has_install_hint(registry, monkeypatch, source, destinations):
    def missing_zone(name):
        raise ZoneInfoNotFoundError(name)

    monkeypatch.setattr(timezones, "ZoneInfo", missing_zone)
    result = registry.execute("convert_time", {
        "time": "2026-01-15T18:00:00", "from_zone": source, "to_zones": destinations,
    })
    assert not result.ok and "pip install tzdata" in result.error
