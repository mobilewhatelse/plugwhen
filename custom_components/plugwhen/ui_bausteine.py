"""Building blocks of the dashboard graphics (pure functions: no Home Assistant, no Plugwhen imports).

The same file serves Plugwhen and the Viertelstunden-Wächter (copy it, set `AKZENT`), so both dashboards look like a pair.
The design rules are in docs/DESIGN_DASHBOARD.md. Every block returns SVG text (a fragment, or a whole image from `svg`);
a block without data returns "" so that a card simply leaves it out.

The graphics are shown as an image (data URI) and cannot read the colours of the theme: they use mid tones that read on a
light and a dark background, close to the default colours of the Home Assistant theme.
"""

from __future__ import annotations

from typing import Any
from xml.sax.saxutils import escape

BREITE = 400                     # width of every image: a phone shows it about 1:1

TEXT_STARK = "#7a8599"           # numbers and titles (bold)
TEXT_LEISE = "#8a94a6"           # subtitles, legend, axes
FLAECHE = "#8a94a6"              # tracks and tiles, always with a low opacity
AKZENT_PLUGWHEN = "#5b8def"
AKZENT_WAECHTER = "#26a69a"
AKZENT = AKZENT_PLUGWHEN         # the Wächter sets AKZENT_WAECHTER
SONNE = "#f2b632"
NETZ = "#a1887f"
OK, INFO, WARNUNG, FEHLER = "#43a047", "#1e88e5", "#f9a825", "#e53935"
STATUS_ZEICHEN = {OK: "✓", INFO: "ⓘ", WARNUNG: "⚠", FEHLER: "✕"}   # never colour alone


def breite_von(s: str, size: float) -> float:
    """Rough width of a text in px (0.56 x the size per character)."""
    return len(str(s)) * size * 0.56


def fit(s: str, size: float, room: float) -> str:
    """The text, cut with … so that it fits into `room` px (a phone must never get a line that runs out)."""
    s = str(s or "")
    if breite_von(s, size) <= room:
        return s
    n = max(1, int(room / (size * 0.56)) - 1)
    return s[:n].rstrip() + "…"


def svg(h: float, title: str, body: str, w: int = BREITE) -> str:
    """A whole image with a `<title>` (read by a screen reader)."""
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {w} {h:.0f}' width='{w}' font-family='sans-serif' "
            f"font-size='12'><title>{escape(str(title))}</title>{body}</svg>")


def text(x: float, y: float, s: Any, anchor: str = "start", fill: str = TEXT_LEISE, weight: str = "400", size: float = 12) -> str:
    if s is None or s == "":
        return ""
    return (f"<text x='{x:.1f}' y='{y:.1f}' text-anchor='{anchor}' fill='{fill}' font-weight='{weight}' "
            f"font-size='{size}'>{escape(str(s))}</text>")


def kachel(x: float, y: float, w: float, wert: Any, einheit: str, label: str) -> str:
    """A tile with one large number, its unit and a small label. No value: no tile."""
    if wert is None or wert == "":
        return ""
    v = str(wert)
    return (f"<rect x='{x:.1f}' y='{y:.1f}' width='{w - 6:.1f}' height='48' rx='10' fill='{FLAECHE}' fill-opacity='0.10'/>"
            + text(x + 8, y + 24, v, weight="700", size=20, fill=TEXT_STARK)
            + text(x + 12 + breite_von(v, 20), y + 24, fit(einheit, 12, w - 26 - breite_von(v, 20)), size=12)
            + text(x + 8, y + 40, fit(label, 11, w - 14), size=11))


def kacheln(y: float, werte: list[tuple[Any, str, str]], w: int = BREITE) -> str:
    """Up to four tiles in a row over the whole width (tiles without a value are left out)."""
    werte = [x for x in werte if x[0] is not None and x[0] != ""][:4]
    if not werte:
        return ""
    cw = (w - 8) / len(werte)
    return "".join(kachel(4 + i * cw, y, cw, *x) for i, x in enumerate(werte))


