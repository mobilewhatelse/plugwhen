"""Local charging and forecast log (pure Python, no Home Assistant imports).

Everything here stays in the user's Home Assistant (a Store of its own) and is **never sent**: no field goes into the anonymous
data, the feedback or the bug report. The bug report only says how many days the log covers ("Protokoll: 87 Tage"): clock
times of departures and charges tell when somebody leaves home. The log is kept for `KEEP_DAYS` days, in short rows.

* `Integrator`: time-weighted sums of powers. Every value holds until the next one, at most `MAX_STEP_S`; a longer gap (a
  restart, a sensor that was away) is not filled in but counted (`gap_s`).
* Sun share of charging: the surplus the car gets is the charging power of the wallbox minus the grid power (import
  positive). What the car takes beyond the import comes from the house's own production. With a PV sensor it is at most the
  PV power (a home battery that discharges into the car is not sun). The rest of the charging is grid. Without a grid power
  sensor there is no measurement ("keine Messung"), never a guess.
* `ChargeLog`: one row per charge (start, end, energy, mean and highest power, phases, mode, sun and grid, the departure it was
  for, and whether the wallbox decided the start itself in its own next-trip mode). A charge that runs across a restart stays
  one charge; one that ended while Home Assistant was down ends at its last sign of life. The safety check's "charge now" (and a
  charge that starts within END_GRACE_S of the end of the row before) continues that row (field 16.12.2026: no second row).
* `WindowLog`: per sun window of the plan (`horizon.sun_windows`) the forecast as it was before the window began against the
  surplus measured in it (and the PV, the house load). The planning uses only the house load in the day from it (the deduction
  from the solar forecast, `calibrate.day_load_from_windows`); forecast and surplus are for the display and the review.
* `DayLog`: per car and day the forecast (departure, km, need) in the evening before and early on the day, and what happened
  (unplugged at, the state of charge then, the target planned for that departure, odometer). Departures from before 0.10.2
  get no target afterwards: neither the DayLog nor the ChargeLog had the planned target, and guessing it would be worse.
* `trip_power`: the power a wallbox with its own next-trip mode plans with, learned from its own starts (median). Only shown
  next to Plugwhen's latest start; nothing is switched with it.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta
from statistics import median
from typing import Any, Callable

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from . import ladekurve
except ImportError:  # pragma: no cover
    import ladekurve  # type: ignore[no-redef]

VERSION = 1   # 0.11.0 adds the key "curve" per car (ladekurve.py) and stays version 1: 0.10.2 still reads the store (drops "curve")
KEEP_DAYS = 400               # like the device check of the peak guard (KEEP_DAYS = 400)
MAX_STEP_S = 900              # a power value holds at most 15 minutes; a longer silence is a gap, not a measurement
END_GRACE_S = 900             # a charge that pauses shorter than this goes on (the Wattpilot stops now and then to plan again)
CONTINUE_MAX_S = 3 * 3600     # the safety recharge continues the row before only if that ended at most this long before (the
                              # safety check starts three hours before a departure, sicherheit.LEAD_H)
UNPLUG_AT_END_S = 60          # B1 (review 15.12.2026): the plug went this soon after the charge stopped - unplugged during the charge
MIN_CHARGE_KW = 0.3           # below this the wallbox does not charge
MIN_CHARGE_KWH = 0.2          # shorter charges are not kept
SUN_FLOOR_KWH = 0.02          # a sun part below this is a measurement lag (the grid meter a second behind the wallbox), not sun
MAX_CHARGES = 2000            # per car, about five a day for 400 days
MAX_WINDOWS = 2000            # sun windows, about five a day
MIN_TRIP_CHARGES = 3          # charges in the wallbox's own next-trip mode before its power counts as learned
TRIP_KEEP = 12                # the latest ones count (the median of them)
MIN_TRIP_KW = 1.0
TRIP_FULL_SHARE = 0.95        # a start that needs (almost) full power was a start at once: it says nothing about the planning
EVENING_HOUR, MORNING_HOUR = 21, 3   # the forecast is noted at 21:00 the evening before and at 03:00 on the day
REPLUG_WINDOW = timedelta(minutes=30)   # N1 (0.10.3): plugged in again this soon after an unplugging: that was no departure
SHARED_SOC_RISE_PCT = 1.0     # N6 (0.10.3): at a plug sensor two cars share, a car was at the wallbox if its charge rose this much
                              # (the same threshold as wallboxes.SOC_RISE_PCT for the shared energy counter)
WEEK_DAYS, MONTH_DAYS = 7, 30

_SUMS = ("charge", "pv", "grid", "sun", "car_grid", "surplus", "house", "meas_s", "sur_s", "pv_s", "house_s", "gap_s", "span_s")


def _iso(t: datetime | None) -> str | None:
    return t.isoformat(timespec="minutes") if isinstance(t, datetime) else None


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _num(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _r(value: Any, digits: int = 2) -> float | None:
    x = _num(value)
    return None if x is None else round(x, digits)


def power_kw(value: Any, unit: str | None) -> float | None:
    """A power state in kW: W, kW or MW; an unknown unit (or none) is not used, a wrong guess would be worse than nothing."""
    x = _num(value)
    if x is None:
        return None
    u = (unit or "").strip().lower()
    if u == "w":
        return x / 1000.0
    if u == "kw":
        return x
    if u == "mw":
        return x * 1000.0
    return None


def car_split(charge_kw: float | None, grid_kw: float | None, pv_kw: float | None = None) -> tuple[float, float] | None:
    """(sun, grid) of the charging power. Sun = charging minus grid import, at least 0, at most the charging (and the PV)."""
    if charge_kw is None or grid_kw is None:
        return None
    c = max(0.0, charge_kw)
    sun = min(c, max(0.0, c - grid_kw))
    if pv_kw is not None:
        sun = min(sun, max(0.0, pv_kw))
    return sun, c - sun


def surplus_kw(charge_kw: float | None, grid_kw: float | None, pv_kw: float | None = None) -> float | None:
    """Surplus there is for a car: charging power minus grid power. Without charging it is the feed-in."""
    if charge_kw is None or grid_kw is None:
        return None
    s = max(0.0, max(0.0, charge_kw) - grid_kw)
    if pv_kw is not None:
        s = min(s, max(0.0, pv_kw))
    return s


class Integrator:
    """Sums in kWh (and seconds) since the first value: charging, PV, grid (net import), the car's sun and grid part, the surplus,
    the house load (PV + grid - charging, with a home battery included). `last` = [iso time, charge, pv, grid]."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        d = data if isinstance(data, dict) else {}
        sums = d.get("sums") if isinstance(d.get("sums"), dict) else {}
        self.s: dict[str, float] = {k: _num(sums.get(k)) or 0.0 for k in _SUMS}
        last = d.get("last")
        self.last: list | None = list(last) if isinstance(last, (list, tuple)) and len(last) == 4 and _parse(last[0]) else None

    def to_dict(self) -> dict[str, Any]:
        return {"sums": {k: round(v, 4) for k, v in self.s.items() if v}, "last": self.last}

    def add(self, t: datetime, charge_kw: float | None, pv_kw: float | None, grid_kw: float | None) -> None:
        if self.last is not None:
            t0 = _parse(self.last[0])
            dt = (t - t0).total_seconds() if t0 is not None else 0.0
            if dt < 0:   # an older value (out of order): ignored, the newer one stays
                return
            if dt > MAX_STEP_S:
                self.s["gap_s"] += dt
            elif dt > 0:
                self._step(dt, *(_num(x) for x in self.last[1:4]))
        self.last = [t.isoformat(), _num(charge_kw), _num(pv_kw), _num(grid_kw)]

    def _step(self, dt: float, c: float | None, p: float | None, g: float | None) -> None:
        h = dt / 3600.0
        s = self.s
        s["span_s"] += dt
        if c is not None:
            s["charge"] += max(0.0, c) * h
        if p is not None:
            s["pv"] += max(0.0, p) * h
            s["pv_s"] += dt
        if g is not None:
            s["grid"] += g * h
        split = car_split(c, g, p)
        if split is not None:
            s["sun"] += split[0] * h
            s["car_grid"] += split[1] * h
            s["meas_s"] += dt
        sur = surplus_kw(c, g, p)
        if sur is not None:
            s["surplus"] += sur * h
            s["sur_s"] += dt
        if c is not None and p is not None and g is not None:
            s["house"] += max(0.0, max(0.0, p) + g - max(0.0, c)) * h
            s["house_s"] += dt


