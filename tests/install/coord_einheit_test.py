"""Coordinator: the units of the statistics come from the recorder's metadata, not only from the entity's state (0.10.3).

Field 29.11.2026, 16:18: after a restart Plugwhen read the history at once (`history_at` was empty). The Wattpilot energy
counter (in Wh) had no state yet (it came 23 s later), so its unit was unknown and the energy was taken as kWh, 1000 times too
much. Nothing could be learned and `_learn_efficiency` dropped the stored capacity factor (0.917): every restart started the
learning again from the default. Now:

* `_stat_units`: the unit of the statistic's metadata wins; without metadata (or if reading it fails) the state's unit as before;
* `_load_history` with the counter not there yet: the charges are read in kWh and the factor is learned and kept;
* `_learn_efficiency`: a history without any wallbox energy keeps the stored factor; charges that contradict it still drop it.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from custom_components.plugwhen import coordinator as co  # noqa: E402
from custom_components.plugwhen.learning import DayRecord  # noqa: E402

WB, ODO, SOC = "sensor.wattpilot_gesamt_geladen", "sensor.auto_odometer", "sensor.auto_soc"
TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 11, 29, 16, 18, tzinfo=TZ)
# the user's charges of 20.-27.11.2026 (wallbox kWh, state of charge from -> to, 66 kWh rated): ratio about 1.2
USER = [(20, 25.7, 37, 84), (21, 18.2, 64, 100), (23, 17.5, 51, 83), (24, 25.0, 48, 94), (25, 33.9, 30, 94),
        (26, 22.1, 53, 94), (27, 11.6, 67, 92)]


class Stop(Exception):
    """Ends `_load_history` right after the learning (the rest needs a calendar, trips ...)."""


def stats_rows() -> dict[str, list[dict]]:
    """Hourly statistics: one charge hour per entry of USER at 22:00, the wallbox change in Wh."""
    start = datetime(2026, 11, 19, 0, 0, tzinfo=TZ)
    charges = {datetime(2026, 11, d, 22, 0, tzinfo=TZ): (kwh, a, b) for d, kwh, a, b in USER}
    soc, km = 50.0, 62000.0
    rows: dict[str, list[dict]] = {WB: [], ODO: [], SOC: []}
    t = start
    while t < NOW.replace(minute=0):
        ts = t.timestamp()
        if t in charges:
            kwh, a, b = charges[t]
            rows[SOC][-1]["mean"] = a              # the hour before the charge
            rows[WB].append({"start": ts, "change": kwh * 1000.0})
            soc = b
        else:
            rows[WB].append({"start": ts, "change": 0.0})
            if t.hour == 8:
                km += 30.0
        rows[SOC].append({"start": ts, "mean": soc})
        rows[ODO].append({"start": ts, "state": km, "max": km})
        t += timedelta(hours=1)
    return rows


def plugwhen(metadata: dict | Exception | None) -> tuple[co.Plugwhen, co.Vehicle]:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p._calib = {"quarter_add_kw": None, "base_load_kw": None, "at": None}
    p._save_calib = lambda: None
    p.hass = SimpleNamespace(states=SimpleNamespace(get=lambda eid: None))   # right after the start: no states yet
    v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: 66.0, co.V_ODOMETER: ODO, co.V_SOC: SOC, co.V_WALLBOX_ENERGY: WB})
    v.consumption_source = "learned"
    p.vehicles = {"sub": v}
    p._outdoor_entity = lambda: None

    async def calendar_days(_v, _now):
        raise Stop
    p._calendar_days = calendar_days
    p._metadata = metadata
    return p, v


def patched(p: co.Plugwhen, rows: dict):
    """The recorder: statistics_during_period gives `rows`, get_metadata gives p._metadata (or raises it)."""
    async def run(fn, *args):
        return fn(*args)
    inst = SimpleNamespace(async_add_executor_job=run)

    def meta(_hass, *, statistic_ids=None, **_kw):
        if isinstance(p._metadata, Exception):
            raise p._metadata
        return {k: m for k, m in (p._metadata or {}).items() if statistic_ids is None or k in statistic_ids}
    return (mock.patch("homeassistant.components.recorder.get_instance", return_value=inst),
            mock.patch("homeassistant.components.recorder.statistics.statistics_during_period",
                       side_effect=lambda *a, **k: rows),
            mock.patch("homeassistant.components.recorder.statistics.get_metadata", side_effect=meta))


def load(p: co.Plugwhen, v: co.Vehicle) -> None:
    a, b, c = patched(p, stats_rows())
    with a, b, c:
        try:
            asyncio.run(p._load_history(v, NOW))
        except Stop:
            pass


WH = {WB: (1, {"unit_of_measurement": "Wh"}), ODO: (2, {"unit_of_measurement": "km"}), SOC: (3, {"unit_of_measurement": "%"})}


class StatUnitsTests(unittest.TestCase):
    def test_metadata_wins_and_the_state_is_the_fallback(self):
        p, _v = plugwhen(WH)
        p.hass = SimpleNamespace(states=SimpleNamespace(get=lambda eid: SimpleNamespace(attributes={"unit_of_measurement": "kWh"})))
        a, b, c = patched(p, {})
        with a, b, c:
            self.assertEqual(asyncio.run(p._stat_units({WB, "sensor.other"})), {WB: "Wh", "sensor.other": "kWh"})
            p._metadata = RuntimeError("recorder busy")
            self.assertEqual(asyncio.run(p._stat_units({WB})), {WB: "kWh"})     # as before 0.10.3
        self.assertEqual(asyncio.run(p._stat_units(set())), {})


class FieldRestartTests(unittest.TestCase):
    def test_counter_without_state_is_read_in_wh(self):
        """16:18 on 29.11.: the counter has no state yet, the metadata says Wh: the factor is learned and stored."""
        p, v = plugwhen(WH)
        p._calib["eff"] = {"sub": {"v": 0.917, "k": "learned_capacity"}}
        v.efficiency, v.efficiency_kind = 0.917, "learned_capacity"               # restored by async_start
        load(p, v)
        self.assertEqual(v.efficiency_kind, "learned_capacity")
        self.assertAlmostEqual(v.efficiency, round(0.917 * 1.03, 3))            # goes on from the stored value
        self.assertEqual(p._calib["eff"]["sub"], {"v": v.efficiency, "k": "learned_capacity"})
        self.assertTrue(all(r.home_kwh is None or r.home_kwh < 60 for r in v.records))   # kWh, not Wh taken as kWh

    def test_without_metadata_it_was_the_field_error(self):
        """Regression guard of the cause: without the metadata the Wh are taken as kWh and nothing is learned."""
        p, v = plugwhen({})
        load(p, v)
        self.assertIsNone(v.efficiency_kind)


class KeepTests(unittest.TestCase):
    def setUp(self):
        self.p, self.v = plugwhen(None)
        self.p._calib["eff"] = {"sub": {"v": 1.1, "k": "learned_capacity"}}
        self.v.efficiency, self.v.efficiency_kind = 1.1, "learned_capacity"

    def test_no_wallbox_energy_keeps_the_factor(self):
        days = [DayRecord(date(2026, 11, 29) - timedelta(days=i), km=30.0) for i in range(5)]   # trips, no wallbox energy
        self.p._learn_efficiency(self.v, days, [], date(2026, 11, 29))
        self.assertEqual((self.v.efficiency, self.v.efficiency_kind), (1.1, "learned_capacity"))
        self.assertEqual(self.p._calib["eff"]["sub"], {"v": 1.1, "k": "learned_capacity"})

    def test_contradicting_charges_drop_it(self):
        normal = [DayRecord(date(2026, 11, 29) - timedelta(days=i), home_kwh=20.0, charged_kwh=18.0) for i in range(3)]
        self.p._learn_efficiency(self.v, [], normal, date(2026, 11, 29))
        self.assertIsNone(self.v.efficiency)
        self.assertNotIn("sub", self.p._calib["eff"])


if __name__ == "__main__":
    unittest.main()
