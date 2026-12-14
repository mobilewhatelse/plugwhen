"""Pause for some hours (0.11.0): Plugwhen switches nothing, gives back what it set itself and comes back by itself (pure Python).

For a party, guests who charge, a test. The pause ends at its time (or by hand) and never stays on by mistake: the end is stored,
so a restart in between goes on with the rest of the time. While it runs, Plugwhen behaves as in the mode *off* for the wallbox;
the chosen mode itself is not changed, planning and display go on.

With the quarter-hour peak guard installed, both pauses belong together (docs: KONZEPT_PAUSE_KOPPLUNG, section 3): each side keeps
its pause as (until, set_at, source) and shows the three values as the attributes `pause_until`, `pause_set_at`, `pause_source`
of its pause select. The one set last wins, the other follows by reading only (`follow`, the same in both integrations).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from .mischbetrieb import departure_written, flip_at
except ImportError:  # pragma: no cover
    from mischbetrieb import departure_written, flip_at

OPTIONS: dict[str, int] = {"off": 0, "1h": 1, "2h": 2, "4h": 4, "8h": 8, "24h": 24}   # hours; the longest is one day on purpose
SOURCES = ("hand", "partner")   # hand: entered here; partner: followed the other integration


def until_for(now: datetime, option: str) -> datetime | None:
    """The end of a pause of `option` from `now`, in real hours (review 05.12.2026, A4: on the nights the clocks change Python's
    wall-clock sum made 8 h a pause of 7 or 9 h, and 24 h one of 25 h, more than "at most one day"); in the zone of `now`."""
    hours = OPTIONS.get(option, 0)
    if not hours:
        return None
    if now.tzinfo is None:
        return now + timedelta(hours=hours)
    return (now.astimezone(timezone.utc) + timedelta(hours=hours)).astimezone(now.tzinfo)


def departure_at_risk(now: datetime, until: datetime | None, departure: datetime | None, need_kwh: float | None,
                      max_kw: float | None, min_kwh: float = 1.0, lead_min: int = 0) -> bool:
    """Does a pause until `until` reach over the latest start of the coming departure (review 01.12.2026, fund 4)? During the
    pause Plugwhen gives next trip back and the safety check rests, so the car may charge too little: then the user is told. The
    latest start: `need_kwh` at the full power `max_kw` before the departure, counted like the safety net (`flip_at`: with the
    start lead `lead_min` and the safety margin)."""
    if until is None or departure is None or not need_kwh or float(need_kwh) < min_kwh or not max_kw or float(max_kw) <= 0:
        return False
    if departure <= now:
        return False
    flip = flip_at(departure_written(departure, lead_min, now), float(need_kwh), float(max_kw))
    return flip is not None and flip <= until


def _parse(value: Any) -> datetime | None:
    """A time from the store or a partner's attribute: a datetime or an ISO text with a time zone, else None."""
    if isinstance(value, datetime):
        t = value
    elif isinstance(value, str):
        try:
            t = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    return t if t.tzinfo is not None else None   # without a time zone it cannot be compared with the other side


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


FUTURE_SKEW = timedelta(minutes=5)   # review 14.12.2026, K4: a partner's set_at further ahead than this is not followed


def follow(own: Any, partner: Any, now: datetime | None = None) -> tuple[datetime | None, datetime, str] | None:
    """The rule of the linked pause: the side set last wins, the other follows.

    `own` and `partner` are (until, set_at, source), each time a datetime, an ISO text or None (`partner` None = no partner or
    the link is off). Returns the pause to take over as (until, set_at, "partner"), or None to change nothing: the partner's
    set_at is not later than the own one (no echo), or a time is missing or not readable. The partner's set_at is taken over
    as it is (not a new one), so both are equal afterwards. Ending is followed the same way (until None).
    Review 14.12.2026, K4: the end is at most set_at + the longest option (one day), and with `now` a set_at more than
    FUTURE_SKEW ahead is not followed (else no own end, set at `now`, could ever be later and the pause could not be ended)."""
    try:
        p_until, p_set, _p_source = partner
        o_set = own[1] if own is not None else None
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    p_set = _parse(p_set)
    if p_set is None:
        return None
    if now is not None and p_set > now + FUTURE_SKEW:
        return None
    until = _parse(p_until)
    if p_until not in (None, "") and until is None:
        return None   # an end that cannot be read: rather nothing than a pause without an end
    o_set = _parse(o_set)
    if o_set is not None and p_set <= o_set:
        return None
    if until is not None:
        until = min(until, p_set + timedelta(hours=max(OPTIONS.values())))
    return until, p_set, "partner"


def _option_for(until: datetime | None, set_at: datetime | None) -> str:
    """The option closest to the length of a followed pause (the select must show one of its options)."""
    if until is None:
        return "off"
    hours = (until - set_at).total_seconds() / 3600.0 if set_at is not None else 0.0
    return min((k for k in OPTIONS if k != "off"), key=lambda k: abs(OPTIONS[k] - hours))


class Pause:
    def __init__(self, until: datetime | None = None, option: str = "off", set_at: datetime | None = None,
                 source: str | None = None) -> None:
        self.until = until
        self.option = option if until is not None and option in OPTIONS else "off"
        self.set_at = set_at
        self.source = source if source in SOURCES else None

    @classmethod
    def from_dict(cls, data: Any) -> "Pause":
        d = data if isinstance(data, dict) else {}
        return cls(_parse(d.get("until")), str(d.get("option") or "off"), _parse(d.get("set_at")), d.get("source"))

    def to_dict(self) -> dict[str, Any]:
        return {"until": _iso(self.until), "option": self.option, "set_at": _iso(self.set_at), "source": self.source}

    def attributes(self) -> dict[str, Any]:
        """The interface of the link: what the other integration reads from the pause select."""
        return {"pause_until": _iso(self.until), "pause_set_at": _iso(self.set_at), "pause_source": self.source}

    def state(self) -> tuple[datetime | None, datetime | None, str | None]:
        return self.until, self.set_at, self.source

    def start(self, now: datetime, option: str) -> None:
        self.until = until_for(now, option)
        self.option = option if self.until is not None else "off"
        self.set_at, self.source = now, "hand"

    def cancel(self, now: datetime) -> bool:
        """End it by hand (an entry as well: the partner follows it). True if a pause was running (or waiting to be announced)."""
        was = self.until is not None
        self.until, self.option = None, "off"
        self.set_at, self.source = now, "hand"
        return was

    def adopt(self, until: datetime | None, set_at: datetime, source: str) -> None:
        """Take over the result of `follow`."""
        self.until, self.set_at, self.source = until, set_at, source if source in SOURCES else None
        self.option = _option_for(until, set_at)

    def active(self, now: datetime) -> bool:
        return self.until is not None and now < self.until

    def remaining_min(self, now: datetime) -> int | None:
        if not self.active(now):
            return None
        return round((self.until - now).total_seconds() / 60.0)

    def expire(self, now: datetime) -> str | None:
        """'expired' once, when the time has passed (the caller writes it into the log, and announces it if entered here); then
        back to none. set_at and source stay: both sides end at the same time, and the other side must not follow back."""
        if self.until is not None and now >= self.until:
            self.until, self.option = None, "off"
            return "expired"
        return None
