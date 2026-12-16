"""The local charging and forecast log (ladeprotokoll.py): time integration, charges across a restart, missing sensors, the
sun share, the sun windows (forecast against measured), the wallbox's own planning power, the 400 days and the store size."""

import json
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

import ladeprotokoll as lp  # noqa: E402

TZ = timezone(timedelta(hours=1))


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=TZ)


class PowerTests(unittest.TestCase):
    def test_units(self):
        self.assertEqual(lp.power_kw("1500", "W"), 1.5)
        self.assertEqual(lp.power_kw(2.5, "kW"), 2.5)
        self.assertEqual(lp.power_kw(0.001, "MW"), 1.0)
        for unit in (None, "", "kWh", "A", "%"):
            self.assertIsNone(lp.power_kw(5, unit), unit)
        for value in (None, "unknown", "unavailable", "nan", "inf"):
            self.assertIsNone(lp.power_kw(value, "W"), value)

    def test_car_split(self):
        self.assertEqual(lp.car_split(4.0, -1.0), (4.0, 0.0))          # export the whole time: all sun
        self.assertEqual(lp.car_split(4.0, 1.0), (3.0, 1.0))           # 1 kW from the grid
        self.assertEqual(lp.car_split(4.0, 5.0), (0.0, 4.0))           # house and car from the grid
        self.assertEqual(lp.car_split(4.0, 0.0, pv_kw=2.5), (2.5, 1.5))  # a home battery helps: only the PV counts as sun
        self.assertEqual(lp.car_split(-0.1, 0.5), (0.0, 0.0))
        self.assertIsNone(lp.car_split(4.0, None))
        self.assertIsNone(lp.car_split(None, 1.0))

    def test_surplus(self):
        self.assertEqual(lp.surplus_kw(0.0, -2.0), 2.0)                # no charging: the feed-in
        self.assertEqual(lp.surplus_kw(3.0, 1.0), 2.0)
        self.assertEqual(lp.surplus_kw(0.0, 1.0), 0.0)
        self.assertEqual(lp.surplus_kw(3.0, -1.0, pv_kw=2.0), 2.0)
        self.assertIsNone(lp.surplus_kw(3.0, None))

    def test_next_time(self):
        now = at(21, 9, 0)
        self.assertEqual(lp.next_time(now, "12:00"), at(21, 12, 0))
        self.assertEqual(lp.next_time(now, "07:30:00"), at(22, 7, 30))
        self.assertEqual(lp.next_time(now, "09:00"), at(22, 9, 0))     # the same minute is tomorrow
        for bad in (None, "", "unknown", "25:00", "12:61", "12"):
            self.assertIsNone(lp.next_time(now, bad), bad)

    def test_phases(self):
        for value, n in (("3", 3), ("3.0", 3), (3, 3), ("1", 1), ("three", 3), ("dreiphasig", 3), ("Einphasig", 1), ("2", 2)):
            self.assertEqual(lp.phases_of(value), n, value)
        for value in (None, "", "unknown", "4", "0"):
            self.assertIsNone(lp.phases_of(value), value)


class IntegratorTests(unittest.TestCase):
    def test_sample_and_hold(self):
        i = lp.Integrator()
        i.add(at(21, 10, 0), 4.0, 5.0, -1.0)
        i.add(at(21, 10, 15), 4.0, 5.0, -1.0)    # 15 min at 4 kW
        i.add(at(21, 10, 30), 4.0, 2.0, 2.0)     # the first value held: 15 min more
        self.assertAlmostEqual(i.s["charge"], 2.0)
        self.assertAlmostEqual(i.s["sun"], 2.0)
        self.assertAlmostEqual(i.s["car_grid"], 0.0)
        self.assertAlmostEqual(i.s["pv"], 2.5)
        self.assertAlmostEqual(i.s["house"], 0.0)   # 5 - 1 - 4
        i.add(at(21, 10, 45), 0.0, 0.0, 0.0)     # 4 kW, PV 2, grid 2: sun 2, grid 2 for 15 min
        self.assertAlmostEqual(i.s["sun"], 2.5)
        self.assertAlmostEqual(i.s["car_grid"], 0.5)
        self.assertAlmostEqual(i.s["span_s"], 2700)

    def test_a_long_gap_is_counted_not_filled(self):
        i = lp.Integrator()
        i.add(at(21, 10, 0), 11.0, 0.0, 11.0)
        i.add(at(21, 12, 0), 11.0, 0.0, 11.0)    # two hours silent (a restart)
        self.assertEqual(i.s["charge"], 0.0)
        self.assertEqual(i.s["gap_s"], 7200)
        i.add(at(21, 12, 6), 0.0, 0.0, 0.0)
        self.assertAlmostEqual(i.s["charge"], 1.1)

    def test_out_of_order_and_same_time(self):
        i = lp.Integrator()
        i.add(at(21, 10, 0), 4.0, None, None)
        i.add(at(21, 9, 50), 9.0, None, None)    # older: ignored
        i.add(at(21, 10, 0), 4.0, None, None)    # the same time: nothing
        i.add(at(21, 10, 6), 4.0, None, None)
        self.assertAlmostEqual(i.s["charge"], 0.4)

    def test_without_a_grid_sensor_no_split(self):
        i = lp.Integrator()
        i.add(at(21, 10, 0), 4.0, 3.0, None)
        i.add(at(21, 11, 0) - timedelta(minutes=45), 4.0, 3.0, None)
        self.assertEqual(i.s["sun"], 0.0)
        self.assertEqual(i.s["meas_s"], 0.0)
        self.assertGreater(i.s["charge"], 0.0)

    def test_round_trip(self):
        i = lp.Integrator()
        i.add(at(21, 10, 0), 4.0, 5.0, -1.0)
        i.add(at(21, 10, 10), 4.0, 5.0, -1.0)
        j = lp.Integrator(json.loads(json.dumps(i.to_dict())))
        j.add(at(21, 10, 20), 0.0, 0.0, 0.0)
        self.assertAlmostEqual(j.s["charge"], 4.0 * 20 / 60, places=3)
        self.assertEqual(lp.Integrator({"last": ["kaputt", 1, 2, 3]}).last, None)


def charge(log: lp.ChargeLog, start: datetime, minutes: int, kw: float, pv: float | None, grid: float | None, every: int = 5,
           info=None, counter0: float | None = None):
    """Samples every `every` minutes for `minutes`, then inactive until the charge ends; the ended rows."""
    done = []
    for m in range(0, minutes + 1, every):
        t = start + timedelta(minutes=m)
        counter = None if counter0 is None else counter0 + kw * m / 60.0
        r = log.step(t, True, kw, pv, grid, counter_kwh=counter, info=info, phases=3)
        if r:
            done.append(r)
    end = start + timedelta(minutes=minutes)
    for m in (1, 10, 16):
        r = log.step(end + timedelta(minutes=m), False, 0.0, pv, grid)
        if r:
            done.append(r)
    return done


