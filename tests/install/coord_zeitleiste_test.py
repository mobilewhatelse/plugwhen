"""Coordinator: every kept message carries its kind `k` for the timeline of "Latest messages" (ahead, remind, safety, done, pause,
learn, otherwise info), taken from the key of the message or from the caller; old entries without `k` stay readable (= info).

Runs in the Home Assistant image (imports homeassistant), found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co  # noqa: E402
from custom_components.plugwhen.charts import ORANGE, chart_messages  # noqa: E402
from custom_components.plugwhen.messages import message_kind  # noqa: E402
from custom_components.plugwhen.pause import Pause  # noqa: E402


def plugwhen() -> co.Plugwhen:
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.calls = []

    async def call(domain, name, data, blocking=False):
        p.calls.append((domain, name, data))
    p.hass = SimpleNamespace(config=SimpleNamespace(language="de"), services=SimpleNamespace(async_call=call))
    p._sent, p._messages, p._done_sent, p.pause = {}, {}, {}, Pause()
    car = co.Vehicle("sub", "Auto", {co.V_NOTIFY: "notify.phone"})
    p.vehicles = {"sub": car}
    p._store = SimpleNamespace(async_delay_save=lambda f, d: None)
    p.entry = SimpleNamespace(async_create_background_task=lambda hass, coro, name: coro.close())
    return p


KEYS = {
    "ahead:2026-12-02": "ahead", "2026-12-02:plug_in": "remind", "2026-12-02:plug_evening": "remind",
    "2026-12-02:not_reachable": "warn", "2026-12-02:too_late": "warn", "safety-2026-12-02-x": "safety", "safety-2026-12-02-x-failed": "safety",
    "done:2026-12-01T20:00": "done", "pause-2026-12-01T23:00-2026-12-02T05:00": "pause", "switch_ready": "learn",
    "route:2026-12-02T08:00:Termin": "info", "unknown": "info", "": "info",
}


class KindTest(unittest.TestCase):
    def test_kind_of_the_key(self):
        for key, kind in KEYS.items():
            self.assertEqual(message_kind(key), kind, key)

    def test_deliver_keeps_the_kind_of_its_key(self):
        for key, kind in KEYS.items():
            p = plugwhen()
            v = p.vehicles["sub"]
            self.assertTrue(asyncio.run(p._deliver(v, ["notify.phone"], "t", "Text", key)))
            self.assertEqual(p.recent_messages(v)[0]["k"], kind, key)

    def test_announce_is_a_pause_message(self):
        p = plugwhen()
        asyncio.run(p._announce("Pause bis 21:00: ...", False))
        self.assertEqual(p.recent_messages(p.vehicles["sub"])[0]["k"], "pause")

    def test_a_message_without_a_phone_keeps_its_kind_too(self):
        p = plugwhen()
        v = p.vehicles["sub"]
        p._remember_message(v, "ohne Art")
        p._remember_message(v, "Sicherheit", "safety")
        self.assertEqual([m["k"] for m in p.recent_messages(v)], ["safety", "info"])

    def test_old_entries_without_k_are_info_in_the_timeline(self):
        p = plugwhen()
        v = p.vehicles["sub"]
        p._messages["sub"] = [{"t": "2026-12-01T20:00+01:00", "text": "alt"}]   # stored before 0.11.0
        p._remember_message(v, "neu", "done")
        recent = p.recent_messages(v)
        self.assertEqual([m.get("k", "info") for m in recent], ["done", "info"])
        svg, alt = chart_messages(recent, "de")
        self.assertIsNotNone(svg)
        self.assertIn("alt", alt)
        p._messages["sub"] = [{"t": "2026-12-01T20:00+01:00", "text": "Mercedes wird bis 12:00 nicht mehr voll: x"}]
        warn, _ = chart_messages(p.recent_messages(v), "de")
        self.assertIn(f"fill='{ORANGE}'", warn)   # read as a warning from its text


if __name__ == "__main__":
    unittest.main()
