"""Tests for the dashboard views "today" and "week" (heute.py) and the building blocks (ui_bausteine.py)."""

from __future__ import annotations

import html
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import heute  # noqa: E402
import ui_bausteine as ui  # noqa: E402
from horizon import Trip, horizon_plan  # noqa: E402

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 11, 22, 12, 57, tzinfo=TZ)          # Sunday
CAP, CONS, EFF = 77.0, 0.21, 0.87


def at(day, h, m=0):
    return NOW.replace(hour=0, minute=0) + timedelta(days=day, hours=h, minutes=m)


def trips():
    return [Trip(at(0, 17), 8, 60, 20)] + [Trip(at(d, 7, 30), 27, 100, 46) for d in range(1, 6)] + [Trip(at(6, 13), 47, 120, 72)]


def sun():
    return {at(d, h) + timedelta(minutes=m): 3.0 for d in (0, 3) for h in range(11, 15) for m in (0, 15, 30, 45)}


def horizon(soc=59.0, with_sun=True):
    return horizon_plan(NOW, soc / 100 * CAP, CAP, CONS, trips(), sun() if with_sun else None, 11.0, efficiency=EFF, pref_kw=4.0)


PLAN_TONIGHT = {"status": "planned", "planned_kwh": 20.0, "available_kwh": 0.0,
                "windows": [{"start": at(0, 22, 40).isoformat(), "end": at(1, 2, 17).isoformat(), "energy_kwh": 20.0, "available_kwh": 0.0}]}


def view(lang="de", **kw):
    args = dict(soc=59.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, efficiency_learned=True,
                plan={"status": "not_needed", "windows": []}, departure=at(0, 17), target_soc=45.0, horizon=horizon(),
                plugged=False, notice_kind=None, pre_evening=None, daily_cap=80.0, lang=lang)
    args.update(kw)
    return heute.today_view(NOW, **args)


def valid(svg: str) -> ET.Element:
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg"), root.tag
    assert root.get("width") == "400", root.get("width")
    return root


