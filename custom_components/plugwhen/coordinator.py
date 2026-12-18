"""Connects the learning, the need, the plan and the warning with Home Assistant."""

from __future__ import annotations

import math
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import partial
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_CHARGE_MAX, DEFAULT_CHARGE_MIN, DEFAULT_MODE, LEARNING_MODES, DEFAULT_CONSUMPTION_100, DEFAULT_NOTIFY_HOUR, DEFAULT_RESERVE_KM, DEFAULT_SOC_MAX_AGE_H, DOMAIN,
    HISTORY_DAYS, HISTORY_INTERVAL, O_AVAIL, O_GRID_ENERGY, O_LOAD, O_PRICE_HIGH, O_PRICE_LOW, O_PRICE_THRESHOLD, O_ENERGY_PRICE, O_FEED_IN,
    O_DIRECT_EARLY, O_EVCC_PASSWORD, O_EVCC_URL, O_ROUTE_WAZE, V_CALENDAR, V_EVCC_VEHICLE, V_STOCK, O_SOLAR, O_SOLAR_DEDUCT, DEFAULT_SOLAR_DEDUCT, SOLAR_REFRESH, O_WAECHTER, POTENTIAL_DAYS, POTENTIAL_FIXED_KW, POTENTIAL_INTERVAL, POTENTIAL_QUARTER_ADD_KW, SUBENTRY_VEHICLE, UPDATE_INTERVAL, V_CAPACITY, V_CHARGE_MAX,
    V_CHARGE_MIN, V_CHARGING, V_CONSUMPTION, V_DEPARTURE, V_NAME, V_NOTIFY, V_NOTIFY_HOUR, V_ODOMETER, V_PLUGGED, V_PRESENCE,
    V_RESERVE, V_SOC, V_SOC_MAX_AGE, V_WALLBOX_ENERGY, V_WALLBOX_MORE, V_WALLBOX_SWITCH, V_WALLBOX_CURRENT, V_CHARGE_PREF, DEFAULT_CHARGE_PREF, CALIBRATE_INTERVAL,
    O_OUTDOOR_TEMP, O_WEATHER, WEATHER_REFRESH, O_GRID_POWER, O_PV_POWER,
    V_PRECLIM_ENTITY, V_PRECLIM_SERVICE, V_PRECLIM_STOP_ENTITY, V_PRECLIM_STOP_SERVICE, V_PRECLIM_LEAD, V_PRECLIM_MODE,
    V_PRECLIM_THRESHOLD, V_PRECLIM_LEARNED,
)
from dataclasses import replace

from . import applied, direct_stats, fehlerbericht as fb, flotte, kosten, nachrichten
from . import ladeprotokoll as lp
from . import rueckmeldung as rm

from .evcc import without_secrets, EvccClient, EvccError, connection as evcc_connection, live_vehicle, loadpoint_index, note_loadpoint_mode
from .evcc_plan import decide_write, evcc_plan
from .readiness import departure_target, switch_readiness
from .direct import (detect as detect_wallbox, manual_caps, next_action, quarter_kind, soc_gap_hold, trip_energy_write_ok, trip_energy_written,
                     trip_settings)
from .trips import (GEO_MISS, address_variants, coordinates, event_days, geo_cached, km_missing, parse_geocode, range_for_trip, trip_km, trips_from_events,
                    waze_region)
from .freshness import soc_is_stale
from .calibrate import (QuarterAddModel, SolarAccuracy, base_load_from_hourly, charge_sessions, day_load_from_windows,
                        effective_efficiency, efficiency_view, learn_efficiency, quarter_add_samples, smooth_efficiency,
                        solar_deduct)
from .habit import charging_habit
from .history import records_from_hourly, to_km, to_kwh
from .insight import learning_check
from .links import pick
from .inputs import availability_from_attributes, departure_from_state, load_from_hours, merge_available, surplus_from_solar
from .plugs import BACKFILL_DAYS, PlugLog, Pulls, backfill_pulls
from .learning import MobilityModel, WeekdayPlan
from .horizon import SAME_TRIP_WINDOW, Trip, horizon_plan, with_calendar
from .messages import ahead_digest, ahead_text, done_text, interrupted_text, message_kind, notice_text, pause_text, tidy_messages, trip_route_text
from .need import MIN_SAMPLES, MODE_FLOOR, MODE_PLUS, Need, compute_need
from .const import DEFAULT_RESERVE_MODE, RESERVE_AT, V_DAILY_CAP, V_DAYS_AHEAD, V_RESERVE_MODE
from . import voraus, vorabend
from .startwerte import charge_efficiency
from .notice import (Notice, ahead_key, check_ahead, check_ahead_all, check_ready, covered_by_plan, presence_holds, reserve_only, worth_sending, check_trip_routes, dedupe_key, remember_sent, reminder_key, should_check,
                     trip_route_key)
from .plan import make_plan
from .pause import Pause, departure_at_risk, follow
from .vorhalt import throttle_lead
from . import vollladen as vl
from . import vorklima as vk
from . import mischbetrieb as mb
from . import ladestrom as la
from . import sonnenklasse as sk
from . import dienst as dn
from . import sicherheit
from . import sonnenplan
from . import sonnenfrist as sf
from . import unterwegs as uw
from .shadow import Decision, ShadowLog, decide
from .potential import Prices, calculate as calculate_potential, clean_grid
from .wallboxes import active_wallbox, car_hourly, cumulative, plan_order, shared, soc_rise_hours, taken_by_others, wallbox_ids

_LOGGER = logging.getLogger(__name__)
_BAD = (None, "", STATE_UNKNOWN, STATE_UNAVAILABLE)


