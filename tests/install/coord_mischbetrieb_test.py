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
SW = "input_boolean.wb_laden"                                # L5: a generic wallbox as a dummy from an input_boolean
CAPS_SWITCH = {"variant": "switch", "switch": SW, "sun_exec": False}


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


FRI = DEP.replace(hour=0)


def spring() -> dict:
    """E 3, the example: Thursday sun 10:15-15:00, one grid quarter hour Friday 02:15, departure Friday 07:00 (29.3 kWh)."""
    kinds = {at(10, 15) + i * Q: "sun" for i in range(19)}
    kinds[at(2, 15, FRI)] = "grid"
    return {"status": "planned", "quarter_kinds": kinds, "quarters": {t: 6.0 for t in kinds},
            "windows": [{"start": at(10, 15), "end": at(15), "energy_kwh": 28.0, "available_kwh": 28.0, "peak_kw": 6.0},
                        {"start": at(2, 15, FRI), "end": at(2, 30, FRI), "energy_kwh": 1.3, "available_kwh": 0.0, "peak_kw": 5.2}]}


def trip_states(mode: str = "Eco") -> dict[str, str]:
    return {MODE: mode, TIME: "07:00:00", ENERGY: "0.0"}


def drive(p, v, start: datetime, end: datetime, step: timedelta = timedelta(minutes=5), each=None) -> list[tuple[str, str]]:
    """Run the step every `step` minutes; the mode writes as (time, mode)."""
    out, t = [], start
    while t < end:
        if each:
            each(t)
        n = len(p.written)
        run(p._direct_step(v, t))
        out += [(t.strftime("%H:%M"), x) for e, x in p.written[n:] if e == MODE]
        t += step
    return out