def fortschritt(x: float, y: float, w: float, teile: list[tuple[float, str]], ziel: float | None = None, maximum: float = 100.0,
                h: float = 16) -> str:
    """A pill from 0 to `maximum`: the parts one after the other (value, colour), the target as a triangle above and a line."""
    if maximum <= 0:
        return ""

    def px(v: float) -> float:
        return x + w * max(0.0, min(maximum, v)) / maximum

    out = [f"<rect x='{x:.1f}' y='{y:.1f}' width='{w:.1f}' height='{h}' rx='{h / 2}' fill='{FLAECHE}' fill-opacity='0.16'/>"]
    pos = 0.0
    for wert, farbe in teile:
        wert = max(0.0, float(wert or 0.0))
        if wert > maximum * 0.003:
            a, b = px(pos), px(pos + wert)
            out.append(f"<rect x='{a:.1f}' y='{y:.1f}' width='{max(1.0, b - a):.1f}' height='{h}' rx='{h / 2 if pos == 0 else 4}' fill='{farbe}'/>")
        pos += wert
    if ziel is not None:
        xt = px(float(ziel))
        out.append(f"<path d='M{xt - 7:.1f} {y - 12:.1f} L{xt + 7:.1f} {y - 12:.1f} L{xt:.1f} {y - 3:.1f} Z' fill='{TEXT_STARK}'/>"
                   f"<rect x='{xt - 1:.1f}' y='{y - 3:.1f}' width='2' height='{h + 6}' fill='{TEXT_STARK}'/>")
    return "".join(out)


def stapel(x: float, y: float, w: float, teile: list[tuple[float, str]], gesamt: float | None = None, h: float = 10,
           rest: str = FLAECHE) -> str:
    """A stacked bar over `gesamt` (default: the sum of the parts); what is left of the total is drawn in `rest`."""
    summe = sum(max(0.0, float(v or 0.0)) for v, _ in teile)
    gesamt = float(gesamt if gesamt is not None else summe)
    out = [f"<rect x='{x:.1f}' y='{y:.1f}' width='{w:.1f}' height='{h}' rx='{h / 2}' fill='{FLAECHE}' fill-opacity='0.16'/>"]
    if gesamt <= 0:
        return out[0]
    pos = x
    for v, farbe in teile:
        ww = w * max(0.0, float(v or 0.0)) / gesamt
        if ww > 0.5:
            out.append(f"<rect x='{pos:.1f}' y='{y:.1f}' width='{ww:.1f}' height='{h}' rx='{h / 2}' fill='{farbe}'/>")
        pos += ww
    if gesamt > summe and x + w - pos > 0.5:
        out.append(f"<rect x='{pos:.1f}' y='{y:.1f}' width='{x + w - pos:.1f}' height='{h}' rx='{h / 2}' fill='{rest}' fill-opacity='0.55'/>")
    return "".join(out)


def spur(x0: float, x1: float, y: float, grenze: float | None = None, maximum: float = 100.0) -> str:
    """The track of a day row (0 to `maximum`) with the limit as a dashed line."""
    out = f"<rect x='{x0:.1f}' y='{y - 2:.1f}' width='{x1 - x0:.1f}' height='4' rx='2' fill='{FLAECHE}' fill-opacity='0.25'/>"
    if grenze is not None and maximum > 0:
        xg = x0 + (x1 - x0) * max(0.0, min(maximum, grenze)) / maximum
        out += f"<line x1='{xg:.1f}' y1='{y - 9:.1f}' x2='{xg:.1f}' y2='{y + 9:.1f}' stroke='{TEXT_STARK}' stroke-width='1.5' stroke-dasharray='3 2'/>"
    return out


def hantel(x0: float, x1: float, y: float, frueh: float | None, abend: float | None, farbe: str = AKZENT,
           maximum: float = 100.0) -> str:
    """Early (open circle) to evening (filled circle) on a track; without the evening value one filled point."""
    def px(v: float) -> float:
        return x0 + (x1 - x0) * max(0.0, min(maximum, float(v))) / maximum

    if frueh is None and abend is None:
        return ""
    if abend is None or frueh is None:
        return f"<circle cx='{px(frueh if abend is None else abend):.1f}' cy='{y:.1f}' r='5' fill='{farbe}'/>"
    return (f"<line x1='{px(abend):.1f}' y1='{y:.1f}' x2='{px(frueh):.1f}' y2='{y:.1f}' stroke='{farbe}' stroke-opacity='0.5' stroke-width='4'/>"
            f"<circle cx='{px(frueh):.1f}' cy='{y:.1f}' r='5' fill='none' stroke='{farbe}' stroke-width='2'/>"
            f"<circle cx='{px(abend):.1f}' cy='{y:.1f}' r='5' fill='{farbe}'/>")


