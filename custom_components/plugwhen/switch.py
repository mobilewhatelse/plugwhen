"""Switches per vehicle (the last state is restored after a restart): learn the kilometres per weekday, warn (both default on),
once a week full (default off), the message "charge done" (default off, 0.11.0), the mixed mode of a next-trip wallbox
(default on, 0.11.0), the charging current to plan (default off, 0.11.0), pre-climatising before the departure (default off,
0.11.0, experimental). Of Plugwhen itself: share anonymous data,
link the pause with the guard's (default on, 0.11.0), news (default on, 0.11.0)."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from homeassistant.util import dt as dt_util

from . import PlugwhenEntry
from .charts import chart_messages
from .entity import PlugwhenEntity, PlugwhenMainEntity


async def async_setup_entry(hass: HomeAssistant, entry: PlugwhenEntry, add: AddConfigEntryEntitiesCallback) -> None:
    plug = entry.runtime_data
    for sub_id, v in plug.vehicles.items():
        add([LearnKmSwitch(plug, v), NoticeSwitch(plug, v), WeeklyFullSwitch(plug, v), NotifyDoneSwitch(plug, v), MixModeSwitch(plug, v),
             CurrentPlanSwitch(plug, v), LongDaysSwitch(plug, v), PreclimSwitch(plug, v)]
            + [WeeklyDaySwitch(plug, v, wd) for wd in range(7)], config_subentry_id=sub_id)
    add([ShareSwitch(plug), PauseCoupledSwitch(plug), NewsSwitch(plug)])


class LearnKmSwitch(PlugwhenEntity, SwitchEntity, RestoreEntity):
    """Off: only the reserve counts; what was learned about the kilometres is ignored."""

    _attr_icon = "mdi:school-outline"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "learn_km")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.learn_km = last is None or last.state != "off"  # default on

    @property
    def is_on(self) -> bool:
        return self.vehicle.learn_km

    async def async_turn_on(self, **kwargs) -> None:
        self.vehicle.learn_km = True
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)

    async def async_turn_off(self, **kwargs) -> None:
        self.vehicle.learn_km = False
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)


class LongDaysSwitch(PlugwhenEntity, SwitchEntity, RestoreEntity):
    """On (default): plan with the longest usual day of the weekday (its high value, as before). Off: plan with the usual day
    (the typical kilometres); a long day is then reacted to the evening before or from the calendar, not in advance."""

    _attr_icon = "mdi:map-marker-distance"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "long_days")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.long_days = last is None or last.state != "off"  # default on

    @property
    def is_on(self) -> bool:
        return self.vehicle.long_days

    async def async_turn_on(self, **kwargs) -> None:
        self.vehicle.long_days = True
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)

    async def async_turn_off(self, **kwargs) -> None:
        self.vehicle.long_days = False
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)


class NoticeSwitch(PlugwhenEntity, SwitchEntity, RestoreEntity):
    """Off: no warning is sent that the car will not be ready (the readiness sensor still shows it)."""

    _unrecorded_attributes = frozenset({"recent", "messages_chart", "messages_alt"})   # up to 10 message texts and their timeline: not into the database with every change
    _attr_icon = "mdi:bell-ring-outline"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "notice_enabled")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.notice_enabled = last is None or last.state != "off"  # default on

    @property
    def is_on(self) -> bool:
        return self.vehicle.notice_enabled

    @property
    def extra_state_attributes(self) -> dict:
        """The latest messages to the phone (newest first), for the dashboard: a message swiped away stays readable."""
        recent = self.plug.recent_messages(self.vehicle)
        try:   # the timeline of the card "Latest messages" (charts.chart_messages); a display never breaks the switch
            svg, alt = chart_messages(recent, self.hass.config.language, dt_util.now())
        except Exception:  # noqa: BLE001
            svg, alt = None, ""
        return {"recent": recent, "messages_chart": svg, "messages_alt": alt or None}

    async def async_turn_on(self, **kwargs) -> None:
        self.vehicle.notice_enabled = True
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)

    async def async_turn_off(self, **kwargs) -> None:
        self.vehicle.notice_enabled = False
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)


class WeeklyDaySwitch(PlugwhenEntity, SwitchEntity, RestoreEntity):
    """One weekday of the weekly full charge (Monday to Sunday, shown as a bar on the dashboard). Several ticked: the sunniest of
    them, without a forecast the first. Default Saturday and Sunday; a choice from the former selection is carried over."""

    def __init__(self, plug, vehicle, weekday: int) -> None:
        super().__init__(plug, vehicle, f"weekly_day_{weekday}")
        self.weekday = weekday

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        from . import vollladen as vl

        last = await self.async_get_last_state()
        if last is not None and last.state in ("on", "off"):
            on = last.state == "on"
        else:
            on = self.weekday in (self.vehicle.weekly_days_old or vl.DEFAULT_DAY_SET)
        self._set(on)

    def _set(self, on: bool) -> None:
        days = set(self.vehicle.weekly_days)
        (days.add if on else days.discard)(self.weekday)
        self.vehicle.weekly_days = frozenset(days)

    @property
    def is_on(self) -> bool:
        return self.weekday in self.vehicle.weekly_days

    @property
    def icon(self) -> str:
        """A ticked day shows a filled check, an unticked one an empty circle (the day bar shows which days are chosen)."""
        return "mdi:check-circle" if self.is_on else "mdi:circle-outline"

    async def async_turn_on(self, **kwargs) -> None:
        was_on = self.is_on
        self._set(True)
        if not was_on:   # ticked from off to on: "once more this week" opens the week again (a day that is on already does not)
            self.vehicle.weekly_done = self.vehicle.weekly_done_day = None
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)

    async def async_turn_off(self, **kwargs) -> None:
        self._set(False)
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)


class ShareSwitch(PlugwhenMainEntity, SwitchEntity, RestoreEntity):
    """The voluntary usage statistics: as chosen in the last step of the set-up (default off), afterwards the last state."""

    _attr_icon = "mdi:chart-donut"

    def __init__(self, plug) -> None:
        super().__init__(plug, "share_usage")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            self.plug.share_usage = last.state == "on"

    @property
    def is_on(self) -> bool:
        return self.plug.share_usage

    async def async_turn_on(self, **kwargs) -> None:
        self.plug.share_usage = True
        self.plug.agree_katalog()   # turned on with the short text and the list: no extra question under Repairs
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.plug.share_usage = False
        self.async_write_ha_state()


class NewsSwitch(PlugwhenMainEntity, SwitchEntity, RestoreEntity):
    """*News* (0.11.0, default on, independent of sharing; nachrichten.py): on = the short texts of our server are fetched at
    most every 12 hours and the ones for this house shown on the dashboard; off = no fetch and the news gone at once."""

    _attr_icon = "mdi:newspaper-variant-outline"
    _unrecorded_attributes = frozenset({"news", "news_card"})

    def __init__(self, plug) -> None:
        super().__init__(plug, "news")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.plug.news_on = last is None or last.state != "off"   # default on

    @property
    def is_on(self) -> bool:
        return self.plug.news_on

    @property
    def extra_state_attributes(self) -> dict:
        return self.plug.news_attributes()

    async def async_turn_on(self, **kwargs) -> None:
        self.plug.set_news(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.plug.set_news(False)
        self.async_write_ha_state()


class WeeklyFullSwitch(PlugwhenEntity, SwitchEntity, RestoreEntity):
    """On: once a week the car is charged to the full target (days and target are their own settings; vollladen.py). The week in
    which it was full is kept with the state, so a restart does not charge again."""

    _attr_icon = "mdi:battery-charging-100"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "weekly_full")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.weekly_full = last is not None and last.state == "on"   # default off
        if last is not None:   # a mark from an older version (no day stored) is dropped, see vollladen.restore_done
            from . import vollladen as vl

            self.vehicle.weekly_done, self.vehicle.weekly_done_day = vl.restore_done(last.attributes)
        if last is not None:   # a full charge kept for a departure survives a restart in the night
            from datetime import date as _date

            from homeassistant.util import dt as dt_util

            hold, day = dt_util.parse_datetime(str(last.attributes.get("hold_until") or "")), last.attributes.get("hold_day")
            if hold is not None and isinstance(day, str):
                try:
                    self.vehicle.weekly_hold, self.vehicle.weekly_hold_day = hold, _date.fromisoformat(day)
                except ValueError:
                    pass

    @property
    def is_on(self) -> bool:
        return self.vehicle.weekly_full

    @property
    def extra_state_attributes(self) -> dict:
        v = self.vehicle
        from homeassistant.util import dt as dt_util

        from . import vollladen as vl

        return {"done_week": v.weekly_done, "done_day": v.weekly_done_day.isoformat() if v.weekly_done_day else None,
                "done": vl.done_this_week(dt_util.now().date(), v.weekly_days, v.weekly_done, v.weekly_done_day),
                "day": v.weekly_day.isoformat() if v.weekly_day else None, "active": v.weekly_active,
                "hold_until": v.weekly_hold.isoformat() if v.weekly_hold else None,
                "hold_day": v.weekly_hold_day.isoformat() if v.weekly_hold_day else None,
                # 0.11.0 (G): due by the first departure after the last ticked day (only shown, computed every run)
                "deadline": v.weekly_deadline.isoformat() if v.weekly_deadline else None}

    async def async_turn_on(self, **kwargs) -> None:
        self.vehicle.weekly_full = True
        self.vehicle.weekly_done = self.vehicle.weekly_done_day = None   # switched on by the user: a done week is open again
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)

    async def async_turn_off(self, **kwargs) -> None:
        self.vehicle.weekly_full = False
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)


class NotifyDoneSwitch(PlugwhenEntity, SwitchEntity, RestoreEntity):
    """*Message: charge done* (0.11.0): one message per finished charge through the car's notify services (default off)."""

    _attr_icon = "mdi:battery-check-outline"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "notify_done")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.notify_done = last is not None and last.state == "on"   # default off

    @property
    def is_on(self) -> bool:
        return self.vehicle.notify_done

    async def async_turn_on(self, **kwargs) -> None:
        self.vehicle.notify_done = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.vehicle.notify_done = False
        self.async_write_ha_state()