def next_time(after: datetime, text: Any) -> datetime | None:
    """The next time of day `text` ("12:00" or "12:00:00", the state of a time entity) after `after`."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*", str(text or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    t = datetime.combine(after.date(), time(int(m.group(1)), int(m.group(2))), tzinfo=after.tzinfo)
    return t if t > after else t + timedelta(days=1)


def _old(day: Any, now: datetime) -> bool:
    d = day if isinstance(day, date) else (_parse(day).date() if _parse(day) else None)
    return d is None or d < now.date() - timedelta(days=KEEP_DAYS)


class ChargeLog:
    """The charges of one car. `open` is the running charge (kept in the store: a restart in the middle goes on)."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        d = data if isinstance(data, dict) else {}
        self.rows: list[dict[str, Any]] = [r for r in d.get("rows") or [] if isinstance(r, dict) and _parse(r.get("s"))]
        self.open: dict[str, Any] | None = d.get("open") if isinstance(d.get("open"), dict) and _parse(d["open"].get("s")) else None
        self.last_end: dict[str, Any] | None = None   # how the charge that closed last ended (not stored, see finish)
        self.merged = False   # the charge that closed last continued the row before (no row, no message of its own)

    def to_dict(self) -> dict[str, Any]:
        return {"rows": self.rows, "open": self.open}

    def step(self, t: datetime, active: bool, charge_kw: float | None, pv_kw: float | None, grid_kw: float | None,
             counter_kwh: float | None = None, info: Callable[[], dict[str, Any]] | dict[str, Any] | None = None,
             phases: int | None = None, soc: Any = None, shared: bool = False, plugged: bool | None = None,
             target: Any = None, end_soc: Any = "same", cont: bool = False) -> dict[str, Any] | None:
        """One sample. `active`: the wallbox charges now. `info` (a dict or a function giving one) is read once, at the start of
        a charge: departure, need, mode, the wallbox's own next-trip settings. Returns the row of a charge that just ended.

        0.10.3 (review): `shared` = the car's plug sensor is also another car's (both read "plugged in", so both look active).
        Then `soc` (this car's state of charge) is noted while the charge runs (lowest and highest value, the grace time after
        it included), and the charge becomes a row only if it rose by at least SHARED_SOC_RISE_PCT: otherwise the other car was
        at the wallbox and this car gets no row (no sun share, no learned start power from someone else's charge).

        B1 (review 15.12.2026): `plugged`, `soc` and `target` (the target of the need now) describe how the charge ends. While it
        runs the state of charge and the target are noted ("ee"), the first sample without charging ("st") and the first one
        unplugged ("up"); the row closes END_GRACE_S later, when the car may be gone and the need already the next departure's.
        `last_end` (set by finish) tells the state when the charge ended: unplugged within UNPLUG_AT_END_S of the stop or not.
        `end_soc` (default: `soc`) is the state of charge for that, e.g. None while the car's value is too old.

        Field 16.12.2026: `cont` = the safety check's "charge now" runs. A charge that starts then (within CONTINUE_MAX_S of the
        end of the row before), or any charge that starts within END_GRACE_S of it, continues that row: when it ends the energy
        is added and the end moved, `merged` is True and the row before is returned (no second "charge done")."""
        o = self.open
        counter = _num(counter_kwh)
        if o is None:
            if not active:
                return None
            integ = Integrator()
            integ.add(t, charge_kw, pv_kw, grid_kw)
            extra = info() if callable(info) else (info or {})
            self.open = {"s": t.isoformat(), "la": t.isoformat(), "e0": counter, "e1": counter, "mx": max(0.0, _num(charge_kw) or 0.0),
                         "ph": phases, "info": {k: v for k, v in (extra or {}).items() if v is not None}, "int": integ.to_dict()}
            before = self._continues(t, cont)
            if before is not None:
                self.open["cont"] = before
            self._soc_seen(self.open, soc, shared)
            self._end_seen(self.open, t, True, plugged, soc if end_soc == "same" else end_soc, target)
            return None
        self._soc_seen(o, soc, shared)
        self._end_seen(o, t, active, plugged, soc if end_soc == "same" else end_soc, target)
        integ = Integrator(o.get("int"))
        t0 = _parse(integ.last[0]) if integ.last else None
        # a long silence that ends while the wallbox does not charge is the end (or a pause) of the charge, not a measuring gap
        if active or t0 is None or (t - t0).total_seconds() <= MAX_STEP_S:
            integ.add(t, charge_kw, pv_kw, grid_kw)
            o["int"] = integ.to_dict()
        if counter is not None:
            if o.get("e0") is None or counter < float(o["e0"]):   # first value, or the counter was reset: start counting here
                o["e0"] = counter
            o["e1"] = counter
        if active:
            o["la"] = t.isoformat()
            o["mx"] = max(float(o.get("mx") or 0.0), _num(charge_kw) or 0.0)
            if phases:
                o["ph"] = max(int(o.get("ph") or 0), int(phases))
            return None
        last = _parse(o.get("la")) or t
        if (t - last).total_seconds() < END_GRACE_S:
            return None
        return self.finish()

    def _continues(self, t: datetime, cont: bool) -> str | None:
        """The start ("s") of the row a charge starting at `t` continues, or None (field 16.12.2026)."""
        if not self.rows:
            return None
        last = self.rows[-1]
        end = _parse(last.get("e"))
        if end is None or not last.get("s"):
            return None
        try:
            gap = (t - end).total_seconds()
        except TypeError:   # one with and one without a time zone: a row of its own
            return None
        if gap < 0:
            return None
        if gap < END_GRACE_S or (cont and gap <= CONTINUE_MAX_S):
            return str(last["s"])
        return None

    @staticmethod
    def _merge(prev: dict[str, Any], row: dict[str, Any]) -> None:
        """Add the charge `row` to the row before it (`prev`, changed in place): energy, end, mean power over both charging
        times, highest power and phases, sun and grid, gaps; info of the first charge stays, "cont" counts the continuations."""
        k1, k2 = _num(prev.get("kwh")) or 0.0, _num(row.get("kwh")) or 0.0
        kwh = k1 + k2
        h = sum(k / a for k, a in ((k1, _num(prev.get("avg_kw"))), (k2, _num(row.get("avg_kw")))) if k and a)
        prev["kwh"] = _r(kwh, 1)
        prev["e"] = row.get("e") or prev.get("e")
        if h > 0:
            prev["avg_kw"] = _r(kwh / h, 1)
        mx = max(_num(prev.get("max_kw")) or 0.0, _num(row.get("max_kw")) or 0.0)
        if mx:
            prev["max_kw"] = _r(mx, 1)
        ph = max(int(prev.get("ph") or 0), int(row.get("ph") or 0))
        if ph:
            prev["ph"] = ph
        parts = [x for x in (prev, row) if x.get("sun_kwh") is not None and x.get("grid_kwh") is not None]
        if parts and kwh > 0:
            sun = sum(_num(x.get("sun_kwh")) or 0.0 for x in parts)
            grid = sum(_num(x.get("grid_kwh")) or 0.0 for x in parts)
            meas = sum((_num(x.get("kwh")) or 0.0) * (_num(x.get("meas_pct")) or 0.0) / 100.0 for x in parts)
            prev.update(sun_kwh=_r(sun, 2), grid_kwh=_r(grid, 2),
                        sun_pct=round(sun / (sun + grid) * 100.0) if sun + grid >= 0.05 else 0,
                        meas_pct=min(100, round(meas / kwh * 100.0)))
        gap = (_num(prev.get("gap_min")) or 0.0) + (_num(row.get("gap_min")) or 0.0)
        if gap:
            prev["gap_min"] = round(gap)
        prev["cont"] = int(prev.get("cont") or 0) + 1

    @staticmethod
    def _end_seen(o: dict[str, Any], t: datetime, active: bool, plugged: bool | None, soc: Any, target: Any) -> None:
        """B1: the state when the charge ends. Charging: the state of charge and the target of this charge, a pause forgotten.
        Not charging: the first such sample is the stop (the state of charge then, the target stays the charge's); the first
        unplugged one is noted. Never raises (a broken entry only means nothing is known)."""
        try:
            ee = o.get("ee") if isinstance(o.get("ee"), dict) else {}
            q = _num(soc)
            if active:
                tgt = _num(target)
                ee = {"q": q if q is not None else ee.get("q"), "tg": tgt if tgt is not None else ee.get("tg")}
                o["ee"] = ee
                o.pop("st", None)
                o.pop("up", None)
                return
            if not o.get("ee"):
                return   # a running charge from before (0.10.2) or a broken one: nothing known about its end
            if "st" not in o:
                o["st"] = t.isoformat()
                if q is not None:
                    ee["q"] = q
                    o["ee"] = ee
            if plugged is False and "up" not in o:
                o["up"] = t.isoformat()
        except (TypeError, ValueError, AttributeError):
            o.pop("ee", None)

    def _end_state(self, o: dict[str, Any]) -> dict[str, Any]:
        ee = o.get("ee") if isinstance(o.get("ee"), dict) else {}
        st, up, la = _parse(o.get("st")), _parse(o.get("up")), _parse(o.get("la"))
        unplugged = False
        try:
            if ee and st is not None and up is not None and la is not None and (st - la).total_seconds() <= MAX_STEP_S:
                unplugged = 0 <= (up - st).total_seconds() <= UNPLUG_AT_END_S
        except TypeError:   # one with and one without a time zone: nothing known
            unplugged = False
        return {"unplugged": unplugged, "soc": _num(ee.get("q")), "target": _num(ee.get("tg"))}

    @staticmethod
    def _soc_seen(o: dict[str, Any], soc: Any, shared: bool) -> None:
        """0.10.3: at a shared plug sensor the lowest state of charge so far ("q0") and the largest rise above it ("qu"): a real
        rise, a fall (the car driving meanwhile, a sensor jump down) is none."""
        if not shared:
            return
        o["sh"] = True
        s = _num(soc)
        if s is None:
            return
        lo = _num(o.get("q0"))
        lo = s if lo is None else min(lo, s)
        o["q0"] = lo
        o["qu"] = max(_num(o.get("qu")) or 0.0, s - lo)

    def finish(self) -> dict[str, Any] | None:
        """End the running charge at its last sign of life; the row (or None for a charge too small to keep, or at a shared plug
        sensor for a charge in which this car's state of charge did not rise: the other car's)."""
        o, self.open = self.open, None
        self.last_end = None
        self.merged = False
        if o is None:
            return None
        self.last_end = self._end_state(o)
        if o.get("sh") and (_num(o.get("qu")) or 0.0) < SHARED_SOC_RISE_PCT - 1e-9:
            return None
        s = Integrator(o.get("int")).s
        start, end = _parse(o.get("s")), _parse(o.get("la"))
        if start is None:   # a broken running charge: dropped, it must never stop the log (review 27.11.2026)
            return None
        try:
            seconds = (end - start).total_seconds() if end is not None else 0.0
        except TypeError:   # one with and one without a time zone: ends at its start
            end, seconds = None, 0.0
        end = end or start
        hours = max(seconds / 3600.0, 1.0 / 60.0)
        e0, e1 = _num(o.get("e0")), _num(o.get("e1"))
        by_counter = e1 - e0 if e0 is not None and e1 is not None and e1 > e0 else None
        kwh = by_counter if by_counter is not None else s["charge"]
        if kwh < MIN_CHARGE_KWH:
            return None
        row: dict[str, Any] = {"s": _iso(start), "e": _iso(end), "kwh": _r(kwh, 1), "avg_kw": _r(kwh / hours, 1),
                               "max_kw": _r(o.get("mx"), 1) or None, "ph": o.get("ph") or None}
        measured = s["sun"] + s["car_grid"]
        if measured >= 0.05:
            share = s["sun"] / measured if s["sun"] >= SUN_FLOOR_KWH else 0.0   # a trace in the dark is no sun (field case 01.12.2026)
            row.update(sun_kwh=_r(kwh * share, 2), grid_kwh=_r(kwh * (1.0 - share), 2), sun_pct=round(share * 100.0),
                       meas_pct=min(100, round(measured / kwh * 100.0)))
        if s["gap_s"] >= 60:
            row["gap_min"] = round(s["gap_s"] / 60.0)
        row.update(o.get("info") or {})
        row = {k: v for k, v in row.items() if v is not None}
        if o.get("cont") and self.rows and self.rows[-1].get("s") == o.get("cont"):   # field 16.12.2026: the row before goes on
            self._merge(self.rows[-1], row)
            self.merged = True
            return self.rows[-1]
        self.rows.append(row)
        return self.rows[-1]

    def trim(self, now: datetime) -> None:
        self.rows = [r for r in self.rows if not _old(r.get("s"), now)][-MAX_CHARGES:]


