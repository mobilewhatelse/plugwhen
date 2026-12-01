"""Costs in € per charge and per week (pure Python, no Home Assistant imports; KONZEPT_ALLE_WALLBOXEN L10, I).

One rule for every mode (direct, evcc, learn, off), from the local charge log (ladeprotokoll.py): grid kWh times the energy price
plus sun kWh times the feed-in tariff given up (the sun the car took was not sold). A charge without a measured sun share counts as
grid in full (marked `measured` False). Without an energy price there are no costs; without a feed-in tariff the sun is free.
evcc's own session costs are not read: other numbers than in the mode direct would only confuse."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

WEEKS = 8          # weeks shown, the latest last
CHARGES = 10       # the latest charges in the attribute


def _num(x: Any) -> float | None:
    try:
        return float(x) if x is not None else None
    except (TypeError, ValueError):
        return None


def _start(r: dict[str, Any]) -> datetime | None:
    try:
        return datetime.fromisoformat(str(r.get("s"))) if r.get("s") else None
    except ValueError:
        return None


def charge_cost(row: dict[str, Any], price: float | None, feed_in: float | None) -> dict[str, Any] | None:
    """{kwh, grid_eur, sun_eur, eur, measured} of one charge, None without a price or energy."""
    p, f, kwh = _num(price), _num(feed_in) or 0.0, _num(row.get("kwh"))
    if not p or p <= 0 or kwh is None or kwh <= 0:
        return None
    measured = row.get("sun_pct") is not None
    sun = max(0.0, _num(row.get("sun_kwh")) or 0.0) if measured else 0.0
    grid = max(0.0, _num(row.get("grid_kwh")) or 0.0) if measured else kwh
    g, s = round(grid * p, 2), round(sun * max(0.0, f), 2)
    return {"kwh": round(kwh, 1), "grid_eur": g, "sun_eur": s, "eur": round(g + s, 2), "measured": measured}


def costs(rows: list[dict[str, Any]], now: datetime, price: float | None, feed_in: float | None) -> dict[str, Any] | None:
    """The attribute `costs`: price, feed_in, the latest charge, the latest `CHARGES` charges and the last `WEEKS` ISO weeks (every
    week, also an empty one, the latest last). None without a price."""
    p = _num(price)
    if not p or p <= 0:
        return None
    monday = (now - timedelta(days=now.weekday())).date()
    weeks: dict[str, dict[str, Any]] = {}
    for k in range(WEEKS - 1, -1, -1):
        d = monday - timedelta(weeks=k)
        y, w, _ = d.isocalendar()
        weeks[f"{y}-W{w:02d}"] = {"week": f"{y}-W{w:02d}", "monday": d.isoformat(), "charges": 0, "kwh": 0.0, "grid_eur": 0.0,
                                  "sun_eur": 0.0, "eur": 0.0}
    found: list[tuple[datetime, dict[str, Any]]] = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        s = _start(r)
        c = charge_cost(r, p, feed_in)
        if s is None or c is None:
            continue
        y, w, _ = s.date().isocalendar()
        wk = weeks.get(f"{y}-W{w:02d}")
        if wk is None:
            continue
        wk["charges"] += 1
        for key in ("kwh", "grid_eur", "sun_eur", "eur"):
            wk[key] = round(wk[key] + c[key], 2)
        found.append((s, {"s": r.get("s"), **c}))
    found.sort(key=lambda x: x[0].timestamp())
    latest = [c for _, c in found[-CHARGES:]]
    return {"price": p, "feed_in": _num(feed_in), "last": latest[-1] if latest else None, "charges": latest,
            "weeks": list(weeks.values())}
