"""Once a week full: day choice (sun, no PV, once per week), when it counts, done."""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import vollladen as vl  # noqa: E402

TZ = timezone(timedelta(hours=1))
FRI = date(2026, 11, 20)   # a Friday
SAT, SUN, MON = FRI + timedelta(days=1), FRI + timedelta(days=2), FRI + timedelta(days=3)


def sun(day: date, kw: float, hours=range(10, 15)) -> dict[datetime, float]:
    return {datetime(day.year, day.month, day.day, h, m, tzinfo=TZ): kw for h in hours for m in (0, 15, 30, 45)}


class DayBarTests(unittest.TestCase):
    """Since the day bar the allowed days are the ticked weekdays (0=Monday)."""

    MON0 = FRI - timedelta(days=4)   # Monday of that week

    def test_a_single_weekday(self):
        self.assertEqual(vl.choose_day(self.MON0, frozenset({2}), None, None), self.MON0 + timedelta(days=2))   # Wednesday

    def test_several_days_the_sunniest(self):
        wed, thu = self.MON0 + timedelta(days=2), self.MON0 + timedelta(days=3)
        self.assertEqual(vl.choose_day(self.MON0, frozenset({2, 3}), {**sun(wed, 1.0), **sun(thu, 3.0)}, None), thu)

    def test_no_day_ticked_means_no_full_charge(self):
        self.assertIsNone(vl.choose_day(self.MON0, frozenset(), None, None))

    def test_a_day_already_past_this_week_waits_for_next_week(self):
        self.assertIsNone(vl.choose_day(FRI, frozenset({0}), None, None))   # Monday ticked, it is Friday

    def test_the_former_selection_is_carried_over(self):
        self.assertEqual(vl.days_of("weekend"), frozenset({5, 6}))
        self.assertEqual(vl.days_of("friday_sunday"), frozenset({4, 5, 6}))
        self.assertEqual(vl.days_of("any_day"), frozenset(range(7)))
        self.assertIsNone(vl.days_of(None))
        self.assertIsNone(vl.days_of("unavailable"))

    def test_default_is_the_weekend(self):
        self.assertEqual(vl.DEFAULT_DAY_SET, frozenset({5, 6}))
        self.assertEqual(vl.days_text(frozenset({6, 5})), "Sa,So")


class ChooseDayTests(unittest.TestCase):
    def test_no_pv_first_allowed_day(self):
        self.assertEqual(vl.choose_day(FRI, "weekend", None, None), SAT)
        self.assertEqual(vl.choose_day(FRI, "weekend", {}, None), SAT)

    def test_sunnier_day_wins(self):
        self.assertEqual(vl.choose_day(FRI, "weekend", {**sun(SAT, 1.0), **sun(SUN, 4.0)}, None), SUN)
        self.assertEqual(vl.choose_day(FRI, "weekend", {**sun(SAT, 4.0), **sun(SUN, 1.0)}, None), SAT)

    def test_equal_sun_earlier_day(self):
        self.assertEqual(vl.choose_day(FRI, "weekend", {**sun(SAT, 2.0), **sun(SUN, 2.0)}, None), SAT)

    def test_only_this_week(self):
        self.assertEqual(vl.choose_day(SUN, "weekend", None, None), SUN)
        self.assertEqual(vl.choose_day(SUN, "saturday", None, None), None)   # Saturday is over, next week again
        self.assertEqual(vl.choose_day(MON, "saturday", None, None), SAT + timedelta(days=7))

    def test_once_a_week(self):
        self.assertIsNone(vl.choose_day(SUN, "weekend", None, vl.week_key(SAT)))
        self.assertEqual(vl.choose_day(MON + timedelta(days=4), "weekend", None, vl.week_key(SAT)), SAT + timedelta(days=7))

    def test_any_day_with_sun(self):
        wed = MON + timedelta(days=2)
        self.assertEqual(vl.choose_day(MON, "any_day", {**sun(MON, 0.5), **sun(wed, 3.0)}, None), wed)

    def test_unknown_setting_falls_back(self):
        self.assertEqual(vl.choose_day(FRI, "nonsense", None, None), SAT)


