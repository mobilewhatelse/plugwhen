"""Tests for the plans Plugwhen would write into evcc (nothing is written)."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from evcc_plan import current_plan, current_weekly, decide_write, evcc_plan, hhmm, same, same_weekly, weekly_plans  # noqa: E402

CET = timezone(timedelta(hours=1))
NOW = datetime(2026, 11, 9, 22, 0, tzinfo=CET)          # Monday evening
FRI = datetime(2026, 11, 13, 7, 0, tzinfo=CET)
STATE = {"vehicles": {
    "db:3": {"title": "Mercedes", "plan": {"soc": 80, "time": "2026-11-10T07:00:00+01:00"},
             "repeatingPlans": [{"weekdays": [1, 2, 3, 4, 5], "time": "07:00", "tz": "Europe/Vienna", "soc": 50, "active": True},
                                {"weekdays": [0], "time": "13:00", "soc": 30, "active": False}]},
    "golf": {"title": "Golf"},
    "bike": {"title": "Bike", "plan": {"soc": 0, "time": "2026-11-10T07:00:00+01:00"}}}}
WEEK = [{"weekday": 0, "hour": 8.5, "target_soc": 48.6}, {"weekday": 1, "hour": 7.0, "target_soc": 32.1},
        {"weekday": 2, "hour": 7.0, "target_soc": 32.1}, {"weekday": 3, "hour": 7.0, "target_soc": 32.1},
        {"weekday": 4, "hour": 7.0, "target_soc": 32.1}, {"weekday": 5, "hour": 13.0, "target_soc": 30.0}]


class AheadTest(unittest.TestCase):
    def test_first_needed_departure_is_written_early(self):
        out = evcc_plan(STATE, "db:3", {"departure": FRI, "target_soc": 33.3}, WEEK, NOW)
        self.assertEqual(out["would_write"], {"soc": 34, "time": FRI.isoformat()})   # already on Monday, rounded up
        self.assertEqual(out["reason"], "planned")
        self.assertTrue(out["own_plan"])          # evcc has 80 % by Tuesday: the user's own plan, left alone
        self.assertFalse(out["written"])

    def test_charge_lasts_the_whole_look_ahead(self):
        out = evcc_plan(STATE, "golf", None, WEEK, NOW, lasts_until="2026-11-20T07:00:00+01:00")
        self.assertIsNone(out["would_write"])
        self.assertEqual(out["reason"], "covered")
        self.assertEqual(out["lasts_until"], "2026-11-20T07:00:00+01:00")
        self.assertFalse(out["own_plan"])

    def test_unknown_soc_and_past_departure(self):
        self.assertEqual(evcc_plan(STATE, "golf", None, [], NOW, reason="unknown_soc")["reason"], "unknown_soc")
        past = evcc_plan(STATE, "golf", {"departure": NOW - timedelta(hours=1), "target_soc": 40}, [], NOW)
        self.assertEqual((past["would_write"], past["reason"]), (None, "no_departure"))
        self.assertEqual(evcc_plan(STATE, "golf", {"departure": FRI, "target_soc": None}, [], NOW)["reason"], "no_target")

    def test_same_as_evcc(self):
        tue = datetime(2026, 11, 10, 7, 5, tzinfo=CET)
        out = evcc_plan(STATE, "db:3", {"departure": tue, "target_soc": 79.4}, [], NOW)
        self.assertTrue(out["same"])
        self.assertFalse(out["own_plan"])

    def test_without_evcc_car_nothing_and_unreachable_evcc_still_shows(self):
        self.assertIsNone(evcc_plan(STATE, None, {"departure": FRI, "target_soc": 34}, WEEK, NOW))
        out = evcc_plan(None, "db:3", {"departure": FRI, "target_soc": 34}, WEEK, NOW)
        self.assertFalse(out["evcc_known"])
        self.assertIsNone(out["current"])
        self.assertEqual(out["weekly_current"], [])
        self.assertEqual(out["would_write"]["soc"], 34)

    def test_two_cars_each_their_own(self):
        a = evcc_plan(STATE, "db:3", {"departure": FRI, "target_soc": 50}, WEEK, NOW)
        b = evcc_plan(STATE, "golf", {"departure": FRI + timedelta(days=1), "target_soc": 60}, [], NOW)
        self.assertEqual((a["would_write"]["soc"], b["would_write"]["soc"]), (50, 60))
        self.assertIsNone(b["current"])


class WriteTest(unittest.TestCase):
    P = {"soc": 34, "time": "2026-11-13T07:00:00+01:00"}
    OWN = {"soc": 80, "time": "2026-11-10T07:00:00+01:00"}

    def test_never_touches_the_users_own_plan(self):
        self.assertEqual(decide_write(self.P, self.OWN, None), (None, "own_plan"))
        self.assertEqual(decide_write(None, self.OWN, self.P), (None, "own_plan"))

    def test_writes_when_evcc_has_no_plan(self):
        self.assertEqual(decide_write(self.P, None, None), ("set", "new"))

    def test_updates_its_own_plan(self):
        newer = {"soc": 40, "time": self.P["time"]}
        self.assertEqual(decide_write(newer, self.P, self.P), ("set", "update"))

    def test_same_plan_is_not_written_again(self):
        self.assertEqual(decide_write(self.P, self.P, self.P), (None, "same"))

    def test_deletes_its_own_plan_when_not_needed(self):
        self.assertEqual(decide_write(None, self.P, self.P), ("delete", "not_needed_anymore"))
        self.assertEqual(decide_write(None, None, self.P), (None, "nothing"))

    def test_marks_its_own_plan(self):
        out = evcc_plan({"vehicles": {"x": {"plan": self.P}}}, "x", {"departure": FRI, "target_soc": 34}, [], NOW,
                        last_written=self.P, write_enabled=True)
        self.assertTrue(out["by_plugwhen"])
        self.assertFalse(out["own_plan"])
        self.assertTrue(out["written"])
        self.assertTrue(out["write_enabled"])


class ExpiredTest(unittest.TestCase):
    def test_a_plan_whose_time_has_passed_is_not_an_own_plan(self):
        later = datetime(2026, 11, 10, 9, 53, tzinfo=CET)            # evcc still shows 80 % by 07:00 this morning
        out = evcc_plan(STATE, "db:3", {"departure": FRI, "target_soc": 34}, [], later)
        self.assertIsNone(out["current"])
        self.assertEqual(out["expired"]["soc"], 80)
        self.assertFalse(out["own_plan"])
        self.assertEqual(decide_write(out["would_write"], out["current"], None), ("set", "new"))

    def test_a_valid_own_plan_stays_untouched(self):
        out = evcc_plan(STATE, "db:3", {"departure": FRI, "target_soc": 34}, [], NOW)   # Monday evening, plan for Tuesday 07:00
        self.assertTrue(out["own_plan"])
        self.assertIsNone(out["expired"])


class WeeklyTest(unittest.TestCase):
    def test_grouped_by_time_and_target(self):
        self.assertEqual(weekly_plans(WEEK), [
            {"weekdays": [0], "time": "08:30", "soc": 49},
            {"weekdays": [1, 2, 3, 4], "time": "07:00", "soc": 33},
            {"weekdays": [5], "time": "13:00", "soc": 30},
        ])

    def test_hhmm(self):
        self.assertEqual((hhmm(7.0), hhmm(13.5), hhmm(6.999)), ("07:00", "13:30", "07:00"))

    def test_skips_days_without_values(self):
        self.assertEqual(weekly_plans([{"weekday": 6, "hour": None, "target_soc": 30}, {"weekday": 2, "hour": 7, "target_soc": None}]), [])

    def test_evccs_weekdays_are_converted(self):
        cur = current_weekly(STATE, "db:3")
        self.assertEqual(cur[0], {"weekdays": [0, 1, 2, 3, 4], "time": "07:00", "soc": 50, "active": True})   # evcc Mon-Fri
        self.assertEqual(cur[1]["weekdays"], [6])                                                              # evcc 0 = Sunday
        self.assertEqual(current_weekly(STATE, "golf"), [])

    def test_same_weekly_ignores_inactive_evcc_plans(self):
        mine = [{"weekdays": [0, 1, 2, 3, 4], "time": "07:00", "soc": 50}]
        self.assertTrue(same_weekly(mine, current_weekly(STATE, "db:3")))
        self.assertFalse(same_weekly(weekly_plans(WEEK), current_weekly(STATE, "db:3")))
        self.assertFalse(same_weekly([], []))


class CurrentTest(unittest.TestCase):
    def test_reads_evccs_plan(self):
        self.assertEqual(current_plan(STATE, "db:3"), {"soc": 80, "time": "2026-11-10T07:00:00+01:00"})
        self.assertIsNone(current_plan(STATE, "golf"))
        self.assertIsNone(current_plan(STATE, "bike"))
        self.assertIsNone(current_plan(None, "db:3"))
        self.assertIsNone(current_plan({"vehicles": {"x": {"plan": {"soc": 50, "time": "kaputt"}}}}, "x"))

    def test_same_with_tolerance_and_zones(self):
        a = {"soc": 80, "time": "2026-11-10T07:00:00+01:00"}
        self.assertTrue(same(a, {"soc": 81, "time": "2026-11-10T06:10:00Z"}))
        self.assertFalse(same(a, {"soc": 80, "time": "2026-11-10T06:20:00Z"}))
        self.assertFalse(same(a, None))


def with_loadpoint(**lp) -> dict:
    """STATE with the loadpoint of "db:3" (field names as evcc 0.319 shows them in /api/state, seen in its demo 01.12.2026)."""
    base = {"vehicleName": "db:3", "mode": "pv", "limitSoc": 0, "effectiveLimitSoc": 100, "vehicleLimitSoc": 0,
            "planActive": False, "planProjectedStart": None}
    return {**STATE, "loadpoints": [{"vehicleName": "golf", "mode": "off"}, {**base, **lp}]}


class LoadpointCheckTest(unittest.TestCase):
    """KONZEPT_ALLE_WALLBOXEN L7: evcc carries out the plan itself; Plugwhen only reads and shows (never changes) whether its
    loadpoint is off, whether evcc's or the car's charge limit lies below the target, and when evcc plans to start."""

    AHEAD = {"departure": FRI, "target_soc": 100.0}

    def checks(self, **lp) -> dict | None:
        return evcc_plan(with_loadpoint(**lp), "db:3", self.AHEAD, WEEK, NOW)["checks"]

    def test_loadpoint_off_is_told(self):
        self.assertTrue(self.checks(mode="off")["mode_off"])
        for mode in ("pv", "minpv", "smart", "now"):
            self.assertFalse(self.checks(mode=mode)["mode_off"], mode)
        self.assertEqual(self.checks(mode="off")["loadpoint"], 2)

    def test_a_charge_limit_below_the_target(self):
        c = self.checks(limitSoc=80, effectiveLimitSoc=80)
        self.assertEqual((c["limit_soc"], c["limit_below"], c["limit_source"]), (80, True, "evcc"))
        c = self.checks(vehicleLimitSoc=90)
        self.assertEqual((c["limit_soc"], c["limit_below"], c["limit_source"]), (90, True, "vehicle"))
        c = self.checks()                                   # no limit set (0), the effective one is 100
        self.assertEqual((c["limit_soc"], c["limit_below"]), (None, False))
        out = evcc_plan(with_loadpoint(limitSoc=80, effectiveLimitSoc=80), "db:3", {"departure": FRI, "target_soc": 70.0}, WEEK, NOW)
        self.assertFalse(out["checks"]["limit_below"])      # 70 % fits below 80 %

    def test_evccs_planned_start_and_plugwhens_grid_start(self):
        c = evcc_plan(with_loadpoint(planActive=True, planProjectedStart="2026-11-13T03:10:00+01:00"), "db:3", self.AHEAD, WEEK,
                      NOW, grid_from="2026-11-13T02:40:00+01:00")["checks"]
        self.assertEqual((c["planned_start"], c["grid_from"]), ("2026-11-13T03:10:00+01:00", "2026-11-13T02:40:00+01:00"))
        self.assertIsNone(self.checks(planActive=False, planProjectedStart="2026-11-13T03:10:00+01:00")["planned_start"])

    def test_shown_in_plan_for_evcc(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from dashboard import ENTITY_KEYS, build_views
        from test_dashboard_pause import cards
        from test_vorhalt_anzeige import render

        car = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
        bad = evcc_plan(with_loadpoint(mode="off", limitSoc=80, effectiveLimitSoc=80, planActive=True,
                                       planProjectedStart="2026-11-13T03:10:00+01:00"), "db:3", self.AHEAD, WEEK, NOW,
                        grid_from="2026-11-13T02:40:00+01:00")
        good = evcc_plan(with_loadpoint(), "db:3", self.AHEAD, WEEK, NOW)
        bad["last_write"] = good["last_write"] = None              # the plan sensor adds it (sensor._evcc_plan)
        want = {"de": ("Ladepunkt 2 steht auf „Aus“", "Ladegrenze 80 % (in evcc) liegt unter dem Ziel 100 %",
                       "evcc plant den Start:** Fr 13.11. 03:10 · Plugwhen: Netz frühestens ab Fr 13.11. 02:40"),
                "en": ("loadpoint 2 is off", "charge limit 80 % (in evcc) is below the target 100 %",
                       "evcc plans to start:** Fri 13.11. 03:10 · Plugwhen: grid not before Fri 13.11. 02:40")}
        for lang, texts in want.items():
            found = [c["content"] for c in cards(build_views(car, lang)) if c["type"] == "markdown"
                     and "state_attr('sensor.car_charge_plan', 'evcc_plan')" in c["content"]]
            self.assertTrue(found, lang)
            shown = render(found[0], {"evcc_plan": bad})
            for text in texts:
                self.assertIn(text, shown, lang)
            quiet = render(found[0], {"evcc_plan": good})
            self.assertNotIn("⚠️", quiet, lang)

    def test_no_loadpoint_no_checks(self):
        self.assertIsNone(evcc_plan(STATE, "db:3", self.AHEAD, WEEK, NOW)["checks"])
        self.assertIsNone(evcc_plan(None, "db:3", self.AHEAD, WEEK, NOW)["checks"])




class SunChargeHintTest(unittest.TestCase):
    """L11 (KONZEPT_ALLE_WALLBOXEN, J): the choice "only sun / sun plus minimum current" is told for evcc as a hint, the mode of the
    loadpoint is never changed (the evcc path stays as it is)."""

    @staticmethod
    def state(mode):
        return {"loadpoints": [{"vehicleName": "db:3", "mode": mode}]}

    def test_sun_plus_minimum_wants_minpv(self):
        from evcc_plan import loadpoint_checks
        self.assertEqual(loadpoint_checks(self.state("pv"), "db:3", 80, sun_charge="sun_min")["sun_hint"], "minpv")
        self.assertIsNone(loadpoint_checks(self.state("minpv"), "db:3", 80, sun_charge="sun_min")["sun_hint"])

    def test_only_sun_wants_pv(self):
        from evcc_plan import loadpoint_checks
        self.assertEqual(loadpoint_checks(self.state("minpv"), "db:3", 80, sun_charge="sun_only")["sun_hint"], "pv")
        self.assertIsNone(loadpoint_checks(self.state("pv"), "db:3", 80, sun_charge="sun_only")["sun_hint"])

    def test_now_off_and_no_choice_no_hint(self):
        from evcc_plan import loadpoint_checks
        for mode in ("now", "off"):
            self.assertIsNone(loadpoint_checks(self.state(mode), "db:3", 80, sun_charge="sun_min")["sun_hint"])
        self.assertIsNone(loadpoint_checks(self.state("pv"), "db:3", 80)["sun_hint"])

    def test_passed_through_evcc_plan(self):
        out = evcc_plan(self.state("pv"), "db:3", None, [], NOW, sun_charge="sun_min")
        self.assertEqual(out["checks"]["sun_hint"], "minpv")


if __name__ == "__main__":
    unittest.main()
