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

    def test_the_sun_before_the_deadline_counts_only_with_the_trust(self):
        # review fund 5: the sun planned before the deadline may fail; its untrusted share (1 - SUN_TRUST) is added to the grid
        # part: 13.3 kWh grid plus 0.3 x 10 kWh sun = 16.3 kWh at 4 kW plus 1 h before Mo 07:00
        self.assertEqual(sf.SUN_TRUST, 0.7)
        gf = sf.grid_from(MON7, 13.3, 4.0, FRI, sun_kwh=10.0)
        self.assertEqual(gf, MON7 - timedelta(hours=(13.3 + 0.3 * 10.0) / 4.0 + 1.0))
        self.assertEqual(sf.grid_from(MON7, 13.3, 4.0, FRI, sun_kwh=0.0), sf.grid_from(MON7, 13.3, 4.0, FRI))

    def test_the_trust_is_the_one_of_voraus(self):
        import voraus
        self.assertEqual(sf.SUN_TRUST, voraus.SUN_TRUST)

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
        # fund 5: plus 0.3 x 5 kWh of sun that may fail: (13.3 + 1.5) / 4 + 1 h before Mo 07:00 = Mo 02:18 (before: 02:40)
        self.assertEqual(gf, MON7 - timedelta(hours=(first["grid_kwh"] + 0.3 * first["available_kwh"]) / 4.0 + 1.0))
        self.assertEqual((gf.weekday(), gf.hour, gf.minute), (0, 2, 17))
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
        self.assertEqual(gf, dep - timedelta(hours=(40.0 - 2.0 + 0.3 * 2.0) / 4.0 + 1.0))   # fund 5: plus 0.3 x the sun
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


WEEKEND_DAYS = frozenset({5, 6})


class FullDeadlineTests(unittest.TestCase):
    """G 6 test 1: the deadline of the weekly full charge is the first departure after the LAST ticked day."""

    def test_saturday_and_sunday_give_monday(self):
        self.assertEqual(sf.full_deadline(FRI, WEEKEND_DAYS, [MON7, TUE7]), (MON7, SUN.date()))

    def test_a_trip_on_saturday_is_not_the_deadline(self):
        self.assertEqual(sf.full_deadline(FRI, WEEKEND_DAYS, [at(SAT, 12), MON7])[0], MON7)

    def test_one_day_is_the_special_case(self):
        mon = at(MON7, 6) - timedelta(days=7)   # the Monday before
        deps = [mon + timedelta(days=k, hours=1) for k in range(5)]   # Mon..Fri 07:00
        self.assertEqual(sf.full_deadline(mon, frozenset({2}), deps), (deps[3], deps[2].date()))   # Wednesday -> Thursday 07:00

    def test_holiday_monday(self):
        self.assertEqual(sf.full_deadline(at(SUN, 10), WEEKEND_DAYS, [TUE7])[0], TUE7)

    def test_without_a_departure_the_evening_of_the_last_day(self):
        self.assertEqual(sf.full_deadline(FRI, WEEKEND_DAYS, []), (at(SUN, 20), SUN.date()))
        self.assertEqual(sf.full_deadline(FRI, WEEKEND_DAYS, [at(SAT, 12)]), (at(SUN, 20), SUN.date()))

    def test_saturday_missed_on_sunday_only_sunday_counts(self):
        self.assertEqual(sf.full_deadline(at(SUN, 9), WEEKEND_DAYS, [MON7]), (MON7, SUN.date()))

    def test_no_ticked_day_left_this_week(self):
        tue = at(TUE7, 9)
        self.assertIsNone(sf.full_deadline(tue, frozenset({0}), [TUE7 + timedelta(days=1)]))
        self.assertIsNone(sf.full_deadline(FRI, frozenset(), [MON7]))

    def test_the_change_of_the_clock(self):
        vie = ZoneInfo("Europe/Vienna")
        for sat in (datetime(2027, 3, 27, 12, 0, tzinfo=vie), datetime(2027, 10, 30, 12, 0, tzinfo=vie)):
            mon = (sat + timedelta(days=2)).replace(hour=7)
            dl, last = sf.full_deadline(sat, WEEKEND_DAYS, [mon])
            self.assertEqual(dl, mon)
            self.assertEqual(last, (sat + timedelta(days=1)).date())
            ev, _ = sf.full_deadline(sat, WEEKEND_DAYS, [])
            self.assertEqual((ev.day, ev.hour, ev.utcoffset()), ((sat + timedelta(days=1)).day, 20, (sat + timedelta(days=1)).utcoffset()))


