"""0.11.0: the rough class "solar share of charging" for the weekly statistics (pure Python, no Home Assistant imports).

Local, in Plugwhen's store (key "sonne"): per day and car the charged kWh, the measured kWh and the kWh from the sun, taken from
each finished charge of the charge log (ladeprotokoll.ChargeLog: the same split as the sensor "Sun share charging"). Kept
KEEP_DAYS days. The sum of the last WEEK_DAYS days over all cars gives ONE class; only that string goes along with the weekly
statistics (field zusatz.sonnenanteil_klasse), only with "Share anonymous data" on, and only from MIN_KWH measured energy on
(a value appears only when it says something). Never kWh, times, names or entity ids. The counting runs without sharing too
(it stays local). SEND_SUN_CLASS = False stops the sending without changing anything else.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

SEND_SUN_CLASS = True
KEEP_DAYS = 30
WEEK_DAYS = 7
MIN_KWH = 5.0          # measured energy in the last 7 days before a class is sent
LOW_PCT, HIGH_PCT = 30.0, 60.0
CLASSES = ("unter_30", "30_bis_60", "ueber_60")
_FIELDS = ("kwh", "gemessen", "sonne")


def _num(x: Any) -> float | None:
    if isinstance(x, bool):
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if f == f and f >= 0 else None


def _day(x: Any) -> bool:
    try:
        datetime.strptime(str(x), "%Y-%m-%d")
    except (TypeError, ValueError):
        return False
    return True


def klasse(pct: float) -> str:
    """The class of a share in percent: below 30, 30 to 60 (both limits included), above 60."""
    p = round(float(pct), 6)   # 6.0 / 10.0 * 100 is 60.00000000000001: that is 60
    if p < LOW_PCT:
        return CLASSES[0]
    if p <= HIGH_PCT:
        return CLASSES[1]
    return CLASSES[2]


def _days(store: dict[str, Any]) -> dict[str, Any]:
    tage = store.get("tage")
    if not isinstance(tage, dict):
        tage = store["tage"] = {}
    return tage


def count_charge(store: dict[str, Any], car: str, row: Any, now: datetime) -> bool:
    """Count one finished charge of `car` on the day of `now` (local). A charge with a sun split (sun_kwh/grid_kwh) counts as
    measured; one without only as charged. The same charge (same start) of the same car counts once. Days older than KEEP_DAYS
    and unreadable entries are dropped. True when counted."""
    if not isinstance(store, dict) or not isinstance(row, dict):
        return False
    kwh = _num(row.get("kwh"))
    start = str(row.get("s") or "")
    if not kwh or not start:
        return False
    last = store.get("zuletzt")
    if not isinstance(last, dict):
        last = store["zuletzt"] = {}
    if last.get(car) == start:
        return False
    sun, grid = _num(row.get("sun_kwh")), _num(row.get("grid_kwh"))
    measured = (sun or 0.0) + (grid or 0.0) if sun is not None and grid is not None else 0.0
    tage = _days(store)
    oldest = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    for k in list(tage):
        if not _day(k) or not isinstance(tage[k], dict) or k < oldest:
            tage.pop(k, None)
    rec = tage.setdefault(now.strftime("%Y-%m-%d"), {}).setdefault(str(car), {})
    for k, add in (("kwh", kwh), ("gemessen", measured), ("sonne", sun if measured else 0.0)):
        rec[k] = round((_num(rec.get(k)) or 0.0) + (add or 0.0), 2)
    last[car] = start
    return True


def week(store: Any, now: datetime) -> dict[str, float]:
    """The sum over all cars of the last WEEK_DAYS days up to today (local only, never sent)."""
    out = {k: 0.0 for k in _FIELDS}
    tage = store.get("tage") if isinstance(store, dict) else None
    if not isinstance(tage, dict):
        return out
    today = now.strftime("%Y-%m-%d")
    first = (now - timedelta(days=WEEK_DAYS - 1)).strftime("%Y-%m-%d")
    for k, cars in tage.items():
        if not _day(k) or not isinstance(cars, dict) or not first <= k <= today:
            continue
        for rec in cars.values():
            if isinstance(rec, dict):
                for f in _FIELDS:
                    out[f] += _num(rec.get(f)) or 0.0
    return {k: round(v, 2) for k, v in out.items()}


def week_class(store: Any, now: datetime) -> str | None:
    """One of CLASSES for the last 7 days, or None below MIN_KWH measured energy."""
    w = week(store, now)
    if w["gemessen"] < MIN_KWH - 1e-9:
        return None
    return klasse(min(w["sonne"], w["gemessen"]) / w["gemessen"] * 100.0)
