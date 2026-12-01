"""Tests for the look-ahead: pre-charging with the sun."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from horizon import Trip, away_hours, horizon_plan  # noqa: E402

TZ = timezone(timedelta(hours=1))
SAT = datetime(2027, 1, 9, 9, 0, tzinfo=TZ)           # Saturday 09:00


def at(day, h, m=0):
    return SAT.replace(hour=0, minute=0) + timedelta(days=day, hours=h, minutes=m)


def week():
    # Sat 13:00, Sun 13:00, Mon 08:00, Tue 07:00, Wed 07:00; range to have 100 km (20 kWh at 0.2 kWh/km)
    return [Trip(at(0, 13), 22, 100), Trip(at(1, 13), 10, 100), Trip(at(2, 8), 78, 100), Trip(at(3, 7), 41, 100), Trip(at(4, 7), 67, 100)]


def sun(days=(0, 1), kw=4.0, hours=range(10, 13)):
    return {at(d, h) + timedelta(minutes=m): kw for d in days for h in hours for m in (0, 15, 30, 45)}


def plan(**kw):
    args = dict(now=SAT, soc_kwh=30.0, capacity_kwh=60.0, consumption=0.2, trips=week(), sun_kw=sun(), max_kw=11.0)
    args.update(kw)
    return horizon_plan(**args)


class WeakSunTest(unittest.TestCase):
    def test_sun_below_one_kw_is_not_counted_and_never_a_pre_charge_without_window(self):
        r = plan(sun_kw=sun(kw=0.5))
        self.assertEqual(r["precharge"], [])
        self.assertEqual(r["saved_grid_kwh"], 0.0)
        for p in plan()["precharge"]:
            self.assertIsNotNone(p["sun_from"])
            self.assertIsNotNone(p["sun_to"])


class HorizonTest(unittest.TestCase):
    def test_deficits_come_in_order(self):
        r = plan(sun_kw=None)
        by = {d["departure"]: d for d in r["days"]}
        self.assertEqual(by[at(0, 13).isoformat()]["need_kwh"], 0.0)                 # 30 kWh, 20 needed
        self.assertEqual(by[at(2, 8).isoformat()]["need_kwh"], 0.0)
        self.assertAlmostEqual(by[at(3, 7).isoformat()]["need_kwh"], (20 - (30 - 4.4 - 2.0 - 15.6)) / 0.9, places=1)     # Tuesday
        self.assertGreater(by[at(4, 7).isoformat()]["need_kwh"], 0)                  # and Wednesday

    def test_the_sunny_weekend_replaces_the_grid_nights_of_tuesday_and_wednesday(self):
        r = plan()
        self.assertGreater(r["grid_without_precharge_kwh"], 20)
        self.assertLess(r["grid_with_precharge_kwh"], 1.0)
        self.assertAlmostEqual(r["saved_grid_kwh"], r["grid_without_precharge_kwh"] - r["grid_with_precharge_kwh"], places=1)
        self.assertGreaterEqual(len(r["precharge"]), 2)
        for p in r["precharge"]:
            self.assertLess(p["window_end"], at(2, 0).isoformat())                  # charged at the weekend
            self.assertGreater(p["for_departure"], p["window_end"])
        total = sum(p["kwh"] for p in r["precharge"])
        self.assertAlmostEqual(total, r["saved_grid_kwh"], places=1)

    def test_without_sun_nothing_is_pre_charged(self):
        for s in (None, {}):
            r = plan(sun_kw=s)
            self.assertEqual(r["precharge"], [])
            self.assertEqual(r["saved_grid_kwh"], 0.0)
            self.assertEqual(r["grid_with_precharge_kwh"], r["grid_without_precharge_kwh"])
            self.assertFalse(r["sun_used"])
            self.assertEqual(r["status"], "ok")

    def test_the_battery_cap_limits_the_pre_charging(self):
        loose = plan()
        tight = plan(cap_share=0.55)                                                # 33 kWh: 3 kWh above the 30 now
        self.assertLess(tight["saved_grid_kwh"], loose["saved_grid_kwh"])
        # Saturday may add 3 kWh to the battery, Sunday (25.6 kWh without it, 3 kWh from Saturday still in) 4.4 kWh: 7.4 kWh = 8.2 from the wallbox
        self.assertLessEqual(sum(p["kwh"] for p in tight["precharge"]), 8.3)
        self.assertGreaterEqual(sum(p["kwh"] for p in tight["precharge"]), 7.0)
        none = plan(cap_share=0.4)                                                  # 24 kWh: below the state of charge, no room
        self.assertEqual(none["precharge"], [])

    def test_sun_on_the_same_day_covers_that_days_deficit(self):
        trips = [Trip(at(0, 20), 20, 100)]
        r = plan(soc_kwh=10.0, trips=trips, sun_kw=sun(days=(0,), hours=range(10, 16)))
        d = r["days"][0]
        self.assertGreater(d["sun_direct_kwh"], 0)
        self.assertAlmostEqual(d["sun_direct_kwh"] + d["grid_kwh"], d["need_kwh"], places=1)
        self.assertEqual(r["precharge"], [])

    def test_latest_start_is_the_departure_minus_the_time_at_full_power(self):
        r = plan(sun_kw=None)
        by = {d["departure"]: d for d in r["days"]}
        tue = by[at(3, 7).isoformat()]
        expected = at(3, 7) - timedelta(hours=tue["need_kwh"] / 11.0)
        self.assertLess(abs((datetime.fromisoformat(tue["latest_start"]) - expected).total_seconds()), 120)       # need_kwh is rounded to 0.1 kWh
        self.assertIsNone(by[at(0, 13).isoformat()]["latest_start"])                  # nothing needed: no latest start

    def test_with_normal_behaviour_it_says_until_when_the_charge_lasts_and_the_first_charging_needed(self):
        r = plan(sun_kw=None)
        self.assertEqual(r["trips_looked_at"], 5)
        fn = r["first_need"]
        self.assertEqual(fn["departure"], at(3, 7).isoformat())                       # Tuesday is the first deficit
        self.assertEqual(r["lasts_until"], at(2, 8).isoformat())                      # the charge lasts until Monday morning's departure
        self.assertLess(fn["latest_start_pref"], fn["latest_start"]) if fn["latest_start_pref"] else None
        self.assertFalse(fn["covered_by_sun"])

    def test_the_sun_can_cover_the_first_need_but_it_is_still_the_first_need(self):
        r = plan(trips=[Trip(at(0, 20), 20, 100)], soc_kwh=10.0, sun_kw=sun(days=(0,), hours=range(10, 16)))
        self.assertTrue(r["first_need"]["covered_by_sun"])

    def test_no_need_within_the_whole_look_ahead(self):
        r = plan(soc_kwh=60.0, trips=week()[:3])
        self.assertIsNone(r["first_need"])
        self.assertEqual(r["lasts_until"], at(2, 8).isoformat())

    def test_a_look_ahead_of_two_weeks_works(self):
        trips = [Trip(at(d, 7), 40, 100) for d in range(2, 16)]
        r = plan(soc_kwh=45.0, trips=trips, sun_kw=None)
        self.assertEqual(r["trips_looked_at"], 14)
        self.assertIsNotNone(r["first_need"])
        self.assertEqual(r["status"], "ok")
    def test_nothing_needed(self):
        r = plan(soc_kwh=60.0, trips=week()[:2])
        self.assertEqual(r["status"], "no_need")
        self.assertEqual(r["precharge"], [])

    def test_unknown_state_of_charge_and_no_trips(self):
        self.assertEqual(plan(soc_kwh=None)["status"], "unknown_soc")
        self.assertEqual(plan(trips=[])["status"], "no_trips")
        self.assertEqual(plan(trips=[Trip(SAT - timedelta(hours=1), 20, 100)])["status"], "no_trips")     # in the past

    def test_windows_are_in_order_and_never_overlap(self):
        r = plan()
        starts = [d["window_start"] for d in r["days"]]
        deps = [d["departure"] for d in r["days"]]
        self.assertEqual(starts, sorted(starts))
        for a, b, dep in zip(starts[1:], starts, deps):
            self.assertGreaterEqual(a, dep if False else b)
        for i in range(1, len(starts)):
            self.assertGreaterEqual(starts[i], deps[i - 1])

    def test_the_time_away_follows_the_length_of_the_trip(self):
        self.assertEqual(away_hours(0), 3.0)
        self.assertAlmostEqual(away_hours(78), 9.5)
        self.assertEqual(away_hours(500), 10.0)

    def test_sun_spare_without_a_later_deficit_is_not_pre_charged(self):
        r = plan(trips=week()[:3])                                                  # no later deficit within the horizon
        self.assertEqual(r["precharge"], [])


if __name__ == "__main__":
    unittest.main()


class SunKnownTest(unittest.TestCase):
    """Departures whose window lies beyond the end of the solar forecast are marked: the sun is not known there yet."""

    def test_unknown_hours(self):
        from horizon import sun_unknown_hours
        until = at(1, 13)                                                          # forecast ends Sunday 13:00
        self.assertEqual(sun_unknown_hours(at(0, 9), at(1, 13), until), 0.0)       # inside the forecast
        self.assertEqual(sun_unknown_hours(at(1, 19, 30), at(2, 7), until), 0.0)   # night only (after 19:00): the sun does not matter
        self.assertEqual(sun_unknown_hours(at(2, 15), at(3, 12), until), 4 + 5)    # Mon 15-19 and Tue 7-12
        self.assertEqual(sun_unknown_hours(at(2, 15), at(3, 12), until, (8, 16)), 1 + 4)   # winter sun hours from the forecast
        self.assertEqual(sun_unknown_hours(at(0, 9), at(5, 7), None), 0.0)         # no forecast at all: nothing to mark

    def test_days_marked(self):
        # the daylight hours come from the forecast itself: sun 8-16 on Sat and Sun, the forecast ends Mon 0:00
        r = plan(sun_kw=sun(hours=range(8, 16)))
        self.assertEqual(r["sun_until"], at(2, 0).isoformat())
        known = [d["sun_known"] for d in r["days"]]
        self.assertEqual(known[:4], [True, True, True, True])                      # Sat 13, Sun 13, Mon 8, Tue 7 (Mon evening is dark)
        self.assertEqual(known[4:], [False])                                       # Wed 7: Tue 13:24-16:00 would have sun, beyond the forecast
        r = plan()                                                                 # sun only 10-13: no window with sun beyond the forecast
        self.assertTrue(all(d["sun_known"] for d in r["days"]))
        r = plan(sun_kw=None)
        self.assertIsNone(r["sun_until"])
        self.assertTrue(all(d["sun_known"] for d in r["days"]))

    def test_chart_shows_grey(self):
        from charts import GREY, chart_horizon
        svg = chart_horizon(plan(sun_kw=sun(hours=range(8, 16))), "de")
        self.assertIn(f"fill='{GREY}'/>", svg)
        self.assertIn("Prognose bis So 10.01.", svg)
        svg = chart_horizon(plan(sun_kw=None), "en")
        self.assertNotIn("Forecast until", svg)


class DisplayKeysTest(unittest.TestCase):
    """0.10.2: the dashboard views 'today' and 'week' read the trip and the state of charge of every row; only shown, the
    planning values stay as they were."""

    def test_rows_carry_the_trip_and_the_state_of_charge(self):
        r = plan(sun_kw=None)
        first = r["days"][0]
        self.assertEqual(first["km"], 22)
        self.assertIsNone(first["km_high"])
        self.assertEqual(first["soc_start_pct"], 50.0)            # 30 kWh of 60, enough for the 100 km (20 kWh)
        self.assertEqual(first["soc_after_pct"], 42.7)            # 22 km at 0.2 kWh/km used
        self.assertEqual(first["range_km"], 150)
        tue = {d["departure"]: d for d in r["days"]}[at(3, 7).isoformat()]
        self.assertEqual(tue["soc_start_pct"], 33.3)              # charged to the 100 km before Tuesday
        trips = week()
        trips[0] = Trip(trips[0].departure, 22, 100, 46)
        self.assertEqual(plan(sun_kw=None, trips=trips)["days"][0]["km_high"], 46)

    def test_the_planning_values_are_unchanged(self):
        keys = ("departure", "window_start", "need_kwh", "latest_start", "latest_start_pref", "sun_direct_kwh", "precharge_kwh",
                "grid_kwh", "sun_known")
        for d in plan()["days"]:
            self.assertEqual(set(d) - set(keys), {"km", "km_high", "soc_start_pct", "soc_after_pct", "range_km"})


class SeveralDaysTest(unittest.TestCase):
    """The look-ahead charges by the rule of the real plan (voraus.py): only below the need of a trip, then for several days at once."""

    SUN = datetime(2026, 11, 22, 20, 0, tzinfo=TZ)   # Sunday evening
    CAP, CONS, EFF = 66.0, 0.21, 0.91

    def trips(self):
        # Mon 58, Tue 42, Wed 50, Thu 42, Fri 29, Sat 34 km, Sunday at home; 80 km reserve and 32 km on a long day, two weeks
        kms = [58, 42, 50, 42, 29, 34, 0]
        out = []
        for i in range(14):
            km = kms[i % 7]
            if km:
                out.append(Trip(self.SUN.replace(hour=7) + timedelta(days=i + 1), km, km + 80 + 32, km + 32))
        return out

    def run_plan(self, days, cap=85.0, soc=51.0):
        return horizon_plan(self.SUN, soc / 100.0 * self.CAP, self.CAP, self.CONS, self.trips(), None, 11.0,
                            efficiency=self.EFF, days=days, cap_soc=cap)

    def charges(self, r):
        return [d for d in r["days"] if d["need_kwh"] >= 0.2]

    def test_three_days_charges_up_to_the_limit_tonight(self):
        r = self.run_plan(3)
        first = r["days"][0]
        self.assertAlmostEqual(first["need_kwh"], 24.7, delta=0.15)
        self.assertEqual(first["soc_start_pct"], 85.0)
        self.assertEqual(r["days"][1]["need_kwh"], 0.0)   # Tuesday: no charging, the battery still has enough
        self.assertEqual(r["days"][2]["need_kwh"], 0.0)

    def test_fewer_charges_a_week_than_day_by_day(self):
        every_day, three = self.charges(self.run_plan(None)), self.charges(self.run_plan(3))
        self.assertEqual(len(every_day), 12)               # a little every day
        self.assertLessEqual(len(three), 4)                # two weeks: about two charges a week
        self.assertGreater(min(d["need_kwh"] for d in three), 20.0)

    def test_one_day_is_as_before(self):
        self.assertEqual(self.run_plan(1)["days"], self.run_plan(None)["days"])

    def test_seven_days_never_above_the_limit(self):
        for cap in (70.0, 85.0):
            r = self.run_plan(7, cap=cap)
            self.assertTrue(all(d["soc_start_pct"] <= cap + 0.05 for d in r["days"]))
            self.assertEqual(max(d["soc_start_pct"] for d in r["days"]), cap)

    def test_charges_only_when_the_trip_needs_it(self):
        r = self.run_plan(3, soc=95.0)
        self.assertEqual(r["days"][0]["need_kwh"], 0.0)
        for d, nxt in zip(r["days"], r["days"][1:]):
            if nxt["need_kwh"] >= 0.2:   # a charge starts only when what is left is below the need of the trip
                self.assertLess(d["soc_after_pct"], (nxt["km"] + 80 + 32) * self.CONS / self.CAP * 100.0)

    def test_same_target_as_the_real_plan(self):
        import voraus
        trips = self.trips()
        must = trips[0].km_target * self.CONS / self.CAP * 100.0
        for days in (1, 3, 7):
            a = voraus.look_ahead(self.SUN, trips, trips[0].departure, 51.0, must, days=days, cap_soc=85.0, capacity_kwh=self.CAP,
                                  consumption=self.CONS, efficiency=self.EFF, filling=False, plugged=None)
            r = self.run_plan(days)
            self.assertAlmostEqual(r["days"][0]["soc_start_pct"], a.target_soc, delta=0.1)

    def test_with_sun_precharge_still_works(self):
        sunny = {self.SUN.replace(hour=0) + timedelta(days=d, hours=h, minutes=m): 6.0
                 for d in range(1, 8) for h in range(10, 14) for m in (0, 15, 30, 45)}
        r = horizon_plan(self.SUN, 0.51 * self.CAP, self.CAP, self.CONS, self.trips(), sunny, 11.0, efficiency=self.EFF, days=3, cap_soc=85.0)
        self.assertEqual(r["status"], "ok")
        self.assertGreaterEqual(r["saved_grid_kwh"], 0.0)
        self.assertTrue(all(d["soc_start_pct"] <= 85.05 for d in r["days"]))

    def sunny(self, days):
        return {self.SUN.replace(hour=0) + timedelta(days=d, hours=h, minutes=m): 6.0
                for d in days for h in range(12, 15) for m in (0, 15, 30, 45)}

    def test_sun_covers_part_of_the_charging(self):
        always = {(wd, h): 1.0 for wd in range(7) for h in range(24)}   # 0.11.0: the sun counts only with a learned habit
        r = horizon_plan(self.SUN, 0.51 * self.CAP, self.CAP, self.CONS, self.trips(), self.sunny(range(1, 7)), 11.0,
                         efficiency=self.EFF, days=3, cap_soc=85.0, plug_share=always)
        days = r["days"]
        # Tue and Wed: the sun the real plan leaves to the sun charges at home, source sun, no grid, no "latest start"
        for d in days[1:3]:
            self.assertGreater(d["sun_direct_kwh"], 0.2)
            self.assertEqual(d["grid_kwh"], 0.0)
            self.assertIsNone(d["latest_start"])
        # Thu: the sun covers part, the grid the rest (chip "Sonne x · Netz y")
        self.assertGreater(days[3]["sun_direct_kwh"], 0.2)
        self.assertGreater(days[3]["grid_kwh"], 0.2)
        self.assertAlmostEqual(days[3]["need_kwh"], days[3]["sun_direct_kwh"] + days[3]["precharge_kwh"] + days[3]["grid_kwh"], delta=0.15)
        # less from the grid than without the sun, never above the limit, the first needed charge is still Monday's
        dull = self.run_plan(3)
        self.assertLess(sum(d["grid_kwh"] for d in days[:6]), sum(d["grid_kwh"] for d in dull["days"][:6]))
        self.assertTrue(all(d["soc_start_pct"] <= 85.05 for d in days))
        self.assertEqual(r["first_need"]["departure"], days[0]["departure"])

    def test_no_forecast_no_sun(self):
        dull = self.run_plan(3)
        r = horizon_plan(self.SUN, 0.51 * self.CAP, self.CAP, self.CONS, self.trips(), {}, 11.0, efficiency=self.EFF, days=3, cap_soc=85.0)
        self.assertEqual(r["days"], dull["days"])
        # a forecast of two days only: from Wednesday on nothing is said about the sun
        short = horizon_plan(self.SUN, 0.51 * self.CAP, self.CAP, self.CONS, self.trips(), self.sunny((1, 2)), 11.0,
                             efficiency=self.EFF, days=3, cap_soc=85.0)
        for d in short["days"][3:]:
            self.assertEqual(d["sun_direct_kwh"], 0.0)
        self.assertTrue(all(not d["sun_known"] for d in short["days"][4:6]))   # windows with daylight beyond the forecast
