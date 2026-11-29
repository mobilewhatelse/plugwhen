"""House-specific numbers learned from the own data instead of set (pure Python, no Home Assistant imports).

Every number here has a default that works everywhere and an override in the settings. What is learned:

* `QuarterAddModel`: how far the highest quarter hour of an hour lies above the hour's mean, **for the house alone** (hours in which the
  wallbox delivered no energy) and **by load level** (quiet, medium, high hours). A single value is wrong: quiet hours need about 0.1 kW,
  loaded hours several. The hours are collected for good (the recorder keeps 5-minute values for about ten days).
* (older) `quarter_add_kw`: how far the highest quarter hour of an hour lies above the hour's mean. From the 5-minute means of the
  grid import (short-term statistics, about 10 days). Used by the potential calculator instead of a fixed 0.7 kW.
* `base_load_kw`: the night-time base load of the house (median of the hours 1 to 5). Until 0.10.1 it was taken off the solar
  forecast. It is the lowest net import of the night, not the house load in the day (21.11.2026: learned 0.27 kW, about 1 kW
  measured from 9 to 12): it is only the fallback now.
* `day_load_from_windows`: the house load in the day (PV + grid - wallbox, a home battery included), the median of the sun
  windows measured in the local log (`ladeprotokoll.WindowLog`) of the last 14 days, from 3 windows on. `blend_deduct` moves
  softly from the old value (night base load or default) to it: the more windows, the more it counts (all from 6 on). This is
  what is taken off the solar forecast first.
* `efficiency`: the share of the wallbox energy that reaches the battery, from days with home charging only (state of charge
  rise times capacity divided by the wallbox energy). 0.10.3: a ratio steadily above 1 is the effective capacity instead
  (`capacity_factor`, per charge from `charge_sessions`; `learn_efficiency`, `smooth_efficiency`, `effective_efficiency`).
* `SolarAccuracy`: how good the solar forecast is in this place: per day the predicted energy against the measured one, the
  median ratio of the last days becomes a factor on the forecast (0.5 to 1.5).

Nothing is invented: with too few data each function returns None and the caller keeps its default.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median, quantiles
from typing import Any

try:  # inside Home Assistant the module lives in a package, the tests import it flat
    from .learning import DayRecord, quantile_high
except ImportError:  # pragma: no cover
    from learning import DayRecord, quantile_high

ADD_BINS = (0.8, 2.5)              # hourly house mean (kW): quiet below the first, medium below the second, else high
MIN_BIN_HOURS = 12               # hours a load level needs before its value is trusted (else the default applies there)
HOUSE_ONLY_MAX_KWH = 0.05        # an hour with at most this wallbox energy counts as house only
MAX_ADD_SAMPLES = 2500           # about 100 days of hours
MIN_HOURS_QUARTER = 48           # hours with complete 5-minute data before the quarter add is trusted
MIN_DAYS_BASE = 5
MIN_DAYS_EFFICIENCY = 5
MIN_DAYS_SOLAR = 5
SOLAR_KEEP = 30
BASE_HOURS = (1, 2, 3, 4, 5)     # local hours used for the night-time base load
MIN_HOME_KWH = 3.0               # a day with less home charging says little about the losses


def quarter_add_from_5min(series: list[tuple[datetime, float | None]]) -> float | None:
    """Highest quarter-hour mean minus the hour mean, 80th percentile over the hours (kW). Values in kW; 9 or more of the 12
    five-minute means of an hour are needed."""
    by_hour: dict[datetime, list[float]] = defaultdict(list)
    for t, kw in series:
        if kw is None:
            continue
        by_hour[t.replace(minute=0, second=0, microsecond=0)].append(max(0.0, float(kw)))
    adds = []
    for vals in by_hour.values():
        if len(vals) < 9:
            continue
        hour_mean = sum(vals) / len(vals)
        quarters = [sum(vals[i:i + 3]) / len(vals[i:i + 3]) for i in range(0, len(vals), 3) if vals[i:i + 3]]
        adds.append(max(quarters) - hour_mean)
    if len(adds) < MIN_HOURS_QUARTER:
        return None
    return round(min(3.0, max(0.0, quantile_high(adds))), 2)


def base_load_from_hourly(hourly_kwh: dict[datetime, float]) -> float | None:
    """Median import of the night hours (kWh per hour = kW), the house's base load."""
    per_day: dict[date, list[float]] = defaultdict(list)
    for t, kwh in hourly_kwh.items():
        if t.hour in BASE_HOURS and kwh is not None and kwh >= 0:
            per_day[t.date()].append(float(kwh))
    days = [median(v) for v in per_day.values() if len(v) >= 3]
    if len(days) < MIN_DAYS_BASE:
        return None
    return round(min(3.0, max(0.1, median(days))), 2)


