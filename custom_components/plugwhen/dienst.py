"""Wallbox driven by services (0.11.0, EXPERIMENTAL; pure Python, no Home Assistant imports).

A wallbox without a number entity for the charging current, only with actions (services) of Home Assistant: one that sets the
current (a field in A), optionally one that allows charging and one that stops it. The names are fields of the car; no maker is
named here (the compatibility list in the docs says which boxes are known). In the mode *Direct* Plugwhen sets the current to
the planned power (switch "charging current to plan") and starts and stops by the plan. Start and stop go through the two
services, through the wallbox switch of the car, or - with neither - through the current itself (0 A = stop).

The design is the guard's (viertelstunden-waechter 0.16.2, `wallbox_dienst.py`, review 6), with these parts:

- *Check by the sensor, not by the answer*: a service may return without an error and the box still did not take it (some
  libraries send by UDP without an answer). LAG_S after a current the sensor *set current* must show it; still the value from
  before = not taken: sent once more, then said once (no lasting fire). Start and stop are checked at the charging state.
- *Failsafe*: a box with a failsafe falls back to its fallback current without regular commands. While Plugwhen holds a value
  it sends it again every `repeat` seconds. A fall-back that happened anyway is no foreign change: the held value goes out
  again, once per intervention. With the guard linked, a lower value is always the guard's (Plugwhen never lifts a throttle);
  only a raise while Plugwhen holds 0 A (the stop) is lowered again - a lowering lifts nothing.
- *Only the own value back*: a value set by hand or by the guard is respected; after that Plugwhen keeps its hands off
  (`foreign`), the give-back happens only while the box still shows Plugwhen's own value.

Deviation from the guard: the sensor *set current* is required for the current to plan (the guard works without it): Plugwhen's
rules for the charging current (ladestrom.py: never raise what someone else lowered, hands off after a change from outside)
read the value on the box, and a command whose effect cannot be seen is not sent at all. Times are POSIX seconds.
"""

from __future__ import annotations

import math
import re
from typing import Any

VARIANT = "service"
CURRENT, START, STOP = "current", "start", "stop"
STOP_SERVICE, STOP_SWITCH, STOP_ZERO = "service", "switch", "zero"   # how charging is stopped: services, the switch, 0 A

CURRENT_RANGE = (6, 62)      # amps ever sent besides the stop with 0 A (6 A: IEC 61851; 62: the largest field of known boxes)
DEFAULT_MIN_A, DEFAULT_MAX_A = 6, 16
DEFAULT_FIELD = "current"
LAG_S = 30.0                 # a changed current shows in the sensor only after some reads: not judged before
START_CHECK_S = 90.0         # a car needs a while to start after the start command
STOP_CHECK_S = 60.0          # ... and to stop
TICK_S = 5                   # the short timer of the coordinator (checks, failsafe repetition)
REPEAT_RANGE = (0, 300)      # 0 / empty = no repetition (no failsafe at the box)
REPEAT_MIN_S = 5
CALL_TIMEOUT_S = 30          # review W2: a box (UDP, cloud) that does not answer within this counts as a failed call

# fields of the car (config subentry); all optional, the type is "service" once the service for the current is set
V_SVC_CURRENT = "wallbox_service_current"      # domain.service that sets the current
V_SVC_FIELD = "wallbox_service_field"          # its field for the amps (default "current")
V_SVC_START = "wallbox_service_start"          # domain.service that allows charging (with the stop service)
V_SVC_STOP = "wallbox_service_stop"            # domain.service that stops charging
V_SVC_SENSOR = "wallbox_service_sensor"        # sensor (or number) showing the current set on the box
V_SVC_MIN = "wallbox_service_min_a"            # valid range of the box (default 6 to 16 A)
V_SVC_MAX = "wallbox_service_max_a"
V_SVC_REPEAT = "wallbox_service_repeat_s"      # failsafe: repetition while Plugwhen holds a value (s, empty/0 = never)
V_SVC_FALLBACK = "wallbox_service_fallback_a"  # failsafe: the fallback current of the box (A, empty/0 = unknown)
FIELDS = (V_SVC_CURRENT, V_SVC_FIELD, V_SVC_START, V_SVC_STOP, V_SVC_SENSOR, V_SVC_MIN, V_SVC_MAX, V_SVC_REPEAT, V_SVC_FALLBACK)

