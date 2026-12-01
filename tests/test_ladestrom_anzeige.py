"""Charging current to the planned power (Sonnenausbau H), switch and display only:

* the switch "charging current to plan" per car, default off, the last state after a restart, a tile in the settings;
* the plan sensor carries `current` = {entity, written_a, orig_a, window_until, why}, kept out of the recorder;
* the card "Ready to switch?" gets whether the switch is on (`current_plan`);
* names in strings.json and both translations; no message for it.

sensor.py and switch.py import Home Assistant, so they are read as source as in test_mischbetrieb_anzeige.py."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
sys.path.append(str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dashboard import ENTITY_KEYS, build_views  # noqa: E402
from test_dashboard_pause import cards  # noqa: E402
from test_unrecorded import unrecorded  # noqa: E402

CAR = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
NAMES = {"de": "Ladestrom zur Planung", "en": "Charging current to plan"}


class SwitchTests(unittest.TestCase):
    def test_entity_and_settings_tile(self):
        self.assertEqual(ENTITY_KEYS["current_plan"], "switch")
        for lang, name in NAMES.items():
            settings = cards(build_views(CAR, lang), "einstellungen")
            tile = [c for c in settings if c.get("entity") == "switch.car_current_plan"]
            self.assertEqual([(t["type"], t["name"]) for t in tile], [("tile", name)])

    def test_older_ids_still_build(self):
        old = [{"name": "Car", "ids": {k: v for k, v in CAR[0]["ids"].items() if k != "current_plan"}}]
        self.assertNotIn("switch.car_current_plan", json.dumps(build_views(old, "de")))

    def test_names(self):
        for name in ("strings.json", "translations/en.json", "translations/de.json"):
            t = json.loads((ROOT / name).read_text(encoding="utf-8"))
            with self.subTest(file=name):
                self.assertTrue(t["entity"]["switch"]["current_plan"]["name"])
                self.assertTrue(t["entity"]["sensor"]["charge_plan"]["state_attributes"]["current"]["name"])
        for lang, name in NAMES.items():
            t = json.loads((ROOT / f"translations/{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual(t["entity"]["switch"]["current_plan"]["name"], name)

    def test_default_off_and_restored(self):
        src = (ROOT / "switch.py").read_text(encoding="utf-8")
        self.assertIn("class CurrentPlanSwitch", src)
        body = src[src.index("class CurrentPlanSwitch"):]
        nxt = body.find("\nclass ", 1)
        body = body[:nxt] if nxt > 0 else body
        self.assertIn('super().__init__(plug, vehicle, "current_plan")', body)
        self.assertIn('last is not None and last.state == "on"', body)   # default off, the last state after a restart
        self.assertIn("CurrentPlanSwitch(plug, v)", src)


class SensorTests(unittest.TestCase):
    def test_the_attribute_on_the_plan_sensor_out_of_the_recorder(self):
        self.assertIn("current", unrecorded("sensor.py", "ChargePlanSensor"))
        src = (ROOT / "sensor.py").read_text(encoding="utf-8")
        self.assertIn('"current": v.amps', src)
        self.assertIn('"current_plan": bool(getattr(self.vehicle, "current_plan", False))', src)

    def test_no_message_for_it(self):
        for module in ("messages.py", "notice.py"):
            src = (ROOT / module).read_text(encoding="utf-8")
            self.assertNotIn("current_plan", src, module)
            self.assertNotIn("Ladestrom", src, module)


if __name__ == "__main__":
    unittest.main()
