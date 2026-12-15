"""Coordinator: start lead for an expected throttling (vorhalt.py, docs: KONZEPT_STARTVORHALT_DROSSELUNG).

* mode direct with a next-trip wallbox: the departure goes to the wallbox earlier by the lead, but only while the car does not
  charge yet (a running charge keeps the time it has); lead 0 (pause, link off, guard gone) writes the departure itself again;
  a moved departure is never in the past;
* the lead is only computed with the guard linked, active, not paused and "throttle ahead" on, from the guard's entities (only
  read), and never in the mode evcc;
* no message is sent for it (only shown on the dashboard).

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from homeassistant.helpers import entity_registry as er  # noqa: E402

from custom_components.plugwhen import coordinator as co  # noqa: E402
from custom_components.plugwhen.need import Need  # noqa: E402
from custom_components.plugwhen.pause import Pause  # noqa: E402

TZ = timezone(timedelta(hours=1))
DEP = datetime(2026, 12, 1, 6, 0, tzinfo=TZ)
T0 = datetime(2026, 11, 30, 22, 0, tzinfo=TZ)
MODE = "select.wb_mode"
TIME, ENERGY = "time.wb_trip", "number.wb_energy"
CAPS_TRIP = {"variant": "trip", "mode": MODE, "mode_grid": "Default", "mode_sun": "Eco", "mode_trip": "NextTrip",
             "trip_time": TIME, "trip_energy": ENERGY, "trip_energy_unit": "kWh"}
Q = timedelta(minutes=15)
GRID = [{"start": datetime(2026, 12, 1, 1, 0, tzinfo=TZ), "end": DEP, "energy_kwh": 43.3, "available_kwh": 0.0}]
WINDOW = {"start": datetime(2026, 12, 1, 2, 15, tzinfo=TZ).isoformat(), "end": datetime(2026, 12, 1, 4, 30, tzinfo=TZ).isoformat(),
          "high_kw": 11.3, "typical_kw": 8.0}
LOAD = []
t = T0
while t < DEP:
    LOAD.append({"t": t, "typical": 1.0, "high": 2.0, "n": 4})
    t += Q


def run(coro):
    return asyncio.run(coro)


class FakeServices:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def async_call(self, domain, name, data, blocking=False):
        self.calls.append((domain, name, data))


def plugwhen(states: dict[str, str], attrs: dict | None = None, caps: dict | None = None, options: dict | None = None,
             guard_entry: bool = True) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    attrs = {} if attrs is None else attrs
    p.states = states
    entry = SimpleNamespace(entry_id="w1", disabled_by=None)
    p.hass = SimpleNamespace(
        config=SimpleNamespace(language="de"), services=FakeServices(),
        config_entries=SimpleNamespace(async_get_entry=lambda eid: entry if guard_entry and eid == "w1" else None),
        states=SimpleNamespace(get=lambda e: SimpleNamespace(state=states[e], attributes=attrs.get(e, {})) if e in states else None))
    p.entry = SimpleNamespace(options={co.O_WAECHTER: "w1"} if options is None else options)
    p._sent, p._direct, p._evcc_data = {}, {}, {}
    p._store = p._evcc_store = SimpleNamespace(async_delay_save=lambda *a, **k: None)
    p.diag: list[str] = []
    p._diag_action = lambda v, now, text: p.diag.append(text)
    p.efficiency_of = lambda v: 0.9
    p.wallbox_control = lambda v: caps or CAPS_TRIP
    p.evcc_connection = lambda: None
    p.evcc_state = None
    p.pause = Pause()
    p.written: list[tuple[str, object]] = []

    async def set_entity(eid, value):
        p.written.append((eid, value))
        if value is not None:
            states[eid] = str(value)
    p._set_entity = set_entity
    return p


def car(mode: str = "direct", charge_kwh: float = 43.3) -> co.Vehicle:
    v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: 66, co.V_CHARGE_MAX: 11})
    v.mode, v.soc, v.plugged, v.charging, v.departure = mode, 41.0, True, False, DEP
    v.need = Need(km=300, kwh=39, target_soc=100.0, charge_kwh=charge_kwh, reachable=True, source="ahead")
    v.charge_plan = {"status": "planned", "windows": GRID}
    return v


def lead(n: int) -> dict:
    return {"lead_min": n, "p_eff_kw": 8.0 if n else None, "reason": "throttle" if n else "no_guard"}


def times(p) -> list:
    return [x for e, x in p.written if e == TIME]


class DirectLeadTests(unittest.TestCase):
    def states(self) -> dict[str, str]:
        return {MODE: "Eco", TIME: "07:00:00", ENERGY: "0.0"}

    def test_the_departure_goes_earlier_by_the_lead(self):
        p, v = plugwhen(self.states()), car()
        v.throttle = lead(45)
        run(p._direct_step(v, T0))
        self.assertEqual(times(p), ["05:15:00"])
        self.assertIn((ENERGY, 43.3), p.written)          # the energy stays what is needed
        self.assertEqual(p.states[MODE], "NextTrip")

    def test_without_lead_the_departure_itself(self):
        p, v = plugwhen(self.states()), car()
        for th in (None, lead(0)):
            v.throttle = th
            run(p._direct_step(v, T0))
        self.assertEqual(times(p), ["06:00:00"])

    def test_given_back_when_the_lead_ends_before_charging(self):
        # the guard is paused, the link is switched off or the guard is gone: the lead becomes 0, the real departure is written
        p, v = plugwhen(self.states()), car()
        v.throttle = lead(45)
        run(p._direct_step(v, T0))
        v.throttle = lead(0)
        run(p._direct_step(v, T0 + timedelta(minutes=5)))
        self.assertEqual(times(p), ["05:15:00", "06:00:00"])

    def test_a_running_charge_keeps_its_time(self):
        p, v = plugwhen(self.states()), car()
        v.throttle = lead(45)
        run(p._direct_step(v, T0))
        v.charging = True
        for k, n in enumerate((90, 0, 120), 1):            # a new estimate, or the lead gone: the wallbox is not told
            v.throttle = lead(n)
            run(p._direct_step(v, T0 + timedelta(minutes=5 * k)))
        v.charging = False                                 # a short stop in the charge: still the same charge
        v.throttle = lead(60)
        run(p._direct_step(v, T0 + timedelta(minutes=30)))
        self.assertEqual(times(p), ["05:15:00"])

    def test_charging_in_eco_does_not_freeze_the_lead(self):
        # review 01.12.2026 (Opus 3, Fable B1): the car charges at noon with the sun in Eco (mixed mode). Only a charge in next
        # trip keeps its time (the wallbox plans its start itself then); after the sun the lead of the night must still count.
        p, v = plugwhen(self.states()), car()
        kinds = {T0 + i * Q: "sun" for i in range(8)}             # sun 22:00-24:00 (only the kind matters here)
        v.charge_plan = {"status": "planned", "quarter_kinds": kinds, "windows": []}
        v.throttle = lead(0)
        run(p._direct_step(v, T0))
        self.assertEqual(p.states[MODE], "Eco")
        v.charging = True                                        # charging with the sun in Eco
        run(p._direct_step(v, T0 + timedelta(minutes=5)))
        v.charging = False
        v.throttle = lead(45)                                    # the guard expects a throttling in the night
        run(p._direct_step(v, T0 + timedelta(minutes=150)))      # 00:30, after the sun: next trip
        self.assertEqual(p.states[MODE], "NextTrip")
        self.assertEqual(times(p), ["06:00:00", "05:15:00"])

    def test_after_unplugging_the_lead_is_computed_again(self):
        p, v = plugwhen(self.states()), car()
        v.throttle = lead(45)
        run(p._direct_step(v, T0))
        v.charging = True
        run(p._direct_step(v, T0 + timedelta(minutes=5)))
        v.charging, v.plugged = False, False
        run(p._direct_step(v, T0 + timedelta(minutes=10)))
        v.plugged, v.throttle = True, lead(30)
        run(p._direct_step(v, T0 + timedelta(minutes=15)))
        self.assertEqual(times(p)[-1], "05:30:00")

    def test_a_moved_departure_is_never_in_the_past(self):
        # a charge that started with the lead keeps its time - until that time has passed: the wallbox would take a time of day
        # before now for tomorrow, so the real departure is written then
        p, v = plugwhen(self.states()), car()
        v.throttle = lead(45)
        run(p._direct_step(v, T0))
        v.charging = True
        run(p._direct_step(v, DEP - timedelta(minutes=50)))
        self.assertEqual(times(p), ["05:15:00"])
        run(p._direct_step(v, DEP - timedelta(minutes=45)))
        self.assertEqual(times(p), ["05:15:00", "06:00:00"])

    def test_in_a_pause_nothing_is_written(self):
        p, v = plugwhen(self.states()), car()
        v.throttle = lead(45)
        run(p._direct_step(v, T0, hold=True))
        self.assertEqual(times(p), [])


RISK = (datetime(2026, 12, 1, 4, 30, tzinfo=TZ), datetime(2026, 12, 1, 4, 45, tzinfo=TZ))


def reserve_plan(first: datetime = T0, n: int = 96, target: float = 9.5) -> list[dict]:
    """As the guard writes it (branch reserve-plan): 96 quarter hours from now, the reserve only in the risk quarter hours."""
    return [{"start": (first + k * Q).isoformat(), "reserve_kw": 3.0 if first + k * Q in RISK else 0.0, "target_kw": target}
            for k in range(n)]


def guard_states(paused: bool = False, predictive: str = "on", mode: str = "active", reserve_now: float = 0.0,
                 plan: list | None = None, plan_at: datetime | None = None, status_extra: dict | None = None):
    """The guard's entities; `plan` set: a guard with the reserve plan (status attributes predictive, paused, reserve_plan,
    reserve_plan_computed_at), else an older guard without them."""
    states = {"sensor.w_status": "ok", "switch.w_predictive": predictive, "sensor.w_peak": "11.3", "select.w_pause": "off",
              MODE: "Eco", TIME: "07:00:00", ENERGY: "0.0"}
    status = {"mode": mode, "forecast_reserve_kw": reserve_now, "target_kw": 9.5}
    if plan is not None:
        status.update(predictive=predictive == "on", paused=paused, reserve_plan=plan,
                      reserve_plan_computed_at=(plan_at or T0 - timedelta(minutes=5)).isoformat())
    status.update(status_extra or {})
    attrs = {"sensor.w_status": status,
             "sensor.w_peak": {"target_kw": 9.5, "windows": [WINDOW]},
             "select.w_pause": {"pause_until": (T0 + timedelta(hours=2)).isoformat() if paused else None,
                                "pause_set_at": T0.isoformat(), "pause_source": "hand"}}
    return states, attrs


class TripEdgeField1512Tests(unittest.TestCase):
    """Field 15.12.2026: right after the (early, learned) departure of 07:00 the plan went on to tomorrow 07:00 and Plugwhen
    wrote 07:00:48 "07:00" and 12600 Wh in next trip - the Wattpilot charged at once, 07:01-07:12, until it was unplugged."""

    NOW = datetime(2026, 12, 15, 7, 0, 48, tzinfo=TZ)

    def car(self, dep):
        v = car(charge_kwh=12.6)
        v.departure, v.soc, v.throttle = dep, 69.0, lead(0)
        return v

    def test_tomorrow_same_time_is_not_written_right_after_the_departure(self):
        p = plugwhen({MODE: "Eco", TIME: "06:00:00", ENERGY: "0.0"})
        v = self.car(datetime(2026, 12, 16, 7, 0, tzinfo=TZ))
        run(p._direct_step(v, self.NOW))
        self.assertEqual(times(p), [])
        self.assertNotIn(ENERGY, [e for e, _x in p.written])
        self.assertEqual(p.states[MODE], "Eco")                       # no next trip: the wallbox does not start
        run(p._direct_step(v, self.NOW.replace(minute=31, second=0)))   # half an hour later: written for tomorrow
        self.assertEqual(times(p), ["07:00:00"])

    def test_no_next_trip_minutes_before_a_departure(self):
        p = plugwhen({MODE: "Eco", TIME: "06:00:00", ENERGY: "0.0"})
        v = self.car(self.NOW.replace(minute=8, second=0))   # 7 minutes ahead, nothing written for it before
        run(p._direct_step(v, self.NOW.replace(second=0)))
        self.assertEqual(times(p), [])
        self.assertEqual(p.states[MODE], "Eco")


class Registry(unittest.TestCase):
    def setUp(self):
        self._saved = (er.async_get, er.async_entries_for_config_entry)
        er.async_get = lambda hass: None
        er.async_entries_for_config_entry = lambda reg, entry_id: [
            SimpleNamespace(domain="sensor", unique_id="w1_status", entity_id="sensor.w_status"),
            SimpleNamespace(domain="switch", unique_id="w1_predictive", entity_id="switch.w_predictive"),
            SimpleNamespace(domain="sensor", unique_id="w1_forecast_peak", entity_id="sensor.w_peak"),
            SimpleNamespace(domain="select", unique_id="w1_pause", entity_id="select.w_pause")] if entry_id == "w1" else []

    def tearDown(self):
        er.async_get, er.async_entries_for_config_entry = self._saved


class GuardViewTests(Registry):
    def test_read_from_the_guards_entities(self):
        states, attrs = guard_states(reserve_now=1.2)
        g = plugwhen(states, attrs)._guard_view(T0)
        self.assertEqual({k: g[k] for k in ("linked", "mode", "predictive", "paused", "reserve_now_kw")},
                         {"linked": True, "mode": "active", "predictive": True, "paused": False, "reserve_now_kw": 1.2})
        self.assertEqual(g["windows"], [WINDOW])

    def test_guard_paused_switch_off_not_active(self):
        states, attrs = guard_states(paused=True)
        self.assertTrue(plugwhen(states, attrs)._guard_view(T0)["paused"])
        self.assertFalse(plugwhen(states, attrs)._guard_view(T0 + timedelta(hours=3))["paused"])   # its pause is over
        states, attrs = guard_states(predictive="off")
        self.assertFalse(plugwhen(states, attrs)._guard_view(T0)["predictive"])
        states, attrs = guard_states(mode="observe")
        self.assertEqual(plugwhen(states, attrs)._guard_view(T0)["mode"], "observe")

    def test_no_guard_chosen_or_gone(self):
        states, attrs = guard_states()
        self.assertIsNone(plugwhen(states, attrs, options={})._guard_view(T0))
        self.assertIsNone(plugwhen(states, attrs, guard_entry=False)._guard_view(T0))

    def test_the_reserve_plan_is_read_from_the_status(self):
        plan = reserve_plan()
        states, attrs = guard_states(plan=plan)
        g = plugwhen(states, attrs)._guard_view(T0)
        self.assertEqual(g["reserve_plan"], plan)
        self.assertEqual(g["reserve_plan_computed_at"], (T0 - timedelta(minutes=5)).isoformat())

    def test_an_older_guard_has_no_plan(self):
        states, attrs = guard_states()
        g = plugwhen(states, attrs)._guard_view(T0)
        self.assertIsNone(g["reserve_plan"])
        self.assertIsNone(g["reserve_plan_computed_at"])

    def test_pause_and_switch_from_the_status_attributes_too(self):
        # the guard's own pause attribute counts even when its pause select is not readable; the switch from the status
        # when the switch entity is missing
        states, attrs = guard_states(plan=[], status_extra={"paused": True})
        self.assertTrue(plugwhen(states, attrs)._guard_view(T0)["paused"])
        states, attrs = guard_states(plan=reserve_plan(), status_extra={"predictive": False})
        del states["switch.w_predictive"]
        self.assertFalse(plugwhen(states, attrs)._guard_view(T0)["predictive"])


class ThrottleStepTests(Registry):
    def step(self, p, v, now=T0):
        p._throttle_step(v, now, LOAD, 9.5, None)
        return v.throttle

    def test_lead_computed_and_no_message(self):
        states, attrs = guard_states()
        p, v = plugwhen(states, attrs), car()
        th = self.step(p, v)
        self.assertGreaterEqual(th["lead_min"], 40)
        self.assertEqual(th["reason"], "throttle")
        self.assertGreater(th["p_eff_kw"], 0)
        run(p._direct_step(v, T0))
        self.assertEqual(p.hass.services.calls, [])   # only the dashboard shows it
        self.assertEqual(len(times(p)), 1)

    def test_no_lead_in_a_pause_without_the_guard_or_the_switch(self):
        states, attrs = guard_states()
        p, v = plugwhen(states, attrs), car()
        p.pause.start(T0, "2h")
        self.assertEqual(self.step(p, v)["reason"], "paused")
        for kw, why in (({"paused": True}, "paused"), ({"predictive": "off"}, "predictive_off"), ({"mode": "off"}, "guard_off")):
            states, attrs = guard_states(**kw)
            p, v = plugwhen(states, attrs), car()
            th = self.step(p, v)
            self.assertEqual((th["lead_min"], th["reason"]), (0, why))
        p, v = plugwhen(states, attrs, options={}), car()   # no guard linked
        self.assertEqual(self.step(p, v)["reason"], "no_guard")

    def test_not_in_the_mode_evcc_nor_at_a_shared_wallbox(self):
        states, attrs = guard_states()
        p, v = plugwhen(states, attrs), car("evcc")
        self.assertEqual(self.step(p, v)["lead_min"], 0)
        caps = {"variant": "mode", "mode": MODE, "mode_grid": "Default", "mode_sun": "Eco"}
        p, v = plugwhen(states, attrs, caps=caps), car()
        w = co.Vehicle("sub2", "Zweitauto", {co.V_WALLBOX_ENERGY: "sensor.wb_energy"})
        v.cfg[co.V_WALLBOX_ENERGY] = "sensor.wb_energy"
        p.vehicles = {"sub": v, "sub2": w}                     # two cars: no execution core, no safety net, no lead
        self.assertEqual(self.step(p, v)["lead_min"], 0)

    def test_mode_gets_the_lead_for_its_safety_net(self):
        # review 01.12.2026, fund 3c: the safety net of mode, buttons and switch (grid mode or start at the latest start) is
        # throttled by the guard like next trip - before, the lead was 0 there and the departure came short (about 2.4 kWh)
        states, attrs = guard_states()
        caps = {"variant": "mode", "mode": MODE, "mode_grid": "Default", "mode_sun": "Eco"}
        p, v = plugwhen(states, attrs, caps=caps), car()
        q, w = plugwhen(states, attrs), car()
        self.assertGreater(self.step(p, v)["lead_min"], 0)
        self.assertEqual(self.step(p, v)["lead_min"], self.step(q, w)["lead_min"])   # the same lead as next trip

    def test_sun_only_no_lead(self):
        states, attrs = guard_states()
        p, v = plugwhen(states, attrs), car()
        v.charge_plan = {"status": "planned", "windows": [{**GRID[0], "available_kwh": 43.3}]}
        self.assertEqual(self.step(p, v)["reason"], "sun")

    def test_an_error_never_stops_the_plan(self):
        states, attrs = guard_states()
        p, v = plugwhen(states, attrs), car()
        p._guard_view = lambda now: 1 / 0
        self.assertEqual(self.step(p, v)["lead_min"], 0)

    def test_the_plan_is_used(self):
        states, attrs = guard_states(plan=reserve_plan())
        p, v = plugwhen(states, attrs), car()
        th = self.step(p, v)
        self.assertEqual((th["reason"], th["source"]), ("throttle", "plan"))
        self.assertGreaterEqual(th["lead_min"], 40)
        run(p._direct_step(v, T0))
        self.assertEqual(times(p), [(DEP - timedelta(minutes=th["lead_min"])).strftime("%H:%M:00")])

    def test_fall_back_to_the_estimate(self):
        # an older guard (no plan) or a plan older than an hour: the estimate from the risk windows, as before
        states, attrs = guard_states()
        est = self.step(plugwhen(states, attrs), car())
        self.assertEqual((est["reason"], est["source"]), ("throttle", "estimate"))
        states, attrs = guard_states(plan=[], plan_at=T0 - timedelta(minutes=61))
        self.assertEqual(self.step(plugwhen(states, attrs), car()), est)

    def test_a_pause_of_the_guard_sets_the_lead_to_0(self):
        p_states, attrs = guard_states(plan=reserve_plan())
        p, v = plugwhen(p_states, attrs), car()
        self.assertGreater(self.step(p, v)["lead_min"], 0)
        run(p._direct_step(v, T0))
        # the guard is paused: its status says so and its plan is empty (its pause select not looked at)
        attrs["sensor.w_status"].update(paused=True, reserve_plan=[])
        th = self.step(p, v, T0 + timedelta(minutes=5))
        self.assertEqual((th["lead_min"], th["reason"], th["source"]), (0, "paused", "plan"))
        run(p._direct_step(v, T0 + timedelta(minutes=5)))
        self.assertEqual(times(p)[-1], "06:00:00")                      # the real departure again
        attrs["sensor.w_status"].update(paused=False)                     # empty plan without a pause: no throttling expected
        th = self.step(p, v, T0 + timedelta(minutes=10))
        self.assertEqual((th["lead_min"], th["reason"], th["source"]), (0, "none", "plan"))

    def test_source_without_the_guard(self):
        states, attrs = guard_states(plan=reserve_plan())
        self.assertIsNone(self.step(plugwhen(states, attrs, options={}), car())["source"])
        self.assertIsNone(self.step(plugwhen(states, attrs), car("evcc"))["source"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
