"""Mixed mode of a next-trip wallbox (E, docs: KONZEPT_SONNENAUSBAU_E_H): sun quarter hours in the sun mode (Eco), grid quarter
hours in the grid mode (Default), at the latest start the next-trip mode as the safety net, and next trip as the base setting in
between. Pure module, no Home Assistant."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import mischbetrieb as mb  # noqa: E402
from direct import trip_settings  # noqa: E402

TZ = timezone(timedelta(hours=2))
Q = timedelta(minutes=15)
DEP = datetime(2027, 4, 16, 7, 0, tzinfo=TZ)
NOW = datetime(2027, 4, 15, 9, 0, tzinfo=TZ)


def at(h: int, m: int = 0, s: int = 0, day: int = 15) -> datetime:
    return datetime(2027, 4, day, h, m, s, tzinfo=TZ)


def decide(**kw):
    args = dict(trip_due=True, mix_net=False, charging=False, wb_mode="Eco", mode_trip="Next Trip", now=NOW, flip=at(3, 59, day=16),
                kind=None, status="planned")
    args.update(kw)
    return mb.wanted_mode(**args)


def spring_plan() -> dict:
    """The example of E 3: sun 10:15-15:00, one grid quarter hour at 02:15 in the night."""
    kinds = {at(10, 15) + i * Q: "sun" for i in range(19)}
    kinds[at(2, 15, day=16)] = "grid"
    return {"status": "planned", "quarter_kinds": kinds}


class DecisionTests(unittest.TestCase):
    """E 3: the chain of decisions, the first that applies wins (step 0, pause and "charge now", is before it in the coordinator)."""

    def test_1_no_trip(self):
        self.assertEqual(decide(trip_due=False, mix_net=True, kind="grid"), ("off", "no_trip"))

    def test_3_one_way(self):
        self.assertEqual(decide(mix_net=True, kind="sun"), ("net", "latched"))

    def test_4_the_wallbox_charges_in_next_trip(self):
        self.assertEqual(decide(charging=True, wb_mode="Next Trip", kind="sun"), ("net", "wallbox_trip"))
        self.assertEqual(decide(charging=True, wb_mode="Eco", kind="sun"), ("sun", "sun"))      # in Eco: the sun

    def test_5_latest_start(self):
        self.assertEqual(decide(now=at(3, 59, day=16), kind="grid"), ("net", "flip"))
        self.assertEqual(decide(now=at(3, 58, day=16), kind="grid"), ("grid", "grid"))

    def test_6_grid(self):
        self.assertEqual(decide(kind="grid"), ("grid", "grid"))
        self.assertEqual(decide(kind="grid", status="not_needed"), ("base", "gap"))

    def test_7_sun(self):
        self.assertEqual(decide(kind="sun"), ("sun", "sun"))

    def test_8_gap(self):
        self.assertEqual(decide(kind=None), ("base", "gap"))

    def test_infeasible_safety_net_first(self):
        self.assertEqual(decide(kind="grid", status="infeasible"), ("net", "infeasible"))

    def test_order(self):
        self.assertEqual(decide(mix_net=True, kind="sun")[0], "net")                  # one way beats the sun
        self.assertEqual(decide(now=at(4, 30, day=16), kind="grid")[0], "net")        # the latest start beats the grid
        self.assertEqual(decide(trip_due=False, charging=True, wb_mode="Next Trip")[0], "off")
        self.assertEqual(decide(flip=None, kind="sun")[0], "sun")


class BonusDecisionTests(unittest.TestCase):
    """G 3 step 4: the sun bonus of the weekly full charge keeps the sun mode where the plan needs no quarter hour."""

    def test_the_bonus_is_sun_in_a_gap(self):
        self.assertEqual(decide(bonus=True), ("sun", "bonus"))
        self.assertEqual(decide(bonus=False), ("base", "gap"))
        self.assertEqual(decide(), ("base", "gap"))

    def test_the_safety_net_and_the_grid_come_first(self):
        self.assertEqual(decide(bonus=True, now=at(4, 0, day=16))[0], "net")       # the latest start passed
        self.assertEqual(decide(bonus=True, mix_net=True)[0], "net")               # one way
        self.assertEqual(decide(bonus=True, status="infeasible")[0], "net")
        self.assertEqual(decide(bonus=True, kind="grid"), ("grid", "grid"))
        self.assertEqual(decide(bonus=True, kind="sun"), ("sun", "sun"))
        self.assertEqual(decide(bonus=True, trip_due=False)[0], "off")             # no trip in 24 h: Eco anyway

    def test_the_bonus_also_without_a_plan_quarter(self):
        self.assertEqual(decide(bonus=True, status="not_needed"), ("sun", "bonus"))


class FlipTests(unittest.TestCase):
    def test_the_spring_example(self):
        # E 3: departure Fri 07:00, 29.3 kWh, 11 kW: 07:00 - 2 h 39.8 min - 20 min (the concept rounds it to 03:59)
        self.assertEqual(mb.flip_at(DEP, 29.3, 11.0), datetime(2027, 4, 16, 4, 0, 10, 909091, tzinfo=TZ))
        self.assertEqual(mb.flip_at(DEP, 29.3, 11.0).strftime("%H:%M"), "04:00")

    def test_with_the_start_lead_and_the_learned_start(self):
        # case 01.12.: departure 06:00, lead 75 min (written 04:45), 39 kWh at 11 kW
        dep = datetime(2026, 12, 1, 6, 0, tzinfo=timezone(timedelta(hours=1)))
        now = dep - timedelta(hours=8)
        dep_w = mb.departure_written(dep, 75, now)
        self.assertEqual(dep_w.strftime("%H:%M"), "04:45")
        self.assertEqual(dep_w.strftime("%H:%M:00"), trip_settings(39.0, dep, now, "kWh", 75)["time"])   # what the wallbox got
        flip = mb.flip_at(dep_w, 39.0, 11.0)
        self.assertEqual(flip.strftime("%H:%M"), "00:52")                     # 04:45 - 3 h 32.7 min - 20 min
        learned = dep.replace(hour=0, minute=30) - timedelta(days=0)
        self.assertEqual(mb.flip_at(dep_w, 39.0, 11.0, learned).strftime("%H:%M"), "00:10")   # the wallbox starts earlier
        late = dep.replace(hour=2)
        self.assertEqual(mb.flip_at(dep_w, 39.0, 11.0, late), flip)          # a later learned start does not move it

    def test_nothing_to_flip(self):
        self.assertIsNone(mb.flip_at(None, 10.0, 11.0))
        self.assertIsNone(mb.flip_at(DEP, None, 11.0))
        self.assertIsNone(mb.flip_at(DEP, 10.0, 0.0))

    def test_a_lead_that_would_be_past_writes_the_departure(self):
        self.assertEqual(mb.departure_written(DEP, 90, DEP - timedelta(minutes=30)), DEP)
        self.assertEqual(mb.departure_written(DEP, 0, NOW), DEP)
        self.assertIsNone(mb.departure_written(None, 30, NOW))


class DstTests(unittest.TestCase):
    """E 4 case 12: the change of the clock (Sun 28.03.2027 and Sun 31.10.2027, Europe/Vienna): real hours, not wall hours."""

    VIE = ZoneInfo("Europe/Vienna")

    def test_spring_forward(self):
        dep = datetime(2027, 3, 28, 4, 0, tzinfo=self.VIE)                    # 04:00 CEST = 02:00 UTC
        flip = mb.flip_at(dep, 22.0, 11.0)                                    # 2 h + 20 min before: 23:40 UTC = 00:40 CET
        self.assertEqual(flip.astimezone(timezone.utc), datetime(2027, 3, 27, 23, 40, tzinfo=timezone.utc))
        self.assertFalse(mb.reached(datetime(2027, 3, 28, 0, 39, tzinfo=self.VIE), flip))
        self.assertTrue(mb.reached(datetime(2027, 3, 28, 0, 40, tzinfo=self.VIE), flip))
        self.assertEqual(mb.departure_written(dep, 90, dep - timedelta(hours=6)).astimezone(timezone.utc),
                         datetime(2027, 3, 28, 0, 30, tzinfo=timezone.utc))   # 01:30 CET, not 02:30 (a time that does not exist)

    def test_fall_back(self):
        dep = datetime(2027, 10, 31, 4, 0, tzinfo=self.VIE)                   # 04:00 CET = 03:00 UTC
        flip = mb.flip_at(dep, 22.0, 11.0)                                    # 00:40 UTC = 02:40 CEST (the first 02:40)
        self.assertEqual(flip.astimezone(timezone.utc), datetime(2027, 10, 31, 0, 40, tzinfo=timezone.utc))
        second = datetime(2027, 10, 31, 2, 30, fold=1, tzinfo=self.VIE)       # the second 02:30 (CET), after the flip
        self.assertTrue(mb.reached(second, flip))
        self.assertFalse(mb.reached(datetime(2027, 10, 31, 2, 30, tzinfo=self.VIE), flip))   # the first 02:30 (CEST)

    def test_a_window_over_the_spring_change_ends_at_its_end(self):
        # review 01.12.2026 (Opus 6): 00:00-07:00 all grid; the end of the run is 07:00, not "02:00" (a time that does not exist)
        from plan import make_plan

        p = make_plan(datetime(2027, 3, 28, 0, 0, tzinfo=self.VIE), datetime(2027, 3, 28, 7, 0, tzinfo=self.VIE), 66.0, 11.0, 1.4)
        self.assertEqual(mb.kind_until(p, datetime(2027, 3, 28, 1, 35, tzinfo=self.VIE)), datetime(2027, 3, 28, 7, 0, tzinfo=self.VIE))

    def test_trip_time_on_the_wallbox(self):
        dep = datetime(2027, 3, 28, 4, 0, tzinfo=self.VIE)
        self.assertEqual(trip_settings(22.0, dep, dep - timedelta(hours=6), "kWh", 90)["time"], "01:30:00")


class SettleTests(unittest.TestCase):
    """The minimum time between two switches (E10, against clouds) and a running window that ends only at its end."""

    def test_dwell(self):
        mem: dict = {}
        self.assertEqual(mb.settle(mem, "sun", at(10, 15), at(15, 0)), "sun")
        mem["mix_switched"] = at(10, 15).isoformat()
        self.assertEqual(mb.settle(mem, "base", at(10, 19), None), "sun")          # 4 minutes: suppressed (and the window runs)
        mem["mix_until"] = None
        self.assertEqual(mb.settle(mem, "grid", at(10, 19), at(10, 30)), "sun")    # 4 minutes: suppressed
        self.assertEqual(mb.settle(mem, "grid", at(10, 26), at(10, 30)), "grid")   # 11 minutes: allowed
        mem["mix_switched"] = at(10, 26).isoformat()
        self.assertEqual(mb.settle(mem, "net", at(10, 27), None), "net")           # next trip is not held back
        self.assertTrue(mem["mix_net"])

    def test_a_running_window_ends_at_its_end(self):
        mem: dict = {}
        mb.settle(mem, "grid", at(2, 15, day=16), at(2, 30, day=16))
        self.assertEqual(mb.settle(mem, "base", at(2, 20, day=16), None), "grid")   # the plan flickers: grid until 02:30
        self.assertEqual(mb.settle(mem, "sun", at(2, 25, day=16), None), "grid")
        self.assertEqual(mb.settle(mem, "base", at(2, 30, day=16), None), "base")

    def test_a_sun_window_never_holds_back_the_grid(self):
        # review 01.12.2026 (Opus 2, Fable B2): the plan turns a sun quarter hour into a grid one. The sun window running until
        # 15:00 must not keep Eco against it: the grid energy would be missing (or come only at the latest start in one go), and
        # the safety check would see a grid quarter hour without charging
        mem: dict = {}
        mb.settle(mem, "sun", at(10, 15), at(15, 0))
        mem["mix_switched"] = at(10, 15).isoformat()
        self.assertEqual(mb.settle(mem, "grid", at(12), at(12, 30)), "grid")
        self.assertEqual(mem["mix_until"], at(12, 30).isoformat())       # the grid window's own end
        self.assertEqual(mb.settle(mem, "base", at(12, 30), None), "base")

    def test_a_restart_has_no_lock(self):
        mem = {"mix_state": "sun", "mix_net": False}   # kept without mix_since/mix_switched (an older store or lost)
        self.assertEqual(mb.settle(mem, "grid", at(12), at(13)), "grid")

    def test_the_one_way_ends_at_its_departure(self):
        # review 01.12.2026 (Opus 7, Fable B4): next trip latched for Friday 07:00; the car stays plugged in (no trip that day):
        # the next day's sun must be used again, not next trip for good
        mem: dict = {}
        self.assertEqual(mb.settle(mem, "net", at(4, 5, day=16), None, dep=DEP), "net")
        self.assertEqual(mem["mix_net_for"], DEP.isoformat())
        mb.settle(mem, "net", at(5, 0, day=16), None, dep=DEP + timedelta(days=1))   # kept for the departure it was set for
        self.assertEqual(mem["mix_net_for"], DEP.isoformat())
        self.assertFalse(mb.release(mem, DEP - timedelta(minutes=1)))
        self.assertTrue(mem["mix_net"])
        self.assertTrue(mb.release(mem, DEP))
        self.assertNotIn("mix_net", mem)
        self.assertNotIn("mix_net_for", mem)

    def test_an_older_latch_without_its_departure_stays(self):
        mem = {"mix_net": True, "mix_state": "net"}
        self.assertFalse(mb.release(mem, DEP + timedelta(days=1)))
        self.assertTrue(mem["mix_net"])

    def test_clouds_grid_back_to_sun_waits_longer(self):
        # review fund 8 (E10): a plan that changes sun and grid every quarter hour (forecast around the minimum power) must not
        # switch the wallbox every 15 minutes. Grid back to sun waits MIN_DWELL_TO_SUN (Default charges on, it uses the sun too);
        # sun to grid keeps the short MIN_DWELL (holding Eco against the grid would leave the grid energy out, review B2)
        self.assertGreater(mb.MIN_DWELL_TO_SUN, Q)
        mem: dict = {}
        mb.settle(mem, "grid", at(12, 0), at(12, 15))
        mem["mix_switched"] = at(12, 0).isoformat()
        self.assertEqual(mb.settle(mem, "sun", at(12, 15), at(12, 30)), "grid")    # 15 minutes: Default stays
        self.assertEqual(mb.settle(mem, "sun", at(12, 31), at(12, 45)), "sun")     # 31 minutes: allowed
        mem["mix_switched"] = at(12, 31).isoformat()
        self.assertEqual(mb.settle(mem, "grid", at(12, 45), at(13, 0)), "grid")    # 14 minutes: sun to grid as before

    def test_the_flicker_sequence_switches_less(self):
        mem, seen, t = {}, [], at(11, 0)
        kinds = ["sun", "grid"] * 6
        for i, k in enumerate(kinds):
            for m in (0, 5, 10):
                now = t + i * Q + timedelta(minutes=m)
                s = mb.settle(mem, k, now, t + (i + 1) * Q)
                if not seen or seen[-1] != s:
                    seen.append(s)
                    mem["mix_switched"] = now.isoformat()
        self.assertLess(len(seen) - 1, len(kinds) - 1)      # fewer switches than the plan's changes (11)
        self.assertLessEqual(len(seen) - 1, 8)

    def test_a_grid_window_ends_when_its_energy_is_delivered(self):
        # review B3: Default charges at the wallbox's power, the plan counted ~4 kW. The window ends (base) once the energy it was
        # planned for is in, measured by the wallbox counter, else by the state of charge; even while the window would still run
        plan = {"status": "planned", "quarters": {at(2, 0, day=16) + i * Q: 4.0 for i in range(4)},
                "quarter_kinds": {at(2, 0, day=16) + i * Q: "grid" for i in range(4)}}
        mem: dict = {}
        now = at(2, 0, day=16)
        self.assertEqual(mb.grid_window(mem, "grid", now, plan, at(3, 0, day=16), counter=100.0, soc=None, capacity=60.0,
                                        efficiency=0.9), "grid")
        self.assertAlmostEqual(mem["mix_grid_kwh"], 4.0)
        self.assertEqual(mb.settle(mem, "grid", now, at(3, 0, day=16)), "grid")
        mem["mix_switched"] = now.isoformat()
        # 11 kW for 15 minutes: 2.75 kWh - not yet
        self.assertEqual(mb.grid_window(mem, "grid", at(2, 15, day=16), plan, at(3, 0, day=16), counter=102.75, soc=None,
                                        capacity=60.0, efficiency=0.9), "grid")
        # 22 minutes: 4.0 kWh in - the window ends, also against its hold until 03:00
        want = mb.grid_window(mem, "grid", at(2, 22, day=16), plan, at(3, 0, day=16), counter=104.0, soc=None, capacity=60.0,
                              efficiency=0.9)
        self.assertEqual(want, "base")
        self.assertEqual(mb.settle(mem, want, at(2, 22, day=16), None, ended=True), "base")
        # the plan still reads grid (no state of charge: the need does not fall): no new window before this run ends
        self.assertEqual(mb.grid_window(mem, "grid", at(2, 40, day=16), plan, at(3, 0, day=16), counter=104.0, soc=None,
                                        capacity=60.0, efficiency=0.9), "base")

    def test_the_grid_energy_by_the_state_of_charge(self):
        plan = {"status": "planned", "quarters": {at(2, 0, day=16) + i * Q: 4.0 for i in range(4)},
                "quarter_kinds": {at(2, 0, day=16) + i * Q: "grid" for i in range(4)}}
        mem: dict = {}
        mb.grid_window(mem, "grid", at(2, 0, day=16), plan, at(3, 0, day=16), counter=None, soc=50.0, capacity=60.0, efficiency=0.9)
        # 6 % of 60 kWh / 0.9 = 4.0 kWh from the wallbox
        self.assertEqual(mb.grid_window(mem, "grid", at(2, 20, day=16), plan, at(3, 0, day=16), counter=None, soc=55.0,
                                        capacity=60.0, efficiency=0.9), "grid")
        self.assertEqual(mb.grid_window(mem, "grid", at(2, 25, day=16), plan, at(3, 0, day=16), counter=None, soc=56.0,
                                        capacity=60.0, efficiency=0.9), "base")

    def test_without_a_measurement_no_limit(self):
        # neither a counter nor a state of charge: nothing is known, the window runs as planned (H sets the current, if on)
        plan = {"status": "planned", "quarters": {at(2, 0, day=16): 4.0}, "quarter_kinds": {at(2, 0, day=16): "grid"}}
        mem: dict = {}
        for m in (0, 10, 14):
            self.assertEqual(mb.grid_window(mem, "grid", at(2, m, day=16), plan, at(2, 15, day=16), counter=None, soc=None,
                                            capacity=60.0, efficiency=0.9), "grid")

    def test_a_plan_without_energies_has_no_limit(self):
        plan = {"status": "planned", "quarter_kinds": {at(2, 0, day=16): "grid"}}
        mem: dict = {}
        for m in (0, 10):
            self.assertEqual(mb.grid_window(mem, "grid", at(2, m, day=16), plan, at(2, 15, day=16), counter=10.0 + m, soc=None,
                                            capacity=60.0, efficiency=0.9), "grid")

    def test_a_new_window_starts_afresh_and_other_states_forget(self):
        plan = {"status": "planned", "quarters": {at(2, 0, day=16): 4.0, at(4, 0, day=16): 2.0},
                "quarter_kinds": {at(2, 0, day=16): "grid", at(4, 0, day=16): "grid"}}
        mem: dict = {}
        mb.grid_window(mem, "grid", at(2, 0, day=16), plan, at(2, 15, day=16), counter=10.0, soc=None, capacity=60.0, efficiency=0.9)
        self.assertEqual(mb.grid_window(mem, "grid", at(2, 10, day=16), plan, at(2, 15, day=16), counter=11.5, soc=None,
                                        capacity=60.0, efficiency=0.9), "base")
        self.assertEqual(mb.grid_window(mem, "base", at(3, 0, day=16), plan, None, counter=11.5, soc=None, capacity=60.0,
                                        efficiency=0.9), "base")
        self.assertNotIn("mix_grid_kwh", mem)
        self.assertEqual(mb.grid_window(mem, "grid", at(4, 0, day=16), plan, at(4, 15, day=16), counter=11.5, soc=None,
                                        capacity=60.0, efficiency=0.9), "grid")
        self.assertAlmostEqual(mem["mix_grid_kwh"], 0.5)
        self.assertIn("mix_grid_kwh", mb.KEYS)

    def test_off_clears_everything(self):
        mem = {"mix_net": True, "mix_state": "net", "mix_since": "x", "mix_until": "y", "mix_switched": "z", "trip_written": {"kwh": 1}}
        self.assertEqual(mb.settle(mem, "off", NOW, None), "off")
        self.assertEqual(mem, {"trip_written": {"kwh": 1}})   # only the mixed mode's own keys


class PlanReadingTests(unittest.TestCase):
    def test_kind_until_and_next_grid(self):
        p = spring_plan()
        self.assertEqual(mb.kind_until(p, at(10, 20)), at(15, 0))
        self.assertIsNone(mb.kind_until(p, at(9, 0)))
        self.assertEqual(mb.next_grid(p, at(9, 0)), at(2, 15, day=16))
        self.assertEqual(mb.next_grid(p, at(2, 20, day=16)), at(2, 15, day=16))   # running now
        self.assertIsNone(mb.next_grid(p, at(2, 30, day=16)))
        self.assertIsNone(mb.next_grid(None, NOW))

    def test_the_spring_day(self):
        """E 3, the example as a sequence: 09:00 base, 10:15 Eco, 15:00 base, 02:15 Default, 02:30 base, 04:00 next trip."""
        p, mem, flip = spring_plan(), {}, mb.flip_at(DEP, 29.3, 11.0)
        seen = []
        t = at(9, 0)
        while t < DEP:
            from direct import quarter_kind
            state, _ = mb.wanted_mode(trip_due=True, mix_net=bool(mem.get("mix_net")), charging=False, wb_mode="Eco",
                                      mode_trip="Next Trip", now=t, flip=flip, kind=quarter_kind(p, t), status="planned")
            state = mb.settle(mem, state, t, mb.kind_until(p, t))
            if not seen or seen[-1][1] != state:
                seen.append((t.strftime("%H:%M"), state))
                mem["mix_switched"] = t.isoformat()
            t += timedelta(minutes=5)
        self.assertEqual(seen, [("09:00", "base"), ("10:15", "sun"), ("15:00", "base"), ("02:15", "grid"), ("02:30", "base"),
                                ("04:05", "net")])


class SafetyTests(unittest.TestCase):
    """E 3 "Sicherheitspruefung": a stall counts only in grid quarter hours; trip only while the wallbox is in next trip."""

    def test_stall_only_in_grid_quarters(self):
        self.assertEqual(mb.safety_view("grid", "Default", "Next Trip"), (True, False))
        self.assertEqual(mb.safety_view("sun", "Eco", "Next Trip"), (False, False))   # a cloud in the sun window is normal
        self.assertEqual(mb.safety_view(None, "Eco", "Next Trip"), (False, False))

    def test_trip_only_in_next_trip(self):
        self.assertEqual(mb.safety_view(None, "Next Trip", "Next Trip"), (False, True))
        self.assertEqual(mb.safety_view("sun", None, "Next Trip"), (False, True))     # not readable: as before


class ViewTests(unittest.TestCase):
    def test_the_attribute(self):
        mem = {"mix_state": "sun", "mix_since": at(10, 15).isoformat(), "mix_until": at(15).isoformat(),
               "mix_switched": at(10, 15).isoformat()}
        modes = {"sun": "Eco", "grid": "Default", "trip": "Next Trip"}
        v = mb.view(mem, "sun", at(10, 20), mb.flip_at(DEP, 29.3, 11.0), spring_plan(), modes)
        self.assertEqual(v["state"], "sun")
        self.assertEqual(v["since"], at(10, 15).isoformat())
        self.assertEqual(v["sun_until"], at(15).isoformat())
        self.assertEqual(v["grid_from"], at(2, 15, day=16).isoformat())
        self.assertEqual(v["dwell_until"], at(10, 25).isoformat())
        self.assertTrue(v["flip_at"].startswith("2027-04-16T04:00"))
        self.assertEqual(v["modes"], modes)
        self.assertIsNone(mb.view(mem, "sun", at(10, 26), None, spring_plan(), modes)["dwell_until"])
        net = mb.view({"mix_state": "net"}, "net", at(4, 5, day=16), None, spring_plan(), modes)
        self.assertIsNone(net["grid_from"])
        self.assertEqual(mb.view({}, "off", NOW, None, None, modes), {"state": "off"})


class KernelTests(unittest.TestCase):
    """L3 + L4 (KONZEPT_ALLE_WALLBOXEN): the same execution core for the wallboxes without next trip (mode, buttons, switch)."""

    MODE = {"variant": "mode", "mode": "select.wb", "mode_grid": "Default", "mode_sun": "Eco"}
    BTN = {"variant": "buttons", "start": "button.s", "stop": "button.t"}

    def test_the_table_mode(self):
        got = {s: mb.exec_target("mode", s, self.MODE) for s in mb.STATES}
        self.assertEqual(got, {"sun": "Eco", "grid": "Default", "net": "Default", "base": "Eco", "off": "Eco"})

    def test_the_table_start_stop_and_switch(self):
        for variant in ("buttons", "switch"):
            got = {s: mb.exec_target(variant, s, self.BTN) for s in mb.STATES}
            self.assertEqual(got, {"sun": False, "grid": True, "net": True, "base": False, "off": False}, variant)

    def test_due_by_the_need(self):
        self.assertTrue(mb.kernel_due(10.0, DEP, NOW, None))
        self.assertTrue(mb.kernel_due(10.0, DEP + timedelta(days=3), NOW, None))    # no 24 hours: that is a limit of next trip
        self.assertFalse(mb.kernel_due(0.3, DEP, NOW, spring_plan()))                # the target is reached: off, also the one way
        self.assertFalse(mb.kernel_due(10.0, NOW, NOW, None))                        # the departure is past
        self.assertFalse(mb.kernel_due(None, None, NOW, None))

    def test_due_by_the_plan_without_a_need(self):
        # no energy known (an older plan, a fill without need): the grid quarter hours of the plan still run, never fewer than V1
        self.assertTrue(mb.kernel_due(None, None, NOW, spring_plan()))
        self.assertFalse(mb.kernel_due(None, None, at(3, day=16), spring_plan()))   # the last grid quarter hour has ended
        self.assertTrue(mb.kernel_due(10.0, None, NOW, spring_plan()))              # an energy without a departure: by the plan
        old = {"windows": [{"start": at(8), "end": at(12)}]}                         # an older plan without kinds: its window
        self.assertTrue(mb.kernel_due(10.0, None, NOW, old))
        self.assertFalse(mb.kernel_due(10.0, None, at(12), old))

    def test_mode_sequence_with_the_dwell(self):
        # mode: grid 02:15-02:30, the plan reads 02:30 as grid again 4 minutes after the switch back: held (no flicker)
        mem = {}
        self.assertEqual(mb.settle(mem, "grid", at(2, 15, day=16), at(2, 30, day=16)), "grid")
        mem["mix_switched"] = at(2, 15, day=16).isoformat()
        self.assertEqual(mb.settle(mem, "base", at(2, 30, day=16), None), "base")
        mem["mix_switched"] = at(2, 30, day=16).isoformat()
        self.assertEqual(mb.settle(mem, "grid", at(2, 34, day=16), at(2, 45, day=16)), "base")
        self.assertEqual(mb.settle(mem, "grid", at(2, 41, day=16), at(2, 45, day=16)), "grid")
        # the safety net is never held back and stays (one way)
        self.assertEqual(mb.settle(mem, "net", at(2, 42, day=16), None, dep=DEP), "net")
        self.assertEqual(mb.wanted_mode(trip_due=True, mix_net=True, charging=False, wb_mode=None, mode_trip=None, now=at(2, 50, day=16),
                                        flip=None, kind="sun", status="planned"), ("net", "latched"))

    def test_without_next_trip_the_wallbox_never_decides(self):
        # wb_mode None, mode_trip None (mode, buttons): charging alone is no reason for the safety net
        self.assertEqual(mb.wanted_mode(trip_due=True, mix_net=False, charging=True, wb_mode=None, mode_trip=None, now=NOW,
                                        flip=at(3, 59, day=16), kind=None, status="planned"), ("base", "gap"))




class SunMinTests(unittest.TestCase):
    """L11 (J): "sun plus minimum current" - in sun quarter hours (trip, mode) or, without a sun mode of their own, between the
    windows (buttons, switch) the wallbox charges with the minimum current, also when the sun is gone for a moment; not where the
    forecast now is below MIN_SUN_KW, not without a current setting, never in place of grid or next trip."""

    def test_trip_and_mode_only_in_sun_quarters(self):
        for variant in ("trip", "mode"):
            self.assertTrue(mb.sun_min_on("sun_min", variant, "sun", 2.0, True))
            for state in ("base", "grid", "net", "off"):
                self.assertFalse(mb.sun_min_on("sun_min", variant, state, 2.0, True), (variant, state))

    def test_buttons_and_switch_between_the_windows(self):
        for variant in ("buttons", "switch"):
            self.assertTrue(mb.sun_min_on("sun_min", variant, "base", 2.0, True))
            self.assertTrue(mb.sun_min_on("sun_min", variant, "sun", 2.0, True))
            self.assertFalse(mb.sun_min_on("sun_min", variant, "off", 2.0, True))   # nothing to charge

    def test_not_without_sun_a_current_or_the_choice(self):
        self.assertFalse(mb.sun_min_on("sun_min", "trip", "sun", mb.MIN_SUN_KW - 0.1, True))
        self.assertFalse(mb.sun_min_on("sun_min", "trip", "sun", None, True))
        self.assertFalse(mb.sun_min_on("sun_min", "trip", "sun", 2.0, False))
        self.assertFalse(mb.sun_min_on("sun_only", "trip", "sun", 2.0, True))
        self.assertFalse(mb.sun_min_on(None, "trip", "sun", 2.0, True))

    def test_the_default_is_only_sun(self):
        self.assertEqual(mb.SUN_CHOICES, ("sun_only", "sun_min"))
        self.assertEqual(mb.SUN_DEFAULT, "sun_only")


class NetLimitTests(unittest.TestCase):
    """Review 01.12.2026, fund 3: the safety net of a wallbox without next trip (grid mode, start, on) ends once the energy for
    the departure is in - by the need, else by the wallbox counter - not only when the whole wish is charged."""

    def test_by_the_need(self):
        mem: dict = {}
        self.assertFalse(mb.net_limit(mem, "net", energy_kwh=10.0, counter=100.0, must_kwh=10.0))
        self.assertEqual((mem["mix_net_kwh"], mem["mix_net_c0"]), (10.0, 100.0))
        self.assertFalse(mb.net_limit(mem, "net", energy_kwh=8.0, counter=None, must_kwh=5.0))
        self.assertEqual(mem["mix_net_kwh"], 10.0)                       # the energy of its start
        self.assertTrue(mb.net_limit(mem, "net", energy_kwh=0.3, counter=None, must_kwh=0.3))
        self.assertTrue(mb.net_limit(mem, "net", energy_kwh=3.0, counter=None, must_kwh=3.0))   # done stays done
        self.assertIn("mix_net_done", mb.KEYS)

    def test_by_the_counter(self):
        mem: dict = {}
        mb.net_limit(mem, "net", energy_kwh=10.0, counter=100.0, must_kwh=10.0)
        self.assertFalse(mb.net_limit(mem, "net", energy_kwh=10.0, counter=109.0, must_kwh=10.0))   # the state of charge lags
        self.assertTrue(mb.net_limit(mem, "net", energy_kwh=10.0, counter=110.0, must_kwh=10.0))

    def test_other_states_forget(self):
        mem: dict = {}
        mb.net_limit(mem, "net", energy_kwh=10.0, counter=100.0, must_kwh=0.2)
        self.assertFalse(mb.net_limit(mem, "base", energy_kwh=10.0, counter=100.0, must_kwh=0.2))
        self.assertFalse(any(k in mem for k in ("mix_net_kwh", "mix_net_c0", "mix_net_done")))

    def test_nothing_known_no_limit(self):
        mem: dict = {}
        for _ in range(3):
            self.assertFalse(mb.net_limit(mem, "net", energy_kwh=None, counter=None, must_kwh=None))


class SurplusTests(unittest.TestCase):
    """Review 01.12.2026, fund 5 (rest of B1): Plugwhen put the wallbox into next trip as the base setting; when it charges there
    at noon with real sun (its surplus), that is no reason for the one way - unless the latest start is less than an hour away."""

    def test_a_charge_in_the_base_setting_with_sun(self):
        flip = at(3, 59, day=16)
        self.assertTrue(mb.trip_surplus("base", 3.0, at(12), flip))
        self.assertFalse(mb.trip_surplus("base", 0.5, at(12), flip))      # no sun: the wallbox's own start
        self.assertFalse(mb.trip_surplus("base", None, at(12), flip))
        self.assertFalse(mb.trip_surplus("sun", 3.0, at(12), flip))       # not Plugwhen's base setting
        self.assertFalse(mb.trip_surplus(None, 3.0, at(12), flip))
        self.assertFalse(mb.trip_surplus("base", 3.0, at(3, 0, day=16), flip))   # the latest start is close
        self.assertTrue(mb.trip_surplus("base", 3.0, at(12), None))

    def test_no_one_way_for_the_surplus(self):
        self.assertEqual(decide(charging=True, wb_mode="Next Trip", kind=None, surplus=True), ("base", "gap"))
        self.assertEqual(decide(charging=True, wb_mode="Next Trip", kind=None), ("net", "wallbox_trip"))
        self.assertEqual(decide(charging=True, wb_mode="Next Trip", kind="sun", surplus=True), ("sun", "sun"))


if __name__ == "__main__":
    unittest.main()
