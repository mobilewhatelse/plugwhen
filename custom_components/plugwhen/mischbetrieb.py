"""Mixed mode of a next-trip wallbox (pure Python, no Home Assistant imports; docs: KONZEPT_SONNENAUSBAU_E_H, E).

A wallbox with its own "next trip" mode (the Fronius Wattpilot) gets the departure and the energy as before. In addition Plugwhen
uses the sun on purpose and puts the grid part into the quiet quarter hours it planned:

* sun quarter hours of the plan in the wallbox's sun mode (Eco), grid quarter hours in its grid mode (Default);
* from the latest start on (`flip_at`) the next-trip mode as the safety net: the wallbox keeps its promise for the departure even if
  the sun fails or Home Assistant stops;
* in between (no planned quarter hour) the base setting, next trip (decision of 01.12.2026).

One way: once next trip was switched on for a departure (the latest start, or the wallbox charges in next trip by itself), it stays
until the departure or the unplugging - every change of the mode in the middle of its own planning makes the wallbox stop and plan
again (field test 16.11.2026). A change between the other modes waits `MIN_DWELL` after the last switch (clouds), and a running
window ends at its end, not when the plan reads differently for a moment.

The memory lives with the other values of the mode 'direct' (persistent, keys without a "."): `mix_net`, `mix_state`, `mix_since`,
`mix_until`, `mix_switched`, `mix_net_for` (the departure the one way was set for: it ends there, also when the car stays plugged
in - review 01.12.2026).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from .direct import LEAD_MIN_AHEAD, MIN_KWH, quarter_kind
    from .plan import next_quarter
except ImportError:  # pragma: no cover
    from direct import LEAD_MIN_AHEAD, MIN_KWH, quarter_kind
    from plan import next_quarter

MIN_DWELL = timedelta(minutes=10)        # a switch between sun, grid and base waits this long after the last switch
MIN_DWELL_TO_SUN = timedelta(minutes=30)  # grid back to sun waits longer: more than a quarter hour (review fund 8, E10 clouds)
SAFETY_MARGIN = timedelta(minutes=20)    # next trip this much before the latest start
QUARTER = timedelta(minutes=15)
MIN_SUN_KW = 1.0                         # a quarter hour with real sun (horizon.MIN_SUN_KW)
SUN_CHOICES = ("sun_only", "sun_min")    # L11 (J): only sun / sun plus minimum current, per car
SUN_DEFAULT = "sun_only"
GRID_SLACK_KWH = 0.05                   # a grid window counts as delivered this close to its planned energy
GRID_KEYS = ("mix_grid_kwh", "mix_grid_c0", "mix_grid_s0", "mix_grid_until", "mix_grid_done")
NET_KEYS = ("mix_net_kwh", "mix_net_c0", "mix_net_done")   # the energy limit of the safety net without next trip (fund 3)
KEYS = ("mix_net", "mix_state", "mix_since", "mix_until", "mix_switched", "mix_net_for") + GRID_KEYS + NET_KEYS
SURPLUS_NEAR = timedelta(hours=1)        # a charge in next trip this close to the latest start is the wallbox's own start
MODE_KEY = {"sun": "mode_sun", "grid": "mode_grid", "net": "mode_trip", "base": "mode_trip"}   # state -> option of the wallbox
STATES = ("sun", "grid", "net", "base", "off")


def _utc(t: datetime) -> datetime:
    return t.astimezone(timezone.utc)


def _parse(x: Any) -> datetime | None:
    if isinstance(x, datetime):
        return x
    try:
        return datetime.fromisoformat(str(x)) if x else None
    except ValueError:
        return None


def reached(now: datetime, t: datetime | None) -> bool:
    """now >= t, as real time (two times of the same zone compare by the clock: on the night the clock goes back that is wrong)."""
    return t is not None and _utc(now) >= _utc(t)


def _in_zone(t_utc: datetime, like: datetime) -> datetime:
    return t_utc.astimezone(like.tzinfo) if like.tzinfo is not None else t_utc


def departure_written(by: datetime | None, lead_min: int | None, now: datetime) -> datetime | None:
    """The departure the wallbox was given: earlier by the start lead (vorhalt.py), but never a time that has passed (the same
    rule as `direct.trip_settings`). In real minutes, also on the nights the clock changes."""
    if by is None:
        return None
    moved = _in_zone(_utc(by) - timedelta(minutes=max(0, int(lead_min or 0))), by)
    return by if _utc(moved) < _utc(now + LEAD_MIN_AHEAD) else moved


def flip_at(dep_w: datetime | None, energy_kwh: float | None, max_kw: float, expected_start: datetime | None = None,
            margin: timedelta = SAFETY_MARGIN) -> datetime | None:
    """When next trip takes over: the latest start for the energy at the wallbox's power before the departure it was given (with
    the start lead), or the start the wallbox itself is expected at (learned, `wallbox_start`) if that is earlier - less a margin."""
    if dep_w is None or not energy_kwh or energy_kwh <= 0 or not max_kw or max_kw <= 0:
        return None
    latest = _utc(dep_w) - timedelta(hours=float(energy_kwh) / float(max_kw))
    if expected_start is not None:
        latest = min(latest, _utc(expected_start))
    return _in_zone(latest - margin, dep_w)


def wanted_mode(*, trip_due: bool, mix_net: bool, charging: bool, wb_mode: Any, mode_trip: Any, now: datetime,
                flip: datetime | None, kind: str | None, status: str | None, bonus: bool = False,
                surplus: bool = False) -> tuple[str, str]:
    """(state, why) - the first decision that applies wins (E 3; pause, "charge now" and a short gap of the state of charge come
    before it in the coordinator):

    1. no trip in the next 24 hours (or too little energy): off - the sun mode as before, the memory is cleared;
    3. next trip was switched on for this departure already: net (one way);
    4. the wallbox charges in next trip by itself: net - not when that is probably the sun's surplus in Plugwhen's own base
       setting (`surplus`, `trip_surplus`; review 01.12.2026, fund 5);
    5. the latest start is reached (or the plan cannot make it): net;
    6. a grid quarter hour of a planned plan: grid;
    7. a sun quarter hour: sun;
    7b. the sun bonus of the weekly full charge (G, `bonus`: a ticked day before its deadline, real sun now): sun, also where the
        plan needs no quarter hour - only sun, it never enters the energy for next trip;
    8. otherwise (between the windows, nothing planned): base, next trip."""
    if not trip_due:
        return "off", "no_trip"
    if mix_net:
        return "net", "latched"
    if charging and wb_mode is not None and wb_mode == mode_trip and not surplus:
        return "net", "wallbox_trip"
    if reached(now, flip):
        return "net", "flip"
    if status == "infeasible":
        return "net", "infeasible"
    if kind == "grid" and status == "planned":
        return "grid", "grid"
    if kind == "sun" and status == "planned":
        return "sun", "sun"
    if bonus:
        return "sun", "bonus"
    return "base", "gap"


def trip_surplus(state: str | None, sun_kw_now: float | None, now: datetime, flip: datetime | None) -> bool:
    """Is a charge in next trip probably the sun's surplus (review 01.12.2026, fund 5, the rest of B1)? Plugwhen itself put the
    wallbox into next trip as the base setting (`state` base: a gap between sun windows), the sun shines now and the latest start
    is more than `SURPLUS_NEAR` away. Then it neither starts the one way nor freezes the start lead; at night (no sun) or close to
    the latest start it is the wallbox's own start, as before."""
    if state != "base" or sun_kw_now is None or float(sun_kw_now) < MIN_SUN_KW:
        return False
    return flip is None or _utc(now) < _utc(flip) - SURPLUS_NEAR


