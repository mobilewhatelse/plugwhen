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
from messages import kind_from_text, message_kind  # noqa: E402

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

    def test_a_dot_per_kind_in_its_colour_with_a_symbol(self):
        colours = {"safety": charts.RED, "warn": charts.ORANGE, "remind": charts.SUN, "ahead": charts.BLUE, "done": charts.GREEN,
                   "pause": charts.SLATE, "learn": charts.VIOLET, "info": charts.GREY}
        self.assertEqual(charts.MESSAGE_COLOURS, colours)
        self.assertEqual(len(set(colours.values())), 8)
        shapes = set()
        for kind, colour in colours.items():
            svg, _ = charts.chart_messages([entry(5, "Text", kind)], "de", NOW)
            self.assertRegex(svg, rf"class='pt'[^>]*width='28'[^>]*fill='{colour}'", kind)
            sym = re.search(rf"<g class='ic' data-k='{kind}'[^>]*>(.*?)</g>", svg)
            self.assertIsNotNone(sym, kind)              # a symbol of its own inside the circle
            self.assertNotIn("<text", sym.group(1))       # drawn as paths, no emoji or font dependence
            shapes.add(sym.group(1))
        self.assertEqual(len(shapes), 8)

    def test_old_entries_without_a_kind_are_read_from_their_text(self):
        cases = {
            "Ladung fertig: 0,5 kWh, 1 % Sonne, Akku 72 %": "done", "Charge done: 5.0 kWh, 100 % sun": "done",
            "Bitte anstecken: Mercedes liegt bei 55 %": "remind", "Erinnerung: Mercedes ist noch nicht angesteckt.": "remind",
            "Reminder: Car is still not plugged in.": "remind", "Please plug in: Car is at 55 %": "remind",
            "Morgen (Mi) wird Laden nötig: für die Abfahrt": "ahead", "Tomorrow (Wed) charging will be needed: 16 kWh": "ahead",
            "Sicherheitsprüfung: die Zeit bis zur Abfahrt wird knapp. Jetzt laden": "safety", "Safety check: time is short": "safety",
            "Mercedes wird bis 12:00 nicht mehr voll: es fehlen 4.4 kWh": "warn", "Car will not be full by 12:00": "warn",
            "Mercedes: das Ziel von 100 % ist mit dem Akku nicht erreichbar.": "warn", "Car: the target cannot be reached": "warn",
            "Pause bis 23:30: Plugwhen schaltet nichts.": "pause", "Pause until 20:30: x": "pause",
            "Lernmodus: Plugwhen hat nichts geschaltet": "learn", "Learn mode: nothing switched": "learn",
            "Etwas ganz anderes": "info", "": "info",
        }
        for text, kind in cases.items():
            self.assertEqual(kind_from_text(text), kind, text)
            if text:
                svg, _ = charts.chart_messages([entry(5, text)], "de", NOW)       # no `k` in the entry
                self.assertRegex(svg, rf"class='pt'[^>]*fill='{charts.MESSAGE_COLOURS[kind]}'", text)
        # a stored kind wins over the text; an unknown stored kind is info
        svg, _ = charts.chart_messages([entry(5, "Ladung fertig: x", "pause")], "de", NOW)
        self.assertRegex(svg, rf"class='pt'[^>]*fill='{charts.SLATE}'")
        svg, _ = charts.chart_messages([entry(5, "Ladung fertig: x", "gibt-es-nicht")], "de", NOW)
        self.assertRegex(svg, rf"class='pt'[^>]*fill='{charts.GREY}'")

    def test_message_kind_of_keys_knows_warnings(self):
        for key, kind in (("2026-12-02:too_late", "warn"), ("2026-12-02:not_reachable", "warn"), ("2026-12-02:plug_in", "remind"),
                          ("2026-12-02:low", "ahead"), ("ahead:2026-12-02", "ahead")):
            self.assertEqual(message_kind(key), kind, key)

    def test_kind_words_are_speaking_names(self):
        items = [entry(i, "t", k) for i, k in enumerate(("safety", "warn", "remind", "ahead", "done", "pause", "learn", "info"))]
        de, _ = charts.chart_messages(items, "de", NOW)
        en, _ = charts.chart_messages(items, "en", NOW)
        for words, svg in (("Sicherheit Warnung Erinnerung Vorschau Fertig Pause Lernen Hinweis", de),
                           ("Safety Warning Reminder Preview Done Pause Learning Note", en)):
            for w in words.split():
                self.assertIn(f">{w}</text>", svg)

    def test_no_title_in_the_graphic(self):
        for lang, title in (("de", "Letzte Hinweise"), ("en", "Latest messages")):
            svg, _ = charts.chart_messages([entry(5, "Text", "info")], lang, NOW)
            self.assertNotIn(title, svg)

    def test_big_enough_for_a_phone(self):
        svg, _ = charts.chart_messages([entry(5, "Ladung fertig: 0,5 kWh, 50 % Sonne", "done"), entry(50, "x", "info", days_ago=2)], "de", NOW)
        vb = [float(v) for v in re.search(r"viewBox='([^']+)'", svg).group(1).split()]
        self.assertEqual(vb[2], charts.ui.BREITE)   # the width of every graphic of the dashboard
        for tag in re.findall(r"<text [^>]*>", svg):
            if "class='tx'" in tag or "class='day'" in tag or "class='tm'" in tag:
                self.assertGreaterEqual(int(re.search(r"font-size='(\d+)'", tag).group(1)), 15, tag)
        self.assertRegex(svg, r"class='tm'[^>]*font-weight='700' font-size='15'>\d\d:\d\d<")      # the time, bold
        self.assertRegex(svg, r"class='day'[^>]*font-weight='700' font-size='16'")

    def test_the_height_grows_with_the_content(self):
        def height(n, text="Kurz"):
            svg, _ = charts.chart_messages([entry(i, text, "info") for i in range(n)], "de", NOW)
            return float(re.search(r"viewBox='0 0 [\d.]+ ([\d.]+)'", svg).group(1))
        self.assertLess(height(1), height(5))
        self.assertLess(height(5), height(10))
        self.assertLess(height(3), height(3, "Wort " * 30))

    def test_newest_on_top_and_up_to_ten(self):
        items = [entry(i * 10, f"Meldung {i}", "info") for i in range(12)]
        svg, alt = charts.chart_messages(items, "de", NOW)
        self.assertEqual(count(svg, "pt"), 10)
        self.assertIn("Meldung 0", svg)
        self.assertNotIn("Meldung 10", svg)
        self.assertLess(svg.index("Meldung 0"), svg.index("Meldung 1<"))   # the order of the list: newest first
        self.assertEqual(len(alt.split("; ")), 10)

    def test_text_wraps_on_up_to_five_lines_and_is_cut_after_that(self):
        medium = "Wort " * 17                        # 84 characters: three lines of 37, nothing cut
        svg, _ = charts.chart_messages([entry(5, medium, "ahead")], "de", NOW)
        self.assertEqual(count(svg, "tx"), 3)
        self.assertNotIn("…", svg)
        long = "Wort " * 80
        svg, alt = charts.chart_messages([entry(5, long, "ahead")], "de", NOW)
        self.assertIn("…", svg)
        self.assertEqual(count(svg, "tx"), 5)   # up to five lines (a long safety message must not be cut at the important part)
        for line in re.findall(r"class='tx'[^>]*>([^<]*)<", svg):
            self.assertLessEqual(len(line), 37)
        self.assertIn(long.strip()[:200], alt)           # the alternative keeps the whole text
        short, _ = charts.chart_messages([entry(5, "Kurz", "ahead")], "de", NOW)
        self.assertEqual(count(short, "tx"), 1)
        self.assertNotIn("…", short)
        two, _ = charts.chart_messages([entry(5, "Wort " * 10, "ahead")], "de", NOW)
        self.assertEqual(count(two, "tx"), 2)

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
        self.assertNotIn("Letzte Hinweise", de)
        self.assertNotIn("Latest messages", en)
        self.assertIn("Sicherheit", alt_de)
        self.assertIn("Fertig", alt_de)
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
        self.assertIn(charts.ui.TEXT_STARK, svg)       # text and line in the colour scheme (light and dark), no fixed black or white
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


