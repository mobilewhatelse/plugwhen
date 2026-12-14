"""0.11.0: the rough class "solar share of charging" for the weekly statistics (sonnenklasse.py, pure Python).

A local daily count (date -> per car: charged kWh, measured kWh, kWh from the sun) in Plugwhen's store, 30 days kept; the
sum of the last 7 days over all cars gives ONE of three classes. Only the class may leave Home Assistant, never a number.
"""

from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import sonnenklasse as sk  # noqa: E402

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 14, 20, 0, tzinfo=TZ)


def row(start: datetime, kwh: float, sun_kwh: float | None) -> dict:
    """A finished charge as the charge log writes it (ladeprotokoll.ChargeLog.finish)."""
    r = {"s": start.isoformat(), "e": (start + timedelta(hours=2)).isoformat(), "kwh": kwh}
    if sun_kwh is not None:
        r.update(sun_kwh=sun_kwh, grid_kwh=round(kwh - sun_kwh, 2), sun_pct=round(sun_kwh / kwh * 100))
    return r


class ClassTests(unittest.TestCase):
    """Fixed limits 30 % and 60 %: exactly 30 and exactly 60 belong to the middle class."""

    def test_limits(self):
        self.assertEqual(sk.klasse(0.0), "unter_30")
        self.assertEqual(sk.klasse(29.9), "unter_30")
        self.assertEqual(sk.klasse(30.0), "30_bis_60")
        self.assertEqual(sk.klasse(60.0), "30_bis_60")
        self.assertEqual(sk.klasse(60.1), "ueber_60")
        self.assertEqual(sk.klasse(100.0), "ueber_60")

    def test_only_three_values(self):
        self.assertEqual(sk.CLASSES, ("unter_30", "30_bis_60", "ueber_60"))

    def test_switch_on(self):
        self.assertIs(sk.SEND_SUN_CLASS, True)


class CountTests(unittest.TestCase):
    def test_counts_per_day_and_car(self):
        st: dict = {}
        self.assertTrue(sk.count_charge(st, "car_a", row(NOW - timedelta(hours=5), 10.0, 4.0), NOW))
        self.assertTrue(sk.count_charge(st, "car_b", row(NOW - timedelta(hours=4), 6.0, 6.0), NOW))
        day = st["tage"]["2026-12-14"]
        self.assertEqual(day["car_a"], {"kwh": 10.0, "gemessen": 10.0, "sonne": 4.0})
        self.assertEqual(day["car_b"], {"kwh": 6.0, "gemessen": 6.0, "sonne": 6.0})

    def test_same_charge_counts_once(self):
        st: dict = {}
        r = row(NOW - timedelta(hours=5), 10.0, 4.0)
        self.assertTrue(sk.count_charge(st, "car_a", r, NOW))
        self.assertFalse(sk.count_charge(st, "car_a", dict(r), NOW + timedelta(minutes=5)))
        self.assertEqual(sk.week(st, NOW)["kwh"], 10.0)

    def test_unmeasured_charge_counts_only_as_charged(self):
        st: dict = {}
        sk.count_charge(st, "car_a", row(NOW - timedelta(hours=5), 8.0, None), NOW)
        self.assertEqual(st["tage"]["2026-12-14"]["car_a"], {"kwh": 8.0, "gemessen": 0.0, "sonne": 0.0})

    def test_broken_rows_and_store(self):
        st: dict = {"tage": "kaputt", "zuletzt": 3}
        self.assertFalse(sk.count_charge(st, "car_a", {"kwh": "x"}, NOW))
        self.assertFalse(sk.count_charge(st, "car_a", None, NOW))
        self.assertTrue(sk.count_charge(st, "car_a", row(NOW, 5.0, 1.0), NOW))
        self.assertIsNone(sk.week_class({"tage": {"nicht-datum": {"a": {"kwh": 99}}}}, NOW))
        self.assertIsNone(sk.week_class(None, NOW))
        self.assertIsNone(sk.week_class("x", NOW))

    def test_kept_30_days(self):
        st: dict = {}
        sk.count_charge(st, "car_a", row(NOW - timedelta(days=40), 10.0, 5.0), NOW - timedelta(days=40))
        sk.count_charge(st, "car_a", row(NOW - timedelta(days=20), 10.0, 5.0), NOW - timedelta(days=20))
        sk.count_charge(st, "car_a", row(NOW, 10.0, 5.0), NOW)
        self.assertEqual(sorted(st["tage"]), ["2026-11-24", "2026-12-14"])


class WeekTests(unittest.TestCase):
    def fill(self, sun_kwh: float, kwh: float = 10.0) -> dict:
        st: dict = {}
        sk.count_charge(st, "car_a", row(NOW - timedelta(days=2), kwh, sun_kwh), NOW - timedelta(days=2))
        return st

    def test_edges(self):
        self.assertEqual(sk.week_class(self.fill(2.99), NOW), "unter_30")   # 29.9 %
        self.assertEqual(sk.week_class(self.fill(3.0), NOW), "30_bis_60")   # 30 %
        self.assertEqual(sk.week_class(self.fill(6.0), NOW), "30_bis_60")   # 60 %
        self.assertEqual(sk.week_class(self.fill(6.01), NOW), "ueber_60")   # 60.1 %

    def test_below_5_kwh_no_class(self):
        self.assertIsNone(sk.week_class(self.fill(4.0, kwh=4.9), NOW))
        self.assertEqual(sk.week_class(self.fill(4.0, kwh=5.0), NOW), "ueber_60")

    def test_unmeasured_energy_does_not_make_the_5_kwh(self):
        st: dict = {}
        sk.count_charge(st, "car_a", row(NOW - timedelta(days=1), 20.0, None), NOW - timedelta(days=1))
        sk.count_charge(st, "car_a", row(NOW, 4.0, 4.0), NOW)
        self.assertIsNone(sk.week_class(st, NOW))   # only 4 kWh measured: says nothing yet

    def test_only_the_last_7_days(self):
        st: dict = {}
        sk.count_charge(st, "car_a", row(NOW - timedelta(days=7), 50.0, 0.0), NOW - timedelta(days=7))   # 8th day back
        sk.count_charge(st, "car_a", row(NOW - timedelta(days=6), 10.0, 9.0), NOW - timedelta(days=6))
        self.assertEqual(sk.week(st, NOW), {"kwh": 10.0, "gemessen": 10.0, "sonne": 9.0})
        self.assertEqual(sk.week_class(st, NOW), "ueber_60")

    def test_one_class_over_all_cars(self):
        st: dict = {}
        sk.count_charge(st, "car_a", row(NOW - timedelta(days=1), 10.0, 0.0), NOW - timedelta(days=1))
        sk.count_charge(st, "car_b", row(NOW - timedelta(days=1), 10.0, 10.0), NOW - timedelta(days=1))
        self.assertEqual(sk.week(st, NOW), {"kwh": 20.0, "gemessen": 20.0, "sonne": 10.0})
        self.assertEqual(sk.week_class(st, NOW), "30_bis_60")   # 50 % of the sum, not one car's

    def test_survives_the_store(self):
        """A restart: the store is JSON; loaded again, the daily counts are the same."""
        st = self.fill(8.0)
        again = json.loads(json.dumps(st))
        self.assertEqual(sk.week_class(again, NOW), "ueber_60")
        self.assertFalse(sk.count_charge(again, "car_a", row(NOW - timedelta(days=2), 10.0, 8.0), NOW))   # same charge


if __name__ == "__main__":
    unittest.main(verbosity=2)
