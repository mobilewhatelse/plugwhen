"""News tile (nachrichten.py): parse, check, filter, limit, fetch and the safe text for the dashboard.

Pure Python: runs without Home Assistant (also under Linux in python:3.13-slim)."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "custom_components" / "plugwhen"))

import nachrichten as nr  # noqa: E402

TODAY = date(2026, 12, 20)


def item(**kw):
    e = {"id": "2026-12-a", "from": "2026-12-20", "until": "2027-01-15", "product": ["plugwhen", "waechter"],
         "min_version": "0.11.0", "max_version": "", "needs": ["wallbox"],
         "title": {"de": "Neu: Ladekurve", "en": "New: charging curve"},
         "text": {"de": "Plugwhen lernt jetzt die Ladekurve deines Autos.", "en": "Plugwhen now learns the charging curve of your car."}}
    e.update(kw)
    return e


def doc(*items, v=1):
    return json.dumps({"v": v, "items": list(items)}).encode()


def pick(items, version="0.11.0", has=("wallbox",), lang="de", today=TODAY, product="plugwhen"):
    return nr.auswaehlen(items, today, product, version, set(has), lang)


class CheckTest(unittest.TestCase):
    def test_good_entry(self):
        self.assertIsNone(nr.pruefe_eintrag(item()))
        self.assertIsNone(nr.pruefe_eintrag(item(needs=[], min_version="", **{"from": ""})))
        self.assertIsNone(nr.pruefe_eintrag({k: x for k, x in item().items() if k not in ("from", "min_version", "max_version", "needs")}))

    def test_one_language_is_enough(self):
        self.assertIsNone(nr.pruefe_eintrag(item(title={"en": "Hello"}, text={"en": "A short note."})))

    def test_bad_entries_are_rejected_not_repaired(self):
        bad = {
            "no until": item(until=None),
            "until not a date": item(until="15.01.2027"),
            "until before from": item(until="2026-12-01"),
            "unknown needs": item(needs=["heatpump"]),
            "needs not a list": item(needs="wallbox"),
            "no product": item(product=[]),
            "bad version": item(min_version="0.11"),
            "no id": item(id=""),
            "no text": item(text={}),
            "title too long": item(title={"de": "x" * 61}),
            "text too long": item(text={"de": "x" * 281}),
            "link http": item(text={"de": "Mehr auf http//beispiel"}),
            "link www": item(text={"de": "Siehe www.beispiel.at"}),
            "link scheme": item(text={"de": "ftp://x"}),
            "html": item(text={"de": "<b>fett</b>"}),
            "markdown link": item(text={"de": "[hier](x)"}),
            "template": item(text={"de": "{{ states('sun.sun') }}"}),
            "template block": item(title={"de": "{% if 1 %}x{% endif %}"}),
            "backtick": item(text={"de": "`code`"}),
            "newline": item(text={"de": "zwei\nZeilen"}),
            "control": item(text={"de": "a\x07b"}),
            "invisible format char": item(text={"de": "a\u202eb"}),
            "not a dict": "text",
            "text not a string": item(text={"de": 5}),
            "title language without text": item(title={"de": "Hallo"}, text={"en": "Hello"}),
        }
        for name, e in bad.items():
            with self.subTest(name):
                self.assertIsNotNone(nr.pruefe_eintrag(e))

    def test_exact_limits_pass(self):
        self.assertIsNone(nr.pruefe_eintrag(item(title={"de": "x" * 60}, text={"de": "y" * 280})))


class ParseTest(unittest.TestCase):
    def test_empty_list(self):
        self.assertEqual(nr.lesen(b'{"v":1,"items":[]}'), [])

    def test_good_and_bad_entries(self):
        got = nr.lesen(doc(item(), item(id="b", text={"de": "<script>"})))
        self.assertEqual([e["id"] for e in got], ["2026-12-a"])

    def test_unknown_format_or_broken_file_means_nothing(self):
        for raw in (doc(item(), v=2), doc(item(), v=True), b"{", b"", b"[]", b'{"v":1}', b'{"v":1,"items":{}}', "kein json".encode(),
                    b"\xff\xfe", None, 5):
            with self.subTest(raw=raw):
                self.assertEqual(nr.lesen(raw), [])

    def test_duplicate_id_only_once(self):
        self.assertEqual(len(nr.lesen(doc(item(), item()))), 1)

    def test_unknown_fields_are_fine(self):
        """Format v1 grows backwards compatibly: new optional fields do not hide an entry from older versions."""
        self.assertEqual(len(nr.lesen(doc(item(farbe="gruen", prio=2)))), 1)
        self.assertEqual(len(nr.lesen(json.dumps({"v": 1, "items": [item()], "neu": True}).encode())), 1)

    def test_file_check_names_the_reasons(self):
        ok, errors = nr.pruefe_datei(doc(item(), item(id="b", needs=["x"])))
        self.assertEqual(len(ok), 1)
        self.assertEqual(len(errors), 1)
        self.assertIn("b", errors[0])
        ok, errors = nr.pruefe_datei(b"{")
        self.assertEqual((ok, len(errors)), ([], 1))


class SelectTest(unittest.TestCase):
    def test_shown(self):
        self.assertEqual(pick([item()]), [{"id": "2026-12-a", "title": "Neu: Ladekurve",
                                           "text": "Plugwhen lernt jetzt die Ladekurve deines Autos."}])

    def test_dates_until_counts_inclusive(self):
        self.assertEqual(len(pick([item()], today=date(2027, 1, 15))), 1)
        self.assertEqual(pick([item()], today=date(2027, 1, 16)), [])
        self.assertEqual(pick([item()], today=date(2026, 12, 19)), [])

    def test_product(self):
        self.assertEqual(pick([item(product=["waechter"])]), [])
        self.assertEqual(len(pick([item(product=["waechter"])], product="waechter")), 1)

    def test_version(self):
        self.assertEqual(pick([item()], version="0.10.1"), [])
        self.assertEqual(len(pick([item()], version="0.11.0")), 1)
        self.assertEqual(len(pick([item()], version="0.12.3")), 1)
        self.assertEqual(len(pick([item(max_version="0.11.9")], version="0.11.9")), 1)
        self.assertEqual(pick([item(max_version="0.11.9")], version="0.12.0"), [])
        self.assertEqual(pick([item()], version="?"), [])                                    # own version unknown: only without limits
        self.assertEqual(len(pick([item(min_version="")], version="?")), 1)
        self.assertEqual(len(pick([item()], version="0.11.0b1")), 1)

    def test_needs_all_must_hold(self):
        e = item(needs=["wallbox", "pv"])
        self.assertEqual(pick([e], has=("wallbox",)), [])
        self.assertEqual(len(pick([e], has=("wallbox", "pv", "battery"))), 1)
        self.assertEqual(len(pick([item(needs=[])], has=())), 1)

    def test_language(self):
        self.assertEqual(pick([item()], lang="en-GB")[0]["title"], "New: charging curve")
        only_en = item(title={"en": "Hello"}, text={"en": "A note."})
        self.assertEqual(pick([only_en], lang="de")[0]["title"], "Hello")       # German falls back to English
        only_de = item(title={"de": "Hallo"}, text={"de": "Eine Notiz."})
        self.assertEqual(pick([only_de], lang="en"), [])                         # never German to an English user
        self.assertEqual(pick([only_de], lang="fr"), [])

    def test_at_most_three(self):
        got = pick([item(id=str(i)) for i in range(5)])
        self.assertEqual([e["id"] for e in got], ["0", "1", "2"])

    def test_bad_entries_never_shown_even_if_stored(self):
        """Selection checks again: an entry kept from an older check is never shown unchecked."""
        self.assertEqual(pick([item(text={"de": "<b>x</b>"})]), [])
        self.assertEqual(pick(["x", None, 5]), [])
        self.assertEqual(pick(None), [])


class DaysTest(unittest.TestCase):
    """Optional `days`: every household sees an entry at most this many days from its first showing (that day is day 1)."""

    def run_days(self, e, start, n, has=("wallbox",), gesehen=None, items=None):
        """Show day by day from `start` for `n` days; returns the days on which it was shown and the memory."""
        g = dict(gesehen or {})
        shown = []
        for k in range(n):
            today = start + timedelta(days=k)
            got = nr.auswaehlen([e] if items is None else items, today, "plugwhen", "0.11.0", set(has), "de", g)
            g = nr.merken(g, got, [e] if items is None else items, today)
            if any(x["id"] == e["id"] for x in got):
                shown.append(today)
        return shown, g

    def test_valid_and_invalid_days(self):
        self.assertIsNone(nr.pruefe_eintrag(item(days=1)))
        self.assertIsNone(nr.pruefe_eintrag(item(days=365)))
        for bad in (0, -1, 366, "3", 2.0, 2.5, True, None):
            with self.subTest(days=bad):
                self.assertIsNotNone(nr.pruefe_eintrag(item(days=bad)))

    def test_shown_days_counting_from_the_first_showing(self):
        shown, _g = self.run_days(item(days=3), TODAY, 10)
        self.assertEqual(shown, [TODAY, TODAY + timedelta(days=1), TODAY + timedelta(days=2)])

    def test_until_stays_the_outer_limit(self):
        shown, _g = self.run_days(item(days=30, until="2026-12-21"), TODAY, 10)
        self.assertEqual(len(shown), 2)

    def test_without_days_as_before(self):
        shown, _g = self.run_days(item(until="2026-12-29"), TODAY, 20)
        self.assertEqual(len(shown), 10)

    def test_not_yet_shown_does_not_count(self):
        """Waiting because of from, needs or because three are shown already: the days start only with the first showing."""
        e = item(days=2, needs=["pv"])
        g: dict = {}
        for k in range(5):   # no PV yet: not shown, not counted
            today = TODAY + timedelta(days=k)
            g = nr.merken(g, nr.auswaehlen([e], today, "plugwhen", "0.11.0", {"wallbox"}, "de", g), [e], today)
        self.assertNotIn(e["id"], g)
        shown, _g = self.run_days(e, TODAY + timedelta(days=5), 5, has=("pv",), gesehen=g)
        self.assertEqual(len(shown), 2)
        later = item(id="spaet", days=2, **{"from": "2026-12-25"})
        shown, _g = self.run_days(later, TODAY, 10)
        self.assertEqual(shown, [date(2026, 12, 25), date(2026, 12, 26)])
        three = [item(id=f"x{i}") for i in range(3)] + [item(id="vierte", days=2)]
        g = {}
        for k in range(4):   # the fourth waits behind three others
            today = TODAY + timedelta(days=k)
            g = nr.merken(g, nr.auswaehlen(three, today, "plugwhen", "0.11.0", {"wallbox"}, "de", g), three, today)
        self.assertNotIn("vierte", g)

    def test_switch_off_and_on_or_a_short_outage_do_not_reset(self):
        e = item(days=2)
        shown, g = self.run_days(e, TODAY, 2)
        self.assertEqual(len(shown), 2)
        # an outage: an empty list for a few days, the memory is kept
        for k in range(2, 5):
            g = nr.merken(g, [], [], TODAY + timedelta(days=k))
        self.assertIn(e["id"], g)
        # back again (also after the switch was off and on: the memory is the same): not shown any more
        self.assertEqual(nr.auswaehlen([e], TODAY + timedelta(days=5), "plugwhen", "0.11.0", {"wallbox"}, "de", g), [])

    def test_memory_is_cleaned_up_without_a_comeback(self):
        e = item(days=2, until="2026-12-31")
        _shown, g = self.run_days(e, TODAY, 3)
        self.assertIn(e["id"], g)
        g = nr.merken(g, [], [e], date(2027, 1, 1))          # until is over: forgotten, and it can never show again
        self.assertNotIn(e["id"], g)
        self.assertEqual(nr.auswaehlen([e], date(2027, 1, 1), "plugwhen", "0.11.0", {"wallbox"}, "de", g), [])
        # until extended by the server while still in the file: kept, still counted
        e2 = item(id="lang", days=2, until="2026-12-31")
        _shown, g = self.run_days(e2, TODAY, 3)
        e2b = dict(e2, until="2027-06-30")
        g = nr.merken(g, [], [e2b], date(2027, 1, 2))
        self.assertIn("lang", g)
        self.assertEqual(nr.auswaehlen([e2b], date(2027, 1, 2), "plugwhen", "0.11.0", {"wallbox"}, "de", g), [])

    def test_long_gone_from_the_file_is_forgotten(self):
        e = item(id="weg", days=2, until="2099-12-31")
        _shown, g = self.run_days(e, TODAY, 1)
        g = nr.merken(g, [], [], TODAY + timedelta(days=100))
        self.assertIn("weg", g)
        g = nr.merken(g, [], [], TODAY + timedelta(days=nr.KEEP_ABSENT_DAYS + 1))
        self.assertNotIn("weg", g)

    def test_broken_memory_is_harmless(self):
        e = item(days=2)
        for g in (None, {}, {"2026-12-a": "kaputt"}, {"2026-12-a": {"erst": "nie"}}, "x"):
            with self.subTest(g=g):
                self.assertEqual(len(nr.auswaehlen([e], TODAY, "plugwhen", "0.11.0", {"wallbox"}, "de", g)), 1)
                self.assertIsInstance(nr.merken(g, [], [e], TODAY), dict)


class DueTest(unittest.TestCase):
    def test_twelve_hours(self):
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        self.assertTrue(nr.faellig(None, now))
        self.assertTrue(nr.faellig("kaputt", now))
        self.assertFalse(nr.faellig((now - timedelta(hours=11, minutes=59)).isoformat(), now))
        self.assertTrue(nr.faellig((now - timedelta(hours=12)).isoformat(), now))
        self.assertTrue(nr.faellig((now + timedelta(days=3)).isoformat(), now))   # clock went back: fetch again


class SafeTextTest(unittest.TestCase):
    def test_no_markdown_or_html_can_take_effect(self):
        s = nr.sicher("*fett* _kursiv_ # Titel | a | ~~weg~~ ![b](c) 1. Liste &lt; a@b.de -- = ' \" \\")
        for ch in "*_#|~![]()&@=\\'\"<>`{}-.":
            self.assertNotIn(ch, s.replace("&#", "").replace(";", ""), ch)
        self.assertIn("&#42;fett&#42;", s)

    def test_letters_digits_umlauts_stay(self):
        self.assertEqual(nr.sicher("Grüße 2026 Ab heute"), "Grüße 2026 Ab heute")

    def test_card(self):
        self.assertEqual(nr.karte([]), "")
        c = nr.karte([{"id": "a", "title": "Neu*", "text": "Text_1"}, {"id": "b", "title": "Zwei", "text": "Drei"}])
        self.assertIn("**Neu&#42;**", c)
        self.assertIn("Text&#95;1", c)
        self.assertIn("**Zwei**", c)


class FakeContent:
    def __init__(self, data: bytes, step: int = 7):
        self.data, self.step, self.read_calls = data, step, 0

    async def read(self, n=-1):
        self.read_calls += 1
        n = self.step if n < 0 else min(n, self.step)
        out, self.data = self.data[:n], self.data[n:]
        return out


class FakeResponse:
    def __init__(self, status, data, headers=None, delay=0.0):
        self.status, self.content, self.headers, self.delay = status, FakeContent(data), headers or {}, delay

    async def __aenter__(self):
        if self.delay:
            await asyncio.sleep(self.delay)
        return self

    async def __aexit__(self, *a):
        return False


class FakeSession:
    def __init__(self, resp=None, error=None):
        self.resp, self.error, self.calls = resp, error, []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        if self.error:
            raise self.error
        return self.resp


def fetch(session, **kw):
    return asyncio.run(nr.abrufen(session, **kw))


class FetchTest(unittest.TestCase):
    def test_plain_get_without_parameters(self):
        s = FakeSession(FakeResponse(200, doc(item())))
        self.assertEqual(len(fetch(s)), 1)
        url, kw = s.calls[0]
        self.assertEqual(url, "https://www.aiwhatelse.eu/nachrichten/v1/nachrichten.json")
        self.assertNotIn("?", url)
        self.assertFalse({"params", "json", "data", "cookies"} & set(kw))
        self.assertEqual(kw.get("headers"), {"User-Agent": "plugwhen"})     # the product only, no version, no id

    def test_every_failure_is_an_empty_list(self):
        cases = {
            "status": FakeSession(FakeResponse(404, doc(item()))),
            "broken": FakeSession(FakeResponse(200, b"{nope")),
            "offline": FakeSession(error=OSError("no route")),
            "too big": FakeSession(FakeResponse(200, b" " * (20 * 1024) + doc(item()))),
            "says too big": FakeSession(FakeResponse(200, doc(item()), headers={"Content-Length": str(30000)})),
        }
        for name, s in cases.items():
            with self.subTest(name):
                self.assertEqual(fetch(s), [])

    def test_too_big_stops_reading(self):
        s = FakeSession(FakeResponse(200, b"x" * 200000))
        self.assertEqual(fetch(s), [])
        self.assertLess(s.resp.content.read_calls * 7, 21 * 1024 + 7)

    def test_exactly_the_limit_is_read(self):
        body = doc(item())
        body = body + b" " * (20 * 1024 - len(body))
        self.assertEqual(len(fetch(FakeSession(FakeResponse(200, body)))), 1)

    def test_timeout(self):
        s = FakeSession(FakeResponse(200, doc(item()), delay=0.3))
        self.assertEqual(fetch(s, timeout=0.05), [])


if __name__ == "__main__":
    unittest.main()