def net_limit(mem: dict[str, Any], state: str, *, energy_kwh: float | None, counter: float | None,
              must_kwh: float | None) -> bool:
    """The energy limit of the safety net of a wallbox without next trip (review 01.12.2026, fund 3): the grid mode, start or on
    charge at full power until the departure. The net was started for `energy_kwh` (the energy for the departure at its latest
    start); it has done its part once the need for the departure (`must_kwh`) is below MIN_KWH or the wallbox counter shows that
    energy since its start. True: done (stays done until the net ends), then the plan's windows count again (the rest of a wish
    beyond the departure is no reason for full power). Other states forget the limit. Changes `mem` in place."""
    if state != "net":
        for k in NET_KEYS:
            mem.pop(k, None)
        return False
    if mem.get("mix_net_done"):
        return True
    if "mix_net_kwh" not in mem:
        mem["mix_net_kwh"] = round(float(energy_kwh), 3) if energy_kwh else None
        mem["mix_net_c0"] = counter
    done = must_kwh is not None and float(must_kwh) < MIN_KWH
    c0, kwh = mem.get("mix_net_c0"), mem.get("mix_net_kwh")
    if not done and c0 is not None and counter is not None and kwh is not None and float(counter) >= float(c0):
        done = float(counter) - float(c0) >= float(kwh) - GRID_SLACK_KWH
    if done:
        mem["mix_net_done"] = True
    return done


