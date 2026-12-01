"""Coordinator: the costs in € (KONZEPT_ALLE_WALLBOXEN L10) - the attribute `costs` of the sensor "sun share charging" from the local
charge log with the prices of the connections; without an energy price nothing.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import sys
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from homeassistant.util import dt as dt_util  # noqa: E402

from custom_components.plugwhen import coordinator as co  # noqa: E402


def plug(options: dict, rows: list[dict]) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.entry = SimpleNamespace(options=options)
    charges = SimpleNamespace(rows=rows)
    p.protokoll = SimpleNamespace(car=lambda sub: (charges, None), windows=SimpleNamespace(rows=[]), days_count=lambda sub: 3)
    p._meter_ids = lambda v, now=None: {"grid": "sensor.grid"}
    return p


def rows() -> list[dict]:
    s = dt_util.now() - timedelta(hours=5)
    return [{"s": s.isoformat(), "e": (s + timedelta(hours=1)).isoformat(), "kwh": 10.0, "sun_kwh": 4.0, "grid_kwh": 6.0,
             "sun_pct": 40}]


class CostTests(unittest.TestCase):
    def test_with_prices_the_attribute(self):
        v = co.Vehicle("sub", "Auto", {})
        out = plug({co.O_ENERGY_PRICE: 0.30, co.O_FEED_IN: 0.08}, rows()).sun_share(v)
        self.assertEqual(out["costs"]["last"]["eur"], 2.12)
        self.assertEqual(out["costs"]["weeks"][-1]["eur"], 2.12)

    def test_without_a_price_nothing(self):
        v = co.Vehicle("sub", "Auto", {})
        self.assertIsNone(plug({co.O_FEED_IN: 0.08}, rows()).sun_share(v)["costs"])

    def test_the_same_for_every_mode(self):
        for mode in ("direct", "evcc", "learn", "off"):
            v = co.Vehicle("sub", "Auto", {})
            v.mode = mode
            out = plug({co.O_ENERGY_PRICE: 0.30}, rows()).sun_share(v)
            self.assertEqual(out["costs"]["last"]["eur"], 1.8, mode)   # no feed-in tariff: the sun is free


if __name__ == "__main__":
    unittest.main(verbosity=2)