class AdviceTests(unittest.TestCase):
    def test_tonight_from_the_plan_plugged_in(self):
        a = view(soc=30.0, plan=PLAN_TONIGHT, departure=at(1, 7, 30), target_soc=52.0, horizon=horizon(30.0), plugged=True)["today"]
        self.assertEqual(a["kind"], "keep")
        self.assertEqual(a["title"], "Angesteckt lassen – lädt ab 22:40")
        self.assertIn("Für **morgen 07:30** fehlen **20,0 kWh**.", a["text"])
        self.assertEqual(a["soc"], 30)
        self.assertEqual(a["range_km"], round(0.30 * CAP / CONS))

    def test_tonight_not_plugged_in_english(self):
        a = view("en", soc=30.0, plan=PLAN_TONIGHT, departure=at(1, 7, 30), target_soc=52.0, horizon=horizon(30.0))["today"]
        self.assertEqual(a["title"], "Plug in today – charging from 22:40")
        self.assertIn("**20.0 kWh** are missing for **tomorrow 07:30**.", a["text"])

    def test_later_night_says_the_night(self):
        h = horizon(with_sun=False)
        a = view(horizon=h)["today"]
        fn = h["first_need"]
        start = datetime.fromisoformat(fn["latest_start_pref"])
        self.assertEqual(a["kind"], "later")
        night = start.date() - timedelta(days=1) if start.hour < 6 else start.date()
        word = heute.T["de"]["wd_long"][night.weekday()] + "nacht" if (start.hour >= 18 or start.hour < 6) else ""
        self.assertTrue(a["title"].startswith("Heute nicht anstecken – "), a["title"])
        if word:
            self.assertIn(word, a["title"])
        self.assertIn("Heute ca. **8 km** (an langen Tagen bis 20), abends noch **", a["text"])
        self.assertNotIn("Sonne", a["text"])   # no solar forecast: nothing about the sun

    def test_charge_words(self):
        t = heute.T["de"]
        self.assertEqual(heute._charge_word(at(2, 22, 40), NOW, t), "Dienstagnacht")
        self.assertEqual(heute._charge_word(at(3, 2, 0), NOW, t), "Dienstagnacht")     # after midnight: the night before
        self.assertEqual(heute._charge_word(at(2, 10, 0), NOW, t), "Dienstag")
        self.assertEqual(heute._charge_word(at(1, 23, 0), NOW, t), "morgen Nacht")
        self.assertEqual(heute._charge_word(at(2, 22, 40), NOW, heute.T["en"]), "Tuesday night")
        self.assertEqual(heute._charge_word(at(2, 10, 0), NOW, heute.T["en"]), "on Tuesday")

    def test_nothing_needed(self):
        h = {"status": "no_need", "days": [], "lasts_until": at(4, 7, 30).isoformat(), "first_need": None}
        a = view(horizon=h)["today"]
        self.assertEqual(a["title"], "Kein Laden nötig – reicht bis Do 07:30")
        self.assertEqual(view(horizon=None)["today"]["title"], "Kein Laden nötig")

    def test_warning_says_plug_in(self):
        self.assertEqual(view(notice_kind="plug_in")["today"]["kind"], "plug")
        self.assertEqual(view(notice_kind="too_late")["today"]["title"], "Jetzt anstecken – das Ziel wird knapp")

    def test_sun_today(self):
        a = view()["today"]
        self.assertIn("Heute Sonne fürs Auto", a["text"])
        h = horizon()
        h["sun_windows"] = []
        self.assertIn("Heute keine Sonne fürs Auto.", view(horizon=h)["today"]["text"])

    def test_unknown_soc_no_card(self):
        v = view(soc=None)
        self.assertIsNone(v["today"])
        self.assertIsNone(v["fill_chart"])
        self.assertIsNone(v["way_chart"])
        self.assertIsNone(v["week_chart"])

    # 0.10.3 (field find 25.11.2026): the car is away or on the road - no request to plug in

    def test_away_instead_of_later(self):
        """The 25th of November: parked elsewhere after a trip, the next charge on another night."""
        h = horizon(with_sun=False)
        before = view(horizon=h)["today"]
        self.assertEqual(before["kind"], "later")
        a = view(horizon=h, where="away")["today"]
        self.assertEqual((a["kind"], a["title"]), ("away", "Auto ist nicht zu Hause"))
        self.assertNotIn("anstecken", a["title"].lower())
        self.assertIn("Geladen wird erst ", a["text"])
        self.assertTrue(a["text"].startswith(before["text"]), a["text"])   # the day stays as it was
        self.assertEqual(view(horizon=h, where="driving")["today"]["title"], "Auto ist unterwegs")

    def test_away_with_a_charge_tonight_says_plug_in_when_back(self):
        a = view(soc=30.0, plan=PLAN_TONIGHT, departure=at(1, 7, 30), target_soc=52.0, horizon=horizon(30.0), where="driving")["today"]
        self.assertEqual((a["kind"], a["title"]), ("away", "Auto ist unterwegs"))
        self.assertIn("Nach dem Heimkommen anstecken – geladen wird ab 22:40.", a["text"])
        self.assertIn("fehlen **20,0 kWh**", a["text"])
        e = view("en", soc=30.0, plan=PLAN_TONIGHT, departure=at(1, 7, 30), target_soc=52.0, horizon=horizon(30.0), where="away")["today"]
        self.assertEqual(e["title"], "The car is not at home")
        self.assertIn("Plug in when you are back – charging from 22:40.", e["text"])

    def test_away_with_a_warning(self):
        a = view(notice_kind="plug_in", where="away")["today"]
        self.assertEqual(a["kind"], "away")
        self.assertIn("Nach dem Heimkommen", a["text"])
        self.assertEqual(view(notice_kind="too_late", where="away")["today"]["title"], "Jetzt anstecken – das Ziel wird knapp")

    def test_away_with_nothing_to_charge(self):
        h = {"status": "no_need", "days": [], "lasts_until": at(4, 7, 30).isoformat(), "first_need": None}
        a = view(horizon=h, where="away")["today"]
        self.assertEqual(a["title"], "Auto ist nicht zu Hause")
        self.assertIn("Kein Laden nötig – reicht bis Do 07:30.", a["text"])

    def test_plugged_in_or_unknown_as_before(self):
        for where in (None, "home", "x"):
            self.assertEqual(view(where=where)["today"], view()["today"], where)
        self.assertEqual(view(plugged=True, where="away")["today"]["kind"], view(plugged=True)["today"]["kind"])

    def test_away_never_none_in_the_text(self):
        partial = {"status": "ok", "days": [{"departure": at(1, 7, 30).isoformat()}], "first_need": {"departure": at(1, 7, 30).isoformat()}}
        for lang in ("de", "en"):
            for where in ("away", "driving"):
                for h in (None, {}, partial, {"status": "ok"}, horizon()):
                    v = view(lang, horizon=h, where=where)["today"]
                    for key in ("title", "text", "alt"):
                        self.assertNotIn("None", v[key], (lang, where, h))

    def test_never_none_in_the_text(self):
        partial ={"status": "ok", "days": [{"departure": at(1, 7, 30).isoformat()}], "first_need": {"departure": at(1, 7, 30).isoformat()}}
        for lang in ("de", "en"):
            for h in (None, {}, partial, {"status": "ok"}, horizon()):
                v = view(lang, horizon=h)
                for key in ("title", "text", "alt"):
                    self.assertNotIn("None", v["today"][key], (lang, h))
                for key in ("fill_chart", "way_chart", "week_chart"):
                    if v[key]:
                        self.assertNotIn("None", v[key])
                        valid(v[key])