class TidyTests(unittest.TestCase):
    """User 15.12.2026: the stored latest messages are tidied when loaded - the same text and kind again within 24 h: only the
    newest stays; an old pre-climatising skip with a cause shows as a warning. Pure, idempotent."""

    PLAN = "Vorklimatisieren geplant: Abfahrt morgen 06:40, Start morgen 06:10."
    FAR = "Vorklimatisieren geplant: Abfahrt 17.12. 07:30, Start 17.12. 07:00."

    def test_duplicates_within_a_day_keep_the_newest(self):
        from messages import tidy_messages
        car = [entry(0, self.PLAN, "info"), entry(5, self.FAR, "info"), entry(10, self.PLAN, "info"), entry(40, self.FAR, "info"),
               entry(41, self.PLAN, "info"), entry(60, "Ladung fertig.", "done"), entry(0, self.PLAN, "info", days_ago=2)]
        other = [entry(0, self.PLAN, "info"), entry(1, self.PLAN, "info")]
        out, changed = tidy_messages({"a": car, "b": other})
        self.assertTrue(changed)
        self.assertEqual(out["a"], [car[0], car[1], car[5], car[6]])               # order and age kept; 2 days ago stays
        self.assertEqual(out["b"], [other[0]])
        self.assertEqual(tidy_messages(out), (out, False))                         # idempotent

    def test_the_same_text_of_another_kind_stays(self):
        from messages import tidy_messages
        car = [entry(0, "x", "info"), entry(1, "x", "warn")]
        self.assertEqual(tidy_messages({"a": car}), ({"a": car}, False))

    def test_old_skips_with_a_cause_become_warnings(self):
        from messages import tidy_messages
        texts = ["Vorklimatisieren übersprungen (Abfahrt 07:30): Auto nicht angesteckt.",
                 "Vorklimatisieren übersprungen (Abfahrt 07:30): Auto nicht zu Hause.",
                 "Vorklimatisieren übersprungen (Abfahrt 07:30): Stecker-Sensor mit einem anderen Auto geteilt, kein Standort gesetzt.",
                 "Vorklimatisieren übersprungen (Abfahrt 07:30): Außentemperatur unbekannt.",
                 "Pre-climatising skipped (departure 07:30): car not plugged in.",
                 "Pre-climatising skipped (departure 07:30): plug sensor shared with another car, no location set."]
        car = [entry(i, t, "info" if i % 2 else None) for i, t in enumerate(texts)]
        out, changed = tidy_messages({"a": car})
        self.assertTrue(changed)
        self.assertEqual([e["k"] for e in out["a"]], ["warn"] * len(texts))
        self.assertEqual([e["text"] for e in out["a"]], texts)

    def test_normal_skips_and_others_stay(self):
        from messages import tidy_messages
        car = [entry(0, "Vorklimatisieren übersprungen (Abfahrt 07:30): zu warm (5 °C, Schwelle 0 °C).", "info"),
               entry(1, "Vorklimatisieren übersprungen (Abfahrt 07:30): Auto fährt.", "info"),
               entry(2, "Bitte anstecken: Auto nicht angesteckt.", "remind")]
        self.assertEqual(tidy_messages({"a": car}), ({"a": car}, False))

    # B3 (review 15.12.2026): the texts are the same every day ("Vorklimatisieren beendet: ...", "geplant: Abfahrt morgen
    # 07:51 ..."); only the same text and kind on the same calendar day (local time) are one entry
    END = "Vorklimatisieren beendet: Auto abgesteckt oder losgefahren."

    @staticmethod
    def at(day: int, h: int, m: int, tz=TZ) -> dict:
        return {"t": datetime(2026, 12, day, h, m, tzinfo=tz).isoformat(timespec="minutes"), "text": TidyTests.END, "k": "info"}

    def test_b3_the_same_text_on_the_next_day_stays(self):
        from messages import tidy_messages
        car = [self.at(15, 7, 20), self.at(14, 7, 45)]                            # Tue 07:20, Mon 07:45 (23 h 35 min)
        self.assertEqual(tidy_messages({"a": car}), ({"a": car}, False))

    def test_b3_twice_on_the_same_day_is_one(self):
        from messages import tidy_messages
        car = [self.at(15, 18, 0), self.at(15, 7, 20), self.at(14, 7, 45)]
        self.assertEqual(tidy_messages({"a": car}), ({"a": [car[0], car[2]]}, True))

    def test_b3_a_chain_of_days_stays_complete(self):
        from messages import tidy_messages
        car = [self.at(15, 7, 25), self.at(14, 7, 30), self.at(13, 7, 35), self.at(12, 7, 40), self.at(11, 7, 45)]   # Tue..Fri
        self.assertEqual(tidy_messages({"a": car}), ({"a": car}, False))

    def test_b3_exactly_24_hours_and_midnight(self):
        from messages import tidy_messages
        car = [self.at(15, 7, 45), self.at(14, 7, 45)]                            # exactly 24 h: two days
        self.assertEqual(tidy_messages({"a": car}), ({"a": car}, False))
        car = [self.at(15, 0, 10), self.at(14, 23, 50)]                           # 20 minutes, but two days
        self.assertEqual(tidy_messages({"a": car}), ({"a": car}, False))
        car = [self.at(14, 23, 59), self.at(14, 0, 0)]                            # the whole day: one
        self.assertEqual(tidy_messages({"a": car})[0]["a"], [car[0]])

    def test_b3_aware_and_naive_never_merged(self):
        from messages import tidy_messages
        naive = {"t": "2026-12-15T07:10", "text": self.END, "k": "info"}
        car = [self.at(15, 7, 20), naive]
        self.assertEqual(tidy_messages({"a": car}), ({"a": car}, False))

    def test_broken_entries_are_no_error(self):
        from messages import tidy_messages
        car = ["x", {"text": self.PLAN}, {"t": "kaputt", "text": self.PLAN, "k": "info"}, entry(0, self.PLAN, "info")]
        out, _ = tidy_messages({"a": car, "b": "nichts"})
        self.assertIn(car[3], out["a"])
        self.assertEqual(out["b"], "nichts")
        self.assertEqual(tidy_messages(None), ({}, False))


if __name__ == "__main__":
    unittest.main()