class FullOpenTests(unittest.TestCase):
    """Review fund 10: without a known departure the full charge starts only on the evening before the first ticked day (not on
    Monday for a Saturday, with no forecast and "early" the car would be at 100 % all week)."""

    def test_from_the_evening_before_the_first_ticked_day(self):
        mon = at(MON7, 9) - timedelta(days=7)            # Monday 11.01.2027
        self.assertFalse(sf.full_open(mon, WEEKEND_DAYS))
        self.assertFalse(sf.full_open(at(FRI, sf.PRE_EVENING_H - 1, 59), WEEKEND_DAYS))
        self.assertTrue(sf.full_open(at(FRI, sf.PRE_EVENING_H), WEEKEND_DAYS))
        self.assertTrue(sf.full_open(at(SAT, 9), WEEKEND_DAYS))
        self.assertTrue(sf.full_open(at(SUN, 15), WEEKEND_DAYS))

    def test_the_first_ticked_day_counts_not_the_last(self):
        tue = at(TUE7, 10) - timedelta(days=7)           # Tuesday 12.01.2027, ticked Wednesday and Sunday
        self.assertFalse(sf.full_open(tue, frozenset({2, 6})))
        self.assertTrue(sf.full_open(at(tue, sf.PRE_EVENING_H), frozenset({2, 6})))

    def test_a_ticked_monday_from_sunday_evening(self):
        self.assertFalse(sf.full_open(at(SUN, 12), frozenset({0})))
        self.assertTrue(sf.full_open(at(SUN, sf.PRE_EVENING_H), frozenset({0})))
        self.assertTrue(sf.full_open(at(MON7, 0), frozenset({0})))

    def test_nothing_ticked(self):
        self.assertFalse(sf.full_open(FRI, frozenset()))


class KnownDeparturesTests(unittest.TestCase):
    """Review B5: an entity departure wins - a learned departure before it is not a departure of the car (the weekly full charge's
    deadline would fall on it, and the plan to the entity's departure would never get the full target)."""

    def test_learned_ones_before_the_entity_departure_go(self):
        coming = [at(SAT, 9), MON7, TUE7]
        self.assertEqual(sf.known(coming, FRI, entity=TUE7), [TUE7])
        self.assertEqual(sf.full_deadline(FRI, WEEKEND_DAYS, sf.known(coming, FRI, entity=TUE7))[0], TUE7)

    def test_past_and_later_ones_stay(self):
        past = at(FRI, 7)
        self.assertEqual(sf.known([past, MON7, TUE7], FRI, entity=MON7), [past, MON7, TUE7])

    def test_without_an_entity_nothing_changes(self):
        deps = [at(SAT, 9), MON7]
        self.assertEqual(sf.known(deps, FRI, entity=None), deps)


class FullTripTests(unittest.TestCase):
    """G 6 test 2: the range of the full target only for the deadline's departure (not the first one on the chosen day)."""

    def test_only_the_deadline(self):
        deps = [at(SAT, 12), at(SUN, 14), MON7, TUE7]
        self.assertEqual(sf.full_trip_index(deps, MON7), 2)
        self.assertEqual(sf.full_trip_index(deps, MON7 + timedelta(hours=2)), 2)   # within the tolerance
        self.assertIsNone(sf.full_trip_index(deps, None))
        self.assertIsNone(sf.full_trip_index([at(SAT, 12)], MON7))


