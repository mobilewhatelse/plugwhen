"""0.11.0: the comfort part of a charge for several days comes from the sun first (field case of 11./12.12.2026).

The car came home on a Friday afternoon at 46 %. The next departure (learned) was Saturday 12:00, the trips after it Monday (the
weekly full charge's deadline) and two office days. The comfort target was raised to the full target WITH THE DEADLINE OF THE
FIRST DEPARTURE: the plan charged about 30 kWh from the grid at night and in the morning, although only the next trip's part
(about 3.6 kWh) was needed by Saturday 12:00 and the weekend sun would have come.

Now:
* must (the next trip) keeps its deadline and may come from the grid, as before;
* comfort (the charge for the days after it) is planned sun first: its grid comes only as late as possible before the trip
  that really needs it (`Ahead.deadline`, `Ahead.grid_from`: counted back in the time the car is at home, plus one hour);
* where the sun is not enough, comfort stays partly uncharged; never below must.

The example data are made up (no real places or names).
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import mischbetrieb as mb  # noqa: E402
import voraus as vo  # noqa: E402
from direct import quarter_kind  # noqa: E402
from horizon import Trip, horizon_plan  # noqa: E402
from plan import make_plan  # noqa: E402

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 11, 15, 29, tzinfo=TZ)          # Friday, the car came home
SA_12 = datetime(2026, 12, 12, 12, 0, tzinfo=TZ)         # learned departure on Saturday
MO_7 = datetime(2026, 12, 14, 7, 0, tzinfo=TZ)           # Monday: the deadline of the weekly full charge
DO_17 = datetime(2026, 12, 17, 7, 30, tzinfo=TZ)         # office days (calendar)
DO_24 = datetime(2026, 12, 24, 7, 30, tzinfo=TZ)
CAP, CONS, EFF, PREF = 66.0, 0.21, 0.9, 4.0
FULL_KM = CAP / CONS                                     # the weekly full charge: 100 % as range


def soc_for(km: float) -> float:
    return km * CONS / CAP * 100.0


MUST = soc_for(160.0)                                    # 50.9 %: the Saturday trip with the reserve


def habit() -> dict:
    """Learned plug-in times: on the weekend plugged in all day, on workdays only from the evening to the morning."""
    return {(wd, h): (1.0 if wd >= 5 or h < 7 or h >= 18 else 0.0) for wd in range(7) for h in range(24)}


def weekend_sun(sa_kw: float = 2.0, so_kw: float = 2.5) -> dict:
    out = {}
    for day, kw in ((SA_12, sa_kw), (SA_12 + timedelta(days=1), so_kw)):
        d = day.replace(hour=0, minute=0)
        for h in range(10, 15):
            for m in (0, 15, 30, 45):
                out[d + timedelta(hours=h, minutes=m)] = kw
    return out


def trips(with_monday: bool = True) -> list[Trip]:
    out = [Trip(SA_12, 20.0, 160.0, 30.0)]
    if with_monday:
        out.append(Trip(MO_7, 45.0, FULL_KM, 60.0))
    return out + [Trip(DO_17, 58.0, 158.0, 58.0), Trip(DO_24, 58.0, 158.0, 58.0)]


def look(soc=46.0, days=3, cap=100.0, sun=None, share=None, ts=None, now=NOW, first=SA_12, pref=PREF, filling=False):
    return vo.look_ahead(now, ts if ts is not None else trips(), first, soc, MUST, days=days, cap_soc=cap, capacity_kwh=CAP,
                         consumption=CONS, efficiency=EFF, filling=filling, plugged=True, sun_kw=sun, max_kw=11.0,
                         plug_share=share, pref_kw=pref)


def must_kwh(soc: float = 46.0) -> float:
    return (MUST - soc) / 100.0 * CAP / EFF


def wish_kwh(target: float, soc: float = 46.0) -> float:
    return (target - soc) / 100.0 * CAP / EFF


def plan_for_factory(sun: dict | None, departure=SA_12, now=NOW, share=None):
    avail = vo.usable_avail(now, sun, share if share is not None else habit(), True) if sun is not None else None

    def plan_for(kwh: float, grid_from=None):
        return make_plan(now, departure, kwh, 11.0, 1.4, available_kw=avail, pref_kw=PREF, grid_from=grid_from)
    return plan_for


def grid_before(plan: dict, t: datetime) -> float:
    return sum(kw * 0.25 for q, kw in plan["quarters"].items() if q < t and plan["quarter_kinds"][q] == "grid")


class ComfortDeadlineTests(unittest.TestCase):
    def test_the_field_case_comfort_belongs_to_monday_not_to_saturday(self):
        a = look(sun=weekend_sun(), share=habit())
        self.assertAlmostEqual(a.must_soc, round(MUST, 1))              # the promise is unchanged
        self.assertTrue(a.filling)                                       # 46 % is below must: a charge starts
        self.assertEqual(a.deadline, MO_7)                               # the trip that needs the comfort part
        self.assertIsNotNone(a.grid_from)
        self.assertGreater(a.grid_from, SA_12)                           # no grid for it before the first departure
        self.assertLess(a.grid_from, MO_7)
        self.assertEqual(a.grid_from.date(), (MO_7 - timedelta(days=1)).date())   # late on Sunday, at home

    def test_the_weekend_sun_counts(self):
        with_sun = look(sun=weekend_sun(), share=habit())
        without = look(sun=None, share=habit())
        self.assertGreater(with_sun.sun_kwh, 5.0)                        # the Sunday sun at home, plugged in
        self.assertLess(with_sun.target_soc, without.target_soc)
        self.assertGreaterEqual(with_sun.target_soc, round(MUST, 1))

    def test_one_trip_only_no_trip_needs_the_comfort_part(self):
        a = look(sun=weekend_sun(), share=habit(), ts=trips(with_monday=False))   # within 3 days of Saturday: only Saturday
        self.assertEqual(a.trips, 1)
        self.assertTrue(a.filling)
        self.assertIsNone(a.deadline)                                    # nothing needs it: sun only, never grid
        self.assertIsNone(a.grid_from)

    def test_without_the_preferred_power_no_grid_start_is_computed(self):
        a = look(sun=weekend_sun(), share=habit(), pref=None)
        self.assertEqual(a.deadline, MO_7)
        self.assertIsNone(a.grid_from)

    def test_must_not_reached_the_target_stays_at_least_must(self):
        a = look(soc=30.0, sun=weekend_sun(), share=habit())
        self.assertGreaterEqual(a.target_soc, round(MUST, 1))
        self.assertEqual(a.must_soc, round(MUST, 1))


class GridFromTests(unittest.TestCase):
    def test_only_the_time_at_home_counts(self):
        # Monday 07:00 short trip (home at 10:00), Monday 12:00 the long one: 2 h at home in between, the rest before Monday 07:00
        mon7 = datetime(2026, 12, 14, 7, 0, tzinfo=TZ)
        ts = [Trip(mon7, 0.0, 100.0, 0.0), Trip(mon7.replace(hour=12), 300.0, 400.0, 300.0)]
        gf = vo.comfort_grid_from(NOW, ts, ts[1].departure, kwh=8.0, pref_kw=4.0)   # 2 h + 1 h reserve = 3 h
        self.assertEqual(gf, mon7 - timedelta(hours=1))                  # 2 h after the return used, 1 h before the first trip

    def test_a_deadline_near_means_grid_now(self):
        ts = [Trip(NOW + timedelta(hours=1), 0.0, 100.0, 0.0), Trip(NOW + timedelta(hours=5), 300.0, 400.0, 300.0)]
        gf = vo.comfort_grid_from(NOW, ts, ts[1].departure, kwh=20.0, pref_kw=4.0)  # 6 h needed, 1 h + 1 h at home
        self.assertEqual(gf, NOW)

    def test_nothing_to_charge_no_grid_start(self):
        self.assertIsNone(vo.comfort_grid_from(NOW, trips(), MO_7, kwh=0.0, pref_kw=4.0))
        self.assertIsNone(vo.comfort_grid_from(NOW, trips(), None, kwh=10.0, pref_kw=4.0))


class SunFirstPlanTests(unittest.TestCase):
    def test_the_field_case_no_grid_for_comfort_before_the_late_deadline(self):
        a = look(sun=weekend_sun(), share=habit())
        plan, kwh, why = vo.sun_first(plan_for_factory(weekend_sun()), must_kwh(), wish_kwh(a.target_soc), NOW, SA_12, a.grid_from)
        self.assertEqual(why, "sun")
        self.assertEqual(plan["status"], "planned")
        self.assertLess(plan["grid_kwh"], 0.05)                          # the Saturday sun covers must, comfort takes the rest of it
        self.assertGreaterEqual(kwh, must_kwh() - 0.05)
        self.assertLessEqual(kwh, 4.0 + 0.05)                            # Saturday 10-12 at 2 kW: what the sun brings by 12:00
        self.assertLess(kwh, wish_kwh(a.target_soc))                     # the rest of comfort waits for the sun after Saturday

    def test_little_sun_must_from_the_grid_comfort_nothing(self):
        dim = weekend_sun(sa_kw=0.0)
        plan, kwh, why = vo.sun_first(plan_for_factory(dim), must_kwh(), 30.0, NOW, SA_12, None)
        self.assertAlmostEqual(kwh, must_kwh())
        self.assertEqual(plan["status"], "planned")
        self.assertAlmostEqual(plan["planned_kwh"], must_kwh(), delta=0.1)   # the next trip as always (grid allowed)
        self.assertAlmostEqual(plan["grid_kwh"], must_kwh(), delta=0.1)

    def test_a_grid_start_before_the_departure_lets_the_grid_in_from_then_on(self):
        plan_for = plan_for_factory(None)
        gf = SA_12 - timedelta(hours=6)
        plan, kwh, why = vo.sun_first(plan_for, 3.6, 20.0, NOW, SA_12, gf)
        self.assertEqual(why, "late_grid")
        self.assertEqual(plan["status"], "planned")
        self.assertAlmostEqual(kwh, 20.0)
        self.assertEqual(grid_before(plan, gf), 0.0)                     # nothing from the grid before it
        self.assertAlmostEqual(plan["grid_kwh"], 20.0, delta=0.1)

    def test_the_late_grid_does_not_fit_cut_to_what_fits(self):
        plan_for = plan_for_factory(None)
        gf = SA_12 - timedelta(hours=1)                                  # one hour at 11 kW
        plan, kwh, why = vo.sun_first(plan_for, 3.6, 30.0, NOW, SA_12, gf)
        self.assertEqual(plan["status"], "planned")
        self.assertGreater(kwh, 3.6)
        self.assertLessEqual(kwh, 11.0 + 0.05)
        self.assertEqual(grid_before(plan, gf), 0.0)

    def test_grid_start_reached_comfort_as_before(self):
        plan, kwh, why = vo.sun_first(plan_for_factory(None), 3.6, 30.0, NOW, SA_12, NOW)
        self.assertIsNone(plan)
        self.assertEqual((kwh, why), (30.0, "grid_now"))

    def test_no_comfort_part_nothing_to_do(self):
        plan, kwh, why = vo.sun_first(plan_for_factory(None), 3.6, 3.6, NOW, SA_12, None)
        self.assertIsNone(plan)
        self.assertEqual(why, "none")


class SunMinTests(unittest.TestCase):
    """Requirement 4: the logic of "sun plus minimum current" is unchanged; a comfort sun quarter hour is a sun quarter hour."""

    def sun_plan(self):
        a = look(sun=weekend_sun(), share=habit())
        plan, _kwh, _why = vo.sun_first(plan_for_factory(weekend_sun()), must_kwh(), wish_kwh(a.target_soc), NOW, SA_12, a.grid_from)
        return plan

    def test_comfort_sun_quarter_hours_get_the_minimum_current_with_sun_min(self):
        q = SA_12.replace(hour=10, minute=30)
        kind = quarter_kind(self.sun_plan(), q)
        self.assertEqual(kind, "sun")
        state, _why = mb.wanted_mode(trip_due=True, mix_net=False, charging=False, wb_mode="Eco", mode_trip="Next Trip", now=q,
                                     flip=None, kind=kind, status="planned")
        self.assertEqual(state, "sun")
        self.assertTrue(mb.sun_min_on("sun_min", "trip", state, 2.0, True))

    def test_sun_only_is_unchanged(self):
        self.assertFalse(mb.sun_min_on("sun_only", "trip", "sun", 2.0, True))


class HorizonTests(unittest.TestCase):
    """The look-ahead (week view) shows the same rule: with sun first a window charges comfort only with its own sun."""

    def run_horizon(self, sun_first: bool):
        return horizon_plan(NOW, 46.0 / 100.0 * CAP, CAP, CONS, trips(), weekend_sun(), 11.0, efficiency=EFF, pref_kw=PREF, days=3,
                            cap_soc=100.0, plug_share=habit(), sun_first=sun_first)

    def test_the_first_window_takes_from_the_grid_only_what_must_needs(self):
        old, new = self.run_horizon(False), self.run_horizon(True)
        self.assertGreater(old["days"][0]["grid_kwh"], 20.0)             # before: the comfort part from the grid by Saturday
        self.assertLessEqual(new["days"][0]["grid_kwh"], round(must_kwh(), 1) + 0.1)

    def test_default_is_unchanged(self):
        self.assertEqual(horizon_plan(NOW, 46.0 / 100.0 * CAP, CAP, CONS, trips(), weekend_sun(), 11.0, efficiency=EFF, pref_kw=PREF,
                                      days=3, cap_soc=100.0, plug_share=habit()),
                         self.run_horizon(False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
