"""A whole week with a real setup (18.11.2026): the coordinator's complete plan computation every 15 minutes for 7 days.

The car charges what the plan says, drives its learned trips and the calendar trips, and is away for the usual hours. Checked:
enough charge at every departure, never below the reserve after a trip, the everyday limit holds (above it only the weekly full
charge or a long trip), the weekly full charge once a week, the deadline never jumps back, and the heads-up "charging needed
tomorrow" is never said for a departure that was then reached without charging.

Found with it (18.11.2026): the evening-before charge rolled on night after night and filled the battery to 95-100 % for trips
two days later, with a deadline after the car had already left (vorabend.py, now only a later trip of the same day).

Runs in the Home Assistant image (imports homeassistant):
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/w" -w /w --entrypoint python \
  ghcr.io/home-assistant/home-assistant:2026.11.1 tests/install/coord_woche_test.py
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from custom_components.plugwhen import coordinator as co, vollladen as vl  # noqa: E402
from custom_components.plugwhen.learning import WeekdayPlan  # noqa: E402
from custom_components.plugwhen.notice import tip_ahead  # noqa: E402

TZ = timezone(timedelta(hours=1))
CAP, CONS, EFF, RESERVE_KM = 66.0, 0.25, 0.907, 100.0
Q = timedelta(minutes=15)
START = datetime(2026, 11, 18, 17, 0, tzinfo=TZ)   # Wednesday evening
# the learned week of the field car: samples, km typical, km high, share of days driven, departure hour
WEEK = {0: (8, 78.5, 82, 1.0, 8.5), 1: (8, 41.5, 59, 1.0, 6.5), 2: (8, 50.5, 136, 1.0, 7.0), 3: (8, 41.5, 46, 1.0, 7.0),
        4: (8, 27, 80, 0.88, 7.0), 5: (8, 33.5, 68, 0.88, 13.0), 6: (8, 13, 51, 0.62, 14.0)}
AWAY_H = {0: 9, 1: 9, 2: 9, 3: 9, 4: 8, 5: 4, 6: 3}
CALENDAR = [{"departure": "2026-11-19T20:00:00+01:00", "km": 65.0, "range_km": 100.0},
            {"departure": "2026-11-21T20:00:00+01:00", "km": 52.8, "range_km": 100.0}]


def plan(wd: int) -> WeekdayPlan:
    s, kt, kh, ds, h = WEEK[wd]
    return WeekdayPlan(wd, s, kt, kh, ds, h, 0.9, h)


class Week:
    """Drives the coordinator like Home Assistant does and plays the car."""

    def __init__(self, soc: float, *, calendar=CALENDAR, waechter: bool = True, days_ahead: int = 3, cap: float = 85.0,
                 weekly_days=frozenset({2}), hold: datetime | None = None, hold_day: date | None = None,
                 unplugged_after: tuple[datetime, ...] = ()):
        self.soc, self.home, self.plugged, self.back_at = soc, True, True, None
        self.cap, self.unplugged_after = cap, unplugged_after
        p = co.Plugwhen.__new__(co.Plugwhen)
        p.efficiency_of = lambda v: EFF
        p._direct, p._evcc_data, p._fleet, p.share_usage, p.vehicles, p.evcc_state = {}, {}, {}, False, {}, None
        p._evcc_store = SimpleNamespace(async_delay_save=lambda *a, **k: None)
        p.entry = SimpleNamespace(options={co.O_WAECHTER: "guard"} if waechter else {})
        p._float = lambda eid: self.soc if eid == "sensor.soc" else None
        p._age_s = lambda eid, now: 60.0
        p._is_on = lambda eid: self.plugged if eid == "binary_sensor.plug" else self.charging
        p._track_plug = lambda v, now: None
        p._temp_at = lambda when, now: None
        p._load_inputs = lambda now: (None, None)
        p._availability = lambda now: (None, None)
        p.wallboxes = lambda v: []
        p.shared_wallboxes = lambda: set()
        v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: CAP, co.V_SOC: "sensor.soc", co.V_PLUGGED: "binary_sensor.plug",
                                       co.V_CHARGING: "binary_sensor.charging", co.V_DAYS_AHEAD: days_ahead, co.V_DAILY_CAP: cap,
                                       co.V_CHARGE_MAX: 11.0})
        v.model = SimpleNamespace(plan=plan, consumption_at=lambda t, f: (CONS, "curve"))
        v.reserve_km, v.learn_km, v.trips, v.mode = RESERVE_KM, True, calendar, "direct"
        v.weekly_full, v.weekly_days, v.weekly_target = True, weekly_days, 100.0
        v.weekly_hold, v.weekly_hold_day = hold, hold_day
        self.p, self.v, self.charging = p, v, False
        self.trips = self._departures(calendar)
        self.left: list[dict] = []        # every departure: when, km, state of charge, what the plan promised just before
        self.charged: list[tuple[datetime, float, str, float]] = []   # quarter hours charged: when, kWh, need source, soc reached
        self.tips: list[tuple[datetime, datetime, float]] = []         # heads-up: when, for which departure, kWh
        self.deadlines: list[tuple[datetime, datetime]] = []           # what the plan charged towards, every quarter hour
        self.problems: list[str] = []
        self.last: datetime | None = None

    @staticmethod
    def _departures(calendar) -> list[tuple[datetime, float]]:
        out, d = [], START.date()
        while d <= (START + timedelta(days=8)).date():
            s, kt, kh, ds, h = WEEK[d.weekday()]
            if ds >= 0.5:
                out.append((datetime(d.year, d.month, d.day, int(h), int(round((h % 1) * 60)), tzinfo=TZ), kt))
            d += timedelta(days=1)
        out += [(datetime.fromisoformat(t["departure"]), float(t["km"])) for t in calendar]
        return sorted(out)

    def run(self, days: int = 7) -> "Week":
        t, before = START, None
        while t < START + timedelta(days=days):
            if not self.home and self.back_at and t >= self.back_at:
                self.home, self.back_at = True, None
                self.plugged = self.last not in self.unplugged_after   # not plugged in until the next departure
            kwq = 0.0
            leaving = [km for d, km in self.trips if d == t]
            if self.home:   # Home Assistant sees the car before it leaves
                self.p._compute_plan(self.v, t)
                kwq = self._look(t) if self.plugged else 0.0
                if not leaving:   # at the departure itself the plan already counts for the next one
                    before = (self.v.need_must.target_soc if self.v.need_must else None)
            if leaving and self.home:
                self.left.append({"at": t, "km": leaving[0], "soc": self.soc, "must": before})
                self.last = t
                self.soc -= leaving[0] * CONS / CAP * 100.0
                self.home, self.plugged = False, False
                self.back_at = t + timedelta(hours=AWAY_H[t.weekday()] if t.hour < 12 else 3)
                kwq = 0.0
            if kwq:
                kwh = kwq * 0.25
                self.soc = min(100.0, self.soc + kwh * EFF / CAP * 100.0)
                self.charged.append((t, kwh, self.v.need.source, max(self.v.need_must.target_soc, self.soc)))
            t += Q
        return self

    def _look(self, t: datetime) -> float:
        v = self.v
        dep = v.departure
        if v.pre_evening:
            dep = datetime.fromisoformat(v.pre_evening["by"])
            if v.departure is not None and dep > v.departure:
                self.problems.append(f"{t:%a %H:%M}: charge before the first trip has its deadline {dep:%a %H:%M} after the "
                                     f"departure {v.departure:%a %H:%M}")
        if dep is not None:
            self.deadlines.append((t, dep))
        tip = tip_ahead(v.horizon, t)
        if tip is not None and tip.kind == "charge":
            self.tips.append((t, tip.departure, tip.kwh))
        self.charging = bool((v.charge_plan.get("quarters") or {}).get(t))
        return float((v.charge_plan.get("quarters") or {}).get(t) or 0.0)


class Checks:
    def check_week(self, w: Week, *, weekly_weeks: int = 1):
        reserve = RESERVE_KM * CONS / CAP * 100.0
        self.assertGreaterEqual(len(w.left), 7, "the car must have driven the week")
        for x in w.left:
            if x["must"] is not None:
                self.assertGreaterEqual(x["soc"], x["must"] - 1.0, f"{x['at']:%a %H:%M}: left with {x['soc']:.1f} %, "
                                                                     f"the plan promised {x['must']} %")
            after = x["soc"] - x["km"] * CONS / CAP * 100.0
            self.assertGreaterEqual(after, reserve - 1.0, f"{x['at']:%a %H:%M}: {after:.1f} % after the trip, below the reserve")
        self.assertEqual(w.problems, [])
        # the deadline never jumps back (a moving deadline moves the charge away)
        for (t1, d1), (t2, d2) in zip(w.deadlines, w.deadlines[1:]):
            self.assertFalse(d2 < d1 and d1 > t2, f"deadline back from {d1:%a %H:%M} to {d2:%a %H:%M} at {t2:%a %H:%M}")
        # above the everyday limit only for the weekly full charge
        full = [x for x in w.left if x["soc"] >= 99.0]
        self.assertLessEqual(len(full), weekly_weeks, f"full at {[f'{x['at']:%a %H:%M}' for x in full]}")
        # charged above the everyday limit only for the weekly full charge, a trip that needs it or the later trip of the day
        for t, kwh, source, reached in w.charged:
            if reached > w.cap + 1.0:
                self.assertNotEqual(source, "ahead", f"{t:%a %H:%M}: charged ahead to {reached:.1f} %")
        # a heads-up "charging needed" for a departure that was then reached without any charging was wrong
        for t, dep, kwh in w.tips:
            gone = [x for x in w.left if x["at"] == dep]
            if not gone or kwh < 1.0:
                continue
            got = sum(k for c, k, _, _ in w.charged if t <= c < dep)
            self.assertGreater(got, 0.5, f"{t:%a %H:%M}: said {kwh} kWh needed for {dep:%a %H:%M}, reached without charging")


class WeekTests(Checks, unittest.TestCase):
    def test_the_field_car_as_it_is_tonight(self):
        # the kept full charge of the old build: for Thursday 20:00, chosen on Wednesday
        w = Week(82.0, hold=datetime(2026, 11, 19, 20, 0, tzinfo=TZ), hold_day=date(2026, 11, 18)).run()
        self.check_week(w, weekly_weeks=2)

    def test_the_field_car_without_a_peak_guard(self):
        w = Week(82.0, waechter=False, hold=datetime(2026, 11, 19, 20, 0, tzinfo=TZ), hold_day=date(2026, 11, 18)).run()
        self.check_week(w, weekly_weeks=2)

    def test_a_fresh_start(self):
        self.check_week(Week(82.0).run(), weekly_weeks=2)

    def test_low_state_of_charge(self):
        self.check_week(Week(35.0).run(), weekly_weeks=2)

    def test_every_day_on_its_own(self):
        self.check_week(Week(60.0, days_ahead=1, cap=80.0).run(), weekly_weeks=2)

    def test_without_the_weekly_full_charge(self):
        self.check_week(Week(60.0, weekly_days=frozenset()).run(), weekly_weeks=0)

    def test_not_plugged_in_between_the_two_trips_on_thursday(self):
        # the wish behind the evening-before charge: Thursday morning and evening, not plugged in in between
        w = Week(55.0, weekly_days=frozenset(), unplugged_after=(datetime(2026, 11, 19, 7, 0, tzinfo=TZ),)).run()
        self.assertTrue(any(x["at"] == datetime(2026, 11, 19, 20, 0, tzinfo=TZ) for x in w.left))
        self.check_week(w, weekly_weeks=0)   # enough for the evening trip, charged before the morning one

    def test_the_week_charges_no_more_than_it_drives(self):
        # no double charging: over the week the grid gives what was driven (plus what is left in the battery), not more
        w = Week(60.0, weekly_days=frozenset()).run()
        driven = sum(x["km"] for x in w.left) * CONS
        charged = sum(k for _, k, _, _ in w.charged) * EFF
        end = w.soc
        self.assertAlmostEqual(charged, driven + (end - 60.0) / 100.0 * CAP, delta=0.5)
        self.assertLessEqual(end, w.cap + 1.0)


class WattpilotWeek(Week):
    """The same week with a next-trip wallbox in the mode direct and the mixed mode on (0.11.0, mischbetrieb.py): the coordinator's
    wallbox step runs every quarter hour after the plan, against a Wattpilot stand-in (mode select, departure time, energy). Sun
    only on the Saturdays in `sunny` (6 kW from 10:00 to 15:00), none on the other days. Eleven days: two weekends."""

    MODE, TIME, ENERGY = "select.wb_mode", "time.wb_trip", "number.wb_energy"
    CAPS = {"variant": "trip", "mode": MODE, "mode_grid": "Default", "mode_sun": "Eco", "mode_trip": "NextTrip",
            "trip_time": TIME, "trip_energy": ENERGY, "trip_energy_unit": "kWh"}

    def __init__(self, soc: float, sunny: set[date], **kw):
        super().__init__(soc, **kw)
        import asyncio

        from custom_components.plugwhen.pause import Pause

        self._run = asyncio.run
        self.states = {self.MODE: "Eco", self.TIME: "07:00:00", self.ENERGY: "0.0"}
        self.modes: list[tuple[datetime, str]] = []
        p, states = self.p, self.states
        sun = {}
        t = START.replace(hour=0, minute=0)
        while t < START + timedelta(days=13):
            if t.date() in sunny and 10 <= t.hour < 15:
                sun[t] = 6.0
            t += Q
        p._availability = lambda now: (sun, "solar")
        p.hass = SimpleNamespace(
            config=SimpleNamespace(language="de"), config_entries=SimpleNamespace(async_get_entry=lambda eid: None),
            states=SimpleNamespace(get=lambda e: SimpleNamespace(state=states[e], attributes={}) if e in states else None),
            services=SimpleNamespace(async_call=None))
        p.wallbox_control = lambda v: self.CAPS
        p._diag_action = lambda v, now, text: None
        p.pause, p.protokoll, p.evcc_connection = Pause(), None, lambda: None
        p._guard_view = lambda now: None

        async def set_entity(eid, value):
            if value is not None:
                states[eid] = str(value)
        p._set_entity = set_entity

    @staticmethod
    def _departures(calendar) -> list[tuple[datetime, float]]:
        out, d = [], START.date()
        while d <= (START + timedelta(days=12)).date():
            s, kt, kh, ds, h = WEEK[d.weekday()]
            if ds >= 0.5:
                out.append((datetime(d.year, d.month, d.day, int(h), int(round((h % 1) * 60)), tzinfo=TZ), kt))
            d += timedelta(days=1)
        out += [(datetime.fromisoformat(t["departure"]), float(t["km"])) for t in calendar]
        return sorted(out)

    def _look(self, t: datetime) -> float:
        kw = super()._look(t)
        self._run(self.p._direct_step(self.v, t))
        if not self.modes or self.modes[-1][1] != self.states[self.MODE]:
            self.modes.append((t, self.states[self.MODE]))
        return kw

    def day(self, d: date) -> list[str]:
        """The mode changes of a day, as HH:MM mode."""
        return [f"{t:%H:%M} {m}" for t, m in self.modes if t.date() == d]


class WattpilotWeekTests(Checks, unittest.TestCase):
    """E 6: one weekend with sun on Saturday, one without; the sequence of the modes per day."""

    SAT1, SAT2 = date(2026, 11, 21), date(2026, 11, 28)

    def test_two_weekends(self):
        w = WattpilotWeek(35.0, {self.SAT1}, weekly_days=frozenset({5})).run(days=11)
        self.check_week(w, weekly_weeks=2)
        sunny, cloudy = w.day(self.SAT1), w.day(self.SAT2)

        def mode_at(d: date, hh: int) -> str:
            t = datetime(d.year, d.month, d.day, hh, 0, tzinfo=TZ)
            return [m for x, m in w.modes if x <= t][-1]
        # 0.11.0 (G): Saturday ticked, the full charge is due by the first departure after it (Sunday 14:00), not by the trip on
        # Saturday 13:00 (before: full before that trip, from the grid on the cloudy Saturday). Saturday morning: Eco, the trip is
        # covered; the grid for the full charge in Default in the night to Sunday
        self.assertEqual(mode_at(self.SAT1, 11), "Eco", sunny)
        for sat in (self.SAT1, self.SAT2):
            left = {x["at"]: x["soc"] for x in w.left}
            self.assertLess(left[datetime(sat.year, sat.month, sat.day, 13, 0, tzinfo=TZ)], 99.0, sat)
            self.assertGreaterEqual(left[datetime(sat.year, sat.month, sat.day + 1, 14, 0, tzinfo=TZ)], 99.0, sat)
            self.assertTrue(any(x.endswith("Default") for x in w.day(sat) + w.day(sat + timedelta(days=1))), sat)
        self.assertTrue(any(x.endswith("NextTrip") for x in sunny + cloudy))
        for t, m in w.modes:
            self.assertIn(m, ("Eco", "Default", "NextTrip"), t)

VIE = ZoneInfo("Europe/Vienna")
# a car that drives Monday to Friday at 07:00 (40 km) and rarely on the weekend (learned: no weekend departure)
WORKWEEK = {wd: (8, 40.0, 60.0, 1.0 if wd < 5 else 0.25, 7.0) for wd in range(7)}


def workweek_plan(wd: int) -> WeekdayPlan:
    s, kt, kh, ds, h = WORKWEEK[wd]
    return WeekdayPlan(wd, s, kt, kh, ds, h, 0.9, h)


def utc_steps(a: datetime, b: datetime):
    """Every quarter hour from a to b in real time (the clock may change in between)."""
    t = a.astimezone(timezone.utc)
    while t < b.astimezone(timezone.utc):
        yield t.astimezone(a.tzinfo)
        t += Q


class Weekend:
    """F (KONZEPT_SONNENAUSBAU_E_H): a weekend from Friday 18:00 to Monday 08:00 with the coordinator's whole plan computation every
    quarter hour; the car charges what the plan says (sun or grid by the kind of the quarter hour) and drives the calendar trips.
    Optionally the wallbox step of the mode direct runs against a stand-in (variant trip with the mixed mode, mode, buttons)."""

    MODE, TIME, ENERGY, START_B, STOP_B = "select.wb_mode", "time.wb_trip", "number.wb_energy", "button.start", "button.stop"
    CAPS = {
        "trip": {"variant": "trip", "mode": MODE, "mode_grid": "Default", "mode_sun": "Eco", "mode_trip": "NextTrip",
                 "trip_time": TIME, "trip_energy": ENERGY, "trip_energy_unit": "kWh"},
        "mode": {"variant": "mode", "mode": MODE, "mode_grid": "Default", "mode_sun": "Eco"},
        "buttons": {"variant": "buttons", "start": START_B, "stop": STOP_B},
    }

    def __init__(self, friday: datetime, soc: float, sun: dict[datetime, float] | None, *, calendar=(), variant: str | None = None,
                 mode: str = "direct", days_ahead: int = 1, cap: float = 85.0, pause: tuple[datetime, datetime] | None = None,
                 waechter: bool = False, weekly_days: frozenset[int] | None = None, habit: bool = False,
                 eco_sun: bool = False):
        import asyncio

        from custom_components.plugwhen.pause import Pause

        self.start, self.end = friday, (friday + timedelta(days=3)).replace(hour=8, minute=0)
        self.soc, self.home, self.plugged, self.back_at, self.charging = soc, True, True, None, False
        self.variant, self.pause_span, self._run = variant, pause, asyncio.run
        self.states = {self.MODE: "Eco", self.TIME: "07:00:00", self.ENERGY: "0.0"}
        self.pressed: list[tuple[datetime, str]] = []
        self.modes: list[tuple[datetime, str]] = []
        self.charged: list[tuple[datetime, float, str]] = []   # when, kWh, sun or grid
        self.left: list[dict] = []
        self.plans: list[tuple[datetime, dict]] = []
        self.calendar = list(calendar)
        self.sun, self.eco_sun = sun, eco_sun   # eco_sun: the wallbox in Eco charges the sun by itself (also outside the plan)
        self.energy: list[tuple[datetime, float, float | None]] = []   # next-trip energy on the wallbox, the need
        self.mode_at: dict[datetime, str] = {}
        self.bonus_at: list[datetime] = []
        self.must_before: float | None = None
        p = co.Plugwhen.__new__(co.Plugwhen)
        p.efficiency_of = lambda v: EFF
        p._direct, p._evcc_data, p._fleet, p.share_usage, p.vehicles, p.evcc_state = {}, {}, {}, False, {}, None
        p._evcc_store = SimpleNamespace(async_delay_save=lambda *a, **k: None)
        # without a guard (no peak costs) today's plan charges as soon as plugged in: on Friday evening already
        p.entry = SimpleNamespace(options={co.O_WAECHTER: "guard"} if waechter else {})
        p._float = lambda eid: self.soc if eid == "sensor.soc" else None
        p._age_s = lambda eid, now: 60.0
        p._is_on = lambda eid: self.plugged if eid == "binary_sensor.plug" else self.charging
        p._track_plug = lambda v, now: None
        p._temp_at = lambda when, now: None
        p._load_inputs = lambda now: (None, None)
        p._availability = lambda now: (sun, "solar") if sun is not None else (None, None)
        p.wallboxes = lambda v: []
        p.shared_wallboxes = lambda: set()
        states = self.states
        p.hass = SimpleNamespace(
            config=SimpleNamespace(language="de"), config_entries=SimpleNamespace(async_get_entry=lambda eid: None),
            states=SimpleNamespace(get=lambda e: SimpleNamespace(state=states[e], attributes={}) if e in states else None),
            services=SimpleNamespace(async_call=None))
        p.wallbox_control = lambda v: self.CAPS.get(self.variant or "", {})
        p._diag_action = lambda v, now, text: None
        p.pause, p.protokoll, p.evcc_connection = Pause(), None, lambda: None
        p._guard_view = lambda now: None

        async def set_entity(eid, value):
            if value is None:
                self.pressed.append((self.now, eid))
            else:
                states[eid] = str(value)
        p._set_entity = set_entity
        v = co.Vehicle("sub", "Auto", {co.V_CAPACITY: CAP, co.V_SOC: "sensor.soc", co.V_PLUGGED: "binary_sensor.plug",
                                       co.V_CHARGING: "binary_sensor.charging", co.V_DAYS_AHEAD: days_ahead, co.V_DAILY_CAP: cap,
                                       co.V_CHARGE_MAX: 11.0})
        v.model = SimpleNamespace(plan=workweek_plan, consumption_at=lambda t, f: (CONS, "curve"))
        v.reserve_km, v.learn_km, v.trips, v.mode = RESERVE_KM, True, self.calendar, mode
        v.weekly_full = weekly_days is not None   # G: once a week full, target 100 %
        v.weekly_days, v.weekly_target = weekly_days or frozenset(), 100.0
        if habit:   # a learned plug-in habit: always plugged in at home (for the sun bonus)
            p._plug_share = lambda v, now: {(wd, h): 1.0 for wd in range(7) for h in range(24)}
        p.vehicles = {"sub": v}
        self.p, self.v, self.now = p, v, friday
        self.departures = sorted([datetime.fromisoformat(t["departure"]) for t in self.calendar]
                                 + [d.replace(hour=7, minute=0) for d in (friday + timedelta(days=3),)])

    def run(self) -> "Weekend":
        for t in utc_steps(self.start, self.end):
            self.now = t
            if not self.home and self.back_at and t >= self.back_at:
                self.home, self.plugged, self.back_at = True, True, None
            leaving = [d for d in self.departures if d == t]
            kw = 0.0
            if self.home:
                self.p._compute_plan(self.v, t)
                self.plans.append((t, self.v.charge_plan))
                cp = self.v.charge_plan
                kw = float((cp.get("quarters") or {}).get(t) or 0.0) if self.plugged else 0.0
                self.charging = kw > 0
                if self.variant:
                    hold = self.pause_span is not None and self.pause_span[0] <= t < self.pause_span[1]
                    self._run(self.p._direct_step(self.v, t, hold=hold))
                    if not self.modes or self.modes[-1][1] != self.states[self.MODE]:
                        self.modes.append((t, self.states[self.MODE]))
                    self.mode_at[t] = self.states[self.MODE]
                    # the mixed mode in the sun mode where the plan has no quarter hour: the sun bonus (G)
                    if (self.v.mix or {}).get("state") == "sun" and t not in (cp.get("quarters") or {}):
                        self.bonus_at.append(t)
                if not leaving:   # at the departure itself the plan already counts for the next one
                    self.must_before = self.v.need_must.target_soc if self.v.need_must else None
                if self.variant == "trip":
                    self.energy.append((t, float(self.states[self.ENERGY]), self.v.need.charge_kwh if self.v.need else None))
                if not kw and self.eco_sun and self.plugged and self.states[self.MODE] == "Eco":
                    kw = self.sun.get(t, 0.0) if self.sun and self.sun.get(t, 0.0) >= 1.4 else 0.0   # Eco takes the sun by itself
                    if kw:
                        self.charged.append((t, kw * 0.25, "eco"))
                        self.soc = min(100.0, self.soc + kw * 0.25 * EFF / CAP * 100.0)
                        kw = 0.0
                if kw:
                    self.charged.append((t, kw * 0.25, (cp.get("quarter_kinds") or {}).get(t, "grid")))
                    self.soc = min(100.0, self.soc + kw * 0.25 * EFF / CAP * 100.0)
            if leaving and self.home:
                km = next((float(c["km"]) for c in self.calendar if datetime.fromisoformat(c["departure"]) == t), 40.0)
                self.left.append({"at": t, "soc": self.soc, "must": self.must_before})
                self.soc -= km * CONS / CAP * 100.0
                self.home, self.plugged, self.charging, self.back_at = False, False, False, t + timedelta(hours=3)
        return self

    def grid(self, a: datetime, b: datetime) -> float:
        """kWh charged from the grid between a and b."""
        return sum(k for t, k, kind in self.charged if kind == "grid" and a <= t < b)

    def monday(self) -> dict:
        return next(x for x in self.left if x["at"].weekday() == 0)

    def day_modes(self, wd: int) -> list[str]:
        return [f"{t:%H:%M} {m}" for t, m in self.modes if t.weekday() == wd]


def dull(friday: datetime, sat: float = 3.0, sun_: float = 2.0) -> dict[datetime, float]:
    """`sat` and `sun_` kWh of sun at 2 kW from 11:00 on Saturday and Sunday (a dull weekend)."""
    out = {}
    for d, kwh in ((friday + timedelta(days=1), sat), (friday + timedelta(days=2), sun_)):
        t, left = d.replace(hour=11, minute=0), kwh
        while left > 1e-9:
            out[t] = min(2.0, left / 0.25)
            left -= out[t] * 0.25
            t += Q
    return out


def sunny(friday: datetime) -> dict[datetime, float]:
    """25 kWh on Saturday (5 kW from 10:00 to 15:00), 20 kWh on Sunday."""
    out = {}
    for d, kw in ((friday + timedelta(days=1), 5.0), (friday + timedelta(days=2), 4.0)):
        for t in utc_steps(d.replace(hour=10, minute=0), d.replace(hour=15, minute=0)):
            out[t] = kw
    return out


FRI = datetime(2027, 1, 15, 18, 0, tzinfo=VIE)
SAT0, MON0 = datetime(2027, 1, 16, 0, 0, tzinfo=VIE), datetime(2027, 1, 18, 0, 0, tzinfo=VIE)


class WeekendTests(unittest.TestCase):
    """F 6 (coordinator): four weekends (sunny, dull, a trip, no forecast) and both Sundays the clock changes."""

    def check_monday(self, w: Weekend):
        m = w.monday()
        self.assertEqual(m["at"].hour, 7)
        self.assertGreaterEqual(m["soc"], m["must"] - 1.0, f"Monday with {m['soc']:.1f} %, promised {m['must']} %")

    def test_sunny_weekend_no_grid(self):
        w = Weekend(FRI, 45.0, sunny(FRI)).run()
        self.check_monday(w)
        self.assertEqual(w.grid(FRI, w.end), 0.0, w.charged)
        self.assertTrue(any(t.weekday() == 5 for t, _, kind in w.charged if kind == "sun"))

    def test_dull_weekend_the_grid_on_monday_night(self):
        w = Weekend(FRI, 45.0, dull(FRI)).run()
        self.check_monday(w)
        self.assertEqual(w.grid(FRI, MON0), 0.0, [c for c in w.charged if c[2] == "grid"][:3])   # Friday to Sunday: sun only
        self.assertGreater(w.grid(MON0, MON0.replace(hour=7)), 1.0)
        dl = [cp.get("deadline") for t, cp in w.plans if t.weekday() == 5]
        self.assertTrue(dl and all(d and d["kind"] == "weekend" for d in dl), dl[:2])
        self.assertTrue(all(d["departure"].startswith("2027-01-18T07:00") for d in dl))

    def test_dull_weekend_with_a_peak_guard(self):
        w = Weekend(FRI, 45.0, dull(FRI), waechter=True).run()
        self.check_monday(w)
        self.assertEqual(w.grid(FRI, MON0), 0.0)

    def test_without_the_rule_the_grid_would_come_on_the_weekend(self):
        # the same weekend as today (the rule switched off in the planner): the grid comes before Monday - the test above proves something
        import custom_components.plugwhen.sonnenfrist as sf
        keep = sf.two_stage
        sf.two_stage = lambda first, *a, **k: (first, None, "off")
        try:
            w = Weekend(FRI, 45.0, dull(FRI)).run()
        finally:
            sf.two_stage = keep
        self.assertGreater(w.grid(FRI, MON0), 1.0)

    def test_a_trip_on_saturday_evening_poor_sun(self):
        trip = [{"departure": "2027-01-16T19:00:00+01:00", "km": 90.0, "range_km": 160.0}]
        w = Weekend(FRI, 35.0, dull(FRI, 1.0, 1.0), calendar=trip).run()
        self.check_monday(w)
        sat = next(x for x in w.left if x["at"].weekday() == 5)
        self.assertGreaterEqual(sat["soc"], sat["must"] - 1.0)                   # the trip first
        back = datetime(2027, 1, 16, 22, 0, tzinfo=VIE)
        self.assertEqual(w.grid(back, MON0), 0.0)                                # after the trip again only the sun until Monday night
        self.assertGreater(w.grid(MON0, MON0.replace(hour=7)), 1.0)

    def test_a_trip_on_sunday_noon_back_in_the_evening(self):
        trip = [{"departure": "2027-01-17T12:00:00+01:00", "km": 60.0, "range_km": 120.0}]
        w = Weekend(FRI, 50.0, dull(FRI), calendar=trip).run()
        self.check_monday(w)
        self.assertEqual(w.grid(datetime(2027, 1, 17, 15, 0, tzinfo=VIE), MON0), 0.0)

    def test_without_a_forecast_as_today(self):
        w = Weekend(FRI, 45.0, None).run()
        self.check_monday(w)
        self.assertTrue(all(not cp.get("deadline") for _, cp in w.plans))

    def test_the_change_of_the_clock_in_spring_and_autumn(self):
        for fri in (datetime(2027, 3, 26, 18, 0, tzinfo=VIE), datetime(2027, 10, 29, 18, 0, tzinfo=VIE)):
            w = Weekend(fri, 45.0, dull(fri)).run()
            mon0 = (fri + timedelta(days=3)).replace(hour=0)
            self.check_monday(w)
            self.assertEqual(w.grid(fri, mon0), 0.0, fri)
            self.assertGreater(w.grid(mon0, mon0.replace(hour=7)), 1.0, fri)
            gf = [cp["deadline"]["grid_from"] for t, cp in w.plans if cp.get("deadline") and t.weekday() == 5]
            self.assertTrue(gf, fri)
            # the latest grid start on Saturday is in the Monday night (it moves a little later with every sun quarter hour charged)
            self.assertTrue(all(datetime.fromisoformat(g).astimezone(VIE).date() == mon0.date() and
                                datetime.fromisoformat(g).astimezone(VIE).hour < 7 for g in gf), (fri, sorted(set(gf))))

    def test_charging_ahead_does_not_pull_the_grid_forward(self):
        # F 5: Friday, trips Monday to Wednesday and charging for three days: no grid before Monday night either
        w = Weekend(FRI, 30.0, dull(FRI), days_ahead=3, cap=100.0).run()
        self.check_monday(w)
        first = w.plans[0][1]
        # 0.11.0 (comfort sun first, field case 11./12.12.2026): until then the fill for three days (to 100 %, over 40 kWh) was
        # part of the plan to Monday and its grid came from Sunday evening. Now only Monday's need has Monday's deadline; the
        # comfort part for Tuesday and Wednesday takes the weekend sun and its grid comes late before the trip that needs it
        must_kwh = (w.left[0]["must"] - 30.0) / 100.0 * CAP / EFF
        self.assertLessEqual(first["needed_kwh"], must_kwh + 0.5)
        gf = datetime.fromisoformat(first["deadline"]["grid_from"])
        self.assertEqual(gf.date(), MON0.date())         # the grid only in the Monday night, not from Friday
        self.assertEqual(w.grid(FRI, gf), 0.0)


class WeekendWallboxTests(unittest.TestCase):
    """F 4 cases 9, 10, 12, 14 and the modes per day with the mixed mode (E)."""

    def test_trip_saturday_only_eco_and_no_default_before_monday(self):
        w = Weekend(FRI, 45.0, dull(FRI), variant="trip").run()
        sat, sun_, mon = w.day_modes(5), w.day_modes(6), w.day_modes(0)
        self.assertTrue(all(x.endswith("Eco") for x in sat), sat)                # Saturday: Eco only
        self.assertFalse(any(x.endswith("Default") for x in sat + sun_), sun_)  # no grid mode on the weekend
        self.assertTrue(any(x.endswith("NextTrip") for x in sun_), sun_)        # Sunday from 07:00: the base setting next trip
        self.assertTrue(any(x.endswith("Default") for x in mon), mon)           # the grid in the Monday night
        self.assertEqual(w.grid(FRI, MON0), 0.0)

    def test_mode_and_buttons_no_grid_switching_on_the_weekend(self):
        w = Weekend(FRI, 45.0, dull(FRI), variant="mode").run()
        self.assertFalse(any(m == "Default" for t, m in w.modes if t < MON0), w.modes)
        self.assertTrue(any(m == "Default" for t, m in w.modes if t >= MON0), w.modes)
        w = Weekend(FRI, 45.0, dull(FRI), variant="buttons").run()
        starts = [t for t, e in w.pressed if e == Weekend.START_B]
        self.assertTrue(starts and all(t >= MON0 for t in starts), starts)

    def test_a_pause_on_saturday_switches_nothing_the_plan_goes_on(self):
        pause = (datetime(2027, 1, 16, 8, 0, tzinfo=VIE), datetime(2027, 1, 16, 20, 0, tzinfo=VIE))
        w = Weekend(FRI, 45.0, dull(FRI), variant="trip", pause=pause).run()
        self.assertFalse(any(pause[0] < t < pause[1] for t, m in w.modes), w.modes)
        self.assertTrue(all(cp.get("deadline") for t, cp in w.plans if pause[0] <= t < pause[1]))
        WeekendTests.check_monday(self, w)

    def test_a_restart_on_sunday_gives_the_same_plan(self):
        w = Weekend(FRI, 45.0, dull(FRI)).run()
        t = datetime(2027, 1, 17, 14, 0, tzinfo=VIE)
        before = next(cp for x, cp in w.plans if x == t)
        fresh = Weekend(FRI, 45.0, dull(FRI))   # a new coordinator: nothing stored, the rule has no memory of its own
        fresh.soc = 45.0 + sum(k for x, k, _ in w.charged if x < t) * EFF / CAP * 100.0
        fresh.p._compute_plan(fresh.v, t)
        self.assertEqual(fresh.v.charge_plan.get("deadline"), before.get("deadline"))
        self.assertEqual(fresh.v.charge_plan["quarters"], before["quarters"])

    def test_evcc_writes_the_same_target_and_time(self):
        import custom_components.plugwhen.sonnenfrist as sf
        w = Weekend(FRI, 45.0, dull(FRI), mode="evcc")
        t = datetime(2027, 1, 16, 12, 0, tzinfo=VIE)
        w.p._compute_plan(w.v, t)
        self.assertTrue(w.v.charge_plan.get("deadline"))
        with_rule = w.p.evcc_plan_inputs(w.v, t)
        keep = sf.two_stage
        sf.two_stage = lambda first, *a, **k: (first, None, "off")
        try:
            w.p._compute_plan(w.v, t)
            without = w.p.evcc_plan_inputs(w.v, t)
        finally:
            sf.two_stage = keep
        self.assertEqual(with_rule, without)


SA_SO = frozenset({5, 6})
SUN12, SUN18 = datetime(2027, 1, 17, 12, 0, tzinfo=VIE), datetime(2027, 1, 17, 18, 0, tzinfo=VIE)


def weekend_sun(friday: datetime, sat_kw: float, sun_kw: float) -> dict[datetime, float]:
    """Sun from 10:00 to 15:00 at `sat_kw` on Saturday and `sun_kw` on Sunday (0 = none)."""
    out = {}
    for d, kw in ((friday + timedelta(days=1), sat_kw), (friday + timedelta(days=2), sun_kw)):
        if kw:
            for t in utc_steps(d.replace(hour=10, minute=0), d.replace(hour=15, minute=0)):
                out[t] = kw
    return out


class WeeklyWeekendTests(unittest.TestCase):
    """G 6 (coordinator): the weekly full charge (Sa and So, 100 %) due by Monday 07:00 - weekend sunny/dull, Saturday dull and Sunday
    sunny, Sunday dull and Saturday sunny (RELEASEPLAN line 126), with a trip in between."""

    WEATHER = {"sunny": (5.0, 4.0), "dull": (0.6, 0.4), "sat_dull_sun_sunny": (0.0, 5.0), "sun_dull_sat_sunny": (5.0, 0.0)}

    def check(self, w: Weekend, label: str):
        m = w.monday()
        self.assertGreaterEqual(m["soc"], 99.0, f"{label}: Monday with {m['soc']:.1f} %")
        self.assertEqual(w.grid(FRI, SUN12), 0.0, f"{label}: grid before Sunday noon")   # the grid as late as possible

    def test_four_kinds_of_weather(self):
        for label, (sa, so) in self.WEATHER.items():
            with self.subTest(label):
                w = Weekend(FRI, 40.0, weekend_sun(FRI, sa, so), weekly_days=SA_SO).run()
                self.check(w, label)
                dl = [cp.get("deadline") for t, cp in w.plans if t < MON0]
                self.assertEqual(dl[0]["kind"], "weekly_full", label)
                # until the car is full (then the week is done and the plan to Monday is a normal one, the weekend's deadline)
                self.assertTrue(all(d is None or d["kind"] in ("weekly_full", "weekend") for d in dl), label)

    def test_four_kinds_of_weather_with_a_trip_on_saturday(self):
        trip = [{"departure": "2027-01-16T12:00:00+01:00", "km": 35.0, "range_km": 135.0}]
        for label, (sa, so) in self.WEATHER.items():
            with self.subTest(label):
                w = Weekend(FRI, 40.0, weekend_sun(FRI, sa, so), calendar=trip, weekly_days=SA_SO).run()
                sat = next(x for x in w.left if x["at"].weekday() == 5)
                self.assertLess(sat["soc"], 90.0, f"{label}: full before the trip")      # the trip with its normal target
                self.assertGreaterEqual(sat["soc"], sat["must"] - 1.0, label)
                m = w.monday()
                self.assertGreaterEqual(m["soc"], 99.0, f"{label}: Monday with {m['soc']:.1f} %")
                back = datetime(2027, 1, 16, 15, 0, tzinfo=VIE)
                self.assertEqual(w.grid(back, SUN12), 0.0, label)

    def test_today_a_trip_on_saturday_forced_the_full_charge_before_it(self):
        # the gap G closes (RELEASEPLAN line 126): before 0.11.0 the trip on Saturday 12:00 was the first departure on the chosen day
        trip = [{"departure": "2027-01-16T12:00:00+01:00", "km": 35.0, "range_km": 135.0}]
        w = Weekend(FRI, 40.0, weekend_sun(FRI, 5.0, 4.0), calendar=trip, weekly_days=SA_SO)
        w.p._compute_plan(w.v, FRI)
        self.assertFalse(w.v.weekly_active)
        self.assertLess(w.v.need.target_soc, 100.0)
        self.assertEqual(w.v.weekly_deadline, MON0.replace(hour=7))

    def test_a_weekend_without_a_trip_as_before(self):
        # G 4 case 1: the same plan as the rule of 0.10.x (the chosen day, the first departure from it on), number for number
        new = Weekend(FRI, 40.0, dull(FRI), weekly_days=SA_SO).run()
        old = Weekend(FRI, 40.0, dull(FRI), weekly_days=SA_SO)
        old_weekly(old.p)
        old.run()
        self.assertEqual([(t, round(k, 3), kind) for t, k, kind in new.charged], [(t, round(k, 3), kind) for t, k, kind in old.charged])
        self.assertAlmostEqual(new.monday()["soc"], old.monday()["soc"], places=3)

    def test_the_week_is_booked_once(self):
        w = Weekend(FRI, 40.0, weekend_sun(FRI, 5.0, 4.0), weekly_days=SA_SO).run()
        self.assertIsNotNone(w.v.weekly_done)
        self.assertIn(w.v.weekly_done_day.weekday(), SA_SO)

    def test_the_change_of_the_clock(self):
        for fri in (datetime(2027, 3, 26, 18, 0, tzinfo=VIE), datetime(2027, 10, 29, 18, 0, tzinfo=VIE)):
            w = Weekend(fri, 40.0, dull(fri), weekly_days=SA_SO).run()
            m = w.monday()
            self.assertGreaterEqual(m["soc"], 99.0, fri)
            self.assertEqual(m["at"].hour, 7)
            self.assertEqual(w.grid(fri, (fri + timedelta(days=2)).replace(hour=12)), 0.0, fri)


class WeeklyBonusTests(unittest.TestCase):
    """G 3 step 4 with the mixed mode: the sun bonus keeps Eco in the sun on Sunday before a trip at 18:00 (the plan to the trip
    needs nothing) - only sun, it is not in the energy for next trip, and it may go above the limit for several days."""

    # 30 km plus the reserve (100 km) need about 49 %: from 38 % the trip needs about 8 kWh. Sunday: 2 kW from 10:00, 6 kW from 12:00
    # to 14:00, 2 kW to 15:00 - the plan takes the strong noon sun, the weak morning sun is the bonus
    TRIP = [{"departure": "2027-01-17T18:00:00+01:00", "km": 30.0, "range_km": 130.0}]

    @staticmethod
    def sunday(kw: float = 2.0, peak: float = 6.0) -> dict[datetime, float]:
        return {t: (peak if 12 <= t.hour < 14 else kw) for t in utc_steps(SUN12.replace(hour=10), SUN12.replace(hour=15))}

    def run_(self, habit: bool, sun: dict | None = None, soc: float = 38.0, cap: float = 85.0) -> Weekend:
        return Weekend(FRI, soc, sun if sun is not None else self.sunday(), calendar=self.TRIP, variant="trip", weekly_days=SA_SO,
                       habit=habit, eco_sun=True, cap=cap).run()

    def test_eco_in_the_morning_sun_before_the_trip(self):
        w = self.run_(habit=True)
        morning = [t for t in w.bonus_at if t < SUN12]
        self.assertGreaterEqual(len(morning), 6, w.day_modes(6))                 # the morning sun in Eco
        self.assertEqual(self.run_(habit=False).bonus_at, [])                    # without a learned habit: never
        # the energy for next trip is the need of the trip (it never grows with the bonus)
        most = 0.0
        for t, written, need in w.energy:
            if t >= SUN18:
                break   # after the trip the plan goes to Monday (the full charge): another energy
            most = max(most, need or 0.0)
            self.assertLessEqual(written, most + 0.5, t)
        self.assertLess(most, 12.0)

    def test_only_sun_and_above_the_limit_for_several_days(self):
        # decision 6 of 01.12.2026: the sun-only part may go above the limit for several days (here 60 %), up to the target
        # (once the trip is covered the mixed mode is off and the wallbox in Eco anyway; the bonus is for the time it is not)
        w = self.run_(habit=True, sun={t: 6.0 for t in utc_steps(SUN12.replace(hour=8), SUN12.replace(hour=16))}, soc=45.0, cap=60.0)
        self.assertEqual(w.grid(FRI, SUN18), 0.0)
        trip = next(x for x in w.left if x["at"] == SUN18)
        self.assertGreater(trip["soc"], 60.0)

    def test_weak_sun_no_bonus(self):
        w = self.run_(habit=True, sun=self.sunday(kw=0.7, peak=0.7))   # below the real sun of a quarter hour, under 4 kWh usable
        self.assertEqual(w.bonus_at, [])

    def test_mode_and_buttons_without_the_bonus(self):
        w = Weekend(FRI, 70.0, weekend_sun(FRI, 0.0, 6.0), calendar=self.TRIP, variant="mode", weekly_days=SA_SO, habit=True).run()
        self.assertFalse(any(m == "Default" for t, m in w.modes if t < SUN18))


def old_weekly(p) -> None:
    """The rule of 0.10.x (before G), as a reference: the chosen day counts for every plan whose departure is on it or later."""
    def applies(v, now, departure):
        if vl.held(now, v.weekly_hold):
            return vl.applies_held(now, departure, v.weekly_hold)
        return vl.applies(now, departure, v.weekly_day)

    def weekly_full(v, now, avail):
        if (not v.weekly_full or not vl.held(now, v.weekly_hold)
                or (v.weekly_hold_day is not None and v.weekly_hold_day.weekday() not in v.weekly_days)):
            v.weekly_hold = v.weekly_hold_day = None
        if v.weekly_hold is not None:
            v.weekly_day = v.weekly_hold_day
            v.weekly_active = vl.applies_held(now, v.departure, v.weekly_hold)
            if not v.weekly_active and v.departure is not None:
                v.weekly_hold = v.weekly_hold_day = None
        if v.weekly_hold is None:
            v.weekly_day = vl.choose_day(now.date(), v.weekly_days, avail, v.weekly_done, v.weekly_done_day) if v.weekly_full else None
            v.weekly_active = vl.applies(now, v.departure, v.weekly_day)
            if v.weekly_active and v.departure is not None:
                v.weekly_hold, v.weekly_hold_day = v.departure, v.weekly_day
        v.weekly_deadline = v.weekly_hold if v.weekly_active else None   # what the new code reads (the plan's deadline)
        if not v.weekly_active or v.need is None:
            return
        if vl.reached(v.soc, v.weekly_target):
            v.weekly_done, v.weekly_done_day = vl.week_key(v.weekly_day or now.date()), v.weekly_day or now.date()
            v.weekly_day, v.weekly_active = None, False
            v.weekly_hold = v.weekly_hold_day = None
            return
        if v.weekly_target > v.need.target_soc:
            from dataclasses import replace
            charge = max(0.0, (v.weekly_target - (v.soc or 0.0)) / 100.0 * CAP) / EFF
            full_kwh = v.weekly_target / 100.0 * CAP
            v.need = replace(v.need, target_soc=round(v.weekly_target, 1), charge_kwh=round(charge, 1), reachable=True,
                             km=round(full_kwh / max(0.05, v.consumption), 1), kwh=round(full_kwh, 1), source="weekly_full")

    p._weekly_applies, p._weekly_full = applies, weekly_full


if __name__ == "__main__":
    unittest.main(verbosity=2)
