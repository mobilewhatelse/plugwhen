"""Coordinator: the switch "Plan with the longest day" off never takes a calendar trip's margin of 15 % away (review 05.12.2026, A1/B1).

A calendar trip with kilometres has no "usual day": its range (kilometres x 1.15, at least the reserve) is what the car needs. With the
switch off the plan used the trip's bare kilometres before (need.py: `km_typical`), so with the reserve "at the departure" a car left
for a 200 km trip with exactly 200 km of range. Checked for both kinds of reserve, for the need of the next departure
(`_compute_plan`) and for the target written into evcc (`evcc_plan_inputs`); a learned day still follows the switch.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import coord_woche_test as wk  # noqa: E402
from custom_components.plugwhen import coordinator as co  # noqa: E402

DEP = datetime(2026, 11, 18, 20, 0, tzinfo=wk.TZ)   # Wednesday evening, after the learned morning departure
NOW = wk.START                                       # Wednesday 17:00


def week(km: float, range_km: float, *, long_days: bool, reserve_at: bool) -> wk.Week:
    w = wk.Week(30.0, calendar=[{"departure": DEP.isoformat(), "km": km, "range_km": range_km}])
    w.v.long_days, w.v.weekly_full = long_days, False   # no weekly full charge: the trip's own need
    if reserve_at:
        w.v.cfg[co.V_RESERVE_MODE] = co.RESERVE_AT
    return w


class CalendarTripKeepsItsMargin(unittest.TestCase):
    def test_reserve_at_departure_switch_off_keeps_the_margin(self):
        # 200 km, reserve 100 km: range 230 km. Before the fix: 200 km (no margin at all)
        w = week(200.0, 230.0, long_days=False, reserve_at=True)
        w.p._compute_plan(w.v, NOW)
        self.assertEqual(w.v.departure_source, "calendar")
        self.assertEqual(w.v.need.km, 230.0)

    def test_switch_on_and_off_give_the_same_need_for_a_calendar_trip(self):
        for reserve_at in (True, False):
            got = []
            for long_days in (True, False):
                w = week(300.0, 345.0, long_days=long_days, reserve_at=reserve_at)
                w.p._compute_plan(w.v, NOW)
                got.append((w.v.need.km, w.v.need.target_soc))
            self.assertEqual(got[0], got[1], f"reserve_at={reserve_at}")

    def test_reserve_after_the_trip_small_reserve_keeps_the_margin(self):
        # reserve "after the trip" (default): 300 km with reserve 20 km must still give the range 345 km, not 320 km
        w = week(300.0, 345.0, long_days=False, reserve_at=False)
        w.v.reserve_km = 20.0
        w.p._compute_plan(w.v, NOW)
        self.assertEqual(w.v.need.km, 345.0)

    def test_evcc_target_keeps_the_margin(self):
        w = week(200.0, 230.0, long_days=False, reserve_at=True)
        w.p._compute_plan(w.v, NOW)
        w.v.horizon = {"status": "ok", "first_need": {"departure": DEP.isoformat()}}
        w.v.pre_evening, w.v.ahead, w.v.weekly_full = None, None, False
        ahead, _week, reason, _ = w.p.evcc_plan_inputs(w.v, NOW)
        self.assertEqual(reason, "planned")
        self.assertAlmostEqual(ahead["target_soc"], round(230.0 * wk.CONS / wk.CAP * 100.0, 1))

    def test_a_learned_day_still_follows_the_switch(self):
        # no calendar trip: Thursday's learned departure, switch off = the usual kilometres (41.5), not the high value (46)
        w = wk.Week(30.0, calendar=[])
        w.v.long_days, w.v.weekly_full = False, False
        w.v.cfg[co.V_RESERVE_MODE] = co.RESERVE_AT
        w.v.reserve_km = 10.0
        w.p._compute_plan(w.v, NOW)
        self.assertEqual(w.v.departure_source, "learned")
        self.assertEqual(w.v.need.km, 41.5)


if __name__ == "__main__":
    unittest.main()
