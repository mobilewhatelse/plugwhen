"""Coordinator (0.11.0): pause for some hours, its link with the guard's pause, evcc during a pause, "Charge now" and "Charge done".

Cases of KONZEPT_PAUSE_KOPPLUNG section 8 on Plugwhen's side: 1 (restart), 4 (nothing switched, given back, mode stays, messages
rest, afterwards as before), 5 (messages only for an entry here), 8 (partner found in the entity registry, followed on a change
and in the cycle, never a service at the partner, listener removed), 10 and 11 (evcc: given back, set again, nothing foreign
touched; without evcc no access), 13 (boost), 14 (charge done). Runs in the Home Assistant image, found by
tests/install/run_coordinator_tests.py.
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
from homeassistant.util import dt as dt_util  # noqa: E402

from custom_components.plugwhen import coordinator as co, ladeprotokoll as lp  # noqa: E402
from custom_components.plugwhen.messages import boost_text, done_text, interrupted_text  # noqa: E402
from custom_components.plugwhen.need import Need  # noqa: E402
from custom_components.plugwhen.pause import Pause  # noqa: E402

TZ = timezone(timedelta(hours=1))
T0 = datetime(2027, 1, 4, 20, 0, tzinfo=TZ)
MODE = "select.wb_mode"
CAPS_MODE = {"variant": "mode", "mode": MODE, "mode_grid": "Default", "mode_sun": "Eco"}
PARTNER = "select.waechter_pause"
MADE: list = []   # every Plugwhen of a test: its background tasks not run by the test are closed afterwards


def run(coro):
    return asyncio.run(coro)


class FakeServices:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def async_call(self, domain, name, data, blocking=False):
        self.calls.append((domain, name, data))


class FakeEvcc:
    """evcc's answers: one plan per car, the loadpoint modes; every call is noted."""

    calls: list[tuple] = []
    plans: dict[str, dict] = {}

    def __init__(self, session, url, password) -> None:
        pass

    async def set_plan(self, key, soc, when):
        FakeEvcc.calls.append(("set_plan", key, soc))
        FakeEvcc.plans[key] = {"soc": soc, "time": when.isoformat()}

    async def delete_plan(self, key):
        FakeEvcc.calls.append(("delete_plan", key))
        FakeEvcc.plans.pop(key, None)

    async def set_loadpoint_mode(self, number, mode):
        FakeEvcc.calls.append(("mode", number, mode))

    async def state(self):
        return {"loadpoints": [{"vehicleName": "auto", "mode": "pv"}]}


def plugwhen(states: dict[str, str] | None = None, caps: dict | None = None, attrs: dict | None = None,
             partner: bool = False) -> co.Plugwhen:
    """A Plugwhen without Home Assistant around it; `partner` = the guard is installed (its pause select is PARTNER)."""
    p = co.Plugwhen.__new__(co.Plugwhen)
    MADE.append(p)
    states = {} if states is None else states
    attrs = {} if attrs is None else attrs
    p.states, p.attrs = states, attrs
    services = FakeServices()
    entries = [SimpleNamespace(entry_id="w1", disabled_by=None)] if partner else []
    p.hass = SimpleNamespace(
        config=SimpleNamespace(language="de"), services=services,
        config_entries=SimpleNamespace(async_entries=lambda d: entries if d == co.PARTNER_DOMAIN else []),
        states=SimpleNamespace(get=lambda e: SimpleNamespace(state=states[e], attributes=attrs.get(e, {})) if e in states else None))
    p.tasks = []
    p.entry = SimpleNamespace(async_create_background_task=lambda hass, coro, name: p.tasks.append(coro))
    p._sent, p._direct, p._messages, p._done_sent, p._written = {}, {}, {}, {}, {}
    p._evcc_data = lambda: {}
    p.saved = 0

    def save(*_a, **_k):
        p.saved += 1
    p._store = p._evcc_store = SimpleNamespace(async_delay_save=save)
    p.diag: list[str] = []
    p._diag_action = lambda v, now, text: p.diag.append(text)
    p.efficiency_of = lambda v: 0.9
    p.wallbox_control = lambda v: caps or CAPS_MODE
    p.evcc_connection = lambda: None
    p.evcc_state = None
    p.evcc_session = lambda: None
    p.signal = "plugwhen_test"
    p.vehicles = {}
    p.pause, p.pause_coupled, p._partner_id, p._unsub_partner = Pause(), True, None, None
    p.written: list[tuple[str, object]] = []
    p._acting = p._act_again = False

    async def no_warnings(v, now):   # the warnings have their own tests (coord_notice_test, coord_messages_test)
        return None
    p._maybe_send = no_warnings

    async def set_entity(eid, value):
        p.written.append((eid, value))
        if value is not None:
            states[eid] = str(value)
    p._set_entity = set_entity
    return p


