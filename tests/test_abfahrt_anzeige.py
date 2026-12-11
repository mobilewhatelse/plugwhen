"""Display of the learned departure (0.11.0): the typical departure to the minute where people read "departure".

The charging plan keeps the early departure (the car ready in time); only what is shown changes: the week rows show the
typical departure, the card of the next departure says "about 07:45 · ready by 07:00", the week plan sensor's `departure`
is the typical one, the tile of the departure sensor (the planning value) is labelled as such.
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import dashboard  # noqa: E402
import heute  # noqa: E402
from horizon import Trip, horizon_plan  # noqa: E402
from learning import DayRecord, MobilityModel  # noqa: E402

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 11, 22, 12, 57, tzinfo=TZ)          # Sunday
CAP, CONS, EFF = 77.0, 0.21, 0.87
MON = datetime(2026, 11, 23).date()


def at(day, h, m=0):
    return NOW.replace(hour=0, minute=0) + timedelta(days=day, hours=h, minutes=m)


def hm(h, m):
    return h + m / 60.0


# learned: workdays planned (early) at 07:00, typically left at 07:45; Saturday from the calendar at 13:00
TYPICAL = {wd: (7.0, hm(7, 45)) for wd in range(5)}


def horizon():
    trips = [Trip(at(d, 7, 0), 27, 100, 46) for d in range(1, 6)] + [Trip(at(6, 13), 47, 120, 72)]
    return horizon_plan(NOW, 0.59 * CAP, CAP, CONS, trips, None, 11.0, efficiency=EFF, pref_kw=4.0)


class TypicalDepartureTest(unittest.TestCase):
    def test_typical_from_the_refined_weekday(self):
        m = MobilityModel()
        for i, (h, e) in enumerate([(7.0, False), (7.0, False), (hm(7, 49), True), (7.0, False), (hm(7, 45), True)]):
            m.add_day(DayRecord(MON + timedelta(days=4, weeks=i), km=30.0, first_move_hour=h, plug_pull=e))
        p = m.plan(4)
        self.assertAlmostEqual(p.departure_typical, hm(7, 45))   # the hour values of 07 take the earliest minute 07:45
        self.assertEqual(p.departure_hour, 7.0)                    # the charging plan is unchanged
        self.assertEqual(p.departure_early, 7.0)

    def test_without_minute_values_the_median(self):
        m = MobilityModel()
        for i, h in enumerate([7.0, 8.0, 7.0]):
            m.add_day(DayRecord(MON + timedelta(weeks=i), km=30.0, first_move_hour=h))
        self.assertEqual(m.plan(0).departure_typical, 7.0)


class NextCardTest(unittest.TestCase):
    def test_learned_departure_shows_about_and_ready_by(self):
        for lang, want in (("de", "Abfahrt ca. 07:45 · bereit bis 07:00"), ("en", "leaves about 07:45 · ready by 07:00")):
            with self.subTest(lang=lang):
                svg, alt = heute.chart_next(NOW, soc=60.0, plugged=True, target_soc=70.0, km=None, departure=at(1, 7, 0),
                                            typical=TYPICAL, lang=lang)
                self.assertIn(want, svg)

    def test_other_departure_unchanged(self):
        svg, _ = heute.chart_next(NOW, soc=60.0, plugged=True, target_soc=70.0, km=None, departure=at(1, 9, 15), typical=TYPICAL,
                                  lang="de")
        self.assertNotIn("ca.", svg)
        self.assertIn("09:15", svg)

    def test_same_time_unchanged(self):
        svg, _ = heute.chart_next(NOW, soc=60.0, plugged=True, target_soc=70.0, km=None, departure=at(1, 7, 0),
                                  typical={1: (7.0, 7.0)}, lang="de")
        self.assertNotIn("bereit bis", svg)


class WeekRowsTest(unittest.TestCase):
    def test_rows_show_the_typical_departure(self):
        svg, _ = heute.chart_week(NOW, soc=59.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=horizon(),
                                  typical=TYPICAL, lang="de")
        self.assertIn(">07:45<", svg)
        self.assertNotIn(">07:00<", svg)
        self.assertIn(">13:00<", svg)                       # the calendar trip on Saturday as it is

    def test_without_typical_as_before(self):
        svg, _ = heute.chart_week(NOW, soc=59.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, horizon=horizon(), lang="de")
        self.assertIn(">07:00<", svg)

    def test_today_view_passes_it_on(self):
        out = heute.today_view(NOW, soc=59.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, efficiency_learned=True,
                               plan={"status": "not_needed", "windows": []}, departure=at(1, 7, 0), target_soc=45.0,
                               horizon=horizon(), plugged=False, notice_kind=None, pre_evening=None, daily_cap=80.0, lang="de",
                               typical=TYPICAL)
        self.assertIn(">07:45<", out["week_chart"])


class WayTest(unittest.TestCase):
    def test_timeline_trips_typical_and_end_marked(self):
        plan = {"status": "planned", "planned_kwh": 10.0, "available_kwh": 0.0,
                "windows": [{"start": at(0, 22, 0).isoformat(), "end": at(1, 1, 0).isoformat(), "energy_kwh": 10.0, "available_kwh": 0.0}]}
        svg, alt = heute.chart_way(NOW, soc=40.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, plan=plan, departure=at(1, 7, 0),
                                   target_soc=60.0, horizon=horizon(), lang="de", typical=TYPICAL)
        self.assertIn("Abfahrt ca. 07:45", svg)            # the end: ready at 07:00 (the time), the car leaves about 07:45
        self.assertIn(">Ladeplan bis<", svg)
        self.assertNotIn("…", svg)                            # nothing cut
        plain, _ = heute.chart_way(NOW, soc=40.0, capacity_kwh=CAP, consumption=CONS, efficiency=EFF, plan=plan, departure=at(1, 7, 0),
                                   target_soc=60.0, horizon=horizon(), lang="de")
        self.assertNotIn("ca. 07:45", plain)


class TileLabelTest(unittest.TestCase):
    def test_the_departure_tile_says_it_is_the_planning_value(self):
        self.assertEqual(dashboard.TEXT["de"]["departure"], "Geplant bis (Abfahrt)")
        self.assertEqual(dashboard.TEXT["en"]["departure"], "Planned until (departure)")


if __name__ == "__main__":
    unittest.main()
