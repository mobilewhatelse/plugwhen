"""Tests for the learned house-specific numbers."""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from calibrate import (CAPACITY_DAYS, CAPACITY_MAX, MIN_ENERGY_SHARE, SMOOTH_STEP, SolarAccuracy, base_load_from_hourly,  # noqa: E402
                       capacity_factor, charge_sessions, effective_efficiency, efficiency_from_records, efficiency_view,
                       learn_efficiency, quarter_add_from_5min, smooth_efficiency)
from learning import DayRecord  # noqa: E402

TZ = timezone(timedelta(hours=1))
T0 = datetime(2027, 1, 4, 0, 0, tzinfo=TZ)


class QuarterAddTest(unittest.TestCase):
    def test_flat_load_has_no_add(self):
        series = [(T0 + timedelta(minutes=5 * i), 0.5) for i in range(12 * 60)]
        self.assertEqual(quarter_add_from_5min(series), 0.0)

    def test_a_spike_in_one_quarter_shows_up(self):
        series = []
        for h in range(60):
            for i in range(12):
                kw = 0.5 + (2.4 if i < 3 else 0.0)          # the first quarter of every hour is 2.4 kW above the rest
                series.append((T0 + timedelta(hours=h, minutes=5 * i), kw))
        add = quarter_add_from_5min(series)
        self.assertAlmostEqual(add, 2.4 - 0.6, places=1)   # quarter 2.9 minus hour mean 1.1
        series_none = [(t, None) for t, _ in series]
        self.assertIsNone(quarter_add_from_5min(series_none))

    def test_too_few_hours(self):
        series = [(T0 + timedelta(minutes=5 * i), 1.0) for i in range(12 * 10)]
        self.assertIsNone(quarter_add_from_5min(series))


class BaseLoadTest(unittest.TestCase):
    def test_median_of_the_night_hours(self):
        hourly = {}
        for d in range(7):
            for h in range(24):
                hourly[T0 + timedelta(days=d, hours=h)] = 0.35 if h in (1, 2, 3, 4, 5) else 1.5
        self.assertEqual(base_load_from_hourly(hourly), 0.35)

    def test_too_few_days(self):
        hourly = {T0 + timedelta(hours=h): 0.3 for h in range(24)}
        self.assertIsNone(base_load_from_hourly(hourly))


class EfficiencyTest(unittest.TestCase):
    def test_median_ratio_on_home_only_days(self):
        recs = [DayRecord(date(2027, 1, 4) + timedelta(days=i), km=30.0, home_kwh=10.0, away_kwh=0.0, charged_kwh=8.9) for i in range(6)]
        recs.append(DayRecord(date(2027, 2, 1), km=30.0, home_kwh=10.0, charged_kwh=25.0))      # charged elsewhere too: ignored
        recs.append(DayRecord(date(2027, 2, 2), km=30.0, home_kwh=1.0, charged_kwh=0.9))        # too little: ignored
        self.assertEqual(efficiency_from_records(recs), 0.89)

    def test_too_few_days_or_no_data(self):
        self.assertIsNone(efficiency_from_records([DayRecord(date(2027, 1, 4), home_kwh=10.0, charged_kwh=9.0)]))
        self.assertIsNone(efficiency_from_records([DayRecord(date(2027, 1, 4), km=10.0)] * 10))


TODAY = date(2026, 11, 29)
CAP = 66.0
# the user's charges of 20.-27.11.2026 (Wallbox energy, state of charge from -> to), 66 kWh rated capacity
USER = [(date(2026, 11, 20), 25.7, 37, 84), (date(2026, 11, 21), 18.2, 64, 100), (date(2026, 11, 23), 17.5, 51, 83),
        (date(2026, 11, 24), 25.0, 48, 94), (date(2026, 11, 24), 12.9, 77, 100), (date(2026, 11, 25), 33.9, 30, 94),
        (date(2026, 11, 26), 22.1, 53, 94), (date(2026, 11, 27), 11.6, 67, 92)]


def user_records():
    return [DayRecord(d, km=30.0, home_kwh=kwh, charged_kwh=(b - a) / 100.0 * CAP) for d, kwh, a, b in USER]


def ratio_records(ratios, start=date(2026, 11, 1), home=20.0):
    return [DayRecord(start + timedelta(days=i), km=30.0, home_kwh=home, charged_kwh=home * r) for i, r in enumerate(ratios)]


