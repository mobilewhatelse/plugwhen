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

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from .dienst import blocked_service
except ImportError:  # pragma: no cover
    from dienst import blocked_service

MODES = ["always", "cold", "off"]
DEFAULT_MODE = "always"
CHOICES = ["always", "cold"]   # the select "Pre-climatise at" in the dashboard; "off" is the switch


def start_choice(restored: str | None, form: str | None) -> str | None:
    """Start value of the select: the last choice (kept over a restart), else the form's value. None for the old form value
    "off" not chosen over yet: then the form still counts (behaviour unchanged) until a choice is made in the dashboard."""
    if restored in CHOICES:
        return restored
    form = form or DEFAULT_MODE
    return form if form in CHOICES else None


def effective_mode(choice: str | None, form: str | None) -> str:
    """The mode used: the select's choice, without one the form's value (always, cold or off)."""
    if choice in CHOICES:
        return choice
    return form if form in MODES else DEFAULT_MODE


DEFAULT_LEAD_MIN = 30
LEAD_MIN = 5
LEAD_MAX = 90
DEFAULT_THRESHOLD_C = 0.0
THRESHOLD_MIN_C = -20.0
THRESHOLD_MAX_C = 25.0
SAME_DEPARTURE = timedelta(minutes=LEAD_MAX)   # a departure moved by less than this is the same one (no second start)
STOP_AFTER = timedelta(minutes=15)              # car still plugged in this long after the departure: stop (if a stop is set)
STOP_WINDOW = timedelta(minutes=15)             # review W1: no stop later than the departure + STOP_AFTER + this (3 runs)
MOVED_RUNS = 2                                  # review W2: a moved departure stops only when seen in this many runs in a row
UNAVAILABLE_TELL = timedelta(minutes=10)        # review M2: the action missing this long: one message, tried again until the departure
CALL_TIMEOUT_S = 30                             # review M1: a car's cloud that does not answer counts as a failure

STATES = ["off", "planned", "start", "started", "stopped", "failed", "skipped"]
REASONS = ["switched_off", "setting_off", "paused", "no_action", "unsupported", "no_departure", "learned_departure",
           "after_departure", "not_home", "not_plugged", "driving", "unavailable", "warm", "temp_unknown", "shared_plug", "left"]

_START = {"button": "press", "switch": "turn_on", "climate": "turn_on", "input_boolean": "turn_on", "script": "turn_on"}
_STOP = {"button": "press", "switch": "turn_off", "climate": "turn_off", "input_boolean": "turn_off", "script": "turn_on"}
_CLIMATE_TURN_ON, _CLIMATE_TURN_OFF = 128, 256  # ClimateEntityFeature.TURN_ON / TURN_OFF
_HVAC_START = ("heat_cool", "auto", "heat", "cool")   # the first one the climate entity offers
_SERVICE = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")


def action(entity_id: str | None, service: str | None = None, stop: bool = False,
           attrs: dict[str, Any] | None = None) -> tuple[str, str, dict[str, Any]] | None:
    """(domain, service, data) to call for `entity_id`: the action "domain.service" if one is given (target entity, no data),
    else by the entity's kind. None = nothing that can be called. A climate entity that says it cannot be turned on or off
    (`attrs` of its state, review K6) gets its operating mode set instead: the first of heat_cool, auto, heat, cool, or off."""
    eid = str(entity_id or "").strip()
    if not eid or "." not in eid:
        return None
    srv = str(service or "").strip()
    if srv:
        dom, _, name = srv.partition(".")
        if blocked_service(srv):   # review W1: never Home Assistant itself, the system or a reload (an old entry)
            return None
        return (dom, name, {"entity_id": eid}) if dom and name else None
    dom = eid.split(".", 1)[0]
    name = (_STOP if stop else _START).get(dom)
    if dom == "climate" and attrs:
        feats = attrs.get("supported_features")
        modes = [str(m) for m in attrs.get("hvac_modes") or []]
        if isinstance(feats, int) and not feats & (_CLIMATE_TURN_OFF if stop else _CLIMATE_TURN_ON):
            if stop:
                mode = "off" if "off" in modes else None
            else:
                mode = next((m for m in _HVAC_START if m in modes), None)
            if mode:
                return ("climate", "set_hvac_mode", {"entity_id": eid, "hvac_mode": mode})
    return (dom, name, {"entity_id": eid}) if name else None


