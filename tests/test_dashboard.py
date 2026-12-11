"""Tests for the dashboard builder."""

from __future__ import annotations

import json
import sys
import unittest
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from dashboard import ENTITY_KEYS, build_views, is_installed  # noqa: E402


def _jinja2():
    """jinja2 or a clean skip: GitHub's runner and python:3.13-slim have no jinja2 (and no Home Assistant)."""
    try:
        import jinja2
    except ImportError:
        raise unittest.SkipTest("jinja2 not installed") from None
    return jinja2


class _States(dict):
    """`states['x']` and `states('x')` of a Home Assistant template."""

    def __call__(self, eid):
        return "100"


def ids(prefix):
    return {k: f"{d}.{prefix}_{k}" for k, d in ENTITY_KEYS.items()}


class DashboardTest(unittest.TestCase):
    def test_one_vehicle_all_entities_used(self):
        """Every entity except the ones left out on purpose (their numbers are in the status line or a chart)."""
        hidden = {"need_range", "target_soc", "week_plan"}
        views = build_views([{"name": "Car", "ids": ids("car")}], "en")
        text = json.dumps(views)
        for key, eid in ids("car").items():
            if key in hidden:
                self.assertNotIn(f'"entity": "{eid}"', text, key)
            else:
                self.assertIn(eid, text, key)
        self.assertEqual([v["path"] for v in views], ["plugwhen", "woche", "einstellungen"])   # 0.10.2: three tabs
        self.assertEqual(views[0]["type"], "sections")

    def test_the_latest_messages_can_be_read_on_the_dashboard(self):
        """Field 17.11.2026: a message swiped away on the phone could not be read again. The overview lists the latest ones."""
        views = build_views([{"name": "Car", "ids": ids("car")}], "de")
        overview = views[0]["sections"]
        heads = [c.get("heading") for s in overview for c in s["cards"] if c["type"] == "heading"]
        self.assertIn("Letzte Hinweise", heads)
        md = [c["content"] for s in overview for c in s["cards"] if c["type"] == "markdown" and "messages_chart" in c["content"]]
        self.assertEqual(len(md), 1)                            # 0.11.0: the timeline graphic; the text list is its alternative
        self.assertIn(f"state_attr('{ids('car')['notice_enabled']}', 'messages_chart')", md[0])
        self.assertIn(f"state_attr('{ids('car')['notice_enabled']}', 'messages_alt')", md[0])
        try:
            import jinja2
        except ImportError:
            return
        jinja2.Environment().parse(md[0])

    def test_would_switch_only_while_the_trial_run_is_on(self):
        """Field 17.11.2026: 'Würde schalten: aus' in the mode 'direct' only puzzled. The tile is shown while it is not 'off'."""
        views = build_views([{"name": "Car", "ids": ids("car")}], "de")
        cards = [c for v in views for s in v.get("sections", []) for c in s.get("cards", [])]
        ws = ids("car")["would_switch"]
        self.assertFalse([c for c in cards if c["type"] == "tile" and c.get("entity") == ws])
        cond = [c for c in cards if c["type"] == "conditional" and c["card"].get("entity") == ws]
        self.assertEqual(len(cond), 1)
        self.assertEqual(cond[0]["conditions"][0], {"condition": "state", "entity": ws, "state_not": "off"})

    def test_several_days_can_be_set_on_the_dashboard(self):
        """Field 17.11.2026: 'kann man das nicht aufs dashboard legen' - days at once and the limit in the settings card."""
        text = json.dumps(build_views([{"name": "Car", "ids": ids("car")}], "de"), ensure_ascii=False)
        for s in ('"entity": "number.car_days_ahead", "name": "Tage auf einmal laden"',
                  '"entity": "number.car_daily_cap", "name": "Grenze für mehrere Tage"'):
            self.assertIn(s, text)
        old = {k: v for k, v in ids("car").items() if k not in ("days_ahead", "daily_cap")}
        self.assertNotIn("days_ahead", json.dumps(build_views([{"name": "Car", "ids": old}], "de")))   # older ids: nothing breaks

    def test_day_bar_shows_which_days_are_ticked(self):
        """Field test 16.11.2026: the buttons without an icon looked the same on and off. Now tiles with a green check."""
        text = json.dumps(build_views([{"name": "Car", "ids": ids("car")}], "de"), ensure_ascii=False)
        views = json.loads(text)
        tiles = []

        def walk(x):
            if isinstance(x, dict):
                if str(x.get("entity", "")).startswith("switch.car_weekly_day_"):
                    tiles.append(x)
                for val in x.values():
                    walk(val)
            elif isinstance(x, list):
                for val in x:
                    walk(val)
        walk(views)
        self.assertEqual([t["name"] for t in tiles], ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"])
        for t in tiles:
            self.assertEqual((t["type"], t["color"], t["hide_state"]), ("tile", "green", True))
            self.assertEqual(t["tap_action"], {"action": "toggle"})

    def test_weekly_full_shows_only_the_switch_while_off(self):
        """Field test 16.11.2026: with the switch off the days stayed. Now target, days and status sit in one conditional card."""
        views = build_views([{"name": "Car", "ids": ids("car")}], "de")
        sw = ids("car")["weekly_full"]
        cards = [c for v in views for s in v.get("sections", []) for c in s.get("cards", [])]
        top = [c for c in cards if c["type"] == "tile" and c.get("entity") == sw]
        self.assertEqual(len(top), 1)                                   # the switch alone
        cond = [c for c in cards if c["type"] == "conditional" and c["conditions"][0].get("entity") == sw]
        self.assertEqual(len(cond), 1)
        self.assertEqual(cond[0]["conditions"][0]["state"], "on")
        inner = json.dumps(cond[0])
        self.assertIn(ids("car")["weekly_target"], inner)
        for d in range(7):
            self.assertIn(ids("car")[f"weekly_day_{d}"], inner)
        self.assertIn("Volladen", inner)
        outside = json.dumps([c for c in cards if c is not cond[0]])
        self.assertNotIn(ids("car")["weekly_day_0"], outside)

    def test_weekly_full_status_shows_the_deadline(self):
        """0.11.0 (G): with a known deadline the status names its weekday and time instead of only the planned day."""
        try:
            import jinja2
        except ImportError:
            self.skipTest("jinja2 missing")
        from datetime import datetime

        views = build_views([{"name": "Car", "ids": ids("car")}], "de")
        sw = ids("car")["weekly_full"]
        cards = [c for v in views for s in v.get("sections", []) for c in s.get("cards", [])]
        cond = [c for c in cards if c["type"] == "conditional" and c["conditions"][0].get("entity") == sw][0]
        md = [c["content"] for c in cond["card"]["cards"] if c["type"] == "markdown" and "a.active" in c.get("content", "")][0]

        def render(attrs):
            st = SimpleNamespace(attributes=attrs)
            env = jinja2.Environment()
            return env.from_string(md).render(states=_States({sw: st}), is_state=lambda e, s: True,
                                              as_datetime=datetime.fromisoformat, as_local=lambda d: d)

        text = render({"active": False, "day": "2026-12-05", "deadline": "2026-12-07T07:00:00+01:00", "done": False})
        self.assertIn("Volladen bis Montag 07:00", text)
        text = render({"active": False, "day": "2026-12-05", "deadline": None, "done": False})
        self.assertIn("Volladen geplant für Samstag", text)

    def test_settings_are_full_width_tiles_so_the_names_are_not_cut_off(self):
        """Field 17.11.2026 (phone): in an entities row the names were cut off ('Für so viele Tag…'). Now one tile per setting,
        full width, short names; numbers with +/- (days: a slider), switches toggle on a tap."""
        views = build_views([{"name": "Car", "ids": ids("car")}], "de")
        cards = [c for v in views for s in v.get("sections", []) for c in s.get("cards", [])]
        keys = ("reserve_km", "learn_km", "notice_enabled", "days_ahead", "daily_cap", "weekly_full")
        for k in keys:
            eid = ids("car")[k]
            tile = [c for c in cards if c["type"] == "tile" and c.get("entity") == eid]
            self.assertEqual(len(tile), 1, k)
            self.assertEqual(tile[0]["grid_options"], {"columns": "full"}, k)
            self.assertLessEqual(len(tile[0]["name"]), 32, tile[0]["name"])
            if eid.startswith("number."):
                self.assertEqual(tile[0]["features"][0]["type"], "numeric-input")
            else:
                self.assertEqual(tile[0]["tap_action"], {"action": "toggle"})
        days = [c for c in cards if c.get("entity") == ids("car")["days_ahead"]][0]
        self.assertEqual(days["features"][0]["style"], "slider")
        self.assertFalse(any(c["type"] == "entities" and any(e.get("entity") in [ids("car")[k] for k in keys] for e in c["entities"])
                             for c in cards))

    def test_two_vehicles_have_their_names_in_the_headings(self):
        views = build_views([{"name": "A", "ids": ids("a")}, {"name": "B", "ids": ids("b")}], "de")
        heads = [c["heading"] for s in views[0]["sections"] for c in s["cards"] if c["type"] == "heading"]
        self.assertTrue(any(h.startswith("A · ") for h in heads) and any(h.startswith("B · ") for h in heads))

    def test_language(self):
        de = json.dumps(build_views([{"name": "X", "ids": ids("x")}], "de"), ensure_ascii=False)
        en = json.dumps(build_views([{"name": "X", "ids": ids("x")}], "en-GB"), ensure_ascii=False)
        self.assertIn("Was heute zu tun ist", de)
        self.assertIn("What to do today", en)

    def test_ready_shows_a_generic_wallbox_switch(self):
        # L5: a switch found (or chosen by hand) is shown in "Ready to switch?" before the mode direct is offered
        de = json.dumps(build_views([{"name": "X", "ids": ids("x")}], "de"), ensure_ascii=False)
        en = json.dumps(build_views([{"name": "X", "ids": ids("x")}], "en"), ensure_ascii=False)
        self.assertIn("'switch': 'Schalter an/aus in den geplanten Netz-Viertelstunden'", de)
        self.assertIn("'switch': 'switch on/off in the planned grid quarter hours'", en)

    def test_ready_shows_a_wallbox_driven_by_services(self):
        # 0.11.0 (experimental): the type and its current setting (an action, shown as such)
        de = json.dumps(build_views([{"name": "X", "ids": ids("x")}], "de"), ensure_ascii=False)
        en = json.dumps(build_views([{"name": "X", "ids": ids("x")}], "en"), ensure_ascii=False)
        self.assertIn("'service': 'Dienst-Steuerung (experimentell): Strom, Start und Stopp über Aktionen'", de)
        self.assertIn("'service': 'service control (experimental): current, start and stop by actions'", en)
        self.assertIn("we.get('current_kind') == 'service'", de)
        self.assertIn("Aktion", de)

    def test_only_standard_cards(self):
        views = build_views([{"name": "X", "ids": ids("x")}], "en")
        cards = [c for s in views[0]["sections"] for c in s["cards"]]
        types = {c["type"] for c in cards} | {c["card"]["type"] for c in cards if c["type"] == "conditional"}
        self.assertTrue(types <= {"heading", "tile", "markdown", "entities", "conditional"}, types)   # 0.11.0: "Charge now" shown by mode

    def test_templates_are_balanced(self):
        for lang in ("de", "en"):
            views = build_views([{"name": "X", "ids": ids("x")}], lang)
            for s in views[0]["sections"]:
                for c in s["cards"]:
                    if c["type"] == "markdown":
                        t = c["content"]
                        self.assertEqual(t.count("{{"), t.count("}}"), t[:80])
                        self.assertEqual(t.count("{%"), t.count("%}"), t[:80])

    def test_learn_card_renders_strictly_when_learn_mode_is_off(self):
        """The frontend renders templates strictly: in the mode 'direct' the would-switch sensor is 'off' and has no
        reason/until/summary, the text card must still render, and the empty chart must not leave an empty card."""
        jinja2 = _jinja2()

        i = ids("x")
        views = build_views([{"name": "X", "ids": i}], "de")
        cards = [c for s in views[2]["sections"] for g in s["cards"] for c in g.get("cards", [g])]
        md = [c for c in cards if c["type"] == "markdown" and "Probelauf aus. Fahrten und Verbrauch lernt Plugwhen trotzdem weiter." in c["content"]]
        self.assertEqual(len(md), 1)

        class Ent:
            attributes = {"friendly_name": "x"}
            state = "off"

        class States:
            def __call__(self, eid):
                return "off"

            def __getattr__(self, domain):
                return type("D", (), {"__getattr__": lambda self, name: Ent()})()

        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters.update(as_datetime=lambda v: v, as_local=lambda v: v)
        self.assertEqual(env.from_string(md[0]["content"]).render(states=States()), "Probelauf aus. Fahrten und Verbrauch lernt Plugwhen trotzdem weiter.")
        chart = [c for c in cards if c["type"] == "conditional" and "chart" in c["card"].get("content", "")]
        self.assertEqual(len(chart), 1)
        self.assertEqual(chart[0]["conditions"][0], {"condition": "state", "entity": i["would_switch"], "state_not": "off"})

    def test_status_line_shows_the_next_trip_and_a_charge_ahead(self):
        """Strictly rendered: a car without the new attributes (an older state) must still render."""
        jinja2 = _jinja2()

        i = ids("x")
        views = build_views([{"name": "X", "ids": i}], "de")
        cards = [c for v in views for s in v["sections"] for g in s["cards"] for c in g.get("cards", [g])]
        md = [c for c in cards if c["type"] == "markdown" and "**Ziel bei Abfahrt:**" in c["content"] and "angesteckt" in c["content"]]
        self.assertEqual(len(md), 1)

        def render(attrs: dict) -> str:
            ent = type("E", (), {"attributes": attrs, "state": "charge"})()

            class States:
                def __getattr__(self, domain):
                    return type("D", (), {"__getattr__": lambda self, name: ent})()

            env = jinja2.Environment(undefined=jinja2.StrictUndefined)
            return env.from_string(md[0]["content"]).render(states=States(), state_attr=lambda e, a: None)

        base = {"soc": 30, "plugged": True, "target_soc": 75.7, "range_km": 146.0, "reachable": True}
        old_state = render(base)
        self.assertIn("**Ziel bei Abfahrt:** 75.7 % (146.0 km)", old_state)
        self.assertNotIn("im Voraus", old_state)
        ahead = {"filling": True, "target_soc": 75.7, "days": 3, "sun_kwh": 0.0}
        filling = render({**base, "must_soc": 46.5, "ahead": ahead})
        self.assertIn("**Ziel bei Abfahrt:** 46.5 % (146.0 km) · **lädt im Voraus bis:** 75.7 % (3 Tage)", filling)
        self.assertNotIn("Sonne", filling)
        self.assertIn("der Sonne überlassen 6.3 kWh", render({**base, "must_soc": 46.5, "ahead": {**ahead, "sun_kwh": 6.3}}))
        self.assertNotIn("im Voraus", render({**base, "must_soc": 46.5, "ahead": {**ahead, "filling": False}}))

    def test_fleet_card_only_while_sharing_is_off(self):
        main = {"feedback_text": "text.fb", "feedback_send": "button.fb", "share_usage": "switch.share"}
        for lang, words in (("de", "Flottenwerte sind aus"), ("en", "Fleet values are off")):
            views = build_views([{"name": "X", "ids": ids("x")}], lang, main_ids=main)
            first = views[2]["sections"][1]["cards"][0]              # tab Settings, after the controls
            self.assertEqual(first["type"], "conditional")
            self.assertEqual(first["conditions"], [{"condition": "state", "entity": "switch.share", "state": "off"}])
            self.assertIn(words, json.dumps(first, ensure_ascii=False))
            self.assertNotIn("Ladeverlust", json.dumps(first, ensure_ascii=False))   # the fleet values are consumption only
        views = build_views([{"name": "X", "ids": ids("x")}], "en")   # without the main device: no card
        self.assertNotIn("Fleet values", json.dumps(views))

    def test_waechter_card_only_while_the_peak_guard_is_missing(self):
        car = [{"name": "X", "ids": ids("x")}]
        for lang, head, after in (("de", "Passt dazu: Viertelstunden-Wächter", "Dashboard neu erstellen"),
                                  ("en", "Goes well with: Viertelstunden-Wächter", "create the dashboard again")):
            views = build_views(car, lang, waechter=False)
            last = views[0]["sections"][-1]                             # tab Overview, at the end
            text = json.dumps(last, ensure_ascii=False)
            self.assertEqual(last["cards"][0], {"type": "heading", "heading": head, "icon": "mdi:shield-check-outline"})
            self.assertIn("repository=viertelstunden-waechter", text)    # straight into the marketplace
            self.assertIn("my.home-assistant.io/redirect/hacs_repository/", text)   # the link stays as it is
            self.assertIn("[Marketplace](https://my.home-assistant.io/", text)      # the visible text says "Marketplace" (28.11.2026)
            self.assertNotIn("HACS", text.replace("redirect/hacs_repository", ""))
            self.assertNotIn("hacs", text.replace("redirect/hacs_repository", "").lower())
            self.assertIn("aiwhatelse.eu/spitzenwaechter", text)
            self.assertIn(after, text)
            for v in views[1:]:
                self.assertNotIn("Viertelstunden-Wächter", json.dumps(v, ensure_ascii=False))   # only once, in the overview
        for state in (True, None):                                       # installed, or not known: no card
            self.assertNotIn("Passt dazu", json.dumps(build_views(car, "de", waechter=state), ensure_ascii=False))


class InstalledTests(unittest.TestCase):
    """'Goes well with': the peak guard counts as installed only with a loaded config entry. A disabled entry or one that failed
    to set up does nothing, so the card stays."""

    class State(Enum):   # like homeassistant.config_entries.ConfigEntryState
        LOADED = "loaded"
        NOT_LOADED = "not_loaded"
        SETUP_ERROR = "setup_error"
        SETUP_RETRY = "setup_retry"

    def entries(self, *states):
        return [SimpleNamespace(state=s) for s in states]

    def test_only_a_loaded_entry_counts(self):
        S = self.State
        self.assertFalse(is_installed([]))
        self.assertFalse(is_installed(None))
        self.assertFalse(is_installed(self.entries(S.NOT_LOADED)))          # disabled
        self.assertFalse(is_installed(self.entries(S.SETUP_ERROR, S.SETUP_RETRY)))
        self.assertTrue(is_installed(self.entries(S.NOT_LOADED, S.LOADED)))
        self.assertTrue(is_installed(self.entries("loaded")))
        self.assertFalse(is_installed([SimpleNamespace()]))                   # no state at all

    def test_the_dashboard_service_uses_it(self):
        src = (Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen" / "__init__.py").read_text(encoding="utf-8")
        self.assertIn('waechter=is_installed(hass.config_entries.async_entries("viertelstunden_waechter"))', src)
        self.assertNotIn('bool(hass.config_entries.async_entries("viertelstunden_waechter"))', src)



class PlanProposalTests(unittest.TestCase):
    """A wallbox with a "next trip" mode decides itself when to charge: the plan card says the windows are a proposal."""

    def test_the_note_is_in_the_shipped_dashboard_in_both_languages(self):
        for lang, word in (("de", "Vorschlag"), ("en", "proposal")):
            text = json.dumps(build_views([{"name": "Car", "ids": ids("car")}], lang), ensure_ascii=False)
            self.assertIn(word, text)
            self.assertIn("'wallbox_decides'", text)   # only shown for such a wallbox (attribute of the plan sensor)


class ReadyCardTests(unittest.TestCase):
    """The card "Ready to switch?" (0.10.2): for a next-trip wallbox the departures instead of the comparison with the wallbox."""

    TRIP = [{"key": "trips", "ok": True, "value": 6, "need": 6}, {"key": "departures", "ok": False, "value": 6, "need": 7},
            {"key": "departure_target", "ok": False, "value": 100, "need": 80, "count": 6, "min": 7, "reached": 6}]
    MODE = [{"key": "trips", "ok": True, "value": 6, "need": 6}, {"key": "compare_days", "ok": True, "value": 9, "need": 7},
            {"key": "agree", "ok": False, "value": 70, "need": 80}]

    @staticmethod
    def _card(lang):
        views = build_views([{"name": "Car", "ids": ids("car")}], lang)
        return [c["content"] for v in views for s in v.get("sections", []) for c in s.get("cards", [])
                if c.get("type") == "markdown" and "a.checks" in c.get("content", "")][0]

    def _render(self, lang, attrs, state="learning"):
        """Like Home Assistant: a missing check is an undefined (falsy) value, not an error; everything else as in WeekPreviewTests."""
        jinja2 = _jinja2()
        from datetime import datetime

        ent = type("E", (), {"attributes": attrs, "state": state})()

        class States:
            def __call__(self, eid):
                return state

            def __getattr__(self, domain):
                return type("D", (), {"__getattr__": lambda self, name: ent})()

        env = jinja2.Environment(undefined=jinja2.Undefined)
        env.filters.update(as_datetime=datetime.fromisoformat, as_local=lambda v: v)
        return env.from_string(self._card(lang)).render(states=States(), state_attr=lambda e, a: None)

    def test_trip_lines_without_chart(self):
        for lang, words in (("de", ("⏳ Abfahrten gemessen: 6 / 7 Abfahrten", "⏳ Ziel zur Abfahrt erreicht: 6 von 7 Abfahrten",
                                    "voraussichtlich ab **11.11.**")),
                            ("en", ("⏳ Departures measured: 6 / 7 departures", "⏳ Target reached at departure: 6 of 7 departures"))):
            text = self._render(lang, {"checks": self.TRIP, "wallbox_control": "trip", "estimate": "2026-11-11"})
            for w in words:
                self.assertIn(w, text)
            self.assertNotIn("Tage mit Vergleich", text)
            self.assertNotIn("None", text)

    def test_trip_share_and_too_often_missed(self):
        checks = [self.TRIP[0], {"key": "departures", "ok": True, "value": 12, "need": 7},
                  {"key": "departure_target", "ok": False, "value": 75, "need": 80, "count": 12, "min": 7, "reached": 9}]
        text = self._render("de", {"checks": checks, "wallbox_control": "trip", "estimate": None})
        self.assertIn("⏳ Ziel zur Abfahrt erreicht: 75 % · ab 80 %", text)
        self.assertIn("zur Abfahrt noch zu oft nicht so voll wie geplant", text)
        self.assertNotIn("Entscheidungen passen", text)

    def test_trip_ready_text(self):
        checks = [self.TRIP[0], {"key": "departures", "ok": True, "value": 7, "need": 7},
                  {"key": "departure_target", "ok": True, "value": 85, "need": 80, "count": 7, "min": 7, "reached": 6}]
        for lang, word in (("de", "oft genug so voll wie geplant"), ("en", "as full as planned often enough")):
            text = self._render(lang, {"checks": checks, "wallbox_control": "trip", "chart": "<svg/>"}, "ready")
            self.assertIn(word, text)
            self.assertNotIn("Ziel zur Abfahrt erreicht:", text)   # the chart shows the lines

    def test_other_wallboxes_as_before(self):
        text = self._render("de", {"checks": self.MODE, "wallbox_control": "mode", "estimate": None})
        self.assertIn("✅ Tage mit Vergleich (Lernmodus): 9 / 7 Tage", text)
        self.assertIn("⏳ Gleich entschieden: 70 / 80 %", text)
        self.assertIn("Die Entscheidungen passen noch nicht gut genug", text)
        ready = self._render("de", {"checks": self.MODE, "wallbox_control": "mode"}, "ready")
        self.assertIn("Plugwhen hat oft genug gleich entschieden wie die Wirklichkeit", ready)
        self.assertNotIn("Abfahrten", text + ready)

    def test_the_charging_current_found_or_not(self):
        """V2 (0.11.0): what Plugwhen finds as the current setting of the wallbox, only shown."""
        cur = {"mode": "select.wb", "current": "number.wattpilot_91078174_max_ladestrom", "current_kind": "number",
               "current_min": 6, "current_max": 16, "current_step": 1, "current_source": "guard"}
        text = self._render("de", {"checks": self.TRIP, "wallbox_control": "trip", "wallbox_entities": cur})
        self.assertIn("**Ladestrom:** gefunden (Zahl, 6 bis 16 A, wie beim Wächter) · _nur angezeigt", text)
        sel = {"current": "select.x", "current_kind": "select", "current_min": 6, "current_max": 16, "current_source": "device"}
        text = self._render("en", {"checks": self.MODE, "wallbox_control": "buttons", "wallbox_entities": sel})
        self.assertIn("**Charging current:** found (list, 6 to 16 A) · _only shown", text)
        self.assertIn("**Ladestrom:** nicht gefunden", self._render("de", {"checks": self.MODE, "wallbox_control": "mode",
                                                                            "wallbox_entities": {"mode": "select.wb"}}))
        self.assertNotIn("Ladestrom", self._render("de", {"checks": self.MODE, "wallbox_control": None}))   # no wallbox: no line
        self.assertNotIn("Ladestrom", self._render("de", {"checks": self.MODE}))   # an older state

    def test_the_charging_current_with_the_switch(self):
        """H (0.11.0): with the switch "charging current to plan" on, the line says Plugwhen sets it in grid windows."""
        cur = {"mode": "select.wb", "current": "number.wattpilot_91078174_max_ladestrom", "current_kind": "number",
               "current_min": 6, "current_max": 16, "current_step": 1, "current_source": "guard", "current_ambiguous": False}
        text = self._render("de", {"checks": self.TRIP, "wallbox_control": "trip", "wallbox_entities": cur})
        self.assertIn("nur mit dem Schalter „Ladestrom zur Planung“", text)
        text = self._render("de", {"checks": self.TRIP, "wallbox_control": "trip", "wallbox_entities": cur, "current_plan": True})
        self.assertIn("Plugwhen stellt ihn im Netzfenster auf die geplante Leistung", text)
        self.assertNotIn("nur angezeigt", text)
        text = self._render("en", {"checks": self.TRIP, "wallbox_control": "trip", "wallbox_entities": cur, "current_plan": True})
        self.assertIn("Plugwhen sets it to the planned power in grid windows", text)
        amb = {**cur, "current_source": "device", "current_ambiguous": True}
        text = self._render("de", {"checks": self.TRIP, "wallbox_control": "trip", "wallbox_entities": amb, "current_plan": True})
        self.assertIn("mehrere gefunden", text)
        self.assertNotIn("Plugwhen stellt ihn im Netzfenster", text)


class WeekPreviewTests(unittest.TestCase):
    """The text next to the look-ahead chart (0.10.2: the week preview table is gone, its columns are chips in the week chart)."""

    HORIZON = {"status": "ok", "days": [
        {"departure": "2026-11-23T07:30:00+01:00", "window_start": "2026-11-22T17:00:00+01:00", "need_kwh": 0.0,
         "latest_start": None, "latest_start_pref": None, "sun_direct_kwh": 0.0, "precharge_kwh": 0.0, "grid_kwh": 0.0},
        {"departure": "2026-11-24T07:30:00+01:00", "window_start": "2026-11-23T17:30:00+01:00", "need_kwh": 8.4,
         "latest_start": "2026-11-24T06:43:00+01:00", "latest_start_pref": "2026-11-24T05:10:00+01:00",
         "sun_direct_kwh": 0.0, "precharge_kwh": 2.0, "grid_kwh": 6.4},
        {"departure": "2026-11-25T07:30:00+01:00", "window_start": "2026-11-24T16:00:00+01:00", "need_kwh": 3.1,
         "latest_start": "2026-11-25T07:13:00+01:00", "latest_start_pref": None, "sun_direct_kwh": 3.1, "precharge_kwh": 0.0, "grid_kwh": 0.0},
    ], "precharge": [{"window_start": "2026-11-22T17:00:00+01:00", "sun_from": "2026-11-23T10:00:00+01:00",
                      "sun_to": "2026-11-23T13:00:00+01:00", "kwh": 2.0, "for_departure": "2026-11-24T07:30:00+01:00"}]}

    @staticmethod
    def _card(lang: str) -> str:
        views = build_views([{"name": "Car", "ids": ids("car")}], lang)
        md = [c["content"] for s in views[1]["sections"] for c in s["cards"] if c["type"] == "markdown" and "'horizon'" in c["content"]]
        return md

    @staticmethod
    def _render(content: str, attrs: dict, state: str = "charge") -> str:
        jinja2 = _jinja2()
        from datetime import datetime

        ent = type("E", (), {"attributes": attrs, "state": state})()

        class States:
            def __call__(self, eid):
                return state

            def __getattr__(self, domain):
                return type("D", (), {"__getattr__": lambda self, name: ent})()

        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters.update(as_datetime=datetime.fromisoformat, as_local=lambda v: v)
        return env.from_string(content).render(states=States(), state_attr=lambda e, a: None)

    def test_no_markdown_table_in_the_dashboard(self):
        """0.10.2: no card is a markdown table any more; the week preview's columns (plug in from, wallbox start) are time chips
        in the week chart, the sun share and the sources have bars and a list with status signs."""
        for lang in ("de", "en"):
            views = build_views([{"name": "Car", "ids": ids("car")}], lang)
            for v in views:
                for sec in v["sections"]:
                    for c in sec["cards"]:
                        for inner in c.get("cards", [c]):
                            self.assertNotIn("|---", json.dumps(inner), (lang, v["path"]))
        section = build_views([{"name": "Car", "ids": ids("car")}], "de")[1]["sections"][0]
        self.assertEqual(len(section["cards"]), 5)   # heading, week chart, sun charging plan (0.11.0), departures text, basis
        self.assertEqual(len(self._card("de")), 1)

    def test_departures_text(self):
        text = self._render(self._card("de")[0], {"horizon": dict(self.HORIZON, first_need=None, trips_looked_at=3)})
        self.assertIn("Tage", text)
        self.assertNotIn("|", text)
        self.assertIn("Mit Sonne vorladen", text)

    def test_without_a_look_ahead_a_short_note(self):
        for lang, none, no_need in (("de", "Noch keine Vorschau", "kein Laden nötig"), ("en", "No preview yet", "No charging is needed")):
            card = self._card(lang)[0]
            for attrs in ({}, {"horizon": None}, {"horizon": {"status": "unknown_soc", "days": []}}):
                text = self._render(card, attrs)
                self.assertIn(none, text, attrs)
                self.assertNotIn("|", text)
            self.assertIn(no_need, self._render(card, {"horizon": {"status": "no_need", "days": self.HORIZON["days"][:1]}}))
            self.assertEqual(self._render(card, {}, "unavailable"), "")   # right after a restart: nothing at all


class SourcesListTests(unittest.TestCase):
    """0.10.2: 'Where the data come from' is a list with a status sign each (no table); entity ids stay complete text."""

    SOURCES = {"soc": {"from": "sensor", "entity": "sensor.car_soc"}, "odometer": {"from": "none"},
               "plugged": {"from": "evcc"}, "charging": {"from": "sensor", "entity": "binary_sensor.car_charging"},
               "wallbox_energy": {"from": "sensor", "entity": "sensor.wb_total"},
               "departure": {"from": "calendar", "entity": "calendar.trips"}, "plan": "recommendation",
               "evcc": {"address": "guard", "vehicle": "ioniq", "ok": False, "error": "x"}, "taken_from": ["guard"]}

    @staticmethod
    def _card(lang):
        views = build_views([{"name": "Car", "ids": ids("car")}], lang)
        return [c["content"] for v in views for s in v["sections"] for c in s["cards"] if c.get("type") == "markdown"
                and ".get('sources')" in c.get("content", "")][0]

    def test_list_with_status_signs(self):
        de = WeekPreviewTests._render(self._card("de"), {"sources": self.SOURCES})
        for line in ("- ✓ **Ladestand:** Sensor `sensor.car_soc`", "- ⚠ **Kilometerstand:** nicht bekannt",
                     "- ✓ **Angesteckt:** evcc (Ladepunkt)", "- ✓ **Abfahrt:** Kalender `calendar.trips`", "- ⓘ **Ladeplan:**",
                     "- ✕ **evcc:**", "· ioniq ·", "- ⓘ **Eingerichtet mit Werten aus:**"):
            self.assertIn(line, de)
        self.assertNotIn("|", de)
        self.assertNotIn("None", de)
        en = WeekPreviewTests._render(self._card("en"), {"sources": dict(self.SOURCES, evcc=None, plan="executed")})
        self.assertIn("- ✓ **Departure:** calendar `calendar.trips`", en)
        self.assertNotIn("evcc:**", en)
        self.assertIn("- ✓ **", en)

    def test_partial_and_missing(self):
        card = self._card("de")
        self.assertEqual(WeekPreviewTests._render(card, {}).strip(), "")
        text = WeekPreviewTests._render(card, {"sources": {"plan": "executed"}})   # an older state with fewer keys: no error
        self.assertIn("⚠ **Ladestand:** nicht bekannt", text)
        self.assertEqual(WeekPreviewTests._render(card, {"sources": self.SOURCES}, "unavailable"), "")


class WallboxStartTests(unittest.TestCase):
    """0.10.2: a next-trip wallbox starts by itself; its expected start is shown next to Plugwhen's latest start (display only)."""

    @staticmethod
    def _plan_card(lang):
        views = build_views([{"name": "Car", "ids": ids("car")}], lang)
        return [c["content"] for s in views[2]["sections"] for c in s["cards"] if c["type"] == "markdown" and "'wallbox_decides'" in c["content"] and "'chart')" in c["content"]][0]

    def _render(self, content, attrs):
        jinja2 = _jinja2()
        from datetime import datetime

        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters.update(as_datetime=datetime.fromisoformat, as_local=lambda v: v, urlencode=lambda v: v)
        return env.from_string(content).render(state_attr=lambda e, a: attrs.get(a))

    def test_plan_note(self):
        card = self._plan_card("de")
        learned = {"wallbox_decides": True, "wallbox_start": {"assumed_kw": 7.6, "charges": 7, "needed": 3,
                                                              "expected_start": "2026-11-21T08:33:00+01:00"}}
        self.assertIn("Die Wallbox rechnet mit etwa 7.6 kW und beginnt voraussichtlich 08:33.", self._render(card, learned))
        few = {"wallbox_decides": True, "wallbox_start": {"assumed_kw": None, "charges": 1, "needed": 3, "expected_start": None}}
        self.assertIn("noch zu wenige Ladungen im Abfahrtsmodus (1/3).", self._render(card, few))
        self.assertNotIn("rechnet", self._render(card, {"wallbox_decides": True, "wallbox_start": None}))
        self.assertEqual(self._render(card, {}), "")
        self.assertIn("plans with about 7.6 kW", self._render(self._plan_card("en"), learned))


class SunShareCardTests(unittest.TestCase):
    """0.10.2: the card 'Sun share of charging' in the details (tab Details, section sun): always visible, strictly rendered."""

    OK = {"status": "ok", "can_measure": True, "charges": 3, "log_days": 12,
          "last": {"s": "2026-11-21T10:00:00+01:00", "e": "2026-11-21T12:00:00+01:00", "kwh": 4.0, "sun_kwh": 1.0, "grid_kwh": 3.0, "sun_pct": 25},
          "week": {"days": 7, "charges": 3, "kwh": 18.0, "measured": 2, "sun_kwh": 5.0, "grid_kwh": 5.0, "sun_pct": 50},
          "month": {"days": 30, "charges": 4, "kwh": 28.0, "measured": 3, "sun_kwh": 15.0, "grid_kwh": 5.0, "sun_pct": 75},
          "windows": [{"d": "2026-11-21", "f": "2026-11-21T10:00:00+01:00", "t": "2026-11-21T14:00:00+01:00", "plan": 5.4, "ist": 0.71,
                       "ratio": 0.13, "pv": 4.8, "house_kw": 1.02, "cov": 1.0}]}

    @staticmethod
    def _card(lang):
        views = build_views([{"name": "Car", "ids": ids("car")}], lang)
        found = [c for v in views for s in v["sections"] for c in s["cards"] if c.get("type") == "markdown" and "car_sun_share" in c.get("content", "")
                 and not c.get("content", "").startswith("{% set c = state_attr(")]   # 0.10.2: the chart has a card of its own
        return found

    def test_chart_cards_that_can_be_empty_are_hidden_while_there_is_no_chart(self):
        """22.11.2026: a chart card without its attribute (no charge measured yet) drew an empty box. Every markdown card that only
        shows a chart is hidden while it has no content."""
        views = build_views([{"name": "Car", "ids": ids("car")}], "de")

        def walk(node):
            if isinstance(node, dict):
                if node.get("type") == "markdown" and str(node.get("content", "")).startswith("{% set c = state_attr("):
                    yield node
                for v in node.values():
                    yield from walk(v)
            elif isinstance(node, list):
                for v in node:
                    yield from walk(v)

        cards = list(walk(views))
        self.assertGreaterEqual(len(cards), 8)
        for c in cards:
            self.assertIs(c.get("show_empty"), False, c["content"][:80])

    def test_reserve_tile_is_named_after_what_the_reserve_means(self):
        """22.11.2026: the tile said "Reserve beim Losfahren" although the default is the reserve that is left AFTER the trip."""
        def tile_names(mode):
            v = {"name": "Car", "ids": ids("car")}
            if mode is not None:
                v["reserve_mode"] = mode
            text = json.dumps(build_views([v], "de"), ensure_ascii=False)
            return "Reserve nach der Fahrt" in text, "Reserve beim Losfahren" in text
        self.assertEqual(tile_names(None), (True, False))            # the default
        self.assertEqual(tile_names("after_trip"), (True, False))
        self.assertEqual(tile_names("at_departure"), (False, True))
        text_en = json.dumps(build_views([{"name": "Car", "ids": ids("car")}], "en"))
        self.assertIn("Reserve after the trip", text_en)

    def test_one_card_in_the_details_that_stays_visible(self):
        views = build_views([{"name": "Car", "ids": ids("car")}], "de")
        details = json.dumps(views[2])
        self.assertIn("car_sun_share", details)
        self.assertNotIn("car_sun_share", json.dumps(views[0]))
        cards = self._card("de")
        self.assertEqual(len(cards), 1)
        self.assertIsNot(cards[0].get("show_empty"), False)

    @staticmethod
    def _render_missing(content):
        """The sensor does not exist (yet): `states.sensor.x` is None."""
        jinja2 = _jinja2()

        class States:
            def __call__(self, eid):
                return "unknown"

            def __getattr__(self, domain):
                return type("D", (), {"__getattr__": lambda self, name: None})()

        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        return env.from_string(content).render(states=States(), state_attr=lambda e, a: None)

    def test_lines_without_data(self):
        """0.10.2: no charge yet and no measurement each show a short line instead of an empty (hidden) card."""
        texts = {"de": ("**Sonnenanteil beim Laden:** Noch keine Ladung gemessen. Der Sonnenanteil erscheint nach der nächsten Ladung.",
                        "**Sonnenanteil beim Laden:** keine Messung, es fehlt die PV- oder die Netzleistung. Einstellbar in den "
                        "Einstellungen von Plugwhen unter „PV-Leistung“ und „Netzleistung“."),
                 "en": ("**Sun share of charging:** No charge measured yet. The sun share appears after the next charge.",
                        "**Sun share of charging:** no measurement, the PV or the grid power is missing. To be set in the settings "
                        "of Plugwhen under “PV power” and “Grid power”.")}
        for lang, (wait, none) in texts.items():
            content = self._card(lang)[0]["content"]
            render = WeekPreviewTests._render
            self.assertEqual(render(content, {"status": "no_data", "can_measure": True}, "unknown"), wait)
            self.assertEqual(render(content, {"status": "no_data", "can_measure": None}, "unknown"), wait)
            for attrs in ({}, {"restored": True}, {"status": "no_data"}):
                self.assertEqual(render(content, attrs, "unknown"), wait, attrs)
            self.assertEqual(render(content, {"status": "no_measurement", "can_measure": False}, "unknown"), none)
            self.assertEqual(render(content, {"status": "no_measurement", "can_measure": True, "charges": 2}, "unknown"), none)
            self.assertEqual(render(content, {"status": "no_data", "can_measure": False}, "unknown"), none)
            self.assertEqual(self._render_missing(content), "")
            self.assertEqual(render(content, {"status": "no_data", "can_measure": True}, "unavailable"), "")

    def test_render(self):
        for lang, title, none in (("de", "Sonnenanteil beim Laden", "keine Messung"), ("en", "Sun share of charging", "no measurement")):
            content = self._card(lang)[0]["content"]
            ok = WeekPreviewTests._render(content, self.OK, "25")
            self.assertNotIn(title, ok)                    # the heading of the section and the chart carry it
            self.assertNotIn("|", ok)                      # 0.10.2: the bars of the chart card show the numbers
            self.assertIn("5.4 kWh", ok)
            self.assertIn("0.71 kWh (0.13)", ok)
            self.assertIn("12", ok)
            self.assertIn(none, WeekPreviewTests._render(content, {"status": "no_measurement"}, "unknown"))
            self.assertEqual(WeekPreviewTests._render(content, self.OK, "unavailable"), "")

            # an older or partial state: no error
            partial = {"status": "ok", "last": None, "week": None, "month": {}, "windows": [{"f": None}]}
            self.assertIn("0 ", WeekPreviewTests._render(content, partial, "unknown"))   # only the note with the log days


class MissingSensorTests(unittest.TestCase):
    """18.11.2026: right after a restart the dashboard drew before the sensors were back - 'None' has no attribute 'attributes'
    in the log. Every attribute access must be safe while the entity does not exist."""

    def test_no_bare_attribute_access(self):
        import re

        ids = {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}
        text = json.dumps(build_views([{"name": "Car", "ids": ids}], "de"))
        bare = [m.group(0) for m in re.finditer(r"states\.([a-z_]+\.[a-z0-9_]+)\.attributes(?! if states\.\1 else)", text)]
        self.assertEqual(bare, [])


    def test_cards_wait_for_their_sensors(self):
        text = json.dumps(build_views([{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}], "de"))
        self.assertIn("{% if states.sensor.car_charge_plan", text)

    @staticmethod
    def _cards():
        out = []

        def walk(x):
            if isinstance(x, dict):
                if x.get("type") == "markdown":
                    out.append(x["content"])
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(build_views([{"name": "Car", "ids": {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}}], "de"))
        return out

    @staticmethod
    def _render(content: str, state: str, attrs: dict) -> str:
        """Strictly, like the frontend: every entity has `state` and `attrs`."""
        jinja2 = _jinja2()

        ent = type("E", (), {"attributes": attrs, "state": state})()

        class States:
            def __call__(self, eid):
                return state

            def __getattr__(self, domain):
                return type("D", (), {"__getattr__": lambda self, name: ent})()

        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters.update(as_datetime=lambda v: v, as_local=lambda v: v)
        return env.from_string(content).render(states=States(), state_attr=lambda e, a: None)

    def test_learning_cards_render_while_the_sensors_are_unavailable(self):
        """Right after a restart a sensor is 'unavailable': the entity exists, its own attributes do not. The learning check
        (coverage, gain points, days, departure), the charging habit, the calibration line and the would-switch line render
        strictly without an UndefinedError; numbers only appear once the attributes are there."""
        _jinja2()   # before the loop: its broad except would turn the skip into a failure
        cards = self._cards()
        picks = {name: [c for c in cards if word in c] for name, word in (
            ("learning_check", "**Kilometer:**"), ("habit", "Ladegewohnheit"), ("calibration", "Ladeverluste"),
            ("would_switch", "Probelauf aus"))}
        for name, found in picks.items():
            self.assertEqual(len(found), 1, name)
        restored = {"restored": True, "friendly_name": "Car"}   # what Home Assistant keeps of an entity that is not back yet
        # 'unavailable' is held back by the gate of _wait_for_sensors; 'unknown' with attributes missing reaches the template itself
        for state in ("unavailable", "unknown"):
            for attrs in (restored, {}):
                for name, (content,) in picks.items():
                    try:
                        text = self._render(content, state, attrs)
                    except Exception as e:  # noqa: BLE001 - jinja2.UndefinedError and anything else the template raises
                        self.fail(f"{name} ({state}): {type(e).__name__}: {e}")
                    if name in ("learning_check", "calibration") or state == "unavailable":
                        self.assertEqual(text, "", f"{name} ({state})")
                if state == "unknown":
                    self.assertEqual(self._render(picks["habit"][0], state, attrs),
                                     "Noch zu wenig Daten für die Ladegewohnheit (28 Tage nötig).")

    def test_every_card_waits_while_its_sensors_are_unavailable(self):
        """Review 20.11.2026: the status line (soc), readiness (checks), trips (trip_calendar), look-ahead (horizon) and sources
        read attributes without a guard. Every card that reads attributes renders nothing while a sensor is 'unavailable'."""
        _jinja2()   # before the loop: its broad except would turn the skip into a failure
        gated = [c for c in self._cards() if c.startswith("{% if states.")]
        for word in ("at.soc", "a.checks", "a.trip_calendar", "a.get('horizon')", ".get('sources')"):   # the five are all behind the gate
            self.assertTrue([c for c in gated if word in c], word)
        self.assertGreaterEqual(len(gated), 9)
        for attrs in ({}, {"restored": True, "friendly_name": "Car"}):
            for content in gated:
                try:
                    self.assertEqual(self._render(content, "unavailable", attrs), "", content[:100])
                except Exception as e:  # noqa: BLE001 - jinja2.UndefinedError and anything else the template raises
                    self.fail(f"{type(e).__name__}: {e} | {content[:100]}")

    def test_an_available_sensor_shows_the_card_as_before(self):
        cards = self._cards()
        for word, state, attrs in (
                ("**Kilometer:**", "reserve_enough", {"days": 40, "coverage_reserve_pct": 80, "coverage_learned_pct": 82,
                                                      "gain_points": 2, "ready_early_pct": 90, "ready_median_pct": 70}),
                ("**Ziel bei Abfahrt:**", "charge", {"soc": 30, "plugged": True, "target_soc": 75.7, "range_km": 146.0,
                                                     "reachable": True})):
            content = [c for c in cards if word in c][0]
            inner = content[content.index("%}") + 2:-len("{% endif %}")]   # the card without the gate
            text = self._render(content, state, attrs)
            self.assertIn(word, text)
            self.assertEqual(text, self._render(inner, state, attrs))

    def test_learning_check_still_shows_its_numbers(self):
        lc = [c for c in self._cards() if "**Kilometer:**" in c][0]
        full = {"days": 40, "coverage_reserve_pct": 80, "coverage_learned_pct": 82, "gain_points": 2,
                "ready_early_pct": 90, "ready_median_pct": 70}
        same = self._render(lc, "reserve_enough", full)
        self.assertIn("(80 → 82 %)", same)
        self.assertIn("an 90 Prozent der Tage rechtzeitig fertig gewesen, bis zur üblichen nur an 70 %.", same)
        self.assertIn("wären 12 Prozentpunkte", self._render(lc, "learning_helps", {**full, "gain_points": 12}))
        self.assertIn("Zur Abfahrt gibt es noch keine Aussage.",
                      self._render(lc, "little", {**full, "ready_early_pct": None, "ready_median_pct": None}))
        self.assertIn("geprüft wurden 5 Tage, nötig sind 21.", self._render(lc, "too_little_data", {"days": 5}))


if __name__ == "__main__":
    unittest.main()


class TodayWeekCardTests(unittest.TestCase):
    """0.10.2: the tabs Today and Week. Every new card renders strictly (like the frontend) with full, partial and missing data
    and while its sensors are unavailable, in German and English."""

    TODAY = {"kind": "later", "title": "Heute nicht anstecken – Dienstagnacht laden", "text": "Mo ca. **27 km**, abends noch **47 %**.",
             "soc": 59, "range_km": 190, "at": "2026-11-22T12:57:00+01:00", "fill_alt": "Ladestand 59 %, Ziel 90 % [x]",
             "way_alt": "Zeitstrahl", "week_alt": "7 Tage"}

    @staticmethod
    def _cards(lang, path):
        views = build_views([{"name": "Car", "ids": ids("car")}], lang)
        view = [v for v in views if v["path"] == path][0]
        return [c for s in view["sections"] for c in s["cards"]]

    @staticmethod
    def _render(content, attrs, state="planned", states_map=None):
        jinja2 = _jinja2()
        from datetime import datetime

        ent = type("E", (), {"attributes": attrs, "state": state})()

        class States:
            def __call__(self, eid):
                return (states_map or {}).get(eid, state)

            def __getattr__(self, domain):
                return type("D", (), {"__getattr__": lambda self, name: ent})()

        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters.update(as_datetime=datetime.fromisoformat, as_local=lambda v: v, urlencode=lambda v: v)
        return env.from_string(content).render(states=States(), state_attr=lambda e, a: attrs.get(a))

    def test_tabs_and_order(self):
        for lang, today_h, week_h in (("de", "Was heute zu tun ist", "Die Woche"), ("en", "What to do today", "The week")):
            views = build_views([{"name": "Car", "ids": ids("car")}], lang)
            self.assertEqual(views[0]["sections"][0]["cards"][0]["heading"], today_h)          # what to do today first
            self.assertEqual(views[1]["sections"][0]["cards"][0]["heading"], week_h)
            heads = [c.get("heading") for v in views for s in v["sections"] for c in s["cards"] if c["type"] == "heading"]
            for kept in (("Plan für evcc", "Bereit zum Schalten?", "Letzte Hinweise", "Eingetragene Fahrten", "Ladeplan",
                          "Woher die Daten kommen", "Einstellungen", "Potenzial", "Lernmodus", "Lernen und Lernstand",
                          "Ladeplan und Wallbox", "Quellen und evcc", "Steckzeiten", "Wann lädst du?") if lang == "de"
                         else ("Plan for evcc", "Learning and what was learned")):
                self.assertIn(kept, heads)   # nothing is lost, only moved

    def test_today_has_few_cards(self):
        """0.10.2, not overloaded: Today has what to do, the next departure, the way to it and the messages."""
        for lang in ("de", "en"):
            views = build_views([{"name": "Car", "ids": ids("car")}], lang)
            cards = [c for s in views[0]["sections"] for c in s["cards"] if c["type"] != "heading"]
            self.assertLessEqual(len(cards), 5)
            self.assertTrue(any("'next_chart'" in c.get("content", "") for c in cards))
            self.assertTrue(any("'way_chart'" in c.get("content", "") for c in cards))

    def test_next_departure_chart_and_the_line_of_an_older_state(self):
        card = [c["content"] for c in self._cards("de", "plugwhen") if "'next_chart'" in c.get("content", "")][0]
        self.assertEqual(self._render(card, {"next_chart": "<svg/>", "next_alt": "Morgen laden nötig [x]"}),
                         "![Morgen laden nötig (x)](data:image/svg+xml;utf8,<svg/>)")
        old = self._render(card, {"soc": 86.0, "plugged": True, "target_soc": 69.8, "range_km": 158.4})
        self.assertIn("**Ladestand jetzt:** 86.0 %", old)          # without the chart (older state): the line as before

    def test_today_card_renders_full_partial_and_empty(self):
        for lang in ("de", "en"):
            cards = self._cards(lang, "plugwhen")
            left, right = cards[1]["content"], cards[1]["content"]
            full = {"today": self.TODAY, "wallbox_decides": False, "evcc_plan": None, "safety_check": None}
            text = self._render(left, full, states_map={"select.car_mode": "learn"})
            self.assertIn("## Heute nicht anstecken – Dienstagnacht laden", text)
            self.assertIn("**27 km**", text)
            self.assertIn("Lernmodus" if lang == "de" else "Learn mode", text)
            safety = self._render(left, {**full, "safety_check": {"reason": "stall"}}, states_map={"select.car_mode": "direct"})
            self.assertIn("**" + ("Sicherheitsprüfung" if lang == "de" else "Safety check"), safety)
            for attrs in ({}, {"today": None}, {"today": {"soc": None}}, {"restored": True}):
                self.assertEqual(self._render(left, attrs).strip(), "")
                self.assertEqual(self._render(right, attrs).strip(), "")
            partial = {"today": {"title": "X", "soc": 40}}
            self.assertIn("## X", self._render(left, partial))
            self.assertNotIn("None", self._render(right, partial))
            for content in (left, right):
                self.assertEqual(self._render(content, full, "unavailable"), "")

    def test_charts_with_alt_text(self):
        cards = self._cards("de", "plugwhen")
        way = [c["content"] for c in cards if c["type"] == "markdown" and "'way_chart'" in c["content"]][0]
        attrs = {"way_chart": "<svg/>", "way_alt": "Zeitstrahl bis Di [x]"}
        self.assertEqual(self._render(way, attrs), "![Zeitstrahl bis Di (x)](data:image/svg+xml;utf8,<svg/>)")
        self.assertEqual(self._render(way, {}), "")
        self.assertEqual(self._render(way, {"way_chart": "<svg/>"}), "![](data:image/svg+xml;utf8,<svg/>)")

    def test_basis_line(self):
        for lang, words in (("de", ("Grundlagen", "Fahrprofil aus 91 Tagen", "21.0 kWh/100 km (gelernt) bei 3 °C", "Ladeverlust 13 % (gemessen)",
                                    "Sonnenprognose × 0.98", "Abzug fürs Haus 0.8 kW", "Grenze für mehrere Tage 80 %")),
                            ("en", ("Basis", "driving profile from 91 days", "charging loss 13 % (measured)"))):
            basis = [c["content"] for c in self._cards(lang, "woche") if c["type"] == "markdown" and "consumption_kwh_per_km" in c["content"]][0]
            full = {"history_days": 91, "consumption_kwh_per_km": 0.21, "consumption_learned": True, "departure_temp_c": 3.2,
                    "efficiency": 0.87, "efficiency_learned": True, "solar_factor": 0.98, "solar_deduct_kw": 0.8}
            text = self._render(basis, full, states_map={"number.car_daily_cap": "80.0"})
            for w in words:
                self.assertIn(w, text)
            self.assertNotIn("None", text)
            self.assertEqual(self._render(basis, {}, states_map={"number.car_daily_cap": "unavailable"}), "")
            self.assertIn("Fahrprofil" if lang == "de" else "driving profile", self._render(basis, {"history_days": 5}))
            self.assertEqual(self._render(basis, full, "unavailable"), "")

    def test_every_new_card_renders_in_both_languages_with_no_data(self):
        _jinja2()   # before the loop: its broad except would turn the skip into a failure
        for lang in ("de", "en"):
            for path in ("plugwhen", "woche"):
                for c in self._cards(lang, path):
                    new = ("'today'", "consumption_kwh_per_km", "'fill_chart'", "'way_chart'", "'week_chart'")
                    if c["type"] != "markdown" or not any(w in c["content"] for w in new):
                        continue
                    for state in ("unknown", "unavailable"):
                        try:
                            self._render(c["content"], {}, state)
                        except Exception as e:  # noqa: BLE001
                            self.fail(f"{lang} {path} {state}: {type(e).__name__}: {e} | {c['content'][:120]}")


class FeedbackReleaseCountsTest(unittest.TestCase):
    """0.11.0: the card 'Feedback and data sharing' says that with 'Share anonymous data' the weekly sum per reason of the
    charging current give-back goes along (only reasons and numbers, no times)."""

    def test_release_counts_hint(self):
        from dashboard import feedback_section
        ids_ = {"feedback_text": "text.f", "feedback_send": "button.f", "share_usage": "switch.s"}
        for lang, needles in (("de", ("Anonyme Daten teilen", "ab 0.11.0", "Rückgaben des Ladestroms je Grund",
                                      "nur Gründe und Zahlen", "ohne Zeitpunkte")),
                              ("en", ("Share anonymous data", "from 0.11.0", "give-backs of the charging current per reason",
                                      "only reasons and numbers", "no times"))):
            with self.subTest(lang=lang):
                text = json.dumps(feedback_section(ids_, lang), ensure_ascii=False)
                for n in needles:
                    self.assertIn(n, text)


class FeedbackContactTest(unittest.TestCase):
    """0.11.0: the card 'Feedback and data sharing' says what the voluntary contact is for: follow-up questions and an answer,
    only for that, never passed on or published, without it no answer."""

    def test_contact_hint(self):
        from dashboard import feedback_section
        ids_ = {"feedback_text": "text.f", "feedback_send": "button.f", "share_usage": "switch.s"}
        for lang, needles in (("de", ("Kontakt", "Rückfragen", "Antwort", "nicht weitergegeben", "nicht veröffentlicht",
                                      "Ohne Kontakt ist keine Antwort möglich")),
                              ("en", ("contact", "follow-up questions", "answer", "never passed on", "never published",
                                      "Without a contact no answer is possible"))):
            with self.subTest(lang=lang):
                text = json.dumps(feedback_section(ids_, lang), ensure_ascii=False)
                for n in needles:
                    self.assertIn(n, text)
