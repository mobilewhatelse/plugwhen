"""Coordinator: the rough class "solar share of charging" in the weekly statistics (0.11.0, sonnenklasse.py).

* every finished charge of the charge log is counted per day and car in Plugwhen's store (key "sonne"), with or without sharing;
* two cars at one plug sensor: the charge counts once (only the car whose state of charge rose gets the row);
* the weekly statistics carry `sonnenanteil_klasse` (one of three strings) only with "Share anonymous data" on, only from 5 kWh
  measured energy in 7 days, and never with SEND_SUN_CLASS off; nothing else of it (no kWh, no time, no name, no id).

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co, ladeprotokoll as lp, sonnenklasse as sk  # noqa: E402

TZ = timezone(timedelta(hours=1))
T0 = datetime(2026, 12, 14, 11, 0, tzinfo=TZ)
POWER = {"sensor.pv": 5.0, "sensor.grid": 1.0}   # 6 kW charging: 5 kW from the sun, 1 kW from the grid (83 %)


def plugwhen(cars: list[co.Vehicle], kw: dict) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.protokoll = lp.Protokoll()
    p.vehicles = {v.sub_id: v for v in cars}
    p._meter_ids = lambda v, now=None: {"charge": "sensor.wallbox_power", "pv": "sensor.pv", "grid": "sensor.grid"}
    p._charge_power = lambda v, ids, now: (kw["now"], None)
    p._state = lambda eid: None
    p._power = lambda eid: POWER.get(eid)
    p.wallbox_now = lambda v: None
    p._charge_info = lambda v, now: {"mode": "learn"}
    p.solar_factor = lambda: None
    p.solar_deduct_kw = lambda: 0.3
    p._raw_solar_kwh = lambda a, b: None
    p._save_protokoll = lambda now: None
    p.saves = []
    p._evcc_store = type("S", (), {"async_delay_save": lambda self, *a, **k: p.saves.append(a)})()
    p._usage, p._release_counts = {}, {}
    p._written, p._routes, p._geo, p._fleet, p._direct = {}, {}, {}, {}, {}
    p.share_usage = False
    return p


def car(sub: str, soc: float | None, plug: str = "binary_sensor.wallbox_car") -> co.Vehicle:
    v = co.Vehicle(sub, sub, {co.V_CAPACITY: 66, co.V_PLUGGED: plug})
    v.soc, v.plugged = soc, True
    return v


def charge(p: co.Plugwhen, kw: dict, start: datetime, socs: dict[str, list[float | None]] | None = None) -> None:
    """One hour of charging at 6 kW (a step every 10 minutes), then 20 minutes without."""
    kw["now"] = 6.0
    for i in range(7):
        for sub, values in (socs or {}).items():
            p.vehicles[sub].soc = values[min(i, len(values) - 1)]
        p._meter_step(start + timedelta(minutes=10 * i))
    kw["now"] = 0.0
    for m in (65, 75, 85):
        p._meter_step(start + timedelta(minutes=m))


class CountTests(unittest.TestCase):
    def test_counted_without_sharing_and_kept_in_the_store(self):
        kw = {"now": 0.0}
        p = plugwhen([car("auto_a", 40.0, plug="binary_sensor.a")], kw)
        charge(p, kw, T0)
        w = sk.week(p._sun_days, T0 + timedelta(hours=3))
        self.assertTrue(5.5 <= w["kwh"] <= 7.0, w)                         # about one hour at 6 kW
        self.assertAlmostEqual(w["sonne"] / w["gemessen"], 5 / 6, delta=0.02)
        self.assertTrue(p.saves)                                         # written to the store
        self.assertEqual(co.Plugwhen._evcc_data(p)["sonne"], p._sun_days)
        self.assertIsNone(p.usage_extras(T0 + timedelta(hours=3)))       # sharing off: counted, never sent

    def test_two_cars_at_one_plug_count_once(self):
        kw = {"now": 0.0}
        p = plugwhen([car("auto_a", 40.0), car("auto_b", 70.0)], kw)
        charge(p, kw, T0, {"auto_a": [40, 41, 42, 43, 44, 45, 46], "auto_b": [70]})
        w = sk.week(p._sun_days, T0 + timedelta(hours=3))
        self.assertTrue(5.5 <= w["kwh"] <= 7.0, w)                         # one charge, not 12 kWh
        self.assertEqual(list(p._sun_days["tage"]["2026-12-14"]), ["auto_a"])


class WeeklyStatisticsTests(unittest.TestCase):
    def test_only_the_class_and_only_with_sharing(self):
        kw = {"now": 0.0}
        p = plugwhen([car("auto_a", 40.0, plug="binary_sensor.a")], kw)
        charge(p, kw, T0)
        now = T0 + timedelta(hours=3)
        self.assertIsNone(p.usage_extras(now))
        p.share_usage = True
        extra = p.usage_extras(now)
        self.assertEqual(extra, {"sonnenanteil_klasse": "ueber_60"})
        self.assertIn(extra["sonnenanteil_klasse"], ("unter_30", "30_bis_60", "ueber_60"))
        text = json.dumps(extra)
        for bad in ("auto_a", "2026", "kwh", "sonne\"", "gemessen", ":00"):
            self.assertNotIn(bad, text)

    def test_below_5_kwh_no_field(self):
        kw = {"now": 0.0}
        p = plugwhen([car("auto_a", 40.0, plug="binary_sensor.a")], kw)
        p.share_usage = True
        p._sun_days = {}
        sk.count_charge(p._sun_days, "auto_a", {"s": T0.isoformat(), "kwh": 4.0, "sun_kwh": 4.0, "grid_kwh": 0.0}, T0)
        self.assertIsNone(p.usage_extras(T0))

    def test_off_with_the_constant(self):
        kw = {"now": 0.0}
        p = plugwhen([car("auto_a", 40.0, plug="binary_sensor.a")], kw)
        charge(p, kw, T0)
        p.share_usage = True
        old = co.sk.SEND_SUN_CLASS
        co.sk.SEND_SUN_CLASS = False
        try:
            self.assertIsNone(p.usage_extras(T0 + timedelta(hours=3)))
        finally:
            co.sk.SEND_SUN_CLASS = old

    def test_catalogue_unchanged(self):
        """Announced on the privacy page from 0.11.0, no new catalogue version: nobody is asked again."""
        self.assertEqual(co.rm.KATALOG, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
