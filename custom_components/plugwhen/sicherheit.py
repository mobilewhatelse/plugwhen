"""Safety check before every departure (pure Python, no Home Assistant imports).

Wish of the user after the field test of 16.11.2026: the car must be charged in any case. Two errors of Plugwhen's own (the full
target dropped at midnight, the wallbox paused at every new energy value) went unnoticed because the existing warning trusts
Plugwhen's own plan. This check does not:

* **Promise.** While the car is plugged in, the highest target Plugwhen planned for a departure is kept. If the planned target falls
  below it without the battery having got there, something is wrong (a setting changed by the user resets the promise).
  Field 16.12.2026: the planned target swings by a few points with every new computation (89.6 to 93.8 % in one night); the
  promise rises only on a jump of at least PROMISE_RISE points (a calendar trip, more range, a full charge), not with that noise.
* **From LEAD_H hours before every departure** (every day, weeks do not matter) it compares the promise with reality: still missing
  energy that only just fits into the time left at the wallbox's power, a planned target that fell, or a wallbox that does not charge
  although it should. Then Plugwhen switches the wallbox to "charge now" (the wallbox's grid mode, start, or evcc "now") and sends a
  message with the reason. A message alone in the night would not be read.
* "Charge now" ends when the target is reached, the departure is past, or the car was unplugged; the wallbox is given back.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

LEAD_H = 3.0            # the check starts this many hours before a departure
MIN_KWH = 0.5           # less missing energy is no reason to act
TIGHT = 0.6             # missing energy above this share of what still fits into the time left: charge now
TIGHT_TRIP = 0.8        # ... for a wallbox that was given the departure and the energy ("next trip"): it starts late on
                        # purpose, so the check waits longer before it takes over (18.11.2026: an alarm every such night)
STALL_MIN = 10          # a planned window without charging this long: charge now
PROMISE_RISE = 3.0      # the promise for the same departure rises only when the planned target lies this many points above it:
                        # the hourly new computation moves the target by up to about +-2 points (field 16.12.2026)
DROP_PCT = 5.0          # the planned target fell this much below the promise: charge now. Above the noise of the plan (it swung
                        # 89.6 to 93.8 %, 4.2 points, in the night of 16.12.2026, and the promise may sit at the top of it after a
                        # real rise); a real fall (16.11.2026: 100 -> 40 %) is far larger
DONE_MARGIN = 3.0       # the promise counts as kept this many percent below it (the noise of the plan; cars often stop at 99 %;
                        # the weekly full charge is booked as done there too, and its target then falls back on purpose)
SAME_DEPARTURE = timedelta(hours=3)   # a departure that moved by up to this much is still the same one
QUIET = timedelta(hours=3)            # after a message to the user no further one for this long (the wallbox is still switched)


@dataclass(frozen=True)
class Promise:
    departure: datetime
    target: float            # highest planned target in % for this departure


@dataclass(frozen=True)
class Alarm:
    reason: str              # "tight", "stalled", "target_fell"
    missing_kwh: float
    target: float
    soc: float | None
    hours_left: float


def update_promise(promise: Promise | None, departure: datetime | None, target: float | None, plugged: bool | None,
                   now: datetime, still_expected: bool = True, plug_source: bool = False) -> Promise | None:
    """The promise for the coming departure, kept while the car stays plugged in.

    For the same departure the promise rises only when the target lies at least PROMISE_RISE points above it (then to that
    target): the noise of the hourly new computation must not push it up step by step to its highest value (field 16.12.2026).

    `still_expected` = the promised departure is still one Plugwhen expects. False when the user took it away (a calendar
    trip deleted or moved, a departure entity changed): then the promise goes with it. Otherwise a planned departure that
    suddenly lies later is not believed, the promise stays as it was (never raised by the later departure's target).

    `plug_source` = the car has a plug source (a plug sensor or an evcc vehicle). If it has one but `plugged` is None (the
    wallbox is not reachable right now), nothing new is promised: a promise made while plugged in stays as it was (neither
    raised, moved nor dropped), none is made (field 17.12.2026: the car was on the road, the wallbox was unavailable for 28 s
    one minute before a departure, a new promise and a false alarm followed). Without any plug source as before."""
    if plugged is False:
        return None
    if promise is not None and now >= promise.departure + SAME_DEPARTURE:
        promise = None   # that departure is over
    if plugged is None and plug_source:
        return promise
    if departure is None or target is None:
        return None
    if promise is None or abs((departure - promise.departure).total_seconds()) > SAME_DEPARTURE.total_seconds():
        if promise is not None and still_expected and departure > promise.departure and now < promise.departure:
            return promise   # a later departure is planned while the promised one is still ahead: the promise stays
        return Promise(departure, float(target))
    rise = float(target) >= promise.target + PROMISE_RISE - 1e-9
    return Promise(max(departure, promise.departure), float(target) if rise else promise.target)


def missing_kwh(target: float, soc: float | None, capacity_kwh: float, efficiency: float) -> float:
    """Wallbox energy still needed for the target (with the charging losses)."""
    if soc is None:
        return 0.0
    return max(0.0, (target - soc) / 100.0 * capacity_kwh / max(0.1, efficiency))


def check(now: datetime, promise: Promise | None, planned_target: float | None, soc: float | None, *, plugged: bool | None,
          charging: bool, stalled_min: float, capacity_kwh: float, efficiency: float, max_kw: float | None,
          can_speed_up: bool = True, trip: bool = False, net_at: datetime | None = None,
          net_kwh: float | None = None) -> Alarm | None:
    """None, or why the car must charge now. `stalled_min` = minutes a planned window has been running without charging.

    `net_at`, `net_kwh` (the mixed mode, 0.11.0): Plugwhen puts the wallbox into next trip at `net_at` (its latest start),
    computed for `net_kwh` at the wallbox's full power. Before that time "tight" waits as long as the missing energy is covered
    by it (review 01.12.2026: a false alarm in the afternoon took the sun away); a stall and a fallen target still count.

    `can_speed_up` = switching to "charge now" would change something (False: the wallbox charges from the grid already, in its
    grid or next-trip mode). `trip` = the wallbox was given the departure and the energy and decides itself when to charge:
    the plan's windows are a proposal there, so a window without charging is no stall, and "tight" waits longer.

    A wallbox that charges as fast as it is allowed to is left alone and nothing is told: switching would gain nothing (wish
    of the user 18.11.2026: "if it charges, no message")."""
    if promise is None or plugged is False or soc is None:
        return None
    hours = (promise.departure - now).total_seconds() / 3600.0
    if hours <= 0 or hours > LEAD_H:
        return None
    if soc >= promise.target - DONE_MARGIN:
        return None   # kept (same margin as the end of "charge now")
    need = missing_kwh(promise.target, soc, capacity_kwh, efficiency)
    if need < MIN_KWH:
        return None

    def alarm(reason: str) -> Alarm:
        return Alarm(reason, round(need, 1), promise.target, soc, round(hours, 2))

    if charging and not can_speed_up and not trip:
        return None   # the wallbox charges from the grid at full power already: switching changes nothing, also for a fallen target
    if planned_target is not None and planned_target < promise.target - DROP_PCT:
        return alarm("target_fell")   # next trip: the wallbox was given too little energy and stops early, charging or not
    if charging and not can_speed_up:
        return None
    if not charging and not trip and stalled_min >= STALL_MIN:
        return alarm("stalled")
    if net_at is not None and now.timestamp() < net_at.timestamp() and net_kwh is not None and need <= float(net_kwh) + MIN_KWH:
        return None   # next trip comes in time for this energy (mixed mode)
    tight = TIGHT_TRIP if trip and not charging else TIGHT
    if max_kw and need >= tight * hours * max_kw:
        return alarm("tight")
    return None


def stall_start(since: datetime | None, now: datetime, window_running: bool, plugged: bool | None, charging_known: bool,
                charging: bool) -> datetime | None:
    """Since when a planned window has been running without charging, or None. Only a wallbox that says it does not charge
    counts: one that is not reachable (the Wi-Fi restarts at night) says nothing, and that is no reason to alarm."""
    if window_running and plugged is not False and charging_known and not charging:
        return since or now
    return None


def charge_now_done(now: datetime, promise: Promise | None, soc: float | None, plugged: bool | None) -> bool:
    """Ends "charge now": target reached, departure past, car unplugged, or nothing promised any more."""
    if promise is None or plugged is False:
        return True
    if now >= promise.departure:
        return True
    return soc is not None and soc >= promise.target - DONE_MARGIN


def alarm_text(language: str | None, a: Alarm, name: str, switched: bool = True,
               unreachable: bool = False) -> tuple[str, str]:
    """The message that Plugwhen switched to "charge now" and why - or, if the wallbox did not take it, that the user must
    start charging. `unreachable` (only without `switched`): the wallbox's entity could not be read, so it says that instead
    of "could not switch" (field 17.12.2026)."""
    lost = unreachable and not switched
    de = (language or "").lower().startswith("de")
    why = {
        "target_fell": ("das geplante Ziel war plötzlich niedriger als zugesagt", "the planned target suddenly fell below the promise"),
        "stalled": ("die Wallbox lädt nicht, obwohl sie laut Plan laden sollte", "the wallbox does not charge although the plan says so"),
        "tight": ("die Zeit bis zur Abfahrt wird knapp", "the time until the departure is getting short"),
    }[a.reason]
    h, m = int(a.hours_left), int(round((a.hours_left - int(a.hours_left)) * 60))
    if de:
        kwh = f"{a.missing_kwh:.1f}".replace(".", ",")
        return (f"Plugwhen · {name}: lädt jetzt" if switched
                else f"Plugwhen · {name}: Wallbox nicht erreichbar" if lost else f"Plugwhen · {name}: bitte Laden starten",
                f"Sicherheitsprüfung: {why[0]}. Es fehlen noch {kwh} kWh bis {a.target:.0f} % "
                f"(jetzt {a.soc:.0f} %), Abfahrt in {h} h {m:02d} min. "
                + ("Plugwhen hat auf „Jetzt laden“ geschaltet." if switched
                   else "Die Wallbox ist gerade nicht erreichbar. Ist das Auto angesteckt, bitte das Laden selbst starten."
                   if lost else
                   "Plugwhen konnte die Wallbox nicht auf „Jetzt laden“ schalten – bitte das Laden selbst starten."))
    return (f"Plugwhen · {name}: charging now" if switched
            else f"Plugwhen · {name}: wallbox not reachable" if lost else f"Plugwhen · {name}: please start charging",
            f"Safety check: {why[1]}. {a.missing_kwh:.1f} kWh missing to {a.target:.0f} % (now {a.soc:.0f} %), departure in "
            f"{h} h {m:02d} min. "
            + ("Plugwhen switched to “charge now”." if switched
               else "The wallbox is not reachable right now. If the car is plugged in, please start charging yourself."
               if lost else
               "Plugwhen could not switch the wallbox to “charge now” – please start charging yourself."))
