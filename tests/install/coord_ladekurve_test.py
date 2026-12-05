"""Coordinator: the charge curve (ladekurve.py, Plugwhen 0.11.0 step 1) - what `_curve_flags` sees as artificially low power or
unclear data, that `_meter_step` writes the curve next to the charge (with the state's own change time), that the attribute
`charge_curve` of the sensor "sun share charging" shows it, and that the planning stays as it was.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co, ladeprotokoll as lp  # noqa: E402
from custom_components.plugwhen import ladestrom as la  # noqa: E402

TZ = timezone(timedelta(hours=1))
T0 = datetime(2026, 12, 3, 4, 0, tzinfo=TZ)
SOC, AMPS, MODE, PLUG = "sensor.auto_soc", "number.wb_max_ladestrom", "select.wb_mode", "binary_sensor.wb_car"
GUARD_CAPS = {"variant": "trip", "mode": MODE, "mode_sun": "Eco", "mode_trip": "NextTrip", "current": AMPS, "current_max": 16,
              "current_min": 6, "current_source": "guard", "current_ambiguous": False}
DEVICE_CAPS = {**GUARD_CAPS, "current_source": "device"}


class States:
    def __init__(self) -> None:
        self.values: dict[str, tuple[str, datetime]] = {}

    def set(self, eid: str, value, at: datetime = T0) -> None:
        old = self.values.get(eid)
        self.values[eid] = (str(value), at if old is None or old[0] != str(value) else old[1])

    def get(self, eid: str):
        if eid not in self.values:
            return None
        value, changed = self.values[eid]
        return SimpleNamespace(state=value, attributes={}, last_changed=changed, last_updated=changed)


def plugwhen(cars: list[co.Vehicle], caps: dict | None = None, options: dict | None = None, kw: dict | None = None) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    states = States()
    p.states = states
    p.hass = SimpleNamespace(states=states, config_entries=SimpleNamespace(async_get_entry=lambda eid: None))
    p.entry = SimpleNamespace(options=options or {})
    p.protokoll = lp.Protokoll()
    p.vehicles = {v.sub_id: v for v in cars}
    p._direct = {}
    p.evcc_state = None
    p.wallbox_control = lambda v: dict(caps or {})
    kw = kw if kw is not None else {"now": 11.0}
    p._meter_ids = lambda v, now=None: {"charge": "sensor.wallbox_power"}
    p._charge_power = lambda v, ids, now: (kw["now"], None)
    p._power = lambda eid: None
    p.wallbox_now = lambda v: None
    p._charge_info = lambda v, now: {"mode": "direct"}
    p.solar_factor = lambda: None
    p.solar_deduct_kw = lambda: 0.3
    p._raw_solar_kwh = lambda a, b: None
    p._save_protokoll = lambda now: None
    return p


def car(sub: str = "sub", plug: str = PLUG) -> co.Vehicle:
    v = co.Vehicle(sub, sub, {co.V_CAPACITY: 60, co.V_SOC: SOC, co.V_PLUGGED: plug})
    v.plugged, v.charging = True, True
    return v


def band(view: dict, key: str) -> dict:
    return next(b for b in view["bands"] if b["band"] == key)


class FlagTests(unittest.TestCase):
    def test_full_current_nothing(self):
        p = plugwhen([car()], GUARD_CAPS, {co.O_WAECHTER: "guard"})
        p.states.set(AMPS, "16")
        p.states.set(MODE, "NextTrip")
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), [])

    def test_guard_throttles(self):
        """Field case 03.12.2026: the guard held max_ladestrom on 7 to 8 A from 04:16 to 06:15."""
        p = plugwhen([car()], GUARD_CAPS, {co.O_WAECHTER: "guard"})
        p.states.set(AMPS, "8")
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), ["guard"])
        p.states.set(AMPS, "15")   # one ampere below counts too (strict)
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), ["guard"])

    def test_plugwhens_own_current(self):
        p = plugwhen([car()], GUARD_CAPS, {co.O_WAECHTER: "guard"})
        p._direct = {"sub": {la.KEY: {"set": 10, "orig": 16}}}
        p.states.set(AMPS, "10")
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), ["own_current"])
        p.states.set(AMPS, "7")    # lower than Plugwhen's value: the guard's
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), ["guard"])

    def test_lower_by_hand(self):
        p = plugwhen([car()], DEVICE_CAPS)
        p.states.set(AMPS, "10")
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), ["current_low"])

    def test_guard_linked_but_current_unknown(self):
        p = plugwhen([car()], {"variant": "trip"}, {co.O_WAECHTER: "guard"})
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), ["guard_unknown"])
        p = plugwhen([car()], GUARD_CAPS, {co.O_WAECHTER: "guard"})
        p.states.set(AMPS, "unavailable")
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), ["guard_unknown"])
        p = plugwhen([car()], {"variant": "trip"})   # no guard: nothing throttles
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), [])

    def test_sun_mode_and_mixed_mode_and_evcc(self):
        p = plugwhen([car()], DEVICE_CAPS)
        p.states.set(AMPS, "16")
        p.states.set(MODE, "Eco")
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), ["sun"])
        p.states.set(MODE, "NextTrip", T0 + timedelta(minutes=1))
        p.vehicles["sub"].mix = {"state": "sun"}
        self.assertEqual(p._curve_flags(p.vehicles["sub"]), ["sun"])
        v = car()
        v.cfg[co.V_EVCC_VEHICLE] = "ev"
        p = plugwhen([v], {})
        p.evcc_state = {"loadpoints": [{"vehicleName": "ev", "mode": "pv"}]}
        self.assertEqual(p._curve_flags(v), ["sun"])
        p.evcc_state = {"loadpoints": [{"vehicleName": "ev", "mode": "now"}]}
        self.assertEqual(p._curve_flags(v), [])

    def test_shared_and_stale(self):
        a, b = car("a"), car("b")
        p = plugwhen([a, b], {})
        self.assertEqual(p._curve_flags(a), ["shared"])
        a.soc_stale = True
        self.assertEqual(p._curve_flags(a), ["soc_stale", "shared"])


class MeterStepTests(unittest.TestCase):
    def drive(self, p: co.Plugwhen, socs: list[tuple[int, int]], until: int, each=None) -> None:
        """A step every minute; the state of charge changes at the given minutes."""
        for t in range(until + 1):
            now = T0 + timedelta(minutes=t)
            for when, q in socs:
                if when == t:
                    p.states.set(SOC, q, now - timedelta(seconds=20))   # changed 20 s before Plugwhen looked
            if each:
                each(p, t)
            p.vehicles["sub"].soc = float(p.states.get(SOC).state)
            p._meter_step(now)

    def test_clean_charge_writes_the_band(self):
        p = plugwhen([car()], GUARD_CAPS, {co.O_WAECHTER: "guard"})
        p.states.set(AMPS, "16")
        p.states.set(MODE, "NextTrip")
        self.drive(p, [(0, 90), (4, 91), (8, 92), (12, 93)], 13)
        b = band(p.protokoll.curve("sub").view(), "90-95")
        self.assertEqual(b["pieces"], 2)
        self.assertAlmostEqual(b["kw"], 11.0, places=1)
        self.assertEqual(b["skipped"], 0)

    def test_guard_throttle_is_left_out_and_noted(self):
        kw = {"now": 11.0}
        p = plugwhen([car()], GUARD_CAPS, {co.O_WAECHTER: "guard"}, kw)
        p.states.set(AMPS, "16")

        def throttle(p, t):
            p.states.set(AMPS, "8" if 5 <= t < 12 else "16", T0 + timedelta(minutes=t))
            kw["now"] = 5.3 if 5 <= t < 12 else 11.0
        self.drive(p, [(0, 90), (4, 91), (8, 92), (12, 93), (16, 94), (20, 95)], 21, each=throttle)
        b = band(p.protokoll.curve("sub").view(), "90-95")
        # 91, 92 and 93 (its first 20 s still ran at the throttled 5.3 kW of minute 11); 94 -> 95 is clean
        self.assertEqual(b["skipped_why"].get("guard"), 3)
        self.assertEqual(b["pieces"], 1)
        self.assertAlmostEqual(b["kw"], 11.0, places=1)

    def test_the_attribute_and_the_store(self):
        p = plugwhen([car()], GUARD_CAPS, {co.O_WAECHTER: "guard"})
        p.states.set(AMPS, "16")
        self.drive(p, [(0, 95), (4, 96), (8, 97)], 9)
        out = p.sun_share(p.vehicles["sub"])
        self.assertEqual(band(out["charge_curve"], "95-100")["pieces"], 1)
        again = lp.Protokoll(p.protokoll.to_dict())
        self.assertEqual(band(again.curve("sub").view(), "95-100")["pieces"], 1)

    def test_charge_end_closes_the_charge(self):
        kw = {"now": 11.0}
        p = plugwhen([car()], GUARD_CAPS, {co.O_WAECHTER: "guard"}, kw)
        p.states.set(AMPS, "16")
        self.drive(p, [(0, 90), (4, 91), (8, 92)], 9)
        kw["now"] = 0.0
        for t in range(10, 40, 5):   # the ChargeLog ends the charge after its grace time
            p._meter_step(T0 + timedelta(minutes=t))
        self.assertIsNone(p.protokoll.car("sub")[0].open)
        self.assertEqual(len(p.protokoll.curve("sub").charges), 1)

    def test_a_broken_curve_never_stops_the_charge_log(self):
        p = plugwhen([car()], GUARD_CAPS)
        p.protokoll.curve = None   # anything wrong in the curve
        self.drive(p, [(0, 90), (4, 91)], 5)
        self.assertIsNotNone(p.protokoll.car("sub")[0].open)


if __name__ == "__main__":
    unittest.main(verbosity=2)
