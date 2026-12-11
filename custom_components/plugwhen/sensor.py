"""Sensors per vehicle: energy to charge, range needed, target state of charge, expected departure, weekly plan."""

from __future__ import annotations

import functools
from datetime import datetime
from typing import Any, Callable

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import PlugwhenEntry
from . import ui_bausteine as ui
from .charts import (chart_costs, chart_habit, chart_horizon, chart_learning, chart_plan, chart_plugs, chart_potential, chart_shadow,
                     chart_sun_plan, chart_sun_windows)
from .evcc_plan import evcc_plan, hhmm
from .heute import chart_checks, chart_next, chart_sun_share, today_view, typical_of
from .messages import ahead_text, evening_text
from .notice import covered_by_plan, tip_ahead
from .sources import data_sources
from .const import CHART_SCHEME_DEFAULT, O_CHART_SCHEME, LEARNING_STATES, PLAN_STATES, POTENTIAL_STATES, READINESS_STATES, WOULD_STATES
from .entity import PlugwhenEntity


def _typical(v) -> dict[int, tuple[float, float]] | None:
    """Per weekday (planned hour, typical hour) of the learned departures (0.11.0, only shown, heute.typical_of): the plan
    aims at the early departure, people read the typical one."""
    out = {}
    for p in v.model.week():
        planned = p.departure_early if p.departure_early is not None else p.departure_hour
        if planned is not None and p.departure_typical is not None:
            out[p.weekday] = (planned, p.departure_typical)
    return out or None


def _hhmm(hour: float | None) -> str | None:
    """A learned departure as HH:MM (0.11.0: to the minute)."""
    return None if hour is None else hhmm(hour)


def _im_farbschema(fn: Callable[[Any], dict[str, Any]]) -> Callable[[Any], dict[str, Any]]:
    """The graphics of the attributes are drawn in the scheme of the option "Colour scheme of the graphics" of the Plugwhen
    entry, only while drawing (afterwards the default is back). The charts are drawn anew with every state, so no cache keeps
    a graphic of another scheme."""
    @functools.wraps(fn)
    def drawn(self: Any) -> dict[str, Any]:
        options = getattr(getattr(self.plug, "entry", None), "options", None) or {}
        scheme = options.get(O_CHART_SCHEME) or CHART_SCHEME_DEFAULT   # an unknown name: the default (ui.farbschema_name)
        with ui.im_farbschema(scheme):
            return fn(self)
    return drawn


async def async_setup_entry(hass: HomeAssistant, entry: PlugwhenEntry, add: AddConfigEntryEntitiesCallback) -> None:
    plug = entry.runtime_data
    for sub_id, v in plug.vehicles.items():
        add([
            NeedChargeSensor(plug, v),
            NeedRangeSensor(plug, v),
            TargetSocSensor(plug, v),
            DepartureSensor(plug, v),
            ChargePlanSensor(plug, v),
            ReadinessSensor(plug, v),
            PotentialSensor(plug, v),
            WouldSwitchSensor(plug, v),
            LearningCheckSensor(plug, v),
            ChargingHabitSensor(plug, v),
            WeekPlanSensor(plug, v),
            SwitchReadySensor(plug, v),
            SunShareSensor(plug, v),
        ], config_subentry_id=sub_id)


