"""Tests for the charging plan."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from plan import charging_allowed, make_plan  # noqa: E402

TZ = timezone(timedelta(hours=1))
NOW = datetime(2027, 1, 12, 17, 5, tzinfo=TZ)
DEPART = datetime(2027, 1, 13, 7, 0, tzinfo=TZ)


def load(high_by_hour=None, default=0.5):
    out, t = [], NOW.replace(minute=0)
    while t < DEPART + timedelta(hours=1):
        high = (high_by_hour or {}).get(t.hour, default)
        out.append({"t": t, "typical": high / 2, "high": high, "n": 4})
        t += timedelta(minutes=15)
    return out


def plan(**kw):
    args = dict(now=NOW, departure=DEPART, need_kwh=24.0, max_kw=11.0, min_kw=1.4, load=load(), target_kw=9.5)
    args.update(kw)
    return make_plan(**args)


class PlanTest(unittest.TestCase):
    def test_charges_in_the_quietest_hours(self):
        quiet = {h: 0.3 for h in (2, 3, 4)}
        p = plan(load=load({**{h: 3.0 for h in range(17, 24)}, **{h: 3.0 for h in range(0, 8)}, **quiet}))
        self.assertEqual(p["status"], "planned")
        self.assertAlmostEqual(p["planned_kwh"], 24.0, places=1)
        quiet_kw = [kw for t, kw in p["quarters"].items() if t.hour in quiet]
        busy_kw = [kw for t, kw in p["quarters"].items() if t.hour not in quiet]
        self.assertGreater(min(quiet_kw), max(busy_kw))     # the quiet 02-05 get the most
        house = {t: (0.3 if t.hour in quiet else 3.0) for t in p["quarters"]}
        self.assertLess(max(kw + house[t] for t, kw in p["quarters"].items()), 5.0)   # not 8 kW in three hours
        self.assertLessEqual(p["ready_at"], DEPART)

    def test_never_exceeds_the_peak_target(self):
        p = plan(load=load(default=6.0), need_kwh=10.0)     # room = 9.5 - 6.0 = 3.5 kW
        self.assertTrue(all(kw <= 3.5 + 1e-9 for kw in p["quarters"].values()))
        self.assertAlmostEqual(p["planned_kwh"], 10.0, places=1)

    def test_infeasible_says_how_much_is_missing(self):
        p = plan(load=load(default=9.0), need_kwh=40.0)     # room 0.5 kW, below the minimum: no quarter qualifies
        self.assertEqual(p["status"], "infeasible")
        self.assertEqual(p["planned_kwh"], 0.0)
        self.assertEqual(p["shortfall_kwh"], 40.0)

    def test_not_needed_and_no_departure(self):
        self.assertEqual(plan(need_kwh=0.0)["status"], "not_needed")
        self.assertEqual(plan(departure=NOW - timedelta(minutes=5))["status"], "no_departure")

    def test_available_power_comes_first(self):
        avail = {datetime(2027, 1, 12, 23, 0, tzinfo=TZ) + timedelta(minutes=15 * i): 4.0 for i in range(8)}   # 23-01 h
        p = plan(available_kw=avail, need_kwh=6.0)
        self.assertAlmostEqual(p["available_kwh"], 6.0, places=1)
        self.assertEqual(p["grid_kwh"], 0.0)
        self.assertTrue(all(t in avail for t in p["quarters"]))

    def test_without_peak_target_the_rest_is_spread_not_bunched(self):
        p = plan(target_kw=None, load=load(default=1.0), need_kwh=24.0)   # 24 kWh over ~14 h
        self.assertAlmostEqual(p["planned_kwh"], 24.0, places=1)
        self.assertLess(max(p["quarters"].values()), 2.5)                # not 11 kW at the end
        self.assertGreater(len(p["quarters"]), 40)

    def test_spread_tops_up_to_one_level(self):
        busy = {h: 4.0 for h in (17, 18, 19, 20, 21)}                     # evening: the house uses a lot
        p = plan(target_kw=None, load=load(busy, default=0.5), need_kwh=24.0)
        totals = [kw + (4.0 if t.hour in busy else 0.5) for t, kw in p["quarters"].items()]
        self.assertLess(max(totals) - min(totals), 0.05)                 # house plus car: one level everywhere
        self.assertTrue(all(t.hour not in busy for t in p["quarters"]))

    def test_small_need_uses_few_late_quarters_at_least_the_minimum(self):
        p = plan(target_kw=None, load=load(default=1.0), need_kwh=5.5)
        self.assertTrue(all(kw >= 1.4 for kw in p["quarters"].values()))
        self.assertAlmostEqual(p["planned_kwh"], 5.5, places=1)
        self.assertEqual(p["ready_at"], DEPART)

    def test_sun_first_then_spread_at_night(self):
        avail = {datetime(2027, 1, 12, 18, 0, tzinfo=TZ) + timedelta(minutes=15 * i): 3.0 for i in range(4)}   # 18-19 h
        p = plan(available_kw=avail, target_kw=None, load=load(default=0.5), need_kwh=20.0)
        self.assertAlmostEqual(p["available_kwh"], 3.0, places=1)
        self.assertAlmostEqual(p["planned_kwh"], 20.0, places=1)
        night = [kw for t, kw in p["quarters"].items() if t not in avail]
        self.assertLess(max(night), 2.5)

    def test_grid_energy_is_planned_behind_the_sun_when_it_fits(self):
        """Review of 0.10: with sun at midday the grid part was also put into the morning before it. A battery filled from the
        grid in the morning has no room for a sun that turns out stronger than forecast."""
        now = datetime(2027, 6, 12, 8, 0, tzinfo=TZ)
        dep = now + timedelta(hours=23)                                   # tomorrow 07:00
        sun = {now + timedelta(hours=3, minutes=15 * k): 5.0 for k in range(12)}   # 11:00 to 14:00, 15 kWh
        quiet_morning = [{"t": now + timedelta(minutes=15 * k), "typical": 0.1, "high": 0.2 if k < 12 else 1.5, "n": 4}
                         for k in range(92)]                              # the house is quietest before the sun comes
        p = make_plan(now, dep, 30.0, 11.0, 1.4, available_kw=sun, pref_kw=4.0, load=quiet_morning)
        self.assertEqual(p["status"], "planned")
        self.assertAlmostEqual(p["available_kwh"], 15.0, places=1)
        grid = [t for t in p["quarters"] if t not in sun]
        self.assertGreater(min(grid), max(sun))                           # nothing from the grid before or during the sun
        self.assertLessEqual(max(p["quarters"][t] for t in grid), 4.05)   # and no higher power than the preferred one

    def test_when_it_does_not_fit_behind_the_sun_the_whole_time_is_used(self):
        now = datetime(2027, 6, 12, 8, 0, tzinfo=TZ)
        dep = now + timedelta(hours=7)                                    # 15:00, one hour after the sun
        sun = {now + timedelta(hours=3, minutes=15 * k): 5.0 for k in range(12)}
        p = make_plan(now, dep, 30.0, 11.0, 1.4, available_kw=sun, pref_kw=4.0)
        self.assertEqual(p["status"], "planned")
        self.assertAlmostEqual(p["planned_kwh"], 30.0, places=1)
        self.assertLess(min(t for t in p["quarters"] if t not in sun), min(sun))   # the morning is needed too

    def test_behind_the_sun_never_means_a_higher_power(self):
        now = datetime(2027, 6, 12, 8, 0, tzinfo=TZ)
        dep = now + timedelta(hours=8)                                    # two hours after the sun: 15 kWh would need 7.5 kW there
        sun = {now + timedelta(hours=3, minutes=15 * k): 5.0 for k in range(12)}
        p = make_plan(now, dep, 30.0, 11.0, 1.4, available_kw=sun, pref_kw=4.0)
        grid = [t for t in p["quarters"] if t not in sun]
        self.assertLess(max(p["quarters"][t] for t in grid), 6.0)         # spread over morning and afternoon instead
        self.assertLess(min(grid), min(sun))

    def test_behind_the_sun_only_if_everything_fits_there_when_the_sun_fails(self):
        """Review: the forecast promises 25 of the 30 kWh, the grid part of 5 kWh would fit into the two hours behind the sun.
        But if the sun fails, 30 kWh do not fit into two hours: then the quiet morning is used, as before."""
        now = datetime(2027, 6, 12, 8, 0, tzinfo=TZ)
        dep = now + timedelta(hours=8)                                    # 16:00, two hours behind the sun
        sun = {now + timedelta(hours=1, minutes=15 * k): 5.0 for k in range(20)}   # 09:00 to 14:00, 25 kWh
        quiet_morning = [{"t": now + timedelta(minutes=15 * k), "typical": 0.1, "high": 0.2 if k < 4 else 1.5, "n": 4}
                         for k in range(32)]
        p = make_plan(now, dep, 30.0, 11.0, 1.4, available_kw=sun, pref_kw=4.0, load=quiet_morning)
        self.assertEqual(p["status"], "planned")
        grid = [t for t in p["quarters"] if t not in sun]
        self.assertLess(min(grid), min(sun))                              # the morning: not everything is left to the end
        # with eight hours behind the sun everything would fit there even at the preferred 4 kW (32 kWh): then the grid part waits
        later = make_plan(now, dep + timedelta(hours=6), 30.0, 11.0, 1.4, available_kw=sun, pref_kw=4.0,
                          load=quiet_morning + [{"t": dep + timedelta(minutes=15 * k), "typical": 0.1, "high": 1.5, "n": 4} for k in range(24)])
        self.assertGreater(min(t for t in later["quarters"] if t not in sun), max(sun))

    def test_compact_charging_steps_down_to_the_preferred_power_not_to_the_minimum(self):
        """Independent review of 0.10: a need too small for the compact power fell straight to the wallbox minimum (4 kWh as
        eleven quarter hours at 1.45 kW, the worst efficiency) instead of the car's preferred power."""
        for need in (2.0, 4.0, 6.0):
            p = make_plan(NOW, DEPART, need, 11.0, 1.4, pref_kw=8.25, pref_kw2=4.0)
            self.assertEqual(p["status"], "planned")
            self.assertAlmostEqual(p["planned_kwh"], need, places=1)
            self.assertGreaterEqual(min(p["quarters"].values()), 3.9, need)
        big = make_plan(NOW, DEPART, 22.0, 11.0, 1.4, pref_kw=8.25, pref_kw2=4.0)
        self.assertGreaterEqual(min(big["quarters"].values()), 8.2)       # enough energy: compact
        tiny = make_plan(NOW, DEPART, 0.6, 11.0, 1.4, pref_kw=8.25, pref_kw2=4.0)
        self.assertEqual(tiny["status"], "planned")                       # less than a quarter hour at 4 kW: the minimum

    def test_early_charges_as_soon_as_plugged_in(self):
        """Independent review of 0.10: where peaks cost nothing the compact plan was a short window right before the departure.
        A car that charges slower than set (3.7 instead of 11 kW) would not have been ready. Early, it has the whole night."""
        late = make_plan(NOW, DEPART, 22.0, 11.0, 1.4, pref_kw=8.25, pref_kw2=4.0)
        early = make_plan(NOW, DEPART, 22.0, 11.0, 1.4, pref_kw=8.25, pref_kw2=4.0, early=True)
        self.assertEqual(early["status"], "planned")
        self.assertAlmostEqual(early["planned_kwh"], 22.0, places=1)
        self.assertEqual(min(early["quarters"]), NOW.replace(minute=0))   # the running quarter hour
        self.assertLess(early["ready_at"], NOW + timedelta(hours=4))
        self.assertGreater(min(late["quarters"]), NOW + timedelta(hours=8))   # as before: the later ones stay
        self.assertGreaterEqual(min(early["quarters"].values()), 8.2)

    def test_behind_the_sun_counts_on_the_preferred_power_not_on_the_wallbox(self):
        """Follow-up of the independent review: 30 kWh, sun 10 to 14, departure 18:00. Behind the sun 44 kWh fit at 11 kW - but a
        car that really takes 3.7 kW gets 15 kWh there. At the preferred 4 kW only 16 kWh fit: the grid part does not wait."""
        now = datetime(2027, 6, 12, 8, 0, tzinfo=TZ)
        sun = {now + timedelta(hours=2, minutes=15 * k): 3.0 for k in range(16)}   # 10:00 to 14:00, 12 kWh
        p = make_plan(now, now + timedelta(hours=10), 30.0, 11.0, 1.4, available_kw=sun, pref_kw=8.25, pref_kw2=4.0, early=True)
        self.assertEqual(p["status"], "planned")
        self.assertEqual(min(t for t in p["quarters"] if t not in sun), now)      # at once, the whole day is there for it

    def test_early_keeps_the_sun_first(self):
        now = datetime(2027, 6, 12, 8, 0, tzinfo=TZ)
        sun = {now + timedelta(hours=3, minutes=15 * k): 5.0 for k in range(12)}   # 11:00 to 14:00, 15 kWh
        p = make_plan(now, now + timedelta(hours=23), 30.0, 11.0, 1.4, available_kw=sun, pref_kw=8.25, pref_kw2=4.0, early=True)
        self.assertAlmostEqual(p["available_kwh"], 15.0, places=1)
        grid = [t for t in p["quarters"] if t not in sun]
        self.assertGreater(min(grid), max(sun))                           # behind the sun, and there as early as possible
        self.assertLess(max(grid), max(sun) + timedelta(hours=3))

    def test_without_sun_only_spread(self):
        p = plan(available_kw=None, target_kw=None, load=None, need_kwh=20.0)
        self.assertEqual(p["available_kwh"], 0.0)
        self.assertLess(max(p["quarters"].values()), 2.0)

    def test_no_load_forecast_at_all_still_plans(self):
        p = plan(load=None, target_kw=None, need_kwh=11.0)
        self.assertEqual(p["status"], "planned")
        self.assertAlmostEqual(p["planned_kwh"], 11.0, places=1)

    def test_running_quarter_counts_only_its_rest(self):
        p = plan(need_kwh=1.0, target_kw=None, load=load(default=0.0), now=datetime(2027, 1, 13, 6, 50, tzinfo=TZ))
        self.assertLessEqual(max(p["quarters"]), DEPART)

    def test_latest_start(self):
        p = plan(need_kwh=22.0)
        self.assertEqual(p["latest_start"], DEPART - timedelta(hours=2))

    def test_windows_merge_and_sum(self):
        p = plan(load=load(default=0.5), need_kwh=11.0, target_kw=None)
        self.assertAlmostEqual(sum(w["energy_kwh"] for w in p["windows"]), p["planned_kwh"], places=1)
        for a, b in zip(p["windows"], p["windows"][1:]):
            self.assertLess(a["end"], b["start"])

    def test_wallbox_minimum_is_respected(self):
        p = plan(need_kwh=0.2, target_kw=None, load=load(default=0.5))
        self.assertTrue(all(kw >= 1.4 for kw in p["quarters"].values()))

    def test_preferred_power_is_not_undercut_when_the_energy_fits(self):
        p = plan(target_kw=None, load=load(default=1.0), need_kwh=12.0, pref_kw=4.0)       # 12 kWh fit easily at 4 kW
        self.assertTrue(all(kw >= 4.0 - 1e-6 for kw in p["quarters"].values()), min(p["quarters"].values()))
        self.assertAlmostEqual(p["planned_kwh"], 12.0, places=1)
        self.assertEqual(p["spread_floor_kw"], 4.0)

    def test_preferred_power_gives_way_when_the_peak_target_leaves_less_room(self):
        # the house takes 7 kW all night, the target is 9.5 kW: only 2.5 kW are left for the car, below the preferred 4 kW
        p = plan(load=load(default=7.0), need_kwh=10.0, pref_kw=4.0)
        self.assertEqual(p["status"], "planned")
        self.assertAlmostEqual(p["planned_kwh"], 10.0, places=1)
        self.assertTrue(all(kw <= 2.5 + 1e-9 for kw in p["quarters"].values()))
        self.assertEqual(p["spread_floor_kw"], 1.4)

    def test_charging_allowed(self):
        p = plan(load=load(default=0.5), need_kwh=5.5, target_kw=None)
        planned = next(iter(p["quarters"]))
        self.assertTrue(charging_allowed(p, planned + timedelta(minutes=7)))
        self.assertFalse(charging_allowed(p, NOW))
        self.assertIsNone(charging_allowed(plan(need_kwh=0.0), NOW))


