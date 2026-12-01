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


class CurrentDetectTests(unittest.TestCase):
    """V2: the current setting of the user's Wattpilot is found through the detection (not written in), the guard's entity wins."""

    WB = "number.wattpilot_91078174_max_ladestrom"

    def setUp(self):
        from homeassistant.helpers import entity_registry as er

        self.er = er
        self._saved = (er.async_get, er.async_entries_for_device)
        ents = [SimpleNamespace(entity_id=e, domain=e.split(".")[0], device_id="dev")
                for e in ("select.wattpilot_91078174_lademodus", "time.wattpilot_91078174_nachste_abfahrtszeit",
                          "number.wattpilot_91078174_nachste_fahrt_laden", self.WB, "number.wattpilot_91078174_ampere_limit",
                          "select.wattpilot_91078174_phasenumschaltung", "sensor.wattpilot_91078174_energie")]
        reg = SimpleNamespace(async_get=lambda eid: next((e for e in ents if e.entity_id == eid), None))
        er.async_get = lambda hass: reg
        er.async_entries_for_device = lambda r, device: ents if device == "dev" else []
        self.attrs = {
            "select.wattpilot_91078174_lademodus": {"options": ["Default", "Eco", "Next Trip"]},
            "select.wattpilot_91078174_phasenumschaltung": {"options": ["Auto", "1 Phase", "3 Phasen"]},
            "number.wattpilot_91078174_nachste_fahrt_laden": {"unit_of_measurement": "kWh"},
            self.WB: {"unit_of_measurement": "A", "min": 6.0, "max": 16.0, "step": 1.0},
            "number.wattpilot_91078174_ampere_limit": {"unit_of_measurement": "A", "min": 0.0, "max": 32.0, "step": 1.0},
        }

    def tearDown(self):
        self.er.async_get, self.er.async_entries_for_device = self._saved

    def plug(self, guard=None):
        states = {e: "x" for e in self.attrs}
        p = plugwhen(states)
        p.hass.states = SimpleNamespace(get=lambda e: SimpleNamespace(state="x", attributes=self.attrs.get(e, {})))
        p.wallbox_control = co.Plugwhen.wallbox_control.__get__(p)
        p.wallbox_now = lambda v: "sensor.wattpilot_91078174_energie"
        if guard is not None:
            p.entry = SimpleNamespace(options={co.O_WAECHTER: "w1"})
            p.hass.config_entries = SimpleNamespace(async_get_entry=lambda eid: guard if eid == "w1" else None)
        return p

    def test_found_on_the_device(self):
        caps = self.plug().wallbox_control(car())
        self.assertEqual(caps["variant"], "trip")
        self.assertEqual(caps["current"], "number.wattpilot_91078174_ampere_limit")   # first in name order without the guard
        self.assertEqual(caps["current_source"], "device")

    def test_the_guards_entity_wins(self):
        guard = SimpleNamespace(options={}, subentries={
            "s1": SimpleNamespace(data={"name": "Wattpilot", "current_entity": self.WB, "min_current": 6, "max_current": 16}),
            "s2": SimpleNamespace(data={"name": "Boiler", "switch_entity": "switch.boiler"})})
        caps = self.plug(guard).wallbox_control(car())
        self.assertEqual((caps["current"], caps["current_kind"], caps["current_min"], caps["current_max"], caps["current_step"],
                          caps["current_source"]), (self.WB, "number", 6, 16, 1, "guard"))
        self.assertEqual(caps["variant"], "trip")

    def test_nothing_is_written(self):
        p = self.plug()
        v = car()
        p.wallbox_control(v)
        self.assertEqual(p.written, [])
        self.assertEqual(p.hass.services.calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
