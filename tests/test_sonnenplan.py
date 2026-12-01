"""Sonnenausbau 1, D: the sun charging plan as a graphic (decision of the user 01.12.2026: a graphic, no table, only shown, no
message).

`sonnenplan.sun_plan` (pure) gives for each of the next 3 to 7 days (from "several days"): the usable sun (kWh the wallbox could
take from the forecast), how much of it is planned (car at home and usually plugged in, times SUN_TRUST; nothing without a learned
habit), the rest from the grid (from the look-ahead), the expected state of charge at the departure, and a flag "much sun, but the
car is not plugged in or mostly away" with its reason. `charts.chart_sun_plan` draws it as bars."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import charts  # noqa: E402
import sonnenplan as sp  # noqa: E402
import voraus as vo  # noqa: E402
from horizon import Trip, horizon_plan  # noqa: E402

TZ = timezone(timedelta(hours=1))
MON_6 = datetime(2026, 11, 16, 6, 0, tzinfo=TZ)
CAP, CONS, EFF = 66.0, 0.21, 0.9
ALWAYS = {(wd, h): 1.0 for wd in range(7) for h in range(24)}
NIGHTS = {(wd, h): (1.0 if h >= 18 or h < 7 else 0.0) for wd in range(7) for h in range(24)}


def sunny(days=range(0, 5), kw=5.0, hours=range(10, 15)) -> dict:
    d0 = MON_6.replace(hour=0)
    return {d0 + timedelta(days=d, hours=h, minutes=m): kw for d in days for h in hours for m in (0, 15, 30, 45)}


def commute(km=60.0) -> list[Trip]:
    """Every day at 07:00, away 3 h + 5 h = until 15:00: the sun from 10 to 15 h shines while the car is away."""
    return [Trip(MON_6.replace(hour=7) + timedelta(days=i), km, km + 100.0, km) for i in range(7)]


def short() -> list[Trip]:
    """Every day a short trip at 06:30 (6 km, away 3.5 h): at home from 10:00, the whole sun of the day."""
    return [Trip(MON_6.replace(minute=30) + timedelta(days=i), 6.0, 106.0, 8.0) for i in range(7)]


def plan(trips, sun_kw, share, days=3, soc_kwh=30.0):
    hz = horizon_plan(MON_6, soc_kwh, CAP, CONS, trips, sun_kw, 11.0, efficiency=EFF, days=days, cap_soc=80.0, plug_share=share)
    return sp.sun_plan(MON_6, sun_kw, 11.0, trips, share, hz, days)


class DataTests(unittest.TestCase):
    def test_no_forecast_nothing(self):
        for s in (None, {}):
            r = plan(commute(), s, ALWAYS)
            self.assertEqual((r["status"], r["days"]), ("no_forecast", []))
        svg, alt = charts.chart_sun_plan(plan(commute(), None, ALWAYS), "de")
        self.assertIsNone(svg)
        self.assertEqual(alt, "")
        self.assertEqual(charts.chart_sun_plan(None, "de"), (None, ""))

    def test_three_to_seven_days(self):
        for days, n in ((1, 3), (3, 3), (5, 5), (7, 7), (10, 7)):
            self.assertEqual(len(plan(commute(), sunny(range(0, 7)), ALWAYS, days=min(days, vo.MAX_DAYS))["days"]), n, days)
        self.assertEqual(len(sp.sun_plan(MON_6, sunny(), 11.0, commute(), ALWAYS, None, 10)["days"]), 7)

    def test_much_sun_and_plugged_in(self):
        trips = short()
        r = plan(trips, sunny(), ALWAYS)
        self.assertEqual(r["sun_basis"], "plug_times")
        day = r["days"][0]
        self.assertEqual(day["date"], "2026-11-16")
        self.assertAlmostEqual(day["sun_kwh"], 25.0, delta=0.05)                  # 5 h at 5 kW
        self.assertAlmostEqual(day["planned_kwh"], 25.0 * vo.SUN_TRUST, delta=0.05)
        self.assertAlmostEqual(day["unused_kwh"], 25.0 - 25.0 * vo.SUN_TRUST, delta=0.05)
        self.assertFalse(day["flag"])
        self.assertIsNone(day["reason"])
        self.assertTrue(day["sun_known"])

    def test_much_sun_and_away(self):
        r = plan(commute(), sunny(), ALWAYS)
        day = r["days"][0]
        self.assertAlmostEqual(day["sun_kwh"], 25.0, delta=0.05)
        self.assertEqual(day["planned_kwh"], 0.0)
        self.assertEqual((day["flag"], day["reason"]), (True, "away"))

    def test_much_sun_at_home_but_not_plugged_in(self):
        trips = short()
        r = plan(trips, sunny(), NIGHTS)                 # plugged in only at night
        self.assertEqual((r["days"][1]["flag"], r["days"][1]["reason"]), (True, "not_plugged"))
        self.assertEqual(r["days"][1]["planned_kwh"], 0.0)

    def test_no_habit_no_sun_planned(self):
        trips = short()
        r = plan(trips, sunny(), None)
        self.assertEqual(r["sun_basis"], "none")
        self.assertTrue(all(d["planned_kwh"] == 0.0 for d in r["days"]))
        self.assertEqual((r["days"][0]["flag"], r["days"][0]["reason"]), (True, "no_habit"))

    def test_little_sun_no_flag(self):
        r = plan(commute(), sunny(kw=1.5, hours=range(11, 13)), ALWAYS)        # 3 kWh: not much
        self.assertFalse(any(d["flag"] for d in r["days"]))

    def test_beyond_the_forecast_nothing_is_said(self):
        r = plan(commute(), sunny(range(0, 2)), ALWAYS, days=5)
        self.assertTrue(r["days"][1]["sun_known"])
        self.assertFalse(r["days"][3]["sun_known"])
        self.assertIsNone(r["days"][3]["sun_kwh"])
        self.assertFalse(r["days"][3]["flag"])

    def test_grid_and_state_of_charge_from_the_look_ahead(self):
        trips = commute()
        hz = horizon_plan(MON_6, 10.0, CAP, CONS, trips, sunny(), 11.0, efficiency=EFF, days=3, cap_soc=80.0, plug_share=ALWAYS)
        r = sp.sun_plan(MON_6, sunny(), 11.0, trips, ALWAYS, hz, 3)
        for d, row in zip(r["days"], hz["days"]):
            self.assertEqual(d["departure"], row["departure"])
            self.assertEqual(d["grid_kwh"], row["grid_kwh"])
            self.assertEqual(d["soc_departure_pct"], row["soc_start_pct"])
        r = sp.sun_plan(MON_6, sunny(), 11.0, trips, ALWAYS, None, 3)            # no look-ahead (state of charge unknown)
        self.assertIsNone(r["days"][0]["grid_kwh"])
        self.assertIsNone(r["days"][0]["soc_departure_pct"])

    def test_today_only_from_now_on(self):
        late = MON_6.replace(hour=13)
        r = sp.sun_plan(late, sunny(), 11.0, [], ALWAYS, None, 3)
        self.assertAlmostEqual(r["days"][0]["sun_kwh"], 10.0, delta=0.05)          # 13 to 15 h
        self.assertIsNone(r["days"][0]["departure"])


class ChartTests(unittest.TestCase):
    def test_bars_and_the_flag_no_table(self):
        r = plan(commute(), sunny(), ALWAYS)
        for lang, word, flag_text in (("de", "Sonne eingeplant", "meist weg"), ("en", "sun planned", "mostly away")):
            svg, alt = charts.chart_sun_plan(r, lang)
            self.assertTrue(svg.startswith("<svg"))
            self.assertIn(word, svg)
            self.assertIn(flag_text, svg)
            self.assertIn(charts.SUN, svg)
            self.assertIn(charts.BLUE, svg)
            self.assertIn("!", svg)                                  # the marker above a flagged day
            self.assertNotIn("<table", svg)
            self.assertNotIn("foreignObject", svg)
            self.assertIn("25", alt)

    def test_texts_for_the_reasons_and_no_habit(self):
        trips = short()
        svg, _ = charts.chart_sun_plan(plan(trips, sunny(), None), "de")
        self.assertIn("noch keine Ansteckzeiten", svg)
        svg, _ = charts.chart_sun_plan(plan(trips, sunny(), None), "en")
        self.assertIn("no plug-in times", svg)
        svg, _ = charts.chart_sun_plan(plan(trips, sunny(), NIGHTS), "de")
        self.assertIn("nicht angesteckt", svg)
        for lang in ("de", "en"):
            for key in sp.REASONS:
                self.assertTrue(charts.T[lang]["sp_" + key])

    def test_no_message_module_knows_it(self):
        root = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
        for module in ("messages.py", "notice.py"):
            src = (root / module).read_text(encoding="utf-8")
            self.assertNotIn("sun_plan", src, module)
            self.assertNotIn("sonnenplan", src, module)


class WhoDecidesTests(unittest.TestCase):
    """KONZEPT_ALLE_WALLBOXEN L8: the graphic says who decides. A wallbox with start/stop only cannot carry out the sun (L2):
    nothing planned, the sun flagged with the reason `no_sun_mode`. With evcc a line says that evcc charges by its own plan."""

    def test_without_a_sun_mode_the_sun_is_not_planned(self):
        hz = horizon_plan(MON_6, 30.0, CAP, CONS, short(), sunny(), 11.0, efficiency=EFF, days=3, cap_soc=80.0, plug_share=ALWAYS)
        r = sp.sun_plan(MON_6, sunny(), 11.0, short(), ALWAYS, hz, 3, sun_exec=False)
        self.assertFalse(r["sun_exec"])
        for d in r["days"]:
            self.assertEqual(d["planned_kwh"], 0.0)
            self.assertEqual((d["flag"], d["reason"]), (True, "no_sun_mode"))
            self.assertEqual(d["unused_kwh"], d["sun_kwh"])
        for lang, text in (("de", "Start/Stopp"), ("en", "start/stop")):
            svg, alt = charts.chart_sun_plan(r, lang)
            self.assertIn(text, svg)
            self.assertIn(text, alt)

    def test_with_a_sun_mode_as_before(self):
        self.assertEqual(plan(short(), sunny(), ALWAYS), {**plan(short(), sunny(), ALWAYS), "sun_exec": True, "decides": None})
        r = plan(short(), sunny(), ALWAYS)
        self.assertTrue(r["sun_exec"])
        self.assertFalse(any(d["reason"] == "no_sun_mode" for d in r["days"]))

    def test_evcc_decides(self):
        hz = horizon_plan(MON_6, 30.0, CAP, CONS, short(), sunny(), 11.0, efficiency=EFF, days=3, cap_soc=80.0, plug_share=ALWAYS)
        r = sp.sun_plan(MON_6, sunny(), 11.0, short(), ALWAYS, hz, 3, decides="evcc")
        self.assertEqual(r["decides"], "evcc")
        for lang, text in (("de", "evcc lädt nach seinem eigenen Plan"), ("en", "evcc charges by its own plan")):
            self.assertIn(text, charts.chart_sun_plan(r, lang)[0])
        self.assertNotIn("evcc", charts.chart_sun_plan(plan(short(), sunny(), ALWAYS), "de")[0])


class SensorAndDashboardTests(unittest.TestCase):
    """The plan sensor carries the plan and the graphic out of the recorder; the week view shows the graphic only with a
    forecast (an empty markdown card is hidden)."""

    KEYS = ("sun_plan", "sun_plan_chart", "sun_plan_alt")

    def test_attributes_on_the_plan_sensor_out_of_the_recorder(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_unrecorded import unrecorded

        self.assertTrue(set(self.KEYS) <= unrecorded("sensor.py", "ChargePlanSensor"))
        src = (Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen" / "sensor.py").read_text(encoding="utf-8")
        for key in self.KEYS:
            self.assertIn(f'"{key}"', src)

    def test_week_card_only_with_a_forecast(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from dashboard import ENTITY_KEYS, build_views
        from test_dashboard_pause import cards
        from test_vorhalt_anzeige import render

        car = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
        for lang in ("de", "en"):
            found = [c for c in cards(build_views(car, lang), "woche") if c["type"] == "markdown" and "sun_plan_chart" in c["content"]]
            self.assertEqual(len(found), 1, lang)
            self.assertFalse(found[0]["show_empty"])
            self.assertEqual(render(found[0]["content"], {}).strip(), "")                     # no forecast: nothing
            self.assertEqual(render(found[0]["content"], {"sun_plan_chart": None}).strip(), "")
            shown = render(found[0]["content"], {"sun_plan_chart": "<svg/>", "sun_plan_alt": "Mo 25 kWh"})
            self.assertIn("data:image/svg+xml", shown)
            self.assertIn("Mo 25 kWh", shown)


if __name__ == "__main__":
    unittest.main()
