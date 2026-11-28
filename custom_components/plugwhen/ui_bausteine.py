"""Building blocks of the dashboard graphics (pure functions: no Home Assistant, no Plugwhen imports).

The same file serves Plugwhen and the Viertelstunden-Wächter (copy it, set `AKZENT`), so both dashboards look like a pair.
The design rules are in docs/DESIGN_DASHBOARD.md. Every block returns SVG text (a fragment, or a whole image from `svg`);
a block without data returns "" so that a card simply leaves it out.

The graphics are shown as an image (data URI) and cannot read the colours of the theme: they use mid tones that read on a
light and a dark background, close to the default colours of the Home Assistant theme.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Any, Iterator
from xml.sax.saxutils import escape as _escape

BREITE = 400                     # width of every image: a phone shows it about 1:1 (an iPhone card: about 360 px)
# font sizes (px at a width of 400; field 22.11.2026 on an iPhone: 11 px was too small). Never below MIN_SCHRIFT.
MIN_SCHRIFT = 13                 # every text: subtitles, legend, chips, marks
S_TEXT = 14                      # lines of text
S_TITEL = 16                     # titles of a row or a graphic
S_ZAHL = 18                      # main numbers in a row
S_GROSS = 22                     # the number of a tile

# colour schemes of the text and the tracks (option "Colour scheme of the graphics"; user 28.11.2026: in a dark theme the mid
# tones were too pale). An image cannot read the theme, so the user chooses: `mittel` = mid tones for both (the default, as
# before), `dunkel` = light text for a dark theme, `hell` = dark text for a light theme. The status colours and the accent
# stay the same in every scheme. Set by `farbschema` (or `im_farbschema`) right before drawing; every block reads the colours
# when it draws, never when it is defined.
# CHIP_*: `dunkel` and `hell` draw chips, pills, capsules and status discs saturated (user 28.11.2026: "✓ alles gut" was an
# almost grey field): the background in full colour, text and sign white or very dark (contrast >= 4.5:1, see `satt`). A
# scheme without CHIP_* (`mittel`) keeps the pale pills with a low opacity, exactly as before.
_SATT = {"CHIP_OK": "#2e7d32", "CHIP_INFO": "#1565c0", "CHIP_WARNUNG": "#f9a825", "CHIP_FEHLER": "#c62828",
         "CHIP_NEUTRAL": "#5f6672"}
FARBSCHEMATA: dict[str, dict[str, str]] = {
    "mittel": {"TEXT_STARK": "#7a8599", "TEXT_LEISE": "#8a94a6", "FLAECHE": "#8a94a6"},
    "dunkel": {"TEXT_STARK": "#e6eaf2", "TEXT_LEISE": "#b4bdcc", "FLAECHE": "#b4bdcc", **_SATT},
    "hell": {"TEXT_STARK": "#1f2937", "TEXT_LEISE": "#4b5565", "FLAECHE": "#6b7280", **_SATT},
}
SCHEMA_STANDARD = "mittel"
TEXT_STARK = FARBSCHEMATA[SCHEMA_STANDARD]["TEXT_STARK"]   # numbers and titles (bold)
TEXT_LEISE = FARBSCHEMATA[SCHEMA_STANDARD]["TEXT_LEISE"]   # subtitles, legend, axes
FLAECHE = FARBSCHEMATA[SCHEMA_STANDARD]["FLAECHE"]         # tracks and tiles, always with a low opacity
_schema = SCHEMA_STANDARD
AKZENT_PLUGWHEN = "#5b8def"
AKZENT_WAECHTER = "#26a69a"
AKZENT = AKZENT_PLUGWHEN         # the Wächter sets AKZENT_WAECHTER
SONNE = "#f2b632"
NETZ = "#a1887f"
OK, INFO, WARNUNG, FEHLER = "#43a047", "#1e88e5", "#f9a825", "#e53935"
STATUS_ZEICHEN = {OK: "✓", INFO: "ⓘ", WARNUNG: "⚠", FEHLER: "✕"}   # never colour alone
CHIP_WEISS, CHIP_DUNKEL = "#ffffff", "#1a1a1a"   # text and sign on a saturated chip
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def farbschema_name(name: Any) -> str:
    """A known scheme, else the default."""
    return name if isinstance(name, str) and name in FARBSCHEMATA else SCHEMA_STANDARD


def farbschema(name: Any) -> str:
    """Sets the colours of the scheme for everything drawn from now on (an unknown name: the default) and returns the
    scheme that was set before."""
    global TEXT_STARK, TEXT_LEISE, FLAECHE, _schema
    vorher, _schema = _schema, farbschema_name(name)
    p = FARBSCHEMATA[_schema]
    TEXT_STARK, TEXT_LEISE, FLAECHE = p["TEXT_STARK"], p["TEXT_LEISE"], p["FLAECHE"]
    return vorher


@contextmanager
def im_farbschema(name: Any) -> Iterator[str]:
    """Draws inside the block in the scheme `name`; afterwards the scheme from before is back (also after an error)."""
    vorher = farbschema(name)
    try:
        yield _schema
    finally:
        farbschema(vorher)


def _lum(farbe: str) -> float:
    def ch(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(farbe[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def kontrast(a: str, b: str) -> float:
    """Contrast ratio of two colours (#rrggbb) as WCAG computes it (1 to 21)."""
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _abgedunkelt(farbe: str) -> str:
    """The colour mixed with black until white text on it reaches 4.5:1 (the accent and other colours of a chip)."""
    r, g, b = (int(farbe[i:i + 2], 16) for i in (1, 3, 5))
    for k in range(21):
        f = 1 - k * 0.05
        c = f"#{round(r * f):02x}{round(g * f):02x}{round(b * f):02x}"
        if kontrast(c, CHIP_WEISS) >= 4.5:
            return c
    return "#000000"


def satt(farbe: Any) -> tuple[str, str] | None:
    """Background and text colour of a saturated chip in the colour `farbe` (a status colour; the accent or another colour:
    darkened; a grey of the scheme: neutral) in the scheme set now. None in a scheme without CHIP_* (`mittel`): the pale pill."""
    p = FARBSCHEMATA[_schema]
    if "CHIP_OK" not in p:
        return None
    f = str(farbe or "").lower()
    schluessel = {OK: "CHIP_OK", INFO: "CHIP_INFO", WARNUNG: "CHIP_WARNUNG", FEHLER: "CHIP_FEHLER"}
    grau = {p["TEXT_STARK"].lower(), p["TEXT_LEISE"].lower(), p["FLAECHE"].lower()}
    if f in schluessel:
        bg = p[schluessel[f]]
    elif f in grau or not _HEX.fullmatch(f):
        bg = p["CHIP_NEUTRAL"]
    else:
        bg = _abgedunkelt(f)
    fg = CHIP_WEISS if kontrast(bg, CHIP_WEISS) >= 4.5 else CHIP_DUNKEL
    return bg, fg


_STEUERZEICHEN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")   # not allowed in XML: one of them makes the whole image invalid


def escape(s: Any) -> str:
    """Text for SVG: & < > escaped, control characters that XML does not allow removed (tab and line breaks stay)."""
    return _escape(_STEUERZEICHEN.sub("", str(s)))


def _faktor(fett: bool) -> float:
    return 0.62 if fett else 0.56      # px per character and px of size; bold text runs wider


def breite_von(s: str, size: float, fett: bool = False) -> float:
    """Rough width of a text in px (0.56 x the size per character, bold 0.62)."""
    return len(str(s)) * size * _faktor(fett)


def fit(s: str, size: float, room: float, fett: bool = False) -> str:
    """The text, cut with … so that it fits into `room` px (a phone must never get a line that runs out)."""
    s = str(s or "")
    size = max(MIN_SCHRIFT, size)
    if breite_von(s, size, fett) <= room:
        return s
    n = max(1, int(room / (size * _faktor(fett))) - 1)
    return s[:n].rstrip() + "…"


def svg(h: float, title: str, body: str, w: int = BREITE) -> str:
    """A whole image with a `<title>` (read by a screen reader)."""
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {w} {h:.0f}' width='{w}' font-family='sans-serif' "
            f"font-size='{MIN_SCHRIFT}'><title>{escape(title)}</title>{body}</svg>")


