"""The sun charging plan of the next days (pure Python, no Home Assistant imports; 0.11.0, docs: KONZEPT_SONNENAUSBAU, D).

Only shown (dashboard, a graphic; decision of the user 01.12.2026: no table, no message). For each of the next 3 to 7 days (from
the setting "several days", at least 3, at most 7):

* `sun_kwh` - the usable sun: what the wallbox could take from the forecast that day (at most its power, quarter hours with at
  least MIN_SUN_KW), from now on for today; None beyond the forecast;
* `planned_kwh` - of it what the plan counts on: the car at home (not on a trip, horizon.away_hours) and usually plugged in then
  (learned plug-in times), times SUN_TRUST - the same rule as voraus.py; nothing without a learned habit;
* `unused_kwh` - the rest of the sun;
* `grid_kwh` - from the grid for the departures of that day (the look-ahead, horizon.py), None without a look-ahead;
* `soc_departure_pct` - the expected state of charge at the first departure of the day (look-ahead), None without one;
* `flag` / `reason` - much sun, but the car is not plugged in or mostly away: "away" (most of the sun comes while it is on a
  trip), "not_plugged" (at home, but usually not plugged in then), "no_habit" (no plug-in times learned yet) or "no_sun_mode"
  (a wallbox with start/stop only in the mode direct: it cannot charge with the sun by itself, the plan is grid only).

Nothing new is computed for the plan: it reads the forecast, the trips, the habit and the look-ahead.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from .horizon import MIN_SUN_KW, QUARTER, QUARTER_H, Trip, away_hours
    from .voraus import MAX_DAYS, SUN_TRUST
except ImportError:  # pragma: no cover
    from horizon import MIN_SUN_KW, QUARTER, QUARTER_H, Trip, away_hours
    from voraus import MAX_DAYS, SUN_TRUST

MIN_DAYS = 3
MUCH_SUN_KWH = 8.0        # a day with at least this much usable sun counts as "much sun"
LOW_SHARE = 0.5           # ... and is flagged when less than this share of it can be planned (car away or not plugged in)
REASONS = ("away", "not_plugged", "no_habit", "no_sun_mode")


def _away(t: datetime, trips: list[Trip]) -> bool:
    return any(tr.departure <= t < tr.departure + timedelta(hours=away_hours(float(tr.km_typical or 0.0))) for tr in trips)


def sun_plan(now: datetime, sun_kw: dict[datetime, float] | None, max_kw: float, trips: list[Trip],
             plug_share: dict[tuple[int, int], float] | None, horizon: dict[str, Any] | None, days: int,
             sun_exec: bool = True, decides: str | None = None) -> dict[str, Any]:
    """{"status": "ok" | "no_forecast", "sun_basis": "plug_times" | "none", "days": [...], "sun_exec", "decides"} (see the
    module text). Who decides (KONZEPT_ALLE_WALLBOXEN L8): `sun_exec` False - the wallbox has no sun mode (start/stop only,
    mode direct): nothing of the sun is planned, a day with much sun is flagged "no_sun_mode"; `decides` "evcc" - evcc charges
    by its own plan, the bars are Plugwhen's expectation (a line below the graphic)."""
    basis = "plug_times" if plug_share is not None else "none"
    if not sun_kw:
        return {"status": "no_forecast", "sun_basis": basis, "days": []}
    n = max(MIN_DAYS, min(MAX_DAYS, int(days or 1)))
    until = max(sun_kw).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)   # the forecast covers whole days
    rows = [r for r in (horizon or {}).get("days") or [] if r.get("departure")]
    out = []
    for i in range(n):
        d = (now + timedelta(days=i)).date()
        d0 = datetime.combine(d, time(0), tzinfo=now.tzinfo)
        d1 = d0 + timedelta(days=1)
        mine = [r for r in rows if datetime.fromisoformat(r["departure"]).date() == d]
        known = d0 < until
        sun = home = planned = 0.0
        if known:
            t = max(now, d0)
            t = t.replace(minute=(t.minute // 15) * 15, second=0, microsecond=0)
            while t < d1:
                frac = (min(t + QUARTER, d1) - max(t, now)).total_seconds() / 900.0
                kw = min(max_kw, max(0.0, sun_kw.get(t, 0.0)))
                if frac > 0 and kw >= MIN_SUN_KW:
                    kwh = kw * QUARTER_H * min(1.0, frac)
                    sun += kwh
                    if not _away(t, trips):
                        home += kwh
                        if plug_share is not None and sun_exec:
                            planned += kwh * plug_share.get((t.weekday(), t.hour), 0.0) * SUN_TRUST
                t += QUARTER
        reason = None
        if known and sun >= MUCH_SUN_KWH and not sun_exec:
            reason = "no_sun_mode"   # the wallbox cannot charge with the sun by itself: Plugwhen plans grid only
        elif known and sun >= MUCH_SUN_KWH and planned < LOW_SHARE * sun * SUN_TRUST:
            reason = "no_habit" if plug_share is None else ("away" if home < LOW_SHARE * sun else "not_plugged")
        out.append({
            "date": d.isoformat(), "sun_known": known,
            "sun_kwh": round(sun, 1) if known else None, "planned_kwh": round(planned, 1) if known else None,
            "unused_kwh": round(sun - planned, 1) if known else None,
            "grid_kwh": round(sum(float(r.get("grid_kwh") or 0.0) for r in mine), 1) if horizon is not None else None,
            "soc_departure_pct": mine[0].get("soc_start_pct") if mine else None,
            "departure": mine[0]["departure"] if mine else None,
            "flag": reason is not None, "reason": reason,
        })
    return {"status": "ok", "sun_basis": basis, "days": out, "sun_exec": bool(sun_exec), "decides": decides}