def window(start, end) -> dict:
    """A planned window that takes energy from the grid."""
    return {"start": start, "end": end, "energy_kwh": 8.0, "available_kwh": 0.0}


def car(p, mode: str = "direct", soc: float = 40.0, notify: str = "notify.handy") -> co.Vehicle:
    v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: 60, co.V_CHARGE_MAX: 11, co.V_NOTIFY: notify, co.V_DAILY_CAP: 80})
    v.mode, v.soc, v.plugged = mode, soc, True
    v.need = Need(km=50, kwh=10, target_soc=60.0, charge_kwh=8.0, reachable=True, source="learned")
    p.vehicles[v.sub_id] = v
    return v


class Patched(unittest.TestCase):
    """Replaces what reaches Home Assistant: the dispatcher, the state listener, the registry, evcc."""

    def setUp(self):
        self._saved = (co.async_dispatcher_send, co.async_track_state_change_event, co.EvccClient,
                       er.async_get, er.async_entries_for_config_entry, co.dt_util.now, co.async_call_later)
        co.async_dispatcher_send = lambda hass, signal: None
        co.async_call_later = lambda hass, delay, job: (lambda: None)   # the run at the quarter-hour border (L3: mode too)
        self.listeners: list = []

        def track(hass, ids, cb):
            self.listeners.append((list(ids), cb))
            return lambda: self.listeners.remove((list(ids), cb)) if (list(ids), cb) in self.listeners else None
        co.async_track_state_change_event = track
        co.EvccClient = FakeEvcc
        FakeEvcc.calls, FakeEvcc.plans = [], {}
        er.async_get = lambda hass: None
        er.async_entries_for_config_entry = lambda reg, entry_id: [
            SimpleNamespace(domain="select", unique_id="w1_mode", entity_id="select.waechter_mode"),
            SimpleNamespace(domain="sensor", unique_id="w1_pause", entity_id="sensor.not_this_one"),
            SimpleNamespace(domain="select", unique_id="w1_pause", entity_id=PARTNER)] if entry_id == "w1" else []
        self.now = T0
        co.dt_util.now = lambda: self.now
        self._tz = dt_util.get_default_time_zone()
        dt_util.set_default_time_zone(TZ)

    def tearDown(self):
        (co.async_dispatcher_send, co.async_track_state_change_event, co.EvccClient,
         er.async_get, er.async_entries_for_config_entry, co.dt_util.now, co.async_call_later) = self._saved
        dt_util.set_default_time_zone(self._tz)
        for p in MADE:
            for coro in p.tasks:
                coro.close()
        MADE.clear()


def drain(p) -> None:
    """Run the background tasks the coordinator started (acting after a setting)."""
    while p.tasks:
        run(p.tasks.pop(0))


def phone(p) -> list[dict]:
    return [d for dom, _n, d in p.hass.services.calls if dom == "notify"]