class ChargeLogTests(unittest.TestCase):
    def test_a_trace_of_sun_in_the_dark_is_no_sun(self):
        """Field case 01.12.2026 20:20 (December, dark): the grid meter lags a second behind the wallbox at the start, charging minus
        grid import is a few watts of 'sun' and rounded to 1 % - that is a measurement lag, not sun (noise floor SUN_FLOOR_KWH)."""
        log = lp.ChargeLog()
        rows = charge(log, at(21, 20, 19), 3, 10.0, None, 9.9, every=1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sun_pct"], 0)
        self.assertEqual(rows[0]["sun_kwh"], 0.0)
        self.assertAlmostEqual(rows[0]["grid_kwh"], rows[0]["kwh"], delta=0.05)   # kwh is rounded to 0.1

    def test_real_sun_stays_sun(self):
        log = lp.ChargeLog()
        rows = charge(log, at(21, 11, 0), 60, 6.0, 4.0, 2.0)
        self.assertEqual(rows[0]["sun_pct"], 67)

    def test_one_charge_with_sun_and_grid(self):
        log = lp.ChargeLog()
        rows = charge(log, at(21, 11, 0), 60, 6.0, 4.0, 2.0, info={"mode": "direct", "dep": "2026-11-21T12:00", "need": 26.2, "x": None})
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["s"], "2026-11-21T11:00+01:00")
        self.assertEqual(r["e"], "2026-11-21T12:00+01:00")
        self.assertAlmostEqual(r["kwh"], 6.0, delta=0.15)   # the last value holds until the next sample (one minute)
        self.assertAlmostEqual(r["avg_kw"], 6.0, delta=0.15)
        self.assertEqual(r["max_kw"], 6.0)
        self.assertEqual(r["ph"], 3)
        self.assertEqual(r["sun_pct"], 67)
        self.assertAlmostEqual(r["sun_kwh"] + r["grid_kwh"], r["kwh"], places=1)
        self.assertEqual(r["mode"], "direct")
        self.assertNotIn("x", r)      # None is not kept
        self.assertIsNone(log.open)

    def test_a_short_pause_stays_one_charge(self):
        log = lp.ChargeLog()
        log.step(at(21, 10, 0), True, 5.0, None, None)
        log.step(at(21, 10, 30), True, 5.0, None, None)
        self.assertIsNone(log.step(at(21, 10, 40), False, 0.0, None, None))   # the Wattpilot plans again
        log.step(at(21, 10, 50), True, 5.0, None, None)
        log.step(at(21, 11, 0), True, 5.0, None, None)
        self.assertIsNone(log.step(at(21, 11, 10), False, 0.0, None, None))
        r = log.step(at(21, 11, 20), False, 0.0, None, None)
        self.assertIsNotNone(r)
        self.assertEqual(len(log.rows), 1)
        self.assertEqual(r["e"], "2026-11-21T11:00+01:00")   # the last sign of life, not the moment it was noticed
        self.assertNotIn("sun_pct", r)                        # no grid sensor: no measurement, no guess

    def test_the_safety_recharge_continues_the_row_before(self):
        """Field 16.12.2026: the charge ended 06:35, its row closed 06:51 (END_GRACE_S) with a "charge done" message; the safety
        check then switched to "charge now" (06:51:53-06:54:01) and that opened a second row with a second message at 07:11.
        The safety recharge continues the row before: one row, energy added, the end moved."""
        log = lp.ChargeLog()
        first = charge(log, at(16, 5, 35, 12), 60, 6.0, None, 6.2, counter0=100.0)   # 05:35-06:35, row closes 06:51
        self.assertEqual(len(first), 1)
        kwh0 = first[0]["kwh"]
        log.step(at(16, 6, 52, 12), True, 11.0, None, 11.2, counter_kwh=106.0, cont=True)
        log.step(at(16, 6, 53, 12), True, 11.0, None, 11.2, counter_kwh=106.2, cont=True)
        log.step(at(16, 6, 54, 12), True, 11.0, None, 11.2, counter_kwh=106.4, cont=True)
        done = [r for r in (log.step(at(16, 6, 54, 12) + timedelta(minutes=m), False, 0.0, None, 0.2, counter_kwh=106.4, cont=True)
                            for m in (1, 10, 16)) if r]
        self.assertEqual(len(log.rows), 1)
        self.assertEqual(len(done), 1)
        self.assertTrue(log.merged)
        r = log.rows[0]
        self.assertEqual(r["s"], first[0]["s"])
        self.assertEqual(r["e"], "2026-12-16T06:54+01:00")
        self.assertAlmostEqual(r["kwh"], kwh0 + 0.4, places=1)
        self.assertEqual(r["cont"], 1)
        self.assertEqual(r["max_kw"], 11.0)
        self.assertAlmostEqual(r["sun_kwh"] + r["grid_kwh"], r["kwh"], places=1)

    def test_a_new_charge_soon_after_the_row_closed_continues_it(self):
        # a charge that starts within END_GRACE_S of the end of the row before (e.g. the row was closed by a restart) goes on
        log = lp.ChargeLog()
        charge(log, at(16, 1, 0, 12), 30, 6.0, None, None)                  # 01:00-01:30
        log.rows[-1]["e"] = "2026-12-16T01:50+01:00"                        # as if closed late
        charge(log, at(16, 2, 0, 12), 30, 6.0, None, None)                  # 10 minutes after its end
        self.assertEqual(len(log.rows), 1)
        self.assertAlmostEqual(log.rows[0]["kwh"], 6.0, delta=0.3)

    def test_without_the_safety_recharge_a_later_charge_is_a_row_of_its_own(self):
        log = lp.ChargeLog()
        charge(log, at(16, 1, 0, 12), 30, 6.0, None, None)
        rows = charge(log, at(16, 2, 0, 12), 30, 6.0, None, None)
        self.assertEqual(len(log.rows), 2)
        self.assertFalse(log.merged)
        self.assertNotIn("cont", rows[0])

    def test_the_safety_recharge_long_after_the_row_before_is_a_row_of_its_own(self):
        log = lp.ChargeLog()
        charge(log, at(15, 20, 0, 12), 30, 6.0, None, None)                 # the evening before
        log.step(at(16, 6, 0, 12), True, 11.0, None, None, cont=True)
        log.step(at(16, 6, 10, 12), True, 11.0, None, None, cont=True)
        log.step(at(16, 6, 30, 12), False, 0.0, None, None, cont=True)
        self.assertEqual(len(log.rows), 2)

    def test_the_counter_counts_before_the_integral(self):
        log = lp.ChargeLog()
        rows = charge(log, at(21, 10, 0), 60, 4.0, None, None, counter0=1000.0)
        self.assertAlmostEqual(rows[0]["kwh"], 4.0, places=1)
        log2 = lp.ChargeLog()
        log2.step(at(21, 10, 0), True, 4.0, None, None, counter_kwh=500.0)
        log2.step(at(21, 10, 30), True, 4.0, None, None, counter_kwh=503.3)
        log2.step(at(21, 11, 0), True, 0.0, None, None, counter_kwh=506.6)
        r = log2.step(at(21, 11, 20), False, 0.0, None, None, counter_kwh=506.6)
        self.assertEqual(r["kwh"], 6.6)

    def test_a_counter_reset_starts_counting_again(self):
        log = lp.ChargeLog()
        log.step(at(21, 10, 0), True, 4.0, None, None, counter_kwh=50.0)
        log.step(at(21, 10, 30), True, 4.0, None, None, counter_kwh=1.0)   # reset of the session counter
        log.step(at(21, 11, 0), True, 4.0, None, None, counter_kwh=3.0)
        r = log.step(at(21, 11, 20), False, 0.0, None, None, counter_kwh=3.0)
        self.assertEqual(r["kwh"], 2.0)

    def test_restart_in_the_middle_of_a_charge(self):
        log = lp.ChargeLog()
        for m in range(0, 31, 5):
            log.step(at(21, 10, 0) + timedelta(minutes=m), True, 6.0, 6.0, 0.0, info={"mode": "learn"})
        stored = json.loads(json.dumps(log.to_dict()))       # what the store keeps
        again = lp.ChargeLog(stored)
        self.assertIsNotNone(again.open)
        for m in range(32, 61, 5):                            # two minutes later Home Assistant is back
            again.step(at(21, 10, 0) + timedelta(minutes=m), True, 6.0, 6.0, 0.0, info={"mode": "other"})
        again.step(at(21, 11, 0), False, 0.0, 6.0, -6.0)
        r = again.step(at(21, 11, 20), False, 0.0, 6.0, -6.0)
        self.assertEqual(len(again.rows), 1)
        self.assertEqual(r["s"], "2026-11-21T10:00+01:00")
        self.assertEqual(r["mode"], "learn")                  # read once, at the start
        self.assertAlmostEqual(r["kwh"], 6.0, delta=0.05)        # the two minutes of the restart are held, not lost
        self.assertEqual(r["sun_pct"], 100)
        self.assertNotIn("gap_min", r)

    def test_a_long_restart_ends_the_charge_at_its_last_sign_of_life(self):
        log = lp.ChargeLog()
        for m in range(0, 61, 5):
            log.step(at(21, 10, 0) + timedelta(minutes=m), True, 6.0, None, 1.0)
        again = lp.ChargeLog(json.loads(json.dumps(log.to_dict())))
        r = again.step(at(21, 15, 0), False, 0.0, None, 0.5)    # back after four hours, not charging
        self.assertIsNotNone(r)
        self.assertEqual(r["e"], "2026-11-21T11:00+01:00")
        self.assertNotIn("gap_min", r)   # silent while it did not charge: the end of the charge, not a measuring gap
        self.assertAlmostEqual(r["kwh"], 6.0, delta=0.05)

    def test_a_restart_while_still_charging_counts_the_gap(self):
        log = lp.ChargeLog()
        for m in range(0, 31, 5):
            log.step(at(21, 10, 0) + timedelta(minutes=m), True, 6.0, None, None)
        for m in range(90, 121, 5):                               # an hour without values
            log.step(at(21, 10, 0) + timedelta(minutes=m), True, 6.0, None, None)
        log.step(at(21, 12, 5), False, 0.0, None, None)
        r = log.step(at(21, 12, 20), False, 0.0, None, None)
        self.assertEqual(r["gap_min"], 60)
        self.assertEqual(r["e"], "2026-11-21T12:00+01:00")
        self.assertAlmostEqual(r["kwh"], 6.5, places=1)          # 30 + 35 minutes at 6 kW, the hour is not filled in

    def test_a_tiny_charge_is_not_kept(self):
        log = lp.ChargeLog()
        log.step(at(21, 10, 0), True, 1.0, None, None)
        log.step(at(21, 10, 5), True, 1.0, None, None)
        self.assertIsNone(log.step(at(21, 10, 30), False, 0.0, None, None))
        self.assertEqual(log.rows, [])
        self.assertIsNone(log.open)

    def test_missing_sensors_do_not_break(self):
        log = lp.ChargeLog()
        for m in range(0, 61, 5):
            log.step(at(21, 10, 0) + timedelta(minutes=m), True, None, None, None, counter_kwh=10.0 + m / 10.0)
        r = log.step(at(21, 11, 20), False, None, None, None)
        self.assertEqual(r["kwh"], 6.0)
        self.assertNotIn("sun_pct", r)
        self.assertNotIn("max_kw", r)

    def test_info_as_function_read_once(self):
        calls = []
        log = lp.ChargeLog()
        charge(log, at(21, 10, 0), 30, 4.0, None, None, info=lambda: calls.append(1) or {"mode": "direct"})
        self.assertEqual(calls, [1])

    def test_finish_with_a_broken_start_drops_the_charge(self):
        # review 27.11.2026: a running charge whose start is no time made finish() fail with a TypeError
        for s in ("kaputt", None, 5):
            log = lp.ChargeLog()
            log.open = {"s": s, "la": "2026-11-21T11:00:00+01:00", "e0": 10.0, "e1": 20.0, "mx": 6.0, "int": {}}
            self.assertIsNone(log.finish(), s)
            self.assertEqual(log.rows, [])
            self.assertIsNone(log.open)
        log = lp.ChargeLog()
        log.open = {"la": "2026-11-21T11:00:00+01:00", "e0": 10.0, "e1": 20.0}   # no start at all
        self.assertIsNone(log.finish())

    def test_finish_with_a_broken_end_ends_at_the_start(self):
        for la in ("kaputt", None, "2026-11-21T11:00:00"):   # the last one without a time zone: cannot be compared
            log = lp.ChargeLog()
            log.open = {"s": "2026-11-21T10:00:00+01:00", "la": la, "e0": 10.0, "e1": 16.0, "mx": 6.0, "int": {}}
            r = log.finish()
            self.assertIsNotNone(r, la)
            self.assertEqual(r["e"], r["s"])
            self.assertEqual(r["kwh"], 6.0)

    # B1 (review 15.12.2026): the charge is judged by its state when it ended, not 15 minutes later when the row closes
    @staticmethod
    def run_end(log, steps):
        """steps: (minute from 05:00, active, plugged, soc, target); returns the row that closed (or None)."""
        row = None
        for m, active, plugged, soc, target in steps:
            r = log.step(at(23, 5, 0) + timedelta(minutes=m), active, 11.0 if active else 0.0, None, None,
                         counter_kwh=10.0 + min(m, 117) * 0.18, soc=soc, plugged=plugged, target=target)
            row = row or r
        return row

    def test_end_next_trip_done_then_unplugged_at_the_departure(self):
        # Mon 07:00 departure, target 60 %; next trip stops 06:57 at 59.5 %, unplugged 07:00; afterwards the need is the next
        # departure's (target 100 %) and the state of charge falls on the drive: plugged in when the charge ended
        log = lp.ChargeLog()
        steps = [(m, True, True, 40.0 + m / 6.0, 60.0) for m in range(0, 118)]
        steps += [(m, False, True, 59.5, 100.0) for m in range(118, 120)]
        steps += [(m, False, False, 59.5 - (m - 120) * 0.1, 100.0) for m in range(120, 140)]
        row = self.run_end(log, steps)
        self.assertIsNotNone(row)
        self.assertEqual(log.last_end, {"unplugged": False, "soc": 59.5, "target": 60.0})

    def test_end_wallbox_stops_plugged_and_unplugged_ten_minutes_later(self):
        log = lp.ChargeLog()
        steps = [(m, True, True, 80.0 + m / 10.0, 100.0) for m in range(0, 60)]
        steps += [(m, False, True, 86.0, 100.0) for m in range(60, 70)]     # the car's own limit, below the weekly full
        steps += [(m, False, False, 86.0, 100.0) for m in range(70, 90)]    # unplugged 10 minutes after the end
        self.run_end(log, steps)
        self.assertFalse(log.last_end["unplugged"])

    def test_end_unplugged_in_the_middle_of_the_charge(self):
        log = lp.ChargeLog()
        steps = [(m, True, True, 50.0 + m / 6.0, 89.9) for m in range(0, 60)]
        steps += [(m, False, False, 59.8, 100.0) for m in range(60, 80)]    # the plug goes with the power, target is the charge's
        self.run_end(log, steps)
        self.assertEqual(log.last_end, {"unplugged": True, "soc": 59.8, "target": 89.9})

    def test_end_power_first_plug_seconds_later_is_unplugged(self):
        log = lp.ChargeLog()
        t0 = at(23, 5, 0)
        for m in range(0, 30):
            log.step(t0 + timedelta(minutes=m), True, 11.0, None, None, 10.0 + m * 0.18, soc=60.0, plugged=True, target=80.0)
        stop = t0 + timedelta(minutes=30)
        log.step(stop, False, 0.0, None, None, 15.4, soc=60.0, plugged=True, target=80.0)            # the power falls first
        log.step(stop + timedelta(seconds=40), False, 0.0, None, None, 15.4, soc=60.0, plugged=False, target=80.0)
        log.step(stop + timedelta(minutes=16), False, 0.0, None, None, 15.4, soc=58.0, plugged=False, target=100.0)
        self.assertTrue(log.last_end["unplugged"])
        self.assertEqual(log.last_end["soc"], 60.0)
        # 61 s later: the wallbox had stopped by itself
        log = lp.ChargeLog()
        for m in range(0, 30):
            log.step(t0 + timedelta(minutes=m), True, 11.0, None, None, 10.0 + m * 0.18, soc=60.0, plugged=True, target=80.0)
        log.step(stop, False, 0.0, None, None, 15.4, soc=60.0, plugged=True, target=80.0)
        log.step(stop + timedelta(seconds=61), False, 0.0, None, None, 15.4, soc=60.0, plugged=False, target=80.0)
        log.step(stop + timedelta(minutes=16), False, 0.0, None, None, 15.4, soc=58.0, plugged=False, target=100.0)
        self.assertFalse(log.last_end["unplugged"])

    def test_end_a_pause_that_goes_on_forgets_its_stop(self):
        log = lp.ChargeLog()
        t0 = at(23, 5, 0)
        log.step(t0, True, 11.0, None, None, 10.0, soc=50.0, plugged=True, target=80.0)
        log.step(t0 + timedelta(minutes=5), False, 0.0, None, None, 11.0, soc=52.0, plugged=True, target=80.0)   # a pause
        log.step(t0 + timedelta(minutes=10), True, 11.0, None, None, 11.0, soc=52.0, plugged=True, target=80.0)  # goes on
        log.step(t0 + timedelta(minutes=40), True, 11.0, None, None, 16.5, soc=70.0, plugged=True, target=80.0)
        log.step(t0 + timedelta(minutes=41), False, 0.0, None, None, 16.5, soc=70.0, plugged=False, target=80.0)
        log.step(t0 + timedelta(minutes=60), False, 0.0, None, None, 16.5, soc=69.0, plugged=False, target=80.0)
        self.assertTrue(log.last_end["unplugged"])
        self.assertEqual(log.last_end["soc"], 70.0)

    def test_end_unknown_plug_soc_or_target(self):
        log = lp.ChargeLog()
        self.run_end(log, [(m, m < 30, None, None, None) for m in range(0, 50)])
        self.assertEqual(log.last_end, {"unplugged": False, "soc": None, "target": None})

    def test_end_a_running_charge_from_0_10_2_reads(self):
        # a running charge stored by 0.10.2 has no end state: it closes as before, nothing known ("done")
        log = lp.ChargeLog({"open": {"s": "2026-11-23T05:00:00+01:00", "la": "2026-11-23T06:00:00+01:00", "e0": 10.0, "e1": 20.0,
                                     "mx": 11.0, "int": {}}})
        self.assertIsNotNone(log.step(at(23, 6, 20), False, 0.0, None, None, 20.0, soc=70.0, plugged=False, target=90.0))
        self.assertFalse(log.last_end["unplugged"])
        self.assertIsNone(log.last_end["target"])
        again = lp.ChargeLog(log.to_dict())   # the end state never goes into the rows
        self.assertNotIn("end", again.rows[0])

    def test_a_broken_store_starts_empty(self):
        for data in (None, [], {"rows": "x"}, {"rows": [{"s": "kaputt"}, 5], "open": {"s": None}}):
            log = lp.ChargeLog(data)
            self.assertEqual(log.rows, [])
            self.assertIsNone(log.open)

    # 0.10.3 (review): a plug sensor two cars share - the charge belongs only to the car whose state of charge rose
    @staticmethod
    def _shared(socs, shared=True):
        log = lp.ChargeLog()
        t0 = at(21, 22, 0)
        for i, s in enumerate(socs):
            log.step(t0 + timedelta(minutes=10 * i), True, 4.0, None, None, soc=s, shared=shared)
        end = t0 + timedelta(minutes=10 * (len(socs) - 1))
        log.step(end + timedelta(minutes=5), False, 0.0, None, None, soc=socs[-1], shared=shared)
        return log, log.step(end + timedelta(minutes=20), False, 0.0, None, None, soc=socs[-1], shared=shared)

    def test_shared_plug_the_charged_car_keeps_the_row(self):
        log, r = self._shared([50, 50, 51, 52, 53])
        self.assertIsNotNone(r)
        self.assertEqual(len(log.rows), 1)
        self.assertNotIn("q0", r)          # the state of charge is only for the decision, not in the row
        self.assertNotIn("sh", r)

    def test_shared_plug_the_other_car_gets_no_row(self):
        for socs in ([70, 70, 70, 70], [None, None, None], [70, 70.5, 70.5, 70.9], [70, 69, 69]):
            log, r = self._shared(socs)
            self.assertIsNone(r, socs)
            self.assertEqual(log.rows, [], socs)
            self.assertIsNone(log.open, socs)

    def test_shared_plug_a_rise_in_the_grace_time_counts(self):
        log = lp.ChargeLog()
        log.step(at(21, 22, 0), True, 4.0, None, None, soc=40, shared=True)
        log.step(at(21, 22, 30), True, 4.0, None, None, soc=40, shared=True)
        log.step(at(21, 22, 35), False, 0.0, None, None, soc=43, shared=True)   # the cloud reports a little later
        r = log.step(at(21, 22, 50), False, 0.0, None, None, soc=43, shared=True)
        self.assertIsNotNone(r)

    def test_shared_plug_across_a_restart(self):
        log = lp.ChargeLog()
        log.step(at(21, 22, 0), True, 4.0, None, None, soc=40, shared=True)
        log.step(at(21, 22, 30), True, 4.0, None, None, soc=41, shared=True)
        again = lp.ChargeLog(json.loads(json.dumps(log.to_dict())))
        again.step(at(21, 22, 40), True, 4.0, None, None, soc=42, shared=True)
        again.step(at(21, 22, 45), False, 0.0, None, None, soc=42, shared=True)
        self.assertIsNotNone(again.step(at(21, 23, 0), False, 0.0, None, None, soc=42, shared=True))

    def test_not_shared_unchanged(self):
        log, r = self._shared([70, 70, 70, 70], shared=False)   # one car per plug sensor: as before, the state of charge is not asked
        self.assertIsNotNone(r)
        log2 = lp.ChargeLog()
        charge(log2, at(21, 10, 0), 60, 4.0, None, None)        # without the new arguments at all
        self.assertEqual(len(log2.rows), 1)