class QuarterKindTest(unittest.TestCase):
    """V1 (Sonnenausbau E-H): the kind of every planned quarter hour (sun or grid), not only the merged windows."""

    def sun_then_grid(self):
        now, dep = datetime(2027, 4, 15, 10, 0, tzinfo=TZ), datetime(2027, 4, 15, 13, 0, tzinfo=TZ)
        sun = {now + timedelta(minutes=15 * i): (6.0 if i < 8 else 0.0) for i in range(12)}   # 10:00-12:00 6 kW, then none
        return make_plan(now, dep, 16.0, 11.0, 1.4, available_kw=sun)   # 12 kWh sun + 4 kWh grid behind it

    def test_sun_and_grid_next_to_each_other_are_one_window_but_two_kinds(self):
        p = self.sun_then_grid()
        self.assertEqual(p["status"], "planned")
        self.assertEqual(len(p["windows"]), 1)                           # merged, as before
        kinds = [p["quarter_kinds"][t] for t in sorted(p["quarter_kinds"])]
        self.assertEqual(kinds, ["sun"] * 8 + ["grid"] * 4)
        self.assertEqual(set(p["quarter_kinds"]), set(p["quarters"]))
        noon = datetime(2027, 4, 15, 12, 0, tzinfo=TZ)
        self.assertAlmostEqual(p["quarter_sun_kw"][datetime(2027, 4, 15, 10, 0, tzinfo=TZ)], 6.0)
        self.assertAlmostEqual(p["quarter_sun_kw"][noon], 0.0)

    def test_a_little_grid_on_top_of_the_sun_is_still_sun(self):
        now, dep = datetime(2027, 4, 15, 10, 0, tzinfo=TZ), datetime(2027, 4, 15, 10, 30, tzinfo=TZ)
        p = make_plan(now, dep, 2.0, 11.0, 1.4, available_kw={now: 3.95, now + timedelta(minutes=15): 3.95})
        self.assertEqual(set(p["quarter_kinds"].values()), {"sun"})       # 4.0 kW planned, 3.95 kW sun: below 0.1 kW from the grid

    def test_no_plan_no_kinds(self):
        p = plan(need_kwh=0.0)
        self.assertEqual(p["quarter_kinds"], {})
        self.assertEqual(p["quarter_sun_kw"], {})

    def test_without_sun_every_quarter_is_grid(self):
        p = plan(need_kwh=8.0, target_kw=None)
        self.assertTrue(p["quarter_kinds"])
        self.assertEqual(set(p["quarter_kinds"].values()), {"grid"})


