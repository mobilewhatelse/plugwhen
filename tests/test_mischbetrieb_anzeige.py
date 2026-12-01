"""Mixed mode of a next-trip wallbox, display only (V3, docs: KONZEPT_SONNENAUSBAU_E_H, E 3 "Anzeige"):

* the plan sensor carries `mix` = {state: sun|grid|net|base|off, since, flip_at, dwell_until, ...}, kept out of the recorder;
* the views "today" and "plan" show one line: "Sun: Eco until 15:00", "Grid in Default from 02:15", "Safety net Next Trip from
  05:28" (or "is on"), nothing in the state off or without the attribute (an older state);
* names of the attribute and its states in strings.json and both translations; no message for it.

sensor.py imports Home Assistant, so it is read as source (ast) as in test_unrecorded.py."""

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
from test_vorhalt_anzeige import render  # noqa: E402

CAR = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
STATES = {"sun", "grid", "net", "base", "off"}
MIX = {"state": "sun", "since": "2027-04-15T10:15:00+02:00", "flip_at": "2027-04-16T03:59:00+02:00", "dwell_until": None,
       "sun_until": "2027-04-15T15:00:00+02:00", "grid_from": "2027-04-16T02:15:00+02:00",
       "modes": {"sun": "Eco", "grid": "Default", "trip": "Next Trip"}}


def markdowns(lang: str, path: str) -> list[str]:
    return [c["content"] for c in cards(build_views(CAR, lang), path) if c["type"] == "markdown" and "'mix'" in c["content"]]


class SensorTests(unittest.TestCase):
    def test_the_attribute_on_the_plan_sensor_out_of_the_recorder(self):
        self.assertIn("mix", unrecorded("sensor.py", "ChargePlanSensor"))
        self.assertIn('"mix"', (ROOT / "sensor.py").read_text(encoding="utf-8"))

    def test_no_message_for_it(self):
        for module in ("messages.py", "notice.py"):
            src = (ROOT / module).read_text(encoding="utf-8")
            self.assertNotIn("mix", src, module)
            self.assertNotIn("Mischbetrieb", src, module)


class DashboardTests(unittest.TestCase):
    LINES = {"de": ("Sonne: Eco bis 15:00.", "Netz in Default ab 02:15.", "Sicherheitsnetz Next Trip ab 03:59.", "Sicherheitsnetz Next Trip ist an."),
             "en": ("Sun: Eco until 15:00.", "Grid in Default from 02:15.", "Safety net Next Trip from 03:59.", "Safety net Next Trip is on.")}

    def test_one_line_on_today_and_in_the_plan(self):
        for lang, (sun, grid, net, on) in self.LINES.items():
            today, plan = markdowns(lang, "plugwhen"), markdowns(lang, "einstellungen")
            self.assertEqual((len(today), len(plan)), (1, 1), lang)
            for content in today + plan:
                base = {"today": {"title": "T", "text": "x"}, "wallbox_decides": True}
                text = render(content, {**base, "mix": MIX})
                for w in (sun, grid, net):
                    self.assertIn(w, text, lang)
                self.assertNotIn(on, text)
                text = render(content, {**base, "mix": {**MIX, "state": "base", "sun_until": None}})
                self.assertNotIn(sun, text)
                self.assertIn(grid, text)
                text = render(content, {**base, "mix": {**MIX, "state": "net", "grid_from": None}})
                self.assertIn(on, text)
                self.assertNotIn(grid, text)
                self.assertNotIn(net, text)
                for m in (None, {"state": "off"}, {**MIX, "state": "off"}):
                    text = render(content, {**base, "mix": m})
                    for w in (sun, grid, net, on):
                        self.assertNotIn(w, text, (lang, m))
                self.assertNotIn(sun, render(content, base))   # an older state without the attribute


class TranslationTests(unittest.TestCase):
    def test_name_and_states_of_the_attribute(self):
        for name in ("strings.json", "translations/en.json", "translations/de.json"):
            t = json.loads((ROOT / name).read_text(encoding="utf-8"))
            mix = t["entity"]["sensor"]["charge_plan"]["state_attributes"]["mix"]
            with self.subTest(file=name):
                self.assertTrue(mix["name"])
                self.assertEqual(set(mix["state"]), STATES)
        de = json.loads((ROOT / "translations/de.json").read_text(encoding="utf-8"))
        self.assertEqual(de["entity"]["sensor"]["charge_plan"]["state_attributes"]["mix"]["name"], "Mischbetrieb")


class SwitchTests(unittest.TestCase):
    """The switch "mixed mode" per car (default on; only the mode direct with a next-trip wallbox uses it)."""

    def test_entity_and_settings_tile(self):
        self.assertEqual(ENTITY_KEYS["mix_mode"], "switch")
        for lang, name in (("de", "Mischbetrieb"), ("en", "Mixed mode")):
            settings = cards(build_views(CAR, lang), "einstellungen")
            tile = [c for c in settings if c.get("entity") == "switch.car_mix_mode"]
            self.assertEqual([(t["type"], t["name"]) for t in tile], [("tile", name)])

    def test_older_ids_still_build(self):
        old = [{"name": "Car", "ids": {k: v for k, v in CAR[0]["ids"].items() if k != "mix_mode"}}]
        self.assertNotIn("mix_mode", json.dumps(build_views(old, "de")))

    def test_names(self):
        for name in ("strings.json", "translations/en.json", "translations/de.json"):
            t = json.loads((ROOT / name).read_text(encoding="utf-8"))
            self.assertTrue(t["entity"]["switch"]["mix_mode"]["name"], name)
        de = json.loads((ROOT / "translations/de.json").read_text(encoding="utf-8"))
        self.assertEqual(de["entity"]["switch"]["mix_mode"]["name"], "Mischbetrieb")

    def test_default_on_and_restored(self):
        src = (ROOT / "switch.py").read_text(encoding="utf-8")
        self.assertIn("class MixModeSwitch", src)
        body = src[src.index("class MixModeSwitch"):]
        nxt = body.find("\nclass ", 1)
        body = body[:nxt] if nxt > 0 else body
        self.assertIn('super().__init__(plug, vehicle, "mix_mode")', body)
        self.assertIn('last is None or last.state != "off"', body)   # default on, the last state after a restart
        self.assertIn("MixModeSwitch(plug, v)", src)


if __name__ == "__main__":
    unittest.main()
