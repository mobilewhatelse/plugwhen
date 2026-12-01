"""Coordinator: the kind of every quarter hour (V1) and the mixed mode of a next-trip wallbox (E, docs: KONZEPT_SONNENAUSBAU_E_H).

V1 - the variants mode and buttons switch by the kind of the quarter hour now (sun or grid), not by the window as a whole: the
plan puts the grid part right behind the sun, so both are one window, and the sun hours must stay in the sun mode.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co  # noqa: E402
from custom_components.plugwhen.need import Need  # noqa: E402
from custom_components.plugwhen.pause import Pause  # noqa: E402

TZ = timezone(timedelta(hours=2))
Q = timedelta(minutes=15)
DAY = datetime(2027, 4, 15, 0, 0, tzinfo=TZ)
DEP = datetime(2027, 4, 16, 7, 0, tzinfo=TZ)          # Friday 07:00
MODE, TIME, ENERGY = "select.wb_mode", "time.wb_trip", "number.wb_energy"
START, STOP = "button.wb_start", "button.wb_stop"
CAPS_TRIP = {"variant": "trip", "mode": MODE, "mode_grid": "Default", "mode_sun": "Eco", "mode_trip": "NextTrip",
             "trip_time": TIME, "trip_energy": ENERGY, "trip_energy_unit": "kWh"}
CAPS_MODE = {"variant": "mode", "mode": MODE, "mode_grid": "Default", "mode_sun": "Eco"}
CAPS_BUTTONS = {"variant": "buttons", "start": START, "stop": STOP}


def at(h: int, m: int = 0, day: datetime = DAY) -> datetime:
    return day.replace(hour=h, minute=m)


def sun_then_grid() -> dict:
    """Sun 10:00-12:00 and grid 12:00-13:00 next to each other: one window, two kinds."""
    kinds = {**{at(10) + i * Q: "sun" for i in range(8)}, **{at(12) + i * Q: "grid" for i in range(4)}}
    return {"status": "planned", "quarter_kinds": kinds, "quarters": {t: 6.0 if k == "sun" else 4.0 for t, k in kinds.items()},
            "windows": [{"start": at(10), "end": at(13), "energy_kwh": 16.0, "available_kwh": 12.0, "peak_kw": 6.0}]}


def run(coro):
    return asyncio.run(coro)


class FakeServices:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def async_call(self, domain, name, data, blocking=False):
        self.calls.append((domain, name, data))


def plugwhen(states: dict[str, str], caps: dict | None = None) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.states = states
    p.hass = SimpleNamespace(
        config=SimpleNamespace(language="de"), services=FakeServices(),
        config_entries=SimpleNamespace(async_get_entry=lambda eid: None),
        states=SimpleNamespace(get=lambda e: SimpleNamespace(state=states[e], attributes={}) if e in states else None),
        async_create_task=lambda *a, **k: None)
    p.entry = SimpleNamespace(options={})
    p._sent, p._direct, p._evcc_data = {}, {}, {}
    p._store = p._evcc_store = SimpleNamespace(async_delay_save=lambda *a, **k: None)
    p.diag: list[str] = []
    p._diag_action = lambda v, now, text: p.diag.append(text)
    p.efficiency_of = lambda v: 0.9
    p.wallbox_control = lambda v: caps or CAPS_TRIP
    p.evcc_connection = lambda: None
    p.evcc_state = None
    p.pause = Pause()
    p.protokoll = None
    p.written: list[tuple[str, object]] = []

    async def set_entity(eid, value):
        p.written.append((eid, value))
        if value is not None:
            states[eid] = str(value)
    p._set_entity = set_entity
    return p


def car(mode: str = "direct", charge_kwh: float = 29.3, plan: dict | None = None) -> co.Vehicle:
    v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: 66, co.V_CHARGE_MAX: 11})
    v.mode, v.soc, v.plugged, v.charging, v.departure = mode, 40.0, True, False, DEP
    v.need = Need(km=300, kwh=26.4, target_soc=80.0, charge_kwh=charge_kwh, reachable=True, source="ahead")
    v.charge_plan = plan if plan is not None else sun_then_grid()
    return v


def modes(p) -> list:
    return [x for e, x in p.written if e == MODE]


class QuarterKindModeTests(unittest.TestCase):
    """V1: mode and buttons switch by the kind of the quarter hour, not by the window."""

    def test_mode_stays_eco_in_the_sun_part_of_a_window(self):
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car()
        run(p._direct_step(v, at(10, 30)))
        self.assertEqual(p.states[MODE], "Eco")     # before V1: Default, the whole window counted as grid
        self.assertEqual(modes(p), [])
        run(p._direct_step(v, at(12, 0)))
        self.assertEqual(p.states[MODE], "Default")
        run(p._direct_step(v, at(13, 0)))
        self.assertEqual(p.states[MODE], "Eco")     # given back after the window
        self.assertEqual(modes(p), ["Default", "Eco"])

    def test_buttons_start_only_in_the_grid_part(self):
        p, v = plugwhen({START: "unknown", STOP: "unknown"}, CAPS_BUTTONS), car()
        run(p._direct_step(v, at(10, 30)))
        self.assertEqual(p.written, [])
        run(p._direct_step(v, at(12, 5)))
        self.assertEqual(p.written, [(START, None)])
        run(p._direct_step(v, at(13, 0)))
        self.assertEqual(p.written, [(START, None), (STOP, None)])

    def test_a_plan_without_kinds_switches_by_its_windows_as_before(self):
        plan = sun_then_grid()
        del plan["quarter_kinds"]
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car(plan=plan)
        run(p._direct_step(v, at(10, 30)))
        self.assertEqual(p.states[MODE], "Default")


if __name__ == "__main__":
    unittest.main(verbosity=2)