class MixModeSwitch(PlugwhenEntity, SwitchEntity, RestoreEntity):
    """*Mixed mode* (0.11.0, default on): only for a wallbox with its own next-trip mode in the mode direct. On: the sun quarter
    hours of the plan in the wallbox's sun mode, the grid quarter hours in its grid mode, next trip at the latest start and in
    between (mischbetrieb.py). Off: next trip for the whole time before a departure, as before - the quick way back."""

    _attr_icon = "mdi:solar-power-variant-outline"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "mix_mode")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.mix_mode = last is None or last.state != "off"   # default on

    @property
    def is_on(self) -> bool:
        return self.vehicle.mix_mode

    async def async_turn_on(self, **kwargs) -> None:
        self.vehicle.mix_mode = True
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)

    async def async_turn_off(self, **kwargs) -> None:
        self.vehicle.mix_mode = False
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)


class CurrentPlanSwitch(PlugwhenEntity, SwitchEntity, RestoreEntity):
    """*Charging current to plan* (0.11.0, default off): only in the mode direct with a current setting on the wallbox. On: while
    Plugwhen lets the wallbox charge from the grid itself, the current goes to the power planned for the quarter hour and back
    afterwards (ladestrom.py). The guard keeps the last word: Plugwhen never raises what it lowered."""

    _attr_icon = "mdi:current-ac"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "current_plan")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.current_plan = last is not None and last.state == "on"   # default off

    @property
    def is_on(self) -> bool:
        return self.vehicle.current_plan

    async def async_turn_on(self, **kwargs) -> None:
        self.vehicle.current_plan = True
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)

    async def async_turn_off(self, **kwargs) -> None:
        self.vehicle.current_plan = False
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)