class GridFromTest(unittest.TestCase):
    """F 3 step 3 (Sonnenausbau E-H): quarter hours before `grid_from` take only the sun, the grid part comes after it."""

    NOW = datetime(2027, 1, 15, 18, 0, tzinfo=TZ)     # Friday evening
    DEP = datetime(2027, 1, 18, 7, 0, tzinfo=TZ)      # Monday 07:00
    GF = datetime(2027, 1, 18, 2, 40, 30, tzinfo=TZ)

    def sun(self):
        return {datetime(2027, 1, 16, 11, 0, tzinfo=TZ) + timedelta(minutes=15 * i): 2.0 for i in range(6)}   # Sat 3 kWh

    def test_before_grid_from_only_the_sun(self):
        for early in (False, True):
            p = make_plan(self.NOW, self.DEP, 18.3, 11.0, 1.4, available_kw=self.sun(), pref_kw=4.0, early=early, grid_from=self.GF)
            self.assertEqual(p["status"], "planned")
            self.assertAlmostEqual(p["planned_kwh"], 18.3, delta=0.1)
            before = {t: k for t, k in p["quarter_kinds"].items() if t < self.GF}
            self.assertEqual(set(before.values()), {"sun"}, early)
            self.assertEqual(len(before), 6)
            self.assertTrue(all(t >= self.GF for t, k in p["quarter_kinds"].items() if k == "grid"))
            self.assertEqual(p["grid_from"], self.GF)

    def test_also_with_a_load_forecast_and_a_peak_target(self):
        ld, t = [], self.NOW
        while t < self.DEP:
            ld.append({"t": t, "typical": 0.5, "high": 3.0 if t.hour == 6 else 0.6, "n": 4})   # Monday 06:00 busy
            t += timedelta(minutes=15)
        p = make_plan(self.NOW, self.DEP, 18.3, 11.0, 1.4, load=ld, target_kw=5.0, available_kw=self.sun(), pref_kw=4.0,
                      grid_from=self.GF)
        self.assertEqual(p["status"], "planned")
        self.assertTrue(all(t >= self.GF for t, k in p["quarter_kinds"].items() if k == "grid"))
        for t, kw in p["quarters"].items():   # never above the peak target, also not in the busy hour
            q = next(x for x in ld if x["t"] == t)
            self.assertLessEqual(q["high"] + kw - p["quarter_sun_kw"][t], 5.0 + 1e-6, t)

    def test_too_late_says_infeasible(self):
        late = self.DEP - timedelta(hours=1)
        p = make_plan(self.NOW, self.DEP, 18.3, 11.0, 1.4, available_kw=self.sun(), pref_kw=4.0, grid_from=late)
        self.assertEqual(p["status"], "infeasible")
        self.assertTrue(all(t >= late for t, k in p["quarter_kinds"].items() if k == "grid"))

    def test_without_grid_from_as_before(self):
        a = make_plan(self.NOW, self.DEP, 18.3, 11.0, 1.4, available_kw=self.sun(), pref_kw=4.0)
        b = make_plan(self.NOW, self.DEP, 18.3, 11.0, 1.4, available_kw=self.sun(), pref_kw=4.0, grid_from=None)
        self.assertEqual(a, b)
        self.assertIsNone(a.get("grid_from"))

    def test_a_grid_from_in_the_past_changes_nothing(self):
        a = make_plan(self.NOW, self.DEP, 18.3, 11.0, 1.4, available_kw=self.sun(), pref_kw=4.0)
        b = make_plan(self.NOW, self.DEP, 18.3, 11.0, 1.4, available_kw=self.sun(), pref_kw=4.0, grid_from=self.NOW - timedelta(hours=1))
        self.assertEqual(a["quarters"], b["quarters"])


