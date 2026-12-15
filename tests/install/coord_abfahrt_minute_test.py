"""Coordinator: the learned departure to the minute (0.11.0).

The plug pull is noted from the state change of the plug sensor (on -> off only, not over unknown/unavailable, a flicker
dropped), kept in the plug store, read from the recorder after a start (silently skipped without one), taken by evcc
without a plug sensor; pre-climatising aims at the weekday's pre-climatising departure, the charging plan keeps its own.

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co  # noqa: E402
from custom_components.plugwhen.learning import DayRecord, MobilityModel  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402

VIENNA = "Europe/Vienna"


def setUpModule():
    # Home Assistant's time zone, not the process's (the container runs in UTC): the code converts with dt_util.as_local
    global _old_tz
    _old_tz = dt_util.get_default_time_zone()
    dt_util.set_default_time_zone(dt_util.get_time_zone(VIENNA))


def tearDownModule():
    dt_util.set_default_time_zone(_old_tz)

TZ = timezone(timedelta(hours=1))
PLUG = "binary_sensor.car_plugged"


def hm(h: int, m: int) -> float:
    return h + m / 60.0


def plugwhen(*vehicles) -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.hass = SimpleNamespace(config=SimpleNamespace(language="de", time_zone=VIENNA), services=SimpleNamespace(), states=SimpleNamespace(get=lambda e: None))
    p.vehicles = {v.sub_id: v for v in vehicles}
    p.saved = 0

    def save(*a, **k):
        p.saved += 1
    p._plug_store = SimpleNamespace(async_delay_save=save)
    return p


def car(sub="sub", **cfg) -> co.Vehicle:
    base = {co.V_PLUGGED: PLUG}
    base.update(cfg)
    return co.Vehicle(sub, "Auto", base)


def change(eid, old, new, when):
    st = lambda s: None if s is None else SimpleNamespace(state=s, last_changed=when)   # noqa: E731
    return SimpleNamespace(data={"entity_id": eid, "old_state": st(old), "new_state": st(new)})


T = datetime(2026, 12, 11, 7, 45, 20, tzinfo=TZ)


class NotePullTest(unittest.TestCase):
    def test_on_to_off_is_noted_and_saved(self):
        v = car()
        p = plugwhen(v)
        p._note_pull(change(PLUG, "on", "off", T))
        self.assertEqual(v.pulls.by_day(), {date(2026, 12, 11): [hm(7, 45)]})
        self.assertEqual(p.saved, 1)
        self.assertEqual(p._plug_data()["pulls"]["sub"], {"2026-12-11": [hm(7, 45)]})

    def test_utc_state_time_counts_in_the_home_assistant_time_zone(self):
        # the state machine keeps last_changed in UTC: 06:45:20 UTC is 07:45 in Vienna (December, +01:00)
        v = car()
        p = plugwhen(v)
        p._note_pull(change(PLUG, "on", "off", T.astimezone(timezone.utc)))
        self.assertEqual(v.pulls.by_day(), {date(2026, 12, 11): [hm(7, 45)]})
        late = datetime(2026, 12, 11, 23, 30, tzinfo=timezone.utc)   # 00:30 of the next day in Vienna
        p._note_pull(change(PLUG, "on", "off", late))
        self.assertEqual(v.pulls.by_day()[date(2026, 12, 12)], [hm(0, 30)])

    def test_not_over_unavailable_and_not_at_a_restart(self):
        v = car()
        p = plugwhen(v)
        p._note_pull(change(PLUG, "on", "unavailable", T))
        p._note_pull(change(PLUG, "unavailable", "off", T + timedelta(minutes=1)))
        p._note_pull(change(PLUG, None, "off", T))           # first state after a start
        p._note_pull(change(PLUG, "unknown", "off", T))
        self.assertEqual(v.pulls.by_day(), {})
        self.assertEqual(p.saved, 0)

    def test_flicker_is_dropped(self):
        v = car()
        p = plugwhen(v)
        p._note_pull(change(PLUG, "on", "off", T))
        p._note_pull(change(PLUG, "off", "on", T + timedelta(seconds=40)))
        self.assertEqual(v.pulls.by_day(), {})

    def test_only_the_car_of_that_sensor(self):
        a, b = car("a"), car("b", **{co.V_PLUGGED: "binary_sensor.other"})
        p = plugwhen(a, b)
        p._note_pull(change("binary_sensor.other", "on", "off", T))
        self.assertEqual(a.pulls.by_day(), {})
        self.assertEqual(len(b.pulls.by_day()), 1)

    def test_state_changed_never_breaks(self):
        v = car()
        p = plugwhen(v)
        p._pending = object()   # a run is already asked for
        p._state_changed(SimpleNamespace(data=None))
        p._state_changed(change(PLUG, "on", "off", T))
        self.assertEqual(len(v.pulls.by_day()), 1)


class EvccPullTest(unittest.TestCase):
    def test_from_plugged_to_unplugged_between_two_runs(self):
        v = car(**{co.V_PLUGGED: None})
        p = plugwhen(v)
        for live, when in (({"plugged": True}, T - timedelta(minutes=5)), (None, T), ({"plugged": False}, T + timedelta(minutes=5))):
            v.evcc_live = live
            p._note_evcc_pull(v, when)
        self.assertEqual(v.pulls.by_day(), {})   # evcc not reachable in between: no pull
        v.evcc_live = {"plugged": True}
        p._note_evcc_pull(v, T + timedelta(minutes=10))
        v.evcc_live = {"plugged": False}
        p._note_evcc_pull(v, T + timedelta(minutes=15))
        self.assertEqual(v.pulls.by_day(), {date(2026, 12, 11): [hm(8, 0)]})


class BackfillTest(unittest.TestCase):
    def test_without_a_recorder_silently_nothing(self):
        v = car()
        p = plugwhen(v)
        asyncio.run(p._backfill_pulls(v))
        self.assertEqual(v.pulls.by_day(), {})

    def test_from_the_recorder_with_the_oldest_row(self):
        # the recorder's oldest row is a pull without anything before it (purged): taken as a candidate
        from unittest import mock

        rows = [("2026-12-01T06:40:24+01:00", "off"), ("2026-12-01T20:11:14+01:00", "on"), ("2026-12-02T02:01:20+01:00", "unavailable"),
                ("2026-12-02T02:01:21+01:00", "on"), ("2026-12-02T07:51:18+01:00", "off")]
        states = [SimpleNamespace(state=st, last_changed=datetime.fromisoformat(t)) for t, st in rows]

        class Instance:
            async def async_add_executor_job(self, fn, *a):
                return fn(*a)

        v = car()
        p = plugwhen(v)
        v.history_at = T
        with mock.patch("homeassistant.components.recorder.get_instance", lambda hass: Instance()), \
                mock.patch("homeassistant.components.recorder.history.get_significant_states", lambda *a, **k: {PLUG: states}), \
                mock.patch.object(co.dt_util, "now", lambda: datetime(2026, 12, 11, 9, 41, tzinfo=TZ)):
            asyncio.run(p._backfill_pulls(v))
        self.assertEqual(v.pulls.by_day(), {date(2026, 12, 1): [hm(6, 40)], date(2026, 12, 2): [hm(7, 51)]})
        self.assertIsNone(v.history_at)   # learned again with the minutes


def model_with_mondays(values):
    m = MobilityModel()
    mon = date(2026, 11, 2)
    for i, h in enumerate(values):
        m.add_day(DayRecord(mon + timedelta(weeks=i), km=30.0, first_move_hour=h))
    return m


class PreclimDepartureTest(unittest.TestCase):
    def test_learned_departure_uses_the_preclim_time(self):
        v = car()
        v.model = model_with_mondays([hm(7, 45), hm(7, 52), hm(7, 48), hm(7, 50), hm(7, 47)])
        v.departure, v.departure_source = datetime(2026, 12, 14, 7, 46, tzinfo=TZ), "learned"   # the early one (charging)
        self.assertEqual(plugwhen(v)._preclim_departure(v, datetime(2026, 12, 13, 20, 0, tzinfo=TZ)), datetime(2026, 12, 14, 7, 48, tzinfo=TZ))

    def test_varying_takes_the_typical(self):
        # user 15.12.2026: the median of the last five, no longer the earliest (was 07:20)
        v = car()
        v.model = model_with_mondays([hm(7, 45), hm(7, 20), hm(7, 48), hm(7, 50), hm(7, 47)])
        v.departure, v.departure_source = datetime(2026, 12, 14, 7, 45, tzinfo=TZ), "learned"
        self.assertEqual(plugwhen(v)._preclim_departure(v, datetime(2026, 12, 13, 20, 0, tzinfo=TZ)), datetime(2026, 12, 14, 7, 47, tzinfo=TZ))

    def test_entity_and_calendar_stay(self):
        v = car()
        v.model = model_with_mondays([hm(7, 45), hm(7, 52), hm(7, 48)])
        for src in ("entity", "calendar"):
            v.departure, v.departure_source = datetime(2026, 12, 14, 9, 0, tzinfo=TZ), src
            self.assertEqual(plugwhen(v)._preclim_departure(v, datetime(2026, 12, 13, 20, 0, tzinfo=TZ)), v.departure)

    def test_after_the_early_departure_today_still_counts(self):
        """Review B1 (0.11.0 end state): Thursday early departure 07:00 (charging), pre-climatising 07:45, lead 30 min. At 07:05
        the learned departure is already tomorrow 07:00 - pre-climatising still aims at today 07:45 (start 07:15)."""
        from types import SimpleNamespace as NS

        def plan(wd):
            if wd > 4:
                return NS(departure_early=None, departure_hour=None, departure_preclim=None, samples=0, drive_share=0.0)
            return NS(departure_early=7.0, departure_hour=7.0, departure_preclim=7.75, samples=5, drive_share=1.0)
        v = car()
        v.model = NS(plan=plan)
        v.departure, v.departure_source = datetime(2026, 12, 11, 7, 0, tzinfo=TZ), "learned"   # Friday: the next early one
        p = plugwhen(v)
        self.assertEqual(p._preclim_departure(v, datetime(2026, 12, 10, 7, 5, tzinfo=TZ)), datetime(2026, 12, 10, 7, 45, tzinfo=TZ))
        self.assertEqual(p._preclim_departure(v, datetime(2026, 12, 10, 7, 50, tzinfo=TZ)), datetime(2026, 12, 11, 7, 45, tzinfo=TZ))

    def test_learned_departure_to_the_minute(self):
        v = car()
        v.model = model_with_mondays([hm(7, 46), hm(7, 49), hm(7, 51), hm(7, 52)])
        p = plugwhen(v)
        now = datetime(2026, 12, 13, 20, 0, tzinfo=TZ)   # Sunday evening
        p._next_trip = lambda v, now: None
        p._state = lambda eid: None
        dep = p._learned_departure(v, now)
        self.assertEqual(dep, datetime(2026, 12, 14, 7, 46, tzinfo=TZ))   # the early departure for charging, to the minute


class AtHourTest(unittest.TestCase):
    def test_minutes(self):
        d = date(2026, 12, 11)
        self.assertEqual(co.at_hour(d, hm(7, 45), TZ).strftime("%H:%M"), "07:45")
        self.assertEqual(co.at_hour(d, 7.9999, TZ).strftime("%H:%M"), "08:00")   # never 07:00 (minute 60)
        self.assertEqual(co.at_hour(d, 23.999, TZ).strftime("%H:%M"), "23:59")


if __name__ == "__main__":
    unittest.main()
