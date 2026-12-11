"""Coordinator: the charging current to the planned power (Sonnenausbau H, docs: KONZEPT_SONNENAUSBAU_E_H, H 3 to H 6).

In the mode direct, with the switch "charging current to plan" on (default off): while Plugwhen itself lets the wallbox charge
from the grid (variant trip in the mixed mode's grid state, mode in a grid quarter hour, buttons after start) the current goes to
the planned power - before the mode or start at the window's beginning, after the mode or stop at its end. Plugwhen never raises
what someone else (the guard) lowered, keeps its hands off until the window ends after a change from outside, and gives back only
its own value. evcc, learn, off and a pause write nothing (a pause gives back).

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from coord_mischbetrieb_test import (CAPS_BUTTONS, CAPS_MODE, CAPS_SWITCH, CAPS_TRIP, DEP, ENERGY, FRI, MODE, START, STOP, SW, TIME,  # noqa: E402
                                     Q, at, car, plugwhen, run, spring, trip_states)
from custom_components.plugwhen import coordinator as co  # noqa: E402

AMPS = "number.wb_max_ladestrom"
SEL = "select.wb_ladestrom"
NUM = {"current": AMPS, "current_kind": "number", "current_min": 6, "current_max": 16, "current_step": 1,
       "current_source": "guard", "current_ambiguous": False}
LIST = {"current": SEL, "current_kind": "select", "current_min": 6, "current_max": 16, "current_step": None,
        "current_options": ["6 A", "8 A", "10 A", "13 A", "16 A"], "current_source": "device", "current_ambiguous": False}
DEVICE = {**NUM, "current_source": "device"}   # a current the guard does not regulate


def grid_plan(kw: dict | None = None) -> dict:
    """Sun 10:00-12:00 (6 kW) and grid 12:00-13:00 (7.4 kW = 10 A on three phases) next to each other."""
    kinds = {**{at(10) + i * Q: "sun" for i in range(8)}, **{at(12) + i * Q: "grid" for i in range(4)}}
    quarters = {t: 6.0 if k == "sun" else 7.4 for t, k in kinds.items()}
    quarters.update(kw or {})
    return {"status": "planned", "quarter_kinds": kinds, "quarters": quarters,
            "windows": [{"start": at(10), "end": at(13), "energy_kwh": 19.4, "available_kwh": 12.0, "peak_kw": 7.4}]}


def plug(states: dict, caps: dict, current: dict = NUM, on: bool = True, plan: dict | None = None, mode: str = "direct"):
    p = plugwhen(states, {**caps, **current})
    p._meter_ids = lambda v, now=None: {}
    v = car(mode, plan=plan if plan is not None else grid_plan())
    v.current_plan = on
    return p, v


def drive(p, v, start: datetime, end: datetime, step: timedelta = timedelta(minutes=5), keys=(AMPS, SEL, MODE, START, STOP, SW), each=None):
    """Run the step every `step` minutes; the writes as (time, entity, value), only of `keys`."""
    out, t = [], start
    while t < end:
        if each:
            each(t)
        n = len(p.written)
        run(p._direct_step(v, t))
        out += [(t.strftime("%H:%M"), e, x) for e, x in p.written[n:] if e in keys]
        t += step
    return out


def amps(seq) -> list:
    return [(t, x) for t, e, x in seq if e in (AMPS, SEL)]


class ModeTests(unittest.TestCase):
    """Variant mode: the grid quarter hours at the planned power; first the current, then the mode; at the end the other way."""

    def test_the_window(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        seq = drive(p, v, at(11), at(13, 30))
        self.assertEqual(seq, [("12:00", AMPS, 10), ("12:00", MODE, "Default"), ("13:00", MODE, "Eco"), ("13:00", AMPS, 16)])
        self.assertNotIn("amps", p._direct["sub"])
        # night of 03./04.12.2026: the give-back says when and why (here: the mixed mode left its grid state)
        self.assertEqual(v.amps["why"], "released")
        self.assertEqual(v.amps["released"]["reason"], "mix_base")
        self.assertEqual(v.amps["released"]["a"], 16)

    def test_the_attribute_while_it_runs(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(12, 10))
        self.assertEqual(v.amps, {"entity": AMPS, "written_a": 10, "orig_a": 16, "window_until": at(13).isoformat(), "why": "same"})

    def test_the_switch_off_writes_nothing(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE, on=False)
        self.assertEqual(amps(drive(p, v, at(11), at(13, 30))), [])
        self.assertEqual(p.states[MODE], "Eco")

    def test_a_list_of_ampere(self):
        p, v = plug({MODE: "Eco", SEL: "16 A"}, CAPS_MODE, LIST)
        self.assertEqual(amps(drive(p, v, at(11), at(13, 30))), [("12:00", "10 A"), ("13:00", "16 A")])

    def test_one_phase_by_the_sensor(self):
        p, v = plug({MODE: "Eco", AMPS: "16", "sensor.wb_phases": "1"}, CAPS_MODE)
        p._meter_ids = lambda v, now=None: {"phases": "sensor.wb_phases"}
        self.assertEqual(amps(drive(p, v, at(11), at(13, 30))), [])   # 7.4 kW on one phase: the full current, nothing lowered

    def test_a_new_value_waits_five_minutes(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE, plan=grid_plan({at(12, 15): 4.0, at(12, 30): 9.0}))
        seq = drive(p, v, at(12), at(13, 5))
        self.assertEqual(amps(seq), [("12:00", 10), ("12:15", 6), ("12:30", 13), ("12:45", 10), ("13:00", 16)])
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        run(p._direct_step(v, at(12)))
        v.charge_plan["quarters"][at(12)] = 4.0                          # the plan of the next run wants less
        self.assertEqual(amps(drive(p, v, at(12, 3), at(12, 4))), [])     # three minutes after the write: not yet
        self.assertEqual(amps(drive(p, v, at(12, 5), at(12, 6))), [("12:05", 6)])


class ButtonsTests(unittest.TestCase):
    def test_current_before_start_and_back_after_stop(self):
        p, v = plug({START: "unknown", STOP: "unknown", AMPS: "16"}, CAPS_BUTTONS)
        seq = drive(p, v, at(11), at(13, 30))
        self.assertEqual(seq, [("12:00", AMPS, 10), ("12:00", START, None), ("13:00", STOP, None), ("13:00", AMPS, 16)])

    def test_without_a_current_setting_as_before(self):
        p, v = plug({START: "unknown", STOP: "unknown"}, CAPS_BUTTONS, current={})
        self.assertEqual(drive(p, v, at(11), at(13, 30)), [("12:00", START, None), ("13:00", STOP, None)])


class GenericSwitchTests(unittest.TestCase):
    """L6: a generic wallbox with a switch, the current as for start/stop (an input_number as the dummy, chosen by hand)."""

    def test_current_before_on_and_back_after_off(self):
        num = {**NUM, "current": "input_number.wb_a", "current_source": "manual"}
        p, v = plug({SW: "off", "input_number.wb_a": "16"}, CAPS_SWITCH, num)
        seq = drive(p, v, at(11), at(13, 30), keys=("input_number.wb_a", SW))
        self.assertEqual(seq, [("12:00", "input_number.wb_a", 10), ("12:00", SW, "on"), ("13:00", SW, "off"),
                               ("13:00", "input_number.wb_a", 16)])

    def test_a_hand_held_switch_gets_no_current(self):
        p, v = plug({SW: "off", AMPS: "16"}, CAPS_SWITCH)
        drive(p, v, at(12), at(12, 10))                                # on at 12:00, seen at 12:05
        p.states[SW] = "off"                                           # the user stops the wallbox
        self.assertEqual(amps(drive(p, v, at(12, 10), at(12, 50))), [("12:15", 16)])   # seen at 12:10, the current back next run


class TripTests(unittest.TestCase):
    """Variant trip: only in the grid quarter hours of the mixed mode (Default); in Eco and next trip the original value."""

    def test_the_spring_day(self):
        p, v = plug({**trip_states(), AMPS: "16"}, CAPS_TRIP, plan=spring())
        seq = drive(p, v, at(9), DEP, keys=(AMPS, MODE))
        self.assertEqual(seq, [("09:00", MODE, "NextTrip"), ("10:15", MODE, "Eco"), ("15:00", MODE, "NextTrip"),
                               ("02:15", AMPS, 8), ("02:15", MODE, "Default"),          # 6 kW on three phases: 8 A
                               ("02:30", MODE, "NextTrip"), ("02:30", AMPS, 16)])        # next trip plans with the full current
        self.assertEqual([x for e, x in p.written if e == ENERGY], [29.3])               # E unchanged
        self.assertEqual([x for e, x in p.written if e == TIME], [])

    def test_the_mixed_mode_off_writes_nothing(self):
        p, v = plug({**trip_states(), AMPS: "16"}, CAPS_TRIP, plan=spring())
        v.mix_mode = False
        self.assertEqual(amps(drive(p, v, at(9), DEP)), [])


class GuardTests(unittest.TestCase):
    """H 3 step 6 and H 4 cases 7 and 8: the guard has the last word."""

    def test_lowered_before_the_window(self):
        p, v = plug({MODE: "Eco", AMPS: "12"}, CAPS_MODE)                # the guard holds the wallbox at 12 A
        self.assertEqual(amps(drive(p, v, at(11), at(12, 30))), [])       # not lowered below the guard, its original stays its own
        self.assertEqual(v.amps["why"], "below_max")
        self.assertEqual(amps(drive(p, v, at(12, 30), at(13, 30))), [])
        self.assertIsNone(v.amps)

    def test_lowered_in_the_window(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)

        def guard(t):
            if t == at(12, 10):
                p.states[AMPS] = "8"
            if t == at(12, 40):
                p.states[AMPS] = "10"                                    # it gives back up to its original (Plugwhen's 10)
        seq = drive(p, v, at(12), at(13, 30), each=guard, keys=(AMPS,))
        self.assertEqual(amps(seq), [("12:00", 10), ("13:00", 16)])       # nothing in between, back only while it is 10 again

    def test_still_lowered_at_the_end_is_given_back_after_the_guard(self):
        # review 01.12.2026, fund 1: the guard lowers to 8 A at 12:50 and takes Plugwhen's 10 A as its original. Before, the memory
        # was dropped at 13:00 and the guard's give-back left 10 A for good (6.9 kW in every mode, the latest start with 11 kW)
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)

        def guard(t):
            if t == at(12, 50):
                p.states[AMPS] = "8"
            if t == at(13, 20):
                p.states[AMPS] = "10"                                    # the guard gives back to its original (Plugwhen's 10)
        seq = drive(p, v, at(12), at(14), each=guard)
        self.assertEqual(amps(seq), [("12:00", 10), ("13:25", 16)])       # review 2, C: once 10 A stood one run
        self.assertNotIn("amps", p._direct["sub"])

    def test_raised_by_hand_while_the_give_back_waits(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        seq = drive(p, v, at(12), at(14), each=lambda t: p.states.update({AMPS: {at(12, 50): "8", at(13, 20): "13"}[t]})
                    if t in (at(12, 50), at(13, 20)) else None)
        self.assertEqual(amps(seq), [("12:00", 10)])                     # 13 A by hand: theirs, nothing given back
        self.assertNotIn("amps", p._direct["sub"])

    def test_a_lower_current_moves_the_latest_start(self):
        # fund 1, second part: 10 A left on the wallbox (not Plugwhen's): 6.9 kW, not 11 kW. 29.3 kWh: 4.25 h + 20 min before 07:00.
        # Review 2 (01.12.2026), A: at once only for a current the guard does not regulate (here set by the wallbox's own app)
        p, v = plug({**trip_states(), AMPS: "10"}, CAPS_TRIP, DEVICE, plan=spring())
        run(p._direct_step(v, at(1, 0, FRI)))
        flip = datetime.fromisoformat(v.mix["flip_at"])
        self.assertTrue(at(2, 24, FRI) <= flip <= at(2, 26, FRI), flip)
        q, w = plug({**trip_states(), AMPS: "16"}, CAPS_TRIP, plan=spring())
        run(q._direct_step(w, at(1, 0, FRI)))
        self.assertEqual(datetime.fromisoformat(w.mix["flip_at"]).strftime("%H:%M"), "04:00")   # the full current as before

    def test_the_safety_check_with_the_lower_current(self):
        from custom_components.plugwhen import sicherheit

        seen = {}
        saved = sicherheit.check
        sicherheit.check = lambda *a, **kw: seen.update(kw) or None
        try:
            p, v = plug({**trip_states(), AMPS: "10"}, CAPS_TRIP, DEVICE, plan=spring())
            p.can_charge_now = lambda v: True
            p._speed_up_possible = lambda v: True
            v.promise = SimpleNamespace(departure=DEP, target=80.0)
            run(p._safety_step(v, at(4, 0, FRI)))
            self.assertAlmostEqual(seen["max_kw"], 6.9)
            p.states[AMPS] = "16"
            run(p._safety_step(v, at(4, 5, FRI)))
            self.assertEqual(seen["max_kw"], 11.0)
        finally:
            sicherheit.check = saved

    def test_a_short_throttle_of_the_guard_moves_nothing(self):
        # review 2 (01.12.2026), A: the switch H off, the cooker runs at 01:20 and the guard lowers to 7 A for 20 minutes. Before,
        # the latest start moved to 00:27 (4.83 kW), was reached at once and the one way held until the departure
        p, v = plug({**trip_states(), AMPS: "16"}, CAPS_TRIP, on=False, plan=spring())
        drive(p, v, at(0, 0, FRI), at(2, 0, FRI),
              each=lambda t: p.states.update({AMPS: "7" if at(1, 20, FRI) <= t < at(1, 40, FRI) else "16"}))
        self.assertFalse(p._direct["sub"].get("mix_net"))
        self.assertEqual(datetime.fromisoformat(v.mix["flip_at"]).strftime("%H:%M"), "04:00")

    def test_a_long_throttle_of_the_guard_counts(self):
        # the guard holds 10 A for longer than an hour (a heat pump): then the latest start counts with 6.9 kW
        p, v = plug({**trip_states(), AMPS: "10"}, CAPS_TRIP, on=False, plan=spring())
        run(p._direct_step(v, at(0, 0, FRI)))
        self.assertEqual(datetime.fromisoformat(v.mix["flip_at"]).strftime("%H:%M"), "04:00")
        run(p._direct_step(v, at(1, 0, FRI)))
        flip = datetime.fromisoformat(v.mix["flip_at"])
        self.assertTrue(at(2, 24, FRI) <= flip <= at(2, 26, FRI), flip)

    def test_a_pending_give_back_counts_the_full_power(self):
        # review 2, A: at the window's end the guard still throttles below Plugwhen's 10 A, the give-back is on its way
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(13, 5), each=lambda t: p.states.update({AMPS: "8"}) if t == at(12, 50) else None)
        self.assertTrue(p._direct["sub"]["amps"].get("pending"))
        self.assertEqual(p._charge_kw(v, None, at(13, 5)), 11.0)

    def test_a_long_pending_give_back_counts_like_a_long_throttle(self):
        # review 05.12.2026, A3 a: the guard still holds 8 A below Plugwhen's value - as without a memory, only once it stood
        # LOW_HOLD (60 min) it counts for the power; before, the full power counted for up to PENDING_MAX (6 h)
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(13, 5), each=lambda t: p.states.update({AMPS: "8"}) if t == at(12, 50) else None)
        self.assertTrue(p._direct["sub"]["amps"].get("pending"))
        self.assertEqual(p._charge_kw(v, None, at(13, 5)), 11.0)
        self.assertEqual(p._charge_kw(v, None, at(13, 50)), 11.0)
        self.assertAlmostEqual(p._charge_kw(v, None, at(14, 10)), 5.52)

    def test_an_old_low_mark_is_dropped_while_plugwhen_holds_its_value(self):
        # review 05.12.2026, A3 b: a low mark from before Plugwhen's own window must not make a new throttle count at once
        # (left e.g. while "charge now" ran from the safety check and the step without a memory never saw the full current)
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(12, 20))
        self.assertIsNotNone(p._direct["sub"]["amps"].get("set"))
        p._direct["sub"]["amps_low"] = at(9).isoformat()
        self.assertEqual(p._charge_kw(v, None, at(12, 20)), 11.0)
        self.assertNotIn("amps_low", p._direct["sub"])

    def test_raised_from_outside_keeps_hands_off(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE, plan=grid_plan({at(12, 30): 4.0}))
        seq = drive(p, v, at(12), at(13, 30), each=lambda t: p.states.update({AMPS: "16"}) if t == at(12, 20) else None)
        self.assertEqual(amps(seq), [("12:00", 10)])                     # the user set 16 A: not lowered again, nothing given back


class EdgeTests(unittest.TestCase):
    """Pause, restart, "charge now", evcc, unplugging, a wallbox that is not reachable, a shared wallbox."""

    def test_pause_gives_back(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(12, 20))
        n = len(p.written)
        run(p._direct_step(v, at(12, 20), hold=True))
        self.assertEqual(p.written[n:], [(MODE, "Eco"), (AMPS, 16)])
        self.assertNotIn("amps", p._direct["sub"])
        self.assertEqual(p._direct["sub"]["amps_last"]["reason"], "pause")   # review 05.12.2026, N2 (was "unknown")

    def test_learn_and_off_give_back(self):
        for mode in ("learn", "off"):
            p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
            drive(p, v, at(12), at(12, 20))
            v.mode = mode
            n = len(p.written)
            run(p._direct_step(v, at(12, 20)))
            self.assertEqual(p.written[n:], [(MODE, "Eco"), (AMPS, 16)], mode)

    def test_restart_with_the_record(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(12, 20))
        q, w = plug(dict(p.states), CAPS_MODE)
        q._direct = json.loads(json.dumps(p._direct))                  # what the store keeps
        self.assertEqual(amps(drive(q, w, at(12, 20), at(13, 10))), [("13:00", 16)])

    def test_restart_without_the_record_never_guesses(self):
        p, v = plug({MODE: "Default", AMPS: "10"}, CAPS_MODE)
        p._direct = {"sub": {MODE: {"set": "Default", "orig": "Eco", "at": at(11, 55).isoformat(), "seen": True}}}
        seq = drive(p, v, at(12, 20), at(13, 10))
        self.assertEqual(seq, [("13:00", MODE, "Eco")])                 # the mode back, the current is not touched
        self.assertEqual(p.states[AMPS], "10")

    def test_charge_now_gives_the_current_back_first(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(12, 20))
        v.boost = at(12, 20)
        n = len(p.written)
        run(p._direct_step(v, at(12, 20)))
        self.assertEqual(p.written[n:], [(AMPS, 16)])                    # Default is on already: full power at once
        run(p._direct_step(v, at(12, 25)))
        self.assertEqual(p.written[n + 1:], [])

    def test_evcc_writes_nothing(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE, mode="evcc")
        self.assertEqual(amps(drive(p, v, at(11), at(13, 30))), [])
        p, v = plug({**trip_states(), AMPS: "16"}, CAPS_TRIP, plan=spring(), mode="evcc")
        self.assertEqual(amps(drive(p, v, at(1, 0, FRI), at(3, 0, FRI))), [])

    def test_switching_to_evcc_gives_back(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(12, 20))
        v.mode = "evcc"
        self.assertEqual(amps(drive(p, v, at(12, 20), at(12, 25))), [("12:20", 16)])

    def test_unplugged_gives_back(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(12, 20))
        v.plugged = False
        self.assertEqual(amps(drive(p, v, at(12, 20), at(12, 40))), [("12:20", 16)])

    def test_not_reachable_at_the_end(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(12), at(12, 50))
        p.states[AMPS] = "unavailable"
        self.assertEqual(amps(drive(p, v, at(12, 50), at(13, 10))), [])
        self.assertEqual(p._direct["sub"]["amps"]["set"], 10)            # nothing forgotten
        p.states[AMPS] = "10"
        self.assertEqual(amps(drive(p, v, at(13, 10), at(13, 15))), [("13:10", 16)])

    def test_a_shared_wallbox_writes_nothing(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        w = co.Vehicle("sub2", "Zweitauto", {co.V_WALLBOX_ENERGY: "sensor.wb_energy"})
        v.cfg[co.V_WALLBOX_ENERGY] = "sensor.wb_energy"
        p.vehicles = {"sub": v, "sub2": w}
        self.assertEqual(amps(drive(p, v, at(11), at(13, 30))), [])

    def test_an_ambiguous_setting_writes_nothing(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE, {**NUM, "current_source": "device", "current_ambiguous": True})
        self.assertEqual(amps(drive(p, v, at(11), at(13, 30))), [])

    def test_an_error_of_the_current_stops_nothing_else(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        saved = p._set_entity

        async def failing(eid, value):
            if eid == AMPS:
                raise RuntimeError("no answer")
            await saved(eid, value)
        p._set_entity = failing
        drive(p, v, at(12), at(12, 5))
        self.assertTrue(v.direct_last and v.direct_last.get("error"))   # reported like any error of the wallbox
        self.assertNotIn("amps", p._direct["sub"])


class WattpilotTests(unittest.TestCase):
    """The user's Wattpilot (Hauptsitzung 01.12.): number.wattpilot_91078174_max_ladestrom is found through the detection, the
    guard's entity wins; without the guard two numbers in A are ambiguous and nothing is written."""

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

    def caps(self, guard=None):
        p = plugwhen({e: "x" for e in self.attrs})
        p.hass.states = SimpleNamespace(get=lambda e: SimpleNamespace(state="x", attributes=self.attrs.get(e, {})))
        p.wallbox_control = co.Plugwhen.wallbox_control.__get__(p)
        p.wallbox_now = lambda v: "sensor.wattpilot_91078174_energie"
        if guard is not None:
            p.entry = SimpleNamespace(options={co.O_WAECHTER: "w1"})
            p.hass.config_entries = SimpleNamespace(async_get_entry=lambda eid: guard if eid == "w1" else None)
        v = car()
        v.current_plan = True
        caps = p.wallbox_control(v)
        return caps, p._amps_allowed(v, caps)

    def test_with_the_guard(self):
        guard = SimpleNamespace(options={}, subentries={
            "s1": SimpleNamespace(data={"name": "Wattpilot", "current_entity": self.WB, "min_current": 6, "max_current": 16})})
        caps, ok = self.caps(guard)
        self.assertEqual((caps["current"], caps["current_min"], caps["current_max"], caps["current_ambiguous"]), (self.WB, 6, 16, False))
        self.assertTrue(ok)

    def test_without_the_guard_ambiguous(self):
        caps, ok = self.caps()
        self.assertTrue(caps["current_ambiguous"])
        self.assertFalse(ok)