_SERVICE = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
_FIELD = re.compile(r"[a-z0-9_]{1,40}")


def _s(x: Any) -> str:
    return str(x or "").strip()


def valid_service(s: Any) -> bool:
    """`domain.service` in lower case (no template, nothing else)."""
    return isinstance(s, str) and bool(_SERVICE.fullmatch(s.strip()))


# Review W1 (0.11.0 end state), taken over from the guard (review 7, K3): services that act on Home Assistant or the system are
# never a wallbox command. Plugwhen calls the service of the current again and again (failsafe repetition, a resend), so a typo
# or a wrong choice (homeassistant.restart as the current) could restart Home Assistant over and over. Refused in the form and
# never called at run time (an old entry): these whole domains, Plugwhen's own services and every reload service.
# script.* stays allowed (a script of your own is the way for any other box).
BLOCKED_DOMAINS = frozenset({"homeassistant", "hassio", "backup", "recorder", "system_log", "logger", "persistent_notification",
                             "plugwhen"})


def blocked_service(s: Any) -> bool:
    """True for a `domain.service` Plugwhen must never call as a wallbox command or a car action (see BLOCKED_DOMAINS)."""
    domain, _, name = str(s or "").strip().partition(".")
    return domain in BLOCKED_DOMAINS or name == "reload" or name.startswith("reload_")


def usable_service(s: Any) -> bool:
    """Well formed and not blocked: the only services Plugwhen calls."""
    return valid_service(s) and not blocked_service(s)


def valid_field(s: Any) -> bool:
    return isinstance(s, str) and bool(_FIELD.fullmatch(s.strip()))


def configured(cfg: dict[str, Any]) -> bool:
    """The car's wallbox is of the type "service": the service for the current is set (and readable)."""
    return usable_service(_s(cfg.get(V_SVC_CURRENT)))


def config_errors(u: dict[str, Any]) -> dict[str, str]:
    """Checks of the car form. An old car without any of these fields has nothing to check."""
    cur, start, stop = _s(u.get(V_SVC_CURRENT)), _s(u.get(V_SVC_START)), _s(u.get(V_SVC_STOP))
    if not cur:
        if start or stop or _s(u.get(V_SVC_FIELD)):
            return {V_SVC_CURRENT: "service_missing"}
        return {}
    if not valid_service(cur):
        return {V_SVC_CURRENT: "service_format"}
    if blocked_service(cur):
        return {V_SVC_CURRENT: "service_blocked"}
    field = _s(u.get(V_SVC_FIELD))
    if field and not valid_field(field):
        return {V_SVC_FIELD: "field_format"}
    for key, val in ((V_SVC_START, start), (V_SVC_STOP, stop)):
        if val and not valid_service(val):
            return {key: "service_format"}
        if val and blocked_service(val):
            return {key: "service_blocked"}
    if bool(start) != bool(stop):
        return {(V_SVC_STOP if start else V_SVC_START): "service_pair"}
    lo, hi = _amp(u.get(V_SVC_MIN)), _amp(u.get(V_SVC_MAX))
    if (lo if lo is not None else DEFAULT_MIN_A) > (hi if hi is not None else DEFAULT_MAX_A):   # an empty field is its default
        return {V_SVC_MIN: "amps_min_above_max"}
    return {}


def _amp(v: Any) -> int | None:
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def _clamp(a: int) -> int:
    return max(CURRENT_RANGE[0], min(CURRENT_RANGE[1], a))


def limits(cfg: dict[str, Any]) -> tuple[int, int]:
    """(minimum, maximum) in A the box is driven in, default 6 to 16 A, always inside CURRENT_RANGE."""
    lo, hi = _amp(cfg.get(V_SVC_MIN)), _amp(cfg.get(V_SVC_MAX))
    lo = _clamp(lo) if lo is not None else DEFAULT_MIN_A
    hi = _clamp(hi) if hi is not None else DEFAULT_MAX_A
    return (lo, hi) if lo <= hi else (DEFAULT_MIN_A, DEFAULT_MAX_A)


