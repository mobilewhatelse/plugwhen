"""Which settings of the config entry the running Plugwhen already uses (pure Python, no Home Assistant imports).

Home Assistant calls the update listener after every change of the entry: options, data, a car's settings (subentries). A number
on the dashboard writes a car's setting and applies it itself, so the listener must not reload the whole integration for it.
Until 0.10.1 a counter said "the next call reloads nothing". If that call never came (the entry was being unloaded), the counter
stayed at 1 and the next real change in the settings form was swallowed once. Now the listener compares: it reloads only when
the entry holds something the running Plugwhen does not use yet.
"""

from __future__ import annotations

from typing import Any


def snapshot(entry: Any) -> dict[str, Any]:
    """What matters of the entry: data, options and per subentry its type, title and data (copies, so later changes show)."""
    subs = {}
    for sub_id, sub in dict(getattr(entry, "subentries", None) or {}).items():
        subs[str(sub_id)] = {"type": getattr(sub, "subentry_type", None), "title": getattr(sub, "title", None),
                             "data": dict(getattr(sub, "data", None) or {})}
    return {"data": dict(getattr(entry, "data", None) or {}), "options": dict(getattr(entry, "options", None) or {}),
            "subs": subs}


def note(applied: dict[str, Any], sub_id: str, key: str, value: Any) -> None:
    """A car's setting the running Plugwhen applied itself (a number on the dashboard)."""
    sub = applied.setdefault("subs", {}).get(str(sub_id))
    if sub is not None:
        sub.setdefault("data", {})[key] = value


def needs_reload(applied: dict[str, Any] | None, entry: Any) -> bool:
    """True when the entry holds anything the running Plugwhen does not use yet (or nothing is known)."""
    return applied is None or snapshot(entry) != applied
