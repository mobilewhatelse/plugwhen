"""The learned departure to the minute (0.11.0): the minute the plug was pulled instead of the full hour of the odometer.

Field 11.12.2026: the hourly odometer statistics gave 07:00 for a Friday, the car really left at about 07:46; pre-climatising
started at 06:30, 45 minutes too early. Rule:

* a day on which the plug was pulled shortly before the first trip: the minute of that pull counts,
* a day without such a pull (the car was not plugged in that morning): the hour of the odometer as before,
* pre-climatising: of the last (up to) 5 departures of the weekday the median (the typical departure; until 15.12.2026
  the earliest one if they differed by more than 15 minutes); a weekday with fewer than 3 departures takes those of Monday to Friday; with at least 3 minute values
  from a real plug pull in that pool only those count (hour values of mornings without a pull are left out),
* the charging target keeps the early departure (20th percentile), now from the minute values as well.

The test data are measured values (plug pulled, odometer rose 2 to 7 minutes later).
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from history import records_from_hourly  # noqa: E402
from learning import DayRecord, MobilityModel, minutes_hour  # noqa: E402
from plugs import BACKFILL_DAYS, Pulls, backfill_pulls, strict_pulls  # noqa: E402

TZ = timezone(timedelta(hours=1))


def hm(h: int, m: int) -> float:
    return h + m / 60.0


def odometer(first: date, last: date, trips: dict[date, list[tuple[int, float]]], start: float = 20000.0):
    """Hourly odometer statistics: `trips[day]` = [(hour in which the odometer rose, km)]."""
    out, o, d = [], start, first
    while d <= last:
        for h in range(24):
            for hour, km in trips.get(d, []):
                if hour == h:
                    o += km
            out.append((datetime(d.year, d.month, d.day, h, tzinfo=TZ), o))
        d += timedelta(days=1)
    return out


# measured December 2026 (plug pulled; the odometer rose 2-7 minutes later, so in the hour given here)
D = date
TRIPS = {
    D(2026, 12, 1): [(6, 21.0), (17, 21.0)],    # Tue, pulled 06:40
    D(2026, 12, 2): [(7, 21.0), (17, 21.0)],    # Wed, pulled 07:51
    D(2026, 12, 3): [(7, 21.0), (16, 21.0)],    # Thu, pulled 07:31
    D(2026, 12, 4): [(7, 21.0), (15, 21.0)],    # Fri, pulled 07:49
    D(2026, 12, 7): [(7, 21.0), (17, 21.0)],    # Mon, pulled 07:48
    D(2026, 12, 8): [(7, 21.0), (17, 21.0)],    # Tue, not plugged in that morning: the hour (assumed 07)
    D(2026, 12, 9): [(7, 21.0), (17, 21.0)],    # Wed, not plugged in that morning: the hour (assumed 07)
    D(2026, 12, 10): [(11, 21.0), (18, 21.0)],  # Thu, pulled 11:48
    D(2026, 12, 11): [(7, 21.0), (16, 21.0)],   # Fri, pulled 07:45
}
PULLS = {
    D(2026, 12, 1): [hm(6, 40)],
    D(2026, 12, 2): [hm(7, 51), hm(19, 5)],   # the pull in the evening after the way home is no departure
    D(2026, 12, 3): [hm(7, 31)],
    D(2026, 12, 4): [hm(7, 49)],
    D(2026, 12, 7): [hm(7, 48)],
    D(2026, 12, 10): [hm(11, 48)],
    D(2026, 12, 11): [hm(7, 45)],
}


def records(until: date = D(2026, 12, 10)):
    return records_from_hourly(odometer(D(2026, 11, 30), until, TRIPS), plug_pulls={d: p for d, p in PULLS.items() if d <= until})


class StrictPullsTest(unittest.TestCase):
    def t(self, h, m):
        return datetime(2026, 12, 7, h, m, tzinfo=TZ)

    def test_on_to_off_is_a_pull(self):
        self.assertEqual(strict_pulls([(self.t(0, 0), "on"), (self.t(7, 48), "off")]), [self.t(7, 48)])

    def test_not_over_unavailable_or_unknown(self):
        for bad in ("unavailable", "unknown", None, ""):
            with self.subTest(bad=bad):
                self.assertEqual(strict_pulls([(self.t(0, 0), "on"), (self.t(7, 0), bad), (self.t(7, 48), "off")]), [])

    def test_start_off_is_no_pull(self):
        self.assertEqual(strict_pulls([(self.t(0, 0), "off"), (self.t(1, 0), "unavailable"), (self.t(1, 1), "off")]), [])

    def test_a_flicker_is_no_pull(self):
        # off for less than two minutes and on again: the sensor flickered, the car did not leave
        self.assertEqual(strict_pulls([(self.t(0, 0), "on"), (self.t(3, 0), "off"), (self.t(3, 1), "on"),
                                       (self.t(7, 48), "off")]), [self.t(7, 48)])


class PullsStoreTest(unittest.TestCase):
    def test_add_once_per_minute_and_by_day(self):
        p = Pulls()
        t = datetime(2026, 12, 7, 7, 48, 30, tzinfo=TZ)
        self.assertTrue(p.add(t))
        self.assertFalse(p.add(t + timedelta(seconds=10)))   # the same minute again (recorder and live)
        self.assertTrue(p.add(datetime(2026, 12, 7, 19, 5, tzinfo=TZ)))
        self.assertEqual(p.by_day(), {D(2026, 12, 7): [hm(7, 48), hm(19, 5)]})

    def test_kept_over_a_restart_and_trimmed(self):
        p = Pulls()
        p.add(datetime(2026, 12, 7, 7, 48, tzinfo=TZ))
        p.add(datetime(2026, 1, 1, 7, 0, tzinfo=TZ))
        p.trim(datetime(2026, 12, 11, 12, 0, tzinfo=TZ))
        q = Pulls.from_dict(p.to_dict())
        self.assertEqual(q.by_day(), {D(2026, 12, 7): [hm(7, 48)]})

    def test_broken_store_starts_empty(self):
        self.assertEqual(Pulls.from_dict({"x": "y", "2026-12-07": ["a", 7.8]}).by_day(), {D(2026, 12, 7): [7.8]})
        self.assertEqual(Pulls.from_dict("nonsense").by_day(), {})

    def test_remove_a_flicker(self):
        p = Pulls()
        t = datetime(2026, 12, 7, 3, 0, tzinfo=TZ)
        p.add(t)
        self.assertTrue(p.replugged(t + timedelta(minutes=1)))    # on again within two minutes: no pull
        self.assertEqual(p.by_day(), {})
        p.add(t)
        self.assertFalse(p.replugged(t + timedelta(minutes=30)))  # plugged in again later: the pull stays
        self.assertEqual(len(p.by_day()[D(2026, 12, 7)]), 1)


class RecordsTest(unittest.TestCase):
    def test_the_minute_of_the_pull_counts(self):
        by = {r.day: r.first_move_hour for r in records(D(2026, 12, 11))}
        self.assertAlmostEqual(by[D(2026, 12, 11)], hm(7, 45))   # not 7.0
        self.assertAlmostEqual(by[D(2026, 12, 1)], hm(6, 40))
        self.assertAlmostEqual(by[D(2026, 12, 2)], hm(7, 51))     # the evening pull is not taken
        self.assertAlmostEqual(by[D(2026, 12, 10)], hm(11, 48))

    def test_not_plugged_in_keeps_the_hour(self):
        by = {r.day: r.first_move_hour for r in records()}
        self.assertEqual(by[D(2026, 12, 8)], 7.0)
        self.assertEqual(by[D(2026, 12, 9)], 7.0)

    def test_without_pulls_as_before(self):
        a = records_from_hourly(odometer(D(2026, 11, 30), D(2026, 12, 10), TRIPS))
        b = records_from_hourly(odometer(D(2026, 11, 30), D(2026, 12, 10), TRIPS), plug_pulls={})
        self.assertEqual(a, b)
        self.assertEqual({r.day: r.first_move_hour for r in a}[D(2026, 12, 7)], 7.0)

    def one_day(self, pulls, hour=7, km=21.0):
        day = D(2026, 12, 7)
        recs = records_from_hourly(odometer(D(2026, 12, 6), day, {day: [(hour, km)]}), plug_pulls={day: pulls})
        return {r.day: r.first_move_hour for r in recs}[day]

    def test_a_pull_that_does_not_fit_the_first_trip_is_not_taken(self):
        self.assertEqual(self.one_day([hm(6, 20)]), 7.0)         # more than 30 min before the hour of the odometer
        self.assertEqual(self.one_day([hm(8, 10)]), 7.0)         # after the hour in which the car already drove
        self.assertAlmostEqual(self.one_day([hm(6, 45)]), hm(6, 45))   # up to 30 min before the hour: it fits
        self.assertAlmostEqual(self.one_day([hm(7, 59)], hour=8), hm(7, 59))   # odometer reported in the next hour

    def test_the_last_pull_before_the_trip_counts(self):
        # pulled, plugged in again, pulled for the trip: the second pull is the departure
        self.assertAlmostEqual(self.one_day([hm(7, 5), hm(7, 31)]), hm(7, 31))

    def test_short_day_has_no_departure(self):
        self.assertIsNone(self.one_day([hm(7, 31)], km=1.0))

    def test_a_single_value_as_well(self):
        day = D(2026, 12, 7)
        recs = records_from_hourly(odometer(D(2026, 12, 6), day, {day: [(7, 21.0)]}), plug_pulls={day: hm(7, 48)})
        self.assertAlmostEqual({r.day: r.first_move_hour for r in recs}[day], hm(7, 48))


MON = D(2027, 1, 4)


def weekday_days(weekday_offset: int, values: list[float]):
    return [DayRecord(MON + timedelta(days=weekday_offset, weeks=i), km=30.0, first_move_hour=v) for i, v in enumerate(values)]


class PreclimRuleTest(unittest.TestCase):
    def model(self, recs):
        m = MobilityModel()
        for r in recs:
            m.add_day(r)
        return m

    def test_steady_weekday_takes_the_median(self):
        m = self.model(weekday_days(0, [hm(7, 45), hm(7, 52), hm(7, 48), hm(7, 50), hm(7, 47)]))   # spread 7 min
        self.assertAlmostEqual(m.plan(0).departure_preclim, hm(7, 48))

    def test_varying_weekday_takes_the_typical_departure(self):
        # user 15.12.2026: the typical departure (median), no longer the earliest when they vary (was 07:20)
        m = self.model(weekday_days(0, [hm(7, 45), hm(7, 20), hm(7, 48), hm(7, 50), hm(7, 47)]))   # spread 30 min
        self.assertAlmostEqual(m.plan(0).departure_preclim, hm(7, 47))

    def test_field_15_12_one_early_morning_does_not_set_the_time(self):
        # field 15.12.2026: started 06:10 for 06:40, the car left 07:51; one early Tuesday among typical ones at about 07:51
        m = self.model(weekday_days(1, [hm(6, 40), hm(7, 50), hm(7, 51), hm(7, 55), hm(7, 52)]))
        self.assertAlmostEqual(m.plan(1).departure_preclim, hm(7, 51))
        self.assertAlmostEqual(m.plan(1).departure_typical, hm(7, 51))   # the display shows the same time

    def test_an_even_number_takes_the_lower_middle(self):
        # a real departure time, not the mean of two (07:30 and 07:50 would give 07:40, a time nobody left at)
        m = self.model(weekday_days(0, [hm(7, 30), hm(7, 50), hm(7, 45), hm(7, 55)]))
        self.assertAlmostEqual(m.plan(0).departure_preclim, hm(7, 45))

    def test_exactly_15_minutes_is_still_steady(self):
        m = self.model(weekday_days(0, [hm(7, 35), hm(7, 50), hm(7, 40)]))
        self.assertAlmostEqual(m.plan(0).departure_preclim, hm(7, 40))

    def test_only_the_last_five_count(self):
        # an old early Monday falls out once five newer ones are there
        m = self.model(weekday_days(0, [hm(6, 0), hm(7, 45), hm(7, 52), hm(7, 48), hm(7, 50), hm(7, 47)]))
        self.assertAlmostEqual(m.plan(0).departure_preclim, hm(7, 48))

    def test_few_days_take_monday_to_friday(self):
        recs = weekday_days(4, [hm(7, 50)])                                   # one Friday
        recs += weekday_days(1, [hm(7, 40), hm(7, 45)]) + weekday_days(2, [hm(7, 50), hm(7, 46)])
        m = self.model(recs)
        # last five of Mon-Fri: 07:40 07:50 07:50(Fri) 07:45 07:46 -> spread 10 min -> median 07:46
        self.assertAlmostEqual(m.plan(4).departure_preclim, hm(7, 46))

    def test_weekend_does_not_borrow_workdays(self):
        recs = weekday_days(5, [hm(9, 30), hm(10, 0)]) + weekday_days(0, [hm(7, 0)] * 5)
        m = self.model(recs)
        self.assertAlmostEqual(m.plan(5).departure_preclim, hm(9, 30))      # own two, they differ by 30 min: the earlier
        self.assertIsNone(self.model(weekday_days(6, [hm(9, 0)])).plan(6).departure_preclim)

    def test_median_and_early_to_the_minute(self):
        m = self.model(weekday_days(0, [hm(7, 46), hm(7, 49), hm(7, 51), hm(7, 52)]))
        p = m.plan(0)
        self.assertAlmostEqual(p.departure_hour, hm(7, 50))    # median 07:50, before rounded to 0.1 h = 07:48
        self.assertAlmostEqual(p.departure_early, hm(7, 46))
        self.assertEqual(minutes_hour(hm(7, 49) + 0.001), hm(7, 49))

    def test_hour_values_left_out_with_three_minute_values(self):
        recs = [DayRecord(MON + timedelta(weeks=i), km=30.0, first_move_hour=h, plug_pull=e) for i, (h, e) in enumerate(
            [(hm(7, 45), True), (8.0, False), (hm(7, 50), True), (8.0, False), (hm(7, 48), True)])]
        self.assertAlmostEqual(self.model(recs).plan(0).departure_preclim, hm(7, 48))   # 07:45 07:50 07:48: median

    def test_hour_values_count_with_fewer_minute_values(self):
        recs = [DayRecord(MON + timedelta(weeks=i), km=30.0, first_move_hour=h, plug_pull=e) for i, (h, e) in enumerate(
            [(hm(7, 45), True), (6.0, False), (hm(7, 50), True), (6.0, False)])]
        self.assertAlmostEqual(self.model(recs).plan(0).departure_preclim, 6.0)          # two minute values: all, earliest

    def test_hour_value_refined_by_a_minute_value_of_the_same_hour(self):
        # mornings without a pull in the hour of 07 take the measured minute of that hour (the earliest if several)
        recs = [DayRecord(MON + timedelta(weeks=i), km=30.0, first_move_hour=h, plug_pull=e) for i, (h, e) in enumerate(
            [(7.0, False), (hm(7, 50), True), (7.0, False), (hm(7, 44), True), (7.0, False)])]
        p = self.model(recs).plan(0)
        self.assertAlmostEqual(p.departure_preclim, hm(7, 44))   # 07:44 07:50 07:44 07:44 07:44: steady, median
        self.assertEqual(p.departure_early, 7.0)                 # the charging plan keeps the hour values
        self.assertAlmostEqual(p.departure_hour, 7.0)

    def test_other_hours_stay_hour_values(self):
        recs = [DayRecord(MON + timedelta(weeks=i), km=30.0, first_move_hour=h, plug_pull=e) for i, (h, e) in enumerate(
            [(6.0, False), (hm(7, 50), True), (10.0, False)])]
        self.assertAlmostEqual(self.model(recs).plan(0).departure_preclim, hm(7, 50))   # 06:00 07:50 10:00: the median (was the earliest)

    def test_only_minute_values_of_the_same_weekday(self):
        recs = [DayRecord(MON + timedelta(days=1, weeks=i), km=30.0, first_move_hour=6.0) for i in range(4)]   # Tuesdays 06
        recs.append(DayRecord(MON + timedelta(weeks=1), km=30.0, first_move_hour=hm(6, 40), plug_pull=True))   # a Monday
        self.assertEqual(self.model(recs).plan(1).departure_preclim, 6.0)

    def test_kept_over_a_restart(self):
        m = self.model(weekday_days(0, [hm(7, 46), hm(7, 49), hm(7, 51)]))
        self.assertAlmostEqual(MobilityModel.from_dict(m.to_dict()).plan(0).departure_preclim, hm(7, 49))


class FieldDecember2026Test(unittest.TestCase):
    """The plan for Friday 11.12.2026 with the data up to Thursday 10.12.2026.

    Friday has one departure of its own (04.12. 07:49), fewer than 3: Monday to Friday counts. It has six minute values
    from a plug pull (Tue 01. 06:40, Wed 02. 07:51, Thu 03. 07:31, Fri 04. 07:49, Mon 07. 07:48, Thu 10. 11:48), at least
    3: only these count, the hour values of Tue 08. and Wed 09. (07:00, not plugged in) are left out. The last five:
    07:51 07:31 07:49 07:48 11:48: the median 07:49 -> pre-climatising 30 min before = 07:19 (was 06:30; until 15.12.2026
    the earliest, 07:31). The late Thursday is not treated apart: in the median it does not move the time.

    Known limitation (not blocked): a departure entity set to the wallbox's departure time that Plugwhen writes itself is
    read back as the departure, as before; the plug pulls never read it."""

    def model(self, recs):
        m = MobilityModel()
        for r in recs:
            m.add_day(r)
        return m

    def test_friday_plan(self):
        p = self.model(records()).plan(4)
        self.assertAlmostEqual(p.departure_preclim, hm(7, 49))           # the median (user 15.12.: was the earliest, 07:31)
        self.assertIsNone(p.departure_hour)    # one Friday of its own is too little for the charging plan (as before)

    def test_the_minute_values_are_marked(self):
        by = {r.day: r.plug_pull for r in records()}
        self.assertTrue(by[D(2026, 12, 3)])
        self.assertFalse(by[D(2026, 12, 8)])     # not plugged in: hour value
        self.assertFalse(by[D(2026, 12, 5)])     # parked

    def test_kept_over_a_restart(self):
        m = self.model(records())
        self.assertAlmostEqual(MobilityModel.from_dict(m.to_dict()).plan(4).departure_preclim, hm(7, 49))

    def test_friday_plan_with_the_two_mornings_plugged_in(self):
        pulls = dict(PULLS)
        pulls[D(2026, 12, 8)] = [hm(7, 48)]
        pulls[D(2026, 12, 9)] = [hm(7, 50)]
        recs = records_from_hourly(odometer(D(2026, 11, 30), D(2026, 12, 10), TRIPS),
                                   plug_pulls={d: v for d, v in pulls.items() if d <= D(2026, 12, 10)})
        recs = [r for r in recs if r.day != D(2026, 12, 10)]   # without the late Thursday
        p = self.model(recs).plan(4)
        # Mon-Fri by date: Tue 01. 06:40, Wed 02. 07:51, Thu 03. 07:31, Fri 04. 07:49, Mon 07. 07:48, Tue 08. 07:48, Wed 09. 07:50
        # -> the last five are 07:31 07:49 07:48 07:48 07:50 -> the median 07:48 (user 15.12.: was the earliest, 07:31)
        self.assertAlmostEqual(p.departure_preclim, hm(7, 48))
        recs = [r for r in recs if r.day != D(2026, 12, 3)]    # and without Thursday 03.: 07:51 07:49 07:48 07:48 07:50
        self.assertAlmostEqual(self.model(recs).plan(4).departure_preclim, hm(7, 49))   # steady: median 07:49, start 07:19

    def test_old_hour_values_gave_0700(self):
        recs = records_from_hourly(odometer(D(2026, 11, 30), D(2026, 12, 10), TRIPS))
        self.assertTrue(all(r.first_move_hour == int(r.first_move_hour) for r in recs if r.first_move_hour is not None))
        self.assertEqual(self.model(recs).plan(4).departure_preclim, 7.0)


# ---------- field data of the car (read 11.12.2026): what the recorder really holds ----------
# per day (month-day, km, hour of the first odometer rise) from the hourly statistics of the last two months
FIELD_DAYS = [('10-12', 27.0, 7), ('10-13', 41.0, 6), ('10-14', 27.0, 7), ('10-15', 36.0, 14), ('10-16', 80.0, 7), ('10-17', 28.0, 14),
              ('10-18', 24.0, 11), ('10-19', 80.0, 8), ('10-20', 59.0, 7), ('10-21', 136.0, 8), ('10-22', 17.0, 7), ('10-23', 0.0, None),
              ('10-24', 39.0, 12), ('10-25', 1.0, 9), ('10-26', 129.0, 13), ('10-27', 29.0, 14), ('10-28', 132.0, 7), ('10-29', 49.0, 7),
              ('10-30', 27.0, 7), ('10-31', 0.0, None), ('11-01', 0.0, None), ('11-02', 79.0, 8), ('11-03', 41.0, 6), ('11-04', 46.0, 7),
              ('11-05', 40.0, 7), ('11-06', 31.0, 7), ('11-07', 68.0, 10), ('11-08', 6.0, 16), ('11-09', 61.0, 9), ('11-10', 42.0, 6),
              ('11-11', 85.0, 7), ('11-12', 22.0, 18), ('11-13', 82.0, 7), ('11-14', 0.0, None), ('11-15', 53.0, 12), ('11-16', 27.0, 7),
              ('11-17', 78.0, 10), ('11-18', 42.0, 7), ('11-19', 91.0, 7), ('11-20', 107.0, 7), ('11-21', 25.0, 12), ('11-22', 83.0, 14),
              ('11-23', 79.0, 8), ('11-24', 26.0, 6), ('11-25', 136.0, 7), ('11-26', 80.0, 8), ('11-27', 39.0, 10), ('11-28', 17.0, 15),
              ('11-29', 0.0, None), ('11-30', 65.0, 7), ('12-01', 25.0, 6), ('12-02', 41.0, 7), ('12-03', 121.0, 7), ('12-04', 41.0, 7),
              ('12-05', 71.0, 14), ('12-06', 5.0, 1), ('12-07', 43.0, 7), ('12-08', 25.0, 15), ('12-09', 41.0, 7), ('12-10', 56.0, 11),
              ('12-11', 12.0, 7)]
# the plug sensor as the recorder returns it (a dropout "unavailable" and back within a second is usual for this wallbox)
FIELD_PLUG = [('12-01 09:55:12', 'off'), ('12-01 20:11:14', 'on'), ('12-02 02:01:20', 'unavailable'), ('12-02 02:01:21', 'on'),
              ('12-02 07:51:18', 'off'), ('12-02 07:52:19', 'unavailable'), ('12-02 07:52:20', 'off'), ('12-02 14:34:03', 'unavailable'),
              ('12-02 14:34:03', 'off'), ('12-02 19:40:51', 'on'), ('12-02 19:41:43', 'unavailable'), ('12-02 19:41:43', 'on'),
              ('12-03 06:36:57', 'unavailable'), ('12-03 06:36:57', 'on'), ('12-03 07:30:50', 'off'), ('12-03 14:21:29', 'unavailable'),
              ('12-03 14:21:29', 'off'), ('12-03 19:53:05', 'on'), ('12-04 02:48:46', 'unavailable'), ('12-04 02:48:47', 'on'),
              ('12-04 07:49:16', 'off'), ('12-04 12:55:37', 'unavailable'), ('12-04 12:55:38', 'off'), ('12-05 20:42:59', 'on'),
              ('12-05 21:39:03', 'off'), ('12-05 22:04:47', 'on'), ('12-05 22:30:15', 'off'), ('12-06 02:12:09', 'unavailable'),
              ('12-06 02:12:10', 'on'), ('12-07 04:57:21', 'unavailable'), ('12-07 04:57:22', 'on'), ('12-07 07:48:30', 'off'),
              ('12-07 21:08:40', 'on'), ('12-08 15:35:10', 'off'), ('12-08 18:06:50', 'unavailable'), ('12-08 18:06:50', 'off'),
              ('12-09 17:29:00', 'on'), ('12-09 18:39:58', 'unavailable'), ('12-09 18:39:59', 'on'), ('12-10 11:48:43', 'off'),
              ('12-10 18:27:59', 'on'), ('12-11 07:45:44', 'off'), ('12-11 07:47:26', 'unavailable'), ('12-11 07:47:26', 'off'),
              ('12-11 07:48:31', 'unavailable'), ('12-11 07:48:31', 'off')]


def field_model(until: date, extra: list | None = None, plug: list | None = None, skip: set | None = None) -> MobilityModel:
    days = {D(2026, int(md[:2]), int(md[3:])): (km, h) for md, km, h in FIELD_DAYS}
    trips = {d: [(h, km)] for d, (km, h) in days.items() if h is not None and km > 0 and d <= until}
    seq = [(datetime(2026, int(t[:2]), int(t[3:5]), int(t[6:8]), int(t[9:11]), int(t[12:14]), tzinfo=TZ), st) for t, st in plug or FIELD_PLUG]
    pulls = Pulls()
    found = backfill_pulls(seq, seq[0][0] - timedelta(days=1)) if plug else strict_pulls(seq)
    pulls.merge([t for t in found + (extra or []) if t.date() <= until])
    m = MobilityModel()
    for r in records_from_hourly(odometer(D(2026, 10, 11), until, trips), plug_pulls=pulls.by_day()):
        if r.day not in (skip or set()):   # days of a special trip from the calendar are left out (as the coordinator does)
            m.add_day(r)
    return m


class FieldDataTest(unittest.TestCase):
    """Field 11.12.2026: Plugwhen ran with the pulls, yet Friday stayed at 07:00. Friday has eight departures of its own,
    only two of them from a plug pull (04.12., 11.12.): too few minute values, so the hour values of the older Fridays
    (07:00) were taken and the earliest was 07:00. A weekday with fewer than three minute values of its own now takes the
    minute values of Monday to Friday once those are three or more."""

    def test_the_pulls_are_found(self):
        seq = [(datetime(2026, int(t[:2]), int(t[3:5]), int(t[6:8]), int(t[9:11]), int(t[12:14]), tzinfo=TZ), st) for t, st in FIELD_PLUG]
        self.assertEqual([t.strftime("%d. %H:%M") for t in strict_pulls(seq)],
                         ["02. 07:51", "03. 07:30", "04. 07:49", "05. 21:39", "05. 22:30", "07. 07:48", "08. 15:35", "10. 11:48",
                          "11. 07:45"])

    def test_friday_with_data_up_to_thursday(self):
        # Friday's hour values in the hour of 07 are refined by 04.12. 07:49 -> all 07:49 -> start 07:19 (before 06:30)
        p = field_model(D(2026, 12, 10)).plan(4)
        self.assertAlmostEqual(p.departure_preclim, hm(7, 49))
        self.assertEqual(p.departure_hour, 7.0)                  # the charging plan keeps its median of the Fridays

    def test_friday_and_monday_with_today(self):
        m = field_model(D(2026, 12, 11))
        # Friday: the hour of 07 refined by the earliest pull of that hour, 11.12. 07:45; Monday by 07.12. 07:48
        self.assertAlmostEqual(m.plan(4).departure_preclim, hm(7, 45))
        self.assertAlmostEqual(m.plan(0).departure_preclim, hm(7, 48))
        self.assertAlmostEqual(m.plan(2).departure_preclim, hm(7, 51))   # Wednesday by 02.12. 07:51
        self.assertAlmostEqual(m.plan(3).departure_preclim, hm(7, 30))   # Thursday by 03.12. 07:30, 10.12. 11:48 widens

    def test_tuesday_refined_by_its_pull_of_0640(self):
        # the pull of Tue 01.12. 06:40 (on the car's Home Assistant before the recorder window) refines the Tuesdays of
        # the hour of 06 (03.11., 10.11., 24.11., 01.12.); 17.11. 10:xx and 08.12. 15:35 stay -> earliest 06:40, start 06:10
        for until in (D(2026, 12, 10), D(2026, 12, 11)):
            with self.subTest(until=until):
                p = field_model(until, extra=[datetime(2026, 12, 1, 6, 40, 24, tzinfo=TZ)]).plan(1)
                self.assertAlmostEqual(p.departure_preclim, hm(6, 40))
                self.assertEqual(p.departure_early, 6.0)

    def test_borrowed_minutes_never_after_the_weekdays_own_hour(self):
        # without the pull of 01.12. (the recorder no longer has it): Tuesdays leave in the hour of 06 (hour values, one
        # minute value 08.12. 15:35); the minutes of the workdays would start after the car left, Tuesday keeps 06:00
        self.assertEqual(field_model(D(2026, 12, 11)).plan(1).departure_preclim, 6.0)

    def test_weekend_keeps_its_own(self):
        m = field_model(D(2026, 12, 11))
        self.assertEqual(m.plan(5).departure_preclim, 12.0)       # no minute values on Saturdays: the median hour (was the earliest, 10:00)



# the recorder on the car's Home Assistant 11.12.2026 (14 days asked, about ten kept): the oldest row is the pull of
# Tue 01.12. 06:40:24 with nothing before it (purged), then the rest as above
FIELD_PLUG_OLDEST = [('12-01 06:40:24', 'off')] + FIELD_PLUG[1:]


class BackfillTest(unittest.TestCase):
    def seq(self, rows):
        return [(datetime(2026, int(t[:2]), int(t[3:5]), int(t[6:8]), int(t[9:11]), int(t[12:14]), tzinfo=TZ), st) for t, st in rows]

    def test_window_is_two_weeks(self):
        self.assertEqual(BACKFILL_DAYS, 14)

    def test_oldest_row_off_is_a_candidate(self):
        seq = self.seq(FIELD_PLUG_OLDEST)
        got = backfill_pulls(seq, datetime(2026, 11, 27, 9, 41, tzinfo=TZ))
        self.assertEqual(got[0], datetime(2026, 12, 1, 6, 40, 24, tzinfo=TZ))
        self.assertEqual(got[1:], strict_pulls(seq))

    def test_start_state_of_the_window_is_no_pull(self):
        # the recorder gives the state at the start of the window with the start as its time: not a change
        start = datetime(2026, 12, 1, 9, 55, 12, tzinfo=TZ)
        self.assertNotIn(start, backfill_pulls(self.seq(FIELD_PLUG), start))

    def test_oldest_row_on_or_unknown_is_nothing(self):
        for st in ("on", "unavailable"):
            got = backfill_pulls(self.seq([('12-01 06:40:24', st), ('12-01 07:00:00', 'off')]), datetime(2026, 11, 27, tzinfo=TZ))
            self.assertEqual(got, [datetime(2026, 12, 1, 7, 0, tzinfo=TZ)] if st == "on" else [])

    def test_tuesday_from_the_oldest_row(self):
        # the candidate fits the first trip (odometer rose in the hour of 06): Tuesdays of the hour of 06 become 06:40
        for until in (D(2026, 12, 10), D(2026, 12, 11)):
            with self.subTest(until=until):
                p = field_model(until, plug=FIELD_PLUG_OLDEST).plan(1)
                self.assertAlmostEqual(p.departure_preclim, hm(6, 40))
                self.assertAlmostEqual(p.departure_typical, hm(6, 40))
                self.assertEqual(p.departure_early, 6.0)            # the charging plan unchanged

    def test_a_candidate_that_does_not_fit_is_dropped(self):
        # an "off" long before the first trip (the car stood unplugged): no departure, the hour stays
        rows = [('12-01 03:10:00', 'off')] + FIELD_PLUG[1:]
        self.assertEqual(field_model(D(2026, 12, 10), plug=rows).plan(1).departure_preclim, 6.0)


class DisplaySameAsPreclimTest(unittest.TestCase):
    """Field 11.12.2026: Thursday 03.12. was a trip from the calendar (left out of the learning), so Thursday has one minute
    value of its own (10.12. 11:48): pre-climatising took the workdays (07:45), the display the Thursday median (07:00).
    Both now show the same time."""

    def test_thursday_display_follows_preclim(self):
        for until in (D(2026, 12, 10), D(2026, 12, 11)):
            with self.subTest(until=until):
                p = field_model(until, plug=FIELD_PLUG_OLDEST, skip={D(2026, 12, 3)}).plan(3)
                self.assertIsNotNone(p.departure_preclim)
                self.assertEqual(p.departure_typical, p.departure_preclim)
                self.assertNotEqual(p.departure_typical, 7.0)

    def test_every_weekday_the_same(self):
        m = field_model(D(2026, 12, 11), plug=FIELD_PLUG_OLDEST)
        for wd in range(7):
            p = m.plan(wd)
            self.assertEqual(p.departure_typical, p.departure_preclim, wd)


if __name__ == "__main__":
    unittest.main()