def summary(rows: list[dict[str, Any]], now: datetime, days: int) -> dict[str, Any]:
    """Charges of the last `days` days: energy, sun and grid (of the measured ones), the sun share in percent."""
    since = now - timedelta(days=days)
    out = {"days": days, "charges": 0, "kwh": 0.0, "measured": 0, "sun_kwh": 0.0, "grid_kwh": 0.0, "sun_pct": None}
    for r in rows:
        s = _parse(r.get("s"))
        if s is None or s < since:
            continue
        out["charges"] += 1
        out["kwh"] += _num(r.get("kwh")) or 0.0
        if r.get("sun_pct") is not None:
            out["measured"] += 1
            out["sun_kwh"] += _num(r.get("sun_kwh")) or 0.0
            out["grid_kwh"] += _num(r.get("grid_kwh")) or 0.0
    both = out["sun_kwh"] + out["grid_kwh"]
    if out["measured"] and both >= 0.05:
        out["sun_pct"] = round(out["sun_kwh"] / both * 100.0)
    for k in ("kwh", "sun_kwh", "grid_kwh"):
        out[k] = round(out[k], 1)
    return out


def sun_share(rows: list[dict[str, Any]], now: datetime, can_measure: bool) -> dict[str, Any]:
    """What the sensor 'Sun share charging' shows: status (ok, no_measurement, no_data), the last measured charge, week, month."""
    last = next((r for r in reversed(rows) if r.get("sun_pct") is not None), None)
    week, month = summary(rows, now, WEEK_DAYS), summary(rows, now, MONTH_DAYS)
    if last is not None:
        status = "ok"
    elif rows or not can_measure:
        status = "no_measurement"
    else:
        status = "no_data"
    return {"status": status, "can_measure": can_measure, "charges": len(rows),
            "last": {k: last.get(k) for k in ("s", "e", "kwh", "sun_kwh", "grid_kwh", "sun_pct")} if last else None,
            "week": week, "month": month}