def repeat_s(cfg: dict[str, Any]) -> float:
    """Seconds between two repetitions while Plugwhen holds a value; 0 = never (nothing entered), else at least REPEAT_MIN_S."""
    try:
        s = float(cfg.get(V_SVC_REPEAT) or 0)
    except (TypeError, ValueError):
        return 0.0
    if s <= 0:
        return 0.0
    return max(float(REPEAT_MIN_S), min(float(REPEAT_RANGE[1]), s))


def fallback_a(cfg: dict[str, Any]) -> int:
    a = _amp(cfg.get(V_SVC_FALLBACK))
    return a if a is not None and CURRENT_RANGE[0] <= a <= CURRENT_RANGE[1] else 0


def stop_kind(cfg: dict[str, Any], switch: str | None = None) -> str:
    if usable_service(_s(cfg.get(V_SVC_START))) and usable_service(_s(cfg.get(V_SVC_STOP))):
        return STOP_SERVICE
    if switch:
        return STOP_SWITCH
    return STOP_ZERO


def caps(cfg: dict[str, Any], switch: str | None = None) -> dict[str, Any]:
    """What the wallbox offers, for the coordinator (as `direct.detect`): variant "service", no sun mode of its own. The sensor
    is the `current` the rules of ladestrom.py read - not with 0 A as the stop (the current is the start and stop then, see
    `Link`), and not without a sensor (the effect could not be checked)."""
    lo, hi = limits(cfg)
    kind = stop_kind(cfg, switch)
    sensor = _s(cfg.get(V_SVC_SENSOR)) or None
    out: dict[str, Any] = {
        "variant": VARIANT, "sun_exec": False, "service_current": _s(cfg.get(V_SVC_CURRENT)),
        "service_field": _s(cfg.get(V_SVC_FIELD)) or DEFAULT_FIELD, "service_start": _s(cfg.get(V_SVC_START)) or None,
        "service_stop": _s(cfg.get(V_SVC_STOP)) or None, "service_stop_kind": kind, "service_sensor": sensor,
        "service_repeat_s": repeat_s(cfg), "service_fallback_a": fallback_a(cfg),
        "current_kind": "service", "current_min": lo, "current_max": hi, "current_step": 1, "current_source": "manual",
        "current_ambiguous": False}
    if sensor and kind != STOP_ZERO:
        out["current"] = sensor
    if kind == STOP_SWITCH:
        out["switch"] = switch
    return out


def call(c: dict[str, Any], cmd: str, value: Any = None) -> tuple[str, str, dict[str, Any]] | None:
    """(domain, service, data) of a command for the wallbox with caps `c`; the current always in whole amps inside the limits,
    0 only with 0 A as the stop. None: no such service (start/stop are optional)."""
    svc = _s(c.get({CURRENT: "service_current", START: "service_start", STOP: "service_stop"}[cmd]))
    if not usable_service(svc):
        return None
    domain, name = svc.split(".", 1)
    if cmd != CURRENT:
        return domain, name, {}
    field = _s(c.get("service_field"))
    try:
        a = math.floor(float(value) + 1e-9)   # rounded down, never up: the peak comes first
    except (TypeError, ValueError):
        a = None
    lo, hi = int(c.get("current_min") or DEFAULT_MIN_A), int(c.get("current_max") or DEFAULT_MAX_A)
    if a is not None and a <= 0 and c.get("service_stop_kind") == STOP_ZERO:
        a = 0
    else:
        a = max(lo, min(hi, a if a is not None else hi))
    return domain, name, {field if valid_field(field) else DEFAULT_FIELD: a}


def as_amps(state: Any) -> float | None:
    try:
        return float(state) if state not in (None, "", "unknown", "unavailable") else None
    except (TypeError, ValueError):
        return None


def _near(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) <= 0.5


