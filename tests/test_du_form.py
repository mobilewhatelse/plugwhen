"""User 2026-11-28: "durchgehend duzen". Every German text the user of Plugwhen sees addresses them with "du" (du, dein,
dir, dich), never with "Sie". Checked: translations/de.json, every string literal in the package (the German tables of
dashboard.py, heute.py and charts.py, the messages and notifications of messages.py, the buttons, the bug report ...),
the German tables themselves and the dashboard actually built by build_views(..., 'de') in its variants (one car, two cars,
with the feedback card, the fleet card and the card 'Passt dazu', both reserve modes).

Rule: a capitalised "Sie" and every "Ihr", "Ihre", "Ihren", "Ihrem", "Ihrer", "Ihres", "Ihnen" as a word is a formal address.
Lower case "sie" (third person) is not looked at. A capitalised "Sie" that means "it/she/they" at the start of a sentence is
allowed only where it is listed in ALLOWED below, phrase by phrase, so a new formal address can never slip through."""

from __future__ import annotations

import ast
import json
import re
import sys
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
sys.path.append(str(PKG))

import charts  # noqa: E402
import heute  # noqa: E402
import messages  # noqa: E402
from dashboard import ENTITY_KEYS, FEEDBACK_TEXT, FLEET_OFF_TEXT, TEXT, WAECHTER_TEXT, build_views  # noqa: E402

FORMAL = re.compile(r"\b(Sie|Ihr|Ihre|Ihren|Ihrem|Ihrer|Ihres|Ihnen)\b")

# "Sie" as third person at the start of a sentence (not an address). Exact phrases, each with where it stands.
ALLOWED = (
    "Sie geht an den Autor",              # dashboard.py FEEDBACK_TEXT: "Sie" = die Rückmeldung
    "Sie werden dann nie gleichzeitig",   # de.json other_energy_entities: "Sie" = die zwei Autos an einer Wallbox
)


def formal_hits(text: str) -> list[str]:
    for phrase in ALLOWED:
        text = text.replace(phrase, "")
    return [text[max(0, m.start() - 30):m.end() + 30] for m in FORMAL.finditer(text)]


def _strings(node, path=""):
    """Every string inside nested dicts, lists and tuples, with where it stands."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _strings(v, f"{path}/{k}")
    elif isinstance(node, (list, tuple)):
        for i, v in enumerate(node):
            yield from _strings(v, f"{path}/{i}")
    elif isinstance(node, str):
        yield path, node


def _literal_strings(py: Path):
    """Every string constant of a module (also the parts of f-strings), without docstrings and comments (English)."""
    tree = ast.parse(py.read_text(encoding="utf-8"))
    docs = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            yield n.lineno, n.value


def ids(prefix):
    return {k: f"{d}.{prefix}_{k}" for k, d in ENTITY_KEYS.items()}


class RuleTests(unittest.TestCase):
    def test_the_rule_finds_formal_address(self):
        for text in ("Sie können ihn jederzeit ändern", "Bitte prüfen Sie das", "Ihr Handy", "in Ihrer Währung",
                     "gefällt Ihnen?", "Laden Ihres E-Autos", "Ergänzen Sie beim Template-Sensor", "Wann laden Sie?"):
            self.assertTrue(formal_hits(text), text)

    def test_the_rule_leaves_du_and_third_person(self):
        for text in ("Du kannst ihn jederzeit ändern", "Bitte prüfe das", "Dein Handy", "in deiner Währung",
                     "gefällt dir?", "Wann lädst du?", "lässt Plugwhen sie bis zur", "Sie geht an den Autor; mitgesendet wird nur",
                     "trag sie bei beiden ein: Sie werden dann nie gleichzeitig eingeplant", "Ihrig", "Siemens"):
            self.assertEqual(formal_hits(text), [], text)


class DuFormTests(unittest.TestCase):
    def test_translations_de(self):
        de = json.loads((PKG / "translations" / "de.json").read_text(encoding="utf-8"))
        hits = [(p, h) for p, s in _strings(de) for h in formal_hits(s)]
        self.assertEqual(hits, [])

    def test_every_string_in_the_package(self):
        hits = [(py.name, line, h) for py in sorted(PKG.glob("*.py")) for line, s in _literal_strings(py) for h in formal_hits(s)]
        self.assertEqual(hits, [])

    def test_german_tables(self):
        """The language tables of the dashboard, the graphics (Heute, charts) and the messages (also the notifications)."""
        tables = {"dashboard.TEXT": TEXT["de"], "dashboard.FEEDBACK_TEXT": FEEDBACK_TEXT["de"],
                  "dashboard.FLEET_OFF_TEXT": FLEET_OFF_TEXT["de"], "dashboard.WAECHTER_TEXT": WAECHTER_TEXT["de"],
                  "heute.T": heute.T["de"], "charts.T": charts.T["de"], "messages.TEXTS": messages.TEXTS["de"]}
        self.assertGreater(len(messages.TEXTS["de"]), 20)
        hits = [(name, p, h) for name, table in tables.items() for p, s in _strings(table) for h in formal_hits(s)]
        self.assertEqual(hits, [])

    def test_dashboard_de_in_every_variant(self):
        main = {"feedback_text": "text.fb", "feedback_send": "button.fb", "share_usage": "switch.share",
                "feedback_report": "button.report"}
        one = [{"name": "Car", "ids": ids("car")}]
        two = [{"name": "A", "ids": ids("a"), "calendar": "calendar.trips", "evcc": True},
               {"name": "B", "ids": ids("b"), "reserve_mode": "at_departure"}]
        for cars, kw in ((one, {}), (one, {"main_ids": main, "waechter": False}), (two, {"main_ids": main, "waechter": True}),
                         (two, {"currency": "CHF", "waechter": False})):
            text = json.dumps(build_views(cars, "de", **kw), ensure_ascii=False)
            self.assertIn("Einstellungen", text)
            self.assertEqual(formal_hits(text), [], kw)


if __name__ == "__main__":
    unittest.main()
