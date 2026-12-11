# Compatibility: cars and wallboxes

Plugwhen knows no brands, only roles: it needs the car's **odometer** and **state of charge**. From the wallbox a plug sensor and the energy
counter are recommended; a control is only needed if Plugwhen itself should charge (mode *Direct*). Whether **your** device works depends on
which entities its Home Assistant integration offers. This page lists what was checked and what still needs help from the community.
*State: 2026-11-21.*

## Status legend

| Symbol | Meaning |
|---|---|
| ✅ | **Tested.** Run by the author on real hardware, with the Plugwhen version stated. |
| 🟡 | **In use, not tested.** The integration shows up for Plugwhen in the voluntary statistic. We do not know whether plan, warning or control work correctly there, only that it is set up. |
| ❔ | **Not checked / help wanted.** Please test and report. |

## In use by others (from the voluntary statistic)

Users who switched on *Share anonymous data* send which integrations their car and wallbox come from (only the name of the integration,
nothing else). As of 2026-11-21, from the first installations, these are in use with Plugwhen. **In use does not mean tested.**

- **Cars:** Mercedes (`mbapi2020`), Ford (`fordpass`), BYD (`byd_vehicle`), Kia (`kia_uvo`), Renault (`renault`)
- **Wallboxes and chargers:** Fronius Wattpilot, Anker SOLIX (`anker_solix`), a wallbox with start and stop buttons (variant *buttons*)

## Cars

Needs odometer and state of charge.

| Integration | Status |
|---|---|
| Mercedes (`mbapi2020`) | ✅ Author, on real hardware, since November 2026, Plugwhen 0.10.x and later, together with Fronius Wattpilot |
| Ford (`fordpass`) | 🟡 in use, not tested |
| BYD (`byd_vehicle`) | 🟡 in use, not tested |
| Kia (`kia_uvo`) | 🟡 in use, not tested |
| Renault (`renault`) | 🟡 in use, not tested |
| other cars | ❔ not checked, please report |

## Wallboxes

Plugwhen finds what a wallbox can do on its device in Home Assistant. In the mode *Direct* there are three variants of control:
*trip* (the wallbox has its own departure mode with departure time and energy), *mode* (a choice between sun mode and grid mode) and
*buttons* (start and stop only), and (0.11.0) *switch* (switch on/off) and *service* (wallbox driven by services: current, start and
stop by actions, experimental, entered by hand at the car). With evcc, evcc controls and Plugwhen only writes the plan into it (mode *Via evcc*).

| Integration | Control | Status |
|---|---|---|
| Fronius Wattpilot (community, `wattpilot-HA`) | Variant *trip*: departure mode with departure time and energy, the wallbox starts by itself; trips from the calendar | ✅ Author, on real hardware, since November 2026, Plugwhen 0.10.x and later, together with Mercedes (`mbapi2020`) |
| Anker SOLIX (`anker_solix`, community) | | 🟡 in use, not tested |
| Wallbox with start and stop buttons | Variant *buttons*: two buttons instead of a current value | 🟡 in use, not tested |
| Wallbox with a sun mode / grid mode choice | Variant *mode* | ❔ not checked, please report |
| KEBA P20/P30 (`keba`) | Variant *service* (experimental): `keba.set_current` (field `current`), `keba.enable`, `keba.disable`, sensor set current; mind the failsafe of the box | ❔ experimental, not tested on a real wallbox (from the docs of the integration), please report |
| evcc (any wallbox that evcc controls) | Mode *Via evcc*: Plugwhen writes the plan into evcc | ❔ not checked, please report |
| go-e, openWB, Easee, others | | ❔ not checked, please report |

## What tested means, and what not

So far **only the combination Mercedes (`mbapi2020`) with Fronius Wattpilot** is tested, by the author on real hardware: plan, trips from the
calendar and departure mode (variant *trip*). All other rows marked 🟡 come from the voluntary statistic: the integration is set up, we know
nothing more. The mode *Learn* switches nothing; whether the control (*Direct*) works correctly with your wallbox only shows after the learn
mode over about two weeks (see the README).

## How to report a test

A short report in the [issues](https://github.com/mobilewhatelse/plugwhen/issues) helps everyone. Please state:

1. Integration and version, car and wallbox
2. Mode (*Learn*, *Via evcc* or *Direct*) and, for *Direct*, which variant
3. What Plugwhen planned and what the wallbox did
4. Anything unusual (delays, wrong values, warnings)

The button *Send error report* supplies the needed details, without names, entity IDs and addresses (see the [manual](MANUAL.md)).
Reports that reach the level "tested" are added to the table.
