"""The two charts of the dashboard as SVG text (pure Python, no Home Assistant imports).

* `chart_learning`: does the learning bring anything for this car (from `insight.learning_check`): how many days the range would
  have been enough with the fixed reserve alone and with the learned value, and how often the departure hour was guessed right
  per weekday.
* `chart_shadow`: learn mode, per day: how long plan and wallbox agreed (green) and how long they differed (red).
* `chart_plan`: the charge plan as a timeline from now to the departure: charging windows as bars (yellow = sun, blue = grid).
* `chart_potential`: per way of charging the highest quarter hour of a month and the demand charge per year.
* `chart_plugs`: the last 14 days, when the car was plugged in (one strip per day, 0 to 24 h).
* `chart_habit`: when the car is charged, per weekday: energy during the day, at night and in between.
* `chart_horizon`: the next departures: where the energy comes from (sun in the same window, sun charged in advance, grid) and the latest start.
* `chart_costs` (0.11.0, L10): the costs in the currency of Home Assistant per week (kosten.py) as stacked bars, grid and sun; the latest charge below.
* `chart_sun_plan` (0.11.0): the sun charging plan of the next days (sonnenplan.py): per day the sun planned, the sun not used and
  the grid, the state of charge at the departure and a mark where much sun does not reach the car. A graphic, no table.

The sensors hand the SVG over as an attribute; a markdown card shows it with `![](data:image/svg+xml;utf8,...)`, so no custom card
is needed. The greys follow the option "Colour scheme of the graphics" (ui_bausteine: mid tones by default, as before).
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Any

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from . import ui_bausteine as ui
    from .messages import kind_from_text
except ImportError:  # pragma: no cover
    import ui_bausteine as ui
    from messages import kind_from_text

# GREY: the grey of the scheme `mittel`, kept as a name; the charts draw their greys in the scheme set now (option "Colour scheme
# of the graphics"): text in ui.TEXT_LEISE, tracks and grey bars in ui.FLAECHE (`mittel`: both GREY, exactly as before)
GREEN, RED, BLUE, GREY, SUN = "#2fbf71", "#e5534b", "#5b8def", "#8a94a6", "#f2b632"
ORANGE = "#f0883e"
VIOLET, SLATE = "#a78bfa", "#86a3c4"   # learn mode, pause (blue-grey): the dots of the message timeline
SHADOW_MIN_DAYS = 7              # days with a comparison before the learn-mode chart shows bars

T = {
    "de": dict(
        cover="Tage, an denen die Reichweite gereicht hätte", only_reserve="nur feste Reserve ({km} km)", with_learning="Reserve plus Gelerntes",
        departure="Rechtzeitig fertig je Wochentag (Plan bis zur frühen Abfahrt)", days_checked="{n} Tage geprüft", no_data="Noch zu wenig Daten",
        ready_title="Tage, an denen das Auto rechtzeitig fertig gewesen wäre", ready_median="Plan bis zur üblichen Abfahrt", ready_early="Plan bis zur frühen Abfahrt",
        wd=["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"], agree="Plan und Wallbox stimmten überein", differ="abweichend",
        shadow_title="Plan gegen Wirklichkeit, Stunden je Tag", no_shadow="Noch keine Daten: der Vergleich füllt sich Tag für Tag",
        shadow_learning="Lernt noch · {n} von {m} Tagen mit Vergleich",
        hours="h", sun="Sonne", grid="Netz", now="jetzt", departure_at="Abfahrt", nothing="Es muss nichts geladen werden",
        unknown_soc="Ladestand unbekannt: kein Plan", no_dep="Keine Abfahrt bekannt", missing="Es fehlen {kwh} kWh bis zur Abfahrt",
        pot_title="Höchste Viertelstunde und Leistungspreis je Ladeweise", not_ready="{n}× nicht fertig",
        w_as_is="wie bisher", w_guard="nur Spitzenwächter", w_fixed="Wallbox fertig-bis", w_spread="verteilt (Plugwhen)",
        pot_few="Potenzial: noch zu wenig Daten", pot_missing="Potenzial: es fehlen Daten",
        plugs_title="Angesteckt in den letzten 14 Tagen", no_plugs="Noch keine Steckzeiten mitgeschrieben",
        habit_title="Wann lädst du? kWh je Wochentag im Durchschnitt", habit_day="tagsüber (9–17 Uhr)", habit_night="nachts (20–7 Uhr)", habit_rest="sonst",
        latest="spätestens ab", hz_title="Die nächsten Abfahrten: woher kommt der Strom?", hz_sun="Sonne im selben Fenster", hz_pre="mit Sonne vorgeladen",
        hz_grid="Netz", hz_none="Für die nächsten Abfahrten ist nichts nachzuladen", hz_unknown="Ladestand unbekannt: keine Vorschau",
        hz_trips="Keine Abfahrten gelernt: keine Vorschau", hz_saved="Vorladen mit Sonne spart {x} kWh Netzstrom", hz_nosun="Ohne Solarprognose kommt alles aus dem Netz, verteilt", hz_unk="Netz, Sonne noch unbekannt",
        hz_until="Prognose bis {d}: graue Balken können noch Sonne bekommen",
        habit_few="Ladegewohnheit: noch zu wenig Daten (28 Tage nötig)", habit_foot="nachts {n} % · tagsüber {d} % · Wochenende {w} % der Energie",
        sw_title="Sonnenfenster: wann das Anstecken bei Sonne Sinn macht", sw_home="Auto zu Hause", sw_sun="Sonne verfügbar", sw_rec="empfohlen: Anstecken lohnt",
        sw_nosun="Ohne Solarprognose gibt es keine Sonnenfenster", sw_none="Keine Sonne in den Zeiten, in denen das Auto zu Hause ist",
        sw_best="Am sinnvollsten: {d} {a}–{b}, bis zu {k} kWh", sw_only="Sonne da, aber nichts zu laden: {d} {a}–{b}",
        sp_title="Sonnenladeplan: Sonne und Netz je Tag", sp_planned="Sonne eingeplant", sp_unused="Sonne ungenutzt", sp_grid="Netz",
        sp_soc="Abfahrt {p} %", sp_unknown="Prognose fehlt", sp_flag="viel Sonne, die das Auto nicht erreicht",
        sp_away="Auto meist weg, wenn die Sonne scheint", sp_not_plugged="Auto zu Hause, aber dann meist nicht angesteckt",
        sp_no_habit="noch keine Ansteckzeiten gelernt (14 Tage nötig)",
        sp_no_sun_mode="Wallbox nur mit Start/Stopp, ohne Sonnenmodus: Plugwhen plant hier nur Netz",
        sp_evcc="evcc lädt nach seinem eigenen Plan; die Balken zeigen Plugwhens Erwartung",
        sp_basis_none="Sonne zählt erst, wenn 14 Tage Ansteckzeiten gelernt sind: bis dahin wird ohne Sonne geplant",
        k_title="Kosten je Woche: Netz und Sonne (entgangene Einspeisung)", k_grid="Netz", k_sun="Sonne",
        k_none="Noch keine Ladung mit Kosten in den letzten Wochen", k_last="Letzte Ladung: {e} für {k} kWh",
        k_est="ohne Sonnenmessung: alles als Netz gezählt", k_alt="Kosten je Woche",
        m_title="Letzte Hinweise", m_today="Heute", m_yesterday="Gestern", m_sun="Sonne", m_grid="Netz",
        m_kinds=dict(safety="Sicherheit", warn="Warnung", remind="Erinnerung", ahead="Vorschau", done="Fertig", pause="Pause", learn="Lernen", info="Hinweis"),
    ),
    "en": dict(
        cover="Days on which the range would have been enough", only_reserve="fixed reserve only ({km} km)", with_learning="reserve plus learned",
        departure="Ready in time per weekday (plan until the early departure)", days_checked="{n} days checked", no_data="Too little data yet",
        ready_title="Days on which the car would have been ready in time", ready_median="plan until the usual departure", ready_early="plan until the early departure",
        wd=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], agree="plan and wallbox agreed", differ="differed",
        shadow_title="Plan against reality, hours per day", no_shadow="No data yet: the comparison fills up day by day",
        shadow_learning="Still learning · {n} of {m} days with a comparison",
        hours="h", sun="sun", grid="grid", now="now", departure_at="departure", nothing="Nothing needs to be charged",
        unknown_soc="State of charge unknown: no plan", no_dep="No departure known", missing="{kwh} kWh missing at departure",
        pot_title="Highest quarter hour and demand charge per way of charging", not_ready="{n}x not ready",
        w_as_is="as it was", w_guard="peak guard only", w_fixed="wallbox ready-by", w_spread="spread (Plugwhen)",
        pot_few="Potential: too little data yet", pot_missing="Potential: data missing",
        plugs_title="Plugged in over the last 14 days", no_plugs="No plug-in times recorded yet",
        habit_title="When do you charge? kWh per weekday on average", habit_day="during the day (9 to 17 h)", habit_night="at night (20 to 7 h)", habit_rest="otherwise",
        latest="latest start", hz_title="The next departures: where does the energy come from?", hz_sun="sun in the same window", hz_pre="charged ahead with the sun",
        hz_grid="grid", hz_none="Nothing to charge for the next departures", hz_unknown="State of charge unknown: no preview",
        hz_trips="No departures learned: no preview", hz_saved="Charging ahead with the sun saves {x} kWh of grid energy", hz_nosun="Without a solar forecast everything comes from the grid, spread", hz_unk="grid, sun not known yet",
        hz_until="Forecast until {d}: grey bars may still get sun",
        habit_few="Charging habit: too little data yet (28 days needed)", habit_foot="night {n} % · day {d} % · weekend {w} % of the energy",
        sw_title="Sun windows: when plugging in with the sun makes sense", sw_home="car at home", sw_sun="sun available", sw_rec="recommended: worth plugging in",
        sw_nosun="Without a solar forecast there are no sun windows", sw_none="No sun at the times the car is at home",
        sw_best="Best: {d} {a}-{b}, up to {k} kWh", sw_only="Sun, but nothing to charge: {d} {a}-{b}",
        sp_title="Sun charging plan: sun and grid per day", sp_planned="sun planned", sp_unused="sun not used", sp_grid="grid",
        sp_soc="departure {p} %", sp_unknown="no forecast", sp_flag="much sun that does not reach the car",
        sp_away="car mostly away while the sun shines", sp_not_plugged="car at home, but usually not plugged in then",
        sp_no_habit="no plug-in times learned yet (14 days needed)",
        sp_no_sun_mode="wallbox with start/stop only, no sun mode: Plugwhen plans grid only here",
        sp_evcc="evcc charges by its own plan; the bars show what Plugwhen expects",
        sp_basis_none="The sun counts once 14 days of plug-in times are learned: until then the plan does without it",
        k_title="Costs per week: grid and sun (feed-in given up)", k_grid="grid", k_sun="sun",
        k_none="No charge with costs in the last weeks yet", k_last="Last charge: {e} for {k} kWh",
        k_est="no sun measurement: all counted as grid", k_alt="Costs per week",
        m_title="Latest messages", m_today="Today", m_yesterday="Yesterday", m_sun="sun", m_grid="grid",
        m_kinds=dict(safety="Safety", warn="Warning", remind="Reminder", ahead="Preview", done="Done", pause="Pause", learn="Learning", info="Note"),
    ),
}


def _t(lang: str | None) -> dict[str, Any]:
    return T["de" if (lang or "").lower().startswith("de") else "en"]


def _svg(w: int, h: int, body: str) -> str:
    return f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {w} {h}' width='{w}' font-family='sans-serif' font-size='12'>{body}</svg>"


def _fl() -> str:
    """The grey of tracks, grid lines and grey bars in the colour scheme set now (ui_bausteine.FARBSCHEMATA; `mittel`: GREY)."""
    return ui.FLAECHE


def _text(x: float, y: float, s: str, anchor: str = "start", fill: str | None = None, weight: str = "400", size: int | None = None) -> str:
    sz = f" font-size='{size}'" if size else ""
    return f"<text x='{x:.1f}' y='{y:.1f}' text-anchor='{anchor}' fill='{fill or ui.TEXT_LEISE}' font-weight='{weight}'{sz}>{ui.escape(s)}</text>"


def chart_learning(check: dict[str, Any] | None, lang: str | None = None) -> str:
    t = _t(lang)
    W, H = 640, 330
    n = (check or {}).get("days") or 0
    if not check or check.get("coverage_reserve_pct") is None or n == 0:
        return _svg(W, 60, _text(10, 34, t["no_data"], size=14))
    body = [_text(10, 20, t["cover"], weight="700", size=13)]
    rows = [(t["only_reserve"].format(km=int(check.get("reserve_km") or 0)), check["coverage_reserve_pct"], _fl()),
            (t["with_learning"], check["coverage_learned_pct"], GREEN)]
    left, bar_w = 190, 380
    for i, (label, pct, colour) in enumerate(rows):
        y = 34 + i * 34
        body.append(_text(left - 8, y + 17, label, "end"))
        body.append(f"<rect x='{left}' y='{y}' width='{bar_w}' height='24' rx='5' fill='{_fl()}' fill-opacity='0.18'/>")
        body.append(f"<rect x='{left}' y='{y}' width='{max(2.0, bar_w * pct / 100):.1f}' height='24' rx='5' fill='{colour}'/>")
        body.append(_text(left + bar_w + 8, y + 17, f"{pct} %", weight="700", fill=colour, size=13))
    body.append(_text(left, 112, t["days_checked"].format(n=n), size=11))

    shift = 0
    if check.get("ready_median_pct") is not None:
        H, shift = 440, 104
        body.append(_text(10, 150, t["ready_title"], weight="700", size=13))
        for i, (label, pct, colour) in enumerate(((t["ready_median"], check["ready_median_pct"], _fl()),
                                                   (t["ready_early"], check["ready_early_pct"], GREEN))):
            y = 164 + i * 34
            body.append(_text(left - 8, y + 17, label, "end"))
            body.append(f"<rect x='{left}' y='{y}' width='{bar_w}' height='24' rx='5' fill='{_fl()}' fill-opacity='0.18'/>")
            body.append(f"<rect x='{left}' y='{y}' width='{max(2.0, bar_w * pct / 100):.1f}' height='24' rx='5' fill='{colour}'/>")
            body.append(_text(left + bar_w + 8, y + 17, f"{pct} %", weight="700", fill=colour, size=13))

    body.append(_text(10, 150 + shift, t["departure"], weight="700", size=13))
    top, ph = 176 + shift, 110
    step = (W - 36) / 7
    bw = step - 22
    body.append(f"<line x1='10' y1='{top + ph}' x2='{W - 10}' y2='{top + ph}' stroke='{_fl()}' stroke-opacity='0.4'/>")
    for wd, day in enumerate(check.get("departure_by_weekday") or []):
        x = 22 + wd * step
        pct = day.get("ready_early_pct")
        if pct is None:
            body.append(f"<rect x='{x}' y='{top + ph - 3}' width='{bw}' height='3' fill='{_fl()}' fill-opacity='0.35'/>")
        else:
            hh = max(2.0, ph * pct / 100)
            colour = GREEN if pct >= 75 else BLUE if pct >= 50 else RED
            body.append(f"<rect x='{x}' y='{top + ph - hh:.1f}' width='{bw}' height='{hh:.1f}' rx='4' fill='{colour}'/>")
            body.append(_text(x + bw / 2, top + ph - hh - 5, f"{pct} %", "middle", size=11))
        body.append(_text(x + bw / 2, top + ph + 16, t["wd"][wd], "middle"))
        if day.get("days"):
            body.append(_text(x + bw / 2, top + ph + 30, f"n={day['days']}", "middle", size=10))
    return _svg(W, H, "".join(body))


def chart_shadow(days: dict[str, dict[str, float]] | None, today: date, lang: str | None = None, count: int = 14) -> str:
    """One bar per day of the last `count` days: green = hours in which the decision and the wallbox agreed, red = hours in
    which they differed (the wallbox charged although Plugwhen would have paused, or stood still in a planned window)."""
    t = _t(lang)
    W, H = 640, 250
    rows = []
    for i in range(count - 1, -1, -1):
        d = today - timedelta(days=i)
        v = (days or {}).get(d.isoformat())
        agree = ((v.get("charge_charging", 0) + v.get("pause_idle", 0)) / 3600) if v else 0.0
        differ = ((v.get("pause_charging", 0) + v.get("charge_idle", 0)) / 3600) if v else 0.0
        rows.append((d, agree, differ))
    compared = sum(1 for _, a, b in rows if a + b > 0.05)
    if compared < SHADOW_MIN_DAYS:                                 # a value only when it says something
        return _svg(W, 60, _text(10, 34, t["shadow_learning"].format(n=compared, m=SHADOW_MIN_DAYS), size=14))
    top, ph = 40, 150
    vmax = max(4.0, max(a + b for _, a, b in rows))
    vmax = float(int(vmax) + 1)
    bw = (W - 60) / count
    body = [_text(10, 20, t["shadow_title"], weight="700", size=13)]
    for k in range(0, int(vmax) + 1, max(1, int(vmax) // 4)):
        y = top + ph - ph * k / vmax
        body.append(f"<line x1='36' y1='{y:.1f}' x2='{W - 10}' y2='{y:.1f}' stroke='{_fl()}' stroke-opacity='0.2'/>")
        body.append(_text(30, y + 4, f"{k}", "end", size=10))
    for i, (d, agree, differ) in enumerate(rows):
        x = 40 + i * bw
        h1, h2 = ph * agree / vmax, ph * differ / vmax
        if agree > 0.02:
            body.append(f"<rect x='{x + 2:.1f}' y='{top + ph - h1:.1f}' width='{bw - 4:.1f}' height='{h1:.1f}' fill='{GREEN}'/>")
        if differ > 0.02:
            body.append(f"<rect x='{x + 2:.1f}' y='{top + ph - h1 - h2:.1f}' width='{bw - 4:.1f}' height='{h2:.1f}' fill='{RED}'/>")
        if d.weekday() == 0 or i == count - 1:
            body.append(_text(x + bw / 2, top + ph + 16, d.strftime("%d.%m."), "middle", size=10))
    ly = H - 14
    body.append(f"<rect x='40' y='{ly - 9}' width='10' height='10' fill='{GREEN}'/>" + _text(55, ly, t["agree"], size=11))
    body.append(f"<rect x='300' y='{ly - 9}' width='10' height='10' fill='{RED}'/>" + _text(315, ly, t["differ"], size=11))
    body.append(_text(W - 10, top - 8, t["hours"], "end", size=10))
    return _svg(W, H, "".join(body))


def _msg(text: str, colour: str | None = None) -> str:
    return _svg(640, 56, _text(10, 34, text, fill=colour, size=15, weight="600"))


def _as_dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v
    try:
        return datetime.fromisoformat(str(v))
    except (TypeError, ValueError):
        return None


def chart_plan(plan: dict[str, Any] | None, now: datetime, max_kw: float, lang: str | None = None) -> str:
    """Timeline from now to the departure with the planned charging windows (height = power, yellow part = sun, blue = grid)."""
    t = _t(lang)
    status = (plan or {}).get("status")
    dep = _as_dt((plan or {}).get("departure"))
    if status in (None, "unknown_soc"):
        return _msg(t["unknown_soc"])
    if status == "no_departure" or dep is None:
        return _msg(t["no_dep"])
    if status == "not_needed":
        return _msg(f"✓ {t['nothing']} · {t['departure_at']} {t['wd'][dep.weekday()]} {dep:%H:%M}", GREEN)
    # narrow and with large type: on a phone the chart is shrunk to the width of the card
    W, H, L, R, top, ph = 480, 214, 12, 12, 40, 112
    start = now.replace(minute=0, second=0, microsecond=0)
    end = min(dep, start + timedelta(hours=72))
    span = max(1.0, (end - start).total_seconds())
    tz = now.tzinfo

    def x(tt: datetime) -> float:
        return L + (W - L - R) * max(0.0, min(1.0, (tt - start).total_seconds() / span))

    def width(text: str, size: int) -> float:   # rough width of a text, to leave out labels that would collide
        return len(text) * size * 0.58

    body = [f"<rect x='{L}' y='{top}' width='{W - L - R}' height='{ph}' rx='6' fill='{_fl()}' fill-opacity='0.10'/>"]
    step = 1 if span <= 6 * 3600 else 2 if span <= 12 * 3600 else 3 if span <= 20 * 3600 else 6 if span <= 40 * 3600 else 12
    tt = start + timedelta(hours=(step - start.hour % step) % step)
    while tt <= end:
        xx = x(tt)
        body.append(f"<line x1='{xx:.1f}' y1='{top}' x2='{xx:.1f}' y2='{top + ph}' stroke='{_fl()}' stroke-opacity='0.25'/>")
        body.append(_text(xx, top + ph + 19, f"{tt.hour}", "middle", size=14))
        if tt.hour == 0:   # midnight: the hour stays '0', the new day is written small below it (a bare 'Wed' read as 'charging on Wednesday')
            body.append(_text(xx, top + ph + 34, f"{t['wd'][tt.weekday()]} {tt:%d.%m.}", "middle", size=12, weight="700"))
        tt += timedelta(hours=step)
    peak = max([max_kw] + [float(w.get("peak_kw") or 0) for w in (plan or {}).get("windows", [])]) or 1.0
    labels: list[tuple[float, float, float, float, str, str]] = []
    for w in (plan or {}).get("windows", []):
        a, b = _as_dt(w.get("start")), _as_dt(w.get("end"))
        if a is None or b is None or b <= now:
            continue
        x1, x2 = x(max(a, now)), x(min(b, end))      # what lies before now is no longer part of the plan
        hh = max(6.0, ph * float(w.get("peak_kw") or 0) / peak)
        energy = float(w.get("energy_kwh") or 0)
        sun = min(1.0, float(w.get("available_kwh") or 0) / energy) if energy > 0 else 0.0
        y0 = top + ph - hh
        body.append(f"<rect x='{x1:.1f}' y='{y0:.1f}' width='{max(2.0, x2 - x1):.1f}' height='{hh:.1f}' fill='{BLUE}'/>")
        if sun > 0.01:
            body.append(f"<rect x='{x1:.1f}' y='{top + ph - hh * sun:.1f}' width='{max(2.0, x2 - x1):.1f}' height='{hh * sun:.1f}' fill='{SUN}'/>")
        when = f"{max(a, now).astimezone(tz):%H:%M}–{b.astimezone(tz):%H:%M}"
        kwh = f"{energy:.1f} kWh"
        labels.append(((x1 + x2) / 2, x2 - x1, y0, hh, when, kwh))
    taken: list[tuple[float, float, float, float]] = [(L, W - R, top - 32, top - 1)]   # boxes used by a text: x0, x1, y0, y1; the row of 'now' and the departure is kept free
    ls = _as_dt((plan or {}).get("latest_start"))
    if ls is not None and start <= ls < end and status in ("planned", "infeasible"):          # the latest start at full power
        xl = x(ls)
        body.append(f"<line x1='{xl:.1f}' y1='{top}' x2='{xl:.1f}' y2='{top + ph}' stroke='{RED}' stroke-width='1.5' stroke-dasharray='5 4'/>")
        latest = f"{t['latest']} {t['wd'][ls.weekday()]} {ls:%H:%M}"
        wl = width(latest, 13)
        if xl - 5 - wl < x(now) + 8 and xl + 5 + wl <= W - R:   # no room left of the line (now is right there): put it right of it
            body.append(_text(xl + 5, top + 16, latest, "start", fill=RED, size=13))
            taken.append((xl + 5, xl + 5 + wl, top + 2, top + 20))
        else:
            body.append(_text(xl - 5, top + 16, latest, "end", fill=RED, size=13))
            taken.append((xl - 5 - wl, xl - 5, top + 2, top + 20))
    body += _window_labels(labels, taken, L, W - R, top, width)
    xd = x(end)
    dep_label = f"{t['departure_at']} {t['wd'][dep.weekday()]} {dep:%H:%M}"
    body.append(f"<line x1='{xd:.1f}' y1='{top - 8}' x2='{xd:.1f}' y2='{top + ph}' stroke='{RED}' stroke-width='2.5'/>")
    body.append(_text(min(xd, W - R), top - 14, dep_label, "end", fill=RED, weight="700", size=15))
    xn = x(now)   # the current time: orange, so it is never mistaken for the red departure or latest start
    body.append(f"<line x1='{xn:.1f}' y1='{top - 6}' x2='{xn:.1f}' y2='{top + ph}' stroke='{ORANGE}' stroke-width='2.5'/>"
                f"<path d='M{xn - 6:.1f} {top - 9} L{xn + 6:.1f} {top - 9} L{xn:.1f} {top - 1} Z' fill='{ORANGE}'/>")
    now_label, nx = f"{t['now']} {now:%H:%M}", max(L, xn - 6)
    if nx + width(now_label, 15) < min(xd, W - R) - width(dep_label, 15) - 8:   # left out when the departure is right next to it
        body.append(_text(nx, top - 14, now_label, fill=ORANGE, weight="700", size=15))
    ly = H - 10
    body.append(f"<rect x='{L}' y='{ly - 11}' width='12' height='12' fill='{SUN}'/>" + _text(L + 17, ly, t["sun"], size=14))
    body.append(f"<rect x='{L + 96}' y='{ly - 11}' width='12' height='12' fill='{BLUE}'/>" + _text(L + 113, ly, t["grid"], size=14))
    if status == "infeasible":
        body.append(_text(W - R, ly, t["missing"].format(kwh=(plan or {}).get("shortfall_kwh")), "end", fill=RED, weight="700", size=14))
    return _svg(W, H, "".join(body))



def _window_labels(labels, taken, left: float, right: float, top: float, width) -> list[str]:
    """From when to when and how much, for each charging window. Inside the bar when it is tall and wide enough, else above it;
    a label may be wider than its bar but never covers another label (then only the energy, or nothing)."""
    out: list[str] = []

    def free(x0: float, x1: float, y0: float, y1: float) -> bool:
        return x0 >= left and x1 <= right and all(x1 < a or x0 > b or y1 < c or y0 > d for a, b, c, d in taken)

    def place(mid: float, text: str, size: int, y: float, **kw: str) -> bool:
        w = width(text, size)
        x0 = min(max(mid - w / 2, left + 3), right - w - 3)   # the 3 px margin of the box stays inside the chart too
        box = (x0 - 3, x0 + w + 3, y - size, y + 2)
        if not free(*box):
            return False
        taken.append(box)
        out.append(_text(x0 + w / 2, y, text, "middle", size=size, **kw))
        return True

    for mid, room, y0, hh, when, kwh in labels:
        if hh >= 40 and room >= width(when, 13) + 6:
            place(mid, when, 13, y0 + 17, fill="#ffffff", weight="700")
            place(mid, kwh, 13, y0 + 34, fill="#ffffff")
            continue
        if place(mid, when, 13, y0 - 22, weight="700"):
            place(mid, kwh, 12, y0 - 6)
            continue
        # no room right above the bar (a narrow window next to another one): one line, higher up if need be
        if any(top + 14 <= y and place(mid, f"{when} · {kwh}", 12, y) for y in (y0 - 6, y0 - 40, y0 - 56, top + 36)):
            continue
        # still no room: the start time and the energy, short, above the bar
        if place(mid, when.split("–")[0], 13, y0 - 22, weight="700"):
            place(mid, kwh, 12, y0 - 6)
        else:
            place(mid, kwh, 12, y0 - 6)
    return out

def chart_potential(potential: dict[str, Any] | None, lang: str | None = None, currency: str = "€") -> str:
    """Per way of charging one bar: the highest quarter hour of a month (kW); behind it the demand charge per year and how often
    the car would not have been ready."""
    t = _t(lang)
    p = potential or {}
    if p.get("status") == "too_little_data":
        return _msg(t["pot_few"])
    if p.get("status") != "ok" or not p.get("strategies"):
        return _msg(t["pot_missing"])
    rows = []
    for key in ("as_is", "guard", "fixed", "spread"):
        st = p["strategies"].get(key)
        if not st or not st.get("peaks"):
            continue
        rows.append((t["w_" + key], max(st["peaks"].values()), st.get("cost_per_year"), int(st.get("not_ready") or 0), key))
    if not rows:
        return _msg(t["pot_missing"])
    W, L, bar_w, rh = 640, 160, 300, 34
    H = 40 + rh * len(rows) + 10
    vmax = max(r[1] for r in rows) or 1.0
    body = [_text(10, 20, t["pot_title"], weight="700", size=13)]
    for i, (label, kw, cost, miss, key) in enumerate(rows):
        y = 34 + i * rh
        colour = GREEN if key == "spread" else BLUE if key == "guard" else _fl()
        body.append(_text(L - 8, y + 17, label, "end"))
        body.append(f"<rect x='{L}' y='{y}' width='{max(2.0, bar_w * kw / vmax):.1f}' height='24' rx='5' fill='{colour}'/>")
        info = f"{kw:.1f} kW" + (f" · {int(cost)} {currency}" if cost is not None else "")
        body.append(_text(L + bar_w * kw / vmax + 8, y + 17, info, weight="700", size=12))
        if miss:
            body.append(_text(W - 10, y + 17, t["not_ready"].format(n=miss), "end", fill=RED, weight="700", size=11))
    return _svg(W, H, "".join(body))


def chart_plugs(intervals: list[tuple[datetime, datetime | None]] | None, now: datetime, lang: str | None = None, days: int = 14) -> str:
    """One strip per day (0 to 24 h) for the last `days` days; blue where the car was plugged in."""
    t = _t(lang)
    if not intervals:
        return _msg(t["no_plugs"])
    W, L, R, top, rh = 640, 74, 16, 30, 14
    H = top + days * rh + 30
    pw = W - L - R
    body = [_text(10, 20, t["plugs_title"], weight="700", size=13)]
    for h in (0, 6, 12, 18, 24):
        xx = L + pw * h / 24
        body.append(f"<line x1='{xx:.1f}' y1='{top}' x2='{xx:.1f}' y2='{top + days * rh}' stroke='{_fl()}' stroke-opacity='0.25'/>")
        body.append(_text(xx, top + days * rh + 14, f"{h}", "middle", size=10))
    for i in range(days):
        d = (now - timedelta(days=days - 1 - i)).date()
        d0 = datetime.combine(d, time(0), tzinfo=now.tzinfo)
        d1 = d0 + timedelta(days=1)
        y = top + i * rh
        body.append(f"<rect x='{L}' y='{y + 2}' width='{pw}' height='{rh - 4}' fill='{_fl()}' fill-opacity='0.10'/>")
        body.append(_text(L - 6, y + rh - 3, f"{t['wd'][d.weekday()]} {d:%d.%m.}", "end", size=10))
        for a, b in intervals:
            b = b or now
            lo, hi = max(a, d0), min(b, d1, now)
            if hi > lo:
                x1 = L + pw * (lo - d0).total_seconds() / 86400
                x2 = L + pw * (hi - d0).total_seconds() / 86400
                body.append(f"<rect x='{x1:.1f}' y='{y + 2}' width='{max(1.5, x2 - x1):.1f}' height='{rh - 4}' fill='{BLUE}'/>")
    return _svg(W, H, "".join(body))


def chart_habit(habit: dict[str, Any] | None, lang: str | None = None) -> str:
    """Stacked bars per weekday (kWh on an average day of that weekday): night at the bottom (blue), in between (grey), during the day
    on top (yellow)."""
    t = _t(lang)
    if not habit or habit.get("status") != "ok" or not habit.get("weekday"):
        return _msg(t["habit_few"])
    W, H, L, R, top, ph = 640, 290, 40, 16, 40, 170
    days = habit["weekday"]
    vmax = max(4.0, max(d["kwh_per_day"] for d in days))
    vmax = float(int(vmax) + 1)
    step = max(1, int(vmax) // 4)
    body = [_text(10, 20, t["habit_title"], weight="700", size=13)]
    for k in range(0, int(vmax) + 1, step):
        y = top + ph - ph * k / vmax
        body.append(f"<line x1='{L}' y1='{y:.1f}' x2='{W - R}' y2='{y:.1f}' stroke='{_fl()}' stroke-opacity='0.2'/>")
        body.append(_text(L - 6, y + 4, f"{k}", "end", size=10))
    bw = (W - L - R) / 7
    for i, d in enumerate(days):
        x = L + i * bw
        base = top + ph
        for key, colour in (("night_kwh_per_day", BLUE), ("rest_kwh_per_day", _fl()), ("day_kwh_per_day", SUN)):
            h = ph * d[key] / vmax
            if h > 0.5:
                base -= h
                body.append(f"<rect x='{x + 8:.1f}' y='{base:.1f}' width='{bw - 16:.1f}' height='{h:.1f}' fill='{colour}'/>")
        if d["kwh_per_day"] > 0:
            body.append(_text(x + bw / 2, base - 5, f"{d['kwh_per_day']:.1f}", "middle", size=11))
        body.append(_text(x + bw / 2, top + ph + 16, t["wd"][d["weekday"]], "middle"))
        body.append(_text(x + bw / 2, top + ph + 29, f"n={d['days']}", "middle", size=10))
    ly = H - 28
    for j, (key, colour) in enumerate((("habit_day", SUN), ("habit_night", BLUE), ("habit_rest", _fl()))):
        x = L + j * 190
        body.append(f"<rect x='{x}' y='{ly - 9}' width='10' height='10' fill='{colour}'/>" + _text(x + 15, ly, t[key], size=11))
    foot = t["habit_foot"].format(n=habit.get("night_share_pct"), d=habit.get("day_share_pct"), w=habit.get("weekend_share_pct"))
    body.append(_text(L, H - 8, foot, size=11))
    return _svg(W, H, "".join(body))


def chart_horizon(horizon: dict[str, Any] | None, lang: str | None = None) -> str:
    """Per coming departure one stacked bar of the energy it needs from the wallbox: sun in the same window (yellow), sun charged in
    advance (orange), grid (blue); below the bar the latest start at the preferred power. Without a solar forecast everything is grid."""
    t = _t(lang)
    status = (horizon or {}).get("status")
    if horizon is None or status == "unknown_soc":
        return _msg(t["hz_unknown"])
    if status == "no_trips":
        return _msg(t["hz_trips"])
    if status == "no_need":
        return _msg(f"✓ {t['hz_none']}", GREEN)
    days = (horizon.get("days") or [])[:8]                      # the first eight departures fit the chart, the numbers cover more
    if not days:
        return _msg(t["hz_trips"])
    W, L, R, top, ph = 640, 40, 16, 40, 150
    unknown = any(d.get("sun_known") is False for d in days)
    H = 316 if unknown else 300
    vmax = float(int(max(4.0, max(float(d.get("need_kwh") or 0) for d in days))) + 1)
    step = max(1, int(vmax) // 4)
    body = [_text(10, 20, t["hz_title"], weight="700", size=13)]
    for k in range(0, int(vmax) + 1, step):
        y = top + ph - ph * k / vmax
        body.append(f"<line x1='{L}' y1='{y:.1f}' x2='{W - R}' y2='{y:.1f}' stroke='{_fl()}' stroke-opacity='0.2'/>")
        body.append(_text(L - 6, y + 4, f"{k}", "end", size=10))
    bw = (W - L - R) / len(days)
    for i, d in enumerate(days):
        dep = _as_dt(d.get("departure"))
        x = L + i * bw
        base = top + ph
        grid_colour = _fl() if d.get("sun_known") is False else BLUE      # beyond the solar forecast: the sun is not known yet
        for key, colour in (("sun_direct_kwh", SUN), ("precharge_kwh", ORANGE), ("grid_kwh", grid_colour)):
            h = ph * float(d.get(key) or 0) / vmax
            if h > 0.5:
                base -= h
                body.append(f"<rect x='{x + 14:.1f}' y='{base:.1f}' width='{bw - 28:.1f}' height='{h:.1f}' fill='{colour}'/>")
        need = float(d.get("need_kwh") or 0)
        if need > 0:
            body.append(_text(x + bw / 2, base - 5, f"{need:.1f} kWh", "middle", size=11))
        if dep is not None:
            body.append(_text(x + bw / 2, top + ph + 16, f"{t['wd'][dep.weekday()]} {dep:%H:%M}", "middle"))
        ls = _as_dt(d.get("latest_start_pref"))
        if ls is not None and float(d.get("grid_kwh") or 0) > 0:
            body.append(_text(x + bw / 2, top + ph + 30, f"{t['latest']}", "middle", size=10))
            body.append(_text(x + bw / 2, top + ph + 42, f"{t['wd'][ls.weekday()]} {ls:%H:%M}", "middle", size=10, weight="700"))
    ly = H - 30 - (16 if unknown else 0)
    for j, (key, colour) in enumerate((("hz_sun", SUN), ("hz_pre", ORANGE), ("hz_grid", BLUE))):
        xx = L + j * 200
        body.append(f"<rect x='{xx}' y='{ly - 9}' width='10' height='10' fill='{colour}'/>" + _text(xx + 15, ly, t[key], size=11))
    if unknown:
        until = _as_dt(horizon.get("sun_until"))
        last = until - timedelta(minutes=1) if until is not None else None      # the last day the forecast covers
        d_txt = f"{t['wd'][last.weekday()]} {last:%d.%m.}" if last is not None else "?"
        body.append(f"<rect x='{L}' y='{ly + 7}' width='10' height='10' fill='{_fl()}'/>" + _text(L + 15, ly + 16, t["hz_unk"], size=11))
        body.append(_text(L + 200, ly + 16, t["hz_until"].format(d=d_txt), size=11))
    saved = float(horizon.get("saved_grid_kwh") or 0)
    if saved > 0:
        body.append(_text(L, H - 8, t["hz_saved"].format(x=f"{saved:.0f}"), fill=ORANGE, weight="700", size=12))
    elif not horizon.get("sun_used"):
        body.append(_text(L, H - 8, t["hz_nosun"], size=11))
    return _svg(W, H, "".join(body))


def chart_sun_windows(horizon: dict[str, Any] | None, now: datetime, lang: str | None = None, days: int = 5) -> str:
    """One strip per day (0 to 24 h) for the next `days` days: grey where the car is expected at home (red tick = departure), yellow where
    the sun delivers power in that time, an orange frame where charging with the sun pays (it covers a need or replaces grid energy before a
    later departure). Needs a solar forecast; without one it says so."""
    t = _t(lang)
    status = (horizon or {}).get("status")
    if horizon is None or status in ("unknown_soc", "no_trips"):
        return _msg(t["hz_unknown"] if status == "unknown_soc" else t["hz_trips"])
    if not horizon.get("sun_used"):
        return _msg(t["sw_nosun"])
    wins = horizon.get("sun_windows") or []
    homes = [(_as_dt(d.get("window_start")), _as_dt(d.get("departure"))) for d in horizon.get("days") or []]
    homes = [(a, b) for a, b in homes if a and b]
    if not wins:
        return _msg(t["sw_none"])
    W, L, R, top, rh = 640, 74, 16, 34, 26
    H = top + days * rh + 50
    pw = W - L - R
    body = [_text(10, 20, t["sw_title"], weight="700", size=13)]
    for h in (0, 6, 12, 18, 24):
        xx = L + pw * h / 24
        body.append(f"<line x1='{xx:.1f}' y1='{top}' x2='{xx:.1f}' y2='{top + days * rh}' stroke='{_fl()}' stroke-opacity='0.25'/>")
        body.append(_text(xx, top + days * rh + 14, f"{h}", "middle", size=10))

    def xpos(t0: datetime, d0: datetime) -> float:
        return L + pw * max(0.0, min(86400.0, (t0 - d0).total_seconds())) / 86400

    for i in range(days):
        d = (now + timedelta(days=i)).date()
        d0 = datetime.combine(d, time(0), tzinfo=now.tzinfo)
        d1 = d0 + timedelta(days=1)
        y = top + i * rh
        body.append(f"<rect x='{L}' y='{y + 2}' width='{pw}' height='{rh - 4}' fill='{_fl()}' fill-opacity='0.08'/>")
        body.append(_text(L - 6, y + rh - 9, f"{t['wd'][d.weekday()]} {d:%d.%m.}", "end", size=10))
        for a, b in homes:
            lo, hi = max(a, d0), min(b, d1)
            if hi > lo:
                body.append(f"<rect x='{xpos(lo, d0):.1f}' y='{y + 2}' width='{max(1.5, xpos(hi, d0) - xpos(lo, d0)):.1f}' height='{rh - 4}' "
                            f"fill='{_fl()}' fill-opacity='0.35'/>")
            if d0 <= b < d1:
                body.append(f"<rect x='{xpos(b, d0) - 1:.1f}' y='{y + 1}' width='2' height='{rh - 2}' fill='{RED}'/>")
        for w in wins:
            a, b = _as_dt(w.get("from")), _as_dt(w.get("to"))
            if not a or not b:
                continue
            lo, hi = max(a, d0), min(b, d1)
            if hi > lo:
                x1, x2 = xpos(lo, d0), xpos(hi, d0)
                wide = max(1.5, x2 - x1)
                body.append(f"<rect x='{x1:.1f}' y='{y + 5}' width='{wide:.1f}' height='{rh - 10}' fill='{SUN}'/>")
                if w.get("purpose") in ("need", "precharge"):
                    body.append(f"<rect x='{x1 - 1.5:.1f}' y='{y + 3}' width='{wide + 3:.1f}' height='{rh - 6}' fill='none' stroke='{ORANGE}' stroke-width='2'/>")
        if i == 0:
            xn = xpos(now, d0)
            body.append(f"<line x1='{xn:.1f}' y1='{y}' x2='{xn:.1f}' y2='{y + rh}' stroke='{BLUE}' stroke-width='2'/>")
    ly = top + days * rh + 32
    for j, (key, colour, frame) in enumerate((("sw_home", _fl(), False), ("sw_sun", SUN, False), ("sw_rec", ORANGE, True))):
        x = L - 30 + j * 190
        if frame:
            body.append(f"<rect x='{x}' y='{ly - 9}' width='10' height='10' fill='none' stroke='{colour}' stroke-width='2'/>")
        else:
            opacity = "0.45" if colour == _fl() else "1"
            body.append(f"<rect x='{x}' y='{ly - 9}' width='10' height='10' fill='{colour}' fill-opacity='{opacity}'/>")
        body.append(_text(x + 15, ly, t[key], size=11))
    best = horizon.get("best_sun_window")
    if best and _as_dt(best.get("from")) and _as_dt(best.get("to")):
        a, b = _as_dt(best["from"]), _as_dt(best["to"])
        kwh = float(best.get("used_kwh") or best.get("sun_kwh") or 0)
        body.append(_text(L - 30, H - 8, t["sw_best"].format(d=t["wd"][a.weekday()], a=f"{a:%H:%M}", b=f"{b:%H:%M}", k=f"{kwh:.0f}"),
                          fill=ORANGE, weight="700", size=12))
    else:
        w0 = next((w for w in wins if _as_dt(w.get("from")) and _as_dt(w.get("to"))), None)
        if w0:
            a, b = _as_dt(w0["from"]), _as_dt(w0["to"])
            body.append(_text(L - 30, H - 8, t["sw_only"].format(d=t["wd"][a.weekday()], a=f"{a:%H:%M}", b=f"{b:%H:%M}"), size=11))
    return _svg(W, H, "".join(body))


def chart_sun_plan(plan: dict[str, Any] | None, lang: str | None = None) -> tuple[str | None, str]:
    """The sun charging plan (sonnenplan.sun_plan) as one stacked bar per day: sun planned (yellow), sun not used (pale yellow),
    grid (blue); below the day the state of charge at the departure; an orange "!" above a day with much sun that does not reach
    the car, its reason in a line below the chart. (None, "") without a forecast: then the dashboard shows nothing."""
    t = _t(lang)
    if not plan or plan.get("status") != "ok" or not plan.get("days"):
        return None, ""
    days = plan["days"]
    flagged = [d for d in days if d.get("flag")]
    reasons = list(dict.fromkeys(str(d.get("reason")) for d in flagged))
    none_basis = plan.get("sun_basis") == "none" and plan.get("sun_exec", True)
    evcc = plan.get("decides") == "evcc"   # KONZEPT_ALLE_WALLBOXEN L8: the graphic says who decides
    W, L, R, top, ph = 640, 40, 16, 44, 150
    H = top + ph + 62 + 16 * len(reasons) + (16 if none_basis else 0) + (16 if evcc else 0)
    vals = [float(d.get("sun_kwh") or 0) + float(d.get("grid_kwh") or 0) for d in days]
    vmax = float(int(max(4.0, max(vals))) + 1)
    step = max(1, int(vmax) // 4)
    body = [_text(10, 20, t["sp_title"], weight="700", size=13)]
    for k in range(0, int(vmax) + 1, step):
        y = top + ph - ph * k / vmax
        body.append(f"<line x1='{L}' y1='{y:.1f}' x2='{W - R}' y2='{y:.1f}' stroke='{_fl()}' stroke-opacity='0.2'/>")
        body.append(_text(L - 6, y + 4, f"{k}", "end", size=10))
    bw = (W - L - R) / len(days)
    alt = []
    for i, d in enumerate(days):
        x, base = L + i * bw, top + ph
        day = date.fromisoformat(d["date"])
        for key, colour, opacity in (("planned_kwh", SUN, "1"), ("unused_kwh", SUN, "0.35"), ("grid_kwh", BLUE, "1")):
            h = ph * float(d.get(key) or 0) / vmax
            if h > 0.5:
                base -= h
                body.append(f"<rect x='{x + 12:.1f}' y='{base:.1f}' width='{bw - 24:.1f}' height='{h:.1f}' fill='{colour}' fill-opacity='{opacity}'/>")
        if not d.get("sun_known"):
            body.append(_text(x + bw / 2, base - 5, t["sp_unknown"], "middle", size=10))
        if d.get("flag"):
            cy = base - 14
            body.append(f"<circle cx='{x + bw / 2:.1f}' cy='{cy:.1f}' r='8' fill='{ORANGE}'/>"
                        + _text(x + bw / 2, cy + 4, "!", "middle", fill="#ffffff", weight="700", size=12))
        body.append(_text(x + bw / 2, top + ph + 16, f"{t['wd'][day.weekday()]} {day:%d.%m.}", "middle"))
        if d.get("soc_departure_pct") is not None:
            body.append(_text(x + bw / 2, top + ph + 30, t["sp_soc"].format(p=f"{float(d['soc_departure_pct']):.0f}"), "middle", size=10))
        parts = [f"{t['wd'][day.weekday()]} {day:%d.%m.}"]
        if d.get("sun_known"):
            parts.append(f"{t['sun']} {float(d.get('sun_kwh') or 0):.0f} kWh, {t['sp_planned']} {float(d.get('planned_kwh') or 0):.0f} kWh")
        if d.get("grid_kwh") is not None:
            parts.append(f"{t['sp_grid']} {float(d['grid_kwh']):.0f} kWh")
        if d.get("flag"):
            parts.append(t["sp_" + str(d.get("reason"))])
        alt.append(", ".join(parts))
    ly = top + ph + 50
    for j, (key, colour, opacity) in enumerate((("sp_planned", SUN, "1"), ("sp_unused", SUN, "0.35"), ("sp_grid", BLUE, "1"))):
        xx = L + j * 190
        body.append(f"<rect x='{xx}' y='{ly - 9}' width='10' height='10' fill='{colour}' fill-opacity='{opacity}'/>" + _text(xx + 15, ly, t[key], size=11))
    y = ly + 16
    for r in reasons:
        body.append(f"<circle cx='{L + 5}' cy='{y - 4}' r='5' fill='{ORANGE}'/>" + _text(L + 15, y, f"{t['sp_flag']}: {t['sp_' + r]}", size=11))
        y += 16
    if none_basis:
        body.append(_text(L, y, t["sp_basis_none"], size=11))
        y += 16
    if evcc:
        body.append(_text(L, y, t["sp_evcc"], size=11))
    return _svg(W, H, "".join(body)), "; ".join(alt)


def _eur(x: float, lang: str | None, currency: str = "€") -> str:
    """2,52 € in German, €2.52 in English; another currency of Home Assistant the same way (2,52 CHF, CHF 2.52, $2.52; review
    05.12.2026, N5)."""
    cur = currency or "€"
    if (lang or "").lower().startswith("de"):
        return f"{x:.2f}".replace(".", ",") + " " + cur
    return f"{cur}{x:.2f}" if len(cur) == 1 else f"{cur} {x:.2f}"


def chart_costs(costs: dict[str, Any] | None, lang: str | None = None, currency: str = "€") -> tuple[str | None, str]:
    """(SVG, alt text): the costs of the last weeks as bars (kosten.costs), grid blue and sun yellow stacked, the sum above each bar,
    the latest charge below. (None, "") without a price: no chart."""
    if not costs:
        return None, ""
    t = _t(lang)
    weeks = costs.get("weeks") or []
    if not any(w.get("charges") for w in weeks):
        return _msg(t["k_none"]), t["k_none"]
    W, H, top, ph, left = 640, 250, 40, 140, 40
    vmax = max(1.0, max(float(w.get("eur") or 0.0) for w in weeks))
    step = (W - left - 10) / max(1, len(weeks))
    bw = step - 14
    body = [_text(10, 20, t["k_title"], weight="700", size=13),
            f"<line x1='{left}' y1='{top + ph}' x2='{W - 10}' y2='{top + ph}' stroke='{_fl()}' stroke-opacity='0.4'/>"]
    for i, w in enumerate(weeks):
        x = left + i * step + 7
        g, s_ = float(w.get("grid_eur") or 0.0), float(w.get("sun_eur") or 0.0)
        hg, hs = ph * g / vmax, ph * s_ / vmax
        if g > 0.004:
            body.append(f"<rect x='{x:.1f}' y='{top + ph - hg:.1f}' width='{bw:.1f}' height='{hg:.1f}' fill='{BLUE}'/>")
        if s_ > 0.004:
            body.append(f"<rect x='{x:.1f}' y='{top + ph - hg - hs:.1f}' width='{bw:.1f}' height='{hs:.1f}' fill='{SUN}'/>")
        if w.get("charges"):
            body.append(_text(x + bw / 2, top + ph - hg - hs - 5, _eur(float(w.get("eur") or 0.0), lang, currency), "middle", size=10))
        try:
            d = date.fromisoformat(str(w.get("monday")))
            body.append(_text(x + bw / 2, top + ph + 15, d.strftime("%d.%m."), "middle", size=10))
        except ValueError:
            pass
    ly = H - 34
    body.append(f"<rect x='{left}' y='{ly - 9}' width='10' height='10' fill='{BLUE}'/>" + _text(left + 15, ly, t["k_grid"], size=11))
    body.append(f"<rect x='{left + 120}' y='{ly - 9}' width='10' height='10' fill='{SUN}'/>" + _text(left + 135, ly, t["k_sun"], size=11))
    last = costs.get("last")
    if last:
        line = t["k_last"].format(e=_eur(float(last.get("eur") or 0.0), lang, currency), k=last.get("kwh"))
        if not last.get("measured"):
            line += " (" + t["k_est"] + ")"
        body.append(_text(left, H - 10, line, size=11))
    alt = t["k_alt"] + ": " + ", ".join(f"{w.get('monday')} {_eur(float(w.get('eur') or 0.0), lang, currency)}" for w in weeks if w.get("charges"))
    return _svg(W, H, "".join(body)), alt


MESSAGE_COLOURS = {"safety": RED, "warn": ORANGE, "remind": SUN, "ahead": BLUE, "done": GREEN, "pause": SLATE, "learn": VIOLET, "info": GREY}
MESSAGES_SHOWN = 10
MSG_W = ui.BREITE                                              # as wide as every graphic of the dashboard: the same scale on a phone
MSG_X_TIME, MSG_X_MARK, MSG_X_TEXT = 4, 84, 106                # time (left edge), centre of the marker, start of the text
MSG_SIZE, MSG_LINE, MSG_CHARS, MSG_LINES = ui.S_TEXT + 1, 20, 37, 5   # text 15 like the titles of the timeline; line height; characters per line; lines before it is cut
_SYMBOL_INK = "#0f172a"                                        # dark strokes on every dot colour (contrast above 4.5 on all eight)
# the symbols, drawn around (0, 0) inside a dot of radius 12; paths only, no emoji or font
_SYMBOLS = {
    "safety": "<path d='M0 -6V1'/><circle cx='0' cy='5' r='1.3' fill='INK' stroke='none'/>",
    "warn": "<path d='M0 -7.5L7.5 5.5H-7.5Z'/><path d='M0 -2V1.5'/><circle cx='0' cy='3.6' r='0.9' fill='INK' stroke='none'/>",
    "remind": "<path d='M-5 3Q-5 -6 0 -6Q5 -6 5 3Z'/><path d='M-6.5 3H6.5M-1.5 6.5H1.5'/>",
    "ahead": "<circle cx='0' cy='0' r='6.5'/><path d='M0 -3.5V0H3'/>",
    "done": "<path d='M-5.5 0.5L-1.8 4.2L5.5 -4'/>",
    "pause": "<rect x='-5' y='-5' width='3.4' height='10' fill='INK' stroke='none'/><rect x='1.6' y='-5' width='3.4' height='10' fill='INK' stroke='none'/>",
    "learn": "<path d='M-3.5 2C-7 -2 -5 -7 0 -7C5 -7 7 -2 3.5 2Z'/><path d='M-2.5 5H2.5'/>",
    "info": "<circle cx='0' cy='-5' r='1.4' fill='INK' stroke='none'/><path d='M0 -1.5V6'/>",
}
_SUN_PCT = re.compile(r"(\d{1,3}) ?% (?:Sonne|sun)(?!\w)")
_PAUSE_UNTIL = re.compile(r"^Pause (?:bis|until) (\d{2}):(\d{2})(?!\d)")


def _wrap(text: str, width: int, lines: int) -> list[str]:
    """`text` on at most `lines` lines of `width` characters; what does not fit ends in an ellipsis."""
    words, out, cur = text.split(), [], ""
    for w in words:
        while len(w) > width:   # a word longer than a line is cut
            if cur:
                out.append(cur)
                cur = ""
            out.append(w[:width])
            w = w[width:]
        if cur and len(cur) + 1 + len(w) > width:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        out.append(cur)
    if len(out) > lines:
        out = out[:lines]
        out[-1] = out[-1][:max(1, width - 1)].rstrip() + "…"
    return out


def _duration(minutes: int, lang: str | None) -> str:
    h, m = divmod(minutes, 60)
    return f"{h} h {m} min" if h and m else (f"{h} h" if h else f"{m} min")


def _symbol(kind: str, cy: float) -> str:
    """The marker of a message: a rounded square (28 px, like the squares of the timeline, a little larger for the symbol) in the
    colour of its kind with the symbol of the kind in it."""
    body = _SYMBOLS[kind].replace("INK", _SYMBOL_INK)
    return (f"<rect class='pt' x='{MSG_X_MARK - 14}' y='{cy - 14:.1f}' width='28' height='28' rx='8' fill='{MESSAGE_COLOURS[kind]}'/>"
            f"<g class='ic' data-k='{kind}' transform='translate({MSG_X_MARK} {cy:.1f}) scale(1.15)' fill='none' stroke='{_SYMBOL_INK}' "
            f"stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round'>{body}</g>")


def chart_messages(items: list[Any] | None, lang: str | None = None, now: datetime | None = None) -> tuple[str | None, str]:
    """"Latest messages" as a vertical timeline (concept KONZEPT_MELDUNGEN_ZEITLEISTE), made for a phone: the same width, fonts,
    colour tokens and line as the other graphics of the dashboard (ui_bausteine). Newest on top; per message the time (bold) on the
    left, a rounded marker on the line in the colour of its kind with a drawn symbol (safety, warn, remind, ahead, done, pause,
    learn, info; an old entry without `k` is read from its text, messages.kind_from_text; an unknown `k` is info), a pill with the
    name of the kind, and the text below it on up to three lines (cut with an ellipsis only after that). A separator per day (today,
    yesterday, the date). No title: the card has one. "Charge done" gets a small bar sun against grid when the text says the sun
    share, a pause its duration when the text says the end ("Pause until HH:MM"); otherwise no bar. Up to 10 entries; (None, "")
    without a readable entry: then the dashboard shows nothing. The second value is the text alternative (every message in full)."""
    t = _t(lang)
    now = now or datetime.now().astimezone()
    rows: list[tuple[datetime, str, str]] = []
    for x in items or []:
        try:
            when = datetime.fromisoformat(str(x["t"]))
            text = " ".join(str(x["text"]).split())
        except (TypeError, KeyError, ValueError):
            continue
        if not text:
            continue
        when = when.astimezone(now.tzinfo) if when.tzinfo and now.tzinfo else when.replace(tzinfo=now.tzinfo)
        k = x.get("k")
        kind = k if k in MESSAGE_COLOURS else ("info" if k else kind_from_text(text))
        rows.append((when, kind, text))
        if len(rows) == MESSAGES_SHOWN:
            break
    if not rows:
        return None, ""

    def day_label(d: date) -> str:
        return t["m_today"] if d == now.date() else (t["m_yesterday"] if d == now.date() - timedelta(days=1) else f"{d:%d.%m.}")

    TX, XR = MSG_X_TEXT, MSG_W - 4
    body, alt, y, last_day = [], [], 4.0, None
    marks: list[float] = []
    for when, kind, text in rows:
        if when.date() != last_day:
            last_day = when.date()
            body.append(ui.text(MSG_X_TIME, y + 16, day_label(last_day), weight="700", size=ui.S_TITEL, fill=ui.TEXT_STARK)
                        .replace("<text ", "<text class='day' ", 1))
            y += 34
        lines = _wrap(text, MSG_CHARS, MSG_LINES)
        bar = None   # (label, [(share, colour, part)], width) when the text allows it
        if kind == "done":
            m = _SUN_PCT.search(text)
            if m and int(m.group(1)) <= 100:
                pct = int(m.group(1))
                bar = (f"{pct} % {t['m_sun']}", [(pct / 100, SUN, "sun"), (1 - pct / 100, BLUE, "net")], 180.0)
        elif kind == "pause":
            m = _PAUSE_UNTIL.match(text)
            if m:
                until = when.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
                if until <= when:
                    until += timedelta(days=1)
                minutes = int((until - when).total_seconds() // 60)
                if 0 < minutes <= 24 * 60:
                    bar = (_duration(minutes, lang), [(1.0, SLATE, "pause")], max(8.0, 180.0 * minutes / (24 * 60)))
        marks.append(y + 11)
        body.append(ui.text(MSG_X_TIME, y + 16, f"{when:%H:%M}", weight="700", size=ui.S_TEXT + 1, fill=ui.TEXT_STARK)
                    .replace("<text ", "<text class='tm' ", 1))
        # the kind as a pill in its colour (dark text, as on the marker), left aligned at the text
        word = t["m_kinds"][kind]
        pw = ui.breite_von(word, ui.MIN_SCHRIFT, True) + 16
        body.append(f"<rect x='{TX}' y='{y:.1f}' width='{pw:.1f}' height='22' rx='11' fill='{MESSAGE_COLOURS[kind]}'/>"
                    + ui.text(TX + pw / 2, y + 16, word, "middle", weight="700", size=ui.MIN_SCHRIFT, fill=_SYMBOL_INK))
        base = y + 22 + 6 + 14
        for i, line in enumerate(lines):
            body.append(ui.text(TX, base + MSG_LINE * i, line, size=MSG_SIZE, fill=ui.TEXT_STARK).replace("<text ", "<text class='tx' ", 1))
        end = base + MSG_LINE * (len(lines) - 1)
        if bar:
            label, parts, width = bar
            bx, by = float(TX), end + 10
            for share, bc, part in parts:
                w = width * share
                if w > 0.5:
                    body.append(f"<rect class='bar' data-p='{part}' x='{bx:.1f}' y='{by:.1f}' width='{w:.1f}' height='12' rx='6' fill='{bc}'/>")
                    bx += w
            body.append(ui.text(bx + 8, by + 11, label))
            end = by + 12
        alt.append(f"{day_label(when.date())} {when:%H:%M} {t['m_kinds'][kind]}: {text}")
        y = end + 18
    H = y - 6
    line = (f"<line x1='{MSG_X_MARK}' y1='{marks[0]:.1f}' x2='{MSG_X_MARK}' y2='{marks[-1]:.1f}' stroke='{ui.FLAECHE}' "
            f"stroke-opacity='0.45' stroke-width='2'/>") if len(marks) > 1 else ""
    # the line first, then the separators and texts, the markers on top
    out = line + "".join(body) + "".join(_symbol(k, cy) for (_, k, _), cy in zip(rows, marks))
    alt_text = "; ".join(alt).replace("[", "(").replace("]", ")").replace(chr(10), " ")
    return _svg(MSG_W, H, out), alt_text