class CapacityFactorTest(unittest.TestCase):
    """0.10.3: a ratio charged/wallbox above 1.02 that stays the same over many days is the effective capacity, not "elsewhere"."""

    def test_the_users_charges(self):
        recs = user_records()
        self.assertIsNone(efficiency_from_records(recs))             # the old learning finds nothing here (all above 1.02)
        f = capacity_factor(recs, TODAY)
        self.assertGreaterEqual(f, 1.2)
        self.assertLessEqual(f, 1.25)
        self.assertEqual(learn_efficiency(recs, None, TODAY), (f, "learned_capacity"))
        self.assertAlmostEqual(CAP / f / 100.0, 0.54, places=2)      # kWh from the wallbox per percentage point

    def test_old_behaviour_wins_with_enough_normal_days(self):
        recs = ratio_records([0.88] * 5 + [1.22] * 6)
        self.assertEqual(learn_efficiency(recs, None, TODAY), (0.88, "learned"))

    def test_some_normal_days_keep_it_unknown(self):
        recs = ratio_records([0.88] * 3 + [1.22] * 6)                # a quarter or more of the days normal: no capacity
        self.assertIsNone(capacity_factor(recs, TODAY))
        self.assertEqual(learn_efficiency(recs, None, TODAY), (None, None))
        self.assertIsNotNone(capacity_factor(ratio_records([0.88] + [1.22] * 6), TODAY))

    def test_too_few_days(self):
        self.assertIsNone(capacity_factor(ratio_records([1.22] * 4), TODAY))
        self.assertIsNone(capacity_factor([], TODAY))

    def test_large_spread(self):
        self.assertIsNone(capacity_factor(ratio_records([1.05, 1.15, 1.3, 1.45, 1.55, 1.1]), TODAY))

    def test_one_outlier(self):
        self.assertEqual(capacity_factor(ratio_records([1.2] * 6 + [1.5]), TODAY), 1.2)

    def test_upper_bound(self):
        self.assertIsNone(capacity_factor(ratio_records([1.8] * 8), TODAY))          # above 1.6: charged elsewhere, as before
        self.assertLessEqual(capacity_factor(ratio_records([1.58, 1.6, 1.59, 1.6, 1.6, 1.6]), TODAY), CAPACITY_MAX)

    def test_only_the_last_days_count(self):
        old = ratio_records([1.22] * 8, start=TODAY - timedelta(days=60))
        self.assertIsNone(capacity_factor(old, TODAY))
        self.assertIsNotNone(capacity_factor(ratio_records([1.22] * 8, start=TODAY - timedelta(days=CAPACITY_DAYS - 9)), TODAY))

    def test_small_days_and_missing_values_are_left_out(self):
        recs = ratio_records([1.22] * 4) + ratio_records([1.22] * 3, home=2.0) + [DayRecord(TODAY, km=3.0, home_kwh=10.0)]
        self.assertIsNone(capacity_factor(recs, TODAY))

    def test_steady_charges_win_over_normal_days(self):
        """Field 29.11.2026 after dcd7d82: small days of 0.82..0.92 (the hourly means of the state of charge lose part of a small
        rise) made the old learning say 0.907, the single charges are steady at about 1.2 (three energy counters agree): the
        charges win."""
        days = ratio_records([0.89, 0.91, 0.82, 0.92, 0.84, 0.92], home=6.0) + ratio_records([1.2] * 6, start=date(2026, 11, 10))
        self.assertIsNotNone(efficiency_from_records(days))
        f, kind = learn_efficiency(days, user_records(), TODAY)
        self.assertEqual(kind, "learned_capacity")
        self.assertEqual(f, capacity_factor(user_records(), TODAY))

    def test_the_users_hourly_statistics_29_11(self):
        """What charge_sessions gave on the user's statistics on 29.11.2026 (ratios of the last 30 days, one charge of 2.64
        that was partly elsewhere) next to the days the old learning used."""
        ratios = [1.268, 1.163, 2.636, 1.162, 1.199, 1.243, 1.174, 1.166, 1.205, 1.104, 1.213, 1.216, 1.187, 1.226, 1.226, 1.33]
        charges = ratio_records(ratios, start=date(2026, 11, 1))
        days = ratio_records([0.89, 1.019, 0.907, 0.824, 0.959, 0.92, 0.839, 0.921], start=date(2026, 10, 23), home=6.0)
        self.assertIsNotNone(efficiency_from_records(days))
        f, kind = learn_efficiency(days, charges, TODAY)
        self.assertEqual(kind, "learned_capacity")
        self.assertAlmostEqual(f, 1.205, places=3)
        self.assertAlmostEqual(CAP / f / 100.0, 0.548, places=3)

    def test_a_normal_car_stays_as_before(self):
        """A car with a normal efficiency: its single charges lie at 0.85..0.95, so the days decide as before."""
        days = ratio_records([0.9] * 6)
        charges = ratio_records([0.86, 0.9, 0.93, 0.88, 0.95, 0.91, 0.87, 0.9], start=date(2026, 11, 5))
        self.assertEqual(learn_efficiency(days, charges, TODAY), (0.9, "learned"))
        mixed = ratio_records([0.9, 0.92, 1.1, 1.12, 1.15, 1.1, 1.13, 0.88], start=date(2026, 11, 5))   # not steady above 1
        self.assertEqual(learn_efficiency(days, mixed, TODAY), (0.9, "learned"))
        self.assertEqual(learn_efficiency(days, [], TODAY), (0.9, "learned"))

    def test_sessions_come_first(self):
        days = ratio_records([0.9] * 2 + [1.6] * 2)                   # charges across midnight: the days look mixed
        self.assertEqual(learn_efficiency(days, user_records(), TODAY)[1], "learned_capacity")
        self.assertEqual(learn_efficiency(days, [], TODAY), (None, None))


