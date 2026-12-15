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
        self.assertEqual(decide(now, action_state="unsupported")["reason"], "unsupported")   # review K5: its own reason

    def test_not_home_not_plugged_driving_unavailable(self):
        now = DEP - timedelta(minutes=10)
        self.assertEqual(decide(now, home=False)["reason"], "not_home")
        self.assertEqual(decide(now, home=None)["state"], "start")   # no location set: the plug tells
        self.assertEqual(decide(now, plugged=False)["reason"], "not_plugged")
        self.assertEqual(decide(now, plugged=None)["reason"], "not_plugged")
        self.assertEqual(decide(now, driving=True)["reason"], "driving")
        self.assertEqual(decide(now, action_state="unavailable")["reason"], "unavailable")

    def test_a_shared_plug_without_a_location_is_skipped(self):
        # review 14.12.2026, K3: one plug sensor for two cars says nothing about which of them is plugged in
        now = DEP - timedelta(minutes=10)
        out = decide(now, home=None, shared_plug=True)
        self.assertEqual((out["state"], out["reason"]), ("skipped", "shared_plug"))
        self.assertIn("shared_plug", vk.REASONS)
        self.assertIn("shared_plug", vk.SKIP_TOLD)
        self.assertEqual(decide(now, home=None)["state"], "start")                 # not shared: the plug tells, as before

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
        args = dict(done=dict(self.DONE), enabled=True, departure=DEP, source="entity", plugged=True, home=True, has_stop=True)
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
        # review W2: a missing departure no longer stops, a moved one only when seen in two runs (vk.moved, counted by the coordinator)
        self.assertFalse(self.stop(DEP - timedelta(minutes=10), departure=None))
        self.assertTrue(self.stop(DEP - timedelta(minutes=10), departure=DEP + timedelta(hours=3), done={**self.DONE, "moved": 2}))
        self.assertFalse(self.stop(DEP - timedelta(minutes=10), departure=DEP + timedelta(minutes=5)))

    def test_only_once_only_started_only_with_a_stop_action(self):
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), done={**self.DONE, "stopped": True}))
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), done={**self.DONE, "state": "failed"}))
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), has_stop=False))
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), done=None))


