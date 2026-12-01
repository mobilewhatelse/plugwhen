"""Coordinator: the sun charging plan (0.11.0, sonnenplan.py, docs: KONZEPT_SONNENAUSBAU, D) and the one-trip fill (C).

* with a solar forecast the plan computation leaves `v.sun_plan` (3 to 7 days) and the plan sensor carries the plan, the
  graphic and its text; without a forecast nothing (the dashboard card stays hidden);
* the sun charging plan sends no message: the messages are the same with and without it;
* a whole week with a forecast and without a learned habit: no sun counted (sun_basis "none"), every departure still reached.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from custom_components.plugwhen import coordinator as co, sensor  # noqa: E402

import coord_woche_test as wk  # noqa: E402


def sunny(days: int = 9) -> dict:
    d0 = wk.START.replace(hour=0)
    return {d0 + timedelta(days=d, hours=h, minutes=m): 6.0 for d in range(days) for h in range(10, 15) for m in (0, 15, 30, 45)}


def week(forecast: dict | None, **kw) -> wk.Week:
    w = wk.Week(60.0, **kw)
    w.p._availability = lambda now: (forecast, "forecast" if forecast else None)
    return w


def attrs(v: co.Vehicle, lang: str = "de") -> dict:
    fake = SimpleNamespace(vehicle=v, hass=SimpleNamespace(config=SimpleNamespace(language=lang)))
    return sensor.ChargePlanSensor._sun_plan(fake)


class SunPlanTests(unittest.TestCase):
    def test_with_a_forecast_the_plan_and_the_graphic(self):
        w = week(sunny())
        w.p._compute_plan(w.v, wk.START)
        sp = w.v.sun_plan
        self.assertEqual(sp["status"], "ok")
        self.assertEqual(len(sp["days"]), 3)                       # several days = 3
        self.assertEqual(sp["sun_basis"], "none")                  # no plug-in times recorded in this setup
        self.assertTrue(all(d["planned_kwh"] == 0.0 for d in sp["days"]))
        a = attrs(w.v)
        self.assertTrue(a["sun_plan_chart"].startswith("<svg"))
        self.assertIn("Sonnenladeplan", a["sun_plan_chart"])
        self.assertTrue(a["sun_plan_alt"])
        self.assertEqual(a["sun_plan"], sp)
        self.assertIn("sun planned", attrs(w.v, "en")["sun_plan_chart"])

    def test_without_a_forecast_nothing(self):
        w = week(None)
        w.p._compute_plan(w.v, wk.START)
        self.assertEqual(w.v.sun_plan["status"], "no_forecast")
        self.assertEqual(attrs(w.v), {"sun_plan": None, "sun_plan_chart": None, "sun_plan_alt": None})

    def test_seven_days_at_most(self):
        w = week(sunny(), days_ahead=7)
        w.p._compute_plan(w.v, wk.START)
        self.assertEqual(len(w.v.sun_plan["days"]), 7)

    def test_unknown_state_of_charge_no_plan(self):
        w = week(sunny())
        w.soc = None
        w.p._compute_plan(w.v, wk.START)
        self.assertIsNone(w.v.sun_plan)
        self.assertIsNone(attrs(w.v)["sun_plan_chart"])

    def test_a_failure_never_stops_the_plan(self):
        w = week(sunny())
        w.p._plug_share = lambda v, now: 1 / 0
        w.p._compute_plan(w.v, wk.START)
        self.assertIsNone(w.v.sun_plan)
        self.assertIsNotNone(w.v.charge_plan)

    def test_no_message_for_it(self):
        # an evening with a low battery and the car not plugged in: messages are sent - the same with and without the sun plan
        def deliveries(with_plan: bool) -> list:
            w = week(sunny())
            w.soc, w.plugged = 20.0, False
            p, v = w.p, w.v
            p.hass = SimpleNamespace(config=SimpleNamespace(language="de"))
            p._sent = {}
            v.cfg[co.V_NOTIFY], v.notice_enabled = "notify.phone", True
            out: list = []

            async def deliver(vv, services, title, message, key, *a, **k):
                out.append((key, title, message))
                return True

            p._deliver = deliver
            for q in range(30):                                   # Wednesday 17:00 to 24:30
                now = wk.START + timedelta(minutes=15 * q)
                p._compute_plan(v, now)
                if not with_plan:
                    v.sun_plan = None
                for name in ("_send_ready", "_send_ahead", "_send_trip_routes"):
                    asyncio.run(getattr(p, name)(v, now))
            return out

        with_plan, without = deliveries(True), deliveries(False)
        self.assertTrue(with_plan)                                # there are messages in this evening ...
        self.assertEqual(with_plan, without)                      # ... and the sun plan adds or changes none
        for _key, title, message in with_plan:
            self.assertNotIn("Sonnenladeplan", f"{title} {message}")


CAPS_MODE = {"variant": "mode", "mode": "select.wb_mode", "mode_grid": "Default", "mode_sun": "Eco"}
CAPS_BUTTONS = {"variant": "buttons", "start": "button.wb_start", "stop": "button.wb_stop"}


class NoSunModeTests(unittest.TestCase):
    """KONZEPT_ALLE_WALLBOXEN L2/L8: a wallbox with start and stop only has no sun mode Plugwhen knows - Plugwhen presses start
    only in grid quarter hours, so the plan must not count on the sun there (the car would not charge in its sun quarter hours,
    and only the safety check three hours before the departure would catch it). Thursday 11:00, sun until 15:00, trip at 20:00."""

    THU_11 = wk.START + timedelta(hours=18)

    def plan(self, caps: dict | None, mode: str = "direct") -> co.Vehicle:
        w = week(sunny())
        w.soc = 30.0
        w.v.mode = mode
        if caps is not None:
            w.p.wallbox_control = lambda v: caps
        w.p._compute_plan(w.v, self.THU_11)
        return w.v

    def test_a_wallbox_with_a_sun_mode_plans_the_sun(self):
        v = self.plan(CAPS_MODE)
        self.assertIn("sun", v.charge_plan["quarter_kinds"].values())

    def test_buttons_get_a_plan_without_sun(self):
        v = self.plan(CAPS_BUTTONS)
        self.assertEqual(v.charge_plan["status"], "planned")
        self.assertNotIn("sun", v.charge_plan["quarter_kinds"].values())
        self.assertGreater(v.charge_plan["grid_kwh"], 0.0)
        self.assertAlmostEqual(v.charge_plan["planned_kwh"], v.charge_plan["needed_kwh"], delta=0.1)

    def test_learn_and_off_plan_as_before(self):
        for mode in ("learn", "off"):
            v = self.plan(CAPS_BUTTONS, mode)
            self.assertIn("sun", v.charge_plan["quarter_kinds"].values(), mode)

    def test_the_graphic_says_the_sun_is_not_carried_out(self):
        v = self.plan(CAPS_BUTTONS)
        self.assertEqual(v.sun_plan["sun_exec"], False)
        today = v.sun_plan["days"][0]
        self.assertEqual((today["planned_kwh"], today["flag"], today["reason"]), (0.0, True, "no_sun_mode"))
        self.assertIn("Start/Stopp", attrs(v)["sun_plan_chart"])


class UsableSunTests(unittest.TestCase):
    """KONZEPT_ALLE_WALLBOXEN L1: the plan to the next departure counts the sun only in hours in which the car is usually plugged
    in (the running plug-in time in full; without a learned habit only today). Friday 20:00 after the trip, the next departure is
    Saturday 13:00 (field week), sun on Friday afternoon (little) and Saturday morning, the car usually away on Saturday morning."""

    NOW = wk.START + timedelta(days=2, hours=3)
    FRI, SAT = NOW.date(), (NOW + timedelta(days=1)).date()

    def plan(self, share, plugged=True) -> dict:
        fc = {t: 6.0 for t in sunny() if t.date() in (self.FRI, self.SAT) and t.hour < 13}
        fc.update({t: 6.0 for t in sunny() if t.date() == self.FRI})
        w = week(fc)
        w.soc = 8.0
        w.p.wallbox_control = lambda v: CAPS_MODE
        w.p._plug_share = lambda v, now: share
        w.plugged = plugged
        w.p._compute_plan(w.v, self.NOW)
        self.departure = w.v.departure
        return w.v.charge_plan

    @staticmethod
    def sun_days(plan: dict) -> set:
        return {t.date() for t, k in plan["quarter_kinds"].items() if k == "sun"}

    def away_saturday(self) -> dict:
        return {(wd, h): (0.0 if wd == 5 and 8 <= h < 14 else 1.0) for wd in range(7) for h in range(24)}

    def test_no_sun_on_the_day_the_car_is_away(self):
        plan = self.plan(self.away_saturday())
        self.assertEqual((plan["status"], self.departure.date()), ("planned", self.SAT))
        self.assertNotIn(self.SAT, self.sun_days(plan))

    def test_the_sun_counts_where_the_car_is_usually_home(self):
        plan = self.plan({(wd, h): 1.0 for wd in range(7) for h in range(24)})
        self.assertIn(self.SAT, self.sun_days(plan))

    def test_without_a_habit_only_today(self):
        plan = self.plan(None)
        self.assertNotIn(self.SAT, self.sun_days(plan))

    def test_plugged_in_unknown_counts_as_plugged_in(self):
        plan = self.plan(self.away_saturday(), plugged=None)
        self.assertNotIn(self.SAT, self.sun_days(plan))

    def test_the_car_is_away_the_sun_is_weighted_from_now(self):
        share = self.away_saturday()
        share.update({(4, h): 0.0 for h in range(24)})          # Friday: usually away all day, and the car is not plugged in now
        plan = self.plan(share, plugged=False)
        self.assertEqual(self.sun_days(plan), set())
        self.assertEqual(plan["status"], "planned")

    def test_a_failing_habit_counts_as_no_habit(self):
        w = week(sunny())
        w.soc = 8.0
        w.p.wallbox_control = lambda v: CAPS_MODE
        w.p._plug_share = lambda v, now: 1 / 0
        w.p._compute_plan(w.v, self.NOW)
        self.assertIn(w.v.charge_plan["status"], ("planned", "not_needed"))


class WeekWithSunTests(wk.Checks, unittest.TestCase):
    def test_a_week_with_a_forecast_and_no_habit(self):
        # B: no plug-in times learned in this setup, so the forecast sun is not counted on; C: a single trip fills to the
        # limit. Every departure is still reached, never below the reserve, the limit holds
        w = week(sunny(), weekly_days=frozenset()).run()
        self.check_week(w, weekly_weeks=0)
        self.assertEqual(w.v.sun_plan["sun_basis"], "none")

    def test_a_week_with_a_forecast_and_the_weekly_full_charge(self):
        self.check_week(week(sunny()).run(), weekly_weeks=2)


class RobustnessTests(unittest.TestCase):
    """Review 01.12.2026, fund 7: the new paths of the plan computation (the weekly full charge with its deadline, the safety
    check's stall window) never stop the plan, and an error in one car's plan never stops the plans of the other cars."""

    def test_an_error_in_the_weekly_deadline_keeps_the_plan(self):
        saved = co.sf.full_deadline

        def broken(*a, **k):
            raise ValueError("broken departure")
        co.sf.full_deadline = broken
        try:
            w = week(sunny())
            w.p._compute_plan(w.v, wk.START)                         # before: the ValueError stopped the plans of all cars
            self.assertIn(w.v.charge_plan["status"], ("planned", "not_needed", "infeasible"))
            self.assertIsNone(w.v.weekly_deadline)                   # as without the weekly full charge
        finally:
            co.sf.full_deadline = saved

    def test_an_error_in_the_wallbox_detection_is_no_stall(self):
        w = week(sunny())
        w.v.mix = {"state": "net"}

        def broken(v):
            raise RuntimeError("registry gone")
        w.p.wallbox_control = broken
        self.assertFalse(w.p._stall_window(w.v, wk.START))

    def test_an_error_in_one_cars_plan_leaves_the_others(self):
        w = week(sunny())
        v2 = co.Vehicle("sub2", "Zweitauto", dict(w.v.cfg))
        w.p.vehicles = {"sub": w.v, "sub2": v2}
        w.p._shadow_step = lambda v, now: None
        done = []

        def plan(v, now, others=None, blocked=None):
            if v.sub_id == "sub":
                raise RuntimeError("one car broken")
            done.append(v.sub_id)
            v.charge_plan = {"status": "planned", "quarters": {}}
        w.p._compute_plan = plan
        w.p._compute(None, wk.START)
        self.assertIn("sub2", done)


if __name__ == "__main__":
    unittest.main(verbosity=2)
