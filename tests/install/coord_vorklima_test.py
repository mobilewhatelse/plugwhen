"""Coordinator: pre-climatising before the departure (0.11.0, experimental, vorklima.py).

Per kind of action (button, switch, climate, action + entity), once per departure, restart between the start and the
departure (no second start), failing action and missing entity (one message, no retry, the run goes on), stop action,
temperature condition, switch off, paused Plugwhen (nothing).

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

from custom_components.plugwhen import coordinator as co  # noqa: E402

TZ = timezone(timedelta(hours=1))
DEP = datetime(2026, 12, 15, 7, 30, tzinfo=TZ)
IN = DEP - timedelta(minutes=29)


class Services:
    def __init__(self, fail: set | None = None, hang: set | None = None) -> None:
        self.calls: list[tuple] = []
        self.fail = fail or set()
        self.hang = hang or set()

    async def async_call(self, domain, service, data=None, blocking=False, **kw):
        self.calls.append((domain, service, dict(data or {})))
        if (domain, service) in self.hang:
            await asyncio.sleep(30)   # a car cloud that does not answer
        if (domain, service) in self.fail:
            raise RuntimeError("the car did not answer")


class States:
    def __init__(self, states: dict) -> None:
        self.states = states

    def get(self, eid):
        s = self.states.get(eid)
        if isinstance(s, tuple):
            return SimpleNamespace(state=s[0], attributes=s[1])
        return None if s is None else SimpleNamespace(state=s, attributes={})


def plugwhen(states: dict | None = None, fail: set | None = None, store: dict | None = None, hang: set | None = None) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    base = {"button.car_preheat": "unknown", "switch.car_clima": "off", "climate.car": "off", "sensor.car": "ok",
            "button.car_stop": "unknown", "sensor.outdoor": "-3"}
    base.update(states or {})
    p.hass = SimpleNamespace(config=SimpleNamespace(language="de"), services=Services(fail, hang), states=States(base))
    p.entry = SimpleNamespace(options={co.O_OUTDOOR_TEMP: "sensor.outdoor"})
    p._wx = {}
    p._sent = {}
    p._preclim = store if store is not None else {}
    p._store = SimpleNamespace(async_delay_save=lambda *a, **k: None)
    p._waechter_cfg = lambda: {}
    p._unit = lambda eid: "°C"
    p.out: list[tuple[str, str]] = []
    p.kept: list[str] = []

    async def deliver(v, services, title, message, key, *a, **k):
        p.out.append((title, message))
        return True
    p._deliver = deliver
    p.kinds: list[str] = []

    def remember(v, message, kind="info"):
        p.kept.append(message)
        p.kinds.append(kind)
    p._remember_message = remember
    return p


def car(**cfg) -> co.Vehicle:
    base = {co.V_NOTIFY: "notify.phone", co.V_PRECLIM_ENTITY: "button.car_preheat"}
    base.update(cfg)
    v = co.Vehicle("sub", "Auto", base)
    v.departure, v.departure_source, v.plugged = DEP, "entity", True
    v.history_at = DEP - timedelta(days=1)   # learned already (field 14.12.2026: before the first learning nothing is told)
    v.learned_once = True
    v.preclim_on = True
    return v


def run(p, v, now):
    asyncio.run(p._preclim_step(v, now))
    return v.preclim


def starts(p):
    return [c for c in p.hass.services.calls if c[0] not in ("notify", "logbook")]


class KindTests(unittest.TestCase):
    def test_each_kind(self):
        for cfg, want in (({}, ("button", "press", {"entity_id": "button.car_preheat"})),
                          ({co.V_PRECLIM_ENTITY: "switch.car_clima"}, ("switch", "turn_on", {"entity_id": "switch.car_clima"})),
                          ({co.V_PRECLIM_ENTITY: "climate.car"}, ("climate", "turn_on", {"entity_id": "climate.car"})),
                          ({co.V_PRECLIM_ENTITY: "sensor.car", co.V_PRECLIM_SERVICE: "car_cloud.start_climate"},
                           ("car_cloud", "start_climate", {"entity_id": "sensor.car"}))):
            with self.subTest(cfg=cfg):
                p, v = plugwhen(), car(**cfg)
                out = run(p, v, IN)
                self.assertEqual(starts(p), [want])
                self.assertEqual(out["state"], "started")
                self.assertTrue(p.kept)   # into "Latest messages" and the logbook


class OnceTests(unittest.TestCase):
    def test_once_per_departure(self):
        p, v = plugwhen(), car()
        run(p, v, IN)
        run(p, v, IN + timedelta(minutes=5))
        run(p, v, IN + timedelta(minutes=10))
        self.assertEqual(len(starts(p)), 1)

    def test_restart_between_start_and_departure(self):
        store: dict = {}
        p, v = plugwhen(store=store), car()
        run(p, v, IN)
        kept = {k: dict(r) for k, r in store.items()}   # what the store keeps over the restart
        p2, v2 = plugwhen(store=kept), car()
        self.assertEqual(run(p2, v2, IN + timedelta(minutes=5))["state"], "started")
        self.assertEqual(starts(p2), [])

    def test_kept_in_the_store_data(self):
        p, v = plugwhen(), car()
        p._messages, p._done_sent, p.pause = {}, {}, SimpleNamespace(to_dict=lambda: {})
        p.vehicles = {"sub": v}
        run(p, v, IN)
        self.assertEqual(p._store_data()["preclim"]["sub"]["state"], "started")

    def test_not_before_the_lead_not_after_the_departure(self):
        p, v = plugwhen(), car()
        self.assertEqual(run(p, v, DEP - timedelta(minutes=31))["state"], "planned")
        self.assertEqual(run(p, v, DEP + timedelta(minutes=1))["state"], "skipped")
        self.assertEqual(starts(p), [])

    def test_away_unplugged_learned(self):
        for setup, reason in ((lambda v: setattr(v, "plugged", False), "not_plugged"),
                              (lambda v: setattr(v, "departure_source", "learned"), "learned_departure")):
            p, v = plugwhen(), car()
            setup(v)
            self.assertEqual(run(p, v, IN)["reason"], reason)
            self.assertEqual(starts(p), [])
        p, v = plugwhen({"device_tracker.car": "not_home"}), car(**{co.V_PRESENCE: "device_tracker.car"})
        v.plugged = False   # gone: unplugged and away
        self.assertEqual(run(p, v, IN)["state"], "skipped")
        self.assertEqual(starts(p), [])

    def test_a_shared_plug_without_a_location_is_skipped(self):
        # review 14.12.2026, K3: two cars with the same plug sensor and no location: the absent one is not "plugged in"
        p, v = plugwhen(), car(**{co.V_PLUGGED: "binary_sensor.wb_plug"})
        other = co.Vehicle("sub2", "Zweites", {co.V_PLUGGED: "binary_sensor.wb_plug"})
        p.vehicles = {"sub": v, "sub2": other}
        out = run(p, v, IN)
        self.assertEqual((out["state"], out["reason"]), ("skipped", "shared_plug"))
        self.assertEqual(starts(p), [])
        p, v = plugwhen({"device_tracker.car": "home"}), car(**{co.V_PLUGGED: "binary_sensor.wb_plug",
                                                                  co.V_PRESENCE: "device_tracker.car"})
        p.vehicles = {"sub": v, "sub2": other}
        self.assertEqual(run(p, v, IN)["state"], "started")                        # with a location: as before

    def test_learned_allowed_by_option(self):
        p, v = plugwhen(), car(**{co.V_PRECLIM_LEARNED: True})
        v.departure_source = "learned"
        self.assertEqual(run(p, v, IN)["state"], "started")


class LearnedAfterEarlyTests(unittest.TestCase):
    def test_b1_starts_at_07_15_after_the_early_departure(self):
        """Review B1 (0.11.0 end state): the field case of the CHANGELOG - Thursday early departure 07:00, pre-climatising
        07:45, start 07:15. From 07:00 the learned departure is "tomorrow 07:00": the start today must still happen."""
        def plan(wd):
            if wd > 4:
                return SimpleNamespace(departure_early=None, departure_hour=None, departure_preclim=None, samples=0,
                                       drive_share=0.0)
            return SimpleNamespace(departure_early=7.0, departure_hour=7.0, departure_preclim=7.75, samples=5, drive_share=1.0)
        thu = datetime(2026, 12, 10, tzinfo=TZ)
        p, v = plugwhen(), car(**{co.V_PRECLIM_LEARNED: True})
        v.model = SimpleNamespace(plan=plan)
        v.departure_source = "learned"
        v.departure = thu.replace(hour=7)
        self.assertEqual(run(p, v, thu.replace(hour=6, minute=55))["state"], "planned")
        v.departure = thu.replace(day=11, hour=7)   # the early departure is over: the next one is tomorrow
        out = run(p, v, thu.replace(hour=7, minute=5))
        self.assertEqual((out["state"], out["departure"]), ("planned", thu.replace(hour=7, minute=45).isoformat()))
        self.assertEqual(run(p, v, thu.replace(hour=7, minute=15))["state"], "started")
        self.assertEqual(starts(p), [("button", "press", {"entity_id": "button.car_preheat"})])
        run(p, v, thu.replace(hour=7, minute=20))
        self.assertEqual(len(starts(p)), 1)   # once


class FailureTests(unittest.TestCase):
    def test_failing_action_one_message_no_retry(self):
        p, v = plugwhen(fail={("button", "press")}), car()
        self.assertEqual(run(p, v, IN)["state"], "failed")
        run(p, v, IN + timedelta(minutes=5))
        self.assertEqual(len(starts(p)), 1)
        self.assertEqual(len(p.out), 1)

    def test_missing_entity_one_message(self):
        # review M2: not given up at once, tried again until the departure, one message after 10 minutes
        p, v = plugwhen(), car(**{co.V_PRECLIM_ENTITY: "button.gone"})
        self.assertEqual(run(p, v, IN)["reason"], "unavailable")
        run(p, v, IN + timedelta(minutes=5))
        self.assertEqual(p.out, [])
        run(p, v, IN + timedelta(minutes=10))
        run(p, v, IN + timedelta(minutes=15))
        self.assertEqual(starts(p), [])
        self.assertEqual(len(p.out), 1)

    def test_unavailable_entity(self):
        p, v = plugwhen({"button.car_preheat": "unavailable"}), car()
        out = run(p, v, IN)
        self.assertEqual((out["state"], out["reason"]), ("skipped", "unavailable"))   # review M2: no failure at once
        self.assertEqual(starts(p), [])

    def test_crash_inside_never_stops_the_run(self):
        p, v = plugwhen(), car()
        p.hass.states = None   # anything broken
        asyncio.run(p._preclim_step(v, IN))   # no exception
        self.assertIsNone(v.preclim)          # nothing half done (review K7)
        self.assertEqual(starts(p), [])


class StopTests(unittest.TestCase):
    def test_stop_once_when_the_car_stays(self):
        p, v = plugwhen(), car(**{co.V_PRECLIM_STOP_ENTITY: "button.car_stop"})
        run(p, v, IN)
        run(p, v, DEP + timedelta(minutes=16))
        run(p, v, DEP + timedelta(minutes=21))
        self.assertEqual(starts(p), [("button", "press", {"entity_id": "button.car_preheat"}),
                                     ("button", "press", {"entity_id": "button.car_stop"})])

    def test_no_stop_when_the_car_left(self):
        p, v = plugwhen(), car(**{co.V_PRECLIM_STOP_ENTITY: "button.car_stop"})
        run(p, v, IN)
        v.plugged = False
        run(p, v, DEP + timedelta(minutes=16))
        self.assertEqual(len(starts(p)), 1)

    def test_switch_off_stops(self):
        p, v = plugwhen(), car(**{co.V_PRECLIM_ENTITY: "switch.car_clima", co.V_PRECLIM_STOP_ENTITY: "switch.car_clima"})
        run(p, v, IN)
        v.preclim_on = False
        self.assertEqual(run(p, v, IN + timedelta(minutes=5))["state"], "off")
        self.assertEqual(starts(p)[-1], ("switch", "turn_off", {"entity_id": "switch.car_clima"}))


class TemperatureTests(unittest.TestCase):
    def test_cold_mode(self):
        for temp, state in (("-3", "started"), ("0", "skipped"), ("5", "skipped")):
            with self.subTest(temp=temp):
                p, v = plugwhen({"sensor.outdoor": temp}), car(**{co.V_PRECLIM_MODE: "cold"})
                self.assertEqual(run(p, v, IN)["state"], state)

    def test_unknown_temperature(self):
        p, v = plugwhen({"sensor.outdoor": "unavailable"}), car(**{co.V_PRECLIM_MODE: "cold"})
        out = run(p, v, IN)
        self.assertEqual((out["state"], out["reason"]), ("skipped", "temp_unknown"))
        self.assertEqual(starts(p), [])

    def test_threshold_entity(self):
        p, v = plugwhen({"sensor.outdoor": "3"}), car(**{co.V_PRECLIM_MODE: "cold"})
        v.preclim_threshold = 5.0
        self.assertEqual(run(p, v, IN)["state"], "started")

    def test_forecast_when_no_sensor(self):
        p, v = plugwhen({"sensor.outdoor": "unknown"}), car(**{co.V_PRECLIM_MODE: "cold"})
        p._wx = {IN.replace(minute=0): -4.0}
        self.assertEqual(run(p, v, IN)["state"], "started")

    def test_select_overrides_the_form(self):
        p, v = plugwhen({"sensor.outdoor": "5"}), car(**{co.V_PRECLIM_MODE: "always"})
        v.preclim_mode = "cold"
        self.assertEqual(run(p, v, IN)["reason"], "warm")
        p, v = plugwhen({"sensor.outdoor": "5"}), car(**{co.V_PRECLIM_MODE: "cold"})
        v.preclim_mode = "always"
        self.assertEqual(run(p, v, IN)["state"], "started")

    def test_old_form_value_off_until_chosen(self):
        p, v = plugwhen(), car(**{co.V_PRECLIM_MODE: "off"})
        self.assertIsNone(v.preclim_mode)
        self.assertEqual(run(p, v, IN)["state"], "off")
        p, v = plugwhen(), car(**{co.V_PRECLIM_MODE: "off"})
        v.preclim_mode = "always"
        self.assertEqual(run(p, v, IN)["state"], "started")


class SwitchTests(unittest.TestCase):
    def test_off_by_default_and_switch_off(self):
        v = co.Vehicle("sub", "Auto", {co.V_PRECLIM_ENTITY: "button.car_preheat"})
        self.assertFalse(v.preclim_on)
        p, v = plugwhen(), car()
        v.preclim_on = False
        self.assertEqual(run(p, v, IN)["reason"], "switched_off")
        self.assertEqual(starts(p), [])

    def test_no_action_set(self):
        p, v = plugwhen(), car(**{co.V_PRECLIM_ENTITY: None})
        self.assertEqual(run(p, v, IN)["reason"], "no_action")
        self.assertEqual(starts(p), [])


class FormTests(unittest.TestCase):
    def test_k5_form_checks_the_pre_climatising_fields(self):
        from custom_components.plugwhen import config_flow as cf
        hass = SimpleNamespace(states=SimpleNamespace(get=lambda eid: None))
        base = {co.V_ODOMETER: "sensor.km", co.V_SOC: "sensor.soc", co.V_CHARGE_MIN: 1.4, co.V_CHARGE_MAX: 11}
        self.assertEqual(cf.vehicle_errors(hass, {**base, co.V_PRECLIM_ENTITY: "button.x"}), {})
        self.assertEqual(cf.vehicle_errors(hass, {**base, co.V_PRECLIM_ENTITY: "sensor.x"}), {co.V_PRECLIM_ENTITY: "preclim_kind"})
        self.assertEqual(cf.vehicle_errors(hass, {**base, co.V_PRECLIM_ENTITY: "sensor.x", co.V_PRECLIM_SERVICE: "nope"}),
                         {co.V_PRECLIM_SERVICE: "service_format"})
        # review W1 (0.11.0 end state): never Home Assistant itself, the system or a reload
        self.assertEqual(cf.vehicle_errors(hass, {**base, co.V_PRECLIM_ENTITY: "climate.car",
                                                  co.V_PRECLIM_SERVICE: "homeassistant.restart"}),
                         {co.V_PRECLIM_SERVICE: "service_blocked"})


class ReviewFixTests(unittest.TestCase):
    """Findings of the review of 09.12.2026: W1, W2, M1, M2, M3, K3, K4, K6, K7 (several cars, degrees F)."""

    def stop_car(self, **cfg):
        return car(**{co.V_PRECLIM_STOP_ENTITY: "button.car_stop", **cfg})

    def test_w1_back_in_the_evening_and_plugged_in_no_stop(self):
        p, v = plugwhen(), self.stop_car()
        run(p, v, IN)
        v.plugged = False   # gone at 07:35
        run(p, v, DEP + timedelta(minutes=5))
        v.plugged = True    # back at 17:30, plugged in
        run(p, v, DEP + timedelta(hours=10))
        v.preclim_on = False   # and switched off in the evening
        run(p, v, DEP + timedelta(hours=10, minutes=5))
        self.assertEqual(len(starts(p)), 1)
        self.assertNotIn("Vorklimatisieren gestoppt.", p.kept)

    def test_w1_record_runs_out_even_without_seeing_the_car_leave(self):
        p, v = plugwhen(), self.stop_car()
        run(p, v, IN)
        run(p, v, DEP + timedelta(hours=10))   # no run in between saw it unplugged (Home Assistant was off)
        self.assertEqual(len(starts(p)), 1)

    def test_w2_departure_briefly_missing_no_stop(self):
        p, v = plugwhen(), self.stop_car()
        run(p, v, IN)
        v.departure, v.departure_source = None, None
        run(p, v, IN + timedelta(minutes=5))
        run(p, v, IN + timedelta(minutes=10))
        v.departure, v.departure_source = DEP, "entity"
        self.assertEqual(run(p, v, IN + timedelta(minutes=15))["state"], "started")
        self.assertEqual(len(starts(p)), 1)

    def test_w2_fallback_to_learned_no_stop(self):
        p, v = plugwhen(), self.stop_car()
        run(p, v, IN)
        v.departure, v.departure_source = DEP + timedelta(hours=3), "learned"
        run(p, v, IN + timedelta(minutes=5))
        run(p, v, IN + timedelta(minutes=10))
        self.assertEqual(len(starts(p)), 1)

    def test_w2_really_moved_departure_stops_after_two_runs_and_the_status_fits(self):
        p, v = plugwhen(), self.stop_car()
        run(p, v, IN)
        v.departure = DEP + timedelta(hours=3)
        run(p, v, IN + timedelta(minutes=5))
        self.assertEqual(len(starts(p)), 1)   # one run is not enough
        self.assertEqual(run(p, v, IN + timedelta(minutes=10))["state"], "planned")   # planned for the new departure
        self.assertEqual(starts(p)[-1], ("button", "press", {"entity_id": "button.car_stop"}))
        v.departure = DEP   # moved back: shows "stopped", no second start
        self.assertEqual(run(p, v, IN + timedelta(minutes=15))["state"], "stopped")
        self.assertEqual(len(starts(p)), 2)

    def test_m1_hanging_service_counts_as_failure(self):
        old = co.vk.CALL_TIMEOUT_S
        co.vk.CALL_TIMEOUT_S = 0.05
        try:
            p, v = plugwhen(hang={("button", "press")}), car()
            out = run(p, v, IN)
            self.assertEqual(out["state"], "failed")
            self.assertEqual(len(p.out), 1)
            self.assertIn("Zeitüberschreitung", p.out[0][1])
            p, v = plugwhen(hang={("button", "press")}), self.stop_car()
            p.hass.services.hang = set()
            run(p, v, IN)
            p.hass.services.hang = {("button", "press")}
            run(p, v, DEP + timedelta(minutes=16))   # a hanging stop does not stop the run either
            self.assertEqual(len(starts(p)), 2)
        finally:
            co.vk.CALL_TIMEOUT_S = old

    def test_m2_unavailable_and_warm_no_message(self):
        p, v = plugwhen({"button.car_preheat": "unavailable", "sensor.outdoor": "12"}), car(**{co.V_PRECLIM_MODE: "cold"})
        out = run(p, v, IN)
        self.assertEqual((out["state"], out["reason"]), ("skipped", "warm"))
        self.assertEqual(p.out, [])

    def test_m2_briefly_unavailable_is_tried_again(self):
        p, v = plugwhen({"button.car_preheat": "unavailable"}), car()
        out = run(p, v, IN)
        self.assertEqual((out["state"], out["reason"]), ("skipped", "unavailable"))
        self.assertEqual(p.out, [])
        p.hass.states.states["button.car_preheat"] = "unknown"
        self.assertEqual(run(p, v, IN + timedelta(minutes=5))["state"], "started")
        self.assertEqual(len(starts(p)), 1)
        self.assertEqual(p.out, [])

    def test_m2_long_unavailable_one_message_per_departure(self):
        p, v = plugwhen({"button.car_preheat": "unavailable"}), car()
        for m in (0, 5, 10, 15, 20, 25):
            run(p, v, IN + timedelta(minutes=m))
        self.assertEqual(len(p.out), 1)
        self.assertEqual(starts(p), [])
        p.hass.services.fail = {("button", "press")}
        p.hass.states.states["button.car_preheat"] = "unknown"
        p2 = run(p, v, IN + timedelta(minutes=27))   # comes back and fails: no second phone message
        self.assertEqual(p2["state"], "failed")
        self.assertEqual(len(p.out), 1)

    def test_m3_unknown_location_is_not_home(self):
        for state in ("unavailable", "unknown"):
            with self.subTest(state=state):
                p, v = plugwhen({"device_tracker.car": state}), car(**{co.V_PRESENCE: "device_tracker.car"})
                out = run(p, v, IN)
                self.assertEqual((out["state"], out["reason"]), ("skipped", "not_home"))
                self.assertEqual(starts(p), [])
        p, v = plugwhen({"device_tracker.car": "home"}), car(**{co.V_PRESENCE: "device_tracker.car"})
        self.assertEqual(run(p, v, IN)["state"], "started")

    def test_k3_records_of_deleted_cars_are_dropped(self):
        p, v = plugwhen(store={"gone": {"dep": DEP.isoformat(), "state": "started"}}), car()
        p._messages, p._done_sent, p.pause = {}, {}, SimpleNamespace(to_dict=lambda: {})
        p.vehicles = {"sub": v}
        run(p, v, IN)
        self.assertEqual(list(p._store_data()["preclim"]), ["sub"])

    def test_k4_pause_shows_the_pause(self):
        p, v = plugwhen(), car()
        self.assertEqual(run(p, v, DEP - timedelta(minutes=40))["state"], "planned")
        p._preclim_pause(v)
        self.assertEqual((v.preclim["state"], v.preclim["reason"]), ("off", "paused"))

    def test_k6_climate_without_turn_on(self):
        attrs = {"supported_features": 1, "hvac_modes": ["off", "heat_cool"]}
        p, v = plugwhen({"climate.car": ("off", attrs)}), car(**{co.V_PRECLIM_ENTITY: "climate.car",
                                                                  co.V_PRECLIM_STOP_ENTITY: "climate.car"})
        run(p, v, IN)
        run(p, v, DEP + timedelta(minutes=16))
        self.assertEqual(starts(p), [("climate", "set_hvac_mode", {"entity_id": "climate.car", "hvac_mode": "heat_cool"}),
                                     ("climate", "set_hvac_mode", {"entity_id": "climate.car", "hvac_mode": "off"})])

    def test_k7_two_cars_keep_their_own_record(self):
        store: dict = {}
        p = plugwhen(store=store)
        a, b = car(), car(**{co.V_PRECLIM_ENTITY: "switch.car_clima"})
        b.sub_id = "sub2"
        b.departure = DEP + timedelta(hours=2)
        run(p, a, IN)
        self.assertEqual(run(p, b, IN)["state"], "planned")
        self.assertEqual(run(p, b, IN + timedelta(hours=2))["state"], "started")
        self.assertEqual(run(p, a, IN + timedelta(minutes=5))["state"], "started")
        self.assertEqual(sorted(store), ["sub", "sub2"])
        self.assertEqual(len(starts(p)), 2)

    def test_k7_fahrenheit_outdoor_sensor(self):
        for temp, state in (("26.6", "started"), ("41", "skipped")):   # -3 C and 5 C
            with self.subTest(temp=temp):
                p, v = plugwhen({"sensor.outdoor": temp}), car(**{co.V_PRECLIM_MODE: "cold"})
                p._unit = lambda eid: "°F"
                self.assertEqual(run(p, v, IN)["state"], state)


class TimelineTests(unittest.TestCase):
    """0.11.0: entries in the latest messages, the timeline and the logbook (kind info): switched on/off, planned, started,
    skipped with the reason, ended/stopped; once per departure, never in every run."""

    def test_planned_once_then_started_then_ended(self):
        p, v = plugwhen(), car()
        for m in (120, 90, 60, 40):
            run(p, v, DEP - timedelta(minutes=m))
        self.assertEqual(p.kept, ["Vorklimatisieren geplant: Abfahrt 07:30, Start 07:00."])
        run(p, v, IN)
        run(p, v, IN + timedelta(minutes=5))
        self.assertEqual(p.kept[1:], ["Vorklimatisieren gestartet um 07:01 (Abfahrt 07:30)."])
        v.plugged = False
        run(p, v, DEP + timedelta(minutes=5))
        run(p, v, DEP + timedelta(minutes=10))
        self.assertEqual(p.kept[2:], ["Vorklimatisieren beendet: Auto abgesteckt oder losgefahren."])
        self.assertEqual(set(p.kinds), {"info"})

    def test_skipped_once_with_the_reason(self):
        p, v = plugwhen(), car()
        v.plugged = False
        for m in (0, 5, 10, 15):
            run(p, v, IN + timedelta(minutes=m))
        self.assertEqual(p.kept, ["Vorklimatisieren übersprungen (Abfahrt 07:30): Auto nicht angesteckt."])
        self.assertEqual(p.kinds, ["warn"])   # user 14.12.2026: a skip with a cause is a warning (orange), no phone message
        self.assertEqual(p.out, [])

    def test_a_normal_skip_stays_info(self):
        p, v = plugwhen({"sensor.outdoor": "5"}), car(**{co.V_PRECLIM_MODE: "cold"})
        run(p, v, IN)
        self.assertEqual(p.kinds, ["info"])

    def test_warm_skip_names_the_temperature(self):
        p, v = plugwhen({"sensor.outdoor": "5"}), car(**{co.V_PRECLIM_MODE: "cold"})
        run(p, v, IN)
        self.assertEqual(p.kept, ["Vorklimatisieren übersprungen (Abfahrt 07:30): zu warm (5 °C, Schwelle 0 °C)."])

    def test_skipped_then_plugged_in_starts(self):
        p, v = plugwhen(), car()
        v.plugged = False
        run(p, v, IN)
        v.plugged = True
        run(p, v, IN + timedelta(minutes=5))
        self.assertEqual(len(p.kept), 2)
        self.assertIn("gestartet", p.kept[1])

    def test_stop_with_the_reason_no_duplicate(self):
        p, v = plugwhen(), car(**{co.V_PRECLIM_STOP_ENTITY: "button.car_stop"})
        run(p, v, IN)
        run(p, v, DEP + timedelta(minutes=16))
        run(p, v, DEP + timedelta(minutes=21))
        self.assertEqual(p.kept[1:], ["Vorklimatisieren gestoppt: Auto nach der Abfahrtszeit noch angesteckt."])
        p, v = plugwhen(), car(**{co.V_PRECLIM_STOP_ENTITY: "button.car_stop"})
        run(p, v, IN)
        v.preclim_on = False
        run(p, v, IN + timedelta(minutes=5))
        self.assertEqual(p.kept[1:], ["Vorklimatisieren gestoppt: ausgeschaltet."])

    def test_switch_on_and_off_once(self):
        p, v = plugwhen(), car()
        v.preclim_on = False
        p.set_preclim(v, True)
        p.set_preclim(v, True)   # already on: no second entry
        self.assertTrue(v.preclim_on)
        p.set_preclim(v, False)
        self.assertFalse(v.preclim_on)
        self.assertEqual(p.kept, ["Vorklimatisieren (experimentell) eingeschaltet.",
                                  "Vorklimatisieren (experimentell) ausgeschaltet."])
        self.assertEqual(p.kinds, ["info", "info"])

    def test_switched_on_again_plans_again(self):
        p, v = plugwhen(), car()
        run(p, v, DEP - timedelta(hours=2))
        p.set_preclim(v, False)
        p.set_preclim(v, True)
        run(p, v, DEP - timedelta(minutes=90))
        self.assertEqual([t for t in p.kept if "geplant" in t], ["Vorklimatisieren geplant: Abfahrt 07:30, Start 07:00."] * 2)

    def test_told_kept_over_a_restart(self):
        store: dict = {}
        p, v = plugwhen(store=store), car()
        p._messages, p._done_sent, p.pause = {}, {}, SimpleNamespace(to_dict=lambda: {})
        p.vehicles = {"sub": v}
        run(p, v, DEP - timedelta(hours=2))
        kept = p._store_data()["preclim_log"]
        p2, v2 = plugwhen(store={k: dict(r) for k, r in store.items()}), car()
        p2._preclim_log = {k: dict(r) for k, r in kept.items()}
        run(p2, v2, DEP - timedelta(minutes=90))
        self.assertEqual(p2.kept, [])


class OrderField1512Tests(unittest.TestCase):
    """Field 15.12.2026: 06:10 started (departure 06:40), 06:40 "planned: tomorrow 07:51", 06:55 "stopped: still plugged in".
    The plan of the next departure comes only once the running one is over (stopped, ended, or its stop window past)."""

    TUE = datetime(2026, 12, 15, tzinfo=TZ)

    @staticmethod
    def plan(wd):
        pre = {1: 6 + 40 / 60, 2: 7 + 51 / 60}.get(wd)
        return SimpleNamespace(departure_early=6.0, departure_hour=7.0, departure_preclim=pre, samples=5, drive_share=1.0)

    def car(self, **cfg):
        p, v = plugwhen(), car(**{co.V_PRECLIM_LEARNED: True, **cfg})
        v.model = SimpleNamespace(plan=self.plan)
        v.departure, v.departure_source = self.TUE.replace(hour=6), "learned"
        return p, v

    def at(self, h, m):
        return self.TUE.replace(hour=h, minute=m)

    def test_the_stop_comes_before_the_next_plan(self):
        p, v = self.car(**{co.V_PRECLIM_STOP_ENTITY: "button.car_stop"})
        for h, m in ((6, 0), (6, 10), (6, 40), (6, 45), (6, 50)):
            run(p, v, self.at(h, m))
        self.assertFalse([t for t in p.kept if "morgen" in t])                    # nothing for tomorrow while it runs
        run(p, v, self.at(6, 55))
        self.assertEqual(p.kept[-2:], ["Vorklimatisieren gestoppt: Auto nach der Abfahrtszeit noch angesteckt.",
                                       "Vorklimatisieren geplant: Abfahrt morgen 07:51, Start morgen 07:21."])

    def test_without_a_stop_action_after_its_window(self):
        p, v = self.car()
        for h, m in ((6, 10), (6, 40), (6, 50), (7, 5)):
            run(p, v, self.at(h, m))
        self.assertFalse([t for t in p.kept if "morgen" in t])
        run(p, v, self.at(7, 10))                                                  # departure + 30 min: the start is over
        self.assertEqual(p.kept[-1], "Vorklimatisieren geplant: Abfahrt morgen 07:51, Start morgen 07:21.")

    def test_unplugged_ends_first_then_the_plan(self):
        p, v = self.car()
        run(p, v, self.at(6, 10))
        run(p, v, self.at(6, 40))
        v.plugged = False
        run(p, v, self.at(6, 45))
        self.assertEqual(p.kept[-2:], ["Vorklimatisieren beendet: Auto abgesteckt oder losgefahren.",
                                       "Vorklimatisieren geplant: Abfahrt morgen 07:51, Start morgen 07:21."])
        self.assertEqual(len(starts(p)), 1)


class AlreadyLeftB2Tests(unittest.TestCase):
    """Review 15.12.2026 B2: pre-climatising aims at the median (07:51, start 07:21). On a day the car leaves early (06:40) the
    run at 07:21 must not write the orange "skipped: car not plugged in" for a departure that is gone."""

    TUE = datetime(2026, 12, 15, tzinfo=TZ)

    def car(self, **cfg):
        p, v = plugwhen({"device_tracker.car": "not_home", "device_tracker.home": "home"}), car(**cfg)
        v.departure = self.TUE.replace(hour=7, minute=51)
        return p, v

    def test_left_at_06_40_no_warning(self):
        for cfg in ({}, {co.V_PRESENCE: "device_tracker.car"}):
            with self.subTest(cfg=cfg):
                p, v = self.car(**cfg)
                v.pulls.add(self.TUE.replace(hour=6, minute=40))
                v.plugged = False
                for m in (21, 26, 31):
                    out = run(p, v, self.TUE.replace(hour=7, minute=m))
                self.assertEqual((out["state"], out["reason"]), ("skipped", "left"))
                self.assertNotIn("warn", p.kinds)
                self.assertEqual([t for t in p.kept if "übersprungen" in t], [])
                self.assertEqual(starts(p), [])

    def test_at_home_not_plugged_stays_orange(self):
        p, v = self.car(**{co.V_PRESENCE: "device_tracker.home"})
        v.pulls.add(self.TUE.replace(hour=6, minute=40))   # moved the car in the morning, stands at home unplugged
        v.plugged = False
        out = run(p, v, self.TUE.replace(hour=7, minute=21))
        self.assertEqual(out["reason"], "not_plugged")
        self.assertEqual(p.kinds, ["warn"])
        p, v = self.car()   # not plugged in since yesterday: as before
        v.pulls.add(datetime(2026, 12, 14, 19, 0, tzinfo=TZ))
        v.plugged = False
        self.assertEqual(run(p, v, self.TUE.replace(hour=7, minute=21))["reason"], "not_plugged")
        self.assertEqual(p.kinds, ["warn"])


class RestartFieldTests(unittest.TestCase):
    """Field 14.12.2026 (restarts 20:10 and 20:16): after every restart two entries "planned" - first for a departure three days
    ahead, then for tomorrow's. Before the first learning nothing is told, planned or started (the departure is not known yet);
    a learned departure more than 36 h ahead is not told yet; the told departure is kept over restarts."""

    MON = datetime(2026, 12, 14, 20, 10, tzinfo=TZ)

    @staticmethod
    def plan(wd):
        return SimpleNamespace(departure_early=6.0, departure_hour=7.0, departure_preclim=6 + 40 / 60, samples=5, drive_share=1.0)

    def boot(self, log=None):
        p, v = plugwhen(), car(**{co.V_PRECLIM_LEARNED: True})
        p._messages, p._done_sent, p.pause = {}, {}, SimpleNamespace(to_dict=lambda: {})
        p.vehicles = {"sub": v}
        p._preclim_log = co.vk.said_from_store(log)
        v.history_at = self.MON                                                    # set when the learning begins (field 2)
        v.learned_once = False                                                     # not learned yet in this start
        v.departure, v.departure_source = datetime(2026, 12, 17, 7, 30, tzinfo=TZ), "calendar"
        return p, v

    def learned(self, v, now):
        v.history_at, v.learned_once = now, True
        v.model = SimpleNamespace(plan=self.plan)
        v.departure, v.departure_source = datetime(2026, 12, 15, 6, 0, tzinfo=TZ), "learned"

    def test_nothing_before_the_learning_then_one_entry(self):
        p, v = self.boot()
        self.assertEqual(run(p, v, self.MON)["state"], "off")
        self.assertEqual(p.kept, [])
        self.learned(v, self.MON)
        run(p, v, self.MON + timedelta(minutes=1))
        self.assertEqual(p.kept, ["Vorklimatisieren geplant: Abfahrt morgen 06:40, Start morgen 06:10."])
        self.assertEqual(starts(p), [])

    def test_two_restarts_still_one_entry(self):
        log, told = None, []
        for k in range(3):
            p, v = self.boot(log)
            now = self.MON + timedelta(minutes=6 * k)
            run(p, v, now)
            self.learned(v, now)
            run(p, v, now + timedelta(minutes=1))
            told += p.kept
            log = __import__("json").loads(__import__("json").dumps(p._store_data()["preclim_log"]))
        self.assertEqual(told, ["Vorklimatisieren geplant: Abfahrt morgen 06:40, Start morgen 06:10."])

    def test_a_learned_departure_three_days_ahead_is_not_told(self):
        p, v = self.boot()
        v.learned_once, v.departure_source = True, "learned"
        v.model = SimpleNamespace(plan=lambda wd: self.plan(wd) if wd == 3 else SimpleNamespace(
            departure_early=None, departure_hour=None, departure_preclim=None, samples=0, drive_share=0.0))
        self.assertEqual(run(p, v, self.MON)["state"], "planned")                 # still planned, only not told yet
        self.assertEqual(p.kept, [])

    def test_a_calendar_trip_soon_runs_before_the_learning(self):
        # safety: a calendar or entity departure in under 2 h is planned and started even before the learning
        for src in ("calendar", "entity"):
            with self.subTest(src=src):
                p, v = self.boot()
                v.departure, v.departure_source = self.MON + timedelta(minutes=90), src
                self.assertEqual(run(p, v, self.MON)["state"], "planned")
                self.assertEqual(len(p.kept), 1)
                self.assertEqual(run(p, v, self.MON + timedelta(minutes=61))["state"], "started")

    def test_b4_exactly_two_hours_waits_for_the_learning(self):
        # review 15.12.2026 B4: the edge of SOON_BEFORE_LEARNING - under 2 h runs before the learning, exactly 2 h waits
        for src in ("calendar", "entity"):
            with self.subTest(src=src):
                p, v = self.boot()
                v.departure, v.departure_source = self.MON + co.vk.SOON_BEFORE_LEARNING, src
                self.assertEqual(run(p, v, self.MON)["state"], "off")
                self.assertEqual(p.kept, [])
                self.assertEqual(run(p, v, self.MON + timedelta(minutes=1))["state"], "planned")
                self.assertEqual(len(p.kept), 1)

    def test_a_calendar_trip_far_ahead_is_not_told_after_the_learning(self):
        p, v = self.boot()
        v.learned_once = True                                                      # learned, but the calendar trip is first
        self.assertEqual(run(p, v, self.MON)["state"], "planned")
        self.assertEqual(p.kept, [])

    def test_the_start_is_not_held_back_after_the_learning(self):
        p, v = self.boot()
        self.learned(v, self.MON)
        self.assertEqual(run(p, v, datetime(2026, 12, 15, 6, 10, tzinfo=TZ))["state"], "started")
        self.assertEqual(starts(p), [("button", "press", {"entity_id": "button.car_preheat"})])

    def test_a_started_one_survives_a_restart_before_the_learning(self):
        store: dict = {}
        p, v = plugwhen(store=store), car()
        run(p, v, IN)
        p2, v2 = plugwhen(store={k: dict(r) for k, r in store.items()}), car()
        v2.learned_once = False
        v2.departure_source = "learned"
        run(p2, v2, IN + timedelta(minutes=2))
        v2.learned_once = True
        self.assertEqual(run(p2, v2, IN + timedelta(minutes=3))["state"], "started")
        self.assertEqual(starts(p2), [])                                           # never a second start


class LearnedTodayBeforeCalendarTests(unittest.TestCase):
    """Field 16.12.2026: Wednesday, learned pre-climatising time 07:44 (start 07:14), a calendar trip tomorrow 07:30. At 07:01
    the departure source was "calendar" and only tomorrow's start was planned: today's learned time was never looked at.
    A learned time on an earlier day than the calendar/entity departure, still to come, counts first; on the same day the
    calendar/entity wins as before."""
    WED = datetime(2026, 12, 16, 7, 1, tzinfo=TZ)
    CAL = datetime(2026, 12, 17, 7, 30, tzinfo=TZ)
    TODAY = datetime(2026, 12, 16, 7, 44, tzinfo=TZ)

    @staticmethod
    def model():
        def plan(wd):
            return SimpleNamespace(departure_early=7.5, departure_hour=7.5, departure_preclim=7 + 44 / 60, samples=5, drive_share=1.0)
        return SimpleNamespace(plan=plan)

    def setup(self, dep=None, src="calendar", learned=True):
        p, v = plugwhen(), car(**{co.V_PRECLIM_LEARNED: learned})
        v.model = self.model()
        v.departure, v.departure_source = dep or self.CAL, src
        return p, v

    def test_learned_today_before_the_calendar_tomorrow(self):
        for src in ("calendar", "entity"):
            with self.subTest(src=src):
                p, v = self.setup(src=src)
                out = run(p, v, self.WED)
                self.assertEqual(out["state"], "planned")
                self.assertEqual(out["departure"], self.TODAY.isoformat())
                self.assertEqual(out["start_at"], datetime(2026, 12, 16, 7, 14, tzinfo=TZ).isoformat())
                self.assertEqual(run(p, v, datetime(2026, 12, 16, 7, 14, tzinfo=TZ))["state"], "started")
                self.assertEqual(len(starts(p)), 1)

    def test_calendar_on_the_same_day_wins(self):
        p, v = self.setup(dep=datetime(2026, 12, 16, 8, 30, tzinfo=TZ))
        out = run(p, v, self.WED)
        self.assertEqual(out["departure"], datetime(2026, 12, 16, 8, 30, tzinfo=TZ).isoformat())
        self.assertEqual(out["start_at"], datetime(2026, 12, 16, 8, 0, tzinfo=TZ).isoformat())

    def test_learned_today_over_then_the_calendar_tomorrow(self):
        p, v = self.setup()
        out = run(p, v, datetime(2026, 12, 16, 7, 50, tzinfo=TZ))
        self.assertEqual(out["state"], "planned")
        self.assertEqual(out["departure"], self.CAL.isoformat())

    def test_learned_departures_not_allowed_the_calendar_stays(self):
        p, v = self.setup(learned=False)
        out = run(p, v, self.WED)
        self.assertEqual(out["departure"], self.CAL.isoformat())
        self.assertEqual(out["state"], "planned")

    def test_after_today_s_start_tomorrow_is_planned_no_second_start(self):
        p, v = self.setup()
        self.assertEqual(run(p, v, datetime(2026, 12, 16, 7, 14, tzinfo=TZ))["state"], "started")
        for minute in (20, 30, 40):   # still today's trip: no second start
            self.assertEqual(run(p, v, datetime(2026, 12, 16, 7, minute, tzinfo=TZ))["state"], "started")
        out = run(p, v, datetime(2026, 12, 16, 7, 50, tzinfo=TZ))   # today's time over: tomorrow's calendar trip
        self.assertEqual(out["state"], "planned")
        self.assertEqual(out["departure"], self.CAL.isoformat())
        run(p, v, datetime(2026, 12, 16, 8, 20, tzinfo=TZ))
        self.assertTrue(any("geplant" in k and "07:30" in k for k in p.kept), p.kept)
        self.assertEqual(len(starts(p)), 1)
        self.assertEqual(run(p, v, datetime(2026, 12, 17, 7, 1, tzinfo=TZ))["state"], "started")
        self.assertEqual(len(starts(p)), 2)
        self.assertEqual(run(p, v, datetime(2026, 12, 17, 7, 10, tzinfo=TZ))["state"], "started")
        self.assertEqual(len(starts(p)), 2)


if __name__ == "__main__":
    unittest.main()