def trip_power(rows: list[dict[str, Any]], max_kw: float) -> dict[str, Any]:
    """The power a wallbox with its own next-trip mode plans with: per charge in that mode its energy setting divided by the time
    from its start to its departure setting. A start at (almost) full power was a start at once and is left out. Median of the
    latest `TRIP_KEEP`; `kw` None below `MIN_TRIP_CHARGES` (then everything stays as it was)."""
    vals: list[float] = []
    for r in rows:
        if not r.get("trip"):
            continue
        s, d, e = _parse(r.get("s")), _parse(r.get("trip_dep")), _num(r.get("trip_kwh"))
        if s is None or d is None or not e:
            continue
        h = (d - s).total_seconds() / 3600.0
        if not 0.25 <= h <= 24.0:
            continue
        kw = e / h
        if kw < MIN_TRIP_KW or kw > TRIP_FULL_SHARE * max(0.1, max_kw):
            continue
        vals.append(kw)
    vals = vals[-TRIP_KEEP:]
    kw = round(median(vals), 1) if len(vals) >= MIN_TRIP_CHARGES else None
    return {"kw": kw, "charges": len(vals), "needed": MIN_TRIP_CHARGES}


def expected_start(departure: Any, need_kwh: Any, kw: float | None) -> datetime | None:
    """When the wallbox will start by itself: its departure minus the energy at its own planning power."""
    dep, need = _parse(departure), _num(need_kwh)
    if dep is None or not need or need <= 0 or not kw or kw <= 0:
        return None
    return dep - timedelta(hours=need / kw)


