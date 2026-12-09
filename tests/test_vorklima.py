"""Pre-climatising before the departure (vorklima.py, 0.11.0, experimental): when to start, what to call, when to stop.

Pure functions, no Home Assistant needed."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import vorklima as vk  # noqa: E402

TZ = timezone(timedelta(hours=1))
DEP = datetime(2026, 12, 15, 7, 30, tzinfo=TZ)


def decide(now, **kw):
    args = dict(enabled=True, mode="always", threshold_c=0.0, temp_c=-3.0, departure=DEP, source="entity", learned_ok=False,
                lead_min=30, home=True, plugged=True, driving=False, action_state="ok", done=None)
    args.update(kw)
    return vk.decide(now, **args)


class ActionTests(unittest.TestCase):
    def test_start_per_kind(self):
        self.assertEqual(vk.action("button.car_preheat"), ("button", "press", {"entity_id": "button.car_preheat"}))
        self.assertEqual(vk.action("switch.car_clima"), ("switch", "turn_on", {"entity_id": "switch.car_clima"}))
        self.assertEqual(vk.action("climate.car"), ("climate", "turn_on", {"entity_id": "climate.car"}))
        self.assertEqual(vk.action("input_boolean.x"), ("input_boolean", "turn_on", {"entity_id": "input_boolean.x"}))
        self.assertEqual(vk.action("script.preheat"), ("script", "turn_on", {"entity_id": "script.preheat"}))

    def test_stop_per_kind(self):
        self.assertEqual(vk.action("button.car_stop", stop=True), ("button", "press", {"entity_id": "button.car_stop"}))
        self.assertEqual(vk.action("switch.car_clima", stop=True), ("switch", "turn_off", {"entity_id": "switch.car_clima"}))
        self.assertEqual(vk.action("climate.car", stop=True), ("climate", "turn_off", {"entity_id": "climate.car"}))
        self.assertEqual(vk.action("script.stop", stop=True), ("script", "turn_on", {"entity_id": "script.stop"}))

    def test_service_and_entity(self):
        self.assertEqual(vk.action("sensor.car", "car_maker.start_climate"),
                         ("car_maker", "start_climate", {"entity_id": "sensor.car"}))
        self.assertEqual(vk.action("sensor.car", " x.y "), ("x", "y", {"entity_id": "sensor.car"}))

    def test_nothing_or_unsupported(self):
        self.assertIsNone(vk.action(None))
        self.assertIsNone(vk.action(""))
        self.assertIsNone(vk.action("sensor.car"))            # a sensor cannot start anything without a service
        self.assertIsNone(vk.action("sensor.car", "noservice"))


class DecideTests(unittest.TestCase):
    def test_exactly_at_the_lead_starts(self):
        self.assertEqual(decide(DEP - timedelta(minutes=30))["state"], "start")

    def test_before_the_lead_is_planned(self):
        out = decide(DEP - timedelta(minutes=31))
        self.assertEqual(out["state"], "planned")
        self.assertEqual(out["start_at"], (DEP - timedelta(minutes=30)).isoformat())

    def test_lead_is_bounded(self):
        self.assertEqual(decide(DEP - timedelta(minutes=89), lead_min=200)["state"], "start")   # at most 90
        self.assertEqual(decide(DEP - timedelta(minutes=6), lead_min=1)["state"], "planned")    # at least 5

    def test_never_after_the_departure(self):
        out = decide(DEP)
        self.assertEqual((out["state"], out["reason"]), ("skipped", "after_departure"))
        self.assertEqual(decide(DEP + timedelta(minutes=5))["state"], "skipped")

    def test_switch_off_mode_off_no_action(self):
        now = DEP - timedelta(minutes=10)
        self.assertEqual(decide(now, enabled=False)["state"], "off")
        self.assertEqual(decide(now, enabled=False)["reason"], "switched_off")
        self.assertEqual(decide(now, mode="off")["reason"], "setting_off")
        self.assertEqual(decide(now, action_state="missing")["reason"], "no_action")
        self.assertEqual(decide(now, action_state="unsupported")["reason"], "no_action")

    def test_not_home_not_plugged_driving_unavailable(self):
        now = DEP - timedelta(minutes=10)
        self.assertEqual(decide(now, home=False)["reason"], "not_home")
        self.assertEqual(decide(now, home=None)["state"], "start")   # no location set: the plug tells
        self.assertEqual(decide(now, plugged=False)["reason"], "not_plugged")
        self.assertEqual(decide(now, plugged=None)["reason"], "not_plugged")
        self.assertEqual(decide(now, driving=True)["reason"], "driving")
        self.assertEqual(decide(now, action_state="unavailable")["reason"], "unavailable")

    def test_departure_sources(self):
        now = DEP - timedelta(minutes=10)
        self.assertEqual(decide(now, departure=None)["reason"], "no_departure")
        self.assertEqual(decide(now, source="calendar")["state"], "start")
        self.assertEqual(decide(now, source="learned")["reason"], "learned_departure")
        self.assertEqual(decide(now, source="learned", learned_ok=True)["state"], "start")

    def test_once_per_departure(self):
        now = DEP - timedelta(minutes=10)
        done = {"dep": DEP.isoformat(), "state": "started", "at": (DEP - timedelta(minutes=30)).isoformat()}
        self.assertEqual(decide(now, done=done)["state"], "started")
        failed = {"dep": DEP.isoformat(), "state": "failed", "at": (DEP - timedelta(minutes=30)).isoformat()}
        self.assertEqual(decide(now, done=failed)["state"], "failed")
        # a departure moved by a few minutes is the same one (no second start)
        self.assertEqual(decide(now, departure=DEP + timedelta(minutes=5), done=done)["state"], "started")
        # the next day's departure is a new one
        nxt = DEP + timedelta(days=1)
        self.assertEqual(decide(nxt - timedelta(minutes=10), departure=nxt, done=done)["state"], "start")

    def test_switched_off_after_the_start_shows_off(self):
        done = {"dep": DEP.isoformat(), "state": "started"}
        self.assertEqual(decide(DEP - timedelta(minutes=10), enabled=False, done=done)["state"], "off")


class TemperatureTests(unittest.TestCase):
    NOW = DEP - timedelta(minutes=10)

    def test_below_on_above_the_threshold(self):
        self.assertEqual(decide(self.NOW, mode="cold", temp_c=-0.5)["state"], "start")
        out = decide(self.NOW, mode="cold", temp_c=0.0)
        self.assertEqual((out["state"], out["reason"]), ("skipped", "warm"))
        self.assertEqual(decide(self.NOW, mode="cold", temp_c=4.0)["reason"], "warm")

    def test_own_threshold(self):
        self.assertEqual(decide(self.NOW, mode="cold", threshold_c=5.0, temp_c=4.0)["state"], "start")
        self.assertEqual(decide(self.NOW, mode="cold", threshold_c=-5.0, temp_c=-4.0)["reason"], "warm")
        self.assertEqual(decide(self.NOW, mode="cold", threshold_c=-99, temp_c=-21)["state"], "start")   # bounded to -20
        self.assertEqual(decide(self.NOW, mode="cold", threshold_c=99, temp_c=24)["state"], "start")     # bounded to 25

    def test_unknown_temperature_does_not_start(self):
        out = decide(self.NOW, mode="cold", temp_c=None)
        self.assertEqual((out["state"], out["reason"]), ("skipped", "temp_unknown"))

    def test_always_ignores_the_temperature(self):
        self.assertEqual(decide(self.NOW, mode="always", temp_c=None)["state"], "start")
        self.assertEqual(decide(self.NOW, mode="always", temp_c=30.0)["state"], "start")

    def test_switching_between_the_modes(self):
        self.assertEqual(decide(self.NOW, mode="cold", temp_c=10.0)["state"], "skipped")
        self.assertEqual(decide(self.NOW, mode="always", temp_c=10.0)["state"], "start")
        self.assertEqual(decide(self.NOW, mode="off", temp_c=10.0)["state"], "off")
        self.assertEqual(decide(self.NOW, mode="unknown-old", temp_c=10.0)["state"], "start")   # anything else: the default

    def test_temperature_is_reported(self):
        self.assertEqual(decide(self.NOW, mode="cold", temp_c=-2.0)["temp_c"], -2.0)


class StopTests(unittest.TestCase):
    DONE = {"dep": DEP.isoformat(), "state": "started"}

    def stop(self, now, **kw):
        args = dict(done=dict(self.DONE), enabled=True, departure=DEP, plugged=True, home=True, has_stop=True)
        args.update(kw)
        return vk.should_stop(now, **args)

    def test_car_still_here_after_the_departure(self):
        self.assertFalse(self.stop(DEP + timedelta(minutes=10)))
        self.assertTrue(self.stop(DEP + timedelta(minutes=15)))

    def test_car_left(self):
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), plugged=False))
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), home=False))

    def test_switch_off_stops(self):
        self.assertTrue(self.stop(DEP - timedelta(minutes=10), enabled=False))

    def test_departure_gone_or_moved_stops(self):
        self.assertTrue(self.stop(DEP - timedelta(minutes=10), departure=None))
        self.assertTrue(self.stop(DEP - timedelta(minutes=10), departure=DEP + timedelta(hours=3)))
        self.assertFalse(self.stop(DEP - timedelta(minutes=10), departure=DEP + timedelta(minutes=5)))

    def test_only_once_only_started_only_with_a_stop_action(self):
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), done={**self.DONE, "stopped": True}))
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), done={**self.DONE, "state": "failed"}))
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), has_stop=False))
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), done=None))


class NoBrandTests(unittest.TestCase):
    def test_no_maker_names_in_the_module(self):
        import re
        text = (Path(vk.__file__)).read_text(encoding="utf-8").lower()
        for name in ("mercedes", "bmw", "mini", "tesla", "volkswagen", "mbapi", "eqb", "countryman"):
            self.assertIsNone(re.search(rf"\b{name}", text), name)


if __name__ == "__main__":
    unittest.main()