class FullChargeNumbersTests(unittest.TestCase):
    """G 3, the example (Sa and So ticked, target 100 %, 66 kWh, efficiency 0.9): Friday 18:00 40 %, a trip Saturday 12:00,
    back 15:00, departure Monday 07:00. The plan to the trip has no 100 %; the plan to the deadline has it and a late grid start."""

    def test_the_trip_first_then_the_deadline(self):
        dl, _ = sf.full_deadline(FRI, WEEKEND_DAYS, [at(SAT, 12), MON7])
        self.assertEqual(dl, MON7)
        trip = at(SAT, 12)
        self.assertFalse(sf.applies(trip, dl))   # the plan to the trip: its normal target (here 8 kWh), no deadline
        first = make_plan(FRI, trip, 8.0, 11.0, 1.4, available_kw={}, pref_kw=4.0, early=True)
        p, gf, why = sf.two_stage(first, lambda k, g=None: self.fail("no second plan"), 8.0, now=FRI, plan_departure=trip,
                                  deadline=dl, pref_kw=4.0)
        self.assertIs(p, first)
        self.assertEqual(why, "other_departure")
        # back at 15:00 with 45 %: to 100 % 40.3 kWh; sun Saturday afternoon 10 kWh, Sunday 18.3 kWh: 12 kWh from the grid
        back = at(SAT, 15)
        need = round(55 / 100 * 66 / 0.9, 2)
        avail = {**sun(SAT, 10.0, kw=4.0, start_h=15), **sun(SUN, need - 10.0 - 12.0, kw=5.0, start_h=10)}
        pf = plan_for(back, MON7, avail)
        first = pf(need)
        self.assertAlmostEqual(first["grid_kwh"], 12.0, delta=0.05)
        p, gf, why = sf.two_stage(first, pf, need, now=back, plan_departure=MON7, deadline=dl, pref_kw=4.0)
        # fund 5: Mo 07:00 - (12 + 0.3 x 28.3 kWh sun) / 4 h - 1 h = Mo 00:52 (before: 03:00, the sun counted in full)
        self.assertEqual(gf, MON7 - timedelta(hours=(first["grid_kwh"] + 0.3 * first["available_kwh"]) / 4.0 + 1.0))
        self.assertEqual((gf.weekday(), gf.hour, gf.minute), (0, 0, 52))
        self.assertEqual(p["status"], "planned")
        self.assertTrue(all(q >= gf for q, k in p["quarter_kinds"].items() if k == "grid"))
        self.assertAlmostEqual(p["available_kwh"], need - 12.0, delta=0.05)


class BonusTests(unittest.TestCase):
    """G 6 test 5: the sun bonus (only sun, on a ticked day before the deadline, with a learned habit and enough usable sun)."""

    def ok(self, **kw):
        args = dict(now=at(SAT, 11), deadline=MON7, days=WEEKEND_DAYS, sun_kw_now=3.0, usable_kwh=5.0, habit=True, soc=60.0,
                    target=100.0)
        args.update(kw)
        return sf.bonus(**args)

    def test_on(self):
        self.assertTrue(self.ok())

    def test_too_little_usable_sun(self):
        self.assertFalse(self.ok(usable_kwh=sf.MIN_BONUS_KWH - 0.1))
        self.assertTrue(self.ok(usable_kwh=sf.MIN_BONUS_KWH))

    def test_no_habit_no_bonus(self):
        self.assertFalse(self.ok(habit=False))

    def test_weak_sun_now(self):
        self.assertFalse(self.ok(sun_kw_now=0.9))

    def test_not_a_ticked_day_or_past_the_deadline_or_no_deadline(self):
        self.assertFalse(self.ok(now=FRI.replace(hour=12)))
        self.assertFalse(self.ok(now=MON7 + timedelta(hours=1)))
        self.assertFalse(self.ok(deadline=None))

    def test_full_already(self):
        self.assertFalse(self.ok(soc=99.2))
        self.assertTrue(self.ok(soc=98.5))

    def test_above_the_limit_for_several_days(self):
        # decision 6 of 01.12.2026: the sun-only part may go above the limit for several days (here 80 %), up to the target
        self.assertTrue(self.ok(soc=85.0))


class AttributeTests(unittest.TestCase):
    """The attribute `deadline` of the plan sensor: named in both languages, kept out of the recorder."""

    ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"

    def test_named_and_not_recorded(self):
        import json

        sys.path.append(str(Path(__file__).resolve().parent))
        from test_unrecorded import unrecorded
        self.assertIn("deadline", unrecorded("sensor.py", "ChargePlanSensor"))
        self.assertIn('"deadline": p.get("deadline")', (self.ROOT / "sensor.py").read_text(encoding="utf-8"))
        for name, want in (("strings.json", "Deadline"), ("translations/en.json", "Deadline"), ("translations/de.json", "Frist")):
            t = json.loads((self.ROOT / name).read_text(encoding="utf-8"))
            self.assertEqual(t["entity"]["sensor"]["charge_plan"]["state_attributes"]["deadline"]["name"], want, name)


if __name__ == "__main__":
    unittest.main()