class DoneOnAnAllowedDayTests(unittest.TestCase):
    """Live 27.11.2026 (Friday): Sa and So ticked, but 'done this week' from a full charge on Tuesday 24.11. (Tuesday was ticked
    then and unticked later). Wish of the user: the ticked days count, not 'full some time this week'."""

    TUE, FRI2 = date(2026, 11, 24), date(2026, 11, 27)
    SAT2, SUN2, MON2 = date(2026, 11, 28), date(2026, 11, 29), date(2026, 11, 30)

    def test_live_case_full_on_tuesday_plans_the_weekend(self):
        self.assertEqual(vl.choose_day(self.FRI2, frozenset({5, 6}), None, vl.week_key(self.TUE), done_day=self.TUE), self.SAT2)

    def test_live_case_with_sun_the_sunnier_weekend_day(self):
        avail = {**sun(self.SAT2, 1.0), **sun(self.SUN2, 3.0)}
        self.assertEqual(vl.choose_day(self.FRI2, frozenset({5, 6}), avail, vl.week_key(self.TUE), done_day=self.TUE), self.SUN2)

    def test_full_on_an_allowed_day_stays_done(self):
        # Saturday full (ticked), Sunday: not again (unchanged behaviour)
        self.assertIsNone(vl.choose_day(self.SUN2, frozenset({5, 6}), None, vl.week_key(self.SAT2), done_day=self.SAT2))

    def test_still_ticked_day_of_the_full_charge_stays_done(self):
        self.assertIsNone(vl.choose_day(self.FRI2, frozenset({1, 5, 6}), None, vl.week_key(self.TUE), done_day=self.TUE))

    def test_a_done_without_a_day_from_an_older_version_stays_done(self):
        self.assertIsNone(vl.choose_day(self.FRI2, frozenset({5, 6}), None, vl.week_key(self.TUE)))
        self.assertIsNone(vl.choose_day(self.FRI2, frozenset({5, 6}), None, vl.week_key(self.TUE), done_day=None))

    def test_new_week_on_monday_chooses_again(self):
        # Sunday 29.11. booked, reached in the night to Monday: the new week has its own day
        self.assertEqual(vl.choose_day(self.MON2, frozenset({5, 6}), None, vl.week_key(self.SUN2), done_day=self.SUN2),
                         self.SAT2 + timedelta(days=7))

    def test_only_saturday_ticked_on_sunday_none(self):
        self.assertIsNone(vl.choose_day(self.SUN2, frozenset({5}), None, None))   # the day is past, next week again

    def test_done_this_week(self):
        self.assertTrue(vl.done_this_week(self.SUN2, frozenset({5, 6}), vl.week_key(self.SAT2), self.SAT2))
        self.assertFalse(vl.done_this_week(self.FRI2, frozenset({5, 6}), vl.week_key(self.TUE), self.TUE))
        self.assertTrue(vl.done_this_week(self.FRI2, frozenset({5, 6}), vl.week_key(self.TUE), None))
        self.assertFalse(vl.done_this_week(self.MON2, frozenset({5, 6}), vl.week_key(self.SUN2), self.SUN2))
        self.assertFalse(vl.done_this_week(self.FRI2, frozenset({5, 6}), None, None))
        self.assertTrue(vl.done_this_week(self.SUN2, "weekend", vl.week_key(self.SAT2), self.SAT2))   # former selection name


class RestoreDoneTests(unittest.TestCase):
    """A week marked done by an older version (no `done_day` stored) is not trusted: it may have been marked on a day that is not
    ticked, and then the full charge of the weekend would be missed (field case 28.11.2026: the switch had to be turned off and on)."""

    TUE = date(2026, 11, 24)

    def test_legacy_state_without_a_day_is_ignored(self):
        self.assertEqual(vl.restore_done({"done_week": vl.week_key(self.TUE)}), (None, None))

    def test_state_with_a_day_is_kept(self):
        self.assertEqual(vl.restore_done({"done_week": vl.week_key(self.TUE), "done_day": self.TUE.isoformat()}),
                         (vl.week_key(self.TUE), self.TUE))

    def test_new_state_without_a_full_charge_stays_empty(self):
        self.assertEqual(vl.restore_done({"done_week": None, "done_day": None}), (None, None))

    def test_broken_values_do_not_crash(self):
        self.assertEqual(vl.restore_done({"done_week": 5, "done_day": "kaputt"}), (None, None))
        self.assertEqual(vl.restore_done({"done_week": "2026-W48", "done_day": "kaputt"}), (None, None))
        self.assertEqual(vl.restore_done({}), (None, None))


class AppliesTests(unittest.TestCase):
    def test_departure_after_the_day(self):
        now = datetime(2026, 11, 20, 18, 0, tzinfo=TZ)
        self.assertTrue(vl.applies(now, datetime(2026, 11, 23, 7, 0, tzinfo=TZ), SAT))   # Friday evening to Monday: includes Saturday
        self.assertFalse(vl.applies(now, datetime(2026, 11, 20, 22, 0, tzinfo=TZ), SAT))  # back before Saturday
        self.assertTrue(vl.applies(datetime(2026, 11, 21, 9, 0, tzinfo=TZ), datetime(2026, 11, 21, 17, 0, tzinfo=TZ), SAT))

    def test_without_departure_by_the_evening(self):
        self.assertTrue(vl.applies(datetime(2026, 11, 21, 9, 0, tzinfo=TZ), None, SAT))
        self.assertFalse(vl.applies(datetime(2026, 11, 21, 21, 0, tzinfo=TZ), None, SAT))
        self.assertFalse(vl.applies(datetime(2026, 11, 20, 9, 0, tzinfo=TZ), None, SAT))
        self.assertEqual(vl.evening(SAT, TZ).hour, vl.EVENING_H)

    def test_no_day(self):
        self.assertFalse(vl.applies(datetime(2026, 11, 21, 9, 0, tzinfo=TZ), None, None))


class ReachedTests(unittest.TestCase):
    def test_margin(self):
        self.assertTrue(vl.reached(99.0, 100.0))
        self.assertFalse(vl.reached(97.0, 100.0))
        self.assertFalse(vl.reached(None, 100.0))
        self.assertEqual(vl.week_key(SAT), vl.week_key(SUN))
        self.assertNotEqual(vl.week_key(SUN), vl.week_key(MON))


if __name__ == "__main__":
    unittest.main()
