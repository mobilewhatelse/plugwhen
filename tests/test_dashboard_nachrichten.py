"""Dashboard (0.11.0): the news card on Today (only when there is something), the switch *News* in the settings, DE/EN.

The server's text is shown as an attribute: never evaluated as a template, and (nachrichten.sicher) never Markdown or HTML."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
sys.path.append(str(ROOT))

import nachrichten as nr  # noqa: E402
from dashboard import ENTITY_KEYS, MAIN_KEYS, build_views, news_section  # noqa: E402

CAR = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
MAIN = {k: f"{d}.plugwhen_{k}" for k, d in MAIN_KEYS.items()}
NEWS = "switch.plugwhen_news"


def cards(node):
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
    walk(node)
    return out


def render(content: str, attrs: dict | None) -> str:
    try:
        import jinja2
    except ImportError:   # python:3.13-slim without jinja2: the structure tests still run
        raise unittest.SkipTest("jinja2 missing")

    return jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(content).render(
        state_attr=lambda e, a: (attrs or {}).get(a))


class NewsDashboardTests(unittest.TestCase):
    def test_entity_list(self):
        self.assertEqual(MAIN_KEYS["news"], "switch")

    def test_card_on_today_only_while_on(self):
        for lang, head in (("de", "Neuigkeiten"), ("en", "News")):
            today = build_views(CAR, lang, main_ids=MAIN)[0]["sections"]
            found = [s for s in today if NEWS in json.dumps(s)]
            self.assertEqual(len(found), 1)
            # in the first section of Today, after the pause line (no section of its own: it would stay an empty gap while hidden)
            cond = [c for c in found[0]["cards"] if NEWS in json.dumps(c)][0]
            self.assertEqual(cond["type"], "conditional")
            self.assertEqual(cond["conditions"], [{"condition": "state", "entity": NEWS, "state": "on"}])
            md = cond["card"]
            self.assertEqual((md["type"], md["show_empty"]), ("markdown", False))
            self.assertIn(f"state_attr('{NEWS}', 'news_card')", md["content"])
            self.assertIn(head, md["content"])

    def test_empty_without_news(self):
        md = news_section(NEWS, "de")["cards"][0]["card"]["content"]
        self.assertEqual(render(md, {}).strip(), "")
        self.assertEqual(render(md, {"news_card": ""}).strip(), "")
        self.assertEqual(render(md, None).strip(), "")

    def test_shows_the_card_text(self):
        md = news_section(NEWS, "en")["cards"][0]["card"]["content"]
        out = render(md, {"news_card": nr.karte([{"id": "a", "title": "New", "text": "Hello."}])})
        self.assertIn("**New**", out)
        self.assertIn("Hello&#46;", out)

    def test_server_text_is_never_a_template(self):
        """Even an attribute holding template code (impossible after the check) is only text in the output."""
        md = news_section(NEWS, "de")["cards"][0]["card"]["content"]
        out = render(md, {"news_card": "{{ 7*7 }} {% if true %}JA{% endif %}"})
        self.assertIn("{{ 7*7 }}", out)
        self.assertNotIn("49", out)
        self.assertIn("{% if true %}JA{% endif %}", out)

    def test_server_text_is_never_markdown_or_html(self):
        md = news_section(NEWS, "de")["cards"][0]["card"]["content"]
        out = render(md, {"news_card": nr.karte([{"id": "a", "title": "# Groß", "text": "*fett* _k_ ~~d~~ | t | a@b.de &amp; 1. x"}])})
        body = out.split("**", 2)[-1]   # after our own bold title
        for ch in "#*_~|@&.":
            self.assertNotIn(ch, body.replace("&#", "").replace(";", ""), ch)

    def test_switch_in_the_settings(self):
        for lang, name in (("de", "Nachrichten"), ("en", "News")):
            settings = cards(build_views(CAR, lang, main_ids=MAIN)[2])
            rows = [e for c in settings if c["type"] == "entities" for e in c["entities"] if e.get("entity") == NEWS]
            self.assertEqual([r["name"] for r in rows], [name])

    def test_older_ids_still_build(self):
        text = json.dumps(build_views(CAR, "de", main_ids={k: v for k, v in MAIN.items() if k != "news"}))
        self.assertNotIn("news_card", text)
        self.assertNotIn("plugwhen_news", text)

    def test_du_form(self):
        de = json.dumps(news_section(NEWS, "de"), ensure_ascii=False)
        for word in (" Sie ", " Ihre ", " Ihnen "):
            self.assertNotIn(word, de)

    def test_pause_line_stays_first(self):
        today = build_views(CAR, "de", main_ids=MAIN, waechter=True)[0]["sections"]
        self.assertEqual(today[0]["cards"][0]["conditions"][0]["entity"], MAIN["pause"])


class NewsEntityTests(unittest.TestCase):
    FILES = {"strings": ROOT / "strings.json", "en": ROOT / "translations" / "en.json", "de": ROOT / "translations" / "de.json"}

    def test_names(self):
        names = {n: json.loads(p.read_text(encoding="utf-8"))["entity"]["switch"]["news"]["name"] for n, p in self.FILES.items()}
        self.assertEqual(names, {"strings": "News", "en": "News", "de": "Nachrichten"})

    def test_switch_keeps_the_texts_out_of_the_database(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_unrecorded import unrecorded

        self.assertEqual(unrecorded("switch.py", "NewsSwitch"), {"news", "news_card"})
        src = (ROOT / "switch.py").read_text(encoding="utf-8")
        self.assertIn("NewsSwitch(plug)", src)


if __name__ == "__main__":
    unittest.main()
