"""Is the car on the road or parked away from home? (unterwegs.py, 0.10.3, field find of 25.11.2026)

Plugwhen has no location of the car. On 25.11.2026 the car left at 07:47 (14 km, back at 08:03 - but not at home) and the
dashboard said from 08:51 on "Heute nicht anstecken - Freitag laden" as if the car stood next to the wallbox. Now: unplugged and
the odometer higher than at the last plug-in = away, until it is plugged in again. A location (device_tracker of the car, or the
phone/person in the field "presence") wins. Scenarios: a trip in the morning and parking elsewhere, coming back and plugging in,
a restart during the trip (the state from the store), no odometer, a tracker, several cars."""

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import unterwegs as uw  # noqa: E402

TZ = timezone(timedelta(hours=1))


def at(hour: int, minute: int = 0, day: int = 25) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=TZ)


def run(steps, state=None, presence=None):
    """steps = [(time, plugged, odometer)], returns (state, location after the last step)."""
    loc = None
    for t, plugged, odo in steps:
        state = uw.step(state, t, plugged=plugged, odometer_km=odo)
        loc = uw.location(state, t, plugged=plugged, presence=presence)
    return state, loc


class MorningTripTests(unittest.TestCase):
    def test_the_25th_of_november(self):
        """Plugged in overnight (12 000 km), unplugged 07:45, driven 07:47-08:03 (14 km), parked elsewhere."""
        state, loc = run([(at(6, 0), True, 12000.0), (at(7, 45), False, 12000.0)])
        self.assertEqual(loc["state"], None)    # unplugged, not driven yet: nothing known, as before
        state, loc = run([(at(7, 55), False, 12006.0)], state)
        self.assertEqual((loc["state"], loc["source"]), ("driving", "odometer"))
        state, loc = run([(at(8, 3), False, 12014.0)], state)
        self.assertEqual(loc["state"], "driving")
        state, loc = run([(at(8, 51), False, 12014.0)], state)
        self.assertEqual((loc["state"], loc["source"]), ("away", "odometer"))
        self.assertEqual(loc["since"], at(7, 55).isoformat())
        self.assertFalse(uw.home_of(loc))
        state, loc = run([(at(17, 0), False, 12014.0)], state)   # still parked, still not plugged in: away
        self.assertEqual(loc["state"], "away")

    def test_back_and_plugged_in_is_home(self):
        state, _ = run([(at(6, 0), True, 12000.0), (at(7, 45), False, 12000.0), (at(8, 3), False, 12014.0)])
        state, loc = run([(at(17, 30), False, 12028.0)], state)   # came home, not plugged in yet: still counted as away
        self.assertEqual(loc["state"], "driving")
        state, loc = run([(at(18, 0), True, 12028.0)], state)
        self.assertEqual((loc["state"], loc["source"]), ("home", "plug"))
        self.assertTrue(uw.home_of(loc))
        self.assertEqual(state, {"ref": 12028.0, "last": 12028.0})
        state, loc = run([(at(7, 40, 26), False, 12028.0)], state)   # next morning unplugged, not driven yet
        self.assertIsNone(loc["state"])

    def test_moved_on_the_drive_is_no_trip(self):
        """Less than MIN_KM (the car moved in front of the house, a rounding of the cloud): not away."""
        _state, loc = run([(at(6, 0), True, 12000.0), (at(7, 0), False, 12000.4), (at(7, 10), False, 12000.9)])
        self.assertIsNone(loc["state"])

    def test_unplugged_without_driving_stays_as_before(self):
        _state, loc = run([(at(6, 0), True, 12000.0), (at(7, 0), False, 12000.0), (at(19, 0), False, 12000.0)])
        self.assertIsNone(loc["state"])
        self.assertIsNone(uw.home_of(loc))


class RestartTests(unittest.TestCase):
    def test_restart_during_the_trip(self):
        state, _ = run([(at(6, 0), True, 12000.0), (at(7, 45), False, 12000.0), (at(7, 55), False, 12006.0)])
        stored = json.loads(json.dumps(state))   # the store
        again, loc = run([(at(8, 30), None, None)], stored)   # after the restart nothing is known yet
        self.assertEqual(loc["state"], "away")
        again, loc = run([(at(8, 35), False, 12014.0)], again)
        self.assertEqual(loc["state"], "driving")
        again, loc = run([(at(9, 0), True, 12014.0)], again)
        self.assertEqual(loc["state"], "home")

    def test_an_old_or_broken_store_is_today(self):
        for old in (None, {}, "x", [], {"ref": "x", "away": "kaputt", "moved": 5}, {"away": None}):
            state = uw.step(old, at(8, 0), plugged=None, odometer_km=None)
            loc = uw.location(state, at(8, 0), plugged=None, presence=None)
            self.assertIsNone(loc["state"], old)
            self.assertIsNone(uw.home_of(loc), old)

    def test_store_with_unknown_fields_is_read(self):
        state = uw.step({"ref": 100.0, "last": 100.0, "new_field": 1}, at(8, 0), plugged=False, odometer_km=105.0)
        self.assertNotIn("new_field", state)
        self.assertEqual(uw.location(state, at(8, 0), plugged=False, presence=None)["state"], "driving")

    def test_first_start_with_the_car_away(self):
        """No reference yet (first run after the update): the odometer now is the reference, as before nothing is known."""
        state, loc = run([(at(8, 0), False, 12014.0)])
        self.assertIsNone(loc["state"])
        state, loc = run([(at(9, 0), False, 12030.0)], state)   # it drives on: away
        self.assertEqual(loc["state"], "driving")