def exec_target(variant: str | None, state: str, caps: dict[str, Any]) -> Any:
    """What a wallbox without next trip does in a state of the execution core (KONZEPT_ALLE_WALLBOXEN L3, L4): `mode` - the
    option of its mode select (grid mode in grid and in the safety net, else the sun mode); `buttons`/`switch` - True (start, on)
    in grid and in the safety net, else False (stop, off). Sun, base and off are the same setting: a change between them
    switches nothing and so never counts for the minimum time (review 01.12.2026, point 8)."""
    on = state in ("grid", "net")
    if variant == "mode":
        return caps.get("mode_grid") if on else caps.get("mode_sun")
    return on


def kernel_due(want: float | None, by: datetime | None, now: datetime, plan: dict[str, Any] | None) -> bool:
    """Is there something to charge for the execution core of a wallbox without next trip? An energy known: at least MIN_KWH
    before a departure ahead (no 24 hours, that is a limit of the next-trip time of day). No energy known: as long as the plan
    still has a grid quarter hour (never fewer than before the core); the same without a departure. False ends the safety net
    too (the target is reached)."""
    if want is not None and by is not None:
        return float(want) >= MIN_KWH and not reached(now, by)
    return next_grid(plan, now) is not None or quarter_kind(plan, now) is not None   # an older plan: its window now


def sun_min_on(choice: str | None, variant: str | None, state: str, sun_kw_now: float | None, possible: bool) -> bool:
    """L11 (KONZEPT_ALLE_WALLBOXEN, J): does the choice "sun plus minimum current" apply now? Then the wallbox charges with its
    minimum current instead of only with the sun: a next-trip or mode wallbox in its grid mode in a sun quarter hour (state sun), a
    wallbox without a sun mode of its own (start/stop, switch) started between the windows (state base or sun) - also when the
    sun is gone for a moment, not where the forecast now is below `MIN_SUN_KW`. Only with a current setting (`possible`: H can
    set the minimum), never in place of grid, next trip or when nothing is to be charged (off). Default: only sun."""
    if choice != "sun_min" or not possible or sun_kw_now is None or float(sun_kw_now) < MIN_SUN_KW:
        return False
    if variant in ("trip", "mode"):
        return state == "sun"
    return state in ("base", "sun")


def clear(mem: dict[str, Any]) -> None:
    for k in KEYS:
        mem.pop(k, None)


def release(mem: dict[str, Any], now: datetime) -> bool:
    """End the one way at the departure it was set for (`mix_net_for`): the car stayed plugged in, the next departure is planned
    afresh. True if the memory was cleared. A one way without its departure (an older store) stays as before."""
    dep = _parse(mem.get("mix_net_for"))
    if mem.get("mix_net") and dep is not None and reached(now, dep):
        clear(mem)
        return True
    return False


