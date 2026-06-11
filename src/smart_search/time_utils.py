"""Time helpers. NL phrasing (e.g. '9 โมง', 'เช้า') is resolved by the host LLM; this module
just turns explicit Bangkok-local datetime/date strings into timezone-aware datetimes."""

from __future__ import annotations

from datetime import datetime

from .config import get_settings

_TZ = get_settings().tz

_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d",
)


def to_bangkok(value):
    """Parse a local datetime/date string (or datetime) into an Asia/Bangkok-aware datetime.

    Naive inputs are assumed to already be Bangkok local. Returns None for None.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).strip()
        dt = None
        for fmt in _FORMATS:
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            dt = datetime.fromisoformat(s)  # last resort; raises if unparseable
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_TZ)
    return dt
