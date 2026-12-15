"""Texts of the warning that the car will not be ready (pure Python)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from .notice import Ahead, Notice
except ImportError:  # pragma: no cover
    from notice import Ahead, Notice

TEXTS = {
    "de": {
        "title": "{name}: morgen nicht bereit",
        "title_range": "{name}: Reichweite knapp",
        "title_today": "{name}: heute nicht bereit",
        "title_day": "{name}: nicht bereit für {day}",
        "plug_anyway": " Bitte trotzdem anstecken: Plugwhen lädt so viel wie möglich.",
        "reminder": "Erinnerung: {name} ist noch nicht angesteckt. Bis {dep} fehlen {kwh} kWh (Ziel {target} %).",
        "plug_in": "Bitte anstecken: {name} liegt bei {soc} %, bis {dep} fehlen {kwh} kWh (Ziel {target} %, {km} km Reichweite).",
        "low": "{name} liegt bei {soc} %, bis {dep} fehlen {kwh} kWh (Ziel {target} %, {km} km Reichweite). Ob angesteckt ist, ist unbekannt.",
        "too_late": "{name} wird bis {dep} nicht mehr voll: es fehlen {kwh} kWh, möglich sind noch höchstens {possible} kWh (Ziel {target} %).",
        "not_reachable": "{name}: das Ziel von {target} % ({km} km Reichweite) ist mit dem Akku nicht erreichbar.",
        "not_reachable_reserve": "{name}: bis {dep} reicht auch ein voller Akku nicht für die ganze Reserve. Eingeplant sind {km} km (Fahrt plus {reserve} km Reserve), möglich sind etwa {max_km} km. Nach der Fahrt bleiben etwa {left} km Reserve. Geladen wird auf {target} %.",
        "not_reachable_far": "{name}: bis {dep} ist das Ziel nicht erreichbar: nötig sind {trip} km, ein voller Akku reicht für etwa {max_km} km. Geladen wird auf {target} %.",
        "unknown_dep": "der nächsten Abfahrt",
        "unknown_soc": "?",
        "ahead_title": "{name}: morgen laden",
        "ahead_charge": "Morgen ({day}) wird Laden nötig: für die Abfahrt {dep_day} {dep} fehlen {kwh} kWh. Spätestens ab {start_pref} mit {pref} kW, mit voller Leistung ab {start}.",
        "ahead_charge_nostart": "Morgen ({day}) wird Laden nötig: für die Abfahrt {dep_day} {dep} fehlen {kwh} kWh.",
        "evening_before": "Wird schon vorher geladen: {kwh} kWh bis {by_day} {by}, damit es auch für die spätere Abfahrt {dep_day} {dep} reicht.",
        "ahead_sun": "Morgen ({day}) lohnt Vorladen mit Sonne: von {from} bis {to} Uhr etwa {kwh} kWh. Das ersetzt Netzstrom vor der Abfahrt {dep_day} {dep}.",
        "ahead_sun_today": "Heute lohnt Vorladen mit Sonne: von {from} bis {to} Uhr etwa {kwh} kWh. Das ersetzt Netzstrom vor der Abfahrt {dep_day} {dep}.",
        "weekdays": ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"],
        "route_title": "{name}: Termin ohne Strecke",
        "route_msg": "Für den Termin „{title}“ am {day} {dep} wurde keine Strecke gefunden, Plugwhen rechnet mit dem Üblichen. {hint}",
        "route_hint": "Ort prüfen oder Kilometer in den Titel schreiben.",
        "route_hint_no_location": "Ort eintragen oder Kilometer in den Titel schreiben.",
        "route_hint_route_off": "Kilometer in den Titel schreiben oder die Route über Waze einschalten.",
        "no_title": "ohne Titel",
    },
    "en": {
        "title": "{name}: not ready for tomorrow",
        "title_range": "{name}: range is tight",
        "title_today": "{name}: not ready for today",
        "title_day": "{name}: not ready for {day}",
        "plug_anyway": " Please plug in all the same: Plugwhen charges as much as it can.",
        "reminder": "Reminder: {name} is still not plugged in. {kwh} kWh are missing by {dep} (target {target} %).",
        "plug_in": "Please plug in: {name} is at {soc} %, {kwh} kWh are missing by {dep} (target {target} %, {km} km range).",
        "low": "{name} is at {soc} %, {kwh} kWh are missing by {dep} (target {target} %, {km} km range). It is not known whether it is plugged in.",
        "too_late": "{name} will not be full by {dep}: {kwh} kWh are missing, at most {possible} kWh can still be charged (target {target} %).",
        "not_reachable": "{name}: the target of {target} % ({km} km range) cannot be reached with this battery.",
        "not_reachable_reserve": "{name}: by {dep} even a full battery does not cover the whole reserve. {km} km are planned (trip plus {reserve} km reserve), about {max_km} km are possible. After the trip about {left} km of reserve remain. Charging to {target} %.",
        "not_reachable_far": "{name}: by {dep} the destination cannot be reached: {trip} km are needed, a full battery gives about {max_km} km. Charging to {target} %.",
        "unknown_dep": "the next departure",
        "unknown_soc": "?",
        "ahead_title": "{name}: charge tomorrow",
        "ahead_charge": "Tomorrow ({day}) charging will be needed: {kwh} kWh are missing for the departure {dep_day} {dep}. Latest start {start_pref} at {pref} kW, at full power {start}.",
        "ahead_charge_nostart": "Tomorrow ({day}) charging will be needed: {kwh} kWh are missing for the departure {dep_day} {dep}.",
        "evening_before": "Charging beforehand: {kwh} kWh by {by_day} {by}, so that it also lasts for the later departure {dep_day} {dep}.",
        "ahead_sun": "Tomorrow ({day}) it pays to charge ahead with the sun: from {from} to {to} about {kwh} kWh. That replaces grid energy before the departure {dep_day} {dep}.",
        "ahead_sun_today": "Today it pays to charge ahead with the sun: from {from} to {to} about {kwh} kWh. That replaces grid energy before the departure {dep_day} {dep}.",
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "route_title": "{name}: event without a route",
        "route_msg": "No route was found for the event “{title}” on {day} {dep}, Plugwhen counts the usual. {hint}",
        "route_hint": "Check the location or write the kilometres into the title.",
        "route_hint_no_location": "Enter a location or write the kilometres into the title.",
        "route_hint_route_off": "Write the kilometres into the title or switch on the route via Waze.",
        "no_title": "no title",
    },
}


def notice_text(language: str, n: Notice, name: str, departure: datetime | None, now: datetime | None = None,
                reminder: bool = False) -> tuple[str, str]:
    """(title, message) of a warning in German or English (anything else falls back to English). With `now` the title says
    today / tomorrow / the weekday of the departure (without it: tomorrow, as before). `reminder` = the evening reminder to plug in."""
    t = TEXTS["de" if (language or "").lower().startswith("de") else "en"]
    dep = departure.strftime("%H:%M") if departure is not None else t["unknown_dep"]
    soc = f"{n.soc:.0f}" if n.soc is not None else t["unknown_soc"]
    values = dict(name=name, soc=soc, dep=dep, kwh=f"{n.shortfall_kwh:.1f}", target=f"{n.target_soc:.0f}", km=f"{n.km:.0f}",
                  possible=f"{n.max_possible_kwh:.1f}" if n.max_possible_kwh is not None else "?")
    title = t["title"]
    if now is not None and departure is not None:
        days = (departure.date() - now.date()).days
        if days <= 0:
            title = t["title_today"]
        elif days > 1:
            title = t["title_day"]
            values["day"] = t["weekdays"][departure.weekday()]
    key = n.kind
    if n.kind == "not_reachable" and n.max_km is not None:   # the trip is possible, the reserve is not: say so, not "target not reachable"
        reserve = n.reserve_km or 0.0
        trip = n.km - reserve if n.source == "plus" else n.km   # the trip alone, without the reserve
        values.update(max_km=f"{n.max_km:.0f}", reserve=f"{reserve:.0f}", trip=f"{trip:.0f}",
                      left=f"{max(0.0, reserve - max(0.0, n.km - n.max_km)):.0f}")
        if trip > n.max_km:   # even a full battery does not get there: only now "not reachable"
            key = "not_reachable_far"
        else:                 # the trip is possible, only the reserve does not fully remain
            key = "not_reachable_reserve"
            title = t["title_range"]
    if reminder:
        msg = t["reminder"].format(**values)
        if n.kind in ("not_reachable", "too_late"):
            msg += t["plug_anyway"]
        return title.format(**values), msg
    msg = t[key].format(**values)
    if n.plugged_out and n.kind in ("not_reachable", "too_late"):
        msg += t["plug_anyway"]
    return title.format(**values), msg


def ahead_text(language: str, a: Ahead, name: str, pref_kw: float | None = None, today: Any = None) -> tuple[str, str]:
    """(title, message) of the heads-up for tomorrow in German or English."""
    t = TEXTS["de" if (language or "").lower().startswith("de") else "en"]
    wd = t["weekdays"]
    hm = lambda x: x.strftime("%H:%M")  # noqa: E731
    values = dict(name=name, day=wd[a.day.weekday()], dep_day=wd[a.departure.weekday()], dep=hm(a.departure), kwh=f"{a.kwh:.0f}",
                  pref=f"{pref_kw:g}" if pref_kw else "?")
    if a.kind == "sun":
        values.update({"from": hm(a.sun_from) if a.sun_from else "?", "to": hm(a.sun_to) if a.sun_to else "?"})
        key = "ahead_sun_today" if today is not None and a.day == today else "ahead_sun"
        return t["ahead_title"].format(**values), t[key].format(**values)
    def when(x):
        return f"{wd[x.weekday()]} {hm(x)}" if x is not None else "?"
    values.update(start=when(a.latest_start), start_pref=when(a.latest_start_pref))
    key = "ahead_charge" if a.latest_start is not None and a.latest_start_pref is not None else "ahead_charge_nostart"
    return t["ahead_title"].format(**values), t[key].format(**values)


def trip_route_text(language: str, trip: dict[str, Any], name: str) -> tuple[str, str]:
    """(title, message) when a calendar trip has no route (notice.check_trip_routes): `departure` is a datetime."""
    t = TEXTS["de" if (language or "").lower().startswith("de") else "en"]
    dep = trip["departure"]
    hint = t.get("route_hint_" + str(trip.get("km_missing") or ""), t["route_hint"])
    msg = t["route_msg"].format(title=str(trip.get("title") or "").strip() or t["no_title"], day=t["weekdays"][dep.weekday()],
                                dep=dep.strftime("%H:%M"), hint=hint)
    return t["route_title"].format(name=name), msg


def evening_text(language: str, pre: dict, name: str = "") -> str:
    """The tip when tomorrow's later trip is charged in the standing time before (vorabend.py)."""
    from datetime import datetime as _dt

    t = TEXTS["de" if (language or "").lower().startswith("de") else "en"]
    wd = t["weekdays"]
    by, dep = _dt.fromisoformat(pre["by"]), _dt.fromisoformat(pre["for_departure"])
    return t["evening_before"].format(name=name, kwh=f"{float(pre['kwh']):.1f}", by_day=wd[by.weekday()], by=by.strftime("%H:%M"),
                                      dep_day=wd[dep.weekday()], dep=dep.strftime("%H:%M"))