class ReviewFixTests(unittest.TestCase):
    """Findings of the review of 09.12.2026 (W1, W2, M2, M3 in the coordinator, K1, K2, K5, K6)."""
    DONE = {"dep": DEP.isoformat(), "state": "started", "src": "entity"}

    def stop(self, now, **kw):
        args = dict(done=dict(self.DONE), enabled=True, departure=DEP, source="entity", plugged=True, home=True, has_stop=True)
        args.update(kw)
        return vk.should_stop(now, **args)

    # W1: the record runs out after the departure plus STOP_AFTER, never a stop in the evening
    def test_no_stop_in_the_evening(self):
        evening = DEP + timedelta(hours=10)
        self.assertFalse(self.stop(evening))
        self.assertFalse(self.stop(evening, enabled=False))           # switched off in the evening: no stop either
        self.assertFalse(self.stop(DEP + timedelta(minutes=20), done={**self.DONE, "left": True}))   # the car left once

    def test_switch_off_stops_only_while_the_departure_is_near(self):
        self.assertTrue(self.stop(DEP - timedelta(minutes=10), enabled=False))
        self.assertTrue(self.stop(DEP + timedelta(minutes=10), enabled=False))
        self.assertFalse(self.stop(DEP + vk.STOP_AFTER + vk.STOP_WINDOW, enabled=False))

    # W2: a missing or briefly changing departure does not stop, only a really moved one (seen in two runs)
    def test_missing_departure_does_not_stop(self):
        self.assertFalse(self.stop(DEP - timedelta(minutes=10), departure=None, source=None))
        self.assertFalse(vk.moved(None, None, self.DONE))

    def test_fallback_to_the_learned_departure_does_not_stop(self):
        far = DEP + timedelta(hours=3)
        self.assertFalse(vk.moved(far, "learned", self.DONE))
        self.assertTrue(vk.moved(far, "calendar", self.DONE))
        self.assertFalse(vk.moved(DEP + timedelta(minutes=5), "entity", self.DONE))

    def test_moved_departure_stops_after_two_runs(self):
        far = DEP + timedelta(hours=3)
        self.assertFalse(self.stop(DEP - timedelta(minutes=10), departure=far, done={**self.DONE, "moved": 1}))
        self.assertTrue(self.stop(DEP - timedelta(minutes=10), departure=far, done={**self.DONE, "moved": 2}))

    def test_stopped_shows_stopped(self):
        out = decide(DEP - timedelta(minutes=10), done={**self.DONE, "stopped": True})
        self.assertEqual(out["state"], "stopped")

    # M2: the temperature is checked before the availability (no failure in warm weather); waiting is no record of a start
    def test_warm_before_unavailable(self):
        out = decide(DEP - timedelta(minutes=10), mode="cold", temp_c=12.0, action_state="unavailable")
        self.assertEqual((out["state"], out["reason"]), ("skipped", "warm"))
        out = decide(DEP - timedelta(minutes=10), done={"dep": DEP.isoformat(), "state": "waiting"})
        self.assertEqual(out["state"], "start")

    # K1: two departures close together are told apart once the car left
    def test_two_close_departures(self):
        back = DEP + timedelta(minutes=30)
        nxt = DEP + timedelta(minutes=80)
        left = {**self.DONE, "left": True}
        self.assertEqual(decide(back + timedelta(minutes=20), departure=nxt, done=left)["state"], "start")
        self.assertEqual(decide(back + timedelta(minutes=20), departure=nxt, done=self.DONE)["state"], "started")
        self.assertEqual(decide(DEP - timedelta(minutes=10), departure=DEP + timedelta(minutes=10), done=left)["state"], "started")

    # K2: summer time (the departure between 03:00 and 03:30 on the day the clocks go forward)
    def test_summer_time_gap(self):
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo("Europe/Vienna")
        except Exception:  # noqa: BLE001 - no time zone data in this Python
            self.skipTest("no zoneinfo data")
        dep = datetime(2027, 3, 28, 3, 15, tzinfo=tz)           # 01:15 UTC
        now = datetime(2027, 3, 28, 0, 50, tzinfo=timezone.utc).astimezone(tz)   # 25 minutes before
        out = decide(now, departure=dep)
        self.assertEqual(out["state"], "start")
        self.assertLess(datetime.fromisoformat(out["start_at"]), dep)

    # K5: the reason "unsupported" and the check of the form
    def test_unsupported_reason(self):
        self.assertEqual(decide(DEP - timedelta(minutes=10), action_state="unsupported")["reason"], "unsupported")

    def test_form_check(self):
        self.assertEqual(vk.config_errors({"preclim_entity": "button.x"}), {})
        self.assertEqual(vk.config_errors({"preclim_entity": "sensor.x", "preclim_service": "car.start"}), {})
        self.assertEqual(vk.config_errors({"preclim_entity": "sensor.x"}), {"preclim_entity": "preclim_kind"})
        self.assertEqual(vk.config_errors({"preclim_entity": "sensor.x", "preclim_service": "start"}),
                         {"preclim_service": "service_format"})
        self.assertEqual(vk.config_errors({"preclim_stop_entity": "sensor.y"}), {"preclim_stop_entity": "preclim_kind"})
        self.assertEqual(vk.config_errors({"preclim_stop_entity": "sensor.y", "preclim_stop_service": "a b.c"}),
                         {"preclim_stop_service": "service_format"})
        self.assertEqual(vk.config_errors({}), {})

    # K6: a climate entity without turn_on gets its operating mode set
    def test_climate_without_turn_on(self):
        attrs = {"supported_features": 1, "hvac_modes": ["off", "heat_cool"]}
        self.assertEqual(vk.action("climate.car", attrs=attrs),
                         ("climate", "set_hvac_mode", {"entity_id": "climate.car", "hvac_mode": "heat_cool"}))
        self.assertEqual(vk.action("climate.car", stop=True, attrs=attrs),
                         ("climate", "set_hvac_mode", {"entity_id": "climate.car", "hvac_mode": "off"}))
        with_turn_on = {"supported_features": 1 | 128 | 256, "hvac_modes": ["off", "heat"]}
        self.assertEqual(vk.action("climate.car", attrs=with_turn_on), ("climate", "turn_on", {"entity_id": "climate.car"}))
        self.assertEqual(vk.action("climate.car", attrs={}), ("climate", "turn_on", {"entity_id": "climate.car"}))
        self.assertEqual(vk.action("climate.car", attrs={"supported_features": 1, "hvac_modes": ["off"]}),
                         ("climate", "turn_on", {"entity_id": "climate.car"}))


