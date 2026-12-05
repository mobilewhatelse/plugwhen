"""News tile: short texts from our web server, chosen in the house (pure Python, no Home Assistant imports, so the
Viertelstunden-Wächter can take this file unchanged).

The server is one fixed file (`URL`). It is fetched with a plain GET: **no parameters, no id, no body**, only the product
name as User-Agent. Which entries are shown is decided here, by date, product, version, what is set up (`needs`) and the
language, so the server learns nothing about the installation. Like every web request, the web server sees the IP address.

Format v1 (it grows only backwards compatibly: new optional fields are ignored here):

    {"v": 1, "items": [{"id": "2026-12-a", "from": "2026-12-20", "until": "2027-01-15", "product": ["plugwhen", "waechter"],
      "min_version": "0.11.0", "max_version": "", "needs": ["wallbox"], "days": 7,
      "title": {"de": "...", "en": "..."}, "text": {"de": "...", "en": "..."}}]}

`until` is required and counts inclusively; it stays the outer limit. Optional `days` (whole number 1 to 365): every
household sees the entry at most this many days from its first showing here (that local day is day 1; an entry waiting
for `from`, its `needs` or a free place does not count yet). `needs`: all must hold. An unknown `v` ignores the file; an unknown `needs`
value or anything else not allowed ignores the entry. **Only text**: title at most 60, text at most 280 characters; a link
(`http`, `www.`, `://`), HTML, Markdown-link or template characters (`<` `>` `[` `]` `{` `}` backtick) or a control character
reject the entry (it is never repaired). At most 3 news are shown. Every failure (offline, status not 200, broken JSON, more
than 20 KB, too slow) ends quietly with no news.

The server repo (`energie-cloud`) checks the file before an upload with the same rules (`pruefe_datei`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any

_LOGGER = logging.getLogger(__name__)

URL = "https://www.aiwhatelse.eu/nachrichten/v1/nachrichten.json"
FORMAT = 1
MAX_BYTES = 20 * 1024
TIMEOUT_S = 10.0
INTERVAL = timedelta(hours=12)
MAX_TITLE = 60
MAX_TEXT = 280
MAX_SHOWN = 3
MAX_DAYS = 365              # optional `days`: shown at most this many days per household from its first showing
KEEP_ABSENT_DAYS = 400      # a first showing is forgotten once its id has been missing from the file this long
NEEDS = frozenset({"wallbox", "evcc", "battery", "pv"})
LANGS = ("de", "en")

_ID = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
_PRODUCT = re.compile(r"^[a-z0-9_-]{1,30}$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
_LINK = re.compile(r"http|www\.|://", re.IGNORECASE)
_FORBIDDEN = set("<>[]{}`")


def _date(x: Any) -> date | None:
    if not isinstance(x, str) or len(x) != 10:
        return None
    try:
        return date.fromisoformat(x)
    except ValueError:
        return None


def _version(x: Any) -> tuple[int, int, int] | None:
    """'0.11.0' -> (0, 11, 0); a suffix (0.11.0b1) is cut off. None if not readable."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(x or ""))
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def _text_fault(s: Any, limit: int) -> str | None:
    if not isinstance(s, str) or not s.strip():
        return "empty or not a text"
    if len(s) > limit:
        return f"longer than {limit} characters"
    if _LINK.search(s):
        return "contains a link"
    if _FORBIDDEN & set(s):
        return "contains < > [ ] { } or a backtick"
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in s):
        return "contains a control character"
    return None


