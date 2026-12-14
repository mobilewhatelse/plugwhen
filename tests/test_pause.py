"""Pause for some hours (0.11.0) and the rule of the linked pause with the quarter-hour peak guard: pure logic.

The class FollowRuleTests holds the cases of the concept (KONZEPT_PAUSE_KOPPLUNG, section 3); they are the same in the guard."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from pause import OPTIONS, Pause, departure_at_risk, follow, until_for  # noqa: E402

TZ = timezone(timedelta(hours=1))
T0 = datetime(2027, 1, 4, 20, 0, tzinfo=TZ)


def iso(t):
    return t.isoformat() if t is not None else None


class PauseTests(unittest.TestCase):
    def test_options_are_hours(self):
        self.assertEqual(OPTIONS["off"], 0)
        self.assertEqual([OPTIONS[k] for k in ("1h", "2h", "4h", "8h", "24h")], [1, 2, 4, 8, 24])

    def test_until(self):
        self.assertIsNone(until_for(T0, "off"))
        self.assertEqual(until_for(T0, "2h"), T0 + timedelta(hours=2))
        self.assertIsNone(until_for(T0, "unknown"))

    def test_until_counts_real_hours_over_the_clock_change(self):
        # review 05.12.2026, A4: wall-clock hours made 8 h a 7 h pause in spring and 9 h in autumn, 24 h even 25 h ("at most a day")
        from zoneinfo import ZoneInfo
        vie = ZoneInfo("Europe/Vienna")
        for now in (datetime(2027, 3, 27, 22, 0, tzinfo=vie), datetime(2027, 10, 30, 22, 0, tzinfo=vie)):
            for option, hours in (("8h", 8), ("24h", 24), ("1h", 1)):
                until = until_for(now, option)
                real = until.astimezone(timezone.utc) - now.astimezone(timezone.utc)
                self.assertEqual(real, timedelta(hours=hours), (now, option))
                self.assertEqual(until.tzinfo, vie)

    def test_start_is_an_entry_by_hand(self):
        p = Pause()
        p.start(T0, "2h")
        self.assertEqual((p.until, p.set_at, p.source, p.option), (T0 + timedelta(hours=2), T0, "hand", "2h"))
        self.assertEqual(p.attributes(), {"pause_until": iso(T0 + timedelta(hours=2)), "pause_set_at": iso(T0),
                                          "pause_source": "hand"})

    def test_active_until_the_time_then_ends_once(self):
        p = Pause()
        p.start(T0, "1h")
        self.assertTrue(p.active(T0 + timedelta(minutes=59)))
        self.assertIsNone(p.expire(T0 + timedelta(minutes=59)))
        self.assertFalse(p.active(T0 + timedelta(hours=1)))
        self.assertEqual(p.expire(T0 + timedelta(hours=1, seconds=5)), "expired")
        self.assertIsNone(p.expire(T0 + timedelta(hours=2)))   # only once
        self.assertFalse(p.active(T0 + timedelta(hours=2)))
        self.assertEqual((p.set_at, p.source), (T0, "hand"))   # kept: the other side must not follow back

    def test_end_by_hand_is_an_entry_too(self):
        p = Pause()
        p.start(T0, "4h")
        later = T0 + timedelta(minutes=10)
        self.assertTrue(p.cancel(later))
        self.assertFalse(p.active(later))
        self.assertEqual((p.until, p.set_at, p.source, p.option), (None, later, "hand", "off"))
        self.assertFalse(p.cancel(later))   # nothing to end

    def test_restart_goes_on(self):
        p = Pause()
        p.start(T0, "4h")
        q = Pause.from_dict(p.to_dict())
        self.assertEqual(q.state(), p.state())
        self.assertTrue(q.active(T0 + timedelta(hours=3)))
        self.assertFalse(q.active(T0 + timedelta(hours=5)))
        self.assertEqual(q.expire(T0 + timedelta(hours=5)), "expired")

    def test_broken_store(self):
        for bad in (None, {}, {"until": "x"}, {"until": 5}, "text", {"until": "2027-01-04T20:00:00"}):   # the last: no time zone
            p = Pause.from_dict(bad)
            self.assertFalse(p.active(T0 - timedelta(hours=1)))
        p = Pause.from_dict({"until": iso(T0), "set_at": 3, "source": "x"})   # a readable end stays, the rest is dropped
        self.assertEqual((p.until, p.set_at, p.source), (T0, None, None))

    def test_remaining_minutes(self):
        p = Pause()
        self.assertIsNone(p.remaining_min(T0))
        p.start(T0, "2h")
        self.assertEqual(p.remaining_min(T0 + timedelta(minutes=30)), 90)

    def test_followed_pause_shows_the_closest_option(self):
        p = Pause()
        p.adopt(T0 + timedelta(hours=8), T0, "partner")
        self.assertEqual((p.option, p.source), ("8h", "partner"))
        p.adopt(T0 + timedelta(hours=3), T0, "partner")
        self.assertIn(p.option, ("2h", "4h"))
        p.adopt(None, T0 + timedelta(hours=1), "partner")
        self.assertEqual(p.option, "off")


class DepartureAtRiskTests(unittest.TestCase):
    """Review 01.12.2026, fund 4: a pause that reaches over the latest start of a departure with a need is told (the pause gives
    next trip back, the safety check rests). 20:00 + 10 h, departure 07:00, 20 kWh at 11 kW: the latest start 05:11 is in it."""

    def test_the_example(self):
        dep = T0 + timedelta(hours=11)
        self.assertTrue(departure_at_risk(T0, T0 + timedelta(hours=10), dep, 20.0, 11.0))
        self.assertFalse(departure_at_risk(T0, T0 + timedelta(hours=8), dep, 20.0, 11.0))   # over before the latest start
        self.assertTrue(departure_at_risk(T0, T0 + timedelta(hours=9), dep - timedelta(hours=1), 20.0, 11.0))

    def test_safety_margin_and_start_lead_count_like_the_safety_net(self):
        # review 01.12.2026, fund D: departure 07:00, 20 kWh at 11 kW (latest start 05:11), the safety net takes over at 04:51
        dep = T0 + timedelta(hours=11)
        self.assertTrue(departure_at_risk(T0, T0 + timedelta(hours=9), dep, 20.0, 11.0))        # until 05:00: margin
        self.assertFalse(departure_at_risk(T0, T0 + timedelta(hours=8, minutes=50), dep, 20.0, 11.0))   # until 04:50
        self.assertTrue(departure_at_risk(T0, T0 + timedelta(hours=8, minutes=50), dep, 20.0, 11.0, lead_min=15))   # start lead

    def test_nothing_to_tell(self):
        dep = T0 + timedelta(hours=11)
        self.assertFalse(departure_at_risk(T0, T0 + timedelta(hours=8), dep, 0.5, 11.0))     # nothing to charge
        self.assertFalse(departure_at_risk(T0, T0 + timedelta(hours=8), None, 20.0, 11.0))
        self.assertFalse(departure_at_risk(T0, None, dep, 20.0, 11.0))
        self.assertFalse(departure_at_risk(T0, T0 + timedelta(hours=8), T0 - timedelta(minutes=1), 20.0, 11.0))   # past
        self.assertFalse(departure_at_risk(T0, T0 + timedelta(hours=8), dep, 20.0, 0.0))
        self.assertFalse(departure_at_risk(T0, T0 + timedelta(hours=8), dep, None, 11.0))


class FollowRuleTests(unittest.TestCase):
    """follow(own, partner) -> (until, set_at, source) | None, the same cases in both integrations."""

    def test_partner_set_later_follow(self):
        own = (None, None, None)
        partner = (iso(T0 + timedelta(hours=2)), iso(T0), "hand")
        self.assertEqual(follow(own, partner), (T0 + timedelta(hours=2), T0, "partner"))

    def test_partner_set_earlier_nothing(self):
        own = (T0 + timedelta(hours=1), T0, "hand")
        partner = (iso(T0 + timedelta(hours=4)), iso(T0 - timedelta(minutes=5)), "hand")
        self.assertIsNone(follow(own, partner))

    def test_same_set_at_nothing_no_echo(self):
        own = (T0 + timedelta(hours=2), T0, "hand")
        partner = (iso(T0 + timedelta(hours=2)), iso(T0), "partner")
        self.assertIsNone(follow(own, partner))

    def test_partner_ended_follow_and_end(self):
        own = (T0 + timedelta(hours=2), T0, "hand")
        ended = T0 + timedelta(minutes=30)
        self.assertEqual(follow(own, (None, iso(ended), "hand")), (None, ended, "partner"))

    def test_own_pause_active_partner_newer_with_another_end(self):
        own = (T0 + timedelta(hours=8), T0, "hand")
        partner = (iso(T0 + timedelta(hours=2)), iso(T0 + timedelta(minutes=10)), "hand")
        self.assertEqual(follow(own, partner), (T0 + timedelta(hours=2), T0 + timedelta(minutes=10), "partner"))

    def test_no_partner_or_link_off_nothing(self):
        self.assertIsNone(follow((None, None, None), None))

    def test_invalid_or_null_time_nothing(self):
        own = (None, T0 - timedelta(hours=1), "hand")
        for partner in ((iso(T0), None, "hand"), (iso(T0), "x", "hand"), ("x", iso(T0), "hand"), (iso(T0), 5, "hand"),
                        (iso(T0), "2027-01-04T20:00:00", "hand"), "text", (1, 2), ()):
            with self.subTest(partner=partner):
                self.assertIsNone(follow(own, partner))

    def test_expiry_both_at_until_without_a_message_of_the_following_side(self):
        a, b = Pause(), Pause()
        a.start(T0, "1h")
        b.adopt(*follow(b.state(), tuple(a.attributes().values())))
        self.assertEqual(b.until, a.until)
        end = T0 + timedelta(hours=1)
        self.assertEqual((a.expire(end), b.expire(end)), ("expired", "expired"))
        self.assertEqual((a.source, b.source), ("hand", "partner"))   # only the side with "hand" announces it
        self.assertIsNone(follow(b.state(), tuple(a.attributes().values())))   # after the end: no following back
        self.assertIsNone(follow(a.state(), tuple(b.attributes().values())))

    def test_restart_the_stored_state_stays(self):
        a, b = Pause(), Pause()
        a.start(T0, "4h")
        b.adopt(*follow(b.state(), tuple(a.attributes().values())))
        b2 = Pause.from_dict(b.to_dict())
        self.assertEqual(b2.state(), b.state())
        self.assertIsNone(follow(b2.state(), tuple(a.attributes().values())))

    def test_k4_a_partner_pause_is_at_most_one_day(self):
        # review 14.12.2026, K4: an end far away (an error on the other side) is cut to set_at + 24 h
        partner = (iso(T0 + timedelta(days=30)), iso(T0), "hand")
        self.assertEqual(follow((None, None, None), partner, T0), (T0 + timedelta(hours=24), T0, "partner"))

    def test_k4_a_set_at_in_the_future_is_not_followed(self):
        # else every own end (set_at = now) is older than the partner's and the pause could never be ended here
        partner = (iso(T0 + timedelta(hours=2)), iso(T0 + timedelta(hours=1)), "hand")
        self.assertIsNone(follow((None, None, None), partner, T0))
        self.assertIsNotNone(follow((None, None, None), (iso(T0 + timedelta(hours=2)), iso(T0 + timedelta(minutes=4)), "hand"),
                                    T0))                                           # a clock a little ahead: still followed


class TextTests(unittest.TestCase):
    """Texts of the pause, of "Charge now" and of "Charge done" (case 14: with and without sun share and battery, DE and EN)."""

    def test_pause_texts(self):
        from messages import pause_text

        self.assertIn("Pause bis 21:00", pause_text("de", "start", T0 + timedelta(hours=1)))
        self.assertIn("Pause until 21:00", pause_text("en", "start", T0 + timedelta(hours=1)))
        for kind in ("end", "cancel", "follow_end"):
            self.assertTrue(pause_text("de", kind) and pause_text("en", kind))
        self.assertIn("Wächter", pause_text("de", "follow_start", T0))

    def test_departure_text(self):
        from messages import pause_text

        de = pause_text("de", "departure", T0 + timedelta(hours=8), name="Auto", dep=T0 + timedelta(hours=11), kwh=20.0)
        self.assertIn("Auto", de)
        self.assertIn("07:00", de)
        self.assertIn("20,0 kWh", de)
        self.assertIn("04:00", de)
        en = pause_text("en", "departure", T0 + timedelta(hours=8), name="Car", dep=T0 + timedelta(hours=11), kwh=20.0)
        self.assertIn("20.0 kWh", en)

    def test_boost_texts(self):
        from messages import BOOST_TEXTS, boost_text

        self.assertEqual(set(BOOST_TEXTS["de"]), set(BOOST_TEXTS["en"]))
        self.assertIn("80 %", boost_text("de", "started", "Auto", 80.0))
        self.assertIn("Im Modus Lernen schaltet Plugwhen nicht", boost_text("de", "learn", "Auto"))
        self.assertIn("Pause läuft", boost_text("de", "pause", "Auto"))
        self.assertIn("learn mode", boost_text("en", "learn", "Car"))

    def test_done_texts(self):
        from messages import done_text

        self.assertEqual(done_text("de", "A", {"kwh": 18.4, "sun_pct": 62}, 85), ("Plugwhen · A", "Ladung fertig: 18,4 kWh, 62 % Sonne, Auto-Akku 85 %"))
        self.assertEqual(done_text("de", "A", {"kwh": 18.4})[1], "Ladung fertig: 18,4 kWh")
        self.assertEqual(done_text("en", "A", {"kwh": 18.4}, 85)[1], "Charge done: 18.4 kWh, car battery 85 %")
        self.assertEqual(done_text("en", "A", {"kwh": 3, "sun_pct": 100})[1], "Charge done: 3.0 kWh, 100 % sun")
        for bad in (None, "x", {}, {"kwh": "?"}, {"kwh": 1, "sun_pct": "x"}):
            self.assertIsNone(done_text("de", "A", bad))


if __name__ == "__main__":
    unittest.main()
