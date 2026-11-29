"""0.10.2 "Ziel zur Abfahrt erreicht" im Koordinator (Release-Review): die Abfahrt geht mit dem Ziel ins Tagesprotokoll (W1), der
Ladestand beim Abstecken zählt nur, wenn er höchstens 2 Stunden alt ist (N2), und die Nachricht "Bereitschaft erreicht" geht nicht
an Autos, die schon die Betriebsart "direct" haben (N4).

Home Assistant ist für die Tests nicht installiert: dessen Module werden wie in test_zustimmung.py durch Platzhalter ersetzt."""

from __future__ import annotations

import asyncio
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_zustimmung as tzm  # noqa: E402

TZ = timezone(timedelta(hours=1))


def setUpModule():
    tzm.setUpModule()


def tearDownModule():
    tzm.tearDownModule()


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=TZ)


def car(**kw):
    base = dict(sub_id="a", name="Auto", departure=None, departure_source="learned", horizon=None, need_must=None, plan=None,
                cfg={}, plugged=True, soc=None, soc_age_s=None, need=None, mode="learn")
    base.update(kw)
    return types.SimpleNamespace(**base)


def need(tgt, kwh):
    return types.SimpleNamespace(target_soc=tgt, charge_kwh=kwh)


def plug_with_log(v):
    lp = sys.modules[f"{tzm.PKG}.ladeprotokoll"]
    p = tzm.plug()
    p.protokoll = lp.Protokoll()
    p.vehicles = {v.sub_id: v}
    p._meter_step = lambda now: None
    p._save_protokoll = lambda now: None
    p._proto_trimmed = None
    return p


def days(p, v):
    return p.protokoll.car(v.sub_id)[1]


class DepartureTargetStepTests(unittest.TestCase):
    def test_the_target_of_today_stays_when_the_departure_moves_to_tomorrow(self):
        """W1 im Koordinator: 07:00 auf 70 % (Ziel 70 %), um 07:05 springt die Abfahrt auf morgen (Ziel 90 %), Abstecken 07:30."""
        v = car(departure=at(22, 7, 0), soc=40.0, soc_age_s=60.0, need=need(70.0, 12.0))
        p = plug_with_log(v)
        p._protokoll_step(at(21, 20, 0))
        v.soc, v.need = 70.0, need(70.0, 0.0)
        p._protokoll_step(at(22, 6, 55))
        v.departure, v.need = at(23, 7, 0), need(90.0, 8.0)
        p._protokoll_step(at(22, 7, 5))
        v.plugged = False
        p._protokoll_step(at(22, 7, 30))
        row = days(p, v).rows["2026-11-22"]
        self.assertEqual((row["soc"], row["tgt"]), (70, 70.0))

    def test_a_fresh_state_of_charge_is_written(self):
        v = car(departure=at(22, 7, 0), soc=40.0, soc_age_s=60.0, need=need(80.0, 12.0))
        p = plug_with_log(v)
        p._protokoll_step(at(21, 20, 0))
        v.plugged, v.soc, v.soc_age_s = False, 79.0, 2 * 3600.0     # exactly 2 hours: still counts
        p._protokoll_step(at(22, 7, 30))
        self.assertEqual(days(p, v).rows["2026-11-22"]["soc"], 79)

    def test_a_short_unplugging_before_the_departure_is_no_departure(self):
        """N1 (0.10.3) im Koordinator: 05:00 umgeparkt (55 %), 05:10 wieder angesteckt, echte Abfahrt 07:30 mit 81 %."""
        v = car(departure=at(22, 7, 30), soc=40.0, soc_age_s=60.0, need=need(80.0, 12.0))
        p = plug_with_log(v)
        p._protokoll_step(at(21, 20, 0))
        v.plugged, v.soc = False, 55.0
        p._protokoll_step(at(22, 5, 0))
        v.plugged = True
        p._protokoll_step(at(22, 5, 10))
        v.plugged, v.soc = False, 81.0
        p._protokoll_step(at(22, 7, 30))
        row = days(p, v).rows["2026-11-22"]
        self.assertEqual((row["out"], row["soc"], row["tgt"]), ("07:30", 81, 80.0))

    def test_two_cars_at_one_plug_sensor_only_the_charged_one_departs(self):
        """N6 (0.10.3): A hing an der Wallbox (40 -> 80 %), B nicht (bleibt 70 %); beide haben denselben Steck-Sensor."""
        plug_id = tzm.mods["coordinator"].V_PLUGGED
        a = car(sub_id="a", departure=at(22, 7, 30), soc=40.0, soc_age_s=60.0, need=need(80.0, 12.0),
                cfg={plug_id: "binary_sensor.wallbox_auto"})
        b = car(sub_id="b", departure=at(22, 7, 30), soc=70.0, soc_age_s=60.0, need=need(80.0, 4.0),
                cfg={plug_id: "binary_sensor.wallbox_auto"})
        p = plug_with_log(a)
        p.vehicles = {"a": a, "b": b}
        self.assertTrue(p._shares_plug(a) and p._shares_plug(b))
        p._protokoll_step(at(21, 20, 0))
        a.soc = 80.0
        p._protokoll_step(at(22, 6, 0))
        a.plugged = b.plugged = False
        p._protokoll_step(at(22, 7, 30))
        self.assertEqual(days(p, a).rows["2026-11-22"]["soc"], 80)
        self.assertNotIn("out", days(p, b).rows.get("2026-11-22", {}))

    def test_own_plug_sensors_are_not_shared(self):
        plug_id = tzm.mods["coordinator"].V_PLUGGED
        a = car(sub_id="a", cfg={plug_id: "binary_sensor.a"})
        b = car(sub_id="b", cfg={plug_id: "binary_sensor.b"})
        c = car(sub_id="c", cfg={})   # evcc only: never shared
        d = car(sub_id="d", cfg={})
        p = plug_with_log(a)
        p.vehicles = {"a": a, "b": b, "c": c, "d": d}
        self.assertEqual([p._shares_plug(x) for x in (a, b, c, d)], [False, False, False, False])

    def test_an_old_state_of_charge_is_not_written(self):
        """N2: the cloud of some cars reports seldom after the charge; a value older than 2 hours is no measurement."""
        for age in (2 * 3600.0 + 1, 11 * 3600.0, None):
            v = car(departure=at(22, 7, 0), soc=40.0, soc_age_s=60.0, need=need(80.0, 12.0))
            p = plug_with_log(v)
            p._protokoll_step(at(21, 20, 0))
            v.plugged, v.soc, v.soc_age_s = False, 79.0, age
            p._protokoll_step(at(22, 7, 30))
            row = days(p, v).rows["2026-11-22"]
            self.assertEqual(row["out"], "07:30", age)
            self.assertNotIn("soc", row, age)
            self.assertEqual(row["tgt"], 80.0, age)


