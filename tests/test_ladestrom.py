"""Charging current to the planned power (Sonnenausbau H, docs: KONZEPT_SONNENAUSBAU_E_H, H 3 and H 6): the pure rules."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from ladestrom import (GRACE, MIN_GAP, PENDING_MAX, amps_for, amps_of, capped_kw, decide, hold_rule, on_remove,  # noqa: E402
                       option_for, phases_guess, release_reason, view, view_released)

TZ = timezone(timedelta(hours=1))
T0 = datetime(2026, 12, 3, 2, 15, tzinfo=TZ)
END = T0 + timedelta(minutes=45)


class AmpsForTests(unittest.TestCase):
    """H 3 step 4: round down, never up; at least the minimum; close to the full power: the maximum (nothing to write)."""

    def test_three_phases(self):
        self.assertEqual(amps_for(4.0, 3, 6, 16), 6)      # 5.8 A -> the minimum
        self.assertEqual(amps_for(7.4, 3, 6, 16), 10)     # 10.7 A -> 10 A (6.9 kW)
        self.assertEqual(amps_for(11.0, 3, 6, 16), 16)    # the full power
        self.assertEqual(amps_for(10.6, 3, 6, 16), 16)    # 15.4 A: up to 0.5 kW below the full power counts as full

    def test_one_phase(self):
        self.assertEqual(amps_for(3.7, 1, 6, 16), 16)
        self.assertEqual(amps_for(2.3, 1, 6, 16), 10)

    def test_below_the_minimum(self):
        self.assertEqual(amps_for(1.0, 3, 6, 16), 6)
        self.assertEqual(amps_for(0.0, 3, 6, 16), 6)
        self.assertEqual(amps_for(None, 3, 6, 16), 16)    # nothing planned for the quarter hour: nothing lowered

    def test_a_list(self):
        steps = [6, 8, 10, 13, 16]
        self.assertEqual(amps_for(7.4, 3, 6, 16, steps), 10)    # 10.7 -> 10
        self.assertEqual(amps_for(8.5, 3, 6, 16, steps), 10)    # 12.3 -> 10 (the next smaller entry)
        self.assertEqual(amps_for(9.0, 3, 6, 16, steps), 13)    # 13.0 -> 13
        self.assertEqual(amps_for(4.0, 3, 6, 16, [8, 10, 16]), 8)   # nothing below: the smallest entry
        self.assertEqual(amps_for(11.0, 3, 6, 16, steps), 16)

    def test_no_minimum_known(self):
        self.assertEqual(amps_for(1.0, 3, None, 16), 6)   # the norm's 6 A


class PhasesTests(unittest.TestCase):
    def test_guess(self):
        self.assertEqual(phases_guess(11.0, 16), 3)
        self.assertEqual(phases_guess(3.7, 16), 1)
        self.assertEqual(phases_guess(7.4, 16), 2)
        self.assertEqual(phases_guess(22.0, 16), 3)       # never more than three
        self.assertEqual(phases_guess(0.5, 16), 1)
        self.assertEqual(phases_guess(11.0, None), 3)     # without a maximum: three phases


class ParseTests(unittest.TestCase):
    def test_amps_of(self):
        for state, want in (("10", 10), ("10.0", 10), ("8 A", 8), ("13A", 13), ("6,5 A", 6.5), (16, 16)):
            self.assertEqual(amps_of(state), want, state)
        for state in ("unavailable", "", None, "Auto"):
            self.assertIsNone(amps_of(state), state)

    def test_option_for(self):
        opts = ["6 A", "8 A", "10A", "16 A"]
        self.assertEqual(option_for(10, opts), "10A")
        self.assertEqual(option_for(16.0, opts), "16 A")
        self.assertIsNone(option_for(12, opts))           # no entry with 12 A: an error, nothing written (H 4 case 1)


class HoldRuleTests(unittest.TestCase):
    """H 3 step 6 (a): Plugwhen never raises what someone else lowered."""

    def test_below_what_was_written(self):
        self.assertIsNone(hold_rule(10, 8, 12, 16))

    def test_the_same_as_written(self):
        self.assertEqual(hold_rule(8, 10, 10, 16), 8)
        self.assertEqual(hold_rule(13, 10, 10, 16), 13)  # its own value may go up again, never above the original
        self.assertEqual(hold_rule(20, 10, 10, 16), 16)
        self.assertIsNone(hold_rule(10, 10, 10, 16))

    def test_above_what_was_written(self):
        self.assertEqual(hold_rule(10, 16, 12, 16), 10)   # only lower
        self.assertIsNone(hold_rule(16, 13, 12, 16))

    def test_nothing_written_yet(self):
        self.assertEqual(hold_rule(10, 16, None), 10)
        self.assertIsNone(hold_rule(16, 16, None))
        self.assertIsNone(hold_rule(13, 12, None))   # never raised


class DecideTests(unittest.TestCase):
    """H 3 steps 5 to 7: when to write, the guard's last word, giving back."""

    def step(self, rec, **kw):
        args = {"active": True, "a": 10, "current": 16, "current_max": 16, "now": T0, "window_until": END}
        args.update(kw)
        return decide(rec, **args)

    def test_the_first_write_at_the_window_start(self):
        self.assertEqual(self.step({}), ("set", 10))

    def test_nothing_below_the_maximum_at_the_start(self):
        # (c): the value is lower already (probably the guard): it would take a value of Plugwhen's as its original
        self.assertEqual(self.step({}, current=12), (None, "below_max"))
        self.assertEqual(self.step({}, a=16), (None, "same"))

    def test_five_minutes_between_writes(self):
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True}
        self.assertEqual(self.step(rec, a=8, current=10, now=T0 + timedelta(minutes=3)), (None, "too_soon"))
        self.assertEqual(self.step(rec, a=8, current=10, now=T0 + MIN_GAP), ("set", 8))
        self.assertEqual(self.step(rec, a=10, current=10, now=T0 + MIN_GAP), (None, "same"))

    def test_its_own_value_may_go_up_to_the_original(self):
        rec = {"set": 6, "orig": 16, "at": T0.isoformat(), "seen": True}
        self.assertEqual(self.step(rec, a=10, current=6, now=T0 + MIN_GAP), ("set", 10))

    def test_a_change_from_outside_keeps_hands_off_until_the_window_ends(self):
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True}
        self.assertEqual(self.step(rec, a=6, current=8, now=T0 + timedelta(minutes=10)), (None, "foreign"))
        self.assertTrue(rec["foreign"])
        # the guard gives back to Plugwhen's value: still hands off, nothing raised or lowered in this window
        self.assertEqual(self.step(rec, a=6, current=10, now=T0 + timedelta(minutes=20)), (None, "foreign"))
        self.assertEqual(self.step(rec, a=6, current=16, now=T0 + timedelta(minutes=25)), (None, "foreign"))

    def test_a_command_not_visible_yet(self):
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": False}
        self.assertEqual(self.step(rec, current=16, now=T0 + timedelta(minutes=1)), (None, "waiting"))
        self.assertFalse(rec.get("foreign"))
        self.assertEqual(self.step(rec, current=10, now=T0 + timedelta(minutes=1, seconds=30)), (None, "same"))
        self.assertTrue(rec["seen"])

    def test_a_command_that_never_showed_up_counts_as_from_outside(self):
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": False}
        self.assertEqual(self.step(rec, current=16, now=T0 + GRACE), (None, "foreign"))

    def test_given_back_only_while_it_is_its_own_value(self):
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True}
        self.assertEqual(self.step(dict(rec), active=False, current=10), ("restore", 16))
        self.assertEqual(self.step(dict(rec), active=False, current=8), (None, "restore_pending"))   # the guard lowered: later
        self.assertEqual(self.step(dict(rec), active=False, current=13), ("drop", None))     # raised from outside: it stays
        self.assertEqual(self.step(dict(rec, foreign=True), active=False, current=10), ("restore", 16))
        self.assertEqual(self.step({}, active=False, current=10), (None, "nothing"))           # nothing of Plugwhen's: never guessed

    def test_still_lowered_at_the_end_is_given_back_once_the_guard_lets_go(self):
        # review 01.12.2026, fund 1: the guard lowers 10 -> 7 and takes Plugwhen's 10 as its original. At the window's end the
        # value is 7: before, the memory was dropped and the 10 stayed for good (6.9 kW instead of 11 kW, 5.9 kWh missing)
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True, "foreign": True}
        self.assertEqual(self.step(rec, active=False, current=7, now=END), (None, "restore_pending"))
        self.assertEqual(rec["pending"], END.isoformat())
        self.assertEqual(self.step(rec, active=False, current=8, now=END + timedelta(minutes=10)), (None, "restore_pending"))
        self.assertEqual(rec["pending"], END.isoformat())                 # the time it began, not moved
        # review 2 (01.12.2026), C: the guard steps up and lands on Plugwhen's value by chance - one run stable first
        self.assertEqual(self.step(rec, active=False, current=10, now=END + timedelta(minutes=15)), (None, "restore_pending"))
        self.assertEqual(self.step(rec, active=False, current=10, now=END + timedelta(minutes=20)), ("restore", 16))

    def test_a_pending_give_back_waits_one_stable_run(self):
        # review 2 (01.12.2026), C: 7 A, the guard steps up to 10 A (Plugwhen's value) with room for 3 A only. Before, Plugwhen
        # wrote 16 A at once (about 4.1 kW more without a check of the room); now only once 10 A stood for one run
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True, "pending": END.isoformat()}
        self.assertEqual(self.step(rec, active=False, current=10, now=END + timedelta(minutes=5)), (None, "restore_pending"))
        self.assertEqual(self.step(rec, active=False, current=10, now=END + timedelta(minutes=8)), (None, "restore_pending"))
        self.assertEqual(self.step(dict(rec), active=False, current=13, now=END + timedelta(minutes=10)), ("drop", None))   # the guard went on
        self.assertEqual(self.step(rec, active=False, current=9, now=END + timedelta(minutes=10)), (None, "restore_pending"))   # down again
        self.assertEqual(self.step(rec, active=False, current=10, now=END + timedelta(minutes=15)), (None, "restore_pending"))   # anew
        self.assertEqual(self.step(rec, active=False, current=10, now=END + timedelta(minutes=20)), ("restore", 16))
        # without a pending give-back (the window's end with Plugwhen's own value) at once, as before
        self.assertEqual(self.step({"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True}, active=False, current=10), ("restore", 16))

    def test_a_new_window_while_the_give_back_waits_keeps_its_end(self):
        # review 2 (01.12.2026), E (guard review fund 2): window 2 starts while the guard still holds below Plugwhen's value. Before,
        # "foreign" came back before the window's end was kept: the attribute showed the old end and the guard gave back to 16 A
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True, "foreign": True, "pending": END.isoformat(),
               "until": END.isoformat()}
        later, end2 = END + timedelta(hours=1), END + timedelta(hours=2)
        self.assertEqual(self.step(rec, a=6, current=7, now=later, window_until=end2), (None, "foreign"))
        self.assertEqual(rec["until"], end2.isoformat())

    def test_a_pending_give_back_ends(self):
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True, "pending": END.isoformat()}
        self.assertEqual(self.step(dict(rec), active=False, current=13), ("drop", None))       # someone raised it: theirs
        self.assertEqual(self.step(dict(rec), active=False, current=7, now=END + PENDING_MAX), ("drop", None))   # not forever
        self.assertEqual(self.step(dict(rec), active=False, current=None), (None, "unreachable"))

    def test_a_pending_give_back_in_the_next_window(self):
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True, "foreign": True, "pending": END.isoformat()}
        later = END + timedelta(hours=1)
        self.assertEqual(self.step(dict(rec), a=6, current=7, now=later), (None, "foreign"))     # still the guard's
        work = dict(rec)
        self.assertEqual(self.step(work, a=6, current=10, now=later), ("set", 6))                # Plugwhen's value again
        self.assertNotIn("pending", work)
        self.assertFalse(work.get("foreign"))
        self.assertEqual(self.step(dict(rec), a=6, current=13, now=later), ("drop", None))

    def test_the_power_at_a_lower_current(self):
        # fund 1, second part: the latest start and the safety check with the current that is really set
        self.assertAlmostEqual(capped_kw(11.0, 10, 16, 3), 6.9)
        self.assertEqual(capped_kw(11.0, 16, 16, 3), 11.0)
        self.assertEqual(capped_kw(11.0, 15, 16, 3), 11.0)                # close to the maximum counts as full
        self.assertEqual(capped_kw(11.0, None, 16, 3), 11.0)
        self.assertEqual(capped_kw(11.0, 10, None, 3), 11.0)
        self.assertAlmostEqual(capped_kw(3.7, 10, 16, 1), 2.3)

    def test_a_wallbox_that_is_not_reachable(self):
        rec = {"set": 10, "orig": 16, "at": T0.isoformat(), "seen": True}
        self.assertEqual(self.step(rec, active=False, current=None), (None, "unreachable"))
        self.assertEqual(self.step(rec, current=None), (None, "unreachable"))
        self.assertEqual(rec["set"], 10)

    def test_the_window_end_is_kept_and_may_grow(self):
        rec = {}
        self.step(rec)
        self.assertEqual(rec["until"], END.isoformat())
        self.step(rec, window_until=END - timedelta(minutes=15))
        self.assertEqual(rec["until"], END.isoformat())
        self.step(rec, window_until=END + timedelta(minutes=15))
        self.assertEqual(rec["until"], (END + timedelta(minutes=15)).isoformat())