def text(x: float, y: float, s: Any, anchor: str = "start", fill: str | None = None, weight: str = "400",
         size: float = MIN_SCHRIFT) -> str:
    if s is None or s == "":
        return ""
    fill = fill or TEXT_LEISE       # read now: the scheme set before drawing
    size = max(MIN_SCHRIFT, size)   # a phone must be able to read every word
    return (f"<text x='{x:.1f}' y='{y:.1f}' text-anchor='{anchor}' fill='{fill}' font-weight='{weight}' "
            f"font-size='{size}'>{escape(s)}</text>")


def kachel(x: float, y: float, w: float, wert: Any, einheit: str, label: str) -> str:
    """A tile with one large number, its unit and a small label. No value: no tile."""
    if wert is None or wert == "":
        return ""
    v = str(wert)
    return (f"<rect x='{x:.1f}' y='{y:.1f}' width='{w - 6:.1f}' height='58' rx='10' fill='{FLAECHE}' fill-opacity='0.10'/>"
            + text(x + 8, y + 27, v, weight="700", size=S_GROSS, fill=TEXT_STARK)
            + text(x + 12 + breite_von(v, S_GROSS, True), y + 27, fit(einheit, MIN_SCHRIFT, w - 26 - breite_von(v, S_GROSS, True)))
            + text(x + 8, y + 48, fit(label, MIN_SCHRIFT, w - 16)))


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


