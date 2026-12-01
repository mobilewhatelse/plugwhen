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


class WeekWithSunTests(wk.Checks, unittest.TestCase):
    def test_a_week_with_a_forecast_and_no_habit(self):
        # B: no plug-in times learned in this setup, so the forecast sun is not counted on; C: a single trip fills to the
        # limit. Every departure is still reached, never below the reserve, the limit holds
        w = week(sunny(), weekly_days=frozenset()).run()
        self.check_week(w, weekly_weeks=0)
        self.assertEqual(w.v.sun_plan["sun_basis"], "none")

    def test_a_week_with_a_forecast_and_the_weekly_full_charge(self):
        self.check_week(week(sunny()).run(), weekly_weeks=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
