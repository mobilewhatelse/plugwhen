"""The charge curve of a car: the mean charging power per state-of-charge band (pure Python, no Home Assistant imports).

Plugwhen 0.11.0, step 1 of 3 (UEBERGABE 03.12.2026 "Ladekurve: Dreischritt"): only written down, in the local log of this Home
Assistant (`ladeprotokoll.Protokoll`, key "curve" per car). The planning does not use it yet (step 2, 0.11.1), nothing is sent.

* Bands 80-85, 85-90, 90-95, 95-100 % (`BANDS`). Per band: energy and time of the clean pieces (mean power = energy / time),
  the percent they covered (minutes per percent), how many pieces and charges, the phases, and how many pieces were left out
  and why.
* A **piece** is the time between two changes of the state of charge, from the moment the state changed (`soc_at`, the
  state's last change), not when Plugwhen looked. The first value of a charge (and after a restart) is only seen: it may be
  old, so the first piece begins at the first change. The energy is the charging power integrated over the piece (a value
  holds until the next one, at most `MAX_STEP_S`).
* A piece counts only if it lies in one band (both ends) and nothing made the power artificially low or the data unclear.
  Left out, but noted ("skipped" per reason), are pieces with:
    - `guard`: the quarter-hour peak guard held the current below the wallbox's maximum;
    - `own_current`: Plugwhen's own current below the maximum ("charging current to plan", sun plus minimum current);
    - `current_low`: the current below the maximum, set by hand or by the wallbox's app;
    - `guard_unknown`: a guard is linked, but the current on the wallbox cannot be read (whether it throttled is unknown);
    - `sun`: sun mode or mixed mode with part power (the wallbox's sun mode, the mixed mode's sun state, evcc pv/minpv);
    - `shared`: a wallbox or plug sensor two cars share;
    - `soc_stale` / `soc_unknown`: the state of charge too old or not readable meanwhile;
    - `soc_down`, `jump`, `cross`: the state fell, rose more than `MAX_JUMP_PCT` in one report, or ran across a band border;
    - `implausible`: with the capacity known, the energy does not fit the percent (a report that came late; `RATIO_MIN/MAX`);
    - `gap`: no value for longer than `MAX_STEP_S`; `no_power`: no charging power; `pause`: the wallbox did not charge meanwhile;
    - `phases`: the phases changed inside the piece; `short` / `long`: shorter than `MIN_PIECE_S`, longer than `MAX_PIECE_S`;
    - `restart`: the piece ran across a restart or reload of Plugwhen.
  The flags seen in the sample that notices a change count for the piece that ends there as well (rather nothing than wrong).
* Size: per car the latest `KEEP_CHARGES` charges with data in a band (gliding), plus the running one; older than
  `ladeprotokoll.KEEP_DAYS` days go as well. A store without the key, or a broken one, starts empty, never with an error.
"""

from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Iterable

BANDS: tuple[tuple[int, int], ...] = ((80, 85), (85, 90), (90, 95), (95, 100))
MAX_STEP_S = 900          # as ladeprotokoll.MAX_STEP_S: a longer silence is a gap, not a measurement
MAX_JUMP_PCT = 5.0        # one report rising more than this is no measurement of a band
MIN_PIECE_S = 30          # one percent in less than half a minute is no measurement (AC charging needs minutes)
MAX_PIECE_S = 3 * 3600    # a piece longer than this has something in it Plugwhen does not see
RATIO_MIN, RATIO_MAX = 0.5, 2.0   # wallbox energy against capacity * percent (losses and the display's buffer included)
KEEP_CHARGES = 20         # gliding: the latest charges with data in a band
KEEP_DAYS = 400           # as ladeprotokoll.KEEP_DAYS


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _iso(t: datetime) -> str:
    return t.isoformat()


def _secs(a: datetime, b: datetime) -> float | None:
    try:
        return (b - a).total_seconds()
    except TypeError:   # one with and one without a time zone
        return None


def band_key(q0: float, q1: float) -> str | None:
    """The band a piece from q0 to q1 lies in completely (key "80", "85", ...), else None."""
    for lo, hi in BANDS:
        if lo <= q0 and q1 <= hi and q0 < hi:
            return str(lo)
    return None


def band_at(q: float) -> str | None:
    """The band the state of charge q is in (lo <= q < hi); None below 80 and at 100."""
    for lo, hi in BANDS:
        if lo <= q < hi:
            return str(lo)
    return None


def _clean_band(d: Any) -> dict[str, Any] | None:
    """One band of one charge from the store; anything broken becomes 0 (never an error)."""
    if not isinstance(d, dict):
        return None
    out: dict[str, Any] = {}
    for k in ("kwh", "sec", "pct"):
        x = _num(d.get(k))
        out[k] = x if x is not None and x >= 0 else 0.0
    for k in ("n", "nx"):
        x = _num(d.get(k))
        out[k] = int(x) if x is not None and x >= 0 else 0
    for k in ("ph", "x"):
        src = d.get(k) if isinstance(d.get(k), dict) else {}
        out[k] = {str(a): int(n) for a, n in ((a, _num(b)) for a, b in src.items())
                  if n is not None and n > 0 and (k == "x" or str(a) in ("1", "2", "3"))}
    return out