class Link:
    """What Plugwhen sent to one box and what is still to check or repeat."""

    def __init__(self) -> None:
        self.held: int | None = None        # the current Plugwhen holds now (repeated for the failsafe), 0 = held stopped
        self.last: int | None = None        # last current sent
        self.before: float | None = None    # the sensor before the last changed current (a box that did not follow)
        self.sent_at: float | None = None   # last current sent, repetitions too
        self.changed_at: float | None = None  # last changed current: the box gets LAG_S to show it
        self.checks: dict[str, list[Any]] = {}  # cmd -> [value, sent at, sensor before, tries]
        self.fs_used = False                # a failsafe fall-back was taken in this intervention (only once)
        self.fail_noted = False             # a failed call was said (once until one works again)
        self.fs_resend = False              # the next current is the resend after a fall-back: no value from before for it
        self._kept: dict[str, Any] | None = self._key()   # review B2: what was handed to the store last

    # ---------- persistence ----------

    def to_dict(self) -> dict[str, Any]:
        return {"held": self.held, "last": self.last, "before": self.before, "sent_at": self.sent_at,
                "changed_at": self.changed_at, "fs_used": self.fs_used,
                "checks": [[cmd, *c] for cmd, c in self.checks.items()]}

    def _key(self) -> dict[str, Any]:
        """What has to reach the store: everything but the time of the last repetition (a repetition alone is no change)."""
        d = self.to_dict()
        d.pop("sent_at")
        return d

    def changed(self) -> bool:
        """Review B2: True once after a real change since the last call (the coordinator saves then), never for a tick or a
        repetition alone. A lost repetition time after a restart only means one repetition at once."""
        key = self._key()
        if key == self._kept:
            return False
        self._kept = key
        return True

    def load(self, d: Any) -> None:
        self.__init__()
        if not isinstance(d, dict):
            return
        for key, cast in (("held", int), ("last", int), ("before", float), ("sent_at", float), ("changed_at", float)):
            try:
                setattr(self, key, cast(d[key]) if d.get(key) is not None else None)
            except (TypeError, ValueError):
                setattr(self, key, None)
        self.fs_used = bool(d.get("fs_used"))
        for c in d.get("checks") or []:
            if not (isinstance(c, (list, tuple)) and len(c) == 5 and c[0] in (CURRENT, START, STOP)):
                continue
            try:
                value = int(c[1]) if c[1] is not None else None
                at = float(c[2])
                before = float(c[3]) if c[3] is not None else None
                tries = int(c[4])
            except (TypeError, ValueError):
                continue
            self.checks[c[0]] = [value, at, before, tries]
        self._kept = self._key()

    # ---------- commands ----------

    def in_lag(self, now: float) -> bool:
        return self.changed_at is not None and now - self.changed_at < LAG_S

    def sent(self, cmd: str, value: Any, now: float, sensor: float | None = None, hold: bool = True, again: bool = False) -> None:
        """A command went out. `hold`: Plugwhen holds this current from now on (repeated, judged); False = a give-back, the
        intervention ends. `again`: the second try of a command that did not show (no new check)."""
        if cmd == CURRENT:
            v = int(value)
            if self.last is None or v != self.last or (sensor is not None and not _near(sensor, v)):
                self.changed_at = now
                if not again:
                    self.before = None if self.fs_resend else sensor
            self.fs_resend = False
            self.last, self.sent_at = v, now
            self.held = v if hold else None
            if not hold:
                self.fs_used = False
        elif cmd in (START, STOP):
            self.checks.pop(STOP if cmd == START else START, None)
        if again and cmd in self.checks:
            self.checks[cmd][1] = now
            self.checks[cmd][3] += 1
        else:
            self.checks[cmd] = [int(value) if cmd == CURRENT else None, now, self.before if cmd == CURRENT else None, 0]
        self.fail_noted = False

    def repeat_due(self, now: float, refresh: float) -> bool:
        return (self.held is not None and refresh > 0 and self.sent_at is not None and now - self.sent_at >= refresh)

    def repeated(self, now: float) -> None:
        self.sent_at = now
        self.fail_noted = False

    def release(self) -> None:
        """Plugwhen lets go (someone else took over, or it gave back): nothing is held or repeated any more."""
        self.held = None
        self.fs_used = False
        self.checks.pop(CURRENT, None)

    # ---------- what the box shows ----------

    def _judge(self, cmd: str, value: Any, c: list[Any], guard: bool = False) -> tuple[str, str, Any]:
        if c[3] == 0 and not guard:
            c[3] = 1
            return ("again", cmd, value)
        del self.checks[cmd]
        if cmd == CURRENT and self.held == value:
            self.held = None   # not taken twice: no lasting fire, the rules of ladestrom.py keep their hands off
        return ("not_taken", cmd, value)

    def verify(self, now: float, sensor: float | None, charging: bool | None, plugged: bool | None,
               guard: bool = False) -> list[tuple[str, str, Any]]:
        """Check the commands sent: ('again', cmd, value) = send it once more now, ('not_taken', cmd, value) = say it (once).
        The current at the sensor (another value than the one before = someone else, the rules decide); the start at the
        charging state when the car is plugged in (with the guard linked never sent again: it may have paused the box on
        purpose); the stop at the charging state."""
        out: list[tuple[str, str, Any]] = []
        for cmd, c in list(self.checks.items()):
            value, at = c[0], c[1]
            if cmd == CURRENT:
                if now - at < LAG_S:
                    continue
                if sensor is None or _near(sensor, value) or not _near(sensor, c[2]):
                    del self.checks[cmd]   # shown, not checkable, or someone else set another value
                    continue
                out.append(self._judge(cmd, value, c))
            elif cmd == START:
                if charging:
                    del self.checks[cmd]
                    continue
                if now - at < START_CHECK_S:
                    continue
                if plugged is True and charging is False:
                    out.append(self._judge(cmd, value, c, guard))
                else:
                    del self.checks[cmd]
            else:
                if charging is False:
                    del self.checks[cmd]
                    continue
                if now - at < STOP_CHECK_S:
                    continue
                if charging is True:
                    out.append(self._judge(cmd, value, c))
                else:
                    del self.checks[cmd]
        return out

    def _judgeable(self, sensor: float | None, now: float) -> bool:
        return self.held is not None and sensor is not None and not self.in_lag(now) and CURRENT not in self.checks

    def fell_back(self, sensor: float | None, now: float, fallback: int, refresh: float, guard: bool) -> bool:
        """True once per intervention when the box shows its failsafe fall-back instead of the held value: the fallback current,
        or another value while the repetition is overdue. With the guard linked a lower value is never taken for it."""
        if not self._judgeable(sensor, now) or _near(sensor, self.held) or self.fs_used:
            return False
        if float(sensor) < self.held and guard:
            return False
        overdue = refresh > 0 and self.sent_at is not None and now - self.sent_at > 2 * refresh
        if not ((fallback and _near(sensor, fallback)) or overdue):
            return False
        self.fs_used = True
        self.changed_at = now   # the resend follows at once; until it shows, nothing is judged
        self.last = None   # sent again as a change: the box gets LAG_S, a value from before counts as someone else then
        self.before = None
        self.fs_resend = True
        return True

    def foreign(self, sensor: float | None, now: float) -> bool:
        """Someone else changed the held current (by hand, an automation, the guard): Plugwhen lets go and sets nothing back."""
        return self._judgeable(sensor, now) and not _near(sensor, self.held)


