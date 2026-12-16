from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta, tzinfo
from datetime import date as date_type
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import ValidationError

_TIME = re.compile(r"^(\d{1,2}):(\d{2})$")
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def load_timezone(name: str) -> tzinfo:
    if name in {"UTC", "Z", "Etc/UTC"}:
        return UTC
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        raise ValidationError(
            f"timezone {name!r} is not available. Use a valid IANA timezone name "
            "or install the tzdata package (pip install tzdata)."
        ) from None


def _parse_time(value: str) -> tuple[int, int]:
    match = _TIME.fullmatch(value.strip())
    if not match:
        raise ValidationError(f"invalid departure time {value!r} (expected HH:MM)")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValidationError(f"invalid departure time {value!r} (expected HH:MM)")
    return hour, minute


def _parse_date(value: str) -> date_type:
    match = _DATE.fullmatch(value.strip())
    if not match:
        raise ValidationError(f"invalid departure date {value!r} (expected YYYY-MM-DD)")
    try:
        return date_type(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        raise ValidationError(f"invalid departure date {value!r} (not a calendar date)") from None


def _localize(naive: datetime, zone: tzinfo) -> datetime:
    """Attach a zone, use fold=0 for ambiguous times, and reject gaps."""
    candidate = naive.replace(tzinfo=zone, fold=0)
    round_trip = candidate.astimezone(UTC).astimezone(zone)
    if round_trip.replace(tzinfo=None) != naive:
        raise ValidationError(
            f"local time {naive.isoformat(sep=' ')} does not exist in this timezone "
            "because of a daylight-saving transition"
        )
    return candidate


def resolve_departure(
    depart: str | None,
    date: str | None,
    timezone_name: str | None,
    *,
    now: datetime,
) -> datetime | None:
    """Resolve optional date/time fields to an aware future datetime.

    ``None`` means route from now. Ambiguous times use ``fold=0``. Nonexistent
    local times and explicitly past times raise :class:`ValidationError`.
    """
    if not depart and not date:
        return None
    if not timezone_name:
        raise ValidationError(
            "a timezone is required when --date or --depart is set; "
            "supply an IANA name such as America/Toronto"
        )
    zone = load_timezone(timezone_name)
    if now.tzinfo is None or now.tzinfo.utcoffset(now) is None:
        raise ValueError("internal clock must return a timezone-aware datetime")

    hour, minute = _parse_time(depart) if depart else (9, 0)
    if date:
        day = _parse_date(date)
        naive = datetime.combine(day, time(hour, minute))
        candidate = _localize(naive, zone)
        if candidate.astimezone(UTC) <= now.astimezone(UTC):
            raise ValidationError(
                f"departure {date} {hour:02d}:{minute:02d} is in the past; "
                "choose a future date/time or omit the date to route from now"
            )
        return candidate

    local_now = now.astimezone(zone)
    today_naive = datetime.combine(local_now.date(), time(hour, minute))
    candidate = _localize(today_naive, zone)
    if candidate <= local_now:
        tomorrow = local_now.date() + timedelta(days=1)
        candidate = _localize(datetime.combine(tomorrow, time(hour, minute)), zone)
    return candidate