class NoBrandTests(unittest.TestCase):
    def test_no_maker_names_in_the_module(self):
        import re
        text = (Path(vk.__file__)).read_text(encoding="utf-8").lower()
        for name in ("mercedes", "bmw", "mini", "tesla", "volkswagen", "mbapi", "eqb", "countryman"):
            self.assertIsNone(re.search(rf"\b{name}", text), name)


class ModeChoiceTests(unittest.TestCase):
    """Select "Pre-climatise at" in the dashboard (always / cold): start value from the form, then the user's choice."""

    def test_choices(self):
        self.assertEqual(vk.CHOICES, ["always", "cold"])

    def test_start_value(self):
        self.assertEqual(vk.start_choice(None, "cold"), "cold")        # nothing restored: the form
        self.assertEqual(vk.start_choice(None, None), "always")
        self.assertEqual(vk.start_choice("cold", "always"), "cold")    # restored wins over the form
        self.assertIsNone(vk.start_choice(None, "off"))               # old form value off: keeps following the form
        self.assertIsNone(vk.start_choice("unknown", "off"))
        self.assertEqual(vk.start_choice("always", "off"), "always")   # chosen once in the dashboard: that counts

    def test_effective_mode(self):
        self.assertEqual(vk.effective_mode(None, "off"), "off")       # behaviour of the old form value unchanged
        self.assertEqual(vk.effective_mode(None, None), "always")
        self.assertEqual(vk.effective_mode("cold", "always"), "cold")
        self.assertEqual(vk.effective_mode("always", "off"), "always")


