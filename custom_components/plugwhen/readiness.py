"""Ready to switch? (pure Python) A checklist that says when Plugwhen may switch the wallbox itself (mode "direct", later):
only after the learn mode has shown that its decisions match what really happened. Until then it only plans, warns and - in mode
"evcc" - hands the plan to evcc.

Checks: the trips are learned (every weekday the car is used has enough examples), enough days with a comparison (days on which
Plugwhen would have charged or paused), the decisions agreed often enough, and - only with a solar plant - the solar forecast was
checked against what the plant really produced.

A wallbox with its own next-trip mode (`wallbox_control` "trip", e.g. the Wattpilot) decides itself when it charges: comparing
Plugwhen's decision with the charging of the wallbox measures the wallbox, not the plan (user 28.11.2026: "Wichtig ist, ob der
Akku so voll wie geplant ist"). There "departures measured" and "target reached at departure" (`departure_target`) replace
"days with a comparison" and "decided the same". Only real departures count (the DayLog of ladeprotokoll.py): unplugged, with a
state of charge read then and a planned target; never estimated, never simulated from the history.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any

MIN_SAMPLES = 3          # examples per weekday the car is used
MIN_COMPARE_DAYS = 7     # days with a comparison of decision and reality
MIN_AGREE_PCT = 80       # share of the decided time in which reality did the same
MIN_SOLAR_DAYS = 5       # days the solar forecast was checked (only with a solar plant)
DAYS_PER_COMPARE_DAY = 2.0   # rough: a car is charged on about every second day

# next-trip wallboxes (variant "trip"), parameters confirmed by the user 28.11.2026
TARGET_TOLERANCE_PCT = 3     # percentage points below the planned target still count as reached
MIN_TARGET_PCT = 80          # share of the departures that reached the target
MIN_DEPARTURES = 7           # departures measured before the share counts
DEPARTURE_DAYS = 30          # window: today and the 29 days before (local calendar days, so summer time does not matter)


def _num(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def departure_target(rows: dict[str, dict[str, Any]] | None, now: datetime) -> dict[str, Any]:
    """Share of the departures of the last `DEPARTURE_DAYS` days that left with at least the planned target minus the tolerance.
    `rows` = DayLog rows {"YYYY-MM-DD": {"out", "soc", "tgt", ...}}; a departure counts only with all three (unplugged, state of
    charge read then, a planned target > 0). Returns {"departures", "reached", "pct" (whole percent, rounded down, None without
    departures), "ok" (at least MIN_DEPARTURES and the share reached), "need"}."""
    first = now.date() - timedelta(days=DEPARTURE_DAYS - 1)
    n = reached = 0
    for key, row in (rows or {}).items():
        if not isinstance(row, dict) or not row.get("out"):
            continue
        try:
            day = date.fromisoformat(str(key))
        except ValueError:
            continue
        if not first <= day <= now.date():
            continue
        soc, tgt = _num(row.get("soc")), _num(row.get("tgt"))
        if soc is None or tgt is None or tgt <= 0:
            continue
        n += 1
        if soc >= tgt - TARGET_TOLERANCE_PCT - 1e-9:
            reached += 1
    ok = n >= MIN_DEPARTURES and reached * 100 >= MIN_TARGET_PCT * n
    pct = math.floor(reached * 100 / n + 1e-9) if n else None
    return {"departures": n, "reached": reached, "pct": pct, "ok": ok, "need": MIN_DEPARTURES}


def switch_readiness(weekdays: list[dict[str, Any]], compare_days: int, agree_pct: float | None, solar_days: int | None,
                     now: datetime, departures: dict[str, Any] | None = None) -> dict[str, Any]:
    """`weekdays` = [{"weekday", "samples", "used"}] (used = the car is driven on that weekday), `solar_days` None = no solar plant.
    `departures` (the result of `departure_target`) only for a wallbox with its own next-trip mode: then its two checks replace
    "compare_days" and "agree"; None = every other wallbox, exactly as before.
    Returns {"ready", "checks": [{"key", "ok", "value", "need"}], "estimate": ISO date or None}."""
    used = [d for d in weekdays if d.get("used")]
    learned = sum(1 for d in used if (d.get("samples") or 0) >= MIN_SAMPLES)
    checks: list[dict[str, Any]] = [
        {"key": "trips", "ok": bool(used) and learned == len(used), "value": learned, "need": len(used) or None}]
    if departures is None:
        checks += [
            {"key": "compare_days", "ok": compare_days >= MIN_COMPARE_DAYS, "value": compare_days, "need": MIN_COMPARE_DAYS},
            {"key": "agree", "ok": agree_pct is not None and agree_pct >= MIN_AGREE_PCT and compare_days >= MIN_COMPARE_DAYS,
             "value": agree_pct, "need": MIN_AGREE_PCT},
        ]
    else:
        n = int(departures.get("departures") or 0)
        checks += [
            {"key": "departures", "ok": n >= MIN_DEPARTURES, "value": n, "need": MIN_DEPARTURES},
            {"key": "departure_target", "ok": bool(departures.get("ok")) and n >= MIN_DEPARTURES, "value": departures.get("pct"),
             "need": MIN_TARGET_PCT, "count": n, "min": MIN_DEPARTURES, "reached": int(departures.get("reached") or 0)},
        ]
    if solar_days is not None:
        checks.append({"key": "solar", "ok": solar_days >= MIN_SOLAR_DAYS, "value": solar_days, "need": MIN_SOLAR_DAYS})
    ready = all(c["ok"] for c in checks)
    estimate = None
    if not ready:
        if departures is None:
            waits = [max(0, MIN_COMPARE_DAYS - compare_days) * DAYS_PER_COMPARE_DAY]
        else:   # one departure on every day the car is driven
            waits = [max(0, MIN_DEPARTURES - int(departures.get("departures") or 0)) * 7.0 / max(1, len(used))]
        if solar_days is not None:
            waits.append(max(0, MIN_SOLAR_DAYS - solar_days))
        days = max(waits)
        if days > 0:
            estimate = (now + timedelta(days=days)).date().isoformat()
    return {"ready": ready, "checks": checks, "estimate": estimate}
