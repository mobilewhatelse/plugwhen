"""Tests for 'ready to switch?'."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from readiness import (DEPARTURE_DAYS, MIN_DEPARTURES, MIN_TARGET_PCT, TARGET_TOLERANCE_PCT,  # noqa: E402
                       departure_target, switch_readiness)

NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone(timedelta(hours=1)))
WEEK = [{"weekday": d, "samples": 8, "used": d < 6} for d in range(7)]   # Sunday not driven


class ReadinessTest(unittest.TestCase):
    def test_today_in_one_house(self):
        r = switch_readiness(WEEK, 1, None, 0, NOW)
        self.assertFalse(r["ready"])
        ok = {c["key"]: c["ok"] for c in r["checks"]}
        self.assertEqual(ok, {"trips": True, "compare_days": False, "agree": False, "solar": False})
        self.assertEqual(r["estimate"], "2026-11-22")   # 6 more comparison days, about every second day

    def test_ready(self):
        r = switch_readiness(WEEK, 7, 85, 6, NOW)
        self.assertTrue(r["ready"])
        self.assertIsNone(r["estimate"])

    def test_agreement_too_low(self):
        r = switch_readiness(WEEK, 9, 70, 6, NOW)
        self.assertFalse(r["ready"])
        self.assertIsNone(r["estimate"])          # nothing to wait for: the decisions do not fit yet

    def test_without_solar_plant_no_solar_check(self):
        r = switch_readiness(WEEK, 7, 90, None, NOW)
        self.assertTrue(r["ready"])
        self.assertNotIn("solar", [c["key"] for c in r["checks"]])

    def test_trips_not_learned(self):
        week = [{"weekday": d, "samples": 2 if d == 2 else 8, "used": True} for d in range(7)]
        r = switch_readiness(week, 7, 90, None, NOW)
        self.assertFalse(r["ready"])
        self.assertEqual(r["checks"][0]["value"], 6)
        self.assertFalse(switch_readiness([], 7, 90, None, NOW)["ready"])   # nothing learned at all


def deps(*pairs, start=NOW.date(), step=1):
    """DayLog rows: one departure per day back from `start`, (soc, target) per pair; None leaves the field out."""
    rows = {}
    for i, (soc, tgt) in enumerate(pairs):
        row = {"out": "07:30"}
        if soc is not None:
            row["soc"] = soc
        if tgt is not None:
            row["tgt"] = tgt
        rows[(start - timedelta(days=i * step)).isoformat()] = row
    return rows


class DepartureTargetTest(unittest.TestCase):
    """0.10.2 (user 28.11.2026): for a wallbox with its own next-trip mode what counts is whether the car was as full as planned."""

    def test_constants(self):
        self.assertEqual((TARGET_TOLERANCE_PCT, MIN_TARGET_PCT, MIN_DEPARTURES, DEPARTURE_DAYS), (3, 80, 7, 30))

    def test_exactly_the_tolerance_counts(self):
        r = departure_target(deps((77, 80), (76.9, 80)), NOW)
        self.assertEqual((r["departures"], r["reached"]), (2, 1))

    def test_exactly_80_percent(self):
        r = departure_target(deps(*([(80, 80)] * 8 + [(50, 80)] * 2)), NOW)
        self.assertEqual((r["departures"], r["reached"], r["pct"], r["ok"]), (10, 8, 80, True))
        r = departure_target(deps(*([(80, 80)] * 7 + [(50, 80)] * 2)), NOW)   # 77.8 %
        self.assertFalse(r["ok"])
        self.assertEqual(r["pct"], 77)                                       # never shown as 80 while it is open

    def test_six_of_seven(self):
        r = departure_target(deps(*([(90, 80)] * 6 + [(60, 80)])), NOW)
        self.assertEqual((r["departures"], r["reached"], r["pct"], r["ok"]), (7, 6, 85, True))

    def test_fewer_than_seven_stays_open(self):
        r = departure_target(deps(*([(90, 80)] * 6)), NOW)
        self.assertEqual((r["departures"], r["reached"], r["ok"]), (6, 6, False))
        self.assertEqual(r["pct"], 100)

    def test_without_soc_or_target_it_does_not_count(self):
        rows = deps((None, 80), (90, None), (None, None), (90, 0), (90, "x"), (90, 80))
        rows["2026-11-01"] = {"soc": 90, "tgt": 80}                            # a target without unplugging is no departure
        rows["2026-10-31"] = {"o0": 1.0}
        r = departure_target(rows, NOW)
        self.assertEqual((r["departures"], r["reached"]), (1, 1))
        self.assertEqual(departure_target({}, NOW), {"departures": 0, "reached": 0, "pct": None, "ok": False, "need": 7})
        self.assertEqual(departure_target(None, NOW)["departures"], 0)
        self.assertEqual(departure_target({"x": "y", "2026-13-01": {"out": "1", "soc": 1, "tgt": 1}}, NOW)["departures"], 0)

    def test_window_of_30_days(self):
        r = departure_target(deps(*([(90, 80)] * 31)), NOW)   # today and 29 days back count: the oldest one is out
        self.assertEqual(r["departures"], 30)
        future = {(NOW.date() + timedelta(days=1)).isoformat(): {"out": "07:00", "soc": 90, "tgt": 80}}
        self.assertEqual(departure_target(future, NOW)["departures"], 0)

    def test_summer_time(self):
        # 25.10.2026 the clocks went back: a departure on 12.10. (summer time) is in the window of 10.11., one on 11.10. not
        rows = deps((90, 80), start=datetime(2026, 10, 12).date())
        rows.update(deps((90, 80), start=datetime(2026, 10, 11).date()))
        self.assertEqual(departure_target(rows, NOW)["departures"], 1)
        summer_now = datetime(2026, 3, 30, 6, 0, tzinfo=timezone(timedelta(hours=2)))   # the day after the change in spring
        rows = deps((90, 80), start=datetime(2026, 2, 28).date())
        rows.update(deps((90, 80), start=datetime(2026, 3, 1).date()))
        self.assertEqual(departure_target(rows, summer_now)["departures"], 1)


class ReadinessTripTest(unittest.TestCase):
    """For `trip` the departures replace "days with a comparison" and "decided the same"; the other checks stay."""

    @staticmethod
    def _deps(n, reached):
        return departure_target(deps(*([(90, 80)] * reached + [(50, 80)] * (n - reached))), NOW)

    def test_trip_ready_without_agreement(self):
        r = switch_readiness(WEEK, 0, 48, 6, NOW, departures=self._deps(7, 6))
        self.assertTrue(r["ready"])
        keys = [c["key"] for c in r["checks"]]
        self.assertEqual(keys, ["trips", "departures", "departure_target", "solar"])
        dt = r["checks"][2]
        self.assertEqual((dt["value"], dt["need"], dt["count"], dt["min"], dt["reached"]), (85, 80, 7, 7, 6))
        self.assertIsNone(r["estimate"])

    def test_trip_too_few_departures(self):
        r = switch_readiness(WEEK, 19, 48, 6, NOW, departures=self._deps(4, 4))
        self.assertFalse(r["ready"])
        ok = {c["key"]: c["ok"] for c in r["checks"]}
        self.assertEqual(ok, {"trips": True, "departures": False, "departure_target": False, "solar": True})
        self.assertEqual(r["checks"][1]["value"], 4)
        self.assertEqual(r["checks"][1]["need"], 7)
        self.assertEqual(r["estimate"], "2026-11-13")   # 3 departures missing, the car is driven on 6 of 7 days: 3.5 days

    def test_trip_target_too_often_missed(self):
        r = switch_readiness(WEEK, 19, 95, 6, NOW, departures=self._deps(10, 7))
        self.assertFalse(r["ready"])
        self.assertIsNone(r["estimate"])                # enough departures, nothing to wait for
        self.assertTrue(r["checks"][1]["ok"])
        self.assertFalse(r["checks"][2]["ok"])

    def test_trip_solar_still_waits(self):
        r = switch_readiness(WEEK, 0, None, 1, NOW, departures=self._deps(8, 8))
        self.assertFalse(r["ready"])
        self.assertEqual(r["estimate"], "2026-11-14")   # 4 more solar days

    def test_other_wallboxes_unchanged(self):
        # regression: the values of today, without departures, exactly as in 0.10.1
        r = switch_readiness(WEEK, 1, None, 0, NOW)
        self.assertEqual(r, {"ready": False, "estimate": "2026-11-22", "checks": [
            {"key": "trips", "ok": True, "value": 6, "need": 6}, {"key": "compare_days", "ok": False, "value": 1, "need": 7},
            {"key": "agree", "ok": False, "value": None, "need": 80}, {"key": "solar", "ok": False, "value": 0, "need": 5}]})
        r = switch_readiness(WEEK, 19, 48, 6, NOW, departures=None)
        self.assertEqual([c["key"] for c in r["checks"]], ["trips", "compare_days", "agree", "solar"])
        self.assertFalse(r["ready"])


if __name__ == "__main__":
    unittest.main()
