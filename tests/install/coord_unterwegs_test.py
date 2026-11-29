"""Coordinator: the car on the road or away from home (0.10.3, field find of 25.11.2026).

* unplugged and the odometer higher than at the last plug-in: away until the next plug-in (no "please plug in" meanwhile);
* the location set for the car (field "presence") wins; unplugged without a trip: the reminder as before;
* a restart during the trip keeps the state (the store of the plug-in times), an old store means "not known" = as before;
* the plan does not read it.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co  # noqa: E402
from custom_components.plugwhen.need import Need  # noqa: E402
from custom_components.plugwhen.notice import check_ready  # noqa: E402

TZ = timezone(timedelta(hours=1))
DEP = datetime(2026, 11, 25, 23, 30, tzinfo=TZ)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, 25, hour, minute, tzinfo=TZ)


class States:
    def __init__(self, values):
        self.values = values

    def get(self, eid):
        return SimpleNamespace(state=self.values[eid]) if eid in self.values else None


def plugwhen(odo: dict, states: dict | None = None) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.hass = SimpleNamespace(config=SimpleNamespace(language="de"), states=States(states or {}))
    p._sent = {}
    p._store = SimpleNamespace(async_delay_save=lambda *a, **k: None)
    p.saves = 0

    def save(*a, **k):
        p.saves += 1
    p._plug_store = SimpleNamespace(async_delay_save=save)
    p._float = lambda eid: odo.get("km") if eid == "sensor.odo" else None
    p._unit = lambda eid: "km"
    p.out = []

    async def deliver(v, services, title, message, key):
        p.out.append(message)
        co.remember_sent(p._sent.setdefault(v.sub_id, []), key, co.SENT_KEEP)
        return True
    p._deliver = deliver
    return p


def car(presence: str | None = None) -> co.Vehicle:
    cfg = {co.V_CAPACITY: 60, co.V_CHARGE_MAX: 11, co.V_NOTIFY: "notify.phone", co.V_ODOMETER: "sensor.odo"}
    if presence:
        cfg[co.V_PRESENCE] = presence
    return co.Vehicle("sub", "Auto", cfg)


def look(p, v, now, plugged):
    v.plugged = plugged
    p.vehicles = {v.sub_id: v}
    p._track_where(v, now)
    return p.location(v, now)["state"]


def warn(p, v, now):
    v.departure, v.soc = DEP, 40.0
    v.need = Need(km=80.0, kwh=16.0, target_soc=70.0, charge_kwh=12.0, reachable=True, source="learned")
    v.notice = check_ready(v.need, v.soc, plugged=v.plugged, charging=False,
                           hours_to_departure=(DEP - now).total_seconds() / 3600.0, charge_kw_max=11.0)
    asyncio.run(p._send_ready(v, now))


class AwayTests(unittest.TestCase):
    def test_trip_and_parked_elsewhere_shown_but_still_reminded(self):
        """Away only by the odometer: shown, the reminder comes as in 0.10.2 (decision 29.11.2026)."""
        odo = {"km": 12000.0}
        p, v = plugwhen(odo), car()
        self.assertEqual(look(p, v, at(6), True), "home")
        odo["km"] = 12014.0
        self.assertEqual(look(p, v, at(8, 3), False), "driving")
        self.assertEqual(look(p, v, at(8, 51), False), "away")
        warn(p, v, at(19))
        self.assertEqual(len(p.out), 1)
        self.assertEqual(look(p, v, at(19, 30), True), "home")

    def test_tracker_not_home_holds_the_reminder(self):
        odo = {"km": 12000.0}
        p, v = plugwhen(odo, {"device_tracker.car": "not_home"}), car("device_tracker.car")
        look(p, v, at(6), True)
        self.assertEqual(look(p, v, at(8, 51), False), "away")
        warn(p, v, at(19))
        self.assertEqual(p.out, [])

    def test_unplugged_at_home_as_before(self):
        odo = {"km": 12000.0}
        p, v = plugwhen(odo), car()
        look(p, v, at(6), True)
        look(p, v, at(17), False)
        warn(p, v, at(19))
        self.assertEqual(len(p.out), 1)
        self.assertIn("Bitte anstecken", p.out[0])

    def test_the_tracker_wins(self):
        odo = {"km": 12000.0}
        p, v = plugwhen(odo, {"device_tracker.car": "home"}), car("device_tracker.car")
        look(p, v, at(6), True)
        odo["km"] = 12014.0
        self.assertEqual(look(p, v, at(8, 51), False), "home")
        warn(p, v, at(19))
        self.assertEqual(len(p.out), 1)

    def test_restart_during_the_trip(self):
        odo = {"km": 12000.0}
        p, v = plugwhen(odo), car()
        look(p, v, at(6), True)
        odo["km"] = 12006.0
        look(p, v, at(7, 55), False)
        self.assertGreater(p.saves, 0)
        stored = json.loads(json.dumps(p._plug_data()))
        q, w = plugwhen(odo), car()
        q.vehicles = {w.sub_id: w}
        q._restore_where(stored)
        self.assertEqual(q.location(w, at(9))["state"], "away")
        q._restore_where({"vehicles": {}})   # a store of 0.10.2: nothing known
        self.assertIsNone(q.location(w, at(9))["state"])


if __name__ == "__main__":
    unittest.main()