def zero_give_back(orig: Any, sensor: float | None, last: int | None, foreign: bool,
                   current_max: Any = None, guard: bool = False) -> tuple[str, int | None]:
    """0 A as the stop, Plugwhen lets go (learn, off, a pause): what goes back to the box (review 14.12.2026, M2 and round 3,
    W1). ("send", amps) = the value from before; ("max", amps) = the box still stands at Plugwhen's own 0 A and the value
    from before is not known (no sensor, or it showed less than the minimum, e.g. a box that shows 0 A without a car): the
    maximum of the range set for the car, as the guard gives back without a sensor - a box must never stay at 0 A;
    ("unknown", None) = not even the range is known (old data); ("none", None) = nothing to do (someone else's value: never
    overwritten, or the box shows the value from before already).
    Round 4 (W1-1): the maximum only from Plugwhen's own 0 A (`last` == 0) - after a start the guard may have throttled
    unseen; and with the guard linked and no sensor nothing goes back from a started box at all (`guard`)."""
    own = sensor is None or _near(sensor, last)
    if not own or foreign:
        return "none", None
    stopped = _amp(last) == 0
    if guard and sensor is None and not stopped:
        return "none", None
    a = _amp(orig)
    if a is None or a <= 0:
        if not stopped:
            return "none", None
        top = _amp(current_max)
        return ("max", top) if top is not None and top > 0 else ("unknown", None)
    if sensor is not None and _near(sensor, a):
        return "none", None
    return "send", a


