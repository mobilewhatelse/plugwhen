"""Coordinator: "target reached at departure" for a wallbox with its own next-trip mode (0.10.2, user 28.11.2026).

* while plugged in the run notes the target of the plan (only with a need); the unplugging writes it with the state of charge
  then into the day's row of the local log;
* a restart in between keeps the noted target and the written rows (the store);
* a store of the old format (rows without a target) is read, the new check starts empty;
* `switch_ready`: for `trip` "departures measured" and "target reached at departure", for every other wallbox the checks as before.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co, ladeprotokoll as lp  # noqa: E402
from custom_components.plugwhen.need import Need  # noqa: E402

TZ = timezone(timedelta(hours=1))
EVENING = datetime(2026, 11, 21, 20, 0, tzinfo=TZ)
DEP = datetime(2026, 11, 22, 7, 30, tzinfo=TZ)
WEEK = SimpleNamespace(plan=lambda wd: SimpleNamespace(samples=8, drive_share=1.0 if wd < 6 else 0.0))


def plugwhen(variant: str = "trip", store: dict | None = None) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.protokoll = lp.Protokoll(json.loads(json.dumps(store)) if store is not None else None)
    p._proto_trimmed = None
    p.saved = 0

    def save(now):
        p.saved += 1
    p._save_protokoll = save
    p._meter_step = lambda now, forecast=True: None
    p._float = lambda eid: None
    p._unit = lambda eid: None
    p.wallbox_control = lambda v: {"variant": variant} if variant else {}
    p.entry = SimpleNamespace(options={co.O_SOLAR: False})
    p._solar, p._solar_acc = {}, SimpleNamespace(days={})
    return p


def car(soc: float, plugged: bool, target: float = 80.0, need: float = 12.0) -> co.Vehicle:
    v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: 66})
    v.soc, v.plugged, v.departure = soc, plugged, DEP
    v.soc_age_s = 60.0   # a fresh state of charge (since the fix N2 only one up to 2 h old counts for a departure)
    v.need = Need(km=200, kwh=40, target_soc=target, charge_kwh=need, reachable=True, source="learned")
    v.need_must = v.need
    v.model = WEEK
    return v


def step(p, v, now):
    p.vehicles = {v.sub_id: v}
    p._protokoll_step(now)


class DepartureRowTests(unittest.TestCase):
    def test_unplugging_writes_soc_and_target(self):
        p, v = plugwhen(), car(40.0, True)
        step(p, v, EVENING)
        v.soc, v.need = 80.0, Need(km=200, kwh=40, target_soc=80.0, charge_kwh=0.0, reachable=True, source="learned")
        step(p, v, DEP - timedelta(hours=1))
        # unplugged: the plan of this run is already for the next departure (a lower target) - the noted one counts
        v.plugged, v.soc = False, 79.0
        v.need = Need(km=40, kwh=8, target_soc=30.0, charge_kwh=0.0, reachable=True, source="learned")
        step(p, v, DEP)
        row = p.protokoll.days["sub"].rows["2026-11-22"]
        self.assertEqual((row["out"], row["soc"], row["tgt"]), ("07:30", 79, 80.0))
        self.assertGreater(p.saved, 0)

    def test_without_soc_no_soc(self):
        p, v = plugwhen(), car(40.0, True)
        step(p, v, EVENING)
        v.plugged, v.soc = False, None
        step(p, v, DEP)
        row = p.protokoll.days["sub"].rows["2026-11-22"]
        self.assertNotIn("soc", row)
        self.assertEqual(row["tgt"], 80.0)

    def test_a_restart_keeps_target_and_rows(self):
        p, v = plugwhen(), car(40.0, True)
        step(p, v, EVENING)
        again = plugwhen(store=p.protokoll.to_dict())   # Home Assistant restarts at night, the car is charged meanwhile
        v.soc, v.need = 81.0, Need(km=200, kwh=40, target_soc=80.0, charge_kwh=0.0, reachable=True, source="learned")
        step(again, v, DEP - timedelta(hours=2))
        v.plugged = False
        step(again, v, DEP)
        third = plugwhen(store=again.protokoll.to_dict())
        row = third.protokoll.days["sub"].rows["2026-11-22"]
        self.assertEqual((row["soc"], row["tgt"]), (81, 80.0))

    def test_a_short_unplugging_is_no_departure(self):
        """N1 (0.10.3): 05:00 moved (55 %), 05:10 plugged in again, the real departure at 07:30 counts."""
        p, v = plugwhen(), car(40.0, True)
        step(p, v, EVENING)
        v.plugged, v.soc = False, 55.0
        step(p, v, DEP.replace(hour=5, minute=0))
        v.plugged = True
        step(p, v, DEP.replace(hour=5, minute=10))
        v.plugged, v.soc = False, 81.0
        step(p, v, DEP)
        row = p.protokoll.days["sub"].rows["2026-11-22"]
        self.assertEqual((row["out"], row["soc"], row["tgt"]), ("07:30", 81, 80.0))

    def test_two_cars_at_one_plug_sensor(self):
        """N6 (0.10.3): the same plug sensor for two cars; only the one whose state of charge rose gets the departure."""
        p = plugwhen()
        a, b = car(40.0, True), car(70.0, True, need=4.0)
        b.sub_id = "sub_b"
        a.cfg[co.V_PLUGGED] = b.cfg[co.V_PLUGGED] = "binary_sensor.wallbox_car"
        p.vehicles = {a.sub_id: a, b.sub_id: b}
        p._protokoll_step(EVENING)
        a.soc = 80.0
        p._protokoll_step(DEP - timedelta(hours=1))
        a.plugged = b.plugged = False
        p._protokoll_step(DEP)
        self.assertEqual(p.protokoll.days["sub"].rows["2026-11-22"]["soc"], 80)
        self.assertNotIn("out", p.protokoll.days["sub_b"].rows.get("2026-11-22", {}))

    def test_old_store_format(self):
        old = {"version": 1, "cars": {"sub": {"charges": {"rows": [], "open": None},
                                              "days": {"rows": {"2026-11-20": {"out": "07:31", "soc": 78, "o0": 1.0}}}}},
               "windows": {"rows": [], "pending": {}, "active": {}}}
        p, v = plugwhen(store=old), car(40.0, True)
        self.assertEqual(p.protokoll.days["sub"].rows["2026-11-20"], {"out": "07:31", "soc": 78, "o0": 1.0})
        r = p.switch_ready(v, EVENING)
        dt = next(c for c in r["checks"] if c["key"] == "departure_target")
        self.assertEqual((dt["count"], dt["ok"], dt["value"]), (0, False, None))   # the old row has no target: starts empty


class SwitchReadyTests(unittest.TestCase):
    @staticmethod
    def _store(n: int, reached: int) -> dict:
        rows = {}
        for i in range(n):
            rows[(EVENING.date() - timedelta(days=i)).isoformat()] = {"out": "07:30", "soc": 82 if i < reached else 50, "tgt": 80.0}
        return {"version": 1, "cars": {"sub": {"charges": {"rows": [], "open": None}, "days": {"rows": rows}}}}

    def test_trip(self):
        p, v = plugwhen(store=self._store(7, 6)), car(40.0, True)
        r = p.switch_ready(v, EVENING)
        self.assertEqual([c["key"] for c in r["checks"]], ["trips", "departures", "departure_target"])
        self.assertTrue(r["ready"])   # the comparison with the wallbox (no shadow data at all here) does not count for trip

    def test_trip_too_few(self):
        p, v = plugwhen(store=self._store(5, 5)), car(40.0, True)
        r = p.switch_ready(v, EVENING)
        self.assertFalse(r["ready"])
        self.assertIsNotNone(r["estimate"])

    def test_the_message_says_what_was_measured(self):
        import asyncio

        for variant, store, word in (("trip", self._store(7, 7), "zur Abfahrt oft genug so voll wie geplant"),
                                     ("mode", None, "gleich entschieden wie die Wirklichkeit")):
            p, v = plugwhen(variant, store=store), car(40.0, True)
            v.cfg[co.V_NOTIFY] = "notify.handy"
            p._sent, p.hass = {}, SimpleNamespace(config=SimpleNamespace(language="de"))
            got = []

            async def deliver(v, services, title, message, key):
                got.append(message)
                return True
            p._deliver = deliver
            if variant == "mode":
                p.switch_ready = lambda v, now: {"ready": True}
            asyncio.run(p._send_switch_ready(v, EVENING))
            self.assertEqual(len(got), 1, variant)
            self.assertIn(word, got[0])

    def test_other_wallboxes_unchanged(self):
        for variant in ("mode", "buttons", None):
            p, v = plugwhen(variant, store=self._store(10, 10)), car(40.0, True)
            r = p.switch_ready(v, EVENING)
            self.assertEqual([c["key"] for c in r["checks"]], ["trips", "compare_days", "agree"], variant)
            self.assertFalse(r["ready"], variant)


if __name__ == "__main__":
    unittest.main()