class SunShareTests(unittest.TestCase):
    NOW = at(21, 18, 0)

    def rows(self):
        return [   # in the order they were logged
            {"s": "2026-09-01T02:00+01:00", "kwh": 8.0, "sun_kwh": 0.0, "grid_kwh": 8.0, "sun_pct": 0},
            {"s": "2026-11-05T10:00+01:00", "kwh": 10.0, "sun_kwh": 10.0, "grid_kwh": 0.0, "sun_pct": 100},
            {"s": "2026-11-20T11:00+01:00", "kwh": 6.0, "sun_kwh": 4.0, "grid_kwh": 2.0, "sun_pct": 67},
            {"s": "2026-11-21T02:00+01:00", "kwh": 8.0},          # charged at night without a measurement
            {"s": "2026-11-21T10:00+01:00", "kwh": 4.0, "sun_kwh": 1.0, "grid_kwh": 3.0, "sun_pct": 25},
        ]

    def test_week_and_month(self):
        w = lp.summary(self.rows(), self.NOW, 7)
        self.assertEqual((w["charges"], w["measured"], w["kwh"], w["sun_kwh"], w["grid_kwh"], w["sun_pct"]), (3, 2, 18.0, 5.0, 5.0, 50))
        m = lp.summary(self.rows(), self.NOW, 30)
        self.assertEqual((m["charges"], m["sun_pct"]), (4, 75))

    def test_status(self):
        ok = lp.sun_share(self.rows(), self.NOW, True)
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["last"]["sun_pct"], 25)          # the newest measured charge (the row order)
        self.assertEqual(lp.sun_share([], self.NOW, True)["status"], "no_data")
        self.assertEqual(lp.sun_share([], self.NOW, False)["status"], "no_measurement")
        unmeasured = lp.sun_share([{"s": "2026-11-21T02:00+01:00", "kwh": 8.0}], self.NOW, True)
        self.assertEqual(unmeasured["status"], "no_measurement")
        self.assertIsNone(unmeasured["last"])
        self.assertIsNone(unmeasured["week"]["sun_pct"])

    def test_attribute_names_are_snake_case(self):
        out = lp.sun_share(self.rows(), self.NOW, True)
        keys = list(out) + list(out["last"]) + list(out["week"])
        for k in keys:
            self.assertRegex(k, r"^[a-z][a-z0-9_]*$")