class SwitchReadyMessageTests(unittest.TestCase):
    def _plug(self, mode):
        v = car(mode=mode, cfg={tzm.mods["coordinator"].V_NOTIFY: "notify.handy"})
        p = tzm.plug()
        p._sent = {}
        p.switch_ready = lambda v, now: {"ready": True}
        p.wallbox_control = lambda v: {"variant": None}
        p.sent_msgs = []

        async def deliver(v, services, title, message, key):
            p.sent_msgs.append(key)
            tzm.mods["coordinator"].remember_sent(p._sent.setdefault(v.sub_id, []), key, 8)
            return True
        p._deliver = deliver
        p._store = tzm.Store()
        p._store_data = lambda: {}
        return p, v

    def test_learn_mode_gets_the_message_once(self):
        p, v = self._plug("learn")
        asyncio.run(p._send_switch_ready(v, at(22, 12)))
        asyncio.run(p._send_switch_ready(v, at(22, 13)))
        self.assertEqual(p.sent_msgs, ["switch_ready"])

    def test_direct_gets_no_message_and_none_later(self):
        """N4: already 'direct': no message, but noted as sent (a later switch back to learn does not bring it)."""
        p, v = self._plug("direct")
        asyncio.run(p._send_switch_ready(v, at(22, 12)))
        self.assertEqual(p.sent_msgs, [])
        self.assertIn("switch_ready", p._sent["a"])
        self.assertEqual(p._store.saves, 1)
        v.mode = "learn"
        asyncio.run(p._send_switch_ready(v, at(22, 13)))
        self.assertEqual(p.sent_msgs, [])

    def test_direct_before_ready_is_not_noted(self):
        p, v = self._plug("direct")
        p.switch_ready = lambda v, now: {"ready": False}
        asyncio.run(p._send_switch_ready(v, at(22, 12)))
        self.assertNotIn("switch_ready", p._sent.get("a", []))


if __name__ == "__main__":
    unittest.main()
