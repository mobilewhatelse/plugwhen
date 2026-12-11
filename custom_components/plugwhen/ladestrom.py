"""Charging current to the planned power in the mode direct (pure Python, no Home Assistant imports; docs:
KONZEPT_SONNENAUSBAU_E_H, H).

A wallbox with a current setting (a number or a list in ampere) charges from the grid at full power and the quarter-hour peak guard
has to pull it back. With the switch "charging current to plan" (default off) Plugwhen sets the current to the power it planned
for the quarter hour while it lets the wallbox charge from the grid itself, and gives the old value back at the end.

Rules (H 3):

* amps = floor(P * 1000 / (230 V * phases)), at least the minimum (6 A), at most the maximum; up to 0.5 kW below the full power
  counts as full (nothing to write). Rounded down, never up: the peak comes first, the next run plans the rest again.
* at the window's beginning at once, then at most every `MIN_GAP`;
* the guard has the last word: never raise what someone else lowered, never start below the maximum (the guard would take a value
  of Plugwhen's as its original), and after a change from outside hands off until the window ends;
* given back at the end, only while the value is still Plugwhen's.

The memory lives with the other values of the mode 'direct' (persistent) under the key "amps" (no "." in it, so the generic
give-back of mode entities does not touch it): {"entity", "set", "orig", "at", "seen", "foreign", "until",
"pending", "level"}.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta
from typing import Any

VOLT = 230.0
NORM_MIN_A = 6                      # IEC 61851: the smallest current a car charges with
FULL_MARGIN_A = 1                   # this close to the maximum counts as the maximum (about 0.5 kW on three phases)
MIN_GAP = timedelta(minutes=5)      # one run between two writes
GRACE = timedelta(seconds=120)      # a written value may take this long to show up (as OWN_GRACE_S of the coordinator)
KEY = "amps"
PENDING_MAX = timedelta(hours=6)    # a give-back waits this long for the guard to let go (review 01.12.2026, fund 1)
RELEASED_SHOW = timedelta(hours=24)  # the give-back and its reason stay visible this long (night of 03./04.12.2026)
LOW_HOLD = timedelta(minutes=60)    # a lower current of the guard counts for the power once it stood this long (review 2, A)

_AMPS = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*A?\s*$", re.IGNORECASE)


def _int(x: float) -> int | float:
    return int(x) if float(x).is_integer() else x


def amps_of(state: Any) -> int | float | None:
    """The ampere of a state: "10", "10.0", "8 A", "13A" (a list entry); None for anything else."""
    if isinstance(state, (int, float)):
        return _int(float(state))
    m = _AMPS.match(str(state or ""))
    return _int(float(m.group(1).replace(",", "."))) if m else None


def same(a: Any, b: Any) -> bool:
    x, y = amps_of(a), amps_of(b)
    return x is not None and y is not None and abs(float(x) - float(y)) < 1e-6


def option_for(amps: Any, options: list[Any] | None) -> str | None:
    """The entry of a list for `amps`, as it is written ("10A", "16 A"); None if there is none (an error, nothing written)."""
    return next((str(o) for o in options or [] if same(o, amps)), None)


def phases_guess(max_kw: float | None, current_max: float | None) -> int:
    """The phases from the car's charging power and the wallbox's maximum: 11 kW and 16 A three, 3.7 kW and 16 A one."""
    if not max_kw or not current_max:
        return 3
    return max(1, min(3, round(float(max_kw) * 1000.0 / (VOLT * float(current_max)))))


def amps_for(p_kw: float | None, n: int, current_min: float | None, current_max: float, steps: list[float] | None = None) -> int | float:
    """The current for the planned power `p_kw` on `n` phases (H 3 step 4). A list (`steps`): its largest entry not above it,
    else its smallest. Nothing planned (None): the maximum, nothing is lowered."""
    top = float(current_max)
    if p_kw is None:
        return _int(top)
    low = float(current_min) if current_min is not None else float(NORM_MIN_A)
    a = math.floor(float(p_kw) * 1000.0 / (VOLT * max(1, int(n))) + 1e-9)
    a = top if a >= top - FULL_MARGIN_A else max(low, min(top, float(a)))
    if steps:
        entries = sorted(float(s) for s in steps)
        a = max((s for s in entries if s <= a + 1e-9), default=entries[0])
    return _int(a)


def capped_kw(max_kw: float, current: Any, current_max: Any, phases: int) -> float:
    """The power the wallbox can charge with at the current that is set now: the car's power `max_kw`, or less when the current
    is clearly below the wallbox's maximum (e.g. left lower by the guard or by hand; review 01.12.2026, fund 1). Unknown: `max_kw`."""
    cur, top = amps_of(current), amps_of(current_max)
    if cur is None or top is None or float(cur) >= float(top) - FULL_MARGIN_A:
        return float(max_kw)
    return min(float(max_kw), round(float(cur) * VOLT * max(1, int(phases)) / 1000.0, 2))