class ChartTests(unittest.TestCase):
    def test_all_charts_are_valid_svg_in_both_languages(self):
        for lang in ("de", "en"):
            for kw in ({}, dict(soc=30.0, plan=PLAN_TONIGHT, departure=at(1, 7, 30), target_soc=52.0, horizon=horizon(30.0), plugged=True),
                       dict(horizon=horizon(with_sun=False), daily_cap=None, efficiency_learned=False)):
                v = view(lang, **kw)
                for key in ("fill_chart", "way_chart", "week_chart"):
                    root = valid(v[key])
                    self.assertTrue(root.find("{http://www.w3.org/2000/svg}title").text, key)
                for key in ("fill_alt", "way_alt", "week_alt"):
                    self.assertTrue(v["today"][key], key)

    def test_fill_shows_sun_and_grid_to_the_target(self):
        svg = heute.chart_fill(30, 70, 10, "de")
        self.assertIn(ui.SONNE, svg)
        self.assertIn(ui.NETZ, svg)
        self.assertIn("Netz +30", svg)
        self.assertIn("Ziel 70 %", svg)
        self.assertIn("Ziel 45 % erreicht", heute.chart_fill(59, 45, 0, "de"))
        self.assertEqual(heute.chart_fill(None, 45), "")

    def test_way_has_now_trips_charge_and_departure(self):
        svg, alt = heute.chart_way(NOW, soc=30.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, efficiency_learned=True,
                                   plan=PLAN_TONIGHT, departure=at(1, 7, 30), target_soc=52.0, horizon=horizon(30.0), plugged=True, lang="de")
        valid(svg)
        for word in ("Der Weg bis zur Abfahrt morgen 07:30", "angesteckt", "Fahrt ca. 8 km", "kWh ins Auto", "aus der Wallbox",
                     "Verlust (13 %, gemessen)", "bereit mit 52 %"):
            self.assertIn(word, svg)
        self.assertIn("17,4 kWh ins Auto", alt)

    def test_week_rows_and_charging(self):
        svg, alt = heute.chart_week(NOW, soc=59.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=horizon(with_sun=False),
                                    daily_cap=80.0, lang="de")
        valid(svg)
        for word in ("Diese Woche bis Sa 28.11.", "erwartet", "Verbrauch", "× laden", "So", "heute", "Mo", "23.11.", "lang 46",
                     "ohne Laden", "Netz", "Grenze"):
            self.assertIn(word, svg)
        self.assertIn("stroke-dasharray='3 2'", svg)    # the limit
        self.assertIn("7 Tage", alt)
        self.assertNotIn("Sonnenanteil", svg)           # without a solar forecast no sun share
        en, _ = heute.chart_week(NOW, soc=59.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=horizon(), lang="en")
        self.assertIn("This week until Sat 28.11.", en)
        self.assertIn("sun share", en)

    def test_week_says_what_long_means(self):
        for lang, row, legend, said in (("de", "lang 46 km", "lang = an langen Tagen", "an langen Tagen bis 46 km"),
                                        ("en", "long 46 km", "long = on long days", "on long days up to 46 km")):
            svg, alt = heute.chart_week(NOW, soc=59.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=horizon(with_sun=False),
                                        daily_cap=80.0, lang=lang)
            valid(svg)
            self.assertIn(row, svg)
            self.assertIn(legend, svg)
            self.assertIn(said, alt)

    def test_week_says_what_the_marks_mean(self):
        for lang, mark, legend, said in (("de", "ohne Laden", "ohne Laden = fährt vom Ladestand der Vortage", "Mo: ohne Laden"),
                                         ("en", "no charge", "no charge = drives on the charge of the days before", "Mon: no charge")):
            svg, alt = heute.chart_week(NOW, soc=59.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=horizon(with_sun=False),
                                        daily_cap=80.0, lang=lang)
            valid(svg)
            self.assertIn(mark, svg)
            self.assertIn(legend, svg)
            self.assertIn(said, alt)
            self.assertNotIn(">Akku<", svg)
            self.assertNotIn(">battery<", svg)

    def test_charge_rows_are_not_cut(self):
        """Field 22.11.2026: "+32,0 kWh · −3,0 Verlu…" was cut on an iPhone. Large charges: every text fits into the row."""
        import re
        big = horizon_plan(NOW, 0.05 * CAP, CAP, CONS, [Trip(at(1, 7, 30), 120, 200, 150), Trip(at(3, 7, 30), 150, 230, 160)], None, 11.0,
                           efficiency=EFF, pref_kw=4.0)
        self.assertGreater(big["days"][0]["need_kwh"], 38.0)   # like "+38,3 kWh · −3,6 Verlust" and larger
        for lang, words in (("de", ("+43,9 kWh", "−5,7 kWh Verlust", "spät. ab heute 20:32")),
                            ("en", ("+43.9 kWh", "−5.7 kWh loss"))):
            svg, alt = heute.chart_week(NOW, soc=5.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=big, daily_cap=80.0,
                                        lang=lang)
            valid(svg)
            for w in words:
                self.assertIn(w, svg)
            self.assertNotIn("…", svg)
            for x, anchor, size, txt in re.findall(r"<text x='([0-9.]+)' y='[0-9.]+' text-anchor='(\w+)'[^>]*font-size='([0-9.]+)'>([^<]*)<",
                                                   svg):
                width = ui.breite_von(html.unescape(txt), float(size))
                lo = float(x) - (width if anchor == "end" else width / 2 if anchor == "middle" else 0)
                self.assertGreaterEqual(lo, 0, txt)
                self.assertLessEqual(lo + width, heute.W, txt)
            self.assertIn("Verlust" if lang == "de" else "loss", alt)   # the alt text stays complete

    def test_learned_capacity_shows_no_negative_loss(self):
        """0.10.3: a learned effective-capacity factor above 1 (0.54 kWh per point instead of 0.74) is no "gain": the charge rows
        say the energy per point instead of a loss, and the state of charge after the charge follows the factor."""
        f = 1.219
        svg, alt = heute.chart_way(NOW, soc=30.0, capacity_kwh=CAP, consumption=CONS, efficiency=f, efficiency_learned=True,
                                   plan=PLAN_TONIGHT, departure=at(1, 7, 30), target_soc=52.0, horizon=horizon(30.0), plugged=True, lang="de")
        valid(svg)
        self.assertNotIn("Verlust", svg)
        self.assertNotIn("−", alt)
        self.assertNotIn("ins Auto", svg)
        self.assertIn("aus der Wallbox", svg)
        self.assertIn(f"gelernt: {CAP / f / 100:.2f}".replace(".", ",") + " kWh je Prozentpunkt", svg)
        self.assertIn("20,0 kWh laden", svg)
        self.assertNotIn("…", svg)
        en, _ = heute.chart_way(NOW, soc=30.0, capacity_kwh=CAP, consumption=CONS, efficiency=f, efficiency_learned=True,
                                plan=PLAN_TONIGHT, departure=at(1, 7, 30), target_soc=52.0, horizon=horizon(30.0), plugged=True, lang="en")
        self.assertIn("learned: 0.82 kWh per point".replace("0.82", f"{CAP / f / 100:.2f}"), en)
        self.assertIn("charge 20.0 kWh", en)
        big = horizon_plan(NOW, 0.05 * CAP, CAP, CONS, [Trip(at(1, 7, 30), 120, 200, 150)], None, 11.0, efficiency=f, pref_kw=4.0)
        for lang in ("de", "en"):
            svg, alt = heute.chart_week(NOW, soc=5.0, capacity_kwh=CAP, consumption=CONS, efficiency=f, horizon=big, daily_cap=80.0, lang=lang)
            valid(svg)
            self.assertNotIn("Verlust" if lang == "de" else "loss", svg + alt)
            self.assertNotIn("−-", svg + alt)
            self.assertIn(f"+{big['days'][0]['need_kwh']:.1f}".replace(".", "," if lang == "de" else ".") + " kWh", svg)

    def test_week_without_look_ahead_is_empty(self):
        for h in (None, {}, {"status": "unknown_soc"}, {"status": "ok", "days": []}):
            self.assertEqual(heute.chart_week(NOW, soc=50.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=h), ("", ""))

    def test_old_look_ahead_without_the_display_keys(self):
        h = horizon()
        for d in h["days"]:
            for k in ("km", "km_high", "soc_start_pct", "soc_after_pct", "range_km"):
                d.pop(k)
        v = view(horizon=h)
        for key in ("fill_chart", "way_chart", "week_chart"):
            valid(v[key])
        self.assertNotIn("None", v["today"]["text"])

    def test_long_texts_are_cut_for_a_phone(self):
        self.assertEqual(ui.fit("kurz", 12, 200), "kurz")
        cut = ui.fit("x" * 80, 12, 100)
        self.assertTrue(cut.endswith("…"))
        self.assertLessEqual(ui.breite_von(cut, 12), 100 + 12)