class TripPowerTests(unittest.TestCase):
    """A Wattpilot in its next-trip mode plans with a power of its own; from its starts: trip energy / (trip departure - start)."""

    @staticmethod
    def row(start: datetime, dep: datetime, kwh: float, trip: bool = True):
        return {"s": start.isoformat(timespec="minutes"), "trip": trip, "trip_dep": dep.isoformat(timespec="minutes"), "trip_kwh": kwh}

    def cases(self):
        # seven charges in the next-trip mode: 7.3 .. 7.9 kW
        out = []
        for i, kw in enumerate((7.5, 7.6, 7.9, 7.3, 7.6, 7.7, 7.4)):
            dep = at(10 + i, 12, 0)
            hours = 26.0 / kw
            out.append(self.row(dep - timedelta(hours=hours), dep, 26.0))
        return out

    def test_median_of_the_starts(self):
        p = lp.trip_power(self.cases(), 11.0)
        self.assertEqual(p, {"kw": 7.6, "charges": 7, "needed": 3})

    def test_too_few_charges_keep_everything_as_it_was(self):
        p = lp.trip_power(self.cases()[:2], 11.0)
        self.assertIsNone(p["kw"])
        self.assertEqual(p["charges"], 2)
        self.assertIsNone(lp.trip_power([], 11.0)["kw"])

    def test_outliers_are_left_out(self):
        dep = at(20, 12, 0)
        noise = [
            self.row(dep - timedelta(hours=2), dep, 22.0),                   # 11 kW = full power: a start at once
            self.row(dep - timedelta(hours=30), dep, 30.0),                  # longer than a day
            self.row(dep - timedelta(minutes=5), dep, 1.0),                  # five minutes
            self.row(dep - timedelta(hours=10), dep, 5.0),                   # 0.5 kW
            self.row(dep - timedelta(hours=3), dep, 15.0, trip=False),       # not in the next-trip mode
            {"s": "2026-11-20T08:00+01:00", "trip": True, "trip_dep": None, "trip_kwh": 20},
            {"s": "kaputt", "trip": True, "trip_dep": "2026-11-20T12:00", "trip_kwh": 20},
        ]
        self.assertEqual(lp.trip_power(self.cases() + noise, 11.0)["kw"], 7.6)
        self.assertIsNone(lp.trip_power(noise, 11.0)["kw"])

    def test_only_the_latest_count(self):
        old = [self.row(at(1, 12) - timedelta(hours=26 / 4.0), at(1, 12), 26.0) for _ in range(20)]
        p = lp.trip_power(old + self.cases(), 11.0)
        self.assertEqual(p["charges"], lp.TRIP_KEEP)
        self.assertAlmostEqual(p["kw"], 7.35, delta=0.06)   # 5 x 4.0 and the seven: the median of twelve, older ones fade

    def test_expected_start(self):
        s = lp.expected_start(at(21, 12, 0), 26.2, 7.6)   # 21.11.: departure 12:00, 26.2 kWh
        self.assertEqual(s.strftime("%H:%M"), "08:33")
        self.assertEqual(lp.expected_start("2026-11-21T12:00:00+01:00", 26.2, 7.6), s)
        for args in ((None, 26.2, 7.6), (at(21, 12), 0, 7.6), (at(21, 12), None, 7.6), (at(21, 12), 26.2, None), (at(21, 12), 26.2, 0)):
            self.assertIsNone(lp.expected_start(*args), args)


