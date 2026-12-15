"""Mode 'direct': Plugwhen controls the wallbox itself (pure Python). What it does depends on what the wallbox can:

* **trip** - the wallbox has its own "next trip" mode (departure time + energy), e.g. the Fronius Wattpilot: Plugwhen only fills in
  the departure and the energy and switches to that mode when charging is needed for a departure within 24 hours. The wallbox keeps
  using the sun first and charges the rest in time. Afterwards the mode it had before is restored.
* **mode** - a mode select with a sun mode (eco) and a grid mode (default/standard): during Plugwhen's planned grid windows the grid
  mode, afterwards back to what it was.
* **buttons** - only start/stop: start at the beginning of a planned grid quarter hour run, stop at its end. Such a wallbox has
  no sun mode Plugwhen knows (`sun_exec` False): in the mode direct its plan is made without the forecast, grid only.
* **switch** - a generic wallbox with a switch on/off (found by its name, or chosen by hand per car, KONZEPT_ALLE_WALLBOXEN L5):
  on in the grid quarter hours and in the safety net, else off; like buttons without a sun of its own.

The sun mode of the wallbox stays in charge; Plugwhen only fills the gap the sun leaves before a departure. Only what Plugwhen set
itself is ever changed back: if the user changes the wallbox in between, Plugwhen leaves it alone. The quarter-hour peak guard still
has the last word.

The capabilities are found on the wallbox's device (no settings needed): `detect` gets the entities of that device.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

TRIP_HORIZON = timedelta(hours=24)   # a wallbox's "next trip" is a time of day: only for a departure within 24 hours
TRIP_EDGE = timedelta(minutes=30)    # ... less this: a time of day just before now is "today, passed" (field 15.12.2026)
TRIP_NEAR = timedelta(minutes=10)    # no new next trip this close before a departure (a start there gives nothing)
MIN_KWH = 0.5
TRIP_RESEND_KWH = 1.5   # the energy is written again only if the need differs this much from what charging explains
LEAD_MIN_AHEAD = timedelta(minutes=1)   # a departure moved by the lead stays at least this far after now (minutes on the wallbox)
SOC_GAP_GRACE = timedelta(minutes=10)   # a state of charge that is gone for less than this is a hiccup: the wallbox keeps what it has

_TRIP = re.compile(r"next.?trip|n(ä|ae)chste.?fahrt|abfahrt", re.IGNORECASE)
_SUN = re.compile(r"\beco\b|pv|sonne|solar|surplus|überschuss", re.IGNORECASE)
_GRID = re.compile(r"default|standard|normal|sofort|fast|immediate", re.IGNORECASE)
_CURRENT = re.compile(r"strom|current|ampere|amp", re.IGNORECASE)   # also "ladestrom", "max_ladestrom", "charging_current"
_AMPS = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*A\s*$")
# a generic wallbox (L5): a switch that lets the wallbox charge; never a lock, a phase switch, a light or an LED
_SWITCH = re.compile(r"laden|charging|charge|allow|freigabe|enable", re.IGNORECASE)
_NOT_SWITCH = re.compile(r"lock|sperre|phase|light|licht|(^|[._])led($|_)", re.IGNORECASE)


def _num(x: Any) -> int | float | None:
    """A number from an attribute (whole numbers as int, so 6 A shows as 6), else None."""
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else f


def _current(e: dict[str, Any]) -> dict[str, Any] | None:
    """The charging current setting, if `e` is one: a number in A with a name like current/ampere/ladestrom, or a list whose
    entries are all in A ("6 A", "8 A"; kept as `current_options`, they are written as they are). Found and shown (V2); written
    only with the switch "charging current to plan" (ladestrom.py, H)."""
    eid, dom = e.get("entity_id", ""), e.get("domain")
    if dom == "number" and (e.get("unit") or "") in ("A", "a") and _CURRENT.search(eid):
        return {"current": eid, "current_kind": "number", "current_min": _num(e.get("min")), "current_max": _num(e.get("max")),
                "current_step": _num(e.get("step"))}
    opts = [str(o) for o in e.get("options") or []]
    if dom in ("select", "input_select") and opts and all(_AMPS.match(o) for o in opts):
        amps = sorted(_num(_AMPS.match(o).group(1).replace(",", ".")) for o in opts)
        return {"current": eid, "current_kind": "select", "current_min": amps[0], "current_max": amps[-1], "current_step": None,
                "current_options": opts}
    return None


def detect(entities: list[dict[str, Any]], guard_current: set[str] | None = None) -> dict[str, Any]:
    """What the wallbox offers. `entities` = [{"entity_id", "domain", "options", "unit", "min", "max", "step"}] of the wallbox's
    device. Returns {"variant": "trip" | "mode" | "buttons" | "switch" | None, and the entities and option names found}; the charging
    current setting as `current`, `current_kind` (number/select), `current_min`, `current_max`, `current_step`,
    `current_source` (device, or guard: the quarter-hour peak guard regulates that entity of this wallbox, it wins),
    `current_ambiguous` (several candidates and none of them the guard's: shown, but never written).
    `guard_current`: the current entities the guard regulates (of any wallbox)."""
    out: dict[str, Any] = {"variant": None}
    currents = [c for c in (_current(e) for e in entities) if c]
    pick = next((c for c in currents if c["current"] in (guard_current or set())), None)
    if pick is not None:
        out.update(pick, current_source="guard", current_ambiguous=False)
    elif currents:
        out.update(currents[0], current_source="device", current_ambiguous=len(currents) > 1)
    for e in entities:
        eid, dom, opts = e.get("entity_id", ""), e.get("domain"), [str(o) for o in e.get("options") or []]
        if _current(e):
            continue
        if dom == "select" and opts and "mode" not in out:
            trip = next((o for o in opts if _TRIP.search(o)), None)
            sun = next((o for o in opts if _SUN.search(o)), None)
            grid = next((o for o in opts if _GRID.search(o)), None)
            if sun and (trip or grid):
                out.update(mode=eid, mode_trip=trip, mode_sun=sun, mode_grid=grid)
        elif dom == "time" and _TRIP.search(eid) and "trip_time" not in out:
            out["trip_time"] = eid
        elif (dom == "number" and (e.get("unit") or "").lower() in ("wh", "kwh") and re.search(r"fahrt|trip|next", eid, re.IGNORECASE)
              and "trip_energy" not in out):
            out["trip_energy"], out["trip_energy_unit"] = eid, e.get("unit")
        elif dom == "button" and re.search(r"start", eid, re.IGNORECASE) and not re.search(r"neustart|restart|reboot", eid, re.IGNORECASE):
            out.setdefault("start", eid)
        elif dom == "button" and re.search(r"stop", eid, re.IGNORECASE):
            out.setdefault("stop", eid)
        elif dom == "switch" and _SWITCH.search(eid.split(".", 1)[-1]) and not _NOT_SWITCH.search(eid.split(".", 1)[-1]):
            out.setdefault("switch", eid)
    if out.get("mode") and out.get("mode_trip") and out.get("trip_time") and out.get("trip_energy"):
        out["variant"] = "trip"
    elif out.get("mode") and out.get("mode_grid"):
        out["variant"] = "mode"
    elif out.get("start") and out.get("stop"):
        out["variant"] = "buttons"
    elif out.get("switch"):
        out["variant"] = "switch"
    # can the wallbox charge with the sun by itself (a sun mode Plugwhen switches to)? Start/stop only cannot: Plugwhen presses
    # start in grid quarter hours only, so the plan for it must not count on the sun (KONZEPT_ALLE_WALLBOXEN L2)
    out["sun_exec"] = out["variant"] in ("trip", "mode")
    return out


def manual_caps(found: dict[str, Any], switch: str | None, current: dict[str, Any] | None) -> dict[str, Any]:
    """The choice by hand per car (L5) wins over what was found on the device. `switch`: a switch or input_boolean that lets
    the wallbox charge - the wallbox is then a generic one (variant switch, no sun of its own), whatever the device offers
    besides. `current`: a number, input_number or a list in A ({"entity_id", "domain", "options", "min", "max", "step"}): the
    charging current setting for H (source manual). Something that is no current setting is left out (nothing is guessed)."""
    out = dict(found)
    if switch:
        out = {k: v for k, v in out.items() if k.startswith("current")}
        out.update(variant="switch", switch=switch, sun_exec=False)
    if current:
        dom = current.get("domain")
        pick = None
        if dom in ("number", "input_number"):
            pick = {"current": current.get("entity_id"), "current_kind": "number", "current_min": _num(current.get("min")),
                    "current_max": _num(current.get("max")), "current_step": _num(current.get("step"))}
        elif dom in ("select", "input_select"):
            pick = _current(current)
        if pick is not None:
            out = {k: v for k, v in out.items() if not k.startswith("current")}
            out.update(pick, current_source="manual", current_ambiguous=False)
    return out


def trip_settings(charge_kwh: float | None, departure: datetime | None, now: datetime, unit: str | None,
                  lead_min: int = 0, written: bool = False) -> dict[str, Any] | None:
    """What to write into the wallbox's next-trip settings, or None (nothing needed in the next 24 hours: back to the sun mode).
    `lead_min`: the departure goes to the wallbox that much earlier, so it starts early enough for an expected throttling
    (vorhalt.py). Never a time that has passed: the wallbox would take a time of day before now for tomorrow's.
    Field 15.12.2026: right after a departure the next one at the same time tomorrow is nearly 24 hours ahead, its time of day
    ("07:00" at 07:00:48) just before now - the Wattpilot charged at once. So only a departure up to TRIP_HORIZON - TRIP_EDGE
    ahead, and no new next trip in the last TRIP_NEAR minutes before a departure (a start there gives nothing, the warning
    "too late" says it); one `written` before for it keeps running."""
    if not charge_kwh or charge_kwh < MIN_KWH or departure is None or not (now < departure <= now + TRIP_HORIZON - TRIP_EDGE):
        return None
    if departure - now < TRIP_NEAR and not written:
        return None
    energy = round(charge_kwh * 1000) if (unit or "").lower() == "wh" else round(charge_kwh, 1)
    # in real minutes (UTC): on the night the clock changes a wall-clock difference is an hour off (Sonnenausbau E 4, case 12)
    moved = (departure.astimezone(timezone.utc) - timedelta(minutes=max(0, int(lead_min or 0)))).astimezone(departure.tzinfo)
    if moved < now + LEAD_MIN_AHEAD:
        moved = departure
    return {"time": moved.strftime("%H:%M:00"), "energy": energy}


def trip_energy_due(new_kwh: float, written: dict[str, Any] | None, soc_now: float | None, capacity_kwh: float,
                    efficiency: float) -> bool:
    """Must the next-trip energy be written again?

    The need falls while the car charges. Every new value makes a wallbox like the Wattpilot stop and plan again (field test
    16.11.2026: ten stops in 80 minutes, a third of the time lost). So a lower value that the charging since the last write explains
    is not written; a real change of the need (a new departure, the weekly full charge starts or ends, the car was driven) is.
    `written` = {"kwh", "soc"} of the last write, or None."""
    if not written or written.get("kwh") is None:
        return True
    charged = 0.0
    if soc_now is not None and written.get("soc") is not None:
        charged = max(0.0, float(soc_now) - float(written["soc"])) / 100.0 * capacity_kwh / max(0.1, efficiency)
    expected = max(0.0, float(written["kwh"]) - charged)
    return abs(float(new_kwh) - expected) >= TRIP_RESEND_KWH


def soc_gap_hold(mine: dict[str, Any], soc: float | None, now: datetime, grace: timedelta = SOC_GAP_GRACE,
                 written: bool | None = None) -> bool:
    """True while the state of charge is unknown only for a moment and something was written already: nothing is written then.

    Field test 23.11.2026, 06:01:45: the state of charge was `unavailable` for two seconds in the middle of a charge. The need
    without it counts from 0 % (38.5 kWh), that was written, and right after it the real rest (8.7 kWh) - the Wattpilot had
    delivered 17.5 kWh in this charge already, took 8.7 kWh as done and stopped. A gap up to `grace` keeps everything as it was;
    a longer one behaves as before. `mine` keeps when the gap began (key "soc_none_since"). `written`: something was written
    (default: next-trip values; mode/buttons/switch: the execution core switched, review 2 01.12.2026, B)."""
    if soc is not None:
        mine.pop("soc_none_since", None)
        return False
    since = mine.get("soc_none_since")
    try:
        start = datetime.fromisoformat(str(since)) if since else None
    except ValueError:
        start = None
    if start is None:
        start = now
        mine["soc_none_since"] = now.isoformat()
    done = bool(mine.get("trip_written")) if written is None else written
    return done and now - start < grace


def trip_session(mine: dict[str, Any], soc: float | None, plugged: bool | None) -> float | None:
    """The state of charge at the start of this charge (this plugging in, while next-trip values are written): what the wallbox
    has delivered since is counted from it. Ends when the car is unplugged; None = not known yet."""
    if plugged is False:
        mine.pop("trip_soc0", None)
        return None
    if mine.get("trip_soc0") is None and soc is not None:
        mine["trip_soc0"] = float(soc)
    return mine.get("trip_soc0")


def below_delivered(new_kwh: float, soc0: float | None, soc_now: float | None, capacity_kwh: float, efficiency: float) -> bool:
    """True if `new_kwh` is less than the wallbox has delivered in this charge already: such a value is never written. A wallbox
    that counts the next-trip energy from the start of the charge (the Wattpilot, as seen on 23.11.2026) takes it as done and
    stops. Raising, or keeping, is always possible."""
    if soc0 is None or soc_now is None:
        return False
    delivered = max(0.0, float(soc_now) - float(soc0)) / 100.0 * capacity_kwh / max(0.1, efficiency)
    return delivered >= MIN_KWH and float(new_kwh) < delivered


def trip_energy_write_ok(mine: dict[str, Any], kwh: float, soc: float | None, plugged: bool | None, capacity_kwh: float,
                         efficiency: float) -> bool:
    """Must the next-trip energy `kwh` be written now (the value on the wallbox differs)? Not for charging progress alone
    (`trip_energy_due`), and never below what this charge delivered already (`below_delivered`). `mine` holds the last write
    ("trip_written") and the start of the charge ("trip_soc0")."""
    if not trip_energy_due(kwh, mine.get("trip_written"), soc, capacity_kwh, efficiency):
        return False
    return not below_delivered(kwh, trip_session(mine, soc, plugged), soc, capacity_kwh, efficiency)


def trip_energy_written(mine: dict[str, Any], kwh: float, soc: float | None, plugged: bool | None) -> None:
    """Remember a write of the next-trip energy (and the start of the charge it belongs to)."""
    mine["trip_written"] = {"kwh": kwh, "soc": soc}
    trip_session(mine, soc, plugged)


def in_grid_window(windows: list[dict[str, Any]] | None, now: datetime) -> bool:
    """True while a planned window takes energy from the grid (more energy planned than the sun brings)."""
    for w in windows or []:
        try:
            start, end = w["start"], w["end"]
        except (KeyError, TypeError):
            continue
        if start <= now < end and float(w.get("energy_kwh") or 0) - float(w.get("available_kwh") or 0) >= 0.1:
            return True
    return False


def quarter_kind(plan: dict[str, Any] | None, now: datetime) -> str | None:
    """The kind of the planned quarter hour containing `now`: "sun", "grid", or None (nothing planned then).

    The plan merges sun and grid quarter hours next to each other into one window (the grid part lies behind the sun on
    purpose), so a window as a whole says "grid" in its sun hours too (`in_grid_window`). Who switches the wallbox asks this.
    A plan without the kinds (an older shape) counts its windows as a whole, as before."""
    if not plan:
        return None
    kinds = plan.get("quarter_kinds")
    if kinds is None:
        windows = plan.get("windows")
        if in_grid_window(windows, now):
            return "grid"
        running = any(isinstance(w, dict) and w.get("start") is not None and w["start"] <= now < w["end"] for w in windows or [])
        return "sun" if running else None
    q = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    return kinds.get(q)


def next_action(current: Any, wanted: Any, set_by_us: Any, original: Any) -> tuple[str | None, Any]:
    """('set', value) | ('restore', original) | (None, reason). `wanted` None = Plugwhen wants nothing (give back).
    Only what Plugwhen set itself is changed: if the value is neither ours nor untouched, the user changed it - leave it."""
    if wanted is not None:
        if current == wanted:
            return None, "same"
        if set_by_us is None or current == set_by_us:
            return "set", wanted
        return None, "user_changed"
    if set_by_us is not None and current == set_by_us and original is not None and original != current:
        return "restore", original
    return None, "nothing"