class ViewTests(unittest.TestCase):
    def test_view(self):
        rec = {"entity": "number.wb_strom", "set": 10, "orig": 16, "until": END.isoformat()}
        self.assertEqual(view(rec, "set"), {"entity": "number.wb_strom", "written_a": 10, "orig_a": 16,
                                            "window_until": END.isoformat(), "why": "set"})
        self.assertIsNone(view(None, None))
        self.assertEqual(view({}, "below_max", "number.wb_strom")["written_a"], None)


class ReleaseReasonTests(unittest.TestCase):
    base = dict(charge_now=False, mode="direct", plugged=True, switch_on=True, clear=True, shared=False, mix_state="grid")

    def why(self, **kw):
        return release_reason(**{**self.base, **kw})

    def test_order_of_the_reasons(self):
        self.assertEqual(self.why(charge_now=True, mode="off"), "charge_now")
        self.assertEqual(self.why(mode="off"), "mode_off")
        self.assertEqual(self.why(switch_on=False), "switch_off")
        self.assertEqual(self.why(plugged=False), "not_plugged")
        self.assertEqual(self.why(clear=False), "wallbox_unclear")
        self.assertEqual(self.why(shared=True), "shared")
        self.assertEqual(self.why(mix_state="base"), "mix_base")
        self.assertEqual(self.why(mix_state="sun"), "mix_sun")

    def test_a_pause_is_its_own_reason(self):
        # review 05.12.2026, N2: in a pause the mode is still direct and the switch on - the reason was "unknown"
        self.assertEqual(self.why(pause=True, mix_state=None), "pause")
        self.assertEqual(self.why(pause=True, mode="off"), "pause")
        self.assertEqual(self.why(pause=False, mix_state=None), "unknown")

    def test_nothing_found_is_unknown(self):
        self.assertEqual(self.why(), "unknown")
        self.assertEqual(self.why(mix_state=None), "unknown")


