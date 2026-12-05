"""The charge curve per car (ladekurve.py, Plugwhen 0.11.0, step 1 of 3): the mean charging power per state-of-charge band
(80-85, 85-90, 90-95, 95-100 %), only written down, the planning does not use it yet.

A piece is the time between two changes of the state of charge; it counts only if nothing made the power artificially low (the
guard throttled, Plugwhen's own current, sun mode, a shared wallbox) and the data are clear (no gap, no restart, no jump, no stale
state of charge). Every rule of exclusion has a test here. The store survives missing and broken fields and stays small."""

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import ladekurve as lk  # noqa: E402
import ladeprotokoll as lp  # noqa: E402

TZ = timezone(timedelta(hours=1))
T0 = datetime(2026, 12, 3, 4, 0, tzinfo=TZ)


def m(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def ride(log: lk.CurveLog, socs: list[tuple[float, float]], kw: float = 11.0, every: float = 1.0, end: float | None = None,
         flags_at=None, active_at=None, phases: int | None = 3, capacity: float | None = None, kw_at=None) -> None:
    """Samples every `every` minutes from 0 to `end`; `socs` = [(minute, soc)] the state of charge changes at that minute
    (soc_at = that minute exactly). `flags_at(minute)`, `active_at(minute)`, `kw_at(minute)` change single samples."""
    end = end if end is not None else socs[-1][0] + every
    changes = sorted(socs)
    t = 0.0
    while t <= end + 1e-9:
        q, at = None, None
        for when, value in changes:
            if when <= t + 1e-9:
                q, at = value, when
        log.step(m(t), active=active_at(t) if active_at else True, kw=kw_at(t) if kw_at else kw, soc=q,
                 soc_at=m(at) if at is not None else None, phases=phases, flags=flags_at(t) if flags_at else (),
                 charging=True, capacity_kwh=capacity)
        t += every


def band(log: lk.CurveLog, key: str) -> dict:
    return next(b for b in log.view()["bands"] if b["band"] == key)


class CleanTests(unittest.TestCase):
    def test_bands(self):
        self.assertEqual([b["band"] for b in lk.CurveLog().view()["bands"]], ["80-85", "85-90", "90-95", "95-100"])
        self.assertEqual(lk.band_key(80, 81), "80")
        self.assertEqual(lk.band_key(84, 85), "80")
        self.assertEqual(lk.band_key(85, 86), "85")
        self.assertEqual(lk.band_key(99, 100), "95")
        self.assertIsNone(lk.band_key(84, 86))   # across a border
        self.assertIsNone(lk.band_key(79, 80))   # below 80 nothing is written
        self.assertEqual(lk.band_at(84.5), "80")
        self.assertIsNone(lk.band_at(100))
        self.assertIsNone(lk.band_at(70))

    def test_one_percent_steps_give_the_power(self):
        log = lk.CurveLog()
        # 80 at minute 0 (first seen: no piece), then every 4 minutes one percent at 11 kW
        ride(log, [(0, 80), (4, 81), (8, 82), (12, 83), (16, 84), (20, 85)])
        b = band(log, "80-85")
        self.assertEqual(b["pieces"], 4)        # 81->82, 82->83, 83->84, 84->85 (80->81: 80 was only seen, not its beginning)
        self.assertAlmostEqual(b["kw"], 11.0, places=1)
        self.assertEqual(b["minutes"], 16)
        self.assertEqual(b["pct"], 4)
        self.assertAlmostEqual(b["min_per_pct"], 4.0, places=1)
        self.assertEqual(b["phases"], 3)
        self.assertEqual(b["skipped"], 0)
        self.assertEqual(b["charges"], 1)

    def test_first_value_is_never_the_beginning(self):
        """The value seen at the start of the charge may be old: the first piece begins only at the first change seen."""
        log = lk.CurveLog()
        ride(log, [(0, 90), (30, 91)])   # 90 seen at 0, 91 at 30: the 30 minutes are no piece
        self.assertEqual(band(log, "90-95")["pieces"], 0)
        self.assertEqual(band(log, "90-95")["skipped"], 0)

    def test_change_time_from_the_state_not_from_the_sample(self):
        """The change is counted at the time the state changed (soc_at), not when Plugwhen happened to look."""
        log = lk.CurveLog()
        log.step(m(0), active=True, kw=6.0, soc=90, soc_at=m(0), phases=3, charging=True)
        log.step(m(1), active=True, kw=6.0, soc=91, soc_at=m(0.5), phases=3, charging=True)     # changed at 0:30
        log.step(m(6), active=True, kw=6.0, soc=92, soc_at=m(5.5), phases=3, charging=True)     # changed at 5:30
        b = band(log, "90-95")
        self.assertEqual(b["pieces"], 1)
        self.assertAlmostEqual(b["minutes"], 5, places=0)
        self.assertAlmostEqual(b["kw"], 6.0, places=1)

    def test_falling_power_lands_in_its_band(self):
        log = lk.CurveLog()
        kw_at = lambda t: 11.0 if t < 28 else 5.5   # noqa: E731   from 95 % on (minute 28) half the power
        socs = [(0, 88)] + [(4 * (i + 1), 88 + i + 1) for i in range(7)] + [(28 + 8 * (i + 1), 95 + i + 1) for i in range(5)]
        ride(log, socs, kw_at=kw_at)
        self.assertAlmostEqual(band(log, "85-90")["kw"], 11.0, places=1)
        self.assertAlmostEqual(band(log, "95-100")["kw"], 5.5, places=1)
        self.assertEqual(band(log, "95-100")["pieces"], 5)

    def test_coarse_steps_inside_one_band_count(self):
        """A car that reports in steps of 5 % inside one band still gives its power (the time per 5 % is measured)."""
        log = lk.CurveLog()
        ride(log, [(0, 75), (20, 80), (40, 85)])
        b = band(log, "80-85")
        self.assertEqual(b["pieces"], 1)
        self.assertEqual(b["pct"], 5)
        self.assertAlmostEqual(b["kw"], 11.0, places=1)

    def test_charges_are_counted_and_kept_gliding(self):
        log = lk.CurveLog()
        for k in range(lk.KEEP_CHARGES + 5):
            start = k * 120.0
            for i, q in enumerate((90, 91, 92)):
                log.step(m(start + 4 * i), active=True, kw=7.0, soc=q, soc_at=m(start + 4 * i), phases=3, charging=True)
            log.step(m(start + 9), active=False, kw=0.0, soc=92, soc_at=m(start + 8), phases=3, charging=False)   # the charge ended
        self.assertEqual(len(log.charges), lk.KEEP_CHARGES)
        b = band(log, "90-95")
        self.assertEqual(b["charges"], lk.KEEP_CHARGES)
        self.assertEqual(b["pieces"], lk.KEEP_CHARGES)
        self.assertEqual(log.view()["charges"], lk.KEEP_CHARGES)


class ExclusionTests(unittest.TestCase):
    """Every rule that leaves a piece out, and that it is noted ("skipped" with the reason)."""

    def assertSkipped(self, log, key, reason, pieces=0):
        b = band(log, key)
        self.assertEqual(b["pieces"], pieces, b)
        self.assertGreaterEqual(b["skipped"], 1, b)
        self.assertIn(reason, b["skipped_why"], b)

    def test_guard_throttled(self):
        log = lk.CurveLog()
        flags = lambda t: ("guard",) if 6 <= t < 9 else ()   # noqa: E731
        ride(log, [(0, 90), (4, 91), (8, 92), (12, 93), (16, 94)], flags_at=flags, kw_at=lambda t: 5.3 if 6 <= t < 9 else 11.0)
        self.assertSkipped(log, "90-95", "guard", pieces=1)   # 91->92 and 92->93 touched the throttle, 93->94 is clean
        self.assertEqual(band(log, "90-95")["skipped_why"]["guard"], 2)
        self.assertAlmostEqual(band(log, "90-95")["kw"], 11.0, places=1)   # the clean piece alone

    def test_guard_throttle_in_the_sample_that_ends_a_piece_counts(self):
        """Conservative: the flags seen in the sample that notices the change apply to the piece that ends there too."""
        log = lk.CurveLog()
        log.step(m(0), active=True, kw=11.0, soc=90, soc_at=m(0), phases=3, charging=True)
        log.step(m(4), active=True, kw=11.0, soc=91, soc_at=m(4), phases=3, charging=True)
        log.step(m(8), active=True, kw=5.0, soc=92, soc_at=m(8), phases=3, charging=True, flags=("guard",))
        self.assertSkipped(log, "90-95", "guard")

    def test_own_current_and_low_current_and_sun_and_shared(self):
        for reason in ("own_current", "current_low", "guard_unknown", "sun", "shared"):
            log = lk.CurveLog()
            ride(log, [(0, 85), (4, 86), (8, 87)], flags_at=lambda t, r=reason: (r,))
            self.assertSkipped(log, "85-90", reason)

    def test_stale_or_unknown_state_of_charge(self):
        log = lk.CurveLog()
        ride(log, [(0, 85), (4, 86), (8, 87)], flags_at=lambda t: ("soc_stale",) if t == 6 else ())
        self.assertSkipped(log, "85-90", "soc_stale")
        log = lk.CurveLog()
        log.step(m(0), active=True, kw=11.0, soc=85, soc_at=m(0), phases=3, charging=True)
        log.step(m(4), active=True, kw=11.0, soc=86, soc_at=m(4), phases=3, charging=True)
        log.step(m(6), active=True, kw=11.0, soc=None, soc_at=None, phases=3, charging=True)
        log.step(m(8), active=True, kw=11.0, soc=87, soc_at=m(8), phases=3, charging=True)
        self.assertSkipped(log, "85-90", "soc_unknown")

    def test_jump(self):
        log = lk.CurveLog()
        ride(log, [(0, 80), (4, 81), (20, 87), (24, 88)])   # 81 -> 87 in one report: more than 5 %
        b = band(log, "80-85")
        self.assertIn("jump", b["skipped_why"])
        self.assertEqual(b["pieces"], 0)
        self.assertEqual(band(log, "85-90")["pieces"], 1)   # 87 -> 88 clean again

    def test_across_a_border(self):
        log = lk.CurveLog()
        ride(log, [(0, 82), (4, 84), (8, 86), (12, 88)])   # 84 -> 86 crosses 85
        self.assertIn("cross", band(log, "80-85")["skipped_why"])
        self.assertEqual(band(log, "85-90")["pieces"], 1)

    def test_falling(self):
        log = lk.CurveLog()
        ride(log, [(0, 90), (4, 91), (8, 90), (12, 91), (16, 92)])
        self.assertIn("soc_down", band(log, "90-95")["skipped_why"])

    def test_gap(self):
        log = lk.CurveLog()
        log.step(m(0), active=True, kw=11.0, soc=90, soc_at=m(0), phases=3, charging=True)
        log.step(m(4), active=True, kw=11.0, soc=91, soc_at=m(4), phases=3, charging=True)
        log.step(m(30), active=True, kw=11.0, soc=92, soc_at=m(30), phases=3, charging=True)   # 26 minutes without a value
        self.assertSkipped(log, "90-95", "gap")

    def test_pause_inside_a_piece(self):
        log = lk.CurveLog()
        ride(log, [(0, 90), (4, 91), (12, 92)], active_at=lambda t: not 6 <= t < 9)
        self.assertSkipped(log, "90-95", "pause")

    def test_no_power(self):
        log = lk.CurveLog()
        ride(log, [(0, 90), (4, 91), (8, 92)], kw_at=lambda t: None if t == 5 else 11.0)
        self.assertSkipped(log, "90-95", "no_power")

    def test_phase_switch(self):
        log = lk.CurveLog()
        for t, q, ph in ((0, 90, 3), (4, 91, 3), (6, 91, 1), (8, 92, 1)):
            log.step(m(t), active=True, kw=11.0, soc=q, soc_at=m(t if q != 91 or t == 4 else 4), phases=ph, charging=True)
        self.assertSkipped(log, "90-95", "phases")

    def test_too_short_and_too_long(self):
        log = lk.CurveLog()
        log.step(m(0), active=True, kw=11.0, soc=90, soc_at=m(0), phases=3, charging=True)
        log.step(m(1), active=True, kw=11.0, soc=91, soc_at=m(1), phases=3, charging=True)
        log.step(m(1.2), active=True, kw=11.0, soc=92, soc_at=m(1.2), phases=3, charging=True)   # 12 s for one percent
        self.assertSkipped(log, "90-95", "short")
        log = lk.CurveLog()
        t = 0.0
        log.step(m(0), active=True, kw=1.0, soc=95, soc_at=m(0), phases=3, charging=True)
        log.step(m(1), active=True, kw=1.0, soc=96, soc_at=m(1), phases=3, charging=True)
        t = 1.0
        while t < 200:
            t += 10
            log.step(m(t), active=True, kw=1.0, soc=96, soc_at=m(1), phases=3, charging=True)
        log.step(m(t + 1), active=True, kw=1.0, soc=97, soc_at=m(t + 1), phases=3, charging=True)
        self.assertSkipped(log, "95-100", "long")

    def test_delayed_report_is_implausible(self):
        """With the capacity known: a piece whose energy does not fit its percent (a report that came late, a coarse sensor)."""
        log = lk.CurveLog()
        # 60 kWh: 1 % = 0.6 kWh; at 11 kW four minutes are 0.73 kWh (fits), 20 minutes are 3.7 kWh (six times too much)
        ride(log, [(0, 90), (4, 91), (8, 92), (28, 93)], capacity=60.0)
        b = band(log, "90-95")
        self.assertEqual(b["pieces"], 1)
        self.assertIn("implausible", b["skipped_why"])

    def test_restart_in_the_middle(self):
        """A piece that runs across a restart (or a reload) is not counted, but noted; the bands written stay."""
        log = lk.CurveLog()
        ride(log, [(0, 90), (4, 91), (8, 92), (10, 92)], end=10)   # 91->92 counted, 92->... running
        stored = json.loads(json.dumps(log.to_dict()))
        again = lk.CurveLog(stored)
        self.assertEqual(band(again, "90-95")["pieces"], 1)
        self.assertIn("restart", band(again, "90-95")["skipped_why"])
        # after the restart the first value is only seen; the next change starts a new piece
        again.step(m(12), active=True, kw=11.0, soc=93, soc_at=m(12), phases=3, charging=True)
        again.step(m(16), active=True, kw=11.0, soc=94, soc_at=m(16), phases=3, charging=True)
        self.assertEqual(band(again, "90-95")["pieces"], 1)   # 93 was only seen: no piece yet
        again.step(m(20), active=True, kw=11.0, soc=95, soc_at=m(20), phases=3, charging=True)
        self.assertEqual(band(again, "90-95")["pieces"], 2)

    def test_below_80_nothing(self):
        log = lk.CurveLog()
        ride(log, [(0, 50), (4, 51), (8, 52)], flags_at=lambda t: ("guard",))
        self.assertTrue(all(b["pieces"] == 0 and b["skipped"] == 0 for b in log.view()["bands"]))
        self.assertEqual(log.view()["charges"], 0)

    def test_charge_end_drops_the_running_piece(self):
        log = lk.CurveLog()
        ride(log, [(0, 90), (4, 91), (8, 92)], end=8)
        log.step(m(10), active=False, kw=0.0, soc=92, soc_at=m(8), phases=3, charging=False)
        log.step(m(60), active=True, kw=11.0, soc=93, soc_at=m(60), phases=3, charging=True)   # a new charge: 93 only seen
        self.assertEqual(band(log, "90-95")["pieces"], 1)
        self.assertEqual(len(log.charges), 1)


class StoreTests(unittest.TestCase):
    def test_round_trip(self):
        log = lk.CurveLog()
        ride(log, [(0, 90), (4, 91), (8, 92)])
        again = lk.CurveLog(json.loads(json.dumps(log.to_dict())))
        self.assertEqual(band(again, "90-95")["pieces"], band(log, "90-95")["pieces"])

    def test_broken_and_missing_fields_are_survived(self):
        for data in (None, {}, [], "x", {"charges": "x"}, {"charges": [None, 1, {"b": "x"}, {"s": "x", "b": {"90": "y"}}]},
                     {"cur": {"b": {"90": {"kwh": "nan", "sec": None, "ph": [3], "x": "guard"}}}},
                     {"pc": {"q0": "x"}}, {"pc": {"q0": 91, "t0": "nonsense"}}, {"q": "abc", "lt": 5},
                     {"charges": [{"s": "2026-12-01T04:00", "b": {"95": {"kwh": 1.0, "sec": 600, "n": 1, "pct": 1, "ph": {"3": 1},
                                                                    "x": {"guard": "2"}, "nx": 2}}}]}):
            log = lk.CurveLog(data)
            view = log.view()
            self.assertEqual(len(view["bands"]), 4, data)
            log.step(m(0), active=True, kw=11.0, soc=90, soc_at=m(0), phases=3, charging=True)
            log.step(m(4), active=True, kw=11.0, soc=91, soc_at=m(4), phases=3, charging=True)
            json.dumps(log.to_dict())

    def test_size_is_bounded(self):
        log = lk.CurveLog()
        for k in range(200):
            start = k * 300.0
            for i in range(20):
                q = 80 + i
                log.step(m(start + 4 * i), active=True, kw=7.0, soc=q, soc_at=m(start + 4 * i), phases=3, charging=True,
                         flags=("guard",) if i % 3 == 0 else ())
            log.step(m(start + 90), active=False, kw=0.0, soc=99, soc_at=m(start + 76), phases=3, charging=False)
        self.assertLessEqual(len(log.charges), lk.KEEP_CHARGES)
        self.assertLess(len(json.dumps(log.to_dict())), 12000)

    def test_trim_drops_very_old_charges(self):
        log = lk.CurveLog({"charges": [{"s": "2020-01-01T04:00", "b": {"90": {"kwh": 1.0, "sec": 600, "n": 1, "pct": 1}}}]})
        log.trim(T0)
        self.assertEqual(log.charges, [])


class ProtokollTests(unittest.TestCase):
    """The curve lives in the local log next to the charges and days (store version 1 unchanged)."""

    def test_old_store_without_curve(self):
        """A store of 0.10.2 / e671e8f (no "curve") is read as before; charges and days stay."""
        old = {"version": 1, "cars": {"sub": {"charges": {"rows": [{"s": "2026-12-01T04:00", "kwh": 5.0}], "open": None},
                                              "days": {"rows": {"2026-12-01": {"out": "07:30"}}}}},
               "windows": {"rows": [], "pending": {}, "active": {}}}
        p = lp.Protokoll(old)
        self.assertEqual(len(p.charges["sub"].rows), 1)
        self.assertEqual(p.curve("sub").view()["charges"], 0)
        out = p.to_dict()
        self.assertEqual(out["version"], 1)
        self.assertEqual(out["cars"]["sub"]["charges"]["rows"][0]["kwh"], 5.0)
        self.assertEqual(out["cars"]["sub"]["days"]["rows"]["2026-12-01"]["out"], "07:30")

    def test_curve_survives_a_reload(self):
        p = lp.Protokoll()
        ride(p.curve("sub"), [(0, 90), (4, 91), (8, 92)])
        q = lp.Protokoll(json.loads(json.dumps(p.to_dict())))
        self.assertEqual(band(q.curve("sub"), "90-95")["pieces"], 1)
        self.assertIn("curve", p.to_dict()["cars"]["sub"])

    def test_broken_curve_never_drops_the_log(self):
        old = {"version": 1, "cars": {"sub": {"charges": {"rows": [{"s": "2026-12-01T04:00", "kwh": 5.0}]}, "curve": "broken"}}}
        p = lp.Protokoll(old)
        self.assertEqual(len(p.charges["sub"].rows), 1)
        self.assertEqual(p.curve("sub").view()["charges"], 0)

    def test_old_version_reading_a_new_store_keeps_its_parts(self):
        """The new store is still version 1: an older Plugwhen (0.10.2) reads it and keeps charges and days (it drops the curve)."""
        p = lp.Protokoll()
        p.car("sub")[0].rows.append({"s": "2026-12-01T04:00", "kwh": 5.0})
        ride(p.curve("sub"), [(0, 90), (4, 91), (8, 92)])
        data = p.to_dict()
        self.assertTrue(lp.d_ok(data))
        self.assertEqual(data["cars"]["sub"]["charges"]["rows"][0]["kwh"], 5.0)

    def test_trim_reaches_the_curve(self):
        p = lp.Protokoll({"version": 1, "cars": {"sub": {"curve": {"charges": [
            {"s": "2020-01-01T04:00", "b": {"90": {"kwh": 1.0, "sec": 600, "n": 1, "pct": 1}}}]}}}})
        p.trim(T0)
        self.assertEqual(p.curve("sub").charges, [])


class NothingSentTests(unittest.TestCase):
    def test_no_clock_time_in_the_view(self):
        """The view is for the attribute only; it carries no clock time and no date (nothing of it is sent anyway)."""
        log = lk.CurveLog()
        ride(log, [(0, 90), (4, 91), (8, 92)])
        text = json.dumps(log.view())
        self.assertNotIn("2026", text)
        self.assertNotIn("T0", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