class BlockTests(unittest.TestCase):
    def test_blocks_without_data_are_empty(self):
        self.assertEqual(ui.kachel(0, 0, 100, None, "km", "x"), "")
        self.assertEqual(ui.kacheln(0, [(None, "km", "x")]), "")
        self.assertEqual(ui.hantel(0, 100, 10, None, None), "")
        self.assertEqual(ui.pfeil(0, 100, 10, None, 50, ui.NETZ), "")
        self.assertEqual(ui.marke(100, 10, "", ui.OK), "")
        self.assertEqual(ui.hinweis(""), "")
        self.assertEqual(ui.text(0, 0, None), "")

    def test_status_never_by_colour_alone(self):
        for colour, sign in ui.STATUS_ZEICHEN.items():
            svg = ui.hinweis("Grenze überschritten", colour)
            valid(svg)
            self.assertIn(sign, svg)

    def test_blocks_make_valid_images(self):
        body = (ui.kacheln(0, [("190", "km", "erwartet"), ("40", "kWh", "Verbrauch")]) + ui.fortschritt(8, 60, 380, [(40, ui.AKZENT), (20, ui.SONNE)], 80)
                + ui.stapel(8, 90, 380, [(5, ui.SONNE), (10, ui.NETZ)], 20) + ui.spur(10, 200, 120, 80) + ui.hantel(10, 200, 120, 60, 40)
                + ui.pfeil(10, 200, 140, 20, 60, ui.NETZ) + ui.marke(390, 160, "Netz", ui.NETZ)
                + ui.legende(4, 190, [("ring", ui.AKZENT, "früh"), ("kreis", ui.AKZENT, "abends"), ("strich", ui.TEXT_STARK, "Grenze"), ("quadrat", ui.SONNE, "Sonne")]))
        valid(ui.svg(200, "Test & <Probe>", body))
        valid(ui.zeitstrahl("Titel", [{"main": "12:57", "sub": "jetzt", "title": "x", "right": "59 %"},
                                      {"main": "Di", "title": "y", "bar": ([(3, ui.SONNE)], 5), "note": "Verlust", "filled": True}]))
        valid(ui.zeitstrahl("leer", []))

    def test_no_plugwhen_imports(self):
        src = (Path(ui.__file__)).read_text(encoding="utf-8")
        self.assertNotIn("from .", src)
        self.assertNotIn("homeassistant", src)