class ViewReleasedTests(unittest.TestCase):
    last = {"entity": "number.wb_strom", "a": 16, "at": T0.isoformat(), "reason": "mix_base"}

    def test_shown_for_a_day(self):
        v = view_released(self.last, T0 + timedelta(hours=23))
        self.assertEqual(v["why"], "released")
        self.assertEqual(v["released"], {"at": T0.isoformat(), "reason": "mix_base", "a": 16})
        self.assertIsNone(view_released(self.last, T0 + timedelta(hours=25)))

    def test_nothing_without_a_record(self):
        self.assertIsNone(view_released(None, T0))
        self.assertIsNone(view_released({"reason": "x"}, T0))


class OnRemoveTests(unittest.TestCase):
    """Removing Plugwhen (review 05.12.2026, A2/B3): its own lowered current goes back once, only where that is sure."""

    REC = {"entity": "number.wb", "set": 6, "orig": 16, "at": T0.isoformat(), "seen": True}

    def test_own_value_still_there_goes_back(self):
        self.assertEqual(on_remove(dict(self.REC), "6"), 16)
        self.assertEqual(on_remove(dict(self.REC), "6 A"), 16)

    def test_changed_from_outside_stays(self):
        self.assertIsNone(on_remove(dict(self.REC), "10"))   # the guard or the user lowered or raised it: not Plugwhen's
        self.assertIsNone(on_remove(dict(self.REC), "16"))   # already back

    def test_guard_still_throttles_or_hands_off_stays(self):
        self.assertIsNone(on_remove({**self.REC, "pending": T0.isoformat()}, "6"))   # the guard holds Plugwhen's value as original
        self.assertIsNone(on_remove({**self.REC, "foreign": True}, "6"))

    def test_unknown_or_nothing_stays(self):
        self.assertIsNone(on_remove(dict(self.REC), None))                    # wallbox not reachable
        self.assertIsNone(on_remove(None, "6"))
        self.assertIsNone(on_remove({"entity": "number.wb", "set": 6}, "6"))  # no original known: never guessed
        self.assertIsNone(on_remove({"entity": "number.wb", "orig": 16}, "6"))