class WindowLogTests(unittest.TestCase):
    """21.11.2026: the plan expected 5.4 kWh of sun in 10:00-14:00, the house measured 0.71 kWh surplus."""

    WINDOWS = [{"from": "2026-11-21T10:00:00+01:00", "to": "2026-11-21T14:00:00+01:00", "sun_kwh": 5.4, "purpose": "direct"}]

    def test_forecast_against_measured(self):
        wl = lp.WindowLog()
        wl.step(at(21, 8, 0), self.WINDOWS, 0.0, 0.2, 0.3, forecast=lambda a, b: 9.1, extra={"factor": 0.8, "deduct": 0.5})
        self.assertIn("2026-11-21T10:00+01:00|2026-11-21T14:00+01:00", wl.pending)
        done = []
        t = at(21, 10, 0)
        while t <= at(21, 14, 10):
            # 0.18 kW of feed-in all the time (0.71 kWh in four hours), PV 1.2 kW, no charging
            done += wl.step(t, self.WINDOWS, 0.0, 1.2, -0.1775, forecast=lambda a, b: 9.1)
            t += timedelta(minutes=5)
        self.assertEqual(len(done), 1)
        r = done[0]
        self.assertEqual((r["plan"], r["fc"], r["factor"], r["deduct"]), (5.4, 9.1, 0.8, 0.5))
        self.assertAlmostEqual(r["ist"], 0.71, places=2)
        self.assertAlmostEqual(r["ratio"], 0.13, places=2)
        self.assertAlmostEqual(r["pv"], 4.8, places=1)
        self.assertAlmostEqual(r["house_kw"], 1.02, places=2)   # 1.2 - 0.18: the house load in the day
        self.assertEqual(r["cov"], 1.0)
        self.assertEqual(r["d"], "2026-11-21")
        self.assertEqual(wl.active, {})

    def test_the_newest_forecast_before_the_start_counts(self):
        wl = lp.WindowLog()
        wl.step(at(21, 6, 0), [dict(self.WINDOWS[0], sun_kwh=8.0)], None, None, None)
        wl.step(at(21, 9, 55), self.WINDOWS, None, None, None)
        self.assertEqual(list(wl.pending.values())[0]["plan"], 5.4)
        wl.step(at(21, 10, 5), [dict(self.WINDOWS[0], sun_kwh=1.0)], 0.0, 1.0, -0.5)   # started: no longer changed
        self.assertEqual(list(wl.active.values())[0]["info"]["plan"], 5.4)

    def test_a_window_that_vanished_is_dropped(self):
        wl = lp.WindowLog()
        wl.step(at(21, 6, 0), self.WINDOWS, None, None, None)
        wl.step(at(21, 7, 0), [], None, None, None)
        self.assertEqual(wl.pending, {})
        wl.step(at(21, 6, 0), self.WINDOWS, None, None, None)
        wl.step(at(21, 7, 0), None, 0.0, 1.0, -0.5)   # only measuring: the forecast stays
        self.assertEqual(len(wl.pending), 1)

    def test_restart_inside_the_window(self):
        wl = lp.WindowLog()
        wl.step(at(21, 9, 0), self.WINDOWS, None, None, None)
        for m in range(0, 61, 5):
            wl.step(at(21, 10, 0) + timedelta(minutes=m), self.WINDOWS, 0.0, 2.0, -1.0)
        again = lp.WindowLog(json.loads(json.dumps(wl.to_dict())))
        done = []
        for m in range(90, 250, 5):   # half an hour down
            done += again.step(at(21, 10, 0) + timedelta(minutes=m), self.WINDOWS, 0.0, 2.0, -1.0)
        r = done[0]
        self.assertAlmostEqual(r["cov"], 0.88, places=2)
        self.assertAlmostEqual(r["ist"], 4.0, places=1)   # scaled up to the four hours (coverage above half)

    def test_missed_window_and_no_grid_sensor(self):
        wl = lp.WindowLog()
        wl.step(at(21, 9, 0), self.WINDOWS, None, None, None)
        self.assertEqual(wl.step(at(21, 15, 0), self.WINDOWS, 0.0, 1.0, -0.5), [])   # down the whole window
        self.assertEqual(wl.rows, [])
        wl.step(at(21, 9, 0), self.WINDOWS, None, None, None)
        done = []
        t = at(21, 10, 0)
        while t <= at(21, 14, 0):
            done += wl.step(t, None, 0.0, 1.0, None)
            t += timedelta(minutes=10)
        self.assertEqual(len(done), 1)
        self.assertNotIn("ist", done[0])
        self.assertNotIn("ratio", done[0])
        self.assertEqual(done[0]["cov"], 0.0)

    def test_bad_windows_are_ignored(self):
        wl = lp.WindowLog()
        wl.step(at(21, 9, 0), [None, {}, {"from": "x", "to": "y"}, {"from": "2026-11-21T12:00+01:00", "to": "2026-11-21T11:00+01:00"}],
                None, None, None)
        self.assertEqual(wl.pending, {})

    def test_a_failing_forecast_does_not_break(self):
        wl = lp.WindowLog()
        wl.step(at(21, 9, 0), self.WINDOWS, None, None, None, forecast=lambda a, b: 1 / 0)
        self.assertNotIn("fc", list(wl.pending.values())[0])