class MoreChartTests(unittest.TestCase):
    """0.10.2: ready to switch and sun share as graphics instead of lines and a table."""

    CHECKS = [{"key": "trips", "value": 9, "need": 10, "ok": False}, {"key": "compare_days", "value": 14, "need": 14, "ok": True},
              {"key": "agree", "value": 92, "need": 90, "ok": True}, {"key": "solar", "value": 2, "need": 5, "ok": False},
              {"key": "other", "value": 1}]
    SUN = {"status": "ok", "last": {"kwh": 4.0, "sun_kwh": 1.0, "grid_kwh": 3.0, "sun_pct": 25},
           "week": {"kwh": 18.0, "sun_kwh": 5.0, "grid_kwh": 5.0, "sun_pct": 50}, "month": {"kwh": 0}}

    @staticmethod
    def _ok(svg):
        ET.fromstring(svg)
        return svg

    def test_checks_as_bars_with_numbers_in_the_alt_text(self):
        for lang, words in (("de", ("Fahrten gelernt 9 von 10 (offen)", "Gleich entschieden 92 % · ab 90 % (erfüllt)")),
                            ("en", ("trips learned 9 of 10 (open)", "decided the same 92 % · min. 90 % (done)"))):
            svg, alt = heute.chart_checks(self.CHECKS, lang)
            self._ok(svg)
            self.assertIn("width='400'", svg)
            self.assertIn("<title>", svg)
            self.assertNotIn("None", svg + alt)
            for w in words:
                self.assertIn(w, alt)
            self.assertEqual(alt.count(";"), 3)          # four checks, the unknown one is left out
            self.assertIn("✓", svg)                      # done is not told by colour alone

    TRIP = [{"key": "trips", "value": 6, "need": 6, "ok": True}, {"key": "departures", "value": 6, "need": 7, "ok": False},
            {"key": "departure_target", "value": 100, "need": 80, "ok": False, "count": 6, "min": 7, "reached": 6}]

    def test_checks_of_a_next_trip_wallbox(self):
        """0.10.2: "departures measured" and "target reached at departure" instead of the comparison with the wallbox."""
        for lang, words in (("de", ("Abfahrten gemessen 6 von 7 (offen)", "Ziel zur Abfahrt erreicht 6 von 7 Abfahrten (offen)")),
                            ("en", ("departures measured 6 of 7 (open)", "target reached at departure 6 of 7 departures (open)"))):
            svg, alt = heute.chart_checks(self.TRIP, lang)
            self._ok(svg)
            self.assertNotIn("None", svg + alt)
            for w in words:
                self.assertIn(w, alt)
            self.assertNotIn("Vergleich", alt)
            self.assertEqual(alt.count(";"), 2)
            self.assertNotIn("100 %", svg)                 # too few departures: the share is not shown yet
            for size in re.findall(r"font-size='(\d+)'", svg):
                self.assertGreaterEqual(int(size), 13)    # the 13 px rule
        enough = [self.TRIP[0], {"key": "departures", "value": 12, "need": 7, "ok": True},
                  {"key": "departure_target", "value": 83, "need": 80, "ok": True, "count": 12, "min": 7, "reached": 10}]
        svg, alt = heute.chart_checks(enough, "de")
        self.assertIn("Ziel zur Abfahrt erreicht 83 % · ab 80 % (erfüllt)", alt)
        self.assertIn("Abfahrten gemessen 12 von 7 (erfüllt)", alt)
        self.assertEqual(svg.count("✓"), 3)                # done is not told by colour alone
        self.assertIn("83 % · min. 80 % (done)", heute.chart_checks(enough, "en")[1])
        svg, alt = heute.chart_checks([{"key": "departure_target"}], "de")   # an incomplete check: no error, no "None"
        self._ok(svg)
        self.assertIn("0 von 7 Abfahrten", alt)

    def test_checks_without_data(self):
        for x in (None, [], [{"key": "other"}], ["x"]):
            self.assertEqual(heute.chart_checks(x, "de"), ("", ""))
        svg, alt = heute.chart_checks([{"key": "trips"}], "de")
        self._ok(svg)
        self.assertIn("– von –", alt)

    def test_sun_share_as_bars(self):
        for lang, words in (("de", ("Letzte Ladung: 4.0 kWh, davon 25 % Sonne", "7 Tage")), ("en", ("last charge", "50 % of it sun"))):
            svg, alt = heute.chart_sun_share(self.SUN, lang)
            self._ok(svg)
            self.assertNotIn("None", svg + alt)
            for w in words:
                self.assertIn(w.replace("4.0", heute._n(4.0, heute._t(lang))), alt)
            self.assertNotIn("30", alt)                  # no energy in 30 days: no row

    def test_sun_share_without_data(self):
        for x in (None, {}, {"status": "no_data"}, {"status": "ok"}, {"status": "ok", "last": {"kwh": 0}}):
            self.assertEqual(heute.chart_sun_share(x, "de"), ("", ""))