def ahead_digest(language: str, items: list, name: str, pref_kw: float | None = None, today: Any = None) -> tuple[str, str]:
    """One message for all heads-ups of the evening: the first title, the texts one below the other."""
    parts = [ahead_text(language, a, name, pref_kw, today=today) for a in items]
    return parts[0][0], chr(10).join(m for _t, m in parts)


# 0.11.0: the pause, "Charge now" and "Charge done"
PAUSE_TEXTS = {
    "de": {
        "start": "Pause bis {until}: Plugwhen schaltet nichts und gibt zurück, was es gesetzt hat. Die Wallbox lädt normal.",
        "end": "Pause vorbei: Plugwhen plant und schaltet wieder wie vorher.",
        "cancel": "Pause beendet: Plugwhen plant und schaltet wieder wie vorher.",
        "follow_start": "Pause aus dem Wächter übernommen, bis {until}.",
        "follow_end": "Pause im Wächter beendet: auch in Plugwhen beendet.",
        "departure": "Achtung: {name} fährt um {dep} ab und braucht noch {kwh} kWh. Die Pause bis {until} reicht über den "
                     "spätesten Ladestart, in der Pause schaltet Plugwhen nichts und prüft nichts. Beende die Pause früher, "
                     "wenn das Auto bis zur Abfahrt geladen sein soll.",
    },
    "en": {
        "start": "Pause until {until}: Plugwhen switches nothing and gives back what it set. The wallbox charges as usual.",
        "end": "Pause over: Plugwhen plans and switches as before.",
        "cancel": "Pause ended: Plugwhen plans and switches as before.",
        "follow_start": "Pause taken over from the guard, until {until}.",
        "follow_end": "Pause ended in the guard: ended in Plugwhen too.",
        "departure": "Note: {name} leaves at {dep} and still needs {kwh} kWh. The pause until {until} reaches over the latest "
                     "start of charging; during the pause Plugwhen switches nothing and checks nothing. End the pause earlier "
                     "if the car is to be charged by the departure.",
    },
}

