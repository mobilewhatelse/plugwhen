"""Coordinator: once a week full raises the target for a plan that includes the chosen day, and marks the week done.

Runs in the Home Assistant image (imports homeassistant):
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/w" -w /w --entrypoint python \
  ghcr.io/home-assistant/home-assistant:2026.11.1 tests/install/coord_vollladen_test.py
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co, vollladen as vl  # noqa: E402
from custom_components.plugwhen.need import Need  # noqa: E402

TZ = timezone(timedelta(hours=1))
FRI_EVENING = datetime(2026, 11, 20, 18, 0, tzinfo=TZ)
MON_MORNING = datetime(2026, 11, 23, 7, 0, tzinfo=TZ)


def bare() -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.efficiency_of = lambda v: 0.9
    return p


def car(soc: float, departure=MON_MORNING) -> co.Vehicle:
    v = co.Vehicle("sub", "Auto", {"capacity_kwh": 60})
    v.weekly_full, v.weekly_days, v.weekly_target = True, vl.DEFAULT_DAY_SET, 100.0
    v.soc, v.departure = soc, departure
    v.need = Need(km=100, kwh=20, target_soc=45.0, charge_kwh=0.0, reachable=True, source="reserve")
    return v


class WeeklyFullTests(unittest.TestCase):
    def test_target_raised_for_a_plan_over_the_weekend(self):
        v = car(50.0)
        bare()._weekly_full(v, FRI_EVENING, None)
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.weekly_day.weekday(), 5)
        self.assertEqual(v.need.target_soc, 100.0)
        self.assertEqual(v.need.source, "weekly_full")
        self.assertAlmostEqual(v.need.charge_kwh, round(30.0 / 0.9, 1))   # 50 % of 60 kWh, with the charging losses

    def test_off_changes_nothing(self):
        v = car(50.0)
        v.weekly_full = False
        bare()._weekly_full(v, FRI_EVENING, None)
        self.assertFalse(v.weekly_active)
        self.assertEqual(v.need.target_soc, 45.0)

    def test_full_marks_the_week_done(self):
        v = car(99.5)
        sat = FRI_EVENING + timedelta(hours=16)
        bare()._weekly_full(v, sat, None)
        self.assertEqual(v.weekly_done, vl.week_key(sat.date()))
        self.assertFalse(v.weekly_active)
        self.assertEqual(v.need.target_soc, 45.0)
        bare()._weekly_full(v, sat + timedelta(days=1), None)   # Sunday: not again this week
        self.assertIsNone(v.weekly_day)

    def test_departure_before_the_day_keeps_the_normal_target(self):
        v = car(50.0, departure=FRI_EVENING + timedelta(hours=4))
        bare()._weekly_full(v, FRI_EVENING, None)
        self.assertFalse(v.weekly_active)
        self.assertEqual(v.need.target_soc, 45.0)

    def test_a_higher_normal_target_stays(self):
        v = car(50.0)
        v.weekly_target = 80.0
        v.need = Need(km=400, kwh=90, target_soc=95.0, charge_kwh=30.0, reachable=True, source="learned")
        bare()._weekly_full(v, FRI_EVENING, None)
        self.assertEqual(v.need.target_soc, 95.0)

    def test_look_ahead_plans_the_range_of_the_full_target(self):
        v = car(50.0)
        v.departure_source, v.trips, v.consumption = "entity", [], 0.2
        bare()._weekly_full(v, FRI_EVENING, None)
        trips = bare()._trips(v, FRI_EVENING, 60.0)
        mon = [t for t in trips if t.departure == MON_MORNING]
        self.assertEqual(len(mon), 1)
        self.assertAlmostEqual(mon[0].km_target, 300.0)   # 100 % of 60 kWh at 0.2 kWh/km

    def test_look_ahead_full_target_also_for_a_calendar_trip(self):
        # field test 16.11.2026: the departure came from the calendar (Buero, 59 km); the look-ahead kept its 100 km range
        v = car(50.0)
        v.departure_source, v.consumption = "calendar", 0.2
        v.trips = [{"departure": MON_MORNING.isoformat(), "km": 59.0, "range_km": 100.0}]
        bare()._weekly_full(v, FRI_EVENING, None)
        mon = [t for t in bare()._trips(v, FRI_EVENING, 60.0) if t.departure == MON_MORNING]
        self.assertEqual(len(mon), 1)
        self.assertAlmostEqual(mon[0].km_target, 300.0)
        v.weekly_full = False
        mon = [t for t in bare()._trips(v, FRI_EVENING, 60.0) if t.departure == MON_MORNING]
        self.assertLess(mon[0].km_target, 300.0)

    def test_the_card_shows_the_range_of_the_full_target(self):
        # field test 16.11.2026: '100 % (100.0 km)' - the reserve range stood next to the full target
        v = car(50.0)
        v.consumption = 0.2
        bare()._weekly_full(v, FRI_EVENING, None)
        self.assertEqual(v.need.source, "weekly_full")
        self.assertEqual(v.need.target_soc, 100.0)
        self.assertGreater(v.need.km, 100.0)
        self.assertAlmostEqual(v.need.kwh, 100.0 / 100.0 * float(v.cfg.get("capacity_kwh") or 60.0), places=1)

    def test_only_the_first_departure_gets_the_full_target(self):
        # 18.11.2026: full by Thu 07:00 (learned) and a calendar trip at 20:00 the same day; the full target was kept for both,
        # so after the morning trip the evening one "needed" the battery full again: "charging needed tomorrow, 11 kWh"
        v = car(82.0, departure=MON_MORNING)
        v.departure_source, v.consumption = "entity", 0.2   # the morning departure (learned live; the test car has no model)
        evening = MON_MORNING + timedelta(hours=13)
        v.trips = [{"departure": evening.isoformat(), "km": 65.0, "range_km": 100.0}]
        p = bare()
        p._weekly_full(v, FRI_EVENING, None)
        # 0.11.0 (G): the deadline is the first departure after the last ticked day (Monday 07:00) - only it gets the full
        # target, the later trip that day not (before: the hold was set to the evening by hand here, which now IS the deadline)
        self.assertEqual(v.weekly_hold, MON_MORNING)
        trips = {t.departure: t for t in p._trips(v, FRI_EVENING, 60.0)}
        self.assertAlmostEqual(trips[MON_MORNING].km_target, 300.0)
        self.assertLess(trips[evening].km_target, 300.0)

    def test_the_full_target_goes_to_the_calendar_trip_when_it_comes_first(self):
        v = car(50.0)
        v.departure_source, v.consumption = "calendar", 0.2
        early = MON_MORNING - timedelta(hours=1)
        v.trips = [{"departure": early.isoformat(), "km": 59.0, "range_km": 100.0}]
        bare()._weekly_full(v, FRI_EVENING, None)
        trips = {t.departure: t for t in bare()._trips(v, FRI_EVENING, 60.0)}
        self.assertAlmostEqual(trips[early].km_target, 300.0)
        later = [t for d, t in trips.items() if d > early]
        self.assertTrue(all(t.km_target < 300.0 for t in later))

    def test_look_ahead_unchanged_when_off(self):
        v = car(50.0)
        v.weekly_full = False
        v.departure_source, v.trips, v.consumption = "entity", [], 0.2
        trips = bare()._trips(v, FRI_EVENING, 60.0)
        self.assertLess(max(t.km_target for t in trips), 300.0)

    def test_evcc_plan_gets_the_full_target(self):
        v = car(50.0)
        v.departure_source, v.trips, v.consumption = "entity", [], 0.2
        bare()._weekly_full(v, FRI_EVENING, None)
        v.horizon = {"status": "ok", "first_need": {"departure": MON_MORNING.isoformat()}}
        ahead, _week, reason, _ = bare().evcc_plan_inputs(v, FRI_EVENING)
        self.assertEqual(reason, "planned")
        self.assertEqual(ahead["target_soc"], 100.0)

    def test_evcc_checks_limit_mode_and_start_only_read(self):
        # KONZEPT_ALLE_WALLBOXEN L7: full charge 100 % for Monday, evcc's loadpoint limit 80 % and the loadpoint off: both told
        # in "Plan for evcc", nothing written; evcc's planned start next to Plugwhen's latest grid start (weekend, F)
        v = car(50.0)
        v.mode, v.cfg[co.V_EVCC_VEHICLE] = "evcc", "db:1"
        v.departure_source, v.trips, v.consumption = "entity", [], 0.2
        bare()._weekly_full(v, FRI_EVENING, None)
        v.horizon = {"status": "ok", "first_need": {"departure": MON_MORNING.isoformat()}}
        v.charge_plan = {"status": "planned", "deadline": {"kind": "weekend", "grid_from": "2026-11-23T02:40:00+01:00"}}
        p = bare()
        p._written, p.evcc_state = {}, {"vehicles": {"db:1": {"title": "Auto"}}, "loadpoints": [
            {"vehicleName": "db:1", "mode": "off", "limitSoc": 80, "effectiveLimitSoc": 80, "planActive": True,
             "planProjectedStart": "2026-11-23T01:30:00+01:00"}]}
        c = p.evcc_plan_for(v, FRI_EVENING)["checks"]
        self.assertEqual((c["mode_off"], c["limit_soc"], c["limit_below"]), (True, 80, True))
        self.assertEqual((c["planned_start"], c["grid_from"]), ("2026-11-23T01:30:00+01:00", "2026-11-23T02:40:00+01:00"))
        self.assertEqual(p.evcc_state["loadpoints"][0]["mode"], "off")      # nothing changed, only read

    def test_evcc_plan_normal_when_off(self):
        v = car(50.0)
        v.weekly_full = False
        v.departure_source, v.trips, v.consumption = "entity", [], 0.2
        v.horizon = {"status": "ok", "first_need": {"departure": MON_MORNING.isoformat()}}
        ahead, _week, _reason, _ = bare().evcc_plan_inputs(v, FRI_EVENING)
        self.assertLess(ahead["target_soc"], 100.0)


class EveningBeforeCoordinatorTests(unittest.TestCase):
    """Field test 18.11.2026: 81 %, everyday limit 80 %, second trip tomorrow evening needs 2.3 kWh -> charged tonight."""

    def _car(self):
        v = car(81.0, departure=datetime(2026, 11, 19, 20, 0, tzinfo=TZ))
        v.weekly_full, v.plugged = False, True
        v.cfg["capacity_kwh"] = 66
        v.need = Need(km=165, kwh=0, target_soc=67.3, charge_kwh=0.0, reachable=True, source="calendar")
        v.horizon = {"lasts_until": "2026-11-19T07:00:00+01:00",
                     "first_need": {"departure": "2026-11-19T20:00:00+01:00", "window_start": "2026-11-19T13:27:30+01:00",
                                    "need_kwh": 2.3, "covered_by_sun": False}}
        return v

    def test_need_raised_tonight_not_cut_by_the_limit(self):
        v = self._car()
        bare()._evening_before(v, datetime(2026, 11, 18, 19, 10, tzinfo=TZ))
        self.assertEqual(v.need.source, "evening_before")
        self.assertGreater(v.need.target_soc, 83.0)
        self.assertAlmostEqual(v.need.charge_kwh, 2.3)
        self.assertEqual(v.pre_evening["by"], "2026-11-19T07:00:00+01:00")

    def test_nothing_when_unplugged(self):
        v = self._car()
        v.plugged = False
        bare()._evening_before(v, datetime(2026, 11, 18, 19, 10, tzinfo=TZ))
        self.assertIsNone(v.pre_evening)
        self.assertEqual(v.need.source, "calendar")

    def test_earlier_learned_departure_moves_the_deadline(self):
        v = self._car()
        v.need = Need(km=300, kwh=0, target_soc=100.0, charge_kwh=13.1, reachable=True, source="weekly_full")
        v.horizon = {"first_need": {"departure": "2026-11-19T07:00:00+01:00", "window_start": "2026-11-18T19:48:00+01:00",
                                    "need_kwh": 13.1, "covered_by_sun": False}}
        bare()._evening_before(v, datetime(2026, 11, 18, 19, 50, tzinfo=TZ))
        self.assertEqual(v.pre_evening["by"], "2026-11-19T07:00:00+01:00")
        self.assertAlmostEqual(v.need.charge_kwh, 13.1)   # not doubled
        self.assertEqual(v.need.source, "weekly_full")


class PresenceTests(unittest.TestCase):
    """23.11.2026: "plug in" only where the car is. The location is the car's tracker or, without one, the phone (optional)."""

    def _co(self, states):
        class St:
            def __init__(s, state):
                s.state = state

        class States:
            def get(s, e):
                return St(states[e]) if e in states else None

        p = bare()
        p.hass = type("H", (), {"states": States()})()
        return p

    def test_home_known_unknown_and_away(self):
        v = car(50.0)
        v.cfg["presence_entity"] = "device_tracker.iphone_17"
        self.assertTrue(self._co({"device_tracker.iphone_17": "home"})._home(v))
        self.assertFalse(self._co({"device_tracker.iphone_17": "not_home"})._home(v))
        self.assertFalse(self._co({"device_tracker.iphone_17": "Work"})._home(v))    # another zone: away
        self.assertIsNone(self._co({"device_tracker.iphone_17": "unavailable"})._home(v))
        self.assertIsNone(self._co({})._home(v))                                       # entity not there

    def test_nothing_set_is_unknown(self):
        self.assertIsNone(self._co({"device_tracker.x": "home"})._home(car(50.0)))