DAY_LOAD_DAYS = 14               # sun windows of the last days that count for the house load in the day
MIN_WINDOWS_DAY_LOAD = 3         # fewer measured windows: the old value stays
FULL_WINDOWS_DAY_LOAD = 6        # from this many windows on the day value counts alone (in between: a soft transition)
MIN_WINDOW_MINUTES = 30          # shorter windows say little
MIN_WINDOW_COVER = 0.5           # at least half of the window measured
DAY_LOAD_RANGE = (0.1, 3.0)      # kW


def _iso_dt(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def day_load_from_windows(rows: list[dict[str, Any]], today: date) -> tuple[float | None, int]:
    """(house load in the day in kW, number of windows it rests on) from the measured sun windows of the local log: rows with
    `house_kw`, at least `MIN_WINDOW_MINUTES` long, at least half measured (`hcov`, older rows `cov`), of the last
    `DAY_LOAD_DAYS` days. The median, limited to `DAY_LOAD_RANGE`; None below `MIN_WINDOWS_DAY_LOAD` windows."""
    vals: list[float] = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        try:
            kw = float(r.get("house_kw"))
        except (TypeError, ValueError):
            continue
        if kw != kw or kw < 0:   # NaN or nonsense
            continue
        a, b = _iso_dt(r.get("f")), _iso_dt(r.get("t"))
        if a is None or b is None or (b - a).total_seconds() < MIN_WINDOW_MINUTES * 60:
            continue
        if not 0 <= (today - a.date()).days < DAY_LOAD_DAYS:
            continue
        cover = r.get("hcov", r.get("cov"))
        try:
            if cover is None or float(cover) < MIN_WINDOW_COVER:
                continue
        except (TypeError, ValueError):
            continue
        vals.append(kw)
    if len(vals) < MIN_WINDOWS_DAY_LOAD:
        return None, len(vals)
    lo, hi = DAY_LOAD_RANGE
    return round(min(hi, max(lo, median(vals))), 2), len(vals)


def blend_deduct(old_kw: float, day_kw: float | None, windows: int) -> float:
    """The deduction from the solar forecast: from the old value (night base load or default) softly to the house load in the day.
    Weight windows / `FULL_WINDOWS_DAY_LOAD` (at most 1); without a day value the old value."""
    if day_kw is None or windows < MIN_WINDOWS_DAY_LOAD:
        return round(old_kw, 2)
    w = min(1.0, windows / FULL_WINDOWS_DAY_LOAD)
    return round(old_kw + (day_kw - old_kw) * w, 2)


def solar_deduct(option: Any, night_kw: float | None, day: tuple[float | None, int], default: float) -> tuple[float, str]:
    """(deduction in kW, source). The user's setting comes first ("setting"); else the house load in the day blended with the old
    value ("learned_day"); else the night-time base load ("learned"); else the default ("default")."""
    if option not in (None, ""):
        try:
            return float(option), "setting"
        except (TypeError, ValueError):
            pass
    old = float(night_kw) if night_kw else float(default)
    day_kw, n = day
    if day_kw is not None and n >= MIN_WINDOWS_DAY_LOAD:
        return blend_deduct(old, day_kw, n), "learned_day"
    return old, ("learned" if night_kw else "default")


def efficiency_from_records(records: list[DayRecord]) -> float | None:
    """Share of the wallbox energy that reached the battery: days with at least `MIN_HOME_KWH` at home and a known rise of the
    state of charge. Ratios above 1.02 mean charging elsewhere on that day and are left out."""
    ratios = []
    for r in records:
        if r.home_kwh is None or r.charged_kwh is None or r.home_kwh < MIN_HOME_KWH:
            continue
        ratio = r.charged_kwh / r.home_kwh
        if 0.6 <= ratio <= 1.02:
            ratios.append(ratio)
    if len(ratios) < MIN_DAYS_EFFICIENCY:
        return None
    return round(min(0.98, max(0.75, median(ratios))), 3)


# ---------- 0.10.3: the effective capacity (user's car 29.11.2026: 0.54 kWh per point measured, 0.74 planned) ----------
#
# The factor F = state-of-charge rise x rated capacity / wallbox energy. Up to 1.02 it is the charging efficiency (above). A
# ratio that stays the same well above 1 over many charges is no charging elsewhere: the car's 100 % hold less than the rated
# capacity (or the car's state of charge is not linear with it). For the planning the cause does not matter: the wallbox
# energy per percentage point is rated capacity / F / 100. F is used like an efficiency everywhere (energy = points x capacity
# / F), with the rated capacity unchanged.

CAPACITY_DAYS = 30               # only the charges of the last days count (a new car, a new battery, the season)
MIN_CHARGES_CAPACITY = 5         # charges (or days) above 1.02 before the factor is trusted
CAPACITY_MIN, CAPACITY_MAX = 1.02, 1.6   # above the upper bound: charged elsewhere as before
NORMAL_SHARE_MAX = 1 / 3         # at most this many normal charges (0.6 .. 1.02) per charge above 1.02: else nothing is learned
MAX_SPREAD = 0.10                # quartile distance at most this share of the median: the ratio must be steady
SMOOTH_STEP = 0.03               # a learned value rises at most 3 % per recalculation (every hour); a fall counts at once
MIN_ENERGY_SHARE = 0.6           # the energy per point never below 60 % of the rated calculation (capacity / default efficiency)
MIN_SESSION_KWH = 6.0            # a charge with less says too little (one point of rounding is ~10 %)
SESSION_GAP_H = 1                # a pause of at most one hour stays the same charge
SESSION_AFTER_H = 2              # the state of charge after the charge: the highest of the next two hours (the cloud is late)
SESSION_MIN_KWH_H = 0.2          # an hour with less wallbox energy is no charging
OWN_CONSUMPTION = ("learned", "curve", "rule")   # consumption measured with the same state of charge and the rated capacity


def capacity_factor(samples: list[DayRecord], today: date) -> float | None:
    """The effective-capacity factor from charges (or days) of the last `CAPACITY_DAYS` days with at least `MIN_HOME_KWH` from
    the wallbox: the median of the ratios in (1.02, 1.6] if there are at least `MIN_CHARGES_CAPACITY` of them, the normal ones
    (0.6 .. 1.02) are at most a third of them and the quartile distance is at most `MAX_SPREAD` of the median. Else None."""
    high: list[float] = []
    normal = 0
    for r in samples or []:
        if r.home_kwh is None or r.charged_kwh is None or r.home_kwh < MIN_HOME_KWH:
            continue
        if not 0 <= (today - r.day).days < CAPACITY_DAYS:
            continue
        ratio = r.charged_kwh / r.home_kwh
        if CAPACITY_MIN < ratio <= CAPACITY_MAX:
            high.append(ratio)
        elif 0.6 <= ratio <= CAPACITY_MIN:
            normal += 1
    if len(high) < MIN_CHARGES_CAPACITY or normal > len(high) * NORMAL_SHARE_MAX:
        return None
    med = median(high)
    q1, _q2, q3 = quantiles(high, n=4, method="inclusive")
    if q3 - q1 > MAX_SPREAD * med:
        return None
    return round(min(CAPACITY_MAX, med), 3)


def learn_efficiency(records: list[DayRecord], sessions: list[DayRecord] | None, today: date) -> tuple[float | None, str | None]:
    """(value, kind), in this order:

    1. the effective-capacity factor from the single charges ("learned_capacity"), if they meet `capacity_factor` (at least
       5 steady charges above 1.02, few normal ones). Field 29.11.2026: the days gave 0.907 from small charges of 4..9 kWh (the
       hourly means of the state of charge and the 1.5-point step lose part of a small rise), the charges were steady at 1.2 -
       three energy counters agree with the charges, so they win over the days;
    2. the charging efficiency from the days as before ("learned"): a car with a normal efficiency has single charges of
       0.85..0.95, they never meet step 1, so nothing changes for it;
    3. the factor from the days (only without single charges), else (None, None)."""
    if sessions:
        f = capacity_factor(sessions, today)
        if f is not None:
            return f, "learned_capacity"
    eff = efficiency_from_records(records)
    if eff is not None:
        return eff, "learned"
    f = None if sessions else capacity_factor(records, today)
    return (f, "learned_capacity") if f is not None else (None, None)


def smooth_efficiency(previous: float | None, new: float | None, start: float) -> float | None:
    """The value used from now on: a rise (less energy planned) at most `SMOOTH_STEP` above the previous value (or `start`, the
    default, when there was none); a fall (more energy) at once. None stays None (the default applies)."""
    if new is None:
        return None
    base = previous if previous else start
    return round(min(new, base * (1.0 + SMOOTH_STEP)), 3)


def effective_efficiency(learned: float | None, kind: str | None, default: float, consumption_source: str | None) -> tuple[float, str]:
    """(value the plan uses, kind). The effective capacity counts only with a consumption of the car's own trips (it was measured
    with the same state of charge and the rated capacity: then points, km and wallbox energy fit together); a typed-in or
    fleet consumption is in real kWh and the target would come out too low. It never brings the energy per point below
    `MIN_ENERGY_SHARE` of the rated calculation."""
    if not learned:
        return default, "default"
    if kind != "learned_capacity":
        return learned, "learned"
    if consumption_source not in OWN_CONSUMPTION:
        return default, "default"
    return min(learned, round(default / MIN_ENERGY_SHARE, 3)), "learned_capacity"


_NOTE = {
    "de": ("Plugwhen hat gelernt, dass dein Auto je Prozentpunkt etwa {e} kWh aus der Wallbox braucht (statt {r} aus der Nennkapazität).",
           " Das nutzt Plugwhen, sobald es den Verbrauch aus deinen Fahrten kennt; bis dahin plant es sicherheitshalber mit der "
           "Nennkapazität – du musst nichts tun."),
    "en": ("Plugwhen learned that your car needs about {e} kWh from the wallbox per percentage point (instead of {r} from the rated capacity).",
           " Plugwhen uses this once it knows the consumption from your trips; until then it plans with the rated capacity to be "
           "safe – nothing to do for you."),
}


def efficiency_view(used: float, kind: str, default: float, capacity_kwh: float, lang: str | None,
                    learned: float | None = None, learned_kind: str | None = None) -> dict[str, Any]:
    """The attributes of the need sensor. `efficiency` stays the share that reaches the battery (at most 1, as the dashboard
    shows it as a loss): with the effective capacity that is the default, the factor is shown on its own (`capacity_factor`,
    `capacity_effective_kwh` = rated capacity x default / factor, `energy_per_pct_kwh`). The rated capacity is not changed."""
    de = (lang or "").lower().startswith("de")
    cap = float(capacity_kwh or 0.0)
    per = round(cap / max(0.1, used) / 100.0, 3) if cap > 0 else None
    rated = round(cap / max(0.1, default) / 100.0, 3) if cap > 0 else None
    out: dict[str, Any] = {"efficiency": used if kind != "learned_capacity" else default, "efficiency_learned": kind == "learned",
                           "efficiency_kind": kind, "energy_per_pct_kwh": per, "energy_per_pct_rated_kwh": rated,
                           "capacity_factor": None, "capacity_effective_kwh": None, "efficiency_note": None}
    factor = learned if (learned_kind or kind) == "learned_capacity" else None
    if factor and cap > 0:
        shown = used if kind == "learned_capacity" else min(factor, round(default / MIN_ENERGY_SHARE, 3))
        out["capacity_factor"] = factor
        if kind == "learned_capacity":
            out["capacity_effective_kwh"] = round(cap * default / used, 1)
        fmt = (lambda x: f"{x:.2f}".replace(".", ",")) if de else (lambda x: f"{x:.2f}")
        first, wait = _NOTE["de" if de else "en"]
        out["efficiency_note"] = first.format(e=fmt(cap / shown / 100.0), r=fmt(cap / default / 100.0)) + ("" if kind == "learned_capacity" else wait)
    return out


def charge_sessions(soc_pct: list[tuple[datetime, float | None]], wallbox_hourly: dict[datetime, float] | None,
                    capacity_kwh: float | None) -> list[DayRecord]:
    """One `DayRecord` per charge at the wallbox (day = its start), from the hourly statistics: `home_kwh` = the wallbox energy
    of the charge, `charged_kwh` = (highest state of charge in the `SESSION_AFTER_H` hours after it - the state of charge of
    the hour before it) x capacity. A charge across midnight is one sample (per day it falls into two odd halves, the hourly
    mean of the state of charge lags behind the counter). Charges below `MIN_SESSION_KWH` or without a state of charge before
    and after are left out."""
    if not capacity_kwh or not wallbox_hourly:
        return []
    soc = {t: float(s) for t, s in soc_pct or [] if s is not None}
    hours = sorted(t for t, e in wallbox_hourly.items() if e is not None and e >= SESSION_MIN_KWH_H)
    groups: list[list[datetime]] = []
    for t in hours:
        if groups and (t - groups[-1][-1]) <= timedelta(hours=SESSION_GAP_H + 1):
            groups[-1].append(t)
        else:
            groups.append([t])
    out: list[DayRecord] = []
    for i, g in enumerate(groups):
        kwh = sum(float(wallbox_hourly.get(t) or 0.0) for t in g)
        if kwh < MIN_SESSION_KWH:
            continue
        before = soc.get(g[0] - timedelta(hours=1))
        nxt = groups[i + 1][0] if i + 1 < len(groups) else None
        after_hours = [g[-1] + timedelta(hours=k) for k in range(1, SESSION_AFTER_H + 1)]
        after_vals = [soc[t] for t in after_hours if t in soc and (nxt is None or t < nxt)]
        if before is None or not after_vals:
            continue
        rise = max(after_vals) - before
        if rise <= 0:
            continue
        out.append(DayRecord(g[0].date(), home_kwh=round(kwh, 2), charged_kwh=round(rise / 100.0 * capacity_kwh, 2)))
    return out


class SolarAccuracy:
    """Predicted against measured solar energy per day; the factor scales the forecast."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        d = data if isinstance(data, dict) else {}
        self.days: dict[str, list[float]] = {}
        days = d.get("days") if isinstance(d.get("days"), dict) else {}
        for k, v in days.items():
            try:
                self.days[str(k)] = [float(v[0]), float(v[1])]
            except (TypeError, ValueError, IndexError):
                continue
        self.pending: dict[str, float] = {}
        pending = d.get("pending") if isinstance(d.get("pending"), dict) else {}
        for k, v in pending.items():
            try:
                self.pending[str(k)] = float(v)
            except (TypeError, ValueError):
                continue

    def to_dict(self) -> dict[str, Any]:
        return {"days": self.days, "pending": self.pending}

    def predict(self, day: date, kwh: float) -> None:
        """Remember what the forecast says for `day` (the last value before the day is used)."""
        self.pending[day.isoformat()] = round(float(kwh), 2)

    def measured(self, day: date, kwh: float) -> bool:
        """The measured energy of a past day; pairs it with the prediction. True if a pair was added."""
        key = day.isoformat()
        pred = self.pending.pop(key, None)
        if pred is None:
            return False
        self.days[key] = [pred, round(float(kwh), 2)]
        for old in sorted(self.days)[:-SOLAR_KEEP]:
            del self.days[old]
        return True

    def factor(self) -> float | None:
        ratios = [m / p for p, m in self.days.values() if p >= 0.5]
        if len(ratios) < MIN_DAYS_SOLAR:
            return None
        return round(min(1.5, max(0.5, median(ratios))), 2)

    def summary(self) -> dict[str, Any]:
        return {"days": len(self.days), "factor": self.factor(),
                "last": [{"day": k, "predicted_kwh": v[0], "measured_kwh": v[1]} for k, v in sorted(self.days.items())[-7:]]}


def quarter_add_samples(series: list[tuple[datetime, float | None]], wallbox_hourly: dict[datetime, float] | None = None) -> list[tuple[str, float, float]]:
    """Per full hour `(hour, mean kW, add kW)` from 5-minute means (kW). With `wallbox_hourly` (kWh per local hour start) only hours in
    which the wallbox delivered next to nothing count (house only); an hour the wallbox does not know is left out. Without it
    every hour counts (the add then includes the car; the model says so)."""
    by_hour: dict[datetime, list[float]] = defaultdict(list)
    for t, kw in sorted(series, key=lambda x: x[0]):
        if kw is not None:
            by_hour[t.replace(minute=0, second=0, microsecond=0)].append(max(0.0, float(kw)))
    out = []
    for hour, vals in sorted(by_hour.items()):
        if len(vals) < 9:
            continue
        if wallbox_hourly is not None:
            wb = wallbox_hourly.get(hour)
            if wb is None or wb > HOUSE_ONLY_MAX_KWH:
                continue
        mean = sum(vals) / len(vals)
        quarters = [sum(vals[i:i + 3]) / len(vals[i:i + 3]) for i in range(0, len(vals), 3) if vals[i:i + 3]]
        out.append((hour.isoformat(), round(mean, 3), round(max(quarters) - mean, 3)))
    return out


class QuarterAddModel:
    """Collected hours (mean, add) of the house; `value(house_kw)` is the add for that load level or None until the level has enough hours."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        d = data if isinstance(data, dict) else {}
        self.samples: dict[str, list[float]] = {}
        raw = d.get("samples") if isinstance(d.get("samples"), dict) else {}
        for k, v in raw.items():
            try:
                self.samples[str(k)] = [float(v[0]), float(v[1])]
            except (TypeError, ValueError, IndexError):
                continue
        self.house_only = bool(d.get("house_only", False))

    def to_dict(self) -> dict[str, Any]:
        return {"samples": self.samples, "house_only": self.house_only}

    def merge(self, samples: list[tuple[str, float, float]], house_only: bool) -> None:
        if self.samples and house_only != self.house_only:
            self.samples = {}                       # the kind of measurement changed (a wallbox energy entity was added): start again
        self.house_only = house_only
        for iso, mean, add in samples:
            self.samples[iso] = [mean, add]
        for old in sorted(self.samples)[:-MAX_ADD_SAMPLES]:
            del self.samples[old]

    @staticmethod
    def _level(mean_kw: float) -> int:
        return 0 if mean_kw < ADD_BINS[0] else 1 if mean_kw < ADD_BINS[1] else 2

    def value(self, house_kw: float) -> float | None:
        level = self._level(house_kw)
        adds = [a for m, a in self.samples.values() if self._level(m) == level]
        if len(adds) < MIN_BIN_HOURS:
            return None
        return round(min(4.0, max(0.0, quantile_high(adds))), 2)

    def summary(self) -> dict[str, Any]:
        names = ("quiet", "medium", "high")
        levels = []
        for i, name in enumerate(names):
            adds = [a for m, a in self.samples.values() if self._level(m) == i]
            levels.append({"level": name, "hours": len(adds), "add_kw": self.value((0.0, ADD_BINS[0], ADD_BINS[1])[i])})
        return {"hours": len(self.samples), "house_only": self.house_only, "levels": levels}
