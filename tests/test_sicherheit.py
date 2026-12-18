"""Safety check before every departure: promise, when to charge now, when it ends. The night of 16.11.2026 replayed."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import sicherheit as s  # noqa: E402

TZ = timezone(timedelta(hours=1))
SUN_EVENING = datetime(2026, 11, 15, 18, 50, tzinfo=TZ)
MON_7 = datetime(2026, 11, 16, 7, 0, tzinfo=TZ)
CAP, EFF, KW = 66.0, 0.9, 11.0


def chk(now, promise, planned, soc, charging=False, stalled=0.0, plugged=True, **more):
    return s.check(now, promise, planned, soc, plugged=plugged, charging=charging, stalled_min=stalled,
                   capacity_kwh=CAP, efficiency=EFF, max_kw=KW, **more)


def soc_missing(kwh: float, target: float = 100.0) -> float:
    """The state of charge at which `kwh` from the wallbox are missing to `target`."""
    return target - kwh * EFF / CAP * 100.0


class PromiseTests(unittest.TestCase):
    def test_kept_and_raised_while_plugged(self):
        p = s.update_promise(None, MON_7, 100.0, True, SUN_EVENING)
        self.assertEqual(p, s.Promise(MON_7, 100.0))
        p = s.update_promise(p, MON_7, 40.0, True, SUN_EVENING + timedelta(hours=5))   # Plugwhen lowered its target at midnight
        self.assertEqual(p.target, 100.0)

    def test_follows_a_departure_that_moved_an_hour(self):
        p = s.update_promise(s.Promise(MON_7, 100.0), MON_7 + timedelta(hours=1), 40.0, True, SUN_EVENING + timedelta(hours=7))
        self.assertEqual(p, s.Promise(MON_7 + timedelta(hours=1), 100.0))

    def test_unplugged_forgets(self):
        self.assertIsNone(s.update_promise(s.Promise(MON_7, 100.0), MON_7, 100.0, False, SUN_EVENING))

    def test_after_the_departure_a_new_promise(self):
        tue = MON_7 + timedelta(days=1)
        p = s.update_promise(s.Promise(MON_7, 100.0), tue, 45.0, True, MON_7 + timedelta(hours=4))
        self.assertEqual(p, s.Promise(tue, 45.0))

    def test_a_later_departure_does_not_raise_or_move_the_promise(self):
        # review 16.11.: the later departure's target (e.g. the weekly 100 %) was taken into the promise of the earlier one
        tue = MON_7 + timedelta(days=1)
        p = s.update_promise(s.Promise(MON_7, 45.0), tue, 100.0, True, SUN_EVENING)
        self.assertEqual(p, s.Promise(MON_7, 45.0))

    def test_a_departure_the_user_took_away_takes_the_promise_with_it(self):
        # review 16.11.: a deleted calendar trip left "charge now" for a trip that no longer existed
        tue = MON_7 + timedelta(days=1)
        p = s.update_promise(s.Promise(MON_7, 100.0), tue, 55.0, True, SUN_EVENING, still_expected=False)
        self.assertEqual(p, s.Promise(tue, 55.0))

    def test_noise_of_the_planned_target_does_not_raise_the_promise(self):
        # field 16.12.2026: the planned target swung by the hourly new computation (89.6 to 93.8 %); the promise followed the
        # highest value (93.8) and the safety check alarmed at 06:51 with the car at 92 %, exactly at the plan of the night
        p = None
        for i, target in enumerate((92.4, 93.5, 93.8, 92.4, 92.7)):
            p = s.update_promise(p, MON_7, target, True, SUN_EVENING + timedelta(hours=7 + i))
        self.assertEqual(p, s.Promise(MON_7, 92.4))
        self.assertEqual(s.PROMISE_RISE, 3.0)

    def test_a_real_rise_lifts_the_promise(self):
        p = s.Promise(MON_7, 80.0)
        p = s.update_promise(p, MON_7, 80.0 + s.PROMISE_RISE - 0.1, True, SUN_EVENING)   # still noise
        self.assertEqual(p.target, 80.0)
        p = s.update_promise(p, MON_7, 83.5, True, SUN_EVENING)                          # a calendar trip, more range
        self.assertEqual(p.target, 83.5)
        p = s.update_promise(p, MON_7, 82.0, True, SUN_EVENING)                          # falls back: the promise stays
        self.assertEqual(p.target, 83.5)
        p = s.update_promise(p, MON_7, 100.0, True, SUN_EVENING)                         # full charge
        self.assertEqual(p.target, 100.0)
        p = s.update_promise(p, MON_7, 55.0, True, SUN_EVENING + timedelta(hours=5))     # the weekly full fell back on purpose
        self.assertEqual(p.target, 100.0)

    def test_a_new_departure_starts_with_the_current_target(self):
        tue = MON_7 + timedelta(days=1)
        p = s.update_promise(s.Promise(MON_7, 93.8), tue, 91.0, True, MON_7 + timedelta(hours=4))
        self.assertEqual(p, s.Promise(tue, 91.0))


class StallTests(unittest.TestCase):
    def test_counts_only_a_wallbox_that_says_it_does_not_charge(self):
        t0 = MON_7 - timedelta(hours=2)
        self.assertEqual(s.stall_start(None, t0, True, True, True, False), t0)
        self.assertEqual(s.stall_start(t0, t0 + timedelta(minutes=5), True, True, True, False), t0)
        self.assertIsNone(s.stall_start(t0, t0, True, True, True, True))      # charging
        self.assertIsNone(s.stall_start(t0, t0, False, True, True, False))    # no window
        self.assertIsNone(s.stall_start(t0, t0, True, False, True, False))    # unplugged

    def test_an_unreachable_wallbox_is_no_stall(self):
        # review 16.11.: the nightly Wi-Fi restart made "unavailable" count as "does not charge"
        t0 = MON_7 - timedelta(hours=2)
        self.assertIsNone(s.stall_start(None, t0, True, None, False, False))
        self.assertIsNone(s.stall_start(t0 - timedelta(minutes=9), t0, True, None, False, False))


class CheckTests(unittest.TestCase):
    def test_weekly_full_booked_done_at_99_is_no_alarm(self):
        # review 16.11.: at 99 % the weekly full charge is done and its target falls back on purpose; 0.7 kWh "missing" to the
        # promised 100 % raised "target fell" in the last hours before every such departure
        self.assertIsNone(chk(MON_7 - timedelta(hours=1, minutes=30), s.Promise(MON_7, 100.0), 55.0, 99.0, charging=True))
        self.assertIsNone(chk(MON_7 - timedelta(hours=1, minutes=30), s.Promise(MON_7, 100.0), 55.0, 97.5))   # within DONE_MARGIN
        self.assertEqual(chk(MON_7 - timedelta(hours=1, minutes=30), s.Promise(MON_7, 100.0), 55.0, 96.0).reason, "target_fell")

    def test_the_morning_of_16_12_is_no_alarm(self):
        # 06:51, the car at 92 %, the plan of the night: with the old rules the promise was the peak 93.8 % and DONE_MARGIN 1 %
        now = MON_7 - timedelta(minutes=9)
        self.assertIsNone(chk(now, s.Promise(MON_7, 92.4), 92.7, 92.0))
        self.assertIsNone(chk(now, s.Promise(MON_7, 93.8), 92.7, 92.0))   # also had the promise come to the peak by a real rise

    def test_noise_of_the_planned_target_is_no_fallen_target(self):
        # the plan swings by about 4 points (89.6 to 93.8 %); with the promise at the top and charging still to do, the low end
        # of the swing is no "target fell"
        now = MON_7 - timedelta(hours=2)
        self.assertIsNone(chk(now, s.Promise(MON_7, 93.8), 89.6, 85.0, charging=True))
        self.assertEqual(chk(now, s.Promise(MON_7, 93.8), 93.8 - s.DROP_PCT - 0.5, 85.0, charging=True).reason, "target_fell")

    def test_a_real_need_after_a_rise_still_alarms(self):
        # the promise rose by a calendar trip (80 -> 100 %), the wallbox does not charge
        p = s.update_promise(s.Promise(MON_7, 80.0), MON_7, 100.0, True, SUN_EVENING)
        self.assertEqual(chk(MON_7 - timedelta(hours=2), p, 100.0, 70.0, stalled=12).reason, "stalled")
        self.assertEqual(chk(MON_7 - timedelta(hours=2), p, 80.0, 70.0).reason, "target_fell")

    def test_nothing_before_three_hours(self):
        self.assertIsNone(chk(MON_7 - timedelta(hours=4), s.Promise(MON_7, 100.0), 40.0, 28.0))

    def test_the_night_of_16_11_is_caught(self):
        # 04:00, Plugwhen's own target had fallen to 40 %, the promise was 100 %
        a = chk(MON_7 - timedelta(hours=3), s.Promise(MON_7, 100.0), 40.5, 28.0)
        self.assertEqual(a.reason, "target_fell")
        self.assertAlmostEqual(a.missing_kwh, round(72 / 100 * CAP / EFF, 1))

    def test_a_wallbox_that_does_not_charge(self):
        a = chk(MON_7 - timedelta(hours=2), s.Promise(MON_7, 45.0), 45.0, 40.0, charging=False, stalled=12)
        self.assertEqual(a.reason, "stalled")

    def test_tight_time(self):
        # 20 kWh missing, 2 h left at 11 kW = 22 kWh possible: tight
        a = chk(MON_7 - timedelta(hours=2), s.Promise(MON_7, 70.0), 70.0, 70.0 - 20 * EFF / CAP * 100, charging=True)
        self.assertEqual(a.reason, "tight")   # charging, but "charge now" would be faster (e.g. the sun mode)

    def test_plenty_of_time_while_charging_is_fine(self):
        self.assertIsNone(chk(MON_7 - timedelta(hours=3), s.Promise(MON_7, 45.0), 45.0, 40.0, charging=True))

    def test_reached_or_unplugged_or_unknown_soc_no_alarm(self):
        self.assertIsNone(chk(MON_7 - timedelta(hours=1), s.Promise(MON_7, 100.0), 100.0, 99.6))
        self.assertIsNone(chk(MON_7 - timedelta(hours=1), s.Promise(MON_7, 100.0), 40.0, 28.0, plugged=False))
        self.assertIsNone(chk(MON_7 - timedelta(hours=1), s.Promise(MON_7, 100.0), 40.0, None))

    def test_after_the_departure_nothing(self):
        self.assertIsNone(chk(MON_7 + timedelta(minutes=5), s.Promise(MON_7, 100.0), 40.0, 28.0))


class NextTripTests(unittest.TestCase):
    """The night of 17./18.11.2026: Wattpilot in "Next Trip", 20.7 kWh missing, departure 07:00. The wallbox started by itself
    at 04:02 - and 13 seconds later the check switched it to "charge now" and sent a message. It charged all along."""

    AT = MON_7 - timedelta(hours=2, minutes=58)
    P = s.Promise(MON_7, 100.0)

    def test_that_night_charging_in_next_trip_nothing_happens(self):
        self.assertIsNone(chk(self.AT, self.P, 100.0, soc_missing(20.7), charging=True, can_speed_up=False, trip=True))

    def test_charging_as_fast_as_allowed_is_left_alone_however_tight(self):
        # throttled by a peak guard to 6 kW with 25 kWh missing in 2 h: switching would gain nothing, so nothing is told
        now = MON_7 - timedelta(hours=2)
        for trip in (True, False):
            self.assertIsNone(chk(now, s.Promise(MON_7, 100.0), 100.0, soc_missing(25.0), charging=True, can_speed_up=False, trip=trip))

    def test_charging_slowly_in_the_sun_mode_is_still_taken_over(self):
        now = MON_7 - timedelta(hours=2)
        a = chk(now, s.Promise(MON_7, 100.0), 100.0, soc_missing(20.0), charging=True, can_speed_up=True, trip=True)
        self.assertEqual(a.reason, "tight")

    def test_not_started_yet_is_no_alarm_at_three_hours(self):
        # "next trip" starts late on purpose: 20.7 kWh in 2 h 58 min at 11 kW is 63 % of the time left
        self.assertIsNone(chk(self.AT, self.P, 100.0, soc_missing(20.7), charging=False, can_speed_up=False, trip=True))

    def test_not_started_when_it_gets_really_tight_charges_now(self):
        now = MON_7 - timedelta(hours=2, minutes=15)   # 20.7 kWh of 24.75 possible = 84 %
        a = chk(now, self.P, 100.0, soc_missing(20.7), charging=False, can_speed_up=False, trip=True)
        self.assertEqual(a.reason, "tight")

    def test_other_wallboxes_keep_the_earlier_threshold(self):
        a = chk(self.AT, self.P, 100.0, soc_missing(20.7), charging=False, trip=False)
        self.assertEqual(a.reason, "tight")

    def test_a_plan_window_without_charging_is_no_stall_for_next_trip(self):
        now = MON_7 - timedelta(hours=2)
        self.assertIsNone(chk(now, s.Promise(MON_7, 45.0), 45.0, 40.0, charging=False, stalled=30, trip=True))
        self.assertEqual(chk(now, s.Promise(MON_7, 45.0), 45.0, 40.0, charging=False, stalled=30, trip=False).reason, "stalled")

    def test_a_fallen_target_is_caught_also_while_charging(self):
        # Plugwhen's own target fell: the wallbox was given too little energy and will stop early, charging or not
        a = chk(self.AT, self.P, 40.0, 28.0, charging=True, can_speed_up=False, trip=True)
        self.assertEqual(a.reason, "target_fell")

    def test_a_fallen_target_while_charging_in_the_grid_mode_is_left_alone(self):
        # wish of the user 18.11.2026 "if it charges, no message": the grid mode charges at full power, switching gains nothing
        planned = self.P.target - s.DROP_PCT - 1.0
        self.assertIsNone(chk(self.AT, self.P, planned, 28.0, charging=True, can_speed_up=False, trip=False))
        self.assertEqual(chk(self.AT, self.P, planned, 28.0, charging=True, can_speed_up=True, trip=False).reason, "target_fell")
        self.assertEqual(chk(self.AT, self.P, planned, 28.0, charging=True, can_speed_up=False, trip=True).reason, "target_fell")


    def test_b4_plugged_in_eight_minutes_before_the_departure(self):
        # review 15.12.2026 B4 (documents the behaviour, not changed): in the last 10 minutes no new next trip is written; the
        # safety check takes over ("charge now", phone message) once the rest is at least TIGHT_TRIP x hours x kW - in a next-trip
        # wallbox not charging 0.8 x 8/60 h x 11 kW = 1.17 kWh; at least MIN_KWH (0.5 kWh). Since 16.12.2026 a rest within
        # DONE_MARGIN (3 %) counts as kept: shown with a small battery (20 kWh), where 1.2 kWh are 5.4 %
        now = MON_7 - timedelta(minutes=8)

        def small(kwh, **more):
            return s.check(now, self.P, 100.0, 100.0 - kwh * EFF / 20.0 * 100.0, plugged=True, charging=False, stalled_min=0.0,
                           capacity_kwh=20.0, efficiency=EFF, max_kw=KW, **more)
        self.assertEqual(small(1.2, can_speed_up=True, trip=True).reason, "tight")
        self.assertIsNone(small(1.1, can_speed_up=True, trip=True))
        # another wallbox (or next trip not in charge): TIGHT 0.6 x 8/60 h x 11 kW = 0.88 kWh
        self.assertEqual(small(0.9, trip=False).reason, "tight")
        self.assertIsNone(small(0.4, trip=False))
        # with 66 kWh the same 1.2 kWh are 1.6 %: within DONE_MARGIN, kept
        self.assertIsNone(chk(now, self.P, 100.0, soc_missing(1.2), charging=False, can_speed_up=True, trip=True))


class MixedModeTightTests(unittest.TestCase):
    """Review 01.12.2026 (Opus 1): in the mixed mode the wallbox is in Eco or Default until its latest start (`net_at`), then
    next trip takes over with the energy it was given (`net_kwh`). "tight" before that start was a false alarm in the afternoon."""

    DEP = MON_7 + timedelta(hours=10)                       # 17:00
    P = s.Promise(DEP, 80.0)

    def test_no_tight_before_the_latest_start_that_covers_it(self):
        now = self.DEP - timedelta(hours=1, minutes=30)     # 10 kWh missing, 9.9 kWh would be "tight"
        net_at = self.DEP - timedelta(minutes=75)           # 15:45
        args = dict(charging=False, can_speed_up=True, trip=False)
        self.assertEqual(chk(now, self.P, 80.0, soc_missing(10.0, 80.0), **args).reason, "tight")   # as before without it
        self.assertIsNone(chk(now, self.P, 80.0, soc_missing(10.0, 80.0), net_at=net_at, net_kwh=10.0, **args))

    def test_tight_when_the_latest_start_has_passed_or_is_short(self):
        now = self.DEP - timedelta(hours=1, minutes=30)
        args = dict(charging=False, can_speed_up=True, trip=False)
        self.assertEqual(chk(now, self.P, 80.0, soc_missing(10.0, 80.0), net_at=now, net_kwh=10.0, **args).reason, "tight")
        self.assertEqual(chk(now, self.P, 80.0, soc_missing(10.0, 80.0), net_at=self.DEP - timedelta(minutes=75), net_kwh=5.0,
                             **args).reason, "tight")

    def test_a_stall_and_a_fallen_target_still_count(self):
        now = self.DEP - timedelta(hours=1, minutes=30)
        net = dict(net_at=self.DEP - timedelta(minutes=75), net_kwh=10.0)
        self.assertEqual(chk(now, self.P, 80.0, soc_missing(10.0, 80.0), stalled=15, **net).reason, "stalled")
        self.assertEqual(chk(now, self.P, 70.0, soc_missing(10.0, 80.0), **net).reason, "target_fell")


class DoneTests(unittest.TestCase):
    def test_ends(self):
        p = s.Promise(MON_7, 100.0)
        self.assertFalse(s.charge_now_done(MON_7 - timedelta(hours=1), p, 80.0, True))
        self.assertTrue(s.charge_now_done(MON_7 - timedelta(hours=1), p, 99.5, True))
        self.assertTrue(s.charge_now_done(MON_7 - timedelta(hours=1), p, 100.0 - s.DONE_MARGIN, True))
        self.assertFalse(s.charge_now_done(MON_7 - timedelta(hours=1), p, 100.0 - s.DONE_MARGIN - 0.5, True))
        self.assertTrue(s.charge_now_done(MON_7, p, 80.0, True))
        self.assertTrue(s.charge_now_done(MON_7 - timedelta(hours=1), p, 80.0, False))
        self.assertTrue(s.charge_now_done(MON_7 - timedelta(hours=1), None, 80.0, True))


class TextTests(unittest.TestCase):
    def test_both_languages(self):
        a = s.Alarm("target_fell", 52.8, 100.0, 28.0, 2.5)
        title, msg = s.alarm_text("de", a, "Auto")
        self.assertIn("lädt jetzt", title)
        self.assertIn("2 h 30 min", msg)
        self.assertIn("52,8 kWh", msg)
        self.assertIn("Sicherheitsprüfung: das geplante", msg)
        title, msg = s.alarm_text("en", a, "Car")
        self.assertIn("charging now", title)

    def test_the_sentence_keeps_its_full_stop(self):
        _title, msg = s.alarm_text("de", s.Alarm("target_fell", 52.8, 100.0, 28.0, 2.5), "Auto")
        self.assertIn("zugesagt. Es fehlen noch 52,8 kWh", msg)

    def test_says_so_when_the_wallbox_was_not_switched(self):
        a = s.Alarm("tight", 20.0, 80.0, 50.0, 1.5)
        title, msg = s.alarm_text("de", a, "Auto", switched=False)
        self.assertIn("bitte Laden starten", title)
        self.assertIn("konnte die Wallbox nicht", msg)
        self.assertNotIn("hat auf", msg)
        title, msg = s.alarm_text("en", a, "Car", switched=False)
        self.assertIn("please start charging", title)
        self.assertIn("could not switch", msg)

    def test_says_so_when_the_wallbox_is_not_reachable(self):
        # field 17.12.2026: the wallbox was unavailable, "could not switch" sounded like a fault of Plugwhen
        a = s.Alarm("tight", 20.0, 80.0, 50.0, 1.5)
        title, msg = s.alarm_text("de", a, "Auto", switched=False, unreachable=True)
        self.assertIn("Wallbox nicht erreichbar", title)
        self.assertIn("Sicherheitsprüfung:", msg)
        self.assertIn("nicht erreichbar", msg)
        self.assertNotIn("konnte die Wallbox nicht", msg)
        title, msg = s.alarm_text("en", a, "Car", switched=False, unreachable=True)
        self.assertIn("wallbox not reachable", title)
        self.assertIn("not reachable", msg)
        self.assertNotIn("could not switch", msg)
        # switched wins: then the wallbox was reachable after all
        title, _msg = s.alarm_text("de", a, "Auto", switched=True, unreachable=True)
        self.assertIn("lädt jetzt", title)


class PlugUnknownTests(unittest.TestCase):
    """Field 17.12.2026 15:59: the car was on the road (plugged False all afternoon), the wallbox went unavailable for 28 s one
    minute before a departure at 16:00. "Plugged unknown" was taken like "plugged in": a new promise, "tight", a false alarm."""

    DEP = datetime(2026, 12, 17, 16, 0, tzinfo=TZ)

    def test_a_gap_after_an_unplugged_afternoon_makes_no_promise(self):
        p = None
        now = datetime(2026, 12, 17, 13, 0, tzinfo=TZ)
        while now < self.DEP - timedelta(minutes=1):
            p = s.update_promise(p, self.DEP, 83.0, False, now, plug_source=True)
            self.assertIsNone(p)
            now += timedelta(minutes=1)
        p = s.update_promise(p, self.DEP, 83.0, None, now, plug_source=True)   # 15:59: the wallbox is not readable
        self.assertIsNone(p)
        self.assertIsNone(chk(now, p, 83.0, 40.0, plugged=None))

    def test_a_promise_made_while_plugged_stays_unchanged_and_may_still_alarm(self):
        now = self.DEP - timedelta(hours=2)
        p = s.update_promise(None, self.DEP, 83.0, True, now, plug_source=True)
        self.assertEqual(p, s.Promise(self.DEP, 83.0))
        later = self.DEP - timedelta(minutes=30)
        q = s.update_promise(p, self.DEP, 95.0, None, later, plug_source=True)   # not raised while unknown either
        self.assertEqual(q, p)
        a = chk(later, q, 83.0, 40.0, plugged=None)
        self.assertIsNotNone(a)   # as before: a car that may be plugged in is not given up
        self.assertEqual(a.reason, "tight")

    def test_without_any_plug_source_as_before(self):
        now = self.DEP - timedelta(hours=2)
        self.assertEqual(s.update_promise(None, self.DEP, 83.0, None, now), s.Promise(self.DEP, 83.0))
        self.assertEqual(s.update_promise(None, self.DEP, 83.0, None, now, plug_source=False), s.Promise(self.DEP, 83.0))

    def test_a_new_departure_while_unknown_makes_no_new_promise(self):
        p = s.Promise(self.DEP, 83.0)
        now = self.DEP - timedelta(hours=1)
        tomorrow = self.DEP + timedelta(days=1)
        self.assertEqual(s.update_promise(p, tomorrow, 50.0, None, now, plug_source=True), p)
        self.assertEqual(s.update_promise(p, tomorrow, 50.0, None, now, still_expected=False, plug_source=True), p)
        earlier = self.DEP - timedelta(minutes=30)   # an earlier departure is not believed while the plug is unknown either
        self.assertEqual(s.update_promise(p, earlier, 90.0, None, now - timedelta(hours=1), plug_source=True), p)

    def test_a_past_promise_goes_while_unknown(self):
        p = s.Promise(self.DEP, 83.0)
        after = self.DEP + s.SAME_DEPARTURE
        self.assertIsNone(s.update_promise(p, self.DEP + timedelta(days=1), 50.0, None, after, plug_source=True))

    def test_known_again_works_as_before(self):
        p = s.update_promise(None, self.DEP, 83.0, None, self.DEP - timedelta(hours=1), plug_source=True)
        self.assertIsNone(p)
        p = s.update_promise(p, self.DEP, 83.0, True, self.DEP - timedelta(minutes=50), plug_source=True)
        self.assertEqual(p, s.Promise(self.DEP, 83.0))


if __name__ == "__main__":
    unittest.main()
