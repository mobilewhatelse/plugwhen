"""Wallbox driven by services (0.11.0, experimental): the pure rules of dienst.py - the set-up, the service call with its
parameter, the limits, the check by the sensor (not by the answer of the service), the failsafe repetition and the give-back.

The design follows the guard's wallbox driven by services (viertelstunden-waechter 0.16.2, wallbox_dienst.py): a failsafe
fall-back is taken once per intervention, the effect is checked at the sensor, only what Plugwhen set is given back.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import dienst as dn  # noqa: E402

CFG = {dn.V_SVC_CURRENT: "wallbox.set_current", dn.V_SVC_FIELD: "current", dn.V_SVC_START: "wallbox.enable",
       dn.V_SVC_STOP: "wallbox.disable", dn.V_SVC_SENSOR: "sensor.wb_set_current"}


class SetupTests(unittest.TestCase):
    def test_configured_only_with_a_current_service(self):
        self.assertTrue(dn.configured(CFG))
        self.assertFalse(dn.configured({}))
        self.assertFalse(dn.configured({dn.V_SVC_CURRENT: "  "}))
        self.assertFalse(dn.configured({dn.V_SVC_CURRENT: "not a service"}))

    def test_errors(self):
        self.assertEqual(dn.config_errors({}), {})                                 # an old car: nothing to check
        self.assertEqual(dn.config_errors(CFG), {})
        self.assertEqual(dn.config_errors({dn.V_SVC_CURRENT: "Set Current"}), {dn.V_SVC_CURRENT: "service_format"})
        self.assertEqual(dn.config_errors({**CFG, dn.V_SVC_FIELD: "cur rent"}), {dn.V_SVC_FIELD: "field_format"})
        self.assertEqual(dn.config_errors({**CFG, dn.V_SVC_START: "x"}), {dn.V_SVC_START: "service_format"})
        # start and stop come together, or neither (then 0 A stops)
        self.assertEqual(dn.config_errors({**CFG, dn.V_SVC_STOP: ""}), {dn.V_SVC_STOP: "service_pair"})
        self.assertEqual(dn.config_errors({**CFG, dn.V_SVC_MIN: 16, dn.V_SVC_MAX: 10}), {dn.V_SVC_MIN: "amps_min_above_max"})
        # fields of the service type without the service for the current: said, not silently ignored
        self.assertEqual(dn.config_errors({dn.V_SVC_START: "wallbox.enable", dn.V_SVC_STOP: "wallbox.disable"}),
                         {dn.V_SVC_CURRENT: "service_missing"})

    def test_stop_kind(self):
        self.assertEqual(dn.stop_kind(CFG), dn.STOP_SERVICE)
        self.assertEqual(dn.stop_kind({dn.V_SVC_CURRENT: "wallbox.set_current"}, switch="switch.wb"), dn.STOP_SWITCH)
        self.assertEqual(dn.stop_kind({dn.V_SVC_CURRENT: "wallbox.set_current"}), dn.STOP_ZERO)

    def test_limits_default_and_clamped(self):
        self.assertEqual(dn.limits({}), (6, 16))
        self.assertEqual(dn.limits({dn.V_SVC_MIN: 8, dn.V_SVC_MAX: 32}), (8, 32))
        self.assertEqual(dn.limits({dn.V_SVC_MIN: 2, dn.V_SVC_MAX: 99}), (6, 62))
        self.assertEqual(dn.limits({dn.V_SVC_MIN: "x", dn.V_SVC_MAX: None}), (6, 16))

    def test_repeat_and_fallback(self):
        self.assertEqual(dn.repeat_s({}), 0.0)                                     # no failsafe entered: nothing repeated
        self.assertEqual(dn.repeat_s({dn.V_SVC_REPEAT: 15}), 15.0)
        self.assertEqual(dn.repeat_s({dn.V_SVC_REPEAT: 1}), float(dn.REPEAT_MIN_S))
        self.assertEqual(dn.repeat_s({dn.V_SVC_REPEAT: 9999}), 300.0)
        self.assertEqual(dn.fallback_a({dn.V_SVC_FALLBACK: 6}), 6)
        self.assertEqual(dn.fallback_a({dn.V_SVC_FALLBACK: 0}), 0)
        self.assertEqual(dn.fallback_a({dn.V_SVC_FALLBACK: 99}), 0)

    def test_caps(self):
        c = dn.caps(CFG)
        self.assertEqual(c["variant"], "service")
        self.assertFalse(c["sun_exec"])                                            # no sun mode of its own
        self.assertEqual((c["current"], c["current_kind"], c["current_min"], c["current_max"]),
                         ("sensor.wb_set_current", "service", 6, 16))
        self.assertFalse(c["current_ambiguous"])
        self.assertEqual(c["service_stop_kind"], dn.STOP_SERVICE)
        # without the sensor no current to plan (its effect could not be checked); 0 A as the stop: the current is the stop
        self.assertNotIn("current", dn.caps({dn.V_SVC_CURRENT: "wallbox.set_current", dn.V_SVC_START: "a.b", dn.V_SVC_STOP: "a.c"}))
        z = dn.caps({dn.V_SVC_CURRENT: "wallbox.set_current", dn.V_SVC_SENSOR: "sensor.x"})
        self.assertNotIn("current", z)
        self.assertEqual(z["service_sensor"], "sensor.x")
        s = dn.caps({dn.V_SVC_CURRENT: "wallbox.set_current"}, switch="switch.wb")
        self.assertEqual(s["switch"], "switch.wb")


class CallTests(unittest.TestCase):
    def test_current_with_its_parameter_whole_amps_clamped(self):
        c = dn.caps(CFG)
        self.assertEqual(dn.call(c, dn.CURRENT, 10.7), ("wallbox", "set_current", {"current": 10}))
        self.assertEqual(dn.call(c, dn.CURRENT, 40), ("wallbox", "set_current", {"current": 16}))
        self.assertEqual(dn.call(c, dn.CURRENT, 2), ("wallbox", "set_current", {"current": 6}))
        self.assertEqual(dn.call({**c, "service_field": "amps"}, dn.CURRENT, 8), ("wallbox", "set_current", {"amps": 8}))
        self.assertEqual(dn.call({**c, "service_field": ""}, dn.CURRENT, 8), ("wallbox", "set_current", {"current": 8}))

    def test_zero_only_as_the_stop(self):
        c = dn.caps({dn.V_SVC_CURRENT: "wallbox.set_current"})
        self.assertEqual(dn.call(c, dn.CURRENT, 0), ("wallbox", "set_current", {"current": 0}))
        self.assertEqual(dn.call(dn.caps(CFG), dn.CURRENT, 0), ("wallbox", "set_current", {"current": 6}))

    def test_start_stop(self):
        c = dn.caps(CFG)
        self.assertEqual(dn.call(c, dn.START), ("wallbox", "enable", {}))
        self.assertEqual(dn.call(c, dn.STOP), ("wallbox", "disable", {}))
        self.assertIsNone(dn.call(dn.caps({dn.V_SVC_CURRENT: "wallbox.set_current"}), dn.START))


class CheckTests(unittest.TestCase):
    """The effect is checked at the sensor LAG_S after the command: a refused command is otherwise invisible. Not taken: sent
    once more, then said once - no lasting fire."""

    def test_shown_is_done(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        self.assertEqual(k.verify(10.0, 16.0, None, None), [])                    # not judged before LAG_S
        self.assertEqual(k.verify(dn.LAG_S, 10.0, None, None), [])
        self.assertEqual(k.checks, {})
        self.assertEqual(k.held, 10)

    def test_not_taken_once_more_then_said(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        self.assertEqual(k.verify(dn.LAG_S, 16.0, None, None), [("again", dn.CURRENT, 10)])
        k.sent(dn.CURRENT, 10, dn.LAG_S, sensor=16.0, again=True)
        self.assertEqual(k.verify(dn.LAG_S + 5, 16.0, None, None), [])
        self.assertEqual(k.verify(2 * dn.LAG_S, 16.0, None, None), [("not_taken", dn.CURRENT, 10)])
        self.assertIsNone(k.held)                                                  # nothing repeated any more
        self.assertEqual(k.verify(3 * dn.LAG_S, 16.0, None, None), [])            # said once

    def test_another_value_is_someone_else(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        self.assertEqual(k.verify(dn.LAG_S, 8.0, None, None), [])
        self.assertEqual(k.checks, {})

    def test_without_sensor_no_check(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=None)
        self.assertEqual(k.verify(dn.LAG_S, None, None, None), [])
        self.assertEqual(k.checks, {})

    def test_start_checked_at_charging(self):
        k = dn.Link()
        k.sent(dn.START, None, 0.0)
        self.assertEqual(k.verify(dn.LAG_S, None, False, True), [])                # a car needs a while to start
        self.assertEqual(k.verify(dn.START_CHECK_S, None, False, True), [("again", dn.START, None)])
        k.sent(dn.START, None, dn.START_CHECK_S, again=True)
        self.assertEqual(k.verify(2 * dn.START_CHECK_S, None, False, True), [("not_taken", dn.START, None)])
        k = dn.Link()
        k.sent(dn.START, None, 0.0)
        self.assertEqual(k.verify(5.0, None, True, True), [])                     # charging: done
        self.assertEqual(k.checks, {})
        k.sent(dn.START, None, 0.0)
        self.assertEqual(k.verify(dn.START_CHECK_S, None, False, False), [])      # not plugged in: cannot be judged
        self.assertEqual(k.checks, {})

    def test_start_with_a_guard_is_only_said(self):
        # the guard may have paused the box on purpose: Plugwhen never sends the start again (it would undo the guard's pause)
        k = dn.Link()
        k.sent(dn.START, None, 0.0)
        self.assertEqual(k.verify(dn.START_CHECK_S, None, False, True, guard=True), [("not_taken", dn.START, None)])

    def test_stop_checked_at_charging(self):
        k = dn.Link()
        k.sent(dn.STOP, None, 0.0)
        self.assertEqual(k.verify(dn.STOP_CHECK_S, None, True, True), [("again", dn.STOP, None)])
        k.sent(dn.STOP, None, dn.STOP_CHECK_S, again=True)
        self.assertEqual(k.verify(2 * dn.STOP_CHECK_S, None, True, True), [("not_taken", dn.STOP, None)])
        k = dn.Link()
        k.sent(dn.STOP, None, 0.0)
        self.assertEqual(k.verify(dn.STOP_CHECK_S, None, False, True), [])
        self.assertEqual(k.checks, {})

    def test_start_replaces_a_stop_check(self):
        k = dn.Link()
        k.sent(dn.STOP, None, 0.0)
        k.sent(dn.START, None, 1.0)
        self.assertEqual(set(k.checks), {dn.START})


class RepeatTests(unittest.TestCase):
    """Failsafe: while Plugwhen holds a current it sends it again every `repeat` seconds; a give-back ends it."""

    def test_repeat_while_held(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        self.assertFalse(k.repeat_due(10.0, 15.0))
        self.assertTrue(k.repeat_due(15.0, 15.0))
        k.repeated(15.0)
        self.assertFalse(k.repeat_due(20.0, 15.0))
        self.assertFalse(k.repeat_due(100.0, 0.0))                                # no failsafe: never
        k.sent(dn.CURRENT, 16, 40.0, sensor=10.0, hold=False)                     # given back
        self.assertFalse(k.repeat_due(100.0, 15.0))

    def test_zero_is_held_too(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 0, 0.0, sensor=16.0)
        self.assertEqual(k.held, 0)
        self.assertTrue(k.repeat_due(15.0, 15.0))


class FailsafeTests(unittest.TestCase):
    """A fall-back of the box to its failsafe current is no foreign change: the held value goes out again - once per
    intervention (else a lasting fight with an automation that sets the same current)."""

    def held(self) -> dn.Link:
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        k.verify(dn.LAG_S, 10.0, None, None)
        return k

    def test_fallback_value_once(self):
        k = self.held()
        self.assertTrue(k.fell_back(6.0, 100.0, fallback=6, refresh=15.0, guard=False))
        self.assertFalse(k.foreign(6.0, 100.0))                                   # the check of the resend decides now
        k.sent(dn.CURRENT, 10, 100.0, sensor=6.0)
        k.verify(100.0 + dn.LAG_S, 10.0, None, None)
        self.assertFalse(k.fell_back(6.0, 300.0, fallback=6, refresh=15.0, guard=False))   # the second time: someone else
        self.assertTrue(k.foreign(6.0, 300.0))

    def test_a_resend_after_the_fallback_that_does_not_show_is_someone_else(self):
        k = self.held()
        self.assertTrue(k.fell_back(6.0, 100.0, fallback=6, refresh=15.0, guard=False))
        k.sent(dn.CURRENT, 10, 100.0, sensor=6.0)
        self.assertEqual(k.verify(100.0 + dn.LAG_S, 6.0, None, None), [])        # not "again": someone else holds 6 A
        self.assertTrue(k.foreign(6.0, 100.0 + dn.LAG_S))

    def test_overdue_repetition_counts_as_fallback(self):
        k = self.held()
        self.assertTrue(k.fell_back(8.0, 100.0, fallback=0, refresh=15.0, guard=False))    # sent 100 s ago, 2 x 15 s overdue

    def test_not_a_fallback(self):
        k = self.held()
        k.repeated(95.0)
        self.assertFalse(k.fell_back(8.0, 100.0, fallback=6, refresh=15.0, guard=False))   # repeated in time, not its value
        self.assertTrue(k.foreign(8.0, 100.0))

    def test_with_a_guard_a_lower_value_is_the_guard(self):
        # the guard throttles the same box: Plugwhen must never lift it, a lower value is always respected
        k = self.held()
        self.assertFalse(k.fell_back(6.0, 100.0, fallback=6, refresh=15.0, guard=True))
        self.assertTrue(k.foreign(6.0, 100.0))

    def test_a_raise_while_zero_is_held_is_lowered_again_also_with_a_guard(self):
        # Plugwhen stopped with 0 A; the box falls back to its failsafe current and would charge from the grid: a lowering
        # never lifts a throttle of the guard
        k = dn.Link()
        k.sent(dn.CURRENT, 0, 0.0, sensor=16.0)
        k.verify(dn.LAG_S, 0.0, None, None)
        self.assertTrue(k.fell_back(6.0, 100.0, fallback=6, refresh=15.0, guard=True))

    def test_in_the_lag_nothing_is_judged(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        self.assertFalse(k.foreign(16.0, 5.0))
        self.assertFalse(k.fell_back(6.0, 5.0, fallback=6, refresh=15.0, guard=False))

    def test_a_new_intervention_may_fall_back_again(self):
        k = self.held()
        self.assertTrue(k.fell_back(6.0, 100.0, fallback=6, refresh=15.0, guard=False))
        k.sent(dn.CURRENT, 16, 200.0, sensor=6.0, hold=False)                      # given back: the intervention ends
        k.sent(dn.CURRENT, 10, 500.0, sensor=16.0)
        k.verify(500.0 + dn.LAG_S, 10.0, None, None)
        self.assertTrue(k.fell_back(6.0, 600.0, fallback=6, refresh=15.0, guard=False))


class RemoveTests(unittest.TestCase):
    """Plugwhen is removed: a stop of its own is taken back once (the start service, or the value from before 0 A)."""

    def test_start_after_a_stop(self):
        self.assertEqual(dn.on_remove({"svc_on": False, "svc_start": "wallbox.enable"}), [("wallbox", "enable", {})])
        self.assertEqual(dn.on_remove({"svc_on": True, "svc_start": "wallbox.enable"}), [])
        self.assertEqual(dn.on_remove({}), [])
        self.assertEqual(dn.on_remove(None), [])

    def test_the_value_before_zero(self):
        mine = {"svc_on": False, "svc_orig": 16, "svc_current": ["wallbox.set_current", "current"]}
        self.assertEqual(dn.on_remove(mine), [("wallbox", "set_current", {"current": 16})])
        self.assertEqual(dn.on_remove({**mine, "svc_orig": None}), [])             # not known: left as it is
        self.assertEqual(dn.on_remove({**mine, "svc_current": ["bad", "x y"]}), [])

    def test_the_current_to_plan(self):
        self.assertEqual(dn.service_call(["wallbox.set_current", "amps"], 16), ("wallbox", "set_current", {"amps": 16}))
        self.assertEqual(dn.service_call(["wallbox.set_current", ""], 16), ("wallbox", "set_current", {"current": 16}))
        self.assertIsNone(dn.service_call(None, 16))


class ReportTests(unittest.TestCase):
    """The bug report: how the box is set up and what is held or open - never a service name (free text of the user)."""

    def test_report(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        r = dn.report(dn.caps({**CFG, dn.V_SVC_REPEAT: 15, dn.V_SVC_FALLBACK: 6}), k, {"svc_on": True})
        self.assertEqual(r, {"stopp": "service", "sensor": True, "bereich_a": [6, 16], "wiederholen_s": 15.0, "rueckfall_a": 6,
                             "haelt_a": 10, "gestartet": True, "offen": ["current"], "failsafe_genutzt": False})
        self.assertNotIn("wallbox", str(r))


class PersistTests(unittest.TestCase):
    def test_round_trip(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        k.fs_used = True
        j = dn.Link()
        j.load(k.to_dict())
        self.assertEqual((j.held, j.last, j.before, j.fs_used, j.sent_at), (10, 10, 16.0, True, 0.0))
        self.assertIn(dn.CURRENT, j.checks)

    def test_garbage_loads_empty(self):
        j = dn.Link()
        j.load({"held": "x", "checks": [["nope"]], "last": None})
        self.assertIsNone(j.held)
        self.assertEqual(j.checks, {})
        j.load(None)


class BlockedTests(unittest.TestCase):
    """Review W1 (0.11.0 end state): services that act on Home Assistant or the system are never a wallbox command (as the
    guard, review 7 K3): refused in the form and never called at run time (an old entry from a pre-release)."""

    BAD = ("homeassistant.restart", "hassio.host_reboot", "backup.create", "recorder.purge", "system_log.clear",
           "logger.set_level", "persistent_notification.create", "plugwhen.charge_now", "automation.reload",
           "template.reload", "homeassistant.reload_all", "input_number.reload_custom")

    def test_blocked(self):
        for s in self.BAD:
            self.assertTrue(dn.blocked_service(s), s)
        for s in ("keba.set_current", "script.wallbox_current", "wallbox.enable", "switch.turn_on", "automation.trigger"):
            self.assertFalse(dn.blocked_service(s), s)

    def test_form_refuses_each_field(self):
        for key in (dn.V_SVC_CURRENT, dn.V_SVC_START, dn.V_SVC_STOP):
            for s in self.BAD:
                self.assertEqual(dn.config_errors({**CFG, key: s}), {key: "service_blocked"}, (key, s))

    def test_never_called(self):
        for s in self.BAD:
            c = dn.caps({**CFG, dn.V_SVC_CURRENT: s, dn.V_SVC_START: s, dn.V_SVC_STOP: s})
            for cmd in (dn.CURRENT, dn.START, dn.STOP):
                self.assertIsNone(dn.call(c, cmd, 10), (s, cmd))
            self.assertIsNone(dn.service_call([s, "current"], 10))
            self.assertEqual(dn.on_remove({"svc_on": False, "svc_start": s}), [])
        self.assertFalse(dn.configured({dn.V_SVC_CURRENT: "homeassistant.restart"}))


class KeepTests(unittest.TestCase):
    """Review B2 (0.11.0 end state): the coordinator saves the link only when it really changed - not in every tick of 5 s and
    not for each failsafe repetition (only its time moves on)."""

    def test_nothing_changed_nothing_to_save(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        self.assertTrue(k.changed())                        # the command itself: saved once
        saves = 0
        for i in range(10):                                 # ten ticks, the repetition every 15 s among them
            if k.repeat_due(5.0 * (i + 1), 15.0):
                k.repeated(5.0 * (i + 1))
            saves += k.changed()
        self.assertEqual(saves, 0)

    def test_a_real_change_is_saved(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        k.changed()
        k.release()
        self.assertTrue(k.changed())
        self.assertFalse(k.changed())
        k.sent(dn.STOP, None, 50.0)
        self.assertTrue(k.changed())

    def test_loaded_is_not_changed(self):
        k = dn.Link()
        k.sent(dn.CURRENT, 10, 0.0, sensor=16.0)
        j = dn.Link()
        j.load(k.to_dict())
        self.assertFalse(j.changed())
        self.assertFalse(dn.Link().changed())               # a new, empty link: nothing to save either


class ZeroGiveBackTests(unittest.TestCase):
    """Review 14.12.2026, M2: with 0 A as the stop only the known value from before goes back, never the maximum."""

    def test_the_value_from_before(self):
        self.assertEqual(dn.zero_give_back(16, 0.0, 0, False), ("send", 16))
        self.assertEqual(dn.zero_give_back(10, None, 0, False), ("send", 10))      # no sensor: the known value

    def test_unknown_gives_back_the_maximum(self):
        # review round 3, W1: the box stands at Plugwhen's 0 A, the value before is unknown: the maximum of the range
        self.assertEqual(dn.zero_give_back(None, 0.0, 0, False, 16), ("max", 16))
        self.assertEqual(dn.zero_give_back(None, None, 0, False, 16), ("max", 16))
        self.assertEqual(dn.zero_give_back(None, None, 0, False), ("unknown", None))   # no range known (old data)

    def test_round4_w2_1_only_an_active_guard_holds(self):
        devs = [{"name": "Box", "service_current": "wallbox.set_current"}]
        self.assertTrue(dn.guard_holds(["Box"], devs, "wallbox.set_current", mode="active"))
        self.assertFalse(dn.guard_holds(["Box"], devs, "wallbox.set_current", mode="observe"))
        self.assertFalse(dn.guard_holds(["Box"], devs, "wallbox.set_current", mode="off"))
        self.assertFalse(dn.guard_holds(["Box"], devs, "wallbox.set_current", mode="locked"))
        self.assertFalse(dn.guard_holds(["Box"], devs, "wallbox.set_current", mode="active", paused=True))
        self.assertFalse(dn.guard_holds(["Box"], devs, "wallbox.set_current", mode="active", status="locked"))
        self.assertFalse(dn.guard_holds(None, devs, "wallbox.set_current", mode="observe"))   # observing: never holds
        self.assertIsNone(dn.guard_holds(None, devs, "wallbox.set_current", mode="active"))   # older guard: unknown
        self.assertTrue(dn.guard_holds(["Box"], devs, "wallbox.set_current"))       # mode not shown: as before

    def test_round4_the_maximum_only_from_plugwhens_own_zero(self):
        # review round 4, W1-1: started (last = the start current) - the guard may have throttled unseen: nothing goes back
        self.assertEqual(dn.zero_give_back(None, None, 10, False, 16), ("none", None))
        self.assertEqual(dn.zero_give_back(None, 10.0, 10, False, 16), ("none", None))
        self.assertEqual(dn.zero_give_back(16, None, 10, False, 16, guard=True), ("none", None))   # no sensor, guard: unseen
        self.assertEqual(dn.zero_give_back(16, None, 10, False, 16), ("send", 16))     # without the guard as before
        self.assertEqual(dn.zero_give_back(16, None, 0, False, 16, guard=True), ("send", 16))   # from Plugwhen's own 0 A

    def test_on_remove_gives_back_the_maximum_when_the_value_before_is_unknown(self):
        mine = {"svc_on": False, "svc_orig": None, "svc_max": 16, "svc_current": ["wallbox.set_current", "current"]}
        self.assertEqual(dn.on_remove(mine), [("wallbox", "set_current", {"current": 16})])
        self.assertEqual(dn.on_remove({**mine, "svc_max": None}), [])

    def test_someone_elses_value_stays(self):
        self.assertEqual(dn.zero_give_back(16, 8.0, 0, False), ("none", None))     # the box shows another value
        self.assertEqual(dn.zero_give_back(16, 0.0, 0, True), ("none", None))      # changed from outside before
        self.assertEqual(dn.zero_give_back(None, 8.0, 0, False), ("none", None))   # not Plugwhen's turn: nothing to say

    def test_already_there(self):
        self.assertEqual(dn.zero_give_back(16, 16.0, 16, False), ("none", None))


class RepeatBlockedTests(unittest.TestCase):
    """Review round 2 (14.12.2026), C2: with the guard linked a lower value on the box is never repeated over."""

    def test_blocked_only_with_the_guard_and_a_lower_value(self):
        self.assertTrue(dn.repeat_blocked(10, 8.0, True))
        self.assertFalse(dn.repeat_blocked(10, 8.0, False))     # without the guard: the failsafe repetition as before
        self.assertFalse(dn.repeat_blocked(10, 10.0, True))
        self.assertFalse(dn.repeat_blocked(8, 10.0, True))      # a raise: the guard never raises, judged as before
        self.assertFalse(dn.repeat_blocked(10, None, True))     # no sensor: nothing to see
        self.assertFalse(dn.repeat_blocked(None, 8.0, True))


class GuardHoldsTests(unittest.TestCase):
    """Review round 3, W2: does the linked guard intervene at this box now (its status attribute `interventions`)?"""

    DEVS = [{"name": "KEBA", "service_current": "keba.set_current"}, {"name": "Pool", "current_entity": "number.pool"}]

    def test_holds(self):
        self.assertTrue(dn.guard_holds(["KEBA"], self.DEVS, "keba.set_current"))
        self.assertFalse(dn.guard_holds(["Pool"], self.DEVS, "keba.set_current"))
        self.assertFalse(dn.guard_holds([], self.DEVS, "keba.set_current"))
        self.assertFalse(dn.guard_holds([], [], "keba.set_current"))                # the guard does not drive this box

    def test_unknown(self):
        self.assertIsNone(dn.guard_holds(None, self.DEVS, "keba.set_current"))     # an older guard without the attribute
        self.assertIsNone(dn.guard_holds("KEBA", self.DEVS, "keba.set_current"))


class ZeroStopTests(unittest.TestCase):
    """Review 14.12.2026, K2: 0 A once per stop, again only after it was let go while the sensor was gone."""

    def test_once_per_stop(self):
        self.assertTrue(dn.zero_stop_due(None, None, False))       # the first stop
        self.assertTrue(dn.zero_stop_due(True, 10, False))         # from charging
        self.assertFalse(dn.zero_stop_due(False, 0, False))        # held already

    def test_again_after_the_sensor_was_gone(self):
        self.assertTrue(dn.zero_stop_due(False, None, True))
        self.assertFalse(dn.zero_stop_due(False, 0, True))         # held again already
        self.assertFalse(dn.zero_stop_due(False, None, False))     # let go for another reason (someone else, not taken)


if __name__ == "__main__":
    unittest.main()
