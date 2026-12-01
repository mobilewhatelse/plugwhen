"""L1 (KONZEPT_ALLE_WALLBOXEN): the plan to the next departure counts the sun only in hours in which the car is usually plugged in
(voraus.usable_avail, applied before make_plan; plan.py stays as it is). The running plug-in time stays in full (the car is plugged
in); without a learned habit the forecast counts only until the end of today."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import voraus as vo  # noqa: E402
from plan import make_plan  # noqa: E402

TZ = timezone(timedelta(hours=1))
THU9 = datetime(2027, 1, 14, 9, 0, tzinfo=TZ)        # Thursday 09:00
Q = timedelta(minutes=15)


def sun(day: datetime, h0: int, h1: int, kw: float = 4.0) -> dict[datetime, float]:
    out, t = {}, day.replace(hour=h0, minute=0)
    while t < day.replace(hour=h1, minute=0):
        out[t] = kw
        t += Q
    return out


def habit(home_by_day: dict[int, tuple[int, int]]) -> dict[tuple[int, int], float]:
    """Plugged in (1.0) per weekday in the hours [h0, h1), else 0."""
    return {(wd, h): (1.0 if wd in home_by_day and home_by_day[wd][0] <= h < home_by_day[wd][1] else 0.0)
            for wd in range(7) for h in range(24)}


class UsableAvailTests(unittest.TestCase):
    def test_the_example_of_the_concept_no_sun_friday_when_the_car_is_away(self):
        # Thursday 09:00 plugged in, sun Thursday and Friday noon; on Friday the car is usually away 08-18: no sun Friday
        avail = {**sun(THU9, 11, 14), **sun(THU9 + timedelta(days=1), 11, 14)}
        share = habit({3: (0, 24), 4: (18, 24)})
        out = vo.usable_avail(THU9, avail, share, plugged=True)
        fri = THU9 + timedelta(days=1)
        self.assertTrue(all(out.get(t, 0.0) == 0.0 for t in sun(fri, 11, 14)))
        self.assertTrue(all(out[t] == 4.0 for t in sun(THU9, 11, 14)))

    def test_the_running_plug_in_time_stays_in_full(self):
        # plugged in now although the habit says the car is usually away at this time: the hours until the habit says "plugged
        # in" again (the running session) are full; afterwards weighted
        share = habit({3: (18, 24)})
        avail = sun(THU9, 9, 13)
        out = vo.usable_avail(THU9, avail, share, plugged=True)
        self.assertEqual(out[THU9], 4.0)                                   # the hour now
        self.assertEqual(out[THU9.replace(hour=12, minute=45)], 4.0)        # the same day, the car stays plugged in

    def test_weighted_by_the_share(self):
        share = {(wd, h): 0.5 for wd in range(7) for h in range(24)}
        fri = THU9 + timedelta(days=1)
        out = vo.usable_avail(THU9, sun(fri, 11, 12), share, plugged=True)
        self.assertEqual(out[fri.replace(hour=11)], 2.0)

    def test_not_plugged_in_everything_weighted(self):
        share = habit({3: (18, 24)})
        out = vo.usable_avail(THU9, sun(THU9, 9, 11), share, plugged=False)
        self.assertEqual(out.get(THU9, 0.0), 0.0)

    def test_without_a_habit_only_today(self):
        avail = {**sun(THU9, 11, 14), **sun(THU9 + timedelta(days=1), 11, 14)}
        out = vo.usable_avail(THU9, avail, None, plugged=True)
        self.assertEqual(set(out), set(sun(THU9, 11, 14)))
        self.assertIsNone(vo.usable_avail(THU9, None, None, plugged=True))

    def test_the_plan_then_takes_the_grid(self):
        # the plan with the weighted forecast: no sun quarter hour on Friday, the energy from the grid before the departure
        avail = {**sun(THU9, 11, 12), **sun(THU9 + timedelta(days=1), 11, 14)}
        share = habit({3: (0, 24), 4: (18, 24)})
        dep = THU9 + timedelta(days=1, hours=10)                               # Friday 19:00
        p = make_plan(THU9, dep, 12.0, 11.0, 1.4, available_kw=vo.usable_avail(THU9, avail, share, plugged=True), pref_kw=4.0)
        fri = (THU9 + timedelta(days=1)).date()
        self.assertFalse(any(k == "sun" and t.date() == fri for t, k in p["quarter_kinds"].items()))
        self.assertEqual(p["status"], "planned")
        self.assertAlmostEqual(p["available_kwh"], 4.0, delta=0.05)


if __name__ == "__main__":
    unittest.main()