def zielmarke_hohl(x: float, y: float, w: float, ziel: float | None, maximum: float = 100.0, h: float = 16,
                   farbe: str | None = None) -> str:
    """A second target on a `fortschritt` bar: a hollow triangle below the bar and a dashed line (the solid triangle above is
    the first one). For "at least" against "charged to"."""
    if ziel is None or maximum <= 0:
        return ""
    farbe = farbe or TEXT_STARK
    xt = x + w * max(0.0, min(maximum, float(ziel))) / maximum
    return (f"<line x1='{xt:.1f}' y1='{y - 3:.1f}' x2='{xt:.1f}' y2='{y + h + 3:.1f}' stroke='{farbe}' stroke-width='2' "
            f"stroke-dasharray='3 2'/>"
            f"<path d='M{xt - 7:.1f} {y + h + 12:.1f} L{xt + 7:.1f} {y + h + 12:.1f} L{xt:.1f} {y + h + 3:.1f} Z' fill='none' "
            f"stroke='{farbe}' stroke-width='1.5'/>")


def stapel(x: float, y: float, w: float, teile: list[tuple[float, str]], gesamt: float | None = None, h: float = 10,
           rest: str | None = None) -> str:
    """A stacked bar over `gesamt` (default: the sum of the parts); what is left of the total is drawn in `rest`."""
    rest = rest or FLAECHE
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
    w = breite_von(label, MIN_SCHRIFT, True) + 16
    s = satt(farbe)
    if s:
        return (f"<rect x='{x_ende - w:.1f}' y='{y - 15:.1f}' width='{w:.1f}' height='22' rx='11' fill='{s[0]}'/>"
                + text(x_ende - w / 2, y + 1, label, "middle", size=MIN_SCHRIFT, weight="700", fill=s[1]))
    return (f"<rect x='{x_ende - w:.1f}' y='{y - 15:.1f}' width='{w:.1f}' height='22' rx='11' fill='{farbe}' fill-opacity='0.22'/>"
            + text(x_ende - w / 2, y + 1, label, "middle", size=MIN_SCHRIFT, weight="700", fill=TEXT_STARK))


def symbol(form: str, x: float, y: float, farbe: str, groesse: float = 12) -> str:
    """A small drawn symbol in a box of `groesse` px (top left x, y): stecker (plug), blitz (start), uhr (time), fahne (departure).
    Drawn, not a font: an image cannot load the mdi icons."""
    if groesse != 12:
        inner = symbol(form, 0, 0, farbe)
        return f"<g transform='translate({x:.1f} {y:.1f}) scale({groesse / 12:.3f})'>{inner}</g>" if inner else ""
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


CHIP_H = 26                      # height of a chip; a row of chips takes CHIP_H + 6


def chip_breite(label: str) -> float:
    return breite_von(label, MIN_SCHRIFT, True) + 36