BOOST_TEXTS = {
    "de": {
        "started": "Jetzt laden: {name} lädt mit voller Leistung bis {target} % oder bis zum Abstecken, danach wieder nach Plan.",
        "running": "Jetzt laden läuft schon: {name} lädt bis {target} % oder bis zum Abstecken.",
        "pause": "Pause läuft: Plugwhen schaltet bis zum Ende der Pause nichts, auch nicht „Jetzt laden“.",
        "learn": "Im Modus Lernen schaltet Plugwhen nicht. Für „Jetzt laden“ die Betriebsart „Direkt“ oder „Über evcc“ wählen.",
        "off": "Plugwhen ist aus und schaltet nicht. Für „Jetzt laden“ die Betriebsart „Direkt“ oder „Über evcc“ wählen.",
        "no_control": "Die Wallbox von {name} lässt sich nicht steuern: „Jetzt laden“ geht hier nicht.",
        "full": "{name} hat das Ziel von {target} % schon erreicht.",
    },
    "en": {
        "started": "Charge now: {name} charges at full power up to {target} % or until unplugged, then back to the plan.",
        "running": "Charge now is running already: {name} charges up to {target} % or until unplugged.",
        "pause": "A pause is running: Plugwhen switches nothing until it ends, not even “Charge now”.",
        "learn": "In the learn mode Plugwhen does not switch. For “Charge now” choose the mode “Direct” or “Via evcc”.",
        "off": "Plugwhen is off and does not switch. For “Charge now” choose the mode “Direct” or “Via evcc”.",
        "no_control": "The wallbox of {name} cannot be controlled: “Charge now” does not work here.",
        "full": "{name} has reached the target of {target} % already.",
    },
}


