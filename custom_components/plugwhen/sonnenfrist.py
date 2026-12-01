"""Deadlines for the sun (pure Python, no Home Assistant imports; docs: KONZEPT_SONNENAUSBAU_E_H, F and G).

A deadline is a departure by which the car must have its target, and before which the grid should come as late as possible: the
sun of the days before it is used first, the grid part only in the last hours.

* The weekend (F, fixed days Saturday and Sunday): the deadline is the first known departure after Sunday 24:00 (Monday, or the
  day it really is after a holiday). A plan to an earlier departure (a trip on the weekend) is planned as always: trips first.
* The weekly full charge (G): the deadline is the first known departure after the LAST ticked day of the week (Saturday and
  Sunday: Monday), without one the evening of that day. Only the plan to it gets the full target; the sun of every ticked day
  before it may fill in (the bonus, only sun), the grid comes as late as for the weekend. Where both deadlines fall on the
  same departure they are the same (the earlier latest grid start wins).

The plan is made in two stages (`two_stage`): first as always; if it goes to the deadline and takes energy from the grid, a
second time with `grid_from` = deadline - (grid energy + 0.3 x planned sun) / preferred power - 1 hour, before which only the sun may be planned. If
the second plan does not reach the target (infeasible), the first one stays: a deadline never puts a target at risk. The rule
has no state of its own (a restart computes it again).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

WEEKEND = (5, 6)                         # Saturday and Sunday (decision of 01.12.2026: fixed days)
HORIZON = timedelta(days=7)              # a deadline further away than this is none (holidays, no departure known)
TOLERANCE = timedelta(hours=3)           # the plan's departure counts as the deadline this close to it (vollladen.HOLD_SLACK_H)
RESERVE = timedelta(hours=1)             # the grid part starts this much earlier than it would need at the preferred power
LONG_WEEKEND_DAYS = 2                    # the weekend may go on into Monday and Tuesday (holidays) while the car stays home
MIN_GRID_KWH = 0.05                      # less grid than this: nothing to move
MIN_BONUS_KWH = 4.0                      # the sun bonus of the full charge only with at least this much usable sun today
MIN_SUN_KW = 1.0                         # a quarter hour with real sun (horizon.MIN_SUN_KW)
EVENING_H = 20                           # without a departure: full by this hour of the last day (vollladen.EVENING_H)
DONE_MARGIN = 1.0                        # full counts this many percent below the target (vollladen.DONE_MARGIN)
PRE_EVENING_H = 18                       # without a departure the full charge opens at this hour the evening before (fund 10)
SUN_TRUST = 0.7                         # share of the planned sun that is counted on (voraus.SUN_TRUST, a test keeps them equal)


def _utc(t: datetime) -> datetime:
    return t.astimezone(timezone.utc) if t.tzinfo is not None else t


as_utc = _utc


def _in_zone(t_utc: datetime, like: datetime) -> datetime:
    return t_utc.astimezone(like.tzinfo) if like.tzinfo is not None else t_utc


def _midnight(d, like: datetime) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=like.tzinfo)


def first_after(border: datetime, now: datetime, departures) -> datetime | None:
    """The first departure after `border` if no departure lies between `border` and `now` (the car has not left since) and it is
    still ahead, within `HORIZON` of now; else None."""
    deps = sorted((d for d in departures if d is not None), key=_utc)
    if any(_utc(border) <= _utc(d) <= _utc(now) for d in deps):
        return None
    nxt = next((d for d in deps if _utc(d) > _utc(border) and _utc(d) > _utc(now)), None)
    if nxt is None or _utc(nxt) - _utc(now) > HORIZON:
        return None
    return nxt


def weekend_deadline(now: datetime, departures) -> datetime | None:
    """The weekend's deadline: the first known departure after Sunday 24:00. From Wednesday to Sunday the coming Monday 00:00
    counts; on Monday and Tuesday (a long weekend: a holiday or two) the Monday of this week as long as the car has not left since
    (`departures` may contain the past departures of the week: one after Monday 00:00 that is past ends the weekend), else the
    coming one. None without a departure in the next 7 days."""
    today = now.date()
    monday = today - timedelta(days=today.weekday())
    if today.weekday() <= LONG_WEEKEND_DAYS - 1:
        dl = first_after(_midnight(monday, now), now, departures)
        if dl is not None:
            return dl
    return first_after(_midnight(monday + timedelta(days=7), now), now, departures)


def applies(plan_departure: datetime | None, deadline: datetime | None) -> bool:
    """Does the plan go to the deadline (within `TOLERANCE`)?"""
    return (plan_departure is not None and deadline is not None
            and abs(_utc(plan_departure) - _utc(deadline)) <= TOLERANCE)


def grid_from(deadline: datetime | None, grid_kwh: float | None, pref_kw: float, now: datetime,
              sun_kwh: float | None = 0.0) -> datetime | None:
    """The latest sensible start of the grid part: the deadline less the grid energy at the preferred power (the longest sensible
    duration) less `RESERVE`, in real hours (also over the change of the clock), never before `now`. None without grid energy.
    `sun_kwh`, the sun planned before the deadline: its untrusted share (1 - `SUN_TRUST`) counts as grid energy too (review fund
    5: a forecast is no promise; if the sun stays away, the time behind `grid_from` must still be enough for more than the grid
    part)."""
    if deadline is None or not grid_kwh or grid_kwh < MIN_GRID_KWH or not pref_kw or pref_kw <= 0:
        return None
    energy = float(grid_kwh) + (1.0 - SUN_TRUST) * max(0.0, float(sun_kwh or 0.0))
    t = _utc(deadline) - timedelta(hours=energy / float(pref_kw)) - RESERVE
    return now if t <= _utc(now) else _in_zone(t, deadline)


def full_deadline(now: datetime, days, departures) -> tuple[datetime, date] | None:
    """The deadline of the weekly full charge (G): (deadline, last day). The last day is the last ticked weekday (0=Monday) from
    today on in this week (Monday to Sunday); the deadline is the first known departure after its 24:00 (within `HORIZON`),
    without one the evening of the last day (`EVENING_H`, as the full charge without a departure). None when no ticked day is
    left this week."""
    today = now.date()
    ticked = set(days or ())
    ahead = [today + timedelta(days=k) for k in range(7 - today.weekday()) if (today + timedelta(days=k)).weekday() in ticked]
    if not ahead:
        return None
    last = ahead[-1]
    border = _midnight(last + timedelta(days=1), now)
    nxt = next((d for d in sorted((d for d in departures if d is not None), key=_utc) if _utc(d) > _utc(border)), None)
    if nxt is not None and _utc(nxt) - _utc(border) <= HORIZON:
        return nxt, last
    return datetime(last.year, last.month, last.day, EVENING_H, 0, tzinfo=now.tzinfo), last


def full_open(now: datetime, days) -> bool:
    """Without a known departure the weekly full charge is open only from the evening (`PRE_EVENING_H`) before the first ticked
    day of the next 7 days (review fund 10: for a Saturday not on Monday already; without a forecast and with "early" the car would
    be at 100 % for the whole week). A ticked today counts as open."""
    ticked = set(days or ())
    first = next((now.date() + timedelta(days=k) for k in range(7) if (now.date() + timedelta(days=k)).weekday() in ticked), None)
    if first is None:
        return False
    eve = first - timedelta(days=1)
    return _utc(now) >= _utc(datetime(eve.year, eve.month, eve.day, PRE_EVENING_H, 0, tzinfo=now.tzinfo))


def known(departures, now: datetime, entity: datetime | None = None) -> list[datetime]:
    """The departures the deadlines are taken from. An entity departure wins (review B5): a coming departure before it (learned,
    e.g. Monday when the entity says Tuesday) is not a departure of the car and goes; past ones and later ones stay."""
    deps = [d for d in departures if d is not None]
    if entity is None:
        return deps
    return [d for d in deps if not (_utc(now) < _utc(d) < _utc(entity))]


def full_trip_index(departures: list[datetime], deadline: datetime | None) -> int | None:
    """Which of the coming departures gets the range of the full target: the first that is the deadline (within `TOLERANCE`)."""
    if deadline is None:
        return None
    return next((i for i, d in enumerate(departures) if applies(d, deadline)), None)


def bonus(*, now: datetime, deadline: datetime | None, days, sun_kw_now: float | None, usable_kwh: float, habit: bool,
          soc: float | None, target: float) -> bool:
    """The sun bonus of the weekly full charge (G 3 step 4): on a ticked day before the deadline the wallbox stays in its sun mode
    in every quarter hour with real sun (`MIN_SUN_KW`), also where the plan needs none - only sun, up to the target of the full
    charge (also above the limit for several days, decision of 01.12.2026). Only with a learned plug-in habit and when the sun
    the car can use today from now on (`usable_kwh`, weighted with the habit and the trust in the forecast) is at least
    `MIN_BONUS_KWH`."""
    if deadline is None or not habit or soc is None or _utc(now) >= _utc(deadline):
        return False
    if now.weekday() not in set(days or ()):
        return False
    if sun_kw_now is None or sun_kw_now < MIN_SUN_KW or usable_kwh < MIN_BONUS_KWH:
        return False
    return soc < target - DONE_MARGIN


def two_stage(first: dict[str, Any], plan_for: Callable[..., dict[str, Any]], kwh: float, *, now: datetime,
              plan_departure: datetime | None, deadline: datetime | None, pref_kw: float,
              forecast: bool = True) -> tuple[dict[str, Any], datetime | None, str]:
    """(plan, grid_from or None, why). `first` is the plan as always, `plan_for(kwh, grid_from)` makes the second one. The first
    plan stays without a forecast (nobody knows where the sun would be), without a deadline, for a plan to another departure, when
    it is not planned or takes nothing from the grid, when the grid would have to start now anyway, and when the second plan
    does not reach the target."""
    if not forecast:
        return first, None, "no_forecast"
    if first.get("status") != "planned":
        return first, None, "not_planned"
    if not applies(plan_departure, deadline):
        return first, None, "other_departure" if deadline is not None else "no_deadline"
    gf = grid_from(deadline, first.get("grid_kwh"), pref_kw, now, first.get("available_kwh"))
    if gf is None:
        return first, None, "no_grid"
    if _utc(gf) <= _utc(now):
        return first, None, "now"
    second = plan_for(kwh, gf)
    if second.get("status") != "planned":
        return first, None, "infeasible"
    return second, gf, "deadline"