class SmoothTest(unittest.TestCase):
    def test_rises_only_a_few_percent_per_run(self):
        x, runs = 0.89, 0
        while x < 1.219 and runs < 50:
            x = smooth_efficiency(x, 1.219, 0.89)
            runs += 1
        self.assertEqual(x, 1.219)
        self.assertGreater(runs, 5)
        self.assertAlmostEqual(smooth_efficiency(None, 1.219, 0.89), round(0.89 * (1 + SMOOTH_STEP), 3))

    def test_falls_at_once_and_none_is_none(self):
        self.assertEqual(smooth_efficiency(1.22, 0.95, 0.89), 0.95)       # more energy: at once
        self.assertIsNone(smooth_efficiency(1.22, None, 0.89))
        self.assertEqual(smooth_efficiency(0.93, 0.94, 0.89), 0.94)       # within the step: as learned


class EffectiveEfficiencyTest(unittest.TestCase):
    def test_learned_and_default(self):
        self.assertEqual(effective_efficiency(None, None, 0.89, "learned"), (0.89, "default"))
        self.assertEqual(effective_efficiency(0.92, "learned", 0.89, "config"), (0.92, "learned"))

    def test_capacity_needs_the_own_consumption(self):
        self.assertEqual(effective_efficiency(1.22, "learned_capacity", 0.89, "learned"), (1.22, "learned_capacity"))
        for src in ("curve", "rule"):
            self.assertEqual(effective_efficiency(1.22, "learned_capacity", 0.89, src)[1], "learned_capacity")
        for src in ("config", "rule_config", "fleet_model", "fleet_all", None):
            self.assertEqual(effective_efficiency(1.22, "learned_capacity", 0.89, src), (0.89, "default"), src)

    def test_never_below_60_percent_of_the_rated_energy(self):
        eff, kind = effective_efficiency(1.6, "learned_capacity", 0.89, "learned")
        self.assertAlmostEqual(eff, round(0.89 / MIN_ENERGY_SHARE, 3))
        self.assertGreaterEqual(CAP / eff, 0.6 * CAP / 0.89 - 1e-6)


class EfficiencyViewTest(unittest.TestCase):
    def test_learned_capacity(self):
        v = efficiency_view(1.219, "learned_capacity", 0.89, CAP, "de", learned=1.219)
        self.assertEqual(v["efficiency"], 0.89)                     # the loss is still the default: honest for the old cards
        self.assertFalse(v["efficiency_learned"])
        self.assertEqual(v["efficiency_kind"], "learned_capacity")
        self.assertEqual(v["energy_per_pct_kwh"], 0.541)
        self.assertEqual(v["energy_per_pct_rated_kwh"], 0.742)
        self.assertEqual(v["capacity_factor"], 1.219)
        self.assertEqual(v["capacity_effective_kwh"], 48.2)
        self.assertEqual(v["efficiency_note"],
                         "Plugwhen hat gelernt, dass dein Auto je Prozentpunkt etwa 0,54 kWh aus der Wallbox braucht "
                         "(statt 0,74 aus der Nennkapazität).")
        en = efficiency_view(1.219, "learned_capacity", 0.89, CAP, "en", learned=1.219)["efficiency_note"]
        self.assertIn("0.54 kWh", en)

    def test_learned_and_default(self):
        v = efficiency_view(0.92, "learned", 0.89, CAP, "de", learned=0.92)
        self.assertEqual((v["efficiency"], v["efficiency_learned"], v["efficiency_kind"]), (0.92, True, "learned"))
        self.assertIsNone(v["capacity_factor"])
        self.assertIsNone(v["efficiency_note"])
        d = efficiency_view(0.89, "default", 0.89, CAP, "de")
        self.assertEqual((d["efficiency"], d["efficiency_learned"], d["efficiency_kind"]), (0.89, False, "default"))
        self.assertEqual(d["energy_per_pct_kwh"], 0.742)

    def test_learned_but_waiting_for_the_consumption(self):
        v = efficiency_view(0.89, "default", 0.89, CAP, "de", learned=1.219, learned_kind="learned_capacity")
        self.assertEqual(v["efficiency_kind"], "default")
        self.assertEqual(v["capacity_factor"], 1.219)
        self.assertIn("Verbrauch", v["efficiency_note"])
        self.assertIn("du", v["efficiency_note"].split())