def hold_rule(a: Any, current: Any, written: Any, orig: Any = None) -> Any:
    """What to write for the wanted current `a` (H 3 step 6 a), None = nothing. Below what Plugwhen wrote: someone lowered it,
    nothing. The same as written: `a` (its own value may go up again, never above the original). Above: only lower. Nothing
    written yet: only lower."""
    cur = amps_of(current)
    if cur is None or a is None:
        return None
    if written is None or cur > float(amps_of(written)) + 1e-6:
        return _int(float(a)) if float(a) < cur - 1e-6 else None
    if cur < float(amps_of(written)) - 1e-6:
        return None
    top = float(amps_of(orig)) if amps_of(orig) is not None else float(a)
    target = min(float(a), top)
    return None if abs(target - cur) < 1e-6 else _int(target)


def _parse(x: Any) -> datetime | None:
    if isinstance(x, datetime):
        return x
    try:
        return datetime.fromisoformat(str(x)) if x else None
    except ValueError:
        return None


def decide(rec: dict[str, Any], *, active: bool, a: Any, current: Any, current_max: Any, now: datetime,
           window_until: datetime | None) -> tuple[str | None, Any]:
    """The next step for the current setting: ("set", amps) | ("restore", orig) | ("drop", None) | (None, why).

    `rec` = the memory (changed in place: seen, foreign, until). `active`: Plugwhen lets the wallbox charge from the grid itself
    now (and may write). `current` None: the wallbox is not reachable - nothing is written and nothing forgotten."""
    cur = amps_of(current)
    if cur is None:
        return None, "unreachable"
    written = rec.get("set")
    if not active:
        if written is None:
            return None, "nothing"   # nothing of Plugwhen's: never guessed
        orig = rec.get("orig")
        if same(cur, written) and orig is not None and not same(orig, cur):
            if rec.get("pending"):
                # review 2 (01.12.2026), C: the guard steps up and may land on Plugwhen's value by chance - only once it stood
                # one run (MIN_GAP), else it goes on by itself (raised: "drop") with its check of the room
                level = _parse(rec.get("level"))
                if level is None:
                    rec["level"] = now.isoformat()
                if level is None or now - level < MIN_GAP:
                    return None, "restore_pending"
            return "restore", _int(float(amps_of(orig)))
        rec.pop("level", None)
        if amps_of(written) is not None and cur < float(amps_of(written)) - 1e-6 and (orig is None or not same(orig, cur)):
            # review 01.12.2026, fund 1: lower than Plugwhen's value - the guard still throttles and took Plugwhen's value as its
            # original; it gives back to that value, then Plugwhen gives back its own original (at most PENDING_MAX later)
            since = _parse(rec.get("pending"))
            if since is None:
                rec["pending"] = now.isoformat()
            elif now - since >= PENDING_MAX:
                return "drop", None
            return None, "restore_pending"
        return "drop", None          # raised from outside (it stays as it is), or the original already
    if window_until is not None:   # review 2 (01.12.2026), E: kept first, also while a give-back waits (the guard reads it)
        held = _parse(rec.get("until"))
        if held is None or window_until > held:
            rec["until"] = window_until.isoformat()   # the window may grow, never shrink while it runs
    if rec.get("pending") and written is not None:
        if cur > float(amps_of(written)) + 1e-6:
            return "drop", None      # raised from outside meanwhile: it stays as it is
        if cur < float(amps_of(written)) - 1e-6:
            return None, "foreign"   # still the guard's: hands off, the give-back stays pending
        for k in ("pending", "foreign", "level"):
            rec.pop(k, None)         # the guard gave back to Plugwhen's value: its own again, a new window
        rec["seen"] = True
    if rec.get("foreign"):
        return None, "foreign"
    if written is not None:
        at = _parse(rec.get("at"))
        if not same(cur, written):
            if rec.get("seen") or at is None or now - at >= GRACE:
                rec["foreign"] = True   # the guard or the user: hands off until the window ends
                return None, "foreign"
            return None, "waiting"      # the command is not visible yet
        rec["seen"] = True
        value = hold_rule(a, cur, written, rec.get("orig"))
        if value is None:
            return None, "same"
        if at is not None and now - at < MIN_GAP:
            return None, "too_soon"
        return "set", value
    if current_max is None or cur < float(current_max) - 1e-6:
        return None, "below_max"         # lower already (probably the guard): its original must stay its own
    value = hold_rule(a, cur, None)
    return ("set", value) if value is not None else (None, "same")


def on_remove(rec: dict[str, Any] | None, current: Any) -> int | float | None:
    """The current to give back once when Plugwhen is removed (review 05.12.2026, A2/B3), None = nothing. Only where it is sure: the
    wallbox still shows Plugwhen's own value and its original is known. Not while a give-back waits for the guard (`pending`: the
    guard throttles and took Plugwhen's value as its original) or after a change from outside (`foreign`): a value written now could
    break the guard's throttling or undo the user's. A reload or restart never calls this (nothing is switched then)."""
    if not isinstance(rec, dict) or rec.get("pending") or rec.get("foreign"):
        return None
    cur, written, orig = amps_of(current), amps_of(rec.get("set")), amps_of(rec.get("orig"))
    if cur is None or written is None or orig is None or not same(cur, written) or same(orig, cur):
        return None
    return _int(float(orig))

