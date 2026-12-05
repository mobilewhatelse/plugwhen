"""L10 (KONZEPT_ALLE_WALLBOXEN, I): costs in € per charge and per week from the local charge log - grid kWh times the energy price
plus sun kWh times the feed-in tariff given up, the same for every mode. Without a price no costs. Pure module, no Home Assistant."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import kosten  # noqa: E402

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=TZ)      # Thursday


def row(day: int, kwh: float, sun: float | None = None, h: int = 22) -> dict:
    r = {"s": datetime(2026, 12, day, h, 0, tzinfo=TZ).isoformat(), "e": datetime(2026, 12, day, h + 1, 0, tzinfo=TZ).isoformat(),
         "kwh": kwh}
    if sun is not None:
        r.update(sun_kwh=sun, grid_kwh=round(kwh - sun, 2), sun_pct=round(sun / kwh * 100))
    return r


class ChargeCostTests(unittest.TestCase):
    def test_no_price_no_costs(self):
        self.assertIsNone(kosten.charge_cost(row(1, 10.0, 4.0), None, 0.08))
        self.assertIsNone(kosten.costs([row(1, 10.0, 4.0)], NOW, None, 0.08))
        self.assertIsNone(kosten.costs([row(1, 10.0, 4.0)], NOW, 0.0, 0.08))

    def test_only_grid(self):
        c = kosten.charge_cost(row(1, 10.0, 0.0), 0.30, 0.08)
        self.assertEqual((c["grid_eur"], c["sun_eur"], c["eur"], c["measured"]), (3.0, 0.0, 3.0, True))

    def test_a_mix(self):
        # 6 kWh grid x 0.30 + 4 kWh sun x 0.08 (the feed-in tariff given up) = 1.80 + 0.32 = 2.12
        c = kosten.charge_cost(row(1, 10.0, 4.0), 0.30, 0.08)
        self.assertEqual((c["grid_eur"], c["sun_eur"], c["eur"]), (1.8, 0.32, 2.12))

    def test_no_feed_in_the_sun_is_free(self):
        c = kosten.charge_cost(row(1, 10.0, 4.0), 0.30, None)
        self.assertEqual((c["sun_eur"], c["eur"]), (0.0, 1.8))

    def test_without_a_measurement_all_counts_as_grid(self):
        c = kosten.charge_cost(row(1, 10.0), 0.30, 0.08)
        self.assertEqual((c["eur"], c["measured"]), (3.0, False))


class WeekTests(unittest.TestCase):
    def test_per_week_and_the_last_charges(self):
        rows = [row(1, 10.0, 4.0), row(2, 5.0, 5.0, h=12), row(24 - 23, 2.0, 0.0, h=6)]   # Tue, Wed, Tue morning
        rows.append({"s": datetime(2026, 11, 24, 22, 0, tzinfo=TZ).isoformat(), "kwh": 20.0, "sun_kwh": 0.0, "grid_kwh": 20.0,
                     "sun_pct": 0})
        c = kosten.costs(rows, NOW, 0.30, 0.08)
        self.assertEqual(c["price"], 0.30)
        self.assertEqual(c["feed_in"], 0.08)
        weeks = {w["week"]: w for w in c["weeks"]}
        self.assertEqual(weeks["2026-W49"]["eur"], round(2.12 + 0.40 + 0.60, 2))
        self.assertEqual(weeks["2026-W49"]["charges"], 3)
        self.assertEqual(weeks["2026-W48"]["eur"], 6.0)
        self.assertEqual(c["weeks"][-1]["week"], "2026-W49")              # the latest week last (the chart goes left to right)
        self.assertEqual(len(c["weeks"]), kosten.WEEKS)                    # empty weeks are there too, with 0
        self.assertEqual(c["last"]["eur"], 0.40)                            # the latest charge by its start
        self.assertLessEqual(len(c["charges"]), kosten.CHARGES)

    def test_old_charges_left_out(self):
        old = {"s": (NOW - timedelta(days=70)).isoformat(), "kwh": 20.0, "sun_pct": 0, "sun_kwh": 0.0, "grid_kwh": 20.0}
        c = kosten.costs([old], NOW, 0.30, 0.08)
        self.assertEqual(sum(w["eur"] for w in c["weeks"]), 0.0)
        self.assertIsNone(c["last"])

    def test_broken_rows_do_not_stop_it(self):
        c = kosten.costs([{"s": "kaputt", "kwh": 3}, {"kwh": None}, row(1, 10.0, 4.0)], NOW, 0.30, 0.08)
        self.assertEqual(c["last"]["eur"], 2.12)


class ChartTests(unittest.TestCase):
    """The costs as bars per week in the style of the other charts (grid blue, sun yellow), no table; an alt text with the numbers."""

    def test_bars_per_week_and_valid_svg(self):
        import xml.etree.ElementTree as ET
        from charts import BLUE, SUN, chart_costs
        c = kosten.costs([row(1, 10.0, 4.0), row(2, 5.0, 5.0, h=12)], NOW, 0.30, 0.08)
        for lang in ("de", "en"):
            svg, alt = chart_costs(c, lang)
            ET.fromstring(svg)
            self.assertIn(BLUE, svg)
            self.assertIn(SUN, svg)
            self.assertIn("2,52 €" if lang == "de" else "€2.52", svg)    # this week: 2.12 + 0.40
            self.assertIn("2,52" if lang == "de" else "2.52", alt)
            self.assertNotIn("<table", svg)

    def test_the_currency_of_home_assistant(self):
        # review 05.12.2026, N5: the option says "in your currency", the chart wrote € always
        from charts import chart_costs
        c = kosten.costs([row(1, 10.0, 4.0), row(2, 5.0, 5.0, h=12)], NOW, 0.30, 0.08)
        svg, alt = chart_costs(c, "de", "CHF")
        self.assertIn("2,52 CHF", svg)
        self.assertIn("2,52 CHF", alt)
        self.assertNotIn("€", svg + alt)
        svg, alt = chart_costs(c, "en", "CHF")
        self.assertIn("CHF 2.52", svg)
        self.assertNotIn("€", svg + alt)
        svg, _alt = chart_costs(c, "en", "$")
        self.assertIn("$2.52", svg)
        self.assertIn("2,52 €", chart_costs(c, "de")[0])                 # without a currency: € as before

    def test_without_a_price_no_chart(self):
        from charts import chart_costs
        self.assertEqual(chart_costs(None, "de"), (None, ""))

    def test_no_charges_yet_a_short_note(self):
        import xml.etree.ElementTree as ET
        from charts import chart_costs
        svg, _alt = chart_costs(kosten.costs([], NOW, 0.30, None), "de")
        ET.fromstring(svg)
        self.assertIn("Noch keine Ladung", svg)


class DashboardTests(unittest.TestCase):
    def test_the_chart_card_under_the_sun_share(self):
        import json
        from dashboard import ENTITY_KEYS, build_views
        car = [{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}]
        for lang in ("de", "en"):
            self.assertIn("'sensor.car_sun_share', 'cost_chart'", json.dumps(build_views(car, lang)))

    def test_the_options_in_both_languages(self):
        import json
        root = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
        for name in ("strings.json", "translations/en.json", "translations/de.json"):
            st = json.loads((root / name).read_text(encoding="utf-8"))["options"]["step"]["init"]
            for key in ("energy_price", "feed_in_tariff"):
                self.assertTrue(st["data"][key] and st["data_description"][key], (name, key))


if __name__ == "__main__":
    unittest.main()