class ChargeSessionsTest(unittest.TestCase):
    """Per charge (hourly statistics) instead of per day: a charge across midnight is one sample, not two odd days."""

    @staticmethod
    def night(start_h=22, hours=4, kwh_h=4.0, soc0=40.0, per_kwh=1 / 0.54, t0=datetime(2026, 11, 24, 0, 0, tzinfo=TZ)):
        soc, wb = [], {}
        level = soc0
        for h in range(30):
            t = t0 + timedelta(hours=h)
            charging = start_h <= h < start_h + hours
            if charging:
                wb[t] = kwh_h
            else:
                wb[t] = 0.0
            mean = level + (kwh_h * per_kwh / 2 if charging else 0.0)   # the hourly mean lies in the middle of the rise
            soc.append((t, mean))
            if charging:
                level += kwh_h * per_kwh
        return soc, wb

    def test_one_charge_across_midnight(self):
        soc, wb = self.night()
        s = charge_sessions(soc, wb, CAP)
        self.assertEqual(len(s), 1)
        self.assertAlmostEqual(s[0].home_kwh, 16.0)
        self.assertAlmostEqual(s[0].charged_kwh / s[0].home_kwh, CAP / 100.0 / 0.54, places=2)
        self.assertEqual(s[0].day, date(2026, 11, 24))

    def test_small_charges_and_no_soc_are_left_out(self):
        soc, wb = self.night(hours=1)                               # 4 kWh: too little to say anything
        self.assertEqual(charge_sessions(soc, wb, CAP), [])
        soc, wb = self.night()
        self.assertEqual(charge_sessions([(t, None) for t, _ in soc], wb, CAP), [])
        self.assertEqual(charge_sessions(soc, wb, None), [])
        self.assertEqual(charge_sessions(soc, {}, CAP), [])

    def test_a_short_pause_stays_one_charge(self):
        soc, wb = self.night()
        wb[datetime(2026, 11, 24, 23, 0, tzinfo=TZ)] = 0.0         # the wallbox pauses an hour
        self.assertEqual(len(charge_sessions(soc, wb, CAP)), 1)


class SolarAccuracyTest(unittest.TestCase):
    def test_factor_from_pairs(self):
        s = SolarAccuracy()
        for i in range(6):
            d = date(2027, 3, 1) + timedelta(days=i)
            s.predict(d, 20.0)
            s.predict(d, 18.0)                                   # the last prediction before the day counts
            self.assertTrue(s.measured(d, 14.4))                 # 0.8 of the prediction
        self.assertEqual(s.factor(), 0.8)
        self.assertEqual(s.summary()["days"], 6)

    def test_too_few_days_and_restore(self):
        s = SolarAccuracy()
        s.predict(date(2027, 3, 1), 10.0)
        self.assertFalse(s.measured(date(2027, 3, 2), 5.0))      # no prediction for that day
        self.assertIsNone(s.factor())
        again = SolarAccuracy(s.to_dict())
        self.assertEqual(again.pending, {"2027-03-01": 10.0})
        SolarAccuracy({"days": {"x": "kaputt"}, "pending": "nein"})   # damaged data must not break the start

    def test_factor_is_clamped(self):
        s = SolarAccuracy()
        for i in range(5):
            d = date(2027, 3, 1) + timedelta(days=i)
            s.predict(d, 1.0)
            s.measured(d, 9.0)
        self.assertEqual(s.factor(), 1.5)


if __name__ == "__main__":
    unittest.main()