def pruefe_eintrag(e: Any) -> str | None:
    """Why the entry is rejected, or None if it is fine. The same rules here and in the server's check."""
    if not isinstance(e, dict):
        return "not an object"
    if not isinstance(e.get("id"), str) or not _ID.match(e["id"]):
        return "id missing or not A-Z a-z 0-9 . _ - (at most 40)"
    until = _date(e.get("until"))
    if until is None:
        return "until missing or not YYYY-MM-DD"
    if e.get("from") not in (None, ""):
        start = _date(e.get("from"))
        if start is None:
            return "from not YYYY-MM-DD"
        if until < start:
            return "until before from"
    prod = e.get("product")
    if not isinstance(prod, list) or not prod or not all(isinstance(p, str) and _PRODUCT.match(p) for p in prod):
        return "product must be a list of names"
    for key in ("min_version", "max_version"):
        if e.get(key) not in (None, "") and not (isinstance(e[key], str) and _VERSION.match(e[key])):
            return f"{key} not like 0.11.0"
    needs = e.get("needs", [])
    if needs is None:
        needs = []
    if not isinstance(needs, list) or not all(isinstance(n, str) for n in needs):
        return "needs must be a list"
    unknown = [n for n in needs if n not in NEEDS]
    if unknown:
        return f"unknown needs {unknown}"
    if "days" in e and not (type(e["days"]) is int and 1 <= e["days"] <= MAX_DAYS):
        return f"days must be a whole number 1 to {MAX_DAYS}"
    title, text = e.get("title"), e.get("text")
    if not isinstance(title, dict) or not isinstance(text, dict):
        return "title and text must be objects per language"
    if set(title) != set(text):
        return "title and text need the same languages"
    if not any(lang in title for lang in LANGS):
        return "no title and text in de or en"
    for lang in title:
        for kind, d, limit in (("title", title, MAX_TITLE), ("text", text, MAX_TEXT)):
            fault = _text_fault(d[lang], limit)
            if fault:
                return f"{kind}.{lang}: {fault}"
    return None