class WeeklyReopenTests(unittest.TestCase):
    """Field test 18.11.2026: 'done this week' could not be opened again; ticking a day (or the main switch) does."""

    def _switch(self, cls, *args):
        from custom_components.plugwhen import switch as sw

        recomputed = []

        class Plug:
            async def async_recompute(self, vehicle):
                recomputed.append(vehicle)

        s = getattr(sw, cls).__new__(getattr(sw, cls))
        s.vehicle, s.plug = car(99.0), Plug()
        for k, val in zip(("weekday",), args):
            s.weekday = val
        s.async_write_ha_state = lambda: None
        s.vehicle.weekly_done = "2026-W47"
        return s, recomputed

    def test_ticking_a_day_reopens_the_week(self):
        import asyncio

        s, recomputed = self._switch("WeeklyDaySwitch", 2)
        asyncio.run(s.async_turn_on())
        self.assertIsNone(s.vehicle.weekly_done)
        self.assertEqual(len(recomputed), 1)

    def test_unticking_a_day_keeps_it_done(self):
        import asyncio

        s, _ = self._switch("WeeklyDaySwitch", 2)
        asyncio.run(s.async_turn_off())
        self.assertEqual(s.vehicle.weekly_done, "2026-W47")

    def test_main_switch_on_reopens_the_week(self):
        import asyncio

        s, _ = self._switch("WeeklyFullSwitch")
        asyncio.run(s.async_turn_on())
        self.assertIsNone(s.vehicle.weekly_done)


