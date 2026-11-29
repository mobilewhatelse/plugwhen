"""Is the car on the road or parked away from home? (pure Python, no Home Assistant imports; 0.10.3)

Plugwhen has no location of the car. Field find of 25.11.2026: the car left at 07:47 (14 km, parked at 08:03 - not at home), and
from 08:51 on the dashboard said "Heute nicht anstecken - Freitag laden" as if the car stood next to the wallbox. The planning
assumes the car at home after a trip (horizon.away_hours); that stays as it is. Only what is SHOWN and the reminder "please plug
in" use what is known here.

Signals, best first (`location`):

1. **Plugged in:** at home (the plug sensor is the one of the wallbox at home).
2. **A location set for the car** (field "presence": the car's own device_tracker, or a phone/person): "home" or not home.
3. **Without a location:** unplugged and the odometer at least `MIN_KM` above the one at the last plug-in: the car was driven
   and is away - until it is plugged in again (Plugwhen cannot see it come home; the plug-in is the sign). While the
   odometer still changes (within `DRIVING`) it is on the road.

Nothing known (no plug state, no odometer, or not driven since the last plug-in): None - exactly the behaviour before 0.10.3.
There is no ignition or "driving" sensor among the settings; the odometer stands for the trip.

`step` keeps a small state per car (JSON, kept in the store of the plug-in times): {"ref": odometer km at the last plug-in
(or the first one seen), "last": the last odometer seen, "away": ISO time since when away, "moved": ISO time of the last odometer
change}. Missing or broken fields = nothing known = as before.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

MIN_KM = 1.0                       # the odometer must have risen this much since the plug-in (moving the car on the drive is no trip)
DRIVING = timedelta(minutes=15)    # the odometer changed this recently: on the road (else parked away)
_KEYS = ("ref", "last", "away", "moved")


def _num(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _clean(state: Any) -> dict[str, Any]:
    """Only the known fields with sensible values (an old, a newer or a broken store reads as far as it can)."""
    s = state if isinstance(state, dict) else {}
    out: dict[str, Any] = {}
    for k in ("ref", "last"):
        if _num(s.get(k)) is not None:
            out[k] = round(float(s[k]), 1)
    for k in ("away", "moved"):
        if _dt(s.get(k)) is not None:
            out[k] = s[k]
    return out


def step(state: Any, now: datetime, *, plugged: bool | None, odometer_km: Any) -> dict[str, Any]:
    """The state after this look. `plugged` None = not known (no plug sensor, unavailable): nothing changes. `odometer_km` None =
    not known: nothing changes either (a car that is away stays away)."""
    s = _clean(state)
    odo = _num(odometer_km)
    odo = round(odo, 1) if odo is not None else None
    if plugged is True:   # at the wallbox: at home, the reference for the next trip
        ref = odo if odo is not None else s.get("ref")
        return {"ref": ref, "last": ref} if ref is not None else {}
    if plugged is not False or odo is None:
        return s
    ref, last = s.get("ref"), s.get("last")
    if ref is None or odo < ref - MIN_KM:   # no reference yet, or the odometer went back (another sensor): start from here
        return {"ref": odo, "last": odo}
    if last is not None and abs(odo - last) >= 0.05:
        s["moved"] = now.isoformat()
    s["last"] = odo
    if odo - ref >= MIN_KM and "away" not in s:
        s["away"] = s["moved"] = now.isoformat()
    return s


def location(state: Any, now: datetime, *, plugged: bool | None, presence: bool | None) -> dict[str, Any]:
    """{"state": "home" | "away" | "driving" | None, "source": "plug" | "presence" | "odometer" | None, "since": ISO or None}.
    `presence` = what the location set for the car says (True home, False not home, None nothing set or not known)."""
    s = _clean(state)
    moved = _dt(s.get("moved"))
    try:
        moving = moved is not None and timedelta(0) <= now - moved <= DRIVING
    except TypeError:   # naive against aware
        moving = False
    if plugged is True:
        return {"state": "home", "source": "plug", "since": None}
    if presence is True:
        return {"state": "home", "source": "presence", "since": None}
    if presence is False:
        return {"state": "driving" if moving else "away", "source": "presence", "since": None}
    if s.get("away"):
        return {"state": "driving" if moving else "away", "source": "odometer", "since": s["away"]}
    return {"state": None, "source": None, "since": None}


def home_of(loc: dict[str, Any] | None) -> bool | None:
    """For the reminder (notice.presence_holds): True at home, False away or on the road, None not known (as before)."""
    st = (loc or {}).get("state")
    return True if st == "home" else False if st in ("away", "driving") else None
