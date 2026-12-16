from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from rentroute.api.errors import ValidationError
from rentroute.api.schedule import resolve_departure

NOW = datetime(2026, 8, 18, 10, 0, tzinfo=UTC)


def test_rollover_and_date_defaults() -> None:
    future = resolve_departure("15:00", None, "UTC", now=NOW)
    assert (future.hour, future.day) == (15, 18)
    rolled = resolve_departure("9:00", None, "UTC", now=NOW)
    assert (rolled.hour, rolled.day) == (9, 19)
    equal_now = resolve_departure("10:00", None, "UTC", now=NOW)
    assert equal_now.day == 19


def test_explicit_date_and_past_validation() -> None:
    when = resolve_departure(None, "2026-08-20", "UTC", now=NOW)
    assert (when.day, when.hour, when.minute) == (20, 9, 0)
    with pytest.raises(ValidationError, match="past"):
        resolve_departure("09:00", "2026-08-18", "UTC", now=NOW)
    with pytest.raises(ValidationError, match="timezone"):
        resolve_departure("09:00", None, None, now=NOW)
    with pytest.raises(ValidationError):
        resolve_departure("25:00", None, "UTC", now=NOW)
    with pytest.raises(ValidationError):
        resolve_departure("09:00", "2026-02-30", "UTC", now=NOW)


def test_missing_timezone_data_is_actionable(monkeypatch: pytest.MonkeyPatch) -> None:
    from zoneinfo import ZoneInfoNotFoundError

    def missing(_name: str) -> None:
        raise ZoneInfoNotFoundError(_name)

    monkeypatch.setattr("rentroute.api.schedule.ZoneInfo", missing)
    with pytest.raises(ValidationError, match="tzdata"):
        resolve_departure("09:00", None, "America/Toronto", now=NOW)


def test_dst_ambiguous_and_nonexistent_policy() -> None:
    try:
        zone_available = resolve_departure("12:00", "2026-08-20", "America/New_York", now=NOW)
    except ValidationError:
        pytest.skip("system IANA timezone data is unavailable")
    assert zone_available is not None

    before_dst = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
    ambiguous = resolve_departure("01:30", "2026-11-01", "America/New_York", now=before_dst)
    assert ambiguous.fold == 0
    assert ambiguous.utcoffset() == timedelta(hours=-4)

    before_gap = datetime(2026, 3, 6, 12, 0, tzinfo=UTC)
    with pytest.raises(ValidationError, match="does not exist"):
        resolve_departure("02:30", "2026-03-08", "America/New_York", now=before_gap)