class DayLogTests(unittest.TestCase):
    def test_evening_and_morning_forecast(self):
        dl = lp.DayLog()
        dep = at(22, 7, 30)
        self.assertFalse(dl.forecast(at(21, 18, 0), dep, "learned", 40, 6.2))   # too early
        self.assertTrue(dl.forecast(at(21, 21, 5), dep, "learned", 40.4, 6.24, 1.0))
        self.assertFalse(dl.forecast(at(21, 22, 0), dep, "learned", 80, 12.0))    # the first one of the evening stays
        self.assertFalse(dl.forecast(at(22, 1, 0), dep, "learned", 80, 12.0))     # still the evening slot
        self.assertTrue(dl.forecast(at(22, 3, 0), dep, "calendar", 80, 12.0))
        row = dl.rows["2026-11-22"]
        self.assertEqual(row["ev"], {"dep": "07:30", "src": "learned", "km": 40.0, "kwh": 6.2, "sun": 1.0})
        self.assertEqual(row["mo"]["src"], "calendar")
        self.assertFalse(dl.forecast(at(22, 8, 0), dep, "x", 1, 1))   # departed
        self.assertFalse(dl.forecast(at(22, 8, 0), None, "x", 1, 1))

    def test_actual(self):
        dl = lp.DayLog()
        dl.actual(at(22, 2, 0), True, 1000.0, 80)
        self.assertFalse(dl.actual(at(22, 2, 30), False, 1000.0, 80) and "out" in dl.rows["2026-11-22"])   # before 03:00: not the trip
        dl.actual(at(22, 6, 0), True, 1000.0, 80)
        self.assertTrue(dl.actual(at(22, 7, 32), False, 1000.0, 79))
        dl.actual(at(22, 9, 0), True, 1040.4, 60)
        dl.actual(at(22, 17, 0), False, 1040.4, 60)    # the second unplugging of the day does not overwrite
        row = dl.rows["2026-11-22"]
        self.assertEqual((row["out"], row["soc"], row["o0"], row["o1"]), ("07:32", 79, 1000.0, 1040.4))

    def test_target_of_the_departure(self):
        """0.10.2: the planned target is noted while the car is plugged in and a charge is needed; the unplugging writes it
        next to the state of charge then (the plan of that moment may already be for the next departure)."""
        dl = lp.DayLog()
        self.assertTrue(dl.actual(at(21, 20, 0), True, None, 40, target_soc=80.04, need_kwh=12.0))
        self.assertEqual(dl.to_dict()["pend"], {"tgt": 80.0})
        self.assertFalse(dl.actual(at(22, 5, 0), True, None, 80, target_soc=80.0, need_kwh=0.0))   # charged: the target stays
        self.assertTrue(dl.actual(at(22, 7, 32), False, None, 79, target_soc=30.0, need_kwh=0.0))  # the plan is for tomorrow now
        row = dl.rows["2026-11-22"]
        self.assertEqual((row["out"], row["soc"], row["tgt"]), ("07:32", 79, 80.0))
        self.assertNotIn("pend", dl.to_dict())                     # used: the next departure needs its own

    def test_no_need_no_target(self):
        dl = lp.DayLog()
        dl.actual(at(21, 20, 0), True, None, 85, target_soc=30.0, need_kwh=0.0)    # full enough: nothing was planned
        dl.actual(at(21, 21, 0), True, None, 85, target_soc=30.0, need_kwh=0.1)
        dl.actual(at(22, 7, 0), False, None, 85, target_soc=30.0, need_kwh=0.0)
        self.assertEqual(dl.rows["2026-11-22"], {"out": "07:00", "soc": 85})

    def test_no_soc_no_soc(self):
        dl = lp.DayLog()
        dl.actual(at(21, 20, 0), True, None, None, target_soc=80.0, need_kwh=10.0)
        dl.actual(at(22, 7, 0), False, None, None)
        self.assertEqual(dl.rows["2026-11-22"], {"out": "07:00", "tgt": 80.0})     # never a guessed state of charge

    def test_a_target_of_an_old_session_is_not_used(self):
        dl = lp.DayLog({"rows": {}, "pend": {"tgt": 90.0}})   # noted before a restart, the car left while Home Assistant was down
        dl.actual(at(22, 9, 0), False, None, 50)              # known unplugged: the old target is dropped
        self.assertNotIn("pend", dl.to_dict())
        dl.actual(at(22, 18, 0), True, None, 50)
        dl.actual(at(23, 7, 0), False, None, 50)
        self.assertNotIn("tgt", dl.rows["2026-11-23"])

    def test_target_kept_across_a_restart(self):
        dl = lp.DayLog()
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=80.0, need_kwh=12.0)
        again = lp.DayLog(json.loads(json.dumps(dl.to_dict())))
        again.actual(at(22, 5, 0), True, None, 81, target_soc=80.0, need_kwh=0.0)   # after the restart: charged already
        again.actual(at(22, 7, 0), False, None, 81)
        self.assertEqual(again.rows["2026-11-22"]["tgt"], 80.0)

    def test_bad_values(self):
        dl = lp.DayLog({"rows": {}, "pend": "x"})
        for tgt, need in ((None, 5.0), ("x", 5.0), (0, 5.0), (120, 5.0), (80, None), (80, "x"), (float("nan"), 5.0)):
            dl.actual(at(21, 20, 0), True, None, 40, target_soc=tgt, need_kwh=need)
            self.assertNotIn("pend", dl.to_dict(), (tgt, need))

    def test_old_store_reads(self):
        """A store of 0.10.1 / an early 0.10.2 (rows without "tgt", no "pend") is read as it is; the rows get no target later."""
        old = {"rows": {"2026-11-20": {"ev": {"dep": "07:30"}, "out": "07:31", "soc": 78, "o0": 1.0, "o1": 2.0}}}
        dl = lp.DayLog(json.loads(json.dumps(old)))
        self.assertEqual(dl.to_dict(), old)
        p = lp.Protokoll({"version": 1, "cars": {"a": {"charges": {"rows": [], "open": None}, "days": old}}, "windows": {}})
        self.assertEqual(p.to_dict()["cars"]["a"]["days"], old)

    def test_the_next_departure_does_not_overwrite_a_passed_one(self):
        """W1: at 07:00 the car is at its target (70 %) and still plugged in; at 07:05 the departure moves to tomorrow, which
        needs more (90 %). The target noted for today's departure stays until the unplugging: the row says tgt 70, not 90."""
        dl = lp.DayLog()
        today, tomorrow = at(22, 7, 0), at(23, 7, 0)
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=70.0, need_kwh=12.0, departure=today)
        self.assertEqual(dl.to_dict()["pend"], {"tgt": 70.0, "dep": today.isoformat(timespec="minutes")})
        dl.actual(at(22, 6, 55), True, None, 70, target_soc=70.0, need_kwh=0.0, departure=today)    # charged
        self.assertFalse(dl.actual(at(22, 7, 5), True, None, 70, target_soc=90.0, need_kwh=8.0, departure=tomorrow))
        self.assertEqual(dl.pend["tgt"], 70.0)
        dl.actual(at(22, 7, 30), False, None, 70, target_soc=90.0, need_kwh=8.0, departure=tomorrow)
        self.assertEqual((dl.rows["2026-11-22"]["soc"], dl.rows["2026-11-22"]["tgt"]), (70, 70.0))

    def test_before_the_departure_the_target_follows_the_plan(self):
        dl = lp.DayLog()
        dep, later = at(22, 7, 0), at(22, 8, 0)
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=70.0, need_kwh=12.0, departure=dep)
        self.assertTrue(dl.actual(at(21, 21, 0), True, None, 40, target_soc=80.0, need_kwh=14.0, departure=later))
        self.assertEqual(dl.pend, {"tgt": 80.0, "dep": later.isoformat(timespec="minutes")})

    def test_an_old_pend_without_departure_reads(self):
        """A store of an early 0.10.2: "pend" without "dep" is read and still followed by the plan (as before)."""
        dl = lp.DayLog(json.loads(json.dumps({"rows": {}, "pend": {"tgt": 80.0}})))
        self.assertEqual(dl.pend, {"tgt": 80.0})
        dl.actual(at(22, 5, 0), True, None, 60, target_soc=85.0, need_kwh=5.0, departure=at(22, 7, 0))
        self.assertEqual(dl.pend["tgt"], 85.0)
        for bad in ({"tgt": 80.0, "dep": "kaputt"}, {"tgt": 80.0, "dep": 5}):
            d = lp.DayLog({"rows": {}, "pend": bad})          # a broken departure: no crash, the plan may overwrite it
            d.actual(at(22, 7, 5), True, None, 60, target_soc=90.0, need_kwh=5.0, departure=at(23, 7, 0))
            self.assertEqual(d.pend["tgt"], 90.0)

    def test_restart_keeps_the_departure_of_the_target(self):
        dl = lp.DayLog()
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=70.0, need_kwh=12.0, departure=at(22, 7, 0))
        again = lp.DayLog(json.loads(json.dumps(dl.to_dict())))
        self.assertEqual(again.pend, dl.pend)
        again.actual(at(22, 7, 5), True, None, 70, target_soc=90.0, need_kwh=8.0, departure=at(23, 7, 0))
        self.assertEqual(again.pend["tgt"], 70.0)

    def test_after_a_restart_the_first_state_does_not_count(self):
        dl = lp.DayLog(json.loads(json.dumps({"rows": {"2026-11-22": {"o0": 1.0}}})))
        dl.actual(at(22, 7, 0), False, None, None)   # unknown before: no unplugging
        self.assertNotIn("out", dl.rows["2026-11-22"])

    # N1 (review 0.10.2): a short unplugging after 03:00 (the car moved, plugged in again) is no departure

    def test_a_short_unplugging_is_no_departure(self):
        """05:00 unplugged at 55 % (the car parked elsewhere), plugged in again at 05:10, the real departure at 07:30: the row
        says 07:30 with the state of charge and the target then, not 05:00."""
        dl = lp.DayLog()
        dep = at(22, 7, 30)
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=80.0, need_kwh=12.0, departure=dep)
        dl.actual(at(22, 5, 0), False, None, 55)
        self.assertEqual(dl.rows["2026-11-22"]["out"], "05:00")
        dl.actual(at(22, 5, 10), True, None, 55, target_soc=80.0, need_kwh=8.0, departure=dep)
        self.assertTrue(dl.actual(at(22, 7, 30), False, None, 81, target_soc=30.0, need_kwh=0.0, departure=at(23, 7, 30)))
        row = dl.rows["2026-11-22"]
        self.assertEqual((row["out"], row["soc"], row["tgt"]), ("07:30", 81, 80.0))

    def test_short_unplugging_target_kept_when_already_charged(self):
        """Plugged in again already at the target (no need, nothing noted): the target of the earlier row stays."""
        dl = lp.DayLog()
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=80.0, need_kwh=12.0)
        dl.actual(at(22, 6, 0), False, None, 80)
        dl.actual(at(22, 6, 20), True, None, 80, target_soc=80.0, need_kwh=0.0)
        dl.actual(at(22, 7, 30), False, None, 80)
        row = dl.rows["2026-11-22"]
        self.assertEqual((row["out"], row["soc"], row["tgt"]), ("07:30", 80, 80.0))

    def test_short_unplugging_without_soc_at_the_real_departure(self):
        """The state of charge of the earlier row is not the one of the departure: without a new one there is none."""
        dl = lp.DayLog()
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=80.0, need_kwh=12.0)
        dl.actual(at(22, 5, 0), False, None, 55)
        dl.actual(at(22, 5, 30), True, None, None)
        dl.actual(at(22, 7, 30), False, None, None)
        row = dl.rows["2026-11-22"]
        self.assertEqual(row["out"], "07:30")
        self.assertNotIn("soc", row)
        self.assertEqual(row["tgt"], 80.0)

    def test_several_short_unpluggings(self):
        dl = lp.DayLog()
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=80.0, need_kwh=12.0)
        for out, back in (((22, 4, 0), (22, 4, 10)), ((22, 5, 0), (22, 5, 25))):
            dl.actual(at(*out), False, None, 50)
            dl.actual(at(*back), True, None, 50)
        dl.actual(at(22, 7, 45), False, None, 79)
        self.assertEqual((dl.rows["2026-11-22"]["out"], dl.rows["2026-11-22"]["soc"]), ("07:45", 79))

    def test_plugged_in_again_after_more_than_half_an_hour_the_first_counts(self):
        dl = lp.DayLog()
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=80.0, need_kwh=12.0)
        dl.actual(at(22, 5, 0), False, None, 55)
        dl.actual(at(22, 5, 31), True, None, 55, target_soc=80.0, need_kwh=8.0)
        dl.actual(at(22, 7, 30), False, None, 81)
        self.assertEqual((dl.rows["2026-11-22"]["out"], dl.rows["2026-11-22"]["soc"]), ("05:00", 55))

    # N6 (review 0.10.2): two cars at one plug sensor - only the car that was at the wallbox gets the departure

    def _night(self, dl: lp.DayLog, socs, shared=True):
        dep = at(22, 7, 30)
        dl.actual(at(21, 20, 0), True, None, socs[0], target_soc=80.0, need_kwh=12.0, departure=dep, shared_plug=shared)
        dl.actual(at(22, 2, 0), True, None, socs[1], target_soc=80.0, need_kwh=4.0, departure=dep, shared_plug=shared)
        return dl.actual(at(22, 7, 30), False, None, socs[2], shared_plug=shared)

    def test_two_cars_at_one_plug_sensor(self):
        """The plug sensor says "plugged in" for both cars; only the state of charge of the car at the wallbox rose."""
        a, b = lp.DayLog(), lp.DayLog()
        self.assertTrue(self._night(a, (40, 60, 80)))
        self._night(b, (70, 70, 70))
        self.assertEqual((a.rows["2026-11-22"]["out"], a.rows["2026-11-22"]["soc"], a.rows["2026-11-22"]["tgt"]), ("07:30", 80, 80.0))
        self.assertNotIn("out", b.rows.get("2026-11-22", {}))   # was not at the wallbox: no departure, no failure
        self.assertNotIn("pend", b.to_dict())
        self.assertEqual(lp.DayLog(b.to_dict()).rows, b.rows)

    def test_shared_plug_without_a_state_of_charge_no_departure(self):
        dl = lp.DayLog()
        self._night(dl, (None, None, None))
        self.assertNotIn("out", dl.rows.get("2026-11-22", {}))

    def test_shared_plug_a_rise_before_the_unplugging_counts(self):
        """The rise shows only in the value read at the unplugging (a car that reports seldom)."""
        dl = lp.DayLog()
        self._night(dl, (40, None, 79))
        self.assertEqual(dl.rows["2026-11-22"]["soc"], 79)

    def test_own_plug_sensor_as_before(self):
        dl = lp.DayLog()
        self._night(dl, (70, 70, 70), shared=False)   # one car per plug sensor: a departure without charging counts as before
        self.assertEqual((dl.rows["2026-11-22"]["out"], dl.rows["2026-11-22"]["soc"]), ("07:30", 70))

    def test_shared_plug_and_a_short_unplugging(self):
        """N1 and N6 together: the rise of the whole night counts, also when the car was moved in between."""
        dl = lp.DayLog()
        dl.actual(at(21, 20, 0), True, None, 40, target_soc=80.0, need_kwh=12.0, shared_plug=True)
        dl.actual(at(22, 5, 0), False, None, 75, shared_plug=True)
        dl.actual(at(22, 5, 10), True, None, 75, shared_plug=True)
        dl.actual(at(22, 7, 30), False, None, 75, shared_plug=True)
        self.assertEqual((dl.rows["2026-11-22"]["out"], dl.rows["2026-11-22"]["soc"]), ("07:30", 75))

    def test_a_short_unplugging_on_the_day_before_does_not_open_today(self):
        """Unplugged 23:50, plugged in 00:05 (before 03:00, and another day): nothing is overwritten the next day."""
        dl = lp.DayLog()
        dl.actual(at(21, 6, 0), True, None, 40)
        dl.actual(at(21, 7, 0), False, None, 40)   # the departure of the 21st
        dl.actual(at(21, 7, 20), True, None, 40)
        dl.actual(at(22, 7, 10), False, None, 70)   # next day: its own row, the 21st stays
        self.assertEqual(dl.rows["2026-11-21"]["out"], "07:00")
        self.assertEqual(dl.rows["2026-11-22"]["out"], "07:10")