def view(rec: dict[str, Any] | None, why: str | None, entity: str | None = None) -> dict[str, Any] | None:
    """The attribute `current` of the plan sensor (only shown); None while nothing is to do."""
    if rec is None and why is None:
        return None
    rec = rec or {}
    return {"entity": rec.get("entity") or entity, "written_a": rec.get("set"), "orig_a": rec.get("orig"),
            "window_until": rec.get("until"), "why": why}


def release_reason(*, charge_now: bool, mode: str | None, plugged: bool | None, switch_on: bool, clear: bool, shared: bool,
                   mix_state: str | None, pause: bool = False) -> str:
    """Why Plugwhen gave the charging current back (night of 03./04.12.2026: it stood on 16 A again at 23:44 and nothing in the
    state said why). Checked in the order the execution decides: a pause (review 05.12.2026, N2), "Charge now" (safety check or
    button), a mode other than direct,
    the switch "charging current to plan", a car not plugged in, a wallbox without one sure current setting, a shared wallbox, then
    the mixed mode (not in its grid state any more: "mix_<state>"). Anything else: "unknown"."""
    if pause:
        return "pause"
    if charge_now:
        return "charge_now"
    if mode not in ("direct", None):
        return "mode_" + str(mode)
    if not switch_on:
        return "switch_off"
    if plugged is False:
        return "not_plugged"
    if not clear:
        return "wallbox_unclear"
    if shared:
        return "shared"
    if mix_state and mix_state != "grid":
        return "mix_" + str(mix_state)
    return "unknown"


# ---------- 0.11.0 (step 2): a local daily count per reason of the give-back ----------
# Kept in Plugwhen's store (date -> {reason: count}, KEEP_DAYS). Only reason names and numbers, never an entity or a name.
# The sum of the last WEEK_DAYS days may go along with the weekly statistics (only with "Share anonymous data" on), but only
# with SEND_RELEASE_COUNTS: the statistics service keeps only fields it knows (it drops unknown ones without an error) and the
# privacy list does not name this field yet. Until both are done it stays off (docs/ENTWURF_DATENSCHUTZ_RUECKGABEGRUND.md).

SEND_RELEASE_COUNTS = False
KEEP_DAYS = 30
WEEK_DAYS = 7
MAX_REASONS = 20      # per day; a reason more is not counted
_REASON_LEN = 30


def _reason_name(reason: Any) -> str:
    name = re.sub(r"[^a-z0-9_]", "", str(reason or "").lower())[:_REASON_LEN]
    return name or "unknown"


def _day(x: Any) -> datetime | None:
    try:
        return datetime.strptime(str(x), "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def count_release(counts: dict[str, Any], reason: Any, now: datetime) -> None:
    """One give-back with `reason` (release_reason) on the day of `now` (local); days older than KEEP_DAYS and unreadable
    entries are dropped."""
    today = now.strftime("%Y-%m-%d")
    oldest = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    for k in list(counts):
        if _day(k) is None or not isinstance(counts[k], dict) or k < oldest:
            counts.pop(k, None)
    day = counts.setdefault(today, {})
    name = _reason_name(reason)
    if name not in day and len(day) >= MAX_REASONS:
        return
    day[name] = int(day.get(name) or 0) + 1


def release_week(counts: Any, now: datetime) -> dict[str, int] | None:
    """The sum per reason of the last WEEK_DAYS days up to today (not later days); None when there is none."""
    if not isinstance(counts, dict):
        return None
    today = now.strftime("%Y-%m-%d")
    first = (now - timedelta(days=WEEK_DAYS - 1)).strftime("%Y-%m-%d")
    out: dict[str, int] = {}
    for k, day in counts.items():
        if _day(k) is None or not isinstance(day, dict) or not first <= k <= today:
            continue
        for name, n in day.items():
            if isinstance(n, int) and n > 0:
                out[_reason_name(name)] = out.get(_reason_name(name), 0) + n
    return dict(sorted(out.items())) or None


def view_released(last: Any, now: datetime) -> dict[str, Any] | None:
    """The attribute `current` after a give-back: it says when and why (`released`), for `RELEASED_SHOW`; None afterwards."""
    if not isinstance(last, dict):
        return None
    at = _parse(last.get("at"))
    if at is None:
        return None
    try:
        if now - at > RELEASED_SHOW:
            return None
    except TypeError:
        return None
    return {"entity": last.get("entity"), "written_a": None, "orig_a": last.get("a"), "window_until": None, "why": "released",
            "released": {"at": last.get("at"), "reason": last.get("reason"), "a": last.get("a")}}
