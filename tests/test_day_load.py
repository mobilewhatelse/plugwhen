"""The deduction from the solar forecast learned from the house load in the day (sun windows of the local log)."""

from __future__ import annotations

import json
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import ladeprotokoll as lp  # noqa: E402
from calibrate import (DAY_LOAD_DAYS, FULL_WINDOWS_DAY_LOAD, MIN_WINDOWS_DAY_LOAD, blend_deduct,  # noqa: E402
                       day_load_from_windows, solar_deduct)

TZ = timezone(timedelta(hours=1))
TODAY = date(2026, 11, 21)


def row(day: int, house_kw: float | None, hours: float = 3.0, cov: float | None = 1.0, hcov: float | None = None, month: int = 11):
    a = datetime(2026, month, day, 9, 0, tzinfo=TZ)
    r = {"f": a.isoformat(timespec="minutes"), "t": (a + timedelta(hours=hours)).isoformat(timespec="minutes"),
         "d": a.date().isoformat(), "house_kw": house_kw, "cov": cov}
    if hcov is not None:
        r["hcov"] = hcov
    return {k: v for k, v in r.items() if v is not None}


class DayLoadTest(unittest.TestCase):
    def test_median_of_the_windows(self):
        rows = [row(17, 0.9), row(18, 1.1), row(19, 1.0), row(20, 3.5), row(21, 0.95)]
        self.assertEqual(day_load_from_windows(rows, TODAY), (1.0, 5))

    def test_too_few_windows(self):
        rows = [row(20, 1.0), row(21, 1.2)]
        self.assertEqual(day_load_from_windows(rows, TODAY), (None, 2))
        self.assertEqual(day_load_from_windows([], TODAY), (None, 0))

    def test_bad_short_old_and_half_measured_windows_do_not_count(self):
        rows = [row(21, 1.0), row(20, 1.0), row(19, 1.0),
                row(18, 2.0, hours=0.25),                    # too short
                row(17, 2.0, cov=0.3),                       # mostly not measured
                row(16, 2.0, cov=1.0, hcov=0.2),             # the house load rests on too little (hcov before cov)
                row(21 - DAY_LOAD_DAYS, 2.0),                # too old
                row(15, None), {"house_kw": "x"}, {"f": "bad", "t": "bad", "house_kw": 1.0, "cov": 1}, None, "row"]
        self.assertEqual(day_load_from_windows(rows, TODAY), (1.0, 3))

    def test_limits(self):
        self.assertEqual(day_load_from_windows([row(d, 9.0) for d in (19, 20, 21)], TODAY)[0], 3.0)
        self.assertEqual(day_load_from_windows([row(d, 0.0) for d in (19, 20, 21)], TODAY)[0], 0.1)


class BlendTest(unittest.TestCase):
    def test_soft_transition(self):
        self.assertEqual(blend_deduct(0.27, None, 0), 0.27)
        self.assertEqual(blend_deduct(0.27, 1.0, MIN_WINDOWS_DAY_LOAD - 1), 0.27)
        three = blend_deduct(0.27, 1.0, MIN_WINDOWS_DAY_LOAD)
        self.assertTrue(0.27 < three < 1.0, three)
        self.assertLess(three, blend_deduct(0.27, 1.0, MIN_WINDOWS_DAY_LOAD + 1))
        self.assertEqual(blend_deduct(0.27, 1.0, FULL_WINDOWS_DAY_LOAD), 1.0)
        self.assertEqual(blend_deduct(0.27, 1.0, 50), 1.0)


class SolarDeductTest(unittest.TestCase):
    """21.11.2026: night base load 0.27 kW learned, about 1 kW house load measured from 9 to 12."""

    def test_the_setting_comes_first(self):
        self.assertEqual(solar_deduct("0.8", 0.27, (1.0, 10), 0.5), (0.8, "setting"))
        self.assertEqual(solar_deduct(0, 0.27, (1.0, 10), 0.5), (0.0, "setting"))   # 0 is a setting too

    def test_learned_from_the_day(self):
        self.assertEqual(solar_deduct(None, 0.27, (1.0, FULL_WINDOWS_DAY_LOAD), 0.5), (1.0, "learned_day"))
        kw, src = solar_deduct("", 0.27, (1.0, MIN_WINDOWS_DAY_LOAD), 0.5)
        self.assertEqual(src, "learned_day")
        self.assertTrue(0.27 < kw < 1.0)

    def test_without_night_value_the_default_is_the_start(self):
        kw, src = solar_deduct(None, None, (1.0, MIN_WINDOWS_DAY_LOAD), 0.5)
        self.assertEqual(src, "learned_day")
        self.assertTrue(0.5 < kw < 1.0)

    def test_too_few_windows_stays_as_before(self):
        self.assertEqual(solar_deduct(None, 0.27, (None, 2), 0.5), (0.27, "learned"))
        self.assertEqual(solar_deduct(None, None, (None, 0), 0.5), (0.5, "default"))
        self.assertEqual(solar_deduct("bad", None, (None, 0), 0.5), (0.5, "default"))


class FromTheLogTest(unittest.TestCase):
    """End to end: windows measured by WindowLog, through a restart (the store), into the deduction."""

    @staticmethod
    def measure(wl: lp.WindowLog, day: int) -> None:
        win = [{"from": f"2026-11-{day:02d}T09:00:00+01:00", "to": f"2026-11-{day:02d}T12:00:00+01:00", "sun_kwh": 5.4}]
        t = datetime(2026, 11, day, 8, 0, tzinfo=TZ)
        wl.step(t, win, 0.0, 0.0, 0.3)
        t = datetime(2026, 11, day, 9, 0, tzinfo=TZ)
        while t <= datetime(2026, 11, day, 12, 5, tzinfo=TZ):
            wl.step(t, win, 0.0, 1.3, 0.0)    # PV 1.3 kW, nothing to or from the grid, no charging: the house takes it all
            t += timedelta(minutes=5)

    def test_learned_and_kept_across_a_restart(self):
        wl = lp.WindowLog()
        for d in (18, 19):
            self.measure(wl, d)
        self.assertEqual(day_load_from_windows(wl.rows, TODAY), (None, 2))
        self.assertEqual(solar_deduct(None, 0.27, day_load_from_windows(wl.rows, TODAY), 0.5), (0.27, "learned"))
        self.measure(wl, 20)
        self.assertEqual(wl.rows[-1]["hcov"], 1.0)
        again = lp.Protokoll(json.loads(json.dumps(lp.Protokoll({"windows": wl.to_dict()}).to_dict())))
        day = day_load_from_windows(again.windows.rows, TODAY)
        self.assertEqual(day, (1.3, 3))
        kw, src = solar_deduct(None, 0.27, day, 0.5)
        self.assertEqual(src, "learned_day")
        self.assertTrue(0.27 < kw < 1.3)
        for d in (21, 22, 23):
            self.measure(again.windows, d)
        self.assertEqual(solar_deduct(None, 0.27, day_load_from_windows(again.windows.rows, date(2026, 11, 23)), 0.5),
                         (1.3, "learned_day"))


if __name__ == "__main__":
    unittest.main()