class DoneOnAnAllowedDayCoordinatorTests(unittest.TestCase):
    """Live 27.11.2026 (Friday, 'Mercedes'): 'once a week full' on, target 100 %, only Sa and So ticked. weekly_day empty,
    weekly_active False, the week preview showed Sa/So without charging. The week counted as done from a full charge on
    Tuesday 24.11., a day that was ticked then and unticked later (unticking keeps 'done'). Decision of the user: the full charge
    on the chosen weekend is planned even when the car was full once this week already; the ticked days count."""

    TUE_MORNING = datetime(2026, 11, 24, 6, 0, tzinfo=TZ)
    FRI = datetime(2026, 11, 27, 18, 0, tzinfo=TZ)
    NEXT_MON = datetime(2026, 11, 30, 7, 0, tzinfo=TZ)

    @staticmethod
    def untick(v: co.Vehicle, weekday: int) -> None:
        import asyncio

        from custom_components.plugwhen import switch as sw

        class Plug:
            async def async_recompute(self, vehicle):
                pass

        s = sw.WeeklyDaySwitch.__new__(sw.WeeklyDaySwitch)
        s.vehicle, s.plug, s.weekday = v, Plug(), weekday
        s.async_write_ha_state = lambda: None
        asyncio.run(s.async_turn_off())

    def full_on_tuesday(self) -> co.Vehicle:
        v = car(50.0, departure=self.TUE_MORNING + timedelta(hours=1, minutes=30))
        v.weekly_days = frozenset({1, 5, 6})   # Tuesday ticked then: chosen (first allowed day, no sun)
        bare()._weekly_full(v, self.TUE_MORNING, None)
        self.assertEqual(v.weekly_day, self.TUE_MORNING.date())
        # 0.11.0 (G): the full charge is due after the last ticked day (Sunday); the Tuesday trip keeps its normal target. The
        # car that is full on Tuesday anyway still books the week (a ticked day)
        self.assertFalse(v.weekly_active)
        v.soc = 100.0
        fresh_need(v)
        bare()._weekly_full(v, self.TUE_MORNING + timedelta(hours=1), None)
        self.assertEqual(v.weekly_done, "2026-W48")   # full on Tuesday: done for the week 23. to 29.11.
        return v

    def test_live_case_weekend_planned_after_a_full_tuesday(self):
        v = self.full_on_tuesday()
        self.untick(v, 1)   # Tuesday unticked: only Sa and So left (as live)
        self.assertEqual(v.weekly_days, frozenset({5, 6}))
        v.soc, v.departure, v.departure_source, v.trips, v.consumption = 69.0, self.NEXT_MON, "entity", [], 0.2
        fresh_need(v)
        bare()._weekly_full(v, self.FRI, None)
        self.assertEqual(v.weekly_day, self.FRI.date() + timedelta(days=1))   # Saturday 28.11.
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.need.target_soc, 100.0)
        self.assertEqual(v.need.source, "weekly_full")
        mon = [t for t in bare()._trips(v, self.FRI, 60.0) if t.departure == self.NEXT_MON]   # the week preview
        self.assertEqual(len(mon), 1)
        self.assertAlmostEqual(mon[0].km_target, 300.0)

    def test_full_on_the_weekend_then_done_until_next_week(self):
        v = self.full_on_tuesday()
        self.untick(v, 1)
        v.departure = self.NEXT_MON
        sat = self.FRI + timedelta(hours=16)
        v.soc = 99.5
        fresh_need(v)
        bare()._weekly_full(v, sat, None)
        self.assertEqual(v.weekly_done, "2026-W48")
        self.assertEqual(v.weekly_done_day, sat.date())
        fresh_need(v)
        bare()._weekly_full(v, sat + timedelta(days=1), None)   # Sunday: not again this week (unchanged behaviour)
        self.assertIsNone(v.weekly_day)
        self.assertEqual(v.need.target_soc, 45.0)

    def test_a_full_tuesday_still_ticked_stays_done(self):
        v = self.full_on_tuesday()   # Tuesday stays ticked: the week is done as before
        v.departure = self.NEXT_MON
        fresh_need(v)
        bare()._weekly_full(v, self.FRI, None)
        self.assertIsNone(v.weekly_day)
        self.assertEqual(v.need.target_soc, 45.0)

    def test_unticking_another_day_after_a_full_saturday_keeps_it_done(self):
        v = car(99.5, departure=self.NEXT_MON)
        v.weekly_days = frozenset({4, 5, 6})
        sat = self.FRI + timedelta(hours=16)
        bare()._weekly_full(v, sat, None)
        self.assertEqual(v.weekly_done_day, sat.date())
        self.untick(v, 4)   # Friday unticked on Saturday evening: Saturday is still ticked, done stays
        fresh_need(v)
        bare()._weekly_full(v, sat + timedelta(days=1), None)
        self.assertIsNone(v.weekly_day)

    def test_the_day_of_the_full_charge_survives_a_restart(self):
        import asyncio
        from unittest import mock

        from homeassistant.core import State

        from custom_components.plugwhen import switch as sw
        from custom_components.plugwhen.entity import PlugwhenEntity

        v = self.full_on_tuesday()
        s = sw.WeeklyFullSwitch.__new__(sw.WeeklyFullSwitch)
        s.vehicle = v
        attrs = s.extra_state_attributes
        self.assertEqual(attrs["done_day"], "2026-11-24")
        fresh = car(50.0)
        s2 = sw.WeeklyFullSwitch.__new__(sw.WeeklyFullSwitch)
        s2.vehicle = fresh

        async def last():
            return State("switch.x", "on", attrs)

        async def nothing(self):
            return None

        s2.async_get_last_state = last
        with mock.patch.object(PlugwhenEntity, "async_added_to_hass", nothing):
            asyncio.run(s2.async_added_to_hass())
        self.assertEqual(fresh.weekly_done, "2026-W48")
        self.assertEqual(fresh.weekly_done_day, self.TUE_MORNING.date())


