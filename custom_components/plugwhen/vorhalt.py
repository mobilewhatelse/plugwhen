"""Start lead for an expected throttling (pure Python, no Home Assistant imports; docs: KONZEPT_STARTVORHALT_DROSSELUNG).

A wallbox with its own next-trip mode (the Wattpilot) computes its start from the energy and the departure at its full power. If
the quarter-hour peak guard will hold it lower (its target, the house load and, with "throttle ahead by forecast", a reserve in
the risk quarter hours), the car does not get its energy in time (01.12.2026: 32 instead of 39 kWh). Plugwhen then gives the
wallbox a departure earlier by the lead, so it starts early enough; the energy stays right and the wallbox stops by itself.

The lead is an estimate. It is only computed while the guard really throttles ahead (linked, active, not paused, the switch on)
and only for energy from the grid; a charge that runs is never started again because of it.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

CAP_H = 3.0                          # never more lead than this (decision of the user, 01.12.2026)
SAFETY = 1.10                        # 10 % on top of the computed lead
ITERATIONS = 3
CONVERGED_H = 1.0 / 60.0             # one minute
MIN_AHEAD = timedelta(minutes=2)     # the moved departure stays this far after now (a time of day before now is tomorrow's)
MIN_KWH = 0.05
QUARTER = timedelta(minutes=15)
DEFAULT_HOUSE_KW = 1.0               # house load of a quarter hour the forecast does not know (as plan.DEFAULT_HIGH_KW)
# the guard's reserve in a risk quarter hour: its usual spike (high - typical), at most 3 kW, nothing below 0.5 kW
# (viertelstunden_waechter forecast.reserve_kw: RESERVE_CAP_KW, RESERVE_MIN_KW)
GUARD_RESERVE_CAP_KW = 3.0
GUARD_RESERVE_MIN_KW = 0.5
# a newer guard writes its reserve plan itself (status attributes reserve_plan, reserve_plan_computed_at); an older one than this
# is not used (the estimate above again)
PLAN_MAX_AGE = timedelta(hours=1)


def _floor(t: datetime) -> datetime:
    return t.replace(minute=(t.minute // 15) * 15, second=0, microsecond=0)


def _time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else None
    try:
        t = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo is not None else None


def mean_power(quarter_power_kw: dict[datetime, float], start: datetime, end: datetime, max_kw: float) -> float:
    """The power over [start, end], weighted by time; a quarter hour that is not known counts with `max_kw`."""
    if end <= start:
        return max_kw
    total, t = 0.0, _floor(start)
    while t < end:
        part = (min(end, t + QUARTER) - max(start, t)).total_seconds()
        if part > 0:
            total += max(0.0, float(quarter_power_kw.get(t, max_kw))) * part
        t += QUARTER
    return total / (end - start).total_seconds()


def lead_time(energy_kwh: float | None, departure: datetime | None, now: datetime, max_kw: float,
              quarter_power_kw: dict[datetime, float], efficiency: float, cap_h: float = CAP_H) -> dict[str, Any]:
    """How much earlier the wallbox must get the departure: {lead_min, p_eff_kw, reason, iterations}.

    `energy_kwh` goes into the battery; `quarter_power_kw` is the power the wallbox can deliver per quarter hour until the
    departure (its maximum, the guard's room and reserve). The wallbox needs t_full = energy / (max_kw * efficiency); in the
    window [departure - t, departure] it gets the mean power p_eff, so it really needs t_real = energy / (p_eff * efficiency).
    The window t with t_real(t) = t is found by a few steps of false position (within one minute; on the side that delivers
    enough), the lead is (t - t_full) plus 10 %, at most `cap_h` and never so much that the departure comes before now.
    reason: throttle, capped, now (limited by now), none (no throttling), no_energy, no_departure."""
    out: dict[str, Any] = {"lead_min": 0, "p_eff_kw": None, "reason": "none", "iterations": 0}
    if not energy_kwh or energy_kwh < MIN_KWH or max_kw <= 0:
        out["reason"] = "no_energy"
        return out
    if departure is None or departure <= now:
        out["reason"] = "no_departure"
        return out
    eff = max(0.1, float(efficiency))
    t_full = energy_kwh / (max_kw * eff)

    def mean(w: float) -> float:
        return mean_power(quarter_power_kw, max(now, departure - timedelta(hours=w)), departure, max_kw)

    def gap(w: float) -> float:   # > 0: the window w is too short
        return energy_kwh / (max(0.01, mean(w)) * eff) - w

    lo, g_lo = t_full, gap(t_full)
    out["p_eff_kw"] = round(mean(t_full), 2)
    if g_lo < CONVERGED_H:
        return out
    hi = t_full + cap_h / SAFETY
    g_hi = gap(hi)
    w = hi
    if g_hi < 0:   # the root lies in [lo, hi]: false position (Illinois), the side with enough energy is kept
        side = 0
        for i in range(1, ITERATIONS + 1):
            out["iterations"] = i
            w = hi - g_hi * (hi - lo) / (g_hi - g_lo)
            g = gap(w)
            if abs(g) < CONVERGED_H:
                break
            if g > 0:
                lo, g_lo = w, g
                if side == 1:
                    g_hi /= 2
                side = 1
            else:
                hi, g_hi = w, g
                if side == -1:
                    g_lo /= 2
                side = -1
            w = hi
    lead_h = (w - t_full) * SAFETY
    out["p_eff_kw"] = round(mean(w), 2)
    out["reason"] = "throttle"
    if lead_h >= cap_h - 1e-9:
        lead_h, out["reason"] = cap_h, "capped"
    lead_min = math.ceil(lead_h * 60 - 1e-6)
    room_min = math.floor((departure - now - MIN_AHEAD).total_seconds() / 60.0)
    if lead_min > room_min:
        lead_min, out["reason"] = max(0, room_min), "now"
    out["lead_min"] = lead_min
    return out


def guard_reserve(guard: dict[str, Any] | None, now: datetime, until: datetime) -> tuple[dict[datetime, float] | None, str | None]:
    """The reserve the guard keeps free per quarter hour until `until`, or (None, why not).

    `guard` = {linked, mode, predictive, paused, windows, reserve_now_kw} as read from the guard's entities: its risk windows
    (start, end, high_kw, typical_kw) become the reserve the guard computes for them, the running quarter hour also takes the
    reserve the guard uses right now. why: no_guard, paused, guard_off (not active), predictive_off."""
    if not guard or not guard.get("linked"):
        return None, "no_guard"
    if guard.get("paused"):
        return None, "paused"
    if guard.get("mode") != "active":
        return None, "guard_off"
    if guard.get("predictive") is not True:
        return None, "predictive_off"
    first = _floor(now)
    out: dict[datetime, float] = {}
    for w in guard.get("windows") or []:
        try:
            start, end = _time(w.get("start")), _time(w.get("end"))
            spike = min(GUARD_RESERVE_CAP_KW, float(w.get("high_kw")) - float(w.get("typical_kw")))
        except (AttributeError, TypeError, ValueError):
            continue
        if start is None or end is None or spike < GUARD_RESERVE_MIN_KW:
            continue
        t = _floor(start)
        while t < end and t < until:
            if t >= first:
                out[t] = max(out.get(t, 0.0), round(spike, 2))
            t += QUARTER
    try:
        now_kw = float(guard.get("reserve_now_kw") or 0.0)
    except (TypeError, ValueError):
        now_kw = 0.0
    if now_kw > 0:
        out[first] = max(out.get(first, 0.0), now_kw)
    return out, None


def guard_plan(guard: dict[str, Any] | None, now: datetime, until: datetime
               ) -> tuple[dict[datetime, float], dict[datetime, float]] | None:
    """The guard's own reserve plan as (reserve, target) per quarter hour from now until `until`, or None: no plan (an older
    guard, nothing usable in it) or one computed more than `PLAN_MAX_AGE` ago - then the estimate (`guard_reserve`) is used.

    `guard["reserve_plan"]` = [{start, reserve_kw, target_kw}] (empty while the guard does not throttle ahead: no throttling
    expected, both results empty). A quarter hour the plan does not hold (before its first or after its last entry, a gap)
    takes the last target known from the plan (before the first: the first) and no reserve - never the estimate silently."""
    plan = (guard or {}).get("reserve_plan")
    if not isinstance(plan, list):
        return None
    at = _time((guard or {}).get("reserve_plan_computed_at"))
    if at is None or now - at > PLAN_MAX_AGE:
        return None
    entries: list[tuple[datetime, float, float]] = []
    for e in plan:
        try:
            start = _time(e.get("start"))
            entry = (_floor(start), max(0.0, float(e.get("reserve_kw") or 0.0)), float(e["target_kw"])) if start else None
        except (AttributeError, KeyError, TypeError, ValueError):
            entry = None
        if entry is not None:
            entries.append(entry)
    if plan and not entries:
        return None
    entries.sort(key=lambda e: e[0])
    reserve: dict[datetime, float] = {}
    targets: dict[datetime, float] = {}
    if not entries:
        return reserve, targets
    by_start = {e[0]: e for e in entries}
    last = entries[0][2]
    t = _floor(now)
    for s, _, target in entries:   # the target known last before now
        if s > t:
            break
        last = target
    while t < until:
        e = by_start.get(t)
        if e is not None:
            last = e[2]
            if e[1] > 0:
                reserve[t] = round(e[1], 3)
        targets[t] = last
        t += QUARTER
    return reserve, targets


def plan_source(guard: dict[str, Any] | None, now: datetime) -> str | None:
    """Where the reserve comes from: plan (the guard's reserve plan), estimate (from its risk windows), None (no guard)."""
    if not guard or not guard.get("linked"):
        return None
    return "plan" if guard_plan(guard, now, now) is not None else "estimate"


def quarter_power(now: datetime, until: datetime, max_kw: float, *, load: list[dict[str, Any]] | None, target_kw: float | None,
                  reserve: dict[datetime, float], others: dict[datetime, float] | None = None,
                  targets: dict[datetime, float] | None = None) -> dict[datetime, float]:
    """The power the guard leaves the car per quarter hour: below its target after the house (the typical value: the reserve
    stands for the spike), other cars' plans and the reserve; at most the wallbox maximum, never below 0. `targets`: the
    guard's target per quarter hour (its reserve plan) instead of the one `target_kw`."""
    known = {q["t"]: q for q in (load or []) if isinstance(q, dict) and q.get("t") is not None}
    out: dict[datetime, float] = {}
    t = _floor(now)
    while t < until:
        q = known.get(t) or {}
        house = q.get("typical") if q.get("typical") is not None else q.get("high")
        house = float(house) if house is not None else DEFAULT_HOUSE_KW
        house += max(0.0, float((others or {}).get(t, 0.0)))
        target = targets.get(t, target_kw) if targets is not None else target_kw
        p = max_kw if target is None else min(max_kw, float(target) - house - reserve.get(t, 0.0))
        out[t] = round(max(0.0, p), 3)
        t += QUARTER
    return out


def needs_grid(windows: list[dict[str, Any]] | None) -> bool:
    """Does the plan take energy from the grid (a window with more energy than the sun brings, as direct.in_grid_window)?
    Asked for the whole plan, not for now: the lead is written before the window begins."""
    for w in windows or []:
        try:
            if float(w.get("energy_kwh") or 0) - float(w.get("available_kwh") or 0) >= 0.1:
                return True
        except (AttributeError, TypeError, ValueError):
            continue
    return False


def throttle_lead(energy_kwh: float | None, departure: datetime | None, now: datetime, max_kw: float, efficiency: float, *,
                  guard: dict[str, Any] | None, load: list[dict[str, Any]] | None, target_kw: float | None,
                  windows: list[dict[str, Any]] | None, others: dict[datetime, float] | None = None,
                  cap_h: float = CAP_H) -> dict[str, Any]:
    """The lead with all its conditions: {lead_min, p_eff_kw, reason, source}. 0 with reason sun (no energy from the grid
    planned), no_guard / paused / guard_off / predictive_off (`guard_reserve`), no_forecast (no load forecast with a target),
    none for an empty reserve plan of the guard (no throttling expected), else `lead_time`.

    source (`plan_source`): plan - the guard's reserve plan gives the reserve and the target per quarter hour (`guard_plan`);
    estimate - an older guard or a plan older than an hour: the reserve from its risk windows, Plugwhen's `target_kw`."""
    def result(reason: str, source: str | None) -> dict[str, Any]:
        return {"lead_min": 0, "p_eff_kw": None, "reason": reason, "source": source}

    if not needs_grid(windows):
        return result("sun", None)
    if departure is None or departure <= now:
        return result("no_departure", None)
    source = plan_source(guard, now)
    reserve, why = guard_reserve(guard, now, departure)
    if reserve is None:
        return result(why, source)
    targets = None
    if source == "plan":
        reserve, targets = guard_plan(guard, now, departure)
        if not targets:
            return result("none", source)
    if (targets is None and target_kw is None) or not load:
        return result("no_forecast", source)
    power = quarter_power(now, departure, max_kw, load=load, target_kw=target_kw, reserve=reserve, others=others,
                          targets=targets)
    r = lead_time(energy_kwh, departure, now, max_kw, power, efficiency, cap_h)
    return {**{k: r[k] for k in ("lead_min", "p_eff_kw", "reason")}, "source": source}
