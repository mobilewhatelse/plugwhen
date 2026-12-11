"""W4 (review of the 0.11.0 end state): learn, off or a pause take back a stop of Plugwhen's with the start service. If the linked
quarter-hour peak guard holds the same box paused (its pause service is Plugwhen's stop service, the box is named in its status
attribute `paused_by_guard`), that start must not lift the guard's pause. Without a guard, or with a guard that holds no pause of
this box, everything stays as before.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from coord_dienst_test import drive, setup  # noqa: E402
from coord_mischbetrieb_test import at  # noqa: E402
from custom_components.plugwhen import coordinator as co  # noqa: E402

STATUS = "sensor.viertelstunden_wachter_status"


class GuardPauseTests(unittest.TestCase):
    def setUp(self):
        from homeassistant.helpers import entity_registry as er

        self.er = er
        self._saved = (er.async_get, er.async_entries_for_config_entry)
        er.async_get = lambda hass: SimpleNamespace()
        er.async_entries_for_config_entry = lambda reg, wid: (
            [SimpleNamespace(domain="sensor", unique_id="w1_status", entity_id=STATUS)] if wid == "w1" else [])

    def tearDown(self):
        self.er.async_get, self.er.async_entries_for_config_entry = self._saved

    def linked(self, paused: list[str], pause_service: str = "wallbox.disable"):
        p, v, box, caps = setup()
        guard = SimpleNamespace(disabled_by=None, options={}, data={}, subentries={
            "s1": SimpleNamespace(data={"name": "KEBA", "service_current": "wallbox.set_current", "service_pause": pause_service,
                                        "service_resume": "wallbox.enable"}),
            "s2": SimpleNamespace(data={"name": "Boiler", "switch_entity": "switch.boiler"})})
        p.entry.options[co.O_WAECHTER] = "w1"
        p.hass.config_entries = SimpleNamespace(async_get_entry=lambda eid: guard if eid == "w1" else None)
        self.attrs = {"mode": "active", "paused_by_guard": paused} if paused else {"mode": "active"}
        inner = p.hass.states.get
        p.hass.states = SimpleNamespace(get=lambda e: SimpleNamespace(state="intervening", attributes=self.attrs)
                                        if e == STATUS else inner(e))
        return p, v, box

    def stop_then_learn(self, p, v, box):
        self.assertEqual(drive(p, v, box, at(11), at(11, 5)), [("11:00", "disable", None)])   # stopped by Plugwhen
        v.mode = "learn"
        return drive(p, v, box, at(11, 10), at(11, 20))

    def test_the_guards_pause_of_the_box_is_not_lifted(self):
        p, v, box = self.linked(["KEBA"])
        seq = self.stop_then_learn(p, v, box)
        self.assertEqual([c for c in seq if c[1] == "enable"], [])
        self.assertTrue(any("Wächter" in x for x in p.diag))
        self.assertNotIn("svc_on", p._direct.get(v.sub_id, {}))   # Plugwhen's own stop is forgotten: the guard gives it back

    def test_another_paused_box_of_the_guard_does_not_matter(self):
        p, v, box = self.linked(["Andere"])
        self.assertIn(("11:10", "enable", None), self.stop_then_learn(p, v, box))

    def test_a_guard_pause_with_another_service_does_not_matter(self):
        p, v, box = self.linked(["KEBA"], pause_service="keba.disable")
        self.assertIn(("11:10", "enable", None), self.stop_then_learn(p, v, box))

    def test_a_guard_without_a_pause_as_before(self):
        p, v, box = self.linked([])
        self.assertIn(("11:10", "enable", None), self.stop_then_learn(p, v, box))

    def test_without_a_guard_as_before(self):
        p, v, box, _ = setup()
        self.assertIn(("11:10", "enable", None), self.stop_then_learn(p, v, box))


if __name__ == "__main__":
    unittest.main()