SUN_EVENING = datetime(2026, 11, 22, 18, 50, tzinfo=TZ)
AFTER_MIDNIGHT = datetime(2026, 11, 23, 0, 2, tzinfo=TZ)


def fresh_need(v: co.Vehicle) -> None:
    """The coordinator computes the normal need again every run before the full charge raises it."""
    v.need = Need(km=100, kwh=20, target_soc=45.0, charge_kwh=0.0, reachable=True, source="reserve")


class KeptOverMidnightTests(unittest.TestCase):
    """Bug 16.11.2026: chosen Sunday, plugged in Sunday evening, departure Monday 07:00. The planner charges in the night; at
    midnight the full target was gone and the wallbox got only the normal amount."""

    def sunday_plan(self, soc: float = 28.0) -> co.Vehicle:
        v = car(soc)
        bare()._weekly_full(v, SUN_EVENING, None)
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.weekly_hold, MON_MORNING)
        return v

    def test_full_target_kept_after_midnight(self):
        v = self.sunday_plan()
        fresh_need(v)
        bare()._weekly_full(v, AFTER_MIDNIGHT, None)
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.need.target_soc, 100.0)
        self.assertEqual(v.weekly_day, SUN_EVENING.date())

    def test_kept_when_the_departure_moves_an_hour_later(self):
        v = self.sunday_plan()
        fresh_need(v)
        v.departure = MON_MORNING + timedelta(hours=1)
        bare()._weekly_full(v, AFTER_MIDNIGHT + timedelta(hours=1), None)
        self.assertEqual(v.need.target_soc, 100.0)

    def test_reached_on_monday_books_the_week_of_sunday(self):
        v = self.sunday_plan()
        v.soc = 99.5
        fresh_need(v)
        bare()._weekly_full(v, AFTER_MIDNIGHT + timedelta(hours=5), None)
        self.assertEqual(v.weekly_done, vl.week_key(SUN_EVENING.date()))
        self.assertIsNone(v.weekly_hold)
        self.assertEqual(v.need.target_soc, 45.0)
        # the new week chooses its own day again
        bare()._weekly_full(v, AFTER_MIDNIGHT + timedelta(hours=6), None)
        self.assertIsNotNone(v.weekly_day)
        self.assertGreater(v.weekly_day, SUN_EVENING.date())

    def test_released_after_the_departure(self):
        v = self.sunday_plan()
        fresh_need(v)
        v.departure = MON_MORNING + timedelta(days=1)   # the next departure: Tuesday
        bare()._weekly_full(v, MON_MORNING + timedelta(hours=vl.HOLD_SLACK_H, minutes=1), None)
        self.assertIsNone(v.weekly_hold)
        self.assertFalse(v.weekly_active)
        self.assertEqual(v.need.target_soc, 45.0)

    def test_a_later_departure_does_not_get_the_kept_target(self):
        v = self.sunday_plan()
        fresh_need(v)
        v.departure = MON_MORNING + timedelta(days=1)   # the car was not used Monday, the plan now goes to Tuesday
        bare()._weekly_full(v, AFTER_MIDNIGHT, None)
        self.assertFalse(v.weekly_active)

    def test_kept_departure_deleted_on_the_chosen_day_counts_for_the_next(self):
        # field test 16.11.2026: Monday ticked at 20:00 while a calendar trip at 22:00 was the departure, then the trip was
        # deleted and the next departure was Tuesday 08:00. The hold stayed on 22:00 and the full charge did not count
        mon_20 = datetime(2026, 11, 16, 20, 0, tzinfo=TZ)
        v = car(30.0, departure=mon_20 + timedelta(hours=2))
        v.weekly_days = frozenset({0})
        bare()._weekly_full(v, mon_20, None)
        self.assertTrue(v.weekly_active)
        # 0.11.0 (G): no departure after Monday known yet, the deadline is the evening of Monday (20:00); the trip at 22:00 is
        # within its tolerance and gets the full target, the hold is the deadline
        self.assertEqual(v.weekly_hold, mon_20)
        fresh_need(v)
        v.departure = mon_20 + timedelta(hours=12)      # the trip deleted: Tuesday 08:00
        bare()._weekly_full(v, mon_20 + timedelta(minutes=7), None)
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.need.target_soc, 100.0)
        self.assertEqual(v.weekly_hold, mon_20 + timedelta(hours=12))
        fresh_need(v)
        bare()._weekly_full(v, mon_20 + timedelta(hours=5), None)   # after midnight: still kept for Tuesday 08:00
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.need.target_soc, 100.0)

    def test_switched_off_drops_the_kept_target(self):
        v = self.sunday_plan()
        fresh_need(v)
        v.weekly_full = False
        bare()._weekly_full(v, AFTER_MIDNIGHT, None)
        self.assertIsNone(v.weekly_hold)
        self.assertFalse(v.weekly_active)

    def test_unticking_the_day_drops_the_kept_target(self):
        # review 16.11.: only the main switch ended a kept full charge, unticking its day in the day bar did not
        v = self.sunday_plan()
        fresh_need(v)
        v.weekly_days = frozenset({5})   # Sunday unticked, Saturday (past) stays
        bare()._weekly_full(v, AFTER_MIDNIGHT - timedelta(hours=2), None)
        self.assertIsNone(v.weekly_hold)
        self.assertFalse(v.weekly_active)
        self.assertEqual(v.need.target_soc, 45.0)

    def test_evcc_and_look_ahead_keep_it_after_midnight(self):
        v = self.sunday_plan()
        v.departure_source, v.trips, v.consumption = "entity", [], 0.2
        fresh_need(v)
        bare()._weekly_full(v, AFTER_MIDNIGHT, None)
        mon = [t for t in bare()._trips(v, AFTER_MIDNIGHT, 60.0) if t.departure == MON_MORNING]
        self.assertAlmostEqual(mon[0].km_target, 300.0)
        v.horizon = {"status": "ok", "first_need": {"departure": MON_MORNING.isoformat()}}
        ahead, _week, _reason, _ = bare().evcc_plan_inputs(v, AFTER_MIDNIGHT)
        self.assertEqual(ahead["target_soc"], 100.0)