def zero_stop_due(started: bool | None, held: int | None, lost: bool) -> bool:
    """0 A as the stop, the plan says stop: send 0 A now? Once per stop (`started` not already False); again only when the stop
    was let go while the sensor was gone (`lost`, review W3) and nothing is held any more (review 14.12.2026, K2: else 0 A
    would be neither repeated nor watched for the failsafe after a change back to direct)."""
    return started is not False or (lost and held is None)


def repeat_blocked(held: int | None, sensor: float | None, guard: bool) -> bool:
    """Review round 2 (14.12.2026), C2: with the guard linked the box shows less than the held value - also inside the wait
    of LAG_S, where `Link.foreign` does not judge yet: the guard throttled, the repetition must not lift it."""
    return guard and held is not None and sensor is not None and float(sensor) < held - 0.5


_NOT_ACTING = ("off", "locked", "paused", "observing")


def guard_holds(interventions: Any, devices: Any, service_current: Any, mode: Any = None, paused: bool = False,
                status: Any = None) -> bool | None:
    """Review round 3, W2: does the linked guard intervene at this box now? `interventions` = the names in the guard's status
    attribute (None for an older guard without it: unknown), `devices` = the guard's devices (their data), the box is the one
    whose current service is `service_current`. A guard without a device for this box never holds it (False).
    Round 4 (W2-1): `interventions` also names what an observing guard only would do - a guard that is not active (its
    mode, its pause, its status locked/off/paused/observing) never holds a box; a mode not shown (None) is judged as before."""
    if (mode is not None and str(mode) != "active") or paused or str(status or "") in _NOT_ACTING:
        return False
    if not isinstance(interventions, list):
        return None
    names = {str(d.get("name") or "") for d in devices or [] if isinstance(d, dict)
             and _s(d.get("service_current")) == _s(service_current)}
    return bool(names & {str(x) for x in interventions})


def service_call(svc: Any, value: Any) -> tuple[str, str, dict[str, Any]] | None:
    """(domain, service, {field: amps}) from a noted [service, field] (the memory of the current to plan), None if unreadable."""
    if not isinstance(svc, (list, tuple)) or len(svc) != 2 or not usable_service(_s(svc[0])):
        return None
    a = _amp(value)
    if a is None:
        return None
    field = _s(svc[1])
    domain, name = _s(svc[0]).split(".", 1)
    return domain, name, {field if valid_field(field) else DEFAULT_FIELD: a}


def on_remove(mine: Any) -> list[tuple[str, str, dict[str, Any]]]:
    """Plugwhen is removed (never on a reload or restart): a stop of its own is taken back once - the start service, or with
    0 A as the stop the value from before, or (review round 3, W1) the maximum of the range when it is not known - a box must
    never stay at Plugwhen's 0 A. The current to plan goes back by ladestrom.on_remove."""
    if not isinstance(mine, dict) or mine.get("svc_on") is not False:
        return []
    start = _s(mine.get("svc_start"))
    if usable_service(start):
        domain, name = start.split(".", 1)
        return [(domain, name, {})]
    back = mine.get("svc_orig") if mine.get("svc_orig") is not None else mine.get("svc_max")
    if back is not None:
        c = service_call(mine.get("svc_current"), back)
        return [c] if c else []
    return []


def report(c: dict[str, Any], link: Link, mine: dict[str, Any] | None) -> dict[str, Any]:
    """For the bug report: the set-up and the state, without a service or entity name (those are free text of the user)."""
    return {"stopp": c.get("service_stop_kind"), "sensor": bool(c.get("service_sensor")),
            "bereich_a": [c.get("current_min"), c.get("current_max")], "wiederholen_s": c.get("service_repeat_s"),
            "rueckfall_a": c.get("service_fallback_a"), "haelt_a": link.held, "gestartet": (mine or {}).get("svc_on"),
            "offen": sorted(link.checks), "failsafe_genutzt": link.fs_used}