def config_errors(u: dict[str, Any]) -> dict[str, str]:
    """Check of the car form (review K5): an action is written as domain.service; without one the entity must be of a kind that
    can be started (button, switch, climate, input_boolean, script)."""
    for ent_key, srv_key in (("preclim_entity", "preclim_service"), ("preclim_stop_entity", "preclim_stop_service")):
        eid = str(u.get(ent_key) or "").strip()
        srv = str(u.get(srv_key) or "").strip()
        if srv and not _SERVICE.fullmatch(srv):
            return {srv_key: "service_format"}
        if srv and blocked_service(srv):   # review W1 (as the guard, review 7 K3)
            return {srv_key: "service_blocked"}
        if eid and not srv and eid.split(".", 1)[0] not in _START:
            return {ent_key: "preclim_kind"}
    return {}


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


def _minus(t: datetime, d: timedelta) -> datetime:
    """t - d in real time (review K2: on the day the clocks go forward the wall clock jumps an hour)."""
    if t.tzinfo is None:
        return t - d
    return (t.astimezone(timezone.utc) - d).astimezone(t.tzinfo)


def same_trip(departure: datetime | None, done: dict[str, Any] | None, now: datetime) -> bool:
    """Is `departure` the one the record `done` was made for? A departure moved by less than SAME_DEPARTURE is the same one,
    unless the car left after the start, the old departure is over and this one is later (review K1: back at 08:00, off again
    at 08:50)."""
    if not done:
        return False
    dep = _when(done.get("dep"))
    if not same_departure(departure, dep):
        return False
    return not (done.get("left") and now >= dep and departure > dep + timedelta(minutes=1))


def moved(departure: datetime | None, source: str | None, done: dict[str, Any] | None) -> bool:
    """A real, clearly moved departure (review W2): from the entity or the calendar (a learned one only if the start was made
    for a learned one), far from the one the start was made for. A missing departure (source briefly gone) is no move."""
    if not done or departure is None:
        return False
    if source not in ("entity", "calendar") and not (source == "learned" and done.get("src") == "learned"):
        return False
    return not same_departure(departure, done.get("dep"))


def learned_departure(now: datetime, plan: Callable[[int], Any], at: Callable[[date, float, Any], datetime], *, days: int,
                      min_samples: int, min_share: float) -> datetime | None:
    """The departure pre-climatising aims at for a learned source (review B1, 0.11.0 end state): from the model itself, the first
    one after `now` of today and the next `days` days at the weekday's pre-climatising time (`departure_preclim`, without one
    the typical departure `departure_hour`, user 15.12.2026). Not taken from the day of the early departure the charging plan aims at: once that one is over it is
    "tomorrow" already, while today's pre-climatising time (later) is still to come. Same conditions as the learned departure
    (enough samples, a weekday the car is driven on). `plan(weekday)` gives the weekday's plan, `at(day, hour, tz)` the time."""
    for d in range(days + 1):
        day = (now + timedelta(days=d)).date()
        p = plan(day.weekday())
        hour = p.departure_preclim
        if hour is None:   # user 15.12.2026: the typical departure, not the early one of the charging plan
            hour = p.departure_hour if p.departure_hour is not None else p.departure_early
        if hour is None or (p.samples or 0) < min_samples or (p.drive_share or 0.0) < min_share:
            continue
        dep = at(day, hour, now.tzinfo)
        if dep > now:
            return dep
    return None


