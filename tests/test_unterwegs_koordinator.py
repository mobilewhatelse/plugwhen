"""0.10.3 "Auto unterwegs" im Koordinator (Fund vom 25.11.2026): der Zustand je Auto aus Stecker und Kilometerstand, der Vorrang
des Standorts (Feld "presence"), die Erinnerung "Bitte anstecken" kommt nicht, solange das Auto unterwegs ist, und ein Neustart
behÃ¤lt den Zustand (Speicher der Steckzeiten, fehlende Felder = wie bisher). Nichts davon Ã¤ndert Plan oder Wallbox.

Home Assistant ist fÃ¼r die Tests nicht installiert: dessen Module werden wie in test_zustimmung.py durch Platzhalter ersetzt."""

from __future__ import annotations

import asyncio
import json
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_zustimmung as tzm  # noqa: E402

TZ = timezone(timedelta(hours=1))
DEP = datetime(2026, 11, 25, 23, 30, tzinfo=TZ)


def setUpModule():
    tzm.setUpModule()


def tearDownModule():
    tzm.tearDownModule()


def at(hour: int, minute: int = 0, day: int = 25) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=TZ)


def co():
    return tzm.mods["coordinator"]


class States:
    def __init__(self, values: dict[str, str]):
        self.values = values

    def get(self, eid):
        if eid not in self.values:
            return None
        return types.SimpleNamespace(state=self.values[eid], attributes={}, last_changed=at(0))


def plug(odo: dict, states: dict | None = None):
    """The coordinator without set-up; `odo` = {"km": value of the odometer} (changed by the test)."""
    p = tzm.plug()
    p.hass = types.SimpleNamespace(states=States(states or {}), config=types.SimpleNamespace(language="de"))
    p._float = lambda eid: {"sensor.odo": odo.get("km"), "sensor.odo_b": odo.get("b")}.get(eid)
    p._unit = lambda eid: "km"
    p._plug_store = tzm.Store()
    p._sent = {}
    p._store = tzm.Store()
    p._store_data = lambda: {}
    p.out = []

    async def deliver(v, services, title, message, key):
        p.out.append((key, message))
        co().remember_sent(p._sent.setdefault(v.sub_id, []), key, co().SENT_KEEP)
        return True
    p._deliver = deliver
    return p


def car(sub="a", presence=None):
    cfg = {co().V_ODOMETER: "sensor.odo", co().V_NOTIFY: "notify.handy", co().V_CAPACITY: 60}
    if presence:
        cfg[co().V_PRESENCE] = presence
    v = co().Vehicle(sub, "Auto", cfg)
    return v


def look(p, v, now, plugged):
    v.plugged = plugged
    p.vehicles = getattr(p, "vehicles", None) or {v.sub_id: v}
    p._track_where(v, now)
    return p.location(v, now)


def warn(p, v, now):
    """The car is short for the trip at 23:30 and not plugged in: the warning 'plug in'."""
    need = sys.modules[f"{tzm.PKG}.need"].Need(km=80.0, kwh=16.0, target_soc=70.0, charge_kwh=12.0, reachable=True, source="learned")
    v.departure, v.soc, v.need = DEP, 40.0, need
    v.notice = sys.modules[f"{tzm.PKG}.notice"].check_ready(need, 40.0, plugged=v.plugged, charging=False,
                                                            hours_to_departure=(DEP - now).total_seconds() / 3600.0, charge_kw_max=11.0)
    asyncio.run(p._send_ready(v, now))


class TrackTests(unittest.TestCase):
    def test_trip_in_the_morning_and_back(self):
        odo = {"km": 12000.0}
        p, v = plug(odo), car()
        self.assertEqual(look(p, v, at(6), True)["state"], "home")
        self.assertIsNone(look(p, v, at(7, 45), False)["state"])
        odo["km"] = 12014.0
        self.assertEqual(look(p, v, at(8, 3), False)["state"], "driving")
        self.assertEqual(look(p, v, at(8, 51), False)["state"], "away")
        self.assertGreater(p._plug_store.saves, 0)   # kept for a restart
        self.assertEqual(look(p, v, at(18), True)["state"], "home")

    def test_no_odometer(self):
        odo = {"km": None}
        p, v = plug(odo), car()
        look(p, v, at(6), True)
        self.assertIsNone(look(p, v, at(9), False)["state"])

    def test_a_failing_look_never_breaks(self):
        p, v = plug({"km": 1.0}), car()
        p._float = None   # broken: the display only, the planning must not notice
        p._track_where(v, at(8))
        self.assertEqual(v.where, {})

    def test_restart_during_the_trip(self):
        odo = {"km": 12000.0}
        p, v = plug(odo), car()
        look(p, v, at(6), True)
        odo["km"] = 12014.0
        look(p, v, at(8, 3), False)
        stored = json.loads(json.dumps(p._plug_data()))
        self.assertIn("vehicles", stored)
        q, w = plug(odo), car()
        q.vehicles = {w.sub_id: w}
        q._restore_where(stored)
        w.plugged = None   # after the restart the plug sensor has no state yet
        self.assertEqual(q.location(w, at(9))["state"], "away")

    def test_an_old_store_is_today(self):
        for old in ({"vehicles": {"a": []}}, {}, {"where": "x"}, {"where": {"a": "x"}}):
            q, w = plug({"km": None}), car()
            q.vehicles = {w.sub_id: w}
            q._restore_where(old)
            w.plugged = False
            self.assertIsNone(q.location(w, at(9))["state"], old)

    def test_several_cars(self):
        odo = {"km": 12000.0, "b": 30000.0}
        p = plug(odo)
        a, b = car("a"), car("b")
        b.cfg[co().V_ODOMETER] = "sensor.odo_b"
        p.vehicles = {"a": a, "b": b}
        for v in (a, b):
            look(p, v, at(6), True)
            look(p, v, at(7, 45), False)
        odo["km"] = 12014.0
        self.assertEqual((look(p, a, at(8, 51), False)["state"], look(p, b, at(8, 51), False)["state"]), ("driving", None))
        self.assertEqual(set(p._plug_data()["where"]), {"a", "b"})