class ProtokollTests(unittest.TestCase):
    def test_round_trip_and_days(self):
        p = lp.Protokoll()
        charges, days = p.car("sub1")
        charge(charges, at(20, 11, 0), 60, 6.0, 4.0, 2.0)
        days.forecast(at(21, 21, 30), at(22, 7, 30), "learned", 40, 6.0)
        again = lp.Protokoll(json.loads(json.dumps(p.to_dict())))
        self.assertEqual(again.days_count("sub1"), 2)
        self.assertEqual(again.days_count("other"), 0)
        self.assertEqual(len(again.car("sub1")[0].rows), 1)

    def test_a_newer_or_broken_store_is_not_read(self):
        self.assertEqual(lp.Protokoll({"version": 99, "cars": {"a": {"charges": {"rows": [{"s": "2026-11-20T10:00"}]}}}}).charges, {})
        for data in (None, [], {"cars": "x"}, {"cars": {"a": None}}, {"version": "1"}):
            p = lp.Protokoll(data)
            self.assertEqual(p.to_dict()["cars"], {})

    def test_400_days(self):
        p = lp.Protokoll()
        charges, days = p.car("sub1")
        start = at(1, 12, 0, month=1) - timedelta(days=400)
        for i in range(500):
            t = start + timedelta(days=i)
            charges.rows.append({"s": t.isoformat(timespec="minutes"), "kwh": 6.0})
            days.rows[t.date().isoformat()] = {"o0": 1.0}
            p.windows.rows.append({"f": t.isoformat(timespec="minutes"), "d": t.date().isoformat()})
        now = start + timedelta(days=499)
        p.trim(now)
        oldest = now.date() - timedelta(days=lp.KEEP_DAYS)
        self.assertEqual(len(charges.rows), 401)
        self.assertGreaterEqual(min(r["s"][:10] for r in charges.rows), oldest.isoformat())
        self.assertEqual(len(days.rows), 401)
        self.assertEqual(len(p.windows.rows), 401)

    def test_store_size_for_400_days(self):
        """Four charges and five sun windows a day for 400 days, with every field: well under a megabyte."""
        p = lp.Protokoll()
        charges, days = p.car("0123456789abcdef0123456789abcdef")
        start = at(1, 0, 0, month=1)
        for i in range(400):
            day = start + timedelta(days=i)
            for k in range(4):
                s = day + timedelta(hours=1 + 5 * k)
                charges.rows.append({"s": s.isoformat(timespec="minutes"), "e": (s + timedelta(hours=2)).isoformat(timespec="minutes"),
                                     "kwh": 12.3, "avg_kw": 6.2, "max_kw": 7.4, "ph": 3, "sun_kwh": 4.56, "grid_kwh": 7.74,
                                     "sun_pct": 37, "meas_pct": 98, "gap_min": 12, "mode": "direct",
                                     "dep": "2026-11-21T12:00+01:00", "need": 26.2, "ls": "2026-11-21T08:10+01:00",
                                     "wb_mode": "next_trip", "trip": True, "trip_dep": "2026-11-21T12:00+01:00", "trip_kwh": 26.2})
            days.rows[day.date().isoformat()] = {"ev": {"dep": "07:30", "src": "learned", "km": 40.0, "kwh": 6.2, "sun": 1.0},
                                                 "mo": {"dep": "07:30", "src": "calendar", "km": 80.0, "kwh": 12.0, "sun": 0.5},
                                                 "o0": 12345.6, "o1": 12400.1, "out": "07:32", "soc": 79}
            for k in range(5):
                f = day + timedelta(hours=9 + k)
                p.windows.rows.append({"f": f.isoformat(timespec="minutes"), "t": (f + timedelta(hours=1)).isoformat(timespec="minutes"),
                                       "plan": 5.4, "purpose": "direct", "fc": 9.1, "factor": 0.8, "deduct": 0.5, "d": f.date().isoformat(),
                                       "ist": 0.71, "ratio": 0.13, "pv": 4.82, "house": 4.11, "house_kw": 1.03, "cov": 1.0})
        size = len(json.dumps(p.to_dict(), separators=(",", ":")))
        self.assertLess(size, 1_200_000)
        self.assertGreater(size, 100_000)

    def test_no_personal_names_in_the_rows(self):
        """Rows carry times and numbers; the bug report gets only the day count (see test_fehlerbericht)."""
        log = lp.ChargeLog()
        r = charge(log, at(21, 11, 0), 60, 6.0, 4.0, 2.0, info={"mode": "direct"})[0]
        for k in r:
            self.assertRegex(k, r"^[a-z][a-z0-9_]*$")


