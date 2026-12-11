"""Removing Plugwhen gives its own lowered charging current back, a reload or restart switches nothing (review 05.12.2026, A2/B3).

With *Charging current to plan* Plugwhen may have set the wallbox to e.g. 6 A for a grid window. Removed in that moment, the wallbox
stayed at 6 A for good. Now `async_remove_entry` reads the stored memory once and writes the original back - only while the wallbox
still shows Plugwhen's own value (not while the guard throttles, not after a change from outside, not unreachable). Unloading
(reload, restart, update) still writes nothing: the next run goes on with the stored memory.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import custom_components.plugwhen as pw  # noqa: E402
from custom_components.plugwhen import coordinator as co  # noqa: E402

NUM = "number.wb_max_ladestrom"
SEL = "select.wb_ladestrom"


class FakeHass:
    def __init__(self, states: dict[str, tuple[str, dict]]):
        self._states = states
        self.calls: list[tuple[str, str, dict]] = []
        self.states = SimpleNamespace(get=self._get)
        self.services = SimpleNamespace(async_call=self._call)

        async def unload_platforms(entry, platforms):
            return True
        self.config_entries = SimpleNamespace(async_unload_platforms=unload_platforms)

    def _get(self, eid):
        s = self._states.get(eid)
        return SimpleNamespace(state=s[0], attributes=s[1]) if s else None

    async def _call(self, domain, service, data, blocking=False):
        self.calls.append((domain, service, dict(data)))


def stored(**recs) -> dict:
    """The evcc store as Plugwhen writes it: per car the memory of the mode 'direct' with the key "amps"."""
    return {"direct": {sub: {"amps": rec, "select.wb_modus": {"set": "Next Trip", "orig": "Eco"}} for sub, rec in recs.items()}}


def remove(hass: FakeHass, data: dict | None) -> None:
    class FakeStore:
        def __init__(self, _hass, _version, key):
            self.key = key

        async def async_load(self):
            return data

    with mock.patch("homeassistant.helpers.storage.Store", FakeStore):
        asyncio.run(pw.async_remove_entry(hass, SimpleNamespace(entry_id="e1")))


class RemoveTests(unittest.TestCase):
    def test_own_value_goes_back_once_number(self):
        hass = FakeHass({NUM: ("6", {})})
        remove(hass, stored(car1={"entity": NUM, "set": 6, "orig": 16, "seen": True}))
        self.assertEqual(hass.calls, [("number", "set_value", {"entity_id": NUM, "value": 16})])

    def test_own_value_goes_back_list(self):
        hass = FakeHass({SEL: ("6 A", {"options": ["6 A", "10 A", "16 A"]})})
        remove(hass, stored(car1={"entity": SEL, "set": 6, "orig": 16, "seen": True}))
        self.assertEqual(hass.calls, [("select", "select_option", {"entity_id": SEL, "option": "16 A"})])

    def test_not_sure_nothing_written(self):
        cases = [
            ({NUM: ("6", {})}, {"entity": NUM, "set": 6, "orig": 16, "pending": "2026-12-05T22:00:00+01:00"}),   # guard throttles
            ({NUM: ("6", {})}, {"entity": NUM, "set": 6, "orig": 16, "foreign": True}),                          # hands off
            ({NUM: ("10", {})}, {"entity": NUM, "set": 6, "orig": 16}),                                          # changed outside
            ({NUM: ("unavailable", {})}, {"entity": NUM, "set": 6, "orig": 16}),                                 # not reachable
            ({}, {"entity": NUM, "set": 6, "orig": 16}),                                                         # entity gone
            ({SEL: ("6 A", {"options": ["6 A", "10 A"]})}, {"entity": SEL, "set": 6, "orig": 16}),               # no entry 16 A
        ]
        for states, rec in cases:
            hass = FakeHass(states)
            remove(hass, stored(car1=rec))
            self.assertEqual(hass.calls, [], rec)

    def test_modes_are_not_touched_and_nothing_stored_is_fine(self):
        for data in (None, {}, {"direct": "broken"}, {"direct": {"car1": {"select.wb_modus": {"set": "Next Trip", "orig": "Eco"}}}}):
            hass = FakeHass({NUM: ("6", {}), "select.wb_modus": ("Next Trip", {})})
            remove(hass, data)
            self.assertEqual(hass.calls, [], data)

    def test_two_cars_each_its_own(self):
        hass = FakeHass({NUM: ("6", {}), SEL: ("10 A", {"options": ["6 A", "10 A", "16 A"]})})
        remove(hass, stored(car1={"entity": NUM, "set": 6, "orig": 16}, car2={"entity": SEL, "set": 8, "orig": 16}))
        self.assertEqual(hass.calls, [("number", "set_value", {"entity_id": NUM, "value": 16})])


class ServiceWallboxTests(unittest.TestCase):
    """0.11.0: a wallbox driven by services - the current through its service (the sensor only shows it), a stop of
    Plugwhen's taken back with the start service."""

    SENSOR = "sensor.wb_set_current"

    def test_current_through_the_service(self):
        hass = FakeHass({self.SENSOR: ("10", {})})
        remove(hass, {"direct": {"car1": {"amps": {"entity": self.SENSOR, "set": 10, "orig": 16, "seen": True,
                                                   "service": ["wallbox.set_current", "current"]}}}})
        self.assertEqual(hass.calls, [("wallbox", "set_current", {"current": 16})])

    def test_not_sure_nothing(self):
        hass = FakeHass({self.SENSOR: ("8", {})})                                   # changed outside
        remove(hass, {"direct": {"car1": {"amps": {"entity": self.SENSOR, "set": 10, "orig": 16,
                                                   "service": ["wallbox.set_current", "current"]}}}})
        self.assertEqual(hass.calls, [])

    def test_a_stop_goes_back(self):
        hass = FakeHass({})
        remove(hass, {"direct": {"car1": {"svc_on": False, "svc_start": "wallbox.enable"}}})
        self.assertEqual(hass.calls, [("wallbox", "enable", {})])


class UnloadWritesNothingTests(unittest.TestCase):
    def test_reload_or_restart_switches_nothing(self):
        hass = FakeHass({NUM: ("6", {})})
        p = co.Plugwhen.__new__(co.Plugwhen)
        p.hass = hass
        p._diag_lines = object()
        p._evcc_session = None
        p._unsub = p._unsub_states = p._pending = p._unsub_meter = p._unsub_partner = p._unsub_mix = None
        p._watches = {}
        p._direct = {"car1": {"amps": {"entity": NUM, "set": 6, "orig": 16, "seen": True}}}
        saved = []

        class Saver:
            async def async_save(self, data):
                saved.append(data)
        p._store, p._evcc_store, p._proto_store = None, Saver(), Saver()
        p._evcc_data = lambda: {"direct": p._direct}
        p.protokoll = SimpleNamespace(to_dict=lambda: {})
        entry = SimpleNamespace(runtime_data=p, entry_id="e1")
        self.assertTrue(asyncio.run(pw.async_unload_entry(hass, entry)))
        self.assertEqual(hass.calls, [])
        self.assertEqual(saved[0]["direct"]["car1"]["amps"]["set"], 6)   # the memory stays for the next run


if __name__ == "__main__":
    unittest.main()