class TimelineTests(unittest.TestCase):
    """Entries in the latest messages, the timeline and the logbook (0.11.0): switched on/off, planned, started, skipped
    (with the reason), ended/stopped; once per departure, never in every run."""

    PLAN_AT = DEP - timedelta(hours=2)

    def test_switch_text(self):
        self.assertEqual(vk.switch_text(True, True), "Vorklimatisieren (experimentell) eingeschaltet.")
        self.assertEqual(vk.switch_text(False, True), "Vorklimatisieren (experimentell) ausgeschaltet.")
        self.assertEqual(vk.switch_text(True, False), "Pre-climatising (experimental) switched on.")
        self.assertEqual(vk.switch_text(False, False), "Pre-climatising (experimental) switched off.")

    def test_planned_once_with_departure_and_start(self):
        out = decide(self.PLAN_AT)
        text, said = vk.log_step(out, None, self.PLAN_AT, True)
        self.assertEqual(text, "Vorklimatisieren geplant: Abfahrt 07:30, Start 07:00.")
        self.assertEqual(vk.log_step(decide(self.PLAN_AT + timedelta(minutes=5)), said, self.PLAN_AT, True)[0], None)
        text, _ = vk.log_step(out, None, self.PLAN_AT, False)
        self.assertEqual(text, "Pre-climatising planned: departure 07:30, start 07:00.")

    def test_planned_for_another_day_names_the_day(self):
        now = DEP - timedelta(hours=20)   # the evening before
        self.assertEqual(vk.log_step(decide(now), None, now, True)[0],
                         "Vorklimatisieren geplant: Abfahrt morgen 07:30, Start morgen 07:00.")
        self.assertEqual(vk.log_step(decide(now), None, now, False)[0],
                         "Pre-climatising planned: departure tomorrow 07:30, start tomorrow 07:00.")
        far = DEP - timedelta(hours=30)   # within 36 h: the date is named
        self.assertIn("morgen 07:30", vk.log_step(decide(far), None, far, True)[0])
        far = DEP - timedelta(hours=35, minutes=30)
        self.assertIn("15.12. 07:30", vk.log_step(decide(far), None, far, True)[0])

    def test_two_departures_do_not_reset_each_other(self):
        # field 14.12.2026: a calendar trip in three days and tomorrow's learned departure alternate: each told once
        a, b = DEP, DEP + timedelta(days=1, hours=2)
        now = DEP - timedelta(hours=10)
        _, said = vk.log_step(decide(now, departure=a), None, now, True)
        text, said = vk.log_step(decide(now, departure=b), said, now, True)
        self.assertIn("geplant", text)
        for dep in (a, b, a, b):
            self.assertIsNone(vk.log_step(decide(now, departure=dep), said, now, True)[0])
        for k in range(5):   # only the last four are kept
            _, said = vk.log_step(decide(now, departure=a + timedelta(hours=2 * (k + 1))), said, now, True)
        self.assertEqual(len(said["deps"]), 4)
        self.assertIn("geplant", vk.log_step(decide(now, departure=a), said, now, True)[0])

    def test_an_old_stored_said_is_still_read(self):
        old = {"dep": DEP.isoformat(), "said": ["planned"]}   # before: one departure per car
        now = DEP - timedelta(hours=2)
        self.assertIsNone(vk.log_step(decide(now), vk.said_from_store({"sub": old})["sub"], now, True)[0])
        both = vk.said_started(DEP + timedelta(days=1), old)
        self.assertIsNone(vk.log_step(decide(now), both, now, True)[0])
        mixed = {"deps": [old, "x", {"dep": 5}]}
        self.assertEqual(vk.said_from_store({"sub": mixed})["sub"]["deps"], [old])

    def test_skipped_once_with_the_reason(self):
        now = DEP - timedelta(minutes=20)
        for kw, de, en in (({"plugged": False}, "Auto nicht angesteckt", "car not plugged in"),
                           ({"home": False}, "Auto nicht zu Hause", "car not at home"),
                           ({"driving": True}, "Auto fährt", "car is driving"),
                           ({"mode": "cold", "temp_c": 5.0}, "zu warm (5 °C, Schwelle 0 °C)", "too warm (5 °C, threshold 0 °C)"),
                           ({"mode": "cold", "temp_c": None}, "Außentemperatur unbekannt", "outdoor temperature unknown")):
            with self.subTest(kw=kw):
                out = decide(now, **kw)
                text, said = vk.log_step(out, None, now, True)
                self.assertEqual(text, f"Vorklimatisieren übersprungen (Abfahrt 07:30): {de}.")
                self.assertEqual(vk.log_step(out, None, now, False)[0], f"Pre-climatising skipped (departure 07:30): {en}.")
                self.assertIsNone(vk.log_step(decide(now + timedelta(minutes=5), **kw), said, now, True)[0])

    def test_skipped_after_planned_is_told(self):
        _, said = vk.log_step(decide(self.PLAN_AT), None, self.PLAN_AT, True)
        now = DEP - timedelta(minutes=25)
        self.assertIn("übersprungen", vk.log_step(decide(now, plugged=False), said, now, True)[0])

    def test_silent_states(self):
        now = DEP - timedelta(minutes=20)
        for out in (decide(now, enabled=False), decide(now, mode="off"), decide(now, action_state="missing"),
                    decide(now, departure=None), decide(now, source="learned"), decide(DEP + timedelta(minutes=1)),
                    decide(now, action_state="unavailable"), decide(now)):   # unavailable has its own message; start: started_text
            with self.subTest(out=out):
                self.assertIsNone(vk.log_step(out, None, now, True)[0])

    def test_new_departure_is_planned_again(self):
        _, said = vk.log_step(decide(self.PLAN_AT), None, self.PLAN_AT, True)
        nxt = DEP + timedelta(days=1)
        now = DEP + timedelta(hours=1)
        self.assertIn("geplant", vk.log_step(decide(now, departure=nxt), said, now, True)[0])

    def test_restart_roundtrip_same_departure_says_nothing(self):
        # field 14.12.2026: said kept in the store (JSON), read again after a restart: the same departure is not told again
        import json
        _, said = vk.log_step(decide(self.PLAN_AT), None, self.PLAN_AT, True)
        stored = json.loads(json.dumps({"preclim_log": {"sub": said}}))
        back = vk.said_from_store(stored.get("preclim_log"))
        later = self.PLAN_AT + timedelta(minutes=30)
        self.assertIsNone(vk.log_step(decide(later), back.get("sub"), later, True)[0])

    def test_said_from_store_drops_what_is_broken(self):
        self.assertEqual(vk.said_from_store(None), {})
        self.assertEqual(vk.said_from_store(["x"]), {})
        good = {"dep": DEP.isoformat(), "said": ["planned"]}
        self.assertEqual(vk.said_from_store({"a": good, "b": "x", "c": {"said": ["planned"]}, "d": {"dep": 5}}), {"a": good})

    def test_a_broken_said_is_no_error(self):
        text, said = vk.log_step(decide(self.PLAN_AT), ["planned"], self.PLAN_AT, True)
        self.assertIn("geplant", text)
        self.assertEqual(said["deps"][0]["said"], ["planned"])

    def test_a_departure_far_ahead_is_not_told_yet(self):
        # field 14.12.2026: at the start a departure three days ahead was told, seconds later tomorrow's; any source (the
        # second field test: it was a calendar trip)
        far = DEP - timedelta(hours=59)
        for src in ("learned", "calendar", "entity"):
            with self.subTest(src=src):
                self.assertEqual(vk.log_step(decide(far, source=src, learned_ok=True), None, far, True, source=src), (None, None))
        near = DEP - timedelta(hours=11)
        self.assertIn("morgen", vk.log_step(decide(near, source="learned", learned_ok=True), None, near, True,
                                            source="learned")[0])

    def test_the_kind_of_the_entry(self):
        # user 14.12.2026: a skip with a cause to fix or to know is a warning (orange), planned and the normal reasons stay info
        now = DEP - timedelta(minutes=20)
        for kw, kind in (({}, "info"), ({"plugged": False}, "warn"), ({"home": False}, "warn"),
                         ({"mode": "cold", "temp_c": None}, "warn"), ({"shared_plug": True}, "warn"),
                         ({"driving": True}, "info"), ({"mode": "cold", "temp_c": 5.0}, "info")):
            with self.subTest(kw=kw):
                self.assertEqual(vk.log_kind(decide(now, **kw)), kind)
        self.assertEqual(vk.log_kind(decide(self.PLAN_AT)), "info")

    def test_started_text(self):
        now = DEP - timedelta(minutes=29)
        self.assertEqual(vk.started_text(now, DEP, True), "Vorklimatisieren gestartet um 07:01 (Abfahrt 07:30).")
        self.assertEqual(vk.started_text(now, DEP, False), "Pre-climatising started at 07:01 (departure 07:30).")
        said = vk.said_started(DEP)
        self.assertIsNone(vk.log_step(decide(now + timedelta(minutes=5)), said, now, True)[0])

    def test_stop_reason_and_texts(self):
        done = {"dep": DEP.isoformat(), "state": "started", "moved": 2}
        self.assertEqual(vk.stop_reason(DEP - timedelta(minutes=10), done, enabled=False), "switched_off")
        self.assertEqual(vk.stop_reason(DEP + timedelta(minutes=16), done, enabled=True), "still_plugged")
        self.assertEqual(vk.stop_reason(DEP - timedelta(minutes=10), done, enabled=True), "moved")
        self.assertEqual(vk.stopped_text("switched_off", True), "Vorklimatisieren gestoppt: ausgeschaltet.")
        self.assertEqual(vk.stopped_text("still_plugged", True),
                         "Vorklimatisieren gestoppt: Auto nach der Abfahrtszeit noch angesteckt.")
        self.assertEqual(vk.stopped_text("moved", True), "Vorklimatisieren gestoppt: Abfahrt verschoben.")
        self.assertEqual(vk.stopped_text("moved", False), "Pre-climatising stopped: departure moved.")
        self.assertEqual(vk.stopped_text("still_plugged", False),
                         "Pre-climatising stopped: car still plugged in after the departure time.")
        self.assertEqual(vk.stopped_text("switched_off", False), "Pre-climatising stopped: switched off.")
        self.assertEqual(vk.ended_text(True), "Vorklimatisieren beendet: Auto abgesteckt oder losgefahren.")
        self.assertEqual(vk.ended_text(False), "Pre-climatising ended: car unplugged or left.")

    def test_b4_exactly_36_hours_ahead_is_told(self):
        # review 15.12.2026 B4: the edge of PLAN_TELL_AHEAD - exactly 36 h ahead is told, a minute more is not
        at = DEP - vk.PLAN_TELL_AHEAD
        for src in ("learned", "calendar", "entity"):
            with self.subTest(src=src):
                self.assertIsNotNone(vk.log_step(decide(at, source=src, learned_ok=True), None, at, True, source=src)[0])
                early = at - timedelta(minutes=1)
                self.assertEqual(vk.log_step(decide(early, source=src, learned_ok=True), None, early, True, source=src),
                                 (None, None))

    def test_b2_already_left_today_is_no_warning(self):
        # review 15.12.2026 B2: Tuesday departures 06:40, 07:50, 07:51, 07:55, 07:52 - median 07:51, start 07:21. The car was
        # unplugged at 06:40 today and has left: no orange "not plugged in" for a departure that is gone, no entry at all
        dep = DEP.replace(hour=7, minute=51)
        now = dep - timedelta(minutes=30)
        pulled = [dep.replace(hour=6, minute=40)]
        for home in (False, None):
            with self.subTest(home=home):
                out = decide(now, departure=dep, pulled=pulled, plugged=False, home=home)
                self.assertEqual((out["state"], out["reason"]), ("skipped", "left"))
                self.assertEqual(vk.log_kind(out), "info")
                self.assertEqual(vk.log_step(out, None, now, True), (None, None))
        out = decide(now, departure=dep, pulled=pulled, plugged=False, home=False, driving=True)
        self.assertEqual(out["reason"], "left")

    def test_b2_a_cause_to_fix_stays_orange(self):
        dep = DEP.replace(hour=7, minute=51)
        now = dep - timedelta(minutes=30)
        pulled = [dep.replace(hour=6, minute=40)]
        # the car stands at home and is not plugged in (location says home): a cause to fix
        out = decide(now, departure=dep, pulled=pulled, plugged=False, home=True)
        self.assertEqual((out["reason"], vk.log_kind(out)), ("not_plugged", "warn"))
        # unplugged yesterday evening, no pull today: as before
        for home, reason in ((None, "not_plugged"), (False, "not_home")):
            out = decide(now, departure=dep, pulled=[dep - timedelta(hours=12)], plugged=False, home=home)
            self.assertEqual((out["reason"], vk.log_kind(out)), (reason, "warn"))
        # unplugged at (or after) the start: as before
        out = decide(now, departure=dep, pulled=[now], plugged=False, home=None)
        self.assertEqual(out["reason"], "not_plugged")
        # plugged in again after the pull: starts; no pulls given: as before
        self.assertEqual(decide(now, departure=dep, pulled=pulled, plugged=True)["state"], "start")
        self.assertEqual(decide(now, departure=dep, plugged=False, home=None)["reason"], "not_plugged")
        # a shared plug without a location and unknown temperature stay what they were
        self.assertEqual(decide(now, departure=dep, pulled=[dep - timedelta(hours=12)], shared_plug=True, home=None)["reason"],
                         "shared_plug")