class PauseCoupledSwitch(PlugwhenMainEntity, SwitchEntity, RestoreEntity):
    """*Link pause with the guard* (0.11.0, default on): with the quarter-hour peak guard installed, a pause in one is a pause in
    the other (the one set last wins, only read, never written). Without the guard it does nothing."""

    _attr_icon = "mdi:link-variant"

    def __init__(self, plug) -> None:
        super().__init__(plug, "pause_coupled")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.plug.pause_coupled = last is None or last.state != "off"   # default on

    @property
    def is_on(self) -> bool:
        return self.plug.pause_coupled

    async def async_turn_on(self, **kwargs) -> None:
        await self.plug.async_set_coupled(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        await self.plug.async_set_coupled(False)
        self.async_write_ha_state()


class PreclimSwitch(PlugwhenEntity, SwitchEntity, RestoreEntity):
    """*Pre-climatise* (0.11.0, experimental, default off): the car's start action a set time before the departure (vorklima.py).
    Switched on and off at any time without the settings (holiday, summer); the attributes say what it does now."""

    _attr_icon = "mdi:car-defrost-front"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "preclim")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.preclim_on = last is not None and last.state == "on"   # default off

    @property
    def is_on(self) -> bool:
        return self.vehicle.preclim_on

    @property
    def extra_state_attributes(self) -> dict:
        p = self.vehicle.preclim or {}
        return {"status": p.get("state"), "reason": p.get("reason"), "start_at": p.get("start_at"), "temp_c": p.get("temp_c")}

    async def async_turn_on(self, **kwargs) -> None:
        self.plug.set_preclim(self.vehicle, True)   # one entry in the latest messages and the logbook
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)

    async def async_turn_off(self, **kwargs) -> None:
        self.plug.set_preclim(self.vehicle, False)
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)