def _clamp(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        return min(hi, max(lo, float(value)))
    except (TypeError, ValueError):
        return default


def left_before(pulled: Any, start_at: datetime) -> bool:
    """B2: a plug pull on the local day of `start_at`, before it. Times that cannot be compared count as none."""
    for t in pulled or []:
        try:
            u = t.astimezone(start_at.tzinfo) if t.tzinfo is not None and start_at.tzinfo is not None else t
            if u.date() == start_at.date() and u < start_at:
                return True
        except (TypeError, ValueError, AttributeError):
            continue
    return False


def decide(now: datetime, *, enabled: bool, mode: str | None, threshold_c: Any, temp_c: float | None, departure: datetime | None,
           source: str | None, learned_ok: bool, lead_min: Any, home: bool | None, plugged: bool | None, driving: bool,
           action_state: str, done: dict[str, Any] | None, shared_plug: bool = False,
           pulled: list[datetime] | None = None) -> dict[str, Any]:
    """What to do now: {"state", "reason", "start_at", "departure", "temp_c"}. state "start" = call the action now.
    `action_state`: "ok", "missing" (nothing set), "unsupported" (cannot be called), "unavailable" (entity not there).
    `done`: the record of the last start ({"dep", "state": started|failed, ...}), kept over a restart. `shared_plug`: the plug
    sensor is set for another car too and no location says where this one is (review 14.12.2026, K3): "plugged in" does not
    say that this car is at the wallbox, nothing is started.
    `pulled`: the plug pulls of the car (plugs.Pulls). Review 15.12.2026 B2: unplugged on the day of the start before it, not
    plugged in again and no location saying "home": the car has left already (an early departure while pre-climatising aims at
    the median) - skipped "left", no cause to fix (no entry). At home and not plugged in stays "not_plugged" (orange)."""
    mode = mode if mode in MODES else DEFAULT_MODE
    lead = timedelta(minutes=_clamp(lead_min, LEAD_MIN, LEAD_MAX, DEFAULT_LEAD_MIN))
    out: dict[str, Any] = {"state": "off", "reason": None, "start_at": None,
                           "departure": departure.isoformat() if departure else None, "temp_c": temp_c}
    if not enabled:
        return {**out, "reason": "switched_off"}
    if mode == "off":
        return {**out, "reason": "setting_off"}
    if action_state in ("missing", "unsupported"):
        return {**out, "reason": "no_action" if action_state == "missing" else "unsupported"}
    if done and done.get("state") in ("started", "failed") and same_trip(departure, done, now):
        state = "stopped" if done.get("stopped") and done["state"] == "started" else done["state"]
        return {**out, "state": state, "start_at": done.get("at")}

    def skipped(reason: str) -> dict[str, Any]:
        return {**out, "state": "skipped", "reason": reason}

    if departure is None:
        return skipped("no_departure")
    if source == "learned" and not learned_ok:
        return skipped("learned_departure")
    if now >= departure:
        return skipped("after_departure")
    start_at = _minus(departure, lead)
    out["start_at"] = start_at.isoformat()
    if now < start_at:
        return {**out, "state": "planned"}
    if plugged is not True and home is not True and left_before(pulled, start_at):
        return skipped("left")
    if driving:
        return skipped("driving")
    if home is False:
        return skipped("not_home")
    if shared_plug:
        return skipped("shared_plug")
    if plugged is not True:
        return skipped("not_plugged")
    if mode == "cold":   # before the availability (review M2): in warm weather a missing action is no failure
        if temp_c is None:
            return skipped("temp_unknown")
        if not temp_c < _clamp(threshold_c, THRESHOLD_MIN_C, THRESHOLD_MAX_C, DEFAULT_THRESHOLD_C):
            return skipped("warm")
    if action_state != "ok":
        return skipped("unavailable")
    return {**out, "state": "start"}


# ---------- entries in the latest messages, the timeline and the logbook (kind info) ----------
# Once per departure, never in every run: `said` = {"dep": iso, "said": [what was told for it]} is kept by the coordinator.

SKIP_TOLD = ("driving", "not_home", "not_plugged", "warm", "temp_unknown", "shared_plug")   # the others: a setting, no trip, own message
_SKIP_TEXT = {"driving": ("Auto fährt", "car is driving"), "not_home": ("Auto nicht zu Hause", "car not at home"),
              "not_plugged": ("Auto nicht angesteckt", "car not plugged in"),
              "shared_plug": ("Stecker-Sensor mit einem anderen Auto geteilt, kein Standort gesetzt",
                              "plug sensor shared with another car, no location set"),
              "temp_unknown": ("Außentemperatur unbekannt", "outdoor temperature unknown")}
_STOP_TEXT = {"switched_off": ("ausgeschaltet", "switched off"), "moved": ("Abfahrt verschoben", "departure moved"),
              "still_plugged": ("Auto nach der Abfahrtszeit noch angesteckt", "car still plugged in after the departure time")}
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _clock(t: Any, now: datetime, de: bool) -> str:
    """HH:MM, with "morgen"/"tomorrow" or the date when it is not today (local time of `now`)."""
    t = _when(t)
    if t is None:
        return ""
    if t.tzinfo is not None and now.tzinfo is not None:
        t = t.astimezone(now.tzinfo)
    hhmm = t.strftime("%H:%M")
    days = (t.date() - now.date()).days
    if days == 0:
        return hhmm
    if days == 1:
        return f"{'morgen' if de else 'tomorrow'} {hhmm}"
    return f"{t.day:02d}.{t.month:02d}. {hhmm}" if de else f"{t.day} {_MONTHS[t.month - 1]} {hhmm}"


def _num(x: Any) -> str:
    return f"{float(x):.1f}".rstrip("0").rstrip(".")


def switch_text(on: bool, de: bool) -> str:
    if de:
        return f"Vorklimatisieren (experimentell) {'eingeschaltet' if on else 'ausgeschaltet'}."
    return f"Pre-climatising (experimental) switched {'on' if on else 'off'}."


SAID_KEEP = 4   # field 14.12.2026: the last departures told per car (two departures must not reset each other)


def _said_ok(e: Any) -> bool:
    return isinstance(e, dict) and isinstance(e.get("dep"), str) and _when(e.get("dep")) is not None


def _said_entries(said: Any) -> list[dict[str, Any]]:
    """The told departures of a car: {"deps": [{"dep", "said"}, ...]}, or one entry {"dep", "said"} as stored before."""
    if not isinstance(said, dict):
        return []
    if isinstance(said.get("deps"), list):
        return [dict(e) for e in said["deps"] if _said_ok(e)]
    return [dict(said)] if _said_ok(said) else []


def _said_pack(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"deps": entries[-SAID_KEEP:]}


def said_started(departure: datetime, said: Any = None) -> dict[str, Any]:
    entries = [e for e in _said_entries(said) if not same_departure(departure, e.get("dep"))]
    return _said_pack([*entries, {"dep": departure.isoformat(), "said": ["started"]}])


def said_from_store(raw: Any) -> dict[str, dict[str, Any]]:
    """What was told per car, read back from the store after a restart (field 14.12.2026): only readable entries (a departure
    that is a time); a broken one is dropped, never an error; one entry as stored before stays readable."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for k, r in raw.items():
        if isinstance(r, dict) and "deps" not in r and _said_ok(r):
            out[str(k)] = r
        elif _said_entries(r):
            out[str(k)] = _said_pack(_said_entries(r))
    return out


PLAN_TELL_AHEAD = timedelta(hours=36)   # field 14.12.2026: a departure further ahead is not told yet (any source)
SOON_BEFORE_LEARNING = timedelta(hours=2)   # a calendar or entity departure this close runs even before the first learning
WARN_SKIP = ("not_plugged", "shared_plug", "temp_unknown", "not_home")   # user 14.12.2026: a cause to fix or to know: orange


def log_kind(out: dict[str, Any]) -> str:
    """The kind of the entry log_step writes: "warn" (orange in the latest messages, no phone message) for a skip whose cause
    the user can fix or should know, else "info" (planned, too warm, driving)."""
    return "warn" if out.get("state") == "skipped" and out.get("reason") in WARN_SKIP else "info"


def log_step(out: dict[str, Any], said: dict[str, Any] | None, now: datetime, de: bool,
             threshold_c: Any = DEFAULT_THRESHOLD_C, source: str | None = None) -> tuple[str | None, dict[str, Any] | None]:
    """The entry to write for `out` (vorklima.decide) and the new `said`: "planned" once per departure (with the departure and
    the start time), "skipped" once per departure with the reason (only SKIP_TOLD). (None, said) when nothing is new.
    The start, the stop and the end have their own texts (started_text, stopped_text, ended_text).
    A departure more than PLAN_TELL_AHEAD ahead is not told as planned yet, whatever its `source` (field 14.12.2026); the last
    SAID_KEEP departures are kept per car, so two departures never reset each other."""
    if not isinstance(said, dict):
        said = None
    state, reason, dep = out.get("state"), out.get("reason"), _when(out.get("departure"))
    if state == "planned":
        if dep is not None and dep - now > PLAN_TELL_AHEAD:
            return None, said
        what = "planned"
    elif state == "skipped" and reason in SKIP_TOLD:
        what = "skipped"
    else:
        return None, said
    entries = _said_entries(said)
    hit = next((i for i, e in enumerate(entries) if same_departure(dep, e.get("dep"))), None)
    if hit is not None:
        told = entries[hit].get("said") or []
        if what in told or "started" in told:
            return None, said
        entries[hit] = {"dep": entries[hit]["dep"], "said": [*told, what]}
    else:
        entries.append({"dep": dep.isoformat(), "said": [what]})
    said = _said_pack(entries)
    if what == "planned":
        start = _clock(out.get("start_at"), now, de)
        if de:
            return f"Vorklimatisieren geplant: Abfahrt {_clock(dep, now, de)}, Start {start}.", said
        return f"Pre-climatising planned: departure {_clock(dep, now, de)}, start {start}.", said
    if reason == "warm":
        t, th = _num(out.get("temp_c")), _num(_clamp(threshold_c, THRESHOLD_MIN_C, THRESHOLD_MAX_C, DEFAULT_THRESHOLD_C))
        why = f"zu warm ({t} °C, Schwelle {th} °C)" if de else f"too warm ({t} °C, threshold {th} °C)"
    else:
        why = _SKIP_TEXT[reason][0 if de else 1]
    if de:
        return f"Vorklimatisieren übersprungen (Abfahrt {_clock(dep, now, de)}): {why}.", said
    return f"Pre-climatising skipped (departure {_clock(dep, now, de)}): {why}.", said


def started_text(now: datetime, departure: datetime, de: bool) -> str:
    if de:
        return f"Vorklimatisieren gestartet um {_clock(now, now, de)} (Abfahrt {_clock(departure, now, de)})."
    return f"Pre-climatising started at {_clock(now, now, de)} (departure {_clock(departure, now, de)})."


def stop_reason(now: datetime, done: dict[str, Any], enabled: bool) -> str:
    """Why should_stop said stop: switched off, still plugged in after the departure, or the departure moved."""
    if not enabled:
        return "switched_off"
    dep = _when(done.get("dep"))
    return "still_plugged" if dep is not None and now >= dep + STOP_AFTER else "moved"


def still_running(done: dict[str, Any] | None, now: datetime, departure: datetime | None) -> bool:
    """A start of Plugwhen's for another departure than `departure` is still running (field 15.12.2026): started, not
    stopped, the car not gone, and its stop window (departure + STOP_AFTER + STOP_WINDOW) not over. While it runs the next
    departure is not told yet, so the stop or the end comes first."""
    if not done or done.get("state") != "started" or done.get("stopped") or done.get("left"):
        return False
    dep = _when(done.get("dep"))
    if dep is None or same_departure(departure, dep):
        return False
    return now < dep + STOP_AFTER + STOP_WINDOW


def stopped_text(reason: str, de: bool) -> str:
    why = _STOP_TEXT.get(reason, _STOP_TEXT["moved"])[0 if de else 1]
    return f"Vorklimatisieren gestoppt: {why}." if de else f"Pre-climatising stopped: {why}."


def ended_text(de: bool) -> str:
    return "Vorklimatisieren beendet: Auto abgesteckt oder losgefahren." if de else "Pre-climatising ended: car unplugged or left."


def should_stop(now: datetime, *, done: dict[str, Any] | None, enabled: bool, departure: datetime | None, source: str | None,
                plugged: bool | None, home: bool | None, has_stop: bool) -> bool:
    """Call the stop action once: only after a start of Plugwhen's, only with a stop action set, only while the car is still
    plugged in at home and never left since the start (a car that left stops on its own), never later than the departure +
    STOP_AFTER + STOP_WINDOW (review W1: not when it is plugged in again in the evening). Then: the feature was switched off,
    the car is still here STOP_AFTER past the departure, or the departure really moved (seen MOVED_RUNS times, review W2;
    `done["moved"]` is counted by the coordinator with `moved`). `departure`/`source` are kept for the caller's call."""
    if not has_stop or not done or done.get("state") != "started" or done.get("stopped") or done.get("left"):
        return False
    if plugged is not True or home is False:
        return False
    dep = _when(done.get("dep"))
    if dep is None or now >= dep + STOP_AFTER + STOP_WINDOW:
        return False
    if not enabled or now >= dep + STOP_AFTER:
        return True
    return now < dep and int(done.get("moved") or 0) >= MOVED_RUNS
