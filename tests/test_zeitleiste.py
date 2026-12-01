"""Latest messages as a timeline (concept KONZEPT_MELDUNGEN_ZEITLEISTE): `charts.chart_messages` draws the entries of the attribute
`recent` ({t, text, k}) as a vertical timeline, newest on top; the switch carries `messages_chart` and `messages_alt`; the card shows
the graphic and keeps the text list only as the alternative."""

from __future__ import annotations

import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import charts  # noqa: E402

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 1, 21, 30, tzinfo=TZ)


def entry(minutes_ago: float, text: str, k: str | None = None, days_ago: int = 0) -> dict:
    t = (NOW - timedelta(days=days_ago, minutes=minutes_ago)).isoformat(timespec="minutes")
    out = {"t": t, "text": text}
    if k is not None:
        out["k"] = k
    return out


def count(svg: str, cls: str) -> int:
    return len(re.findall(rf"class='{cls}'", svg))


class ChartTests(unittest.TestCase):
    def test_empty_is_nothing(self):
        for empty in (None, [], ()):
            self.assertEqual(charts.chart_messages(empty, "de", NOW), (None, ""))

    def test_a_dot_per_kind_in_its_colour(self):
        colours = {"ahead": charts.ORANGE, "remind": charts.SUN, "safety": charts.RED, "done": charts.GREEN,
                   "pause": charts.BLUE, "learn": charts.GREY, "info": charts.GREY}
        for kind, colour in colours.items():
            svg, _ = charts.chart_messages([entry(5, "Text", kind)], "de", NOW)
            self.assertIn(f"class='pt' cx=", svg)
            self.assertRegex(svg, rf"class='pt'[^>]*fill='{colour}'", kind)

    def test_old_entries_without_a_kind_and_unknown_kinds_are_info(self):
        for item in (entry(5, "Alt"), entry(5, "Neu", "gibt-es-nicht"), {"t": entry(5, "x")["t"], "text": "y", "k": None}):
            svg, _ = charts.chart_messages([item], "de", NOW)
            self.assertRegex(svg, rf"class='pt'[^>]*fill='{charts.GREY}'")

    def test_newest_on_top_and_up_to_ten(self):
        items = [entry(i * 10, f"Meldung {i}", "info") for i in range(12)]
        svg, alt = charts.chart_messages(items, "de", NOW)
        self.assertEqual(count(svg, "pt"), 10)
        self.assertIn("Meldung 0", svg)
        self.assertNotIn("Meldung 10", svg)
        self.assertLess(svg.index("Meldung 0"), svg.index("Meldung 1<"))   # the order of the list: newest first
        self.assertEqual(len(alt.split("; ")), 10)

    def test_long_text_is_cut_on_two_lines(self):
        long = "Wort " * 80
        svg, alt = charts.chart_messages([entry(5, long, "ahead")], "de", NOW)
        self.assertIn("…", svg)
        self.assertEqual(len(re.findall(r"class='tx'", svg)), 2)
        self.assertIn(long.strip()[:200], alt)           # the alternative keeps the whole text
        short, _ = charts.chart_messages([entry(5, "Kurz", "ahead")], "de", NOW)
        self.assertEqual(len(re.findall(r"class='tx'", short)), 1)
        self.assertNotIn("…", short)

    def test_day_separators(self):
        items = [entry(5, "a", "info"), entry(5, "b", "info", days_ago=1), entry(5, "c", "info", days_ago=3)]
        de, _ = charts.chart_messages(items, "de", NOW)
        for word in ("Heute", "Gestern", "28.11."):
            self.assertIn(word, de)
        en, _ = charts.chart_messages(items, "en", NOW)
        for word in ("Today", "Yesterday", "28.11."):
            self.assertIn(word, en)
        self.assertEqual(count(de, "day"), 3)
        two, _ = charts.chart_messages([entry(5, "a", "info"), entry(50, "b", "info")], "de", NOW)
        self.assertEqual(count(two, "day"), 1)            # one separator per day, not per entry
        self.assertIn("20:", charts.chart_messages([entry(70, "a")], "de", NOW)[0])   # the time of day

    def test_done_gets_sun_and_grid_bars_only_when_readable(self):
        svg, _ = charts.chart_messages([entry(5, "Ladung fertig: 18,4 kWh, 62 % Sonne, Akku 85 %", "done")], "de", NOW)
        self.assertEqual(count(svg, "bar"), 2)
        self.assertIn(charts.SUN, svg)
        sun_w = float(re.search(r"class='bar' data-p='sun'[^>]*width='([\d.]+)'", svg).group(1))
        net_w = float(re.search(r"class='bar' data-p='net'[^>]*width='([\d.]+)'", svg).group(1))
        self.assertAlmostEqual(sun_w / (sun_w + net_w), 0.62, places=2)
        en, _ = charts.chart_messages([entry(5, "Charge done: 5.0 kWh, 100 % sun", "done")], "en", NOW)
        self.assertEqual(count(en, "bar"), 1)             # all sun: no empty grid bar
        for text in ("Ladung fertig: 5,0 kWh", "Ladung fertig: 5,0 kWh, 140 % Sonne", "Ladung fertig, Sonne"):
            self.assertEqual(count(charts.chart_messages([entry(5, text, "done")], "de", NOW)[0], "bar"), 0, text)
        self.assertEqual(count(charts.chart_messages([entry(5, "62 % Sonne", "info")], "de", NOW)[0], "bar"), 0)   # only for done

    def test_pause_shows_its_duration_only_when_sure(self):
        svg, _ = charts.chart_messages([entry(90, "Pause bis 23:30: Plugwhen schaltet nichts.", "pause")], "de", NOW)
        self.assertIn("3 h", svg)                        # message 20:00, until 23:30: 3.5 h
        self.assertEqual(count(svg, "bar"), 1)
        en, _ = charts.chart_messages([entry(90, "Pause until 20:30: Plugwhen switches nothing.", "pause")], "en", NOW)
        self.assertIn("30 min", en)
        for text in ("Pause vorbei: Plugwhen plant wieder.", "Pause beendet", "Pause aus dem Wächter übernommen, bis 22:00.",
                     "Achtung: Auto fährt um 05:00 ab. Die Pause bis 08:00 reicht über den Ladestart."):
            self.assertEqual(count(charts.chart_messages([entry(90, text, "pause")], "de", NOW)[0], "bar"), 0, text)
        self.assertEqual(count(charts.chart_messages([entry(90, "Pause bis 23:30: x", "info")], "de", NOW)[0], "bar"), 0)

    def test_german_and_english_labels_and_alternative(self):
        items = [entry(5, "Eins", "safety"), entry(500, "Zwei", "done")]
        de, alt_de = charts.chart_messages(items, "de", NOW)
        en, alt_en = charts.chart_messages(items, "en", NOW)
        self.assertIn("Letzte Hinweise", de)
        self.assertIn("Latest messages", en)
        self.assertIn("Sicherheit", alt_de)
        self.assertIn("Safety", alt_en)
        self.assertNotIn("Safety", de)
        self.assertTrue(alt_de.startswith("Heute 21:25"))
        self.assertTrue(alt_en.startswith("Today 21:25"))
        for alt in (alt_de, alt_en):
            self.assertNotIn("[", alt)
            self.assertNotIn("\n", alt)

    def test_valid_svg_light_and_dark_tokens(self):
        svg, _ = charts.chart_messages([entry(5, "a < b & \"c\"", "safety")], "de", NOW)
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn("a &lt; b &amp;", svg)
        import xml.dom.minidom
        xml.dom.minidom.parseString(svg)
        self.assertIn(charts.ui.TEXT_LEISE, svg)         # text and line in the colour scheme (light and dark), no fixed black or white
        self.assertNotRegex(svg.replace("#ffffff", ""), r"fill='(#000000|#fff|white|black)'")

    def test_broken_entries_never_raise(self):
        junk = [{"t": "kaputt", "text": "x"}, {"text": "y"}, "text", None, {"t": entry(5, "z")["t"], "text": None}, entry(5, "ok", "info")]
        svg, alt = charts.chart_messages(junk, "de", NOW)
        self.assertIn("ok", alt)
        self.assertEqual(charts.chart_messages([{"t": "kaputt"}], "de", NOW), (None, ""))