class ClockChangeTest(unittest.TestCase):
    """Review 01.12.2026 (Opus 6, with a script): on 28.03.2027 the clock goes from 02:00 to 03:00. The plan counted the quarter
    hours by the wall clock: 28 keys for 24 real quarter hours, energy planned in 02:xx that no wallbox step ever reaches."""

    VIE = __import__("zoneinfo").ZoneInfo("Europe/Vienna")

    def spring(self, **kw):
        now = datetime(2027, 3, 28, 0, 0, tzinfo=self.VIE)
        dep = datetime(2027, 3, 28, 7, 0, tzinfo=self.VIE)    # 6 real hours
        args = dict(now=now, departure=dep, need_kwh=80.0, max_kw=11.0, min_kw=1.4)
        args.update(kw)
        return make_plan(**args)

    def test_spring_only_real_quarter_hours(self):
        p = self.spring()
        self.assertEqual(len(p["quarters"]), 24)
        self.assertFalse(any(t.hour == 2 for t in p["quarters"]))
        self.assertLessEqual(p["planned_kwh"], 66.0 + 1e-6)     # 6 h x 11 kW, not 7 h
        self.assertEqual(p["status"], "infeasible")

    def test_every_planned_quarter_hour_is_reached_by_the_wallbox(self):
        # mode and buttons switch by quarter_kind(plan, now) with the real time: the planned energy must be reachable
        from direct import quarter_kind

        p = self.spring(need_kwh=40.0)
        t, reached = datetime(2027, 3, 27, 23, 0, tzinfo=timezone.utc), 0.0   # 00:00 in Vienna
        while t < datetime(2027, 3, 28, 5, 0, tzinfo=timezone.utc):
            local = t.astimezone(self.VIE)
            if quarter_kind(p, local + timedelta(minutes=1)) is not None:
                reached += p["quarters"][local.replace(minute=(local.minute // 15) * 15)] * 0.25
            t += timedelta(minutes=15)
        self.assertAlmostEqual(reached, p["planned_kwh"], places=1)

    def test_one_window_over_the_change(self):
        p = self.spring(need_kwh=66.0)
        self.assertEqual(len(p["windows"]), 1)
        self.assertEqual(p["windows"][0]["end"], datetime(2027, 3, 28, 7, 0, tzinfo=self.VIE))

    def test_autumn_never_promises_more_than_the_real_hours(self):
        # 31.10.2027: 8 real hours, the repeated hour keeps one key per clock time (counted once, as before): never more
        now = datetime(2027, 10, 31, 0, 0, tzinfo=self.VIE)
        dep = datetime(2027, 10, 31, 7, 0, tzinfo=self.VIE)
        p = make_plan(now=now, departure=dep, need_kwh=200.0, max_kw=11.0, min_kw=1.4)
        self.assertEqual(len(p["quarters"]), 28)
        self.assertLessEqual(p["planned_kwh"], 88.0)
        self.assertEqual(len(p["windows"]), 1)


if __name__ == "__main__":
    unittest.main()