class PauseTests(Patched):
    def test_pause_gives_back_what_plugwhen_set_and_keeps_the_mode(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        v.charge_plan = {"windows": [window(T0 - timedelta(hours=1), T0 + timedelta(hours=5))]}
        run(p._direct_step(v, T0))
        self.assertEqual(p.states[MODE], "Default")   # in a planned window: the grid mode
        run(p.async_set_pause("2h"))
        drain(p)
        self.assertEqual(p.states[MODE], "Eco")       # given back
        self.assertEqual(v.mode, "direct")             # the mode stays
        self.assertTrue(p.pause.active(T0 + timedelta(minutes=5)))
        self.assertEqual(p.pause.source, "hand")
        n = len(p.written)
        run(p._act_once(T0 + timedelta(minutes=30)))
        self.assertEqual(len(p.written), n)            # nothing switched during the pause
        self.assertGreater(p.saved, 0)

    def test_a_value_the_user_set_is_not_touched(self):
        p = plugwhen({MODE: "Sport"})                  # the user's own value, never set by Plugwhen
        car(p)
        run(p.async_set_pause("1h"))
        drain(p)
        self.assertEqual(p.written, [])
        self.assertEqual(p.states[MODE], "Sport")

    def test_after_the_end_as_before_and_announced_once(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        v.charge_plan = {"windows": [window(T0, T0 + timedelta(hours=9))]}
        run(p.async_set_pause("1h"))
        drain(p)
        self.assertEqual(len(phone(p)), 1)
        self.assertIn("Pause bis 21:00", phone(p)[0]["message"])
        run(p._act_once(T0 + timedelta(hours=1, minutes=1)))
        self.assertEqual(p.states[MODE], "Default")    # switched again as planned
        self.assertEqual(len(phone(p)), 2)
        self.assertIn("Pause vorbei", phone(p)[1]["message"])
        run(p._act_once(T0 + timedelta(hours=1, minutes=6)))
        self.assertEqual(len(phone(p)), 2)             # only once

    def test_end_by_hand_is_announced_and_nothing_without_a_running_pause(self):
        p = plugwhen({MODE: "Eco"})
        car(p)
        run(p.async_set_pause("off"))
        self.assertEqual(phone(p), [])
        run(p.async_set_pause("4h"))
        run(p.async_set_pause("off"))
        drain(p)
        self.assertIn("Pause beendet", phone(p)[-1]["message"])
        self.assertFalse(p.pause.active(T0))

    def test_every_pause_message_is_in_the_log_of_latest_messages(self):
        # field find 01.12.2026: all messages belong in "Latest messages" - the pause start and end too, with or without a phone
        # service or warnings, also when the pause is taken over from the guard (then without a message on the phone)
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        v.notice_enabled = False
        run(p.async_set_pause("1h"))
        drain(p)
        run(p.async_set_pause("off"))
        drain(p)
        texts = [m["text"] for m in p.recent_messages(v)]
        self.assertTrue(any("Pause bis" in x for x in texts), texts)
        self.assertTrue(any("Pause beendet" in x for x in texts), texts)
        logbook = [d for dom, n, d in p.hass.services.calls if (dom, n) == ("logbook", "log")]   # also into the HA logbook ("Protokoll")
        self.assertTrue(any("Pause bis" in d["message"] for d in logbook), logbook)
        self.assertTrue(any("Pause beendet" in d["message"] for d in logbook), logbook)
        self.assertTrue(all(d["name"].startswith("Plugwhen") and d["domain"] == "plugwhen" for d in logbook), logbook)

    def test_messages_only_with_warnings_on_and_a_service(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        v.notice_enabled = False
        run(p.async_set_pause("1h"))
        drain(p)
        self.assertEqual(phone(p), [])

    def test_reminders_and_safety_rest(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        called = []

        async def nope(*a):
            called.append(a)
        p._maybe_send = p._safety_step = p._safety_tell = nope
        p.pause.start(T0, "2h")
        run(p._act_once(T0 + timedelta(minutes=1)))
        self.assertEqual(called, [])
        p.pause.cancel(T0 + timedelta(minutes=2))
        run(p._act_once(T0 + timedelta(minutes=3)))
        self.assertEqual(len(called), 3)
        self.assertEqual(v.mode, "direct")

    def test_a_pause_over_the_latest_start_is_told(self):
        # review 01.12.2026, fund 4: the pause gives next trip back and the safety check rests. Departure 05:00, 20 kWh at 11 kW:
        # the latest start 03:11 lies in the pause until 04:00 - told once, also for a pause taken over from the guard
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        v.departure = T0 + timedelta(hours=9)
        v.need_must = Need(km=100, kwh=18, target_soc=70.0, charge_kwh=20.0, reachable=True, source="learned")
        run(p.async_set_pause("8h"))
        drain(p)
        warn = [d for d in phone(p) if "20,0 kWh" in d["message"]]
        self.assertEqual(len(warn), 1)
        self.assertIn("05:00", warn[0]["message"])
        self.assertTrue(any(dom == "persistent_notification" for dom, _n, _d in p.hass.services.calls))
        run(p._act_once(T0 + timedelta(minutes=30)))
        self.assertEqual(len([d for d in phone(p) if "20,0 kWh" in d["message"]]), 1)   # once per pause

    def test_a_lower_current_on_the_wallbox_counts_for_the_pause_warning(self):
        # review 05.12.2026, A5: 6 A set on the wallbox by hand (4.14 kW): 20 kWh take about 4.8 h, the latest start lies in a pause
        # of 4 h. Counted with the car's 11 kW (before) it was 07:11 after the pause began and nothing was told
        amps = "number.wb_ladestrom"
        caps = {**CAPS_MODE, "current": amps, "current_kind": "number", "current_min": 6, "current_max": 16,
                "current_source": "device", "current_ambiguous": False}
        p = plugwhen({MODE: "Eco", amps: "6"}, caps)
        p._meter_ids = lambda v, now=None: {}
        v = car(p)
        v.departure = T0 + timedelta(hours=9)
        v.need_must = Need(km=100, kwh=18, target_soc=70.0, charge_kwh=20.0, reachable=True, source="learned")
        run(p.async_set_pause("4h"))
        drain(p)
        self.assertEqual(len([d for d in phone(p) if "20,0 kWh" in d["message"]]), 1)
        # review 05.12.2026, N3: in "Latest messages" a warning (orange), not a pause entry
        self.assertEqual([m["k"] for m in p._messages["sub"] if "20,0 kWh" in m["text"]], ["warn"])

    def test_the_pause_warning_is_kept_as_a_warning_also_without_a_phone(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p, notify="")
        v.departure = T0 + timedelta(hours=9)
        v.need_must = Need(km=100, kwh=18, target_soc=70.0, charge_kwh=20.0, reachable=True, source="learned")
        run(p.async_set_pause("8h"))
        drain(p)
        self.assertEqual([m["k"] for m in p._messages["sub"] if "20,0 kWh" in m["text"]], ["warn"])

    def test_a_short_pause_is_not_told(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        v.departure = T0 + timedelta(hours=9)
        v.need_must = Need(km=100, kwh=18, target_soc=70.0, charge_kwh=20.0, reachable=True, source="learned")
        run(p.async_set_pause("2h"))
        drain(p)
        self.assertEqual([d for d in phone(p) if "kWh" in d["message"]], [])

    def test_restart_in_the_middle_goes_on(self):
        p = plugwhen({MODE: "Eco"})
        car(p)
        run(p.async_set_pause("4h"))
        data = p._store_data()
        q = plugwhen({MODE: "Eco"})
        car(q)
        q.pause = Pause.from_dict(data["pause"])
        self.assertTrue(run(q._pause_step(T0 + timedelta(hours=3))))
        self.assertFalse(run(q._pause_step(T0 + timedelta(hours=4, minutes=1))))

    def test_learn_mode_never_switches_also_after_a_pause(self):
        p = plugwhen({MODE: "Eco"})
        car(p, mode="learn")
        p.pause.start(T0, "1h")
        run(p._act_once(T0 + timedelta(minutes=1)))
        run(p._act_once(T0 + timedelta(hours=2)))
        self.assertEqual(p.written, [])


class CouplingTests(Patched):
    def partner_state(self, p, until, set_at, source="hand"):
        p.states[PARTNER] = "1h" if until else "off"
        p.attrs[PARTNER] = {"pause_until": until.isoformat() if until else None,
                            "pause_set_at": set_at.isoformat() if set_at else None, "pause_source": source}

    def test_found_in_the_registry_and_followed_in_the_cycle(self):
        p = plugwhen({MODE: "Eco"}, partner=True)
        car(p)
        self.partner_state(p, T0 + timedelta(hours=1), T0)
        self.assertEqual(p._partner_entity(), PARTNER)
        self.assertTrue(run(p._pause_step(T0 + timedelta(minutes=1))))
        self.assertEqual(p.pause.state(), (T0 + timedelta(hours=1), T0, "partner"))
        self.assertEqual(p.pause.option, "1h")
        self.assertEqual(self.listeners[0][0], [PARTNER])   # watched
        self.assertEqual(phone(p), [])                       # the following side does not announce
        self.assertTrue(p.pause_partner())

    def test_followed_on_a_change_of_the_partner(self):
        p = plugwhen({MODE: "Eco"}, partner=True)
        car(p)
        run(p._pause_step(T0))                     # watches the partner
        self.partner_state(p, T0 + timedelta(hours=2), T0 + timedelta(minutes=1))
        self.listeners[0][1](None)                 # the partner's select changed
        drain(p)
        self.assertTrue(p.pause.active(T0 + timedelta(minutes=2)))

    def test_same_set_at_changes_nothing(self):
        p = plugwhen({MODE: "Eco"}, partner=True)
        car(p)
        p.pause.start(T0, "2h")
        before = p.pause.to_dict()
        self.partner_state(p, T0 + timedelta(hours=2), T0, "partner")   # the guard followed us
        self.assertFalse(run(p._follow_partner(T0 + timedelta(minutes=1))))
        self.assertEqual(p.pause.to_dict(), before)

    def test_ending_is_followed_and_not_announced(self):
        p = plugwhen({MODE: "Eco"}, partner=True)
        car(p)
        p.pause.start(T0, "4h")
        self.partner_state(p, None, T0 + timedelta(minutes=30))
        self.assertFalse(run(p._pause_step(T0 + timedelta(minutes=31))))
        self.assertEqual(p.pause.source, "partner")
        self.assertEqual(phone(p), [])

    def test_expiry_of_a_followed_pause_only_in_the_log(self):
        p = plugwhen({MODE: "Eco"}, partner=True)
        car(p)
        self.partner_state(p, T0 + timedelta(hours=1), T0)
        run(p._pause_step(T0))
        self.partner_state(p, None, T0)            # the guard ended at its time too (set_at unchanged)
        self.assertFalse(run(p._pause_step(T0 + timedelta(hours=1, minutes=1))))
        self.assertEqual(phone(p), [])

    def test_without_partner_or_with_the_link_off_nothing(self):
        p = plugwhen({MODE: "Eco"})
        car(p)
        self.partner_state(p, T0 + timedelta(hours=1), T0)
        self.assertFalse(run(p._pause_step(T0)))
        self.assertEqual(self.listeners, [])
        q = plugwhen({MODE: "Eco"}, partner=True)
        car(q)
        self.partner_state(q, T0 + timedelta(hours=1), T0)
        run(q.async_set_coupled(False))
        self.assertFalse(run(q._pause_step(T0)))
        self.assertEqual(self.listeners, [])
        self.assertFalse(q.pause_partner())

    def test_link_on_again_the_newer_wins(self):
        p = plugwhen({MODE: "Eco"}, partner=True)
        car(p)
        p.pause_coupled = False
        self.partner_state(p, T0 + timedelta(hours=1), T0)
        run(p.async_set_coupled(True))
        self.assertTrue(p.pause.active(T0 + timedelta(minutes=1)))

    def test_never_a_service_at_the_partner(self):
        p = plugwhen({MODE: "Eco"}, partner=True)
        car(p)
        self.partner_state(p, T0 + timedelta(hours=1), T0)
        run(p._act_once(T0))
        run(p.async_set_pause("off"))
        drain(p)
        self.assertFalse([c for c in p.hass.services.calls if c[0] in ("select", "viertelstunden_waechter")])

    def test_listener_removed_when_unloaded(self):
        p = plugwhen({MODE: "Eco"}, partner=True)
        car(p)
        run(p._pause_step(T0))
        self.assertEqual(len(self.listeners), 1)
        p._unsub = p._unsub_states = p._pending = p._unsub_meter = None
        p._watches, p._diag_lines, p._evcc_session = {}, co.fb.Lines(), None
        run(p.async_stop())
        self.assertEqual(self.listeners, [])
        self.assertIsNone(p._partner_id)

    def test_unload_saves_the_stores_at_once(self):
        # a reload right after a write must not lose the pause or the plan Plugwhen wrote into evcc (found by itest_evcc)
        p = plugwhen({MODE: "Eco"})
        car(p)
        saved = []

        async def save(data):
            saved.append(data)
        p._store = SimpleNamespace(async_delay_save=lambda *a: None, async_save=save)
        p._evcc_store = SimpleNamespace(async_delay_save=lambda *a: None, async_save=save)
        p._proto_store = None
        p._written = {"auto": {"soc": 80, "time": T0.isoformat()}}
        p._routes = p._direct = p._geo = p._usage = p._fleet = {}
        p._evcc_data = co.Plugwhen._evcc_data.__get__(p)   # the real one (the fake returns {})
        p.pause.start(T0, "1h")
        p._unsub = p._unsub_states = p._pending = p._unsub_meter = None
        p._watches, p._diag_lines, p._evcc_session = {}, co.fb.Lines(), None
        run(p.async_stop())
        self.assertEqual([d["pause"]["option"] for d in saved if "pause" in d], ["1h"])
        self.assertEqual([d["written"] for d in saved if "written" in d], [p._written])

    def test_broken_partner_attributes_change_nothing(self):
        p = plugwhen({MODE: "Eco"}, partner=True)
        car(p)
        p.states[PARTNER], p.attrs[PARTNER] = "1h", {"pause_until": "x", "pause_set_at": "y"}
        self.assertFalse(run(p._pause_step(T0)))
        p.states[PARTNER] = "unavailable"
        self.assertFalse(run(p._pause_step(T0)))


class EvccTests(Patched):
    def evcc_car(self, p):
        v = car(p, mode="evcc")
        v.cfg[co.V_EVCC_VEHICLE] = "auto"
        p.evcc_connection = lambda: ("http://evcc", None, "own")
        p.evcc_state = {"loadpoints": [{"vehicleName": "auto", "mode": "pv"}]}
        when = (T0 + timedelta(hours=10)).isoformat()

        def plan_for(_v, _now):
            current = FakeEvcc.plans.get("auto")
            return {"would_write": {"soc": 80, "time": when}, "current": current}
        p.evcc_plan_for = plan_for
        return v

    def test_plan_given_back_during_the_pause_and_written_again_after(self):
        p = plugwhen({MODE: "Eco"}, caps={"variant": None})
        v = self.evcc_car(p)
        run(p._write_evcc(v, T0))
        self.assertEqual(FakeEvcc.calls, [("set_plan", "auto", 80)])
        p.pause.start(T0, "1h")
        run(p._act_once(T0 + timedelta(minutes=1)))
        self.assertIn(("delete_plan", "auto"), FakeEvcc.calls)     # Plugwhen's own plan is removed
        self.assertEqual(v.evcc_write["reason"], "pause")
        n = len(FakeEvcc.calls)
        run(p._act_once(T0 + timedelta(minutes=6)))
        self.assertEqual(len(FakeEvcc.calls), n)                    # nothing more during the pause
        run(p._act_once(T0 + timedelta(hours=1, minutes=1)))
        self.assertEqual(FakeEvcc.calls[-1], ("set_plan", "auto", 80))   # written again as before

    def test_a_plan_of_the_user_stays(self):
        p = plugwhen({MODE: "Eco"}, caps={"variant": None})
        v = self.evcc_car(p)
        FakeEvcc.plans["auto"] = {"soc": 50, "time": (T0 + timedelta(hours=3)).isoformat()}   # set in evcc by hand
        p.pause.start(T0, "1h")
        run(p._act_once(T0 + timedelta(minutes=1)))
        self.assertEqual(FakeEvcc.calls, [])
        self.assertEqual(v.mode, "evcc")

    def test_loadpoint_mode_of_charge_now_given_back_and_no_now_during_the_pause(self):
        p = plugwhen({MODE: "Eco"}, caps={"variant": None})
        v = self.evcc_car(p)
        p.evcc_plan_for = lambda _v, _n: {}
        v.boost = T0
        run(p._direct_step(v, T0))
        self.assertIn(("mode", 1, "now"), FakeEvcc.calls)
        p.pause.start(T0, "1h")
        run(p._act_once(T0 + timedelta(minutes=1)))
        self.assertEqual(FakeEvcc.calls[-1], ("mode", 1, "pv"))   # back to evcc's own mode
        self.assertIsNone(v.boost)                                  # the pause ended the boost
        n = len(FakeEvcc.calls)
        run(p._act_once(T0 + timedelta(minutes=6)))
        self.assertEqual(len(FakeEvcc.calls), n)

    def test_a_loadpoint_mode_of_the_user_stays(self):
        p = plugwhen({MODE: "Eco"}, caps={"variant": None})
        v = self.evcc_car(p)
        p.evcc_plan_for = lambda _v, _n: {}
        p.evcc_state = {"loadpoints": [{"vehicleName": "auto", "mode": "minpv"}]}
        p.pause.start(T0, "1h")
        run(p._act_once(T0 + timedelta(minutes=1)))
        self.assertEqual(FakeEvcc.calls, [])
        self.assertEqual(v.mode, "evcc")

    def test_without_evcc_no_access_at_all(self):
        p = plugwhen({MODE: "Eco"})
        car(p)
        touched = []
        p.evcc_plan_for = lambda *a: touched.append(a)
        p.evcc_session = lambda: touched.append("session")
        p.pause.start(T0, "1h")
        run(p._act_once(T0 + timedelta(minutes=1)))
        run(p._act_once(T0 + timedelta(hours=2)))
        self.assertEqual((FakeEvcc.calls, touched), ([], []))
        self.assertFalse([d for d in p.diag if "evcc" in d.lower()])


class BoostTests(Patched):
    def test_only_direct_and_evcc(self):
        for mode, want in (("learn", "learn"), ("off", "off")):
            p = plugwhen({MODE: "Eco"})
            v = car(p, mode=mode)
            self.assertEqual(run(p.async_boost(v)), want)
            self.assertIsNone(v.boost)
            run(p._act_once(T0))
            self.assertEqual(p.written, [])
        self.assertIn("Im Modus Lernen schaltet Plugwhen nicht", boost_text("de", "learn", "Auto"))

    def test_charges_now_until_the_target_then_back_to_the_plan(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p, soc=40.0)
        v.charge_plan = {"windows": []}
        self.assertEqual(run(p.async_boost(v)), "started")
        self.assertEqual(run(p.async_boost(v)), "running")   # pressed twice: nothing changes
        started = v.boost
        drain(p)
        self.assertEqual(p.states[MODE], "Default")             # full power
        self.assertEqual(v.boost, started)
        self.assertEqual(p.boost_target(v), 80.0)               # at least the everyday limit
        v.soc = 79.5
        run(p._act_once(T0 + timedelta(hours=2)))
        self.assertIsNone(v.boost)
        self.assertEqual(p.states[MODE], "Eco")                 # back to the plan
        self.assertGreater(p.saved, 0)

    def test_ends_when_unplugged(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        run(p.async_boost(v))
        v.plugged = False
        p._boost_step(v, T0)
        self.assertIsNone(v.boost)

    def test_a_pause_blocks_the_button(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        p.pause.start(T0 - timedelta(minutes=1), "1h")
        self.assertEqual(run(p.async_boost(v)), "pause")
        self.assertIsNone(v.boost)
        self.assertIn("Pause läuft", boost_text("de", "pause", "Auto"))

    def test_kept_over_a_restart(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        run(p.async_boost(v))
        self.assertEqual(p._store_data()["boost"], {"sub": T0.isoformat()})

    def test_full_already(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p, soc=85.0)
        self.assertEqual(run(p.async_boost(v)), "full")


class DoneTests(Patched):
    ROW = {"s": T0.isoformat(), "e": (T0 + timedelta(hours=2)).isoformat(), "kwh": 18.4, "sun_pct": 62}

    def test_once_per_charge(self):
        p = plugwhen()
        v = car(p)
        v.notify_done = True
        v.done_pending = [(dict(self.ROW), 85.0)]
        run(p._send_done(v, T0))
        v.done_pending = [(dict(self.ROW), 85.0)]
        run(p._send_done(v, T0))
        msgs = phone(p)
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["message"], "Ladung fertig: 18,4 kWh, 62 % Sonne, Auto-Akku 85 %")
        self.assertEqual(p._store_data()["done"], {"sub": [f"done:{T0.isoformat()}"]})
        self.assertEqual(p._sent, {})   # apart from the warnings

    def test_switch_off_or_no_service_nothing(self):
        p = plugwhen()
        v = car(p)
        v.done_pending = [(dict(self.ROW), 85.0)]
        run(p._send_done(v, T0))
        w = car(plugwhen(), notify="")
        w.notify_done, w.done_pending = True, [(dict(self.ROW), 85.0)]
        run(p._send_done(w, T0))
        self.assertEqual(phone(p), [])

    def test_broken_row_never_raises(self):
        p = plugwhen()
        v = car(p)
        v.notify_done = True
        v.done_pending = [({"s": "x", "kwh": "?"}, None), ("text", None)]
        run(p._send_done(v, T0))
        self.assertEqual(phone(p), [])

    def test_a_finished_charge_from_the_log_is_told_and_a_small_one_is_not(self):
        p = plugwhen()
        v = car(p)
        v.notify_done = True
        log = lp.ChargeLog()
        log.step(T0, True, 11.0, 0.0, 11.0, 100.0)
        log.step(T0 + timedelta(hours=1), True, 11.0, 0.0, 11.0, 111.0)
        row = log.step(T0 + timedelta(hours=2), False, 0.0, 0.0, 0.0, 111.0)
        self.assertIsNotNone(row)
        small = lp.ChargeLog()
        small.step(T0, True, 11.0, None, None, 100.0)
        self.assertIsNone(small.step(T0 + timedelta(hours=1), False, 0.0, None, None, 100.05))
        v.done_pending = [(row, None)]
        run(p._send_done(v, T0 + timedelta(hours=2)))
        self.assertTrue(phone(p)[0]["message"].startswith("Ladung fertig: 11,0 kWh"))

    def test_pause_lets_the_message_rest(self):
        p = plugwhen({MODE: "Eco"})
        v = car(p)
        v.notify_done, v.done_pending = True, [(dict(self.ROW), 85.0)]
        p.pause.start(T0, "1h")
        run(p._act_once(T0 + timedelta(minutes=1)))
        self.assertEqual(phone(p), [])
        self.assertEqual(v.done_pending, [])

    def end_car(self, p, *, plugged=False, need=12.6, must=12.6, dep=None, passed=None):
        v = car(p, soc=71.0)
        v.notify_done, v.plugged = True, plugged
        v.need = Need(km=182, kwh=40, target_soc=89.9, charge_kwh=need, reachable=True, source="learned")
        v.need_must = Need(km=41, kwh=9, target_soc=89.9, charge_kwh=must, reachable=True, source="learned")
        v.departure, v.departure_passed = dep, passed
        return v

    def test_field_15_12_unplugged_after_the_departure_is_ended_info(self):
        # field 15.12.2026: departure (early) 07:00, charged 07:01-07:12, unplugged 07:12 at 71 % with the target 89.9 %
        p = plugwhen()
        now = datetime(2026, 12, 15, 7, 12, tzinfo=TZ)
        v = self.end_car(p, dep=datetime(2026, 12, 16, 7, 0, tzinfo=TZ), passed=datetime(2026, 12, 15, 7, 0, tzinfo=TZ))
        end = p._charge_end(v, now)
        self.assertEqual(end["end"], "ended")
        v.done_pending = [(dict(self.ROW, kwh=1.7, sun_pct=None), 71.0, end)]
        run(p._send_done(v, now))
        self.assertEqual(phone(p)[0]["message"], "Ladung beendet (abgesteckt): 1,7 kWh, Auto-Akku 71 %")
        self.assertEqual(p._messages["sub"][0]["k"], "info")   # not the green tick, not orange

    def test_unplugged_long_before_the_departure_is_a_warning(self):
        p = plugwhen()
        now = datetime(2026, 12, 15, 22, 0, tzinfo=TZ)
        v = self.end_car(p, dep=datetime(2026, 12, 16, 7, 0, tzinfo=TZ), passed=datetime(2026, 12, 15, 7, 0, tzinfo=TZ))
        end = p._charge_end(v, now)
        self.assertEqual(end["end"], "interrupted")
        v.done_pending = [(dict(self.ROW, kwh=3.0, sun_pct=None), 71.0, end)]
        run(p._send_done(v, now))
        self.assertEqual(phone(p), [])                           # no phone message
        self.assertEqual(p._messages["sub"][0]["text"], "Laden unterbrochen: Auto abgesteckt, 71 % statt Ziel 90 %.")
        self.assertEqual(p._messages["sub"][0]["k"], "warn")     # orange

    def test_interrupted_but_enough_for_the_next_departure_is_a_notice(self):
        p = plugwhen()
        now = datetime(2026, 12, 15, 22, 0, tzinfo=TZ)
        v = self.end_car(p, must=0.0, dep=datetime(2026, 12, 16, 7, 0, tzinfo=TZ))
        end = p._charge_end(v, now)
        self.assertEqual(end["end"], "interrupted_ok")
        v.done_pending = [(dict(self.ROW), 71.0, end)]
        run(p._send_done(v, now))
        self.assertEqual(p._messages["sub"][0]["text"],
                         "Laden unterbrochen: Auto abgesteckt, 71 % statt Ziel 90 %. Für die nächste Abfahrt reicht es.")
        self.assertEqual(p._messages["sub"][0]["k"], "info")

    def test_unplugged_shortly_before_the_departure_is_ended(self):
        p = plugwhen()
        now = datetime(2026, 12, 16, 6, 40, tzinfo=TZ)               # 20 minutes before 07:00: leaving
        v = self.end_car(p, dep=datetime(2026, 12, 16, 7, 0, tzinfo=TZ))
        self.assertEqual(p._charge_end(v, now)["end"], "ended")

    def test_target_reached_or_still_plugged_is_done(self):
        p = plugwhen()
        now = datetime(2026, 12, 15, 22, 0, tzinfo=TZ)
        dep = datetime(2026, 12, 16, 7, 0, tzinfo=TZ)
        self.assertEqual(p._charge_end(self.end_car(p, need=0.2, dep=dep), now)["end"], "done")
        self.assertEqual(p._charge_end(self.end_car(p, plugged=True, dep=dep), now)["end"], "done")
        v = self.end_car(p, dep=dep)
        v.need = None                                               # nothing known: as before
        self.assertEqual(p._charge_end(v, now)["end"], "done")

    def test_texts(self):
        self.assertEqual(done_text("de", "A", {"kwh": 5})[1], "Ladung fertig: 5,0 kWh")
        self.assertEqual(done_text("de", "A", {"kwh": 1.7}, 71, cut=True)[1], "Ladung beendet (abgesteckt): 1,7 kWh, Auto-Akku 71 %")
        self.assertEqual(done_text("en", "A", {"kwh": 1.7}, 71, cut=True)[1], "Charge ended (unplugged): 1.7 kWh, car battery 71 %")
        self.assertEqual(interrupted_text("en", 71.0, 89.9, False),
                         "Charging interrupted: car unplugged, 71 % instead of the target 90 %.")
        self.assertEqual(interrupted_text("en", 71.0, 89.9, True),
                         "Charging interrupted: car unplugged, 71 % instead of the target 90 %. Enough for the next departure.")
        self.assertEqual(done_text("en", "A", {"kwh": 18.44, "sun_pct": 62}, 85.4)[1], "Charge done: 18.4 kWh, 62 % sun, car battery 85 %")
        self.assertEqual(done_text("de", "A", {"kwh": 7.25}, 70)[1], "Ladung fertig: 7,2 kWh, Auto-Akku 70 %")
        self.assertIsNone(done_text("de", "A", None))


if __name__ == "__main__":
    unittest.main()