def pfeil(x0: float, x1: float, y: float, von: float | None, bis: float | None, farbe: str, maximum: float = 100.0) -> str:
    """An arrow on the track from `von` to `bis` (charging: before -> after)."""
    if von is None or bis is None:
        return ""

    def px(v: float) -> float:
        return x0 + (x1 - x0) * max(0.0, min(maximum, float(v))) / maximum

    a, b = px(von), px(bis)
    return (f"<line x1='{a:.1f}' y1='{y:.1f}' x2='{max(a, b - 6):.1f}' y2='{y:.1f}' stroke='{farbe}' stroke-width='4'/>"
            f"<path d='M{b - 8:.1f} {y - 6:.1f} L{b:.1f} {y:.1f} L{b - 8:.1f} {y + 6:.1f} Z' fill='{farbe}'/>")


def marke(x_ende: float, y: float, label: str, farbe: str) -> str:
    """A small status pill, right-aligned at `x_ende` (y = baseline of its text)."""
    if not label:
        return ""
    w = breite_von(label, 11) + 12
    return (f"<rect x='{x_ende - w:.1f}' y='{y - 12:.1f}' width='{w:.1f}' height='17' rx='8.5' fill='{farbe}' fill-opacity='0.22'/>"
            + text(x_ende - w / 2, y + 1, label, "middle", size=11, weight="700", fill=TEXT_STARK))


def symbol(form: str, x: float, y: float, farbe: str) -> str:
    """A small drawn symbol in a 12 x 12 box (top left x, y): stecker (plug), blitz (start), uhr (time), fahne (departure).
    Drawn, not a font: an image cannot load the mdi icons."""
    if form == "stecker":
        return (f"<rect x='{x + 2:.1f}' y='{y + 4:.1f}' width='8' height='6' rx='2' fill='{farbe}'/>"
                f"<rect x='{x + 3.5:.1f}' y='{y:.1f}' width='1.6' height='4.5' fill='{farbe}'/>"
                f"<rect x='{x + 6.9:.1f}' y='{y:.1f}' width='1.6' height='4.5' fill='{farbe}'/>"
                f"<rect x='{x + 5.2:.1f}' y='{y + 9.5:.1f}' width='1.6' height='2.5' fill='{farbe}'/>")
    if form == "blitz":
        return f"<path d='M{x + 7:.1f} {y:.1f} L{x + 2:.1f} {y + 7:.1f} L{x + 6:.1f} {y + 7:.1f} L{x + 5:.1f} {y + 12:.1f} L{x + 10:.1f} {y + 5:.1f} L{x + 6:.1f} {y + 5:.1f} Z' fill='{farbe}'/>"
    if form == "uhr":
        return (f"<circle cx='{x + 6:.1f}' cy='{y + 6:.1f}' r='5' fill='none' stroke='{farbe}' stroke-width='1.6'/>"
                f"<path d='M{x + 6:.1f} {y + 3:.1f} V{y + 6:.1f} H{x + 8.5:.1f}' fill='none' stroke='{farbe}' stroke-width='1.4'/>")
    if form == "fahne":
        return (f"<rect x='{x + 2:.1f}' y='{y:.1f}' width='1.6' height='12' fill='{farbe}'/>"
                f"<path d='M{x + 3.6:.1f} {y + 0.5:.1f} H{x + 10.5:.1f} L{x + 8.5:.1f} {y + 3.5:.1f} L{x + 10.5:.1f} {y + 6.5:.1f} H{x + 3.6:.1f} Z' fill='{farbe}'/>")
    return ""


def chips(x: float, y: float, eintraege: list[tuple[str, str, str]], bis: float = BREITE - 4) -> str:
    """A row of time chips (symbol, text, colour), y = top. A chip that does not fit any more is left out (the numbers are
    in the alt text too). Empty texts are skipped."""
    out, xx = [], x
    for form, label, farbe in eintraege:
        if not label:
            continue
        w = breite_von(label, 11) + 26
        if xx + w > bis:
            break
        out.append(f"<rect x='{xx:.1f}' y='{y:.1f}' width='{w:.1f}' height='18' rx='5' fill='{farbe}' fill-opacity='0.14' "
                   f"stroke='{farbe}' stroke-opacity='0.5' stroke-width='1'/>")
        out.append(symbol(form, xx + 5, y + 3, farbe))
        out.append(text(xx + 21, y + 13, label, size=11, weight="700", fill=TEXT_STARK))
        xx += w + 6
    return "".join(out)


