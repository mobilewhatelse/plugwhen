"""The deadline rule (sonnenfrist.py, KONZEPT_SONNENAUSBAU_E_H F and G): the weekend's deadline, the latest grid start, the two-stage
plan with the real planner."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import sonnenfrist as sf  # noqa: E402
from plan import make_plan  # noqa: E402

TZ = timezone(timedelta(hours=1))
FRI = datetime(2027, 1, 15, 18, 0, tzinfo=TZ)    # a Friday evening
SAT, SUN = FRI + timedelta(days=1), FRI + timedelta(days=2)
MON7 = datetime(2027, 1, 18, 7, 0, tzinfo=TZ)
TUE7 = MON7 + timedelta(days=1)


def at(d: datetime, h: int, m: int = 0) -> datetime:
    return d.replace(hour=h, minute=m, second=0, microsecond=0)


class WeekendDeadlineTests(unittest.TestCase):
    """F 6 test 1: Friday evening, Saturday, Sunday 23:00; with Monday, with a holiday (Tuesday), without a departure."""

    def test_friday_evening_saturday_and_sunday_night_give_monday(self):
        for now in (FRI, at(SAT, 10), at(SUN, 23)):
            self.assertEqual(sf.weekend_deadline(now, [MON7, TUE7]), MON7, now)

    def test_a_trip_on_the_weekend_is_not_the_deadline(self):
        self.assertEqual(sf.weekend_deadline(FRI, [at(SAT, 12), at(SUN, 12), MON7]), MON7)

    def test_holiday_monday_the_deadline_is_tuesday(self):
        self.assertEqual(sf.weekend_deadline(at(SUN, 23), [TUE7]), TUE7)

    def test_no_departure_in_seven_days_no_deadline(self):
        self.assertIsNone(sf.weekend_deadline(FRI, []))
        self.assertIsNone(sf.weekend_deadline(FRI, [FRI + timedelta(days=8)]))

    def test_monday_night_before_the_departure_it_still_counts(self):
        self.assertEqual(sf.weekend_deadline(at(MON7, 2), [MON7, TUE7]), MON7)

    def test_after_the_monday_departure_the_weekend_is_over(self):
        # the Monday trip is past (the coordinator passes the past learned departures of the week): Tuesday is a normal day
        nxt = MON7 + timedelta(days=7)
        self.assertEqual(sf.weekend_deadline(at(MON7, 18), [MON7, TUE7, nxt]), nxt)

    def test_holiday_monday_on_monday_itself_still_tuesday(self):
        self.assertEqual(sf.weekend_deadline(at(MON7, 15), [TUE7]), TUE7)

    def test_on_a_weekday_the_coming_weekend(self):
        wed = at(FRI - timedelta(days=2), 18)
        self.assertEqual(sf.weekend_deadline(wed, [wed + timedelta(hours=13), MON7]), MON7)

    def test_unsorted_and_past_departures(self):
        self.assertEqual(sf.weekend_deadline(FRI, [TUE7, at(FRI, 7), MON7]), MON7)


class GridFromTests(unittest.TestCase):
    def test_the_number_of_the_concept(self):
        # Mo 07:00 - 13.3 kWh / 4 kW - 1 h = Mo 02:40:30 (the concept rounds to 02:41)
        gf = sf.grid_from(MON7, 13.3, 4.0, FRI)
        self.assertEqual(gf, MON7 - timedelta(hours=13.3 / 4.0 + 1.0))
        self.assertEqual((gf.hour, gf.minute), (2, 40))

    def test_never_before_now(self):
        now = at(SUN, 22)
        self.assertEqual(sf.grid_from(MON7, 60.0, 4.0, now), now)

    def test_no_grid_no_rule(self):
        self.assertIsNone(sf.grid_from(MON7, 0.0, 4.0, FRI))
        self.assertIsNone(sf.grid_from(MON7, 0.04, 4.0, FRI))
        self.assertIsNone(sf.grid_from(None, 5.0, 4.0, FRI))

    def test_real_hours_over_the_change_of_the_clock(self):
        vie = ZoneInfo("Europe/Vienna")
        # Sun 28.03.2027 has 23 hours: Mon 29.03 07:00 (+02:00) minus 29 real hours is Sun 01:00 (+01:00)
        dl = datetime(2027, 3, 29, 7, 0, tzinfo=vie)
        gf = sf.grid_from(dl, 28 * 4.0, 4.0, datetime(2027, 3, 26, 18, 0, tzinfo=vie))
        self.assertEqual(gf.astimezone(timezone.utc), datetime(2027, 3, 28, 0, 0, tzinfo=timezone.utc))
        self.assertEqual((gf.day, gf.hour), (28, 1))
        # Sun 31.10.2027 has 25 hours: Mon 01.11 07:00 (+01:00) minus 31 real hours is Sun 01:00 (+02:00)
        dl = datetime(2027, 11, 1, 7, 0, tzinfo=vie)
        gf = sf.grid_from(dl, 30 * 4.0, 4.0, datetime(2027, 10, 29, 18, 0, tzinfo=vie))
        self.assertEqual(gf.astimezone(timezone.utc), datetime(2027, 10, 30, 23, 0, tzinfo=timezone.utc))
        self.assertEqual((gf.day, gf.hour), (31, 1))

    def test_the_deadline_over_the_change_of_the_clock(self):
        vie = ZoneInfo("Europe/Vienna")
        for sun_ in (datetime(2027, 3, 28, 23, 0, tzinfo=vie), datetime(2027, 10, 31, 23, 0, tzinfo=vie)):
            mon = (sun_ + timedelta(days=1)).replace(hour=7)
            self.assertEqual(sf.weekend_deadline(sun_ - timedelta(days=2), [mon]), mon)
            self.assertEqual(sf.weekend_deadline(sun_, [mon]), mon)


class AppliesTests(unittest.TestCase):
    def test_three_hours_tolerance(self):
        self.assertTrue(sf.applies(MON7, MON7))
        self.assertTrue(sf.applies(MON7 + timedelta(hours=2), MON7))
        self.assertTrue(sf.applies(MON7 - timedelta(hours=3), MON7))
        self.assertFalse(sf.applies(MON7 - timedelta(hours=4), MON7))
        self.assertFalse(sf.applies(None, MON7))
        self.assertFalse(sf.applies(MON7, None))


def sun(day: datetime, kwh: float, kw: float = 2.0, start_h: int = 11) -> dict[datetime, float]:
    """`kwh` of sun at `kw` from `start_h` on that day."""
    out, t, left = {}, at(day, start_h), kwh
    while left > 1e-9:
        p = min(kw, left / 0.25)
        out[t] = p
        left -= p * 0.25
        t += timedelta(minutes=15)
    return out


def plan_for(now, dep, avail, early=True):
    def run(kwh: float, grid_from: datetime | None = None):
        return make_plan(now, dep, kwh, 11.0, 1.4, available_kw=avail, pref_kw=4.0, early=early, grid_from=grid_from)
    return run


def kinds_before(plan, t):
    return [k for q, k in plan["quarter_kinds"].items() if q < t]


class TwoStageTests(unittest.TestCase):
    """F 3 and F 6 tests 3 and 4 with the real planner. Fr 18:00, SOC 55 %, target Mo 07:00 80 %, 66 kWh, efficiency 0.9: 18.3 kWh."""

    NEED = round(25 / 100 * 66 / 0.9, 2)

    def stage(self, now, dep, avail, deadline=MON7, kwh=None, early=True):
        pf = plan_for(now, dep, avail, early)
        first = pf(kwh or self.NEED)
        return first, sf.two_stage(first, pf, kwh or self.NEED, now=now, plan_departure=dep, deadline=deadline, pref_kw=4.0)

    def test_a_sunny_weekend_no_grid(self):
        first, (p, gf, why) = self.stage(FRI, MON7, sun(SAT, 25.0, kw=5.0, start_h=10))
        self.assertEqual(first["grid_kwh"], 0.0)
        self.assertIs(p, first)
        self.assertIsNone(gf)
        self.assertEqual(set(p["quarter_kinds"].values()), {"sun"})
        self.assertTrue(all(q.date() == SAT.date() for q in p["quarters"]))

    def test_a_dull_weekend_grid_from_monday_night(self):
        avail = {**sun(SAT, 3.0), **sun(SUN, 2.0)}
        first, (p, gf, why) = self.stage(FRI, MON7, avail)
        self.assertAlmostEqual(first["grid_kwh"], self.NEED - 5.0, delta=0.05)
        self.assertEqual(why, "deadline")
        # today the grid part comes right behind Sunday's sun (Sunday afternoon), with the rule not before Monday 02:40
        self.assertTrue(any(q < gf for q, k in first["quarter_kinds"].items() if k == "grid"))
        self.assertEqual((gf.weekday(), gf.hour, gf.minute), (0, 2, 40))
        self.assertEqual(p["status"], "planned")
        self.assertEqual(set(kinds_before(p, gf)), {"sun"})       # before 02:40 only the sun of Saturday and Sunday
        self.assertTrue(all(q >= gf for q, k in p["quarter_kinds"].items() if k == "grid"))
        self.assertAlmostEqual(p["planned_kwh"], self.NEED, delta=0.1)
        self.assertAlmostEqual(p["available_kwh"], 5.0, delta=0.05)

    def test_without_a_forecast_no_rule(self):
        pf = plan_for(FRI, MON7, None)
        first = pf(self.NEED)
        p, gf, why = sf.two_stage(first, pf, self.NEED, now=FRI, plan_departure=MON7, deadline=MON7, pref_kw=4.0,
                                  forecast=False)
        self.assertIs(p, first)
        self.assertIsNone(gf)

    def test_a_plan_to_an_earlier_trip_is_normal(self):
        # trip on Saturday evening, poor sun: the plan to the trip is the normal one (grid allowed, sun first)
        avail = sun(SAT, 3.0)
        first, (p, gf, why) = self.stage(FRI, at(SAT, 19), avail, kwh=10.0)
        self.assertIs(p, first)
        self.assertIsNone(gf)
        self.assertGreater(first["grid_kwh"], 0.0)

    def test_back_on_sunday_evening_the_plan_to_monday_from_the_real_need(self):
        now = at(SUN, 19)
        first, (p, gf, why) = self.stage(now, MON7, {}, kwh=12.0)
        self.assertEqual(gf, MON7 - timedelta(hours=12.0 / 4.0 + 1.0))   # 03:00
        self.assertTrue(all(q >= gf for q in p["quarters"]))
        self.assertEqual(p["status"], "planned")

    def test_an_early_monday_departure_and_a_big_need(self):
        # Mo 05:30 and 40 kWh: grid_from falls on Sunday afternoon (or now); still planned, never short
        dep = at(MON7, 5, 30)
        now = at(SUN, 12)
        first, (p, gf, why) = self.stage(now, dep, sun(SUN, 2.0, start_h=13), deadline=dep, kwh=40.0)
        self.assertEqual(gf, dep - timedelta(hours=(40.0 - 2.0) / 4.0 + 1.0))
        self.assertEqual(p["status"], "planned")
        self.assertAlmostEqual(p["planned_kwh"], 40.0, delta=0.1)

    def test_infeasible_falls_back_to_the_first_plan(self):
        # a need that would only fit before grid_from at the wallbox's power: the second plan is infeasible, the first one stays
        now = at(SUN, 20)
        calls = []

        def pf(kwh, grid_from=None):
            calls.append(grid_from)
            return make_plan(now, MON7, kwh, 11.0, 1.4, available_kw={}, pref_kw=4.0, early=True, grid_from=grid_from)
        first = pf(30.0)
        # pretend the stage-one plan had less grid (e.g. a forecast that changes): the deadline comes too late for 30 kWh
        fake = {**first, "grid_kwh": 4.0}
        p, gf, why = sf.two_stage(fake, pf, 30.0, now=now, plan_departure=MON7, deadline=MON7, pref_kw=4.0)
        self.assertIs(p, fake)
        self.assertIsNone(gf)
        self.assertEqual(why, "infeasible")
        self.assertEqual(len(calls), 2)

    def test_a_first_plan_that_is_not_planned_stays(self):
        for status in ("infeasible", "not_needed", "no_departure"):
            first = {"status": status, "grid_kwh": 5.0}
            p, gf, _ = sf.two_stage(first, lambda k, g=None: self.fail("no second plan"), 5.0, now=FRI, plan_departure=MON7,
                                    deadline=MON7, pref_kw=4.0)
            self.assertIs(p, first)

    def test_no_deadline_or_a_grid_start_now_no_second_plan(self):
        first = {"status": "planned", "grid_kwh": 50.0}
        for deadline in (None, MON7):
            p, gf, _ = sf.two_stage(first, lambda k, g=None: self.fail("no second plan"), 50.0, now=at(SUN, 23),
                                    plan_departure=MON7, deadline=deadline, pref_kw=4.0)
            self.assertIs(p, first)
            self.assertIsNone(gf)


class AttributeTests(unittest.TestCase):
    """The attribute `deadline` of the plan sensor: named in both languages, kept out of the recorder."""

    ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"

    def test_named_and_not_recorded(self):
        import json

        from test_unrecorded import unrecorded
        self.assertIn("deadline", unrecorded("sensor.py", "ChargePlanSensor"))
        self.assertIn('"deadline": p.get("deadline")', (self.ROOT / "sensor.py").read_text(encoding="utf-8"))
        for name, want in (("strings.json", "Deadline"), ("translations/en.json", "Deadline"), ("translations/de.json", "Frist")):
            t = json.loads((self.ROOT / name).read_text(encoding="utf-8"))
            self.assertEqual(t["entity"]["sensor"]["charge_plan"]["state_attributes"]["deadline"]["name"], want, name)


if __name__ == "__main__":
    unittest.main()
