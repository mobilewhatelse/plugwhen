"""Daily records from hourly statistics (pure Python, no Home Assistant imports).

The adapter reads the hourly long-term statistics of the odometer, the state of charge and (optionally) the energy counter
of the wallbox and hands them over as lists of `(local hour start, value)`. This module turns them into one
`learning.DayRecord` per day:

* **km** = odometer at the end of the day minus the odometer at the end of the previous day,
* **first_move_hour** = the first hour of the day in which the odometer rose (a trip started in that hour); to the minute
  when the plug was pulled shortly before (0.11.0, `plug_pulls`),
* **home_kwh** = wallbox energy counter difference of the day (None without a counter or before it existed),
* **away_kwh** = energy that raised the state of charge beyond what the wallbox delivered: the sum of the rises of
  the state of charge (steps of at least `MIN_RISE_PCT`) times the capacity, minus the wallbox energy that reached
  the battery. The car sees charging the wallbox does not, so this is an estimate. None if the home energy is unknown.

* **consumption** = the falls of the state of charge that day times the capacity, per km driven (only from
  `MIN_CONSUMPTION_KM` on: on short days one percent of the state of charge is already a large part),
* **temp_c** = the mean of the hourly means of an outdoor temperature (optional).

Nothing is invented: a day without an odometer value has no km (None), a day before the first reading is skipped.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from .learning import DayRecord
except ImportError:  # pragma: no cover
    from learning import DayRecord

MIN_RISE_PCT = 1.5          # smaller rises of the state of charge are noise
MAX_HOURLY_KM = 400.0       # an hourly odometer jump larger than this is a glitch, no trip start
MIN_STEP_KM = 0.5           # an hour with fewer kilometres is not a trip start
DEFAULT_EFFICIENCY = 0.9    # share of the wallbox energy that reaches the battery
MIN_CONSUMPTION_KM = 30.0   # a day needs this many km for a consumption value
PARKED_KM = 0.5             # a day with less is a parked day (for the loss while parked)
MAX_PARKED_DROP_PCT = 15.0  # a larger fall on a parked day is not the usual loss (sensor jump, long preconditioning)
PARKED_NOISE_PCT = 1.0      # a parked day may show this much rise in total (state of charge jittering by a percent)
PULL_BEFORE_H = 0.5         # a plug pull up to 30 min before the hour of the first odometer rise is that trip's departure

Series = list[tuple[datetime, float | None]]


def records_from_hourly(
    odometer_km: Series,
    soc_pct: Series | None = None,
    wallbox_kwh: Series | None = None,
    capacity_kwh: float | None = None,
    efficiency: float = DEFAULT_EFFICIENCY,
    temp_c: Series | None = None,
    plug_pulls: dict[date, float | list[float]] | None = None,
) -> list[DayRecord]:
    """One record per local day covered by the odometer series. Series must be sorted by time.

    `plug_pulls`: per day the times (decimal hours) the plug was pulled (plugs.Pulls). On a day with a trip the last pull that
    fits the first trip gives its minute (see `departure_minute`); a day without one keeps the hour of the odometer."""
    days: dict[date, dict] = {}
    temps: dict[date, list[float]] = {}
    for t, x in temp_c or []:
        if x is not None:
            temps.setdefault(t.date(), []).append(float(x))
    prev_o: float | None = None
    prev_t: datetime | None = None
    prev_rose = False
    carry = False   # a trip that started the evening before is still running after midnight: not a departure of this day
    for t, o in odometer_km:
        rec = days.setdefault(t.date(), {"last_o": None, "first_move": None, "rise": 0.0, "fall": 0.0, "prev_soc": None, "wb_last": None,
                                         "soc_last": None})
        if o is None:
            continue
        rose = prev_o is not None and MIN_STEP_KM < o - prev_o < MAX_HOURLY_KM
        next_hour = prev_t is not None and t - prev_t <= timedelta(hours=1, minutes=5)
        if prev_t is not None and t.date() != prev_t.date():
            carry = rose and prev_rose and next_hour
        elif not rose or not next_hour:
            carry = False
        if rose and not carry and rec["first_move"] is None:
            rec["first_move"] = float(t.hour)
        rec["last_o"] = o
        prev_o, prev_t, prev_rose = o, t, rose
    soc_prev: float | None = None
    for t, s in soc_pct or []:
        rec = days.get(t.date())
        if rec is None or s is None:
            continue
        if soc_prev is not None and s - soc_prev >= MIN_RISE_PCT:
            rec["rise"] += s - soc_prev
        elif soc_prev is not None and s < soc_prev:
            rec["fall"] += soc_prev - s
        rec["soc_last"] = s
        soc_prev = s
    for t, w in wallbox_kwh or []:
        rec = days.get(t.date())
        if rec is not None and w is not None:
            rec["wb_last"] = w

    out: list[DayRecord] = []
    prev_last: float | None = None
    prev_wb: float | None = None
    prev_soc: tuple[date, float] | None = None
    for d in sorted(days):
        r = days[d]
        parked = None   # whole day parked, not charged: end of yesterday against end of today
        if (prev_soc is not None and prev_soc[0] == d - timedelta(days=1) and r["soc_last"] is not None and r["rise"] <= PARKED_NOISE_PCT
                and r["last_o"] is not None and prev_last is not None and abs(r["last_o"] - prev_last) < PARKED_KM):
            drop = prev_soc[1] - r["soc_last"]
            if 0 <= drop <= MAX_PARKED_DROP_PCT:
                parked = round(drop * 2) / 2
        if r["soc_last"] is not None:
            prev_soc = (d, r["soc_last"])
        km = None
        if r["last_o"] is not None:
            if prev_last is not None:
                km = r["last_o"] - prev_last
            prev_last = r["last_o"]
        elif prev_last is None:
            continue  # nothing known yet
        home = away = charged = None
        if r["wb_last"] is not None:
            if prev_wb is not None:
                home = max(0.0, r["wb_last"] - prev_wb)
            prev_wb = r["wb_last"]
        if capacity_kwh:
            charged = round(r["rise"] / 100.0 * capacity_kwh, 2)
        if home is not None and capacity_kwh:
            away = max(0.0, r["rise"] / 100.0 * capacity_kwh - home * efficiency)
        cons = None
        if capacity_kwh and km is not None and MIN_CONSUMPTION_KM <= km <= 1500.0 and r["fall"] > 0:
            cons = round(r["fall"] / 100.0 * capacity_kwh / km, 3)
        tl = temps.get(d)
        first, pulled = None, False
        if km is not None and km >= 2.0:
            first, pulled = _departure(r["first_move"], (plug_pulls or {}).get(d))
        out.append(DayRecord(d, km=km, first_move_hour=first, plug_pull=pulled,
                             home_kwh=home, away_kwh=away, consumption=cons, charged_kwh=charged,
                             temp_c=round(sum(tl) / len(tl), 1) if tl else None, odometer_km=r["last_o"],
                             parked_drop_pct=parked))
    return [r for r in out if r.km is not None or r.home_kwh is not None]


def departure_minute(odometer_hour: float | None, pulls: float | list[float] | None) -> float | None:
    """The departure of a day to the minute: the last plug pull from PULL_BEFORE_H before the hour in which the odometer
    first rose up to the end of that hour (the odometer reports a few minutes late, sometimes in the next hour). A pull
    outside (in the evening after the way home, long before the trip) is no departure: then the hour of the odometer as
    before. Without an odometer hour no pull is taken (the car was away overnight, a pull that day is no departure)."""
    return _departure(odometer_hour, pulls)[0]


def _departure(odometer_hour: float | None, pulls: float | list[float] | None) -> tuple[float | None, bool]:
    """(departure, taken from a plug pull)."""
    if odometer_hour is None or pulls is None:
        return odometer_hour, False
    vals = [float(pulls)] if isinstance(pulls, (int, float)) else [float(x) for x in pulls if isinstance(x, (int, float))]
    fit = [p for p in vals if odometer_hour - PULL_BEFORE_H <= p < odometer_hour + 1.0]
    return (max(fit), True) if fit else (odometer_hour, False)


def to_km(value: float | None, unit: str | None) -> float | None:
    """Odometer value in kilometres (miles are converted)."""
    if value is None:
        return None
    u = (unit or "km").strip().lower()
    return value * 1.609344 if u in ("mi", "mile", "miles") else value


def to_kwh(value: float | None, unit: str | None) -> float | None:
    if value is None:
        return None
    return value * {"wh": 0.001, "kwh": 1.0, "mwh": 1000.0}.get((unit or "kWh").strip().lower(), 1.0)