def _at(day, hour, tz):
    m = int(round(float(hour) * 60.0))
    return datetime(day.year, day.month, day.day, min(23, m // 60), m % 60, tzinfo=tz)


def _plan(early, preclim, samples=5, share=1.0, days=(0, 1, 2, 3, 4)):
    """A plan per weekday (Mon-Fri driven): early departure for charging, the pre-climatising one."""
    from types import SimpleNamespace

    def plan(wd):
        if wd not in days:
            return SimpleNamespace(departure_early=None, departure_hour=None, departure_preclim=None, samples=0, drive_share=0.0)
        return SimpleNamespace(departure_early=early, departure_hour=early, departure_preclim=preclim, samples=samples,
                               drive_share=share)
    return plan


class LearnedDepartureTests(unittest.TestCase):
    """Review B1 (0.11.0 end state): the pre-climatising departure of a learned source comes from the model itself, not from the
    day of the early departure (that one is already "tomorrow" once it is over)."""

    THU = datetime(2026, 12, 10, 0, 0, tzinfo=TZ)   # a Thursday

    def dep(self, now, plan):
        return vk.learned_departure(now, plan, _at, days=7, min_samples=3, min_share=0.5)

    def test_after_the_early_departure_today_still_counts(self):
        plan = _plan(7.0, 7.75)   # early 07:00 (charging), pre-climatising 07:45
        now = self.THU.replace(hour=7, minute=5)
        self.assertEqual(self.dep(now, plan), self.THU.replace(hour=7, minute=45))

    def test_and_it_starts_at_07_15(self):
        plan = _plan(7.0, 7.75)
        now = self.THU.replace(hour=7, minute=15)
        dep = self.dep(now, plan)
        out = decide(now, departure=dep, source="learned", learned_ok=True, lead_min=30)
        self.assertEqual(out["state"], "start")
        self.assertEqual(dep, self.THU.replace(hour=7, minute=45))
        before = self.THU.replace(hour=6, minute=55)
        self.assertEqual(decide(before, departure=self.dep(before, plan), source="learned", learned_ok=True)["state"], "planned")

    def test_after_the_preclim_departure_the_next_day(self):
        plan = _plan(7.0, 7.75)
        now = self.THU.replace(hour=7, minute=50)
        self.assertEqual(self.dep(now, plan), datetime(2026, 12, 11, 7, 45, tzinfo=TZ))   # Friday

    def test_weekend_skipped_and_without_preclim_the_typical_one(self):
        plan = _plan(7.0, None)   # early and typical both 07:00 here
        now = datetime(2026, 12, 11, 8, 0, tzinfo=TZ)   # Friday after the departure
        self.assertEqual(self.dep(now, plan), datetime(2026, 12, 14, 7, 0, tzinfo=TZ))   # Monday

    def test_without_preclim_the_typical_not_the_early_one(self):
        # user 15.12.2026: pre-climatising aims at the typical departure; without a pre-climatising time the weekday's
        # typical one (median), not the early one of the charging plan
        from types import SimpleNamespace
        plan = lambda wd: SimpleNamespace(departure_early=7.0, departure_hour=7.85, departure_preclim=None,  # noqa: E731
                                          samples=5, drive_share=1.0)
        now = self.THU.replace(hour=5)
        self.assertEqual(self.dep(now, plan), self.THU.replace(hour=7, minute=51))

    def test_too_few_samples_or_rarely_driven_is_none(self):
        now = self.THU.replace(hour=5)
        self.assertIsNone(self.dep(now, _plan(7.0, 7.75, samples=2)))
        self.assertIsNone(self.dep(now, _plan(7.0, 7.75, share=0.4)))


class BlockedServiceTests(unittest.TestCase):
    """Review W1: the action of the car is never a service on Home Assistant or the system (form and run time)."""

    def test_form(self):
        for key_e, key_s in (("preclim_entity", "preclim_service"), ("preclim_stop_entity", "preclim_stop_service")):
            for s in ("homeassistant.restart", "recorder.purge", "plugwhen.charge_now", "script.reload"):
                self.assertEqual(vk.config_errors({key_e: "climate.car", key_s: s}), {key_s: "service_blocked"}, s)

    def test_never_called(self):
        self.assertIsNone(vk.action("climate.car", "homeassistant.restart"))
        self.assertIsNone(vk.action("climate.car", "automation.reload", stop=True))
        self.assertEqual(vk.action("climate.car", "script.preheat"), ("script", "preheat", {"entity_id": "climate.car"}))


if __name__ == "__main__":
    unittest.main()
