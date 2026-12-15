"""Tests for the mode 'direct' (Plugwhen controls the wallbox)."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components" / "plugwhen"))

from direct import (SOC_GAP_GRACE, below_delivered, detect, manual_caps, in_grid_window, next_action, quarter_kind, soc_gap_hold,  # noqa: E402
                    trip_energy_due, trip_energy_write_ok, trip_energy_written, trip_settings)

CET = timezone(timedelta(hours=1))
NOW = datetime(2026, 11, 12, 18, 0, tzinfo=CET)

WATTPILOT = [
    {"entity_id": "select.wattpilot_lademodus", "domain": "select", "options": ["Default", "Eco", "Next Trip"]},
    {"entity_id": "select.wattpilot_phasenumschaltung", "domain": "select", "options": ["Auto", "1 Phase", "3 Phases"]},
    {"entity_id": "time.wattpilot_nachste_abfahrtszeit", "domain": "time"},
    {"entity_id": "number.wattpilot_nachste_fahrt_laden", "domain": "number", "unit": "Wh"},
    {"entity_id": "number.wattpilot_max_ladestrom", "domain": "number", "unit": "A"},
    {"entity_id": "button.wattpilot_laden_starten", "domain": "button"},
    {"entity_id": "button.wattpilot_laden_stoppen", "domain": "button"},
    {"entity_id": "button.wattpilot_neustart", "domain": "button"},
]


class DetectTest(unittest.TestCase):
    def test_wattpilot_has_a_trip_mode(self):
        c = detect(WATTPILOT)
        self.assertEqual(c["variant"], "trip")
        self.assertEqual((c["mode"], c["mode_trip"], c["mode_sun"], c["mode_grid"]),
                         ("select.wattpilot_lademodus", "Next Trip", "Eco", "Default"))
        self.assertEqual((c["trip_time"], c["trip_energy"], c["trip_energy_unit"]),
                         ("time.wattpilot_nachste_abfahrtszeit", "number.wattpilot_nachste_fahrt_laden", "Wh"))
        self.assertEqual((c["start"], c["stop"]), ("button.wattpilot_laden_starten", "button.wattpilot_laden_stoppen"))

    def test_mode_without_trip_settings(self):
        c = detect([{"entity_id": "select.box_mode", "domain": "select", "options": ["Standard", "PV-Überschuss"]}])
        self.assertEqual((c["variant"], c["mode_grid"], c["mode_sun"]), ("mode", "Standard", "PV-Überschuss"))

    def test_only_buttons(self):
        c = detect([{"entity_id": "button.box_start", "domain": "button"}, {"entity_id": "button.box_stop", "domain": "button"}])
        self.assertEqual(c["variant"], "buttons")

    def test_nothing_to_control(self):
        self.assertIsNone(detect([{"entity_id": "number.box_current", "domain": "number", "unit": "A"}])["variant"])
        self.assertIsNone(detect([])["variant"])

    def test_can_the_wallbox_charge_with_the_sun(self):
        # KONZEPT_ALLE_WALLBOXEN L2: only a wallbox with its own sun mode carries out the sun quarter hours of the plan
        self.assertTrue(detect(WATTPILOT)["sun_exec"])
        self.assertTrue(detect([{"entity_id": "select.box_mode", "domain": "select", "options": ["Standard", "PV-Überschuss"]}])["sun_exec"])
        self.assertFalse(detect([{"entity_id": "button.box_start", "domain": "button"},
                                 {"entity_id": "button.box_stop", "domain": "button"}])["sun_exec"])
        self.assertFalse(detect([])["sun_exec"])


class DetectCurrentTest(unittest.TestCase):
    """V2: the charging current setting of the wallbox is found (only shown; nothing is written with it)."""

    USER = {"entity_id": "number.wattpilot_91078174_max_ladestrom", "domain": "number", "unit": "A", "min": 6, "max": 16, "step": 1}

    def test_a_number_in_ampere(self):
        c = detect(WATTPILOT[:1] + WATTPILOT[2:4] + [self.USER])
        self.assertEqual(c["variant"], "trip")   # unchanged by it
        self.assertEqual((c["current"], c["current_kind"], c["current_min"], c["current_max"], c["current_step"]),
                         ("number.wattpilot_91078174_max_ladestrom", "number", 6, 16, 1))

    def test_the_wattpilot_list_without_min_max(self):
        c = detect(WATTPILOT)
        self.assertEqual((c["current"], c["current_kind"]), ("number.wattpilot_max_ladestrom", "number"))
        self.assertIsNone(c["current_min"])

    def test_a_list_of_ampere(self):
        sel = {"entity_id": "select.solix_ladestrom", "domain": "select", "options": ["8 A", "6 A", "10A", "16 A"]}
        c = detect([sel, {"entity_id": "button.box_start", "domain": "button"}, {"entity_id": "button.box_stop", "domain": "button"}])
        self.assertEqual(c["variant"], "buttons")
        self.assertEqual((c["current"], c["current_kind"], c["current_min"], c["current_max"]), ("select.solix_ladestrom", "select", 6, 16))
        sel = {"entity_id": "input_select.box_strom", "domain": "input_select", "options": ["6 A", "13 A"]}
        self.assertEqual(detect([sel])["current"], "input_select.box_strom")

    def test_a_mode_list_is_no_current(self):
        c = detect(WATTPILOT[:1])
        self.assertNotIn("current", c)
        mixed = {"entity_id": "select.box_strom", "domain": "select", "options": ["6 A", "Auto"]}
        self.assertNotIn("current", detect([mixed]))

    def test_other_numbers_in_ampere_or_names(self):
        self.assertNotIn("current", detect([{"entity_id": "number.box_phase_limit", "domain": "number", "unit": "A"}]))
        self.assertNotIn("current", detect([{"entity_id": "number.box_ladestrom", "domain": "number", "unit": "kWh"}]))
        self.assertEqual(detect([{"entity_id": "number.box_current", "domain": "number", "unit": "A"}])["current"], "number.box_current")

    def test_the_guards_entity_wins(self):
        other = {"entity_id": "number.box_ampere_limit", "domain": "number", "unit": "A", "min": 6, "max": 32}
        c = detect([other, self.USER], guard_current={"number.wattpilot_91078174_max_ladestrom"})
        self.assertEqual((c["current"], c["current_max"]), ("number.wattpilot_91078174_max_ladestrom", 16))
        self.assertEqual(c["current_source"], "guard")
        c = detect([other, self.USER], guard_current={"number.of_another_wallbox"})   # not on this wallbox: the own choice
        self.assertEqual((c["current"], c["current_source"]), ("number.box_ampere_limit", "device"))

    def test_nothing_found(self):
        self.assertNotIn("current", detect(WATTPILOT[:4]))

    def test_a_list_keeps_its_entries(self):
        # H: the entries are written as they are ("10A", "16 A"), so they stay with the detection
        sel = {"entity_id": "select.solix_ladestrom", "domain": "select", "options": ["8 A", "6 A", "10A", "16 A"]}
        self.assertEqual(detect([sel])["current_options"], ["8 A", "6 A", "10A", "16 A"])
        self.assertNotIn("current_options", detect([self.USER]))

    def test_several_candidates_without_the_guard_are_ambiguous(self):
        # H writes only to an entity that is sure: one candidate, or the one the guard regulates
        other = {"entity_id": "number.box_ampere_limit", "domain": "number", "unit": "A", "min": 0, "max": 32}
        self.assertTrue(detect([other, self.USER])["current_ambiguous"])
        self.assertFalse(detect([other, self.USER], guard_current={self.USER["entity_id"]})["current_ambiguous"])
        self.assertFalse(detect([self.USER])["current_ambiguous"])


class TripTest(unittest.TestCase):
    def test_departure_within_24_hours(self):
        dep = datetime(2026, 11, 13, 7, 0, tzinfo=CET)
        self.assertEqual(trip_settings(8.1, dep, NOW, "Wh"), {"time": "07:00:00", "energy": 8100})
        self.assertEqual(trip_settings(8.14, dep, NOW, "kWh"), {"time": "07:00:00", "energy": 8.1})

    def test_nothing_needed_or_too_far(self):
        self.assertIsNone(trip_settings(0.2, NOW + timedelta(hours=5), NOW, "Wh"))
        self.assertIsNone(trip_settings(8.0, NOW + timedelta(hours=30), NOW, "Wh"))
        self.assertIsNone(trip_settings(8.0, None, NOW, "Wh"))
        self.assertIsNone(trip_settings(8.0, NOW - timedelta(hours=1), NOW, "Wh"))

    def test_field_15_12_a_departure_nearly_24_hours_ahead_is_not_written(self):
        # field 15.12.2026: 07:00:48 the departure of tomorrow 07:00 was written as "07:00" - a time of day just before now;
        # the Wattpilot charged at once (07:01-07:12) until it was unplugged
        now = datetime(2026, 12, 15, 7, 0, 48, tzinfo=CET)
        dep = datetime(2026, 12, 16, 7, 0, tzinfo=CET)
        self.assertIsNone(trip_settings(12.6, dep, now, "Wh"))
        self.assertIsNone(trip_settings(12.6, dep, now.replace(minute=29), "Wh"))
        self.assertEqual(trip_settings(12.6, dep, now.replace(minute=30, second=0), "Wh"), {"time": "07:00:00", "energy": 12600})

    def test_no_new_start_minutes_before_the_departure(self):
        # a start in the last minutes gives nothing (the warning "too late" says it); one written before keeps running
        self.assertIsNone(trip_settings(8.0, NOW + timedelta(minutes=9), NOW, "kWh"))
        self.assertEqual(trip_settings(8.0, NOW + timedelta(minutes=9), NOW, "kWh", written=True)["time"], "18:09:00")
        self.assertEqual(trip_settings(8.0, NOW + timedelta(minutes=10), NOW, "kWh")["time"], "18:10:00")

    def test_departure_earlier_by_the_lead(self):
        """Start lead for an expected throttling (vorhalt.py): the energy stays, the time comes earlier."""
        dep = datetime(2026, 11, 13, 6, 0, tzinfo=CET)
        self.assertEqual(trip_settings(43.3, dep, NOW, "kWh", lead_min=75), {"time": "04:45:00", "energy": 43.3})
        self.assertEqual(trip_settings(43.3, dep, NOW, "kWh", lead_min=0), {"time": "06:00:00", "energy": 43.3})

    def test_a_moved_departure_is_never_in_the_past(self):
        dep = NOW + timedelta(minutes=30)
        self.assertEqual(trip_settings(8.0, dep, NOW, "kWh", lead_min=29)["time"], "18:01:00")
        self.assertEqual(trip_settings(8.0, dep, NOW, "kWh", lead_min=30)["time"], "18:30:00")   # would be now: the departure itself
        self.assertEqual(trip_settings(8.0, dep, NOW, "kWh", lead_min=90)["time"], "18:30:00")
        self.assertIsNone(trip_settings(8.0, NOW, NOW, "kWh", lead_min=10))


class WindowTest(unittest.TestCase):
    def test_grid_window(self):
        w = [{"start": NOW - timedelta(hours=1), "end": NOW + timedelta(hours=1), "energy_kwh": 6.0, "available_kwh": 0.0}]
        self.assertTrue(in_grid_window(w, NOW))
        self.assertFalse(in_grid_window(w, NOW + timedelta(hours=2)))

    def test_sun_window_is_not_a_grid_window(self):
        w = [{"start": NOW - timedelta(hours=1), "end": NOW + timedelta(hours=1), "energy_kwh": 6.0, "available_kwh": 6.0}]
        self.assertFalse(in_grid_window(w, NOW))
        self.assertFalse(in_grid_window(None, NOW))


class QuarterKindTest(unittest.TestCase):
    """V1: the kind of the quarter hour now; sun and grid next to each other are one window, but not one kind."""

    Q0 = NOW.replace(hour=12, minute=0)
    PLAN = {"status": "planned",
            "windows": [{"start": NOW.replace(hour=10), "end": NOW.replace(hour=13), "energy_kwh": 16.0, "available_kwh": 12.0}],
            "quarter_kinds": {**{NOW.replace(hour=10) + timedelta(minutes=15 * i): "sun" for i in range(8)},
                              **{NOW.replace(hour=12) + timedelta(minutes=15 * i): "grid" for i in range(4)}}}

    def test_no_planning(self):
        self.assertIsNone(quarter_kind(None, NOW))
        self.assertIsNone(quarter_kind({"status": "not_needed", "windows": [], "quarter_kinds": {}}, NOW))
        self.assertIsNone(quarter_kind(self.PLAN, NOW.replace(hour=9, minute=59)))
        self.assertIsNone(quarter_kind(self.PLAN, NOW.replace(hour=13, minute=0)))

    def test_the_border_of_the_window(self):
        self.assertEqual(quarter_kind(self.PLAN, NOW.replace(hour=10, minute=30)), "sun")   # in_grid_window says grid here
        self.assertTrue(in_grid_window(self.PLAN["windows"], NOW.replace(hour=10, minute=30)))
        self.assertEqual(quarter_kind(self.PLAN, NOW.replace(hour=11, minute=59, second=59)), "sun")
        self.assertEqual(quarter_kind(self.PLAN, self.Q0), "grid")
        self.assertEqual(quarter_kind(self.PLAN, NOW.replace(hour=12, minute=44)), "grid")

    def test_a_plan_without_kinds_counts_its_windows_as_before(self):
        old = {"status": "planned", "windows": self.PLAN["windows"]}
        self.assertEqual(quarter_kind(old, NOW.replace(hour=10, minute=30)), "grid")
        sun = {"status": "planned", "windows": [dict(self.PLAN["windows"][0], available_kwh=16.0)]}
        self.assertEqual(quarter_kind(sun, NOW.replace(hour=10, minute=30)), "sun")
        self.assertIsNone(quarter_kind(old, NOW.replace(hour=14)))


class OwnershipTest(unittest.TestCase):
    def test_first_set_and_update(self):
        self.assertEqual(next_action("Eco", "Next Trip", None, None), ("set", "Next Trip"))
        self.assertEqual(next_action("Next Trip", "Next Trip", "Next Trip", "Eco"), (None, "same"))

    def test_user_changed_it(self):
        self.assertEqual(next_action("Default", "Next Trip", "Next Trip", "Eco"), (None, "user_changed"))

    def test_restore_only_what_we_set(self):
        self.assertEqual(next_action("Next Trip", None, "Next Trip", "Eco"), ("restore", "Eco"))
        self.assertEqual(next_action("Default", None, "Next Trip", "Eco"), (None, "nothing"))   # the user changed it: leave it
        self.assertEqual(next_action("Eco", None, None, None), (None, "nothing"))


class TripEnergyResendTest(unittest.TestCase):
    """Field test 16.11.2026: every new next-trip energy made the Wattpilot stop and plan again (ten stops in 80 minutes)."""

    CAP, EFF = 60.0, 0.9

    def due(self, new, written, soc):
        return trip_energy_due(new, written, soc, self.CAP, self.EFF)

    def test_first_write(self):
        self.assertTrue(self.due(12.6, None, 28.0))

    def test_falling_need_while_charging_is_not_written(self):
        w = {"kwh": 12.6, "soc": 28.0}
        # every percent of the 60 kWh battery is 0.67 kWh with the losses; values like the night from the field test
        for soc, need in ((29, 11.9), (30, 11.3), (31, 10.6), (32, 9.9), (33, 9.3), (36, 7.3), (38, 5.9)):
            self.assertFalse(self.due(need, w, float(soc)), (soc, need))

    def test_a_real_change_of_the_need_is_written(self):
        w = {"kwh": 12.6, "soc": 28.0}
        self.assertTrue(self.due(52.9, w, 28.0))   # the weekly full charge starts
        self.assertTrue(self.due(4.0, w, 28.0))    # the departure moved, much less needed
        self.assertTrue(self.due(14.5, w, 25.0))   # the car was driven: the need rose

    def test_small_drift_is_not_written(self):
        self.assertFalse(self.due(13.3, {"kwh": 12.6, "soc": 28.0}, 27.0))

    def test_without_soc_only_the_written_value_counts(self):
        self.assertFalse(self.due(12.0, {"kwh": 12.6, "soc": None}, None))
        self.assertTrue(self.due(8.0, {"kwh": 12.6, "soc": None}, None))


class SocGapTest(unittest.TestCase):
    """Field test night 22./23.11.2026: Wattpilot in Next Trip, 32 kWh written at 20:00 (51 %), charging 04:05-06:01 to 83 %.
    At 06:01:45 the state of charge was unavailable for two seconds: 38.5 kWh (counted from 0 %) and then 8.7 kWh were written,
    the Wattpilot had delivered 17.5 kWh in this charge already and stopped. The car left with 83 % instead of 95 %."""

    CAP, EFF = 66.0, 0.907
    T0 = datetime(2026, 11, 22, 20, 0, tzinfo=CET)

    def need(self, soc):
        # 95 % for several days at once; without a state of charge the need counts from 0 % up to the must (52.9 %)
        if soc is None:
            return round(52.9 / 100 * self.CAP / self.EFF, 1)
        return round(max(0.0, 95.0 - soc) / 100 * self.CAP / self.EFF, 1)

    def run_night(self, steps):
        """steps: (minutes after 20:00, state of charge). Like the coordinator: what is written as next-trip energy (Wh)."""
        mine: dict = {}
        written = []
        for minutes, soc in steps:
            now = self.T0 + timedelta(minutes=minutes)
            if soc_gap_hold(mine, soc, now):
                continue
            kwh = self.need(soc)
            if trip_energy_write_ok(mine, kwh, soc, True, self.CAP, self.EFF):
                trip_energy_written(mine, kwh, soc, True)
                written.append(round(kwh * 1000))
        return written

    def night(self, gap_minutes):
        steps = [(0, 51.0)] + [(m, 51.0) for m in range(1, 485, 30)]                       # plugged in, waiting
        steps += [(485 + i * 6, 51.0 + i * 1.6) for i in range(21)]                         # 04:05-06:01: 51 % -> 83 %
        gap = [(601 + 45 / 60, None)] + [(601 + 45 / 60 + m, None) for m in range(1, gap_minutes + 1)]
        return steps + gap + [(601 + 47 / 60 + gap_minutes, 83.0), (610 + gap_minutes, 83.0)]

    def test_two_seconds_without_state_of_charge_change_nothing(self):
        self.assertEqual(self.run_night(self.night(0)), [32000])          # only the write of 20:00, never 38500 or 8700

    def test_a_long_gap_behaves_as_before_but_never_below_what_was_delivered(self):
        written = self.run_night(self.night(15))
        self.assertEqual(written, [32000, 38500])            # as before: after the grace the need counts from 0 % again
        self.assertNotIn(8700, written)                       # 8.7 kWh after 23 kWh delivered: never written

    def test_hold_only_within_the_grace_and_after_a_write(self):
        mine: dict = {}
        self.assertFalse(soc_gap_hold(mine, None, self.T0))    # nothing written yet: nothing to keep
        mine["trip_written"] = {"kwh": 32.0, "soc": 51.0}
        self.assertTrue(soc_gap_hold(mine, None, self.T0 + timedelta(seconds=2)))
        self.assertFalse(soc_gap_hold(mine, None, self.T0 + SOC_GAP_GRACE))
        self.assertFalse(soc_gap_hold(mine, 83.0, self.T0 + SOC_GAP_GRACE))
        self.assertNotIn("soc_none_since", mine)              # a known state of charge ends the gap

    def test_never_below_what_this_charge_delivered(self):
        self.assertTrue(below_delivered(8.7, 51.0, 83.0, self.CAP, self.EFF))      # 23 kWh delivered
        self.assertFalse(below_delivered(30.0, 51.0, 83.0, self.CAP, self.EFF))    # raising is always possible
        self.assertFalse(below_delivered(8.7, None, 83.0, self.CAP, self.EFF))     # start unknown: as before
        self.assertFalse(below_delivered(2.0, 51.0, 51.2, self.CAP, self.EFF))     # nothing delivered yet

    def test_unplugging_starts_a_new_charge(self):
        mine: dict = {}
        trip_energy_written(mine, 32.0, 51.0, True)
        self.assertFalse(trip_energy_write_ok(mine, 8.7, 83.0, True, self.CAP, self.EFF))
        trip_energy_written(mine, 32.0, 51.0, False)          # unplugged: the charge is over
        self.assertNotIn("trip_soc0", mine)
        mine["trip_written"] = {"kwh": 20.0, "soc": 80.0}
        self.assertTrue(trip_energy_write_ok(mine, 8.7, 83.0, True, self.CAP, self.EFF))   # new charge, from 83 %


class SwitchDetectTest(unittest.TestCase):
    """L5 (KONZEPT_ALLE_WALLBOXEN): a generic wallbox with a switch on/off, found on its device or chosen by hand."""

    def test_a_charging_switch(self):
        for eid in ("switch.box_laden", "switch.box_charging_enabled", "switch.box_allow_charging", "switch.box_ladefreigabe",
                    "switch.box_charge"):
            with self.subTest(eid=eid):
                caps = detect([{"entity_id": eid, "domain": "switch"}])
                self.assertEqual((caps["variant"], caps["switch"], caps["sun_exec"]), ("switch", eid, False))

    def test_wrong_candidates(self):
        for eid in ("switch.box_led", "switch.box_light", "switch.box_kabel_sperre", "switch.box_lock_charging",
                    "switch.box_phase_charge", "switch.box_licht_laden", "switch.box_power"):
            with self.subTest(eid=eid):
                self.assertIsNone(detect([{"entity_id": eid, "domain": "switch"}])["variant"])

    def test_the_order(self):
        sw = {"entity_id": "switch.box_laden", "domain": "switch"}
        buttons = [{"entity_id": "button.box_start", "domain": "button"}, {"entity_id": "button.box_stop", "domain": "button"}]
        self.assertEqual(detect(buttons + [sw])["variant"], "buttons")
        self.assertEqual(detect(WATTPILOT + [sw])["variant"], "trip")

    def test_the_hand_choice_wins(self):
        caps = manual_caps(detect(WATTPILOT), "input_boolean.attrappe", None)
        self.assertEqual((caps["variant"], caps["switch"], caps["sun_exec"]), ("switch", "input_boolean.attrappe", False))
        self.assertNotIn("mode", caps)                                 # the device's mode is not switched as well
        self.assertEqual(caps["current"], "number.wattpilot_max_ladestrom")   # the device's current stays without a choice

    def test_the_hand_choice_of_the_current(self):
        num = {"entity_id": "input_number.attrappe_a", "domain": "input_number", "min": 6, "max": 16, "step": 1}
        caps = manual_caps({"variant": None}, "switch.x", num)
        self.assertEqual((caps["current"], caps["current_kind"], caps["current_min"], caps["current_max"], caps["current_source"],
                          caps["current_ambiguous"]), ("input_number.attrappe_a", "number", 6, 16, "manual", False))
        sel = {"entity_id": "input_select.attrappe_a", "domain": "input_select", "options": ["6 A", "10 A", "16 A"]}
        caps = manual_caps(detect(WATTPILOT), None, sel)
        self.assertEqual((caps["variant"], caps["current"], caps["current_kind"], caps["current_max"]), ("trip", "input_select.attrappe_a", "select", 16))
        self.assertEqual(manual_caps({"variant": None}, None, {"entity_id": "input_select.x", "domain": "input_select",
                                                               "options": ["a", "b"]}), {"variant": None})   # no amps: nothing

    def test_without_a_choice_unchanged(self):
        self.assertEqual(manual_caps(detect(WATTPILOT), None, None), detect(WATTPILOT))


if __name__ == "__main__":
    unittest.main()
