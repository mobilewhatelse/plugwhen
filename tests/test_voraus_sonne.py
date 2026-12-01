"""Sonnenausbau 1, B and C (docs: KONZEPT_SONNENAUSBAU, decisions of the user 01.12.2026).

B - the sun counts only when the car can use it: at home AND usually plugged in (learned plug-in times). Without a learned habit
    (fewer than plugs.SHARE_MIN_DAYS = 14 days recorded) no sun is counted at all (`sun_basis` "none") - careful until enough is
    learned.
C - filling from the grid with only one trip ahead: with "several days" above 1 and the battery below must (a charge from the grid
    starts anyway) the fill goes up to the limit for several days (`cap_soc`); the sun until the departure is the plan's (review
    01.12.2026, fund 6: not taken off the target as well). Must stays
    a must; no trip, no fill; the fill ends as in `decide` (DONE_MARGIN, unplugged), HOLD_BAND keeps a running target.
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import voraus as vo  # noqa: E402
from horizon import Trip  # noqa: E402

TZ = timezone(timedelta(hours=1))
MON_7 = datetime(2026, 11, 16, 7, 0, tzinfo=TZ)
MON_EVENING = datetime(2026, 11, 16, 19, 0, tzinfo=TZ)
TUE_7 = datetime(2026, 11, 17, 7, 0, tzinfo=TZ)
CAP, CONS, EFF = 66.0, 0.21, 0.9
ALWAYS = {(wd, h): 1.0 for wd in range(7) for h in range(24)}     # a habit: plugged in whenever at home


def soc_for(km: float) -> float:
    return km * CONS / CAP * 100.0


def per_kwh() -> float:
    return EFF / CAP * 100.0


def sun(day0: datetime, kw: float, hours=range(10, 16), days=(0,)) -> dict:
    d = day0.replace(hour=0, minute=0)
    return {d + timedelta(days=k, hours=h, minutes=m): kw for k in days for h in hours for m in (0, 15, 30, 45)}


def ahead(trips, soc, must, now=MON_EVENING, first=TUE_7, days=3, cap=80.0, filling=False, plugged=True, sun_kw=None, held=None,
          share=None):
    return vo.look_ahead(now, trips, first, soc, must, days=days, cap_soc=cap, capacity_kwh=CAP, consumption=CONS,
                         efficiency=EFF, filling=filling, plugged=plugged, sun_kw=sun_kw, max_kw=11.0, held_soc=held,
                         plug_share=share)


def home_early() -> list[Trip]:
    """Tuesday a short trip (home at 10:00 or so), then two normal days: the Tuesday sun lies in the first home window."""
    return [Trip(TUE_7, 10.0, 160.0, 12.0), Trip(TUE_7 + timedelta(days=1), 40.0, 150.0, 50.0),
            Trip(TUE_7 + timedelta(days=2), 40.0, 150.0, 50.0)]


class SunOnlyWhenUsableTests(unittest.TestCase):
    """B"""

    def test_without_a_learned_habit_no_sun_counts(self):
        s = sun(TUE_7, 5.0, range(11, 17))
        no_sun = ahead(home_early(), 30.0, soc_for(160))
        a = ahead(home_early(), 30.0, soc_for(160), sun_kw=s)              # plug_share None: nothing learned yet
        self.assertEqual(a.sun_kwh, 0.0)
        self.assertEqual(a.sun_basis, "none")
        self.assertEqual(a.target_soc, no_sun.target_soc)                   # planned as if there were no sun
        self.assertEqual(vo.sun_windows_kwh(MON_EVENING, home_early(), s, 11.0, None), [0.0, 0.0])

    def test_with_a_habit_as_before(self):
        s = sun(TUE_7, 5.0, range(11, 17))
        no_sun = ahead(home_early(), 30.0, soc_for(160), share=ALWAYS)
        a = ahead(home_early(), 30.0, soc_for(160), sun_kw=s, share=ALWAYS)
        windows = vo.sun_windows_kwh(MON_EVENING, home_early(), s, 11.0, ALWAYS)
        self.assertGreater(windows[0], 20.0)                               # six hours at 5 kW, at home from about ten
        self.assertEqual(a.sun_basis, "plug_times")
        self.assertAlmostEqual(a.sun_kwh, round(sum(windows) * vo.SUN_TRUST, 1), delta=0.05)
        self.assertLess(a.target_soc, no_sun.target_soc)
        self.assertGreaterEqual(a.target_soc, round(soc_for(160), 1))

    def test_the_car_away_gets_no_sun(self):
        # Tuesday 07:00 a trip of 48 km: away 3 h + 4 h = until 14:00; the sun shines from 08:00 to 13:00 - nobody is at home
        trips = [Trip(TUE_7 + timedelta(days=i), 48.0, 160.0, 60.0) for i in range(3)]
        a = ahead(trips, 30.0, soc_for(160), sun_kw=sun(TUE_7, 6.0, range(8, 13)), share=ALWAYS)
        self.assertEqual(a.sun_kwh, 0.0)

    def test_at_home_but_not_plugged_in_gets_no_sun(self):
        never = {k: 0.0 for k in ALWAYS}
        a = ahead(home_early(), 30.0, soc_for(160), sun_kw=sun(TUE_7, 5.0, range(11, 17)), share=never)
        self.assertEqual((a.sun_kwh, a.sun_basis), (0.0, "plug_times"))

    def test_without_a_forecast_no_basis(self):
        self.assertIsNone(ahead(home_early(), 30.0, soc_for(160)).sun_basis)
        self.assertIsNone(ahead(home_early(), 30.0, soc_for(160), share=ALWAYS).sun_basis)


class OneTripFillTests(unittest.TestCase):
    """C"""

    def setUp(self):
        self.trip = [Trip(TUE_7, 48.0, 160.0, 60.0)]          # the only trip in the next three days
        self.must = soc_for(160)                               # 50.9 %

    def test_below_must_one_trip_fills_to_the_limit(self):
        a = ahead(self.trip, 30.0, self.must)
        self.assertEqual((a.target_soc, a.filling, a.trips), (80.0, True, 1))
        self.assertEqual(a.comfort_soc, 80.0)
        self.assertEqual(ahead(self.trip, 30.0, self.must, cap=70.0).target_soc, 70.0)

    def test_not_below_must_nothing_starts(self):
        # no charge from the grid anyway: nothing is filled (a car that is always plugged in must not top up every night)
        a = ahead(self.trip, 55.0, self.must)
        self.assertEqual((a.target_soc, a.filling), (round(self.must, 1), False))

    def test_one_day_or_no_trip_only_must(self):
        self.assertEqual(ahead(self.trip, 30.0, self.must, days=1).target_soc, round(self.must, 1))
        a = ahead([], 30.0, self.must)                         # no trip in the next days (e.g. the departure set by hand only)
        self.assertEqual((a.target_soc, a.filling, a.trips), (round(self.must, 1), False, 0))
        a = ahead(self.trip, 30.0, self.must, first=None)
        self.assertEqual((a.target_soc, a.filling), (round(self.must, 1), False))

    def test_the_sun_until_the_departure_is_not_taken_off_twice(self):
        # review 01.12.2026, fund 6: the plan to this very departure fills with that sun itself (available_kw). Taking it off the
        # target as well counted it twice: 80 % - 14 kWh x 1.5 %/kWh = 59 %, the plan covered that with sun, the car ended at ~60 %
        now = MON_7                                             # Monday morning, the trip is on Tuesday 07:00
        s = sun(now, 4.0, range(10, 15))                        # Monday 10 to 15 h at 4 kW: 20 kWh
        a = ahead(self.trip, 30.0, self.must, now=now, sun_kw=s, share=ALWAYS)
        self.assertEqual((a.target_soc, a.filling), (80.0, True))
        self.assertEqual(a.sun_kwh, 0.0)                        # the sun is the plan's business, as before the first of two trips
        self.assertEqual(a.sun_basis, "plug_times")

    def test_without_a_habit_the_sun_is_not_taken_off(self):
        now = MON_7
        a = ahead(self.trip, 30.0, self.must, now=now, sun_kw=sun(now, 4.0, range(10, 15)))
        self.assertEqual((a.target_soc, a.sun_kwh, a.sun_basis), (80.0, 0.0, "none"))

    def test_much_sun_the_limit_as_without(self):
        now = MON_7
        a = ahead(self.trip, 30.0, self.must, now=now, sun_kw=sun(now, 11.0, range(8, 17)), share=ALWAYS)
        self.assertEqual(a.target_soc, 80.0)
        self.assertGreaterEqual(a.target_soc, round(self.must, 1))

    def test_a_limit_below_must_must_wins(self):
        a = ahead([Trip(TUE_7, 300.0, 380.0, 320.0)], 30.0, 90.0)
        self.assertEqual(a.target_soc, 90.0)
        self.assertEqual(a.comfort_soc, 90.0)

    def test_the_fill_ends_near_the_limit_or_when_unplugged(self):
        a = ahead(self.trip, 60.0, self.must, filling=True)
        self.assertEqual((a.target_soc, a.filling), (80.0, True))
        self.assertFalse(ahead(self.trip, 80.0 - vo.DONE_MARGIN + 0.1, self.must, filling=True).filling)
        a = ahead(self.trip, 60.0, self.must, filling=True, plugged=False)
        self.assertEqual((a.target_soc, a.filling), (round(self.must, 1), False))

    def test_a_running_fill_keeps_its_target_in_the_band(self):
        a = ahead(self.trip, 60.0, self.must, filling=True, held=77.0)
        self.assertEqual(a.target_soc, 77.0)
        a = ahead(self.trip, 60.0, self.must, filling=True, held=70.0)     # more than HOLD_BAND away: the new target
        self.assertEqual(a.target_soc, 80.0)


class TwoTripsUnchangedTests(unittest.TestCase):
    def test_two_trips_fill_to_their_comfort_as_before(self):
        trips = [Trip(TUE_7, 48.0, 160.0, 60.0), Trip(TUE_7 + timedelta(days=1), 37.0, 146.0, 46.0)]
        a = ahead(trips, 30.0, soc_for(160))
        self.assertEqual(a.target_soc, round(soc_for(60 + 146), 1))       # not the limit: the two trips decide
        self.assertTrue(a.filling)

    def test_two_trips_sun_before_the_first_departure_stays_the_plans_business(self):
        trips = [Trip(TUE_7, 48.0, 160.0, 60.0), Trip(TUE_7 + timedelta(days=1), 37.0, 146.0, 46.0)]
        early = {MON_EVENING + timedelta(minutes=15 * k): 6.0 for k in range(8)}
        self.assertEqual(ahead(trips, 30.0, soc_for(160), sun_kw=early, share=ALWAYS).sun_kwh, 0.0)


class NeverBelowMustOneTripTests(unittest.TestCase):
    def test_random_one_trip(self):
        import random

        rnd = random.Random(112026)
        for _ in range(2000):
            trips = [Trip(TUE_7 + timedelta(hours=rnd.choice((0, 5, 13))), rnd.uniform(0, 250), rnd.uniform(50, 450),
                          rnd.choice((None, rnd.uniform(0, 300))))]
            must = rnd.uniform(20, 100)
            soc = rnd.choice((None, rnd.uniform(0, 100)))
            s = sun(MON_7, rnd.uniform(0, 12), range(8, 17), days=(0, 1)) if rnd.random() < 0.6 else None
            a = vo.look_ahead(rnd.choice((MON_7, MON_EVENING)), trips, trips[0].departure, soc, must, days=rnd.randint(1, 7),
                              cap_soc=rnd.uniform(50, 100), capacity_kwh=CAP, consumption=rnd.uniform(0.12, 0.3),
                              efficiency=rnd.uniform(0.7, 0.95), filling=rnd.random() < 0.5, plugged=rnd.choice((True, False, None)),
                              sun_kw=s, held_soc=rnd.choice((None, rnd.uniform(20, 100))), plug_share=rnd.choice((None, ALWAYS)))
            self.assertGreaterEqual(a.target_soc, round(must, 1) - 0.05)
            self.assertLessEqual(a.target_soc, 100.0)


if __name__ == "__main__":
    unittest.main()