class SwitchAndCardTests(unittest.TestCase):
    def test_attributes_out_of_the_recorder(self):
        from test_unrecorded import PKG, unrecorded

        self.assertEqual(unrecorded("switch.py", "NoticeSwitch"), {"recent", "messages_chart", "messages_alt"})
        src = (PKG / "switch.py").read_text(encoding="utf-8")
        for key in ("recent", "messages_chart", "messages_alt"):
            self.assertIn(f'"{key}"', src)

    def test_card_shows_the_graphic_not_when_empty_and_keeps_the_list_as_alternative(self):
        from dashboard import ENTITY_KEYS, build_views
        from test_dashboard_pause import cards
        from test_vorhalt_anzeige import render

        car = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
        for lang in ("de", "en"):
            found = [c for c in cards(build_views(car, lang), "plugwhen") if c["type"] == "markdown" and "messages_chart" in c["content"]]
            self.assertEqual(len(found), 1, lang)
            card = found[0]
            self.assertIs(card["show_empty"], False)
            self.assertEqual(render(card["content"], {}).strip(), "")
            self.assertEqual(render(card["content"], {"messages_chart": None}).strip(), "")
            shown = render(card["content"], {"messages_chart": "<svg/>", "messages_alt": "Heute 20:00 Pause"})
            self.assertIn("data:image/svg+xml", shown)
            self.assertIn("Heute 20:00 Pause", shown)
            self.assertNotIn("'recent'", card["content"])      # the text list is only the alternative (messages_alt)


if __name__ == "__main__":
    unittest.main()
