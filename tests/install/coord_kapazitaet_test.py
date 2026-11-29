"""Coordinator: the learned effective capacity (0.10.3, the user's car 29.11.2026: 0.54 kWh per point measured, 0.74 planned).

* `_learn_efficiency`: the factor from the charges rises a few percent per hour from the default, is kept in the calibration
  store (a restart goes on from there), the old learned efficiency stays as before (at once, not stored);
* `efficiency_of`: the factor only with a consumption of the own trips, never below 60 % of the rated energy per point;
* the plan: with the factor `needed_kwh` and the need fall by default / factor, without it everything is as before
  (regression); the plan and the need stay consistent; a week with the factor still leaves with enough at every departure;
* `efficiency_info`: the attributes of the need sensor (efficiency at most 1, kind, energy per point, the note).

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import coord_woche_test as wk  # noqa: E402
from custom_components.plugwhen import coordinator as co  # noqa: E402
from custom_components.plugwhen.learning import DayRecord  # noqa: E402

TODAY = date(2026, 11, 29)
# the user's charges of 20.-27.11.2026: wallbox energy, state of charge from -> to (66 kWh rated)
USER = [(20, 25.7, 37, 84), (21, 18.2, 64, 100), (23, 17.5, 51, 83), (24, 25.0, 48, 94), (24, 12.9, 77, 100), (25, 33.9, 30, 94),
        (26, 22.1, 53, 94), (27, 11.6, 67, 92)]
FACTOR = 1.219


def sessions() -> list[DayRecord]:
    return [DayRecord(date(2026, 11, d), home_kwh=kwh, charged_kwh=(b - a) / 100.0 * 66.0) for d, kwh, a, b in USER]


def learner() -> tuple[co.Plugwhen, co.Vehicle]:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p._calib = {"quarter_add_kw": None, "base_load_kw": None, "at": None}
    p.saves = 0

    def save():
        p.saves += 1
    p._save_calib = save
    v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: 66.0})
    v.consumption_source = "learned"
    return p, v


class LearnTests(unittest.TestCase):
    def test_rises_slowly_and_is_kept(self):
        p, v = learner()
        default = p.default_efficiency(v)
        p._learn_efficiency(v, [], sessions(), TODAY)
        self.assertEqual(v.efficiency_kind, "learned_capacity")
        self.assertAlmostEqual(v.efficiency, round(default * 1.03, 3))          # one hour: at most 3 % above the default
        self.assertEqual(p._calib["eff"]["sub"], {"v": v.efficiency, "k": "learned_capacity"})
        self.assertGreater(p.saves, 0)
        runs = 1
        while v.efficiency < FACTOR and runs < 40:
            p._learn_efficiency(v, [], sessions(), TODAY)
            runs += 1
        self.assertEqual(v.efficiency, FACTOR)
        self.assertGreater(runs, 5)
        # a restart: a new vehicle with the stored value goes on from there, not from the default
        p2, v2 = learner()
        p2._calib["eff"] = dict(p._calib["eff"])
        p2._learn_efficiency(v2, [], sessions(), TODAY)
        self.assertEqual(v2.efficiency, FACTOR)

    def test_the_old_learning_as_before(self):
        p, v = learner()
        days = [DayRecord(TODAY - timedelta(days=i), km=30.0, home_kwh=10.0, charged_kwh=8.8) for i in range(6)]
        normal = [DayRecord(TODAY - timedelta(days=i), home_kwh=20.0, charged_kwh=17.8) for i in range(8)]   # charges at 0.89
        p._learn_efficiency(v, days, normal, TODAY)
        self.assertEqual((v.efficiency, v.efficiency_kind), (0.88, "learned"))   # at once, as before
        self.assertNotIn("sub", p._calib.get("eff", {}))                         # the old efficiency is not stored

    def test_steady_charges_win_over_the_days(self):
        """Field 29.11.2026 after dcd7d82: the days said 0.907 ("learned"), the single charges 1.2: the charges win."""
        p, v = learner()
        days = [DayRecord(TODAY - timedelta(days=i), km=30.0, home_kwh=6.0, charged_kwh=5.4) for i in range(6)]
        p._learn_efficiency(v, days, sessions(), TODAY)
        self.assertEqual(v.efficiency_kind, "learned_capacity")
        self.assertEqual(p.efficiency_kind_of(v), "learned_capacity")
        self.assertEqual(p._calib["eff"]["sub"]["k"], "learned_capacity")

    def test_nothing_learned_drops_the_stored_value(self):
        """Charges that no longer show the factor drop it. A history without any wallbox energy keeps it (field 29.11.2026,
        see coord_einheit_test.py)."""
        p, v = learner()
        p._learn_efficiency(v, [], sessions(), TODAY)
        stored = dict(p._calib["eff"]["sub"])
        p._learn_efficiency(v, [], [], TODAY)
        self.assertEqual(p._calib["eff"]["sub"], stored)
        normal = [DayRecord(TODAY - timedelta(days=i), home_kwh=20.0, charged_kwh=18.0) for i in range(3)]
        p._learn_efficiency(v, [], normal, TODAY)
        self.assertIsNone(v.efficiency)
        self.assertIsNone(v.efficiency_kind)
        self.assertNotIn("sub", p._calib["eff"])
        self.assertEqual(p.efficiency_of(v), p.default_efficiency(v))


class EfficiencyOfTests(unittest.TestCase):
    def test_only_with_the_own_consumption_and_the_floor(self):
        p, v = learner()
        default = p.default_efficiency(v)
        v.efficiency, v.efficiency_kind = FACTOR, "learned_capacity"
        self.assertEqual(p.efficiency_of(v), FACTOR)
        self.assertEqual(p.efficiency_kind_of(v), "learned_capacity")
        v.consumption_source = "config"
        self.assertEqual(p.efficiency_of(v), default)
        self.assertEqual(p.efficiency_kind_of(v), "default")
        v.consumption_source, v.efficiency = "curve", 1.6
        self.assertAlmostEqual(p.efficiency_of(v), round(default / 0.6, 3))
        v.efficiency, v.efficiency_kind = 0.93, None                            # set as before 0.10.3: the learned efficiency
        self.assertEqual(p.efficiency_of(v), 0.93)

    def test_the_attributes(self):
        p, v = learner()
        v.efficiency, v.efficiency_kind = FACTOR, "learned_capacity"
        a = p.efficiency_info(v, "de")
        self.assertEqual(a["efficiency"], p.default_efficiency(v))
        self.assertFalse(a["efficiency_learned"])
        self.assertEqual(a["efficiency_kind"], "learned_capacity")
        self.assertEqual(a["energy_per_pct_kwh"], 0.541)
        self.assertIn("0,54 kWh", a["efficiency_note"])
        self.assertIn("dein Auto", a["efficiency_note"])
        v.efficiency = v.efficiency_kind = None
        self.assertEqual(p.efficiency_info(v, "de")["efficiency_kind"], "default")


class PlanTests(wk.Checks, unittest.TestCase):   # the checks of the week test
    def setUp(self):
        self._eff = wk.EFF

    def tearDown(self):
        wk.EFF = self._eff

    @staticmethod
    def _week(soc: float, learned: bool, car_factor: float) -> wk.Week:
        wk.EFF = car_factor                       # how the simulated car really charges
        w = wk.Week(soc, weekly_days=frozenset())
        del w.p.efficiency_of                     # the coordinator's own efficiency_of
        w.v.cfg[co.V_CHARGE_PREF] = 4.0
        if learned:
            w.v.efficiency, w.v.efficiency_kind = FACTOR, "learned_capacity"
        return w

    def test_needed_kwh_falls_with_the_factor(self):
        plain, learned = self._week(35.0, False, 0.889), self._week(35.0, True, FACTOR)
        for w in (plain, learned):
            w.p._compute_plan(w.v, wk.START)
        default = plain.p.default_efficiency(plain.v)
        a, b = plain.v.need.charge_kwh, learned.v.need.charge_kwh
        self.assertGreater(a, 5.0)
        self.assertAlmostEqual(b, a * default / FACTOR, delta=0.2)
        self.assertEqual(plain.v.need.target_soc, learned.v.need.target_soc)   # the target in % does not change
        for w in (plain, learned):                                              # plan and need fit together
            need = w.v.need.charge_kwh
            self.assertAlmostEqual(w.v.charge_plan.get("needed_kwh") or 0.0, need, delta=max(0.2, need * 0.02))
        # the need of the next trip alone (warning, promise, safety check) scales the same way
        self.assertAlmostEqual(learned.v.need_must.charge_kwh, plain.v.need_must.charge_kwh * default / FACTOR, delta=0.2)
        self.assertEqual(plain.v.need_must.target_soc, learned.v.need_must.target_soc)

    def test_without_the_factor_as_before(self):
        w = self._week(35.0, False, 0.889)
        w.p._compute_plan(w.v, wk.START)
        expected = (w.v.need.target_soc - 35.0) / 100.0 * wk.CAP / w.p.default_efficiency(w.v)
        self.assertAlmostEqual(w.v.need.charge_kwh, expected, delta=0.15)

    def test_a_week_with_the_factor_leaves_with_enough(self):
        self.check_week(self._week(35.0, True, FACTOR).run(), weekly_weeks=0)

    def test_the_factor_never_charges_too_little(self):
        # the car charges worse than learned (factor 1.15 real, 1.219 learned): the plan still leaves with enough as the
        # target follows the state of charge, not the energy (the window and the safety check go on until the target)
        self.check_week(self._week(35.0, True, 1.15).run(), weekly_weeks=0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