class MixedModeTests(unittest.TestCase):
    """E: a next-trip wallbox in the mode direct, the switch "mixed mode" on (default)."""

    def test_the_spring_day(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        seq = drive(p, v, at(9), DEP)
        self.assertEqual(seq, [("09:00", "NextTrip"), ("10:15", "Eco"), ("15:00", "NextTrip"), ("02:15", "Default"),
                               ("02:30", "NextTrip")])
        self.assertEqual(v.mix["state"], "net")                       # since 04:05 the safety net, one way
        self.assertTrue(p._direct["sub"]["mix_net"])
        self.assertEqual([x for e, x in p.written if e == TIME], [])   # 07:00 was there already
        self.assertEqual([x for e, x in p.written if e == ENERGY], [29.3])   # written once, at 09:00

    def test_a_grid_window_ends_when_its_energy_is_in(self):
        # review B3: the plan puts 4 kWh into 02:00-03:00 (4 kW), Default charges at 11 kW; the car reports no state of charge.
        # The wallbox counter shows the 4 kWh at 02:25: the window ends there (next trip), not at 03:00 with 11 kWh from the grid
        kinds = {at(2, 0, FRI) + i * Q: "grid" for i in range(4)}
        plan = {"status": "planned", "quarter_kinds": kinds, "quarters": {t: 4.0 for t in kinds},
                "windows": [{"start": at(2, 0, FRI), "end": at(3, 0, FRI), "energy_kwh": 4.0, "available_kwh": 0.0, "peak_kw": 4.0}]}
        states = {**trip_states(), "sensor.wb_energy": "100.0"}
        p, v = plugwhen(states), car(charge_kwh=4.0, plan=plan)   # the state of charge stays at 40 % (not reported anew)
        p.wallbox_now = lambda v_: "sensor.wb_energy"

        def meter(t):
            states["sensor.wb_energy"] = str(100.0 + max(0.0, (t - at(2, 0, FRI)).total_seconds() / 3600.0) * 11.0)
        seq = drive(p, v, at(1, 45, FRI), at(3, 30, FRI), each=meter)
        self.assertEqual(seq, [("01:45", "NextTrip"), ("02:00", "Default"), ("02:25", "NextTrip")])

    def test_default_eco_next_trip(self):
        # RELEASEPLAN line 105: the sequence Default, Eco, Next Trip with the wallbox (grid 08:00-08:30, sun 10:00-12:00, dep 15:00)
        day = at(0)
        kinds = {**{at(8) + i * Q: "grid" for i in range(2)}, **{at(10) + i * Q: "sun" for i in range(8)}}
        plan = {"status": "planned", "quarter_kinds": kinds, "windows": []}
        p, v = plugwhen(trip_states()), car(charge_kwh=20.0, plan=plan)
        v.departure = day.replace(hour=15)
        seq = drive(p, v, at(8), at(15))
        self.assertEqual(seq, [("08:00", "Default"), ("08:30", "NextTrip"), ("10:00", "Eco"), ("12:00", "NextTrip")])
        self.assertEqual(v.mix["state"], "net")                       # flip 15:00 - 1 h 49 min - 20 min = 12:51

    def test_time_and_energy_are_written_also_in_eco(self):
        p, v = plugwhen(trip_states("Eco")), car(plan=spring())
        run(p._direct_step(v, at(10, 20)))
        self.assertIn((ENERGY, 29.3), p.written)
        self.assertEqual(p.states[MODE], "Eco")
        self.assertEqual(modes(p), [])                                 # Eco already: nothing to switch

    def test_switch_off_next_trip_as_before(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        v.mix_mode = False
        self.assertEqual(drive(p, v, at(9), DEP), [("09:00", "NextTrip")])
        self.assertEqual(v.mix, {"state": "off"})
        self.assertNotIn("mix_state", p._direct["sub"])

    def test_one_way_after_next_trip(self):
        # the wallbox charged in next trip by itself (the base setting at 09:00): it stays next trip, also in the sun later
        p, v = plugwhen(trip_states()), car(plan=spring())
        run(p._direct_step(v, at(9)))
        v.charging = True
        run(p._direct_step(v, at(9, 5)))
        v.charging = False
        self.assertEqual(drive(p, v, at(9, 10), DEP), [])
        self.assertEqual(p.states[MODE], "NextTrip")
        self.assertEqual(v.mix["state"], "net")

    def test_the_one_way_ends_at_the_departure(self):
        # review 01.12.2026 (Opus 7, Fable B4): next trip since 04:05 for Friday 07:00; the car is not driven and stays plugged
        # in, the next departure is Saturday 07:00 (within 24 hours). Friday's sun goes into Eco again.
        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(9), at(4, 30, FRI))
        self.assertTrue(p._direct["sub"]["mix_net"])
        sat = DEP + timedelta(days=1)
        v.departure = sat
        v.charge_plan = {"status": "planned", "quarter_kinds": {at(10, 15, FRI) + i * Q: "sun" for i in range(8)}, "windows": []}
        # field 15.12.2026: Saturday 07:00 is more than 23.5 hours ahead until 07:30 - the sun mode, then next trip again
        # (before: next trip went on, with "07:00" a time of day just before now)
        self.assertEqual(drive(p, v, at(7, 5, FRI), at(10, 30, FRI)), [("07:05", "Eco"), ("07:30", "NextTrip"), ("10:15", "Eco")])
        self.assertEqual(v.mix["state"], "sun")

    def test_a_noon_surplus_in_the_base_setting_is_no_one_way(self):
        # review 01.12.2026, fund 5 (rest of B1): a gap between two sun windows at noon, Plugwhen's base setting is next trip,
        # and the Wattpilot charges there with the sun's surplus. Before, that started the one way (no more Eco until the
        # departure) and froze the start lead at the noon value
        kinds = {**{at(10) + i * Q: "sun" for i in range(4)}, **{at(13) + i * Q: "sun" for i in range(4)}}
        kinds[at(2, 15, FRI)] = "grid"
        p, v = plugwhen(trip_states()), car(plan={"status": "planned", "quarter_kinds": kinds, "windows": []})
        v.sun_kw_now = 3.0
        drive(p, v, at(10), at(11, 30))
        self.assertEqual(p.states[MODE], "NextTrip")                   # the gap: base
        v.charging = True                                              # the surplus
        drive(p, v, at(11, 30), at(12, 30))
        v.charging = False
        self.assertEqual(drive(p, v, at(12, 30), at(13, 10)), [("13:00", "Eco")])
        self.assertFalse(p._direct["sub"].get("mix_net"))
        self.assertFalse(p._direct["sub"].get("lead_hold"))

    def test_a_charge_in_next_trip_at_night_is_the_one_way_as_before(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(22), at(23))
        v.charging, v.sun_kw_now = True, None                          # no sun: the wallbox's own start
        drive(p, v, at(23), at(23, 10))
        self.assertTrue(p._direct["sub"]["mix_net"])

    def test_charging_in_eco_is_no_reason_for_next_trip(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(10, 15), at(10, 30))
        v.charging = True
        drive(p, v, at(10, 30), at(11))
        self.assertEqual(p.states[MODE], "Eco")
        self.assertEqual(v.mix["state"], "sun")

    def test_infeasible_safety_net_at_once(self):
        plan = spring()
        plan["status"] = "infeasible"
        p, v = plugwhen(trip_states()), car(plan=plan)
        self.assertEqual(drive(p, v, at(10, 20), at(11)), [("10:20", "NextTrip")])

    def test_without_a_forecast_only_grid_quarters(self):
        kinds = {at(1, 0, FRI) + i * Q: "grid" for i in range(12)}   # no sun: the plan has grid quarter hours only (E 4 case 8)
        p, v = plugwhen(trip_states()), car(plan={"status": "planned", "quarter_kinds": kinds, "windows": []})
        self.assertEqual(drive(p, v, at(20), DEP), [("20:00", "NextTrip"), ("01:00", "Default"), ("04:00", "NextTrip")])

    def test_a_shared_wallbox_as_before(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        w = co.Vehicle("sub2", "Zweitauto", {co.V_WALLBOX_ENERGY: "sensor.wb_energy"})
        v.cfg[co.V_WALLBOX_ENERGY] = "sensor.wb_energy"
        p.vehicles = {"sub": v, "sub2": w}
        self.assertEqual(drive(p, v, at(10), at(12)), [("10:00", "NextTrip")])

    def test_a_flickering_plan_waits_the_minimum_time(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(14, 50), at(15, 5))                             # 15:00 base (next trip)
        self.assertEqual(p.states[MODE], "NextTrip")
        v.charge_plan["quarter_kinds"][at(15)] = "sun"                  # the next run reads 15:00 as sun again
        v.charge_plan["quarter_kinds"][at(15, 15)] = "sun"
        n = len(modes(p))
        run(p._direct_step(v, at(15, 4)))
        self.assertEqual(len(modes(p)), n)                             # 4 minutes after the switch: not yet
        run(p._direct_step(v, at(15, 15)))
        self.assertEqual(p.states[MODE], "Eco")                        # 15 minutes: allowed
        self.assertEqual(v.mix["dwell_until"], at(15, 25).isoformat())


class MixedModeEdgeTests(unittest.TestCase):
    """E 4: hand change, restart, pause, unplugging, a wallbox that is not reachable; evcc, mode and buttons are left alone."""

    def test_a_hand_change_is_respected(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(9), at(10, 25))                                 # Plugwhen set next trip, then Eco
        p.states[MODE] = "Default"                                     # the user
        self.assertEqual(drive(p, v, at(10, 25), DEP), [])
        self.assertEqual(p.states[MODE], "Default")
        self.assertEqual(v.mix["state"], "net")                        # the memory goes on, nothing is written

    def test_restart_in_the_sun_window(self):
        import json

        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(9), at(10, 25))
        stored = json.loads(json.dumps(p._direct))                     # what the store keeps
        q, w = plugwhen(dict(p.states)), car(plan=spring())
        q._direct = stored
        self.assertEqual(drive(q, w, at(10, 25), at(15, 5)), [("15:00", "NextTrip")])
        self.assertEqual(q._direct["sub"][MODE]["orig"], "Eco")          # the mode before Plugwhen is not lost

    def test_an_older_store_triggers_nothing(self):
        # a store of an older version (next trip set by Plugwhen, no mix_*): between the windows nothing is written
        p, v = plugwhen(trip_states("NextTrip")), car(plan=spring())
        p._direct = {"sub": {MODE: {"set": "NextTrip", "orig": "Eco", "at": at(8).isoformat(), "seen": True},
                             "trip_written": {"kwh": 29.3, "soc": 40.0}}}
        p.states[ENERGY] = "29.3"
        run(p._direct_step(v, at(9)))
        self.assertEqual(p.written, [])
        self.assertEqual(drive(p, v, at(10, 15), at(10, 20)), [("10:15", "Eco")])   # the first sun quarter hour, no lock

    def test_pause_in_the_grid_window(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(9), at(2, 20, FRI))
        self.assertEqual(p.states[MODE], "Default")
        run(p._direct_step(v, at(2, 20, FRI), hold=True))
        self.assertEqual(p.states[MODE], "Eco")                        # given back
        self.assertNotIn("mix_state", p._direct.get("sub", {}))
        self.assertIsNone(v.mix)
        self.assertEqual(drive(p, v, at(4, 10, FRI), at(4, 15, FRI)), [("04:10", "NextTrip")])   # after it: the latest start is past

    def test_unplugged(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(10, 15), at(10, 25))
        v.plugged = False
        self.assertEqual(drive(p, v, at(10, 25), at(10, 35)), [("10:25", "NextTrip")])   # the base setting, at once
        self.assertEqual(v.mix["state"], "base")
        self.assertNotIn("mix_state", p._direct["sub"])
        v.plugged = True
        self.assertEqual(drive(p, v, at(10, 35), at(10, 40)), [("10:35", "Eco")])

    def test_a_wallbox_that_is_not_reachable(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(10, 15), at(10, 25))
        mem = dict(p._direct["sub"])
        p.states[MODE] = "unavailable"
        self.assertEqual(drive(p, v, at(10, 25), at(4, 30, FRI)), [])
        self.assertEqual({k: p._direct["sub"].get(k) for k in mem if k.startswith("mix")}, {k: mem[k] for k in mem if k.startswith("mix")})
        p.states[MODE] = "Eco"
        self.assertEqual(drive(p, v, at(4, 30, FRI), at(4, 35, FRI)), [("04:30", "NextTrip")])   # made up for

    def test_evcc_learn_off_and_pause_do_not_ask(self):
        # L3 (KONZEPT_ALLE_WALLBOXEN): mode and buttons ask now (the execution core), evcc, learn, off and a pause do not
        from custom_components.plugwhen import mischbetrieb as mb

        saved, asked = mb.wanted_mode, []
        mb.wanted_mode = lambda **kw: asked.append(kw) or saved(**kw)   # an exception would be caught by the step itself
        try:
            for mode, caps in (("evcc", CAPS_TRIP), ("learn", CAPS_TRIP), ("off", CAPS_TRIP), ("learn", CAPS_MODE), ("off", CAPS_BUTTONS)):
                p, v = plugwhen({**trip_states(), START: "x", STOP: "x"}, caps), car(mode, plan=spring())
                run(p._direct_step(v, at(10, 20)))
                self.assertIsNone(v.mix, mode)
            p, v = plugwhen(trip_states(), CAPS_TRIP), car(plan=spring())
            run(p._direct_step(v, at(10, 20), hold=True))              # a pause
            self.assertEqual(asked, [])
            for caps in (CAPS_MODE, CAPS_BUTTONS):
                p, v = plugwhen({**trip_states(), START: "x", STOP: "x"}, caps), car(plan=spring())
                run(p._direct_step(v, at(10, 20)))
                self.assertEqual(v.mix["state"], "sun", caps["variant"])
            self.assertEqual(len(asked), 2)
        finally:
            mb.wanted_mode = saved

    def test_mode_with_the_safety_net(self):
        # L4: before, mode had no safety net (02:15 Default, 02:30 Eco, then nothing); now the latest start 04:00 switches to
        # the grid mode until the departure (29.3 kWh at 11 kW, 20 minutes margin, as for next trip)
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car(plan=spring())
        self.assertEqual(drive(p, v, at(9), DEP), [("02:15", "Default"), ("02:30", "Eco"), ("04:05", "Default")])
        self.assertEqual(v.mix["state"], "net")
        self.assertEqual(v.mix["modes"]["trip"], "Default")


class KernelTests(unittest.TestCase):
    """L3 + L4 (KONZEPT_ALLE_WALLBOXEN): the execution core of the mixed mode for mode and buttons - minimum time, a window ends
    at its end, the run at the quarter-hour border, the safety net at the latest start (no new switch)."""

    def test_mode_a_flickering_plan_waits_the_minimum_time(self):
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car()
        drive(p, v, at(12), at(13, 5))                                 # Default 12:00, Eco 13:00
        self.assertEqual(modes(p), ["Default", "Eco"])
        v.charge_plan["quarter_kinds"][at(13)] = "grid"                 # the next run reads 13:00 as grid again
        v.charge_plan["quarter_kinds"][at(13, 15)] = "grid"
        run(p._direct_step(v, at(13, 4)))
        self.assertEqual(modes(p), ["Default", "Eco"])                 # 4 minutes after the switch: not yet
        run(p._direct_step(v, at(13, 10)))
        self.assertEqual(modes(p), ["Default", "Eco", "Default"])      # 10 minutes: allowed
        self.assertEqual(v.mix["dwell_until"], at(13, 20).isoformat())

    def test_mode_a_grid_window_ends_at_its_end(self):
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car()
        drive(p, v, at(12), at(12, 20))
        for t in (at(12, 15), at(12, 30), at(12, 45)):
            v.charge_plan["quarter_kinds"].pop(t)                      # the plan shrinks the window: it runs on to 13:00
        self.assertEqual(drive(p, v, at(12, 20), at(13, 5)), [("13:00", "Eco")])

    def test_buttons_flicker_and_window(self):
        p, v = plugwhen({START: "unknown", STOP: "unknown"}, CAPS_BUTTONS), car()
        drive(p, v, at(12), at(13, 5))
        self.assertEqual(p.written, [(START, None), (STOP, None)])
        v.charge_plan["quarter_kinds"][at(13)] = "grid"
        run(p._direct_step(v, at(13, 4)))
        self.assertEqual(len(p.written), 2)                            # no new start within the minimum time
        self.assertEqual(v.mix["state"], "base")

    def test_mode_and_buttons_get_the_timer(self):
        for caps, states in ((CAPS_MODE, {MODE: "Eco"}), (CAPS_BUTTONS, {START: "x", STOP: "x"})):
            p, v = plugwhen(states, caps), car()
            run(p._direct_step(v, at(12, 5)))
            self.assertEqual(v.mix["state"], "grid", caps["variant"])
            calls, saved = [], co.async_call_later
            co.async_call_later = lambda hass, delay, job: calls.append(delay) or (lambda: None)
            try:
                p.vehicles, p._unsub_mix, p._mix_at = {"sub": v}, None, None
                p._mix_schedule(at(12, 5))
                self.assertEqual(calls, [602.0], caps["variant"])      # 12:15:02
            finally:
                co.async_call_later = saved

    def test_mode_restart_in_the_grid_window(self):
        import json

        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car()
        drive(p, v, at(12), at(12, 25))
        q, w = plugwhen(dict(p.states), CAPS_MODE), car()
        q._direct = json.loads(json.dumps(p._direct))
        self.assertEqual(drive(q, w, at(12, 25), at(13, 5)), [("13:00", "Eco")])   # nothing written again, given back at the end
        self.assertEqual(q.written, [(MODE, "Eco")])

    def test_mode_infeasible_grid_at_once_and_no_return(self):
        plan = spring()
        plan["status"] = "infeasible"
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car(plan=plan)
        self.assertEqual(drive(p, v, at(10, 20), at(10, 30)), [("10:20", "Default")])
        v.charge_plan["status"] = "planned"                            # the sun comes back in the plan: the one way stays
        self.assertEqual(drive(p, v, at(10, 30), at(12)), [])
        self.assertEqual(v.mix["state"], "net")

    def test_buttons_safety_net_until_the_target(self):
        p, v = plugwhen({START: "x", STOP: "x"}, CAPS_BUTTONS), car(plan=spring())
        drive(p, v, at(2, 0, FRI), at(6, 0, FRI))
        self.assertEqual(p.written, [(START, None), (STOP, None), (START, None)])   # 02:15-02:30 grid, 04:05 start, no stop after
        self.assertEqual(v.mix["state"], "net")
        v.need = Need(km=300, kwh=26.4, target_soc=80.0, charge_kwh=0.2, reachable=True, source="ahead")
        run(p._direct_step(v, at(6, 0, FRI)))
        self.assertEqual(p.written[-1], (STOP, None))                  # the target is reached: stop, the memory goes
        self.assertNotIn("mix_net", p._direct["sub"])

    def test_the_safety_net_counts_the_departure_not_the_whole_wish(self):
        # review 01.12.2026, fund 3a: a fill for several days, the wish 70 kWh, the plan fits 30, the departure needs 11 kWh.
        # Before, the latest start was computed for the 70 kWh (07:00 - 6.4 h - 20 min = 00:18): full power all night
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car(charge_kwh=30.0, plan=spring())
        v.ahead = {"wanted_kwh": 70.0, "cut_to_fit": True}
        v.need_must = Need(km=100, kwh=8.8, target_soc=55.0, charge_kwh=11.0, reachable=True, source="learned")
        seq = drive(p, v, at(22), at(5, 35, FRI))
        self.assertEqual(seq, [("02:15", "Default"), ("02:30", "Eco")])  # the latest start for 11 kWh: 07:00 - 1 h - 20 min
        self.assertEqual(drive(p, v, at(5, 35, FRI), at(5, 45, FRI)), [("05:40", "Default")])

    def test_no_safety_net_without_a_state_of_charge(self):
        # fund 3b: no (or a stale) state of charge - the need counts the whole target (53 kWh), the plan is "unknown_soc".
        # Before, the grid mode from 01:49 until the departure, and with no state of charge nothing ended it. As 0.10.2: nothing
        for caps, states in ((CAPS_MODE, {MODE: "Eco"}), (CAPS_BUTTONS, {START: "x", STOP: "x"})):
            p, v = plugwhen(states, caps), car(charge_kwh=53.0, plan={"status": "unknown_soc", "windows": []})
            v.soc = None
            drive(p, v, at(22), DEP)
            self.assertEqual(p.written, [], caps["variant"])

    def test_the_safety_net_ends_once_the_departure_is_in(self):
        # fund 3c: the net for the departure's 11 kWh; once they are in, the plan's windows count again (no full power for the
        # rest of the wish until the departure)
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car(charge_kwh=30.0, plan=spring())
        v.ahead = {"wanted_kwh": 70.0, "cut_to_fit": True}
        v.need_must = Need(km=100, kwh=8.8, target_soc=55.0, charge_kwh=11.0, reachable=True, source="learned")
        drive(p, v, at(5, 40, FRI), at(5, 50, FRI))
        self.assertEqual(p.states[MODE], "Default")
        v.need_must = Need(km=100, kwh=8.8, target_soc=55.0, charge_kwh=0.2, reachable=True, source="learned")
        self.assertEqual(drive(p, v, at(6, 0, FRI), at(6, 10, FRI)), [("06:00", "Eco")])
        self.assertNotEqual(v.mix["state"], "net")

    def test_the_safety_net_ends_by_the_wallbox_counter(self):
        states = {START: "x", STOP: "x", "sensor.wb_energy": "100.0"}
        p, v = plugwhen(states, CAPS_BUTTONS), car(charge_kwh=11.0, plan={"status": "planned", "quarter_kinds": {}, "windows": []})
        p.wallbox_now = lambda v_: "sensor.wb_energy"
        v.need_must = v.need

        def meter(t):                                                  # 11 kW from 05:40; the state of charge is not reported
            states["sensor.wb_energy"] = str(100.0 + max(0.0, (t - at(5, 40, FRI)).total_seconds() / 3600.0) * 11.0)
        drive(p, v, at(5, 30, FRI), DEP, each=meter)
        self.assertEqual(p.written, [(START, None), (STOP, None)])     # 11 kWh in at 06:40: stop, not at 07:00
        self.assertEqual(v.mix["state"], "base")

    def test_a_short_gap_of_the_state_of_charge_keeps_the_safety_net(self):
        # review 2 (01.12.2026), B: the net runs since 05:40 (start), at 05:50 the state of charge is `unavailable` for a moment
        # (field case 23.11.) and the plan of that run is "unknown_soc". Before, stop at 05:50, start again at 05:55 with a new c0
        states = {START: "x", STOP: "x", "sensor.wb_energy": "100.0"}
        p, v = plugwhen(states, CAPS_BUTTONS), car(charge_kwh=11.0, plan={"status": "planned", "quarter_kinds": {}, "windows": []})
        p.wallbox_now = lambda v_: "sensor.wb_energy"
        v.need_must = v.need
        plan = v.charge_plan

        def meter(t):
            states["sensor.wb_energy"] = str(100.0 + max(0.0, (t - at(5, 40, FRI)).total_seconds() / 3600.0) * 11.0)
            gap = t == at(5, 50, FRI)
            v.soc, v.charge_plan = (None, {"status": "unknown_soc", "windows": []}) if gap else (40.0, plan)
        drive(p, v, at(5, 30, FRI), DEP, each=meter)
        self.assertEqual(p.written, [(START, None), (STOP, None)])     # one start, the stop at 06:40 by the counter
        self.assertEqual(v.mix["state"], "base")

    def test_a_long_gap_of_the_state_of_charge_ends_the_net_by_the_counter(self):
        # review 2, B: the car's cloud is gone from 05:50 to the departure. Before, the net ended at once (stop, and nothing
        # charged until 07:00); now it goes on by the wallbox counter until the energy it was started for is in
        states = {START: "x", STOP: "x", "sensor.wb_energy": "100.0"}
        p, v = plugwhen(states, CAPS_BUTTONS), car(charge_kwh=11.0, plan={"status": "planned", "quarter_kinds": {}, "windows": []})
        p.wallbox_now = lambda v_: "sensor.wb_energy"
        v.need_must = v.need

        def meter(t):
            states["sensor.wb_energy"] = str(100.0 + max(0.0, (t - at(5, 40, FRI)).total_seconds() / 3600.0) * 11.0)
            if t >= at(5, 50, FRI):
                v.soc, v.charge_plan = None, {"status": "unknown_soc", "windows": []}
        seq = []
        t = at(5, 30, FRI)
        while t < DEP:
            meter(t)
            n = len(p.written)
            run(p._direct_step(v, t))
            seq += [(t.strftime("%H:%M"), e) for e, x in p.written[n:]]
            t += timedelta(minutes=5)
        self.assertEqual(seq, [("05:40", START), ("06:40", STOP)])

    def test_the_start_lead_also_for_mode(self):
        # fund 3c: the guard throttles - the start lead (vorhalt.py) now also moves the safety net of mode, buttons and switch
        saved = co.throttle_lead
        co.throttle_lead = lambda *a, **k: {"lead_min": 60, "p_eff_kw": 8.2, "reason": "lead", "source": "plan"}
        try:
            p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car(plan=spring())
            p.vehicles = {"sub": v}
            p.pause = Pause()
            p._guard_view = lambda now: None
            p._throttle_step(v, at(1, 0, FRI), None, None, None)
            self.assertEqual(v.throttle["lead_min"], 60)
            seq = drive(p, v, at(2, 40, FRI), DEP)
            self.assertEqual(seq[0], ("03:05", "Default"))             # 03:00:11 - one hour earlier (before: 04:05)
        finally:
            co.throttle_lead = saved

    def test_a_charge_that_runs_is_not_started_again(self):
        p, v = plugwhen({START: "x", STOP: "x"}, CAPS_BUTTONS), car()
        v.charging = True
        drive(p, v, at(12), at(12, 55))
        self.assertEqual(p.written, [(START, None)])

    def test_a_shared_wallbox_as_before(self):
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car(plan=spring())
        w = co.Vehicle("sub2", "Zweitauto", {co.V_WALLBOX_ENERGY: "sensor.wb_energy"})
        v.cfg[co.V_WALLBOX_ENERGY] = "sensor.wb_energy"
        p.vehicles = {"sub": v, "sub2": w}
        self.assertEqual(drive(p, v, at(9), DEP), [("02:15", "Default"), ("02:30", "Eco")])   # V1, no safety net
        self.assertIsNone(v.mix)

    def test_stall_also_in_the_safety_net_of_mode(self):
        p, v = plugwhen({MODE: "Default"}, CAPS_MODE), car(plan=spring())
        v.mix = {"state": "net"}
        self.assertTrue(p._stall_window(v, at(5, 0, FRI)))             # grid mode until the departure: the car should charge
        q, w = plugwhen(trip_states("NextTrip")), car(plan=spring())
        w.mix = {"state": "net"}
        self.assertFalse(q._stall_window(w, at(5, 0, FRI)))            # next trip decides itself, as before

    def test_hand_change_in_mode_is_respected(self):
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car()
        drive(p, v, at(12), at(12, 10))
        p.states[MODE] = "Eco"                                         # the user
        self.assertEqual(drive(p, v, at(12, 10), at(13, 30)), [])
        self.assertEqual(p.states[MODE], "Eco")


class MixedModeSafetyTests(unittest.TestCase):
    """E 3 "Sicherheitspruefung": trip only in next trip; a stall only in a grid quarter hour (the mode direct); evcc as before."""

    def test_trip_only_while_in_next_trip(self):
        for mode, want in (("NextTrip", True), ("Eco", False), ("Default", False), ("unavailable", True)):
            p, v = plugwhen(trip_states(mode)), car(plan=spring())
            self.assertEqual(p._wallbox_decides_now(v), want, mode)
        p, v = plugwhen({MODE: "Eco"}, CAPS_MODE), car(plan=spring())
        self.assertFalse(p._wallbox_decides_now(v))

    def test_stall_only_in_grid_quarters(self):
        p, v = plugwhen(trip_states()), car(plan=spring())
        self.assertFalse(p._stall_window(v, at(11)))                    # a cloud in the sun window
        self.assertTrue(p._stall_window(v, at(2, 20, FRI)))
        self.assertFalse(p._stall_window(v, at(20)))
        v.mode = "evcc"
        self.assertTrue(p._stall_window(v, at(11)))                     # evcc: every window, as before

    def test_no_stall_while_the_mixed_mode_still_holds_eco(self):
        # review 01.12.2026 (Opus 2, Fable B2): the plan reads a grid quarter hour, the mixed mode still keeps Eco (minimum time):
        # the wallbox is not in its grid mode, so a car that does not charge then is no stall Plugwhen may alarm about
        p, v = plugwhen(trip_states("Eco")), car(plan=spring())
        v.mix = {"state": "sun"}
        self.assertFalse(p._stall_window(v, at(2, 20, FRI)))
        v.mix = {"state": "grid"}
        self.assertTrue(p._stall_window(v, at(2, 20, FRI)))
        v.mix = {"state": "off"}                                        # switch off: next trip, the check decides by trip
        self.assertTrue(p._stall_window(v, at(2, 20, FRI)))
        q, w = plugwhen({MODE: "Eco"}, CAPS_MODE), car(plan=spring())   # mode and buttons: by the plan, as before
        self.assertTrue(q._stall_window(w, at(2, 20, FRI)))

    def test_a_grid_quarter_hour_ends_a_sun_window_at_once(self):
        # the same from the step: sun 10:15-15:00 planned, then the plan makes 12:00-12:30 a grid part
        p, v = plugwhen(trip_states()), car(plan=spring())
        drive(p, v, at(10, 15), at(11, 55))
        self.assertEqual(p.states[MODE], "Eco")
        v.charge_plan["quarter_kinds"][at(12)] = "grid"
        v.charge_plan["quarter_kinds"][at(12, 15)] = "grid"
        self.assertEqual(drive(p, v, at(11, 55), at(12, 35)), [("12:00", "Default"), ("12:30", "Eco")])

    def tight_case(self, written_kwh: float):
        """Review 01.12.2026 (Opus 1, computed): departure 17:00, 10 kWh missing, 11 kW, Eco in the sun; the mixed mode's latest
        start (next trip) is 15:45. At 15:30 "tight" (0.6 x 1.5 h x 11 kW = 9.9 kWh) came before it."""
        from custom_components.plugwhen import sicherheit

        p, v = plugwhen(trip_states("Eco")), car(charge_kwh=written_kwh)
        v.departure = at(17)
        v.soc = 80.0 - 10.0 * 0.9 / 66 * 100
        v.promise = sicherheit.Promise(at(17), 80.0)
        v.mix = {"state": "sun", "flip_at": at(15, 45).isoformat()}
        run(p._safety_step(v, at(15, 30)))
        return v

    def test_no_tight_alarm_before_the_mixed_modes_latest_start(self):
        self.assertIsNone(self.tight_case(10.0).safety)           # next trip takes over at 15:45 with these 10 kWh

    def test_tight_alarm_when_the_latest_start_is_short_of_energy(self):
        v = self.tight_case(5.0)                                   # the latest start was computed for less than is missing
        self.assertEqual((v.safety or {}).get("reason"), "tight")

    def test_the_check_gets_trip_false_in_eco(self):
        from custom_components.plugwhen import sicherheit

        seen = {}
        saved = sicherheit.check
        sicherheit.check = lambda *a, **kw: seen.update(kw) or None
        try:
            p, v = plugwhen(trip_states("Eco")), car(plan=spring())
            p.can_charge_now = lambda v: True
            p._speed_up_possible = lambda v: True
            v.promise = SimpleNamespace(departure=DEP, target=80.0)
            run(p._safety_step(v, at(11)))
            self.assertIs(seen["trip"], False)
            p.states[MODE] = "NextTrip"
            run(p._safety_step(v, at(11)))
            self.assertIs(seen["trip"], True)
        finally:
            sicherheit.check = saved


class MixSwitchTests(unittest.TestCase):
    """The switch "mixed mode": default on, the last state after a restart, off gives the old behaviour at the next run."""

    def switch(self, last):
        from custom_components.plugwhen.switch import MixModeSwitch

        v = car(plan=spring())
        v.mix_mode = None
        plug = SimpleNamespace(signal="x", async_recompute=lambda vehicle: asyncio.sleep(0))
        sw = MixModeSwitch(plug, v)
        sw.hass = SimpleNamespace()
        sw.async_on_remove = lambda f: None
        sw.async_write_ha_state = lambda: None

        async def last_state():
            return last
        sw.async_get_last_state = last_state
        import custom_components.plugwhen.entity as ent
        saved = ent.async_dispatcher_connect
        ent.async_dispatcher_connect = lambda *a: (lambda: None)
        try:
            from homeassistant.helpers.restore_state import RestoreEntity
            saved_added = RestoreEntity.async_added_to_hass

            async def added(self):
                return None
            RestoreEntity.async_added_to_hass = added
            try:
                run(sw.async_added_to_hass())
            finally:
                RestoreEntity.async_added_to_hass = saved_added
        finally:
            ent.async_dispatcher_connect = saved
        return sw, v

    def test_default_on_and_restored(self):
        self.assertTrue(self.switch(None)[1].mix_mode)
        self.assertTrue(self.switch(SimpleNamespace(state="on"))[1].mix_mode)
        sw, v = self.switch(SimpleNamespace(state="off"))
        self.assertFalse(v.mix_mode)
        self.assertEqual(sw.unique_id, "sub_mix_mode")
        run(sw.async_turn_on())
        self.assertTrue(sw.is_on)


class MixedModeTimerTests(unittest.TestCase):
    """E 3 "Takt": while a sun or grid state is active, one run right after the next quarter-hour border."""

    def test_scheduled_at_the_border(self):
        calls, cancelled = [], []
        saved = co.async_call_later

        def later(hass, delay, job):
            calls.append(delay)
            return lambda: cancelled.append(delay)
        co.async_call_later = later
        try:
            p, v = plugwhen(trip_states()), car(plan=spring())
            p.vehicles = {"sub": v}
            p._unsub_mix, p._mix_at = None, None
            v.mix = {"state": "sun"}
            p._mix_schedule(at(10, 20))
            self.assertEqual(calls, [602.0])                            # 10:30:02
            p._mix_schedule(at(10, 25))
            self.assertEqual(calls, [602.0])                            # the same border: not again
            p._mix_schedule(at(10, 31))
            self.assertEqual(calls, [602.0, 842.0])                     # 10:45:02
            v.mix = {"state": "base"}
            p._mix_schedule(at(10, 32))
            self.assertEqual((len(calls), cancelled), (2, [602.0, 842.0]))     # nothing active: the timer goes
            self.assertIsNone(p._unsub_mix)
        finally:
            co.async_call_later = saved


def sw_writes(p, v, start: datetime, end: datetime, step: timedelta = timedelta(minutes=5), hold: bool = False) -> list:
    out, t = [], start
    while t < end:
        n = len(p.written)
        run(p._direct_step(v, t, hold=hold))
        out += [(t.strftime("%H:%M"), x) for e, x in p.written[n:] if e == SW]
        t += step
    return out


class SwitchTests(unittest.TestCase):
    """L5 (KONZEPT_ALLE_WALLBOXEN): a generic wallbox with a switch (here an input_boolean as the dummy), the same core."""

    def test_the_window(self):
        p, v = plugwhen({SW: "off"}, CAPS_SWITCH), car()
        self.assertEqual(sw_writes(p, v, at(10, 30), at(13, 30)), [("12:00", "on"), ("13:00", "off")])
        self.assertEqual(v.mix["modes"]["grid"], "Start")

    def test_a_hand_change_is_respected(self):
        p, v = plugwhen({SW: "off"}, CAPS_SWITCH), car()
        sw_writes(p, v, at(12), at(12, 10))
        p.states[SW] = "off"                                           # the user
        self.assertEqual(sw_writes(p, v, at(12, 10), at(13, 30)), [])
        self.assertEqual(p.states[SW], "off")

    def test_pause_gives_back(self):
        p, v = plugwhen({SW: "off"}, CAPS_SWITCH), car()
        sw_writes(p, v, at(12), at(12, 10))
        self.assertEqual(sw_writes(p, v, at(12, 10), at(12, 15), hold=True), [("12:10", "off")])
        self.assertIsNone(v.mix)

    def test_restart_in_the_window(self):
        import json

        p, v = plugwhen({SW: "off"}, CAPS_SWITCH), car()
        sw_writes(p, v, at(12), at(12, 25))
        q, w = plugwhen(dict(p.states), CAPS_SWITCH), car()
        q._direct = json.loads(json.dumps(p._direct))
        self.assertEqual(sw_writes(q, w, at(12, 25), at(13, 5)), [("13:00", "off")])

    def test_not_reachable(self):
        p, v = plugwhen({SW: "unavailable"}, CAPS_SWITCH), car()
        self.assertEqual(sw_writes(p, v, at(12), at(12, 10)), [])
        p.states[SW] = "off"
        self.assertEqual(sw_writes(p, v, at(12, 10), at(12, 15)), [("12:10", "on")])

    def test_safety_net_until_the_target(self):
        p, v = plugwhen({SW: "off"}, CAPS_SWITCH), car(plan=spring())
        self.assertEqual(sw_writes(p, v, at(2, 0, FRI), at(6, 0, FRI)), [("02:15", "on"), ("02:30", "off"), ("04:05", "on")])
        v.need = Need(km=300, kwh=26.4, target_soc=80.0, charge_kwh=0.2, reachable=True, source="ahead")
        self.assertEqual(sw_writes(p, v, at(6, 0, FRI), at(6, 5, FRI)), [("06:00", "off")])

    def test_charge_now(self):
        p, v = plugwhen({SW: "off"}, CAPS_SWITCH), car()
        self.assertTrue(p.can_charge_now(v))
        self.assertTrue(p._speed_up_possible(v))
        v.boost = {"since": at(9).isoformat()}
        self.assertEqual(sw_writes(p, v, at(9), at(9, 5)), [("09:00", "on")])
        self.assertFalse(p._speed_up_possible(v))

    def test_the_services(self):
        p = plugwhen({})
        for eid, value, want in ((SW, "on", ("input_boolean", "turn_on", {"entity_id": SW})),
                                 ("switch.wb_laden", "off", ("switch", "turn_off", {"entity_id": "switch.wb_laden"})),
                                 ("input_number.wb_a", 10, ("input_number", "set_value", {"entity_id": "input_number.wb_a", "value": 10})),
                                 ("input_select.wb_a", "10 A", ("input_select", "select_option",
                                                                {"entity_id": "input_select.wb_a", "option": "10 A"}))):
            run(co.Plugwhen._call_entity(p, eid, value))
            self.assertEqual(p.hass.services.calls[-1], want)

    def test_the_hand_choice_with_dummies(self):
        from homeassistant.helpers import entity_registry as er

        saved = er.async_get
        er.async_get = lambda hass: SimpleNamespace(async_get=lambda eid: None)   # no device: found only by the hand choice
        try:
            attrs = {"input_number.wb_a": {"min": 6, "max": 16, "step": 1, "unit_of_measurement": "A"}}
            p = plugwhen({SW: "off", "input_number.wb_a": "16"})
            p.hass.states = SimpleNamespace(get=lambda e: SimpleNamespace(state=p.states[e], attributes=attrs.get(e, {}))
                                            if e in p.states else None)
            p.wallbox_control = co.Plugwhen.wallbox_control.__get__(p)
            p.wallbox_now = lambda v: None
            v = car()
            self.assertEqual(p.wallbox_control(v), {"variant": None})
            v.cfg[co.V_WALLBOX_SWITCH], v.cfg[co.V_WALLBOX_CURRENT] = SW, "input_number.wb_a"
            caps = p.wallbox_control(v)
            self.assertEqual((caps["variant"], caps["switch"], caps["sun_exec"], caps["current"], caps["current_max"],
                              caps["current_source"]), ("switch", SW, False, "input_number.wb_a", 16, "manual"))
            self.assertFalse(p._sun_exec(v))
        finally:
            er.async_get = saved


if __name__ == "__main__":
    unittest.main(verbosity=2)