class SwitchTests(unittest.TestCase):
    def test_default_off_and_restored(self):
        import asyncio

        from coord_mischbetrieb_test import MixSwitchTests
        from custom_components.plugwhen import switch as sw_mod

        saved = sw_mod.MixModeSwitch
        try:   # the same harness as the switch "mixed mode", with the class of this switch
            sw_mod.MixModeSwitch = sw_mod.CurrentPlanSwitch
            t = MixSwitchTests()
            self.assertFalse(t.switch(None)[1].current_plan)
            self.assertTrue(t.switch(SimpleNamespace(state="on"))[1].current_plan)
            sw, v = t.switch(SimpleNamespace(state="off"))
            self.assertFalse(v.current_plan)
            self.assertEqual(sw.unique_id, "sub_current_plan")
            asyncio.run(sw.async_turn_on())
            self.assertTrue(sw.is_on and v.current_plan)
        finally:
            sw_mod.MixModeSwitch = saved


class SunMinTests(unittest.TestCase):
    """L11 (KONZEPT_ALLE_WALLBOXEN, J): "sun plus minimum current" - also without the switch "charging current to plan" (the choice
    is the consent); the sun quarter hours in the grid mode with the minimum current, given back afterwards."""

    def sunny(self, states, caps, current=NUM, plan=None, kw=3.0):
        p, v = plug(states, caps, current, on=False, plan=plan)
        v.sun_charge, v.sun_kw_now = "sun_min", kw
        return p, v

    def test_mode_sun_quarters_in_default_with_6_a(self):
        p, v = self.sunny({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        seq = drive(p, v, at(9, 45), at(13, 30))
        # the grid quarter hours from 12:00 as before (the switch "charging current to plan" is off): the full current back
        self.assertEqual(seq, [("10:00", AMPS, 6), ("10:00", MODE, "Default"), ("12:00", AMPS, 16), ("13:00", MODE, "Eco")])

    def test_only_sun_is_as_before(self):
        p, v = self.sunny({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        v.sun_charge = "sun_only"
        self.assertEqual(drive(p, v, at(9, 45), at(13, 30)), [("12:00", MODE, "Default"), ("13:00", MODE, "Eco")])   # as before

    def test_trip_default_in_the_sun_window(self):
        p, v = self.sunny({**trip_states(), AMPS: "16"}, CAPS_TRIP, plan=spring())
        seq = drive(p, v, at(9), at(15, 30), keys=(AMPS, MODE))
        self.assertEqual(seq, [("09:00", MODE, "NextTrip"), ("10:15", AMPS, 6), ("10:15", MODE, "Default"),
                               ("15:00", MODE, "NextTrip"), ("15:00", AMPS, 16)])
        self.assertTrue(v.mix["state"] in ("base", "net"))

    def test_little_sun_no_minimum(self):
        p, v = self.sunny({MODE: "Eco", AMPS: "16"}, CAPS_MODE, kw=0.5)
        self.assertEqual(drive(p, v, at(9, 45), at(11)), [])

    def test_buttons_start_with_6_a_between_the_windows(self):
        p, v = self.sunny({START: "unknown", STOP: "unknown", AMPS: "16"}, CAPS_BUTTONS)

        def cloud(t):
            v.sun_kw_now = 3.0 if t < at(10, 30) else 0.5
        seq = drive(p, v, at(9, 45), at(10, 40), each=cloud)
        self.assertEqual(seq, [("09:45", AMPS, 6), ("09:45", START, None), ("10:30", STOP, None), ("10:30", AMPS, 16)])

    def test_a_current_that_cannot_be_lowered_stays_in_the_sun_mode(self):
        # review 01.12.2026, fund 2: the wallbox stands at 13 A (by hand, or left by the guard). Below the maximum Plugwhen writes
        # nothing ("below_max"), so the minimum is not on the wallbox. Before, Default with 13 A (~9 kW, ~7.5 kW from the grid)
        p, v = self.sunny({MODE: "Eco", AMPS: "13"}, CAPS_MODE)
        self.assertEqual(drive(p, v, at(9, 45), at(11, 30)), [])
        self.assertNotEqual(v.mix.get("sun_min"), True)
        p, v = self.sunny({**trip_states(), AMPS: "13"}, CAPS_TRIP, plan=spring())
        self.assertEqual(drive(p, v, at(9), at(11), keys=(AMPS, MODE)), [("09:00", MODE, "NextTrip"), ("10:15", MODE, "Eco")])
        p, v = self.sunny({START: "unknown", STOP: "unknown", AMPS: "13"}, CAPS_BUTTONS)
        self.assertEqual(drive(p, v, at(9, 45), at(10, 30)), [])

    def test_the_minimum_counts_once_it_is_written(self):
        p, v = self.sunny({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        saved = p._set_entity

        async def slow(eid, value):                                    # the command goes out, the state follows later
            p.written.append((eid, value))
            if eid != AMPS and value is not None:
                p.states[eid] = str(value)
        p._set_entity = slow
        seq = drive(p, v, at(10), at(10, 5))
        self.assertEqual(seq, [("10:00", AMPS, 6), ("10:00", MODE, "Default")])   # written by Plugwhen itself: trusted
        p._set_entity = saved
        seq = drive(p, v, at(10, 5), at(10, 10))                       # never shown (GRACE): someone else's - back to Eco
        self.assertEqual(seq, [("10:05", MODE, "Eco")])

    def test_without_a_current_setting_nothing(self):
        p, v = self.sunny({START: "unknown", STOP: "unknown"}, CAPS_BUTTONS, current={})
        self.assertEqual(drive(p, v, at(9, 45), at(11)), [])
        self.assertFalse(p.sun_min_offered(v))


class ReleaseCountTests(unittest.TestCase):
    """0.11.0 (step 2): every give-back is counted per day and reason in Plugwhen's store; the weekly statistics carry the sum
    of 7 days only with sharing on and only with the constant SEND_RELEASE_COUNTS (on since 0.11.0)."""

    def test_counted_in_the_store(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(11), at(13, 30))
        day = at(13).strftime("%Y-%m-%d")
        self.assertEqual(p._release_counts, {day: {"mix_base": 1}})
        p._evcc_data = co.Plugwhen._evcc_data.__get__(p)
        p._written, p._routes, p._geo, p._usage, p._fleet = {}, {}, {}, {}, {}
        self.assertEqual(p._evcc_data()["rueckgabe"], {day: {"mix_base": 1}})

    def test_weekly_statistics_only_with_sharing(self):
        """0.11.0: sent with "Share anonymous data" on (no new catalogue version, no repair note); off: never."""
        self.assertIs(co.la.SEND_RELEASE_COUNTS, True)
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(11), at(13, 30))
        p._usage = {}
        p.share_usage = False
        self.assertIsNone(p.usage_extras(at(20)))   # sharing off: nothing
        p.share_usage = True
        extra = p.usage_extras(at(20))
        self.assertEqual(extra, {"rueckgabe_gruende": {"mix_base": 1}})
        for k, n in extra["rueckgabe_gruende"].items():   # only reason name -> number, nothing else
            self.assertIsInstance(k, str)
            self.assertIs(type(n), int)
        p._katalog_asked = False
        self.assertEqual(p.usage_extras(at(20)), extra)   # no catalogue condition for this field

    def test_weekly_statistics_off_with_the_constant(self):
        p, v = plug({MODE: "Eco", AMPS: "16"}, CAPS_MODE)
        drive(p, v, at(11), at(13, 30))
        p._usage = {}
        p.share_usage = True
        old = co.la.SEND_RELEASE_COUNTS
        co.la.SEND_RELEASE_COUNTS = False
        try:
            self.assertIsNone(p.usage_extras(at(20)))
        finally:
            co.la.SEND_RELEASE_COUNTS = old

    def test_catalogue_unchanged(self):
        """No new catalogue version for this field (announced on the privacy page from 0.11.0): no repair note for users."""
        self.assertEqual(co.rm.KATALOG, 1)

if __name__ == "__main__":
    unittest.main(verbosity=2)