def chip_zeilen(x: float, eintraege: list[tuple[str, str, str]], bis: float = BREITE - 4) -> list[list[tuple[str, str, str]]]:
    """The chips split into rows that fit (a chip wider than a whole row stays alone and is cut by `chips`)."""
    rows: list[list[tuple[str, str, str]]] = [[]]
    xx = x
    for c in eintraege:
        if not c[1]:
            continue
        w = chip_breite(c[1])
        if rows[-1] and xx + w > bis:
            rows.append([])
            xx = x
        rows[-1].append(c)
        xx += w + 6
    return [r for r in rows if r]


def chips(x: float, y: float, eintraege: list[tuple[str, str, str]], bis: float = BREITE - 4) -> str:
    """A row of time chips (symbol, text, colour), y = top. A chip that does not fit any more is left out (the numbers are
    in the alt text too). Empty texts are skipped."""
    out, xx = [], x
    for form, label, farbe in eintraege:
        if not label:
            continue
        w = chip_breite(label)
        if xx + w > bis:
            break
        s = satt(farbe)
        if s:
            out.append(f"<rect x='{xx:.1f}' y='{y:.1f}' width='{w:.1f}' height='{CHIP_H}' rx='7' fill='{s[0]}'/>")
        else:
            out.append(f"<rect x='{xx:.1f}' y='{y:.1f}' width='{w:.1f}' height='{CHIP_H}' rx='7' fill='{farbe}' fill-opacity='0.14' "
                       f"stroke='{farbe}' stroke-opacity='0.5' stroke-width='1'/>")
        out.append(symbol(form, xx + 7, y + 6, s[1] if s else farbe, 14))
        out.append(text(xx + 27, y + 18.5, label, size=MIN_SCHRIFT, weight="700", fill=s[1] if s else TEXT_STARK))
        xx += w + 6
    return "".join(out)


def legende(x: float, y: float, eintraege: list[tuple[str, str, str]], w: int = BREITE) -> str:
    """Shapes and words; what does not fit into the line goes into a second one (22 px lower), what does not fit there is left
    out. Shapes: kreis, ring, quadrat, strich. `legende_zeilen` says how many lines it takes."""
    out, xx, zeile = [], x, 0
    for form, farbe, label in eintraege:
        breite = breite_von(label, MIN_SCHRIFT) + 30
        if xx + breite > w:
            if zeile == 1:
                break
            zeile, xx, y = 1, x, y + 22
        if form == "ring":
            out.append(f"<circle cx='{xx + 5:.1f}' cy='{y - 4:.1f}' r='4.5' fill='none' stroke='{farbe}' stroke-width='2'/>")
        elif form == "kreis":
            out.append(f"<circle cx='{xx + 5:.1f}' cy='{y - 4:.1f}' r='4.5' fill='{farbe}'/>")
        elif form == "strich":
            out.append(f"<line x1='{xx + 5:.1f}' y1='{y - 11:.1f}' x2='{xx + 5:.1f}' y2='{y + 3:.1f}' stroke='{farbe}' stroke-width='1.5' stroke-dasharray='3 2'/>")
        else:
            out.append(f"<rect x='{xx:.1f}' y='{y - 10:.1f}' width='11' height='11' rx='3' fill='{farbe}'/>")
        out.append(text(xx + 16, y, label, size=MIN_SCHRIFT))
        xx += breite
    return "".join(out)


def legende_zeilen(x: float, eintraege: list[tuple[str, str, str]], w: int = BREITE) -> int:
    xx, zeilen = x, 1
    for _, _, label in eintraege:
        breite = breite_von(label, MIN_SCHRIFT) + 30
        if xx + breite > w:
            zeilen, xx = zeilen + 1, x
        xx += breite
    return min(2, zeilen)


def hinweis(s: str, status: str = INFO) -> str:
    """One line with a status shape and its sign (an image of its own). Empty text: ""."""
    if not s:
        return ""
    zeichen = STATUS_ZEICHEN.get(status, "")
    body = ((satter_kreis(14, 14, 10, status, zeichen)
             or f"<circle cx='14' cy='14' r='10' fill='{status}' fill-opacity='0.85'/>"
             + text(14, 18.5, zeichen, "middle", fill="#ffffff", weight="700", size=MIN_SCHRIFT))
            + text(32, 19, fit(s, S_TEXT, BREITE - 36), size=S_TEXT, fill=TEXT_STARK))
    return svg(30, f"{zeichen} {s}", body)