def legende(x: float, y: float, eintraege: list[tuple[str, str, str]], w: int = BREITE) -> str:
    """One line of shapes and words; entries that do not fit are left out. Shapes: kreis, ring, quadrat, strich."""
    out, xx = [], x
    for form, farbe, label in eintraege:
        breite = breite_von(label, 11) + 26
        if xx + breite > w:
            break
        if form == "ring":
            out.append(f"<circle cx='{xx + 5:.1f}' cy='{y - 4:.1f}' r='4.5' fill='none' stroke='{farbe}' stroke-width='2'/>")
        elif form == "kreis":
            out.append(f"<circle cx='{xx + 5:.1f}' cy='{y - 4:.1f}' r='4.5' fill='{farbe}'/>")
        elif form == "strich":
            out.append(f"<line x1='{xx + 5:.1f}' y1='{y - 11:.1f}' x2='{xx + 5:.1f}' y2='{y + 3:.1f}' stroke='{farbe}' stroke-width='1.5' stroke-dasharray='3 2'/>")
        else:
            out.append(f"<rect x='{xx:.1f}' y='{y - 10:.1f}' width='11' height='11' rx='3' fill='{farbe}'/>")
        out.append(text(xx + 15, y, label, size=11))
        xx += breite
    return "".join(out)


def hinweis(s: str, status: str = INFO) -> str:
    """One line with a status shape and its sign (an image of its own). Empty text: ""."""
    if not s:
        return ""
    zeichen = STATUS_ZEICHEN.get(status, "")
    body = (f"<circle cx='14' cy='14' r='10' fill='{status}' fill-opacity='0.85'/>"
            + text(14, 18.5, zeichen, "middle", fill="#ffffff", weight="700", size=12)
            + text(32, 19, fit(s, 13, BREITE - 36), size=13, fill=TEXT_STARK))
    return svg(28, f"{zeichen} {s}", body)


def zeitstrahl(titel: str, etappen: list[dict[str, Any]], alt: str | None = None) -> str:
    """A timeline: per stage the time on the left, a mark on the line, title and subtitle in the middle, the value on the
    right in a capsule; a stage with `bar` gets a stacked bar and `note` below it. See docs/DESIGN_DASHBOARD.md."""
    XT, XM, XC, XR = 4, 92, 108, BREITE - 4
    body = [text(XT, 20, fit(titel, 15, BREITE - 8), weight="700", size=15, fill=TEXT_STARK)]
    y, marks = 44.0, []
    for e in etappen:
        rechts = str(e.get("right") or "")
        rw = breite_von(rechts, 14) + 14 if rechts else 0
        farbe = e.get("colour") or TEXT_STARK
        body.append(text(XT, y + 4, fit(e.get("main", ""), 14, XM - XT - 14), weight="700", size=14,
                         fill=e.get("main_colour") or TEXT_STARK))
        body.append(text(XT, y + 21, fit(e.get("sub", ""), 12, XM - XT - 14), size=12))
        body.append(text(XC, y + 4, fit(e.get("title", ""), 14, XR - XC - rw - 4), weight="700", size=14, fill=TEXT_STARK))
        body.append(text(XC, y + 21, fit(e.get("line", ""), 12, XR - XC - rw - 4), size=12))
        if rechts:
            cw = rw - 4
            body.append(f"<rect x='{XR - cw:.1f}' y='{y - 12:.1f}' width='{cw:.1f}' height='22' rx='11' fill='{AKZENT}' fill-opacity='0.16'/>"
                        + text(XR - cw / 2, y + 4, rechts, "middle", weight="700", size=14, fill=AKZENT)
                        + text(XR - cw / 2, y + 23, e.get("right_sub", ""), "middle", size=11))
        hoehe = 46.0
        if e.get("bar"):
            teile, gesamt = e["bar"]
            body.append(stapel(XC, y + 32, XR - XC - 10, teile, gesamt))
            body.append(text(XC, y + 58, fit(e.get("note", ""), 12, XR - XC - 10), size=12))
            hoehe = 82.0
        marks.append(y - 1)
        if e.get("filled"):
            body.append(f"<rect x='{XM - 7}' y='{y - 8:.1f}' width='14' height='14' rx='4' fill='{farbe}'/>")
        else:
            dash = " stroke-dasharray='3 2'" if e.get("dashed") else ""
            body.append(f"<rect x='{XM - 7}' y='{y - 8:.1f}' width='14' height='14' rx='4' fill='none' stroke='{farbe}' stroke-width='2'{dash}/>")
        y += hoehe
    if len(marks) > 1:
        body.insert(1, f"<line x1='{XM}' y1='{marks[0]:.1f}' x2='{XM}' y2='{marks[-1]:.1f}' stroke='{FLAECHE}' stroke-opacity='0.45' stroke-width='2'/>")
    return svg(y - 12, alt or titel, "".join(body))