class WindowLog:
    """Sun windows of the plan: the forecast before the window began, the measured surplus in it. `pending` = coming windows (the
    newest forecast), `active` = windows running now (kept in the store: a restart goes on)."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        d = data if isinstance(data, dict) else {}
        self.rows: list[dict[str, Any]] = [r for r in d.get("rows") or [] if isinstance(r, dict) and r.get("f")]
        self.pending: dict[str, dict[str, Any]] = {k: v for k, v in (d.get("pending") or {}).items() if isinstance(v, dict)}
        self.active: dict[str, dict[str, Any]] = {k: v for k, v in (d.get("active") or {}).items()
                                                  if isinstance(v, dict) and isinstance(v.get("info"), dict)}

    def to_dict(self) -> dict[str, Any]:
        return {"rows": self.rows, "pending": self.pending, "active": self.active}

    def step(self, t: datetime, windows: list[dict[str, Any]] | None, charge_kw: float | None, pv_kw: float | None,
             grid_kw: float | None, forecast: Callable[[datetime, datetime], float | None] | None = None,
             extra: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """One sample with the plan's current sun windows. `forecast(from, to)`: the raw PV forecast in kWh (before the factor and
        the deduction). `windows` None = only measure (a power sensor changed), the forecast is not looked at. Returns the rows of
        the windows that ended."""
        if windows is not None:
            self._note(t, windows, forecast, extra)
        return self._measure(t, charge_kw, pv_kw, grid_kw)

    def _note(self, t: datetime, windows: list[dict[str, Any]], forecast: Callable[[datetime, datetime], float | None] | None,
              extra: dict[str, Any] | None) -> None:
        seen = set()
        for w in windows:
            a, b = _parse((w or {}).get("from")), _parse((w or {}).get("to"))
            if a is None or b is None or b <= a:
                continue
            key = f"{_iso(a)}|{_iso(b)}"
            seen.add(key)
            if a > t and key not in self.active:   # the newest forecast before the window begins counts
                info = {"f": _iso(a), "t": _iso(b), "plan": _r(w.get("sun_kwh"), 1), "purpose": w.get("purpose")}
                if forecast is not None:
                    try:
                        info["fc"] = _r(forecast(a, b), 1)
                    except Exception:  # noqa: BLE001 - only for the log
                        info["fc"] = None
                info.update(extra or {})
                self.pending[key] = {k: v for k, v in info.items() if v is not None}
        for key in [k for k in self.pending if k not in seen]:   # the forecast moved: that window will not come
            del self.pending[key]

    def _measure(self, t: datetime, charge_kw: float | None, pv_kw: float | None, grid_kw: float | None) -> list[dict[str, Any]]:
        started = set()
        for key, info in list(self.pending.items()):
            a, b = _parse(info["f"]), _parse(info["t"])
            if a is None or b is None or a > t:
                continue
            del self.pending[key]
            if t >= b:   # missed (Home Assistant was down the whole window)
                continue
            integ = Integrator()
            lag = (t - a).total_seconds()
            if lag <= MAX_STEP_S:
                integ.last = [a.isoformat(), _num(charge_kw), _num(pv_kw), _num(grid_kw)]   # the values of now count from the start
            else:
                integ.s["gap_s"] += lag
            integ.add(t, charge_kw, pv_kw, grid_kw)
            self.active[key] = {"info": info, "int": integ.to_dict()}
            started.add(key)
        done: list[dict[str, Any]] = []
        for key, rec in list(self.active.items()):
            if key in started:
                continue
            b = _parse(rec["info"].get("t"))
            integ = Integrator(rec.get("int"))
            if b is None:
                del self.active[key]
                continue
            integ.add(min(t, b), charge_kw, pv_kw, grid_kw)
            if t >= b:
                done.append(self._finish(rec["info"], integ))
                del self.active[key]
            else:
                rec["int"] = integ.to_dict()
        return done

    def _finish(self, info: dict[str, Any], integ: Integrator) -> dict[str, Any]:
        s = integ.s
        a, b = _parse(info["f"]), _parse(info["t"])
        span = max(1.0, (b - a).total_seconds())
        row = dict(info)
        row["d"] = a.date().isoformat()
        cov = min(1.0, s["sur_s"] / span)
        if s["sur_s"] > 0:
            ist = s["surplus"] * span / s["sur_s"] if cov >= 0.5 else s["surplus"]   # a short gap is filled with the mean
            row["ist"] = _r(ist, 2)
            plan = _num(info.get("plan"))
            if plan and plan >= 0.1:
                row["ratio"] = _r(ist / plan, 2)
        if s["pv_s"] > 0:
            row["pv"] = _r(s["pv"], 2)
        if s["house_s"] > 0:
            row["house"] = _r(s["house"], 2)
            row["house_kw"] = _r(s["house"] / (s["house_s"] / 3600.0), 2)
            row["hcov"] = _r(min(1.0, s["house_s"] / span), 2)   # how much of the window the house load rests on
        row["cov"] = _r(cov, 2)
        self.rows.append({k: v for k, v in row.items() if v is not None})
        return self.rows[-1]

    def trim(self, now: datetime) -> None:
        self.rows = [r for r in self.rows if not _old(r.get("d"), now)][-MAX_WINDOWS:]


class DayLog:
    """Per car and day: the forecast in the evening before ("ev", 21:00) and early on the day ("mo", 03:00) - departure,
    source, km, need - and what happened: unplugged at ("out", first time after 03:00; 0.10.3: a later one of the same day if the
    car was plugged in again within REPLUG_WINDOW), state of charge then ("soc"), the
    planned target of that departure ("tgt", only when a charge was needed), odometer. `pend` = the target noted while plugged in
    ("tgt") and the departure it is for ("dep", ISO time; missing in an early 0.10.2 store)."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        d = data if isinstance(data, dict) else {}
        self.rows: dict[str, dict[str, Any]] = {str(k): v for k, v in (d.get("rows") or {}).items() if isinstance(v, dict)}
        self._plugged: bool | None = None   # only in memory: after a restart the next change counts
        # N1 (0.10.3), only in memory: when today's departure was written, and whether the car came back to the plug within
        # REPLUG_WINDOW (the car was only moved): then the next unplugging of the same day is the departure and overwrites it
        self._out_at: datetime | None = None
        self._redo: str | None = None
        # N6 (0.10.3), only in memory: lowest and highest state of charge read while plugged in (a plug sensor two cars share)
        self._soc_lo: float | None = None
        self._soc_hi: float | None = None
        # the planned target of the coming departure, noted while plugged in (kept in the store: a restart in between keeps it)
        pend = d.get("pend")
        self.pend: dict[str, Any] = dict(pend) if isinstance(pend, dict) and _num(pend.get("tgt")) is not None else {}

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"rows": self.rows}
        if self.pend:
            out["pend"] = self.pend
        return out

    def _pend_passed(self, now: datetime) -> bool:
        """The departure the noted target belongs to ("dep", 0.10.2) is over: from then on the plan for the next departure must
        not overwrite it until the unplugging. A "pend" without (or with a broken) "dep" (an early 0.10.2 store) never is."""
        dep = self.pend.get("dep")
        if not isinstance(dep, str):
            return False
        try:
            when = datetime.fromisoformat(dep)
        except ValueError:
            return False
        try:
            return when <= now
        except TypeError:   # naive against aware: treat as unknown
            return False

    def _note_target(self, now: datetime, target_soc: Any, need_kwh: Any, departure: datetime | None = None) -> bool:
        """While plugged in: the target the plan charges to, but only when a charge is needed (a departure without a need has no
        planned target and does not count). Once charged the need is 0 and the noted target stays; once its departure is over
        the target of the next departure does not replace it."""
        tgt, need = _r(target_soc, 1), _num(need_kwh)
        if tgt is None or need is None or need < MIN_CHARGE_KWH or not 0 < tgt <= 100:
            return False
        if self._pend_passed(now):
            return False
        new: dict[str, Any] = {"tgt": tgt}
        if isinstance(departure, datetime):
            new["dep"] = departure.isoformat(timespec="minutes")
        if self.pend == new:
            return False
        self.pend = new
        return True

    def forecast(self, now: datetime, departure: datetime | None, source: str | None, km: Any, need_kwh: Any,
                 sun_kwh: Any = None) -> bool:
        if departure is None or departure <= now:
            return False
        day = departure.date()
        key = day.isoformat()
        snap = {k: v for k, v in {"dep": departure.strftime("%H:%M"), "src": source, "km": _r(km, 0), "kwh": _r(need_kwh, 1),
                                  "sun": _r(sun_kwh, 1)}.items() if v is not None}
        evening = (now.date() == day - timedelta(days=1) and now.hour >= EVENING_HOUR) or (now.date() == day and now.hour < MORNING_HOUR)
        slot = "ev" if evening else ("mo" if now.date() == day else None)
        row = self.rows.get(key) or {}
        if slot is None or slot in row:
            return False
        row[slot] = snap
        self.rows[key] = row
        return True

    def _soc_seen(self, soc: Any) -> None:
        s = _num(soc)
        if s is None:
            return
        self._soc_lo = s if self._soc_lo is None else min(self._soc_lo, s)
        self._soc_hi = s if self._soc_hi is None else max(self._soc_hi, s)

    def _was_charged(self) -> bool:
        """N6: did the state of charge of this car rise while it was plugged in (at least SHARED_SOC_RISE_PCT)?"""
        return self._soc_lo is not None and self._soc_hi is not None and self._soc_hi - self._soc_lo >= SHARED_SOC_RISE_PCT - 1e-9

    def actual(self, now: datetime, plugged: bool | None, odometer_km: Any, soc: Any, target_soc: Any = None,
               need_kwh: Any = None, departure: datetime | None = None, shared_plug: bool = False) -> bool:
        """`target_soc`/`need_kwh`/`departure`: the plan of now (target, the energy still to charge, the departure it is for);
        noted only while plugged in. The
        unplugging (the first one after 03:00) writes the state of charge then ("soc", only when it can be read) and the target
        noted before ("tgt", 0.10.2): the departure for "target reached at departure" (readiness.departure_target).

        N1 (0.10.3): plugged in again within REPLUG_WINDOW after that unplugging (the car was only moved, e.g. at 05:00), the
        next unplugging of the same day overwrites "out", "soc" and "tgt": the earlier one was no departure. A target noted
        in between wins, else the earlier one stays (same departure); a state of charge that cannot be read then is left out.

        N6 (0.10.3): `shared_plug` = the plug sensor is also another car's (it says "plugged in" for both). Then the unplugging
        is this car's departure only if its own state of charge rose while it was plugged in (at least SHARED_SOC_RISE_PCT,
        the value read at the unplugging counts too); otherwise the car was not at the wallbox and gets no departure at all."""
        key = now.date().isoformat()
        changed = False
        odo = _r(odometer_km, 1)
        if odo is not None:
            row = self.rows.setdefault(key, {})
            if "o0" not in row:
                row["o0"], changed = odo, True
            if row.get("o1") != odo:
                row["o1"], changed = odo, True
        if (plugged is True and self._plugged is False and self._out_at is not None and self._out_at.date() == now.date()
                and timedelta(0) <= now - self._out_at <= REPLUG_WINDOW):
            self._redo = key   # back at the plug soon after: the unplugging before was no departure
        if plugged is True and self._plugged is not True and self._redo != key:
            self._soc_lo = self._soc_hi = None   # a new plugging in (a car only moved goes on with the same one)
        if plugged is True:
            self._soc_seen(soc)
            changed |= self._note_target(now, target_soc, need_kwh, departure)
        if self._plugged is True and plugged is False and now.hour >= MORNING_HOUR:
            self._soc_seen(soc)
            mine = not shared_plug or self._was_charged()   # N6: the other car's plugging in is no departure of this one
            row = self.rows.get(key) or {}
            redo = self._redo == key and "out" in row
            if mine and ("out" not in row or redo):
                row = self.rows.setdefault(key, row)
                row["out"] = now.strftime("%H:%M")
                if _r(soc, 0) is not None:
                    row["soc"] = _r(soc, 0)
                elif redo:
                    row.pop("soc", None)   # the earlier state of charge is not the one of the departure
                if self.pend.get("tgt") is not None:
                    row["tgt"] = self.pend["tgt"]
                self._out_at = now
                changed = True
            self._redo = None
        if plugged is False and self.pend:   # away: the noted target belonged to this plugging in
            self.pend, changed = {}, True
        if plugged is not None:
            self._plugged = plugged
        return changed

    def trim(self, now: datetime) -> None:
        for k in [k for k in self.rows if _old(k, now)]:
            del self.rows[k]