def satter_kreis(cx: float, cy: float, r: float, farbe: str, zeichen: str) -> str:
    """A status disc in full colour with its sign (never colour alone), cy = centre. "" in a scheme without saturated chips
    (`mittel`): the caller then draws its pale disc as before."""
    s = satt(farbe)
    if not s:
        return ""
    return (f"<circle cx='{cx:g}' cy='{cy:.1f}' r='{r:g}' fill='{s[0]}'/>"
            + text(cx, cy + 4.5, zeichen, "middle", fill=s[1], weight="700", size=MIN_SCHRIFT))


def zeitstrahl(titel: str, etappen: list[dict[str, Any]], alt: str | None = None) -> str:
    """A timeline: per stage the time on the left, a mark on the line, title and subtitle in the middle, the value on the
    right in a capsule; a stage with `bar` gets a stacked bar and `note` below it. See docs/DESIGN_DASHBOARD.md."""
    XT, XM, XC, XR = 4, 118, 136, BREITE - 4
    body = [text(XT, 20, fit(titel, S_TITEL, BREITE - 8, True), weight="700", size=S_TITEL, fill=TEXT_STARK)]
    y, marks = 50.0, []
    for e in etappen:
        rechts = str(e.get("right") or "")
        rw = breite_von(rechts, S_TITEL, True) + 16 if rechts else 0
        farbe = e.get("colour") or TEXT_STARK
        gm = S_TEXT + 1 if breite_von(e.get("main", ""), S_TEXT + 1, True) <= XM - XT - 12 else MIN_SCHRIFT   # a long day name: a bit smaller
        body.append(text(XT, y + 5, fit(e.get("main", ""), gm, XM - XT - 12, True), weight="700", size=gm,
                         fill=e.get("main_colour") or TEXT_STARK))
        body.append(text(XT, y + 25, fit(e.get("sub", ""), MIN_SCHRIFT, XM - XT - 12)))
        body.append(text(XC, y + 5, fit(e.get("title", ""), S_TEXT + 1, XR - XC - rw - 6, True), weight="700", size=S_TEXT + 1, fill=TEXT_STARK))
        # the line under the title gets the whole width when the capsule's subtitle is short
        body.append(text(XC, y + 25, fit(e.get("line", ""), MIN_SCHRIFT, XR - XC - (rw if e.get("right_sub") else 0) - 6)))
        if rechts:
            cw = rw - 4
            s = satt(AKZENT)
            kapsel = f"fill='{s[0]}'" if s else f"fill='{AKZENT}' fill-opacity='0.16'"
            body.append(f"<rect x='{XR - cw:.1f}' y='{y - 13:.1f}' width='{cw:.1f}' height='25' rx='12.5' {kapsel}/>"
                        + text(XR - cw / 2, y + 5, rechts, "middle", weight="700", size=S_TITEL, fill=s[1] if s else AKZENT)
                        + text(XR - cw / 2, y + 27, fit(e.get("right_sub", ""), MIN_SCHRIFT, max(cw, 70)), "middle"))
        hoehe = 56.0
        if e.get("bar"):
            teile, gesamt = e["bar"]
            body.append(stapel(XC, y + 36, XR - XC - 10, teile, gesamt, h=12))
            body.append(text(XC, y + 66, fit(e.get("note", ""), MIN_SCHRIFT, XR - XC - 6)))
            hoehe = 96.0
        marks.append(y - 1)
        if e.get("filled"):
            body.append(f"<rect x='{XM - 8}' y='{y - 9:.1f}' width='16' height='16' rx='4' fill='{farbe}'/>")
        else:
            dash = " stroke-dasharray='3 2'" if e.get("dashed") else ""
            body.append(f"<rect x='{XM - 8}' y='{y - 9:.1f}' width='16' height='16' rx='4' fill='none' stroke='{farbe}' stroke-width='2'{dash}/>")
        y += hoehe
    if len(marks) > 1:
        body.insert(1, f"<line x1='{XM}' y1='{marks[0]:.1f}' x2='{XM}' y2='{marks[-1]:.1f}' stroke='{FLAECHE}' stroke-opacity='0.45' stroke-width='2'/>")
    return svg(y - 12, alt or titel, "".join(body))