SAT_TRIP = datetime(2026, 11, 21, 12, 0, tzinfo=TZ)
SUN_TRIP = datetime(2026, 11, 22, 14, 0, tzinfo=TZ)


def trip(dep: datetime, km: float = 35.0) -> dict:
    return {"departure": dep.isoformat(), "km": km, "range_km": km + 100.0}


class DeadlineTests(unittest.TestCase):
    """G (KONZEPT_SONNENAUSBAU_E_H): the full charge is due by the first departure after the LAST ticked day (Sa and So:
    Monday 07:00); earlier departures, also on the weekend, keep their normal target."""

    def weekend_with_a_trip(self, now=FRI_EVENING, soc: float = 40.0) -> co.Vehicle:
        v = car(soc, departure=SAT_TRIP)
        v.departure_source, v.consumption = "calendar", 0.2
        v.trips = [trip(SAT_TRIP), trip(MON_MORNING, 40.0)]
        bare()._weekly_full(v, now, None)
        return v

    def test_a_trip_on_saturday_keeps_its_normal_target(self):
        v = self.weekend_with_a_trip()
        self.assertFalse(v.weekly_active)
        self.assertEqual(v.need.target_soc, 45.0)
        self.assertEqual(v.weekly_deadline, MON_MORNING)
        self.assertIsNone(v.weekly_hold)           # nothing promised yet: the plan goes to the trip

    def test_only_the_deadline_gets_the_range_of_the_full_target(self):
        v = self.weekend_with_a_trip()
        trips = {t.departure: t for t in bare()._trips(v, FRI_EVENING, 60.0)}
        self.assertLess(trips[SAT_TRIP].km_target, 300.0)
        self.assertAlmostEqual(trips[MON_MORNING].km_target, 300.0)

    def test_back_from_the_trip_the_plan_to_monday_gets_it(self):
        v = self.weekend_with_a_trip()
        back = SAT_TRIP + timedelta(hours=3)
        v.departure, v.trips = MON_MORNING, [trip(MON_MORNING, 40.0)]
        fresh_need(v)
        bare()._weekly_full(v, back, None)
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.need.target_soc, 100.0)
        self.assertEqual(v.weekly_hold, MON_MORNING)   # kept for the deadline

    def test_evcc_gets_the_full_target_for_monday_not_for_saturday(self):
        v = self.weekend_with_a_trip()
        v.horizon = {"status": "ok", "first_need": {"departure": SAT_TRIP.isoformat()}}
        ahead, _w, _r, _ = bare().evcc_plan_inputs(v, FRI_EVENING)
        self.assertEqual(ahead["departure"], SAT_TRIP)
        self.assertLess(ahead["target_soc"], 100.0)
        v.horizon = {"status": "ok", "first_need": {"departure": MON_MORNING.isoformat()}}
        ahead, _w, _r, _ = bare().evcc_plan_inputs(v, FRI_EVENING)
        self.assertEqual((ahead["departure"], ahead["target_soc"]), (MON_MORNING, 100.0))

    def test_done_only_on_a_ticked_day(self):
        v = self.weekend_with_a_trip(soc=99.5)   # full already on Friday evening: Friday is not ticked
        self.assertIsNone(v.weekly_done)
        sat = FRI_EVENING + timedelta(hours=14)  # Saturday 08:00, before the trip: ticked
        fresh_need(v)
        bare()._weekly_full(v, sat, None)
        self.assertEqual((v.weekly_done, v.weekly_done_day), (vl.week_key(sat.date()), sat.date()))
        self.assertIsNone(v.weekly_day)

    def test_unticking_saturday_keeps_the_deadline_from_sunday(self):
        v = car(50.0)
        bare()._weekly_full(v, FRI_EVENING, None)
        self.assertEqual(v.weekly_hold, MON_MORNING)
        v.weekly_days = frozenset({6})
        fresh_need(v)
        bare()._weekly_full(v, FRI_EVENING + timedelta(hours=1), None)
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.weekly_deadline, MON_MORNING)
        v.weekly_days = frozenset({5})   # only Saturday: the deadline is the first departure after Saturday 24:00
        v.trips, v.departure_source = [trip(SUN_TRIP)], "calendar"
        v.departure = SUN_TRIP
        fresh_need(v)
        bare()._weekly_full(v, FRI_EVENING + timedelta(hours=2), None)
        self.assertEqual(v.weekly_deadline, SUN_TRIP)
        self.assertTrue(v.weekly_active)

    def test_without_a_departure_the_evening_of_the_last_day(self):
        v = car(50.0, departure=None)
        bare()._weekly_full(v, FRI_EVENING, None)
        self.assertEqual(v.weekly_deadline, datetime(2026, 11, 22, 20, 0, tzinfo=TZ))   # Sunday 20:00
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.need.target_soc, 100.0)

    def test_without_a_departure_not_before_the_evening_before_the_first_day(self):
        # review fund 10: on Monday (or Friday noon) for a Saturday no full charge yet - from Friday evening on
        for now in (FRI_EVENING - timedelta(days=4), FRI_EVENING - timedelta(hours=6)):
            v = car(50.0, departure=None)
            bare()._weekly_full(v, now, None)
            self.assertFalse(v.weekly_active, now)
            self.assertEqual(v.need.target_soc, 45.0, now)

    def test_an_entity_departure_drops_a_learned_one_before_it(self):
        # review B5: the entity says Tuesday 07:00 (a holiday Monday), learned is Monday 07:00: the deadline is Tuesday, the plan
        # to it gets the full target (before: the deadline fell on the learned Monday and the full charge never came)
        tue = MON_MORNING + timedelta(days=1)
        v = car(50.0, departure=tue)
        v.departure_source = "entity"
        p = bare()
        p._trips = lambda v_, now_, cap_: [type("T", (), {"departure": MON_MORNING})(), type("T", (), {"departure": tue})()]
        p._weekly_full(v, FRI_EVENING, None)
        self.assertEqual(v.weekly_deadline, tue)
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.need.target_soc, 100.0)

    def test_a_restored_hold_after_a_restart(self):
        v = car(50.0)
        v.weekly_hold, v.weekly_hold_day = MON_MORNING, date(2026, 11, 21)
        bare()._weekly_full(v, SUN_EVENING, None)
        self.assertTrue(v.weekly_active)
        self.assertEqual(v.weekly_deadline, MON_MORNING)

    def test_the_report_names_the_deadline(self):
        # G 3 step 8: "until Mo (Sa, So)" instead of "planned Sa"; the report keeps its rule: the weekday only, never a clock time
        v = car(50.0)
        bare()._weekly_full(v, FRI_EVENING, None)
        self.assertEqual(co.weekly_text(v, FRI_EVENING), "an, Sa,So, Ziel 100 %, läuft, bis Mo (Sa, So)")
        v = DeadlineTests.weekend_with_a_trip(self)
        self.assertEqual(co.weekly_text(v, FRI_EVENING), "an, Sa,So, Ziel 100 %, bis Mo (Sa, So)")
        v.weekly_full = False
        self.assertIsNone(co.weekly_text(v, FRI_EVENING))


if __name__ == "__main__":
    unittest.main(verbosity=2)
