"""Farbschema der Grafiken (Option „Farbschema der Grafiken“, wie im Wächter; Rückmeldung 28.11.2026: im dunklen Thema zu blass).

`mittel` (Standard) = die bisherigen Farben: alle erzeugten Bilder bleiben Zeichen für Zeichen gleich (Fingerabdruck von vor der
Option). `dunkel`: helle Schrift für dunkle Themen, `hell`: dunkle Schrift für helle Themen, je mit einem Kontrast von mindestens
4,5:1 auf einem Beispiel-Kartenhintergrund; kein alter Grauton bleibt übrig. Statusfarben und Alt-Texte bleiben gleich.

Die Sensoren setzen das Schema selbst (Option des Plugwhen-Eintrags), nur während sie zeichnen. sensor.py braucht Home Assistant:
für diese Tests werden dessen Module durch kleine Platzhalter ersetzt (wie in test_zustimmung.py).
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.abc
import importlib.machinery
import json
import re
import sys
import types
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"
sys.path.append(str(ROOT))

import charts  # noqa: E402
import heute  # noqa: E402
import ui_bausteine as ui  # noqa: E402
import test_charts as tc  # noqa: E402
import test_charts_habit as th  # noqa: E402
import test_charts_more as tm  # noqa: E402
import test_heute as tt  # noqa: E402
import test_horizon as tz  # noqa: E402
from plan import make_plan  # noqa: E402

ALT = {"TEXT_STARK": "#7a8599", "TEXT_LEISE": "#8a94a6", "FLAECHE": "#8a94a6"}   # the colours before the option
KARTE = {"dunkel": "#1e2a3d", "hell": "#ffffff"}                                    # an example card background
STATUS = (ui.OK, ui.INFO, ui.WARNUNG, ui.FEHLER, ui.AKZENT, ui.SONNE, ui.NETZ)

POT = {"status": "ok", "strategies": {
    "as_is": {"peaks": {"2026-10": 12.8}, "cost_per_year": 505, "not_ready": 0},
    "guard": {"peaks": {"2026-10": 9.5}, "cost_per_year": 321, "not_ready": 0},
    "fixed": {"peaks": {"2026-10": 6.1}, "cost_per_year": 201, "not_ready": 2},
    "spread": {"peaks": {"2026-10": 8.3}, "cost_per_year": 235, "not_ready": 0}}}


def _kontrast(a: str, b: str) -> float:
    def lum(f: str) -> float:
        def ch(c: float) -> float:
            c /= 255
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        r, g, bb = (int(f[i:i + 2], 16) for i in (1, 3, 5))
        return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(bb)
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _view_items(v: dict) -> list[tuple[str | None, str | None]]:
    return [(v.get(f"{k}_chart"), v.get(f"{k}_alt")) for k in ("fill", "way", "week")]


def grafiken_alle(lang: str = "de") -> list[tuple[str | None, str | None]]:
    """A broad set of every graphic Plugwhen draws: the building blocks, the views Today and Week (heute.py) and the charts of
    the sensors (charts.py), in the scheme set around the call."""
    long = "Ein sehr langer Text, der auf einem Handy nie über den Rand laufen darf, auch nicht bei 400 px"
    blocks = [
        ui.kacheln(4, [(9.8, "kW", "Spitze heute"), (12, "", "Ladungen")]), ui.fortschritt(4, 30, 392, [(60, ui.AKZENT)], ziel=80),
        ui.zielmarke_hohl(4, 30, 392, 90), ui.stapel(4, 30, 392, [(2, ui.AKZENT), (1, ui.FEHLER)], 4), ui.spur(4, 396, 40, 70),
        ui.marke(396, 40, "Ziel", ui.FEHLER), ui.chips(4, 40, [("uhr", "ab 17:30", ui.AKZENT), ("haken", "angesteckt", ui.OK)]),
        ui.legende(4, 40, [("quadrat", ui.AKZENT, "Netz"), ("strich", ui.TEXT_STARK, "Grenze")]), ui.text(4, 20, "leise"),
    ]
    out = [(ui.svg(120, "Test", body), "Test") for body in blocks]
    out += [(ui.hinweis(long, ui.WARNUNG), "h"),
            (ui.zeitstrahl(long, [{"main": "Mo 17:30", "sub": "heute", "title": long, "line": long, "right": "20 kWh",
                                   "right_sub": "Netz", "mark": "now", "filled": True}]), "z")]
    # Today and Week
    out += _view_items(tt.view(lang))
    out += _view_items(tt.view(lang, plan=tt.PLAN_TONIGHT, plugged=True, soc=30.0, horizon=tt.TimeChipTests._h()))
    out += _view_items(tt.view(lang, horizon=tt.horizon(with_sun=False), pre_evening=None, notice_kind="plug_in"))
    out.append(heute.chart_checks(tt.MoreChartTests.CHECKS, lang))
    out.append(heute.chart_sun_share(tt.MoreChartTests.SUN, lang))
    out.append(heute.chart_next(tt.NOW, soc=86.0, plugged=True, target_soc=69.8, km=158.4, departure=tt.at(1, 7, 30),
                                tip=tt.NextDepartureTests.TIP, pref_kw=4.0, lang=lang))
    out.append(heute.chart_next(tt.NOW, soc=40.0, plugged=True, target_soc=99.0, km=None, departure=tt.at(1, 7, 30), reachable=False,
                                lang=lang))
    out.append(heute.chart_next(tt.NOW, soc=80.0, plugged=False, target_soc=60.0, km=None, departure=tt.at(1, 7, 30), lang=lang))
    out.append(heute.chart_next(tt.NOW, soc=48.0, plugged=True, target_soc=53.0, km=108.4, departure=tt.at(1, 7, 30), lang=lang,
                                goal_soc=80.0))
    # the charts of the sensors
    days_few = {(tc.TODAY - timedelta(days=1)).isoformat(): {"charge_charging": 7200, "pause_idle": 3600, "pause_charging": 3600, "charge_idle": 0}}
    days = {(tc.TODAY - timedelta(days=i)).isoformat(): {"charge_charging": 7200, "pause_idle": 3600, "pause_charging": 3600 * (i % 2),
                                                        "charge_idle": 1800 * (i % 3)} for i in range(1, 9)}
    p = make_plan(tm.NOW, tm.DEPART, 11.0, 11.0, 1.4)
    iv = [(tm.NOW - timedelta(days=2, hours=4), tm.NOW - timedelta(days=1, hours=14)), (tm.NOW - timedelta(hours=3), None)]
    hz = tz.plan(sun_kw=tz.sun(hours=range(8, 16)))
    svgs = [charts.chart_learning(tc.check(), lang), charts.chart_learning(None, lang),
            charts.chart_shadow(days_few, tc.TODAY, lang), charts.chart_shadow(days, tc.TODAY, lang), charts.chart_shadow(None, tc.TODAY, lang),
            charts.chart_plan(p, tm.NOW, 11.0, lang), charts.chart_plan(None, tm.NOW, 11.0, lang),
            charts.chart_plan(make_plan(tm.NOW, tm.NOW + timedelta(hours=2), 40.0, 11.0, 1.4), tm.NOW, 11.0, lang),
            charts.chart_potential(POT, lang, "€"), charts.chart_potential(None, lang),
            charts.chart_plugs(iv, tm.NOW, lang), charts.chart_plugs([], tm.NOW, lang),
            charts.chart_habit(th.habit(), lang), charts.chart_habit({"status": "no_data"}, lang),
            charts.chart_horizon(hz, lang), charts.chart_horizon(tz.plan(), lang), charts.chart_horizon(None, lang),
            charts.chart_sun_windows(hz, tz.SAT, lang), charts.chart_sun_windows(tz.plan(), tz.SAT, lang)]
    out += [(s, None) for s in svgs]
    return out


def fingerabdruck(items) -> str:
    return hashlib.sha256("\n".join(f"{s}\t{a}" for s, a in items).encode("utf-8")).hexdigest()


# grafiken_alle("de") and ("en") before the option was added (28.11.2026), drawn with the colours in ALT. "de" changed once
# afterwards, only by text: the du form (28.11.2026) turned the habit title "Wann laden Sie?" into "Wann lädst du?"; with the
# old title the German graphics give the old value 9d82e4fd2e3d150a9cf4f2cb3fb891079af9284017184013fbc9008eac09ca0c.
VORHER = {"de": "44d11cf6d43d64ccd097da872b44177f03653bce5c10d0f2c5c92986608bf3d6",
          "en": "917504a859e111b7d2c538d0d89552b1ea13f68b46368f71d0410ac56e3f7eab"}


class StandardTests(unittest.TestCase):
    def test_default_is_mittel_with_the_old_colours(self):
        self.assertEqual(ui.SCHEMA_STANDARD, "mittel")
        self.assertEqual({k: ui.FARBSCHEMATA["mittel"][k] for k in ALT}, ALT)
        for k, v in ALT.items():
            self.assertEqual(getattr(ui, k), v, k)
        self.assertEqual(charts.GREY, ALT["TEXT_LEISE"])           # the name stays for older readers

    def test_mittel_draws_exactly_as_before(self):
        for lang in ("de", "en"):
            with ui.im_farbschema("mittel"):
                self.assertEqual(fingerabdruck(grafiken_alle(lang)), VORHER[lang], lang)
            self.assertEqual(fingerabdruck(grafiken_alle(lang)), VORHER[lang], lang)   # without any scheme set: the same

    def test_after_another_scheme_mittel_is_back(self):
        with ui.im_farbschema("dunkel"):
            grafiken_alle()
        self.assertEqual(fingerabdruck(grafiken_alle()), VORHER["de"])


class KontrastTests(unittest.TestCase):
    def test_text_colours_read_on_their_card(self):
        for name, karte in KARTE.items():
            p = ui.FARBSCHEMATA[name]
            for k in ("TEXT_STARK", "TEXT_LEISE"):
                self.assertGreaterEqual(_kontrast(p[k], karte), 4.5, (name, k, p[k]))

    def test_status_colours_stay(self):
        for name in ui.FARBSCHEMATA:
            with ui.im_farbschema(name):
                self.assertEqual((ui.OK, ui.INFO, ui.WARNUNG, ui.FEHLER, ui.AKZENT, ui.SONNE, ui.NETZ), STATUS, name)
                self.assertEqual((charts.GREEN, charts.RED, charts.BLUE, charts.SUN, charts.ORANGE),
                                 ("#2fbf71", "#e5534b", "#5b8def", "#f2b632", "#f0883e"), name)

    def test_no_old_grey_in_dunkel_and_hell(self):
        old = {v.lower() for v in ALT.values()}
        for name in ("dunkel", "hell"):
            new = {v.lower() for k, v in ui.FARBSCHEMATA[name].items() if k in ALT}
            for lang in ("de", "en"):
                with ui.im_farbschema(name):
                    items = grafiken_alle(lang)
                for svg, _ in items:
                    if not svg:
                        continue
                    farben = {c.lower() for c in re.findall(r"#[0-9a-fA-F]{6}", svg)}
                    self.assertFalse(farben & old, (name, lang, svg[:160]))       # no old grey left anywhere
                    self.assertTrue(farben & (new | {c.lower() for c in ui.FARBSCHEMATA[name].values()}), (name, lang, svg[:160]))

    def test_alt_texts_do_not_change(self):
        for lang in ("de", "en"):
            base = [a for _, a in grafiken_alle(lang)]
            for name in ("dunkel", "hell"):
                with ui.im_farbschema(name):
                    self.assertEqual([a for _, a in grafiken_alle(lang)], base, (name, lang))

    def test_every_graphic_stays_valid(self):
        import xml.etree.ElementTree as ET
        for name in ui.FARBSCHEMATA:
            with ui.im_farbschema(name):
                for svg, _ in grafiken_alle():
                    if svg:
                        ET.fromstring(svg)


# --- the sensors (Home Assistant replaced by stand-ins) ------------------------------------------------------------------------

PKG = "plugwhen_farbschema_test"
STUBBED = ("homeassistant", "voluptuous", "aiohttp")


class Stub:
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return Stub()

    def __call__(self, *a, **k):
        if len(a) == 1 and not k and callable(a[0]) and not isinstance(a[0], Stub):
            return a[0]
        return Stub()

    def __getitem__(self, key):
        return Stub()


class StubMeta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return Stub()


class StubModule(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name[:1].isupper():
            cls = StubMeta(name, (Stub,), {})
            setattr(self, name, cls)
            return cls
        return Stub()


class Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path, target=None):
        if fullname.split(".")[0] in STUBBED:
            return importlib.machinery.ModuleSpec(fullname, self, is_package=True)
        return None

    def create_module(self, spec):
        m = StubModule(spec.name)
        m.__path__ = []
        return m

    def exec_module(self, module):
        pass


FINDER = Finder()
mods: dict = {}
saved: dict = {}


def setUpModule():
    sys.meta_path.insert(0, FINDER)
    for name in list(sys.modules):
        if name.split(".")[0] in STUBBED:
            saved[name] = sys.modules.pop(name)
    pkg = types.ModuleType(PKG)
    pkg.__path__ = [str(ROOT)]
    pkg.PlugwhenEntry = Stub()   # from the real __init__.py, which is not loaded here
    sys.modules[PKG] = pkg
    for name in ("sensor", "ui_bausteine", "const"):
        mods[name] = importlib.import_module(f"{PKG}.{name}")
    mods["sensor"].dt_util = types.SimpleNamespace(now=lambda: tm.NOW)


def tearDownModule():
    sys.meta_path.remove(FINDER)
    for name in list(sys.modules):
        if name.split(".")[0] in STUBBED or name == PKG or name.startswith(PKG + "."):
            sys.modules.pop(name, None)
    sys.modules.update(saved)


class FakePlug:
    def __init__(self, options=None):
        self.entry = types.SimpleNamespace(options=dict(options or {}))

    def insight(self, v):
        return tc.check()

    def switch_ready(self, v, now):
        return {"ready": False, "checks": tt.MoreChartTests.CHECKS, "estimate": None}

    def wallbox_control(self, v):
        return {"variant": None}

    def sun_share(self, v):
        return tt.MoreChartTests.SUN


def _sensor(name: str, plug: FakePlug):
    cls = getattr(mods["sensor"], name)
    s = cls.__new__(cls)
    s.plug = plug
    s.vehicle = types.SimpleNamespace(habit=th.habit(), potential=POT, notice=None, soc=50.0, soc_stale=False, safety=None,
                                      direct_last=None, cfg={}, boost=None)
    s.hass = types.SimpleNamespace(config=types.SimpleNamespace(language="de", currency="EUR"))
    return s


SENSORS = {"LearningCheckSensor": ("chart",), "ChargingHabitSensor": ("chart",), "SwitchReadySensor": ("chart",),
           "SunShareSensor": ("chart",), "PotentialSensor": ("chart",)}


class SensorTests(unittest.TestCase):
    """The option of the Plugwhen entry is set in the sensor right before it draws, and only there; afterwards the default is back."""

    def test_the_option_colours_the_graphics_of_the_sensors(self):
        pui = mods["ui_bausteine"]
        for name, keys in SENSORS.items():
            plug = FakePlug()
            s = _sensor(name, plug)
            default = {k: s.extra_state_attributes[k] for k in keys}
            for k in keys:
                self.assertIn(ALT["TEXT_LEISE"], default[k], (name, k))
            for scheme in ("dunkel", "hell"):
                plug.entry.options = {"chart_scheme": scheme}
                a = s.extra_state_attributes
                for k in keys:
                    self.assertNotEqual(a[k], default[k], (name, scheme, k))
                    self.assertIn(pui.FARBSCHEMATA[scheme]["TEXT_LEISE"], a[k], (name, scheme, k))
                    self.assertNotIn(ALT["TEXT_LEISE"], a[k], (name, scheme, k))
                self.assertEqual(pui.TEXT_STARK, ALT["TEXT_STARK"])   # the default is back after drawing
            for opts in ({"chart_scheme": "mittel"}, {}, {"chart_scheme": "lila"}):
                plug.entry.options = opts
                self.assertEqual({k: s.extra_state_attributes[k] for k in keys}, default, (name, opts))

    def test_switch_ready_of_a_next_trip_wallbox(self):
        """0.10.2: the sensor 'Bereit zum Schalten' gives the checks of a next-trip wallbox as they come and draws them."""
        plug = FakePlug()
        plug.switch_ready = lambda v, now: {"ready": False, "checks": tt.MoreChartTests.TRIP, "estimate": "2026-11-13"}
        plug.wallbox_control = lambda v: {"variant": "trip", "mode": "select.wb"}
        s = _sensor("SwitchReadySensor", plug)
        a = s.extra_state_attributes
        self.assertEqual(s.native_value, "learning")
        self.assertEqual([c["key"] for c in a["checks"]], ["trips", "departures", "departure_target"])
        self.assertEqual((a["wallbox_control"], a["estimate"]), ("trip", "2026-11-13"))
        self.assertIn("Ziel zur Abfahrt erreicht", a["chart"])
        self.assertIn("6 von 7 Abfahrten", a["chart_alt"])
        self.assertNotIn("Tage mit Vergleich", a["chart"] + a["chart_alt"])

    def test_every_sensor_with_a_graphic_draws_in_the_scheme(self):
        """Every sensor class with a chart attribute sets the scheme (source check: the plan and readiness sensors need much more
        state than a stand-in gives)."""
        src = (ROOT / "sensor.py").read_text(encoding="utf-8")
        for cls in ("ChargePlanSensor", "ReadinessSensor", "PotentialSensor", "WouldSwitchSensor", "LearningCheckSensor",
                    "ChargingHabitSensor", "SunShareSensor", "SwitchReadySensor"):
            body = src[src.index(f"class {cls}("):]
            body = body[:body.index("\nclass ", 1)] if "\nclass " in body[1:] else body
            self.assertIn("@_im_farbschema", body, cls)


class OptionTests(unittest.TestCase):
    """The option in the settings (connections) of the Plugwhen entry, with its texts in every language."""

    def test_the_schemes_of_the_option_are_those_of_the_building_blocks(self):
        import const
        self.assertEqual(const.CHART_SCHEMES, list(ui.FARBSCHEMATA))
        self.assertEqual(const.CHART_SCHEME_DEFAULT, ui.SCHEMA_STANDARD)
        self.assertEqual(const.O_CHART_SCHEME, "chart_scheme")

    def test_the_option_is_in_the_settings(self):
        src = (ROOT / "config_flow.py").read_text(encoding="utf-8")
        opts = src[src.index("class PlugwhenOptionsFlow"):src.index("def guard_proposal")]
        self.assertIn("O_CHART_SCHEME", opts)
        self.assertIn("translation_key=O_CHART_SCHEME", opts)

    def test_texts_in_every_language(self):
        names = {"strings.json": ("Colour scheme", "Mid tones", "Dark", "Light"), "translations/en.json": ("Colour scheme",),
                 "translations/de.json": ("Farbschema der Grafiken", "Mittel", "Dunkel", "Hell")}
        for f, words in names.items():
            d = json.loads((ROOT / f).read_text(encoding="utf-8"))
            init = d["options"]["step"]["init"]
            label, desc = init["data"]["chart_scheme"], init["data_description"]["chart_scheme"]
            opts = d["selector"]["chart_scheme"]["options"]
            self.assertEqual(set(opts), {"mittel", "dunkel", "hell"}, f)
            text = " ".join([label, desc, *opts.values()])
            for w in words:
                self.assertIn(w, text, f)
            self.assertNotIn("HACS", text)
        self.assertEqual(json.loads((ROOT / "strings.json").read_text(encoding="utf-8"))["selector"]["chart_scheme"],
                         json.loads((ROOT / "translations/en.json").read_text(encoding="utf-8"))["selector"]["chart_scheme"])


if __name__ == "__main__":
    unittest.main()
