"""Select per vehicle: the mode (off, learn, evcc, direct; the last choice is restored after a restart, default learn). Select of
Plugwhen itself: a pause for some hours (0.11.0). Per vehicle also: when to pre-climatise (any temperature or only when cold)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import PlugwhenEntry
from . import vorklima as vk
from .const import DEFAULT_MODE, MODES, V_PRECLIM_MODE
from .entity import PlugwhenEntity, PlugwhenMainEntity
from .mischbetrieb import SUN_CHOICES, SUN_DEFAULT
from .pause import OPTIONS as PAUSE_OPTIONS


async def async_setup_entry(hass: HomeAssistant, entry: PlugwhenEntry, add: AddConfigEntryEntitiesCallback) -> None:
    plug = entry.runtime_data
    for sub_id, v in plug.vehicles.items():
        add([ModeSelect(plug, v), SunChargeSelect(plug, v), PreclimModeSelect(plug, v)], config_subentry_id=sub_id)
    add([PauseSelect(plug)])


class ModeSelect(PlugwhenEntity, SelectEntity, RestoreEntity):
    """off: Plugwhen only plans and warns. learn: it also writes down what it WOULD switch and compares that with what really
    happened. evcc (only for a car linked to evcc): like learn, and the plan for the next needed departure is written into evcc,
    evcc charges; only plans Plugwhen wrote itself are changed. Only one of the two ever switches: you choose. After a restart the
    mode is the last one chosen."""

    _attr_icon = "mdi:school-outline"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "mode")

    @property
    def options(self) -> list[str]:
        """With evcc only evcc controls: a car linked to evcc gets 'evcc', a car without evcc gets 'direct' (once the wallbox can be
        controlled and the learn mode is through, or released early). Never both: evcc's "off" blocks charging, so Plugwhen cannot
        control a wallbox evcc controls."""
        from homeassistant.util import dt as dt_util

        v = self.vehicle
        out = ["off", "learn"]
        if v.cfg.get("evcc_vehicle"):
            out.append("evcc")
        elif v.mode == "direct" or self.plug.direct_offered(v, dt_util.now()):
            out.append("direct")
        return out

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.mode = last.state if last is not None and last.state in MODES else DEFAULT_MODE
        if self.vehicle.mode == "direct" and self.vehicle.cfg.get("evcc_vehicle"):
            self.vehicle.mode = "evcc"   # linked to evcc since: evcc controls

    @property
    def current_option(self) -> str:
        return self.vehicle.mode

    async def async_select_option(self, option: str) -> None:
        self.vehicle.mode = option if option in self.options else DEFAULT_MODE
        self.async_write_ha_state()
        if self.vehicle.mode == "evcc":
            await self.plug.async_write_evcc_now(self.vehicle)
        else:
            await self.plug.async_recompute(self.vehicle)

class SunChargeSelect(PlugwhenEntity, SelectEntity, RestoreEntity):
    """*Sun charging* (KONZEPT_ALLE_WALLBOXEN L11, J): "only sun" (default) or "sun plus minimum current". In the mode direct the
    second charges the sun quarter hours with the wallbox's minimum current in its grid mode (also when the sun is gone for a
    moment); offered only with a current setting on the wallbox. With evcc only a hint (`pv`/`minpv`), the loadpoint is not
    changed. The last choice is restored after a restart."""

    _attr_icon = "mdi:solar-power-variant-outline"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "sun_charge")

    @property
    def options(self) -> list[str]:
        v = self.vehicle
        if v.sun_charge == "sun_min" or self.plug.sun_min_offered(v):
            return list(SUN_CHOICES)
        return [SUN_DEFAULT]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.sun_charge = last.state if last is not None and last.state in SUN_CHOICES else SUN_DEFAULT

    @property
    def current_option(self) -> str:
        return self.vehicle.sun_charge

    async def async_select_option(self, option: str) -> None:
        self.vehicle.sun_charge = option if option in self.options else SUN_DEFAULT
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)


class PreclimModeSelect(PlugwhenEntity, SelectEntity, RestoreEntity):
    """*Pre-climatise at* (0.11.0, experimental): any temperature or only when cold (below the threshold). Start value from the
    car's settings, then the last choice is kept over a restart (like the threshold). Off is the switch "Pre-climatise"; the old
    form value "off" keeps counting until a choice is made here (no state shown until then)."""

    _attr_options = list(vk.CHOICES)
    _attr_icon = "mdi:thermometer-auto"

    def __init__(self, plug, vehicle) -> None:
        super().__init__(plug, vehicle, "preclim_mode")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.vehicle.preclim_mode = vk.start_choice(last.state if last is not None else None, self.vehicle.cfg.get(V_PRECLIM_MODE))

    @property
    def current_option(self) -> str | None:
        return self.vehicle.preclim_mode

    async def async_select_option(self, option: str) -> None:
        self.vehicle.preclim_mode = option if option in vk.CHOICES else vk.DEFAULT_MODE
        self.async_write_ha_state()
        await self.plug.async_recompute(self.vehicle)


class PauseSelect(PlugwhenMainEntity, SelectEntity):
    """*Pause* (0.11.0): Plugwhen switches nothing and gives back what it set for some hours, then works as before by itself.
    Not restored by the entity: the pause is kept in Plugwhen's store. The attributes are the interface of the link with the
    quarter-hour peak guard (it reads them, Plugwhen reads the guard's)."""

    _attr_options = list(PAUSE_OPTIONS)
    _attr_icon = "mdi:pause-circle-outline"

    def __init__(self, plug) -> None:
        super().__init__(plug, "pause")

    @property
    def current_option(self) -> str:
        return self.plug.pause.option

    @property
    def extra_state_attributes(self) -> dict:
        return {**self.plug.pause.attributes(), "pause_partner": self.plug.pause_partner()}

    async def async_select_option(self, option: str) -> None:
        await self.plug.async_set_pause(option)
        self.async_write_ha_state()
