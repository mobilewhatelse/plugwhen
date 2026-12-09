"""Start lead for an expected throttling, display only (decision of the user 01.12.2026: on the dashboard, no message).

* the plan sensor carries `throttle_lead_min`, `p_eff_kw` and `throttle_reason`, kept out of the recorder;
* the views "today" and "plan" show "Start {n} min earlier because throttling is expected" only while the lead is above 0;
* names of the attributes in strings.json and both translations; no message text for it.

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


def _jinja2():
    """jinja2 or a clean skip: GitHub's runner and python:3.13-slim have no jinja2 (and no Home Assistant)."""
    try:
        import jinja2
    except ImportError:
        raise unittest.SkipTest("jinja2 not installed") from None
    return jinja2


def render(content: str, attrs: dict) -> str:
    """Strictly, with the same attributes for every entity (states.x.attributes and state_attr)."""
    jinja2 = _jinja2()
    from datetime import datetime

    ent = type("E", (), {"attributes": attrs, "state": "direct"})()

    class States:
        def __call__(self, eid):
            return "direct"

        def __getattr__(self, domain):
            return type("D", (), {"__getattr__": lambda self, name: ent})()

    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    env.filters.update(as_datetime=datetime.fromisoformat, as_local=lambda v: v, urlencode=lambda v: v)
    return env.from_string(content).render(states=States(), state_attr=lambda e, a: attrs.get(a))

CAR = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
KEYS = ("throttle_lead_min", "p_eff_kw", "throttle_reason", "throttle_source")   # source: plan | estimate (reserve plan)
LINE = {"de": "Start 45 min früher wegen erwarteter Drosselung", "en": "Start 45 min earlier because throttling is expected"}


def markdowns(lang: str, path: str) -> list[str]:
    return [c["content"] for c in cards(build_views(CAR, lang), path) if c["type"] == "markdown" and "throttle_lead_min" in c["content"]]


class SensorTests(unittest.TestCase):
    def test_attributes_on_the_plan_sensor_out_of_the_recorder(self):
        self.assertTrue(set(KEYS) <= unrecorded("sensor.py", "ChargePlanSensor"))
        src = (ROOT / "sensor.py").read_text(encoding="utf-8")
        for key in KEYS:
            self.assertIn(f'"{key}"', src)

    def test_no_message_for_it(self):
        for module in ("messages.py", "notice.py"):
            src = (ROOT / module).read_text(encoding="utf-8")
            self.assertNotIn("throttle", src, module)
            self.assertNotIn("Drosselung", src, module)


class DashboardTests(unittest.TestCase):
    def test_a_line_on_today_and_in_the_plan_only_with_a_lead(self):
        for lang in ("de", "en"):
            today, plan = markdowns(lang, "plugwhen"), markdowns(lang, "einstellungen")
            self.assertEqual((len(today), len(plan)), (1, 1), lang)
            for content in today + plan:
                attrs = {"today": {"title": "T", "text": "x"}, "wallbox_decides": True, "throttle_lead_min": 45}
                self.assertIn(LINE[lang], render(content, attrs), lang)
                for th in (0, None):
                    self.assertNotIn(LINE[lang][:8], render(content, {**attrs, "throttle_lead_min": th}), lang)
                self.assertNotIn(LINE[lang][:8], render(content, {"today": {"title": "T"}, "wallbox_decides": True}), lang)


class TranslationTests(unittest.TestCase):
    def test_names_of_the_attributes(self):
        for name in ("strings.json", "translations/en.json", "translations/de.json"):
            t = json.loads((ROOT / name).read_text(encoding="utf-8"))
            attrs = t["entity"]["sensor"]["charge_plan"]["state_attributes"]
            with self.subTest(file=name):
                # mix: the mixed mode (0.11.0, test_mischbetrieb_anzeige.py); deadline: the deadline rule (test_sonnenfrist.py);
                # current: the charging current to plan (test_ladestrom_anzeige.py)
                self.assertEqual(set(attrs) - {"mix", "deadline", "current"}, set(KEYS))
                self.assertTrue(all(attrs[k]["name"] for k in KEYS))
        de = json.loads((ROOT / "translations/de.json").read_text(encoding="utf-8"))
        self.assertEqual(de["entity"]["sensor"]["charge_plan"]["state_attributes"]["throttle_lead_min"]["name"], "Startvorhalt Drosselung")
        for name in ("strings.json", "translations/en.json", "translations/de.json"):
            t = json.loads((ROOT / name).read_text(encoding="utf-8"))
            src = t["entity"]["sensor"]["charge_plan"]["state_attributes"]["throttle_source"]
            self.assertEqual(set(src["state"]), {"plan", "estimate"}, name)


if __name__ == "__main__":
    unittest.main()