class TimeChipTests(unittest.TestCase):
    """0.10.2: the columns of the former week preview table as time chips in the charging rows of the week chart."""

    @staticmethod
    def _h(wallbox=True):
        h = horizon(soc=30.0, with_sun=False)
        for d in h["days"]:
            if wallbox and (d.get("need_kwh") or 0) > 0.2:
                d["wallbox_start"] = d.get("latest_start")
        return h

    def test_plug_in_and_wallbox_chips(self):
        for lang, words in (("de", ("anstecken ab", "Wallbox")), ("en", ("plug in from", "wallbox"))):
            svg, alt = heute.chart_week(NOW, soc=30.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=self._h(), lang=lang)
            valid(svg)
            for w in words:
                self.assertIn(w, svg)
                self.assertIn(w, alt)            # the times are in the alt text too
            self.assertIn("07:30", svg)          # the departure time next to the weekday
            self.assertNotIn("None", svg + alt)

    def test_no_chip_without_data(self):
        svg, _ = heute.chart_week(NOW, soc=30.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=self._h(False), lang="de")
        self.assertNotRegex(svg, r"Wallbox (heute|morgen|Mo|Di|Mi|Do|Fr|Sa|So) ")
        h = self._h(False)
        for d in h["days"]:
            d.pop("window_start", None)
        svg, _ = heute.chart_week(NOW, soc=30.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=h, lang="de")
        valid(svg)
        self.assertNotIn("anstecken ab", svg)

    def test_chips_block(self):
        row = ui.chips(10, 0, [("stecker", "anstecken ab Mo 17:30", ui.AKZENT), ("blitz", "", ui.NETZ),
                               ("uhr", "x" * 80, ui.SONNE)], 390)
        ET.fromstring(ui.svg(20, "t", row))
        self.assertIn("anstecken ab Mo 17:30", row)
        self.assertNotIn("xxxx", row)            # does not fit: left out, never over the edge
        self.assertEqual(ui.chips(0, 0, []), "")
        for form in ("stecker", "blitz", "uhr", "fahne"):
            ET.fromstring(ui.svg(12, "t", ui.symbol(form, 0, 0, ui.AKZENT)))
        self.assertEqual(ui.symbol("?", 0, 0, ui.AKZENT), "")


