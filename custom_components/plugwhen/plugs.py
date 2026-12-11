"""Recorded plug-in times (pure Python, no Home Assistant imports).

Home Assistant keeps the history of a plug sensor only for a few days (recorder `purge_keep_days`, 10 by default) and
binary sensors have no long-term statistics. Plugwhen therefore writes the plug-in and unplug times down itself.
They make the potential calculator use the real parking windows instead of assuming "plugged in from arrival", and show
how the car is actually used (nobody plugs in every day).

The log is a list of `[in, out]` (ISO times, `out` None while plugged in). Unknown states (the sensor unavailable for a
moment, a restart) neither open nor close an interval.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

KEEP_DAYS = 400
MAX_ENTRIES = 1500
MIN_INTERVAL = timedelta(minutes=2)    # shorter on/off flickers are dropped
SHARE_WEEKS = 8                        # the plugged-in share per weekday and hour looks back this far
SHARE_MIN_DAYS = 14                    # with less recorded time nothing is said (None)


def _parse(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


class PlugLog:
    def __init__(self, data: list[list[str | None]] | None = None) -> None:
        self.items: list[list[str | None]] = [list(x) for x in (data or []) if isinstance(x, (list, tuple)) and len(x) == 2]

    @property
    def open(self) -> bool:
        return bool(self.items) and self.items[-1][1] is None

    def change(self, plugged: bool | None, t: datetime) -> bool:
        """Note a new state of the plug sensor. Returns True if the log changed (then it should be saved)."""
        if plugged is None:
            return False
        if plugged and not self.open:
            self.items.append([t.isoformat(), None])
            return True
        if not plugged and self.open:
            start = _parse(self.items[-1][0])
            if start is not None and t - start < MIN_INTERVAL:
                self.items.pop()           # a flicker, not a plug-in
            else:
                self.items[-1][1] = t.isoformat()
            return True
        return False

    def seed(self, states: list[tuple[datetime, bool | None]]) -> bool:
        """Fill an empty log once from the short recorder history (states in time order)."""
        if self.items:
            return False
        for t, on in states:
            self.change(on, t)
        return bool(self.items)

    def trim(self, now: datetime) -> None:
        cut = now - timedelta(days=KEEP_DAYS)
        self.items = [x for x in self.items if (_parse(x[1]) or now) >= cut][-MAX_ENTRIES:]

    def intervals(self) -> list[tuple[datetime, datetime | None]]:
        out = []
        for a, b in self.items:
            pa = _parse(a)
            if pa is not None:
                out.append((pa, _parse(b)))
        return out

    def first(self) -> datetime | None:
        iv = self.intervals()
        return iv[0][0] if iv else None

    def share_by_hour(self, now: datetime, weeks: int = SHARE_WEEKS, min_days: int = SHARE_MIN_DAYS) -> dict[tuple[int, int], float] | None:
        """How often the car was plugged in, per (weekday 0=Monday, hour): the share of that hour over the last `weeks` weeks
        (0..1). None while fewer than `min_days` days are recorded: then nothing is known about the habit.
        The sun can only be planned for hours in which the car is usually plugged in."""
        first = self.first()
        if first is None:
            return None
        start = max(first, now - timedelta(weeks=weeks))
        if (now - start).days < min_days:
            return None
        start = start.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        end = now.replace(minute=0, second=0, microsecond=0)
        plugged: dict[tuple[int, int], float] = {}
        total: dict[tuple[int, int], float] = {}
        t = start
        while t < end:
            total[(t.weekday(), t.hour)] = total.get((t.weekday(), t.hour), 0.0) + 1.0
            t += timedelta(hours=1)
        hour = timedelta(hours=1)
        for a, b_ in self.intervals():
            lo, hi = max(a, start), min(b_ or now, end)
            if hi <= lo:
                continue
            t = lo.replace(minute=0, second=0, microsecond=0)
            while t < hi:
                part = (min(hi, t + hour) - max(lo, t)).total_seconds() / 3600.0
                if part > 0:
                    plugged[(t.weekday(), t.hour)] = plugged.get((t.weekday(), t.hour), 0.0) + part
                t += hour
        return {k: min(1.0, plugged.get(k, 0.0) / n) for k, n in total.items() if n > 0}

    def summary(self, now: datetime, days: int = 28) -> dict[str, Any]:
        """How the car was plugged in over the last `days`: how many nights, the typical plug-in and unplug time."""
        since = now - timedelta(days=days)
        iv = [(a, b) for a, b in self.intervals() if (b or now) >= since]
        nights = set()      # a night counts if the car was plugged in at 02:00
        for a, b in iv:
            end = b or now
            d = a.date()
            while d <= end.date():
                night = datetime.combine(d, time(2), tzinfo=a.tzinfo)
                if a <= night <= end and night >= since:
                    nights.add(d)
                d += timedelta(days=1)
        ins = sorted(a.hour + a.minute / 60 for a, _ in iv)
        outs = sorted(b.hour + b.minute / 60 for _, b in iv if b is not None)
        first = self.first()
        covered = min(days, max(0, (now - first).days)) if first else 0

        def med(x: list[float]) -> str | None:
            if not x:
                return None
            m = x[len(x) // 2]
            return f"{int(m):02d}:{int(round((m - int(m)) * 60)) % 60:02d}"

        return {"days": covered, "plug_ins": len(iv), "nights_plugged": len(nights), "typical_plug_in": med(ins),
                "typical_unplug": med(outs), "plugged_now": self.open, "recorded_since": first.isoformat() if first else None}


# ---------- the minute the plug was pulled (0.11.0: the learned departure to the minute) ----------

PULL_KEEP_DAYS = 130                   # a little more than the history the departures are learned from (HISTORY_DAYS)
BACKFILL_DAYS = 14                     # read from the recorder after a start (it keeps about ten days, asked a little more)


def strict_pulls(states: list[tuple[datetime, str | None]]) -> list[datetime]:
    """The times the plug sensor went from "on" straight to "off" (states in time order). Not over an unknown state: on,
    unavailable, off is a restart or a dropout, not a departure. An "off" followed by "on" within MIN_INTERVAL is a flicker."""
    out: list[datetime] = []
    prev: str | None = None
    for t, s in states:
        s = s if s in ("on", "off") else None
        if s == "on" and out and prev == "off" and t - out[-1] < MIN_INTERVAL:
            out.pop()
        if prev == "on" and s == "off":
            out.append(t)
        prev = s
    return out


def backfill_pulls(states: list[tuple[datetime, str | None]], window_start: datetime) -> list[datetime]:
    """The pulls in the recorder history after a start: `strict_pulls`, and the oldest row if it is "off" with nothing known
    before it (the rows before were purged) as a candidate. Not the state the recorder gives for the start of the window (its
    time is the window start, no change). A candidate counts only where it fits the first trip of its day
    (history.departure_minute: from 30 min before the hour of the first odometer rise to the end of it), so an "off" of a car
    that stood unplugged is dropped there."""
    out = strict_pulls(states)
    if states:
        t, s = states[0]
        if s == "off" and abs((t - window_start).total_seconds()) > 1 and (not out or out[0] != t):
            out.insert(0, t)
    return out


class Pulls:
    """The plug pulls per local day as decimal hours to the minute (7.8 = 07:48), kept in the plug store.
    Only from the plug sensor (or evcc's plugged state): a departure time Plugwhen writes into a wallbox is never read back."""

    def __init__(self) -> None:
        self.days: dict[str, list[float]] = {}
        self.last: datetime | None = None    # the last pull noted while running (for a flicker)

    @staticmethod
    def _hour(t: datetime) -> float:
        return t.hour + t.minute / 60.0

    def add(self, t: datetime) -> bool:
        key, h = t.date().isoformat(), self._hour(t)
        lst = self.days.setdefault(key, [])
        self.last = t
        if any(abs(x - h) < 0.5 / 60 for x in lst):
            return False
        lst.append(h)
        lst.sort()
        return True

    def merge(self, times: list[datetime]) -> bool:
        changed = False
        for t in times:
            changed |= self.add(t)
        self.last = None
        return changed

    def replugged(self, t: datetime) -> bool:
        """Plugged in again at `t`: a pull less than MIN_INTERVAL before was a flicker and is dropped. True if one was."""
        last, self.last = self.last, None
        if last is None or not timedelta(0) <= t - last < MIN_INTERVAL:
            return False
        lst = self.days.get(last.date().isoformat(), [])
        h = self._hour(last)
        keep = [x for x in lst if abs(x - h) >= 0.5 / 60]
        if len(keep) == len(lst):
            return False
        if keep:
            self.days[last.date().isoformat()] = keep
        else:
            self.days.pop(last.date().isoformat(), None)
        return True

    def trim(self, now: datetime) -> None:
        cut = (now - timedelta(days=PULL_KEEP_DAYS)).date().isoformat()
        self.days = {k: v for k, v in self.days.items() if k >= cut and v}

    def by_day(self) -> dict[Any, list[float]]:
        out = {}
        for k, v in self.days.items():
            try:
                out[datetime.fromisoformat(k).date()] = list(v)
            except ValueError:
                continue
        return out

    def to_dict(self) -> dict[str, list[float]]:
        return {k: list(v) for k, v in sorted(self.days.items()) if v}

    @classmethod
    def from_dict(cls, data: Any) -> Pulls:
        p = cls()
        if not isinstance(data, dict):
            return p
        for k, v in data.items():
            try:
                datetime.fromisoformat(str(k))
            except ValueError:
                continue
            vals = sorted(float(x) for x in (v if isinstance(v, list) else []) if isinstance(x, (int, float)) and 0 <= x < 24)
            if vals:
                p.days[str(k)] = vals
        return p
