"""Dashboard: pre-climatising (0.11.0, experimental) - the switch, the threshold and one status line in the settings."""

from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
sys.path.append(str(ROOT))

from dashboard import ENTITY_KEYS, build_views  # noqa: E402

CAR = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
SW = "switch.car_preclim"


def cards(views, path=None):
    out = []

    def walk(x):
        if isinstance(x, dict):
            if "type" in x:
                out.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk([v for v in views if path is None or v["path"] == path])
    return out


def status_card(lang):
    return [c for c in cards(build_views(CAR, lang), "einstellungen") if c.get("type") == "markdown" and SW in c.get("content", "")]


def render(content: str, attrs: dict, on: bool = True) -> str:
    try:
        import jinja2
    except ImportError:
        raise unittest.SkipTest("jinja2 not installed")
    if jinja2 is None:
        raise unittest.SkipTest("jinja2 not installed")
    ent = type("E", (), {"attributes": attrs, "state": "on" if on else "off"})()
    env = jinja2.Environment(undefined=jinja2.ChainableUndefined)
    env.filters.update(as_datetime=datetime.fromisoformat, as_local=lambda v: v)
    return env.from_string(content).render(states={SW: ent}, is_state=lambda e, s: (e == SW and s == ent.state)).strip()


class PreclimDashboardTests(unittest.TestCase):
    def test_entity_keys(self):
        self.assertEqual((ENTITY_KEYS["preclim"], ENTITY_KEYS["preclim_threshold"], ENTITY_KEYS["preclim_mode"]),
                         ("switch", "number", "select"))

    def test_mode_below_the_switch_threshold_only_when_cold(self):
        for lang, name in (("de", "Vorklimatisieren bei"), ("en", "Pre-climatise at")):
            settings = [c for c in cards(build_views(CAR, lang), "einstellungen") if c["type"] in ("tile", "conditional", "markdown")]
            i = next(n for n, c in enumerate(settings) if c.get("entity") == SW)
            self.assertEqual((settings[i + 1]["entity"], settings[i + 1]["name"]), ("select.car_preclim_mode", name))
            cond = settings[i + 2]
            self.assertEqual(cond["type"], "conditional")
            self.assertEqual(cond["conditions"], [{"condition": "state", "entity": "select.car_preclim_mode", "state": "cold"}])
            self.assertEqual(cond["card"]["entity"], "number.car_preclim_threshold")

    def test_without_the_select_the_threshold_stays_visible(self):
        old = [{"name": "Car", "ids": {k: v for k, v in CAR[0]["ids"].items() if k != "preclim_mode"}}]
        settings = cards(build_views(old, "de"), "einstellungen")
        self.assertFalse([c for c in settings if c.get("type") == "conditional" and "preclim" in json.dumps(c)])
        self.assertTrue([c for c in settings if c.get("entity") == "number.car_preclim_threshold"])

    def test_switch_and_threshold_in_the_settings(self):
        for lang, name in (("de", "Vorklimatisieren (experimentell)"), ("en", "Pre-climatise (experimental)")):
            settings = cards(build_views(CAR, lang), "einstellungen")
            tile = [c for c in settings if c.get("entity") == SW]
            self.assertEqual([(t["type"], t["name"]) for t in tile], [("tile", name)])
            self.assertTrue([c for c in settings if c.get("entity") == "number.car_preclim_threshold"])
            self.assertEqual(len(status_card(lang)), 1)

    def test_older_ids_still_build(self):
        old = [{"name": "Car", "ids": {k: v for k, v in CAR[0]["ids"].items() if not k.startswith("preclim")}}]
        self.assertNotIn("preclim", json.dumps(build_views(old, "de")))

    def test_status_lines(self):
        content = status_card("de")[0]["content"]
        self.assertIn("geplant um 07:00", render(content, {"status": "planned", "start_at": "2026-12-15T07:00:00+01:00"}))
        self.assertIn("gestartet", render(content, {"status": "started"}))
        self.assertIn("kein weiterer Versuch", render(content, {"status": "failed"}))
        self.assertIn("Temperatur unbekannt", render(content, {"status": "skipped", "reason": "temp_unknown"}))
        self.assertIn("wärmer als die Schwelle", render(content, {"status": "skipped", "reason": "warm"}))
        self.assertIn("Stecker", render(content, {"status": "skipped", "reason": "not_plugged"}))
        self.assertIn("Keine Start-Aktion", render(content, {"status": "off", "reason": "no_action"}))
        self.assertEqual(render(content, {"status": "off", "reason": "switched_off"}, on=False), "")
        # review 09.12.2026: stopped (W2), pause (K4), unsupported entity (K5), unavailable is tried again (M2)
        self.assertIn("gestoppt", render(content, {"status": "stopped"}))
        self.assertIn("Pause", render(content, {"status": "off", "reason": "paused"}))
        self.assertIn("kann ohne Aktion", render(content, {"status": "off", "reason": "unsupported"}))
        self.assertIn("neuer Versuch", render(content, {"status": "skipped", "reason": "unavailable"}))
        en = status_card("en")[0]["content"]
        self.assertIn("stopped", render(en, {"status": "stopped"}))
        self.assertIn("pause", render(en, {"status": "off", "reason": "paused"}).lower())
        self.assertIn("cannot be started", render(en, {"status": "off", "reason": "unsupported"}))
        self.assertIn("tried again", render(en, {"status": "skipped", "reason": "unavailable"}))
        self.assertIn("temperature unknown", render(en, {"status": "skipped", "reason": "temp_unknown"}))
        self.assertIn("planned at 07:00", render(en, {"status": "planned", "start_at": "2026-12-15T07:00:00+01:00"}))
        # review 15.12.2026 B2: the car has left already
        self.assertIn("Auto ist schon unterwegs", render(content, {"status": "skipped", "reason": "left"}))
        self.assertIn("car has already left", render(en, {"status": "skipped", "reason": "left"}))


if __name__ == "__main__":
    unittest.main()