class NextDepartureTests(unittest.TestCase):
    """0.10.2: the card 'Next departure' as a graphic: headline, large state of charge with the bar to the target, chips."""

    TIP = {"kind": "charge", "day": "2026-11-23", "departure": at(2, 6).isoformat(), "kwh": 7.0,
           "latest_start": at(2, 5, 20).isoformat(), "latest_start_pref": at(2, 4, 12).isoformat()}

    def test_charging_needed_tomorrow(self):
        for lang, words in (("de", ("Morgen laden nötig – für Di 06:00", "86", "Ziel 70 %", "für 158 km", "angesteckt",
                                    "spätestens ab Di 04:12 · 4 kW", "volle Leistung ab Di 05:20", "fehlen 7 kWh")),
                            ("en", ("Charging needed tomorrow – for Tue 06:00", "target 70 %", "plugged in", "latest from Tue 04:12 · 4 kW",
                                    "full power from Tue 05:20", "7 kWh missing"))):
            svg, alt = heute.chart_next(NOW, soc=86.0, plugged=True, target_soc=69.8, km=158.4, departure=at(1, 7, 30), tip=self.TIP,
                                        pref_kw=4.0, lang=lang)
            valid(svg)
            for w in words:
                self.assertIn(w, alt)          # every number in the alt text
            self.assertIn("width='400'", svg)
            self.assertNotIn("None", svg + alt)

    def test_headlines(self):
        ready, _ = heute.chart_next(NOW, soc=80.0, plugged=False, target_soc=60.0, km=None, departure=at(1, 7, 30), lang="de")
        self.assertIn("Bereit für morgen 07:30", ready)
        self.assertIn("nicht angesteckt", ready)
        to, _ = heute.chart_next(NOW, soc=40.0, plugged=None, target_soc=60.0, km=None, departure=at(1, 7, 30), lang="de")
        self.assertIn("Bis morgen 07:30 auf 60 %", to)
        self.assertNotIn("angesteckt", to)    # unknown: no chip
        no, _ = heute.chart_next(NOW, soc=40.0, plugged=True, target_soc=99.0, km=None, departure=at(1, 7, 30), reachable=False, lang="de")
        self.assertIn("Voller Akku reicht nicht ganz", no)
        sun, alt = heute.chart_next(NOW, soc=50.0, plugged=None, target_soc=60.0, km=None, departure=None, lang="en",
                                    tip={"kind": "sun", "day": "2026-11-23", "kwh": 5.0, "sun_from": at(1, 10).isoformat(),
                                         "sun_to": at(1, 13).isoformat()})
        self.assertIn("Charge ahead with the sun tomorrow", alt)
        self.assertIn("sun 10:00-13:00", alt)
        pre, alt = heute.chart_next(NOW, soc=50.0, plugged=True, target_soc=60.0, km=None, departure=at(1, 7, 30), lang="de",
                                    pre_evening={"by": at(1, 6).isoformat(), "kwh": 4.2})
        self.assertIn("Wird schon vorher geladen", alt)
        self.assertIn("bis morgen 06:00 · 4,2 kWh", alt)
        ahead, alt = heute.chart_next(NOW, soc=50.0, plugged=True, target_soc=60.0, km=None, departure=at(1, 7, 30), lang="de",
                                      ahead={"filling": True, "target_soc": 80, "days": 3})
        self.assertIn("im Voraus bis 80 % (3 Tage)", alt)

    def test_comfort_sun_first_chip(self):
        """0.11.0: the comfort part sun first - the chip names the wish and that it comes with the sun."""
        for lang, word in (("de", "mit Sonne bis 98 % (3 Tage)"), ("en", "with the sun up to 98 % (3 days)")):
            svg, alt = heute.chart_next(NOW, soc=46.0, plugged=True, target_soc=50.9, km=None, departure=at(1, 12), lang=lang,
                                        ahead={"filling": True, "target_soc": 50.9, "wish_soc": 97.6, "days": 3, "sun_first": "sun"})
            valid(svg)
            self.assertIn(word, alt)
            self.assertNotIn("Voraus bis 51", alt)
        _svg, alt = heute.chart_next(NOW, soc=46.0, plugged=True, target_soc=50.9, km=None, departure=at(1, 12), lang="de",
                                     ahead={"filling": True, "target_soc": 97.6, "days": 3, "sun_first": "grid_now"})
        self.assertIn("im Voraus bis 98 % (3 Tage)", alt)                # the grid is due: as before

    def test_at_least_and_charged_to(self):
        """Several days at once: the plan charges above the need of the next departure - both values, two marks."""
        for lang, words in (("de", ("Bis morgen 07:30 mindestens 53 % – geladen wird auf 95 %", "mindestens 53 %", "für 108 km",
                                    "Ziel 95 %", "im Voraus bis 95 % (3 Tage)")),
                            ("en", ("At least 53 % by tomorrow 07:30 – charging to 95 %", "at least 53 %", "for 108 km", "target 95 %"))):
            svg, alt = heute.chart_next(NOW, soc=48.0, plugged=True, target_soc=53.0, km=108.4, departure=at(1, 7, 30), lang=lang,
                                        ahead={"filling": True, "target_soc": 95.0, "days": 3}, goal_soc=95.0)
            valid(svg)
            for w in words:
                self.assertIn(w, alt)
            self.assertIn("stroke-dasharray", svg)          # the second, hollow mark
            self.assertNotIn("None", svg + alt)
            sizes = [float(x) for x in __import__("re").findall(r"<text[^>]*font-size='([0-9.]+)'", svg)]
            self.assertGreaterEqual(min(sizes), 13)

    def test_one_mark_when_must_is_the_target(self):
        for goal in (60.0, 60.3, None, "x"):
            svg, alt = heute.chart_next(NOW, soc=40.0, plugged=None, target_soc=60.0, km=None, departure=at(1, 7, 30), lang="de",
                                        goal_soc=goal)
            valid(svg)
            self.assertIn("Bis morgen 07:30 auf 60 %", alt)
            self.assertIn("Ziel 60 %", alt)
            self.assertNotIn("mindestens", alt)
            self.assertNotIn("stroke-dasharray", svg)
        _, alt = heute.chart_next(NOW, soc=40.0, plugged=None, target_soc=None, km=None, departure=at(1, 7, 30), lang="en", goal_soc=95.0)
        self.assertNotIn("at least", alt)                    # no need known: nothing to compare

    def test_missing_data(self):
        self.assertEqual(heute.chart_next(NOW, soc=None, plugged=None, target_soc=None, km=None, departure=None), ("", ""))
        svg, alt = heute.chart_next(NOW, soc=55.0, plugged=None, target_soc=None, km=None, departure=None, lang="de")
        valid(svg)
        self.assertIn("55", alt)
        self.assertNotIn("Ziel", alt)
        svg, alt = heute.chart_next(NOW, soc=None, plugged=None, target_soc=None, km=None, departure=at(1, 7), lang="en",
                                    tip={"kind": "charge", "day": "x", "kwh": None})
        valid(svg)
        self.assertNotIn("None", svg + alt)


if __name__ == "__main__":
    unittest.main()
