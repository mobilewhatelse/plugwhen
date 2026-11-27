"""Start after a restart: the day switches of 'once a week full' are restored before the first plan (review 27.11.2026).

Until the WeeklyDaySwitch entities are restored, `vehicle.weekly_days` holds the default (Sa/So). If a plan ran in that moment,
a car full for a ticked Tuesday would count as 'not done' (Tuesday not in the default), Saturday would be chosen and kept
(`weekly_hold`), and later a second full charge planned. These tests pin the order that rules this out:
1. `async_setup_entry` awaits the platforms (Home Assistant's EntityPlatform waits for every entity's async_added_to_hass)
   before `async_start`, which starts the first run.
2. Restoring the switches computes nothing.
3. In that order a Tuesday full charge with Tue/Sa/So ticked stays done on Friday, and nothing is kept.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from homeassistant.core import State  # noqa: E402

import custom_components.plugwhen as integration  # noqa: E402
from custom_components.plugwhen import coordinator as co, switch as sw, vollladen as vl  # noqa: E402
from custom_components.plugwhen.entity import PlugwhenEntity  # noqa: E402
from custom_components.plugwhen.need import Need  # noqa: E402

TZ = timezone(timedelta(hours=1))
TUE = date(2026, 11, 24)
FRI = datetime(2026, 11, 27, 18, 0, tzinfo=TZ)
NEXT_MON = datetime(2026, 11, 30, 7, 0, tzinfo=TZ)


async def _nothing(self):
    return None


class StartOrderTests(unittest.TestCase):
    def test_platforms_before_the_first_run(self):
        order: list[str] = []

        class FakePlug:
            def __init__(self, hass, entry):
                self.vehicles = {}

            async def async_start(self):
                order.append("start")

        async def forward(entry, platforms):
            order.append("platforms")

        hass = mock.MagicMock()
        hass.config_entries.async_forward_entry_setups = forward
        entry = mock.MagicMock()
        entry.subentries = {}
        with mock.patch.object(integration, "Plugwhen", FakePlug), \
                mock.patch.object(integration, "_carry_over_weekly_days", lambda h, p: None), \
                mock.patch.object(integration, "_register_services", lambda h: None):
            self.assertTrue(asyncio.run(integration.async_setup_entry(hass, entry)))
        self.assertEqual(order, ["platforms", "start"])

    def _restore(self, v: co.Vehicle, computed: list) -> None:
        class Plug:
            async def async_recompute(self, vehicle):
                computed.append(vehicle)

        full_attrs = {"done_week": vl.week_key(TUE), "done_day": TUE.isoformat(), "hold_until": None, "hold_day": None}
        entities = [sw.WeeklyFullSwitch.__new__(sw.WeeklyFullSwitch)] + [
            sw.WeeklyDaySwitch.__new__(sw.WeeklyDaySwitch) for _ in range(7)]
        for wd, e in enumerate(entities[1:]):
            e.weekday = wd
        for e in entities:
            e.vehicle, e.plug = v, Plug()
            e.async_write_ha_state = lambda: None
        last = {id(entities[0]): State("switch.full", "on", full_attrs)}
        for e in entities[1:]:
            last[id(e)] = State(f"switch.day_{e.weekday}", "on" if e.weekday in (1, 5, 6) else "off")

        def getter(e):
            async def get():
                return last[id(e)]
            return get

        for e in entities:
            e.async_get_last_state = getter(e)
        with mock.patch.object(PlugwhenEntity, "async_added_to_hass", _nothing):
            for e in entities:
                asyncio.run(e.async_added_to_hass())

    def test_restoring_the_switches_computes_nothing(self):
        v = co.Vehicle("sub", "Mercedes", {"capacity_kwh": 60})
        computed: list = []
        self._restore(v, computed)
        self.assertEqual(computed, [])
        self.assertEqual(v.weekly_days, frozenset({1, 5, 6}))
        self.assertTrue(v.weekly_full)
        self.assertEqual((v.weekly_done, v.weekly_done_day), ("2026-W48", TUE))

    def test_after_the_restore_a_ticked_tuesday_stays_done(self):
        v = co.Vehicle("sub", "Mercedes", {"capacity_kwh": 60})
        self.assertEqual(v.weekly_days, vl.DEFAULT_DAY_SET)   # the default until the day switches are restored
        self._restore(v, [])
        v.soc, v.departure, v.weekly_target = 69.0, NEXT_MON, 100.0
        v.need = Need(km=100, kwh=20, target_soc=45.0, charge_kwh=0.0, reachable=True, source="reserve")
        p = co.Plugwhen.__new__(co.Plugwhen)
        p.efficiency_of = lambda _v: 0.9
        p._weekly_full(v, FRI, None)
        self.assertIsNone(v.weekly_day)        # done for the ticked Tuesday: no second full charge this week
        self.assertIsNone(v.weekly_hold)       # and nothing kept for a later plan
        self.assertEqual(v.need.target_soc, 45.0)


if __name__ == "__main__":
    unittest.main()
