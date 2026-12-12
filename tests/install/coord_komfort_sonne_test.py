"""Coordinator: the comfort part of a charge for several days comes from the sun first (0.11.0, field case 11./12.12.2026).

The decision in the coordinator (`_look_ahead`, `_fit_ahead` with `sun_first`, `_trip_target`, the plan for evcc): the next trip
keeps its deadline (must, from the grid if need be), the comfort part gets no grid quarter hour before the trip that needs it.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py. Made-up example data.
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co  # noqa: E402
from custom_components.plugwhen import voraus  # noqa: E402
from custom_components.plugwhen.const import V_DAILY_CAP, V_DAYS_AHEAD  # noqa: E402
from custom_components.plugwhen.horizon import Trip  # noqa: E402
from custom_components.plugwhen.need import Need  # noqa: E402
from custom_components.plugwhen.plan import make_plan  # noqa: E402

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 11, 15, 29, tzinfo=TZ)          # Friday afternoon, the car came home with 46 %
SA_12 = datetime(2026, 12, 12, 12, 0, tzinfo=TZ)
MO_7 = datetime(2026, 12, 14, 7, 0, tzinfo=TZ)
DO_17 = datetime(2026, 12, 17, 7, 30, tzinfo=TZ)
DO_24 = datetime(2026, 12, 24, 7, 30, tzinfo=TZ)
CAP, CONS, EFF = 66.0, 0.21, 0.9
MUST_SOC = round(160.0 * CONS / CAP * 100.0, 1)


def habit() -> dict:
    return {(wd, h): (1.0 if wd >= 5 or h < 7 or h >= 18 else 0.0) for wd in range(7) for h in range(24)}


def weekend_sun() -> dict:
    out = {}
    for day, kw in ((SA_12, 2.0), (SA_12 + timedelta(days=1), 2.5)):
        d = day.replace(hour=0, minute=0)
        for h in range(10, 15):
            for m in (0, 15, 30, 45):
                out[d + timedelta(hours=h, minutes=m)] = kw
    return out


def trips() -> list[Trip]:
    return [Trip(SA_12, 20.0, 160.0, 30.0), Trip(MO_7, 45.0, CAP / CONS, 60.0), Trip(DO_17, 58.0, 158.0, 58.0),
            Trip(DO_24, 58.0, 158.0, 58.0)]


def bare() -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.efficiency_of = lambda v: EFF
    p._direct, p._evcc_data = {}, {}
    p._evcc_store = SimpleNamespace(async_delay_save=lambda *a, **k: None)
    p._trips = lambda v, now, capacity: trips()
    p._plug_share = lambda v, now: habit()
    return p


def car(soc: float = 46.0) -> co.Vehicle:
    v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: CAP, V_DAYS_AHEAD: 3, V_DAILY_CAP: 100})
    v.soc, v.plugged, v.departure, v.consumption, v.reserve_km = soc, True, SA_12, CONS, 100.0
    charge = round(max(0.0, MUST_SOC - soc) / 100.0 * CAP / EFF, 1)
    v.need = v.need_must = Need(160.0, 160.0 * CONS, MUST_SOC, charge, True, "plus")
    return v


def plan_factory(sun: dict | None, now: datetime = NOW):
    avail = voraus.usable_avail(now, sun, habit(), True) if sun is not None else None

    def plan_for(kwh: float, grid_from=None):
        return make_plan(now, SA_12, kwh, 11.0, 1.4, available_kw=avail, pref_kw=4.0, grid_from=grid_from)
    return plan_for


def grid_kwh(plan: dict) -> float:
    return sum(kw * 0.25 for q, kw in plan["quarters"].items() if plan["quarter_kinds"][q] == "grid")


class FieldCaseTests(unittest.TestCase):
    def run_case(self, sun=True, soc=46.0):
        p, v = bare(), car(soc)
        must = v.need_must
        p._look_ahead(v, NOW, weekend_sun() if sun else None, 11.0)
        plan = p._fit_ahead(v, plan_factory(weekend_sun() if sun else None), sun_first=(NOW, SA_12) if sun else None)
        return p, v, must, plan

    def test_comfort_gets_no_grid_before_the_late_deadline(self):
        p, v, must, plan = self.run_case()
        self.assertIs(v.need_must, must)                                 # the promise and the warning are unchanged
        self.assertEqual(plan["status"], "planned")
        self.assertLess(grid_kwh(plan), 0.05)                            # nothing from the grid by Saturday 12:00
        self.assertGreaterEqual(v.need.charge_kwh, must.charge_kwh)
        self.assertLessEqual(v.need.charge_kwh, 4.0 + 0.05)              # must plus the Saturday sun, no comfort grid
        self.assertEqual(v.ahead["deadline"], MO_7.isoformat())
        self.assertGreater(datetime.fromisoformat(v.ahead["grid_from"]), SA_12)
        self.assertEqual(v.ahead["sun_first"], "sun")
        self.assertGreater(v.ahead["sun_kwh"], 5.0)                      # the Sunday sun is counted for Monday

    def test_the_wallbox_gets_only_the_next_trips_energy(self):
        p, v, must, _plan = self.run_case()
        want, by = co.Plugwhen._trip_target(v)
        self.assertAlmostEqual(want, must.charge_kwh)                    # next trip: never the comfort part from the grid
        self.assertEqual(by, SA_12)
        _wish, _by, net = co.Plugwhen._kernel_target(v)
        self.assertAlmostEqual(net, must.charge_kwh)

    def test_evcc_gets_the_next_trips_target(self):
        p, v, must, _plan = self.run_case()
        v.weekly_full, v.learn_km = False, True
        v.horizon = {"status": "ok", "first_need": None}
        p._trip_at = lambda v, dep: None
        v.model = SimpleNamespace(plan=lambda wd: co.WeekdayPlan(wd, 0, None, None, None, None, None))
        target, _week, reason, _lasts = p.evcc_plan_inputs(v, NOW)
        self.assertIsNone(target)                                        # before: 97.6 % by Saturday 12:00 into evcc
        self.assertEqual(reason, "covered")

    def test_without_a_forecast_as_before(self):
        p, v, must, plan = self.run_case(sun=False)
        self.assertEqual(v.need.source, "ahead")                         # the grid fills as before (no sun to wait for)
        self.assertGreater(v.need.charge_kwh, must.charge_kwh + 20.0)
        self.assertNotIn("sun_first", v.ahead)

    def test_the_fill_starts_and_ends_as_before(self):
        p, v, _must, _plan = self.run_case()
        self.assertTrue(p._direct["sub"]["ahead_filling"])
        self.assertEqual(p._direct["sub"]["ahead_for"], SA_12.isoformat())
        held = p._direct["sub"]["ahead_target"]
        p2, v2 = bare(), car(50.0)                                       # a restart: the fill is restored from the store
        p2._direct["sub"] = dict(p._direct["sub"])
        p2._look_ahead(v2, NOW + timedelta(hours=2), weekend_sun(), 11.0)
        self.assertTrue(v2.ahead["filling"])
        self.assertEqual(p2._direct["sub"]["ahead_target"], held)
        v3 = car(50.0)                                                   # the departure it was started for is past
        v3.departure = MO_7
        p2._look_ahead(v3, SA_12 + timedelta(hours=5), weekend_sun(), 11.0)
        self.assertNotEqual(p2._direct["sub"].get("ahead_for"), SA_12.isoformat())


class NearDeadlineTests(unittest.TestCase):
    def test_a_trip_that_needs_it_comes_close_the_grid_is_allowed(self):
        # Monday 22:00, Tuesday 06:00 a short trip, Tuesday 11:00 a long one: the comfort part does not fit in the hour between
        now = datetime(2026, 12, 14, 22, 0, tzinfo=TZ)
        dep = datetime(2026, 12, 15, 6, 0, tzinfo=TZ)
        p, v = bare(), car(30.0)
        p._trips = lambda v, now, capacity: [Trip(dep, 10.0, 110.0, 12.0), Trip(dep.replace(hour=11), 250.0, 350.0, 250.0)]
        v.departure = dep
        v.need = v.need_must = Need(110.0, 110 * CONS, round(110 * CONS / CAP * 100, 1),
                                    round((110 * CONS / CAP * 100 - 30.0) / 100 * CAP / EFF, 1), True, "plus")
        p._look_ahead(v, now, {}, 11.0)
        self.assertEqual(v.ahead["deadline"], dep.replace(hour=11).isoformat())
        gf = datetime.fromisoformat(v.ahead["grid_from"])
        self.assertLess(gf, dep)                                         # the grid has to start before the first trip

        def plan_for(kwh, grid_from=None):
            return make_plan(now, dep, kwh, 11.0, 1.4, available_kw={}, pref_kw=4.0, grid_from=grid_from)
        wish = v.need.charge_kwh
        plan = p._fit_ahead(v, plan_for, sun_first=(now, dep))
        self.assertEqual(plan["status"], "planned")
        self.assertGreater(v.need.charge_kwh, v.need_must.charge_kwh)    # comfort from the grid, but only from its start on
        self.assertLessEqual(v.need.charge_kwh, wish)
        if gf > now:
            self.assertFalse(any(q < gf and k == "grid" for q, k in plan["quarter_kinds"].items()))
        want, _by = co.Plugwhen._trip_target(v)
        self.assertAlmostEqual(want, v.need.charge_kwh)                  # the late grid part goes to the wallbox too

    def test_the_grid_for_comfort_comes_as_late_as_possible(self):
        # Monday 18:00, the same trips, everyday limit 60 %: the comfort part needs about 5.6 hours, 1.2 of them after the return
        now = datetime(2026, 12, 14, 18, 0, tzinfo=TZ)
        dep = datetime(2026, 12, 15, 6, 0, tzinfo=TZ)
        p, v = bare(), car(30.0)
        v.cfg[V_DAILY_CAP] = 60
        p._trips = lambda v, now, capacity: [Trip(dep, 10.0, 110.0, 12.0), Trip(dep.replace(hour=11), 250.0, 350.0, 250.0)]
        v.departure = dep
        v.need = v.need_must = Need(110.0, 110 * CONS, round(110 * CONS / CAP * 100, 1),
                                    round((110 * CONS / CAP * 100 - 30.0) / 100 * CAP / EFF, 1), True, "plus")
        p._look_ahead(v, now, {}, 11.0)
        gf = datetime.fromisoformat(v.ahead["grid_from"])
        self.assertTrue(now < gf < dep, gf)

        def plan_for(kwh, grid_from=None):
            return make_plan(now, dep, kwh, 11.0, 1.4, available_kw={}, pref_kw=4.0, grid_from=grid_from)
        wish = v.need.charge_kwh
        plan = p._fit_ahead(v, plan_for, sun_first=(now, dep))
        self.assertEqual(v.ahead["sun_first"], "late_grid")
        self.assertEqual(plan["status"], "planned")
        self.assertAlmostEqual(v.need.charge_kwh, wish)
        self.assertFalse(any(q < gf for q in plan["quarters"]))         # nothing before the late start
        self.assertAlmostEqual(co.Plugwhen._trip_target(v)[0], wish)


if __name__ == "__main__":
    unittest.main(verbosity=2)
