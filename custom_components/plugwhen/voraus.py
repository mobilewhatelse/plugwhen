"""Charging for several days at once (pure Python, no Home Assistant imports).

Wish of a user after the field test of November 2026: thinking from day to day charges a few kWh every night and makes a frequent
driver plug in every day. Replayed with 255 real days of one car: 5.6 charges a week of 13 kWh, a third of them below 8 kWh; with
three days ahead 3.2 charges a week of 26 kWh.

Two targets:

* **must** - the next trip (with the reserve, as chosen: left after the trip, or the least range at the departure). The warning,
  the promise and the safety check only know this one: nobody is told to plug in while the car has enough for the next trip.
* **comfort** - the trips of the next `days` days with the reserve, at most the everyday limit (e.g. 80 %; a need above it, a long
  trip or the weekly full charge, still counts). Charging goes up to here.

Charging **starts** only when the battery is below must, and then **fills** to comfort. Without that a car that is always plugged
in would again top up a few kWh every night. With only **one trip** in the next `days` days (0.11.0) a charge that starts anyway
fills up to the limit for several days (the plan to that departure uses the sun until then itself, so it is not taken off the
target as well): the days after it are not known yet, and the car is charged from the grid in any case. No trip at all: no fill.

**With a solar plant the sun comes first:** what the forecast says the sun can deliver while the car stands at home between the
coming trips - and is usually plugged in then, as learned from the plug-in times - is left to the sun; only the rest of the
comfort part is taken from the grid. Only what can be planned is counted: without a learned habit (fewer than 14 days of
plug-in times, plugs.SHARE_MIN_DAYS) no sun is counted at all (0.11.0, `sun_basis` "none") - careful until enough is learned.
Must is always charged in time. Without a forecast nothing is left out. Sun that comes while the car is plugged in is always used, plan or not: the wallbox's sun mode stays in
charge and Plugwhen never limits it.

**Comfort sun first (0.11.0, field case 11./12.12.2026):** only must has the deadline of the next departure and may come from the
grid. The comfort part belongs to the trip that really needs it (`Ahead.deadline`: the trip whose point decides the comfort target;
none with only one trip - nothing needs it then). Its grid comes only as late as possible before that trip (`Ahead.grid_from`:
counted back from it in the time the car is at home, at the preferred power, plus `COMFORT_RESERVE`); before it only the sun
(`sun_first`, the "plan twice" of sonnenfrist.two_stage). Where the sun is not enough comfort stays partly uncharged; never below
must. Without a forecast (nothing to wait for) the coordinator keeps the rule as before.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from .horizon import MIN_SUN_KW, QUARTER, QUARTER_H, Trip, away_hours
except ImportError:  # pragma: no cover
    from horizon import MIN_SUN_KW, QUARTER, QUARTER_H, Trip, away_hours

DEFAULT_DAYS = 3          # trips of this many days are charged at once (1 = every day on its own, as before)
MAX_DAYS = 7
DEFAULT_CAP = 80.0        # everyday limit of the comfort target in %
START_MARGIN = 0.5        # charging starts this many percent below must
DONE_MARGIN = 1.0         # the fill ends this many percent below comfort (cars often stop a little early)
HOLD_BAND = 5.0           # a running fill keeps its target while a newly computed one differs less than this (percent): the
                          # forecast, the weather and the learning move it a little all the time, and every new value makes a
                          # wallbox with a "next trip" mode stop and plan again
SUN_TRUST = 0.7           # share of the forecast sun that is counted on (a forecast is no promise, and the car may come home later)
COMFORT_RESERVE = timedelta(hours=1)   # the comfort grid starts this much earlier than it would need (sonnenfrist.RESERVE)
MIN_COMFORT_KWH = 0.05    # less comfort than this: nothing to plan
CUT_MARGIN_KWH = 0.5      # a cut comfort plan is used only when it brings this much more than must (coordinator._fit_ahead)


def _utc(t: datetime) -> datetime:
    return t.astimezone(timezone.utc) if t.tzinfo is not None else t


def _in_zone(t_utc: datetime, like: datetime) -> datetime:
    return t_utc.astimezone(like.tzinfo) if like.tzinfo is not None else t_utc


@dataclass(frozen=True)
class Ahead:
    target_soc: float        # what to charge to now, %
    filling: bool            # a fill to comfort is running
    must_soc: float
    comfort_soc: float       # before the sun is taken off
    sun_kwh: float           # wallbox energy left to the sun in the coming home windows
    sun_basis: str | None          # "plug_times" (hours the car is usually plugged in), "none" (no habit learned yet: no sun
                                   # counted, 0.11.0; before it was "home") or None (no forecast)
    trips: int               # trips counted for comfort
    days: int
    deadline: datetime | None = None    # 0.11.0: the departure that needs the comfort part (None: no trip needs it, sun only)
    grid_from: datetime | None = None   # 0.11.0: the comfort part's grid not before this (None: no grid for it)

    def as_dict(self) -> dict[str, Any]:
        return {"target_soc": self.target_soc, "filling": self.filling, "must_soc": self.must_soc, "comfort_soc": self.comfort_soc,
                "sun_kwh": self.sun_kwh, "sun_basis": self.sun_basis, "trips": self.trips, "days": self.days,
                "deadline": self.deadline.isoformat() if self.deadline else None,
                "grid_from": self.grid_from.isoformat() if self.grid_from else None}


def trips_ahead(trips: list[Trip], first: datetime, days: int) -> list[Trip]:
    """The trips counted for comfort: from the departure `first` on, within `days` days of it."""
    end = first + timedelta(days=max(1, days)) - timedelta(minutes=1)
    return sorted((t for t in trips if first - timedelta(minutes=1) <= t.departure <= end), key=lambda t: t.departure)


def comfort_points(ahead: list[Trip]) -> list[float]:
    """For every one of these trips: the range to have at the first departure so that this trip still starts with its own
    target without charging in between - what the trips before it use (the high value where known, else the typical one)
    plus its target range."""
    out, used = [], 0.0
    for t in ahead:
        out.append(used + float(t.km_target))
        used += max(float(t.km_typical or 0.0), float(getattr(t, "km_high", None) or 0.0))
    return out


def comfort_km(ahead: list[Trip]) -> float:
    """The largest of them: usually the last trip decides, a long trip in the middle decides itself."""
    return max(comfort_points(ahead), default=0.0)


def sun_between_kwh(home_from: datetime, until: datetime, sun_kw: dict[datetime, float] | None, max_kw: float,
                    plug_share: dict[tuple[int, int], float] | None) -> float:
    """Wallbox energy the forecast sun can be planned to deliver between `home_from` (the car at home) and `until`, weighted with
    how often the car is plugged in at that weekday and hour. Without a learned habit (None) nothing (0.11.0)."""
    if not sun_kw or plug_share is None or until <= home_from:
        return 0.0
    total = 0.0
    t = home_from.replace(minute=(home_from.minute // 15) * 15, second=0, microsecond=0)
    while t < until:
        end = t + QUARTER
        frac = (min(end, until) - max(t, home_from)).total_seconds() / 900.0
        kw = min(max_kw, max(0.0, sun_kw.get(t, 0.0)))
        if frac > 0 and kw >= MIN_SUN_KW:
            total += kw * QUARTER_H * frac * plug_share.get((t.weekday(), t.hour), 0.0)
        t = end
    return total


def usable_avail(now: datetime, sun_kw: dict[datetime, float] | None, plug_share: dict[tuple[int, int], float] | None,
                 plugged: bool | None) -> dict[datetime, float] | None:
    """L1 (KONZEPT_ALLE_WALLBOXEN): the forecast for the plan to the next departure, only where the car can use it. The running
    plug-in time stays in full - plugged in (or not known), the rest of today; later quarter hours are weighted with how often the
    car is plugged in at that weekday and hour (`plug_share`). Not plugged in: weighted from now on. Without a learned habit (None)
    the forecast counts only until the end of today. The plan (plan.py) stays as it is; this only changes what it gets."""
    if sun_kw is None:
        return None
    midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=now.tzinfo)
    q0 = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    out: dict[datetime, float] = {}
    for t, kw in sun_kw.items():
        if t < q0:
            continue
        today = t < midnight
        if plug_share is None:
            if today:
                out[t] = kw
            continue
        if today and plugged is not False:
            out[t] = kw
        else:
            out[t] = round(kw * plug_share.get((t.weekday(), t.hour), 0.0), 3)
    return out


def sun_windows_kwh(now: datetime, ahead: list[Trip], sun_kw: dict[datetime, float] | None, max_kw: float,
                    plug_share: dict[tuple[int, int], float] | None = None) -> list[float]:
    """Wallbox energy the forecast sun can be planned to deliver in each home window between these trips (window k lies between
    trip k and trip k+1). Only what can be planned counts:

    * the car stands at home (between a trip's return and the next departure), and
    * it is usually plugged in at that weekday and hour (`plug_share`, learned from the recorded plug-in times: a car that
      comes home at three and is plugged in at six gets no sun between three and six). Without a learned habit (None) no
      sun counts (0.11.0; before, the time at home counted - and a car that is never plugged in by day was planned with sun).

    The sun before the first departure is not counted here: the plan to that departure uses it itself. Sun that comes while
    the car happens to be plugged in is used anyway (the wallbox's sun mode), it is just not counted on in advance."""
    return [sun_between_kwh(max(now, prev.departure + timedelta(hours=away_hours(float(prev.km_typical or 0.0)))), nxt.departure,
                            sun_kw, max_kw, plug_share) for prev, nxt in zip(ahead, ahead[1:])]


def sun_later_kwh(now: datetime, ahead: list[Trip], sun_kw: dict[datetime, float] | None, max_kw: float,
                  plug_share: dict[tuple[int, int], float] | None = None) -> float:
    """All of it together."""
    return sum(sun_windows_kwh(now, ahead, sun_kw, max_kw, plug_share))


def comfort_grid_from(now: datetime, ahead: list[Trip], deadline: datetime | None, kwh: float, pref_kw: float | None) -> datetime | None:
    """The latest sensible start of the comfort part's grid: counted back from `deadline` (a departure in `ahead`) in the time the
    car is at home (before the first departure, and between a trip's return and the next departure), `kwh` at the preferred power
    plus `COMFORT_RESERVE`. `now` when the time at home is not enough (the grid is due). None without a deadline or energy."""
    if deadline is None or kwh is None or kwh < MIN_COMFORT_KWH or not pref_kw or pref_kw <= 0:
        return None
    left = timedelta(hours=float(kwh) / float(pref_kw)) + COMFORT_RESERVE
    homes: list[tuple[datetime, datetime]] = []
    prev: Trip | None = None
    for nxt in sorted(ahead, key=lambda t: _utc(t.departure)):
        if _utc(nxt.departure) > _utc(deadline):
            break
        start = now if prev is None else max(now, prev.departure + timedelta(hours=away_hours(float(prev.km_typical or 0.0))), key=_utc)
        if _utc(nxt.departure) > _utc(start):
            homes.append((start, nxt.departure))
        prev = nxt
    for start, end in reversed(homes):
        span = _utc(end) - _utc(start)
        if span >= left:
            return _in_zone(_utc(end) - left, end)
        left -= span
    return now


def sun_first(plan_for: Callable[..., dict[str, Any]], must_kwh: float, wish_kwh: float, now: datetime, departure: datetime,
              grid_from: datetime | None) -> tuple[dict[str, Any] | None, float, str]:
    """(plan, energy, why) for a charge with a comfort part: must (`must_kwh`) by `departure` as always, the comfort part above it
    (up to `wish_kwh`) sun first - its grid not before `grid_from` (None: no grid for it at all). `plan_for(kwh, grid_from=None)`
    makes a plan to `departure` (plan.make_plan). why:

    * "none" - no comfort part: (None, must, "none"), the plan as always;
    * "grid_now" - `grid_from` is reached: (None, wish, "grid_now"), the plan as always for the whole wish (the trip that needs it
      is close);
    * "sun" / "late_grid" - a plan in which the comfort part takes only the sun and, with "late_grid", the grid from `grid_from` on.
      Planned in two steps (sonnenfrist.two_stage): the whole wish with the grid held back; if that does not fit, what fits of it
      (at least must plus `CUT_MARGIN_KWH`); else the plan for must alone as always. The energy is never below must."""
    must_kwh, wish_kwh = max(0.0, float(must_kwh or 0.0)), max(0.0, float(wish_kwh or 0.0))
    if wish_kwh - must_kwh < MIN_COMFORT_KWH:
        return None, must_kwh, "none"
    if grid_from is not None and _utc(grid_from) <= _utc(now):
        return None, wish_kwh, "grid_now"
    late = grid_from if grid_from is not None and _utc(grid_from) < _utc(departure) else departure
    why = "late_grid" if late is not departure else "sun"
    plan = plan_for(wish_kwh, grid_from=late)
    if plan.get("status") == "planned":
        return plan, wish_kwh, why
    fit = math.floor(float(plan.get("planned_kwh") or 0.0) * 10.0) / 10.0
    fit = min(wish_kwh, fit)
    if fit > must_kwh + CUT_MARGIN_KWH:
        cut = plan_for(fit, grid_from=late)
        if cut.get("status") == "planned":
            return cut, fit, why
    return plan_for(must_kwh), must_kwh, why


def decide(soc: float | None, must_soc: float, comfort_soc: float, filling: bool, plugged: bool | None) -> tuple[float, bool]:
    """(target now, fill running). Starts below must, fills to comfort, ends there or when the car is unplugged."""
    if soc is None or comfort_soc <= must_soc + START_MARGIN:
        return must_soc, False
    if soc < must_soc - START_MARGIN:
        filling = True
    elif plugged is False or soc >= comfort_soc - DONE_MARGIN:
        filling = False
    return (comfort_soc if filling else must_soc), filling


def look_ahead(now: datetime, trips: list[Trip], first: datetime | None, soc: float | None, must_soc: float, *, days: int,
               cap_soc: float, capacity_kwh: float, consumption: float, efficiency: float, filling: bool, plugged: bool | None,
               sun_kw: dict[datetime, float] | None = None, max_kw: float = 11.0, held_soc: float | None = None,
               plug_share: dict[tuple[int, int], float] | None = None, pref_kw: float | None = None) -> Ahead:
    """The target for now. `must_soc` = the target of the next departure as planned so far (with the weekly full charge, if any).
    `held_soc` = the target of the fill that is running (None = none). The result is never below `must_soc`. `pref_kw` (the
    preferred power of the plan): with it the comfort part's latest grid start is computed (`Ahead.grid_from`)."""
    days = max(1, min(MAX_DAYS, int(days)))
    ahead = trips_ahead(trips, first, days) if first is not None else []
    if days <= 1 or not ahead or capacity_kwh <= 0 or consumption <= 0:
        return Ahead(round(must_soc, 1), False, round(must_soc, 1), round(must_soc, 1), 0.0, None, len(ahead), days)
    limit = max(cap_soc, must_soc)
    per_kwh = max(0.1, efficiency) / capacity_kwh * 100.0
    deciding = None   # the trip whose point decides the comfort target (0.11.0: its deadline); None with one trip only
    if len(ahead) == 1:
        # one trip only (0.11.0): a charge from the grid that starts anyway goes up to the limit for several days. The sun until
        # that departure is not taken off: the plan to this very departure fills with it itself (review 01.12.2026, fund 6 - taken
        # off here as well, it counted twice and the car ended about the sun short of the limit)
        comfort = limit
        sun = 0.0
        with_sun = limit
    else:
        points = [km * consumption / capacity_kwh * 100.0 for km in comfort_points(ahead)]
        comfort = max(must_soc, min(limit, max(points)))
        # the sun helps a trip only if it comes before that trip: for every trip its own need minus the sun of the home windows
        # before it, and the largest of these counts (sun after the long trip in the middle does not make that trip shorter)
        windows = [w * SUN_TRUST for w in sun_windows_kwh(now, ahead, sun_kw, max_kw, plug_share)]
        values = [pt - sum(windows[:k]) * per_kwh for k, pt in enumerate(points)]
        with_sun = max(must_soc, min(limit, max(values)))
        sun = sum(windows)
        k = max(range(len(values)), key=values.__getitem__)
        deciding = ahead[k] if k > 0 else None   # the first trip's own point is must
    if filling and held_soc is not None and abs(with_sun - held_soc) < HOLD_BAND:
        with_sun = max(must_soc, held_soc)   # the running fill keeps its target
    target, filling = decide(soc, must_soc, with_sun, filling, plugged)
    target = max(target, must_soc)
    deadline = deciding.departure if deciding is not None and target > must_soc + 0.05 else None
    grid_from = None
    if deadline is not None and pref_kw:
        kwh = max(0.0, target - max(must_soc, soc if soc is not None else must_soc)) / per_kwh
        grid_from = comfort_grid_from(now, ahead, deadline, kwh, pref_kw)
    return Ahead(round(target, 1), filling, round(must_soc, 1), round(comfort, 1), round(sun, 1),
                 ("plug_times" if plug_share is not None else "none") if sun_kw else None, len(ahead), days, deadline, grid_from)