def _clean_charge(d: Any) -> dict[str, Any] | None:
    if not isinstance(d, dict) or not isinstance(d.get("b"), dict):
        return None
    bands = {k: b for k, b in ((str(k), _clean_band(v)) for k, v in d["b"].items()) if b is not None and k in _KEYS}
    out: dict[str, Any] = {"b": bands}
    if isinstance(d.get("s"), str) and _parse(d["s"]) is not None:
        out["s"] = d["s"]
    return out


_KEYS = {str(lo) for lo, _hi in BANDS}


def _empty_band() -> dict[str, Any]:
    return {"kwh": 0.0, "sec": 0.0, "pct": 0.0, "n": 0, "nx": 0, "ph": {}, "x": {}}


class CurveLog:
    """The charge curve of one car. `charges` = finished charges, `cur` = the running one, `pc` = the running piece, and the
    last sample (`q` state of charge, `lt` time, `lk` power, `la` charging, `lx` flags). Only `charges` and `cur` are the
    values; a running piece found in the store (a restart or reload) is noted as left out ("restart") and dropped."""

    def __init__(self, data: Any = None) -> None:
        d = data if isinstance(data, dict) else {}
        charges = d.get("charges") if isinstance(d.get("charges"), list) else []
        self.charges: list[dict[str, Any]] = [c for c in (_clean_charge(x) for x in charges) if c is not None][-KEEP_CHARGES:]
        self.cur: dict[str, Any] | None = _clean_charge(d.get("cur"))
        self.pc: dict[str, Any] | None = None
        self.q: float | None = None
        self.lt: str | None = None
        self.lk: float | None = None
        self.la: bool = False
        self.lx: list[str] = []
        pc = d.get("pc")
        q0 = _num(pc.get("q0")) if isinstance(pc, dict) else None
        if q0 is not None and band_at(q0) is not None:   # ran across a restart: not counted, but noted
            self._skip(band_at(q0), {"restart"}, pc.get("t0") if isinstance(pc.get("t0"), str) else None)

    # ---------- store ----------

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"charges": self.charges}
        if self.cur is not None:
            out["cur"] = self.cur
        if self.pc is not None:
            out["pc"] = {"q0": self.pc["q0"], "t0": self.pc["t0"]}
        return out

    def trim(self, now: datetime) -> None:
        def young(c: dict[str, Any]) -> bool:
            s = _parse(c.get("s"))   # by the date (as ladeprotokoll._old): a time with or without a zone counts alike
            return s is None or s.date() >= now.date() - timedelta(days=KEEP_DAYS)
        self.charges = [c for c in self.charges if young(c)][-KEEP_CHARGES:]

    # ---------- measuring ----------

    def step(self, t: datetime, *, active: bool, kw: Any, soc: Any, soc_at: datetime | None = None, phases: int | None = None,
             flags: Iterable[str] = (), charging: bool = True, capacity_kwh: Any = None) -> None:
        """One sample. `charging`: a charge is open (the ChargeLog's running charge); when it ends the running piece is dropped
        and the charge closed. `soc_at`: when the state of charge was last changed (the change counts from then). `flags`: what
        made the power artificially low or the data unclear now (see the module text)."""
        if not charging:
            self._end()
            return
        last = _parse(self.lt)
        if last is not None:
            dt = _secs(last, t)
            if dt is None:
                self._end()
                return
            if dt < 0:   # an older value (out of order): ignored
                return
        q = _num(soc)
        if q is not None and not 0.0 <= q <= 100.0:
            q = None
        now_flags = {str(f) for f in flags if f}
        if q is None:
            now_flags.add("soc_unknown")
        if not active:
            now_flags.add("pause")
        if _num(kw) is None:
            now_flags.add("no_power")
        change = q is not None and self.q is not None and abs(q - self.q) > 1e-9
        tc = t
        if change and last is not None and isinstance(soc_at, datetime):
            lo, hi = _secs(last, soc_at), _secs(soc_at, t)
            if lo is not None and hi is not None:
                tc = soc_at if lo >= 0 and hi >= 0 else (last if lo < 0 else t)
        if self.pc is not None and last is not None:
            self._add(last, tc)
        if change:
            if self.pc is not None:
                self.pc["x"].update(now_flags)   # conservative: what is seen now counts for the piece that ends now
                self._finish(q, tc, _num(capacity_kwh))
            self.pc = {"q0": q, "t0": _iso(tc), "kwh": 0.0, "x": set(), "ph": set()}
            if last is not None:
                self._add(tc, t)
        if q is not None:
            self.q = q
        if self.pc is not None:
            self.pc["x"].update(now_flags)
            if phases:
                self.pc["ph"].add(int(phases))
        self.lt, self.lk, self.la, self.lx = _iso(t), _num(kw), bool(active), sorted(now_flags)

    def _add(self, a: datetime, b: datetime) -> None:
        """The segment a..b into the running piece, with the values of the last sample (held until the next one)."""
        pc = self.pc
        dt = _secs(a, b)
        if pc is None or dt is None or dt <= 0:
            return
        if dt > MAX_STEP_S:
            pc["x"].add("gap")
            return
        pc["x"].update(self.lx)
        if not self.la:
            pc["x"].add("pause")
        if self.lk is None:
            pc["x"].add("no_power")
            return
        pc["kwh"] += max(0.0, self.lk) * dt / 3600.0

    def _finish(self, q1: float, tc: datetime, capacity: float | None) -> None:
        pc, self.pc = self.pc, None
        if pc is None:
            return
        q0 = float(pc["q0"])
        key = band_at(q0)
        if key is None:   # below 80 (or at 100): not written, not counted
            return
        x = set(pc["x"])
        d = q1 - q0
        if d <= 0:
            x.add("soc_down")
        elif d > MAX_JUMP_PCT + 1e-9:
            x.add("jump")
        elif band_key(q0, q1) != key:
            x.add("cross")
        t0 = _parse(pc["t0"])
        sec = _secs(t0, tc) if t0 is not None else None
        if sec is None:
            x.add("gap")
            sec = 0.0
        elif sec < MIN_PIECE_S:
            x.add("short")
        elif sec > MAX_PIECE_S:
            x.add("long")
        kwh = float(pc["kwh"])
        if capacity and capacity > 0 and d > 0 and not x & {"jump", "cross"}:
            ratio = kwh / (capacity * d / 100.0)
            if not RATIO_MIN <= ratio <= RATIO_MAX:
                x.add("implausible")
        if len(pc["ph"]) > 1:
            x.add("phases")
        if x:
            self._skip(key, x, pc["t0"])
            return
        b = self._band(key, pc["t0"])
        b["kwh"] += kwh
        b["sec"] += sec
        b["pct"] += d
        b["n"] += 1
        if pc["ph"]:
            p = str(next(iter(pc["ph"])))
            b["ph"][p] = b["ph"].get(p, 0) + 1
        self._round(b)

    def _skip(self, key: str, reasons: set[str], start: str | None) -> None:
        b = self._band(key, start)
        b["nx"] += 1
        for r in reasons:
            b["x"][r] = b["x"].get(r, 0) + 1

    def _band(self, key: str, start: str | None) -> dict[str, Any]:
        if self.cur is None:
            self.cur = {"b": {}}
            if start and _parse(start) is not None:
                self.cur["s"] = _parse(start).isoformat(timespec="minutes")
        return self.cur["b"].setdefault(key, _empty_band())

    @staticmethod
    def _round(b: dict[str, Any]) -> None:
        b["kwh"], b["sec"], b["pct"] = round(b["kwh"], 3), round(b["sec"]), round(b["pct"], 1)

    def _end(self) -> None:
        """The charge ended: the running piece is dropped (unfinished), the charge goes to the finished ones (if it has data)."""
        self.pc, self.q, self.lt, self.lk, self.la, self.lx = None, None, None, None, False, []
        if self.cur is not None and self.cur.get("b"):
            self.charges.append(self.cur)
            self.charges = self.charges[-KEEP_CHARGES:]
        self.cur = None

    # ---------- view (the attribute, no date or clock time) ----------

    def view(self) -> dict[str, Any]:
        records = self.charges + ([self.cur] if self.cur and self.cur.get("b") else [])
        bands = []
        for lo, hi in BANDS:
            key = str(lo)
            kwh = sec = pct = 0.0
            n = nx = charges = 0
            ph: Counter = Counter()
            why: Counter = Counter()
            for c in records:
                b = c["b"].get(key)
                if not b:
                    continue
                kwh += b["kwh"]
                sec += b["sec"]
                pct += b["pct"]
                n += b["n"]
                nx += b["nx"]
                charges += 1 if b["n"] else 0
                ph.update(b["ph"])
                why.update(b["x"])
            hours = sec / 3600.0
            bands.append({
                "band": f"{lo}-{hi}",
                "kw": round(kwh / hours, 1) if sec >= 60 and kwh > 0 else None,
                "min_per_pct": round(sec / 60.0 / pct, 1) if pct > 0 and sec >= 60 else None,
                "kwh": round(kwh, 2), "minutes": round(sec / 60.0), "pct": round(pct, 1),
                "pieces": n, "charges": charges,
                "phases": int(ph.most_common(1)[0][0]) if ph else None,
                "skipped": nx, "skipped_why": dict(sorted(why.items())),
            })
        return {"bands": bands, "charges": len(records), "keep": KEEP_CHARGES}
