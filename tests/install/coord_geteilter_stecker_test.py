"""Coordinator: a charge at a plug sensor two cars share goes only into the charge log of the car that was charged (0.10.3, review).

Before, `_meter_step` wrote the same charge into the logs of both cars: "plugged in" was true for both, so both counted as
active. That spoiled the sun share and the learned start power of the other car. Now (the pattern of N6):

* shared plug sensor: the charge becomes a row only for the car whose state of charge rose by at least 1 point meanwhile;
* the other car gets no row, a car without a state of charge neither;
* one car per plug sensor (or evcc, which is never shared): as before.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co, ladeprotokoll as lp  # noqa: E402

TZ = timezone(timedelta(hours=1))
T0 = datetime(2026, 11, 28, 22, 0, tzinfo=TZ)


def plugwhen(cars: list[co.Vehicle], kw: dict) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.protokoll = lp.Protokoll()
    p.vehicles = {v.sub_id: v for v in cars}
    p._meter_ids = lambda v, now=None: {"charge": "sensor.wallbox_power"}
    p._charge_power = lambda v, ids, now: (kw["now"], None)
    p._state = lambda eid: None
    p._power = lambda eid: None
    p.wallbox_now = lambda v: None
    p._charge_info = lambda v, now: {"mode": "learn"}
    p.solar_factor = lambda: None
    p.solar_deduct_kw = lambda: 0.3
    p._raw_solar_kwh = lambda a, b: None
    p._save_protokoll = lambda now: None
    return p


def car(sub: str, soc: float | None, plug: str = "binary_sensor.wallbox_car") -> co.Vehicle:
    v = co.Vehicle(sub, sub, {co.V_CAPACITY: 66, co.V_PLUGGED: plug})
    v.soc, v.plugged = soc, True
    return v


def night(p: co.Plugwhen, kw: dict, socs: dict[str, list[float | None]]) -> None:
    """One hour of charging at 4 kW (a step every 10 minutes), then 20 minutes without."""
    for i in range(7):
        for sub, values in socs.items():
            p.vehicles[sub].soc = values[min(i, len(values) - 1)]
        p._meter_step(T0 + timedelta(minutes=10 * i))
    kw["now"] = 0.0
    for m in (65, 75, 85):
        p._meter_step(T0 + timedelta(minutes=m))


class SharedPlugTests(unittest.TestCase):
    def test_only_the_charged_car_gets_the_charge(self):
        kw = {"now": 4.0}
        a, b = car("auto_a", 40.0), car("auto_b", 70.0)
        p = plugwhen([a, b], kw)
        night(p, kw, {"auto_a": [40, 41, 42, 43, 44, 45, 46], "auto_b": [70]})
        self.assertEqual(len(p.protokoll.car("auto_a")[0].rows), 1)
        self.assertEqual(p.protokoll.car("auto_b")[0].rows, [])   # before: the same row here as well
        self.assertIsNone(p.protokoll.car("auto_b")[0].open)

    def test_without_a_state_of_charge_no_row(self):
        kw = {"now": 4.0}
        a, b = car("auto_a", None), car("auto_b", None)
        p = plugwhen([a, b], kw)
        night(p, kw, {"auto_a": [None], "auto_b": [None]})
        self.assertEqual(p.protokoll.car("auto_a")[0].rows, [])
        self.assertEqual(p.protokoll.car("auto_b")[0].rows, [])

    def test_own_plug_sensor_as_before(self):
        kw = {"now": 4.0}
        a = car("auto_a", 40.0, plug="binary_sensor.a")
        b = car("auto_b", 70.0, plug="binary_sensor.b")
        b.plugged = False                                        # the other car is not plugged in: never active
        p = plugwhen([a, b], kw)
        night(p, kw, {"auto_a": [40], "auto_b": [70]})           # the state of charge is not asked for one car per sensor
        self.assertEqual(len(p.protokoll.car("auto_a")[0].rows), 1)
        self.assertEqual(p.protokoll.car("auto_b")[0].rows, [])

    def test_evcc_is_never_shared(self):
        kw = {"now": 4.0}
        a, b = car("auto_a", 40.0, plug=None), car("auto_b", 70.0, plug=None)   # plugged in from evcc, per car
        a.cfg.pop(co.V_PLUGGED), b.cfg.pop(co.V_PLUGGED)
        b.plugged = False
        p = plugwhen([a, b], kw)
        night(p, kw, {"auto_a": [40], "auto_b": [70]})
        self.assertEqual(len(p.protokoll.car("auto_a")[0].rows), 1)


if __name__ == "__main__":
    unittest.main()
