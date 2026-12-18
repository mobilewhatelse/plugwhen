"""Coordinator: the wallbox driven by services (0.11.0, experimental; dienst.py).

A wallbox without a number entity for the current: Plugwhen calls a service for the current (with its field in A) and one each
for start and stop - or 0 A as the stop. The box here is a dummy of the service: it shows the current it was given in the
sensor *set current*, unless it refuses. Checked: the window (current before start, stop before the current back), the check by
the sensor (once more, then said, no lasting fire), the failsafe repetition, a fall-back once per intervention, the guard has
the last word, the give-back in learn and pause, 0 A as the stop, and a car without the new type stays as it was.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import time
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from coord_ladestrom_test import grid_plan  # noqa: E402
from coord_mischbetrieb_test import at, car, plugwhen, run  # noqa: E402
from custom_components.plugwhen import coordinator as co  # noqa: E402
from custom_components.plugwhen import dienst as dn  # noqa: E402

SENSOR = "sensor.wb_set_current"
CFG = {dn.V_SVC_CURRENT: "wallbox.set_current", dn.V_SVC_FIELD: "current", dn.V_SVC_START: "wallbox.enable",
       dn.V_SVC_STOP: "wallbox.disable", dn.V_SVC_SENSOR: SENSOR}


class Box:
    """The dummy of the service: set_current shows in the sensor (unless `refuse`), enable/disable are noted."""

    def __init__(self, p, states: dict) -> None:
        self.p, self.states, self.refuse, self.calls = p, states, False, []
        inner = p.hass.services.async_call

        async def call(domain, name, data, blocking=False):
            await inner(domain, name, data, blocking)
            if domain != "wallbox":
                return
            self.calls.append((name, data.get("current")) if name == "set_current" else (name, None))
            if name == "set_current" and not self.refuse:
                states[SENSOR] = str(data["current"])
        p.hass.services.async_call = call

    def take(self) -> list:
        out, self.calls = self.calls, []
        return out


def setup(cfg: dict | None = None, states: dict | None = None, on: bool = True, plan: dict | None = None, mode: str = "direct"):
    cfg = {**CFG, **(cfg or {})}
    states = {SENSOR: "16", **(states or {})}
    caps = dn.caps(cfg, cfg.get(co.V_WALLBOX_SWITCH))
    p = plugwhen(states, caps)
    p._meter_ids = lambda v, now=None: {}
    v = car(mode, plan=plan if plan is not None else grid_plan())
    v.cfg.update(cfg)
    v.current_plan = on
    p.vehicles = {v.sub_id: v}
    return p, v, Box(p, states), caps


def drive(p, v, box, start, end, step=timedelta(minutes=5), each=None):
    out, t = [], start
    while t < end:
        if each:
            each(t)
        run(p._direct_step(v, t))
        out += [(t.strftime("%H:%M"), *c) for c in box.take()]
        t += step
    return out


def ticks(p, v, caps, box, start, seconds, step=5):
    out = []
    for s in range(0, seconds, step):
        t = start + timedelta(seconds=s)
        run(p._svc_tick_car(v, caps, t))
        out += [(s, *c) for c in box.take()]
    return out


class WindowTests(unittest.TestCase):
    def test_the_window(self):
        p, v, box, _ = setup()
        seq = drive(p, v, box, at(11), at(13, 30))
        # outside the window stopped (once), at its beginning the current first, then the start; at its end the other way
        self.assertEqual(seq, [("11:00", "disable", None), ("12:00", "set_current", 10), ("12:00", "enable", None),
                               ("13:00", "disable", None), ("13:00", "set_current", 16)])
        self.assertEqual(v.amps["why"], "released")
        self.assertTrue(any("Ladestrom 16 A zurückgegeben" in x for x in p.diag))

    def test_without_the_switch_only_start_and_stop(self):
        p, v, box, _ = setup(on=False)
        self.assertEqual(drive(p, v, box, at(11), at(13, 30)),
                         [("11:00", "disable", None), ("12:00", "enable", None), ("13:00", "disable", None)])

    def test_without_a_sensor_no_current(self):
        p, v, box, _ = setup({dn.V_SVC_SENSOR: ""})
        self.assertEqual([c for c in drive(p, v, box, at(11), at(13, 30)) if c[1] == "set_current"], [])

    def test_the_range_is_kept(self):
        p, v, box, _ = setup({dn.V_SVC_MIN: 8}, plan=grid_plan({at(12): 3.0}))    # 4.3 A wanted: the minimum of the box
        self.assertIn(("12:00", "set_current", 8), drive(p, v, box, at(12), at(12, 5)))

    def test_charge_now_starts_with_the_full_current(self):
        p, v, box, _ = setup()
        v.safety = {"switched": None}
        self.assertEqual(drive(p, v, box, at(11), at(11, 5)), [("11:00", "enable", None)])
        self.assertTrue(v.safety["switched"])
        self.assertTrue(p.can_charge_now(v))


class CheckTests(unittest.TestCase):
    """The effect is checked at the sensor, not at the answer of the service."""

    def test_a_refused_current_once_more_then_said(self):
        p, v, box, caps = setup()
        drive(p, v, box, at(11), at(12))
        box.refuse = True
        drive(p, v, box, at(12), at(12, 1))                                        # 10 A sent, the sensor stays at 16
        v.charging = True                                                          # it charges, with 16 A
        seq = ticks(p, v, caps, box, at(12), 120)
        self.assertEqual(seq, [(30, "set_current", 10)])                           # once more, nothing after that
        self.assertEqual(sum("nicht angenommen" in x for x in p.diag), 1)
        notes = [c for c in p.hass.services.calls if c[0] == "persistent_notification"]
        self.assertEqual(len(notes), 1)
        drive(p, v, box, at(12, 5), at(12, 30))                                    # the rules keep their hands off
        self.assertEqual(box.take(), [])

    def test_a_stop_not_taken(self):
        p, v, box, caps = setup()
        drive(p, v, box, at(11), at(13, 5))
        v.charging = True                                                          # still charging after the stop at 13:00
        seq = ticks(p, v, caps, box, at(13), 150)
        self.assertEqual([c for c in seq if c[1] == "disable"], [(60, "disable", None)])
        self.assertEqual(sum("nicht angenommen" in x for x in p.diag), 1)

    def test_a_start_not_taken_with_the_guard_is_only_said(self):
        p, v, box, caps = setup()
        p.entry.options[co.O_WAECHTER] = "guard"
        drive(p, v, box, at(11), at(12, 5))
        seq = ticks(p, v, caps, box, at(12), 200)                                  # plugged in, not charging
        self.assertEqual([c for c in seq if c[1] == "enable"], [])
        self.assertEqual(sum("nicht angenommen" in x for x in p.diag), 1)


class FailsafeTests(unittest.TestCase):
    def test_repeated_while_held_and_not_after_the_give_back(self):
        p, v, box, caps = setup({dn.V_SVC_REPEAT: 15})
        drive(p, v, box, at(11), at(12, 5))
        seq = ticks(p, v, caps, box, at(12) + timedelta(seconds=5), 60)
        self.assertEqual([c[1:] for c in seq], [("set_current", 10)] * 4)
        drive(p, v, box, at(13), at(13, 5))                                        # given back
        self.assertEqual(ticks(p, v, caps, box, at(13), 60), [])

    def test_no_repetition_without_failsafe(self):
        p, v, box, caps = setup()
        drive(p, v, box, at(11), at(12, 5))
        v.charging = True
        self.assertEqual(ticks(p, v, caps, box, at(12, 1), 120), [])

    def test_a_fall_back_once_per_intervention(self):
        p, v, box, caps = setup({dn.V_SVC_REPEAT: 15, dn.V_SVC_FALLBACK: 6})
        drive(p, v, box, at(11), at(12, 5))
        v.charging = True
        p.states[SENSOR] = "6"                                                     # the box fell back
        self.assertEqual(ticks(p, v, caps, box, at(12, 2), 5), [(0, "set_current", 10)])
        drive(p, v, box, at(12, 5), at(12, 6))                                     # the rules do not take it for a change
        self.assertNotIn("foreign", str(p._direct["sub"].get("amps")))
        p.states[SENSOR] = "6"                                                     # the second time: someone else
        self.assertEqual(ticks(p, v, caps, box, at(12, 7), 30), [])
        drive(p, v, box, at(12, 10), at(12, 55))
        self.assertEqual(box.take(), [])
        self.assertEqual(p.states[SENSOR], "6")

    def test_with_the_guard_a_lower_value_stays(self):
        p, v, box, caps = setup({dn.V_SVC_REPEAT: 15, dn.V_SVC_FALLBACK: 6})
        p.entry.options[co.O_WAECHTER] = "guard"
        drive(p, v, box, at(11), at(12, 5))
        p.states[SENSOR] = "6"                                                     # the guard throttles
        self.assertEqual(ticks(p, v, caps, box, at(12, 2), 60), [])                # no resend, no repetition
        seq = drive(p, v, box, at(12, 5), at(13, 5))
        self.assertEqual([c for c in seq if c[1] == "set_current"], [])            # never lifted, nothing given back over it


class GiveBackTests(unittest.TestCase):
    def test_learn_gives_back_the_current(self):
        p, v, box, _ = setup()
        drive(p, v, box, at(11), at(12, 5))
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(12, 10), at(12, 15)), [("12:10", "set_current", 16)])

    def test_a_pause_outside_the_window_allows_charging_again(self):
        p, v, box, _ = setup()
        drive(p, v, box, at(11), at(11, 5))                                        # stopped by Plugwhen
        run(p._direct_step(v, at(11, 10), hold=True))
        self.assertEqual(box.take(), [("enable", None)])
        run(p._direct_step(v, at(11, 15), hold=True))
        self.assertEqual(box.take(), [])

    def test_nothing_of_plugwhen_nothing_back(self):
        p, v, box, _ = setup(mode="learn")
        self.assertEqual(drive(p, v, box, at(11), at(13)), [])


class ZeroTests(unittest.TestCase):
    """Neither a start nor a stop service: 0 A stops, the current starts; held (and repeated) both."""

    def test_the_window_with_zero(self):
        p, v, box, caps = setup({dn.V_SVC_START: "", dn.V_SVC_STOP: "", dn.V_SVC_REPEAT: 15})
        seq = drive(p, v, box, at(11), at(13, 30))
        self.assertEqual(seq, [("11:00", "set_current", 0), ("12:00", "set_current", 10), ("13:00", "set_current", 0)])
        self.assertEqual(ticks(p, v, caps, box, at(13) + timedelta(seconds=10), 10), [(5, "set_current", 0)])   # held
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(13, 30), at(13, 35)), [("13:30", "set_current", 16)])   # the value before

    def test_zero_without_the_switch_starts_with_the_maximum(self):
        p, v, box, _ = setup({dn.V_SVC_START: "", dn.V_SVC_STOP: ""}, on=False)
        self.assertIn(("12:00", "set_current", 16), drive(p, v, box, at(11), at(12, 5)))

    def test_a_fall_back_while_stopped_is_lowered_again_also_with_the_guard(self):
        p, v, box, caps = setup({dn.V_SVC_START: "", dn.V_SVC_STOP: "", dn.V_SVC_REPEAT: 15, dn.V_SVC_FALLBACK: 6})
        p.entry.options[co.O_WAECHTER] = "guard"
        drive(p, v, box, at(11), at(11, 5))
        p.states[SENSOR] = "6"
        self.assertEqual(ticks(p, v, caps, box, at(11, 2), 5), [(0, "set_current", 0)])


ZERO = {dn.V_SVC_START: "", dn.V_SVC_STOP: ""}


class ReviewFixTests(unittest.TestCase):
    """Review of the end state (14.12.2026): M1 (charge now with 0 A as the stop: the full current), M2 (no guessed
    give-back), M3 (main run and tick never send at once), K1 (one warning per series of errors), K2 (0 A held again after a
    short loss of the sensor), K5 (the safety check only counts a real switch)."""

    def test_m1_safety_check_starts_a_stopped_box_with_the_full_current(self):
        p, v, box, _ = setup(ZERO, plan=grid_plan({at(12): 4.0}))
        v.safety = {"switched": None}
        self.assertEqual(drive(p, v, box, at(12), at(12, 5)), [("12:00", "set_current", 16)])
        self.assertTrue(v.safety["switched"])

    def test_m1_charge_now_starts_with_the_full_current(self):
        p, v, box, _ = setup(ZERO, plan=grid_plan({at(12): 4.0}))
        v.boost = at(12)
        self.assertEqual(drive(p, v, box, at(12), at(12, 5)), [("12:00", "set_current", 16)])

    def test_m1_charge_now_raises_the_planned_current_at_once(self):
        p, v, box, _ = setup(ZERO, plan=grid_plan({at(12): 4.0}))
        self.assertEqual(drive(p, v, box, at(12), at(12, 1)), [("12:00", "set_current", 6)])   # the plan: 6 A
        v.safety = {"switched": None}
        self.assertEqual(drive(p, v, box, at(12, 1), at(12, 2)), [("12:01", "set_current", 16)])   # no wait of MIN_GAP
        self.assertTrue(v.safety["switched"])
        self.assertEqual(drive(p, v, box, at(12, 2), at(12, 3)), [])                        # held, nothing twice
        self.assertTrue(v.safety["switched"])

    def test_m2_w1_value_before_zero_gives_back_the_maximum(self):
        # review round 3, W1: the box stands at Plugwhen's 0 A - it must never stay there; a value before is unknown (a box
        # that shows 0 A without a car): the maximum of the range set for the car, as the guard does without a sensor
        p, v, box, _ = setup(ZERO, states={SENSOR: "0"})
        drive(p, v, box, at(11), at(11, 5))                                        # stopped outside the window
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(11, 10), at(11, 20)), [("11:10", "set_current", 16)])
        self.assertTrue(any("Höchststrom" in x for x in p.diag))

    def test_m2_w1_without_a_sensor_gives_back_the_maximum(self):
        p, v, box, _ = setup({**ZERO, dn.V_SVC_SENSOR: ""})
        self.assertEqual(drive(p, v, box, at(11), at(11, 5)), [("11:00", "set_current", 0)])
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(11, 10), at(11, 20)), [("11:10", "set_current", 16)])
        self.assertEqual(p._svc_link(v).held, None)                                # 0 A no longer held either

    def test_w1_without_a_sensor_a_pause_lets_the_box_charge(self):
        p, v, box, _ = setup({**ZERO, dn.V_SVC_SENSOR: ""})
        drive(p, v, box, at(11), at(11, 5))                                        # 0 A, stopped by Plugwhen
        run(p._direct_step(v, at(11, 10), hold=True))                              # a pause for guests
        self.assertEqual(box.take(), [("set_current", 16)])

    def test_w1_a_failing_give_back_is_told_once_and_tried_again(self):
        p, v, box, _ = setup({**ZERO, dn.V_SVC_SENSOR: ""})
        drive(p, v, box, at(11), at(11, 5))
        inner = ReviewFixTests.broken(p)
        v.mode = "learn"
        drive(p, v, box, at(11, 10), at(11, 40))                                   # six runs, the box does not answer
        notes = [c for c in p.hass.services.calls if c[0] == "persistent_notification"]
        self.assertEqual(len(notes), 1)                                            # told once: the box may stay at 0 A
        p.hass.services.async_call = inner
        self.assertEqual(drive(p, v, box, at(11, 40), at(11, 45)), [("11:40", "set_current", 16)])
        # review round 4, K1: given back after all - the notification is closed
        closed = [c for c in p.hass.services.calls if c[:2] == ("persistent_notification", "dismiss")]
        self.assertEqual([c[2]["notification_id"] for c in closed], [f"plugwhen_service_back_{v.sub_id}"])

    def test_k1_a_give_back_at_once_closes_nothing(self):
        p, v, box, _ = setup({**ZERO, dn.V_SVC_SENSOR: ""})
        drive(p, v, box, at(11), at(11, 5))
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(11, 10), at(11, 15)), [("11:10", "set_current", 16)])
        self.assertEqual([c for c in p.hass.services.calls if c[0] == "persistent_notification"], [])

    def test_w1_someone_elses_value_stays(self):
        p, v, box, _ = setup({**ZERO, dn.V_SVC_SENSOR: SENSOR}, states={SENSOR: "0"})
        drive(p, v, box, at(11), at(11, 5))
        p.states[SENSOR] = "8"                                                     # set by hand meanwhile
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(11, 10), at(11, 20)), [])

    def test_m3_the_main_run_waits_for_a_hanging_tick(self):
        p, v, box, caps = setup({dn.V_SVC_REPEAT: 15})
        drive(p, v, box, at(11), at(12, 5))                                        # 10 A held since 12:00
        v.charging = True
        ticks(p, v, caps, box, at(12, 2), 10)
        box.take()
        v.charge_plan = grid_plan({at(12): 11.0})                                  # a new plan: more current
        inner = p.hass.services.async_call

        async def scenario():
            gate, hung = asyncio.Event(), []

            async def slow(domain, name, data, blocking=False):
                if domain == "wallbox" and not hung:                               # the tick's repetition hangs
                    hung.append(name)
                    await gate.wait()
                await inner(domain, name, data, blocking)
            p.hass.services.async_call = slow
            with mock.patch.object(co.dt_util, "now", lambda: at(12, 10)):
                first = asyncio.ensure_future(p._svc_tick())
                await asyncio.sleep(0)
                main = asyncio.ensure_future(p._direct_step(v, at(12, 10)))
                for _ in range(20):
                    await asyncio.sleep(0)
                gate.set()
                await first
                await main
            p.hass.services.async_call = inner
        run(scenario())
        held = p._svc_link(v).held
        self.assertNotEqual(held, 10)
        self.assertEqual(float(p.states[SENSOR]), held)                            # the box ends with the last plan value
        self.assertEqual([c for c in box.take() if c[0] == "set_current"][-1], ("set_current", held))
        ticks(p, v, caps, box, at(12, 11), 60)
        self.assertFalse(any("von außen" in x for x in p.diag))                    # no false change from outside
        self.assertEqual(p._svc_link(v).held, held)

    @staticmethod
    def broken(p):
        inner = p.hass.services.async_call

        async def call(domain, name, data, blocking=False):
            if domain == "wallbox":
                raise RuntimeError("box offline")
            await inner(domain, name, data, blocking)
        p.hass.services.async_call = call
        return inner

    def test_k1_a_failing_start_in_learn_warns_once(self):
        p, v, box, _ = setup()
        drive(p, v, box, at(11), at(11, 5))                                        # stopped by Plugwhen
        inner = self.broken(p)
        v.mode = "learn"
        with mock.patch.object(co._LOGGER, "warning") as warn:
            drive(p, v, box, at(11, 10), at(11, 40))                               # six runs, the start fails every time
        self.assertLessEqual(warn.call_count, 1)
        p.hass.services.async_call = inner
        self.assertEqual(drive(p, v, box, at(11, 40), at(11, 45)), [("11:40", "enable", None)])   # tried again, quietly

    def test_k1_an_offline_box_gets_no_start_in_learn(self):
        p, v, box, _ = setup()
        drive(p, v, box, at(11), at(11, 5))
        p.states[SENSOR] = "unavailable"
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(11, 10), at(11, 40)), [])            # not sent blind
        p.states[SENSOR] = "16"
        self.assertEqual(drive(p, v, box, at(11, 40), at(11, 45)), [("11:40", "enable", None)])

    def test_k1_charge_now_with_a_failing_service_warns_once(self):
        p, v, box, _ = setup()
        drive(p, v, box, at(11), at(11, 5))
        self.broken(p)
        v.safety = {"switched": None}
        with mock.patch.object(co._LOGGER, "warning") as warn:
            drive(p, v, box, at(11, 10), at(11, 40))
        self.assertLessEqual(warn.call_count, 1)
        self.assertFalse(v.safety["switched"])
        self.assertFalse(v.safety["unreachable"])   # reachable, but the service failed: "could not switch" as before

    def test_k1_charge_now_with_an_offline_box_sends_nothing(self):
        p, v, box, _ = setup()
        drive(p, v, box, at(11), at(11, 5))
        p.states[SENSOR] = "unavailable"
        v.safety = {"switched": None}
        self.assertEqual(drive(p, v, box, at(11, 10), at(11, 20)), [])
        self.assertFalse(v.safety["switched"])
        self.assertTrue(v.safety["unreachable"])   # field 17.12.2026: the message then says "wallbox not reachable"

    def test_k2_zero_is_held_again_after_a_short_loss_of_the_sensor(self):
        p, v, box, caps = setup({**ZERO, dn.V_SVC_REPEAT: 15})
        drive(p, v, box, at(11), at(11, 5))                                        # 0 A held
        p.states[SENSOR] = "unavailable"
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(11, 10), at(11, 15)), [])            # W3: nothing blind, 0 A let go
        v.mode = "direct"                                                          # back before the sensor returns
        self.assertEqual(drive(p, v, box, at(11, 15), at(11, 20)), [("11:15", "set_current", 0)])
        self.assertEqual(p._svc_link(v).held, 0)
        self.assertEqual(ticks(p, v, caps, box, at(11, 15) + timedelta(seconds=40), 5), [(0, "set_current", 0)])   # repeated
        self.assertEqual(drive(p, v, box, at(11, 20), at(11, 30)), [])            # and not sent in every run

    def test_k5_the_safety_check_does_not_count_a_switch_that_was_not_sent(self):
        p, v, box, caps = setup(ZERO)
        drive(p, v, box, at(11), at(12, 5))                                        # 10 A from 12:00
        v.charging = True
        p.states[SENSOR] = "8"                                                     # lowered by hand: someone else's value
        ticks(p, v, caps, box, at(12, 2), 40)
        self.assertTrue(any("von außen" in x for x in p.diag))
        v.safety = {"switched": None}
        self.assertEqual(drive(p, v, box, at(12, 10), at(12, 15)), [])            # never raised over it
        self.assertFalse(v.safety["switched"])

    def test_k5_a_started_box_counts_without_a_new_command(self):
        p, v, box, _ = setup()
        drive(p, v, box, at(12), at(12, 5))                                        # started by the plan (enable)
        v.safety = {"switched": None}
        self.assertEqual(drive(p, v, box, at(12, 5), at(12, 10)), [("12:05", "set_current", 16)])   # only the full current
        self.assertTrue(v.safety["switched"])


class GuardRound2Tests(unittest.TestCase):
    """Review round 2 (14.12.2026): with the guard linked Plugwhen never repeats a current over its throttle - C1 (0 A as the
    stop, no sensor: the start is not held) and C2 (a lower value inside the wait of 30 s is not overwritten)."""

    NOSENSOR = {**ZERO, dn.V_SVC_SENSOR: "", dn.V_SVC_REPEAT: 30}

    def test_c1_no_sensor_the_start_is_not_repeated_over_the_guard(self):
        p, v, box, caps = setup(self.NOSENSOR, on=False)
        p.entry.options[co.O_WAECHTER] = "guard"
        self.assertIn(("12:00", "set_current", 16), drive(p, v, box, at(11), at(12, 1)))
        self.assertEqual(ticks(p, v, caps, box, at(12) + timedelta(seconds=5), 90), [])   # the guard throttles meanwhile
        self.assertEqual(drive(p, v, box, at(12, 5), at(12, 30)), [])             # nor in the next runs

    def test_c1_no_sensor_zero_is_still_held(self):
        p, v, box, caps = setup(self.NOSENSOR, on=False)
        p.entry.options[co.O_WAECHTER] = "guard"
        drive(p, v, box, at(11), at(11, 1))
        self.assertEqual(ticks(p, v, caps, box, at(11) + timedelta(seconds=5), 30), [(25, "set_current", 0)])

    def test_c1_charge_now_still_raises_to_the_maximum(self):
        p, v, box, _ = setup(self.NOSENSOR)
        p.entry.options[co.O_WAECHTER] = "guard"
        self.assertEqual(drive(p, v, box, at(12), at(12, 1)), [("12:00", "set_current", 10)])
        v.safety = {"switched": None}
        self.assertEqual(drive(p, v, box, at(12, 1), at(12, 2)), [("12:01", "set_current", 16)])
        self.assertTrue(v.safety["switched"])
        self.assertEqual(drive(p, v, box, at(12, 2), at(12, 3)), [])

    def test_c1_without_the_guard_the_start_is_repeated_as_before(self):
        p, v, box, caps = setup(self.NOSENSOR, on=False)
        self.assertIn(("12:00", "set_current", 16), drive(p, v, box, at(11), at(12, 1)))
        self.assertEqual(ticks(p, v, caps, box, at(12) + timedelta(seconds=5), 30), [(25, "set_current", 16)])

    def test_w1_1_letting_go_after_a_start_never_raises_over_the_guard(self):
        # review round 4, W1-1: started with 10 A, the guard may throttle to 6 A unseen (no sensor): learn sends nothing
        p, v, box, _ = setup(self.NOSENSOR)
        p.entry.options[co.O_WAECHTER] = "guard"
        p._guard_holds_box = lambda caps, now: True
        self.assertIn(("12:00", "set_current", 10), drive(p, v, box, at(11), at(12, 1)))
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(12, 10), at(12, 20)), [])

    def test_w1_1_letting_go_from_plugwhens_zero_still_gives_back(self):
        p, v, box, _ = setup(self.NOSENSOR)
        p.entry.options[co.O_WAECHTER] = "guard"
        drive(p, v, box, at(11), at(11, 1))                                        # 0 A, Plugwhen's stop
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(11, 10), at(11, 20)), [("11:10", "set_current", 16)])   # W1 stays solved

    def w2(self, holds):
        p, v, box, caps = setup({**self.NOSENSOR, dn.V_SVC_REPEAT: 15}, on=False)
        p.entry.options[co.O_WAECHTER] = "guard"
        p._guard_holds_box = lambda caps, now: holds
        self.assertIn(("12:00", "set_current", 16), drive(p, v, box, at(11), at(12, 1)))
        return p, ticks(p, v, caps, box, at(12) + timedelta(seconds=5), 60)

    def test_w2_the_start_is_repeated_while_the_guard_does_not_hold_the_box(self):
        # review round 3, W2: else the box's failsafe falls back to its fallback current after its time
        _, seq = self.w2(False)
        self.assertGreaterEqual(len(seq), 3)
        self.assertTrue(all(c[1:] == ("set_current", 16) for c in seq))

    def test_w2_no_repetition_while_the_guard_holds_the_box(self):
        _, seq = self.w2(True)                                                      # C1 stays: the guard feeds the failsafe
        self.assertEqual(seq, [])

    def test_w2_guard_state_unknown_no_repetition_but_told_once(self):
        p, v, box, caps = setup({**self.NOSENSOR, dn.V_SVC_REPEAT: 15}, on=False)
        p.entry.options[co.O_WAECHTER] = "guard"
        p._guard_holds_box = lambda caps, now: None
        drive(p, v, box, at(11), at(12, 1))
        self.assertEqual(ticks(p, v, caps, box, at(12) + timedelta(seconds=5), 420), [])
        notes = [c for c in p.hass.services.calls if c[0] == "persistent_notification" and c[1] == "create"]
        self.assertEqual(len(notes), 1)                                            # round 4, W2-2: only after about 5 min

    def note_calls(self, p, kind):
        return [c for c in p.hass.services.calls if c[0] == "persistent_notification" and c[1] == kind]

    def test_w2_2_no_false_hint_at_the_start_of_home_assistant(self):
        # review round 4, W2-2: the guard's status entity is not there yet at the start, a minute later it is
        p, v, box, caps = setup({**self.NOSENSOR, dn.V_SVC_REPEAT: 15}, on=False)
        p.entry.options[co.O_WAECHTER] = "guard"
        state = {"holds": None}
        p._guard_holds_box = lambda caps, now: state["holds"]
        drive(p, v, box, at(11), at(12, 1))
        self.assertEqual(ticks(p, v, caps, box, at(12) + timedelta(seconds=5), 60), [])
        state["holds"] = False
        seq = ticks(p, v, caps, box, at(12) + timedelta(seconds=65), 60)
        self.assertTrue(seq and all(c[1:] == ("set_current", 16) for c in seq))
        self.assertEqual(self.note_calls(p, "create"), [])

    def test_w2_2_the_hint_is_closed_when_the_guard_is_readable_again(self):
        p, v, box, caps = setup({**self.NOSENSOR, dn.V_SVC_REPEAT: 15}, on=False)
        p.entry.options[co.O_WAECHTER] = "guard"
        state = {"holds": None}
        p._guard_holds_box = lambda caps, now: state["holds"]
        drive(p, v, box, at(11), at(12, 1))
        ticks(p, v, caps, box, at(12) + timedelta(seconds=5), 420)
        self.assertEqual(len(self.note_calls(p, "create")), 1)
        state["holds"] = True
        ticks(p, v, caps, box, at(12) + timedelta(seconds=425), 60)
        closed = self.note_calls(p, "dismiss")
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0][2]["notification_id"], f"plugwhen_service_hint_{v.sub_id}")

    def w2_view(self, view):
        p, v, box, caps = setup({**self.NOSENSOR, dn.V_SVC_REPEAT: 15}, on=False)
        p.entry.options[co.O_WAECHTER] = "guard"
        p._guard_view = lambda now: {"linked": True, "paused": False, **view}
        guard = SimpleNamespace(subentries={"d": SimpleNamespace(data={"name": "Box", "service_current": "wallbox.set_current"})})
        p.hass.config_entries = SimpleNamespace(async_get_entry=lambda eid: guard if eid == "guard" else None)
        self.assertIn(("12:00", "set_current", 16), drive(p, v, box, at(11), at(12, 1)))
        return ticks(p, v, caps, box, at(12) + timedelta(seconds=5), 60)

    def test_w2_1_an_observing_guard_does_not_hold_the_box(self):
        # review round 4, W2-1: interventions also lists what it only would do; it never throttles in observe
        seq = self.w2_view({"mode": "observe", "status": "would_intervene", "interventions": ["Box"]})
        self.assertTrue(seq and all(c[1:] == ("set_current", 16) for c in seq))

    def test_w2_1_a_paused_or_locked_guard_does_not_hold_the_box(self):
        for view in ({"mode": "active", "paused": True, "interventions": ["Box"]},
                     {"mode": "locked", "status": "locked", "interventions": ["Box"]}):
            seq = self.w2_view(view)
            self.assertTrue(seq and all(c[1:] == ("set_current", 16) for c in seq), view)

    def test_w2_1_an_active_guard_still_holds_the_box(self):
        self.assertEqual(self.w2_view({"mode": "active", "status": "intervening", "interventions": ["Box"]}), [])

    def test_c2_a_throttle_inside_the_wait_is_not_overwritten(self):
        p, v, box, caps = setup({dn.V_SVC_REPEAT: 15})
        p.entry.options[co.O_WAECHTER] = "guard"
        drive(p, v, box, at(12), at(12, 1))                                        # 10 A held from 12:00:00
        box.take()
        p.states[SENSOR] = "8"                                                     # the guard throttles at +12 s
        self.assertEqual(ticks(p, v, caps, box, at(12) + timedelta(seconds=12), 15), [])   # no repetition at +15 s
        self.assertEqual(ticks(p, v, caps, box, at(12) + timedelta(seconds=27), 60), [])   # and after the wait: its value

    def test_c2_without_the_guard_the_repetition_stays(self):
        p, v, box, caps = setup({dn.V_SVC_REPEAT: 15})
        drive(p, v, box, at(12), at(12, 1))
        box.take()
        self.assertEqual(ticks(p, v, caps, box, at(12) + timedelta(seconds=12), 10), [(5, "set_current", 10)])


class SwitchStopTests(unittest.TestCase):
    def test_the_wallbox_switch_starts_and_stops(self):
        sw = "input_boolean.wb_laden"
        p, v, box, _ = setup({dn.V_SVC_START: "", dn.V_SVC_STOP: "", co.V_WALLBOX_SWITCH: sw}, states={sw: "off"})
        seq = drive(p, v, box, at(11), at(13, 30))
        self.assertEqual(seq, [("12:00", "set_current", 10), ("13:00", "set_current", 16)])
        self.assertEqual([x for e, x in p.written if e == sw], ["on", "off"])


class FormTests(unittest.TestCase):
    """The set-up: the fields of the type in the car form, checked; an old car without them is unchanged."""

    BASE = {co.V_ODOMETER: "sensor.km", co.V_SOC: "sensor.soc", co.V_CHARGE_MIN: 1.4, co.V_CHARGE_MAX: 11}

    def test_fields_in_the_form(self):
        from custom_components.plugwhen import config_flow as cf
        keys = [str(k) for k in cf._vehicle_fields({})]
        for key in dn.FIELDS:
            self.assertIn(key, keys)
        self.assertLess(keys.index(co.V_WALLBOX_CURRENT), keys.index(dn.V_SVC_CURRENT))   # next to the other wallbox fields
        self.assertEqual(cf._vehicle_fields({dn.V_SVC_MAX: 32}) and
                         [k.description["suggested_value"] for k in cf._vehicle_fields({dn.V_SVC_MAX: 32}) if str(k) == dn.V_SVC_MAX],
                         [32])

    def test_checked(self):
        from custom_components.plugwhen import config_flow as cf
        hass = type("H", (), {"states": type("S", (), {"get": lambda self, e: None})()})()
        self.assertEqual(cf.vehicle_errors(hass, {**self.BASE, **CFG}), {})
        self.assertEqual(cf.vehicle_errors(hass, {**self.BASE, dn.V_SVC_CURRENT: "Set current"}),
                         {dn.V_SVC_CURRENT: "service_format"})
        self.assertEqual(cf.vehicle_errors(hass, {**self.BASE, **CFG, dn.V_SVC_STOP: ""}), {dn.V_SVC_STOP: "service_pair"})
        self.assertEqual(cf.vehicle_errors(hass, {**self.BASE, **CFG, dn.V_SVC_MIN: 20}), {dn.V_SVC_MIN: "amps_min_above_max"})
        for key in (dn.V_SVC_CURRENT, dn.V_SVC_START, dn.V_SVC_STOP):   # review W1 (0.11.0 end state)
            self.assertEqual(cf.vehicle_errors(hass, {**self.BASE, **CFG, key: "homeassistant.restart"}), {key: "service_blocked"})

    def test_an_old_car_is_unchanged(self):
        from custom_components.plugwhen import config_flow as cf
        hass = type("H", (), {"states": type("S", (), {"get": lambda self, e: None})()})()
        old = dict(self.BASE)
        self.assertEqual(cf.vehicle_errors(hass, old), {})
        self.assertEqual(old, self.BASE)                                           # nothing added, nothing rewritten
        self.assertFalse(dn.configured(old))


class ReviewEndTests(unittest.TestCase):
    """Review of the 0.11.0 end state: B2 (saved only on a change), W1 (blocked services), W2 (time limit, no overlapping
    ticks), W3 (0 A as the stop: no blind give-back while the sensor is gone)."""

    def test_b2_ticks_without_a_change_save_nothing(self):
        p, v, box, caps = setup({dn.V_SVC_REPEAT: 15})
        drive(p, v, box, at(11), at(12, 5))
        v.charging = True
        ticks(p, v, caps, box, at(12, 2), 10)                                      # the checks are done (a change: saved)
        saves = []
        p._evcc_store = SimpleNamespace(async_delay_save=lambda *a, **k: saves.append(a))
        seq = ticks(p, v, caps, box, at(12, 3), 50)                                # ten ticks, the failsafe repetition among them
        self.assertTrue(seq)
        self.assertEqual(saves, [])
        p.states[SENSOR] = "8"                                                     # by hand: a real change, saved
        ticks(p, v, caps, box, at(12, 4), 5)
        self.assertEqual(len(saves), 1)

    def test_w1_a_blocked_service_is_never_called(self):
        bad = {dn.V_SVC_CURRENT: "homeassistant.restart", dn.V_SVC_START: "homeassistant.reload_all",
               dn.V_SVC_STOP: "recorder.purge", dn.V_SVC_REPEAT: 15}
        p, v, box, caps = setup(bad)
        drive(p, v, box, at(11), at(13, 30))
        ticks(p, v, caps, box, at(12), 60)
        self.assertEqual([c for c in p.hass.services.calls if c[0] in ("homeassistant", "recorder")], [])
        self.assertFalse(dn.configured(v.cfg))

    def test_w2_a_hanging_service_counts_as_failed(self):
        p, v, box, caps = setup()

        async def hang(domain, name, data, blocking=False):
            await asyncio.sleep(10)
        p.hass.services.async_call = hang
        t0 = time.monotonic()
        with mock.patch.object(dn, "CALL_TIMEOUT_S", 0.05):
            run(p._direct_step(v, at(11)))
        self.assertLess(time.monotonic() - t0, 5)
        self.assertTrue(any(": Fehler" in x for x in p.diag))

    def test_w2_ticks_do_not_overlap(self):
        p, v, box, caps = setup({dn.V_SVC_REPEAT: 15})
        drive(p, v, box, at(11), at(12, 5))
        v.charging = True
        ticks(p, v, caps, box, at(12, 2), 10)
        names = []

        async def scenario():
            gate = asyncio.Event()

            async def slow(domain, name, data, blocking=False):
                names.append(name)
                await gate.wait()
            p.hass.services.async_call = slow
            with mock.patch.object(co.dt_util, "now", lambda: at(12, 10)):
                first = asyncio.ensure_future(p._svc_tick())
                await asyncio.sleep(0)                                             # the first tick waits for the box
                await p._svc_tick()                                                # skipped, never a second send
                gate.set()
                await first
        run(scenario())
        self.assertEqual(names, ["set_current"])

    def test_w3_zero_stop_waits_for_the_sensor(self):
        p, v, box, caps = setup({dn.V_SVC_START: "", dn.V_SVC_STOP: "", dn.V_SVC_REPEAT: 15})
        drive(p, v, box, at(11), at(11, 5))                                        # 0 A, the value before was 16
        p.states[SENSOR] = "unavailable"
        v.mode = "learn"
        self.assertEqual(drive(p, v, box, at(11, 10), at(11, 15)), [])            # nothing sent blind
        self.assertEqual(ticks(p, v, caps, box, at(11, 16), 30), [])               # and 0 A is no longer repeated
        p.states[SENSOR] = "0"                                                     # back, still Plugwhen's value
        self.assertEqual(drive(p, v, box, at(11, 20), at(11, 25)), [("11:20", "set_current", 16)])

    def test_w3_the_guard_throttled_meanwhile_stays(self):
        p, v, box, caps = setup({dn.V_SVC_START: "", dn.V_SVC_STOP: ""})
        drive(p, v, box, at(11), at(11, 5))
        p.states[SENSOR] = "unavailable"
        v.mode = "learn"
        drive(p, v, box, at(11, 10), at(11, 15))
        p.states[SENSOR] = "6"                                                     # someone else's value: left as it is
        self.assertEqual(drive(p, v, box, at(11, 20), at(11, 30)), [])


class OldCarTests(unittest.TestCase):
    def test_a_car_without_the_new_fields_is_detected_as_before(self):
        p = co.Plugwhen.__new__(co.Plugwhen)
        v = car()
        v.cfg[co.V_WALLBOX_SWITCH] = "input_boolean.wb_laden"
        import homeassistant.helpers.entity_registry as er
        orig = er.async_get
        er.async_get = lambda hass: type("R", (), {"async_get": lambda self, e: None})()
        try:
            p.hass = type("H", (), {"states": type("S", (), {"get": lambda self, e: None})()})()
            p._guard_currents = lambda: set()
            p.wallbox_now = lambda v: None
            caps = p.wallbox_control(v)
        finally:
            er.async_get = orig
        self.assertEqual(caps["variant"], "switch")
        self.assertNotIn("service_current", caps)
        self.assertEqual(dn.config_errors(dict(v.cfg)), {})


if __name__ == "__main__":
    unittest.main()