class MissingSignalTests(unittest.TestCase):
    def test_no_odometer(self):
        _state, loc = run([(at(6, 0), True, None), (at(7, 45), False, None), (at(9, 0), False, None)])
        self.assertIsNone(loc["state"])

    def test_odometer_unavailable_for_a_while(self):
        state, _ = run([(at(6, 0), True, 12000.0), (at(7, 55), False, 12006.0)])
        state, loc = run([(at(8, 30), False, None)], state)
        self.assertEqual(loc["state"], "away")

    def test_no_plug_state_never_away(self):
        """Without a plug sensor (and without evcc) the coming home cannot be seen: nothing is derived, as before."""
        _state, loc = run([(at(6, 0), None, 12000.0), (at(8, 0), None, 12014.0), (at(9, 0), None, 12030.0)])
        self.assertIsNone(loc["state"])

    def test_odometer_going_back_is_a_new_reference(self):
        state, _ = run([(at(6, 0), True, 12000.0), (at(7, 55), False, 12006.0)])
        state, loc = run([(at(8, 0), False, 50.0)], state)   # another sensor, or miles read as km
        self.assertIsNone(loc["state"])
        self.assertEqual(state["ref"], 50.0)

    def test_bad_odometer_values(self):
        for bad in (float("nan"), float("inf"), "x"):
            state = uw.step({"ref": 100.0, "last": 100.0}, at(8, 0), plugged=False, odometer_km=bad)
            self.assertEqual(state, {"ref": 100.0, "last": 100.0}, bad)


class PresenceTests(unittest.TestCase):
    def test_tracker_home_wins(self):
        """The car's device_tracker says home: home, even though the odometer rose and it is not plugged in."""
        _state, loc = run([(at(6, 0), True, 12000.0), (at(8, 3), False, 12014.0)], presence=True)
        self.assertEqual((loc["state"], loc["source"]), ("home", "presence"))
        self.assertTrue(uw.home_of(loc))

    def test_tracker_away_wins(self):
        _state, loc = run([(at(6, 0), True, 12000.0), (at(7, 45), False, 12000.0)], presence=False)
        self.assertEqual((loc["state"], loc["source"]), ("away", "presence"))
        self.assertFalse(uw.home_of(loc))

    def test_tracker_away_while_driving(self):
        _state, loc = run([(at(6, 0), True, 12000.0), (at(7, 55), False, 12006.0)], presence=False)
        self.assertEqual((loc["state"], loc["source"]), ("driving", "presence"))

    def test_tracker_unknown_falls_back_to_the_signals(self):
        _state, loc = run([(at(6, 0), True, 12000.0), (at(8, 51), False, 12014.0)], presence=None)
        self.assertEqual(loc["source"], "odometer")

    def test_plugged_in_is_home_whatever_the_phone_says(self):
        _state, loc = run([(at(20, 0), True, 12000.0)], presence=False)   # the phone is out, the car at the wallbox
        self.assertEqual((loc["state"], loc["source"]), ("home", "plug"))


class SeveralCarsTests(unittest.TestCase):
    def test_each_car_on_its_own(self):
        a, _ = run([(at(6, 0), True, 12000.0), (at(7, 45), False, 12000.0)])
        b, _ = run([(at(6, 0), True, 30000.0), (at(7, 45), False, 30000.0)])
        a, la = run([(at(8, 51), False, 12014.0)], a)
        b, lb = run([(at(8, 51), False, 30000.0)], b)
        self.assertEqual((la["state"], lb["state"]), ("driving", None))
        self.assertNotEqual(a, b)


class HomeOfTests(unittest.TestCase):
    def test_values(self):
        self.assertEqual([uw.home_of({"state": s}) for s in ("home", "away", "driving", None)], [True, False, False, None])
        self.assertIsNone(uw.home_of(None))


if __name__ == "__main__":
    unittest.main()
