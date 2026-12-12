"""The dashboard views "today" and "week" (pure Python, no Home Assistant imports). Display only: nothing here decides,
plans or switches; every number comes from what the plan, the look-ahead and the need already computed.

* `advice`: what to do today, as one headline and one sentence ("No need to plug in today - charge Tuesday night").
* `chart_fill`: the state of charge on its way to the target: in the battery, from the sun, from the grid, the target.
* `chart_way`: the way to the departure as a timeline: now, the sun window, the trips per day, the charging, the departure.
* `chart_week`: one row per day of the coming week (state of charge in the morning and in the evening, km, kWh, source) with
  the charging between the days.
* `today_view`: all of it for the plan sensor, each part on its own (a part that fails is left out, never the sensor).

The SVG is shown as an image (data URI), so it cannot read the theme: like `charts.py` it uses mid tones that read on a light
and a dark background, and it is 400 px wide for a phone. Every chart has a `<title>` and a text for the alt attribute.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from . import ui_bausteine as ui
    from .charts import _as_dt
except ImportError:  # pragma: no cover
    import ui_bausteine as ui
    from charts import _as_dt

W = ui.BREITE                 # width of every chart: a phone shows it about 1:1
URGENT = ("plug_in", "low", "too_late", "not_reachable")

T = {
    "de": dict(
        wd=["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"],
        wd_long=["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"],
        today="heute", tomorrow="morgen", now="jetzt",
        t_plug="Heute anstecken", t_plug_at="Heute anstecken – lädt ab {t}", t_keep="Angesteckt lassen",
        t_keep_at="Angesteckt lassen – lädt ab {t}", t_keep_now="Angesteckt lassen – lädt jetzt",
        t_later="Heute nicht anstecken – {w} laden", t_later_sun="Heute nicht anstecken – {w} mit Sonne laden",
        t_enough="Kein Laden nötig – reicht bis {d}", t_enough_all="Kein Laden nötig", t_urgent="Jetzt anstecken – das Ziel wird knapp",
        w_night="{d}nacht", w_day="{d}", w_tonight="heute Nacht", w_today="heute", w_tom_night="morgen Nacht", w_tom="morgen",
        s_day="{d} ca. **{km} km**{hi}, abends noch **{soc} %**.", s_hi=" (an langen Tagen bis {km})",
        s_day_nokm="{d} abends noch **{soc} %**.",
        s_need="Für **{d}** fehlen **{kwh} kWh**.", s_sun="Heute Sonne fürs Auto {a}–{b}, bis {kwh} kWh.",
        s_sun_spare="Heute Sonne, aber nichts zu laden.", s_nosun="Heute keine Sonne fürs Auto.",
        s_evening="Die Energie für die spätere Fahrt am {d} wird schon vorher geladen.",
        in_batt="im Akku {p} %", sun="Sonne +{p}", grid="Netz +{p}", target="Ziel {p} %", reached="Ziel {p} % erreicht",
        way_to="Der Weg bis zur Abfahrt {d}", way_days="Die nächsten Tage bis {d}",
        plugged="angesteckt", unplugged="nicht angesteckt", soc_now="Ladestand jetzt", range="{km} km Reichweite",
        sun_row="Sonne fürs Auto {kwh} kWh", sun_spare="Sonne, aber nichts zu laden", sun_sub="{a}–{b} · {kwh} kWh möglich",
        trip_one="Fahrt ca. {km} km", trip_more="{n} Fahrten ca. {km} km", trip_nokm="Fahrt", trips_nokm="{n} Fahrten",
        trip_sub_hi="lang bis {km} km", from_t="ab {t}", evening="abends",
        car_in="{kwh} kWh ins Auto", from_wb="{kwh} kWh aus der Wallbox", loss="{kwh} kWh Verlust ({p} %, {how})",
        per_pct="gelernt: {kwh} kWh je Prozentpunkt", wb_load="{kwh} kWh laden", wb_from="aus der Wallbox",
        measured="gemessen", estimated="geschätzt", until_t="bis {t}", latest="spätestens", charge_label="Laden",
        ready_with="bereit mit {p} %", range_ca="ca. {km} km Reichweite", departure="Abfahrt", dep_typ="Abfahrt ca. {t}", plan_until="Ladeplan bis", leaves_with="fährt mit {p} %",
        week_to="Diese Woche bis {d}", k_km="erwartet", k_kwh="Verbrauch", k_charges="× laden", k_wb="{kwh} kWh",
        k_sun="Sonne", no_trip="keine Fahrt", long="lang {km}", long_km="lang {km} km", alt_long="{d} an langen Tagen bis {km} km",
        lg_long="lang = an langen Tagen (etwa jeder fünfte), dagegen sichert der Plan sich ab",
        lg_src="Netz = Ladung für diesen Tag aus dem Netz · ohne Laden = fährt vom Ladestand der Vortage · Sonne / vorgeladen = Sonne",
        src_sun="Sonne", src_pre="vorgeladen", src_grid="Netz", src_batt="ohne Laden",
        ch_night="Nachtladung", ch_day="Laden", ch_sun="Sonnenladung", ch_sub_latest="spät. ab {t}", ch_sub_sun="Sonne {t}",
        ch_amounts="Auto {car}", ch_loss="−{kwh} Verlust", ch_loss_kwh="−{kwh} kWh Verlust",
        cp_plug="anstecken ab {t}", cp_wb="Wallbox {t}", cp_split="Sonne {s} · Netz {g}",
        alt_charge="{label} {sub}: {kwh} kWh",
        lg_morning="früh", lg_evening="abends", lg_limit="Grenze", lg_note="kWh = Verbrauch der Fahrten",
        alt_fill="Ladestand {soc} %, Ziel {target} %", alt_week="{n} Tage, {km} km, {c}× laden, {kwh} kWh aus der Wallbox",
        alt_way="Zeitstrahl bis {d}: ",
        ck_title="Bis Plugwhen selbst schalten darf", ck_trips="Fahrten gelernt", ck_compare="Tage mit Vergleich",
        ck_agree="Gleich entschieden", ck_solar="Sonnenprognose", ck_of="{v} von {n}", ck_pct="{v} % · ab {n} %",
        ck_ok="erfüllt", ck_open="offen",
        ck_departures="Abfahrten gemessen", ck_dep_target="Ziel zur Abfahrt erreicht", ck_deps="{v} von {n} Abfahrten",
        ss_title="Wie viel Sonne ins Auto ging", ss_last="Letzte Ladung", ss_week="7 Tage", ss_month="30 Tage",
        ss_row="{p} % Sonne", ss_kwh="{k} kWh", ss_alt="{label}: {k} kWh, davon {p} % Sonne",
        nx_ready="Bereit für {d}", nx_to="Bis {d} auf {p} %", nx_charge="{w} laden nötig – für {d}", nx_sun="{w} mit Sonne vorladen",
        nx_before="Wird schon vorher geladen", nx_unreach="Voller Akku reicht nicht ganz", nx_soc="Ladestand jetzt",
        nx_target="Ziel {p} %", nx_for_km="für {km} km", nx_plugged="angesteckt", nx_unplugged="nicht angesteckt",
        nx_dep="Abfahrt {t}", nx_dep_typ="Abfahrt ca. {a} · bereit bis {b}", nx_ahead="im Voraus bis {p} % ({n} Tage)", nx_ahead_sun="mit Sonne bis {p} % ({n} Tage)", nx_latest="spätestens ab {t} · {kw} kW",
        nx_full="volle Leistung ab {t}", nx_missing="fehlen {kwh} kWh", nx_sun_win="Sonne {a}–{b}", nx_sun_kwh="{kwh} kWh vorladen",
        nx_by="bis {t} · {kwh} kWh", nx_to_min="Bis {d} mindestens {m} %", nx_goal_head="geladen wird auf {p} %",
        nx_min="mindestens {p} %", nx_goal="Ziel {p} %",
        t_away="Auto ist nicht zu Hause", t_driving="Auto ist unterwegs",
        s_away_plug="Nach dem Heimkommen anstecken – geladen wird {w}.", s_away_plug_now="Nach dem Heimkommen bitte anstecken.",
        s_away_later="Geladen wird erst {w}.",
    ),
    "en": dict(
        wd=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        wd_long=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        today="today", tomorrow="tomorrow", now="now",
        t_plug="Plug in today", t_plug_at="Plug in today – charging from {t}", t_keep="Keep it plugged in",
        t_keep_at="Keep it plugged in – charging from {t}", t_keep_now="Keep it plugged in – charging now",
        t_later="No need to plug in today – charge {w}", t_later_sun="No need to plug in today – charge {w} with the sun",
        t_enough="No charging needed – lasts until {d}", t_enough_all="No charging needed", t_urgent="Plug in now – the target gets tight",
        w_night="{d} night", w_day="on {d}", w_tonight="tonight", w_today="today", w_tom_night="tomorrow night", w_tom="tomorrow",
        s_day="{d} about **{km} km**{hi}, **{soc} %** left in the evening.", s_hi=" (up to {km} on a long day)",
        s_day_nokm="{d} **{soc} %** left in the evening.",
        s_need="**{kwh} kWh** are missing for **{d}**.", s_sun="Sun for the car today {a}-{b}, up to {kwh} kWh.",
        s_sun_spare="Sun today, but nothing to charge.", s_nosun="No sun for the car today.",
        s_evening="The energy for the later trip on {d} is charged beforehand.",
        in_batt="in the battery {p} %", sun="sun +{p}", grid="grid +{p}", target="target {p} %", reached="target {p} % reached",
        way_to="The way to the departure {d}", way_days="The next days until {d}",
        plugged="plugged in", unplugged="not plugged in", soc_now="state of charge now", range="{km} km range",
        sun_row="sun for the car {kwh} kWh", sun_spare="sun, but nothing to charge", sun_sub="{a}-{b} · {kwh} kWh possible",
        trip_one="trip about {km} km", trip_more="{n} trips about {km} km", trip_nokm="trip", trips_nokm="{n} trips",
        trip_sub_hi="long up to {km} km", from_t="from {t}", evening="evening",
        car_in="{kwh} kWh into the car", from_wb="{kwh} kWh from the wallbox", loss="{kwh} kWh loss ({p} %, {how})",
        per_pct="learned: {kwh} kWh per point", wb_load="charge {kwh} kWh", wb_from="from the wallbox",
        measured="measured", estimated="estimated", until_t="until {t}", latest="latest", charge_label="charging",
        ready_with="ready with {p} %", range_ca="about {km} km range", departure="departure", dep_typ="departure about {t}", plan_until="plan until", leaves_with="leaves with {p} %",
        week_to="This week until {d}", k_km="expected", k_kwh="used", k_charges="× charging", k_wb="{kwh} kWh",
        k_sun="sun share", no_trip="no trip", long="long {km}", long_km="long {km} km", alt_long="{d} on long days up to {km} km",
        lg_long="long = on long days (about one in five), the plan covers them",
        lg_src="grid = charged for this day from the grid · no charge = drives on the charge of the days before · sun / ahead = sun",
        src_sun="sun", src_pre="ahead", src_grid="grid", src_batt="no charge",
        ch_night="Overnight", ch_day="Charging", ch_sun="Sun charge", ch_sub_latest="by {t}", ch_sub_sun="sun {t}",
        ch_amounts="car {car}", ch_loss="−{kwh} loss", ch_loss_kwh="−{kwh} kWh loss",
        cp_plug="plug in from {t}", cp_wb="wallbox {t}", cp_split="sun {s} · grid {g}",
        alt_charge="{label} {sub}: {kwh} kWh",
        lg_morning="morning", lg_evening="evening", lg_limit="limit", lg_note="kWh = used by the trips",
        alt_fill="State of charge {soc} %, target {target} %", alt_week="{n} days, {km} km, {c}x charging, {kwh} kWh from the wallbox",
        alt_way="Timeline until {d}: ",
        ck_title="Before Plugwhen may switch itself", ck_trips="trips learned", ck_compare="days compared",
        ck_agree="decided the same", ck_solar="solar forecast", ck_of="{v} of {n}", ck_pct="{v} % · min. {n} %",
        ck_ok="done", ck_open="open",
        ck_departures="departures measured", ck_dep_target="target reached at departure", ck_deps="{v} of {n} departures",
        ss_title="How much sun went into the car", ss_last="last charge", ss_week="7 days", ss_month="30 days",
        ss_row="{p} % sun", ss_kwh="{k} kWh", ss_alt="{label}: {k} kWh, {p} % of it sun",
        nx_ready="Ready for {d}", nx_to="{p} % by {d}", nx_charge="Charging needed {w} – for {d}", nx_sun="Charge ahead with the sun {w}",
        nx_before="Charged beforehand", nx_unreach="A full battery is not quite enough", nx_soc="state of charge now",
        nx_target="target {p} %", nx_for_km="for {km} km", nx_plugged="plugged in", nx_unplugged="not plugged in",
        nx_dep="leaves {t}", nx_dep_typ="leaves about {a} · ready by {b}", nx_ahead="ahead up to {p} % ({n} days)", nx_ahead_sun="with the sun up to {p} % ({n} days)", nx_latest="latest from {t} · {kw} kW",
        nx_full="full power from {t}", nx_missing="{kwh} kWh missing", nx_sun_win="sun {a}-{b}", nx_sun_kwh="charge {kwh} kWh ahead",
        nx_by="by {t} · {kwh} kWh", nx_to_min="At least {m} % by {d}", nx_goal_head="charging to {p} %",
        nx_min="at least {p} %", nx_goal="target {p} %",
        t_away="The car is not at home", t_driving="The car is on the road",
        s_away_plug="Plug in when you are back – charging {w}.", s_away_plug_now="Please plug in when you are back.",
        s_away_later="Charging only {w}.",
    ),
}


def _t(lang: str | None) -> dict[str, Any]:
    return T["de" if (lang or "").lower().startswith("de") else "en"]


def _de(t: dict[str, Any]) -> bool:
    return t["wd"][0] == "Mo"


def _n(x: float | None, t: dict[str, Any], nd: int = 1) -> str:
    """A number for the text: one decimal (none with nd=0), a decimal comma in German."""
    s = f"{float(x or 0):.{nd}f}"
    return s.replace(".", ",") if _de(t) else s


def _pct(x: float | None) -> str:
    return f"{float(x or 0):.0f}"


def _wrap(text: str, size: float, room: float) -> list[str]:
    """A text in lines of at most `room` px (by words)."""
    lines, cur = [], ""
    for w in text.split():
        nxt = f"{cur} {w}".strip()
        if cur and ui.breite_von(nxt, size) > room:
            lines.append(cur)
            cur = w
        else:
            cur = nxt
    return lines + ([cur] if cur else [])


def _f(d: dict | None, key: str) -> float | None:
    try:
        v = (d or {}).get(key)
        return None if v is None or isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        return None


def _local(v: Any, now: datetime) -> datetime | None:
    dt = _as_dt(v)
    if dt is None:
        return None
    if dt.tzinfo is not None and now.tzinfo is not None:
        return dt.astimezone(now.tzinfo)
    if dt.tzinfo is None and now.tzinfo is not None:
        return dt.replace(tzinfo=now.tzinfo)
    return dt


def typical_of(dep: datetime | None, typical: dict[int, tuple[float, float]] | None) -> datetime | None:
    """The typical departure to show for a learned one (0.11.0): `typical` = {weekday: (planned hour, typical hour)}. A
    departure at the planned (early) time of its weekday is a learned one: its typical time if that differs, else None."""
    if dep is None or not typical or dep.weekday() not in typical:
        return None
    planned, usual = typical[dep.weekday()]
    pm, um = int(round(planned * 60)), int(round(usual * 60))
    if dep.hour * 60 + dep.minute != pm or um == pm or not 0 <= um < 24 * 60:
        return None
    return dep.replace(hour=um // 60, minute=um % 60)


def _day(d: date, now: datetime, t: dict[str, Any]) -> str:
    if d == now.date():
        return t["today"]
    if d == now.date() + timedelta(days=1):
        return t["tomorrow"]
    return t["wd"][d.weekday()]


def _when(dt: datetime, now: datetime, t: dict[str, Any]) -> str:
    return f"{_day(dt.date(), now, t)} {dt:%H:%M}"


def _charge_word(dt: datetime, now: datetime, t: dict[str, Any]) -> str:
    """'Dienstagnacht', 'Dienstag', 'morgen Nacht': a start before 6 in the morning belongs to the night before."""
    d, night = dt.date(), dt.hour >= 18 or dt.hour < 6
    if dt.hour < 6:
        d -= timedelta(days=1)
    if d == now.date():
        return t["w_tonight"] if night else t["w_today"]
    if d == now.date() + timedelta(days=1):
        return t["w_tom_night"] if night else t["w_tom"]
    return (t["w_night"] if night else t["w_day"]).format(d=t["wd_long"][d.weekday()])


# ---------- the days of the look-ahead ----------

def day_groups(horizon: dict | None, now: datetime) -> list[dict[str, Any]]:
    """The rows of the look-ahead per day (local date): km, the state of charge at the first departure and after the last trip,
    the energy from the wallbox and where it comes from. Keys an older look-ahead does not have stay None."""
    out: dict[date, dict[str, Any]] = {}
    for d in (horizon or {}).get("days") or []:
        if not isinstance(d, dict):
            continue
        dep = _local(d.get("departure"), now)
        if dep is None:
            continue
        g = out.setdefault(dep.date(), {"date": dep.date(), "first": dep, "last": dep, "rows": [], "km": 0.0, "km_ok": True,
                                         "km_high": 0.0, "high_ok": True, "need": 0.0, "sun": 0.0, "pre": 0.0, "grid": 0.0,
                                         "soc_start": _f(d, "soc_start_pct"), "soc_end": None, "range": _f(d, "range_km"),
                                         "need_row": None})
        g["rows"].append(d)
        g["last"] = max(g["last"], dep)
        km, high = _f(d, "km"), _f(d, "km_high")
        g["km_ok"] = g["km_ok"] and km is not None
        g["km"] += km or 0.0
        g["high_ok"] = g["high_ok"] and high is not None
        g["km_high"] += max(high or 0.0, km or 0.0)
        g["soc_end"] = _f(d, "soc_after_pct")
        for key, name in (("need_kwh", "need"), ("sun_direct_kwh", "sun"), ("precharge_kwh", "pre"), ("grid_kwh", "grid")):
            g[name] += _f(d, key) or 0.0
        if g["need_row"] is None and (_f(d, "need_kwh") or 0.0) >= 0.2:
            g["need_row"] = d
    groups = sorted(out.values(), key=lambda g: g["date"])
    for g in groups:
        g["km"] = round(g["km"], 1) if g["km_ok"] else None
        g["km_high"] = round(g["km_high"], 1) if g["high_ok"] and g["km"] is not None and g["km_high"] > g["km"] + 0.5 else None
    return groups


def _plan_charge(plan: dict | None, now: datetime) -> dict[str, Any] | None:
    """The charging of the plan for the next departure: first start, last end, wallbox energy, sun energy (future part only)."""
    p = plan or {}
    if p.get("status") not in ("planned", "infeasible"):
        return None
    ws = []
    for w in p.get("windows") or []:
        a, b = _local(w.get("start"), now), _local(w.get("end"), now)
        if a is not None and b is not None and b > now:
            ws.append((a, b, _f(w, "energy_kwh") or 0.0, _f(w, "available_kwh") or 0.0))
    if not ws:
        return None
    return {"start": max(min(w[0] for w in ws), now), "end": max(w[1] for w in ws), "kwh": sum(w[2] for w in ws),
            "sun": min(sum(w[2] for w in ws), sum(w[3] for w in ws)), "from_plan": True}


def _sun_start(h: dict, fn: dict, now: datetime) -> datetime | None:
    """A need the sun covers: when it is charged - its own sun window, else the earlier window that charges ahead for it
    (horizon.precharge), else the start of its window at home."""
    win = next((w.get("from") for w in h.get("sun_windows") or [] if w.get("departure") == fn.get("departure")
                and w.get("purpose") == "need"), None)
    pre = [p.get("sun_from") for p in h.get("precharge") or [] if p.get("for_departure") == fn.get("departure") and p.get("sun_from")]
    cands = [x for x in (_local(v, now) for v in [win, *pre]) if x is not None]
    return max(min(cands), now) if cands else _local(fn.get("window_start"), now)


# ---------- what to do today ----------

def advice(now: datetime, *, soc: float | None, range_km: float | None, plan: dict | None, departure: Any, horizon: dict | None,
           plugged: bool | None, notice_kind: str | None, pre_evening: dict | None, lang: str | None,
           where: str | None = None) -> dict[str, Any] | None:
    """One headline and one sentence (markdown with **bold**). None while the state of charge is unknown.

    `where` (0.10.3, unterwegs.location): "away" or "driving" while the car is not plugged in: the headline says so instead of
    asking to plug in ("Auto ist unterwegs" / "Auto ist nicht zu Hause", kind "away"), the sentence ends with when to plug in
    after coming home. Only the urgent headline (too late, not reachable) stays. Anything else: as before."""
    if soc is None:
        return None
    t = _t(lang)
    h = horizon or {}
    groups = day_groups(h, now)
    charge = _plan_charge(plan, now)
    dep = _local(departure, now)
    need_for, need_kwh = (dep, charge["kwh"]) if charge and dep else (None, None)
    fn = h.get("first_need") if isinstance(h.get("first_need"), dict) else None
    start = charge["start"] if charge else None
    sun_only = False
    if start is None and fn:
        start = _local(fn.get("latest_start_pref") or fn.get("latest_start"), now)
        need_for, need_kwh = _local(fn.get("departure"), now), _f(fn, "need_kwh")
        sun_only = bool(fn.get("covered_by_sun"))
        if sun_only:
            start = _sun_start(h, fn, now) or start
    noon = datetime.combine(now.date() + timedelta(days=1), datetime.min.time().replace(hour=12), tzinfo=now.tzinfo)
    soon = start is not None and start < noon
    kind: str
    at = None
    if notice_kind in ("too_late", "not_reachable") and plugged is not True:
        kind, title = "urgent", t["t_urgent"]
    elif notice_kind in URGENT or pre_evening or soon:
        at = start if start is not None and start > now + timedelta(minutes=5) else None
        if plugged is True:
            kind = "keep"
            title = t["t_keep_at"].format(t=_when(at, now, t) if at.date() != now.date() else f"{at:%H:%M}") if at else (
                t["t_keep_now"] if charge and charge["start"] <= now + timedelta(minutes=5) else t["t_keep"])
        else:
            kind = "plug"
            title = t["t_plug_at"].format(t=_when(at, now, t) if at.date() != now.date() else f"{at:%H:%M}") if at else t["t_plug"]
    elif start is not None:
        kind = "later"
        title = (t["t_later_sun"] if sun_only else t["t_later"]).format(w=_charge_word(start, now, t))
    else:
        kind = "enough"
        lu = _local(h.get("lasts_until"), now)
        title = t["t_enough"].format(d=_when(lu, now, t)) if lu else t["t_enough_all"]

    parts = []
    g = next((g for g in groups if g["first"] > now), None)
    if g is not None and g["soc_end"] is not None:
        if g["km"] is not None:
            hi = t["s_hi"].format(km=_n(g["km_high"], t, 0)) if g["km_high"] else ""
            parts.append(t["s_day"].format(d=_day(g["date"], now, t).capitalize(), km=_n(g["km"], t, 0), hi=hi, soc=_pct(g["soc_end"])))
        else:
            parts.append(t["s_day_nokm"].format(d=_day(g["date"], now, t).capitalize(), soc=_pct(g["soc_end"])))
    if kind != "enough" and need_for is not None and need_kwh and need_kwh >= 0.2:
        parts.append(t["s_need"].format(d=_when(need_for, now, t), kwh=_n(need_kwh, t)))
    pe_for = _local((pre_evening or {}).get("for_departure"), now)
    if pe_for is not None:
        parts.append(t["s_evening"].format(d=_when(pe_for, now, t)))
    if h.get("sun_used"):
        today = [w for w in h.get("sun_windows") or [] if (_local(w.get("from"), now) or now).date() == now.date()
                 and (_local(w.get("to"), now) or now) > now]
        useful = [w for w in today if w.get("purpose") in ("need", "precharge")]
        if useful:
            a, b = _local(useful[0].get("from"), now), _local(useful[0].get("to"), now)
            parts.append(t["s_sun"].format(a=f"{a:%H:%M}", b=f"{b:%H:%M}", kwh=_n(_f(useful[0], "used_kwh") or _f(useful[0], "sun_kwh"), t)))
        elif today:
            parts.append(t["s_sun_spare"])
        else:
            parts.append(t["s_nosun"])
    if where in ("away", "driving") and plugged is not True and kind != "urgent":
        # 0.10.3: not at home - no request to plug in now; what was asked for comes as "after coming home"
        if kind in ("plug", "keep"):
            parts.append(t["s_away_plug"].format(w=t["from_t"].format(t=_when(at, now, t) if at.date() != now.date() else f"{at:%H:%M}"))
                         if at else t["s_away_plug_now"])
        elif kind == "later" and start is not None:
            parts.append(t["s_away_later"].format(w=_charge_word(start, now, t)))
        elif kind == "enough":
            parts.append(f"{title}.")
        kind, title = "away", t["t_driving"] if where == "driving" else t["t_away"]
    text = " ".join(parts)
    return {"kind": kind, "title": title, "text": text, "soc": round(float(soc)), "range_km": round(range_km) if range_km else None,
            "at": now.isoformat(), "alt": f"{title}. {text}".replace("**", "")}


# ---------- the state of charge on its way to the target ----------

def chart_fill(soc: float | None, target: float | None, sun_pct: float = 0.0, lang: str | None = None) -> str:
    """A pill from 0 to 100 %: accent = in the battery, sun, grid, a triangle = the target (ui.fortschritt)."""
    t = _t(lang)
    if soc is None:
        return ""
    soc = max(0.0, min(100.0, float(soc)))
    tgt = max(0.0, min(100.0, float(target))) if target is not None else None
    L, R, y = 8, W - 8, 22
    sun = grid = 0.0
    if tgt is not None and tgt > soc + 0.5:
        sun = max(0.0, min(tgt - soc, float(sun_pct or 0.0)))
        grid = tgt - soc - sun
    body = [ui.fortschritt(L, y, R - L, [(soc, ui.AKZENT), (sun, ui.SONNE), (grid, ui.NETZ)], tgt)]
    ly = y + 16 + 20
    right = (t["reached"] if tgt <= soc + 0.5 else t["target"]).format(p=_pct(tgt)) if tgt is not None else ""
    items = [("kreis", ui.AKZENT, t["in_batt"].format(p=_pct(soc)))]
    if sun >= 0.5:
        items.append(("kreis", ui.SONNE, t["sun"].format(p=_pct(sun))))
    if grid >= 0.5:
        items.append(("kreis", ui.NETZ, t["grid"].format(p=_pct(grid))))
    body.append(ui.legende(L, ly, items, w=int(R - (ui.breite_von(right, 13) + 12 if right else 0))))
    body.append(ui.text(R, ly, right, "end", size=13, weight="700", fill=ui.TEXT_STARK))
    alt = t["alt_fill"].format(soc=_pct(soc), target=_pct(tgt) if tgt is not None else "–")
    return ui.svg(ly + 8, alt, "".join(body))


# ---------- the way to the departure ----------

def _rows_of_way(now: datetime, *, soc: float, range_km: float | None, capacity_kwh: float, consumption: float, efficiency: float,
                 efficiency_learned: bool, plan: dict | None, departure: Any, target_soc: float | None, horizon: dict | None,
                 plugged: bool | None, t: dict[str, Any], typical: dict[int, tuple[float, float]] | None = None) -> tuple[datetime | None, list[dict[str, Any]], bool]:
    h = horizon or {}
    groups = day_groups(h, now)
    charge = _plan_charge(plan, now)
    end, end_soc = None, None
    if charge and _local(departure, now):
        end, end_soc = _local(departure, now), target_soc
        charge["car_soc"] = target_soc
    else:
        fn = h.get("first_need") if isinstance(h.get("first_need"), dict) else None
        if fn and _local(fn.get("departure"), now):
            end = _local(fn.get("departure"), now)
            row = next((d for g in groups for d in g["rows"] if d.get("departure") == fn.get("departure")), {})
            end_soc = _f(row, "soc_start_pct")
            start = _local(fn.get("latest_start_pref") or fn.get("latest_start"), now)
            if fn.get("covered_by_sun"):
                start = _sun_start(h, fn, now) or start
            if start is not None:
                charge = {"start": max(start, now), "end": end, "kwh": _f(fn, "need_kwh") or 0.0,
                          "sun": (_f(row, "sun_direct_kwh") or 0.0) + (_f(row, "precharge_kwh") or 0.0), "from_plan": False,
                          "car_soc": None if fn.get("covered_by_sun") else end_soc,   # charged with the sun days before: no arrow to it
                          "label": t["src_sun"] if fn.get("covered_by_sun") else t["latest"]}
    if end is None:   # nothing to charge: the trips of the next three days
        near = [g for g in groups if g["first"] > now and g["date"] <= now.date() + timedelta(days=2)]
        if near:
            end = near[-1]["last"]
            row = near[-1]["rows"][-1]
            end_soc = _f(row, "soc_start_pct")
    charged = charge is not None
    rows: list[dict[str, Any]] = []
    state = t["plugged"] if plugged is True else t["unplugged"] if plugged is False else t["soc_now"]
    rows.append({"at": now, "mark": "now", "main": f"{now:%H:%M}", "sub": t["now"], "title": state,
                 "line": t["range"].format(km=_n(range_km, t, 0)) if range_km else "", "right": f"{_pct(soc)} %"})
    if h.get("sun_used") and not (charge and charge.get("label") == t["src_sun"]):   # a charge with the sun is its own row
        for w in h.get("sun_windows") or []:
            a, b = _local(w.get("from"), now), _local(w.get("to"), now)
            if a is None or b is None or b <= now or (end is not None and a >= end):
                continue
            use = w.get("purpose") in ("need", "precharge")
            kwh = _f(w, "used_kwh") if use else None
            rows.append({"at": max(a, now), "mark": "sun", "main": f"{_day(a.date(), now, t)}" if a.date() != now.date() else t["until_t"].format(t=f"{b:%H:%M}"),
                         "sub": f"{a:%H:%M}–{b:%H:%M}" if a.date() != now.date() else t["now"] if a <= now else f"{a:%H:%M}",
                         "title": t["sun_row"].format(kwh=_n(kwh, t)) if use and kwh else t["sun_spare"],
                         "line": t["sun_sub"].format(a=f"{a:%H:%M}", b=f"{b:%H:%M}", kwh=_n(_f(w, "sun_kwh"), t)), "right": ""})
            break
    for g in groups:
        if g["first"] <= now or (end is not None and g["first"] >= end) or len([r for r in rows if r["mark"] == "trip"]) >= 5:
            continue
        n = len(g["rows"])
        last = g["rows"][-1] if g["last"] != end else g["rows"][-2] if n > 1 else None
        if g["km"] is not None:
            title = (t["trip_one"] if n == 1 else t["trip_more"]).format(km=_n(g["km"], t, 0), n=n)
            line = (t["trip_sub_hi"].format(km=_n(g["km_high"], t, 0)) + " · " if g["km_high"] else "") + f"{_n(g['km'] * consumption, t)} kWh"
        else:
            title, line = (t["trip_nokm"] if n == 1 else t["trips_nokm"].format(n=n)), ""
        after = _f(last, "soc_after_pct") if last else None
        shown = typical_of(g["first"], typical) or g["first"]   # learned: the typical departure (the plan is ready earlier)
        rows.append({"at": g["first"], "mark": "trip", "main": _day(g["date"], now, t), "sub": t["from_t"].format(t=f"{shown:%H:%M}"),
                     "title": title, "line": line, "right": f"{_pct(after)} %" if after is not None else "",
                     "right_sub": t["evening"] if after is not None else ""})
    if charged:
        wb, eff = float(charge["kwh"] or 0.0), max(0.1, float(efficiency or 0.9))
        # 0.10.3: a learned effective-capacity factor above 1 is no gain - the battery energy in rated kWh says nothing then:
        # only the wallbox energy and the learned energy per percentage point are shown, never a negative loss
        gain = eff > 1.0
        car = wb * min(1.0, eff)
        a, b = charge["start"], charge["end"]
        main = _when(a, now, t) if a.date() != now.date() else f"{a:%H:%M}"
        if gain:
            note = t["per_pct"].format(kwh=_n(capacity_kwh / eff / 100.0, t, 2)) if capacity_kwh > 0 else ""
        else:
            note = t["loss"].format(kwh=_n(wb - car, t), p=_pct((1 - eff) * 100),
                                    how=t["measured"] if efficiency_learned else t["estimated"]) if wb > 0 else ""
        rows.append({"at": a, "mark": "charge", "main": main,
                     "sub": t["until_t"].format(t=f"{b:%H:%M}") if charge["from_plan"] else charge.get("label") or t["latest"],
                     "title": t["wb_load" if gain else "car_in"].format(kwh=_n(wb if gain else car, t)),
                     "line": t["wb_from"] if gain else t["from_wb"].format(kwh=_n(wb, t)),
                     "right": f"→ {_pct(charge.get('car_soc'))} %" if charge.get("car_soc") is not None else "",
                     "bar": ([(min(car, float(charge.get("sun") or 0.0)), ui.SONNE),
                              (max(0.0, car - float(charge.get("sun") or 0.0)), ui.NETZ)], wb),
                     "note": note})
    if end is not None:
        rng = end_soc / 100.0 * capacity_kwh / consumption if end_soc is not None and consumption > 0 else None
        usual = typical_of(end, typical)   # learned: the time is when the plan is ready, the car typically leaves later
        line = t["range_ca"].format(km=_n(rng, t, 0)) if rng else ""
        if usual is not None:   # the time on the left is the plan's, the line says when the car typically leaves
            line = " · ".join(x for x in (t["dep_typ"].format(t=f"{usual:%H:%M}"), f"{_n(rng, t, 0)} km" if rng else "") if x)
        rows.append({"at": end, "mark": "end", "main": _when(end, now, t),
                     "sub": t["plan_until"] if usual is not None else t["departure"],
                     "title": (t["ready_with"] if charged else t["leaves_with"]).format(p=_pct(end_soc)) if end_soc is not None else t["departure"],
                     "line": line,
                     "right": f"{_pct(end_soc)} %" if end_soc is not None else ""})
    rows.sort(key=lambda r: (r["at"], ["now", "sun", "trip", "charge", "end"].index(r["mark"])))
    return end, rows, charged


def chart_way(now: datetime, *, soc: float | None, capacity_kwh: float, consumption: float, efficiency: float,
              efficiency_learned: bool = False, plan: dict | None = None, departure: Any = None, target_soc: float | None = None,
              horizon: dict | None = None, plugged: bool | None = None, lang: str | None = None,
              typical: dict[int, tuple[float, float]] | None = None) -> tuple[str, str]:
    """The timeline (SVG) and its alt text. Empty while the state of charge is unknown."""
    t = _t(lang)
    if soc is None or capacity_kwh <= 0 or consumption <= 0:
        return "", ""
    range_km = soc / 100.0 * capacity_kwh / consumption
    end, rows, charged = _rows_of_way(now, soc=soc, range_km=range_km, capacity_kwh=capacity_kwh, consumption=consumption,
                                      efficiency=efficiency, efficiency_learned=efficiency_learned, plan=plan, departure=departure,
                                      target_soc=target_soc, horizon=horizon, plugged=plugged, t=t, typical=typical)
    head = (t["way_to"] if charged else t["way_days"]).format(d=_when(end, now, t)) if end is not None else t["soc_now"].capitalize()
    style = {"now": (ui.TEXT_STARK, False, False), "sun": (ui.SONNE, True, False), "trip": (ui.AKZENT, False, True),
             "charge": (ui.NETZ, True, False), "end": (ui.AKZENT, True, False)}
    for r in rows:
        r["colour"], r["filled"], r["dashed"] = style[r["mark"]]
        if r["mark"] == "sun":
            r["main_colour"] = ui.SONNE
        if r["mark"] == "charge" and r.get("sub") == t["src_sun"]:
            r["colour"] = ui.SONNE
    alt = (t["alt_way"].format(d=_when(end, now, t)) if end is not None else "") + "; ".join(
        " ".join(x for x in (r["main"], r["title"], r.get("line", ""), r.get("right", "")) if x) for r in rows)
    return ui.zeitstrahl(head, rows, alt), alt


# ---------- the week ----------

def chart_week(now: datetime, *, soc: float | None, capacity_kwh: float, consumption: float, efficiency: float,
               plan: dict | None = None, departure: Any = None, horizon: dict | None = None, daily_cap: float | None = None,
               typical: dict[int, tuple[float, float]] | None = None,
               lang: str | None = None, days: int = 7) -> tuple[str, str]:
    """One row per day from today on (as far as the look-ahead reaches, at most `days`), the charging between the days."""
    t = _t(lang)
    h = horizon or {}
    if soc is None or capacity_kwh <= 0 or consumption <= 0 or h.get("status") not in ("ok", "no_need"):
        return "", ""
    groups = day_groups(h, now)
    if not groups:
        return "", ""
    last_day = min(now.date() + timedelta(days=days - 1), groups[-1]["date"])
    by_date = {g["date"]: g for g in groups}
    eff = max(0.1, float(efficiency or 0.9))   # 0.10.3: above 1 with a learned effective capacity (the arrow follows it)
    gain = eff > 1.0                           # then no "car ..." and no loss (it would be negative)
    plan_charge = _plan_charge(plan, now)
    dep = _local(departure, now)
    # the figures on top
    shown = [g for g in groups if g["date"] <= last_day]
    km = sum(g["km"] or 0.0 for g in shown)
    used = km * consumption
    charges = [g for g in shown if g["need"] >= 0.2]
    wb = sum(g["need"] for g in charges)
    sunk = sum(g["sun"] + g["pre"] for g in charges)
    body = [ui.text(4, 22, t["week_to"].format(d=f"{t['wd'][last_day.weekday()]} {last_day:%d.%m.}"), weight="700", size=ui.S_TITEL,
                    fill=ui.TEXT_STARK)]
    figs = [(_n(km, t, 0), "km", t["k_km"]), (_n(used, t, 0), "kWh", t["k_kwh"]),
            (f"{len(charges)}", t["k_charges"], t["k_wb"].format(kwh=_n(wb, t, 0)))]
    if wb > 0 and h.get("sun_used"):
        figs.append((_pct(sunk / wb * 100), "%", t["k_sun"]))
    body.append(ui.kacheln(34, figs))
    y = 110
    # two lines per row (field 22.11.2026: on a phone 11 px was too small): line 1 day, departure, km, bar, source;
    # line 2 date, long day, state of charge early -> evening, kWh
    XK, B0, B1, XS = 136, 148, 272, W - 4
    L1, L2, BAR = 16, 38, 11
    cap = max(0.0, min(100.0, float(daily_cap))) if daily_cap is not None else None
    level = float(soc)
    d = now.date()
    n_days = 0
    has_long = False
    alts: list[str] = []
    while d <= last_day:
        g = by_date.get(d)
        if g is not None and g["need"] >= 0.2:   # the charging before this day's trip, in a frame of its own
            row = g["need_row"] or {}
            after = _f(row, "soc_start_pct")
            before = max(0.0, after - g["need"] * eff / capacity_kwh * 100.0) if after is not None else None
            first = _local(row.get("departure"), now)
            sun_part = g["sun"] + g["pre"]
            if plan_charge and dep is not None and first is not None and abs((first - dep).total_seconds()) < 60:
                start, b = plan_charge["start"], plan_charge["end"]
                sub = f"{_day(start.date(), now, t)} {start:%H:%M}–{b:%H:%M}" if start.date() != now.date() else f"{start:%H:%M}–{b:%H:%M}"
            elif g["grid"] < 0.2 and sun_part > 0:   # the sun covers it: when the sun charges it
                start = _sun_start(h, {"departure": row.get("departure"), "window_start": row.get("window_start")}, now)
                sub = t["ch_sub_sun"].format(t=_when(start, now, t)) if start else ""
            else:
                start = _local(row.get("latest_start_pref") or row.get("latest_start"), now)
                sub = t["ch_sub_latest"].format(t=_when(start, now, t)) if start else ""
            sunny = g["grid"] < 0.2 and sun_part > 0
            label = t["ch_sun"] if sunny else (t["ch_night"] if start is not None and (start.hour >= 18 or start.hour < 6) else t["ch_day"])
            colour = ui.SONNE if sunny else ui.NETZ
            # time chips (0.10.2, they were columns of the week preview table): from when the car is at home to plug in, when a
            # next-trip wallbox starts by itself, sun and grid when both charge; each only when the look-ahead has it
            plug_at, wb_at = _local(row.get("window_start"), now), _local(row.get("wallbox_start"), now)
            sun_k, grid_k = sun_part, g["grid"]
            chip_list = [("stecker", t["cp_plug"].format(t=_when(plug_at, now, t)) if plug_at else "", ui.AKZENT),
                         ("blitz", t["cp_wb"].format(t=_when(wb_at, now, t)) if wb_at else "", ui.NETZ),
                         ("uhr", t["cp_split"].format(s=_n(sun_k, t), g=_n(grid_k, t)) if sun_k >= 0.2 and grid_k >= 0.2 else "", ui.SONNE)]
            chip_rows = ui.chip_zeilen(12, chip_list, W - 12)
            frame = 70 + len(chip_rows) * (ui.CHIP_H + 6) + (4 if chip_rows else 0)   # three lines: kWh and loss on their own
            body.append(f"<rect x='2' y='{y - 6}' width='{W - 4}' height='{frame}' rx='12' fill='{colour}' fill-opacity='0.08' "
                        f"stroke='{colour}' stroke-opacity='0.8' stroke-width='1.5'/>")
            for i, cr in enumerate(chip_rows):
                body.append(ui.chips(12, y + 68 + i * (ui.CHIP_H + 6), cr, W - 12))
            amounts = [] if gain else [t["ch_amounts"].format(car=_n(g["need"] * eff, t)) + " kWh",
                                       t["ch_loss"].format(kwh=_n(g["need"] * (1 - eff), t))]
            alts.append(", ".join([t["alt_charge"].format(label=label, sub=sub, kwh=_n(g["need"], t)).replace(" :", ":")] + amounts
                                  + [c[1] for c in chip_list if c[1]]))
            body.append(ui.text(12, y + L1, ui.fit(label, ui.S_TEXT + 1, B0 - 18), weight="700", size=ui.S_TEXT + 1, fill=ui.TEXT_STARK))
            loss_s = "" if gain else t["ch_loss_kwh"].format(kwh=_n(g["need"] * (1 - eff), t))
            if ui.breite_von(sub, ui.MIN_SCHRIFT) <= B0 - 16:
                body.append(ui.text(12, y + L2, sub))
            else:   # too long next to the bar: in the third line, left of the loss (nothing is cut)
                room3 = XS - 8 - ui.breite_von(loss_s, ui.MIN_SCHRIFT) - 12 - 12
                body.append(ui.text(12, y + L2 + 20, ui.fit(sub, ui.MIN_SCHRIFT, room3)))
            body.append(ui.spur(B0, B1, y + BAR, cap))
            body.append(ui.pfeil(B0, B1, y + BAR, before, after, colour))
            if before is not None and after is not None:
                body.append(ui.text(B0, y + L2, f"{_pct(before)} → {_pct(after)} %"))
                level = after
            body.append(ui.marke(XS - 8, y + L1, t["src_sun"] if sunny else t["src_grid"], colour))   # inside the frame
            # the energy and the loss one below the other (field 22.11.2026: "+32,0 kWh · −3,0 Verlu…" was cut on an iPhone)
            body.append(ui.text(XS - 8, y + L2, f"+{_n(g['need'], t)} kWh", "end", weight="700", fill=ui.TEXT_STARK))
            body.append(ui.text(XS - 8, y + L2 + 20, loss_s, "end"))
            y += frame + 8
        if d == now.date():   # today: a mark on the left and a light background
            body.append(f"<rect x='2' y='{y - 6}' width='{W - 4}' height='54' rx='8' fill='{ui.FLAECHE}' fill-opacity='0.08'/>"
                        f"<rect x='2' y='{y - 2}' width='4' height='46' rx='2' fill='{ui.AKZENT}'/>")
        body.append(ui.text(12, y + L1, t["wd"][d.weekday()], weight="700", size=ui.S_TITEL, fill=ui.TEXT_STARK))
        if g is not None:   # the first departure of the day (it was a column of the week preview table)
            body.append(ui.text(50, y + L1, f"{typical_of(g['first'], typical) or g['first']:%H:%M}"))   # learned: the typical time
        body.append(ui.text(12, y + L2, t["today"] if d == now.date() else f"{d:%d.%m.}"))
        body.append(ui.spur(B0, B1, y + BAR, cap))
        if g is None:
            body.append(ui.text(XK, y + L1 + 1, "–", "end", size=ui.S_ZAHL))
            body.append(ui.hantel(B0, B1, y + BAR, None, level))
            body.append(ui.text(B0, y + L2, f"{t['no_trip']} · {_pct(level)} %"))
        else:
            day_alt: list[str] = []
            if g["km"] is not None:
                body.append(ui.text(XK, y + L1 + 1, _n(g["km"], t, 0), "end", weight="700", size=ui.S_ZAHL, fill=ui.TEXT_STARK))
                if g["km_high"]:
                    # "long 136 km" where it fits next to the date, else "long 136" (the legend says what it means)
                    date_s = t["today"] if d == now.date() else f"{d:%d.%m.}"
                    room = XK - (12 + ui.breite_von(date_s, ui.MIN_SCHRIFT) + 6)
                    with_km = t["long_km"].format(km=_n(g["km_high"], t, 0))
                    body.append(ui.text(XK, y + L2, with_km if ui.breite_von(with_km, ui.MIN_SCHRIFT) <= room
                                        else t["long"].format(km=_n(g["km_high"], t, 0)), "end"))
                    day_alt.append(t["alt_long"].format(d="", km=_n(g["km_high"], t, 0)).strip())
                    has_long = True
            early = g["soc_start"] if g["soc_start"] is not None else level
            late = g["soc_end"]
            body.append(ui.hantel(B0, B1, y + BAR, early, late))
            if late is not None:
                body.append(ui.text(B0, y + L2, f"{_pct(early)} → {_pct(late)} %"))
                level = late
            if g["km"] is not None:
                body.append(ui.text(XS, y + L2, f"−{_n(g['km'] * consumption, t)} kWh", "end", weight="700", fill=ui.TEXT_STARK))
            label, colour = ((t["src_grid"], ui.NETZ) if g["grid"] >= 0.2 else (t["src_pre"], ui.SONNE) if g["pre"] >= 0.2
                             else (t["src_sun"], ui.SONNE) if g["sun"] >= 0.2 else (t["src_batt"], ui.AKZENT))
            body.append(ui.marke(XS, y + L1, label, colour))
            alts.append(", ".join([f"{t['wd'][d.weekday()]}: {label}"] + day_alt))   # the mark of the day, said
        y += 60
        n_days += 1
        d += timedelta(days=1)
    ly = y + 10
    entries = [("ring", ui.AKZENT, t["lg_morning"]), ("kreis", ui.AKZENT, t["lg_evening"]), ("strich", ui.TEXT_STARK, t["lg_limit"]),
               ("quadrat", ui.SONNE, t["src_sun"]), ("quadrat", ui.NETZ, t["src_grid"])]
    body.append(ui.legende(6, ly, entries))
    ly += 22 * ui.legende_zeilen(6, entries)
    body.append(ui.text(6, ly, ui.fit(t["lg_note"], ui.MIN_SCHRIFT, W - 12)))
    for item in t["lg_src"].split(" · "):   # what the marks on the right mean (field 22.11.2026), one per line
        for line in _wrap(item, ui.MIN_SCHRIFT, W - 12):
            ly += 18
            body.append(ui.text(6, ly, line))
    if has_long:   # what "long" means (field 22.11.2026: "Was heißt lang?"), in as many lines as a phone needs
        for line in _wrap(t["lg_long"], ui.MIN_SCHRIFT, W - 12):
            ly += 18
            body.append(ui.text(6, ly, line))
    alt = "; ".join([t["alt_week"].format(n=n_days, km=_n(km, t, 0), c=len(charges), kwh=_n(wb, t, 0)), *alts])
    return ui.svg(ly + 10, alt, "".join(body)), alt


# ---------- for the plan sensor ----------

def today_view(now: datetime, *, soc: float | None, capacity_kwh: float, consumption: float, efficiency: float,
               efficiency_learned: bool, plan: dict | None, departure: Any, target_soc: float | None, horizon: dict | None,
               plugged: bool | None, notice_kind: str | None, pre_evening: dict | None, daily_cap: float | None,
               lang: str | None, where: str | None = None,
               typical: dict[int, tuple[float, float]] | None = None) -> dict[str, Any]:
    """The attributes of the plan sensor for the views today and week. Each part is made on its own: one that fails is None.
    `where` (0.10.3): where the car is (unterwegs.location), only for the headline of today."""
    out: dict[str, Any] = {"today": None, "fill_chart": None, "way_chart": None, "week_chart": None}
    range_km = soc / 100.0 * capacity_kwh / consumption if soc is not None and capacity_kwh > 0 and consumption > 0 else None
    try:
        out["today"] = advice(now, soc=soc, range_km=range_km, plan=plan, departure=departure, horizon=horizon, plugged=plugged,
                              notice_kind=notice_kind, pre_evening=pre_evening, lang=lang, where=where)
    except Exception:  # noqa: BLE001 - a display must never break the plan sensor
        pass
    extra: dict[str, str] = {}
    try:
        cap_sun = 0.0
        p = plan or {}
        if p.get("status") in ("planned", "infeasible") and capacity_kwh > 0:
            cap_sun = min(_f(p, "available_kwh") or 0.0, _f(p, "planned_kwh") or 0.0) * max(0.1, efficiency) / capacity_kwh * 100.0
        out["fill_chart"] = chart_fill(soc, target_soc, cap_sun, lang) or None
        if soc is not None:
            extra["fill_alt"] = _t(lang)["alt_fill"].format(soc=_pct(soc), target=_pct(target_soc) if target_soc is not None else "–")
    except Exception:  # noqa: BLE001
        pass
    try:
        svg, alt = chart_way(now, soc=soc, capacity_kwh=capacity_kwh, consumption=consumption, efficiency=efficiency,
                             efficiency_learned=efficiency_learned, plan=plan, departure=departure, target_soc=target_soc,
                             horizon=horizon, plugged=plugged, lang=lang, typical=typical)
        out["way_chart"], extra["way_alt"] = svg or None, alt
    except Exception:  # noqa: BLE001
        pass
    try:
        svg, alt = chart_week(now, soc=soc, capacity_kwh=capacity_kwh, consumption=consumption, efficiency=efficiency, plan=plan,
                              departure=departure, horizon=horizon, daily_cap=daily_cap, lang=lang, typical=typical)
        out["week_chart"], extra["week_alt"] = svg or None, alt
    except Exception:  # noqa: BLE001
        pass
    if out["today"] is not None:
        out["today"] = {**out["today"], **extra}
    out.update({k: extra.get(k) for k in ("fill_alt", "way_alt", "week_alt")})
    return out


# ---------- more graphics for the other cards (instead of tables and lists of numbers) ----------

def chart_checks(checks: list[dict[str, Any]] | None, lang: str | None = None) -> tuple[str, str]:
    """Ready to switch: one progress bar per check (value towards what is needed), done with a check mark and the OK colour.
    A next-trip wallbox (0.10.2) has "departures measured" and "target reached at departure" instead of the comparison with the
    wallbox; the share of the departures shows only from `min` departures on, before that "n of 7 departures"."""
    t = _t(lang)
    names = {"trips": t["ck_trips"], "compare_days": t["ck_compare"], "agree": t["ck_agree"], "departures": t["ck_departures"],
             "departure_target": t["ck_dep_target"], "solar": t["ck_solar"]}
    rows = [c for c in checks or [] if isinstance(c, dict) and c.get("key") in names]
    if not rows:
        return "", ""
    body = [ui.text(4, 22, ui.fit(t["ck_title"], ui.S_TITEL, W - 8), weight="700", size=ui.S_TITEL, fill=ui.TEXT_STARK)]
    alts, y = [], 44.0
    for c in rows:
        v, need, ok = _f(c, "value"), _f(c, "need"), bool(c.get("ok"))
        pct = c["key"] == "agree"
        fmt = t["ck_pct"] if pct else t["ck_of"]
        if c["key"] == "departure_target":
            count, least = _f(c, "count") or 0.0, _f(c, "min") or 7.0
            if count < least:   # too few departures: how many of the needed ones, the bar towards them
                v, need, fmt = count, least, t["ck_deps"]
            else:
                pct, fmt = True, t["ck_pct"]
        maximum = 100.0 if pct else max(need or 0.0, v or 0.0, 1.0)
        label = names[c["key"]]
        value = fmt.format(v=_pct(v) if v is not None else "–", n=_pct(need) if need is not None else "–")
        colour = ui.OK if ok else ui.AKZENT
        # line 1: the name and the value; line 2: the bar (the target marker needs room above it)
        # a short value leaves the name more room; a long name gets one px less before it is cut (0.10.2, never below 13 px)
        room = max(200.0, W - 48 - ui.breite_von(value, ui.S_TEXT))
        size = ui.S_TEXT + 1 if ui.breite_von(label, ui.S_TEXT + 1) <= room else ui.S_TEXT
        body.append(ui.text(4, y + 14, ui.fit(label, size, room), size=size, weight="700", fill=ui.TEXT_STARK))
        body.append(ui.text(W - 32, y + 14, ui.fit(value, ui.S_TEXT, W - 240), "end", size=ui.S_TEXT))
        body.append(ui.fortschritt(4, y + 30, W - 40, [(v or 0.0, colour)], need if (need and not ok) else None, maximum, h=14))
        if ok:
            body.append(f"<circle cx='{W - 13}' cy='{y + 10}' r='11' fill='{ui.OK}'/>" + ui.text(W - 13, y + 15, "✓", "middle", fill="#ffffff", weight="700", size=ui.S_TEXT))
        else:
            body.append(f"<circle cx='{W - 13}' cy='{y + 10}' r='10' fill='none' stroke='{ui.AKZENT}' stroke-width='2' stroke-dasharray='3 2'/>")
        alts.append(f"{label} {value} ({t['ck_ok'] if ok else t['ck_open']})")
        y += 58
    alt = "; ".join(alts)
    return ui.svg(y, alt, "".join(body)), alt


def chart_sun_share(data: dict[str, Any] | None, lang: str | None = None) -> tuple[str, str]:
    """Sun share of charging: the last charge, 7 and 30 days as stacked bars (sun, grid) with the share as a large number."""
    t = _t(lang)
    d = data or {}
    if d.get("status") != "ok":
        return "", ""
    rows = []
    for key, label in (("last", t["ss_last"]), ("week", t["ss_week"]), ("month", t["ss_month"])):
        x = d.get(key)
        if isinstance(x, dict) and (_f(x, "kwh") or 0) > 0:
            rows.append((label, x))
    if not rows:
        return "", ""
    body = [ui.text(4, 22, ui.fit(t["ss_title"], ui.S_TITEL, W - 8), weight="700", size=ui.S_TITEL, fill=ui.TEXT_STARK)]
    alts, y = [], 44.0
    for label, x in rows:
        kwh, sun, grid, pct = _f(x, "kwh") or 0.0, _f(x, "sun_kwh") or 0.0, _f(x, "grid_kwh") or 0.0, _f(x, "sun_pct")
        # line 1: the period, its kWh and the share large; line 2: the bar over the whole width
        body.append(ui.text(4, y + 14, ui.fit(label, ui.S_TEXT + 1, 150), size=ui.S_TEXT + 1, weight="700", fill=ui.TEXT_STARK))
        body.append(ui.text(160, y + 14, t["ss_kwh"].format(k=_n(kwh, t))))
        if pct is not None:
            body.append(ui.text(W - 4, y + 15, t["ss_row"].format(p=_pct(pct)), "end", size=ui.S_ZAHL, weight="700", fill=ui.TEXT_STARK))
            alts.append(t["ss_alt"].format(label=label, k=_n(kwh, t), p=_pct(pct)))
        body.append(ui.stapel(4, y + 26, W - 8, [(sun, ui.SONNE), (grid, ui.NETZ)], max(kwh, sun + grid), h=14))
        y += 56
    body.append(ui.legende(4, y + 4, [("quadrat", ui.SONNE, t["src_sun"]), ("quadrat", ui.NETZ, t["src_grid"])]))
    alt = "; ".join(alts)
    return ui.svg(y + 14, alt, "".join(body)), alt


def chart_next(now: datetime, *, soc: float | None, plugged: bool | None, target_soc: float | None, km: float | None,
               departure: Any, reachable: bool | None = None, ahead: dict | None = None, tip: dict | None = None,
               pre_evening: dict | None = None, pref_kw: float | None = None, lang: str | None = None,
               goal_soc: float | None = None, typical: dict[int, tuple[float, float]] | None = None) -> tuple[str, str]:
    """The next departure (0.10.2, it was a line of text): a short headline, the state of charge as a large number with a bar to
    the target at the departure, chips for plugged in and the departure, and for tomorrow's charging the times as chips.
    `tip`: the heads-up of the notification (notice.Ahead as a dict). Missing values leave their element out.
    `target_soc` is the need of the next departure (must), `goal_soc` what the plan charges to (with several days at once
    above it): then both are shown, "at least" as the solid mark and the target as a hollow one."""
    t = _t(lang)
    dep = _local(departure, now)
    if soc is None and dep is None:
        return "", ""
    dep_s = _when(dep, now, t) if dep is not None else ""
    tp = tip or {}
    kind = tp.get("kind")
    tday = _local(tp.get("departure"), now)
    day = tp.get("day")
    # the plan charges above the need of the next departure (several days at once): both values, never an error
    goal = _f({"g": goal_soc}, "g")
    if goal is None or target_soc is None or goal <= float(target_soc) + 0.5:
        goal = None
    sub = ""
    word = None
    if day is not None:
        try:
            dd = day if isinstance(day, date) else date.fromisoformat(str(day))
            word = _day(dd, now, t)
        except ValueError:
            word = None
    # the headline: the one thing to know
    if reachable is False:
        head, status = t["nx_unreach"], ui.WARNUNG
    elif pre_evening:
        head, status = t["nx_before"], ui.INFO
    elif kind == "charge":
        head, status = t["nx_charge"].format(w=word or "", d=_when(tday, now, t) if tday is not None else "").rstrip(" –"), ui.WARNUNG
    elif kind == "sun":
        head, status = t["nx_sun"].format(w=word or ""), ui.SONNE
    elif soc is not None and target_soc is not None and soc >= target_soc - 0.5 and dep_s:
        head, status = t["nx_ready"].format(d=dep_s), ui.OK
    elif target_soc is not None and dep_s:
        head, status = ((t["nx_to_min"].format(d=dep_s, m=_pct(target_soc)) if goal is not None
                         else t["nx_to"].format(d=dep_s, p=_pct(target_soc))), ui.AKZENT)
        sub = t["nx_goal_head"].format(p=_pct(goal)) if goal is not None else ""
    else:
        head, status = "", ui.AKZENT
    head = " ".join(head.split())
    head = head[:1].upper() + head[1:]
    alts = [f"{head} – {sub}" if head and sub else head] if head else []
    body = []
    y = 4
    if head:
        sign = ui.STATUS_ZEICHEN.get(status, "")
        if sign:
            body.append(f"<circle cx='14' cy='{y + 12}' r='11' fill='{status}'/>"
                        + ui.text(14, y + 17, sign, "middle", fill="#ffffff", weight="700", size=ui.S_TEXT))
        else:
            body.append(f"<rect x='5' y='{y + 3}' width='18' height='18' rx='5' fill='{status}'/>")
        body.append(ui.text(32, y + 18, ui.fit(head, ui.S_TITEL + 1, W - 36), weight="700", size=ui.S_TITEL + 1, fill=ui.TEXT_STARK))
        y += 36
        if sub:   # second line of the headline: what is charged to (a phone has no room for both in one line)
            body.append(ui.text(32, y + 8, ui.fit("– " + sub, ui.S_TEXT + 1, W - 36), weight="700", size=ui.S_TEXT + 1, fill=ui.TEXT_STARK))
            y += 24
    # the large number and the bar to the target
    if soc is not None:
        body.append(ui.text(4, y + 32, f"{_pct(soc)}", size=34, weight="700", fill=ui.TEXT_STARK))
        body.append(ui.text(4 + ui.breite_von(_pct(soc), 34) + 2, y + 32, "%", size=ui.S_TITEL, weight="700", fill=ui.TEXT_STARK))
        body.append(ui.text(4, y + 54, t["nx_soc"]))
        body.append(ui.fortschritt(118, y + 18, W - 126, [(soc, ui.AKZENT)], target_soc, h=16))
        if goal is not None:
            body.append(ui.zielmarke_hohl(118, y + 18, W - 126, goal, h=16))
        right = []
        ty = 62 if goal is not None else 54   # below the hollow mark
        if target_soc is not None:
            right.append(t["nx_min" if goal is not None else "nx_target"].format(p=_pct(target_soc)))
        if km is not None:
            right.append(t["nx_for_km"].format(km=_n(km, t, 0)))
        if right:
            first = " · ".join(right)
            first = first[:1].upper() + first[1:] if goal is not None else first
            body.append(ui.text(W - 8, y + ty, ui.fit(first, ui.S_TEXT, W - 130), "end", size=ui.S_TEXT, weight="700", fill=ui.TEXT_STARK))
        goal_s = t["nx_goal"].format(p=_pct(goal)) if goal is not None else ""
        if goal_s:   # below it, the target the plan charges to (the hollow mark)
            body.append(ui.text(W - 8, y + ty + 20, ui.fit(goal_s[:1].upper() + goal_s[1:], ui.S_TEXT, W - 130), "end", size=ui.S_TEXT,
                                weight="700", fill=ui.TEXT_STARK))
        alts.append(f"{t['nx_soc']} {_pct(soc)} %" + (", " + ", ".join(right + ([goal_s] if goal_s else [])) if right or goal_s else ""))
        y += 94 if goal_s else 66
    # chips: plugged in, departure, charging ahead
    row1 = []
    if plugged is not None:
        row1.append(("stecker", t["nx_plugged"] if plugged else t["nx_unplugged"], ui.OK if plugged else ui.WARNUNG))
    usual = typical_of(dep, typical)
    if dep_s and usual is not None:   # learned: the typical departure, and the time the plan is ready by
        row1.append(("fahne", t["nx_dep_typ"].format(a=f"{usual:%H:%M}", b=f"{dep:%H:%M}"), ui.AKZENT))
    elif dep_s:
        row1.append(("fahne", t["nx_dep"].format(t=dep_s), ui.AKZENT))
    ah = ahead or {}
    if ah.get("filling") and ah.get("sun_first") in ("sun", "late_grid") and _f(ah, "wish_soc") is not None:
        # 0.11.0: the comfort part sun first - the wish, reached only with the sun (its grid comes late before the trip needing it)
        row1.append(("uhr", t["nx_ahead_sun"].format(p=_pct(_f(ah, "wish_soc")), n=ah.get("days") or "–"), ui.SONNE))
    elif ah.get("filling") and _f(ah, "target_soc") is not None:
        row1.append(("uhr", t["nx_ahead"].format(p=_pct(_f(ah, "target_soc")), n=ah.get("days") or "–"), ui.AKZENT))
    for cr in ui.chip_zeilen(4, row1):
        body.append(ui.chips(4, y, cr))
        y += ui.CHIP_H + 6
    alts += [c[1] for c in row1]
    # tomorrow's charging as time chips
    row2 = []
    if pre_evening and _local(pre_evening.get("by"), now) is not None:
        row2.append(("uhr", t["nx_by"].format(t=_when(_local(pre_evening.get("by"), now), now, t),
                                              kwh=_n(_f(pre_evening, "kwh"), t)), ui.INFO))
    elif kind == "charge":
        ls_pref, ls = _local(tp.get("latest_start_pref"), now), _local(tp.get("latest_start"), now)
        if ls_pref is not None:
            row2.append(("uhr", t["nx_latest"].format(t=_when(ls_pref, now, t), kw=f"{float(pref_kw or 4.0):g}"), ui.NETZ))
        if ls is not None:
            row2.append(("blitz", t["nx_full"].format(t=_when(ls, now, t)), ui.NETZ))
        if _f(tp, "kwh") is not None:
            row2.append(("blitz", t["nx_missing"].format(kwh=_n(_f(tp, "kwh"), t, 0)), ui.WARNUNG))
    elif kind == "sun":
        a, b = _local(tp.get("sun_from"), now), _local(tp.get("sun_to"), now)
        if a is not None and b is not None:
            row2.append(("uhr", t["nx_sun_win"].format(a=f"{a:%H:%M}", b=f"{b:%H:%M}"), ui.SONNE))
        if _f(tp, "kwh") is not None:
            row2.append(("blitz", t["nx_sun_kwh"].format(kwh=_n(_f(tp, "kwh"), t, 0)), ui.SONNE))
    for cr in ui.chip_zeilen(4, row2):   # as many lines as needed
        body.append(ui.chips(4, y, cr))
        y += ui.CHIP_H + 6
    alts += [c[1] for c in row2]
    if not body:
        return "", ""
    alt = "; ".join(a for a in alts if a)
    return ui.svg(y + 2, alt, "".join(body)), alt
