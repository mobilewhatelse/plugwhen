"""Coordinator (0.11.0): the news tile (nachrichten.py).

Own switch *News* (default on), independent of *Share anonymous data*: off = no fetch and the news gone at once; on = a plain
GET at most every 12 hours, in the background. What is set up (wallbox, evcc, battery, pv) is worked out here and never sent.
The first showing per id is kept in the store (switch off and on, a restart or an outage never resets it).
Runs in the Home Assistant image, found by tests/install/run_coordinator_tests.py.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co, nachrichten as nr  # noqa: E402

TZ = timezone(timedelta(hours=1))
T0 = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)


def entry_item(**kw):
    e = {"id": "a", "until": "2027-01-15", "product": ["plugwhen"], "needs": ["wallbox"],
         "title": {"de": "Neu", "en": "New"}, "text": {"de": "Ein Text.", "en": "A text."}}
    e.update(kw)
    return e


def plugwhen(options=None, vehicles=None, share=False):
    p = co.Plugwhen.__new__(co.Plugwhen)
    p.hass = SimpleNamespace(config=SimpleNamespace(language="de"))
    p.tasks = []
    p.signal = "plugwhen_test_update"
    p._written = p._routes = p._direct = p._geo = p._usage = p._fleet = {}
    p.entry = SimpleNamespace(options=options or {}, async_create_background_task=lambda hass, coro, name: p.tasks.append(coro))
    p.share_usage = share
    p.vehicles = vehicles if vehicles is not None else {
        "s": co.Vehicle("s", "Auto", {co.V_WALLBOX_ENERGY: "sensor.wb_energy"})}
    p.news_on = True
    p._news = {}
    p._news_busy = False
    p._news_has = set()
    p.news_now = []
    p.saved = 0

    def save(*a, **k):
        p.saved += 1
    p._evcc_store = SimpleNamespace(async_delay_save=save)
    p._version = lambda: ("0.11.0", "2026.12.0")
    return p


class Fetch:
    """Stands in for nachrichten.abrufen: counts the calls and answers with the given items."""

    def __init__(self, items):
        self.items, self.calls = items, []

    async def __call__(self, session, *a, **k):
        self.calls.append((session, a, k))
        return list(self.items)


def tick(p, now, fetch):
    """One cycle: the step, then the background fetch it started."""
    with mock.patch.object(co.nachrichten, "abrufen", fetch), \
            mock.patch("homeassistant.helpers.aiohttp_client.async_get_clientsession", return_value="session"), \
            mock.patch("homeassistant.helpers.dispatcher.async_dispatcher_send", lambda *a: None):
        asyncio.run(p._news_step(now))
        while p.tasks:
            asyncio.run(p.tasks.pop(0))


class NewsTests(unittest.TestCase):
    def test_fetched_and_shown_without_sharing(self):
        """Sharing anonymous data off: the news are still fetched (they are a switch of their own)."""
        p, f = plugwhen(share=False), Fetch([entry_item()])
        tick(p, T0, f)
        self.assertEqual(len(f.calls), 1)
        self.assertEqual(f.calls[0][1:], ((), {}))                      # only the session: the URL, no parameters
        self.assertEqual([n["id"] for n in p.news_now], ["a"])
        self.assertEqual(p.news_attributes()["news"][0]["title"], "Neu")
        self.assertIn("**Neu**", p.news_attributes()["news_card"])

    def test_switch_off_no_fetch_and_gone_at_once(self):
        p, f = plugwhen(), Fetch([entry_item()])
        tick(p, T0, f)
        self.assertTrue(p.news_now)
        with mock.patch("homeassistant.helpers.dispatcher.async_dispatcher_send", lambda *a: None):
            p.set_news(False)
        self.assertEqual(p.news_now, [])                                 # at once, not with the next cycle
        self.assertEqual(p.news_attributes(), {"news": [], "news_card": ""})
        tick(p, T0 + timedelta(days=1), f)
        self.assertEqual(len(f.calls), 1)                                # off: no fetch
        self.assertEqual(p.news_now, [])

    def test_off_and_on_while_a_fetch_runs_fetches_with_the_next_cycle(self):
        # review 05.12.2026, N4: switched off while the fetch ran, its end wrote "at" into the fresh memory, so after on again
        # nothing was fetched for up to 12 hours although "with the next cycle" was promised
        p, f = plugwhen(), Fetch([entry_item()])
        with mock.patch.object(co.nachrichten, "abrufen", f):
            asyncio.run(p._news_step(T0))                                # the fetch starts in the background
        with mock.patch("homeassistant.helpers.dispatcher.async_dispatcher_send", lambda *a: None):
            p.set_news(False)
        tick(p, T0, f)                                                   # ... and ends while the switch is off
        self.assertEqual(p.news_now, [])
        self.assertIsNone(p._news.get("at"))
        with mock.patch("homeassistant.helpers.dispatcher.async_dispatcher_send", lambda *a: None):
            p.set_news(True)
        tick(p, T0 + timedelta(minutes=5), f)
        self.assertEqual(len(f.calls), 2)                                # fetched again with the next cycle
        self.assertEqual([n["id"] for n in p.news_now], ["a"])

    def test_at_most_every_twelve_hours_and_in_the_background(self):
        p, f = plugwhen(), Fetch([entry_item()])
        with mock.patch.object(co.nachrichten, "abrufen", f):
            asyncio.run(p._news_step(T0))
        self.assertEqual(len(p.tasks), 1)                               # started, not awaited by the step
        self.assertEqual(f.calls, [])
        p.tasks.pop().close()
        p._news_busy = False
        tick(p, T0, f)
        tick(p, T0 + timedelta(hours=6), f)
        self.assertEqual(len(f.calls), 1)
        tick(p, T0 + timedelta(hours=12), f)
        self.assertEqual(len(f.calls), 2)

    def test_a_failure_means_no_news_and_nothing_else(self):
        p = plugwhen()
        tick(p, T0, Fetch([entry_item()]))
        tick(p, T0 + timedelta(hours=13), Fetch([]))                    # abrufen answers [] for every failure
        self.assertEqual(p.news_now, [])

    def test_needs_come_from_the_setup(self):
        p = plugwhen(options={co.O_PV_POWER: "sensor.pv", co.O_EVCC_URL: "http://evcc:7070"})
        self.assertEqual(asyncio.run(p._news_needs()), {"wallbox", "pv", "evcc"})
        p = plugwhen(vehicles={"s": co.Vehicle("s", "Auto", {})})
        self.assertEqual(asyncio.run(p._news_needs()), set())
        p = plugwhen(vehicles={"s": co.Vehicle("s", "Auto", {co.V_EVCC_VEHICLE: "eqa"})})
        self.assertEqual(asyncio.run(p._news_needs()), {"evcc"})

    def test_battery_and_pv_from_the_energy_dashboard(self):
        p = plugwhen(vehicles={})

        async def manager(hass):
            return SimpleNamespace(data={"energy_sources": [{"type": "grid"}, {"type": "solar"}, {"type": "battery"}]})
        with mock.patch("homeassistant.components.energy.data.async_get_manager", manager):
            self.assertEqual(asyncio.run(p._news_needs()), {"pv", "battery"})

    def test_an_entry_for_pv_waits_without_pv(self):
        p, f = plugwhen(), Fetch([entry_item(needs=["pv"])])
        tick(p, T0, f)
        self.assertEqual(p.news_now, [])

    def test_days_kept_across_switch_off_on_restart_and_outage(self):
        p, f = plugwhen(), Fetch([entry_item(days=2)])
        tick(p, T0, f)
        tick(p, T0 + timedelta(days=1), f)
        self.assertTrue(p.news_now)
        stored = p._evcc_data()["nachrichten"]
        self.assertEqual(stored["gesehen"]["a"]["erst"], "2026-12-20")
        with mock.patch("homeassistant.helpers.dispatcher.async_dispatcher_send", lambda *a: None):
            p.set_news(False)
            p.set_news(True)
        self.assertIn("a", p._news["gesehen"])                           # off and on: the first showing stays
        q = plugwhen()
        q._news = co.load_news(stored)                                   # a restart: from the store
        tick(q, T0 + timedelta(days=2), Fetch([]))                       # an outage that day
        self.assertIn("a", q._news["gesehen"])
        tick(q, T0 + timedelta(days=3), f)                               # back: day 4, the 2 days are over
        self.assertEqual(q.news_now, [])

    def test_store_survives_broken_data(self):
        for raw in (None, "x", {"items": "x", "gesehen": 5}, {"at": 3}):
            with self.subTest(raw=raw):
                self.assertIsInstance(co.load_news(raw), dict)

    def test_dashboard_never_runs_the_text_as_a_template(self):
        """The card shows the attribute; the text stays text, even one that slipped through (not possible after the check)."""
        import jinja2

        from custom_components.plugwhen.dashboard import news_section

        card = news_section("switch.plugwhen_news", "de")["cards"][0]["card"]
        attrs = {"news_card": nr.karte([{"id": "x", "title": "{{ 7*7 }}", "text": "{% raw %}*fett*"}])}
        out = jinja2.Environment().from_string(card["content"]).render(state_attr=lambda e, a: attrs.get(a))
        self.assertNotIn("49", out)
        self.assertNotIn("*fett*", out)
        self.assertIn("&#123;&#123; 7&#42;7 &#125;&#125;", out)


if __name__ == "__main__":
    unittest.main()