def _lang(language: str | None) -> str:
    return "de" if (language or "").lower().startswith("de") else "en"


def pause_text(language: str | None, kind: str, until: datetime | None = None, *, name: str = "", dep: datetime | None = None,
               kwh: float | None = None) -> str:
    """The text of the pause: start, end, cancel (announced if entered here), follow_start, follow_end (only into the log);
    departure - the pause reaches over the latest start of a departure (review 01.12.2026, fund 4; always told)."""
    lang = _lang(language)
    amount = "?" if kwh is None else (f"{float(kwh):.1f}".replace(".", ",") if lang == "de" else f"{float(kwh):.1f}")
    return PAUSE_TEXTS[lang][kind].format(until=until.strftime("%H:%M") if until is not None else "?", name=name,
                                          dep=dep.strftime("%H:%M") if dep is not None else "?", kwh=amount)


def boost_text(language: str | None, result: str, name: str, target: float | None = None) -> str:
    """The hint after pressing "Charge now" (result of Plugwhen.async_boost)."""
    return BOOST_TEXTS[_lang(language)][result].format(name=name, target=f"{target:.0f}" if target is not None else "?")


def done_text(language: str | None, name: str, row: Any, soc: Any = None) -> tuple[str, str] | None:
    """(title, message) of "Charge done" from a row of the charging log: energy, the sun share only when measured, the battery only
    when known. None for a broken row (no message, never an error)."""
    try:
        kwh = float(row["kwh"])
        sun = row.get("sun_pct")
        sun = round(float(sun)) if sun is not None else None
        battery = round(float(soc)) if soc is not None else None
    except (TypeError, ValueError, KeyError, AttributeError):
        return None
    de = _lang(language) == "de"
    parts = [(f"{kwh:.1f}".replace(".", ",") if de else f"{kwh:.1f}") + " kWh"]
    if sun is not None:
        parts.append(f"{sun} % " + ("Sonne" if de else "sun"))
    if battery is not None:
        parts.append(("Auto-Akku" if de else "car battery") + f" {battery} %")
    return f"Plugwhen · {name}", ("Ladung fertig: " if de else "Charge done: ") + ", ".join(parts)


def interrupted_text(language: str | None, soc: float | None, target: float | None) -> str:
    """A charge cut by unplugging before its target (field 15.12.2026; user: a plan done right never leaves the car unplugged
    before it) - a warning in "Latest messages", no phone message."""
    now_t = "?" if soc is None else f"{float(soc):.0f}"
    tgt = "?" if target is None else f"{float(target):.0f}"
    if _lang(language) == "de":
        return f"Laden unterbrochen: Auto abgesteckt, {now_t} % statt Ziel {tgt} %."
    return f"Charging interrupted: car unplugged, {now_t} % instead of the target {tgt} %."