class PresenceTests(unittest.TestCase):
    def test_the_tracker_wins(self):
        odo = {"km": 12000.0}
        p, v = plug(odo, {"device_tracker.auto": "home"}), car(presence="device_tracker.auto")
        look(p, v, at(6), True)
        odo["km"] = 12014.0
        self.assertEqual(look(p, v, at(8, 51), False)["source"], "presence")
        self.assertTrue(p._home(v, at(8, 51)))
        p.hass.states.values["device_tracker.auto"] = "not_home"
        self.assertFalse(p._home(v, at(8, 51)))
        p.hass.states.values["device_tracker.auto"] = "unavailable"   # not known: the signals (shown only)
        self.assertEqual(p.location(v, at(8, 51))["source"], "odometer")
        self.assertIsNone(p._home(v, at(8, 51)))   # the odometer alone never holds a reminder back


class ReminderTests(unittest.TestCase):
    def test_away_by_the_odometer_alone_still_reminds(self):
        """Decision 29.11.2026 (keep the safety net): away only by the odometer is shown, but "Bitte anstecken" and the
        evening reminder are sent as in 0.10.2 - the car may well be parked at home unplugged."""
        odo = {"km": 12000.0}
        p, v = plug(odo), car()
        look(p, v, at(6), True)
        odo["km"] = 12014.0
        self.assertEqual(look(p, v, at(8, 3), False)["state"], "driving")
        warn(p, v, at(19, 0))
        self.assertEqual(len(p.out), 1)
        self.assertIn("Bitte anstecken", p.out[0][1])

    def test_no_plug_in_reminder_while_the_tracker_says_away(self):
        odo = {"km": 12000.0}
        p, v = plug(odo, {"device_tracker.auto": "not_home"}), car(presence="device_tracker.auto")
        look(p, v, at(6), True)
        odo["km"] = 12014.0
        look(p, v, at(8, 3), False)
        warn(p, v, at(19, 0))
        self.assertEqual(p.out, [])   # the location says not at home: "Bitte anstecken" waits
        look(p, v, at(19, 5), True)   # plugged in at home: nothing to warn about
        warn(p, v, at(19, 6))
        self.assertEqual(p.out, [])

    def test_unplugged_at_home_reminder_as_before(self):
        odo = {"km": 12000.0}
        p, v = plug(odo), car()
        look(p, v, at(6), True)
        look(p, v, at(17), False)   # unplugged, not driven
        warn(p, v, at(19, 0))
        self.assertEqual(len(p.out), 1)
        self.assertIn("Bitte anstecken", p.out[0][1])

    def test_urgent_warnings_still_come(self):
        odo = {"km": 12000.0}
        p, v = plug(odo), car()
        look(p, v, at(6), True)
        odo["km"] = 12014.0
        look(p, v, at(8, 3), False)
        need = sys.modules[f"{tzm.PKG}.need"].Need(km=900.0, kwh=180.0, target_soc=100.0, charge_kwh=40.0, reachable=False,
                                                   source="calendar")
        v.departure, v.soc, v.need = DEP, 40.0, need
        v.notice = sys.modules[f"{tzm.PKG}.notice"].check_ready(need, 40.0, plugged=False, charging=False,
                                                                hours_to_departure=10.0, charge_kw_max=11.0)
        asyncio.run(p._send_ready(v, at(19, 0)))
        self.assertEqual(len(p.out), 1)

    def test_tracker_home_after_the_trip_reminds(self):
        """The car's tracker says home: the reminder as before, though the odometer rose."""
        odo = {"km": 12000.0}
        p, v = plug(odo, {"device_tracker.auto": "home"}), car(presence="device_tracker.auto")
        look(p, v, at(6), True)
        odo["km"] = 12014.0
        look(p, v, at(8, 3), False)
        warn(p, v, at(19, 0))
        self.assertEqual(len(p.out), 1)


class NothingSwitchedTests(unittest.TestCase):
    def test_the_planning_does_not_read_the_location(self):
        """The location is only read by the reminder and the display: never by the plan, the evcc plan or the wallbox."""
        src = (Path(tzm.ROOT) / "coordinator.py").read_text(encoding="utf-8")
        users = [line.strip() for line in src.splitlines() if "self.location(" in line or "self._home(" in line]
        self.assertTrue(users)
        for line in users:
            self.assertTrue(line.startswith(("if presence_holds(", "loc = self.location(v, now)")) or "def " in line, line)


if __name__ == "__main__":
    unittest.main()