class ReleaseCountTests(unittest.TestCase):
    """0.11.0 (step 2): a local daily count per reason of the give-back (date -> {reason: count}, about 30 days kept); the sum of
    the last 7 days is what the weekly statistics may carry (only with sharing on; SEND_RELEASE_COUNTS on from 0.11.0)."""

    def test_count_per_day_and_reason(self):
        from ladestrom import count_release
        c: dict = {}
        d = datetime(2026, 12, 11, 23, 44, tzinfo=timezone.utc)
        count_release(c, "switch_off", d)
        count_release(c, "switch_off", d)
        count_release(c, "mix_base", d + timedelta(hours=1))   # the next day
        self.assertEqual(c, {"2026-12-11": {"switch_off": 2}, "2026-12-12": {"mix_base": 1}})

    def test_kept_about_30_days(self):
        from ladestrom import KEEP_DAYS, count_release
        self.assertEqual(KEEP_DAYS, 30)
        c = {"2026-11-01": {"unknown": 4}, "2026-11-12": {"shared": 1}, "kaputt": {"x": 1}}
        count_release(c, "unknown", datetime(2026, 12, 11, 8, 0))
        self.assertEqual(sorted(c), ["2026-11-12", "2026-12-11"])

    def test_odd_reasons_are_cleaned(self):
        from ladestrom import count_release
        c: dict = {}
        now = datetime(2026, 12, 11, 8, 0)
        for r in ("mode_Learn", "", None, "x" * 80, "mix_a b", "a.b@c"):
            count_release(c, r, now)
        self.assertEqual(c["2026-12-11"], {"mode_learn": 1, "unknown": 2, "x" * 30: 1, "mix_ab": 1, "abc": 1})

    def test_week_sum(self):
        from ladestrom import release_week
        c = {"2026-12-11": {"switch_off": 2, "mix_base": 1}, "2026-12-05": {"switch_off": 1},
             "2026-12-04": {"shared": 9}, "2026-12-12": {"pause": 5}, "kaputt": 3}
        self.assertEqual(release_week(c, datetime(2026, 12, 11, 20, 0)), {"mix_base": 1, "switch_off": 3})
        self.assertIsNone(release_week({}, datetime(2026, 12, 11, 20, 0)))
        self.assertIsNone(release_week(None, datetime(2026, 12, 11, 20, 0)))

    def test_sending_is_off_by_default(self):
        from ladestrom import SEND_RELEASE_COUNTS
        self.assertIs(SEND_RELEASE_COUNTS, True)   # 0.11.0: on (privacy list "announced from 0.11.0"), only with sharing


if __name__ == "__main__":
    unittest.main()
