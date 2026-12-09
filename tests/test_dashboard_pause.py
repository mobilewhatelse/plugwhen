"""Dashboard (0.11.0): pause, link with the guard, "Charge now" per car, "Message: charge done" per car - DE and EN.

Case 15 of KONZEPT_PAUSE_KOPPLUNG section 8 on Plugwhen's side (entities complete, the line "Pause until HH:MM" only while a pause
runs, "at the same time in the guard" only when linked)."""

from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
sys.path.append(str(ROOT))

from dashboard import ENTITY_KEYS, MAIN_KEYS, build_views  # noqa: E402

CAR = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
MAIN = {k: f"{d}.plugwhen_{k}" for k, d in MAIN_KEYS.items()}


def _jinja2():
    """jinja2 or a clean skip: GitHub's runner and python:3.13-slim have no jinja2 (and no Home Assistant)."""
    try:
        import jinja2
    except ImportError:
        raise unittest.SkipTest("jinja2 not installed") from None
    return jinja2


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


def render(content: str, attrs: dict, state: str = "2h") -> str:
    jinja2 = _jinja2()

    ent = type("E", (), {"attributes": attrs, "state": state})()

    class States:
        def __call__(self, eid):
            return state

        def __getattr__(self, domain):
            return type("D", (), {"__getattr__": lambda self, name: ent})()

    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    env.filters.update(as_datetime=datetime.fromisoformat, as_local=lambda v: v)
    return env.from_string(content).render(states=States(), state_attr=lambda e, a: None)


class PauseDashboardTests(unittest.TestCase):
    def test_entity_lists(self):
        self.assertEqual((ENTITY_KEYS["boost"], ENTITY_KEYS["notify_done"]), ("button", "switch"))
        self.assertEqual((MAIN_KEYS["pause"], MAIN_KEYS["pause_coupled"]), ("select", "switch"))
        init = (ROOT / "__init__.py").read_text(encoding="utf-8")
        self.assertIn("for k, d in MAIN_KEYS.items()", init)   # the dashboard service looks them up

    def test_charge_now_on_today_only_where_plugwhen_switches(self):
        for lang, name in (("de", "Jetzt laden"), ("en", "Charge now")):
            today = cards(build_views(CAR, lang), "plugwhen")
            cond = [c for c in today if c["type"] == "conditional" and c["card"].get("entity") == "button.car_boost"]
            self.assertEqual(len(cond), 1)
            self.assertEqual(cond[0]["conditions"], [{"condition": "state", "entity": "select.car_mode", "state": ["direct", "evcc"]}])
            tile = cond[0]["card"]
            self.assertEqual((tile["type"], tile["name"]), ("tile", name))
            self.assertEqual(tile["tap_action"], {"action": "perform-action", "perform_action": "button.press",
                                                  "target": {"entity_id": "button.car_boost"}})

    def test_charge_done_switch_in_the_settings(self):
        for lang, name in (("de", "Meldung: Ladung fertig"), ("en", "Message: charge done")):
            settings = cards(build_views(CAR, lang), "einstellungen")
            tile = [c for c in settings if c.get("entity") == "switch.car_notify_done"]
            self.assertEqual([(t["type"], t["name"]) for t in tile], [("tile", name)])

    def test_older_ids_still_build(self):
        old = [{"name": "Car", "ids": {k: v for k, v in CAR[0]["ids"].items() if k not in ("boost", "notify_done")}}]
        text = json.dumps(build_views(old, "de", main_ids={k: MAIN[k] for k in ("feedback_text", "feedback_send", "share_usage")}))
        self.assertNotIn("button.car_boost", text)
        self.assertNotIn("notify_done", text)
        self.assertNotIn("plugwhen_pause", text)

    def test_pause_in_the_settings_and_the_link_only_with_the_guard(self):
        for lang, head, link in (("de", "Pause", "Pause mit Wächter koppeln"), ("en", "Pause", "Link pause with Guard")):
            for waechter in (True, False):
                settings = cards(build_views(CAR, lang, main_ids=MAIN, waechter=waechter), "einstellungen")
                self.assertTrue([c for c in settings if c["type"] == "heading" and c["heading"] == head])
                sel = [c for c in settings if c.get("entity") == MAIN["pause"]]
                self.assertEqual(sel[0]["features"], [{"type": "select-options"}])
                coupled = [c for c in settings if c.get("entity") == MAIN["pause_coupled"]]
                self.assertEqual([c["name"] for c in coupled], [link] if waechter else [])

    def test_pause_line_on_today_only_while_it_runs(self):
        for lang, want, partner in (("de", "**Pause bis 21:00**", ", gleichzeitig im Wächter"),
                                    ("en", "**Pause until 21:00**", ", at the same time in the guard")):
            today = build_views(CAR, lang, main_ids=MAIN, waechter=True)[0]["sections"]
            cond = today[0]["cards"][0]   # first on Today
            self.assertEqual(cond["conditions"], [{"condition": "state", "entity": MAIN["pause"], "state_not": "off"}])
            content = cond["card"]["content"]
            self.assertTrue(content.startswith("{% if states.select.plugwhen_pause"))   # waits for the select
            try:
                import jinja2  # noqa: F401
            except ImportError:
                self.skipTest("jinja2 not installed")
            attrs = {"pause_until": "2027-01-04T21:00:00+01:00", "pause_set_at": "2027-01-04T20:00:00+01:00",
                     "pause_source": "hand", "pause_partner": False}
            alone = render(content, attrs)
            self.assertIn(want, alone)
            self.assertNotIn(partner, alone)
            self.assertIn(want + partner, render(content, {**attrs, "pause_partner": True}))
            self.assertEqual(render(content, {}, "off"), "")
            self.assertEqual(render(content, {}, "unavailable"), "")

    def test_without_the_main_ids_no_pause(self):
        text = json.dumps(build_views(CAR, "de"), ensure_ascii=False)
        self.assertNotIn("plugwhen_pause", text)
        self.assertNotIn("Pause bis", text)

    def test_texts_in_du_form(self):
        views = build_views(CAR, "de", main_ids=MAIN, waechter=True)
        text = json.dumps([views[0]["sections"][0], views[2]["sections"][2]], ensure_ascii=False)   # the line and the group
        self.assertIn("Für Gäste oder eine Party", text)
        for word in (" Sie ", " Ihre ", " Ihnen "):
            self.assertNotIn(word, text)


class EntityTranslationTests(unittest.TestCase):
    FILES = {"strings": ROOT / "strings.json", "en": ROOT / "translations" / "en.json", "de": ROOT / "translations" / "de.json"}

    def test_names_and_states(self):
        for name, path in self.FILES.items():
            e = json.loads(path.read_text(encoding="utf-8"))["entity"]
            with self.subTest(file=name):
                self.assertEqual(sorted(e["select"]["pause"]["state"]), sorted(["off", "1h", "2h", "4h", "8h", "24h"]))
                for dom, key in (("switch", "pause_coupled"), ("switch", "notify_done"), ("button", "boost")):
                    self.assertTrue(e[dom][key]["name"])
        de = json.loads(self.FILES["de"].read_text(encoding="utf-8"))["entity"]
        self.assertEqual(de["button"]["boost"]["name"], "Jetzt laden")
        self.assertEqual(de["switch"]["notify_done"]["name"], "Meldung: Ladung fertig")


if __name__ == "__main__":
    unittest.main()
