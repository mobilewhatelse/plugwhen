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
    def __init__(self, fail: set | None = None) -> None:
        self.calls: list[tuple] = []
        self.fail = fail or set()

    async def async_call(self, domain, service, data=None, blocking=False, **kw):
        self.calls.append((domain, service, dict(data or {})))
        if (domain, service) in self.fail:
            raise RuntimeError("the car did not answer")


class States:
    def __init__(self, states: dict) -> None:
        self.states = states

    def get(self, eid):
        s = self.states.get(eid)
        return None if s is None else SimpleNamespace(state=s, attributes={})


def plugwhen(states: dict | None = None, fail: set | None = None, store: dict | None = None) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    base = {"button.car_preheat": "unknown", "switch.car_clima": "off", "climate.car": "off", "sensor.car": "ok",
            "button.car_stop": "unknown", "sensor.outdoor": "-3"}
    base.update(states or {})
    p.hass = SimpleNamespace(config=SimpleNamespace(language="de"), services=Services(fail), states=States(base))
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
    p._remember_message = lambda v, message, kind="info": p.kept.append(message)
    return p


def car(**cfg) -> co.Vehicle:
    base = {co.V_NOTIFY: "notify.phone", co.V_PRECLIM_ENTITY: "button.car_preheat"}
    base.update(cfg)
    v = co.Vehicle("sub", "Auto", base)
    v.departure, v.departure_source, v.plugged = DEP, "entity", True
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

    def test_learned_allowed_by_option(self):
        p, v = plugwhen(), car(**{co.V_PRECLIM_LEARNED: True})
        v.departure_source = "learned"
        self.assertEqual(run(p, v, IN)["state"], "started")


class FailureTests(unittest.TestCase):
    def test_failing_action_one_message_no_retry(self):
        p, v = plugwhen(fail={("button", "press")}), car()
        self.assertEqual(run(p, v, IN)["state"], "failed")
        run(p, v, IN + timedelta(minutes=5))
        self.assertEqual(len(starts(p)), 1)
        self.assertEqual(len(p.out), 1)

    def test_missing_entity_one_message(self):
        p, v = plugwhen(), car(**{co.V_PRECLIM_ENTITY: "button.gone"})
        self.assertEqual(run(p, v, IN)["state"], "failed")
        run(p, v, IN + timedelta(minutes=5))
        self.assertEqual(starts(p), [])
        self.assertEqual(len(p.out), 1)

    def test_unavailable_entity(self):
        p, v = plugwhen({"button.car_preheat": "unavailable"}), car()
        self.assertEqual(run(p, v, IN)["state"], "failed")
        self.assertEqual(starts(p), [])

    def test_crash_inside_never_stops_the_run(self):
        p, v = plugwhen(), car()
        p.hass.states = None   # anything broken
        asyncio.run(p._preclim_step(v, IN))   # no exception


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


if __name__ == "__main__":
    unittest.main()