class Protokoll:
    """The whole local log: per car the charges and the days, for the house the sun windows. `to_dict` is what the store keeps."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        d = data if isinstance(data, dict) and d_ok(data) else {}
        cars = d.get("cars") if isinstance(d.get("cars"), dict) else {}
        self.charges: dict[str, ChargeLog] = {k: ChargeLog((v or {}).get("charges")) for k, v in cars.items() if isinstance(v, dict)}
        self.days: dict[str, DayLog] = {k: DayLog((v or {}).get("days")) for k, v in cars.items() if isinstance(v, dict)}
        # 0.11.0: the charge curve per car (ladekurve.py); a store without it (0.10.2) or a broken one starts empty
        self.curves: dict[str, ladekurve.CurveLog] = {}
        for k, v in cars.items():
            if isinstance(v, dict) and v.get("curve") is not None:
                try:
                    self.curves[k] = ladekurve.CurveLog(v.get("curve"))
                except Exception:  # noqa: BLE001 - the curve must never drop the rest of the log
                    self.curves[k] = ladekurve.CurveLog()
        self.windows = WindowLog(d.get("windows"))

    def car(self, sub_id: str) -> tuple[ChargeLog, DayLog]:
        return self.charges.setdefault(sub_id, ChargeLog()), self.days.setdefault(sub_id, DayLog())

    def curve(self, sub_id: str) -> ladekurve.CurveLog:
        """0.11.0: the charge curve of this car (only written down, the planning does not use it yet)."""
        return self.curves.setdefault(sub_id, ladekurve.CurveLog())

    def to_dict(self) -> dict[str, Any]:
        cars = {k: {"charges": self.charges[k].to_dict(), "days": self.days.setdefault(k, DayLog()).to_dict()} for k in self.charges}
        for k, dl in self.days.items():
            cars.setdefault(k, {"charges": ChargeLog().to_dict(), "days": dl.to_dict()})
        for k, cl in self.curves.items():
            cars.setdefault(k, {"charges": ChargeLog().to_dict(), "days": DayLog().to_dict()})["curve"] = cl.to_dict()
        return {"version": VERSION, "cars": cars, "windows": self.windows.to_dict()}

    def trim(self, now: datetime) -> None:
        for c in self.charges.values():
            c.trim(now)
        for dl in self.days.values():
            dl.trim(now)
        for cl in self.curves.values():
            cl.trim(now)
        self.windows.trim(now)

    def days_count(self, sub_id: str) -> int:
        """On how many days the log of this car has anything (the only number the bug report carries)."""
        dates = set(self.days[sub_id].rows) if sub_id in self.days else set()
        for r in (self.charges[sub_id].rows if sub_id in self.charges else []):
            s = _parse(r.get("s"))
            if s is not None:
                dates.add(s.date().isoformat())
        return len(dates)


def d_ok(data: dict[str, Any]) -> bool:
    """A store of this version (or none at all); a store of a newer version is not read (it would be cut)."""
    v = data.get("version")
    return v is None or (isinstance(v, int) and v <= VERSION)


def meter_entities(entities: list[dict[str, Any]]) -> dict[str, str]:
    """The power sensors on the wallbox's device: `charge` (charging power), `pv` (e.g. the Wattpilot's
    solar_..._pv_leistung), `grid` (netzleistung), and `phases`. `entities` = [{"entity_id", "domain", "unit"}]."""
    out: dict[str, str] = {}
    generic: list[str] = []
    for e in sorted(entities, key=lambda x: str(x.get("entity_id") or "")):
        eid, unit = str(e.get("entity_id") or ""), (e.get("unit") or "").strip().lower()
        if e.get("domain") != "sensor":
            continue
        name = eid.split(".", 1)[-1]
        if unit in ("w", "kw", "mw"):
            if re.search(r"max|min|limit|grenze|_l[123]($|_)", name):   # a setting or one phase, not the power
                continue
            if re.search(r"pv|solar|photovolt", name):
                out.setdefault("pv", eid)
            elif re.search(r"netz|grid", name):
                out.setdefault("grid", eid)
            elif re.search(r"lade|charg", name):
                out.setdefault("charge", eid)
            elif re.search(r"(^|_)(leistung|power)($|_)", name):
                generic.append(eid)
        elif re.search(r"phase", name) and not unit:
            out.setdefault("phases", eid)
    if "charge" not in out and generic:
        out["charge"] = generic[0]
    return out


def phases_of(value: Any) -> int | None:
    """1, 2 or 3 from the state of a phase sensor ("3", "3.0", "three", "dreiphasig"); else None."""
    text = str(value or "").strip().lower()
    for n, words in ((1, ("1", "one", "ein", "single")), (2, ("2", "two", "zwei")), (3, ("3", "three", "drei"))):
        if any(text.startswith(w) for w in words):
            return n
    x = _num(text)
    return int(x) if x in (1.0, 2.0, 3.0) else None