def at_hour(day, hour: float, tz) -> datetime:
    """The departure of `day` at the decimal hour `hour` (7.8 = 07:48), to the full minute."""
    m = int(round(float(hour) * 60.0))
    return datetime.combine(day, time(min(23, m // 60), m % 60 if m < 24 * 60 else 59), tzinfo=tz)
OWN_GRACE_S = 120   # a value Plugwhen set on the wallbox may take this long to show up before it is sent again
DEPARTURE_SOC_MAX_AGE_S = 2 * 3600   # the state of charge at a departure (day log, "target reached") at most this old


def _to_celsius(value: Any, unit: str | None) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return round((x - 32.0) / 1.8, 2) if (unit or "").strip().upper() in ("°F", "F", "DEGF") else x
LOOKAHEAD_DAYS = 7
HORIZON_DAYS = 14             # days looked at for the look-ahead (as far as possible: with normal behaviour, when is charging needed?)
HORIZON_TRIPS = 10            # departures in the look-ahead
SOLAR_CHECK_DAYS = 7                    # past days the solar check looks at
TRIPS_REFRESH = timedelta(minutes=15)   # the calendar is read this often
MIN_DRIVE_SHARE = 0.5        # a weekday counts as a day of departure if the car is used on at least half of its days
SHARED_COMPACT = 0.75        # at a shared wallbox a plan charges with at least this share of the wallbox power
SENT_KEEP = 8                # warnings remembered per vehicle (so that a restart does not repeat them)
DONE_KEEP = 8                # "charge done" messages remembered per vehicle (start times, kept apart from the warnings)
BOOST_MAX = timedelta(hours=12)   # "charge now" by the button ends at the latest after this long (it never stays on by mistake)
BOOST_MARGIN = 1.0   # the button charges to its target, this many percent below counts as reached (cars often stop at 99 %); the
                     # safety check's wider sicherheit.DONE_MARGIN (3 %, the noise of the plan, 16.12.2026) is not for the button
PARTNER_DOMAIN = "viertelstunden_waechter"   # the quarter-hour peak guard: its pause and Plugwhen's belong together
MESSAGES_KEEP = 10           # messages kept per vehicle for the dashboard (a message swiped away on the phone stays readable)


@dataclass
class Vehicle:
    sub_id: str
    name: str
    cfg: dict[str, Any]
    reserve_km: float = DEFAULT_RESERVE_KM
    learn_km: bool = True
    long_days: bool = True                   # plan with the longest usual day (high km) or with the usual one (switch, 0.11.0)
    notice_enabled: bool = True
    model: MobilityModel = field(default_factory=MobilityModel)
    plan: WeekdayPlan | None = None
    need: Need | None = None
    charge_plan: dict[str, Any] | None = None
    notice: Notice | None = None
    consumption: float = DEFAULT_CONSUMPTION_100 / 100.0   # kWh per km used for the need
    consumption_source: str = "config"                     # learned, config, curve, rule, rule_config (learning.consumption_at)
    departure_temp_c: float | None = None                  # outdoor temperature expected at the departure (None = not known)
    departure: datetime | None = None
    departure_source: str | None = None                    # "entity" or "learned"
    soc: float | None = None
    soc_age_s: float | None = None   # seconds since the state of charge was written
    soc_stale: bool = False          # too old: counts as unknown
    plugged: bool | None = None
    charging: bool = False
    history_days: int = 0
    learned_once: bool = False                # field 14.12.2026: the statistics were read once since the start (or failed)
    trip_days_skipped: int = 0   # days of the trip calendar left out of the learning (special trips)
    history_at: datetime | None = None
    history_error: str | None = None
    availability_used: bool = False
    load_used: bool = False
    potential: dict[str, Any] | None = None
    potential_at: datetime | None = None
    plug_log: PlugLog = field(default_factory=PlugLog)
    availability_source: str | None = None   # "entity", "solar", "entity+solar" or None
    plug_seeding: bool = False               # the recorder history is being read: do not write meanwhile
    pulls: Pulls = field(default_factory=Pulls)   # 0.11.0: the minute the plug was pulled, per day (the departure to the minute)
    pull_prev: bool | None = None            # evcc without a plug sensor: plugged in at the last run (a pull only from True to False)
    records: list = field(default_factory=list)   # daily records of the history (for the check of the learning)
    insight_cache: tuple | None = None       # ((reserve, number of records, loaded at), result)
    efficiency: float | None = None          # learned share of the wallbox energy that reaches the battery (None = default)
    # 0.10.3: what `efficiency` is: "learned" (charging efficiency, as before) or "learned_capacity" (the effective-capacity
    # factor, above 1: wallbox energy per point = capacity / factor / 100; smoothed, kept in the calibration store)
    efficiency_kind: str | None = None
    habit: dict | None = None                # when the car is charged (per weekday: day, night, in between)
    horizon: dict | None = None              # look-ahead over the next departures (deficits, pre-charging with the sun)
    sun_plan: dict | None = None             # 0.11.0: sun charging plan of the next days (sonnenplan.py), only shown
    mode: str = DEFAULT_MODE                 # "off" or "learn" (nothing is switched in either)
    decision: Decision | None = None         # what would be switched now (learn mode)
    shadow: ShadowLog = field(default_factory=ShadowLog)
    evcc_live: dict | None = None            # plugged in / charging of this car at its evcc loadpoint (None = not known)
    trips: list = field(default_factory=list)   # trips from the car's calendar: departure, title, location, km, km_source, range_km
    trips_at: datetime | None = None
    trips_error: str | None = None
    evcc_write: dict | None = None           # last write into evcc: {at, action, reason, error}
    direct_last: dict | None = None          # last action of the mode 'direct' on the wallbox
    wallbox_active: str | None = None        # energy counter of the wallbox the car is at (several wallboxes, see wallboxes.py)
    wallbox_seen: dict = field(default_factory=dict)   # last counter values, to see which one rises
    others_kw: dict | None = None            # what the cars planned before this one (per quarter hour), for the attributes
    fleet_model: str | None = None           # car model for the fleet values (maker and model of the state of charge's device)
    fleet_cars: int | None = None            # how many cars the fleet value in use comes from
    weekly_full: bool = False                # once a week full (switch, default off; vollladen.py)
    weekly_days: frozenset[int] = vl.DEFAULT_DAY_SET   # allowed weekdays 0=Mon..6=Sun (one switch per day)
    weekly_days_old: frozenset[int] | None = None       # the days of the former selection (0.9.2 builds before the day bar)
    weekly_target: float = vl.DEFAULT_TARGET  # target of the full charge in % (number)
    weekly_done: str | None = None           # ISO week in which the car was full (restored with the switch)
    weekly_done_day: date | None = None      # the day that full charge counted for (done only while it stays ticked)
    weekly_day: date | None = None           # the day chosen this week (None = done or none left)
    weekly_active: bool = False              # the full charge counts for the current plan
    weekly_hold: datetime | None = None      # the departure the full charge counted for; kept past midnight (restored with the switch)
    weekly_hold_day: date | None = None      # the chosen day of that kept full charge
    weekly_deadline: datetime | None = None  # 0.11.0: the departure the full charge is due by (after the last ticked day; each run)
    weekly_last_day: date | None = None      # 0.11.0: the last ticked day of the week before that deadline (each run)
    weekly_bonus: bool = False               # 0.11.0: the sun bonus counts now (only sun, the mixed mode keeps Eco; each run)
    need_must: Need | None = None            # the need of the next trip alone (warning, promise and safety check use this one)
    pre_evening: dict | None = None          # tomorrow's later trip charged the evening before (vorabend.py): kwh, target, by
    ahead: dict | None = None                # charging for several days: must, comfort, sun left out, fill running (voraus.py)
    plug_share_cache: tuple | None = None    # ((hour, number of plug-ins, plugged now), share per weekday and hour)
    promise: Any = None                      # safety check: the highest planned target for the coming departure (sicherheit.py)
    promise_source: str | None = None        # where the promised departure came from (calendar, entity, learned)
    safety_alarm: Any = None                 # safety check: the alarm the user is still to be told about (after switching)
    safety: dict[str, Any] | None = None     # safety check: "charge now" is on (reason, since, departure)
    stall_since: datetime | None = None      # safety check: a planned window runs, but the car does not charge
    safety_told: dict = field(default_factory=dict)   # safety check: when the user was last told ("ok" / "failed")
    where: dict = field(default_factory=dict)   # 0.10.3: on the road / away from home (unterwegs.py), kept with the plug-in times
    boost: datetime | None = None            # 0.11.0: the button "Charge now" was pressed (kept in the store until target or unplugged)
    notify_done: bool = False                # 0.11.0: message "charge done" (switch, default off)
    done_pending: list = field(default_factory=list)   # charges that just ended, still to be told: (row, state of charge then)
    throttle: dict | None = None             # start lead for an expected throttling (vorhalt.py): lead_min, p_eff_kw, reason
    mix_mode: bool = True                    # 0.11.0: switch "mixed mode" (next-trip wallbox, mode direct; default on)
    mix: dict | None = None                  # 0.11.0: mixed mode of a next-trip wallbox (mischbetrieb.py), only shown: state, since, flip_at
    current_plan: bool = False               # 0.11.0: switch "charging current to plan" (ladestrom.py, mode direct; default off)
    amps: dict | None = None                 # 0.11.0: the current Plugwhen set (ladestrom.py), only shown: entity, written_a, orig_a
    sun_charge: str = "sun_only"             # L11 (J): select "sun charging": sun_only (default) or sun_min (sun plus minimum current)
    sun_kw_now: float | None = None          # the usable forecast in the quarter hour now (L11, only read by the execution core)
    preclim_on: bool = False                 # 0.11.0 (experimental): switch "pre-climatise" (default off; vorklima.py)
    preclim_mode: str | None = None          # select "pre-climatise at" (always/cold); None = the form's value (vorklima.effective_mode)
    preclim_threshold: float = vk.DEFAULT_THRESHOLD_C   # number "threshold" of the mode "only when cold", degrees C
    preclim: dict | None = None              # what pre-climatising does now (vorklima.decide), only shown: state, reason, start_at


def weekly_text(v: Vehicle, now: datetime) -> str | None:
    """The weekly full charge in the bug report: weekday only, never a clock time. 0.11.0: "until Mo (Sa, So)" - the deadline
    after the last ticked day and the ticked days still ahead before it."""
    if not v.weekly_full:
        return None
    head = f"an, {vl.days_text(v.weekly_days)}, Ziel {v.weekly_target:.0f} %, "
    if v.weekly_day is None:
        return head + ("diese Woche erledigt" if vl.done_this_week(now.date(), v.weekly_days, v.weekly_done, v.weekly_done_day)
                       else "kein Tag mehr")
    if v.weekly_deadline is None:
        return head + ("läuft" if v.weekly_active else f"geplant {vl.DAY_SHORT[v.weekly_day.weekday()]}")
    dl = v.weekly_deadline
    last = v.weekly_last_day or v.weekly_day
    span = [now.date() + timedelta(days=k) for k in range((last - now.date()).days + 1)] if last else []
    days = [vl.DAY_SHORT[d.weekday()] for d in span if d.weekday() in set(v.weekly_days or ())]
    until = f"bis {vl.DAY_SHORT[dl.weekday()]}" + (f" ({', '.join(days)})" if days else "")
    return head + ("läuft, " if v.weekly_active else "") + until


def load_news(raw: Any) -> dict[str, Any]:
    """The news part of the store, whatever was kept: {"at", "items", "gesehen"} with the right types, else left out."""
    raw = raw if isinstance(raw, dict) else {}
    out: dict[str, Any] = {}
    if isinstance(raw.get("at"), str):
        out["at"] = raw["at"]
    if isinstance(raw.get("items"), list):
        out["items"] = raw["items"]
    if isinstance(raw.get("gesehen"), dict):
        out["gesehen"] = raw["gesehen"]
    return out


def err_text(err: BaseException) -> str:
    """Readable error text: some errors (e.g. a timeout) have no text of their own; then at least their kind."""
    if isinstance(err, TimeoutError):
        return "TimeoutError (no answer in time)"
    return (str(err).strip() or type(err).__name__)[:120]


class Plugwhen:
    _evcc_session: Any = None   # Plugwhen's own client session for evcc, created on first use (its login cookie stays here)

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        # the settings this Plugwhen uses: the update listener reloads only for something else (applied.py; a number on the
        # dashboard notes what it applied itself)
        self.applied_settings = applied.snapshot(entry)
        self.signal = f"{DOMAIN}_{entry.entry_id}_update"
        self.share_usage = bool(entry.options.get("share_usage"))   # voluntary anonymous usage statistics (default off, rueckmeldung.py)
        self.feedback_text = ""
        self._usage: dict[str, Any] = {}
        self._release_counts: dict[str, dict] = {}   # 0.11.0: per day and reason the give-backs of the charging current (local)
        self._sun_days: dict[str, Any] = {}   # 0.11.0: per day and car charged/measured/sun kWh (sonnenklasse.py, local)
        self._usage_busy = False
        self._katalog_asked = False   # the note "confirm once" (share_usage_check) is open under Repairs
        # fleet values (flotte.py): {"autos": {sub_id: {"bis", "gemeldet"}}, "schluessel", "gueltig_bis", "modelle", "at"}
        self._fleet: dict[str, Any] = {}
        self._fleet_busy = False
        # news tile (nachrichten.py, 0.11.0): own switch, default on; {"at", "items", "gesehen"} kept in the evcc store
        self.news_on = True
        self._news: dict[str, Any] = {}
        self._news_busy = False
        self._news_has: set[str] = set()
        self.news_now: list[dict[str, str]] = []
        self.vehicles: dict[str, Vehicle] = {}
        self._unsub = None
        self._unsub_states = None
        self._watches: dict[str, Any] = {}   # entity_id -> cancel function of the open reply watch (direct_stats)
        self._pending = None
        self._unsub_mix = None   # the mixed mode's run at the next quarter-hour border (0.11.0)
        self._mix_at: datetime | None = None
        self.diag_calls = fb.Calls()   # how the wallbox settings answer (only in memory, only sent with a bug report)
        self._diag_actions: dict[str, Any] = {}   # per car the last 10 actions of the mode 'direct' (only in memory)
        self._diag_lines = fb.Lines()  # the last warnings of Plugwhen (only in memory)
        self._acting = False      # one run of warnings/evcc/wallbox at a time: a slow cloud wallbox must not get a command twice
        self._act_again = False   # a run was asked for meanwhile: once more afterwards, with the newest values
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.sent")
        self._sent: dict[str, list[str]] = {}
        self._messages: dict[str, list[dict[str, str]]] = {}   # per vehicle the latest messages, newest first
        self._done_sent: dict[str, list[str]] = {}   # per vehicle the start times of the charges told as done
        self._preclim: dict[str, dict] = {}   # 0.11.0: per vehicle the last pre-climatising start (dep, state, at, stopped)
        self._preclim_log: dict[str, dict] = {}   # 0.11.0: per vehicle what the timeline was told for the departure (vorklima.log_step)
        # 0.11.0: pause for some hours, linked with the guard's pause (pause.py); kept in the store, the link is a switch
        self.pause = Pause()
        self.pause_coupled = True
        self._partner_id: str | None = None   # the guard's pause select, while it is watched
        self._unsub_partner = None
        self._plug_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.plugs")
        self._shadow_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.shadow")
        self._calib_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.calib")
        self._evcc_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.evcc")   # the plans Plugwhen wrote into evcc
        # the local charging and forecast log (ladeprotokoll.py): stays in this Home Assistant, never sent
        self._proto_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.protokoll")
        self.protokoll = lp.Protokoll()
        self._unsub_meter = None
        self._meter_cache: dict[str, tuple[datetime, dict[str, str]]] = {}   # per car the power sensors found (refreshed hourly)
        self._counter_kw: dict[str, tuple[datetime, float, float | None]] = {}   # per car (time, counter kWh, power from it)
        self._written: dict[str, dict] = {}
        self._routes: dict[str, dict] = {}   # destination -> {"km", "at"} from the route service (one way)
        self._direct: dict[str, dict] = {}   # per car: entity -> {"set", "orig"} what the mode 'direct' set on the wallbox
        self._geo: dict[str, str] = {}       # location text -> "lat,lon" (OpenStreetMap search, kept)
        self._calib: dict[str, Any] = {"quarter_add_kw": None, "base_load_kw": None, "at": None}
        self._calib_at: datetime | None = None
        self._solar_acc = SolarAccuracy()
        self._add_model = QuarterAddModel()
        self._solar: dict[datetime, float] | None = None
        self._solar_at: datetime | None = None
        self._wx: dict[datetime, float] = {}       # hourly outdoor temperature forecast (local hour start -> deg C)
        self._wx_at: datetime | None = None
        self.solar_check: dict[str, Any] = {}   # forecasts remembered and days measured (shown at the charge plan)
        self.evcc_state: dict[str, Any] | None = None   # last state read from evcc (only while a vehicle names its evcc car)
        self.evcc_info: dict[str, Any] = {}             # where evcc is, whether it answered (for the sensors)
        for sub in entry.subentries.values():
            if sub.subentry_type == SUBENTRY_VEHICLE:
                d = dict(sub.data)
                self.vehicles[sub.subentry_id] = Vehicle(
                    sub.subentry_id, d.get(V_NAME, "?"), d, reserve_km=float(d.get(V_RESERVE, DEFAULT_RESERVE_KM)))

    # ---------- life cycle ----------

    async def async_start(self) -> None:
        logging.getLogger(__package__).addHandler(self._diag_lines)
        stored = await self._store.async_load() or {}
        self._sent = stored.get("sent", {})
        # user 15.12.2026: duplicates merged, old pre-climatising skips with a cause shown as a warning (saved below if changed)
        self._messages, tidied = tidy_messages(stored.get("messages"))
        self._done_sent = stored.get("done", {}) if isinstance(stored.get("done"), dict) else {}
        self._preclim = stored.get("preclim", {}) if isinstance(stored.get("preclim"), dict) else {}   # no second start after a restart
        self._preclim_log = vk.said_from_store(stored.get("preclim_log"))   # no second entry (broken ones dropped)
        self.pause = Pause.from_dict(stored.get("pause"))   # a restart in the middle of a pause goes on with the rest of it
        if tidied:
            self._store.async_delay_save(self._store_data, 10)
        boosts = stored.get("boost") if isinstance(stored.get("boost"), dict) else {}
        for v in self.vehicles.values():
            v.boost = dt_util.parse_datetime(str(boosts.get(v.sub_id) or ""))
        ev = await self._evcc_store.async_load() or {}
        self._written = ev.get("written", {}) if isinstance(ev.get("written"), dict) else {}
        self._routes = ev.get("routes", {}) if isinstance(ev.get("routes"), dict) else {}
        self._direct = ev.get("direct", {}) if isinstance(ev.get("direct"), dict) else {}
        for rec in self._direct.values():   # a restart (also after changed settings): a running fill computes its target anew
            if isinstance(rec, dict):
                rec.pop("ahead_target", None)
        self._geo = ev.get("geo", {}) if isinstance(ev.get("geo"), dict) else {}
        self._usage = ev.get("usage", {}) if isinstance(ev.get("usage"), dict) else {}
        self._release_counts = ev.get("rueckgabe", {}) if isinstance(ev.get("rueckgabe"), dict) else {}
        self._sun_days = ev.get("sonne", {}) if isinstance(ev.get("sonne"), dict) else {}
        self._fleet = ev.get("flotte", {}) if isinstance(ev.get("flotte"), dict) else {}
        self._news = load_news(ev.get("nachrichten"))
        if not self._usage.get("seit"):   # only for the rough class "running since"; stays here, never sent as a date
            created = getattr(self.entry, "created_at", None)
            self._usage["seit"] = (created if isinstance(created, datetime) else dt_util.now()).isoformat()
        self.ask_usage_once()
        plug_data = await self._plug_store.async_load() or {}
        plugs = plug_data.get("vehicles", {})
        shadows = (await self._shadow_store.async_load() or {}).get("vehicles", {})
        calib = await self._calib_store.async_load() or {}
        if isinstance(calib.get("calib"), dict):
            self._calib.update({k: calib["calib"].get(k) for k in ("quarter_add_kw", "base_load_kw", "at")})
            if isinstance(calib["calib"].get("eff"), dict):   # 0.10.3: the smoothed effective-capacity factor per car
                self._calib["eff"] = dict(calib["calib"]["eff"])
                for v in self.vehicles.values():
                    e = self._calib["eff"].get(v.sub_id)
                    if isinstance(e, dict) and e.get("k") == "learned_capacity" and isinstance(e.get("v"), (int, float)):
                        v.efficiency, v.efficiency_kind = float(e["v"]), "learned_capacity"
        self._solar_acc = SolarAccuracy(calib.get("solar"))
        self._add_model = QuarterAddModel(calib.get("add"))
        for v in self.vehicles.values():
            v.shadow = ShadowLog(shadows.get(v.sub_id))
        pulls = plug_data.get("pulls", {}) if isinstance(plug_data.get("pulls"), dict) else {}
        for v in self.vehicles.values():
            v.plug_log = PlugLog(plugs.get(v.sub_id))
            v.pulls = Pulls.from_dict(pulls.get(v.sub_id))
            if v.cfg.get(V_PLUGGED):   # the pulls of the last days the recorder still has (missed while Plugwhen was not running)
                self.entry.async_create_background_task(self.hass, self._backfill_pulls(v), f"{DOMAIN} plug pulls")
            if not v.plug_log.items and v.cfg.get(V_PLUGGED):   # first start: what the recorder still has (a few days)
                v.plug_seeding = True
                self.entry.async_create_background_task(self.hass, self._seed_plugs(v), f"{DOMAIN} plug history")
        self._restore_where(plug_data)
        self._unsub = async_track_time_interval(self.hass, self._tick, UPDATE_INTERVAL)
        if any(dn.configured(v.cfg) for v in self.vehicles.values()):   # 0.11.0: checks and failsafe of a wallbox driven by services
            self._unsub_svc = async_track_time_interval(self.hass, self._svc_tick, timedelta(seconds=dn.TICK_S))
        watched = {self._load_entity(), self.entry.options.get(O_AVAIL)}
        for v in self.vehicles.values():
            watched |= {v.cfg.get(k) for k in (V_SOC, V_PLUGGED, V_CHARGING, V_DEPARTURE)}
        watched.discard(None)
        if watched:  # react when the car is plugged in, starts charging or a departure is set, not only every five minutes
            self._unsub_states = async_track_state_change_event(self.hass, list(watched), self._state_changed)
        try:   # the local log: a store that cannot be read starts empty, it must never stop Plugwhen
            self.protokoll = lp.Protokoll(await self._proto_store.async_load())
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Plugwhen: local log not readable, starts empty: %s", err)
            self.protokoll = lp.Protokoll()
        power = self._meter_watch()
        if power:   # the power sensors are integrated on every change (time-weighted), not only every five minutes
            self._unsub_meter = async_track_state_change_event(self.hass, power, self._meter_changed)
        self.entry.async_create_background_task(self.hass, self._tick(), f"{DOMAIN} first run")

    def evcc_session(self) -> Any:
        """The client session for evcc: one per config entry, not Home Assistant's shared one, so that evcc's login cookie never
        reaches the other integrations (HACS review 17.11.2026). Closed when the entry is unloaded."""
        if self._evcc_session is None or self._evcc_session.closed:
            from homeassistant.helpers.aiohttp_client import async_create_clientsession

            self._evcc_session = async_create_clientsession(self.hass, auto_cleanup=False)
        return self._evcc_session

    async def async_stop(self) -> None:
        logging.getLogger(__package__).removeHandler(self._diag_lines)
        if self._evcc_session is not None and not self._evcc_session.closed:
            self._evcc_session.detach()   # released with detach() (Home Assistant 2026.10+ warns about close())
        self._evcc_session = None
        for unsub in (self._unsub, self._unsub_states, self._pending, getattr(self, "_unsub_meter", None), self._unsub_partner,
                      getattr(self, "_unsub_mix", None), getattr(self, "_unsub_svc", None)):
            if unsub:
                unsub()
        for cancel in list(self._watches.values()):   # open reply watches must not write after unloading
            cancel()
        self._watches.clear()
        self._unsub = self._unsub_states = self._pending = self._unsub_meter = self._unsub_partner = self._unsub_mix = None
        self._unsub_svc = None
        self._partner_id = None
        # a reload loads the stores at once: a delayed save still waiting (e.g. the plan just written into evcc, a pause just set)
        # would be missing, and the new run would take Plugwhen's own evcc plan for the user's
        for store, data in ((getattr(self, "_store", None), self._store_data), (getattr(self, "_evcc_store", None), self._evcc_data)):
            if store is None or not hasattr(store, "async_save"):
                continue
            try:
                await store.async_save(data())
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Plugwhen: store not saved on unload: %s", err)
        if getattr(self, "_proto_store", None) is not None:   # a reload (changed settings) must not lose the running charge
            try:
                await self._proto_store.async_save(self.protokoll.to_dict())
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Plugwhen: local log not saved: %s", err)

    def _state_changed(self, event) -> None:
        """Compute again shortly after a watched entity changed (several changes at once count as one)."""
        try:
            self._note_pull(event)
        except Exception as err:  # noqa: BLE001 - the departure to the minute must never stop the run
            _LOGGER.debug("Plugwhen: plug pull not noted: %s", err)
        if self._pending is None:
            self._pending = async_call_later(self.hass, 2, self._after_change)

    async def _after_change(self, _now: datetime) -> None:
        self._pending = None
        now = dt_util.now()
        self._compute(None, now)
        async_dispatcher_send(self.hass, self.signal)
        await self._send_and_act(now)

    async def _send_and_act(self, now: datetime) -> None:
        """Warnings, the plan for evcc and the wallbox (mode 'direct'). Also in the regular run: a window of the plan begins at a time,
        not when a sensor changes (a sleeping car at night does not report its state of charge for hours).
        Never two runs at once: a wallbox over the cloud may take 20 s or more per command, and a second run meanwhile would
        send the same command again (e.g. press start twice). A run asked for meanwhile follows once afterwards."""
        if self._acting:
            self._act_again = True
            return
        self._acting = True
        try:
            while True:
                self._act_again = False
                await self._act_once(now)
                if not self._act_again:
                    break
                now = dt_util.now()
        finally:
            self._acting = False

    async def _act_once(self, now: datetime) -> None:
        acted = False
        paused = await self._pause_step(now)
        if paused:
            self._end_boosts(now)
        for v in self.vehicles.values():
            before = (v.evcc_write, v.direct_last, v.preclim)
            if paused:   # 0.11.0: nothing is switched, what Plugwhen set is given back (evcc too), messages rest
                v.done_pending.clear()
                await self._pause_warn(v, now)
                await self._write_evcc(v, now, hold=True)
                await self._direct_step(v, now, hold=True)
                self._preclim_pause(v, now)   # review K4: the status says "pause"
            else:
                await self._maybe_send(v, now)
                await self._send_done(v, now)
                self._boost_step(v, now)
                await self._safety_step(v, now)
                await self._write_evcc(v, now)
                await self._direct_step(v, now)
                await self._safety_tell(v, now)
                await self._preclim_step(v, now)   # 0.11.0 (experimental): pre-climatising, never during a pause
            acted = acted or before != (v.evcc_write, v.direct_last, v.preclim)
        self._mix_schedule(now)
        if acted:   # show at once what was written into evcc or set on the wallbox, not only at the next run
            async_dispatcher_send(self.hass, self.signal)

    async def async_write_evcc_now(self, vehicle: Vehicle) -> None:
        """The mode 'evcc' was chosen: read evcc, write at once (not only at the next run) and show it."""
        now = dt_util.now()
        await self._refresh_evcc(now)
        self._compute(vehicle, now)
        if not self.pause.active(now):   # during a pause nothing is written into evcc
            await self._write_evcc(vehicle, now)
        async_dispatcher_send(self.hass, self.signal)

    async def async_recompute(self, vehicle: Vehicle) -> None:
        """A setting of the vehicle changed (reserve, target, mode, switch): compute again, tell the entities, and act at once
        (evcc plan, wallbox), not only at the next run in up to five minutes. In the background: a slow wallbox over the cloud
        must not hold the setting in the user interface."""
        now = dt_util.now()
        vehicle.promise = vehicle.promise_source = None   # the user changed a setting: the safety check takes the new plan as its promise
        vehicle.safety = vehicle.safety_alarm = None
        self._compute(vehicle, now)
        async_dispatcher_send(self.hass, self.signal)
        self.entry.async_create_background_task(self.hass, self._send_and_act(now), f"{DOMAIN} act after a setting")

    # ---------- pause for some hours, linked with the guard's pause (0.11.0, pause.py) ----------

    def _lang(self) -> str:
        return str(self.hass.config.language or "")

    async def async_set_pause(self, option: str) -> None:
        """The pause select: 'off' ends a running pause, any other option starts one (the mode itself stays). An entry by hand:
        announced, and the guard follows it (it reads the attributes of the select)."""
        now = dt_util.now()
        if option == "off":
            if self.pause.cancel(now):
                await self._announce(pause_text(self._lang(), "cancel"), True)
        else:
            self.pause.start(now, option)
            if self.pause.until is not None:
                await self._announce(pause_text(self._lang(), "start", until=dt_util.as_local(self.pause.until)), True)
        self._store.async_delay_save(self._store_data, 1)
        async_dispatcher_send(self.hass, self.signal)
        self.entry.async_create_background_task(self.hass, self._send_and_act(now), f"{DOMAIN} act after the pause")

    async def async_set_coupled(self, on: bool) -> None:
        """The switch 'Link pause with the guard': on again, the side set last wins at once."""
        self.pause_coupled = on
        now = dt_util.now()
        if await self._follow_partner(now):
            self.entry.async_create_background_task(self.hass, self._send_and_act(now), f"{DOMAIN} act after the link")

    async def _pause_warn(self, v: Vehicle, now: datetime) -> None:
        """Review 01.12.2026, fund 4: a pause that reaches over the latest start of the coming departure is told once (also a pause
        taken over from the guard): during it next trip is given back and the safety check rests. Never stops the pause."""
        try:
            until = self.pause.until
            need = v.need_must if v.need_must is not None else v.need
            kwh = need.charge_kwh if need is not None and v.soc is not None else None
            # the power the wallbox can charge with now: a lower current known on it counts (review 05.12.2026, A5)
            if v.mode not in ("direct", "evcc") or v.plugged is False or not departure_at_risk(
                    now, until, v.departure, kwh, self._charge_kw(v, None, now),
                    lead_min=int((v.throttle or {}).get("lead_min") or 0)):
                return
            key = f"pause-{until.isoformat()}-{v.departure.isoformat()[:16]}"
            sent = self._sent.setdefault(v.sub_id, [])
            if key in sent:
                return
            title = f"Plugwhen · {v.name}"
            message = pause_text(self._lang(), "departure", dt_util.as_local(until), name=v.name,
                                 dep=dt_util.as_local(v.departure), kwh=kwh)
            self._diag_action(v, now, f"Pause ueber den spaetesten Ladestart: {kwh} kWh bis {v.departure.isoformat()}")
            await self.hass.services.async_call("persistent_notification", "create", {
                "title": title, "message": message, "notification_id": f"{DOMAIN}_pause_{v.sub_id}"}, blocking=False)
            services = [x.strip() for x in str(v.cfg.get(V_NOTIFY) or "").split(",") if "." in x] if v.notice_enabled else []
            if not (services and await self._deliver(v, services, title, message, key)):
                remember_sent(sent, key, SENT_KEEP)
                self._remember_message(v, message, message_kind(key))   # a warning, as when delivered (review 05.12.2026, N3)
                self._store.async_delay_save(self._store_data, 10)
        except Exception as err:  # noqa: BLE001 - a message must never stop the pause
            _LOGGER.warning("Plugwhen: pause warning for %s not sent: %s", v.name, err)

    async def _announce(self, text: str, tell: bool) -> None:
        """A line in the log and, with `tell` (the pause was entered here), the same text through the notify services of the cars
        whose warnings are on (each service once; without services only the log)."""
        _LOGGER.info("Plugwhen: %s", text)
        for v in self.vehicles.values():   # every message belongs in "Latest messages", with or without a phone (field find 01.12.2026)
            self._remember_message(v, text, "pause")
        if self.vehicles:
            self._store.async_delay_save(self._store_data, 10)
        if not tell:
            return
        services: list[str] = []
        for v in self.vehicles.values():
            if v.notice_enabled:
                services += [x.strip() for x in str(v.cfg.get(V_NOTIFY) or "").split(",") if "." in x and x.strip() not in services]
        for service in services:
            domain, name = service.split(".", 1)
            try:
                await self.hass.services.async_call(domain, name, {"title": "Plugwhen", "message": text}, blocking=False)
            except Exception as err:  # noqa: BLE001 - a wrong service name must not stop the pause
                _LOGGER.warning("Plugwhen: the pause message could not be sent through %s: %s", service, err)

    async def _pause_step(self, now: datetime) -> bool:
        """In every run: follow the guard if it was set later (also after a restart or a missed event), end the pause at its time
        (in the log; announced only by the side it was entered at). True while a pause runs."""
        await self._follow_partner(now)
        if self.pause.expire(now):
            await self._announce(pause_text(self._lang(), "end"), self.pause.source == "hand")
            self._store.async_delay_save(self._store_data, 1)
            async_dispatcher_send(self.hass, self.signal)
        return self.pause.active(now)

    def _partner_entity(self) -> str | None:
        """The guard's pause select: found in the entity registry (domain select of the guard's config entries, unique id ending in
        '_pause'). None without the guard or with the link off."""
        if not self.pause_coupled:
            return None
        entries = [e for e in self.hass.config_entries.async_entries(PARTNER_DOMAIN) if not getattr(e, "disabled_by", None)]
        if not entries:
            return None
        from homeassistant.helpers import entity_registry as er

        reg = er.async_get(self.hass)
        for e in entries:
            for ent in er.async_entries_for_config_entry(reg, e.entry_id):
                if ent.domain == "select" and str(ent.unique_id or "").endswith("_pause"):
                    return ent.entity_id
        return None

    def _watch_partner(self, entity_id: str | None) -> None:
        """Listen to changes of the guard's pause select (only reading); a new or vanished select is watched anew."""
        if entity_id == self._partner_id:
            return
        if self._unsub_partner is not None:
            self._unsub_partner()
            self._unsub_partner = None
        self._partner_id = entity_id
        if entity_id:
            self._unsub_partner = async_track_state_change_event(self.hass, [entity_id], self._partner_changed)

    @callback
    def _partner_changed(self, _event) -> None:
        self.entry.async_create_background_task(self.hass, self._partner_now(), f"{DOMAIN} follow the guard's pause")

    async def _partner_now(self) -> None:
        now = dt_util.now()
        if await self._follow_partner(now):
            await self._send_and_act(now)

    async def _follow_partner(self, now: datetime) -> bool:
        """Take over the guard's pause if it was set later than Plugwhen's (pause.follow). Only reads its attributes, never calls a
        service of the guard. Followed: written into the log only. True if the pause changed."""
        eid = self._partner_entity()
        self._watch_partner(eid)
        if not eid:
            return False
        st = self.hass.states.get(eid)
        if st is None or st.state in _BAD:
            return False
        a = st.attributes
        res = follow(self.pause.state(), (a.get("pause_until"), a.get("pause_set_at"), a.get("pause_source")), now)
        if res is None:
            return False
        self.pause.adopt(*res)
        if self.pause.active(now):
            await self._announce(pause_text(self._lang(), "follow_start", until=dt_util.as_local(self.pause.until)), False)
        else:
            await self._announce(pause_text(self._lang(), "follow_end"), False)
        self._store.async_delay_save(self._store_data, 1)
        async_dispatcher_send(self.hass, self.signal)
        return True

    def pause_partner(self) -> bool:
        """Is the pause linked with the guard right now (the link on and the guard's pause select found)?"""
        return self._partner_id is not None

    # ---------- E1 "Charge now" (0.11.0): the button per car ----------

    def boost_target(self, v: Vehicle) -> float:
        """Charged to at least the everyday limit, or to the plan's target if that is higher."""
        cap = float(v.cfg.get(V_DAILY_CAP, voraus.DEFAULT_CAP))
        return max(cap, v.need.target_soc if v.need is not None else 0.0)

    async def async_boost(self, v: Vehicle) -> str:
        """The button: charge at once with the full power of the wallbox until the target or the unplugging, then back to the plan.
        Only in the modes direct and evcc. Returns what happened, for the hint ('started', 'running', 'pause', 'learn', 'off',
        'no_control', 'full')."""
        now = dt_util.now()
        if self.pause.active(now):
            return "pause"
        if v.mode not in ("direct", "evcc"):
            return "off" if v.mode == "off" else "learn"
        if not self.can_charge_now(v):
            return "no_control"
        if v.boost is not None:
            return "running"   # pressed twice: nothing changes
        if v.soc is not None and v.soc >= self.boost_target(v) - BOOST_MARGIN:
            return "full"
        v.boost = now
        self._diag_action(v, now, "Jetzt laden gedrueckt")
        self._store.async_delay_save(self._store_data, 1)
        async_dispatcher_send(self.hass, self.signal)
        self.entry.async_create_background_task(self.hass, self._send_and_act(now), f"{DOMAIN} charge now")
        return "started"

    def _boost_step(self, v: Vehicle, now: datetime) -> None:
        """Ends "Charge now": target reached, unplugged, the mode changed to one that does not switch, or after BOOST_MAX."""
        if v.boost is None:
            return
        reached = v.soc is not None and v.soc >= self.boost_target(v) - BOOST_MARGIN
        if v.mode in ("direct", "evcc") and v.plugged is not False and not reached and now - v.boost < BOOST_MAX:
            return
        v.boost = None
        self._diag_action(v, now, "Jetzt laden beendet")
        self._store.async_delay_save(self._store_data, 1)

    def _end_boosts(self, now: datetime) -> None:
        """A pause gives everything back: a running "Charge now" ends with it."""
        for v in self.vehicles.values():
            if v.boost is not None:
                v.boost = None
                self._diag_action(v, now, "Jetzt laden beendet (Pause)")
                self._store.async_delay_save(self._store_data, 1)

    # ---------- E2 "Charge done" (0.11.0) ----------

    @staticmethod
    def _charge_end(state: Any) -> dict[str, Any]:
        """How a charge that just ended ended (field 15.12.2026): "interrupted" - the car is unplugged before the target of the
        plan (DONE_MARGIN below it counts as reached); the user: a plan done right never leaves the car unplugged before it, so
        always a warning, before or after the departure. Otherwise "done" (target reached, the wallbox stopped while plugged
        in, or nothing known).

        B1 (review 15.12.2026): `state` is ChargeLog.last_end - the state when the charge ended (unplugged within a minute of
        the stop, the state of charge then, the target of THIS charge), not the one 15 minutes later when the row closes (the car
        gone, the need already the next departure's, the state of charge fallen on the drive)."""
        st = state if isinstance(state, dict) else {}
        target, soc = st.get("target"), st.get("soc")
        try:
            if st.get("unplugged") is True and target is not None and soc is not None \
                    and float(soc) < float(target) - sicherheit.DONE_MARGIN:
                return {"end": "interrupted", "target": target}
        except (TypeError, ValueError):
            pass
        return {"end": "done", "target": target}

    async def _send_done(self, v: Vehicle, now: datetime) -> None:
        """One message per finished charge (key: its start), through the car's notify services; switch off or no services: none.
        A charge interrupted by unplugging (field 15.12.2026): a warning in "Latest messages", always, never a phone message."""
        pending, v.done_pending = v.done_pending, []
        if not pending:
            return
        services = [x.strip() for x in str(v.cfg.get(V_NOTIFY) or "").split(",") if "." in x]
        sent = self._done_sent.setdefault(v.sub_id, [])
        for item in pending:
            try:
                row, soc = item[0], item[1]
                end = item[2] if len(item) > 2 and isinstance(item[2], dict) else {"end": "done"}
                start = row.get("s")
            except (TypeError, ValueError, IndexError, KeyError, AttributeError):
                continue   # a broken entry: no message, never an error
            if end.get("end") == "interrupted":
                # P1 (review 18.12.2026): a continued row ("cont" = how often) is a new end of the same row: its own key
                key = f"cut:{start}#{row.get('cont')}" if row.get("cont") else f"cut:{start}"
                if key not in sent:
                    sent.append(key)
                    del sent[:-DONE_KEEP]
                    self._remember_message(v, interrupted_text(self._lang(), soc, end.get("target")), "warn")
                    self._store.async_delay_save(self._store_data, 10)
                continue
            if not v.notify_done or not services:
                continue
            text = done_text(self._lang(), v.name, row, soc)
            if text is None:
                continue   # a broken row: no message, never an error
            key = f"done:{start}"
            if key not in sent:
                await self._deliver(v, services, text[0], text[1], key, sent, DONE_KEEP)
    async def _tick(self, _now: datetime | None = None) -> None:
        now = dt_util.now()
        if self.entry.options.get(O_SOLAR, True) and (self._solar_at is None or now - self._solar_at >= SOLAR_REFRESH):
            self._solar_at = now
            self._solar = await self._solar_kw()
            self._note_solar_prediction(now)
            await self._check_solar(now)
        if self._calib_at is None or now - self._calib_at >= CALIBRATE_INTERVAL:
            self._calib_at = now
            self.entry.async_create_background_task(self.hass, self._calibrate(now), f"{DOMAIN} calibrate")
        if self._wx_at is None or now - self._wx_at >= WEATHER_REFRESH:
            self._wx_at = now
            await self._refresh_weather()
        await self._refresh_evcc(now)
        self._usage_step(now)
        self._fleet_step(now)
        await self._news_step(now)
        for v in self.vehicles.values():
            if v.cfg.get(V_CALENDAR) and (v.trips_at is None or now - v.trips_at >= TRIPS_REFRESH):
                await self._refresh_trips(v, now)
        for v in self.vehicles.values():
            if v.history_at is None or now - v.history_at >= HISTORY_INTERVAL:
                try:
                    await self._load_history(v, now)
                finally:   # history_at is set when the reading begins; this only when it is over
                    v.learned_once = True
        self._compute(None, now)
        self._protokoll_step(now)
        for v in self.vehicles.values():
            if v.potential_at is None or now - v.potential_at >= POTENTIAL_INTERVAL:
                v.potential_at = now
                self.entry.async_create_background_task(self.hass, self._potential_and_tell(v), f"{DOMAIN} potential")
        async_dispatcher_send(self.hass, self.signal)
        await self._send_and_act(now)

    # ---------- the local log (ladeprotokoll.py): charges, sun share, sun windows, the forecast per day ----------
    # Only written into a store of this Home Assistant. Nothing here is sent, switched or used by the planning.

    def _meter_ids(self, v: Vehicle, now: datetime | None = None) -> dict[str, str]:
        """The power sensors for the sun share: found on the device of the car's wallbox (charging power, the Wattpilot's PV and grid
        power); for PV and grid the settings come first, the guard's grid power last. Looked up again every hour."""
        now = now or dt_util.now()
        cache = getattr(self, "_meter_cache", None)
        if cache is None:
            cache = self._meter_cache = {}
        hit = cache.get(v.sub_id)
        if hit and timedelta(0) <= now - hit[0] < timedelta(hours=1):
            return hit[1]
        found: dict[str, str] = {}
        try:
            from homeassistant.helpers import entity_registry as er

            reg = er.async_get(self.hass)
            device = None
            for eid in (self.wallbox_now(v), v.cfg.get(V_CHARGING), v.cfg.get(V_PLUGGED)):
                ent = reg.async_get(eid or "")
                if ent is not None and ent.device_id:
                    device = ent.device_id
                    break
            if device is not None:
                cands = []
                for e in er.async_entries_for_device(reg, device):
                    st = self.hass.states.get(e.entity_id)
                    unit = (st.attributes.get("unit_of_measurement") if st else None) or getattr(e, "unit_of_measurement", None)
                    cands.append({"entity_id": e.entity_id, "domain": e.domain, "unit": unit})
                found = lp.meter_entities(cands)
        except Exception as err:  # noqa: BLE001 - without them there is simply no measurement
            _LOGGER.debug("Plugwhen: power sensors of %s not found: %s", v.name, err)
        o = self.entry.options
        ids = {"charge": found.get("charge"), "phases": found.get("phases"), "pv": o.get(O_PV_POWER) or found.get("pv"),
               "grid": o.get(O_GRID_POWER) or found.get("grid") or self._waechter_cfg().get("grid_power")}
        out = {k: x for k, x in ids.items() if isinstance(x, str) and x}
        cache[v.sub_id] = (now, out)
        return out

    def _meter_watch(self) -> list[str]:
        ids: set[str] = set()
        for v in self.vehicles.values():
            m = self._meter_ids(v)
            ids |= {m[k] for k in ("charge", "pv", "grid") if m.get(k)}
        return sorted(ids)

    @callback
    def _meter_changed(self, _event) -> None:
        self._meter_step(dt_util.now(), forecast=False)

    def _power(self, eid: str | None) -> float | None:
        return lp.power_kw(self._float(eid), self._unit(eid)) if eid else None

    def _charge_power(self, v: Vehicle, ids: dict[str, str], now: datetime) -> tuple[float | None, float | None]:
        """(charging power kW, wallbox counter kWh). Without a power sensor the power comes from the rise of the energy counter."""
        wb = self.wallbox_now(v)
        counter = to_kwh(self._float(wb), self._unit(wb)) if wb else None
        c = self._power(ids.get("charge"))
        if c is None and counter is not None:
            seen = getattr(self, "_counter_kw", None)
            if seen is None:
                seen = self._counter_kw = {}
            prev = seen.get(v.sub_id)
            if prev is None or counter < prev[1]:
                seen[v.sub_id] = (now, counter, None)
            else:
                dt = (now - prev[0]).total_seconds()
                if dt >= 60:
                    c = (counter - prev[1]) / dt * 3600.0
                    seen[v.sub_id] = (now, counter, c)
                else:
                    c = prev[2]
        return c, counter

    def _charge_info(self, v: Vehicle, now: datetime) -> dict[str, Any]:
        """What is noted at the start of a charge: the departure and need Plugwhen planned for, its mode, the wallbox's mode, and for a
        wallbox in its own next-trip mode (variant trip) its departure and energy settings: then the wallbox decides the start itself."""
        iso = lambda t: t.isoformat(timespec="minutes") if isinstance(t, datetime) else None  # noqa: E731
        info: dict[str, Any] = {"mode": v.mode, "dep": iso(v.departure),
                                "need": round(v.need.charge_kwh, 1) if v.need and v.need.charge_kwh is not None else None,
                                "ls": iso((v.charge_plan or {}).get("latest_start"))}
        caps = self.wallbox_control(v)
        st = self._state(caps.get("mode"))
        if st is not None and st.state not in _BAD:
            info["wb_mode"] = str(st.state)[:40]
        if caps.get("variant") == "trip" and caps.get("mode_trip") and info.get("wb_mode") == caps.get("mode_trip"):
            info["trip"] = True
            tt = self._state(caps.get("trip_time"))
            info["trip_dep"] = iso(lp.next_time(now, tt.state)) if tt is not None else None
            e = self._float(caps.get("trip_energy"))
            if e is not None:
                kwh = e / 1000.0 if (caps.get("trip_energy_unit") or "").lower() == "wh" else e
                info["trip_kwh"] = round(kwh, 1)
        return info

    def _raw_solar_kwh(self, a: datetime, b: datetime) -> float | None:
        """The raw PV forecast (before the learned factor and the deduction) between a and b in kWh."""
        if not self._solar:
            return None
        return sum(kw * 0.25 for t, kw in self._solar.items() if a <= t < b)

    def _meter_step(self, now: datetime, forecast: bool = True) -> None:
        """Integrate the powers once more (on every change of a power sensor and in every run): the charges of every car and the sun
        windows of the plan. `forecast` False: the windows of the plan are not looked at again (only the measurement goes on)."""
        proto = getattr(self, "protokoll", None)
        if proto is None:
            return
        try:
            pv = grid = None
            for v in self.vehicles.values():
                ids = self._meter_ids(v, now)
                pv = pv if pv is not None else self._power(ids.get("pv"))
                grid = grid if grid is not None else self._power(ids.get("grid"))
            total, counted, busy = None, set(), False
            for v in self.vehicles.values():
                ids = self._meter_ids(v, now)
                c, counter = self._charge_power(v, ids, now)
                key = ids.get("charge") or self.wallbox_now(v) or v.sub_id
                if c is not None and key not in counted:   # a wallbox two cars share counts once for the house
                    total = (total or 0.0) + max(0.0, c)
                    counted.add(key)
                active = (c >= lp.MIN_CHARGE_KW) if c is not None else bool(v.charging)
                if v.plugged is False:   # not this car (another one at a shared wallbox)
                    active = False
                ph_state = self._state(ids.get("phases"))
                ph = lp.phases_of(ph_state.state) if ph_state is not None else None
                charges, _days = proto.car(v.sub_id)
                # 0.10.3 (review): a plug sensor two cars share says "plugged in" for both: the charge is only this car's if its
                # state of charge rises (ChargeLog decides at the end; evcc's plugged state is per car and never shared)
                row = charges.step(now, active, c, pv, grid, counter, lambda v=v: self._charge_info(v, now), ph,
                                   soc=v.soc, shared=self._shares_plug(v), plugged=v.plugged,
                                   target=getattr(v.need, "target_soc", None) if v.need is not None else None,
                                   end_soc=None if v.soc_stale else v.soc,   # B1: the state when the charge ends
                                   cont=v.safety is not None)   # field 16.12.2026: the safety recharge continues the row before
                self._curve_step(v, now, proto, active, c, ph, charges.open is not None)   # 0.11.0: only written down
                if row is not None and charges.merged:
                    # field 16.12.2026: the safety recharge continued the row before - told and counted already. P1 (review
                    # 18.12.2026): unplugged before the target it is still a warning (no second "charge done")
                    merged_end = charges.last_end or {}
                    end = self._charge_end(merged_end)
                    if end["end"] == "interrupted":
                        v.done_pending.append((dict(row), merged_end.get("soc"), end))   # a copy: the key keeps this "cont"
                    row = None
                if row is not None:
                    self._count_sun(v, row, now)   # 0.11.0: local daily count for the rough sun class (sonnenklasse.py)
                if row is not None:   # 0.11.0: told in the next run ("charge done", with the switch), with the battery then;
                    # unplugged before the target: a warning, also without the switch (field 15.12.2026)
                    # B1 (review 15.12.2026): judged by the state when the charge ended (ChargeLog.last_end), not now
                    end_state = charges.last_end or {}
                    end = self._charge_end(end_state)
                    soc_told = end_state.get("soc") if end["end"] == "interrupted" else (None if v.soc_stale else v.soc)
                    v.done_pending.append((row, soc_told, end))
                busy = busy or row is not None or charges.open is not None
            windows = None
            if forecast:
                windows = next((x.horizon.get("sun_windows") for x in self.vehicles.values() if x.horizon), None) or []
            # The planning learns only the house load in the day from these windows (solar_deduct_kw); the forecast against the
            # surplus is for the display and the review, the daily factor (solar_factor) does not learn from them.
            done = proto.windows.step(now, windows, total, pv, grid, self._raw_solar_kwh,
                                      {"factor": self.solar_factor(), "deduct": round(self.solar_deduct_kw(), 2)})
            busy = busy or bool(done) or bool(proto.windows.active) or bool(proto.windows.pending)
            if busy:
                self._save_protokoll(now)
        except Exception as err:  # noqa: BLE001 - the log must never disturb Plugwhen
            _LOGGER.debug("Plugwhen: local log step failed: %s", err)

    def _protokoll_step(self, now: datetime) -> None:
        """In every run: measure, note the forecast of the coming departure and what happened today, trim once a day."""
        proto = getattr(self, "protokoll", None)
        if proto is None:
            return
        self._meter_step(now)
        try:
            changed = False
            for v in self.vehicles.values():
                _charges, days = proto.car(v.sub_id)
                sun = None
                if v.departure is not None and v.horizon:
                    day = v.departure.date()
                    sun = sum(float(w.get("sun_kwh") or 0.0) for w in v.horizon.get("sun_windows") or []
                              if (dt_util.parse_datetime(str(w.get("from") or "")) or now).date() == day) or None
                need = v.need_must.charge_kwh if v.need_must is not None else None
                changed |= days.forecast(now, v.departure, v.departure_source, v.plan.km_typical if v.plan else None, need, sun)
                odo = v.cfg.get(V_ODOMETER)
                # 0.10.2: the target the plan charges to (while plugged in, only with a need) goes with the unplugging into the
                # day's row, next to the state of charge then: "target reached at departure" for a next-trip wallbox (readiness.py)
                # N2: the state of charge at the unplugging only when it is fresh (some clouds report seldom after a charge):
                # older than DEPARTURE_SOC_MAX_AGE_S it is no measurement and the departure does not count
                fresh = v.soc if v.soc_age_s is not None and v.soc_age_s <= DEPARTURE_SOC_MAX_AGE_S else None
                changed |= days.actual(now, v.plugged, to_km(self._float(odo), self._unit(odo)) if odo else None, fresh,
                                       target_soc=v.need.target_soc if v.need else None,
                                       need_kwh=v.need.charge_kwh if v.need else None,
                                       departure=v.departure,   # the target stays with its departure (W1)
                                       shared_plug=self._shares_plug(v))   # N6: only the car that was at the wallbox
            if getattr(self, "_proto_trimmed", None) != now.date():
                self._proto_trimmed = now.date()
                proto.trim(now)
                changed = True
            if changed:
                self._save_protokoll(now)
        except Exception as err:  # noqa: BLE001 - the log must never disturb Plugwhen
            _LOGGER.debug("Plugwhen: local log (days) failed: %s", err)

    def _curve_step(self, v: Vehicle, now: datetime, proto: Any, active: bool, kw: float | None, phases: int | None,
                    charging: bool) -> None:
        """0.11.0, charge curve step 1 (ladekurve.py): the mean power per state-of-charge band, only written down (the planning
        does not use it, nothing is sent). The change of the state of charge counts from the state's own last change."""
        try:
            st = self._state(v.cfg.get(V_SOC))
            soc = None if v.soc_stale else self._float(v.cfg.get(V_SOC))
            soc_at = getattr(st, "last_changed", None) if st is not None else None
            curve = proto.curve(v.sub_id)
            # the flags (a look at the wallbox's entities) only where a band can come: from 79 % on, or while a piece runs
            needed = charging and (soc is None or soc >= 79.0 or curve.pc is not None)
            curve.step(now, active=active, kw=kw, soc=soc, soc_at=soc_at if isinstance(soc_at, datetime) else None,
                       phases=phases, flags=self._curve_flags(v) if needed else (), charging=charging,
                       capacity_kwh=v.cfg.get(V_CAPACITY))
        except Exception as err:  # noqa: BLE001 - the curve must never disturb the log or Plugwhen
            _LOGGER.debug("Plugwhen: charge curve step failed: %s", err)

    def _curve_flags(self, v: Vehicle) -> list[str]:
        """Why the charging power of this car may be artificially low now, or the data unclear (ladekurve.py): the guard holds
        the current below the wallbox's maximum ("guard"), Plugwhen's own current ("own_current"), lower by hand or app
        ("current_low"), a linked guard with a current that cannot be read ("guard_unknown"), sun mode or the mixed mode's sun
        state or evcc pv/minpv ("sun"), a shared wallbox or plug sensor ("shared"), a stale state of charge ("soc_stale")."""
        flags: list[str] = []
        if v.soc_stale:
            flags.append("soc_stale")
        if self._shares_plug(v) or set(self.wallboxes(v)) & self.shared_wallboxes():
            flags.append("shared")
        try:
            caps = self.wallbox_control(v) or {}
        except Exception:  # noqa: BLE001 - without the detection nothing is known about the current
            caps = {}
        mode = self._state(caps.get("mode"))
        if (caps.get("mode_sun") and mode is not None and str(mode.state) == str(caps["mode_sun"])) or (v.mix or {}).get("state") == "sun":
            flags.append("sun")
        elif v.cfg.get(V_EVCC_VEHICLE):
            lpi = loadpoint_index(self.evcc_state, v.cfg[V_EVCC_VEHICLE])
            if lpi is not None and str(lpi[1] or "") in ("pv", "minpv"):
                flags.append("sun")
        guard = bool(self.entry.options.get(O_WAECHTER))
        eid, top = caps.get("current"), la.amps_of(caps.get("current_max"))
        if not eid or top is None or caps.get("current_ambiguous"):
            if guard:
                flags.append("guard_unknown")
            return flags
        st = self._state(eid)
        cur = la.amps_of(st.state) if st is not None and st.state not in _BAD else None
        if cur is None:
            if guard:
                flags.append("guard_unknown")
        elif float(cur) < float(top) - 1e-6:   # strict: any value below the maximum (rather nothing than wrong)
            rec = (self._direct.get(v.sub_id) or {}).get(la.KEY)
            if isinstance(rec, dict) and rec.get("set") is not None and la.same(cur, rec["set"]):
                flags.append("own_current")
            elif caps.get("current_source") == "guard" or eid in self._guard_currents():
                flags.append("guard")
            else:
                flags.append("current_low")
        return flags

    def _shares_plug(self, v: Vehicle) -> bool:
        """N6 (0.10.3): is this car's plug sensor also set for another car (one wallbox, two cars)? Then "plugged in" does not
        say which of them is at the wallbox. evcc's plugged state is per car and never shared."""
        eid = v.cfg.get(V_PLUGGED)
        return bool(eid) and any(x is not v and x.cfg.get(V_PLUGGED) == eid for x in self.vehicles.values())

    def _save_protokoll(self, now: datetime) -> None:
        """At most one write in five minutes; a write stays scheduled, so Home Assistant writes it when it stops."""
        due = getattr(self, "_proto_due", None)
        if due is not None and now < due:
            return
        self._proto_due = now + timedelta(minutes=5)
        self._proto_store.async_delay_save(self.protokoll.to_dict, 300)

    def _count_sun(self, v: Vehicle, row: dict[str, Any], now: datetime) -> None:
        """0.11.0: a finished charge into the local daily count (sonnenklasse.py); runs without sharing too, stays local. Never
        disturbs the log of the other cars."""
        try:
            days = getattr(self, "_sun_days", None)
            if not isinstance(days, dict):
                days = self._sun_days = {}
            if sk.count_charge(days, v.sub_id, row, now):
                self._evcc_store.async_delay_save(self._evcc_data, 5)
        except Exception as err:  # noqa: BLE001 - the count must never stop the charge log
            _LOGGER.debug("Plugwhen: sun class count failed: %s", err)

    def sun_share(self, v: Vehicle) -> dict[str, Any]:
        """For the sensor 'Sun share charging': last charge, week, month; status no_measurement without a grid power sensor."""
        charges, _days = self.protokoll.car(v.sub_id)
        out = lp.sun_share(charges.rows, dt_util.now(), bool(self._meter_ids(v).get("grid")))
        out["windows"] = [{k: r.get(k) for k in ("d", "f", "t", "plan", "ist", "ratio", "pv", "house_kw", "cov")}
                          for r in self.protokoll.windows.rows[-5:]][::-1]
        out["log_days"] = self.protokoll.days_count(v.sub_id)
        o = self.entry.options   # L10: costs in € per charge and week, the same rule for every mode (kosten.py)
        out["costs"] = kosten.costs(charges.rows, dt_util.now(), o.get(O_ENERGY_PRICE), o.get(O_FEED_IN))
        try:   # 0.11.0: the charge curve (ladekurve.py), only to look at; no date, no clock time
            out["charge_curve"] = self.protokoll.curve(v.sub_id).view()
        except Exception:  # noqa: BLE001 - a display must never break the sensor
            out["charge_curve"] = None
        return out

    def wallbox_start(self, v: Vehicle) -> dict[str, Any] | None:
        """A wallbox with its own next-trip mode (variant trip) decides the start itself: the power it plans with, learned from its
        own starts, and when it will start for the coming departure. None for other wallboxes; `kw` None while too few charges
        are known (then everything stays as it was). Only shown: nothing is switched and no mode is changed with it."""
        if self.wallbox_control(v).get("variant") != "trip":
            return None
        charges, _days = self.protokoll.car(v.sub_id)
        learned = lp.trip_power(charges.rows, float(v.cfg.get(V_CHARGE_MAX, DEFAULT_CHARGE_MAX)))
        start = None
        if learned["kw"] and v.departure is not None and v.need is not None:
            start = lp.expected_start(v.departure, v.need.charge_kwh, learned["kw"])
        return {"assumed_kw": learned["kw"], "charges": learned["charges"], "needed": learned["needed"],
                "expected_start": start.isoformat() if start else None}

    def _note_wallbox_start(self, v: Vehicle) -> None:
        """The look-ahead gets the expected start of a next-trip wallbox per departure (`wallbox_start`) next to `latest_start`."""
        try:
            if not v.horizon or getattr(self, "protokoll", None) is None:
                return
            ws = self.wallbox_start(v)
            if not ws or not ws.get("assumed_kw"):
                return
            for d in v.horizon.get("days") or []:
                s = lp.expected_start(d.get("departure"), d.get("need_kwh"), ws["assumed_kw"]) if (d.get("need_kwh") or 0) >= 0.2 else None
                d["wallbox_start"] = s.isoformat() if s else None
        except Exception as err:  # noqa: BLE001 - only a display
            _LOGGER.debug("Plugwhen: wallbox start of %s not estimated: %s", v.name, err)

    # ---------- evcc (optional, read only) ----------

    def evcc_connection(self) -> tuple[str, str | None, str] | None:
        """(url, password, source) of evcc: Plugwhen's own setting, else the guard's, else None."""
        return evcc_connection(self.entry.options.get(O_EVCC_URL), self.entry.options.get(O_EVCC_PASSWORD), self._waechter_cfg())

    # ---------- trips from a calendar (optional) ----------

    async def _refresh_trips(self, v: Vehicle, now: datetime) -> None:
        """Read the car's calendar for the next 14 days. Kilometres: written in the event, else (if switched on) the route to the location
        from the Waze travel time integration, cached per destination. A failure keeps the last trips."""
        v.trips_at = now
        cal = v.cfg.get(V_CALENDAR)
        try:
            resp = await self.hass.services.async_call("calendar", "get_events", {"entity_id": cal, "start_date_time": now,
                                                       "end_date_time": now + timedelta(days=14)}, blocking=True, return_response=True)
            events = ((resp or {}).get(cal) or {}).get("events", [])
        except Exception as err:  # noqa: BLE001 - optional: without the calendar Plugwhen plans as before
            v.trips_error = err_text(err)
            _LOGGER.debug("Plugwhen: calendar %s not readable: %s", cal, err)
            return
        v.trips_error = None
        out = []
        for t in trips_from_events(events, now):
            route, why = (None, None) if t.get("km_given") else await self._route_km(t.get("location"), now)
            km, src = trip_km(t, route)
            out.append({**t, "departure": t["departure"].isoformat(), "km": km, "km_source": src,
                        "range_km": range_for_trip(km, v.reserve_km) if km else None,
                        "km_missing": km_missing(t, km, why)})   # new key (0.10.2): why there are no kilometres, else None
        v.trips = out

    async def _calendar_days(self, v: Vehicle, now: datetime) -> set:
        """The dates of the past events in the car's trip calendar (the learning period); empty without a calendar or on a failure."""
        cal = v.cfg.get(V_CALENDAR)
        if not cal:
            return set()
        try:
            resp = await self.hass.services.async_call("calendar", "get_events", {"entity_id": cal, "start_date_time": now - timedelta(days=HISTORY_DAYS),
                                                       "end_date_time": now}, blocking=True, return_response=True)
        except Exception as err:  # noqa: BLE001 - then nothing is left out, as before
            _LOGGER.debug("Plugwhen: calendar %s not readable for the learning: %s", cal, err)
            return set()
        return event_days(((resp or {}).get(cal) or {}).get("events", []), now.tzinfo, )

    async def _route_km(self, location: str | None, now: datetime) -> tuple[float | None, str | None]:
        """(one-way kilometres from home to `location`, None) from Waze travel time (only if switched on and installed), cached for a
        week; without kilometres (None, why): `no_location`, `route_off`, `not_found` (the address search had no hit) or `route_failed`."""
        if not location:
            return None, "no_location"
        if not self.entry.options.get(O_ROUTE_WAZE):
            return None, "route_off"
        hit = self._routes.get(location)
        if hit and hit.get("at") and now - datetime.fromisoformat(hit["at"]) < timedelta(days=7):
            return (hit["km"], None) if hit.get("km") else (None, "route_failed")
        if not self.hass.services.has_service("waze_travel_time", "get_travel_times"):
            return None, "route_off"
        dest = coordinates(location) or await self._geocode(location)   # Waze's own address search fails: coordinates work
        if dest is None:   # a remembered miss = no hit; otherwise OpenStreetMap could not be asked (tried again next time)
            return None, ("not_found" if geo_cached(self._geo.get(location), dt_util.utcnow())[0] == "miss" else "route_failed")
        try:
            resp = await self.hass.services.async_call("waze_travel_time", "get_travel_times", {
                "origin": "zone.home", "destination": dest, "region": waze_region(self.hass.config.country)},
                blocking=True, return_response=True)
            routes = (resp or {}).get("routes") or []
            km = round(min(float(r["distance"]) for r in routes if r.get("distance")), 1) if routes else None
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Plugwhen: route to %s not found: %s", location, err)
            return None, "route_failed"
        if km:
            self._routes[location] = {"km": km, "at": now.isoformat()}
            self._evcc_store.async_delay_save(self._evcc_data, 10)
            return km, None
        return None, "route_failed"

    async def _geocode(self, location: str) -> str | None:
        """Coordinates of a location text from OpenStreetMap (Nominatim), kept for good. Only the location goes there, not home.
        An address with door, staircase or floor ("Stiege 2") is not found as written: then the street alone, then postcode and
        town. A location found nowhere is not asked again for a week."""
        state, known = geo_cached(self._geo.get(location), dt_util.utcnow())   # keyed by the location text: a corrected one is asked at once
        if state == "hit":
            return known
        if state == "miss":
            return None
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        hit = None
        for i, query in enumerate(address_variants(location)):
            if i:
                await asyncio.sleep(1.1)   # OpenStreetMap asks for at most one request per second
            try:
                async with asyncio.timeout(10):
                    async with async_get_clientsession(self.hass).get(
                            "https://nominatim.openstreetmap.org/search", params={"q": query, "format": "json", "limit": "1"},
                            headers={"User-Agent": "Plugwhen (Home Assistant integration; github.com/mobilewhatelse/plugwhen)",
                                     "Accept-Language": self.hass.config.language or "en"}) as resp:
                        data = await resp.json(content_type=None) if resp.status == 200 else None
            except Exception as err:  # noqa: BLE001 - offline or slow: try again next time, nothing is remembered
                _LOGGER.debug("Plugwhen: location %s not found: %s", query, err)
                return None
            hit = parse_geocode(data)
            if hit:
                break
        self._geo[location] = hit or GEO_MISS + dt_util.utcnow().isoformat()
        self._evcc_store.async_delay_save(self._evcc_data, 10)
        return hit

    # ---------- voluntary usage statistics and feedback (rueckmeldung.py) ----------

    def setup_overview(self) -> dict[str, Any]:
        """What is set up, without names, entity ids or values: number of cars, modes, the integrations the entities come from."""
        from homeassistant.helpers import entity_registry as er

        reg = er.async_get(self.hass)
        ids: list[str] = []
        modes: dict[str, int] = {}
        control: dict[str, int] = {}
        for v in self.vehicles.values():
            ids += [x for k, x in v.cfg.items() if str(k).endswith("_entity") and isinstance(x, str)]
            modes[v.mode] = modes.get(v.mode, 0) + 1
            var = str(self.wallbox_control(v).get("variant") or "keine")
            control[var] = control.get(var, 0) + 1

        def platform(eid: str) -> str | None:
            ent = reg.async_get(eid)
            return ent.platform if ent else None

        o = self.entry.options
        return {
            "autos": len(self.vehicles), "betriebsarten": modes, "wallbox_steuerung": control,
            "herkunft": rm.herkunft(ids, platform),
            "evcc": any(v.cfg.get(V_EVCC_VEHICLE) for v in self.vehicles.values()) or bool(o.get(O_EVCC_URL)),
            "waechter": bool(o.get(O_WAECHTER)), "solarprognose": bool(o.get(O_SOLAR, True)), "waze": bool(o.get(O_ROUTE_WAZE)),
            "kalender": sum(1 for v in self.vehicles.values() if v.cfg.get(V_CALENDAR)),
            "vorrat": sum(1 for v in self.vehicles.values() if float(v.cfg.get(V_STOCK) or 0) > 0),
        }

    def _version(self) -> tuple[str, str]:
        from homeassistant.const import __version__ as ha_version
        from homeassistant.loader import async_get_loaded_integration

        try:
            ver = str(async_get_loaded_integration(self.hass, DOMAIN).version or "?")
        except Exception:  # noqa: BLE001
            ver = "?"
        return ver, ha_version

    def ask_usage_once(self) -> None:
        """An installation from before the question (set up without the last step of the assistant): ask once, in Settings >
        Repairs. Not again after an answer or after "ignore"."""
        from homeassistant.helpers import issue_registry as ir

        if rm.katalog_fassung(self.entry.options) > rm.katalog_fassung(self._usage):
            # agreed in the set-up: kept here as well (the options are only what the set-up and the settings dialog wrote)
            self._usage["katalog"] = rm.katalog_fassung(self.entry.options)
            self._evcc_store.async_delay_save(self._evcc_data, 1)
        if "share_usage" in self.entry.options:
            self._usage["gefragt"] = True   # answered in the set-up; a later change of the settings must not ask again
            return
        if self._usage.get("gefragt") or self.share_usage:
            return
        ir.async_create_issue(self.hass, DOMAIN, "share_usage_question", is_fixable=True, is_persistent=False,
                              severity=ir.IssueSeverity.WARNING, translation_key="share_usage_question")

    def katalog_ok(self) -> bool:
        """Was the consent given with the short text and the list of version KATALOG (set-up, question, switch turned on from
        0.10.1 on, or the note under Repairs confirmed)? Nothing sent depends on it yet; later fields will."""
        return rm.katalog_fassung(self.entry.options, self._usage) >= rm.KATALOG

    def agree_katalog(self) -> None:
        """Yes to the text with the list (set-up is kept by ask_usage_once; here the question, the switch, the note)."""
        if rm.katalog_fassung(self._usage) < rm.KATALOG:
            self._usage["katalog"] = rm.KATALOG
            self._evcc_store.async_delay_save(self._evcc_data, 1)

    def _ask_katalog(self) -> None:
        """Shared already before 0.10.1 (switch on, no version of the list kept): one quiet note under Repairs (no message, no
        pop-up). Until it is answered nothing changes in what is sent."""
        from homeassistant.helpers import issue_registry as ir

        want = rm.katalog_fehlt(self.share_usage, self.entry.options, self._usage)
        if want == self._katalog_asked:
            return
        self._katalog_asked = want
        if want:
            ir.async_create_issue(self.hass, DOMAIN, "share_usage_check", is_fixable=True, is_persistent=False,
                                  severity=ir.IssueSeverity.WARNING, translation_key="share_usage_check")
        else:
            ir.async_delete_issue(self.hass, DOMAIN, "share_usage_check")

    def confirm_katalog(self, share: bool) -> None:
        """Answer to the note under Repairs: keep sharing (version KATALOG agreed) or switch sharing off (the weekly data are then
        deleted like after switching off)."""
        if share:
            self.agree_katalog()
            self._ask_katalog()
            from homeassistant.helpers.dispatcher import async_dispatcher_send

            async_dispatcher_send(self.hass, self.signal)
        else:
            self.answer_usage(False)

    def answer_usage(self, share: bool) -> None:
        self.share_usage = bool(share)
        self._usage["gefragt"] = True
        if share:
            self._usage["katalog"] = rm.KATALOG   # the question shows the short text with the list
        self._evcc_store.async_delay_save(self._evcc_data, 1)
        self._ask_katalog()
        from homeassistant.helpers.dispatcher import async_dispatcher_send

        async_dispatcher_send(self.hass, self.signal)

    def _usage_step(self, now: datetime) -> None:
        """Weekly while the switch is on; once 'delete' after it was switched off. Runs in the background, never blocks."""
        self._ask_katalog()   # also while a report is under way: the note does not depend on it
        if self._usage_busy:
            return
        if not self.share_usage:
            self._usage.pop("wallbox", None)   # nothing kept that would not be sent
        old = rm.zu_loeschen(self._usage, self.share_usage)
        if old:   # the fixed id of older versions (once), or every monthly id after switching off
            if not rm.loeschen_faellig(self._usage, now):
                return   # the last try failed a short while ago: no request on every tick
            daten = rm.loeschen(DOMAIN, old)
        elif self.share_usage and rm.faellig(self._usage.get("gesendet"), now):
            ver, ha = self._version()
            daten = rm.statistik(DOMAIN, ver, ha, rm.kennung_fuer(self._usage, now), self.hass.config.country,
                                 self.hass.config.language, self.setup_overview(), rm.laeuft_seit(self._usage.get("seit"), now),
                                 self.usage_extras(now))
            _LOGGER.debug("Plugwhen: usage statistics to send: %s", daten)
        else:
            return
        self._usage_busy = True
        self.entry.async_create_background_task(self.hass, self._usage_send(daten, now), f"{DOMAIN} usage")

    async def _usage_send(self, daten: dict[str, Any], now: datetime) -> None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        try:
            ok = await rm.senden(async_get_clientsession(self.hass), rm.ZIEL_STATISTIK, daten)
            if daten.get("loeschen"):
                if ok:
                    rm.geloescht(self._usage, daten["kennung"])
            else:
                self._usage["gesendet"] = now.isoformat()   # sent or not: next try in a week
                if ok:
                    self._usage.pop("wallbox", None)        # counted afresh for the next week
            self._evcc_store.async_delay_save(self._evcc_data, 5)
        finally:
            self._usage_busy = False

    async def send_feedback(self, text: str, kontakt: str | None, mit_einrichtung: bool, bericht: dict | None = None) -> bool:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        if not str(text or "").strip():
            if bericht is None:
                return False
            text = "(Fehlerbericht)"   # the server needs a text; a report alone is fine
        ver, ha = self._version()
        daten = rm.rueckmeldung(DOMAIN, ver, ha, text, kontakt, self.setup_overview() if mit_einrichtung else None, bericht)
        return await rm.senden(async_get_clientsession(self.hass), rm.ZIEL_RUECKMELDUNG, daten)

    def _diag_action(self, v: Vehicle, now: datetime, text: str) -> None:
        from collections import deque

        self._diag_actions.setdefault(v.sub_id, deque(maxlen=10)).append(f"{dt_util.as_local(now).strftime('%d. %H:%M')} {text}")

    def build_report(self, now: datetime) -> dict[str, Any]:
        """The bug report (fehlerbericht.py): per car what it is set to and how the wallbox answers; never names or entity ids."""
        from homeassistant.helpers import entity_registry as er

        reg = er.async_get(self.hass)
        names = [self.hass.config.location_name or ""]
        autos: list[dict[str, Any]] = []
        for v in self.vehicles.values():
            names.append(v.name)
            a: dict[str, Any] = {"betriebsart": v.mode, "wallbox_steuerung": self.wallbox_control(v).get("variant") or "keine",
                                 "ladestand": v.soc, "ladestand_alter_min": round(v.soc_age_s / 60) if v.soc_age_s is not None else None,
                                 "ladestand_zu_alt": v.soc_stale, "angesteckt": v.plugged, "laedt": v.charging,
                                 "abfahrt": fb.rel_h(v.departure, now), "abfahrt_quelle": v.departure_source,
                                 "kapazitaet_kwh": v.cfg.get(V_CAPACITY), "verbrauch_kwh_km": round(v.consumption, 3),
                                 "verbrauch_quelle": v.consumption_source, "reserve_km": v.reserve_km}
            if v.weekly_full:
                a["volladen"] = weekly_text(v, now)
            if v.need:
                a["bedarf"] = (f"Ziel {v.need.target_soc:.0f} %, {v.need.charge_kwh:.1f} kWh laden, Quelle {v.need.source}"
                               + ("" if v.need.reachable else ", voller Akku reicht nicht ganz"))
            a["ladeplan"] = fb.windows_text(v.charge_plan, now)
            # the local log itself never goes into the report (clock times of departures and charges): only how many days it covers
            a["ladeprotokoll"] = fb.log_days_text(self.protokoll.days_count(v.sub_id) if getattr(self, "protokoll", None) else 0)
            if v.decision:
                a["entscheidung"] = f"{v.decision.action} ({v.decision.reason})"
            if v.evcc_live:
                a["evcc_live"] = v.evcc_live
            if self._diag_actions.get(v.sub_id):
                a["letzte_aktionen"] = list(self._diag_actions[v.sub_id])
            for key, eid in sorted(v.cfg.items()):
                if not (str(key).endswith("_entity") and isinstance(eid, str)):
                    continue
                st = self.hass.states.get(eid)
                if st is not None and st.attributes.get("friendly_name"):
                    names.append(str(st.attributes["friendly_name"]))
                ent = reg.async_get(eid)
                a[f"sensor_{key[:-7]}"] = fb.sensor_state(st, dt_util.utcnow()) + (f" ({ent.platform})" if ent else "")
            caps = self.wallbox_control(v)
            if caps.get("variant") == dn.VARIANT:   # 0.11.0: set-up and state of the wallbox driven by services, no names
                a["wallbox_dienst"] = dn.report(caps, self._svc_link(v), self._direct.get(v.sub_id))
            for role in ("mode", "start", "stop", "trip_time", "trip_energy"):
                eid = caps.get(role)
                if isinstance(eid, str):
                    ent = reg.async_get(eid)
                    txt = self.diag_calls.text(eid)
                    a[f"wallbox_{role}"] = (f"{ent.platform}: " if ent else "") + (txt or "noch kein Befehl")
                    st = self.hass.states.get(eid)
                    if st is not None:
                        opts = st.attributes.get("options")
                        now_text = fb.state_text(eid, st, now)
                        if opts:   # the options are free texts the names do not cover: in full only numbers and known words
                            words = ["Plugwhen", "wallbox", "evcc", *([ent.platform] if ent else []),
                                     *[p for p in str(self._wallbox_key_any(eid) or "").split("|") if p]]
                            now_text = fb.select_text(now_text, opts, words)
                        a[f"wallbox_{role}_jetzt"] = now_text
                    if "wallbox_geraet" not in a:
                        a["wallbox_geraet"] = self._wallbox_key_any(eid)
            if v.direct_last:
                d = v.direct_last
                a["letzte_wallbox_aktion"] = (f"{str(d.get('at', ''))[:16]} {d.get('mode')}: "
                                             + (f"Fehler {d['error']}" if d.get("error") else f"{len(d.get('done') or [])} gesetzt"))
            if v.evcc_write:
                e = v.evcc_write
                a["letzte_evcc_aktion"] = f"{str(e.get('at', ''))[:16]} {e.get('action')} {e.get('reason') or ''}".strip() + (
                    f" Fehler {e['error']}" if e.get("error") else "")
            for k, x in (("kalender_fehler", v.trips_error), ("verlauf_fehler", v.history_error)):
                if x:
                    a[k] = x
            autos.append(a)
        ver, ha = self._version()
        fehler = {"evcc": (self.evcc_info or {}).get("error")}
        overview = self.setup_overview()
        keep = ["Plugwhen", "wallbox", "evcc"] + [str(x) for x in overview.get("herkunft") or []]
        keep += [str(x.fleet_model) for x in self.vehicles.values() if x.fleet_model]
        keep += [p for a in autos for p in str(a.get("wallbox_geraet") or "").split("|") if p]
        return fb.bericht(ver, ha, overview, autos, list(self._diag_lines.lines), fehler, names, keep)

    def _evcc_data(self) -> dict[str, Any]:
        return {"written": self._written, "routes": self._routes, "direct": self._direct, "geo": self._geo, "usage": self._usage,
                "flotte": self._fleet, "nachrichten": getattr(self, "_news", {}),
                "rueckgabe": getattr(self, "_release_counts", {}), "sonne": getattr(self, "_sun_days", {})}

    # ---------- fleet values (flotte.py): trip days out, models in; only with sharing, never disturbs ----------

    def _car_model(self, v: Vehicle) -> str | None:
        """Maker and model of the device the state of charge belongs to (e.g. "mercedes-benz eqa 250+")."""
        from homeassistant.helpers import device_registry as dr, entity_registry as er

        ent = er.async_get(self.hass).async_get(v.cfg.get(V_SOC) or "")
        dev = dr.async_get(self.hass).async_get(ent.device_id) if ent and ent.device_id else None
        return flotte.model_name(dev.manufacturer, dev.model) if dev else None

    def _fleet_step(self, now: datetime) -> None:
        if not self.share_usage:
            if self._fleet.get("schluessel") or self._fleet.get("modelle"):   # switched off: forget key and models
                self._fleet = {"autos": self._fleet.get("autos", {})}
                self._evcc_store.async_delay_save(self._evcc_data, 5)
            return
        if self._fleet_busy or not flotte.due(self._fleet.get("at"), now):
            return
        if not any(v.records for v in self.vehicles.values()):
            return   # the history is not read yet: next run
        self._fleet_busy = True
        self.entry.async_create_background_task(self.hass, self._fleet_run(now), f"{DOMAIN} fleet")

    async def _fleet_run(self, now: datetime) -> None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        session = async_get_clientsession(self.hass)
        ver, _ha = self._version()
        headers = {"User-Agent": f"{DOMAIN}/{ver}"}
        try:
            cars = self._fleet.setdefault("autos", {})
            for v in self.vehicles.values():
                if not v.fleet_model or not v.records:
                    continue
                car = cars.setdefault(v.sub_id, {})
                after = None
                try:
                    after = datetime.fromisoformat(car["bis"]).date() if car.get("bis") else None
                except ValueError:
                    pass
                days, last = flotte.trip_days(v.records, v.fleet_model, float(v.cfg.get(V_CAPACITY) or 0) or 60.0, after, now.date())
                charges = flotte.charge_days(v.records, v.fleet_model, float(v.cfg.get(V_CAPACITY) or 0), after, now.date())
                parked = flotte.parked_days(v.records, v.fleet_model, float(v.cfg.get(V_CAPACITY) or 0) or 60.0, after, now.date())
                if days or charges or parked:   # parked days come exactly when there are no trip days
                    async with asyncio.timeout(15):
                        async with session.post(flotte.ZIEL_SENDEN, json=flotte.payload(days, not car.get("gemeldet"), charges, parked),
                                                headers=headers) as r:
                            if r.status != 200:
                                _LOGGER.debug("Plugwhen: fleet send answered %s", r.status)
                                continue   # service off or full: the same days again tomorrow
                            ans = await r.json(content_type=None)
                    if isinstance(ans, dict) and ans.get("schluessel"):
                        self._fleet["schluessel"], self._fleet["gueltig_bis"] = str(ans["schluessel"]), ans.get("gueltig_bis")
                    if isinstance(ans, dict) and isinstance(ans.get("modell"), dict):   # which model of its list the service took
                        self._fleet.setdefault("gruppe", {}).update({str(k): str(x) for k, x in ans["modell"].items() if x})
                    if days:   # the service counts a new car only with its first trip days
                        car["gemeldet"] = True
                if last is not None:
                    car["bis"] = last.isoformat()
            if self._fleet.get("schluessel"):
                async with asyncio.timeout(15):
                    async with session.get(flotte.ZIEL_MODELLE, headers=headers | {"X-Schluessel": self._fleet["schluessel"]}) as r:
                        if r.status == 200:
                            m = await r.json(content_type=None)
                            if isinstance(m, dict) and m.get("schema") == 1:
                                self._fleet["modelle"] = m
                        elif r.status in (401, 403):
                            self._fleet.pop("schluessel", None)   # expired: a new one comes with the next days sent
        except Exception as err:  # noqa: BLE001 - the fleet values must never disturb Plugwhen
            _LOGGER.debug("Plugwhen: fleet values: %s", err)
        finally:
            self._fleet["at"] = now.isoformat()   # sent or not: next try tomorrow
            self._fleet_busy = False
            self._evcc_store.async_delay_save(self._evcc_data, 5)

    # ---------- news tile (nachrichten.py, 0.11.0): a plain GET, chosen here, never disturbs ----------

    async def _news_needs(self) -> set[str]:
        """What is set up, for the `needs` of an entry (worked out here, never sent): wallbox, evcc, pv, battery."""
        has: set[str] = set()
        o = self.entry.options
        if any(self.wallboxes(v) or v.cfg.get(V_WALLBOX_SWITCH) or v.cfg.get(V_WALLBOX_CURRENT) for v in self.vehicles.values()):
            has.add("wallbox")
        if o.get(O_EVCC_URL) or any(v.cfg.get(V_EVCC_VEHICLE) for v in self.vehicles.values()):
            has.add("evcc")
        if o.get(O_PV_POWER):
            has.add("pv")
        try:   # the Energy dashboard: solar panels and a home battery
            from homeassistant.components.energy.data import async_get_manager

            manager = await async_get_manager(self.hass)
            kinds = {s.get("type") for s in (manager.data or {}).get("energy_sources", [])}
            has |= {"pv"} if "solar" in kinds else set()
            has |= {"battery"} if "battery" in kinds else set()
        except Exception:  # noqa: BLE001 - without the Energy dashboard: only what Plugwhen knows itself
            pass
        return has

    def _news_show(self, now: datetime) -> None:
        """Choose what to show today and keep the first showing per id (nachrichten.merken)."""
        today = dt_util.as_local(now).date()
        items, seen = self._news.get("items") or [], self._news.get("gesehen") or {}
        self.news_now = nachrichten.auswaehlen(items, today, DOMAIN, self._version()[0], self._news_has, self._lang(), seen)
        new = nachrichten.merken(seen, self.news_now, items, today)
        if new != seen:
            self._news["gesehen"] = new
            self._evcc_store.async_delay_save(self._evcc_data, 5)

    async def _news_step(self, now: datetime) -> None:
        if not self.news_on:
            return
        try:
            self._news_has = await self._news_needs()
            self._news_show(now)
        except Exception as err:  # noqa: BLE001 - news never disturb the planning
            _LOGGER.debug("Plugwhen: news: %s", err)
            self.news_now = []
        if not self._news_busy and nachrichten.faellig(self._news.get("at"), now):
            self._news_busy = True
            self.entry.async_create_background_task(self.hass, self._news_run(now), f"{DOMAIN} news")

    async def _news_run(self, now: datetime) -> None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        from homeassistant.helpers.dispatcher import async_dispatcher_send

        try:
            items = await nachrichten.abrufen(async_get_clientsession(self.hass))   # [] on any failure
            if self.news_on:   # switched off meanwhile: nothing kept
                self._news["items"] = items
                self._news_show(now)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Plugwhen: news: %s", err)
        finally:
            if self.news_on:   # switched off meanwhile: no time kept, on again fetches with the next cycle (review 05.12.2026, N4)
                self._news["at"] = now.isoformat()
            self._news_busy = False
            self._evcc_store.async_delay_save(self._evcc_data, 5)
        async_dispatcher_send(self.hass, self.signal)

    def set_news(self, on: bool) -> None:
        """The switch *News*: off = the news gone at once and nothing fetched; the first showings stay (no comeback)."""
        from homeassistant.helpers.dispatcher import async_dispatcher_send

        self.news_on = bool(on)
        if not on:
            self.news_now = []
            self._news = {"gesehen": self._news.get("gesehen") or {}}   # on again: fetched with the next cycle
            self._evcc_store.async_delay_save(self._evcc_data, 5)
        async_dispatcher_send(self.hass, self.signal)

    def news_attributes(self) -> dict[str, Any]:
        news = self.news_now if self.news_on else []
        return {"news": news, "news_card": nachrichten.karte(news)}

    def usage_extras(self, now: datetime) -> dict[str, Any] | None:
        """The extra values of the weekly statistics (only while sharing): condensed, rounded."""
        extra: dict[str, Any] = {}
        devices = direct_stats.summary(self._usage.get("wallbox") or {})
        if devices:
            extra["geraete"] = devices
        if la.SEND_RELEASE_COUNTS and self.share_usage:   # 0.11.0: only with "Share anonymous data" on, reason -> number
            week = la.release_week(getattr(self, "_release_counts", None), now)
            if week:
                extra["rueckgabe_gruende"] = week
        if sk.SEND_SUN_CLASS and self.share_usage:   # 0.11.0: one of three strings for 7 days, from 5 kWh measured on
            cls = sk.week_class(getattr(self, "_sun_days", None), now)
            if cls in sk.CLASSES:
                extra["sonnenanteil_klasse"] = cls
        return extra or None

    def fleet_info(self, v: Vehicle) -> dict[str, Any]:
        """For the sensor and the dashboard: is sharing on, which model, whether fleet values are in use."""
        models = self._fleet.get("modelle") if self.share_usage else None
        return {"sharing": self.share_usage, "model": v.fleet_model,
                "in_use": v.consumption_source in ("fleet_model", "fleet_all"), "cars": v.fleet_cars,
                "fetched": (models or {}).get("erzeugt")}

    def _trip_at(self, v: Vehicle, dep: datetime | None) -> dict[str, Any] | None:
        """The calendar trip departing at `dep` (same minute), if any."""
        if dep is None:
            return None
        for t in v.trips:
            d = dt_util.parse_datetime(t["departure"])
            if d is not None and abs((d - dep).total_seconds()) < 60:
                return t
        return None

    def _next_trip(self, v: Vehicle, now: datetime) -> dict[str, Any] | None:
        for t in v.trips:
            d = dt_util.parse_datetime(t["departure"])
            if d is not None and d > now:
                return t
        return None

    def _plan_for(self, v: Vehicle, dep: datetime | None, weekday: int) -> WeekdayPlan:
        """The weekday's learned plan; for a calendar trip with kilometres the trip decides the range."""
        p = v.model.plan(weekday)
        t = self._trip_at(v, dep)
        if t and t.get("range_km"):
            # reserve left after the trip: the trip's kilometres (the reserve is added to them); else the range with its margin
            # (never less than the trip with its margin, if the reserve is small)
            high = (max(float(t["km"]), float(t["range_km"]) - v.reserve_km) if self._need_mode(v) == MODE_PLUS and t.get("km")
                    else t["range_km"])
            p = replace(p, km_typical=t["km"], km_high=high, samples=max(p.samples, MIN_SAMPLES), home_charge_share=None)
        return p

    def _long_days(self, v: Vehicle, dep: datetime | None) -> bool:
        """The switch "Plan with the longest day" - a calendar trip with kilometres has no usual day: its range (with the margin of
        15 %) always counts, the switch off never takes the margin away (review 05.12.2026, A1/B1)."""
        t = self._trip_at(v, dep)
        return v.long_days or bool(t and t.get("range_km"))

    @staticmethod
    def _need_mode(v: Vehicle) -> str:
        """How the reserve counts: left after the trip (the default: trip plus reserve) or the least range at the departure."""
        return MODE_FLOOR if v.cfg.get(V_RESERVE_MODE, DEFAULT_RESERVE_MODE) == RESERVE_AT else MODE_PLUS

    # ---------- mode 'direct': Plugwhen controls the wallbox ----------

    def wallboxes(self, v: Vehicle) -> list[str]:
        """The energy counters of the car's wallboxes (its own field first, then the further ones)."""
        return wallbox_ids(v.cfg.get(V_WALLBOX_ENERGY), v.cfg.get(V_WALLBOX_MORE))

    def shared_wallboxes(self) -> set[str]:
        """Counters of wallboxes more than one car uses."""
        return shared({x.sub_id: self.wallboxes(x) for x in self.vehicles.values()})

    def wallbox_now(self, v: Vehicle) -> str | None:
        """The counter of the wallbox the car is at (the last one found rising), else its first one."""
        ids = self.wallboxes(v)
        return v.wallbox_active if v.wallbox_active in ids else (ids[0] if ids else None)

    def _car_energy(self, v: Vehicle, stats: dict[str, Any], soc: list[tuple[datetime, float | None]],
                    units: dict[str, str | None] | None = None) -> dict[datetime, float] | None:
        """Energy per hour into this car from its wallboxes (a shared wallbox counts only while the car's state of charge rose).
        `units`: the units of the statistics (`_stat_units`), else the units of the states."""
        ids = self.wallboxes(v)
        if not ids:
            return None
        changes = {}
        for wid in ids:
            unit = units[wid] if units and wid in units else self._unit(wid)
            changes[wid] = {dt_util.as_local(dt_util.utc_from_timestamp(r["start"])): to_kwh(float(r["change"]), unit)
                            for r in stats.get(wid, []) if r.get("change") is not None}
        return car_hourly(changes, self.shared_wallboxes(), soc_rise_hours(soc))

    def wallbox_control(self, v: Vehicle) -> dict[str, Any]:
        """What the car's wallbox offers, found on its device (the device of the wallbox it is at, the plug or charging sensor).
        The choice by hand per car (switch, charging current; L5) wins over the device - also for a wallbox without a device."""
        if dn.configured(v.cfg):   # 0.11.0: the type "service" (set by hand per car) wins over everything found on a device
            return dn.caps(v.cfg, v.cfg.get(V_WALLBOX_SWITCH) or None)
        from homeassistant.helpers import entity_registry as er

        def cand(eid: str, domain: str | None = None) -> dict[str, Any]:
            st = self.hass.states.get(eid)
            attrs = st.attributes if st else {}
            return {"entity_id": eid, "domain": domain or eid.split(".", 1)[0], "options": attrs.get("options"),
                    "unit": attrs.get("unit_of_measurement"), "min": attrs.get("min"), "max": attrs.get("max"), "step": attrs.get("step")}

        reg = er.async_get(self.hass)
        device = None
        for eid in (self.wallbox_now(v), v.cfg.get(V_CHARGING), v.cfg.get(V_PLUGGED)):
            ent = reg.async_get(eid or "")
            if ent is not None and ent.device_id:
                device = ent.device_id
                break
        found: dict[str, Any] = {"variant": None}
        if device is not None:
            cands = [cand(e.entity_id, e.domain) for e in er.async_entries_for_device(reg, device)]
            found = detect_wallbox(sorted(cands, key=lambda c: c["entity_id"]), self._guard_currents())
        sw, cur = v.cfg.get(V_WALLBOX_SWITCH), v.cfg.get(V_WALLBOX_CURRENT)
        return manual_caps(found, sw or None, cand(cur) if cur else None) if sw or cur else found

    def _guard_currents(self) -> set[str]:
        """The charging current entities the linked quarter-hour peak guard regulates (only read, V2): its devices are subentries
        (guard version 2) with `current_entity`; an older guard kept them in its options (`devices`). Empty without a guard."""
        try:
            wid = self.entry.options.get(O_WAECHTER)
            entry = self.hass.config_entries.async_get_entry(wid) if wid else None
            if entry is None:
                return set()
            datas = [getattr(sub, "data", None) or {} for sub in (getattr(entry, "subentries", None) or {}).values()]
            datas += [d for d in (getattr(entry, "options", None) or {}).get("devices") or [] if isinstance(d, dict)]
            return {str(d["current_entity"]) for d in datas if d.get("current_entity")}
        except Exception:  # noqa: BLE001 - only for finding the entity; never stops anything
            return set()

    def direct_offered(self, v: Vehicle, now: datetime) -> bool:
        """The mode 'direct' is offered once the wallbox can be controlled and the learn mode is through."""
        if not self.wallbox_control(v).get("variant"):
            return False
        return bool(self.entry.options.get(O_DIRECT_EARLY)) or self.switch_ready(v, now)["ready"]

    async def _set_entity(self, entity_id: str, value: Any) -> None:
        """Set a wallbox entity; while sharing also count how the wallbox follows (direct_stats.py)."""
        start = dt_util.utcnow()
        try:
            await self._call_entity(entity_id, value)
        except Exception as err:
            self.diag_calls.call(entity_id, (dt_util.utcnow() - start).total_seconds(), err)
            self._wallbox_reply(entity_id, False)
            raise
        self.diag_calls.call(entity_id, (dt_util.utcnow() - start).total_seconds())
        if value is not None and entity_id.split(".", 1)[0] in ("select", "time", "number"):
            self._watch_reply(entity_id, value)

    def _wallbox_key(self, entity_id: str) -> str | None:
        """Integration, model and firmware of the wallbox (never a name or serial), or None while not sharing."""
        if not self.share_usage:
            return None
        from homeassistant.helpers import device_registry as dr, entity_registry as er

        ent = er.async_get(self.hass).async_get(entity_id)
        dev = dr.async_get(self.hass).async_get(ent.device_id) if ent and ent.device_id else None
        return direct_stats.key(ent.platform if ent else None, dev.model if dev else None, dev.sw_version if dev else None)

    def _wallbox_key_any(self, entity_id: str) -> str:
        """Integration, model and firmware of the wallbox, also without sharing (only for the bug report)."""
        from homeassistant.helpers import device_registry as dr, entity_registry as er

        ent = er.async_get(self.hass).async_get(entity_id)
        dev = dr.async_get(self.hass).async_get(ent.device_id) if ent and ent.device_id else None
        return direct_stats.key(ent.platform if ent else None, dev.model if dev else None, dev.sw_version if dev else None)

    def _wallbox_reply(self, entity_id: str, ok: bool, seconds: float | None = None, k: str | None = None) -> None:
        self.diag_calls.reply(entity_id, ok, seconds)
        k = k or self._wallbox_key(entity_id)
        if k:
            direct_stats.record(self._usage.setdefault("wallbox", {}), k, ok, seconds)
            self._evcc_store.async_delay_save(self._evcc_data, 30)

    def _watch_reply(self, entity_id: str, value: Any) -> None:
        """Wait (without blocking) until the entity shows `value`: the time counts; nothing within REPLY_S counts as not taken."""
        old = self._watches.pop(entity_id, None)
        if old:   # a newer command to the same entity: the open watch ends without counting
            old()
        k = self._wallbox_key(entity_id)
        if not k:
            return
        start = dt_util.utcnow()
        unsubs: list = []

        def cancel() -> None:
            for u in unsubs:
                u()
            unsubs.clear()

        def same(state: Any) -> bool:
            if str(state) in (str(value), f"{value}.0", f"{value}:00"):
                return True
            try:
                return abs(float(state) - float(value)) < 1e-6
            except (TypeError, ValueError):
                return False

        def finish(ok: bool) -> None:
            if not unsubs:
                return
            cancel()
            if self._watches.get(entity_id) is cancel:
                self._watches.pop(entity_id, None)
            self._wallbox_reply(entity_id, ok, (dt_util.utcnow() - start).total_seconds() if ok else None, k)

        @callback
        def changed(event) -> None:
            new = event.data.get("new_state")
            if new is not None and same(new.state):
                finish(True)

        st = self.hass.states.get(entity_id)
        if st is not None and same(st.state):   # already there when the call returned
            self._wallbox_reply(entity_id, True, (dt_util.utcnow() - start).total_seconds(), k)
            return
        @callback
        def too_late(_now) -> None:   # a callback: runs in the event loop, not in a worker thread
            finish(False)

        unsubs.append(async_track_state_change_event(self.hass, [entity_id], changed))
        unsubs.append(async_call_later(self.hass, direct_stats.REPLY_S, too_late))
        self._watches[entity_id] = cancel

    async def _call_entity(self, entity_id: str, value: Any) -> None:
        domain = entity_id.split(".", 1)[0]
        if domain == "select":
            await self.hass.services.async_call("select", "select_option", {"entity_id": entity_id, "option": value}, blocking=True)
        elif domain == "time":
            await self.hass.services.async_call("time", "set_value", {"entity_id": entity_id, "time": value}, blocking=True)
        elif domain == "number":
            await self.hass.services.async_call("number", "set_value", {"entity_id": entity_id, "value": value}, blocking=True)
        elif domain == "button":
            await self.hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)
        elif domain in ("switch", "input_boolean"):   # a generic wallbox (L5): on/off
            await self.hass.services.async_call(domain, "turn_on" if value == "on" else "turn_off", {"entity_id": entity_id},
                                                blocking=True)
        elif domain == "input_number":   # a charging current chosen by hand (L6)
            await self.hass.services.async_call("input_number", "set_value", {"entity_id": entity_id, "value": value}, blocking=True)
        elif domain == "input_select":
            await self.hass.services.async_call("input_select", "select_option", {"entity_id": entity_id, "option": value},
                                                blocking=True)

    async def _own(self, v: Vehicle, entity_id: str, wanted: Any, now: datetime | None = None, force: bool = False) -> str | None:
        """Set `entity_id` to `wanted` (None = give back) - only what Plugwhen set itself is changed back.

        * A wallbox that is not reachable (unavailable, e.g. the Wi-Fi restarts at night) is left alone and nothing is
          forgotten: its state says nothing, and a command would go nowhere.
        * A value Plugwhen set that never showed up (a slow wallbox over the cloud) is waited for (OWN_GRACE_S), then sent again.
        * A value that did show up and is different now was changed by the user: Plugwhen keeps its hands off until the
          coming departure (`force` = the safety check's "charge now" overrides that: the car must be charged)."""
        now = now or dt_util.now()
        mine = self._direct.setdefault(v.sub_id, {})
        st = self.hass.states.get(entity_id)
        if st is None or st.state in _BAD:
            return None
        current = st.state
        rec = mine.get(entity_id, {})
        if rec.get("user"):   # changed by hand: left alone until the departure it was changed before
            until = dt_util.parse_datetime(str(rec.get("until") or ""))
            if not (wanted is None or force or until is None or now >= until):
                return None
            mine.pop(entity_id, None)
            rec = {}
            if wanted is None:
                return None   # nothing of Plugwhen's left to give back
        orig = rec.get("orig") if rec.get("orig") not in _BAD else None
        set_by_us = rec.get("set")
        seen = rec.get("seen", "at" not in rec)   # records of earlier versions count as seen
        if set_by_us is not None and current == set_by_us and not seen:
            rec["seen"] = seen = True
        if wanted is not None and set_by_us is not None and current != set_by_us and not seen:
            at = dt_util.parse_datetime(str(rec.get("at") or ""))
            if at is not None and (now - at).total_seconds() < OWN_GRACE_S:
                return None   # our command is not visible yet
            set_by_us = None   # it never arrived: send again
        action, value = next_action(current, wanted, set_by_us, orig)
        if action is None:
            if value == "user_changed" and not force:
                until = v.departure if v.departure is not None and v.departure > now else now + timedelta(hours=24)
                mine[entity_id] = {"user": True, "until": until.isoformat()}
                self._diag_action(v, now, f"{entity_id} von Hand auf {current} gestellt: bleibt so bis zur Abfahrt")
                self._evcc_store.async_delay_save(self._evcc_data, 5)
                return None
            if value == "user_changed":   # the safety check takes over what the user set
                action, value, orig = "set", wanted, None
            else:
                if wanted is None and rec:
                    mine.pop(entity_id, None)   # nothing left to give back
                return None
        await self._set_entity(entity_id, value)
        if action == "set":
            mine[entity_id] = {"set": value, "orig": orig if orig is not None else current, "at": now.isoformat(), "seen": False}
        else:
            mine.pop(entity_id, None)
        return f"{entity_id}={value}"

    async def _evcc_loadpoint_mode(self, v: Vehicle, wanted: str | None) -> str | None:
        """Set evcc's mode of the car's loadpoint (mode 'direct': off, so evcc does not regulate the same wallbox); give it back
        afterwards - only what Plugwhen set itself."""
        key, conn = v.cfg.get(V_EVCC_VEHICLE), self.evcc_connection()
        lp = loadpoint_index(self.evcc_state, key) if key and self.evcc_state is not None else None
        mine = self._direct.setdefault(v.sub_id, {})
        rec = mine.get("evcc_loadpoint", {})
        if lp is None or conn is None:
            return None
        action, value = next_action(lp[1], wanted, rec.get("set"), rec.get("orig"))
        if action is None:
            if value == "user_changed" or (wanted is None and rec):
                mine.pop("evcc_loadpoint", None)
            return None
        await EvccClient(self.evcc_session(), conn[0], conn[1]).set_loadpoint_mode(lp[0], value)
        note_loadpoint_mode(self.evcc_state, lp[0], value)   # evcc is read again only at the next run
        if action == "set":
            mine["evcc_loadpoint"] = {"set": value, "orig": rec.get("orig", lp[1])}
        else:
            mine.pop("evcc_loadpoint", None)
        return f"evcc loadpoint {lp[0]}={value}"

    @staticmethod
    def _trip_target(v: Vehicle) -> tuple[float | None, datetime | None]:
        """(energy, departure) for a next-trip wallbox. A charge ahead cut to what fits: the wallbox gets the whole wish and
        charges as much as it can; charged the evening before: by that departure."""
        a = v.ahead or {}
        if a.get("sun_first") in ("sun", "late_grid") and a.get("trip_kwh") is not None:
            want = float(a["trip_kwh"])   # 0.11.0: must and the allowed comfort grid only, the sun comes through the sun mode
        else:
            want = a.get("wanted_kwh") or (v.need.charge_kwh if v.need else None)
        by = dt_util.parse_datetime(str((v.pre_evening or {}).get("by") or "")) or v.departure
        return want, by

    @staticmethod
    def _kernel_target(v: Vehicle) -> tuple[float | None, datetime | None, float | None]:
        """(wish, departure, energy for the departure) for a wallbox without next trip (mode, buttons, switch). Review 01.12.2026,
        fund 3: the safety net at the latest start is computed for what the departure needs (`need_must`; charged the evening
        before: that need), not for the whole wish of a fill for several days; without a state of charge there is nothing to
        charge for (as 0.10.2: the need would count the whole target)."""
        want, by = Plugwhen._trip_target(v)
        if v.soc is None:
            return None, by, None
        base = v.need if v.pre_evening or v.need_must is None else v.need_must
        must = base.charge_kwh if base is not None else None
        if must is not None and want is not None:
            must = min(float(must), float(want))
        return want, by, must

    @staticmethod
    def _trip_lead(v: Vehicle, mine: dict[str, Any], in_trip: bool = True) -> int:
        """The start lead (minutes) the departure goes to the wallbox earlier by. Once the car charges in next trip in this
        plug-in it stays as written: the wallbox does not move a running start, and every new time only makes it stop and plan
        again. A charge in the sun or grid mode of the mixed mode (`in_trip` False) does not keep it (review 01.12.2026: a noon
        with sun froze the lead for the night). Unplugging (or no trip ahead) lets it be computed again."""
        if v.plugged is False:
            mine.pop("lead_hold", None)
        if v.charging and in_trip:
            mine["lead_hold"] = True
        if mine.get("lead_hold") and "lead_min" in mine:
            return int(mine["lead_min"])
        mine["lead_min"] = int((v.throttle or {}).get("lead_min") or 0)
        return mine["lead_min"]

    def _guard_view(self, now: datetime) -> dict[str, Any] | None:
        """What the chosen quarter-hour peak guard shows about throttling ahead, read from its entities (never a service): its
        mode and reserve (status sensor), the switch "throttle ahead by forecast", its pause and its risk windows (forecast peak
        sensor). None without a guard chosen, or one that is gone or disabled."""
        wid = self.entry.options.get(O_WAECHTER)
        entry = self.hass.config_entries.async_get_entry(wid) if wid else None
        if entry is None or getattr(entry, "disabled_by", None):
            return None
        from homeassistant.helpers import entity_registry as er

        ents = {(e.domain, str(e.unique_id or "")): e.entity_id for e in er.async_entries_for_config_entry(er.async_get(self.hass), wid)}

        def state(domain: str, key: str):
            st = self.hass.states.get(ents.get((domain, f"{wid}_{key}"), ""))
            return None if st is None or st.state in _BAD else st

        status, switch, peak, pause = state("sensor", "status"), state("switch", "predictive"), state("sensor", "forecast_peak"), state("select", "pause")
        st = dict(status.attributes) if status else {}
        until = dt_util.parse_datetime(str((pause.attributes if pause else {}).get("pause_until") or ""))
        try:
            reserve_now = float(st.get("forecast_reserve_kw") or 0.0)
        except (TypeError, ValueError):
            reserve_now = 0.0
        predictive = switch.state == "on" if switch else st.get("predictive") if isinstance(st.get("predictive"), bool) else None
        return {
            "linked": True,
            "mode": st.get("mode"),
            "predictive": predictive,
            # its pause select, or (a newer guard) the status attribute paused
            "paused": (until is not None and now < until) or st.get("paused") is True,
            "windows": (peak.attributes if peak else {}).get("windows") or [],
            "reserve_now_kw": reserve_now,
            # a newer guard (branch reserve-plan) writes its reserve per quarter hour itself; None for an older one
            "reserve_plan": st.get("reserve_plan"),
            "reserve_plan_computed_at": st.get("reserve_plan_computed_at"),
            # guard 0.16.0 and later: the wallboxes it holds paused as its last measure (names of its devices)
            "paused_by_guard": [str(x) for x in st.get("paused_by_guard") or [] if x],
            # the devices it intervenes at now (names); None when its status does not say (review round 3, W2)
            "interventions": st.get("interventions") if isinstance(st.get("interventions"), list) else None,
            # its status (locked, observing, intervening ...), round 4 (W2-1)
            "status": status.state if status else None,
        }

    def _guard_paused_box(self, caps: dict[str, Any], now: datetime) -> bool:
        """Review W4: the linked guard holds this box paused with the same service Plugwhen stops it with (a device of the guard
        whose pause service is Plugwhen's stop service, named in its status attribute `paused_by_guard`). Only read; False
        without a guard, on any doubt or error, so without a guard everything stays as before."""
        try:
            stop = caps.get("service_stop")
            names = set(((self._guard_view(now) or {}).get("paused_by_guard")) or []) if stop else set()
            if not names:
                return False
            entry = self.hass.config_entries.async_get_entry(self.entry.options.get(O_WAECHTER))
            datas = [getattr(sub, "data", None) or {} for sub in (getattr(entry, "subentries", None) or {}).values()]
            return any(d.get("service_pause") == stop and str(d.get("name") or "") in names for d in datas)
        except Exception:  # noqa: BLE001 - only a check before the give-back; never stops anything
            return False

    def _guard_holds_box(self, caps: dict[str, Any], now: datetime) -> bool | None:
        """Review round 3, W2: the linked guard intervenes at this box driven by services now (its status attribute
        `interventions` and its devices; only read). None on any doubt (no guard view, an older guard, an error)."""
        try:
            view = self._guard_view(now)
            if view is None:
                return None
            entry = self.hass.config_entries.async_get_entry(self.entry.options.get(O_WAECHTER))
            datas = [getattr(sub, "data", None) or {} for sub in (getattr(entry, "subentries", None) or {}).values()]
            return dn.guard_holds(view.get("interventions"), datas, caps.get("service_current"), view.get("mode"),
                                  bool(view.get("paused")), view.get("status"))
        except Exception:  # noqa: BLE001 - only a check before a repetition; never stops anything
            return None

    def _throttle_step(self, v: Vehicle, now: datetime, load: list[dict[str, Any]] | None, target_kw: float | None,
                       others: dict[datetime, float] | None) -> None:
        """The start lead for an expected throttling (vorhalt.py) in the mode direct: the guard holds the wallbox lower than the
        power its latest start is computed with - next trip, and (review 01.12.2026, fund 3) the safety net of mode, buttons and
        switch at a wallbox one car uses. Only shown on the dashboard and used in `_direct_step`; an error leaves the lead at 0
        and never stops the plan."""
        v.throttle = {"lead_min": 0, "p_eff_kw": None, "reason": "not_used", "source": None}
        try:
            variant = self.wallbox_control(v).get("variant") if v.mode == "direct" else None
            if variant not in ("trip", "mode", "buttons", "switch", dn.VARIANT) or (variant != "trip" and not self._kernel_applies(v)):
                return
            if self.pause.active(now):
                v.throttle["reason"] = "paused"
                return
            if variant == "trip":
                want, by = self._trip_target(v)
            else:
                _wish, by, want = self._kernel_target(v)
            if trip_settings(want, by, now, None) is None:
                v.throttle["reason"] = "no_trip"
                return
            eff = self.efficiency_of(v)   # the wallbox plans the energy it is given at its full power: in the battery want * eff
            v.throttle = throttle_lead(
                float(want) * eff, by, now, float(v.cfg.get(V_CHARGE_MAX, DEFAULT_CHARGE_MAX)), eff, guard=self._guard_view(now),
                load=load, target_kw=target_kw, windows=(v.charge_plan or {}).get("windows"), others=others)
        except Exception as err:  # noqa: BLE001 - an estimate must never stop the planner
            v.throttle = {"lead_min": 0, "p_eff_kw": None, "reason": "error", "source": None}
            _LOGGER.debug("Plugwhen: start lead of %s not computed: %s", v.name, err)

    def _mix_applies(self, v: Vehicle, caps: dict[str, Any]) -> bool:
        """The mixed mode (0.11.0) runs for a next-trip wallbox with the switch on, and only at a wallbox one car uses (two cars
        would switch the same mode against each other)."""
        if not v.mix_mode or not caps.get("mode_trip") or not caps.get("mode_sun"):
            return False
        return self._kernel_applies(v)

    def _kernel_applies(self, v: Vehicle) -> bool:
        """The execution core (minimum time, a window ends at its end, the timer, the safety net) runs only at a wallbox one car
        uses (KONZEPT_ALLE_WALLBOXEN question 7): two cars would switch the same wallbox against each other. For mode and
        buttons there is no switch (question 6), for next trip the switch "mixed mode" (`_mix_applies`)."""
        cars = getattr(self, "vehicles", None) or {}
        return not (set(self.wallboxes(v)) & shared({x.sub_id: self.wallboxes(x) for x in cars.values()}))

    def _mix_expected_start(self, v: Vehicle) -> datetime | None:
        """When the wallbox is expected to start by itself for the coming departure (learned, `wallbox_start`), else None."""
        try:
            ws = self.wallbox_start(v)
            return dt_util.parse_datetime(str(ws["expected_start"])) if ws and ws.get("expected_start") else None
        except Exception:  # noqa: BLE001 - only makes the safety net earlier; without it the latest start counts
            return None

    def _mix_step(self, v: Vehicle, caps: dict[str, Any], mine: dict[str, Any], now: datetime, trip_due: bool,
                  want: float | None, by: datetime | None, lead: int) -> str | None:
        """The mode the mixed mode wants now (mischbetrieb.py), and the attribute `mix`. None: nothing to change (the wallbox is
        not reachable - nothing is forgotten, a latest start that passed meanwhile is made up for at the next run)."""
        state = self._kind_step(v, caps, mine, now, trip_due, want, by, lead)
        if state is None:
            return None
        if state == "off":
            return caps.get("mode_sun")
        return caps.get(mb.MODE_KEY[state]) or caps.get("mode_trip")

    def _kind_step(self, v: Vehicle, caps: dict[str, Any], mine: dict[str, Any], now: datetime, trip_due: bool,
                   want: float | None, by: datetime | None, lead: int = 0, must: float | None = None) -> str | None:
        """The state of the execution core now (sun, grid, net, base, off; mischbetrieb.py) for every variant of the mode direct,
        and the attribute `mix`. Next trip only (`trip`): the start lead, the learned start and "the wallbox charges in next trip
        by itself". mode/buttons (L3, L4): the latest start at the real departure, the safety net in the grid mode or with start.
        None: the mode select is not reachable - nothing is forgotten, a latest start that passed is made up for at the next run.
        `must` (mode/buttons/switch, review fund 3): the energy for the departure - the latest start is computed for it, and the
        safety net ends once it is in (`mischbetrieb.net_limit`)."""
        variant = caps.get("variant")
        trip = variant == "trip"
        if trip:
            modes = {"sun": caps.get("mode_sun"), "grid": caps.get("mode_grid"), "trip": caps.get("mode_trip")}
        elif variant == "mode":
            modes = {"sun": caps.get("mode_sun"), "grid": caps.get("mode_grid"), "trip": caps.get("mode_grid")}
        else:   # start/stop or a switch: no mode names, the texts show "Start"
            modes = {"sun": None, "grid": "Start", "trip": "Start"}
        watch = caps.get("mode") if variant in ("trip", "mode") else caps.get("switch")   # buttons have no state to read
        st = self.hass.states.get(watch) if watch else None
        if watch and (st is None or st.state in _BAD):
            v.mix = mb.view(mine, str(mine.get("mix_state") or "base"), now, None, v.charge_plan, modes)
            return None
        plan = v.charge_plan or {}
        dep_w = mb.departure_written(by, lead, now) if trip_due else None
        flip_kwh = want if trip else must
        # review fund 1: a current left lower on the wallbox (not Plugwhen's own) charges with less than the car's power
        flip = mb.flip_at(dep_w, flip_kwh, self._charge_kw(v, caps, now), self._mix_expected_start(v) if trip else None)
        wb = self.wallbox_now(v)
        counter = to_kwh(self._float(wb), self._unit(wb)) if wb else None
        if v.plugged is False:   # unplugged: the memory goes, the base setting (next trip) until the car is back
            mb.clear(mine)
            state = "base" if trip_due else "off"
        else:
            mb.release(mine, now)   # the one way ends at the departure it was set for (the car may stay plugged in)
            # review fund 5: a charge in next trip at noon in Plugwhen's own base setting is the sun's surplus, no one way
            surplus = trip and mb.trip_surplus(mine.get("mix_state"), getattr(v, "sun_kw_now", None), now, flip)
            ask = {"trip_due": trip_due, "charging": bool(v.charging), "wb_mode": st.state if trip else None,
                   "mode_trip": caps.get("mode_trip") if trip else None, "now": now, "kind": quarter_kind(plan, now),
                   "bonus": bool(getattr(v, "weekly_bonus", False)) and variant in ("trip", "mode")}
            # mode/buttons: a planned quarter hour runs whatever the status says, as in V1 (only "cannot make it" counts)
            status = plan.get("status") if trip or plan.get("status") == "infeasible" else "planned"
            state, _why = mb.wanted_mode(mix_net=bool(mine.get("mix_net")), flip=flip, status=status, surplus=surplus, **ask)
            if not trip and mb.net_limit(mine, state, energy_kwh=flip_kwh, counter=counter, must_kwh=must):
                # review fund 3: the safety net has charged what the departure needs - the plan's windows count again
                state, _why = mb.wanted_mode(mix_net=False, flip=None, status="planned", **ask)
            until = mb.kind_until(plan, now)
            if state == "sun" and until is None:   # the sun bonus (G): one quarter hour at a time, decided again at its end
                until = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0) + mb.QUARTER
            # review B3: a grid window ends once the energy planned for it is in (wallbox counter, else the state of charge)
            state = mb.grid_window(mine, state, now, plan, until, counter=counter, soc=v.soc,
                                   capacity=float(v.cfg.get(V_CAPACITY) or 60.0), efficiency=self.efficiency_of(v))
            state = mb.settle(mine, state, now, until, dep=by, ended=bool(mine.get("mix_grid_done")))
        v.mix = mb.view(mine, state, now, flip, plan, modes)
        return state

    def _kernel_switched(self, v: Vehicle, mine: dict[str, Any], now: datetime) -> None:
        """Plugwhen wrote the wallbox: the minimum time to the next switch counts from here."""
        mine["mix_switched"] = now.isoformat()
        if v.mix:
            v.mix["dwell_until"] = (now + mb.MIN_DWELL).isoformat()

    def _mix_schedule(self, now: datetime) -> None:
        """While a car is in a sun or grid quarter hour of the mixed mode, run again right after the next quarter-hour border (2 s
        later): a window must not end up to five minutes late (in a grid window up to ~0.9 kWh more from the grid)."""
        active = any((v.mix or {}).get("state") in ("sun", "grid") for v in self.vehicles.values())
        unsub = getattr(self, "_unsub_mix", None)
        if not active:
            if unsub:
                unsub()
            self._unsub_mix, self._mix_at = None, None
            return
        border = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0) + timedelta(minutes=15, seconds=2)
        if unsub and getattr(self, "_mix_at", None) == border:
            return
        if unsub:
            unsub()
        self._mix_at = border
        self._unsub_mix = async_call_later(self.hass, max(1.0, (border - now).total_seconds()), self._mix_tick)

    async def _mix_tick(self, _now: datetime) -> None:
        self._unsub_mix, self._mix_at = None, None
        now = dt_util.now()
        self._compute(None, now)
        async_dispatcher_send(self.hass, self.signal)
        await self._send_and_act(now)

    def _amps_allowed(self, v: Vehicle, caps: dict[str, Any]) -> bool:
        """May Plugwhen set the charging current at all (H 3 step 1)? The switch "charging current to plan" is on, the wallbox has
        one sure current setting (one candidate, or the guard's) with a known maximum, the car is plugged in and the wallbox is
        not shared (two cars would set the same current against each other)."""
        if not v.current_plan or not caps.get("current") or caps.get("current_ambiguous") or caps.get("current_max") is None:
            return False
        if v.plugged is False:
            return False
        cars = getattr(self, "vehicles", None) or {}
        return not (set(self.wallboxes(v)) & shared({x.sub_id: self.wallboxes(x) for x in cars.values()}))

    def _amps_phases(self, v: Vehicle, caps: dict[str, Any], now: datetime) -> int:
        """The phases the car charges on: the wallbox's phase sensor, else from the car's power and the wallbox's maximum."""
        try:
            eid = self._meter_ids(v, now).get("phases")
            st = self.hass.states.get(eid) if eid else None
            n = lp.phases_of(st.state) if st is not None and st.state not in _BAD else None
        except Exception:  # noqa: BLE001 - only an estimate
            n = None
        return n or la.phases_guess(float(v.cfg.get(V_CHARGE_MAX, DEFAULT_CHARGE_MAX)), caps.get("current_max"))

    async def _amps_step(self, v: Vehicle, caps: dict[str, Any], now: datetime, active: bool, amps: Any = None,
                         hold: bool = False) -> str | None:
        """Set the charging current to the planned power (`active`: Plugwhen lets the wallbox charge from the grid itself now), or
        give back what Plugwhen set (ladestrom.py, H). Only what Plugwhen set itself is given back, never guessed; a wallbox that
        is not reachable keeps everything for later. `amps`: this current instead of the planned power (L11, the minimum). `hold`: a
        pause gives it back (only the noted reason)."""
        if caps.get("current_kind") == "service":   # a failsafe fall-back is no change from outside (dienst.py)
            await self._svc_failsafe(v, caps, now)
        rec = (self._direct.get(v.sub_id) or {}).get(la.KEY)
        if not isinstance(rec, dict):
            rec = None
        if not active and rec is None:
            v.amps = la.view_released((self._direct.get(v.sub_id) or {}).get("amps_last"), now)
            return None
        mine = self._direct.setdefault(v.sub_id, {})
        eid = (rec or {}).get("entity") or caps.get("current")   # given back to the entity it was written to
        if not eid:
            mine.pop(la.KEY, None)
            v.amps = None
            return None
        st = self.hass.states.get(eid)
        current = st.state if st is not None and st.state not in _BAD else None
        plan = v.charge_plan or {}
        a = None
        if active and current is not None:
            q = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
            p_kw = (plan.get("quarters") or {}).get(q)
            steps = None
            if caps.get("current_kind") == "select":
                opts = caps.get("current_options") or (st.attributes.get("options") if st is not None else None) or []
                steps = [x for x in (la.amps_of(o) for o in opts) if x is not None]
            a = (amps if amps is not None
                 else la.amps_for(p_kw, self._amps_phases(v, caps, now), caps.get("current_min"), caps["current_max"], steps))
        work = dict(rec or {})
        action, value = la.decide(work, active=active, a=a, current=current, current_max=caps.get("current_max"), now=now,
                                  window_until=mb.kind_until(plan, now) if active else None)
        if action in ("restore", "drop") or (action is None and value == "nothing"):
            if action == "restore":
                await self._write_amps(v, eid, caps, st, value, now, hold=False)
                reason = self._amps_release_reason(v, caps, hold)
                mine["amps_last"] = {"entity": eid, "a": value, "at": now.isoformat(), "reason": reason}
                self._diag_action(v, now, f"Ladestrom {value} A zurückgegeben, Grund: {reason}")
                self._count_release(reason, now)
                _LOGGER.info("Plugwhen: charging current given back (%s A), reason: %s", value, reason)
            mine.pop(la.KEY, None)
            v.amps = la.view_released(mine.get("amps_last"), now)
            return f"{eid}={value}" if action == "restore" else None
        if action is None:   # nothing to write: keep what changed in the memory (seen, hands off, the window's end)
            if rec is not None:
                mine[la.KEY] = work
            v.amps = la.view(work if rec is not None else None, value, eid)
            return None
        if not await self._write_amps(v, eid, caps, st, value, now):
            v.amps = la.view(rec, "no_entry", eid)
            return None
        work.update({"entity": eid, "set": value, "at": now.isoformat(), "seen": False})
        if caps.get("current_kind") == "service":   # for the give-back when Plugwhen is removed (__init__.async_remove_entry)
            work["service"] = [caps.get("service_current"), caps.get("service_field")]
        work.setdefault("orig", la.amps_of(current))
        mine[la.KEY] = work
        v.amps = la.view(work, "set", eid)
        return f"{eid}={value}"

    def _count_release(self, reason: str, now: datetime) -> None:
        """0.11.0 (step 2): the local daily count per reason (ladestrom.count_release); never a reason for the run to stop."""
        try:
            counts = getattr(self, "_release_counts", None)
            if counts is None:
                counts = self._release_counts = {}
            la.count_release(counts, reason, now)
            self._evcc_store.async_delay_save(self._evcc_data, 30)
        except Exception as err:  # noqa: BLE001 - only a count
            _LOGGER.debug("Plugwhen: the give-back could not be counted: %s", err)

    def _amps_release_reason(self, v: Vehicle, caps: dict[str, Any], pause: bool = False) -> str:
        """Why the current is given back now (ladestrom.release_reason); only a note, never changes anything."""
        try:
            cars = getattr(self, "vehicles", None) or {}
            shared_wb = bool(set(self.wallboxes(v)) & shared({x.sub_id: self.wallboxes(x) for x in cars.values()}))
            return la.release_reason(
                charge_now=v.safety is not None or v.boost is not None, mode=getattr(v, "mode", None),
                plugged=v.plugged, switch_on=bool(v.current_plan),
                clear=bool(caps.get("current")) and not caps.get("current_ambiguous") and caps.get("current_max") is not None,
                shared=shared_wb, mix_state=(v.mix or {}).get("state"), pause=pause)
        except Exception:  # noqa: BLE001 - only a note
            return "unknown"

    def _sun_min(self, v: Vehicle, caps: dict[str, Any], mine: dict[str, Any], state: str | None) -> bool:
        """L11 (J): does "sun plus minimum current" apply now (mischbetrieb.sun_min_on)? Only with one sure current setting with a
        known minimum and maximum, the car plugged in, one car at the wallbox and the setting not held by the user."""
        held = caps.get("mode") if caps.get("variant") in ("trip", "mode") else caps.get("switch")
        possible = (bool(caps.get("current")) and not caps.get("current_ambiguous") and caps.get("current_max") is not None
                    and caps.get("current_min") is not None and v.plugged is not False and self._kernel_applies(v)
                    and not (mine.get(held or "", {}) or {}).get("user"))
        return mb.sun_min_on(getattr(v, "sun_charge", None), caps.get("variant"), str(state or ""), getattr(v, "sun_kw_now", None),
                             possible)

    def sun_min_offered(self, v: Vehicle) -> bool:
        """Is the choice "sun plus minimum current" offered (KONZEPT_ALLE_WALLBOXEN L11)? With evcc always (only a hint there); in
        the other modes only with a current setting on the wallbox with a known minimum."""
        if v.cfg.get(V_EVCC_VEHICLE):
            return True
        try:
            caps = self.wallbox_control(v)
        except Exception:  # noqa: BLE001 - without the detection the choice is not offered
            return False
        return bool(caps.get("current")) and caps.get("current_min") is not None and caps.get("current_max") is not None

    def _charge_kw(self, v: Vehicle, caps: dict[str, Any] | None, now: datetime) -> float:
        """The power the latest start and the safety check count with (review 01.12.2026, fund 1): the car's power, less when the
        current on the wallbox is clearly below its maximum and not Plugwhen's own value (left lower by hand, or by the guard for
        longer than `LOW_HOLD`, review 2, A; a give-back that waits for the guard counts the same way, review 05.12.2026, A3). Only in the mode direct; anything unknown:
        the car's power."""
        full = float(v.cfg.get(V_CHARGE_MAX, DEFAULT_CHARGE_MAX))
        if v.mode != "direct":
            return full
        try:
            caps = caps if caps is not None else self.wallbox_control(v)
            eid = caps.get("current")
            if not eid or caps.get("current_ambiguous") or caps.get("current_max") is None:
                return full
            rec = (self._direct.get(v.sub_id) or {}).get(la.KEY)
            if isinstance(rec, dict) and rec.get("set") is not None and not rec.get("pending"):
                # Plugwhen's own value: given back before next trip or at the window's end. An old low mark goes (review 05.12.2026,
                # A3 b: it would make a later throttle count at once). A give-back waiting for the guard (`pending`, the guard
                # throttles below Plugwhen's value) counts like a throttle without a memory below (A3 a)
                (self._direct.get(v.sub_id) or {}).pop("amps_low", None)
                return full
            st = self.hass.states.get(eid)
            if st is None or st.state in _BAD:
                return full
            kw = la.capped_kw(full, st.state, caps["current_max"], self._amps_phases(v, caps, now))
            mine = self._direct.get(v.sub_id) or {}
            if kw >= full:
                mine.pop("amps_low", None)
                return kw
            if caps.get("current_source") != "guard":
                return kw   # set by hand or by the wallbox's app: it stays
            # review 2 (01.12.2026), A: the guard's throttle is mostly short (the start lead counts it), only a low value that
            # stood LOW_HOLD counts (else the latest start would be reached at once and the one way held until the departure)
            since = dt_util.parse_datetime(str(mine.get("amps_low") or ""))
            if since is None:
                self._direct.setdefault(v.sub_id, {})["amps_low"] = now.isoformat()
                return full
            return kw if now - since >= la.LOW_HOLD else full
        except Exception:  # noqa: BLE001 - only makes the latest start earlier
            return full

    def _min_current_on(self, v: Vehicle, caps: dict[str, Any]) -> bool:
        """Review 01.12.2026, fund 2: is the minimum current really on the wallbox ("sun plus minimum current")? Plugwhen wrote it
        itself (the state may follow a moment later, a command that never shows up counts as from outside), or the wallbox shows
        the minimum or less. Otherwise (below the maximum nothing is written, "below_max") the grid mode would charge with that
        current from the grid."""
        low = caps.get("current_min")
        if low is None:
            return False
        rec = (self._direct.get(v.sub_id) or {}).get(la.KEY)
        if isinstance(rec, dict) and not rec.get("foreign") and not rec.get("pending") and la.same(rec.get("set"), low):
            return True
        st = self.hass.states.get(caps.get("current") or "")
        cur = la.amps_of(st.state) if st is not None and st.state not in _BAD else None
        return cur is not None and float(cur) <= float(low) + 1e-6

    def _sun_min_pick(self, v: Vehicle, caps: dict[str, Any], sun_min: bool, with_min: Any, plain: Any) -> Any:
        """The setting for "sun plus minimum current" once the current was written (`_amps_around` writes it first): `with_min`
        while the minimum is on the wallbox, else `plain` (the sun mode, stop or off - as "only sun")."""
        if not sun_min:
            return plain
        if self._min_current_on(v, caps):
            return with_min
        if v.mix:
            v.mix.pop("sun_min", None)
        return plain

    def _amps_mode_ok(self, v: Vehicle, caps: dict[str, Any], mine: dict[str, Any]) -> bool:
        """H for a wallbox with a mode select: allowed, and the mode is not held by the user (Plugwhen switches it itself)."""
        held = caps.get("mode") if caps.get("variant") in ("trip", "mode") else caps.get("switch")   # the switch too (L6)
        return self._amps_allowed(v, caps) and not (mine.get(held or "", {}) or {}).get("user")

    def _reachable(self, entity_id: str | None) -> bool:
        st = self.hass.states.get(entity_id) if entity_id else None
        return st is not None and st.state not in _BAD

    async def _amps_around(self, v: Vehicle, caps: dict[str, Any], now: datetime, on: bool, switch, done: list[str],
                           reachable: bool = True, amps: Any = None) -> Any:
        """H 3 step 5: at a window's beginning the current first, then the mode or start (the car must not begin with 16 A); at
        its end first the mode or stop, then the current back (no jump to full power in the last moment). `switch` makes the
        coroutine of the mode or the buttons; its result is returned. A mode that is not reachable leaves the current alone.
        `amps`: this current instead of the planned power (L11, "sun plus minimum current")."""
        if on and reachable:
            r = await self._amps_step(v, caps, now, True, amps)
            done += [r] if r else []
        res = await switch()
        done += [x for x in (res if isinstance(res, list) else [res]) if x]
        if not on and reachable:
            r = await self._amps_step(v, caps, now, False)
            done += [r] if r else []
        return res

    async def _buttons(self, v: Vehicle, caps: dict[str, Any], mine: dict[str, Any], now: datetime, active: bool) -> list[str]:
        """Variant buttons: start at the beginning of a grid quarter hour run, stop at its end."""
        if active and not mine.get("started"):
            await self._set_entity(caps["start"], None)
            mine["started"] = now.isoformat()
            return [caps["start"]]
        if not active and mine.get("started"):
            await self._set_entity(caps["stop"], None)
            mine.pop("started", None)
            return [caps["stop"]]
        return []

    # ---------- wallbox driven by services (0.11.0, experimental; dienst.py) ----------

    def _svc_link(self, v: Vehicle) -> dn.Link:
        """What was sent to the car's box and what is still to check (kept with the values of the mode direct)."""
        links = self.__dict__.setdefault("_svc_links", {})
        link = links.get(v.sub_id)
        if link is None:
            link = dn.Link()
            link.load((self._direct.get(v.sub_id) or {}).get("svc"))
            links[v.sub_id] = link
        return link

    def _svc_keep(self, v: Vehicle, link: dn.Link) -> None:
        """Kept with the values of the mode direct; saved only on a real change (review B2: never in every tick of 5 s, which
        either writes the whole file every 5 s or keeps pushing the delayed save away). The time of a repetition alone is
        written with the next save."""
        self._direct.setdefault(v.sub_id, {})["svc"] = link.to_dict()
        if link.changed():
            self._evcc_store.async_delay_save(self._evcc_data, 5)

    async def _svc_call(self, domain: str, name: str, data: dict[str, Any]) -> None:
        """One call of a wallbox service, at most dn.CALL_TIMEOUT_S long (review W2): a box or library that does not answer
        (UDP, cloud) counts as a failed call and never holds up the run or the short timer."""
        self.__dict__["_svc_open"] = self.__dict__.get("_svc_open", 0) + 1
        try:
            async with asyncio.timeout(dn.CALL_TIMEOUT_S):
                await self.hass.services.async_call(domain, name, data, blocking=True)
        finally:
            self.__dict__["_svc_open"] -= 1

    def _svc_amps(self, caps: dict[str, Any]) -> float | None:
        eid = caps.get("service_sensor")
        st = self.hass.states.get(eid) if eid else None
        return dn.as_amps(st.state) if st is not None else None

    def _svc_reachable(self, caps: dict[str, Any]) -> bool:
        """A box with a sensor is there while the sensor has a value; the switch as the stop: while the switch has one."""
        if caps.get("service_stop_kind") == dn.STOP_SWITCH:
            return self._reachable(caps.get("switch"))
        return not caps.get("service_sensor") or self._svc_amps(caps) is not None

    def _svc_guard(self) -> bool:
        """The guard is linked: it may throttle or pause the same box, a lower value is always its (Plugwhen never lifts it)."""
        return bool(self.entry.options.get(O_WAECHTER))

    def _svc_lock(self, v: Vehicle) -> asyncio.Lock:
        """One lock per box (review 14.12.2026, M3): the main run and the short timer never send to the same box at once."""
        return self.__dict__.setdefault("_svc_locks", {}).setdefault(v.sub_id, asyncio.Lock())

    async def _svc_send(self, v: Vehicle, caps: dict[str, Any], cmd: str, value: Any, now: datetime, hold: bool | None = True,
                        again: bool = False) -> str | None:
        """Call the service of `cmd`; checked later at the sensor or the charging state (`_svc_tick_car`), not by its answer.
        `hold` None = a resend of the short timer (review M3): judged under the lock of the box - not sent when a newer current
        went out meanwhile (the second try: another last value; the failsafe: another held value), held while it is the held one."""
        c = dn.call(caps, cmd, value)
        if c is None:
            return None
        domain, name, data = c
        amps = next(iter(data.values())) if data else None
        async with self._svc_lock(v):
            link = self._svc_link(v)
            if hold is None:
                if cmd == dn.CURRENT and (link.last if again else link.held) not in (None, amps):
                    return None
                if cmd == dn.CURRENT and not again and link.held is None:
                    return None
                hold = cmd == dn.CURRENT and link.held == amps
            sensor = self._svc_amps(caps)
            await self._svc_call(domain, name, data)
            link.sent(cmd, amps, now.timestamp(), sensor, hold=hold, again=again)
            self._svc_keep(v, link)
        return f"{domain}.{name}" + (f"={amps}" if amps is not None else "")

    async def _svc_onoff(self, v: Vehicle, caps: dict[str, Any], mine: dict[str, Any], now: datetime, on: bool,
                         force: bool = False, full: bool = False) -> str | None:
        """Start or stop by the plan: the two services (sent only on a change), the wallbox switch of the car, or the current
        itself (0 A = stop). `full`: "charge now" or the safety check - with 0 A as the stop started with the maximum."""
        kind = caps.get("service_stop_kind")
        if kind == dn.STOP_SWITCH and caps.get("switch"):
            return await self._own(v, caps["switch"], "on" if on else "off", now, force=force)
        if kind == dn.STOP_SERVICE:
            if mine.get("svc_on") is on:
                return None
            r = await self._svc_send(v, caps, dn.START if on else dn.STOP, None, now)
            mine["svc_on"] = on
            if not on:
                mine["svc_start"] = caps.get("service_start")   # for the give-back when Plugwhen is removed
            return r
        return await self._svc_zero(v, caps, mine, now, on, full=full)

    def _svc_started(self, v: Vehicle, caps: dict[str, Any], mine: dict[str, Any]) -> bool:
        """Is the box started by Plugwhen now (review 14.12.2026, K5: "charge now" and the safety check count only that)? The
        switch: on; the services: the start was sent; 0 A as the stop: the maximum is held, not someone else's value."""
        kind = caps.get("service_stop_kind")
        if kind == dn.STOP_SWITCH:
            st = self.hass.states.get(caps.get("switch") or "-")
            return st is not None and st.state == "on"
        if kind == dn.STOP_SERVICE:
            return mine.get("svc_on") is True
        link = self._svc_link(v)
        held = link.last if self._svc_unheld(caps) else link.held
        return (mine.get("svc_on") is True and not mine.get("svc_foreign") and held is not None
                and la.same(held, caps["current_max"]))

    def _svc_unheld(self, caps: dict[str, Any]) -> bool:
        """Review round 2 (14.12.2026), C1: 0 A as the stop, the guard linked and no sensor - a change of the guard cannot be
        seen, so the start current is sent once and never held or repeated (the guard's throttle is never lifted); 0 A, the
        stop, is still held."""
        return caps.get("service_stop_kind") == dn.STOP_ZERO and self._svc_guard() and not caps.get("service_sensor")

    async def _svc_zero(self, v: Vehicle, caps: dict[str, Any], mine: dict[str, Any], now: datetime, on: bool,
                        full: bool = False) -> str | None:
        """0 A as the stop: stopped with 0 A (held, repeated for the failsafe), started with the planned current (switch
        "charging current to plan") or the maximum. A current set by someone else meanwhile is theirs: never raised again,
        a stop (a lowering) is still sent. The value from before is kept for the give-back. `full` ("charge now", the safety
        check; review 14.12.2026, M1): the maximum at once, without the minimum time between two currents."""
        link = self._svc_link(v)
        if mine.get("svc_on") is None and "svc_orig" not in mine:
            sensor = self._svc_amps(caps)
            mine["svc_orig"] = int(sensor) if sensor is not None and sensor >= caps["current_min"] else None
            mine["svc_current"] = [caps.get("service_current"), caps.get("service_field")]
            mine["svc_max"] = caps["current_max"]   # review round 3, W1: the give-back when the value before is unknown
        if not on:
            if not dn.zero_stop_due(mine.get("svc_on"), link.held, bool(mine.get("svc_lost"))):
                return None
            r = await self._svc_send(v, caps, dn.CURRENT, 0, now)
            mine["svc_on"] = False
            mine.pop("svc_foreign", None)
            mine.pop("svc_lost", None)
            return r
        if mine.get("svc_foreign"):
            return None
        a = caps["current_max"]
        if v.current_plan and not full:
            q = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
            p_kw = ((v.charge_plan or {}).get("quarters") or {}).get(q)
            a = la.amps_for(p_kw, self._amps_phases(v, caps, now), caps["current_min"], caps["current_max"])
        unheld = self._svc_unheld(caps)
        if mine.get("svc_on") is True:
            at = dt_util.parse_datetime(str(mine.get("svc_at") or ""))
            ref = link.last if unheld else link.held
            if ref is None or la.same(ref, a) or (not full and at is not None and now - at < la.MIN_GAP):
                return None
        r = await self._svc_send(v, caps, dn.CURRENT, a, now, hold=not unheld)
        mine["svc_on"], mine["svc_at"] = True, now.isoformat()
        mine.pop("svc_lost", None)
        return r

    async def _svc_release(self, v: Vehicle, caps: dict[str, Any], mine: dict[str, Any], now: datetime) -> list[str]:
        """Learn, off, a pause: a stop of Plugwhen's is taken back (the start service, or the value from before 0 A - only while
        the box still shows Plugwhen's own value). The current to plan goes back through `_amps_step`."""
        if mine.get("svc_on") is None:
            return []
        out: list[str | None] = []
        if caps.get("variant") == dn.VARIANT:
            kind = caps.get("service_stop_kind")
            link = self._svc_link(v)
            if kind == dn.STOP_SERVICE and mine.get("svc_on") is False:
                if self._guard_paused_box(caps, now):
                    # review W4: the guard holds the same box paused; a start would lift its pause. Plugwhen forgets its own
                    # stop, the guard allows charging again when it releases its pause.
                    self._diag_action(v, now, "Start nicht gesendet: der Wächter hält die Wallbox pausiert")
                elif not self._svc_reachable(caps):
                    return []   # review 14.12.2026, K1: never sent blind to a box that is not there; tried again in the next run
                else:
                    try:
                        out.append(await self._svc_send(v, caps, dn.START, None, now))
                    except Exception as err:  # noqa: BLE001 - K1: one warning per series of errors, tried again next run
                        self._svc_failed(v, link, now, err)
                        return []
            elif kind == dn.STOP_ZERO:
                sensor = self._svc_amps(caps)
                if sensor is None and caps.get("service_sensor"):
                    # review W3: the sensor is gone for a moment (often right at the change of the mode): nothing is sent
                    # blind - the guard may have throttled the box meanwhile. 0 A is no longer held; the give-back waits
                    # for the next run with a value (as ladestrom.py keeps a give-back for a box that cannot be reached).
                    link.release()
                    mine["svc_lost"] = True   # review K2: back in direct before the sensor, 0 A is sent (and held) again
                    self._svc_keep(v, link)
                    return []
                what, back = dn.zero_give_back(mine.get("svc_orig"), sensor, link.last, bool(mine.get("svc_foreign")),
                                               mine.get("svc_max") or caps["current_max"], self._svc_guard())
                if what in ("send", "max"):
                    try:
                        out.append(await self._svc_send(v, caps, dn.CURRENT, back, now, hold=False))
                    except Exception as err:  # noqa: BLE001 - review round 3, W1: told once, tried again in the next run
                        self._svc_failed(v, link, now, err)
                        await self._svc_zero_stuck(v, mine, err_text(err))
                        return []
                    if mine.get("svc_told"):   # round 4 (K1): given back after all - the notification is closed
                        await self._note_close(f"{DOMAIN}_service_back_{v.sub_id}")
                    self._diag_action(v, now, f"Ladestrom {back} A zurückgegeben (Wallbox mit Dienst-Steuerung)" if what == "send"
                                      else f"Höchststrom {back} A zurückgegeben, Wert von vorher unbekannt "
                                           "(Wallbox mit Dienst-Steuerung, 0 A als Stopp)")
                elif what == "unknown":   # not even the range is known (old data): the box may stay at 0 A - told
                    self._diag_action(v, now, "Ladestrom nicht zurückgegeben: Wert von vorher unbekannt "
                                              "(Wallbox mit Dienst-Steuerung, 0 A als Stopp)")
                    await self._svc_zero_stuck(v, mine, None)
                link.release()
                self._svc_keep(v, link)
        if mine.get("svc_hint"):   # round 4 (W2-2): the hint about the repetition is moot once Plugwhen lets go
            await self._note_close(f"{DOMAIN}_service_hint_{v.sub_id}")
        for key in ("svc_on", "svc_orig", "svc_foreign", "svc_at", "svc_start", "svc_current", "svc_lost", "svc_max", "svc_told",
                    "svc_hint", "svc_unknown_since"):
            mine.pop(key, None)
        return [x for x in out if x]

    async def _svc_zero_stuck(self, v: Vehicle, mine: dict[str, Any], error: str | None) -> None:
        """Review round 3, W1: the box may stay at Plugwhen's 0 A (the give-back failed or is not possible) - one notification
        per series (kept until the give-back works), never in every run."""
        if mine.get("svc_told"):
            return
        mine["svc_told"] = True
        de = (self.hass.config.language or "").lower().startswith("de")
        why = f" ({error})" if error else ""
        text = (f"Die Wallbox von {v.name} steht vielleicht noch auf 0 A: Plugwhen konnte den Ladestrom nicht zurückgeben{why}. "
                "Plugwhen versucht es weiter; bitte die Wallbox prüfen (Dienst-Steuerung, experimentell)." if de else
                f"The wallbox of {v.name} may still stand at 0 A: Plugwhen could not give the charging current back{why}. "
                "Plugwhen keeps trying; please check the wallbox (service control, experimental).")
        try:
            await self.hass.services.async_call("persistent_notification", "create", {
                "title": "Plugwhen", "notification_id": f"{DOMAIN}_service_back_{v.sub_id}", "message": text})
        except Exception as err:  # noqa: BLE001 - only a note
            _LOGGER.debug("Plugwhen: notification not shown: %s", err)

    async def _svc_failsafe(self, v: Vehicle, caps: dict[str, Any], now: datetime) -> str | None:
        """The box fell back to its failsafe current while Plugwhen holds a value: sent again, once per intervention; the rules
        of ladestrom.py wait for it to show (no change from outside)."""
        link = self._svc_link(v)
        sensor = self._svc_amps(caps)
        held = link.held
        if held is None or not link.fell_back(sensor, now.timestamp(), caps.get("service_fallback_a") or 0,
                                              caps.get("service_repeat_s") or 0.0, self._svc_guard()):
            return None
        rec = (self._direct.get(v.sub_id) or {}).get(la.KEY)
        if isinstance(rec, dict) and rec.get("set") is not None:
            rec["at"], rec["seen"] = now.isoformat(), False
        self._diag_action(v, now, f"Wallbox fiel auf {sensor:g} A zurück (Failsafe), {held} A erneut gesendet")
        return await self._svc_send(v, caps, dn.CURRENT, held, now, hold=None)

    async def _svc_tick(self, _now: Any = None) -> None:
        """Every TICK_S: the checks, the failsafe and its repetition of each wallbox driven by services. Skipped while the
        previous tick or a call of the main run still waits for a box (review W2: the timer does not wait, two checks at
        once would send a second try twice)."""
        if self.__dict__.get("_svc_busy") or self.__dict__.get("_svc_open"):
            return
        self.__dict__["_svc_busy"] = True
        try:
            now = dt_util.now()
            for v in list(self.vehicles.values()):
                if not dn.configured(v.cfg):
                    continue
                try:
                    await self._svc_tick_car(v, self.wallbox_control(v), now)
                except Exception as err:  # noqa: BLE001 - a box that does not answer must never stop Plugwhen
                    _LOGGER.debug("Plugwhen: wallbox driven by services of %s: %s", v.name, err)
        finally:
            self.__dict__["_svc_busy"] = False

    async def _svc_tick_car(self, v: Vehicle, caps: dict[str, Any], now: datetime) -> None:
        link = self._svc_link(v)
        ts, sensor = now.timestamp(), self._svc_amps(caps)
        for kind, cmd, value in link.verify(ts, sensor, v.charging, v.plugged, guard=self._svc_guard()):
            if kind == "again":
                try:
                    await self._svc_send(v, caps, cmd, value, now, hold=None, again=True)
                except Exception as err:  # noqa: BLE001
                    self._svc_failed(v, link, now, err)
            else:
                await self._svc_not_taken(v, cmd, value, now)
        if link.held is None and self._svc_unheld(caps):
            await self._svc_unheld_repeat(v, caps, link, now)
        if link.held is None:
            self._svc_keep(v, link)
            return
        if await self._svc_failsafe(v, caps, now):
            return
        if link.foreign(sensor, ts):   # by hand, an automation or the guard: its value stays, nothing is repeated over it
            link.release()
            mine = self._direct.setdefault(v.sub_id, {})
            rec = mine.get(la.KEY)
            if isinstance(rec, dict) and rec.get("set") is not None:
                rec["foreign"] = True
            if caps.get("service_stop_kind") == dn.STOP_ZERO:
                mine["svc_foreign"] = True
            self._diag_action(v, now, f"Ladestrom auf {sensor:g} A von außen geändert, Plugwhen lässt ihn so")
        elif link.repeat_due(ts, caps.get("service_repeat_s") or 0.0) and not dn.repeat_blocked(link.held, sensor,
                                                                                                  self._svc_guard()):
            async with self._svc_lock(v):   # review M3: the held value as it is after a send of the main run
                c = (dn.call(caps, dn.CURRENT, link.held) if link.held is not None
                     and not dn.repeat_blocked(link.held, self._svc_amps(caps), self._svc_guard()) else None)
                try:
                    if c is not None:
                        await self._svc_call(*c)
                    link.repeated(ts)
                except Exception as err:  # noqa: BLE001 - waits for the next interval like a sent one
                    link.repeated(ts)
                    self._svc_failed(v, link, now, err)
        self._svc_keep(v, link)

    async def _note_close(self, notification_id: str) -> None:
        """Close a notification of Plugwhen (review round 4, W2-2 and K1); only a note, never stops anything."""
        try:
            await self.hass.services.async_call("persistent_notification", "dismiss", {"notification_id": notification_id})
        except Exception as err:  # noqa: BLE001 - only a note
            _LOGGER.debug("Plugwhen: notification not closed: %s", err)

    async def _svc_unheld_repeat(self, v: Vehicle, caps: dict[str, Any], link: dn.Link, now: datetime) -> None:
        """Review round 3, W2: 0 A as the stop, the guard linked, no sensor (C1: the start current is not held). The box's
        failsafe still needs the repetition: Plugwhen repeats its start current only while the guard says it does not intervene
        at this box (then it feeds the failsafe itself, nothing is sent over its throttle). Unknown (an older guard): nothing
        is repeated (C1) and it is told once - a sensor or start and stop services avoid it."""
        mine = self._direct.get(v.sub_id) or {}
        repeat, a, ts = caps.get("service_repeat_s") or 0.0, link.last, now.timestamp()
        if (not repeat or mine.get("svc_on") is not True or mine.get("svc_foreign") or not a or link.sent_at is None
                or ts - link.sent_at < repeat):
            return
        holds = self._guard_holds_box(caps, now)
        if holds is not None:
            # round 4 (W2-2): readable (again) - a hint from before is closed
            mine.pop("svc_unknown_since", None)
            if mine.pop("svc_hint", None):
                await self._note_close(f"{DOMAIN}_service_hint_{v.sub_id}")
        if holds is None:
            # round 4 (W2-2): told only when unknown for a while (at the start of Home Assistant the guard comes later)
            since = mine.setdefault("svc_unknown_since", ts)
            if not mine.get("svc_hint") and ts - since >= max(300.0, 2 * repeat):
                mine["svc_hint"] = True
                self._diag_action(v, now, "Startstrom nicht wiederholt: Zustand des Wächters unbekannt (Dienst-Steuerung ohne "
                                          "Sensor, 0 A als Stopp)")
                de = (self.hass.config.language or "").lower().startswith("de")
                text = (f"Die Wallbox von {v.name} (Dienst-Steuerung, 0 A als Stopp, ohne Sensor) bekommt den Ladestrom nicht "
                        "wiederholt, weil der Zustand des Wächters nicht zu lesen ist; ihr Failsafe kann auf den Rückfallstrom "
                        "fallen. Bitte den Sensor eingestellter Strom eintragen oder Start- und Stopp-Dienste nutzen." if de else
                        f"The wallbox of {v.name} (service control, 0 A as the stop, no sensor) does not get its charging current "
                        "repeated because the guard's state cannot be read; its failsafe may fall back to the fallback current. "
                        "Please set the sensor for the set current or use start and stop services.")
                try:
                    await self.hass.services.async_call("persistent_notification", "create", {
                        "title": "Plugwhen", "notification_id": f"{DOMAIN}_service_hint_{v.sub_id}", "message": text})
                except Exception as err:  # noqa: BLE001 - only a note
                    _LOGGER.debug("Plugwhen: notification not shown: %s", err)
            return
        if holds:
            return
        async with self._svc_lock(v):   # M3: never at the same time as the main run; the start current as it is now
            c = dn.call(caps, dn.CURRENT, link.last) if link.held is None and link.last else None
            try:
                if c is not None:
                    await self._svc_call(*c)
                link.repeated(ts)
            except Exception as err:  # noqa: BLE001 - waits for the next interval like a sent one
                link.repeated(ts)
                self._svc_failed(v, link, now, err)

    def _svc_failed(self, v: Vehicle, link: dn.Link, now: datetime, err: Exception) -> None:
        if not link.fail_noted:
            link.fail_noted = True
            self._diag_action(v, now, f"Wallbox-Dienst fehlgeschlagen: {err_text(err)}")
            _LOGGER.warning("Plugwhen: service of the wallbox of %s failed: %s", v.name, err)

    async def _svc_not_taken(self, v: Vehicle, cmd: str, value: Any, now: datetime) -> None:
        """Sent twice and not shown: said once (logbook, log, a notification), then left alone - no lasting fire."""
        what = {dn.CURRENT: f"Ladestrom {value} A", dn.START: "Start", dn.STOP: "Stopp"}[cmd]
        self._diag_action(v, now, f"Wallbox-Dienst: {what} nicht angenommen (zweimal gesendet, die Wallbox zeigt es nicht)")
        _LOGGER.warning("Plugwhen: the wallbox of %s did not take %s (sent twice)", v.name, cmd)
        de = (self.hass.config.language or "").lower().startswith("de")
        hint = {dn.CURRENT: ("den Ladestrom", "the charging current"), dn.START: ("den Start", "the start"),
                dn.STOP: ("den Stopp", "the stop")}[cmd]
        text = (f"Die Wallbox von {v.name} hat {hint[0]} nicht angenommen (zweimal gesendet). Bitte die Wallbox und die "
                "Einstellungen der Dienst-Steuerung prüfen (experimentell)." if de else
                f"The wallbox of {v.name} did not take {hint[1]} (sent twice). Please check the wallbox and the settings of the "
                "service control (experimental).")
        if cmd == dn.START and self._svc_guard():
            text += (" Möglich auch: das Auto ist voll oder der Wächter hält die Wallbox an." if de else
                     " Also possible: the car is full or the guard holds the wallbox.")
        try:
            await self.hass.services.async_call("persistent_notification", "create", {
                "title": "Plugwhen", "notification_id": f"{DOMAIN}_service_{v.sub_id}", "message": text})
        except Exception as err:  # noqa: BLE001 - only a note
            _LOGGER.debug("Plugwhen: notification not shown: %s", err)

    async def _write_amps(self, v: Vehicle, eid: str, caps: dict[str, Any], st: Any, amps: Any, now: datetime | None = None,
                          hold: bool = True) -> bool:
        """Write `amps` to the current setting: a number as it is, a list as its entry ("10 A"). A list without that entry is an
        error in the log, nothing is written (as the guard does: "no entry with 12 A"). A wallbox driven by services: its service
        (`hold` False = a give-back, nothing is held or repeated after it)."""
        if caps.get("current_kind") == "service":
            return await self._svc_send(v, caps, dn.CURRENT, amps, now or dt_util.now(), hold=hold) is not None
        if eid.split(".", 1)[0] in ("select", "input_select"):
            opts = caps.get("current_options") or (st.attributes.get("options") if st is not None else None) or []
            option = la.option_for(amps, opts)
            if option is None:
                self._diag_action(v, dt_util.now(), f"{eid}: kein Eintrag mit {amps} A, nichts gestellt")
                _LOGGER.warning("Plugwhen: %s has no entry with %s A, nothing set", eid, amps)
                return False
            await self._set_entity(eid, option)
            return True
        await self._set_entity(eid, amps)
        return True

    async def _direct_step(self, v: Vehicle, now: datetime, hold: bool = False) -> None:
        """The mode decides who controls, and Plugwhen sets what belongs to it (only what it set itself is given back):
        direct - the wallbox's base mode is its sun mode (e.g. Eco), before a departure the next-trip mode or the grid mode (evcc must
        only read this wallbox: evcc's "off" blocks charging, it is not touched); evcc - the wallbox's grid mode (e.g. Default), evcc
        regulates; off/learn - everything Plugwhen set is given back. `hold` (a pause, 0.11.0): like off/learn, the mode stays."""
        caps = self.wallbox_control(v)
        variant = caps.get("variant")
        mode = "off" if hold else v.mode
        done: list[str] = []
        try:
            charge_now = v.safety is not None or v.boost is not None   # the safety check or the button "Charge now"
            if charge_now and mode in ("direct", "evcc"):   # charge now until the target, the departure or the unplugging
                switched, unreachable = False, False   # unreachable: the wallbox's entity cannot be read (field 17.12.2026)
                r = await self._amps_step(v, caps, now, False)   # first the full current back, or "charge now" charges with 6 A
                done += [r] if r else []
                if mode == "evcc":
                    if caps.get("mode") and caps.get("mode_grid"):
                        r = await self._own(v, caps["mode"], caps["mode_grid"], now, force=True)
                        done += [r] if r else []
                    r = await self._evcc_loadpoint_mode(v, "now")
                    key = v.cfg.get(V_EVCC_VEHICLE)
                    lp = loadpoint_index(self.evcc_state, key) if key and self.evcc_state is not None else None
                    switched = bool(r) or bool(lp and lp[1] == "now")
                elif variant in ("trip", "mode") and caps.get("mode_grid"):
                    r = await self._own(v, caps["mode"], caps["mode_grid"], now, force=True)
                    st = self.hass.states.get(caps["mode"])
                    switched = bool(r) or bool(st is not None and st.state == caps["mode_grid"])
                    unreachable = st is None or st.state in _BAD
                elif variant == "switch" and caps.get("switch"):
                    r = await self._own(v, caps["switch"], "on", now, force=True)
                    st = self.hass.states.get(caps["switch"])
                    switched = bool(r) or bool(st is not None and st.state == "on")
                    unreachable = st is None or st.state in _BAD
                elif variant == dn.VARIANT:
                    r, switched = None, False
                    mine = self._direct.setdefault(v.sub_id, {})
                    unreachable = not self._svc_reachable(caps)
                    if not unreachable:   # review 14.12.2026, K1: nothing blind, one warning per series of errors
                        try:
                            r = await self._svc_onoff(v, caps, mine, now, True, force=True, full=True)
                            switched = bool(r) or self._svc_started(v, caps, mine)   # K5: checked, as the other variants
                        except Exception as err:  # noqa: BLE001
                            self._svc_failed(v, self._svc_link(v), now, err)
                elif variant == "buttons" and caps.get("start"):
                    mine = self._direct.setdefault(v.sub_id, {})
                    r = None
                    if not mine.get("started"):
                        await self._set_entity(caps["start"], None)
                        mine["started"] = now.isoformat()
                        r = caps["start"]
                    switched = True
                else:
                    r = None
                done += [r] if r else []
                if v.safety is not None:
                    v.safety["switched"] = switched
                    v.safety["unreachable"] = bool(unreachable and not switched)
            elif mode == "direct" and variant:
                mine_trip = self._direct.setdefault(v.sub_id, {})
                # review 2 (01.12.2026), B: mode/buttons/switch too, once the execution core switched (a running net or window)
                gap = soc_gap_hold(mine_trip, v.soc, now, written=bool(mine_trip.get("trip_written")) if variant == "trip"
                                   else bool(mine_trip.get("mix_state")) and self._kernel_applies(v))
                if variant != "trip" and not gap:
                    v.mix = None
                if gap:
                    pass   # the state of charge is gone for a moment: the wallbox keeps the values it has (nothing is written)
                elif variant == "trip":
                    want, by = self._trip_target(v)
                    wb = self.hass.states.get(caps["mode"])   # a mode that cannot be read counts as next trip, as before
                    in_trip = wb is None or wb.state in _BAD or wb.state == caps.get("mode_trip")
                    # review fund 5: the sun's surplus in Plugwhen's own base setting does not freeze the start lead
                    surplus = in_trip and self._mix_applies(v, caps) and mb.trip_surplus(
                        mine_trip.get("mix_state"), getattr(v, "sun_kw_now", None), now,
                        dt_util.parse_datetime(str((v.mix or {}).get("flip_at") or "")))
                    lead = self._trip_lead(v, mine_trip, in_trip and not surplus)
                    ts = trip_settings(want, by, now, caps.get("trip_energy_unit"), lead,
                                       written=bool(mine_trip.get("trip_written")))
                    if ts:
                        mine = self._direct.setdefault(v.sub_id, {})
                        kwh, soc = want, v.soc   # as planned now: a computation during a slow command must not mix in
                        for eid, val in ((caps["trip_time"], ts["time"]), (caps["trip_energy"], ts["energy"])):
                            st = self.hass.states.get(eid)
                            if st is None or st.state in _BAD:
                                continue   # not reachable: a command would go nowhere, and must not count as written
                            if str(st.state) in (str(val), f"{val}.0"):
                                if eid == caps["trip_energy"] and not mine.get("trip_written"):
                                    mine["trip_written"] = {"kwh": kwh, "soc": soc}   # already there (e.g. after a restart)
                                continue
                            if eid == caps["trip_energy"] and not trip_energy_write_ok(
                                    mine, kwh, soc, v.plugged, float(v.cfg.get(V_CAPACITY) or 60.0), self.efficiency_of(v)):
                                # only charging progress (writing it would stop the wallbox to plan again), or less than this
                                # charge delivered already (the wallbox would take it as done and stop)
                                continue
                            await self._set_entity(eid, val)
                            done.append(f"{eid}={val}")
                            if eid == caps["trip_energy"]:
                                trip_energy_written(mine, kwh, soc, v.plugged)
                    else:   # no trip ahead: the next one is written fresh
                        for key in ("trip_written", "trip_soc0", "lead_min", "lead_hold"):
                            self._direct.get(v.sub_id, {}).pop(key, None)
                    wanted = caps["mode_trip"] if ts else caps.get("mode_sun")
                    mixing = self._mix_applies(v, caps)
                    if mixing:   # 0.11.0: sun in Eco, grid in Default, next trip at the latest start and in between (mischbetrieb.py)
                        wanted = self._mix_step(v, caps, mine_trip, now, ts is not None, want, by, lead) or wanted
                    else:   # the switch "mixed mode" off (or a shared wallbox): next trip for the whole time, as before
                        mb.clear(mine_trip)
                        v.mix = {"state": "off"}
                    # L11 (J): "sun plus minimum current" - a sun quarter hour in Default with the minimum current instead of Eco
                    sun_min = mixing and bool(caps.get("mode_grid")) and self._sun_min(v, caps, mine_trip, (v.mix or {}).get("state"))
                    plain = wanted
                    if sun_min:
                        wanted = caps["mode_grid"]
                        v.mix = {**(v.mix or {}), "sun_min": True}
                    # H: the current only in the mixed mode's grid state (Default); in Eco and next trip the original value
                    # (next trip plans its start with it)
                    amps_on = sun_min or (mixing and wanted == caps.get("mode_grid") and (v.mix or {}).get("state") == "grid"
                                          and self._amps_mode_ok(v, caps, mine_trip))
                    r = await self._amps_around(
                        v, caps, now, amps_on,
                        lambda: self._own(v, caps["mode"], self._sun_min_pick(v, caps, sun_min, wanted, plain), now), done,
                        reachable=self._reachable(caps.get("mode")), amps=caps.get("current_min") if sun_min else None)
                    if r and mixing:
                        self._kernel_switched(v, mine_trip, now)
                elif variant in ("mode", "buttons", "switch", dn.VARIANT):
                    # L3 + L4 (KONZEPT_ALLE_WALLBOXEN): the execution core of the mixed mode - the kind of the quarter hour now
                    # (V1), a minimum time between switches, a window ends at its end, the safety net at the latest start
                    kernel = self._kernel_applies(v)
                    if kernel:
                        want, by, must = self._kernel_target(v)   # review fund 3: the net for the departure, not the whole wish
                        if (v.soc is None and mine_trip.get("mix_net") and mine_trip.get("mix_net_c0") is not None
                                and mine_trip.get("mix_net_kwh")):
                            # review 2, B: a running net goes on without a state of charge until the wallbox counter shows
                            # the energy it was started for (mischbetrieb.net_limit)
                            want = must = float(mine_trip["mix_net_kwh"])
                        lead = int((v.throttle or {}).get("lead_min") or 0)   # fund 3: the start lead for mode/buttons too
                        state = self._kind_step(v, caps, mine_trip, now, mb.kernel_due(want, by, now, v.charge_plan), want, by,
                                                lead, must=must)
                        state = state or str(mine_trip.get("mix_state") or "base")   # not reachable: nothing changes
                        grid = state == "grid"   # H only in planned grid quarter hours; the safety net with the full current
                    else:   # two cars at the wallbox: by the kind of the quarter hour only, as before
                        mb.clear(mine_trip)
                        grid = quarter_kind(v.charge_plan, now) == "grid"
                        state = "grid" if grid else "base"
                    target = plain = mb.exec_target(variant, state, caps)
                    # L11 (J): "sun plus minimum current" - the grid mode, start or on with the minimum current in a sun
                    # quarter hour (mode) or between the windows (start/stop, switch: no sun mode of their own)
                    sun_min = kernel and mb.kernel_due(want, by, now, v.charge_plan) and self._sun_min(v, caps, mine_trip, state)
                    if sun_min:
                        target = mb.exec_target(variant, "grid", caps)
                        v.mix = {**(v.mix or {}), "sun_min": True}
                    low = caps.get("current_min") if sun_min else None

                    def pick() -> Any:   # review fund 2: the grid mode only while the minimum is really on the wallbox
                        return self._sun_min_pick(v, caps, sun_min, target, plain)
                    if variant == "mode":
                        r = await self._amps_around(v, caps, now, sun_min or (grid and self._amps_mode_ok(v, caps, mine_trip)),
                                                    lambda: self._own(v, caps["mode"], pick(), now), done,
                                                    reachable=self._reachable(caps.get("mode")), amps=low)
                    elif variant == "switch":   # L5/L6: on in grid and the safety net, else off; the current as for start/stop
                        r = await self._amps_around(v, caps, now, sun_min or (grid and self._amps_mode_ok(v, caps, mine_trip)),
                                                    lambda: self._own(v, caps["switch"], "on" if pick() else "off", now), done,
                                                    reachable=self._reachable(caps.get("switch")), amps=low)
                    elif variant == dn.VARIANT:   # 0.11.0: services (or the switch, or 0 A) start and stop; the current as for start/stop
                        r = await self._amps_around(v, caps, now, sun_min or (grid and self._amps_mode_ok(v, caps, mine_trip)),
                                                    lambda: self._svc_onoff(v, caps, mine_trip, now, bool(pick())), done,
                                                    reachable=self._svc_reachable(caps), amps=low)
                    else:
                        r = await self._amps_around(v, caps, now, sun_min or (grid and self._amps_allowed(v, caps)),
                                                    lambda: self._buttons(v, caps, mine_trip, now, bool(pick())), done, amps=low)
                    if r and kernel:
                        self._kernel_switched(v, mine_trip, now)
                # evcc's loadpoint is left alone: "off" in evcc means charging blocked, not "evcc keeps out". For 'direct' evcc must
                # only read the wallbox (or not be there); a mode Plugwhen set earlier is given back.
                r = await self._evcc_loadpoint_mode(v, None)
                done += [r] if r else []
            elif mode == "evcc":
                mb.clear(self._direct.get(v.sub_id, {}))
                v.mix = None
                if caps.get("mode") and caps.get("mode_grid"):   # evcc regulates: the wallbox charges when evcc lets it
                    r = await self._own(v, caps["mode"], caps["mode_grid"], now)
                    done += [r] if r else []
                r = await self._amps_step(v, caps, now, False)   # H writes nothing with evcc; what it set before goes back
                done += [r] if r else []
                r = await self._evcc_loadpoint_mode(v, None)
                done += [r] if r else []
            else:   # off / learn (and a pause): give back everything Plugwhen set; the mixed mode starts afresh afterwards
                mb.clear(self._direct.get(v.sub_id, {}))
                v.mix = None
                for eid in [e for e in self._direct.get(v.sub_id, {}) if "." in e]:
                    r = await self._own(v, eid, None, now)
                    done += [r] if r else []
                mine = self._direct.get(v.sub_id, {})
                if mine.get("started"):   # Plugwhen pressed start: press stop, or the wallbox keeps charging from the grid
                    if variant == "buttons" and caps.get("stop"):
                        await self._set_entity(caps["stop"], None)
                        done.append(caps["stop"])
                    mine.pop("started", None)
                done += await self._svc_release(v, caps, mine, now)   # 0.11.0: a stop of Plugwhen's is taken back
                r = await self._amps_step(v, caps, now, False, hold=hold)   # after the mode or stop: no jump to full power before it
                done += [r] if r else []
                r = await self._evcc_loadpoint_mode(v, None)
                done += [r] if r else []
        except Exception as err:  # noqa: BLE001 - a wallbox or evcc that does not answer must not stop the planner
            v.direct_last = {"at": now.isoformat(), "mode": v.mode, "variant": variant, "error": err_text(err)}
            if v.safety is not None:
                v.safety["switched"] = False
            self._diag_action(v, now, f"{v.mode}: Fehler {err_text(err)} nach {', '.join(done) or 'nichts gesetzt'}")
            _LOGGER.warning("Plugwhen: wallbox of %s not controlled: %s", v.name, err)
            return
        if done:
            v.direct_last = {"at": now.isoformat(), "mode": v.mode, "variant": variant, "done": done, "error": None}
            self._diag_action(v, now, f"{v.mode}: {', '.join(done)}")
            self._evcc_store.async_delay_save(self._evcc_data, 5)

    def can_charge_now(self, v: Vehicle) -> bool:
        """Can Plugwhen itself switch the wallbox to "charge now" (mode direct with a controllable wallbox, or evcc)?"""
        if v.mode == "evcc":
            return bool(v.cfg.get(V_EVCC_VEHICLE)) and self.evcc_connection() is not None
        if v.mode != "direct":
            return False
        caps = self.wallbox_control(v)
        variant = caps.get("variant")
        return bool((variant in ("trip", "mode") and caps.get("mode_grid")) or (variant == "buttons" and caps.get("start"))
                    or (variant == "switch" and caps.get("switch")) or variant == dn.VARIANT)

    def _speed_up_possible(self, v: Vehicle) -> bool:
        """Would "charge now" change anything? Not if the wallbox is in its grid or next-trip mode already (it then charges as
        fast as it is allowed to), Plugwhen pressed start, or evcc's loadpoint is on "now"."""
        if v.mode == "evcc":
            key = v.cfg.get(V_EVCC_VEHICLE)
            lp = loadpoint_index(self.evcc_state, key) if key and self.evcc_state is not None else None
            return not (lp and lp[1] == "now")
        caps = self.wallbox_control(v)
        variant = caps.get("variant")
        if variant in ("trip", "mode") and caps.get("mode"):
            st = self.hass.states.get(caps["mode"])
            return not (st is not None and st.state in {x for x in (caps.get("mode_grid"), caps.get("mode_trip")) if x})
        if variant == "buttons":
            return not self._direct.get(v.sub_id, {}).get("started")
        if variant in ("switch", dn.VARIANT) and caps.get("switch"):
            st = self.hass.states.get(caps["switch"])
            return not (st is not None and st.state == "on")
        if variant == dn.VARIANT:
            return self._direct.get(v.sub_id, {}).get("svc_on") is not True
        return True

    def _wallbox_decides_now(self, v: Vehicle) -> bool:
        """For the safety check: a next-trip wallbox decides itself only while it is in next trip (the mixed mode puts it into Eco
        and Default too, 0.11.0); a mode that cannot be read counts as next trip, as before."""
        caps = self.wallbox_control(v)
        if v.mode != "direct" or caps.get("variant") != "trip":
            return False
        st = self.hass.states.get(caps.get("mode") or "")
        return mb.safety_view(None, st.state if st is not None and st.state not in _BAD else None, caps.get("mode_trip"))[1]

    def _mix_net_ahead(self, v: Vehicle) -> tuple[datetime | None, float | None]:
        """(latest start, energy) of the mixed mode for the safety check: when Plugwhen puts the wallbox into next trip, and the
        energy that start was computed for (`_trip_target`). (None, None) outside the mixed mode or once next trip runs."""
        mix = v.mix or {}
        if v.mode != "direct" or mix.get("state") not in ("sun", "grid", "base"):
            return None, None
        flip = dt_util.parse_datetime(str(mix.get("flip_at") or ""))
        try:
            trip = self.wallbox_control(v).get("variant") == "trip"
        except Exception:  # noqa: BLE001 - as before: the energy next trip is given
            trip = True
        want = self._trip_target(v)[0] if trip else self._kernel_target(v)[2]   # review fund 3: mode/buttons count the departure
        return (flip, float(want)) if flip is not None and want else (None, None)

    async def _safety_step(self, v: Vehicle, now: datetime) -> None:
        """Safety check before every departure: from three hours before, compare the promise with reality; if the car would not
        be charged, switch to "charge now" (when Plugwhen controls the wallbox) and tell the user why."""
        if v.safety is not None and sicherheit.charge_now_done(now, v.promise, v.soc, v.plugged):
            self._diag_action(v, now, "Sicherheitspruefung: Jetzt laden beendet")
            v.safety = None
        if v.safety is not None or not self.can_charge_now(v):
            return   # without control of the wallbox (off, learn) the readiness warning tells the user, as set by the user
        stalled = (now - v.stall_since).total_seconds() / 60.0 if v.stall_since else 0.0
        net_at, net_kwh = self._mix_net_ahead(v)
        alarm = sicherheit.check(
            now, v.promise, v.need.target_soc if v.need else None, v.soc, plugged=v.plugged, charging=v.charging,
            stalled_min=stalled, capacity_kwh=float(v.cfg.get(V_CAPACITY) or 60.0),
            efficiency=self.efficiency_of(v), max_kw=self._charge_kw(v, None, now),   # review fund 1: the current that is set
            can_speed_up=self._speed_up_possible(v),
            trip=self._wallbox_decides_now(v), net_at=net_at, net_kwh=net_kwh)
        if alarm is None:
            return
        departure = v.promise.departure
        v.safety = {"reason": alarm.reason, "since": now.isoformat(), "departure": departure.isoformat()}
        v.safety_alarm = alarm   # told after the wallbox was switched (_safety_tell): the message says what really happened
        self._diag_action(v, now, f"Sicherheitspruefung: {alarm.reason}, {alarm.missing_kwh} kWh fehlen - Jetzt laden")
        _LOGGER.warning("Plugwhen: safety check for %s (%s): charging now", v.name, alarm.reason)

    async def _safety_tell(self, v: Vehicle, now: datetime) -> None:
        """Tell the user about "charge now" - after the wallbox was switched, so the message says whether that worked."""
        alarm, v.safety_alarm = v.safety_alarm, None
        if alarm is None or v.safety is None:
            return
        switched = bool(v.safety.get("switched"))
        if not switched:
            self._diag_action(v, now, "Sicherheitspruefung: Wallbox nicht umgeschaltet"
                              + (" (nicht erreichbar)" if v.safety.get("unreachable") else ""))
        key = f"safety-{v.safety['departure'][:10]}-{alarm.reason}" + ("" if switched else "-failed")
        sent = self._sent.setdefault(v.sub_id, [])
        told = "ok" if switched else "failed"
        last = v.safety_told.get(told)
        if key in sent or (last is not None and now - last < sicherheit.QUIET):
            return   # once per departure and reason, and never again within a few hours (field test 16.11.: seven messages in 18 minutes)
        v.safety_told[told] = now
        title, message = sicherheit.alarm_text(self.hass.config.language, alarm, v.name, switched,
                                               unreachable=bool(v.safety.get("unreachable")))
        try:   # always also in Home Assistant's notifications, so it is there without a phone service and stays until read
            await self.hass.services.async_call("persistent_notification", "create", {
                "title": title, "message": message, "notification_id": f"{DOMAIN}_safety_{v.sub_id}"}, blocking=False)
        except Exception as err:  # noqa: BLE001 - a missing notification must not stop charging
            _LOGGER.warning("Plugwhen: notification for %s not created: %s", v.name, err)
        services = [x.strip() for x in str(v.cfg.get(V_NOTIFY) or "").split(",") if "." in x]
        if not (services and await self._deliver(v, services, title, message, key)):
            remember_sent(sent, key, SENT_KEEP)
            self._remember_message(v, message, "safety")
            self._store.async_delay_save(self._store_data, 10)

    def _min_soc(self, v: Vehicle) -> float:
        """Never plan below this: the stock for unplanned trips (setting), at least 20 %."""
        return max(20.0, float(v.cfg.get(V_STOCK) or 0.0))

    def evcc_plan_for(self, v: Vehicle, now: datetime) -> dict[str, Any] | None:
        if not v.cfg.get(V_EVCC_VEHICLE):
            return None
        ahead, week, reason, lasts = self.evcc_plan_inputs(v, now)
        key = v.cfg[V_EVCC_VEHICLE]
        # only shown next to evcc's own planned start (L7): the plan for evcc is written early as always, never from grid_from
        grid_from = ((v.charge_plan or {}).get("deadline") or {}).get("grid_from")
        return evcc_plan(self.evcc_state, key, ahead, week, now, reason, lasts, last_written=self._written.get(key),
                         write_enabled=v.mode == "evcc", grid_from=grid_from,
                         sun_charge=getattr(v, "sun_charge", None))   # L11: only a hint, the loadpoint's mode is not touched

    async def _write_evcc(self, v: Vehicle, now: datetime, hold: bool = False) -> None:
        """Write the plan for the next needed departure into evcc (only when switched on, only plans Plugwhen wrote itself).
        `hold` (a pause, 0.11.0): as in the modes off and learn a plan Plugwhen wrote is removed; after the pause it is written again.
        Without evcc set up nothing at all happens here."""
        key = v.cfg.get(V_EVCC_VEHICLE)
        conn = self.evcc_connection()
        if not key or conn is None or self.evcc_state is None:
            return
        plan = self.evcc_plan_for(v, now) or {}
        if v.mode != "evcc" or hold:
            # Off and Learn give everything back: a plan Plugwhen wrote is removed again; one the user changed in evcc stays
            if key not in self._written:
                return
            action, why = decide_write(None, plan.get("current"), self._written.get(key))
            if action is None:
                self._written.pop(key, None)   # gone already, or the user's own now: forget it, never touch it
                self._evcc_store.async_delay_save(self._evcc_data, 5)
                return
            why = "pause" if hold else "mode_left"
        else:
            action, why = decide_write(plan.get("would_write"), plan.get("current"), self._written.get(key))
        if action is None:
            return
        client = EvccClient(self.evcc_session(), conn[0], conn[1])
        try:
            if action == "set":
                w = plan["would_write"]
                await client.set_plan(key, int(w["soc"]), dt_util.parse_datetime(w["time"]))
                self._written[key] = dict(w)
            else:
                await client.delete_plan(key)
                self._written.pop(key, None)
            v.evcc_write = {"at": now.isoformat(), "action": action, "reason": why, "error": None}
            self.evcc_state = await client.state()   # show what evcc has now
        except EvccError as err:
            v.evcc_write = {"at": now.isoformat(), "action": action, "reason": why, "error": err_text(err)}
            _LOGGER.warning("Plugwhen: plan of %s not written into evcc: %s", v.name, err)
        self._evcc_store.async_delay_save(self._evcc_data, 5)

    def evcc_plan_inputs(self, v: Vehicle, now: datetime) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str, str | None]:
        """For the card "Plan for evcc": (first needed departure with its target, learned week, reason, lasts until).
        The target of a departure is the one Plugwhen plans for that weekday (reserve or learned kilometres)."""
        capacity = float(v.cfg.get(V_CAPACITY) or 60.0)

        def target(weekday: int, dep: datetime | None = None) -> float:
            cal = self._trip_at(v, dep) is not None
            t = compute_need(self._plan_for(v, dep, weekday), v.reserve_km, None, capacity, v.consumption,
                             learn_km=v.learn_km or cal, long_days=self._long_days(v, dep), min_soc=self._min_soc(v), mode=self._need_mode(v)).target_soc
            if dep is not None and dep == v.departure and v.need is not None and v.need.source in ("ahead", "evening_before"):
                a = v.ahead or {}
                t = max(t, a.get("grid_soc") or a.get("wanted_soc") or v.need.target_soc)   # a fill for several days: evcc charges to it too
            if dep is not None and v.weekly_full and self._weekly_applies(v, now, dep):   # once a week full also into evcc
                t = max(t, v.weekly_target)
            return t

        week = []
        for wd in range(7):
            p = v.model.plan(wd)
            hour = p.departure_early if p.departure_early is not None else p.departure_hour
            if hour is None or p.samples < MIN_SAMPLES or (p.drive_share or 0.0) < MIN_DRIVE_SHARE:
                continue
            week.append({"weekday": wd, "hour": hour, "target_soc": target(wd)})
        h = v.horizon or {}
        if v.soc is None:
            return None, week, "unknown_soc", None
        a = v.ahead or {}
        by = dt_util.parse_datetime(str((v.pre_evening or {}).get("by") or ""))
        if by is not None and by > now and v.need is not None:
            # charged before the first trip for tomorrow's later one (vorabend.py): evcc gets that deadline and target too
            return {"departure": by, "target_soc": max(v.need.target_soc, float(a.get("wanted_soc") or 0.0))}, week, "planned", None
        if a.get("filling") and v.departure is not None and v.need_must is not None:
            # a fill for several days runs: evcc charges to it by the next departure - also once the next trip alone is
            # covered (the look-ahead below only knows the next trips' own targets and would say "covered")
            want = a.get("grid_soc") or a.get("wanted_soc") or a.get("target_soc")   # 0.11.0: comfort sun first - evcc only the grid part
            if want and float(want) > v.need_must.target_soc + 0.5:
                return {"departure": v.departure, "target_soc": float(want)}, week, "planned", None
        if h.get("status") != "ok":
            return None, week, "no_departure", None
        fn = h.get("first_need")
        if not fn:
            return None, week, "covered", h.get("lasts_until")
        dep = dt_util.parse_datetime(str(fn.get("departure") or ""))
        if dep is None:
            return None, week, "no_departure", None
        return {"departure": dep, "target_soc": target(dt_util.as_local(dep).weekday(), dep)}, week, "planned", None

    async def _refresh_evcc(self, now: datetime) -> None:
        """Read evcc's state once per run, only if a vehicle names its evcc car. A failure leaves the cars as without evcc."""
        conn = self.evcc_connection()
        if conn is None or not any(v.cfg.get(V_EVCC_VEHICLE) for v in self.vehicles.values()):
            self.evcc_state, self.evcc_info = None, ({"source": conn[2], "used": False} if conn else {})
            return
        try:
            self.evcc_state = await EvccClient(self.evcc_session(), conn[0], conn[1]).state()
            self.evcc_info = {"source": conn[2], "used": True, "ok": True, "at": now.isoformat()}
        except EvccError as err:
            self.evcc_state = None
            self.evcc_info = {"source": conn[2], "used": True, "ok": False, "error": err_text(err)}
            _LOGGER.debug("Plugwhen: evcc not readable: %s", err)

    # ---------- reading ----------

    def _state(self, eid: str | None):
        return self.hass.states.get(eid) if eid else None

    def _float(self, eid: str | None) -> float | None:
        st = self._state(eid)
        if st is None or st.state in _BAD:
            return None
        try:
            return float(st.state)
        except ValueError:
            return None

    def _age_s(self, eid: str | None, now: datetime) -> float | None:
        """Seconds since the entity's state was last written (also when the value did not change)."""
        st = self._state(eid)
        if st is None:
            return None
        stamp = max(st.last_updated, getattr(st, "last_reported", st.last_updated))
        return max(0.0, (now - stamp).total_seconds())

    def _is_on(self, eid: str | None) -> bool | None:
        st = self._state(eid)
        if st is None or st.state in _BAD:
            return None
        return st.state == "on"

    def _unit(self, eid: str | None) -> str | None:
        st = self._state(eid)
        return st.attributes.get("unit_of_measurement") if st else None

    async def _stat_units(self, ids) -> dict[str, str | None]:
        """The unit each statistic is stored in (the recorder's metadata), else the unit of the entity's state. The statistics
        are read right after a start, often before the sensor has a state: field 29.11.2026, the Wattpilot counter (Wh) came
        23 s after Plugwhen, its energy was taken as kWh (1000 times too much), nothing could be learned and the stored
        capacity factor was dropped. The metadata is there from the first second."""
        out = {e: self._unit(e) for e in ids if e}
        if not out:
            return out
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import get_metadata

            meta = await get_instance(self.hass).async_add_executor_job(partial(get_metadata, self.hass, statistic_ids=set(out)))
            for eid, (_mid, m) in (meta or {}).items():
                unit = m.get("unit_of_measurement") if isinstance(m, dict) else None
                if eid in out and unit:
                    out[eid] = unit
        except Exception as err:  # noqa: BLE001 - without metadata the state's unit stays (as before)
            _LOGGER.debug("Plugwhen: statistics units not read: %s", err)
        return out

    # ---------- learning from the long-term statistics ----------

    async def _load_history(self, v: Vehicle, now: datetime) -> None:
        v.history_at = now  # also after a failure: try again in an hour
        odo_id, soc_id, wbs = v.cfg.get(V_ODOMETER), v.cfg.get(V_SOC), self.wallboxes(v)
        temp_id = self._outdoor_entity()
        ids = {e for e in (odo_id, soc_id, temp_id, *wbs) if e}
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import statistics_during_period

            stats = await get_instance(self.hass).async_add_executor_job(
                statistics_during_period, self.hass, now - timedelta(days=HISTORY_DAYS), now, ids, "hour", None,
                {"state", "mean", "max", "change"},
            )
        except Exception as err:  # noqa: BLE001 - the planner must not break because the history is missing
            v.history_error = err_text(err)
            _LOGGER.warning("Plugwhen: history of %s could not be read: %s", v.name, err)
            return
        units = await self._stat_units(ids)

        def series(eid: str | None, first: str, second: str, convert) -> list[tuple[datetime, float | None]]:
            if not eid:
                return []
            unit = units.get(eid) if eid in units else self._unit(eid)
            out = []
            for row in stats.get(eid, []):
                val = row.get(first)
                if val is None:
                    val = row.get(second)
                out.append((dt_util.as_local(dt_util.utc_from_timestamp(row["start"])), convert(val, unit)))
            return out

        soc_series = series(soc_id, "mean", "state", lambda x, _u: x)
        hourly_wb = self._car_energy(v, stats, soc_series, units)
        if hourly_wb is not None:
            v.habit = charging_habit(hourly_wb, now)
        odometer = series(odo_id, "state", "max", to_km)
        if not odometer:
            v.history_error = "no statistics for the odometer (the sensor needs a state class)"
            return
        records = records_from_hourly(
            odometer,
            soc_series,
            cumulative(hourly_wb) if hourly_wb else None,
            float(v.cfg.get(V_CAPACITY) or 0) or None,
            temp_c=series(temp_id, "mean", "state", _to_celsius) or None,
            plug_pulls=v.pulls.by_day() or None,   # 0.11.0: the departure to the minute where the plug was pulled
        )
        v.records = records
        self._learn_efficiency(v, records, charge_sessions(soc_series, hourly_wb, float(v.cfg.get(V_CAPACITY) or 0) or None), now.date())
        skip = await self._calendar_days(v, now)   # special trips from the calendar are exceptions, not the usual week
        model = MobilityModel()
        for r in records:
            if r.day not in skip:
                model.add_day(r)
        v.trip_days_skipped = sum(1 for r in records if r.day in skip)
        v.model, v.history_days, v.history_error = model, len(records), None
        try:
            v.fleet_model = self._car_model(v)
        except Exception:  # noqa: BLE001 - only for the fleet values
            v.fleet_model = None
        _LOGGER.debug("Plugwhen: %s learned from %s days", v.name, len(records))

    # ---------- departure, need, plan, warning ----------

    def _learned_departure(self, v: Vehicle, now: datetime) -> datetime | None:
        for d in range(LOOKAHEAD_DAYS + 1):
            day = (now + timedelta(days=d)).date()
            p = v.model.plan(day.weekday())
            target = p.departure_early if p.departure_early is not None else p.departure_hour   # the early departure: ready in time
            if target is None or p.samples < MIN_SAMPLES or (p.drive_share or 0.0) < MIN_DRIVE_SHARE:
                continue
            dep = at_hour(day, target, now.tzinfo)
            if dep > now:
                return dep
        return None

    def _departure(self, v: Vehicle, now: datetime) -> tuple[datetime | None, str | None]:
        """The departure an entity names wins over the learned one."""
        eid = v.cfg.get(V_DEPARTURE)
        if eid:
            st = self._state(eid)
            dep = departure_from_state(st.state, now) if st is not None else None
            trip = self._next_trip(v, now)
            tdep = dt_util.parse_datetime(trip["departure"]) if trip else None
            if dep is not None and (tdep is None or dep <= tdep):
                return dep, "entity"
            if tdep is not None:
                return tdep, "calendar"
        dep = self._learned_departure(v, now)
        trip = self._next_trip(v, now)
        if trip is not None:
            # a trip in the calendar before the learned departure comes first; one shortly after it is the same trip (as in
            # the look-ahead, horizon.with_calendar). A later one on the same day is a trip of its own: the learned
            # departure stays the next one, or everything (need, warning, promise, safety check) would count for the
            # evening while the car leaves in the morning (review 19.11.2026)
            tdep = dt_util.parse_datetime(trip["departure"])
            if tdep is not None and (dep is None or tdep <= dep + SAME_TRIP_WINDOW):
                return tdep, "calendar"
        return dep, ("learned" if dep is not None else None)

    # ---------- potential calculator ----------

    def _waechter_values(self) -> dict[str, Any]:
        """Settings and measured peaks of the chosen quarter-hour peak guard, read from its entities (nothing is imported)."""
        wid = self.entry.options.get(O_WAECHTER)
        entry = self.hass.config_entries.async_get_entry(wid) if wid else None
        if entry is None:
            return {}
        from homeassistant.helpers import entity_registry as er

        ents = {str(e.unique_id): e.entity_id for e in er.async_entries_for_config_entry(er.async_get(self.hass), wid)}
        num = lambda key: self._float(ents.get(f"{wid}_{key}"))  # noqa: E731
        out: dict[str, Any] = {"grid_energy": without_secrets({**entry.data, **entry.options}).get("grid_energy") or None}
        for key in ("limit", "margin", "price_low", "price_high", "price_threshold"):
            out[key] = num(key)
        mp = self._state(ents.get(f"{wid}_month_peak"))
        measured = {}
        for m in (mp.attributes.get("months") if mp else None) or []:
            try:
                if abs(float(m["peak_kw"]) - float(m["peak_without_kw"])) < 0.01:   # only months the guard did not change
                    measured[str(m["month"])] = float(m["peak_without_kw"])
            except (KeyError, TypeError, ValueError):
                continue
        out["measured"] = measured
        return out

    async def _potential_and_tell(self, v: Vehicle) -> None:
        await self.async_potential(v)
        async_dispatcher_send(self.hass, self.signal)

    async def async_potential(self, v: Vehicle, days: int = POTENTIAL_DAYS) -> dict[str, Any]:
        """Replay the last `days` with other ways of charging (see potential.py). Read-only; the result goes to the sensor."""
        now = dt_util.now()
        v.potential_at = now
        w = self._waechter_values()
        grid_id = self.entry.options.get(O_GRID_ENERGY) or w.get("grid_energy")
        wbs, odo_id, soc_id = self.wallboxes(v), v.cfg.get(V_ODOMETER), v.cfg.get(V_SOC)
        wb_id = wbs[0] if wbs else None
        missing = [k for k, e in (("grid_energy", grid_id), ("wallbox_energy", wb_id), ("odometer", odo_id)) if not e]
        if missing:
            v.potential = {"status": "no_data", "missing": missing, "computed_at": now.isoformat()}
            return v.potential
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import statistics_during_period

            stats = await get_instance(self.hass).async_add_executor_job(
                statistics_during_period, self.hass, now - timedelta(days=days), now, {grid_id, odo_id, *wbs, *([soc_id] if soc_id else [])},
                "hour", None, {"change", "state", "mean"},
            )
        except Exception as err:  # noqa: BLE001 - a calculation that cannot run must not disturb the planner
            v.potential = {"status": "no_data", "error": err_text(err), "computed_at": now.isoformat()}
            return v.potential
        units = await self._stat_units({grid_id, odo_id, *wbs})

        def hourly(eid: str, field: str, convert) -> dict[datetime, float]:
            unit = units.get(eid) if eid in units else self._unit(eid)
            out = {}
            for row in stats.get(eid, []):
                val = convert(row.get(field), unit)
                if val is not None:
                    out[dt_util.as_local(dt_util.utc_from_timestamp(row["start"]))] = val
            return out

        grid = clean_grid(hourly(grid_id, "change", to_kwh))
        soc_rows = [(dt_util.as_local(dt_util.utc_from_timestamp(r["start"])), r.get("mean") if r.get("mean") is not None else r.get("state"))
                    for r in stats.get(soc_id, [])] if soc_id else []
        car = {t: max(0.0, x) for t, x in (self._car_energy(v, stats, soc_rows, units) or {}).items()}
        odo = hourly(odo_id, "state", to_km)
        ks = sorted(odo)
        trips = [b for a, b in zip(ks, ks[1:]) if 0.5 < odo[b] - odo[a] < 400]
        low = self.entry.options.get(O_PRICE_LOW) or w.get("price_low")
        prices = None
        if low:
            high = self.entry.options.get(O_PRICE_HIGH) or w.get("price_high") or low
            threshold = self.entry.options.get(O_PRICE_THRESHOLD)
            if threshold is None:
                threshold = w.get("price_threshold") or 0.0
            prices = Prices(float(low), float(high), float(threshold))
        guard_kw = (w["limit"] - (w.get("margin") or 0.0)) if w.get("limit") else None
        full = float(v.cfg.get(V_CHARGE_MAX, DEFAULT_CHARGE_MAX))
        result = calculate_potential(
            grid, car, trips, full_kw=full, min_kw=float(v.cfg.get(V_CHARGE_MIN, DEFAULT_CHARGE_MIN)),
            fixed_kw=min(full, POTENTIAL_FIXED_KW), guard_kw=guard_kw, quarter_add_kw=self.quarter_add_fn(),
            prices=prices, measured_peaks=w.get("measured") or None, plugged=v.plug_log.intervals() or None,
        )
        result.update({
            "computed_at": now.isoformat(), "history_days": days,
            "sources": {"grid_energy": grid_id, "wallbox_energy": wbs if len(wbs) > 1 else wb_id, "odometer": odo_id,
                        "prices": "settings" if self.entry.options.get(O_PRICE_LOW) else ("guard" if w.get("price_low") else None),
                        "guard_kw": guard_kw, "quarter_add": self._add_model.summary(), "quarter_add_default_kw": POTENTIAL_QUARTER_ADD_KW},
        })
        v.potential = result
        return result

    def _load_entity(self) -> str | None:
        """The load forecast sensor: an entity named in the settings, else the one of the chosen quarter-hour peak guard."""
        explicit = self.entry.options.get(O_LOAD)
        if explicit:
            return explicit
        entry_id = self.entry.options.get(O_WAECHTER)
        if not entry_id:
            return None
        from homeassistant.helpers import entity_registry as er

        return pick(((e.entity_id, e.domain, e.unique_id) for e in er.async_entries_for_config_entry(er.async_get(self.hass), entry_id)),
                    "sensor", "_forecast_peak")

    def _load_inputs(self, now: datetime) -> tuple[list[dict[str, Any]] | None, float | None]:
        st = self._state(self._load_entity())
        if st is None or st.state in _BAD:
            return None, None
        # the house alone if the guard offers it (from 0.14.1): its own `hours` contain the expected charging of the car, and the
        # car Plugwhen plans must not count as load against itself (otherwise there is "no room" every night)
        quarters = load_from_hours(st.attributes.get("hours_house") or st.attributes.get("hours"), now.tzinfo)
        try:
            target = float(st.attributes.get("target_kw")) if st.attributes.get("target_kw") is not None else None
        except (TypeError, ValueError):
            target = None
        return (quarters or None), target

    async def _solar_kw(self) -> dict[datetime, float] | None:
        """PV forecast per quarter hour from whatever solar forecast the Energy dashboard uses (Forecast.Solar, Solcast,
        Open-Meteo ...). None without one: the plan then simply spreads (households without solar)."""
        try:
            from homeassistant.components.energy.data import async_get_manager
            from homeassistant.components.energy.websocket_api import async_get_energy_platforms

            manager = await async_get_manager(self.hass)
            entries: list[str] = []
            for source in (manager.data or {}).get("energy_sources", []):
                if source.get("type") == "solar":
                    entries += source.get("config_entry_solar_forecast") or []
            if not entries:
                return None
            platforms = await async_get_energy_platforms(self.hass)
            hourly: dict[datetime, float] = {}
            for entry_id in entries:
                ce = self.hass.config_entries.async_get_entry(entry_id)
                if ce is None or ce.domain not in platforms:
                    continue
                forecast = await platforms[ce.domain](self.hass, entry_id)
                for iso, wh in ((forecast or {}).get("wh_hours") or {}).items():
                    t = dt_util.parse_datetime(iso)
                    if t is not None:
                        t = dt_util.as_local(t)
                        hourly[t] = hourly.get(t, 0.0) + float(wh) / 1000.0
            return {t.replace(minute=m): kw for t, kw in hourly.items() for m in (0, 15, 30, 45)} or None
        except Exception as err:  # noqa: BLE001 - the sun is optional
            _LOGGER.debug("Plugwhen: no solar forecast: %s", err)
            return None

    def _availability(self, now: datetime) -> tuple[dict[datetime, float] | None, str | None]:
        """Available power: the availability entity (if chosen) and the solar forecast (if on), the larger per quarter hour."""
        from_entity = None
        st = self._state(self.entry.options.get(O_AVAIL))
        if st is not None and st.state not in _BAD:
            from_entity = availability_from_attributes(dict(st.attributes), now)
        from_sun = None
        if self.entry.options.get(O_SOLAR, True):
            from_sun = surplus_from_solar(self._solar_scaled(), self.solar_deduct_kw(), now)
        source = "+".join(n for n, s in (("entity", from_entity), ("solar", from_sun)) if s) or None
        return merge_available(from_entity, from_sun), source

    # ---------- learned house-specific numbers ----------

    def quarter_add_fn(self):
        """How far a quarter hour lies above its hour's mean, as a function of the house load: learned for the house alone (hours without
        wallbox charging) by load level; the default applies for a level that has too few hours."""
        model = self._add_model

        def add(house_kw: float) -> float:
            v = model.value(house_kw)
            return POTENTIAL_QUARTER_ADD_KW if v is None else v

        return add

    def _day_load(self) -> tuple[float | None, int]:
        """The house load in the day from the measured sun windows of the local log (kW, windows), cached until a window is added
        or the day changes. The log lives in its own store, so the value is back right after a restart."""
        proto = getattr(self, "protokoll", None)
        rows = proto.windows.rows if proto is not None else []
        today = dt_util.now().date()
        key = (len(rows), rows[-1].get("t") if rows else None, today)
        cached = getattr(self, "_day_load_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        value = day_load_from_windows(rows, today)
        self._day_load_cache = (key, value)
        return value

    def solar_deduct_kw(self) -> float:
        """What the house (and a home battery) takes off the solar forecast first. The setting if given. Else learned from the house
        load in the day (PV + grid - wallbox in the measured sun windows, `calibrate.day_load_from_windows`), from 3 windows on and
        softly blended with the old value. The old value - the learned night-time base load, else the default 0.5 kW - stays
        while there are too few windows. (Until 0.10.1 only the night-time base load was used: the lowest net import of the night
        is no house load in the day and was far too small, 0.27 against about 1 kW on 21.11.2026.)"""
        return solar_deduct(self.entry.options.get(O_SOLAR_DEDUCT), self._calib.get("base_load_kw"), self._day_load(),
                            DEFAULT_SOLAR_DEDUCT)[0]

    def solar_deduct_source(self) -> str:
        """setting, learned_day (house load in the day), learned (night-time base load) or default."""
        return solar_deduct(self.entry.options.get(O_SOLAR_DEDUCT), self._calib.get("base_load_kw"), self._day_load(),
                            DEFAULT_SOLAR_DEDUCT)[1]

    def solar_deduct_info(self) -> dict[str, Any]:
        """For the sensor: the night value, the day value and on how many sun windows it rests."""
        day_kw, n = self._day_load()
        return {"solar_deduct_night_kw": self._calib.get("base_load_kw"), "solar_deduct_day_kw": day_kw, "solar_deduct_windows": n}

    def solar_factor(self) -> float | None:
        return self._solar_acc.factor()

    def _solar_scaled(self) -> dict[datetime, float] | None:
        f = self._solar_acc.factor()
        if not self._solar or f is None or abs(f - 1.0) < 0.005:
            return self._solar
        return {t: kw * f for t, kw in self._solar.items()}

    def _note_solar_prediction(self, now: datetime) -> None:
        """Remember what the forecast says for the coming days (the last value before midnight counts)."""
        if not self._solar:
            return
        per_day: dict = {}
        for t, kw in self._solar.items():
            if t.date() > now.date():
                per_day[t.date()] = per_day.get(t.date(), 0.0) + kw / 4.0     # four quarter hours of one hourly kW
        for d, kwh in per_day.items():
            self._solar_acc.predict(d, kwh)
        if per_day:
            self._save_calib()

    async def _check_solar(self, now: datetime) -> None:
        """Pair the remembered forecasts of past days with what the solar plant really produced (Energy dashboard, daily statistics).
        Its own step, every 15 minutes: before, it ran once a day inside the calibration and was skipped whenever an earlier part failed
        (e.g. the recorder not ready right after a restart), so the solar check stayed at 0 days."""
        info = self.solar_check = {"at": now.isoformat(), "pending": len(self._solar_acc.pending), "days": len(self._solar_acc.days),
                                   "sources": [], "error": None}
        try:
            solar_ids = await self._solar_production_ids()
            info["sources"] = solar_ids
            if not solar_ids or not any(k < now.date().isoformat() for k in self._solar_acc.pending):
                return
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import statistics_during_period

            stats = await get_instance(self.hass).async_add_executor_job(
                statistics_during_period, self.hass, now - timedelta(days=SOLAR_CHECK_DAYS), now, set(solar_ids), "day", {"energy": "kWh"}, {"change"})
            per_day: dict = {}
            for sid in solar_ids:
                for r in stats.get(sid, []):
                    if r.get("change") is not None:
                        d = dt_util.as_local(dt_util.utc_from_timestamp(r["start"])).date()
                        per_day[d] = per_day.get(d, 0.0) + float(r["change"])
            added = sum(1 for d, kwh in per_day.items() if d < now.date() and self._solar_acc.measured(d, kwh))
            for k in [k for k in self._solar_acc.pending if k < (now.date() - timedelta(days=SOLAR_CHECK_DAYS)).isoformat()]:
                del self._solar_acc.pending[k]   # too old to be measured any more
            if added:
                self._save_calib()
            info.update(pending=len(self._solar_acc.pending), days=len(self._solar_acc.days), added=added)
        except Exception as err:  # noqa: BLE001 - optional; tried again in 15 minutes
            info["error"] = err_text(err)
            _LOGGER.debug("Plugwhen: solar check skipped: %s", err)

    def _save_calib(self) -> None:
        self._calib_store.async_delay_save(lambda: {"calib": self._calib, "solar": self._solar_acc.to_dict(), "add": self._add_model.to_dict()}, 30)

    # ---------- outdoor temperature (optional: consumption per km by temperature) ----------

    def _outdoor_entity(self) -> str | None:
        return self.entry.options.get(O_OUTDOOR_TEMP) or self._waechter_cfg().get("outdoor_temp_entity") or None

    def _weather_entity(self) -> str | None:
        return self.entry.options.get(O_WEATHER) or self._waechter_cfg().get("weather_entity") or None

    async def _refresh_weather(self) -> None:
        """Hourly temperature forecast of the weather entity (none: the outdoor sensor's value is used near the departure)."""
        eid = self._weather_entity()
        if not eid:
            self._wx = {}
            return
        try:
            resp = await self.hass.services.async_call(
                "weather", "get_forecasts", {"entity_id": eid, "type": "hourly"}, blocking=True, return_response=True)
            unit = (self._state(eid).attributes.get("temperature_unit") if self._state(eid) else None)
            out: dict[datetime, float] = {}
            for row in ((resp or {}).get(eid) or {}).get("forecast") or []:
                t = dt_util.parse_datetime(str(row.get("datetime") or ""))
                c = _to_celsius(row.get("temperature"), unit)
                if t is not None and c is not None:
                    out[dt_util.as_local(t).replace(minute=0, second=0, microsecond=0)] = c
            self._wx = out
        except Exception as err:  # noqa: BLE001 - the temperature is optional
            _LOGGER.debug("Plugwhen: no weather forecast from %s: %s", eid, err)
            self._wx = {}

    def _temp_at(self, when: datetime, now: datetime) -> float | None:
        """Outdoor temperature at `when`: the forecast hour, else the sensor's current value if `when` is within a day."""
        hour = when.replace(minute=0, second=0, microsecond=0)
        if hour in self._wx:
            return self._wx[hour]
        eid = self._outdoor_entity()
        if eid and when - now <= timedelta(hours=24):
            return _to_celsius(self._float(eid), self._unit(eid))
        return None

    def _waechter_cfg(self) -> dict[str, Any]:
        wid = self.entry.options.get(O_WAECHTER)
        entry = self.hass.config_entries.async_get_entry(wid) if wid else None
        return without_secrets({**entry.data, **entry.options}) if entry else {}   # never another integration's password

    async def _solar_production_ids(self) -> list[str]:
        try:
            from homeassistant.components.energy.data import async_get_manager

            manager = await async_get_manager(self.hass)
            out = []
            for source in (manager.data or {}).get("energy_sources", []):
                if source.get("type") == "solar" and source.get("stat_energy_from"):
                    out.append(source["stat_energy_from"])
            return out
        except Exception:  # noqa: BLE001 - optional
            return []

    async def _calibrate(self, now: datetime) -> None:
        """Learn the house-specific numbers from the recorder, once a day in the background. Every number keeps its default
        until there is enough data; nothing here can break the plan."""
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import statistics_during_period
        except Exception:  # noqa: BLE001
            return
        wcfg = self._waechter_cfg()
        grid_power = wcfg.get("grid_power")
        grid_energy = self.entry.options.get(O_GRID_ENERGY) or wcfg.get("grid_energy")
        changed = False
        rec = get_instance(self.hass)
        try:
            if grid_power:
                stats = await rec.async_add_executor_job(
                    statistics_during_period, self.hass, now - timedelta(days=10), now, {grid_power}, "5minute", None, {"mean"})
                unit = ((await self._stat_units({grid_power})).get(grid_power) or "W").strip().lower()
                scale = 0.001 if unit == "w" else 1.0
                series = [(dt_util.as_local(dt_util.utc_from_timestamp(r["start"])), (float(r["mean"]) * scale) if r.get("mean") is not None else None)
                          for r in stats.get(grid_power, [])]
                wb_ids = {w for x in self.vehicles.values() for w in self.wallboxes(x)}
                wb_hourly = None
                if wb_ids:   # hours without wallbox energy are the house alone
                    wstats = await rec.async_add_executor_job(
                        statistics_during_period, self.hass, now - timedelta(days=10), now, wb_ids, "hour", None, {"change"})
                    wb_hourly = {}
                    wunits = await self._stat_units(wb_ids)
                    for wid in wb_ids:
                        wunit = wunits.get(wid)
                        for r in wstats.get(wid, []):
                            if r.get("change") is not None:
                                k = dt_util.as_local(dt_util.utc_from_timestamp(r["start"]))
                                wb_hourly[k] = wb_hourly.get(k, 0.0) + (to_kwh(float(r["change"]), wunit) or 0.0)
                samples = quarter_add_samples(series, wb_hourly)
                if samples:
                    self._add_model.merge(samples, house_only=wb_hourly is not None)
                    changed = True
            if grid_energy:
                stats = await rec.async_add_executor_job(
                    statistics_during_period, self.hass, now - timedelta(days=14), now, {grid_energy}, "hour", None, {"change"})
                unit = (await self._stat_units({grid_energy})).get(grid_energy)
                hourly = {dt_util.as_local(dt_util.utc_from_timestamp(r["start"])): to_kwh(float(r["change"]), unit)
                          for r in stats.get(grid_energy, []) if r.get("change") is not None}
                b = base_load_from_hourly(hourly)
                if b is not None:
                    self._calib["base_load_kw"], changed = b, True
        except Exception as err:  # noqa: BLE001 - the recorder may be busy or a sensor without statistics
            _LOGGER.debug("Plugwhen: calibration skipped: %s", err)
        if changed:
            self._calib["at"] = now.isoformat()
            self._save_calib()
            for v in self.vehicles.values():
                v.potential_at = None            # the potential uses the learned quarter add: compute again soon

    # ---------- plug-in times ----------

    async def _seed_plugs(self, v: Vehicle) -> None:
        eid = v.cfg.get(V_PLUGGED)
        now = dt_util.now()
        try:
            from homeassistant.components.recorder import get_instance, history

            states = await get_instance(self.hass).async_add_executor_job(
                lambda: history.get_significant_states(self.hass, now - timedelta(days=30), now, [eid],
                                                       significant_changes_only=False, no_attributes=True))
            seq = [(dt_util.as_local(s.last_changed), None if s.state in _BAD else s.state == "on") for s in states.get(eid, [])]
            if v.plug_log.seed(seq):
                self._save_plugs()
                _LOGGER.debug("Plugwhen: %s plug-in times of %s taken from the recorder", len(v.plug_log.items), v.name)
        except Exception as err:  # noqa: BLE001 - without the history the log simply starts now
            _LOGGER.debug("Plugwhen: plug history of %s not readable: %s", v.name, err)
        finally:
            v.plug_seeding = False
        self._compute(v, dt_util.now())   # catch up with the current state

    def _note_pull(self, event) -> None:
        """The plug sensor went from on straight to off: the minute of the pull (the departure to the minute). Not over
        unknown/unavailable (a restart or a dropout is no departure); on again within two minutes was a flicker."""
        data = getattr(event, "data", None) or {}
        eid, old, new = data.get("entity_id"), data.get("old_state"), data.get("new_state")
        if not eid or old is None or new is None:
            return
        for v in self.vehicles.values():
            if v.cfg.get(V_PLUGGED) != eid:
                continue
            when = dt_util.as_local(new.last_changed)
            changed = False
            if old.state == "on" and new.state == "off":
                changed = v.pulls.add(when)
                v.pulls.trim(when)
            elif old.state == "off" and new.state == "on":
                changed = v.pulls.replugged(when)
            if changed:
                self._save_plugs()

    def _note_evcc_pull(self, v: Vehicle, now: datetime) -> None:
        """evcc without a plug sensor: plugged in at the last run and not now (both known): a pull, to the minute of the run."""
        if v.cfg.get(V_PLUGGED):
            return
        now_plugged = v.evcc_live.get("plugged") if v.evcc_live else None
        if v.pull_prev is True and now_plugged is False and v.pulls.add(now):
            v.pulls.trim(now)
            self._save_plugs()
        v.pull_prev = now_plugged if isinstance(now_plugged, bool) else None

    async def _backfill_pulls(self, v: Vehicle) -> None:
        """The plug pulls of the last BACKFILL_DAYS from the recorder (only on -> off, as while running). Without the recorder:
        nothing, silently."""
        eid = v.cfg.get(V_PLUGGED)
        now = dt_util.now()
        start = now - timedelta(days=BACKFILL_DAYS)
        try:
            from homeassistant.components.recorder import get_instance, history

            states = await get_instance(self.hass).async_add_executor_job(
                lambda: history.get_significant_states(self.hass, start, now, [eid],
                                                       significant_changes_only=False, no_attributes=True))
            seq = [(dt_util.as_local(s.last_changed), s.state) for s in states.get(eid, [])]
            if v.pulls.merge(backfill_pulls(seq, dt_util.as_local(start))):
                v.pulls.trim(now)
                self._save_plugs()
                v.history_at = None   # learn again with the minutes
        except Exception as err:  # noqa: BLE001 - without the recorder the pulls start now
            _LOGGER.debug("Plugwhen: plug pulls of %s not readable: %s", v.name, err)

    def _track_plug(self, v: Vehicle, now: datetime) -> None:
        self._note_evcc_pull(v, now)
        st = self._state(v.cfg.get(V_PLUGGED))
        if v.plug_seeding or v.plugged is None or v.plugged == v.plug_log.open:
            return
        if st is not None:
            when = dt_util.as_local(st.last_changed) if st.last_changed <= now else now
        elif v.evcc_live is not None:   # from evcc: known to the minute of the run
            when = now
        else:
            return
        if v.plug_log.change(v.plugged, when):
            v.plug_log.trim(now)
            self._save_plugs()

    def _save_plugs(self) -> None:
        self._plug_store.async_delay_save(self._plug_data, 10)

    def _plug_data(self) -> dict[str, Any]:
        """The store of the plug-in times; "where" (0.10.3) = on the road / away per car. An older Plugwhen reads only "vehicles"."""
        return {"vehicles": {v.sub_id: v.plug_log.items for v in self.vehicles.values()},
                "where": {v.sub_id: v.where for v in self.vehicles.values() if v.where},
                "pulls": {v.sub_id: v.pulls.to_dict() for v in self.vehicles.values() if v.pulls.days}}

    def _restore_where(self, stored: Any) -> None:
        """After a restart: on the road / away as it was (a store without it, or a broken one: nothing known, as before)."""
        where = stored.get("where") if isinstance(stored, dict) else None
        for v in self.vehicles.values():
            got = where.get(v.sub_id) if isinstance(where, dict) else None
            v.where = dict(got) if isinstance(got, dict) else {}

    # ---------- on the road or away from home (0.10.3, unterwegs.py) ----------
    # Only the display ("what to do today") and the reminder "please plug in" use it. The plan, the evcc plan, the wallbox and the
    # safety check never read it.

    def _track_where(self, v: Vehicle, now: datetime) -> None:
        """One look at the plug state and the odometer; a change is kept with the plug-in times (a restart during a trip)."""
        try:
            odo = v.cfg.get(V_ODOMETER)
            km = to_km(self._float(odo), self._unit(odo)) if odo else None
            new = uw.step(v.where, now, plugged=v.plugged, odometer_km=km)
            if new != v.where:
                v.where = new
                self._save_plugs()
        except Exception as err:  # noqa: BLE001 - a display must never disturb the planning
            _LOGGER.debug("Plugwhen: on the road of %s not known: %s", v.name, err)

    def _presence(self, v: Vehicle) -> bool | None:
        """What the location set for the car says (its device_tracker, a phone or person): home or not. None = nothing set,
        unavailable, no state yet."""
        entity = str(v.cfg.get(V_PRESENCE) or "").strip()
        st = self.hass.states.get(entity) if entity else None
        if st is None or st.state in ("unknown", "unavailable", ""):
            return None
        return st.state == "home"

    def location(self, v: Vehicle, now: datetime | None = None) -> dict[str, Any]:
        """Where the car is (unterwegs.location): plugged in, the location set for it, or the odometer since the last plug-in."""
        try:
            return uw.location(v.where, now or dt_util.now(), plugged=v.plugged, presence=self._presence(v))
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Plugwhen: location of %s not known: %s", v.name, err)
            return {"state": None, "source": None, "since": None}

    def _compute(self, v: Vehicle | None, now: datetime) -> None:
        """Compute the plans of all cars (one car's change can move the others: the same house, the same peak, maybe the same
        wallbox). One after the other: plugged in first, then by departure; a later car sees what the earlier ones planned."""
        order = plan_order([{"id": x.sub_id, "plugged": x.plugged, "departure": x.departure, "name": x.name} for x in self.vehicles.values()])

        def run(ahead: bool) -> dict[str, tuple[str | None, float]]:
            self._ahead_off = not ahead
            done: list[tuple[set[str], dict]] = []
            try:
                for sid in order:
                    x = self.vehicles[sid]
                    mine = set(self.wallboxes(x))
                    others, blocked = taken_by_others(done, mine)
                    try:
                        self._compute_plan(x, now, others or None, blocked or None)
                    except Exception as err:  # noqa: BLE001 - review fund 7: one car's error never stops the others' plans
                        _LOGGER.warning("Plugwhen: plan of %s not computed: %s", x.name, err)
                        # review fund F: the car keeps its plan of the last run, and the others still see its quarter hours
                    cp = x.charge_plan or {}
                    if cp.get("status") in ("planned", "infeasible") and cp.get("quarters"):
                        done.append((mine, cp["quarters"]))
            finally:
                self._ahead_off = False
            return {sid: ((self.vehicles[sid].charge_plan or {}).get("status"),
                          float((self.vehicles[sid].charge_plan or {}).get("shortfall_kwh") or 0.0)) for sid in order}

        if len(order) > 1:
            # several cars: a charge for several days of one car must never take the time (a shared wallbox) or the room
            # below the peak limit that another car needs for its NEXT trip. First every car's next trip alone; if charging
            # ahead makes a plan impossible that was possible, nobody charges ahead in this run.
            must_only = run(False)
            keys = ("ahead_filling", "ahead_target", "ahead_for")
            fills = {sid: {k: rec[k] for k in keys if k in rec} for sid, rec in self._direct.items() if isinstance(rec, dict)}
            with_ahead = run(True)
            # worse = a plan that was possible is not any more, or more is missing than before (a car that was short already
            # must not lose the rest as well)
            if any((must_only[s][0] != "infeasible" and with_ahead[s][0] == "infeasible")
                   or with_ahead[s][1] > must_only[s][1] + 0.1 for s in order):
                for sid, rec in self._direct.items():   # a fill started in the dropped run never happened
                    if isinstance(rec, dict):
                        for k in keys:
                            rec.pop(k, None)
                        rec.update(fills.get(sid, {}))
                run(False)
        else:
            run(True)
        for sid in order:
            self._shadow_step(self.vehicles[sid], now)

    def insight(self, v: Vehicle) -> dict[str, Any]:
        """Does the learning bring anything for this car (walks through the history; cached until the reserve or the history changes)."""
        key = (v.reserve_km, len(v.records), v.history_at)
        if v.insight_cache is None or v.insight_cache[0] != key:
            v.insight_cache = (key, learning_check(v.records, v.reserve_km))
        return v.insight_cache[1]

    def _shadow_step(self, v: Vehicle, now: datetime) -> None:
        """Learn mode: the decision Plugwhen would take now, written down and compared with the real wallbox. Nothing is switched."""
        if v.mode not in LEARNING_MODES:
            v.decision = None
            return
        v.decision = decide(v.charge_plan, now, v.plugged, v.soc is not None)
        charging = (self._is_on(v.cfg.get(V_CHARGING)) if v.cfg.get(V_CHARGING)
                    else (v.evcc_live["charging"] if v.evcc_live else None))
        energy = None
        wb = self.wallbox_now(v)
        if wb:
            energy = to_kwh(self._float(wb), self._unit(wb))
        if v.shadow.update(now, v.decision, charging, energy):
            self._shadow_store.async_delay_save(
                lambda: {"vehicles": {x.sub_id: x.shadow.to_dict() for x in self.vehicles.values()}}, 30)

    def _compute_plan(self, v: Vehicle, now: datetime, others: dict[datetime, float] | None = None,
                      blocked: set[datetime] | None = None) -> None:
        v.others_kw = others
        v.evcc_live = live_vehicle(self.evcc_state, v.cfg[V_EVCC_VEHICLE]) if v.cfg.get(V_EVCC_VEHICLE) else None
        # a sensor wins; evcc only fills in what no sensor says (and only while evcc has the car at a loadpoint)
        v.plugged = self._is_on(v.cfg.get(V_PLUGGED)) if v.cfg.get(V_PLUGGED) else (v.evcc_live["plugged"] if v.evcc_live else None)
        self._track_plug(v, now)
        self._track_where(v, now)   # 0.10.3: on the road / away (display and reminder only, the plan does not use it)
        v.charging = (self._is_on(v.cfg.get(V_CHARGING)) is True) if v.cfg.get(V_CHARGING) else bool(v.evcc_live and v.evcc_live["charging"])
        seen = {w: to_kwh(self._float(w), self._unit(w)) for w in self.wallboxes(v)}
        if seen:   # which wallbox the car is at: the one whose counter rises while it charges (or is plugged in)
            v.wallbox_active = active_wallbox(v.wallbox_seen, seen, v.charging or v.plugged is True, v.wallbox_active)
            v.wallbox_seen = seen
        v.soc = self._float(v.cfg.get(V_SOC))
        v.soc_age_s = self._age_s(v.cfg.get(V_SOC), now) if v.soc is not None else None
        v.soc_stale = soc_is_stale(v.soc_age_s, float(v.cfg.get(V_SOC_MAX_AGE, DEFAULT_SOC_MAX_AGE_H)), v.charging)
        if v.soc_stale:  # too old to be believed: like an unknown state of charge (no plan, no warning)
            v.soc = None
        v.departure, v.departure_source = self._departure(v, now)
        weekday = (v.departure or (now + timedelta(days=1))).weekday()  # without a departure: tomorrow
        v.plan = self._plan_for(v, v.departure, weekday)
        v.departure_temp_c = self._temp_at(v.departure or now + timedelta(hours=12), now)
        v.consumption, v.consumption_source = v.model.consumption_at(
            v.departure_temp_c, float(v.cfg.get(V_CONSUMPTION, DEFAULT_CONSUMPTION_100)) / 100.0)
        v.fleet_cars = None
        if v.consumption_source in ("config", "rule_config") and self.share_usage:   # no own values yet: the fleet's, if any
            models = self._fleet.get("modelle")
            entry, src = flotte.entry_for(models, flotte.group_of(models, v.fleet_model, self._fleet.get("gruppe")))
            c = flotte.consumption(entry, v.departure_temp_c) if entry else None
            if c is not None:
                v.consumption, v.consumption_source = c, src
                v.fleet_cars = entry.get("autos") if src == "fleet_model" else (self._fleet.get("modelle") or {}).get("autos")
        v.need = compute_need(
            v.plan, v.reserve_km, v.soc, float(v.cfg.get(V_CAPACITY) or 60.0), v.consumption,
            learn_km=v.learn_km or v.departure_source == "calendar", efficiency=self.efficiency_of(v), min_soc=self._min_soc(v),
            mode=self._need_mode(v), long_days=self._long_days(v, v.departure))
        v.need_must, v.ahead = v.need, None
        v.weekly_bonus = False

        max_kw = float(v.cfg.get(V_CHARGE_MAX, DEFAULT_CHARGE_MAX))
        if v.soc is None:  # without the state of charge nothing can be said: no plan, no warning (the sensors say so)
            v.charge_plan = {"status": "unknown_soc", "windows": [], "needed_kwh": None, "planned_kwh": None}
            v.notice = None
            v.stall_since = None
            v.horizon = None
            v.sun_plan = None
            v.load_used = v.availability_used = False
            v.throttle = None
            v.sun_kw_now = None
            return
        load, target_kw = self._load_inputs(now)
        avail, v.availability_source = self._availability(now)
        v.load_used, v.availability_used = load is not None, avail is not None
        v.sun_kw_now = (avail or {}).get(now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)) if avail else None
        before = v.need
        try:
            self._weekly_full(v, now, avail)
        except Exception as err:  # noqa: BLE001 - review 01.12.2026, fund 7: as without the weekly full charge, never no plan
            v.need = before
            v.weekly_deadline = v.weekly_last_day = None
            v.weekly_active = False
            _LOGGER.warning("Plugwhen: weekly full charge of %s not computed: %s", v.name, err)
        v.need_must = v.need   # the next trip alone (with the weekly full charge): what is promised and warned about
        self._look_ahead(v, now, avail, max_kw)
        v.horizon = self._horizon(v, now, avail, max_kw)
        v.sun_plan = self._sun_plan(v, now, avail, max_kw)   # 0.11.0: only shown (dashboard), no message
        self._note_wallbox_start(v)   # only shown next to latest_start: the planning does not use it
        self._evening_before(v, now)
        # without a departure the full charge is due by its deadline (the evening of the last ticked day)
        plan_departure = v.departure or (v.weekly_deadline if v.weekly_active else None)
        if v.pre_evening:   # charged by the departure the car has enough for, not by the later one it is needed for
            plan_departure = dt_util.parse_datetime(v.pre_evening["by"]) or plan_departure
        pref = self._pref_kw(v, max_kw)
        own_pref = float(v.cfg.get(V_CHARGE_PREF, DEFAULT_CHARGE_PREF))
        early = not self._peak_matters()   # where peaks cost nothing: charge as soon as plugged in (a slow car has the whole night)
        # a wallbox without a sun mode (start/stop, mode direct): the plan promises only what it can carry out - grid only, as
        # without a forecast (KONZEPT_ALLE_WALLBOXEN L2); the display keeps the forecast and says so
        # L1: the sun only in hours in which the car is usually plugged in (the running plug-in time in full; without a learned
        # habit only today) - more grid is planned, the sun still comes in through the sun mode (voraus.usable_avail)
        plan_avail = self._usable_avail(v, now, avail) if self._sun_exec(v) else None

        def plan_for(kwh: float, grid_from: datetime | None = None) -> dict[str, Any]:
            return make_plan(
                now, plan_departure or now, kwh, max_kw, float(v.cfg.get(V_CHARGE_MIN, DEFAULT_CHARGE_MIN)),
                load=load, target_kw=target_kw if load is not None else None, available_kw=plan_avail,
                pref_kw=pref, others_kw=others, blocked=blocked, pref_kw2=own_pref if own_pref < pref else None, early=early,
                grid_from=grid_from)

        # 0.11.0: the comfort part sun first - only with a forecast the wallbox can carry out (without one: as before)
        v.charge_plan = self._fit_ahead(v, plan_for, (now, plan_departure) if avail is not None and plan_avail is not None else None)
        # the deadline (F) only needs a forecast to exist; its late plan comes from plan_for, so a start/stop wallbox stays grid only
        v.charge_plan = self._deadline_plan(v, now, v.charge_plan, plan_for, plan_departure, avail, min(pref, own_pref))
        v.weekly_bonus = self._weekly_bonus(v, now, avail, max_kw)
        self._throttle_step(v, now, load, target_kw, others)
        hours =(v.departure - now).total_seconds() / 3600.0 if v.departure else None
        planned = v.charge_plan["planned_kwh"] if v.charge_plan["status"] == "planned" else None
        v.notice = check_ready(   # the next trip alone: nobody is told to plug in for the days after it
            v.need_must, v.soc, plugged=v.plugged, charging=v.charging, hours_to_departure=hours, charge_kw_max=max_kw,
            planned_kwh=planned,
        )
        # safety check: keep the promise for the coming departure, and note when a planned window runs without charging
        self._promise_step(v, now)
        running = self._stall_window(v, now)
        # only a wallbox that says it does not charge counts: one that is not reachable (Wi-Fi restart at night) says nothing
        known = (self._is_on(v.cfg.get(V_CHARGING)) is not None) if v.cfg.get(V_CHARGING) else v.evcc_live is not None
        v.stall_since = sicherheit.stall_start(v.stall_since, now, running, v.plugged, known, v.charging)

    def _promise_step(self, v: Vehicle, now: datetime) -> None:
        """The safety check's promise for the coming departure (sicherheit.update_promise)."""
        still = True   # is the promised departure still expected? A calendar trip the user deleted or a changed entity is not
        if v.promise is not None and v.promise_source == "calendar":
            still = self._trip_at(v, v.promise.departure) is not None
        elif v.promise is not None and v.promise_source == "entity":
            still = False
        target = v.need_must.target_soc if v.need_must is not None else None
        # field 17.12.2026: a plug source that cannot be read right now (wallbox unavailable, evcc without the car) is no
        # "plugged in" - no new promise then; only a car without any plug source works as before
        source = bool(v.cfg.get(V_PLUGGED) or v.cfg.get(V_EVCC_VEHICLE))
        promise = sicherheit.update_promise(v.promise, v.departure, target, v.plugged, now, still, plug_source=source)
        if promise is None or v.promise is None or promise.departure != v.promise.departure:
            v.promise_source = v.departure_source if promise is not None else None
        v.promise = promise

    def _stall_window(self, v: Vehicle, now: datetime) -> bool:
        """Does a planned window run in which the car should charge (for the safety check's stall)? In the mode direct only a grid
        quarter hour (0.11.0): in a sun quarter hour the wallbox is in its sun mode, and a cloud there is normal. In the mixed
        mode only while it really put the wallbox into its grid mode (review 01.12.2026: a grid quarter hour the minimum time
        still keeps in Eco is no stall). Otherwise (evcc) every planned window, as before."""
        if v.mode == "direct":
            state = (v.mix or {}).get("state")
            if state not in (None, "off"):
                # the safety net of mode/buttons is the grid mode or start (L4): the car should charge; next trip decides itself
                if state != "net":
                    return state == "grid"
                try:
                    return self.wallbox_control(v).get("variant") != "trip"
                except Exception:  # noqa: BLE001 - review fund 7: no stall known, the plans of all cars go on
                    return False
            return mb.safety_view(quarter_kind(v.charge_plan, now), None, None)[0]
        return any(w["start"] <= now < w["end"] for w in (v.charge_plan or {}).get("windows") or [])

    def _peak_matters(self) -> bool:
        """Does the height of the grid import cost anything here? Only with a peak guard, a load forecast or a demand charge
        (a price per kW) set. Capping peaks is the guard's job; Plugwhen only plans gently where that is worth something."""
        o = self.entry.options

        def price(key: str) -> float:
            try:
                return float(o.get(key) or 0.0)
            except (TypeError, ValueError):
                return 0.0

        return bool(o.get(O_WAECHTER) or o.get(O_LOAD) or price(O_PRICE_LOW) > 0 or price(O_PRICE_HIGH) > 0)

    def _pref_kw(self, v: Vehicle, max_kw: float) -> float:
        """The lowest power the plan spreads the charging with: the car's preferred power (4 kW by default) where peaks cost
        money. Compactly (at least three quarters of the wallbox power) where they do not - in a country without a demand
        charge flat charging gains nothing and only loses a little in the car's charger - and at a wallbox shared with
        another car, so that the other car still fits into the night."""
        pref = float(v.cfg.get(V_CHARGE_PREF, DEFAULT_CHARGE_PREF))
        if not self._peak_matters() or set(self.wallboxes(v)) & self.shared_wallboxes():
            return max(SHARED_COMPACT * max_kw, pref)
        return pref

    def _usable_avail(self, v: Vehicle, now: datetime, avail: dict[datetime, float] | None) -> dict[datetime, float] | None:
        """L1: the forecast for the plan. A failure in the habit never stops the plan: then the forecast counts as without a habit."""
        try:
            share = self._plug_share(v, now)
        except Exception:  # noqa: BLE001 - the habit only refines the plan
            share = None
        return voraus.usable_avail(now, avail, share, v.plugged)

    @staticmethod
    def _plug_share(v: Vehicle, now: datetime) -> dict[tuple[int, int], float] | None:
        """In which hours of the week the car is usually plugged in (plugs.py), computed once an hour. None = not learned yet."""
        key = (now.replace(minute=0, second=0, microsecond=0), len(v.plug_log.items), v.plug_log.open)
        if v.plug_share_cache is None or v.plug_share_cache[0] != key:
            v.plug_share_cache = (key, v.plug_log.share_by_hour(now))
        return v.plug_share_cache[1]

    def _fit_ahead(self, v: Vehicle, plan_for, sun_first: tuple[datetime, datetime | None] | None = None) -> dict[str, Any]:
        """The plan for the need. `sun_first` (now, plan departure; 0.11.0, only with a forecast the wallbox can use): the comfort
        part of a charge for several days sun first (`_comfort_sun_first`). A charge for several days (or for tomorrow's later trip) that does not fit before the departure (little time, or the peak
        limit) is cut to what fits: the plan must never say "cannot be reached" because of the days after the next trip. If
        not even the next trip fits, the plan is the one for the next trip alone and says so, as before."""
        if sun_first is not None and v.need.source == "ahead":
            try:
                plan = self._comfort_sun_first(v, plan_for, *sun_first)
            except Exception as err:  # noqa: BLE001 - as before: the plan for the whole wish
                _LOGGER.debug("Plugwhen: comfort sun first of %s not computed: %s", v.name, err)
                plan = None
            if plan is not None:
                return plan
        plan = plan_for(v.need.charge_kwh)
        if v.need.source not in ("ahead", "evening_before") or plan.get("status") != "infeasible" or v.need_must is None:
            return plan
        wanted = v.need   # the wallbox and evcc keep getting this (steady), the plan shows what fits
        fit = math.floor(float(plan.get("planned_kwh") or 0.0) * 10.0) / 10.0
        if fit > v.need_must.charge_kwh + 0.5 and v.soc is not None:
            capacity = float(v.cfg.get(V_CAPACITY) or 60.0)
            reach = v.soc + fit * max(0.1, self.efficiency_of(v)) / capacity * 100.0
            v.need = replace(v.need, charge_kwh=fit, target_soc=round(max(v.need_must.target_soc, min(v.need.target_soc, reach)), 1))
        else:
            v.need = v.need_must
        if v.ahead is not None:
            v.ahead = {**v.ahead, "target_soc": v.need.target_soc, "cut_to_fit": True, "wanted_kwh": wanted.charge_kwh,
                       "wanted_soc": wanted.target_soc}
        return plan_for(v.need.charge_kwh)

    def _known_departures(self, v: Vehicle, now: datetime) -> list[datetime]:
        """The departures the deadlines are taken from (sonnenfrist.py): the coming ones (learned, entity, calendar, as the
        look-ahead sees them) and the learned ones of this week that are past already - a weekend is over once the car left."""
        capacity = float(v.cfg.get(V_CAPACITY) or 60.0)
        out = [t.departure for t in self._trips(v, now, capacity)]
        if v.departure is not None:
            out.append(v.departure)
        monday = now.date() - timedelta(days=now.weekday())
        for d in range(now.weekday() + 1):
            day = monday + timedelta(days=d)
            p = v.model.plan(day.weekday())
            target = p.departure_early if p.departure_early is not None else p.departure_hour
            if target is None or p.samples < MIN_SAMPLES or (p.drive_share or 0.0) < MIN_DRIVE_SHARE:
                continue
            dep = at_hour(day, target, now.tzinfo)
            if dep <= now:
                out.append(dep)
        # review B5: an entity departure wins - a learned departure before it is not the car's (sonnenfrist.known)
        return sf.known(out, now, v.departure if v.departure_source == "entity" else None)

    def _deadline_plan(self, v: Vehicle, now: datetime, first: dict[str, Any], plan_for, plan_departure: datetime | None,
                       avail: dict[datetime, float] | None, pref_kw: float) -> dict[str, Any]:
        """The deadline rule (0.11.0, sonnenfrist.py): a plan to the weekend's deadline (the first departure after Sunday 24:00)
        takes the grid as late as it can - before `grid_from` only the sun. The plan as always stays when there is no forecast,
        the plan goes to another departure, or the late grid would not reach the target. Never stops the plan."""
        if avail is None or plan_departure is None or v.need is None:
            return first
        try:
            # the weekend's deadline and the weekly full charge's (G): for the plan the one it goes to; both on the same
            # departure: the earlier one (its latest grid start is the earlier one - the target before the sun)
            found = [("weekend", sf.weekend_deadline(now, self._known_departures(v, now)))]
            if v.weekly_active and v.weekly_deadline is not None:
                found.append(("weekly_full", v.weekly_deadline))
            mine = sorted(((k, d) for k, d in found if d is not None and sf.applies(plan_departure, d)),
                          key=lambda x: (sf.as_utc(x[1]), x[0] != "weekly_full"))
            if not mine:
                return first
            kind, deadline = mine[0]
            plan, gf, why = sf.two_stage(first, plan_for, v.need.charge_kwh, now=now, plan_departure=plan_departure,
                                         deadline=deadline, pref_kw=pref_kw, forecast=avail is not None)
        except Exception as err:  # noqa: BLE001 - a deadline only moves the grid later; without it the plan as always
            _LOGGER.debug("Plugwhen: deadline of %s not computed: %s", v.name, err)
            return first
        return {**plan, "deadline": {"kind": kind, "departure": deadline.isoformat(),
                                     "grid_from": gf.isoformat() if gf else None, "reason": why}}

    def _weekly_bonus(self, v: Vehicle, now: datetime, avail: dict[datetime, float] | None, max_kw: float) -> bool:
        """The sun bonus of the weekly full charge (G 3 step 4, sonnenfrist.bonus): on a ticked day before its deadline, with real
        sun now, the car at home and plugged in, a learned plug-in habit and enough usable sun left today. Used only by the mixed
        mode (it keeps the sun mode); it is only sun and never enters the need or the energy for next trip."""
        try:
            if not v.weekly_full or v.weekly_day is None or v.weekly_deadline is None or not avail or v.plugged is not True:
                return False
            share = self._plug_share(v, now)
            q = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
            end = min(datetime.combine(now.date() + timedelta(days=1), time(0, 0), tzinfo=now.tzinfo), v.weekly_deadline)
            usable = voraus.sun_between_kwh(now, end, avail, max_kw, share) * voraus.SUN_TRUST
            return sf.bonus(now=now, deadline=v.weekly_deadline, days=v.weekly_days, sun_kw_now=avail.get(q), usable_kwh=usable,
                            habit=share is not None, soc=v.soc, target=v.weekly_target)
        except Exception as err:  # noqa: BLE001 - the bonus is only extra sun; without it the plan as always
            _LOGGER.debug("Plugwhen: sun bonus of %s not computed: %s", v.name, err)
            return False

    def _look_ahead(self, v: Vehicle, now: datetime, avail: dict[datetime, float] | None, max_kw: float) -> None:
        """Charging for several days at once (voraus.py): below the need of the next trip a charge starts and fills to the
        trips of the next days, at most the everyday limit; what the forecast sun brings at home in between is left to the sun.
        The fill survives a restart (kept with what Plugwhen set on the wallbox)."""
        if getattr(self, "_ahead_off", False) or v.soc is None or v.need is None or v.departure is None:
            return
        capacity = float(v.cfg.get(V_CAPACITY) or 60.0)
        mine = self._direct.setdefault(v.sub_id, {})
        # a fill ends at the latest when the departure it was started for is past: without a plug sensor "unplugged" is
        # never seen, and a car with its own charge limit below the target never gets there - the fill must not go on
        # day after day (it would top up every night again)
        started_for = dt_util.parse_datetime(str(mine.get("ahead_for") or ""))
        if mine.get("ahead_filling") and started_for is not None and now >= started_for:
            for key in ("ahead_filling", "ahead_target", "ahead_for"):
                mine.pop(key, None)
        filling = bool(mine.get("ahead_filling"))
        held = mine.get("ahead_target") if filling else None
        eff = self.efficiency_of(v)
        try:
            a = voraus.look_ahead(
                now, self._trips(v, now, capacity), v.departure, v.soc, v.need.target_soc,
                days=int(v.cfg.get(V_DAYS_AHEAD, voraus.DEFAULT_DAYS) or 1), cap_soc=float(v.cfg.get(V_DAILY_CAP, voraus.DEFAULT_CAP)),
                capacity_kwh=capacity, consumption=v.consumption, efficiency=eff, filling=filling, plugged=v.plugged,
                sun_kw=avail, max_kw=max_kw, held_soc=float(held) if isinstance(held, (int, float)) else None,
                plug_share=self._plug_share(v, now), pref_kw=self._ahead_pref(v, max_kw))
        except Exception as err:  # noqa: BLE001 - the look-ahead must never disturb the plan for the next trip
            _LOGGER.debug("Plugwhen: charging ahead of %s failed: %s", v.name, err)
            return
        v.ahead = a.as_dict()
        if a.filling != filling or (a.filling and mine.get("ahead_target") != a.target_soc):
            if a.filling:
                mine["ahead_filling"], mine["ahead_target"] = True, a.target_soc
                mine.setdefault("ahead_for", v.departure.isoformat())
            else:
                for key in ("ahead_filling", "ahead_target", "ahead_for"):
                    mine.pop(key, None)
            self._evcc_store.async_delay_save(self._evcc_data, 30)
        if a.target_soc > v.need.target_soc + 0.05:
            charge = max(0.0, (a.target_soc - v.soc) / 100.0 * capacity) / max(0.1, eff)
            v.need = replace(v.need, target_soc=a.target_soc, charge_kwh=round(charge, 1), source="ahead")

    def _ahead_pref(self, v: Vehicle, max_kw: float) -> float:
        """The preferred power the comfort part's latest grid start is counted with (as the plan spreads, `_pref_kw`); the car's own
        preferred power when that cannot be read."""
        try:
            return float(self._pref_kw(v, max_kw))
        except Exception:  # noqa: BLE001 - only moves the comfort grid's start
            return float(v.cfg.get(V_CHARGE_PREF, DEFAULT_CHARGE_PREF))

    def _comfort_sun_first(self, v: Vehicle, plan_for, now: datetime, plan_departure: datetime | None) -> dict[str, Any] | None:
        """0.11.0 (field case 11./12.12.2026): only must has the deadline of the next departure; the comfort part of a charge for
        several days is planned sun first - its grid not before `ahead.grid_from` (late before the trip that needs it, `deadline`),
        none at all when no trip needs it (voraus.sun_first). The need becomes must plus what the plan brings for comfort; the
        wallbox (next trip) and evcc get must plus only the comfort grid that is allowed (`trip_kwh`, `grid_soc`), the sun comes
        through the sun mode. None: the plan as before (no comfort part, or its grid is due)."""
        a, wish, must = v.ahead or {}, v.need, v.need_must
        if plan_departure is None or must is None or v.soc is None:
            return None
        gf = dt_util.parse_datetime(str(a.get("grid_from") or "")) if a.get("deadline") else None
        if a.get("deadline") and gf is None:   # a trip needs it but its start is not known: as before
            return None
        plan, kwh, why = voraus.sun_first(plan_for, must.charge_kwh, wish.charge_kwh, now, plan_departure, gf)
        if plan is None:
            if why == "grid_now":
                v.ahead = {**a, "sun_first": why}
            return None
        capacity = float(v.cfg.get(V_CAPACITY) or 60.0)
        if kwh > must.charge_kwh + 0.05:
            reach = v.soc + kwh * max(0.1, self.efficiency_of(v)) / capacity * 100.0
            v.need = replace(wish, charge_kwh=round(kwh, 1), target_soc=round(max(must.target_soc, min(wish.target_soc, reach)), 1))
        else:
            v.need = must
        late = why == "late_grid"
        v.ahead = {**a, "sun_first": why, "target_soc": v.need.target_soc, "wish_soc": wish.target_soc, "wish_kwh": wish.charge_kwh,
                   "trip_kwh": v.need.charge_kwh if late else must.charge_kwh,
                   "grid_soc": v.need.target_soc if late else must.target_soc}
        return plan

    def _evening_before(self, v: Vehicle, now: datetime) -> None:
        """Tomorrow's later trip (after the car came back) is charged now, in the standing time before the first trip (vorabend.py).
        Raises the need (source "evening_before"); the promise, the warning and the everyday limit are not touched."""
        v.pre_evening = None
        if v.soc is None or v.need is None or v.departure is None:
            return
        capacity = float(v.cfg.get(V_CAPACITY) or 60.0)
        have = max(0.0, v.need.charge_kwh or 0.0)
        e = vorabend.evening_before(now, v.horizon, v.soc, capacity, self.efficiency_of(v), v.plugged, have)
        total = None
        if e is None:   # the plan's need already counts for the earlier departure: not added, only the deadline moves
            e = vorabend.earlier_departure(now, v.horizon, v.departure, v.soc, capacity, self.efficiency_of(v), v.plugged)
            total = max(have, e.kwh) if e else None
        if e is None:
            return
        v.pre_evening = e.as_dict()
        total = have + e.kwh if total is None else total
        target = min(100.0, v.soc + total * max(0.1, self.efficiency_of(v)) / capacity * 100.0)
        if target > v.need.target_soc + 0.05:
            v.need = replace(v.need, target_soc=round(target, 1), charge_kwh=round(total, 1), source="evening_before")

    @staticmethod
    def _weekly_applies(v: Vehicle, now: datetime, departure: datetime | None) -> bool:
        """Does the full charge count for a plan to this departure? 0.11.0: only for its deadline (the first departure after the
        last ticked day, sonnenfrist.full_deadline; a kept one while it is held), within a few hours - earlier departures, also
        on the weekend, keep their normal target."""
        if vl.held(now, v.weekly_hold):
            return sf.applies(departure, v.weekly_hold)
        return v.weekly_day is not None and sf.applies(departure, v.weekly_deadline)

    def _weekly_full(self, v: Vehicle, now: datetime, avail: dict[datetime, float] | None) -> None:
        """Once a week full: the week is open while a ticked day is left (vollladen.choose_day; the chosen day is only shown). 0.11.0
        (G): the full target is due by the deadline - the first departure after the LAST ticked day (Sa and So: Monday), without one
        the evening of that day - and counts only for the plan to it; earlier trips first. The week is done when the car got
        there on a ticked day (or for the deadline, booked for its days). The grid fills in what the sun does not deliver."""
        v.weekly_deadline = v.weekly_last_day = None
        if (not v.weekly_full or not vl.held(now, v.weekly_hold)
                or (v.weekly_hold_day is not None and isinstance(v.weekly_days, (set, frozenset))
                    and v.weekly_hold_day.weekday() not in v.weekly_days)):   # the day was unticked
            v.weekly_hold = v.weekly_hold_day = None
        if v.weekly_hold is not None:   # promised for a departure: kept past midnight and into the next week
            v.weekly_day = v.weekly_last_day = v.weekly_hold_day
            v.weekly_deadline = v.weekly_hold
            v.weekly_active = sf.applies(v.departure, v.weekly_hold)
            if not v.weekly_active and v.departure is not None and v.departure > v.weekly_hold:
                # the departure is further away than the kept one (a calendar trip deleted, a plan moved to the next day): the hold
                # only lengthens a full charge, it never prevents one - choose again as if nothing was kept (field test 16.11.2026).
                # An earlier departure (a trip before the deadline) keeps the hold: the trip first, then the full charge.
                v.weekly_hold = v.weekly_hold_day = None
        if v.weekly_hold is None:
            v.weekly_day = (vl.choose_day(now.date(), v.weekly_days, avail, v.weekly_done, v.weekly_done_day)
                            if v.weekly_full else None)
            fd = sf.full_deadline(now, v.weekly_days, self._known_departures(v, now)) if v.weekly_day is not None else None
            v.weekly_deadline, v.weekly_last_day = fd if fd else (None, None)
            v.weekly_active = (sf.applies(v.departure, v.weekly_deadline) if v.departure is not None
                               else v.weekly_deadline is not None and now < v.weekly_deadline
                               and sf.full_open(now, v.weekly_days))   # review fund 10: from the evening before the first day
            if v.weekly_active and v.departure is not None:
                v.weekly_hold, v.weekly_hold_day = v.weekly_deadline, v.weekly_last_day
        if v.need is None or v.weekly_day is None:
            return
        today_ticked = isinstance(v.weekly_days, (set, frozenset)) and now.weekday() in v.weekly_days
        if vl.reached(v.soc, v.weekly_target) and (v.weekly_active or today_ticked):
            # full on a ticked day (also before the deadline, e.g. with the sun) or for the deadline (also on Monday morning:
            # booked for the last ticked day, the week the full charge was for)
            day = now.date() if today_ticked else (v.weekly_last_day or v.weekly_day)
            v.weekly_done, v.weekly_done_day = vl.week_key(day), day   # done counts only while this day stays ticked
            v.weekly_day, v.weekly_active = None, False
            v.weekly_hold = v.weekly_hold_day = None
            v.weekly_deadline = v.weekly_last_day = None
            return
        if not v.weekly_active:
            return
        if v.weekly_target > v.need.target_soc:
            capacity = float(v.cfg.get(V_CAPACITY) or 60.0)
            charge = max(0.0, (v.weekly_target - (v.soc or 0.0)) / 100.0 * capacity) / max(0.1, self.efficiency_of(v))
            full_kwh = v.weekly_target / 100.0 * capacity
            v.need = replace(v.need, target_soc=round(v.weekly_target, 1), charge_kwh=round(charge, 1), reachable=True,
                             km=round(full_kwh / max(0.05, v.consumption), 1), kwh=round(full_kwh, 1),   # the range of the full target, not the reserve
                             source="weekly_full")

    # ---------- the look-ahead ----------

    def _trips(self, v: Vehicle, now: datetime, capacity: float) -> list[Trip]:
        """The coming departures (learned, the early hour; an entity departure wins for its day) with the expected and the planned range."""
        def trip_for(departure: datetime, weekday: int) -> Trip:
            p = v.model.plan(weekday)
            need = compute_need(p, v.reserve_km, None, capacity, v.consumption, learn_km=v.learn_km, long_days=v.long_days, mode=self._need_mode(v))
            km = need.km
            high = p.km_high if v.learn_km and v.long_days and p.samples >= MIN_SAMPLES and p.km_high is not None else None
            return Trip(departure, float(p.km_typical or 0.0), km, high)

        out: list[Trip] = []
        for d in range(HORIZON_DAYS + 1):
            day = (now + timedelta(days=d)).date()
            p = v.model.plan(day.weekday())
            target = p.departure_early if p.departure_early is not None else p.departure_hour
            if target is None or p.samples < MIN_SAMPLES or (p.drive_share or 0.0) < MIN_DRIVE_SHARE:
                continue
            dep = at_hour(day, target, now.tzinfo)
            if dep > now:
                out.append(trip_for(dep, day.weekday()))
        if v.departure is not None and v.departure_source == "entity":
            out = [t for t in out if t.departure.date() != v.departure.date()]
            out.append(trip_for(v.departure, v.departure.weekday()))
        cal: list[Trip] = []
        for t in v.trips:
            d = dt_util.parse_datetime(t["departure"])
            if d is None or d <= now:
                continue
            after = self._need_mode(v) == MODE_PLUS   # reserve left after the trip: its kilometres plus the reserve
            if t.get("km"):
                target = max(float(t["km"]) + v.reserve_km, float(t["range_km"])) if after else float(t["range_km"])
                cal.append(Trip(d, float(t["km"]), target, float(t["km"])))
            else:
                cal.append(trip_for(d, d.weekday()))
        # a calendar trip replaces the learned departure only when it is the same trip (within two hours); calendar trips never replace each other
        trips = with_calendar(out, cal)[:HORIZON_TRIPS]
        if v.weekly_full:
            # once a week full: the range of the full target for the FIRST departure it counts for, not for every one after it.
            # The car is charged full once and then drives; a second trip the same day does not need the battery full again
            # (18.11.2026: full by Thu 07:00 kept for the calendar trip at 20:00 as well -> "charging needed tomorrow, 11 kWh")
            # 0.11.0: only the deadline's departure (after the last ticked day), not the first one on the chosen day
            full_km = v.weekly_target / 100.0 * capacity / max(0.05, v.consumption)
            held = vl.held(now, v.weekly_hold)
            i = sf.full_trip_index([t.departure for t in trips], v.weekly_hold if held else
                                   (v.weekly_deadline if v.weekly_day is not None else None))
            if i is not None:
                trips[i] = replace(trips[i], km_target=max(trips[i].km_target, full_km))
        return trips

    def default_efficiency(self, v: Vehicle) -> float:
        """The start value at the power the car usually charges with (the preferred power, within min..max): about 89 % at 4 kW,
        76 % at 1.4 kW, 93 % at 11 kW."""
        lo = float(v.cfg.get(V_CHARGE_MIN, DEFAULT_CHARGE_MIN))
        hi = float(v.cfg.get(V_CHARGE_MAX, DEFAULT_CHARGE_MAX))
        return charge_efficiency(max(lo, min(hi, float(v.cfg.get(V_CHARGE_PREF, DEFAULT_CHARGE_PREF)))))

    def _efficiency_used(self, v: Vehicle) -> tuple[float, str]:
        kind = v.efficiency_kind or ("learned" if v.efficiency else None)
        return effective_efficiency(v.efficiency, kind, self.default_efficiency(v), v.consumption_source)

    def efficiency_of(self, v: Vehicle) -> float:
        """What the plan divides the battery energy by to get the wallbox energy: the charging efficiency learned from the own
        history, else (0.10.3) the learned effective-capacity factor (above 1; only with a consumption of the own trips, never
        below 60 % of the rated energy per point), else the start value (`default_efficiency`)."""
        return self._efficiency_used(v)[0]

    def efficiency_kind_of(self, v: Vehicle) -> str:
        """"learned", "learned_capacity" or "default": what `efficiency_of` uses now."""
        return self._efficiency_used(v)[1]

    def efficiency_info(self, v: Vehicle, lang: str | None) -> dict[str, Any]:
        """The attributes of the need sensor (calibrate.efficiency_view): efficiency, kind, energy per point, the note."""
        used, kind = self._efficiency_used(v)
        return efficiency_view(used, kind, self.default_efficiency(v), float(v.cfg.get(V_CAPACITY) or 60.0), lang,
                               learned=v.efficiency, learned_kind=v.efficiency_kind)

    def _learn_efficiency(self, v: Vehicle, records: list, sessions: list, today: date) -> None:
        """After reading the history: the charging efficiency as before (at once), else the effective-capacity factor, which
        rises at most a few percent per hour from the last value (kept in the calibration store, a restart does not start
        again from the default) and falls at once."""
        raw, kind = learn_efficiency(records, sessions, today)
        store = self._calib.get("eff")
        if not isinstance(store, dict):
            store = self._calib["eff"] = {}
        prev = store.get(v.sub_id) if isinstance(store.get(v.sub_id), dict) else {}
        if raw is None and not sessions and not any(getattr(r, "home_kwh", None) for r in records or []):
            return   # no wallbox energy in the history at all (counter missing for a while): keep what was learned
        if kind == "learned_capacity":
            before = prev.get("v") if prev.get("k") == kind else None
            v.efficiency = smooth_efficiency(float(before) if isinstance(before, (int, float)) else None, raw, self.default_efficiency(v))
        else:
            v.efficiency = raw
        v.efficiency_kind = kind if v.efficiency is not None else None
        new = {"v": v.efficiency, "k": kind} if kind == "learned_capacity" and v.efficiency is not None else None
        if (new or None) != (prev or None):
            if new is None:
                store.pop(v.sub_id, None)
            else:
                store[v.sub_id] = new
            self._save_calib()

    def _horizon(self, v: Vehicle, now: datetime, avail: dict[datetime, float] | None, max_kw: float) -> dict[str, Any] | None:
        """Where the energy for the next departures comes from and whether charging with the sun in advance saves grid energy. Works without
        a solar plant (then nothing is pre-charged). It recommends only."""
        if v.soc is None:
            return None
        capacity = float(v.cfg.get(V_CAPACITY) or 60.0)
        try:
            return horizon_plan(
                now, v.soc / 100.0 * capacity, capacity, v.consumption, self._trips(v, now, capacity), avail, max_kw,
                efficiency=self.efficiency_of(v), pref_kw=float(v.cfg.get(V_CHARGE_PREF, DEFAULT_CHARGE_PREF)),
                # the same rule as the real plan (_look_ahead): several days at once, up to the everyday limit
                days=None if getattr(self, "_ahead_off", False) else int(v.cfg.get(V_DAYS_AHEAD, voraus.DEFAULT_DAYS) or 1),
                cap_soc=float(v.cfg.get(V_DAILY_CAP, voraus.DEFAULT_CAP)), plug_share=self._plug_share(v, now),
                sun_first=avail is not None and self._sun_exec(v))   # 0.11.0: the comfort part sun first, as the real plan
        except Exception as err:  # noqa: BLE001 - a look-ahead that fails must never disturb the plan
            _LOGGER.debug("Plugwhen: look-ahead of %s failed: %s", v.name, err)
            return None

    def _sun_exec(self, v: Vehicle) -> bool:
        """Can the wallbox carry out the plan's sun quarter hours (KONZEPT_ALLE_WALLBOXEN L2)? Not in the mode direct at a wallbox
        with start and stop only: Plugwhen presses start in grid quarter hours only, and it has no sun mode Plugwhen knows. In
        the modes learn and off (and evcc) the planning stays as it is; a wallbox that cannot be read counts as before."""
        if v.mode != "direct":
            return True
        try:
            caps = self.wallbox_control(v)
        except Exception:  # noqa: BLE001 - only decides whether the sun is planned
            return True
        if not caps.get("variant"):
            return True   # nothing Plugwhen switches: the plan stays advice, as before
        return bool(caps.get("sun_exec", caps.get("variant") != "buttons"))

    def _sun_plan(self, v: Vehicle, now: datetime, avail: dict[datetime, float] | None, max_kw: float) -> dict[str, Any] | None:
        """The sun charging plan of the next 3 to 7 days (sonnenplan.py): from the forecast, the trips, the learned plug-in times
        and the look-ahead. Only shown; None when it fails (a display must never disturb the plan)."""
        try:
            capacity = float(v.cfg.get(V_CAPACITY) or 60.0)
            return sonnenplan.sun_plan(now, avail, max_kw, self._trips(v, now, capacity), self._plug_share(v, now), v.horizon,
                                       int(v.cfg.get(V_DAYS_AHEAD, voraus.DEFAULT_DAYS) or 1), sun_exec=self._sun_exec(v),
                                       decides="evcc" if v.mode == "evcc" else None)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Plugwhen: sun plan of %s failed: %s", v.name, err)
            return None

    # ---------- the warning ----------

    async def _maybe_send(self, v: Vehicle, now: datetime) -> None:
        await self._send_ready(v, now)
        await self._send_ahead(v, now)
        await self._send_trip_routes(v, now)
        await self._send_switch_ready(v, now)

    async def _send_trip_routes(self, v: Vehicle, now: datetime) -> None:
        """Once per calendar event, the evening before: no route was found for it, so the learned usual day counts. Not when the usual
        day is a real trip anyway (learned, driven often, with kilometres): there the usual is sensible and the dashboard says it."""
        services = [x.strip() for x in str(v.cfg.get(V_NOTIFY) or "").split(",") if "." in x]
        if not services or not v.notice_enabled or not v.trips:
            return

        def real_trip(weekday: int) -> bool:
            p = v.model.plan(weekday)
            return p.samples >= MIN_SAMPLES and (p.drive_share or 0.0) >= MIN_DRIVE_SHARE and float(p.km_typical or 0.0) > 0

        sent = self._sent.setdefault(v.sub_id, [])
        for t in check_trip_routes(v.trips, now, float(v.cfg.get(V_NOTIFY_HOUR, DEFAULT_NOTIFY_HOUR)), real_trip):
            key = trip_route_key(t)
            if key in sent:
                continue
            title, message = trip_route_text(self.hass.config.language, t, v.name)
            if await self._deliver(v, services, title, message, key):
                _LOGGER.info("Plugwhen: event without a route told for %s (%s)", v.name, t.get("km_missing"))

    def switch_ready(self, v: Vehicle, now: datetime) -> dict[str, Any]:
        """Checklist: may Plugwhen switch the wallbox itself (mode 'direct', later)? Learned trips, days with a comparison in learn
        mode, agreement, and with a solar plant the checked solar forecast. A wallbox with its own next-trip mode (trip, 0.10.2):
        departures measured and target reached at departure (the local day log) instead of the comparison and the agreement."""
        weekdays = []
        for wd in range(7):
            p = v.model.plan(wd)
            weekdays.append({"weekday": wd, "samples": p.samples, "used": (p.drive_share or 0.0) >= MIN_DRIVE_SHARE})
        summ = v.shadow.summary(now, days=30)
        solar_days = len(self._solar_acc.days) if (self.entry.options.get(O_SOLAR, True) and self._solar) else None
        departures = None
        if self.wallbox_control(v).get("variant") == "trip":
            # the wallbox decides itself when it charges: what counts is whether the car left as full as planned (0.10.2)
            proto = getattr(self, "protokoll", None)
            departures = departure_target(proto.car(v.sub_id)[1].rows if proto is not None else {}, now)
        return switch_readiness(weekdays, int(summ.get("days") or 0), summ.get("agree_pct"), solar_days, now, departures)

    async def _send_switch_ready(self, v: Vehicle, now: datetime) -> None:
        """Once per car: tell that the learn mode is through (the notify services of the car; nothing without them)."""
        key = "switch_ready"
        services = [x.strip() for x in str(v.cfg.get(V_NOTIFY) or "").split(",") if "." in x]
        if not services or key in self._sent.get(v.sub_id, []) or not self.switch_ready(v, now)["ready"]:
            return
        if v.mode == "direct":   # already switched: nothing to tell, but noted as told (it must not come later after all)
            remember_sent(self._sent.setdefault(v.sub_id, []), key, SENT_KEEP)
            self._store.async_delay_save(self._store_data, 10)
            return
        de = (self.hass.config.language or "").lower().startswith("de")
        title = f"Plugwhen · {v.name}"
        if self.wallbox_control(v).get("variant") == "trip":   # 0.10.2: measured at the departures, not at the wallbox's decisions
            msg = ("Der Lernmodus ist durch: Das Auto war zur Abfahrt oft genug so voll wie geplant. Ohne evcc kann jetzt die Betriebsart „Direkt“ gewählt werden."
                   if de else "The learn mode is through: the car was as full as planned often enough at departure. Without evcc the mode “direct” can be chosen now.")
        else:
            msg = ("Der Lernmodus ist durch: Plugwhen hat oft genug gleich entschieden wie die Wirklichkeit. Ohne evcc kann jetzt die Betriebsart „Direkt“ gewählt werden."
                   if de else "The learn mode is through: Plugwhen decided like reality often enough. Without evcc the mode “direct” can be chosen now.")
        await self._deliver(v, services, title, msg, key)

    async def _deliver(self, v: Vehicle, services: list[str], title: str, message: str, key: str,
                       sent: list[str] | None = None, keep: int = SENT_KEEP) -> bool:
        sent = self._sent.setdefault(v.sub_id, []) if sent is None else sent
        delivered = 0
        for service in services:
            domain, name = service.split(".", 1)
            try:
                await self.hass.services.async_call(domain, name, {"title": title, "message": message}, blocking=False)
                delivered += 1
            except Exception as err:  # noqa: BLE001 - a wrong service name must not stop the planner or the other phones
                _LOGGER.warning("Plugwhen: the warning for %s could not be sent through %s: %s", v.name, service, err)
        if not delivered:
            return False
        remember_sent(sent, key, keep)
        self._remember_message(v, message, message_kind(key))
        self._store.async_delay_save(self._store_data, 10)
        return True

    def _store_data(self) -> dict[str, Any]:
        return {"sent": self._sent, "messages": self._messages, "done": self._done_sent, "pause": self.pause.to_dict(),
                "preclim": {k: r for k, r in getattr(self, "_preclim", {}).items() if k in self.vehicles},   # review K3
                "preclim_log": {k: r for k, r in self._preclim_said().items() if k in self.vehicles},
                "boost": {v.sub_id: v.boost.isoformat() for v in self.vehicles.values() if v.boost is not None}}

    def _remember_message(self, v: Vehicle, message: str, kind: str = "info") -> None:
        """Keep the message for the dashboard ('Latest messages'), newest first, with its kind `k` (ahead, remind, safety, done, pause,
        learn, info) for the timeline; entries stored before have no `k` and count as info."""
        kept = self._messages.setdefault(v.sub_id, [])
        kept.insert(0, {"t": dt_util.now().isoformat(timespec="minutes"), "text": message, "k": kind})
        del kept[MESSAGES_KEEP:]
        coro = self._logbook_write(v, message)
        try:   # and into the Home Assistant logbook ("Protokoll"): every message there too (field find 01.12.2026)
            self.entry.async_create_background_task(self.hass, coro, f"{DOMAIN} logbook")
        except Exception:  # noqa: BLE001 - never a reason to lose a message (no entry yet, a fake in a test)
            coro.close()

    async def _logbook_write(self, v: Vehicle, message: str) -> None:
        try:
            await self.hass.services.async_call("logbook", "log", {"name": f"Plugwhen · {v.name}", "message": message,
                                                                    "domain": DOMAIN}, blocking=False)
        except Exception as err:  # noqa: BLE001 - no logbook (not loaded) must not stop anything
            _LOGGER.debug("Plugwhen: the logbook entry could not be written: %s", err)

    # ---------- pre-climatising before the departure (0.11.0, experimental, vorklima.py) ----------

    def _preclim_temp(self, now: datetime) -> float | None:
        """Outdoor temperature now: the outdoor sensor (Plugwhen's or the guard's), else the weather forecast of this hour."""
        eid = self._outdoor_entity()
        temp = _to_celsius(self._float(eid), self._unit(eid)) if eid else None
        if temp is None:
            temp = (getattr(self, "_wx", None) or {}).get(now.replace(minute=0, second=0, microsecond=0))
        return temp

    def _preclim_said(self) -> dict[str, dict]:
        log = getattr(self, "_preclim_log", None)
        if log is None:
            log = self._preclim_log = {}
        return log

    def set_preclim(self, v: Vehicle, on: bool) -> None:
        """The switch "Pre-climatise (experimental)": one entry in the latest messages and the logbook when it really changes;
        switched on again, the next run tells the plan again."""
        if v.preclim_on == on:
            return
        v.preclim_on = on
        self._preclim_said().pop(v.sub_id, None)
        self._store.async_delay_save(self._store_data, 1)
        self._remember_message(v, vk.switch_text(on, self._lang().startswith("de")))

    async def _preclim_step(self, v: Vehicle, now: datetime) -> None:
        """Never a reason for the run to stop: a fault is logged and the rest goes on."""
        try:
            await self._preclim_run(v, now)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Plugwhen: pre-climatising of %s skipped: %s", v.name, err)

    async def _preclim_call(self, call: tuple, de: bool) -> str | None:
        """Call the car's action; None = done, else the error text. A car's cloud that does not answer within
        vk.CALL_TIMEOUT_S counts as a failure and does not hold up the run of the other cars (review M1)."""
        try:
            async with asyncio.timeout(vk.CALL_TIMEOUT_S):
                await self.hass.services.async_call(*call, blocking=True)
        except TimeoutError:
            return "Zeitüberschreitung" if de else "timeout"
        except Exception as err:  # noqa: BLE001 - the car's cloud may refuse; told once, no retry
            return err_text(err)
        return None

    def _preclim_pause(self, v: Vehicle, now: datetime | None = None) -> None:
        """During a pause nothing starts: the status says so (review K4)."""
        dep = self._preclim_departure(v, now)
        v.preclim = {"state": "off", "reason": "paused", "start_at": None,
                     "departure": dep.isoformat() if dep else None, "temp_c": None}

    def _preclim_departure(self, v: Vehicle, now: datetime | None = None) -> datetime | None:
        """The departure pre-climatising aims at (0.11.0). A learned one: the next weekday's pre-climatising time after `now`
        (learning.preclim_departure: the typical departure, the median of the last five, user 15.12.2026; only minute
        values from a plug pull once there are three), not the early departure the charging plan aims
        at - and not on the day of that one (review B1: once the early departure is over it is "tomorrow", while today's
        pre-climatising time is still to come; vorklima.learned_departure). One from the entity or the calendar stays as it
        is (known limitation: an entity holding the wallbox departure time Plugwhen writes itself is read back, not blocked),
        except a learned one on an earlier day (_preclim_target)."""
        return self._preclim_target(v, now)[0]

    def _preclim_target(self, v: Vehicle, now: datetime | None = None) -> tuple[datetime | None, str | None]:
        """(departure, source) pre-climatising aims at. Field 16.12.2026: a calendar/entity departure tomorrow hid today's
        learned pre-climatising time (still to come), nothing started today. A learned time on an EARLIER calendar day than the
        calendar/entity departure, after `now`, counts first (only with learned departures allowed), with the source "learned"
        for decide, moved and the texts; on the same day the calendar/entity wins as before."""
        dep, src = v.departure, v.departure_source
        if dep is None or v.model is None:
            return dep, src
        if src != "learned" and not (src in ("entity", "calendar") and v.cfg.get(V_PRECLIM_LEARNED)):
            return dep, src
        now = now or dt_util.now()
        own = vk.learned_departure(now, v.model.plan, at_hour, days=LOOKAHEAD_DAYS, min_samples=MIN_SAMPLES,
                                   min_share=MIN_DRIVE_SHARE)
        if own is None:
            return dep, src
        if src == "learned":
            return own, src
        day = dep.astimezone(own.tzinfo).date() if dep.tzinfo is not None and own.tzinfo is not None else dep.date()
        if own > now and own.date() < day:
            return own, "learned"
        return dep, src

    @staticmethod
    def _pulls_on(v: Vehicle, dep: datetime | None) -> list[datetime]:
        """B2 (review 15.12.2026): the plug pulls noted on the local day of `dep` (Pulls keeps them as hours per day, to the
        minute), as times in the departure's time zone. Nothing known: an empty list (behaviour as before)."""
        if dep is None:
            return []
        try:
            hours = (getattr(v, "pulls", None) and v.pulls.days.get(dep.date().isoformat())) or []
            return [dep.replace(hour=int(h), minute=int(round((h - int(h)) * 60)) % 60, second=0, microsecond=0)
                    for h in hours if isinstance(h, (int, float)) and 0 <= h < 24]
        except (TypeError, ValueError, AttributeError):
            return []

    async def _preclim_run(self, v: Vehicle, now: datetime) -> None:
        cfg = v.cfg
        dep, src = self._preclim_target(v, now)   # field 16.12.2026: src "learned" when today's learned time comes first
        eid = str(cfg.get(V_PRECLIM_ENTITY) or "").strip()
        st = self.hass.states.get(eid) if eid else None
        act = vk.action(eid, cfg.get(V_PRECLIM_SERVICE), attrs=dict(st.attributes) if st is not None else None)
        if not eid:
            action_state = "missing"
        elif act is None:
            action_state = "unsupported"
        else:   # a button's state is "unknown" until it was pressed once: only a missing or unavailable entity counts
            action_state = "unavailable" if st is None or st.state == STATE_UNAVAILABLE else "ok"
        mode = vk.effective_mode(v.preclim_mode, cfg.get(V_PRECLIM_MODE))
        seen = self._presence(v)
        # review M3: with a location set, an unknown one (tracker unavailable/unknown) is not "home"
        home = False if seen is None and str(cfg.get(V_PRESENCE) or "").strip() else seen
        loc = self.location(v, now)
        store = self._preclim
        rec = store.get(v.sub_id)
        de = self._lang().startswith("de")
        if rec and rec.get("state") in ("started", "failed") and not rec.get("left") and (v.plugged is False or seen is False):
            rec["left"] = True   # review W1/K1: it left after the start: no stop any more, a later departure is a new one
            self._store.async_delay_save(self._store_data, 1)
            if rec.get("state") == "started" and not rec.get("stopped"):
                self._remember_message(v, vk.ended_text(de))
        running = bool(rec and rec.get("state") == "started" and not rec.get("stopped"))
        soon = (dep is not None and src in ("entity", "calendar") and dep - now < vk.SOON_BEFORE_LEARNING)
        if not v.learned_once and not running and not soon:
            # field 14.12.2026: right after a start, before the first learning, the departure is not known yet (the learning
            # can replace a calendar trip days ahead): nothing is told, planned, moved or started; the next run after the
            # learning decides. A calendar or entity departure due soon still runs (never miss the start).
            v.preclim = {"state": "off", "reason": None, "start_at": None, "departure": None, "temp_c": None}
            return
        if rec and rec.get("state") == "started" and not rec.get("stopped"):
            if vk.moved(dep, src, rec):   # review W2: counted, a stop only after MOVED_RUNS runs
                rec["moved"] = int(rec.get("moved") or 0) + 1
            else:
                rec.pop("moved", None)
        stop_st = self.hass.states.get(str(cfg.get(V_PRECLIM_STOP_ENTITY) or "").strip() or "-")
        stop = vk.action(cfg.get(V_PRECLIM_STOP_ENTITY), cfg.get(V_PRECLIM_STOP_SERVICE), stop=True,
                         attrs=dict(stop_st.attributes) if stop_st is not None else None)
        enabled = v.preclim_on and mode != "off"
        if vk.should_stop(now, done=rec, enabled=enabled, departure=dep,
                          source=src, plugged=v.plugged, home=home, has_stop=stop is not None):
            rec["stopped"] = True
            self._store.async_delay_save(self._store_data, 1)
            error = await self._preclim_call(stop, de)
            if error is None:
                self._remember_message(v, vk.stopped_text(vk.stop_reason(now, rec, enabled), de))
            else:
                self._remember_message(v, (f"Vorklimatisieren konnte nicht gestoppt werden: {error}" if de
                                           else f"Pre-climatising could not be stopped: {error}"), "warn")
        out = vk.decide(now, enabled=v.preclim_on, mode=mode, threshold_c=v.preclim_threshold,
                        temp_c=self._preclim_temp(now) if mode == "cold" else None, departure=dep,
                        source=src, learned_ok=bool(cfg.get(V_PRECLIM_LEARNED)),
                        lead_min=cfg.get(V_PRECLIM_LEAD, vk.DEFAULT_LEAD_MIN), home=home, plugged=v.plugged,
                        driving=loc.get("state") == "driving", action_state=action_state, done=rec,
                        shared_plug=seen is None and self._shares_plug(v),   # review 14.12.2026, K3
                        pulled=self._pulls_on(v, dep))   # review 15.12.2026 B2: left already today, no warning
        # review M2: a missing action is tried again in every run until the departure; one message once it is missing
        # vk.UNAVAILABLE_TELL long, at most one phone message per departure
        waiting = rec if rec and rec.get("state") == "waiting" and vk.same_departure(dep, rec.get("dep")) else None
        said = self._preclim_said()
        text, told_now = vk.log_step(out, said.get(v.sub_id), now, de, v.preclim_threshold, src)
        if text and vk.still_running(rec, now, dep):
            text = None   # field 15.12.2026: the next departure's plan only after the running one is over (stop/end first)
        if text:   # planned / skipped with the reason: once per departure (a skip with a cause as a warning, no phone)
            said[v.sub_id] = told_now
            self._store.async_delay_save(self._store_data, 1)
            self._remember_message(v, text, vk.log_kind(out))
        if out["state"] == "skipped" and out["reason"] == "unavailable":
            if waiting is None:
                waiting = {"dep": dep.isoformat(), "state": "waiting", "since": now.isoformat()}
                store[v.sub_id] = waiting
                self._store.async_delay_save(self._store_data, 1)
            since = vk._when(waiting.get("since")) or now
            if not waiting.get("told") and now - since >= vk.UNAVAILABLE_TELL:
                waiting["told"] = True
                self._store.async_delay_save(self._store_data, 1)
                await self._preclim_tell(v, (
                    "Die Aktion zum Vorklimatisieren ist nicht verfügbar. Plugwhen versucht es bis zur Abfahrt weiter." if de
                    else "The pre-climatising action is not available. Plugwhen keeps trying until the departure."),
                    waiting["dep"], phone=True)
        elif out["state"] == "start":
            told = bool(waiting and waiting.get("told"))
            rec = {"dep": dep.isoformat(), "state": "started", "at": now.isoformat(), "src": src}
            if told:
                rec["told"] = True
            store[v.sub_id] = rec   # kept before the call: a restart meanwhile never starts twice
            self._store.async_delay_save(self._store_data, 1)
            error = await self._preclim_call(act, de)
            if error is not None:
                rec["state"], rec["error"] = "failed", error
            self._store.async_delay_save(self._store_data, 1)
            if error is None:
                said[v.sub_id] = vk.said_started(dep, said.get(v.sub_id))
                self._remember_message(v, vk.started_text(now, dep, de))
            else:
                await self._preclim_tell(v, (
                    f"Vorklimatisieren konnte nicht gestartet werden ({error}). Für diese Abfahrt wird es nicht noch einmal versucht."
                    if de else f"Pre-climatising could not be started ({error}). It is not tried again for this departure."),
                    rec["dep"], phone=not told)
            out = {**out, "state": rec["state"], "reason": None if error is None else "error", "start_at": rec["at"]}
        v.preclim = out

    async def _preclim_tell(self, v: Vehicle, msg: str, dep: str, phone: bool) -> None:
        """One message to the phone (at most one per departure), else only into the latest messages and the logbook."""
        services = [x.strip() for x in str(v.cfg.get(V_NOTIFY) or "").split(",") if "." in x]
        if not phone or not services or not await self._deliver(v, services, f"Plugwhen · {v.name}", msg, f"preclim:{dep}"):
            self._remember_message(v, msg, "warn")

    def recent_messages(self, v: Vehicle) -> list[dict[str, str]]:
        return list(self._messages.get(v.sub_id, []))

    async def _send_ahead(self, v: Vehicle, now: datetime) -> None:
        """The heads-up of the evening before the day on which charging has to happen (or pays with the sun): ONE message per
        evening with everything in it (no flood of messages on the phone), only what the plan does not cover already."""
        services = [x.strip() for x in str(v.cfg.get(V_NOTIFY) or "").split(",") if "." in x]
        if not services or not v.notice_enabled or v.horizon is None:
            return
        items = worth_sending(check_ahead_all(v.horizon, now, float(v.cfg.get(V_NOTIFY_HOUR, DEFAULT_NOTIFY_HOUR))), now,
                              v.need.charge_kwh if v.need else None, v.need.source if v.need else None, bool(v.pre_evening))
        if not items:
            return
        key = f"ahead:{items[0].day.isoformat()}"   # one per evening, whatever kind
        if key in self._sent.setdefault(v.sub_id, []):
            return
        title, message = ahead_digest(self.hass.config.language, items, v.name, float(v.cfg.get(V_CHARGE_PREF, DEFAULT_CHARGE_PREF)),
                                      today=now.date())
        if await self._deliver(v, services, title, message, key):
            _LOGGER.info("Plugwhen: heads-up for tomorrow sent for %s (%s)", v.name, "+".join(a.kind for a in items))

    def _home(self, v: Vehicle, now: datetime | None = None) -> bool | None:
        """Is the car at home, for holding back "please plug in"? Only a location signal counts (the car's tracker, a phone or a
        person). "Away" known only from the odometer (0.10.3) is shown, but holds no reminder back (decision 29.11.2026: the car
        may be parked at home unplugged; the safety net of 0.10.2 stays). None = not known: as before."""
        loc = self.location(v, now)
        return None if loc.get("source") == "odometer" else uw.home_of(loc)

    async def _send_ready(self, v: Vehicle, now: datetime) -> None:
        n = v.notice
        services = [x.strip() for x in str(v.cfg.get(V_NOTIFY) or "").split(",") if "." in x]
        if n is None or not v.notice_enabled or v.departure is None or not services:
            return
        hours = (v.departure - now).total_seconds() / 3600.0
        now_hour, from_hour = now.hour + now.minute / 60.0, float(v.cfg.get(V_NOTIFY_HOUR, DEFAULT_NOTIFY_HOUR))
        if not should_check(now_hour, from_hour, hours):
            return
        if presence_holds(n.kind, self._home(v, now)):   # "plug in" only where the car is: waits until it (or the phone) is home
            return
        if reserve_only(n):   # only the reserve is tight: nothing to do (the safety check charges anyway), the dashboard says it
            return
        key = dedupe_key(n, v.departure.date())
        evening = reminder_key(n, v.departure.date(), now_hour, from_hour)
        sent = self._sent.setdefault(v.sub_id, [])
        if key not in sent:
            title, message = notice_text(self.hass.config.language, n, v.name, v.departure, now)
            if await self._deliver(v, services, title, message, key):
                _LOGGER.info("Plugwhen: warning '%s' sent for %s", n.kind, v.name)
                if evening:   # sent in the evening already: no second reminder
                    remember_sent(sent, evening, SENT_KEEP)
            return
        if evening and evening not in sent:   # warned earlier in the day, still not plugged in in the evening
            title, message = notice_text(self.hass.config.language, n, v.name, v.departure, now, reminder=True)
            if await self._deliver(v, services, title, message, evening):
                _LOGGER.info("Plugwhen: evening reminder to plug in sent for %s", v.name)
