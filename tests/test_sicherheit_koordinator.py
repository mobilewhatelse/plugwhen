"""The safety check in the coordinator when the plug is not readable (field 17.12.2026 15:59).

The car was on the road all afternoon (plug sensor off). One minute before a learned departure at 16:00 every entity of the
wallbox was unavailable for 28 s: the plug read "unknown", a new promise (83 %) was made, "tight" switched to "charge now",
the wallbox could not be switched (unavailable) and both phones got "could not switch the wallbox": a false alarm.

Rule: a car with a plug source (plug sensor or evcc vehicle) that cannot be read right now makes no new promise; a promise made
while it was plugged in stays. A car without any plug source works as before.

Home Assistant is not installed for the unit tests: its modules are replaced by small stand-ins (test_zustimmung)."""

from __future__ import annotations

import asyncio
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_zustimmung as tzm  # noqa: E402

TZ = timezone(timedelta(hours=1))
DEP = datetime(2026, 12, 17, 16, 0, tzinfo=TZ)


def setUpModule():
    tzm.setUpModule()


def tearDownModule():
    tzm.tearDownModule()


def co():
    return tzm.mods["coordinator"]


def plug():
    p = tzm.plug()
    p.out, p.notes, p.diag = [], [], []
    p._sent = {}

    async def call(domain, service, data, blocking=False):
        p.notes.append((domain, service, data))
    p.hass = types.SimpleNamespace(config=types.SimpleNamespace(language="de"),
                                   services=types.SimpleNamespace(async_call=call))

    async def deliver(v, services, title, message, key):
        p.out.append((key, title, message))
        return True
    p._deliver = deliver
    p._remember_message = lambda v, message, kind="info": None
    p._diag_action = lambda v, now, text: p.diag.append(text)
    p.can_charge_now = lambda v: True
    p._mix_net_ahead = lambda v: (None, None)
    p._charge_kw = lambda v, caps, now: 11.0
    p._speed_up_possible = lambda v: True
    p._wallbox_decides_now = lambda v: False
    p.efficiency_of = lambda v: 0.9
    return p


def car(plug_sensor: bool = True, evcc: bool = False):
    cfg = {co().V_NOTIFY: "notify.handy", co().V_CAPACITY: 66}
    if plug_sensor:
        cfg[co().V_PLUGGED] = "binary_sensor.wallbox_stecker"
    if evcc:
        cfg[co().V_EVCC_VEHICLE] = "auto"
    v = co().Vehicle("a", "Auto", cfg)
    need = sys.modules[f"{tzm.PKG}.need"].Need(km=80.0, kwh=16.0, target_soc=83.0, charge_kwh=31.0, reachable=True,
                                                 source="learned")
    v.departure, v.departure_source, v.need, v.need_must, v.soc = DEP, "learned", need, need, 40.0
    return v


def minute(p, v, now, plugged):
    """One run as far as the safety check goes: promise, check, switching (not reachable: nothing switched), message."""
    v.plugged = plugged
    p._promise_step(v, now)
    asyncio.run(p._safety_step(v, now))
    if v.safety is not None:
        v.safety.setdefault("switched", False)   # the wallbox is unavailable: _direct_step could not switch it
    asyncio.run(p._safety_tell(v, now))


class FieldCase17Dec(unittest.TestCase):
    def test_unplugged_afternoon_then_a_gap_before_the_departure_no_alarm(self):
        p, v = plug(), car()
        now = datetime(2026, 12, 17, 13, 0, tzinfo=TZ)
        while now < DEP - timedelta(minutes=1):
            minute(p, v, now, False)
            now += timedelta(minutes=1)
        minute(p, v, now, None)                      # 15:59:43 the wallbox is unavailable, plug "unknown"
        minute(p, v, now + timedelta(seconds=28), None)
        self.assertIsNone(v.promise)
        self.assertIsNone(v.safety)
        self.assertEqual(p.out, [])
        self.assertEqual(p.notes, [])

    def test_evcc_vehicle_not_at_a_loadpoint_counts_as_a_source(self):
        p, v = plug(), car(plug_sensor=False, evcc=True)
        minute(p, v, DEP - timedelta(minutes=1), None)
        self.assertIsNone(v.promise)
        self.assertEqual(p.out, [])

    def test_promise_made_while_plugged_stays_and_still_alarms(self):
        p, v = plug(), car()
        minute(p, v, DEP - timedelta(hours=5), True)
        self.assertEqual(v.promise.target, 83.0)
        v.need_must = sys.modules[f"{tzm.PKG}.need"].Need(km=80.0, kwh=16.0, target_soc=95.0, charge_kwh=40.0, reachable=True,
                                                            source="learned")
        minute(p, v, DEP - timedelta(minutes=30), None)   # plug unknown: the promise is neither dropped nor raised
        self.assertEqual(v.promise.target, 83.0)
        self.assertIsNotNone(v.safety)                    # the alarm stays possible (as before)
        self.assertEqual(v.safety["reason"], "tight")
        self.assertEqual(len(p.out), 1)

    def test_the_message_says_the_wallbox_is_not_reachable(self):
        p, v = plug(), car()
        minute(p, v, DEP - timedelta(hours=5), True)
        v.plugged = None
        now = DEP - timedelta(minutes=30)
        p._promise_step(v, now)
        asyncio.run(p._safety_step(v, now))
        v.safety.update(switched=False, unreachable=True)   # as _direct_step marks an unavailable wallbox entity
        asyncio.run(p._safety_tell(v, now))
        self.assertEqual(len(p.out), 1)
        self.assertIn("Wallbox nicht erreichbar", p.out[0][1])
        self.assertIn("(nicht erreichbar)", p.diag[-1])

    def test_no_plug_source_at_all_as_before(self):
        p, v = plug(), car(plug_sensor=False)
        minute(p, v, DEP - timedelta(minutes=30), None)
        self.assertIsNotNone(v.promise)                   # without any source a promise is made (as before)
        self.assertIsNotNone(v.safety)


if __name__ == "__main__":
    unittest.main()
