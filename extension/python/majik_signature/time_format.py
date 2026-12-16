"""Locale-aware relative date/time formatting for native UNO panels.

The extension intentionally uses Python's standard library here instead of adding a
third-party runtime dependency to LibreOffice's embedded Python environment.
"""

import locale
from datetime import date, datetime, timezone


def _parse_datetime(value):
    """Parse an ISO-8601 timestamp or date; naive values are treated as UTC."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith(("Z", "z")):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            return None
    else:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _uses_24_hour_clock():
    """Respect the active OS/LibreOffice time locale when it is available."""
    try:
        active_locale = locale.getlocale(locale.LC_TIME)[0]
        if not active_locale:
            return False
        time_pattern = locale.nl_langinfo(locale.T_FMT)
        return any(token in time_pattern for token in ("%H", "%k", "%R", "%T"))
    except (AttributeError, TypeError, ValueError):
        return False


def _format_absolute_datetime(value):
    """Format a localized absolute date/time suitable for a hover tooltip."""
    month = value.strftime("%B")
    day = str(value.day)
    year = value.strftime("%Y")
    if _uses_24_hour_clock():
        clock = value.strftime("%H:%M")
    else:
        hour = str(int(value.strftime("%I")))
        clock = "{}:{} {}".format(hour, value.strftime("%M"), value.strftime("%p"))
    return "{} {}, {} | {}".format(month, day, year, clock)


def _relative_label(delta_seconds):
    """Render a compact relative phrase from a signed seconds delta."""
    future = delta_seconds < 0
    seconds = abs(float(delta_seconds))

    if seconds < 60:
        return "in a few seconds" if future else "just now"

    if seconds < 60 * 60:
        amount = max(1, int(seconds // 60))
        unit = "min" if amount == 1 else "mins"
    elif seconds < 24 * 60 * 60:
        amount = max(1, int(seconds // (60 * 60)))
        unit = "hour" if amount == 1 else "hours"
    elif seconds < 7 * 24 * 60 * 60:
        amount = max(1, int(seconds // (24 * 60 * 60)))
        unit = "day" if amount == 1 else "days"
    elif seconds < 30 * 24 * 60 * 60:
        amount = max(1, int(seconds // (7 * 24 * 60 * 60)))
        unit = "week" if amount == 1 else "weeks"
    elif seconds < 365 * 24 * 60 * 60:
        amount = max(1, int(seconds // (30 * 24 * 60 * 60)))
        unit = "month" if amount == 1 else "months"
    else:
        amount = max(1, int(seconds // (365 * 24 * 60 * 60)))
        unit = "year" if amount == 1 else "years"

    phrase = "{} {}".format(amount, unit)
    return "in " + phrase if future else phrase + " ago"


def format_relative_datetime(value, now=None):
    """Return (relative label, localized absolute tooltip), or None for non-dates.

    Timestamps are converted to the machine's local timezone for display. Supplying
    an aware `now` value also supplies the display timezone, which keeps tests
    deterministic and is useful to callers that already have a locale-aware clock.
    """
    parsed = _parse_datetime(value)
    if parsed is None:
        return None

    if now is None:
        reference = datetime.now().astimezone()
        local_value = parsed.astimezone()
    else:
        reference = now
        if reference.tzinfo is None:
            reference = reference.astimezone()
        local_value = parsed.astimezone(reference.tzinfo)

    delta_seconds = (reference - local_value).total_seconds()
    return (
        _relative_label(delta_seconds),
        _format_absolute_datetime(local_value),
    )