def pruefe_datei(raw: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """(the entries that would be taken, one line per rejected entry or for the whole file)."""
    try:
        data = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
    except (TypeError, ValueError, UnicodeDecodeError) as err:
        return [], [f"file: not readable JSON ({err})"]
    if not isinstance(data, dict) or type(data.get("v")) is not int or data["v"] != FORMAT:
        return [], ["file: v is not 1 (unknown format, the whole file is ignored)"]
    items = data.get("items")
    if not isinstance(items, list):
        return [], ["file: items is not a list"]
    ok: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()
    for i, e in enumerate(items):
        fault = pruefe_eintrag(e)
        if fault is None and e["id"] in seen:
            fault = "id twice (only the first counts)"
        name = e.get("id") if isinstance(e, dict) and isinstance(e.get("id"), str) else f"#{i + 1}"
        if fault:
            errors.append(f"{name}: {fault}")
        else:
            seen.add(e["id"])
            ok.append(e)
    return ok, errors


def lesen(raw: Any) -> list[dict[str, Any]]:
    """The entries of a fetched file that pass the check; nothing for a broken or unknown file."""
    return pruefe_datei(raw)[0]


def _first_shown(gesehen: Any, id_: str) -> date | None:
    rec = gesehen.get(id_) if isinstance(gesehen, dict) else None
    return _date(rec.get("erst")) if isinstance(rec, dict) else None


def auswaehlen(items: Any, today: date, product: str, version: str, has: set[str], language: str,
               gesehen: Any = None) -> list[dict[str, str]]:
    """What to show here: entries for this day (from .. until, inclusive), product, version, setup (`has` holds every
    `needs`) and language (German falls back to English, other languages get English only), at most MAX_SHOWN, in the
    order of the file. With `days`: only while today is at most `days` days from the first showing kept in `gesehen`
    (`merken`; the first day is day 1). Every entry is checked again, so nothing kept unchecked is ever shown."""
    own = _version(version)
    lang = "de" if str(language or "").lower().startswith("de") else "en"
    out: list[dict[str, str]] = []
    for e in items if isinstance(items, list) else []:
        if pruefe_eintrag(e) is not None:
            continue
        if not _date(e["until"]) >= today or (e.get("from") and _date(e["from"]) > today):
            continue
        first = _first_shown(gesehen, e["id"])
        if "days" in e and first is not None and (today - first).days >= e["days"]:
            continue
        if product not in e["product"]:
            continue
        lo, hi = _version(e.get("min_version")), _version(e.get("max_version"))
        if (lo or hi) and own is None or lo and own < lo or hi and own > hi:
            continue
        if not set(e.get("needs") or []) <= set(has):
            continue
        pick = lang if lang in e["title"] else ("en" if "en" in e["title"] else None)
        if pick is None:
            continue
        out.append({"id": e["id"], "title": e["title"][pick], "text": e["text"][pick]})
        if len(out) >= MAX_SHOWN:
            break
    return out


def merken(gesehen: Any, shown: list[dict[str, str]], items: Any, today: date) -> dict[str, dict[str, str]]:
    """The memory of first showings per id (kept by the caller across restarts and updates, also while the switch is off):
    {id: {"erst": first day shown, "bis": its until, "datei": last day it was in the file}}. Shown ids get their first day
    once; an id is forgotten only when it cannot come back: its until is over (and the file has no later until for it), or
    it has been missing from the file for more than KEEP_ABSENT_DAYS. A short outage (no items) changes nothing."""
    g: dict[str, dict[str, str]] = {k: dict(x) for k, x in (gesehen.items() if isinstance(gesehen, dict) else [])
                                    if isinstance(x, dict) and _date(x.get("erst"))}
    in_file = {e["id"]: e for e in (items if isinstance(items, list) else []) if pruefe_eintrag(e) is None}
    for n in shown or []:
        g.setdefault(n["id"], {"erst": today.isoformat()})
    for id_, rec in list(g.items()):
        e = in_file.get(id_)
        if e is not None:
            rec["bis"], rec["datei"] = e["until"], today.isoformat()
        until, seen_in_file = _date(rec.get("bis")), _date(rec.get("datei")) or _date(rec["erst"])
        if until is not None and until < today:   # `bis` follows the file: a later until there keeps the entry
            del g[id_]
        elif e is None and (today - seen_in_file).days > KEEP_ABSENT_DAYS:
            del g[id_]
    return g


def faellig(at: Any, now: datetime) -> bool:
    """Fetch again? At most every INTERVAL; a time in the future (clock set back) or a broken one: yes."""
    try:
        last = datetime.fromisoformat(str(at))
        return not (now - INTERVAL < last <= now)
    except (TypeError, ValueError):
        return True


def sicher(s: str) -> str:
    """The text as plain text for a Markdown card: every ASCII sign that is not a letter, digit or space becomes an HTML
    character reference, so no Markdown, HTML, link or e-mail address can take effect (it shows the same)."""
    return "".join(f"&#{ord(c)};" if ord(c) < 128 and not (c.isalnum() or c == " ") else c for c in str(s))


def karte(news: list[dict[str, str]]) -> str:
    """The body of the dashboard card: per news the title in bold and the text; empty without news (the card stays hidden)."""
    return "\n\n".join(f"**{sicher(n['title'])}**  \n{sicher(n['text'])}" for n in news or [])


async def abrufen(session: Any, url: str = URL, timeout: float = TIMEOUT_S) -> list[dict[str, Any]]:
    """Fetch the file (aiohttp-like session): checked entries, or an empty list on any failure (one debug line)."""
    try:
        async with asyncio.timeout(timeout):
            async with session.get(url, headers={"User-Agent": "plugwhen"}) as r:
                if r.status != 200:
                    _LOGGER.debug("News: answer %s", r.status)
                    return []
                size = (getattr(r, "headers", None) or {}).get("Content-Length")
                if size is not None and str(size).isdigit() and int(size) > MAX_BYTES:
                    _LOGGER.debug("News: file too big (%s bytes)", size)
                    return []
                buf = b""
                while True:
                    chunk = await r.content.read(MAX_BYTES + 1 - len(buf))
                    if not chunk:
                        break
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        _LOGGER.debug("News: file too big")
                        return []
        return lesen(buf)
    except Exception as err:  # noqa: BLE001 - news must never disturb anything
        _LOGGER.debug("News: not fetched: %s", err)
        return []