class MeterEntityTests(unittest.TestCase):
    def test_wattpilot_device(self):
        ents = [
            {"entity_id": "sensor.wattpilot_ladeleistung", "domain": "sensor", "unit": "W"},
            {"entity_id": "sensor.wattpilot_solar_wattpilot_pv_leistung", "domain": "sensor", "unit": "W"},
            {"entity_id": "sensor.wattpilot_netzleistung", "domain": "sensor", "unit": "kW"},
            {"entity_id": "sensor.wattpilot_leistung_l1", "domain": "sensor", "unit": "W"},
            {"entity_id": "sensor.wattpilot_max_leistung", "domain": "sensor", "unit": "kW"},
            {"entity_id": "sensor.wattpilot_phasen", "domain": "sensor", "unit": None},
            {"entity_id": "sensor.wattpilot_energie", "domain": "sensor", "unit": "kWh"},
            {"entity_id": "number.wattpilot_ladeleistung_grenze", "domain": "number", "unit": "kW"},
        ]
        self.assertEqual(lp.meter_entities(ents), {"charge": "sensor.wattpilot_ladeleistung",
                                                   "pv": "sensor.wattpilot_solar_wattpilot_pv_leistung",
                                                   "grid": "sensor.wattpilot_netzleistung", "phases": "sensor.wattpilot_phasen"})

    def test_generic_power_as_charge(self):
        ents = [{"entity_id": "sensor.box_power", "domain": "sensor", "unit": "W"}]
        self.assertEqual(lp.meter_entities(ents), {"charge": "sensor.box_power"})
        self.assertEqual(lp.meter_entities([]), {})
        self.assertEqual(lp.meter_entities([{"entity_id": None}]), {})


class NotSentTests(unittest.TestCase):
    def test_the_log_is_not_in_the_sending_modules(self):
        """No module that sends anything reads the log (anonymous data, feedback)."""
        base = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
        for name in ("flotte.py", "rueckmeldung.py"):
            p = base / name
            if p.exists():
                text = p.read_text(encoding="utf-8")
                self.assertIsNone(re.search(r"ladeprotokoll|protokoll\.", text), name)


if __name__ == "__main__":
    unittest.main()
