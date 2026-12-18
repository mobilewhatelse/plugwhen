"""Coordinator: B1 (review 15.12.2026) - "Laden unterbrochen" is judged by the state when the charge ended, not 15 minutes later
when the charge row closes (END_GRACE_S). Then the car may be gone, the need may be the next departure's (another target) and the
state of charge has fallen on the drive. Drives `_meter_step` minute by minute with the real ChargeLog.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co, ladeprotokoll as lp  # noqa: E402
from custom_components.plugwhen.need import Need  # noqa: E402

TZ = timezone(timedelta(hours=1))
T0 = datetime(2027, 1, 4, 5, 0, tzinfo=TZ)   # Monday 05:00
PLUG = "binary_sensor.wb_car"


def need(target: float) -> Need:
    return Need(km=100, kwh=22, target_soc=target, charge_kwh=10.0, reachable=True, source="learned")


def plugwhen(v: co.Vehicle, kw: dict) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.hass = SimpleNamespace(states=SimpleNamespace(get=lambda e: None), config=SimpleNamespace(language="de"),
                             config_entries=SimpleNamespace(async_get_entry=lambda eid: None))
    p.entry = SimpleNamespace(options={})
    p.protokoll = lp.Protokoll()
    p.vehicles = {v.sub_id: v}
    p._direct, p._messages, p._done_sent, p._sent = {}, {}, {}, {}
    p.evcc_state = None
    p.wallbox_control = lambda v: {}
    p._meter_ids = lambda v, now=None: {"charge": "sensor.wallbox_power"}
    p._charge_power = lambda v, ids, now: (kw["now"], kw.get("counter"))
    p._power = lambda eid: None
    p.wallbox_now = lambda v: None
    p._charge_info = lambda v, now: {"mode": "learn"}
    p.solar_factor = lambda: None
    p.solar_deduct_kw = lambda: 0.3
    p._raw_solar_kwh = lambda a, b: None
    p._save_protokoll = lambda now: None
    p._store = SimpleNamespace(async_delay_save=lambda *a, **k: None)
    return p


def car() -> co.Vehicle:
    v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: 60, co.V_PLUGGED: PLUG})
    v.plugged, v.charging = True, True
    return v


class EndTests(unittest.TestCase):
    def drive(self, plan) -> tuple[co.Plugwhen, co.Vehicle]:
        """plan(minute) -> (kw, plugged, soc, target); a step every minute until the row closed and 5 minutes more."""
        v = car()
        kw = {"now": 0.0, "counter": 100.0}
        p = plugwhen(v, kw)
        for m in range(0, 200):
            k, plugged, soc, target = plan(m)
            kw["now"] = k
            kw["counter"] += k / 60.0
            v.plugged, v.charging, v.soc, v.need = plugged, k > 0, soc, need(target) if target is not None else None
            p._meter_step(T0 + timedelta(minutes=m))
            if v.done_pending and m > 0:
                break
        return p, v

    def told(self, p: co.Plugwhen, v: co.Vehicle) -> list[dict]:
        asyncio.run(p._send_done(v, T0 + timedelta(hours=3)))
        return p._messages.get("sub", [])

    def test_next_trip_done_unplugged_at_the_departure_is_no_warning(self):
        # Mon 07:00 departure, target 60 %; next trip stops 06:57 at 59.5 %, unplugged 07:00, the row closes 07:12. By then the
        # need is Tuesday's (target 100 %) and the car has driven (58.9 %): before the fix "Laden unterbrochen" (orange)
        def plan(m):
            if m < 117:
                return 11.0, True, 40.0 + m / 6.0, 60.0
            if m < 120:
                return 0.0, True, 59.5, 60.0
            return 0.0, False, 58.9, 100.0
        p, v = self.drive(plan)
        self.assertEqual(len(v.done_pending), 1)
        self.assertEqual(v.done_pending[0][2]["end"], "done")
        self.assertEqual([x for x in self.told(p, v) if x.get("k") == "warn"], [])

    def test_wallbox_stops_plugged_below_the_target_then_unplugged_after_ten_minutes(self):
        def plan(m):
            if m < 60:
                return 11.0, True, 80.0 + m / 10.0, 100.0   # weekly full, the car's own limit stops at 86 %
            if m < 70:
                return 0.0, True, 86.0, 100.0
            return 0.0, False, 86.0, 100.0
        p, v = self.drive(plan)
        self.assertEqual(v.done_pending[0][2]["end"], "done")
        self.assertEqual([x for x in self.told(p, v) if x.get("k") == "warn"], [])

    def test_unplugged_in_the_middle_below_the_target_of_this_charge_is_a_warning(self):
        # the warning compares with the target of THIS charge (89.9 %), not with the next departure's (60 %) after unplugging
        def plan(m):
            if m < 60:
                return 11.0, True, 50.0 + m / 6.0, 89.9
            return 0.0, False, 59.8 if m == 60 else 58.4, 60.0   # unplugged at 59.8 %, then driven
        p, v = self.drive(plan)
        end = v.done_pending[0][2]
        self.assertEqual(end, {"end": "interrupted", "target": 89.9})
        msgs = self.told(p, v)
        self.assertEqual(msgs[0]["k"], "warn")
        self.assertEqual(msgs[0]["text"], "Laden unterbrochen: Auto abgesteckt, 60 % statt Ziel 90 %.")

    def test_unplugged_in_the_middle_at_the_target_is_done(self):
        def plan(m):
            if m < 60:
                return 11.0, True, 50.0 + m / 6.0, 59.5
            return 0.0, False, 59.8, 100.0
        p, v = self.drive(plan)
        self.assertEqual(v.done_pending[0][2]["end"], "done")

    def test_unknown_state_of_charge_or_need_is_done(self):
        for soc, target in ((None, 80.0), (50.0, None)):
            def plan(m, soc=soc, target=target):
                return (11.0, True, soc, target) if m < 30 else (0.0, False, soc, target)
            p, v = self.drive(plan)
            self.assertEqual(v.done_pending[0][2]["end"], "done", (soc, target))

    def test_the_safety_recharge_is_no_second_charge(self):
        # field 16.12.2026: charge done 06:35, row closed 06:51 ("charge done"), then the safety check's "charge now" for two
        # minutes - before the fix a second row and a second "charge done" at 07:11
        v = car()
        kw = {"now": 0.0, "counter": 100.0}
        p = plugwhen(v, kw)
        kwh0 = None
        for m in range(0, 140):
            if m < 60:
                k = 11.0
            elif m == 77:
                v.safety = {"reason": "tight", "since": "", "departure": ""}   # set by _safety_step after the row closed
                k = 0.0
            elif 78 <= m < 81:
                k = 11.0
            else:
                k = 0.0
            kw["now"] = k
            kw["counter"] += k / 60.0
            v.plugged, v.charging, v.soc, v.need = True, k > 0, 80.0 + min(m, 60) / 5.0, need(93.0)
            p._meter_step(T0 + timedelta(minutes=m))
            if v.done_pending and kwh0 is None:
                kwh0 = v.done_pending[0][0]["kwh"]                       # the first row as it was told
        rows = p.protokoll.car("sub")[0].rows
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(v.done_pending), 1)                         # only the first one
        self.assertAlmostEqual(rows[0]["kwh"], kwh0 + 11.0 * 2 / 60, delta=0.1)   # energy of both (the counter from the first sample)
        self.assertEqual(rows[0]["cont"], 1)

    # P1 (review 18.12.2026): a charge the safety check's "charge now" started continues the row before (merged). Before the
    # fix the coordinator dropped it without looking at its end: unplugged before the target -> no "Laden unterbrochen".
    def merged(self, last_soc: float, after: int = 200) -> tuple[co.Plugwhen, co.Vehicle, list]:
        """Plan charge 05:00-06:00 to 80 % (target 80, done, row closes ~06:14); 06:30 the safety check, 06:31-07:00 "charge now"
        towards 90 % (the need now), unplugged 07:01 at `last_soc`; steps until minute `after`."""
        v = car()
        v.cfg[co.V_NOTIFY] = "notify.phone"
        v.notify_done = True
        kw = {"now": 0.0, "counter": 100.0}
        p = plugwhen(v, kw)
        calls: list = []

        async def call(domain, name, data, blocking=False):
            calls.append(data)
        p.hass.services = SimpleNamespace(async_call=call)
        for m in range(0, after):
            if m < 60:
                k, plugged, soc, target = 11.0, True, 50.0 + m / 2.0, 80.0
            elif m < 90:
                k, plugged, soc, target = 0.0, True, 80.0, 80.0
            elif m <= 120:
                if m == 90:
                    v.safety = {"reason": "tight", "since": "", "departure": ""}
                k = 0.0 if m == 90 else 11.0
                plugged, soc, target = True, 80.0 + (m - 90) * (last_soc - 80.0) / 30.0, 90.0
            else:
                k, plugged, soc, target = 0.0, False, last_soc, 90.0
            kw["now"] = k
            kw["counter"] += k / 60.0
            v.plugged, v.charging, v.soc, v.need = plugged, k > 0, soc, need(target)
            p._meter_step(T0 + timedelta(minutes=m))
        return p, v, calls

    def warns(self, p: co.Plugwhen) -> list[dict]:
        return [x for x in p._messages.get("sub", []) if x.get("k") == "warn"]

    def test_merged_charge_unplugged_before_the_target_warns_once(self):
        p, v, calls = self.merged(86.0)
        rows = p.protokoll.car("sub")[0].rows
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["cont"], 1)                             # the safety charge continued the row before
        ends = [x[2]["end"] for x in v.done_pending]
        self.assertEqual(ends, ["done", "interrupted"])
        pending = list(v.done_pending)
        asyncio.run(p._send_done(v, T0 + timedelta(hours=3)))
        w = self.warns(p)
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0]["text"], "Laden unterbrochen: Auto abgesteckt, 86 % statt Ziel 90 %.")
        self.assertEqual(len(calls), 1)                                  # "charge done" for the plan charge, once
        # no double alarm: the same items again, more steps, another run
        v.done_pending = pending
        asyncio.run(p._send_done(v, T0 + timedelta(hours=4)))
        for m in range(200, 260):
            p._meter_step(T0 + timedelta(minutes=m))
        asyncio.run(p._send_done(v, T0 + timedelta(hours=5)))
        self.assertEqual(len(self.warns(p)), 1)
        self.assertEqual(len(calls), 1)

    def test_merged_charge_that_reaches_the_target_is_no_warning_and_no_second_done(self):
        p, v, calls = self.merged(90.0)
        self.assertEqual([x[2]["end"] for x in v.done_pending], ["done"])
        asyncio.run(p._send_done(v, T0 + timedelta(hours=3)))
        self.assertEqual(self.warns(p), [])
        self.assertEqual(len(calls), 1)                                  # one "charge done", not two
        self.assertTrue(calls[0]["message"].startswith("Ladung fertig"))

    def test_not_merged_interrupted_key_unchanged(self):
        def plan(m):
            if m < 60:
                return 11.0, True, 50.0 + m / 6.0, 89.9
            return 0.0, False, 59.8, 60.0
        p, v = self.drive(plan)
        start = v.done_pending[0][0]["s"]
        self.told(p, v)
        self.assertEqual(p._done_sent["sub"], [f"cut:{start}"])

    def test_charge_end_rule(self):
        self.assertEqual(co.Plugwhen._charge_end({"unplugged": True, "soc": 71.0, "target": 89.9}),
                         {"end": "interrupted", "target": 89.9})
        self.assertEqual(co.Plugwhen._charge_end({"unplugged": True, "soc": 89.0, "target": 89.9})["end"], "done")   # DONE_MARGIN
        self.assertEqual(co.Plugwhen._charge_end({"unplugged": False, "soc": 50.0, "target": 89.9})["end"], "done")
        for broken in (None, {}, "x", {"unplugged": True, "soc": None, "target": 80.0}, {"unplugged": True, "soc": 50.0}):
            self.assertEqual(co.Plugwhen._charge_end(broken)["end"], "done", broken)


if __name__ == "__main__":
    unittest.main(verbosity=2)
