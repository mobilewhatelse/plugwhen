"""0.10.2: a calendar trip without a route is made visible (dashboard line, one message the evening before).

Field 22.11.2026: two events "Büro" with the location "Handelskai 94, 1200 Wiwn" (typo). The address search found nothing, there were no
kilometres, and Plugwhen silently counted the usual Monday (no trip): need 0 kWh, and nothing said so.
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from dashboard import ENTITY_KEYS, build_views  # noqa: E402
from messages import trip_route_text  # noqa: E402
from notice import check_trip_routes, remember_sent, trip_route_key  # noqa: E402
from trips import GEO_MISS, geo_cached, km_missing, trip_km, trips_from_events  # noqa: E402

CET = timezone(timedelta(hours=1))
NOW = datetime(2026, 11, 22, 19, 30, tzinfo=CET)   # Sunday evening
ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"


def trip(**kw):
    base = {"departure": "2026-11-23T08:00:00+01:00", "title": "Büro", "location": "Handelskai 94, 1200 Wiwn", "km_given": None,
            "one_way": False, "km": None, "km_source": None, "range_km": None, "km_missing": "not_found"}
    base.update(kw)
    return base


class KmMissingTest(unittest.TestCase):
    def _row(self, event, route_km=None, why=None):
        t = trips_from_events([event], NOW)[0]
        route, reason = (None, None) if t["km_given"] else (route_km, why)
        km, src = trip_km(t, route)
        return km, src, km_missing(t, km, reason)

    def test_km_in_the_event(self):
        self.assertEqual(self._row({"start": "2026-11-23T08:00:00+01:00", "summary": "Büro 60 km", "location": "x"}), (60.0, "event", None))

    def test_route_found(self):
        self.assertEqual(self._row({"start": "2026-11-23T08:00:00+01:00", "summary": "Büro", "location": "Wien"}, 30.0), (60.0, "route", None))

    def test_no_location(self):
        self.assertEqual(self._row({"start": "2026-11-23T08:00:00+01:00", "summary": "Büro"}, None, "no_location"), (None, None, "no_location"))
        # without a location the reason is no_location whatever the route said
        self.assertEqual(km_missing({"location": None}, None, "route_off"), "no_location")

    def test_route_off(self):
        self.assertEqual(self._row({"start": "2026-11-23T08:00:00+01:00", "summary": "Büro", "location": "Wien"}, None, "route_off"),
                         (None, None, "route_off"))

    def test_location_not_found(self):
        self.assertEqual(self._row({"start": "2026-11-23T08:00:00+01:00", "summary": "Büro", "location": "Handelskai 94, 1200 Wiwn"},
                                   None, "not_found"), (None, None, "not_found"))

    def test_waze_failure(self):
        self.assertEqual(self._row({"start": "2026-11-23T08:00:00+01:00", "summary": "Büro", "location": "Wien"}, None, "route_failed"),
                         (None, None, "route_failed"))
        self.assertEqual(km_missing({"location": "Wien"}, None, None), "route_failed")   # no reason given: a failure, never empty

    def test_coordinator_keeps_the_old_keys_and_adds_km_missing(self):
        src = (ROOT / "coordinator.py").read_text(encoding="utf-8")
        self.assertIn('"km": km, "km_source": src,', src)
        self.assertIn('"km_missing": km_missing(t, km, why)', src)
        for reason in ("no_location", "route_off", "not_found", "route_failed"):
            self.assertIn(f'"{reason}"', src)


class GeoCacheTest(unittest.TestCase):
    UTC_NOW = datetime(2026, 11, 22, 18, 30, tzinfo=timezone.utc)

    def test_a_miss_is_kept_for_a_week(self):
        geo = {"Handelskai 94, 1200 Wiwn": GEO_MISS + (self.UTC_NOW - timedelta(hours=2)).isoformat()}
        self.assertEqual(geo_cached(geo.get("Handelskai 94, 1200 Wiwn"), self.UTC_NOW), ("miss", None))
        self.assertEqual(geo_cached(geo.get("Handelskai 94, 1200 Wiwn"), self.UTC_NOW + timedelta(days=8)), ("ask", None))

    def test_a_corrected_location_is_asked_at_once(self):
        geo = {"Handelskai 94, 1200 Wiwn": GEO_MISS + self.UTC_NOW.isoformat()}
        self.assertEqual(geo_cached(geo.get("Handelskai 94, 1200 Wien"), self.UTC_NOW), ("ask", None))

    def test_a_hit_and_a_broken_entry(self):
        self.assertEqual(geo_cached("48.2,16.4", self.UTC_NOW), ("hit", "48.2,16.4"))
        self.assertEqual(geo_cached(GEO_MISS + "kaputt", self.UTC_NOW), ("ask", None))
        self.assertEqual(geo_cached(None, self.UTC_NOW), ("ask", None))

    def test_trips_are_built_from_the_current_location_text(self):
        """Every calendar read (every 15 minutes) builds the trips anew from the events: the corrected text is the one looked up."""
        old = trips_from_events([{"start": "2026-11-23T08:00:00+01:00", "summary": "Büro", "location": "Handelskai 94, 1200 Wiwn"}], NOW)
        new = trips_from_events([{"start": "2026-11-23T08:00:00+01:00", "summary": "Büro", "location": " Handelskai 94, 1200 Wien "}], NOW)
        self.assertEqual(old[0]["location"], "Handelskai 94, 1200 Wiwn")
        self.assertEqual(new[0]["location"], "Handelskai 94, 1200 Wien")
        src = (ROOT / "coordinator.py").read_text(encoding="utf-8")
        self.assertIn("v.trips = out", src)
        self.assertIn('geo_cached(self._geo.get(location), dt_util.utcnow())', src)


class TripRouteNoticeTest(unittest.TestCase):
    @staticmethod
    def never(_wd):
        return False

    def test_once_per_event_the_evening_before(self):
        trips = [trip(), trip(departure="2026-11-30T08:00:00+01:00")]   # Mo 23.11. and Mo 30.11.
        due = check_trip_routes(trips, NOW, 19.0, self.never)
        self.assertEqual(len(due), 1)                                     # only tomorrow, the 30th is later than 2 days
        self.assertEqual(due[0]["departure"], datetime(2026, 11, 23, 8, 0, tzinfo=CET))
        sent: list[str] = []
        key = trip_route_key(due[0])
        self.assertEqual(key, "route:2026-11-23T08:00:Büro")
        remember_sent(sent, key, 8)
        again = [t for t in check_trip_routes(trips, NOW + timedelta(minutes=15), 19.0, self.never) if trip_route_key(t) not in sent]
        self.assertEqual(again, [])                                       # not more often

    def test_not_before_the_evening_hour_and_not_for_later_days(self):
        self.assertEqual(check_trip_routes([trip()], NOW.replace(hour=12), 19.0, self.never), [])
        self.assertEqual(check_trip_routes([trip(departure="2026-11-25T08:00:00+01:00")], NOW, 19.0, self.never), [])
        self.assertEqual(check_trip_routes([trip(departure="2026-11-22T21:00:00+01:00")], NOW, 19.0, self.never), [])   # today: not the evening before

    def test_not_when_the_learned_day_is_a_real_trip(self):
        self.assertEqual(check_trip_routes([trip()], NOW, 19.0, lambda wd: wd == 0), [])
        self.assertEqual(len(check_trip_routes([trip()], NOW, 19.0, lambda wd: wd == 1)), 1)

    def test_trips_with_km_or_old_trips_are_left_out(self):
        old = {k: v for k, v in trip().items() if k != "km_missing"}       # an older trips attribute without the new key
        self.assertEqual(check_trip_routes([old, trip(km=60.0, km_missing=None), "kaputt"], NOW, 19.0, self.never), [])

    def test_text_german_and_english(self):
        t = check_trip_routes([trip()], NOW, 19.0, self.never)[0]
        title, msg = trip_route_text("de", t, "Golf")
        self.assertEqual(title, "Golf: Termin ohne Strecke")
        self.assertEqual(msg, "Für den Termin „Büro“ am Mo 08:00 wurde keine Strecke gefunden, Plugwhen rechnet mit dem Üblichen. "
                              "Ort prüfen oder Kilometer in den Titel schreiben.")
        title, msg = trip_route_text("en", t, "Golf")
        self.assertEqual(title, "Golf: event without a route")
        self.assertIn("“Büro” on Mon 08:00", msg)
        off = trip_route_text("de", dict(t, km_missing="route_off"), "Golf")[1]
        self.assertIn("Route über Waze einschalten", off)
        none = trip_route_text("de", dict(t, km_missing="no_location", title=""), "Golf")[1]
        self.assertIn("„ohne Titel“", none)
        self.assertIn("Ort eintragen", none)

    def test_coordinator_sends_only_through_the_services_when_messages_are_on(self):
        src = (ROOT / "coordinator.py").read_text(encoding="utf-8")
        body = src[src.index("async def _send_trip_routes"):src.index("def switch_ready")]
        self.assertIn("if not services or not v.notice_enabled or not v.trips:", body)
        self.assertIn("await self._deliver(v, services, title, message, key)", body)
        self.assertIn("p.drive_share", body)
        self.assertIn("km_typical", body)
        self.assertIn("await self._send_trip_routes(v, now)", src)


class TripCardTest(unittest.TestCase):
    @staticmethod
    def _card(lang):
        ids = {k: f"{d}.car_{k}" for k, d in ENTITY_KEYS.items()}
        views = build_views([{"name": "Car", "ids": ids}], lang)
        return [c["content"] for v in views for s in v.get("sections", []) for c in s.get("cards", [])
                if c.get("type") == "markdown" and "a.trips" in c.get("content", "")][0]

    @staticmethod
    def _render(content, attrs):
        try:
            import jinja2
        except ImportError:
            raise unittest.SkipTest("jinja2 not installed")
        ent = type("E", (), {"attributes": attrs, "state": "ok"})()

        class States:
            def __call__(self, eid):
                return "ok"

            def __getattr__(self, domain):
                return type("D", (), {"__getattr__": lambda self, name: ent})()

        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters.update(as_datetime=datetime.fromisoformat, as_local=lambda v: v)
        return env.from_string(content).render(states=States(), state_attr=lambda e, a: attrs.get(a))

    def _attrs(self, *trips):
        return {"trip_calendar": "calendar.fahrten", "trips_error": None, "trips": list(trips)}

    def test_german_lines_per_reason(self):
        card = self._card("de")
        text = self._render(card, self._attrs(trip()))
        self.assertIn("**Mo 23.11. 08:00** Büro · Strecke nicht gefunden: Ort prüfen oder Kilometer in den Titel schreiben "
                      "(z. B. „Büro 60 km“). Plugwhen rechnet bis dahin mit dem Üblichen für diesen Wochentag.", text)
        self.assertIn("Kein Ort und keine Kilometer", self._render(card, self._attrs(trip(location=None, km_missing="no_location"))))
        self.assertIn("Route über Waze ist aus", self._render(card, self._attrs(trip(km_missing="route_off"))))
        self.assertIn("Waze hat keine Strecke geliefert", self._render(card, self._attrs(trip(km_missing="route_failed"))))
        ok = self._render(card, self._attrs(trip(km=60.0, km_source="event", range_km=69.0, km_missing=None)))
        self.assertIn("60 km (aus dem Termin)", ok)
        self.assertNotIn("Üblichen", ok)

    def test_english_line(self):
        text = self._render(self._card("en"), self._attrs(trip()))
        self.assertIn("Büro · Route not found: check the location or write the kilometres into the title", text)
        self.assertIn("Until then Plugwhen counts the usual for this weekday.", text)

    def test_an_older_trips_attribute_renders_as_before(self):
        old = {k: v for k, v in trip().items() if k != "km_missing"}
        text = self._render(self._card("de"), self._attrs(old))
        self.assertIn("Kilometer unbekannt, gelernter Tag zählt", text)
        self.assertNotIn("Strecke nicht gefunden", text)


if __name__ == "__main__":
    unittest.main()