def settle(mem: dict[str, Any], wanted: str, now: datetime, until: datetime | None, dep: datetime | None = None,
           ended: bool = False) -> str:
    """The state to switch to, from the wanted one and the memory `mem` (changed in place). Next trip is never held back. A
    window that runs (sun or grid) keeps its state until its end (`until` of when it began; a sun window never against the
    grid; a grid window that delivered its energy, `ended` from `grid_window`, not either), and a change between sun, grid and
    base waits `MIN_DWELL` after the last switch Plugwhen made (`mix_switched`, set by the caller when the mode was written),
    grid back to sun `MIN_DWELL_TO_SUN` (clouds: a plan that changes the kind every quarter hour must not switch the wallbox every
    15 minutes; Default charges on and uses the sun too). Without a time in the memory (a restart, an older store) nothing is
    held."""
    cur, asked = mem.get("mix_state"), wanted
    if wanted == "off":
        clear(mem)
        return "off"
    if wanted == "net":
        if cur != "net":
            mem["mix_since"] = now.isoformat()
        mem.update(mix_net=True, mix_state="net")
        if dep is not None and not mem.get("mix_net_for"):
            mem["mix_net_for"] = dep.isoformat()   # the departure this one way is for (`release`)
        mem.pop("mix_until", None)
        return "net"
    # a running window ends at its end - except a sun window when the plan wants the grid now: holding Eco against it would leave
    # the grid energy out (review 01.12.2026); the minimum time below still applies
    if (cur in ("sun", "grid") and wanted != cur and not (cur == "sun" and wanted == "grid")
            and not (cur == "grid" and ended)):
        held = _parse(mem.get("mix_until"))
        if held is not None and not reached(now, held):
            wanted = cur   # the running window ends at its end
    if cur in ("sun", "grid", "base") and wanted != cur:
        switched = _parse(mem.get("mix_switched"))
        dwell = MIN_DWELL_TO_SUN if (cur == "grid" and wanted == "sun") else MIN_DWELL
        if switched is not None and _utc(now) - _utc(switched) < dwell:
            wanted = cur   # clouds: not again within a few minutes
    if wanted != cur:
        mem["mix_state"], mem["mix_since"] = wanted, now.isoformat()
        mem.pop("mix_until", None)
    if wanted == asked and wanted in ("sun", "grid") and until is not None:
        held = _parse(mem.get("mix_until"))
        if held is None or _utc(until) > _utc(held):
            mem["mix_until"] = until.isoformat()   # the window may grow, never shrink while it runs
    mem.setdefault("mix_net", False)
    return wanted


def run_kwh(plan: dict[str, Any] | None, now: datetime, until: datetime | None) -> float:
    """The energy the plan puts into the grid quarter hours from now (the running one from now on) to `until`."""
    quarters = (plan or {}).get("quarters") or {}
    kinds = (plan or {}).get("quarter_kinds")
    q0 = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    total = 0.0
    for t, kw in quarters.items():
        if _utc(t) < _utc(q0) or (until is not None and _utc(t) >= _utc(until)):
            continue
        if kinds is not None and kinds.get(t) != "grid":
            continue
        frac = 1.0 if t != q0 else max(0.0, min(1.0, (_utc(q0 + QUARTER) - _utc(now)).total_seconds() / 900.0))
        total += float(kw) * 0.25 * frac
    return total


def _forget_grid(mem: dict[str, Any]) -> None:
    for k in GRID_KEYS:
        mem.pop(k, None)


