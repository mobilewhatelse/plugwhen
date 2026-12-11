"""The learned departure to the minute (0.11.0): the minute the plug was pulled instead of the full hour of the odometer.

Field 11.12.2026: the hourly odometer statistics gave 07:00 for a Friday, the car really left at about 07:46; pre-climatising
started at 06:30, 45 minutes too early. Rule:

* a day on which the plug was pulled shortly before the first trip: the minute of that pull counts,
* a day without such a pull (the car was not plugged in that morning): the hour of the odometer as before,
* pre-climatising: of the last (up to) 5 departures of the weekday the median, or the earliest one if they differ by more
  than 15 minutes; a weekday with fewer than 3 departures takes those of Monday to Friday; with at least 3 minute values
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
from plugs import Pulls, strict_pulls  # noqa: E402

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

    def test_varying_weekday_takes_the_earliest(self):
        m = self.model(weekday_days(0, [hm(7, 45), hm(7, 20), hm(7, 48), hm(7, 50), hm(7, 47)]))   # spread 30 min
        self.assertAlmostEqual(m.plan(0).departure_preclim, hm(7, 20))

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
            [(hm(7, 45), True), (7.0, False), (hm(7, 50), True), (7.0, False), (hm(7, 48), True)])]
        self.assertAlmostEqual(self.model(recs).plan(0).departure_preclim, hm(7, 48))   # 07:45 07:50 07:48: median

    def test_hour_values_count_with_fewer_minute_values(self):
        recs = [DayRecord(MON + timedelta(weeks=i), km=30.0, first_move_hour=h, plug_pull=e) for i, (h, e) in enumerate(
            [(hm(7, 45), True), (7.0, False), (hm(7, 50), True), (7.0, False)])]
        self.assertAlmostEqual(self.model(recs).plan(0).departure_preclim, 7.0)          # two minute values: all, earliest

    def test_kept_over_a_restart(self):
        m = self.model(weekday_days(0, [hm(7, 46), hm(7, 49), hm(7, 51)]))
        self.assertAlmostEqual(MobilityModel.from_dict(m.to_dict()).plan(0).departure_preclim, hm(7, 49))


class FieldDecember2026Test(unittest.TestCase):
    """The plan for Friday 11.12.2026 with the data up to Thursday 10.12.2026.

    Friday has one departure of its own (04.12. 07:49), fewer than 3: Monday to Friday counts. It has six minute values
    from a plug pull (Tue 01. 06:40, Wed 02. 07:51, Thu 03. 07:31, Fri 04. 07:49, Mon 07. 07:48, Thu 10. 11:48), at least
    3: only these count, the hour values of Tue 08. and Wed 09. (07:00, not plugged in) are left out. The last five:
    07:51 07:31 07:49 07:48 11:48, spread > 15 min: the earliest, 07:31 -> pre-climatising 30 min before = 07:01 (was 06:30).
    The late Thursday is not treated apart: it only widens the spread (the minimum stays 07:31).

    Known limitation (not blocked): a departure entity set to the wallbox's departure time that Plugwhen writes itself is
    read back as the departure, as before; the plug pulls never read it."""

    def model(self, recs):
        m = MobilityModel()
        for r in recs:
            m.add_day(r)
        return m

    def test_friday_plan(self):
        p = self.model(records()).plan(4)
        self.assertAlmostEqual(p.departure_preclim, hm(7, 31))           # start 07:01, not 06:30
        self.assertIsNone(p.departure_hour)    # one Friday of its own is too little for the charging plan (as before)

    def test_the_minute_values_are_marked(self):
        by = {r.day: r.plug_pull for r in records()}
        self.assertTrue(by[D(2026, 12, 3)])
        self.assertFalse(by[D(2026, 12, 8)])     # not plugged in: hour value
        self.assertFalse(by[D(2026, 12, 5)])     # parked

    def test_kept_over_a_restart(self):
        m = self.model(records())
        self.assertAlmostEqual(MobilityModel.from_dict(m.to_dict()).plan(4).departure_preclim, hm(7, 31))

    def test_friday_plan_with_the_two_mornings_plugged_in(self):
        pulls = dict(PULLS)
        pulls[D(2026, 12, 8)] = [hm(7, 48)]
        pulls[D(2026, 12, 9)] = [hm(7, 50)]
        recs = records_from_hourly(odometer(D(2026, 11, 30), D(2026, 12, 10), TRIPS),
                                   plug_pulls={d: v for d, v in pulls.items() if d <= D(2026, 12, 10)})
        recs = [r for r in recs if r.day != D(2026, 12, 10)]   # without the late Thursday
        p = self.model(recs).plan(4)
        # Mon-Fri by date: Tue 01. 06:40, Wed 02. 07:51, Thu 03. 07:31, Fri 04. 07:49, Mon 07. 07:48, Tue 08. 07:48, Wed 09. 07:50
        # -> the last five are 07:31 07:49 07:48 07:48 07:50, spread 19 min > 15 -> the earliest 07:31 (start 07:01)
        self.assertAlmostEqual(p.departure_preclim, hm(7, 31))
        recs = [r for r in recs if r.day != D(2026, 12, 3)]    # and without Thursday 03.: 07:51 07:49 07:48 07:48 07:50
        self.assertAlmostEqual(self.model(recs).plan(4).departure_preclim, hm(7, 49))   # steady: median 07:49, start 07:19

    def test_old_hour_values_gave_0700(self):
        recs = records_from_hourly(odometer(D(2026, 11, 30), D(2026, 12, 10), TRIPS))
        self.assertTrue(all(r.first_move_hour == int(r.first_move_hour) for r in recs if r.first_move_hour is not None))
        self.assertEqual(self.model(recs).plan(4).departure_preclim, 7.0)


if __name__ == "__main__":
    unittest.main()
