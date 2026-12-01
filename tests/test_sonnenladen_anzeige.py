"""L11 (KONZEPT_ALLE_WALLBOXEN, J) display: the select "sun charging" per car (only sun / sun plus minimum current), default only
sun, restored after a restart, a tile in the settings, names in both languages, and the evcc hint in the card "Plan for evcc"
(only a hint, nothing is changed in evcc). select.py imports Home Assistant, so it is read as source."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
sys.path.append(str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dashboard import ENTITY_KEYS, TEXT, build_views  # noqa: E402
from test_dashboard_pause import cards  # noqa: E402

CAR = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
NAMES = {"de": ("Sonnenladen", "Nur Sonne", "Sonne plus Mindeststrom"), "en": ("Sun charging", "Only sun", "Sun plus minimum current")}


class SelectTests(unittest.TestCase):
    def test_entity_and_settings_tile(self):
        self.assertEqual(ENTITY_KEYS["sun_charge"], "select")
        for lang, (name, _a, _b) in NAMES.items():
            settings = cards(build_views(CAR, lang), "einstellungen")
            tile = [c for c in settings if c.get("entity") == "select.car_sun_charge"]
            self.assertEqual([(t["type"], t["name"]) for t in tile], [("tile", name)])

    def test_names(self):
        for lang, (name, only, plus) in NAMES.items():
            t = json.loads((ROOT / f"translations/{lang}.json").read_text(encoding="utf-8"))["entity"]["select"]["sun_charge"]
            self.assertEqual((t["name"], t["state"]["sun_only"], t["state"]["sun_min"]), (name, only, plus))
        s = json.loads((ROOT / "strings.json").read_text(encoding="utf-8"))["entity"]["select"]["sun_charge"]
        self.assertEqual(set(s["state"]), {"sun_only", "sun_min"})

    def test_default_only_sun_and_restored(self):
        src = (ROOT / "select.py").read_text(encoding="utf-8")
        body = src[src.index("class SunChargeSelect"):]
        body = body[:body.find("\nclass ", 1)]
        self.assertIn('super().__init__(plug, vehicle, "sun_charge")', body)
        self.assertIn("last.state in SUN_CHOICES else SUN_DEFAULT", body)
        self.assertIn("SunChargeSelect(plug, v)", src)

    def test_the_evcc_hint_in_both_languages(self):
        for lang in ("de", "en"):
            for key in ("ep_sun_minpv", "ep_sun_pv"):
                self.assertIn("{n}", TEXT[lang][key], (lang, key))
        self.assertIn("ck.sun_hint == 'minpv'", json.dumps(build_views(CAR, "de")))


if __name__ == "__main__":
    unittest.main()