class NeedChargeSensor(PlugwhenEntity, SensorEntity):
    """Energy still to take from the wallbox to be ready at the next departure."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:ev-plug-type2"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "need_charge")

    @property
    def native_value(self) -> float | None:
        n = self.vehicle.need
        return n.charge_kwh if n is not None and self.vehicle.soc is not None else None  # unknown state of charge: unknown

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        v, n = self.vehicle, self.vehicle.need
        return {
            "source": n.source if n else None,
            "reachable": n.reachable if n else None,
            "range_km": n.km if n else None,
            "energy_kwh": n.kwh if n else None,
            "target_soc": n.target_soc if n else None,
            "must_soc": v.need_must.target_soc if v.need_must else None,
            "ahead": v.ahead,
            "soc": v.soc,
            "soc_stale": v.soc_stale,
            "soc_age_h": round(v.soc_age_s / 3600.0, 2) if v.soc_age_s is not None else None,
            "plugged": v.plugged,
            "plugged_source": "entity" if v.cfg.get("plugged_entity") else ("evcc" if v.evcc_live else None),
            "evcc_vehicle": v.cfg.get("evcc_vehicle"),
            "evcc": self.plug.evcc_info or None,
            "sources": data_sources(v.cfg, v.evcc_live is not None, self.plug.evcc_info, executed=False),
            "reserve_km": v.reserve_km,
            "learn_km": v.learn_km,
            "weekly_full": v.weekly_full, "weekly_day": v.weekly_day.isoformat() if v.weekly_day else None,
            "weekly_active": v.weekly_active,
            # 0.11.0 (G): the departure the full charge is due by (after the last ticked day) and that last day
            "weekly_deadline": v.weekly_deadline.isoformat() if v.weekly_deadline else None,
            "weekly_last_day": v.weekly_last_day.isoformat() if v.weekly_last_day else None,
            # efficiency (share reaching the battery, at most 1), efficiency_learned, efficiency_kind, energy_per_pct_kwh,
            # energy_per_pct_rated_kwh, capacity_factor, capacity_effective_kwh, efficiency_note (0.10.3, calibrate.efficiency_view)
            **self.plug.efficiency_info(v, self.hass.config.language),
            "departure": v.departure.isoformat() if v.departure else None,
            "samples": v.plan.samples if v.plan else 0,
        }


class NeedRangeSensor(PlugwhenEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:map-marker-distance"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "need_range")

    @property
    def native_value(self) -> float | None:
        n = self.vehicle.need
        return n.km if n is not None else None


class TargetSocSensor(PlugwhenEntity, SensorEntity):
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:battery-charging-high"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "target_soc")

    @property
    def native_value(self) -> float | None:
        n = self.vehicle.need
        return n.target_soc if n is not None else None


class DepartureSensor(PlugwhenEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:car-clock"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "departure")

    @property
    def native_value(self) -> datetime | None:
        return self.vehicle.departure

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """0.11.0: the state is the time the plan is ready by (a learned departure: the early one); `typical` is when the car
        typically leaves (only shown, None when it is the same or the departure is not a learned one)."""
        v = self.vehicle
        usual = typical_of(v.departure, _typical(v)) if v.departure_source == "learned" else None
        return {"source": v.departure_source, "typical": usual.isoformat() if usual else None}


class ChargePlanSensor(PlugwhenEntity, SensorEntity):
    """The charging plan until the next departure. The attributes are the interface other integrations read
    (for example the quarter-hour peak guard): `windows`, `needed_kwh`, `planned_kwh`, `departure`, `target_soc`, `executed`."""

    _unrecorded_attributes = frozenset({"windows", "chart", "horizon", "horizon_chart", "sun_chart", "evcc_plan", "trips", "today",
                                        "fill_chart", "way_chart", "week_chart", "fill_alt", "way_alt", "week_alt", "next_chart", "next_alt",
                                        "throttle_lead_min", "p_eff_kw", "throttle_reason", "throttle_source", "sun_plan", "sun_plan_chart", "sun_plan_alt",
                                        "mix", "deadline", "current"})
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = PLAN_STATES
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "charge_plan")

    @property
    def native_value(self) -> str | None:
        p = self.vehicle.charge_plan
        return p["status"] if p else None

    @property
    @_im_farbschema
    def extra_state_attributes(self) -> dict[str, Any]:
        v, p = self.vehicle, self.vehicle.charge_plan or {}
        iso = lambda t: t.isoformat() if t else None  # noqa: E731
        return {
            "windows": [{"start": iso(w["start"]), "end": iso(w["end"]), "energy_kwh": w["energy_kwh"],
                         "available_kwh": w["available_kwh"], "peak_kw": w["peak_kw"]} for w in p.get("windows", [])],
            "needed_kwh": p.get("needed_kwh"), "planned_kwh": p.get("planned_kwh"),
            "available_kwh": p.get("available_kwh"), "grid_kwh": p.get("grid_kwh"), "shortfall_kwh": p.get("shortfall_kwh"),
            "departure": iso(v.departure), "departure_source": v.departure_source,
            "trip_calendar": v.cfg.get("trip_calendar"), "trips": v.trips, "trips_error": v.trips_error,
            # Plugwhen does not switch the wallbox (modes off and learn): readers must not take the plan as what the car will do.
            # Becomes True with a mode that executes the plan.
            "executed": False,
            "target_soc": v.need.target_soc if v.need else None,
            "ready_at": iso(p.get("ready_at")), "latest_start": iso(p.get("latest_start")),
            "load_forecast_used": v.load_used, "load_entity": self.plug._load_entity(), "availability_used": v.availability_used,
            "availability_source": v.availability_source,
            "solar_factor": self.plug.solar_factor(), "solar_check": self.plug.solar_check or None, "solar_deduct_kw": self.plug.solar_deduct_kw(),
            "solar_deduct_source": self.plug.solar_deduct_source(), **self.plug.solar_deduct_info(),
            "spread_floor_kw": p.get("spread_floor_kw"),
            "pref_kw": float(v.cfg.get("charge_kw_pref") or 4.0),
            # several cars: the wallbox this car is at, and the energy other cars planned before it (it plans around them)
            "wallbox": self.plug.wallbox_now(v),
            "other_cars_kwh": round(sum(v.others_kw.values()) * 0.25, 2) if v.others_kw else 0.0,
            # what Plugwhen would write into evcc (learn mode: nothing is written); None without an evcc car
            "evcc_plan": self._evcc_plan(),
            # the heads-up of the notification as text (today's sun window or tomorrow), also without a notify service
            "tip": self._tip(),
            "evening_before": v.pre_evening,
            # 0.10.3: where the car is - home, away, driving or None (not known) and from what (plug, presence, odometer);
            # only shown and used for the reminder "please plug in", never for the plan or the wallbox
            "car_location": self.plug.location(v),
            # a wallbox with a "next trip" mode gets the departure and the energy and decides itself when to charge
            "wallbox_decides": v.mode == "direct" and self.plug.wallbox_control(v).get("variant") == "trip",
            # such a wallbox plans its start with a power of its own: learned from its starts, only shown (None for other wallboxes)
            "wallbox_start": self._wallbox_start(),
            # ... and gets the departure earlier by this lead when the guard is expected to throttle (vorhalt.py, only shown)
            "throttle_lead_min": (v.throttle or {}).get("lead_min") or 0, "p_eff_kw": (v.throttle or {}).get("p_eff_kw"),
            "throttle_reason": (v.throttle or {}).get("reason"),
            # the reserve from the guard's own plan (plan) or estimated from its risk windows (estimate, older guard or old plan)
            "throttle_source": (v.throttle or {}).get("source"),
            # 0.11.0, mixed mode of a next-trip wallbox (mischbetrieb.py): sun, grid, net (next trip), base or off; only shown
            "mix": v.mix,
            # 0.11.0, charging current to the planned power (ladestrom.py): entity, written_a, orig_a, window_until, why; None
            # while Plugwhen holds no current (only shown)
            "current": v.amps,
            # 0.11.0, deadline (sonnenfrist.py): the departure the grid comes as late as possible for and its latest start;
            # None when no deadline rule applies to this plan (only shown)
            "deadline": p.get("deadline"),
            "horizon": v.horizon, "horizon_chart": chart_horizon(v.horizon, self.hass.config.language),
            "sun_chart": chart_sun_windows(v.horizon, dt_util.now(), self.hass.config.language),
            "chart": chart_plan(p, dt_util.now(), float(v.cfg.get("charge_kw_max") or 11.0), self.hass.config.language),
            # the dashboard views "today" and "week" (0.10.2): only shown, from the values above (heute.py)
            **self._today(), **self._next(), **self._sun_plan(),
        }

    def _next(self) -> dict[str, Any]:
        """The card 'Next departure' as a graphic (0.10.2, only shown, from the values of the need and the heads-up)."""
        v, now = self.vehicle, dt_util.now()
        try:
            n = v.need
            a = tip_ahead(v.horizon, now)
            tip = None
            if a is not None:
                tip = {"kind": a.kind, "day": a.day.isoformat(), "departure": a.departure, "kwh": a.kwh, "latest_start": a.latest_start,
                       "latest_start_pref": a.latest_start_pref, "sun_from": a.sun_from, "sun_to": a.sun_to}
            svg, alt = chart_next(
                now, soc=v.soc, plugged=v.plugged,
                target_soc=(v.need_must.target_soc if v.need_must else None) or (n.target_soc if n else None),
                km=n.km if n else None, departure=v.departure, reachable=n.reachable if n else None, ahead=v.ahead,
                tip=tip if not (tip and tip["kind"] == "charge" and (v.pre_evening or covered_by_plan(a, n.charge_kwh if n else None, n.source if n else None))) else None,
                pre_evening=v.pre_evening, pref_kw=float(v.cfg.get("charge_kw_pref") or 4.0), lang=self.hass.config.language,
                goal_soc=n.target_soc if n else None,   # what the plan charges to (several days at once: above the need)
                typical=_typical(v))
            return {"next_chart": svg or None, "next_alt": alt or None}
        except Exception:  # noqa: BLE001 - a display must never break the plan sensor
            return {}

    def _sun_plan(self) -> dict[str, Any]:
        """0.11.0: the sun charging plan of the next days as a graphic (sonnenplan.py); None without a forecast: the card hides."""
        plan = self.vehicle.sun_plan
        try:
            svg, alt = chart_sun_plan(plan, self.hass.config.language)
        except Exception:  # noqa: BLE001 - a display must never break the plan sensor
            svg, alt = None, ""
        return {"sun_plan": plan if svg else None, "sun_plan_chart": svg, "sun_plan_alt": alt or None}

    def _today(self) -> dict[str, Any]:
        v = self.vehicle
        try:
            return today_view(
                dt_util.now(), soc=v.soc, capacity_kwh=float(v.cfg.get("capacity_kwh") or 60.0), consumption=float(v.consumption or 0.0),
                efficiency=self.plug.efficiency_of(v), efficiency_learned=self.plug.efficiency_kind_of(v) != "default", plan=v.charge_plan,
                departure=(dt_util.parse_datetime(v.pre_evening["by"]) if v.pre_evening else None) or v.departure,
                target_soc=v.need.target_soc if v.need else None, horizon=v.horizon, plugged=v.plugged,
                notice_kind=v.notice.kind if v.notice else None, pre_evening=v.pre_evening,
                daily_cap=float(v.cfg.get("daily_cap_soc") or 80.0) if int(v.cfg.get("days_ahead") or 3) > 1 else None,
                lang=self.hass.config.language,
                where=self.plug.location(v).get("state"),   # 0.10.3: "on the road" instead of "plug in" (shown only)
                typical=_typical(v))   # 0.11.0: learned departures shown at their typical time (the plan stays early)
        except Exception:  # noqa: BLE001 - a display must never break the plan sensor
            return {}


    def _tip(self) -> str | None:
        """Same text as the heads-up notification (without the title), None when there is nothing to say."""
        v, now = self.vehicle, dt_util.now()
        try:
            a = tip_ahead(v.horizon, now)
            if a is None:
                return None
            if a.kind == "charge" and v.pre_evening:   # charged in the standing time before: nothing to do tomorrow
                return evening_text(self.hass.config.language, v.pre_evening, v.name)
            if covered_by_plan(a, v.need.charge_kwh if v.need else None, v.need.source if v.need else None):
                return None   # the plan charges it already (several days at once, weekly full): no "tomorrow charging is needed"
            return ahead_text(self.hass.config.language, a, v.name, float(v.cfg.get("charge_kw_pref") or 4.0), today=now.date())[1]
        except Exception:  # noqa: BLE001 - a tip must never break the plan sensor
            return None

    def _wallbox_start(self) -> dict[str, Any] | None:
        try:
            return self.plug.wallbox_start(self.vehicle)
        except Exception:  # noqa: BLE001 - a display must never break the plan sensor
            return None

    def _evcc_plan(self) -> dict[str, Any] | None:
        """What Plugwhen would write into evcc: the plan for the first needed departure and the repeating plans (None without evcc car)."""
        v = self.vehicle
        if not v.cfg.get("evcc_vehicle"):
            return None
        now = dt_util.now()
        out = self.plug.evcc_plan_for(v, now)
        if out is not None:
            out["last_write"] = v.evcc_write
        return out


class ReadinessSensor(PlugwhenEntity, SensorEntity):
    """Will the car be ready at the next departure? `ready`, or what to do: `plug_in`, `low`, `too_late`, `not_reachable`."""

    _unrecorded_attributes = frozenset({"plug_chart"})
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = READINESS_STATES
    _attr_icon = "mdi:car-electric"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "readiness")

    @property
    def native_value(self) -> str:
        if self.vehicle.soc is None:
            return "unknown"
        n = self.vehicle.notice
        return n.kind if n is not None else "ready"

    @property
    @_im_farbschema
    def extra_state_attributes(self) -> dict[str, Any]:
        n = self.vehicle.notice
        v = self.vehicle
        out = {"shortfall_kwh": n.shortfall_kwh if n else 0.0, "max_possible_kwh": n.max_possible_kwh if n else None,
               "soc_stale": v.soc_stale}
        if v.cfg.get("plugged_entity") or v.cfg.get("evcc_vehicle"):   # how the car was actually plugged in over the last four weeks
            out["plugging"] = v.plug_log.summary(dt_util.now())
            out["plug_chart"] = chart_plugs(v.plug_log.intervals(), dt_util.now(), self.hass.config.language)
        return out


class PotentialSensor(PlugwhenEntity, SensorEntity):
    """What spreading the charging would bring in this household, from its own history (an estimate, see potential.py).
    State: worth_it, setting_enough (the wallbox's own "ready by" with a low current is about as good), little,
    too_little_data, no_data (an entity is missing)."""

    _unrecorded_attributes = frozenset({"strategies", "chart"})
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = POTENTIAL_STATES
    _attr_icon = "mdi:chart-bell-curve-cumulative"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "potential")

    @property
    def native_value(self) -> str | None:
        p = self.vehicle.potential
        if not p:
            return None
        return p.get("verdict") if p.get("status") == "ok" else p.get("status")

    @property
    @_im_farbschema
    def extra_state_attributes(self) -> dict[str, Any]:
        p = self.vehicle.potential or {}
        keys = ("saving_spread_per_year", "saving_spread_vs_guard_per_year", "peak_as_is_kw", "peak_spread_kw", "days", "sessions",
                "session_kwh_median", "window_h_median", "sessions_with_plug_times", "model_error_kw", "computed_at", "history_days", "sources", "missing", "error",
                "strategies")
        out = {k: p.get(k) for k in keys if k in p}
        cur = {"EUR": "€", "USD": "$", "GBP": "£"}.get(self.hass.config.currency or "EUR", self.hass.config.currency or "€")
        out["chart"] = chart_potential(p, self.hass.config.language, cur)
        return out


class WeekPlanSensor(PlugwhenEntity, SensorEntity):
    """The learned week. State = days the plan is based on; attribute `week` has one entry per weekday (0 = Monday)."""

    _unrecorded_attributes = frozenset({"week"})
    _attr_icon = "mdi:calendar-week"
    _attr_native_unit_of_measurement = "d"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "week_plan")

    @property
    def native_value(self) -> int:
        return self.vehicle.model.total_days

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        v = self.vehicle
        return {
            "week": [
                {"day": p.weekday, "samples": p.samples, "km_typical": p.km_typical, "km_high": p.km_high,
                 "drive_share": p.drive_share, "departure_hour": None if p.departure_hour is None else round(p.departure_hour, 2),
                 "departure": _hhmm(p.departure_typical if p.departure_typical is not None else p.departure_hour),
                 "departure_median": _hhmm(p.departure_hour), "departure_early": _hhmm(p.departure_early),
                 "departure_preclim": _hhmm(p.departure_preclim), "home_charge_share": p.home_charge_share}
                for p in v.model.week()
            ],
            "history_days": v.history_days,
            "trip_days_skipped": v.trip_days_skipped,
            "history_read": v.history_at.isoformat() if v.history_at else None,
            "history_error": v.history_error,
            "consumption_kwh_per_km": round(v.consumption, 3),
            "consumption_learned": v.model.consumption_known,
            "consumption_source": v.consumption_source,
            "consumption_days_with_temp": len(v.model.consumption_temp),
            "departure_temp_c": v.departure_temp_c,
            "fleet": self.plug.fleet_info(v),
        }


class WouldSwitchSensor(PlugwhenEntity, SensorEntity):
    """Learn mode: what Plugwhen WOULD do right now (charge, pause, none = no decision, off = mode off). Nothing is switched.
    The attributes give the reason, when it is expected to change, the journal of the last decisions and how they compare with
    what the wallbox really did over the last days."""

    _unrecorded_attributes = frozenset({"journal", "chart"})
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = WOULD_STATES
    _attr_icon = "mdi:eye-outline"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "would_switch")

    @property
    def native_value(self) -> str:
        d = self.vehicle.decision
        return "off" if self.vehicle.mode not in ("learn", "evcc") or d is None else d.action

    @property
    @_im_farbschema
    def extra_state_attributes(self) -> dict[str, Any]:
        v = self.vehicle
        d = v.decision
        iso = lambda t: t.isoformat() if t else None  # noqa: E731
        if v.mode not in ("learn", "evcc") or d is None:
            return {"mode": v.mode}
        return {
            "mode": v.mode, "reason": d.reason, "planned_kw": d.kw, "until": iso(d.until),
            "summary": v.shadow.summary(dt_util.now()), "journal": v.shadow.journal[-12:][::-1],
            "chart": chart_shadow(v.shadow.days, dt_util.now().date(), self.hass.config.language),
        }


class LearningCheckSensor(PlugwhenEntity, SensorEntity):
    """Does the learning bring anything for this car? Walks through its history day by day (the model only knows the days before
    each day) and compares the range with the fixed reserve alone against the reserve lifted by what was learned, and how often
    the departure hour was guessed right. State: learning_helps, reserve_enough, little, too_little_data."""

    _unrecorded_attributes = frozenset({"chart", "departure_by_weekday"})
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = LEARNING_STATES
    _attr_icon = "mdi:school-outline"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "learning_check")

    @property
    def native_value(self) -> str:
        return self.plug.insight(self.vehicle)["verdict"]

    @property
    @_im_farbschema
    def extra_state_attributes(self) -> dict[str, Any]:
        r = self.plug.insight(self.vehicle)
        keys = ("days", "reserve_km", "coverage_reserve_pct", "coverage_learned_pct", "gain_points", "departure_right_pct",
                "departure_days", "departure_by_weekday", "ready_median_pct", "ready_early_pct", "departure_gain_points")
        return {**{k: r[k] for k in keys}, "chart": chart_learning(r, self.hass.config.language)}


class ChargingHabitSensor(PlugwhenEntity, SensorEntity):
    """When the car is charged: the share of the energy charged at night (20 to 7 h) over the last 90 days. The attributes give the
    day and the weekend share and, per weekday, the energy during the day, at night and in between, and a chart. It works without
    a solar plant: it only needs the energy counter of the wallbox. It does not judge (with a night tariff, night charging is fine)."""

    _unrecorded_attributes = frozenset({"chart", "by_weekday"})
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:chart-bar-stacked"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "habit")

    @property
    def native_value(self) -> int | None:
        h = self.vehicle.habit
        return h.get("night_share_pct") if h and h.get("status") == "ok" else None

    @property
    @_im_farbschema
    def extra_state_attributes(self) -> dict[str, Any]:
        h = self.vehicle.habit or {"status": "no_data"}
        keys = ("status", "days", "total_kwh", "day_share_pct", "night_share_pct", "weekend_share_pct", "weekdays_night_share_pct")
        return {**{k: h.get(k) for k in keys}, "by_weekday": h.get("weekday"), "chart": chart_habit(h, self.hass.config.language)}


class SunShareSensor(PlugwhenEntity, SensorEntity):
    """Sun share of charging: the share of the last measured charge that came from the house's own surplus (charging power minus
    grid power, at most the PV power). Attributes: `status` (ok, no_measurement, no_data), `last`, `week`, `month` (7 and 30 days),
    the latest sun windows (forecast against measured surplus) and how many days the local log covers; 0.11.0 `charge_curve`, the
    mean charging power per state-of-charge band from 80 % (ladekurve.py). From the local log only; nothing of it is sent."""

    _unrecorded_attributes = frozenset({"last", "week", "month", "windows", "chart", "chart_alt", "costs", "cost_chart",
                                        "cost_chart_alt", "charge_curve"})
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:solar-power-variant"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "sun_share")

    def _data(self) -> dict[str, Any]:
        try:
            return self.plug.sun_share(self.vehicle)
        except Exception:  # noqa: BLE001 - a missing sensor or an old store: no value, no error
            return {"status": "no_data"}

    @property
    def native_value(self) -> int | None:
        last = self._data().get("last")
        return last.get("sun_pct") if isinstance(last, dict) else None

    @property
    @_im_farbschema
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self._data()
        out = {k: d.get(k) for k in ("status", "can_measure", "charges", "last", "week", "month", "windows", "log_days", "costs",
                                     "charge_curve")}   # 0.11.0: mean power per state-of-charge band (ladekurve.py)
        try:   # L10: the costs in € as bars per week (only with an energy price)
            cur = {"EUR": "€", "USD": "$", "GBP": "£"}.get(self.hass.config.currency or "EUR", self.hass.config.currency or "€")
            out["cost_chart"], out["cost_chart_alt"] = chart_costs(d.get("costs"), self.hass.config.language, cur)   # review N5
        except Exception:  # noqa: BLE001 - a display must never break the sensor
            pass
        try:   # the same numbers as bars (0.10.2, only shown)
            out["chart"], out["chart_alt"] = chart_sun_share(d, self.hass.config.language)
        except Exception:  # noqa: BLE001 - a display must never break the sensor
            pass
        return out


class SwitchReadySensor(PlugwhenEntity, SensorEntity):
    """Ready to switch? `ready` once the learn mode has shown that the decisions match reality (then the mode 'direct' can be
    offered), else `learning`. Attributes: the checklist and a rough date. For a next-trip wallbox (trip, 0.10.2) the checklist has
    `departures` and `departure_target` (target reached at departure) instead of `compare_days` and `agree`."""

    _unrecorded_attributes = frozenset({"chart", "chart_alt"})
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["learning", "ready"]
    _attr_icon = "mdi:clipboard-check-outline"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "switch_ready")

    @property
    def native_value(self) -> str:
        return "ready" if self.plug.switch_ready(self.vehicle, dt_util.now())["ready"] else "learning"

    @property
    @_im_farbschema
    def extra_state_attributes(self) -> dict[str, Any]:
        r = self.plug.switch_ready(self.vehicle, dt_util.now())
        caps = self.plug.wallbox_control(self.vehicle)
        return {"checks": r["checks"], "estimate": r["estimate"], "wallbox_control": caps.get("variant"),
                "wallbox_entities": {k: v for k, v in caps.items() if k != "variant"}, "direct_last": self.vehicle.direct_last,
                # 0.11.0: the switch "charging current to plan" (ladestrom.py), for the line "charging current" of the card
                "current_plan": bool(getattr(self.vehicle, "current_plan", False)),
                "safety_check": self.vehicle.safety,
                "boost": self.vehicle.boost.isoformat() if self.vehicle.boost else None,   # 0.11.0: "Charge now" by the button
                **self._chart(r["checks"])}

    def _chart(self, checks) -> dict[str, Any]:
        try:   # the checklist as progress bars (0.10.2, only shown)
            svg, alt = chart_checks(checks, self.hass.config.language)
            return {"chart": svg or None, "chart_alt": alt or None}
        except Exception:  # noqa: BLE001 - a display must never break the sensor
            return {}