def message_kind(key: str | None) -> str:
    """The kind of a message for the timeline of "Latest messages", from its sent key: ahead (heads-up), warn (the car will not
    be ready; also "pause-", a pause over the latest start, review 05.12.2026, N3), remind (plug in), safety, done, learn
    (learn mode through); anything else info. The pause's own messages (start, end) are kept with the kind pause directly."""
    k = str(key or "")
    for prefix, kind in (("ahead:", "ahead"), ("safety-", "safety"), ("done:", "done"), ("pause-", "warn"), ("switch_ready", "learn")):
        if k.startswith(prefix):
            return kind
    if len(k) > 11 and k[4] == "-" and k[10] == ":":   # "YYYY-MM-DD:<notice kind>" (notice.dedupe_key, reminder_key)
        if k[11:] in ("too_late", "not_reachable"):
            return "warn"
        return "remind" if "plug" in k[11:] else "ahead"
    return "info"


# The kind of an old stored message that has no `k` (kept before 0.11.0), read from its text (German and English). First match wins.
_TEXT_KINDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("done", ("ladung fertig", "charge done")),
    ("safety", ("sicherheitsprüfung", "jetzt laden", "safety check", "charge now")),
    ("warn", ("nicht erreichbar", "nicht mehr voll", "nicht bereit", "reicht auch ein voller akku nicht", "cannot be reached",
              "will not be full", "will not be ready", "not be ready", "does not cover the whole reserve")),
    ("remind", ("bitte anstecken", "erinnerung", "nicht angesteckt", "not plugged in", "please plug in", "reminder")),
    ("ahead", ("morgen (", "wird laden nötig", "lohnt vorladen", "wird schon vorher geladen", "vorschau", "charging will be needed",
               "it pays to charge ahead", "charging beforehand", "tomorrow (")),
    ("pause", ("pause",)),
    ("learn", ("lernmodus", "learn mode")),
)


def kind_from_text(text: str | None) -> str:
    """The kind (done, safety, warn, remind, ahead, pause, learn, otherwise info) of a message read from its text; for old entries."""
    low = " ".join(str(text or "").split()).lower()
    for kind, needles in _TEXT_KINDS:
        if kind == "pause":
            if low.startswith("pause"):
                return kind
        elif any(n in low for n in needles):
            return kind
    return "info"


# User 15.12.2026: the stored latest messages are tidied when loaded (tidy_messages): the same text and kind again on the
# same calendar day (review 15.12.2026 B3, before: within 24 hours) - only the newest stays.
_SKIP_HEADS = ("vorklimatisieren übersprungen", "pre-climatising skipped")
_SKIP_WARN = ("nicht angesteckt", "nicht zu hause", "stecker-sensor mit einem anderen auto geteilt", "außentemperatur unbekannt",
              "not plugged in", "not at home", "plug sensor shared", "outdoor temperature unknown")


def _skip_warn(text: Any) -> bool:
    low = " ".join(str(text or "").split()).lower()
    return low.startswith(_SKIP_HEADS) and any(n in low for n in _SKIP_WARN)


def tidy_messages(stored: Any) -> tuple[dict[str, Any], bool]:
    """The latest messages per car as loaded, tidied (user 15.12.2026): an older entry with the same text and kind as a newer
    one kept on the same calendar day is dropped (the newest stays). Review 15.12.2026 B3: the day of the entry's own time
    (stored as local time with its offset), not 24 hours - many texts are the same every day ("Vorklimatisieren beendet: ...")
    and an entry of yesterday must stay. An entry with and one without a time zone are never merged. A pre-climatising skip with a cause to fix or to know, stored as a
    note (no kind or info), becomes a warning (as written since 0.11.0). Order and age stay, other cars and texts are not
    touched, a broken entry stays as it is. Returns (messages, changed); a second call changes nothing."""
    if not isinstance(stored, dict):
        return {}, False
    out: dict[str, Any] = {}
    changed = False
    for car, entries in stored.items():
        if not isinstance(entries, list):
            out[car] = entries
            continue
        kept: list[Any] = []
        seen: dict[tuple[str, str], list[datetime]] = {}
        for e in entries:   # newest first
            if not isinstance(e, dict) or not isinstance(e.get("text"), str):
                kept.append(e)
                continue
            if e.get("k") in (None, "info") and _skip_warn(e["text"]):
                e = {**e, "k": "warn"}
                changed = True
            try:
                t = datetime.fromisoformat(str(e.get("t")))
            except (TypeError, ValueError):
                kept.append(e)
                continue
            key = (e["text"], str(e.get("k") or kind_from_text(e["text"])))
            newer = seen.setdefault(key, [])
            if any(n.date() == t.date() for n in newer if (n.tzinfo is None) == (t.tzinfo is None)):
                changed = True
                continue
            newer.append(t)
            kept.append(e)
        out[car] = kept
    return out, changed
