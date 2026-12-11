"""Learning how a car is used, per weekday (pure Python, no Home Assistant imports).

Input are *daily records* of one car (what the adapter derives from the long-term statistics of the odometer, the state of
charge and the wallbox energy):

    DayRecord(day, km, first_move_hour, home_kwh, away_kwh, consumption)

Per weekday the model keeps the last `MAX_DAYS` records and answers:

* `km_typical` (median) and `km_high` (80th percentile, nearest rank) of the kilometres,
* `drive_share`: on how many of these days the car was used at all,
* `departure_hour`: the usual time of the first trip (median over the days it was used, to the minute),
* `departure_preclim`: the departure pre-climatising aims at (last five departures: the median, the earliest if they vary),
* `home_charge_share`: of the energy charged on days with charging, the share that came from the home wallbox
  (the car also sees charging the wallbox does not),
* the consumption in kWh per km (median of the last `MAX_CONSUMPTION` values, a default without data).

A plain weekday median covers only about half of the days, so the model gives the **high** value as well; how much
reserve to add on top is decided elsewhere (setting per car). Nothing here controls anything.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from statistics import median
from typing import Any

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from .startwerte import temperature_factor
except ImportError:  # pragma: no cover
    from startwerte import temperature_factor

MAX_DAYS = 8                 # records kept per weekday
MAX_CONSUMPTION = 20         # consumption values kept
MIN_DRIVE_KM = 2.0           # below this the car did not really move
MAX_PLAUSIBLE_KM_DAY = 1500.0  # larger daily values are odometer glitches
MIN_CHARGE_KWH = 1.0         # charging below this does not say where the car is charged
MIN_PLAUSIBLE_CONSUMPTION = 0.08   # kWh per km
MAX_PLAUSIBLE_CONSUMPTION = 0.60
DEFAULT_CONSUMPTION = 0.20   # kWh per km, used until the car's own values are known
MIN_DEPARTURE_DAYS = 2
NIGHT_END_HOUR = 4.0         # a first trip before 4:00 is the way home of the evening before, unless that weekday mostly starts at night
MIN_CHARGE_DAYS = 2
PRECLIM_LAST = 5             # pre-climatising looks at the last five departures of the weekday ...
PRECLIM_MIN_OWN = 3          # ... with fewer than three of its own (Monday to Friday) at those of Monday to Friday
PRECLIM_SPREAD_MIN = 15      # differ they by more than this many minutes: the earliest of them, else the median
HIGH_QUANTILE = 0.8

# consumption and outdoor temperature (only with an outdoor temperature; without one everything stays as before)
MAX_CONSUMPTION_TEMP = 60     # consumption values with a temperature kept for the temperature curve (several seasons)
MIN_FIT_SAMPLES = 8           # the car's own curve needs this many days ...
MIN_FIT_SPAN_K = 8.0          # ... spread over at least this many kelvin
MAX_SLOPE = 0.012             # kWh per km and kelvin: steeper learned slopes are cut (a few odd days must not dominate)
EXTRAPOLATE_K = 5.0           # the own curve is used at most this far outside the learned temperatures
CONFIG_REF_C = 15.0           # a consumption typed in by hand counts as the value of a mild day


def cold_factor(temp_c: float) -> float:
    """Consumption by temperature before the car has its own curve: the start curve from open data (startwerte.py, the
    same as on the server), relative to 20 deg C. About +22 % at 0 deg C, +60 % at -15 deg C, a little more above 25 deg C."""
    return temperature_factor(temp_c)


@dataclass(frozen=True)
class DayRecord:
    day: date
    km: float | None = None              # driven that day, None = unknown (no data)
    first_move_hour: float | None = None  # local time of the first trip as decimal hours, e.g. 7.0 or 7.8 = 07:48 (None if no trip)
    home_kwh: float | None = None        # energy charged at the home wallbox (None = unknown)
    away_kwh: float | None = None        # energy charged elsewhere (None = unknown)
    consumption: float | None = None     # kWh per km on that day, if known
    charged_kwh: float | None = None     # energy that went into the battery that day (rise of the state of charge x capacity)
    temp_c: float | None = None          # mean outdoor temperature of the day (None without an outdoor temperature)
    odometer_km: float | None = None     # odometer at the end of the day (only for the fleet values, as a 10 000 km step)
    parked_drop_pct: float | None = None  # a whole day parked and not charged: fall of the state of charge in % (else None)
    plug_pull: bool = False              # 0.11.0: first_move_hour is the minute of a real plug pull (else the odometer hour)

    def clean_km(self) -> float | None:
        if self.km is None or self.km < 0 or self.km > MAX_PLAUSIBLE_KM_DAY:
            return None
        return float(self.km)


@dataclass(frozen=True)
class WeekdayPlan:
    weekday: int                     # 0 = Monday
    samples: int                     # days with a usable kilometre value
    km_typical: float | None
    km_high: float | None
    drive_share: float | None        # 0..1
    departure_hour: float | None
    home_charge_share: float | None  # 0..1, None = not enough days with charging
    departure_early: float | None = None  # the early departure (20th percentile): the plan aims at this, not at the median
    departure_preclim: float | None = None  # 0.11.0: the departure pre-climatising aims at (`preclim_departure`)
    departure_typical: float | None = None  # 0.11.0: only shown: the median with the hour values refined by measured minutes


def quantile_high(values: list[float], q: float = HIGH_QUANTILE) -> float:
    """Nearest-rank quantile; with fewer than four values the largest one (as the load forecast does)."""
    s = sorted(values)
    if len(s) < 4:
        return s[-1]
    return s[max(0, math.ceil(q * len(s)) - 1)]


def km_high_robust(values: list[float], q: float = HIGH_QUANTILE) -> float:
    """The high value of the kilometres without one-off outliers: the largest value that was reached on at least three days
    (and on at least the share the quantile leaves above it). With eight days the 80th percentile is the second largest
    value, which one or two exceptional days set (Dec 2026: Friday typical 35 km, "high" 82 km). With many days it is the same
    as `quantile_high`; with fewer than six values `quantile_high` as before (the 80th percentile, up to four values the
    largest; review 05.12.2026, N1)."""
    s = sorted(values)
    n = len(s)
    if n < 6:
        return quantile_high(values, q)
    above = max(3, n - math.ceil(q * n) + 1)
    return s[n - above]


def minutes_hour(hour: float) -> float:
    """A decimal hour rounded to the full minute (0.1 h = 6 min was too coarse for a departure)."""
    return round(hour * 60.0) / 60.0


def preclim_departure(values: list[float] | list[tuple[float, bool]]) -> float | None:
    """The departure pre-climatising aims at, from departures in time order (a value, or (value, from a plug pull)): with at
    least PRECLIM_MIN_OWN minute values from a plug pull only those count (hour values of mornings without a pull are left
    out). Of the last PRECLIM_LAST the median, or the earliest when they differ by more than PRECLIM_SPREAD_MIN minutes (a
    cabin warm a little early beats a cold one)."""
    pairs = [v if isinstance(v, tuple) else (v, False) for v in values]
    exact = [h for h, e in pairs if e]
    last = (exact if len(exact) >= PRECLIM_MIN_OWN else [h for h, _ in pairs])[-PRECLIM_LAST:]
    if len(last) < MIN_DEPARTURE_DAYS:
        return None
    spread = round((max(last) - min(last)) * 60.0)
    return minutes_hour(min(last) if spread > PRECLIM_SPREAD_MIN else median(last))


def quantile_low(values: list[float], q: float = 1.0 - HIGH_QUANTILE) -> float:
    """Nearest-rank low quantile; with fewer than four values the smallest one. A car that is ready at the median departure
    is late on about half of the early days, so the plan aims at the early departure."""
    s = sorted(values)
    if len(s) < 4:
        return s[0]
    return s[max(0, math.ceil(q * len(s)) - 1)]


class MobilityModel:
    def __init__(self) -> None:
        self.days: dict[int, list[DayRecord]] = {}
        self.consumption: list[float] = []
        self.consumption_temp: list[tuple[float, float]] = []   # (kWh per km, deg C) of the days with a temperature

    # ---------- learning ----------

    def add_day(self, rec: DayRecord) -> None:
        """Add or replace the record of a date (the adapter may send a day again once it is complete)."""
        lst = self.days.setdefault(rec.day.weekday(), [])
        lst[:] = [r for r in lst if r.day != rec.day]
        lst.append(rec)
        lst.sort(key=lambda r: r.day)
        del lst[:-MAX_DAYS]
        self._rebuild_consumption()

    def _rebuild_consumption(self) -> None:
        recs = sorted((r for lst in self.days.values() for r in lst), key=lambda r: r.day)
        vals = [r.consumption for r in recs
                if r.consumption is not None and MIN_PLAUSIBLE_CONSUMPTION <= r.consumption <= MAX_PLAUSIBLE_CONSUMPTION]
        self.consumption = vals[-MAX_CONSUMPTION:]
        pairs = [(r.consumption, r.temp_c) for r in recs
                 if r.consumption is not None and r.temp_c is not None
                 and MIN_PLAUSIBLE_CONSUMPTION <= r.consumption <= MAX_PLAUSIBLE_CONSUMPTION]
        self.consumption_temp = pairs[-MAX_CONSUMPTION_TEMP:]

    @property
    def total_days(self) -> int:
        return sum(len(v) for v in self.days.values())

    # ---------- answering ----------

    def plan(self, weekday: int) -> WeekdayPlan:
        recs = self.days.get(weekday, [])
        kms = [k for k in (r.clean_km() for r in recs) if k is not None]
        if not kms:
            return WeekdayPlan(weekday, 0, None, None, None, None, None)
        hours = [h for h, _ in self._departures(recs)]
        own = [(h, e) for _, h, e in self._refined(recs)]
        typical = minutes_hour(median(h for h, _ in own)) if len(own) >= MIN_DEPARTURE_DAYS else None
        if weekday < 5 and sum(1 for _, e in own if e) < PRECLIM_MIN_OWN:
            # few minute values of its own: the workdays together once they have enough minute values (field 11.12.2026:
            # eight Fridays, two of them with a plug pull, stayed at 07:00), or as before with few departures of its own
            work = sorted((x for wd in range(5) for x in self._refined(self.days.get(wd, []))), key=lambda x: x[0])
            work_p = [(h, e) for _, h, e in work]
            if len(own) < PRECLIM_MIN_OWN:
                own = work_p
            elif sum(1 for _, e in work_p if e) >= PRECLIM_MIN_OWN:
                borrowed = preclim_departure(work_p)
                # never later than the weekday's own early hour allows (hour values are the full hour: a departure in
                # the hour of 06 is 06:59 at the latest), or it would start after the car left (Tuesdays at 06:xx)
                if borrowed is not None and borrowed < quantile_low(hours) + 1.0:
                    own = work_p
        shares = []
        for r in recs:
            if r.home_kwh is None or r.away_kwh is None:
                continue  # unknown where it was charged: no statement
            total = r.home_kwh + r.away_kwh
            if total >= MIN_CHARGE_KWH:
                shares.append(r.home_kwh / total)
        return WeekdayPlan(
            weekday=weekday,
            samples=len(kms),
            km_typical=round(median(kms), 1),
            km_high=round(km_high_robust(kms), 1),
            drive_share=round(sum(1 for k in kms if k >= MIN_DRIVE_KM) / len(kms), 2),
            departure_hour=minutes_hour(median(hours)) if len(hours) >= MIN_DEPARTURE_DAYS else None,
            home_charge_share=round(sum(shares) / len(shares), 2) if len(shares) >= MIN_CHARGE_DAYS else None,
            departure_early=minutes_hour(quantile_low(hours)) if len(hours) >= MIN_DEPARTURE_DAYS else None,
            departure_preclim=preclim_departure(own),
            departure_typical=typical,
        )

    @classmethod
    def _refined(cls, recs: list[DayRecord]) -> list[tuple[date, float, bool]]:
        """The departures of one weekday for pre-climatising: (day, decimal hour, minute value). An hour value (a morning
        without a plug pull) in the same hour as a measured minute of that weekday takes that minute (the earliest of the
        hour): a Tuesday 06:00 becomes 06:40 when a Tuesday was measured at 06:40. Other hours stay hour values."""
        used = [r for r in recs if (r.clean_km() or 0.0) >= MIN_DRIVE_KM and r.first_move_hour is not None]
        kept = {id(r) for r in used}
        night = [r for r in used if r.first_move_hour < NIGHT_END_HOUR]
        if len(night) < len(used) - len(night):
            kept = {id(r) for r in used if r.first_move_hour >= NIGHT_END_HOUR}
        vals = [(r.day, r.first_move_hour, r.plug_pull) for r in used if id(r) in kept]
        first: dict[int, float] = {}
        for _, h, e in vals:
            if e:
                first[int(h)] = min(first.get(int(h), h), h)
        return [(d, first[int(h)], True) if not e and int(h) in first else (d, h, e) for d, h, e in vals]

    @staticmethod
    def _departures(recs: list[DayRecord]) -> list[tuple[float, bool]]:
        """The departures (first trips) of the records in their order: (decimal hour, from a plug pull)."""
        used = [r for r in recs if (r.clean_km() or 0.0) >= MIN_DRIVE_KM]
        hours = [(r.first_move_hour, r.plug_pull) for r in used if r.first_move_hour is not None]
        night = [h for h, _ in hours if h < NIGHT_END_HOUR]
        if len(night) < len(hours) - len(night):   # mostly day trips: a trip after midnight is the way home, not a departure
            hours = [x for x in hours if x[0] >= NIGHT_END_HOUR]
        return hours

    def week(self) -> list[WeekdayPlan]:
        return [self.plan(wd) for wd in range(7)]

    @property
    def consumption_known(self) -> bool:
        return len(self.consumption) >= 3

    def consumption_kwh_per_km(self) -> float:
        return round(median(self.consumption), 3) if self.consumption_known else DEFAULT_CONSUMPTION

    def consumption_at(self, temp_c: float | None, fallback: float) -> tuple[float, str]:
        """kWh per km for a trip at the outdoor temperature `temp_c` and how it was found:

        * ``curve``: the car's own line through (temperature, consumption), once there are `MIN_FIT_SAMPLES` days over
          `MIN_FIT_SPAN_K` kelvin; colder never costs less (a rising learned line counts as flat),
        * ``rule``: the learned median moved with the rule of thumb from the median temperature of its days to `temp_c`,
        * ``rule_config``: no learned value, the typed-in `fallback` with the rule of thumb (only ever more, never less),
        * ``learned`` / ``config``: without a temperature, exactly as before.
        """
        base, src = (self.consumption_kwh_per_km(), "learned") if self.consumption_known else (fallback, "config")
        if temp_c is None:
            return base, src
        pairs = self.consumption_temp
        temps = [t for _, t in pairs]
        if len(pairs) >= MIN_FIT_SAMPLES and max(temps) - min(temps) >= MIN_FIT_SPAN_K:
            mt = sum(temps) / len(temps)
            mc = sum(c for c, _ in pairs) / len(pairs)
            var = sum((t - mt) ** 2 for t in temps)
            slope = sum((t - mt) * (c - mc) for c, t in pairs) / var if var > 0 else 0.0
            slope = max(-MAX_SLOPE, min(0.0, slope))
            at = max(min(temps) - EXTRAPOLATE_K, min(max(temps) + EXTRAPOLATE_K, temp_c))
            value = mc + slope * (at - mt)
            return round(max(MIN_PLAUSIBLE_CONSUMPTION, min(MAX_PLAUSIBLE_CONSUMPTION, value)), 3), "curve"
        if pairs and src == "learned":
            ref = median(temps)
            return round(min(MAX_PLAUSIBLE_CONSUMPTION, base * cold_factor(temp_c) / cold_factor(ref)), 3), "rule"
        if src == "config":
            return round(base * max(1.0, cold_factor(temp_c) / cold_factor(CONFIG_REF_C)), 3), "rule_config"
        return base, src

    # ---------- persistence ----------

    def to_dict(self) -> dict[str, Any]:
        return {"days": {str(wd): [[r.day.isoformat(), r.km, r.first_move_hour, r.home_kwh, r.away_kwh, r.consumption, r.charged_kwh,
                                    r.temp_c, r.odometer_km, r.plug_pull] for r in lst] for wd, lst in self.days.items() if lst}}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> MobilityModel:
        m = cls()
        for _, rows in (d.get("days") or {}).items():
            for row in rows:
                try:
                    m.add_day(DayRecord(date.fromisoformat(row[0]), *[None if x is None else float(x) for x in row[1:9]],
                                        plug_pull=len(row) > 9 and row[9] is True))
                except (TypeError, ValueError, IndexError):
                    continue
        return m


# ---------- checking the idea against a history ----------

def backtest(records: list[DayRecord], reserve_km: float, warmup_days: int = 28) -> dict[str, float]:
    """Walk through the history day by day: before each day the model only knows the days before it. Returns the share of
    days (after `warmup_days`) whose real kilometres the plan covers:

    * `typical`: the weekday median alone,
    * `high`: the weekday's 80th percentile,
    * `reserve`: the fixed reserve alone (what a car without learning would keep),
    * `reserve_or_high`: the larger of reserve and high.
    """
    model = MobilityModel()
    hits = {"typical": 0, "high": 0, "reserve": 0, "reserve_or_high": 0}
    n = 0
    for i, rec in enumerate(sorted(records, key=lambda r: r.day)):
        km = rec.clean_km()
        if i >= warmup_days and km is not None:
            p = model.plan(rec.day.weekday())
            if p.km_typical is not None and p.km_high is not None:
                n += 1
                hits["typical"] += km <= p.km_typical
                hits["high"] += km <= p.km_high
                hits["reserve"] += km <= reserve_km
                hits["reserve_or_high"] += km <= max(reserve_km, p.km_high)
        model.add_day(rec)
    return {k: round(v / n, 3) if n else 0.0 for k, v in hits.items()} | {"days": float(n)}
