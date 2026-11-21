"""The update listener reloads only for settings the running Plugwhen does not use yet (applied.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import applied  # noqa: E402


def sub(data: dict, title: str = "Auto") -> SimpleNamespace:
    return SimpleNamespace(subentry_type="vehicle", title=title, data=MappingProxyType(dict(data)))


def entry(subs: dict, options: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(data=MappingProxyType({}), options=MappingProxyType(dict(options or {"solar": True})),
                           subentries=MappingProxyType(dict(subs)))


def write(e: SimpleNamespace, sub_id: str, **changes) -> None:
    """What Home Assistant does in async_update_subentry: a new subentry with new data."""
    old = e.subentries[sub_id]
    subs = dict(e.subentries)
    subs[sub_id] = sub({**old.data, **changes}, old.title)
    e.subentries = MappingProxyType(subs)


class AppliedTest(unittest.TestCase):
    def setUp(self):
        self.e = entry({"a": sub({"days_ahead": 3, "daily_cap": 80}), "b": sub({"days_ahead": 1}, "Zweites")})
        self.applied = applied.snapshot(self.e)

    def test_nothing_changed_no_reload(self):
        self.assertFalse(applied.needs_reload(self.applied, self.e))

    def test_a_number_on_the_dashboard_does_not_reload(self):
        applied.note(self.applied, "a", "days_ahead", 2)
        write(self.e, "a", days_ahead=2)
        self.assertFalse(applied.needs_reload(self.applied, self.e))
        # the listener is called again (twice, or late): still nothing to do
        self.assertFalse(applied.needs_reload(self.applied, self.e))

    def test_a_lost_listener_call_swallows_no_later_change(self):
        """Review 20.11.2026: the call after a number never came (entry being unloaded); the counter stayed at 1."""
        applied.note(self.applied, "a", "days_ahead", 2)
        write(self.e, "a", days_ahead=2)
        # ... no listener call here ...
        write(self.e, "a", daily_cap=70)          # a real change in the car's settings form
        self.assertTrue(applied.needs_reload(self.applied, self.e))

    def test_a_number_written_but_not_stored_then_the_form(self):
        applied.note(self.applied, "a", "days_ahead", 2)   # noted, but the entry was not updated
        write(self.e, "a", days_ahead=4)          # the form sets another value
        self.assertTrue(applied.needs_reload(self.applied, self.e))

    def test_the_form_changes_the_same_value_back(self):
        applied.note(self.applied, "a", "days_ahead", 2)
        write(self.e, "a", days_ahead=2)
        write(self.e, "a", days_ahead=3)          # back to the old value in the form: not applied yet
        self.assertTrue(applied.needs_reload(self.applied, self.e))

    def test_options_title_new_and_removed_cars_reload(self):
        e = entry(dict(self.e.subentries), {"solar": False})
        self.assertTrue(applied.needs_reload(self.applied, e))
        e = entry({**self.e.subentries, "a": sub(self.e.subentries["a"].data, "Neuer Name")})
        self.assertTrue(applied.needs_reload(self.applied, e))
        e = entry({**self.e.subentries, "c": sub({})})
        self.assertTrue(applied.needs_reload(self.applied, e))
        e = entry({"a": self.e.subentries["a"]})
        self.assertTrue(applied.needs_reload(self.applied, e))

    def test_unknown_state_reloads_and_note_on_unknown_car_is_harmless(self):
        self.assertTrue(applied.needs_reload(None, self.e))
        applied.note(self.applied, "zz", "days_ahead", 2)
        self.assertFalse(applied.needs_reload(self.applied, self.e))

    def test_snapshot_is_a_copy(self):
        snap = applied.snapshot(self.e)
        write(self.e, "b", days_ahead=5)
        self.assertEqual(snap["subs"]["b"]["data"]["days_ahead"], 1)


if __name__ == "__main__":
    unittest.main()