def grid_window(mem: dict[str, Any], wanted: str, now: datetime, plan: dict[str, Any] | None, until: datetime | None, *,
                counter: float | None, soc: float | None, capacity: float, efficiency: float) -> str:
    """The energy limit of a grid window (review B3): the grid mode (Default, start, on) charges at the wallbox's power, the plan
    counted with less. At its beginning the window notes the energy the plan puts into it (`run_kwh`), the wallbox counter and the
    state of charge; once that energy is in (counter, else the state of charge), it ends: base until the run's end, also when the
    plan still reads grid (a car that does not report its state of charge: the need does not fall) and also against the hold of
    the running window (the caller passes `ended` to `settle`). Neither a counter nor a state of charge: no limit (H sets the
    current, if on). Returns the wanted state, "base" in place of "grid" when the window is done; changes `mem` in place."""
    active = wanted == "grid" or mem.get("mix_state") == "grid"
    if not active or wanted in ("net", "off"):
        _forget_grid(mem)
        return wanted
    held = _parse(mem.get("mix_grid_until"))
    if "mix_grid_kwh" in mem and wanted == "grid" and held is not None and reached(now, held) and mem.get("mix_grid_done"):
        _forget_grid(mem)   # the run it was for is over: the next grid run is a window of its own
    if "mix_grid_kwh" not in mem:
        if wanted != "grid":
            return wanted
        kwh = run_kwh(plan, now, until)
        mem["mix_grid_kwh"] = round(kwh, 3) if kwh > GRID_SLACK_KWH else None   # no energy in the plan: no limit
        mem["mix_grid_c0"], mem["mix_grid_s0"] = counter, soc
        mem["mix_grid_until"] = until.isoformat() if until is not None else None
        mem.pop("mix_grid_done", None)
    elif wanted == "grid" and until is not None and (held is None or _utc(until) > _utc(held)) and not mem.get("mix_grid_done"):
        mem["mix_grid_until"] = until.isoformat()
    if not mem.get("mix_grid_done") and mem.get("mix_grid_kwh") is not None:
        delivered = None
        c0, s0 = mem.get("mix_grid_c0"), mem.get("mix_grid_s0")
        if c0 is not None and counter is not None and float(counter) >= float(c0):
            delivered = float(counter) - float(c0)
        elif s0 is not None and soc is not None and capacity and efficiency:
            delivered = max(0.0, float(soc) - float(s0)) / 100.0 * float(capacity) / max(0.1, float(efficiency))
        if delivered is not None and delivered >= float(mem["mix_grid_kwh"]) - GRID_SLACK_KWH:
            mem["mix_grid_done"] = True
    if mem.get("mix_grid_done"):
        return "base" if wanted == "grid" else wanted
    return wanted


def kind_until(plan: dict[str, Any] | None, now: datetime) -> datetime | None:
    """The end of the run of quarter hours of the same kind as now (sun or grid), None if nothing is planned now."""
    kind = quarter_kind(plan, now)
    if kind is None:
        return None
    kinds = (plan or {}).get("quarter_kinds")
    if kinds is None:   # an older plan: the window that runs
        return next((w["end"] for w in (plan or {}).get("windows") or [] if w["start"] <= now < w["end"]), None)
    t = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    while kinds.get(t) == kind:
        t = next_quarter(t)   # real quarter hours, also on the nights the clock changes
    return t


def next_grid(plan: dict[str, Any] | None, now: datetime) -> datetime | None:
    """The start of the first grid quarter hour that has not ended yet (the running one counts), None without one."""
    kinds = (plan or {}).get("quarter_kinds") or {}
    starts = [t for t, k in kinds.items() if k == "grid" and _utc(t + QUARTER) > _utc(now)]
    return min(starts, key=_utc) if starts else None


def safety_view(kind: str | None, wb_mode: Any, mode_trip: Any) -> tuple[bool, bool]:
    """(a planned window counts for a stall, the wallbox decides itself) for the safety check: a stall only in a grid quarter hour
    (a cloud in a sun window is normal), and "trip" only while the wallbox is in next trip (or its mode cannot be read, as before)."""
    return kind == "grid", wb_mode is None or wb_mode == mode_trip


def view(mem: dict[str, Any], state: str, now: datetime, flip: datetime | None, plan: dict[str, Any] | None,
         modes: dict[str, Any]) -> dict[str, Any]:
    """The attribute `mix` of the plan sensor (only shown)."""
    if state == "off":
        return {"state": "off"}
    switched = _parse(mem.get("mix_switched"))
    dwell = switched + MIN_DWELL if switched is not None and _utc(switched + MIN_DWELL) > _utc(now) else None
    grid = next_grid(plan, now) if state != "net" else None
    return {"state": state, "since": mem.get("mix_since"), "flip_at": flip.isoformat() if flip else None,
            "dwell_until": dwell.isoformat() if dwell else None,
            "sun_until": mem.get("mix_until") if state == "sun" else None,
            "grid_from": grid.isoformat() if grid else None, "modes": dict(modes)}
