"""Pre-climatising before the departure (0.11.0, experimental, default off).

Some cars offer an action in Home Assistant that starts heating or cooling the cabin. Plugwhen can press it a set time before
the departure (default 30 minutes), only while the car is home and plugged in (so the energy comes from the grid, not from the
battery), at most once per departure and never after it. No maker is named anywhere: the user picks any entity
(button: press; switch, climate, input_boolean: turn on; script: run) or any action "domain.service" with a target entity.

Temperature condition (setting of the car): always (default) / only when cold (outdoor temperature below the threshold,
default 0 degrees C; unknown temperature = no start) / off. A switch entity turns the whole feature on and off at any time
(default off), a number entity holds the threshold.

Pure functions: the coordinator reads the states and calls the services (coordinator._preclim_step)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

MODES = ["always", "cold", "off"]
DEFAULT_MODE = "always"
DEFAULT_LEAD_MIN = 30
LEAD_MIN = 5
LEAD_MAX = 90
DEFAULT_THRESHOLD_C = 0.0
THRESHOLD_MIN_C = -20.0
THRESHOLD_MAX_C = 25.0
SAME_DEPARTURE = timedelta(minutes=LEAD_MAX)   # a departure moved by less than this is the same one (no second start)
STOP_AFTER = timedelta(minutes=15)              # car still plugged in this long after the departure: stop (if a stop is set)

STATES = ["off", "planned", "start", "started", "failed", "skipped"]
REASONS = ["switched_off", "setting_off", "no_action", "no_departure", "learned_departure", "after_departure", "not_home",
           "not_plugged", "driving", "unavailable", "warm", "temp_unknown"]

_START = {"button": "press", "switch": "turn_on", "climate": "turn_on", "input_boolean": "turn_on", "script": "turn_on"}
_STOP = {"button": "press", "switch": "turn_off", "climate": "turn_off", "input_boolean": "turn_off", "script": "turn_on"}


def action(entity_id: str | None, service: str | None = None, stop: bool = False) -> tuple[str, str, dict[str, Any]] | None:
    """(domain, service, data) to call for `entity_id`: the action "domain.service" if one is given (target entity, no data),
    else by the entity's kind. None = nothing that can be called."""
    eid = str(entity_id or "").strip()
    if not eid or "." not in eid:
        return None
    srv = str(service or "").strip()
    if srv:
        dom, _, name = srv.partition(".")
        return (dom, name, {"entity_id": eid}) if dom and name else None
    dom = eid.split(".", 1)[0]
    name = (_STOP if stop else _START).get(dom)
    return (dom, name, {"entity_id": eid}) if name else None


def _when(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def same_departure(a: datetime | None, b: Any) -> bool:
    b = _when(b)
    return a is not None and b is not None and abs(a - b) < SAME_DEPARTURE


def _clamp(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        return min(hi, max(lo, float(value)))
    except (TypeError, ValueError):
        return default


def decide(now: datetime, *, enabled: bool, mode: str | None, threshold_c: Any, temp_c: float | None, departure: datetime | None,
           source: str | None, learned_ok: bool, lead_min: Any, home: bool | None, plugged: bool | None, driving: bool,
           action_state: str, done: dict[str, Any] | None) -> dict[str, Any]:
    """What to do now: {"state", "reason", "start_at", "departure", "temp_c"}. state "start" = call the action now.
    `action_state`: "ok", "missing" (nothing set), "unsupported" (cannot be called), "unavailable" (entity not there).
    `done`: the record of the last start ({"dep", "state": started|failed, ...}), kept over a restart."""
    mode = mode if mode in MODES else DEFAULT_MODE
    lead = timedelta(minutes=_clamp(lead_min, LEAD_MIN, LEAD_MAX, DEFAULT_LEAD_MIN))
    out: dict[str, Any] = {"state": "off", "reason": None, "start_at": None,
                           "departure": departure.isoformat() if departure else None, "temp_c": temp_c}
    if not enabled:
        return {**out, "reason": "switched_off"}
    if mode == "off":
        return {**out, "reason": "setting_off"}
    if action_state in ("missing", "unsupported"):
        return {**out, "reason": "no_action"}
    if done and done.get("state") in ("started", "failed") and same_departure(departure, done.get("dep")):
        return {**out, "state": done["state"], "start_at": done.get("at")}

    def skipped(reason: str) -> dict[str, Any]:
        return {**out, "state": "skipped", "reason": reason}

    if departure is None:
        return skipped("no_departure")
    if source == "learned" and not learned_ok:
        return skipped("learned_departure")
    if now >= departure:
        return skipped("after_departure")
    start_at = departure - lead
    out["start_at"] = start_at.isoformat()
    if now < start_at:
        return {**out, "state": "planned"}
    if driving:
        return skipped("driving")
    if home is False:
        return skipped("not_home")
    if plugged is not True:
        return skipped("not_plugged")
    if action_state != "ok":
        return skipped("unavailable")
    if mode == "cold":
        if temp_c is None:
            return skipped("temp_unknown")
        if not temp_c < _clamp(threshold_c, THRESHOLD_MIN_C, THRESHOLD_MAX_C, DEFAULT_THRESHOLD_C):
            return skipped("warm")
    return {**out, "state": "start"}


def should_stop(now: datetime, *, done: dict[str, Any] | None, enabled: bool, departure: datetime | None, plugged: bool | None,
                home: bool | None, has_stop: bool) -> bool:
    """Call the stop action once: only after a start of Plugwhen's, only with a stop action set, only while the car is still
    plugged in at home (a car that left stops on its own), and when the feature was switched off, the departure is gone or
    moved far, or the car is still here STOP_AFTER past the departure."""
    if not has_stop or not done or done.get("state") != "started" or done.get("stopped"):
        return False
    if plugged is not True or home is False:
        return False
    dep = _when(done.get("dep"))
    if dep is None:
        return False
    if not enabled:
        return True
    if now < dep and not same_departure(departure, dep):
        return True
    return now >= dep + STOP_AFTER
