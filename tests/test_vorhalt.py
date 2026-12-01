"""Start lead for an expected throttling (vorhalt.py, docs: KONZEPT_STARTVORHALT_DROSSELUNG).

Case of 01.12.2026: 41 % -> 100 % of 66 kWh, 11 kW, departure 06:00. The Wattpilot started 02:06 with the full power, the guard
throttled ahead to about 5.5 kW from 02:15 to 04:30 (a forecast spike that did not come): 32 instead of 39 kWh. With the lead the
wallbox gets an earlier departure and starts early enough."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from vorhalt import (CAP_H, MIN_AHEAD, PLAN_MAX_AGE, guard_plan, guard_reserve, lead_time, mean_power,  # noqa: E402
                     needs_grid, quarter_power, throttle_lead)

TZ = timezone(timedelta(hours=1))
DEP = datetime(2026, 12, 1, 6, 0, tzinfo=TZ)
NOW = datetime(2026, 11, 30, 22, 0, tzinfo=TZ)
Q = timedelta(minutes=15)
ENERGY = (100 - 41) / 100 * 66    # 38.94 kWh into the battery
EFF = 0.9


def quarters(start: datetime, end: datetime, kw: float, base: dict | None = None) -> dict[datetime, float]:
    out = dict(base or {})
    t = start
    while t < end:
        out[t] = kw
        t += Q
    return out


def case_0112() -> dict[datetime, float]:
    """11 kW all night, 5.5 kW from 02:15 to 04:30."""
    return quarters(datetime(2026, 12, 1, 2, 15, tzinfo=TZ), datetime(2026, 12, 1, 4, 30, tzinfo=TZ), 5.5,
                    quarters(NOW, DEP, 11.0))


def exact_window_h(power: dict[datetime, float], energy_wallbox: float) -> float:
    """Independent of the module: walk back from the departure until the wallbox energy is delivered."""
    t, left = DEP, energy_wallbox
    while left > 1e-9:
        t -= Q
        kw = power.get(t, 11.0)
        left -= kw * 0.25
    over = -left / power.get(t, 11.0)   # the part of the first quarter hour that is not needed
    return (DEP - t).total_seconds() / 3600.0 - over


GUARD = {"linked": True, "mode": "active", "predictive": True, "paused": False,
         "windows": [{"start": datetime(2026, 12, 1, 2, 15, tzinfo=TZ).isoformat(), "end": datetime(2026, 12, 1, 4, 30, tzinfo=TZ).isoformat(),
                      "high_kw": 11.3, "typical_kw": 8.0}],
         "reserve_now_kw": 0.0}
GRID = [{"start": datetime(2026, 12, 1, 2, 0, tzinfo=TZ), "end": DEP, "energy_kwh": 43.3, "available_kwh": 0.0}]
SUN = [{"start": datetime(2026, 12, 1, 10, 0, tzinfo=TZ), "end": datetime(2026, 12, 1, 14, 0, tzinfo=TZ), "energy_kwh": 12.0,
        "available_kwh": 12.0}]
LOAD = [{"t": t, "typical": 1.0, "high": 2.0, "n": 4} for t in quarters(NOW, DEP, 0.0)]


class LeadTimeTests(unittest.TestCase):
    def test_case_of_01_12_gives_at_least_40_minutes(self):
        r = lead_time(ENERGY, DEP, NOW, 11.0, case_0112(), EFF)
        self.assertGreaterEqual(r["lead_min"], 40)
        self.assertEqual(r["reason"], "throttle")
        self.assertLess(r["p_eff_kw"], 11.0)
        self.assertGreater(r["p_eff_kw"], 5.5)

    def test_no_throttling_no_lead(self):
        r = lead_time(ENERGY, DEP, NOW, 11.0, quarters(NOW, DEP, 11.0), EFF)
        self.assertEqual((r["lead_min"], r["reason"]), (0, "none"))
        self.assertEqual(lead_time(ENERGY, DEP, NOW, 11.0, {}, EFF)["lead_min"], 0)   # nothing known: the full power

    def test_capped_at_three_hours(self):
        r = lead_time(ENERGY, DEP, NOW, 11.0, quarters(NOW, DEP, 1.0), EFF)
        self.assertEqual(CAP_H, 3.0)
        self.assertEqual((r["lead_min"], r["reason"]), (180, "capped"))
        self.assertEqual(lead_time(ENERGY, DEP, NOW, 11.0, quarters(NOW, DEP, 0.0), EFF)["lead_min"], 180)   # no room at all

    def test_departure_close_to_now_is_never_moved_before_now(self):
        now = DEP - timedelta(minutes=30)
        r = lead_time(ENERGY, DEP, now, 11.0, quarters(now - Q, DEP, 5.5), EFF)
        self.assertGreater(DEP - timedelta(minutes=r["lead_min"]), now)
        self.assertGreaterEqual(DEP - timedelta(minutes=r["lead_min"]), now + MIN_AHEAD)
        self.assertEqual(r["reason"], "now")
        r = lead_time(ENERGY, DEP, DEP - timedelta(minutes=1), 11.0, quarters(now, DEP, 5.5), EFF)
        self.assertEqual(r["lead_min"], 0)   # less than the minimum distance left: nothing is moved

    def test_iteration_converges_to_the_exact_window(self):
        power = case_0112()
        r = lead_time(ENERGY, DEP, NOW, 11.0, power, EFF)
        self.assertLessEqual(r["iterations"], 3)
        t_full = ENERGY / (11.0 * EFF)
        exact = exact_window_h(power, ENERGY / EFF)
        self.assertAlmostEqual(r["lead_min"], (exact - t_full) * 1.1 * 60, delta=3)
        # self-consistent: the time at the mean power of the window is the window
        window = t_full + r["lead_min"] / 60 / 1.1
        self.assertAlmostEqual(ENERGY / (r["p_eff_kw"] * EFF), window, delta=3 / 60)

    def test_no_energy_no_lead(self):
        for e in (0.0, None, 0.01):
            with self.subTest(energy=e):
                r = lead_time(e, DEP, NOW, 11.0, case_0112(), EFF)
                self.assertEqual((r["lead_min"], r["reason"]), (0, "no_energy"))

    def test_departure_past_or_missing(self):
        for dep in (None, NOW, NOW - Q):
            with self.subTest(dep=dep):
                self.assertEqual(lead_time(ENERGY, dep, NOW, 11.0, case_0112(), EFF)["reason"], "no_departure")

    def test_mean_power_is_weighted_by_time(self):
        power = {NOW: 4.0, NOW + Q: 8.0}
        self.assertAlmostEqual(mean_power(power, NOW, NOW + 2 * Q, 11.0), 6.0)
        self.assertAlmostEqual(mean_power(power, NOW + timedelta(minutes=10), NOW + 2 * Q, 11.0), (4 * 5 + 8 * 15) / 20)
        self.assertAlmostEqual(mean_power(power, NOW + Q, NOW + 3 * Q, 11.0), (8 + 11) / 2)   # not known: the full power


class GuardTests(unittest.TestCase):
    def test_reserve_from_the_risk_windows_like_the_guard(self):
        res, why = guard_reserve(GUARD, NOW, DEP)
        self.assertIsNone(why)
        self.assertEqual(res[datetime(2026, 12, 1, 2, 15, tzinfo=TZ)], 3.0)            # high - typical, at most 3 kW
        self.assertEqual(res[datetime(2026, 12, 1, 4, 15, tzinfo=TZ)], 3.0)
        self.assertNotIn(datetime(2026, 12, 1, 4, 30, tzinfo=TZ), res)
        small = {**GUARD, "windows": [{**GUARD["windows"][0], "high_kw": 8.3}]}       # a spike below 0.5 kW: no reserve
        self.assertEqual(guard_reserve(small, NOW, DEP)[0], {})
        now = {**GUARD, "windows": [], "reserve_now_kw": 1.5}                           # the running quarter hour from the status
        self.assertEqual(guard_reserve(now, NOW + timedelta(minutes=7), DEP)[0], {NOW: 1.5})

    def test_without_the_guard_or_its_conditions_nothing(self):
        for guard, why in ((None, "no_guard"), ({**GUARD, "linked": False}, "no_guard"), ({**GUARD, "paused": True}, "paused"),
                           ({**GUARD, "mode": "observe"}, "guard_off"), ({**GUARD, "mode": "off"}, "guard_off"),
                           ({**GUARD, "predictive": False}, "predictive_off"), ({**GUARD, "predictive": None}, "predictive_off")):
            with self.subTest(why=why, guard=guard and {k: guard[k] for k in ("linked", "mode", "predictive", "paused")}):
                self.assertEqual(guard_reserve(guard, NOW, DEP), (None, why))

    def test_quarter_power_below_the_target(self):
        res, _ = guard_reserve(GUARD, NOW, DEP)
        p = quarter_power(NOW, DEP, 11.0, load=LOAD, target_kw=9.5, reserve=res)
        self.assertEqual(p[datetime(2026, 12, 1, 3, 0, tzinfo=TZ)], 5.5)    # 9.5 - house 1.0 - reserve 3.0 (as on 01.12.)
        self.assertEqual(p[datetime(2026, 12, 1, 5, 0, tzinfo=TZ)], 8.5)    # no reserve: below the target all the same
        p = quarter_power(NOW, DEP, 11.0, load=LOAD, target_kw=20.0, reserve={}, others={NOW: 2.0})
        self.assertEqual((p[NOW], p[NOW + Q]), (11.0, 11.0))                # the wallbox maximum
        p = quarter_power(NOW, DEP, 11.0, load=LOAD, target_kw=9.5, reserve={}, others={NOW: 2.0})
        self.assertEqual(p[NOW], 6.5)                                       # another car's plan counts like the house
        self.assertEqual(quarter_power(NOW, DEP, 11.0, load=LOAD, target_kw=0.5, reserve=res)[NOW], 0.0)   # never below 0

    def test_needs_grid(self):
        self.assertTrue(needs_grid(GRID))
        self.assertFalse(needs_grid(SUN))
        self.assertFalse(needs_grid([]))
        self.assertFalse(needs_grid(None))


class ThrottleLeadTests(unittest.TestCase):
    def lead(self, **kw):
        args = {"guard": GUARD, "load": LOAD, "target_kw": 9.5, "windows": GRID}
        args.update(kw)
        return throttle_lead(ENERGY, DEP, NOW, 11.0, EFF, **args)

    def test_case_of_01_12_with_the_guard_values(self):
        r = self.lead()
        self.assertGreaterEqual(r["lead_min"], 40)
        self.assertEqual(r["reason"], "throttle")

    def test_guard_paused_no_lead(self):
        self.assertEqual(self.lead(guard={**GUARD, "paused": True}),
                         {"lead_min": 0, "p_eff_kw": None, "reason": "paused", "source": "estimate"})

    def test_link_off_no_lead(self):
        self.assertEqual(self.lead(guard={**GUARD, "linked": False})["lead_min"], 0)
        self.assertEqual(self.lead(guard=None)["reason"], "no_guard")

    def test_predictive_off_no_lead(self):
        self.assertEqual(self.lead(guard={**GUARD, "predictive": False})["reason"], "predictive_off")

    def test_sun_only_no_lead(self):
        r = self.lead(windows=SUN)
        self.assertEqual((r["lead_min"], r["reason"]), (0, "sun"))

    def test_no_load_forecast_no_lead(self):
        self.assertEqual(self.lead(target_kw=None)["reason"], "no_forecast")

    def test_no_throttling_expected_no_lead(self):
        r = self.lead(guard={**GUARD, "windows": []}, target_kw=20.0)
        self.assertEqual((r["lead_min"], r["reason"]), (0, "none"))

    def test_no_energy_no_lead(self):
        self.assertEqual(throttle_lead(0.0, DEP, NOW, 11.0, EFF, guard=GUARD, load=LOAD, target_kw=9.5, windows=GRID)["lead_min"], 0)


# the guard's own reserve plan (viertelstunden_waechter, branch reserve-plan): 96 quarter hours from the current one, the reserve
# only in the risk quarter hours. 01.12.: risk window 04:30 with a spike of 11.3 kW over a typical 0.3 kW - 3.0 kW (the cap) in
# 04:30 and 04:45, the guard's target 9.5 kW.
RISK = (datetime(2026, 12, 1, 4, 30, tzinfo=TZ), datetime(2026, 12, 1, 4, 45, tzinfo=TZ))


def reserve_plan(first: datetime = NOW, n: int = 96, target: float = 9.5, risk=RISK) -> list[dict]:
    return [{"start": (first + k * Q).isoformat(), "reserve_kw": 3.0 if first + k * Q in risk else 0.0, "target_kw": target}
            for k in range(n)]


ESTIMATE = {**GUARD, "windows": [{"start": RISK[0].isoformat(), "end": (RISK[1] + Q).isoformat(), "high_kw": 11.3,
                                  "typical_kw": 0.3}]}
PLANNED = {**ESTIMATE, "reserve_plan": reserve_plan(), "reserve_plan_computed_at": (NOW - timedelta(minutes=5)).isoformat()}


class ReservePlanTests(unittest.TestCase):
    def lead(self, guard, **kw):
        args = {"guard": guard, "load": LOAD, "target_kw": 9.5, "windows": GRID}
        args.update(kw)
        return throttle_lead(ENERGY, DEP, NOW, 11.0, EFF, **args)

    def test_case_of_01_12_plan_and_estimate_of_the_same_size(self):
        plan, est = self.lead(PLANNED), self.lead(ESTIMATE)
        self.assertEqual((plan["reason"], plan["source"]), ("throttle", "plan"))
        self.assertEqual((est["reason"], est["source"]), ("throttle", "estimate"))
        self.assertGreaterEqual(plan["lead_min"], 40)
        self.assertLessEqual(abs(plan["lead_min"] - est["lead_min"]), 10)
        self.assertLessEqual(abs(plan["p_eff_kw"] - est["p_eff_kw"]), 0.5)

    def test_power_from_the_plan_reserve_only_in_the_risk_quarters(self):
        reserve, targets = guard_plan(PLANNED, NOW, DEP)
        self.assertEqual(reserve, {RISK[0]: 3.0, RISK[1]: 3.0})
        p = quarter_power(NOW, DEP, 11.0, load=LOAD, target_kw=None, reserve=reserve, targets=targets)
        self.assertEqual(p[datetime(2026, 12, 1, 3, 0, tzinfo=TZ)], 8.5)    # 9.5 - house 1.0, no reserve before the risk
        self.assertEqual(p[RISK[0]], 5.5)                                   # 9.5 - 1.0 - 3.0
        self.assertEqual(p[datetime(2026, 12, 1, 5, 0, tzinfo=TZ)], 8.5)

    def test_the_target_comes_from_the_plan_not_from_plugwhen(self):
        guard = {**PLANNED, "reserve_plan": reserve_plan(target=7.5, risk=())}
        _, targets = guard_plan(guard, NOW, DEP)
        p = quarter_power(NOW, DEP, 11.0, load=LOAD, target_kw=9.5, reserve={}, targets=targets)
        self.assertEqual(p[NOW + Q], 6.5)
        r = self.lead(guard, target_kw=None)                                # even without a target of Plugwhen
        self.assertEqual((r["reason"], r["source"]), ("throttle", "plan"))
        self.assertLess(r["p_eff_kw"], 7.0)

    def test_empty_plan_no_throttling_expected(self):
        r = self.lead({**PLANNED, "reserve_plan": []})
        self.assertEqual(r, {"lead_min": 0, "p_eff_kw": None, "reason": "none", "source": "plan"})

    def test_stale_plan_falls_back_to_the_estimate(self):
        self.assertEqual(PLAN_MAX_AGE, timedelta(hours=1))
        est = self.lead(ESTIMATE)
        for at in ((NOW - timedelta(minutes=61)).isoformat(), None, "kaputt", "2026-11-30T21:00:00"):   # old, missing, no zone
            with self.subTest(at=at):
                guard = {**PLANNED, "reserve_plan_computed_at": at, "reserve_plan": []}
                self.assertIsNone(guard_plan(guard, NOW, DEP))
                self.assertEqual(self.lead(guard), est)
        guard = {**PLANNED, "reserve_plan_computed_at": (NOW - timedelta(minutes=59)).isoformat()}
        self.assertEqual(self.lead(guard)["source"], "plan")

    def test_missing_attribute_falls_back_to_the_estimate(self):
        for guard in (ESTIMATE, {**PLANNED, "reserve_plan": None}, {**PLANNED, "reserve_plan": "x"}):
            with self.subTest(plan=guard.get("reserve_plan")):
                self.assertIsNone(guard_plan(guard, NOW, DEP))
                self.assertEqual(self.lead(guard), self.lead(ESTIMATE))
        broken = {**PLANNED, "reserve_plan": [{"start": "x"}, {"reserve_kw": 1.0}]}   # nothing usable in it: as missing
        self.assertEqual(self.lead(broken)["source"], "estimate")

    def test_gap_before_and_after_the_plan_last_known_target_without_reserve(self):
        # the plan begins an hour later and holds 8 quarter hours only: not the estimate, the target known from the plan
        first = NOW + timedelta(hours=1)
        guard = {**PLANNED, "reserve_plan": reserve_plan(first, 8, target=7.5, risk=(first + Q,))}
        reserve, targets = guard_plan(guard, NOW, DEP)
        self.assertEqual(reserve, {first + Q: 3.0})
        self.assertEqual((targets[NOW], targets[first + 2 * Q], targets[DEP - Q]), (7.5, 7.5, 7.5))
        guard["reserve_plan"][3]["target_kw"] = 8.0
        _, targets = guard_plan(guard, NOW, DEP)
        self.assertEqual((targets[first + 3 * Q], targets[first + 4 * Q], targets[DEP - Q]), (8.0, 7.5, 7.5))
        guard["reserve_plan"][-1]["target_kw"] = 9.0
        _, targets = guard_plan(guard, NOW, DEP)
        self.assertEqual(targets[DEP - Q], 9.0)                           # after the plan: its last target

    def test_quarters_of_the_plan_before_now_are_not_used(self):
        first = NOW - timedelta(minutes=30)
        guard = {**PLANNED, "reserve_plan": reserve_plan(first, risk=(first, NOW))}
        reserve, _ = guard_plan(guard, NOW + timedelta(minutes=7), DEP)
        self.assertEqual(reserve, {NOW: 3.0})

    def test_conditions_first_with_a_plan_too(self):
        for kw, why in (({"paused": True}, "paused"), ({"predictive": False}, "predictive_off"), ({"mode": "observe"}, "guard_off")):
            with self.subTest(why=why):
                r = self.lead({**PLANNED, **kw})
                self.assertEqual((r["lead_min"], r["reason"], r["source"]), (0, why, "plan"))

    def test_source(self):
        self.assertIsNone(self.lead(None)["source"])
        self.assertIsNone(self.lead({**PLANNED, "linked": False})["source"])
        self.assertIsNone(self.lead(PLANNED, windows=SUN)["source"])
        self.assertEqual(self.lead(PLANNED)["source"], "plan")
        self.assertEqual(self.lead(GUARD)["source"], "estimate")
        self.assertEqual(self.lead(ESTIMATE, load=None)["source"], "estimate")


if __name__ == "__main__":
    unittest.main()
