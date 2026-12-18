# FAQ (technical)

Questions about the functions added since release 0.10.2 (versions 0.10.3 and 0.11.0, still unreleased), with a short and exact answer.
The reasons and details are in the [manual](MANUAL.md), the change list is in the [changelog](../CHANGELOG.md).
*Deutsch: [HAEUFIGE_FRAGEN.md](HAEUFIGE_FRAGEN.md)*

How to read it: **Direct** means the mode *Direct* of the car (Plugwhen switches the wallbox itself). Things marked
*Assumption, check at the car* are not verified on a real wallbox; the manual says the same.

## First: modes and switches

**Which mode does what?**
Only *Direct* and *Via evcc* switch something; *Via evcc* only writes into evcc. In *Learn* and *Off* Plugwhen switches nothing and gives
back what it set itself. The plan and the display are computed in every mode with the same rules, except: a start/stop or switch wallbox plans
no sun only in *Direct*, and the switching lines (mixed mode, safety net, start lead) are shown only in *Direct*.
See [manual, overview](MANUAL.md#the-new-functions-since-0102-at-a-glance-when-each-one-acts-and-how-to-switch-it-off).

**Which new functions have a switch, and which do not?**

| Function | How to switch it off |
|---|---|
| Charging current to plan | switch *Charging current to plan* (default off) |
| Mixed mode | switch *Mixed mode* (default on) |
| Plan with the longest day | switch *Plan with the longest day* (default on; off = the usual day) |
| Sun plus minimum current | select *Sun charging* to *Only sun* (default) |
| Message: charge done | switch (default off) |
| Pause and its link with the guard | select *Pause* to *Off*; switch *Link pause with Guard* (default on) |
| Costs in € | leave *Energy price per kWh* empty |
| Generic wallbox | do not choose *Direct*, or clear the fields *Wallbox switch* / *Charging current* of the car |
| Start lead | no switch of its own: gone when the guard is not chosen, not *active*, paused, or its *Throttle ahead by forecast* is off |
| Weekend deadline, full charge deadline | no switch (they do nothing without a solar forecast); the full charge's deadline and sun bonus go with the switch *Once a week full* off |
| Safety net of mode change, start/stop, switch | no switch |
| The sun counts only when usable (B), the fill with one trip ahead (C), the plan follows the plug-in habit (L1) | **no switch** |

For B, C and L1 there is honestly no switch: they are corrections of the planning. The only handle is *Charge for this many days at once*
= 1: then there is no plan for several days, so B and C have nothing to act on (L1 stays).

**Do I have to create the dashboard again?**
Yes, after the update (*Create dashboard*): the new cards and lines (pause, charge now, mixed mode lines, sun charging plan, costs,
*Plan for evcc* notes) come from the dashboard. The texts of 0.10.3 (car on the road) come from the sensor and need nothing.

## Charging current to plan

**What does *Charging current to plan* do?**
It sets the wallbox's charging current to the power Plugwhen planned for the quarter hour, so the wallbox does not charge at full
power and the guard does not have to pull it back. Switch per car, **default off**.

**When does it act, and when not?**
Only in *Direct*, only with the switch on, and only while Plugwhen lets the wallbox charge from the grid itself: *Mode change* in the grid
quarter hours, *Start/stop only* and a switch between start and stop (current first, then on; off, then the current back), a next-trip
wallbox (Wattpilot) only in the grid quarter hours of the mixed mode (Default). **Never** in the solar mode (Eco) and never in next trip,
never in *Via evcc*, *Learn*, *Off*, during a pause, and never at a wallbox two cars use.

**How is the current computed?**
A = planned kW · 1000 / (230 V · phases), rounded down, at least 6 A, at most the maximum. Up to 0.5 kW below the full power counts as full:
nothing is written. Example on three phases: 7.4 kW gives 10 A (6.9 kW). Phases come from the wallbox's phase sensor, else from the
car's power and the wallbox's maximum. A list ("6 A", "8 A", ...) gets the next smaller entry.

**Does it ever raise the current?**
No, it only lowers. It never starts when the current is already below the maximum (that value is the guard's or yours), and it never
raises a value somebody else lowered. Its own value may go up again within a window, never above the original.

**What if I (or the guard) change the current by hand?**
A value that differs from what Plugwhen wrote counts as foreign once it is visible after the 120 seconds a written value may take to show
up (or if the written value was seen before): from then on Plugwhen keeps its hands off until the window ends. Your value stays.

**Who has the last word, Plugwhen or the guard?**
The guard. Plugwhen never raises what the guard lowered. When the window ends and the current is still lower because the guard throttles,
Plugwhen **waits up to 6 hours** for the guard to let go; the guard then gives back to Plugwhen's value, and Plugwhen restores its own
original. Without this wait the guard would take Plugwhen's lowered value for its original and the wallbox would stay at, for example,
10 A for good (the reason for this rule is a review finding of 01.12.2026). If someone raises the current meanwhile, that value stays.

**When is the original given back?**
At the window's end, at a pause, at *Learn*, *Off*, *Via evcc*, at unplugging and at *Charge now* (first the current, then full
power), and only while the value is still Plugwhen's. After a restart only with the stored record.

**Which entity is used if there are several current settings?**
First the one the quarter-hour peak guard regulates, else the one found on the wallbox's device, and the field *Charging current* of the car wins
over both. With **several candidates and no guard Plugwhen writes nothing**; *Ready to switch?* shows them. Plugwhen only shows what it found
as long as the switch is off.

**Is it checked at a real wallbox?**
No. *Assumption, check at the car:* whether the wallbox's phases switch automatically at low currents (the power is then lower than
planned; the next run plans the rest again), and how the guard behaves when Plugwhen lowers before the guard's first intervention.

## Mixed mode

**What is the mixed mode?**
For a wallbox with a next-trip mode (Wattpilot), in *Direct*: instead of next trip for the whole time, Plugwhen follows its plan quarter hour by
quarter hour: sun quarter hours in the solar mode (Eco), grid quarter hours in the grid mode (Default), the next-trip mode in between and as
the safety net from the latest start on (20 minutes before the energy at full power before the written departure, or before the wallbox's
learned start if earlier). Time and energy are written at once as before. Switch *Mixed mode* per car, default on.

**Is it a one-way street?**
Once the next-trip mode was switched on for a departure (latest start, a plan that cannot make it, or the wallbox charges in next trip by itself)
it stays until the departure or the unplugging. A charge with the sun's surplus in Plugwhen's own base setting (a gap between sun windows)
does not count. After the departure a car that is still plugged in is planned quarter hour by quarter hour again.

**How often does it switch?**
At least 10 minutes between two switches; from grid back to solar 30 minutes (clouds). A running window ends at its end, but a grid quarter
hour ends a sun window at once, and a grid window ends when the planned energy is in (wallbox counter, else the state of charge). Plugwhen
runs once more right after each quarter-hour border.

**Does the wallbox use the sun by itself in Eco and in Next Trip?**
*Assumption, check at the car.* The manual says the next-trip mode "still uses the sun first"; that is the wallbox's documented behaviour, not
measured by Plugwhen. Also to check: whether the Wattpilot keeps counting the next-trip energy after a part of the charge in Default, and whether
switching Eco, next trip, Eco starts the session anew. Plugwhen's safety net does not depend on this.

**What does the mixed mode not do?**
It does not act in *Learn*, *Off*, *Via evcc*, during a pause, or at a wallbox two cars use (it stays in next trip there). It does not exist for
*Mode change* and *Start/stop only* as a switch; they get the same calm switching core without a switch (see below).

## Start lead

**What is the start lead?**
A Wattpilot plans its start with its full power. If the guard will hold the power lower (forecast spike), the car would be too late. In *Direct* Plugwhen writes
the departure earlier by a lead: the extra time at the expected mean power plus 10 %, at most 3 hours. Case of 01.12.2026: 32 instead of
39 kWh because the guard throttled to about 5.5 kW from 02:15 to 04:30.

**When does it apply, and when does it not?**
Only with the guard chosen, *active*, not paused, with its switch *Throttle ahead by forecast* on, and only when the plan takes energy from the grid.
Otherwise the real departure is written. Only while the car does not charge yet in next trip (a running charge keeps its time); a moved
time is never in the past. For *Mode change*, start/stop and a switch it moves the latest start of the safety net the same way.

**Where do the values come from?**
A guard with its own reserve plan (`reserve_plan`) gives target and reserve per quarter hour (`throttle_source` = `plan`); an empty plan means
no throttling expected, lead 0. An older guard or a plan older than an hour: an estimate (`estimate`). Shown on the dashboard ("Start 75 min earlier ...") and as the attributes
`throttle_lead_min`, `p_eff_kw`, `throttle_reason`, `throttle_source` of *Charge plan*. No message. *Via evcc* is unchanged.

**Why was the car not quite full at the next-trip time? (case of 03.12.2026)**
The time at the wallbox (06:47) is before the real departure (07:30). The start lead worked: charging began at 04:14. But the guard then held it at 7 to 8 A (about 6 kW) from about 04:15 to 06:15 and raised it only in small steps afterwards (13 A, 11 A, from 06:41 16 A again); the Wattpilot was also unreachable for a moment at 06:36. At the next-trip time the car stood at 97 % instead of 100 % (1.7 kWh missing), at the real departure it was full. The lead is an estimate with a 10 % margin: if the guard throttles longer or harder than expected, a rest is missing at the wallbox time, usually not at the real departure. The switch *Charging current to plan* plays no part here: it never acts in departure mode (next trip).

## Weekend and full charge

**What is the weekend deadline?**
With a solar forecast the plan to the first departure after Sunday midnight (Monday; after a holiday the day it really is) is computed
twice: as always, and with the grid not before *departure − grid energy / preferred power − 1 hour*. Before that only the sun is planned.
A sunny weekend fills the car without the grid, a dull one takes the grid only in the night to Monday (example: 13.3 kWh, departure 07:00
gives grid from 02:40). The latest grid start also keeps room for 30 % of the planned sun (a forecast is no promise).

**What does it not do?**
No new setting. A trip on the weekend comes first. If the late plan cannot reach the target, the normal plan stays. Without a forecast
nothing changes. Carried out in *Direct* (mixed mode: Saturday Eco, Sunday Eco and next trip, Default only in the night); evcc gets target and departure as
before. Known difference: the sun charging plan of the view *Week* shows its grid part per day without the deadline.

**What changed for the weekly full charge?**
It is due by the first known departure after the last ticked day (Sa, Su ticked: Monday 07:00; without a departure 8 pm that day), keeps its target until then
(also across a restart; an earlier departure keeps it, a later one drops it) and is planned like the weekend (grid as late as possible; the normal
plan if that cannot reach the target). Same departure as the weekend: the full charge wins. Without a known departure it starts on the evening (18:00) before the first ticked
day, not on Monday for a Saturday.

**What is the sun bonus?**
In the mixed mode: on a ticked day before the deadline Plugwhen also switches to the solar mode in sun quarter hours the plan did not use, when a
charging habit is learned, at least 4 kWh of usable sun come today, at least 1 kW is there right now and the battery is below the target.
It never counts as need or as next-trip energy. Card *Settings* and the attribute `deadline` show it.

## Sun and several days

**Why does the sun count only when the car can use it?**
The plan for several days leaves to the sun only what comes while the car is at home (not on a trip) and usually plugged in at that weekday and
hour (learned plug-in times). Until 14 days of plug-in times are recorded no sun is counted (`sun_basis: none`; before: the whole time at home counted,
also for a car never plugged in by day). Sun that comes anyway is still used by the wallbox's sun mode.

**Does the plan to the next departure follow the habit too?**
Yes (L1): sun counts only in hours the car is usually plugged in; the running plug-in time stays in full (also with an unknown plug state);
an unplugged car gets the sun weighted from now on; without a learned habit only today's sun counts. On a day the car is away by day more grid is
planned. A failing habit counts as no habit.

**What changed when filling with one trip ahead?**
With *Charge for this many days at once* above 1 and only one trip in those days, a charge that starts anyway (battery below what the trip needs) now
fills up to the *limit for several days* (before, only with two trips or more). The sun until the departure is not taken off the target any more (the
plan charges it first anyway; before, it counted twice and the car came short by about the sun). The next trip stays a must, no trip means no
fill, the fill ends near the limit or when unplugged. No new setting.

**Why does Plugwhen not charge the days ahead from the grid by the next departure any more?**
With a solar forecast only what the next trip needs is charged by its departure, from the grid if need be. The part for the days
after it comes from the sun first; its grid comes only at the latest sensible time before the trip that really needs it (0.11.0,
case of a Friday: before, about 30 kWh came from the grid by Saturday noon although 4 kWh were needed and the weekend was sunny).
If the sun is not enough, that part stays partly uncharged; the next trip is always charged.

## Sun charging

**What is the difference between *Only sun* and *Sun plus minimum current*?**
Select *Sun charging* per car, default *Only sun*. *Sun plus minimum current* (*Direct*, only with a current setting on the wallbox or evcc) lets the
wallbox charge in its grid mode with the minimum current in sun quarter hours (good for cars that break off at every pause; under a cloud it takes
grid power). At a next-trip or mode-change wallbox in the planned sun quarter hours, at start/stop and a switch with sun between the windows
while something is to be charged. Not where the forecast now is below 1 kW, not when you hold the wallbox's mode yourself, not at a wallbox two cars use.

**Does it need the switch *Charging current to plan*?**
No, the choice is the consent. The current goes back afterwards. Plugwhen switches to the grid mode only while the minimum current is really on the wallbox;
with another value below the maximum (by hand or by the guard) it writes nothing and stays in the solar mode as with *Only sun*.

**And with evcc?**
Only a hint in *Plan for evcc* (set the loadpoint to Min+PV, or back to PV). Plugwhen does not change the loadpoint.

**What does the sun charging plan graphic show?**
The view *Week* shows the next 3 to 7 days as bars: sun planned, sun not used, grid, the state of charge at the departure, and an orange mark
for a day with much sun that does not reach the car (mostly away, not plugged in then, or no plug-in times yet). Only with a solar forecast, only
shown, no message. Attributes `sun_plan`, `sun_plan_chart`, `sun_plan_alt` of *Charge plan* (not in the recorder). With *Via evcc* a line says that evcc
charges by its own plan.

## Wallboxes

**Which wallbox variants does Plugwhen know?**
Next-trip mode (Wattpilot), mode change (solar and grid mode), start/stop only, and (0.11.0) a generic wallbox with a switch on/off and (experimental) a wallbox driven by services.

**My wallbox has no charging current entity, only actions (e.g. KEBA). Does that work? (0.11.0, experimental)**
Yes, as a wallbox driven by services: at the car enter the action for the current (e.g. `keba.set_current`, field `current`), optional start and stop (`keba.enable`, `keba.disable`) and the sensor *set current*; for a box with a failsafe also *send again every* (shorter than the failsafe time, 30 s by default at a KEBA, so e.g. 15) and the fallback current. Plugwhen checks every command at the sensor, not at the answer; when the box does not take one, a message follows after a second try. What the guard throttles or pauses Plugwhen never lifts. KEBA, not tested: whether the sensor *set current* shows the current sent is not confirmed; if Plugwhen reports commands as not taken although the box charges, leave the sensor empty (then start and stop only). With the guard at the same KEBA, enter `keba.enable`/`keba.disable` in Plugwhen instead of 0 A as the stop (otherwise the box changes between 0 A and the guard's value). Not tested on a real wallbox; details in the manual.

**How does it find the switch of a generic wallbox?**
A switch on the wallbox's device with a name like *laden*, *charging*, *allow*, *Freigabe* or *enable* (never a lock, phase, light or LED), after
next trip, mode change and start/stop. Or choose it by hand: the optional fields *Wallbox switch* (switch, input_boolean) and *Charging current* (number,
input_number, list in A) per car win over what is found, also for a wallbox without a device. *Ready to switch?* shows the switch: check it before
choosing *Direct*. On in grid quarter hours and in the safety net, off otherwise; only what Plugwhen set is given back, a change by hand is respected, a switch that is not
reachable is left alone. Stopping with 0 A is not built.

**Why does a start/stop wallbox plan no sun?**
Without a solar mode it cannot charge with the sun on purpose; Plugwhen presses start in grid quarter hours only. So in *Direct* the plan is grid only, and the
sun charging plan says so. The same for a switch. Wallboxes with mode change or next trip as before.

**What changed for mode change and start/stop besides that?**
They got the core of the mixed mode without a switch: 10 minutes between two changes, a grid window ends at its end or when its planned energy is in, one more run after each quarter-hour
border, and a safety net: from the latest start (the energy of the next departure at full power before the real departure, less 20 minutes, with the start lead if the guard will throttle),
or when the plan cannot make it, the wallbox charges from the grid until the energy is in or the departure. It needs Home Assistant running (these wallboxes have no departure mode) and a known
state of charge (without it, no safety net). Only at a wallbox one car uses.

## evcc

**What are the evcc notes?**
The card *Plan for evcc* warns (read only) when the car's loadpoint is *off* in evcc or a charge limit in evcc or in the car is below the target, and shows evcc's
planned start next to Plugwhen's latest grid start. Nothing is written.

**What does Plugwhen not do with evcc?**
It writes no charging current, no sun-plus-minimum choice, no mixed mode, no start lead (evcc plans itself), and reads no session costs. With a pause it writes nothing into evcc
and gives its plan and loadpoint mode back; afterwards it writes the plan again. The weekend and full charge deadlines reach evcc as target and departure, as before.

## Pause, Charge now, messages, costs

**How do I pause Plugwhen for guests?**
Select *Pause* (off, 1, 2, 4, 8, 24 hours). Nothing is switched, Plugwhen gives back what it set (also evcc plan and mode, when set up), the safety check and
the reminders rest, planning and dashboard go on, the mode stays. The pause ends by itself (one message where it was entered) and survives a restart. With the guard and *Link pause with Guard*
on (default) the one set last wins; the other follows by reading the attributes `pause_until`, `pause_set_at`, `pause_source`. A pause that reaches over the latest start of a
departure that still needs energy gets one message with the departure and the missing energy.

**What does *Charge now* do?**
The button per car charges at once at full power up to the target (at least the everyday limit, default 80 %, or the plan's higher target) or until unplugged, then back to the plan.
Only in *Direct* and *Via evcc* (evcc mode `now`); in *Learn* and *Off* only a hint; during a pause it does nothing but say so. The guard still limits the peak.

**What happens if the wallbox is briefly not reachable before a departure?**
If the plug cannot be read right now (wallbox briefly gone, evcc without the car), the safety check makes no new promise: no alarm for a car that is on the road. A promise made while the car was plugged in stays and can still switch to *charge now*. If the wallbox cannot be read then, the message says "wallbox not reachable". Without a plug sensor and without evcc as before.

**When do I get the message *Charge done*?**
Switch *Message: charge done* per car (default off): one message per finished charge through the car's notify services, for example "Charge done: 18.4 kWh, 62 % sun, car battery 85 %" (sun
share only when measured, battery only when known). Nothing without notify services; during a pause it is dropped. A charge ended by unplugging before its target is no *Charge done*: it shows as a warning (orange) in *Latest messages*, "Charging interrupted: car unplugged, 71 % instead of the target 90 %", without a phone message and also with the switch off (0.11.0). It counts as interrupted only if the plug went within a minute of the charging stop and the battery was then more than 1 % below the target of this charge; Plugwhen judges this by the state when the charge ended, not when the charge is closed 15 minutes later. If the wallbox stopped by itself while the car was plugged in (target reached, or the car's own limit below it), or the battery or the target is unknown, it is *Charge done*.

**How are the costs computed?**
Settings in the connections: *Energy price per kWh* and *Feed-in tariff per kWh* (empty price: no costs shown). One rule for every mode from the local charge log: grid kWh times
the price plus sun kWh times the feed-in tariff given up; a charge without a sun measurement counts as grid. Bars of the last 8 weeks in *Charge plan and wallbox*, attribute
`costs` of the sensor *Sun share charging*. evcc's session costs are not read.

**What is the card *News* and what does it send?**
Short notes from the author (at most 3, plain text, DE/EN), only when there is one. Switch *News* (default on, independent of *Share anonymous data*):
a plain GET of one fixed file at most every 12 hours, no parameters, no id, no values; the web server sees the IP address as with every web call.
Which notes fit (product, version, dates, wallbox/evcc/home battery/PV) is decided in your Home Assistant. Errors mean no notes, nothing else. Off: no fetch, gone at once.

## Plan with the longest day

**What does the switch *Plan with the longest day* do?**
On (default): a learned weekday is planned with its high value, the longest usual day (as before). Off: with its usual kilometres, so
less energy is planned for days that are only sometimes long; a longer day may then need a charge in between. It acts on the plan in
every mode (also the target for evcc) and only with *Learn kilometres per weekday* on. Switch per car, in the settings of the dashboard.

**Does it change a trip from the calendar?**
No. A calendar trip with kilometres always counts with its range (kilometres plus 15 %, at least the reserve), with the switch on or off.

## Pre-climatise before the departure (experimental)

**Which cars?** Only cars for which Home Assistant offers a start action (a button, switch, climate entity, script or an action
`domain.service`). Not tested on any real car. Where the car's integration only reads values, it cannot work.

**When does it start?** The set minutes before a departure from the departure entity or the calendar (default 30), only with the switch
*Pre-climatise* on, the car home and plugged in, at most once per departure, never after it. Any temperature or only when cold is
chosen in the dashboard (*Pre-climatise at*); an older setting "off" in the car's settings keeps counting until a choice is made there. *Only when cold*: only while the outdoor
temperature (outdoor sensor or weather, also the guard's) is below the threshold (default 0 °C); unknown temperature: no start, the
dashboard says "temperature unknown". Paused Plugwhen: no start (the dashboard says "pause"). With a location set for the car, an
unknown location (tracker unavailable) counts as away. Two departures less than 90 minutes apart count as one, unless the car
left in between (unplugged or away): then the later one gets its own start.

**And if it fails?** One message to the phone (and in *Latest messages* and the logbook), no second try for this departure. A car
cloud that does not answer within 30 seconds counts as a failure. An action that is only briefly not available is tried again in
every run until the departure; still missing after 10 minutes: one message, at most one per departure.

**When is the stop action called?** Once, only while the car has not left since the start: when it is still plugged in 15 minutes
after the departure, when the departure was clearly moved (seen in two runs; a departure that is briefly missing does not stop it),
or when the switch is turned off; never later than 30 minutes after the departure. A climate entity that cannot be turned on or
off gets its operating mode set instead (heat_cool, auto, heat or cool; off).

## Going back to 0.10.2 or removing Plugwhen

**What do I do before going back to 0.10.2 or removing Plugwhen?**
Set the mode of every car to *Learn* and wait one run (5 minutes): this gives back everything Plugwhen set (wallbox mode, start/stop,
switch, charging current; while the guard still throttles, the current only once it lets go, so check it on the wallbox). Then install
0.10.2 in the Marketplace or remove the integration. After going back **create the dashboard again**. Why: 0.10.2 does not know the
charging current of *Charging current to plan* and would leave a lowered value (e.g. 6 A) on the wallbox.

**Does removing Plugwhen give the current back by itself?**
Once, and only where it is sure: the wallbox still shows Plugwhen's own value and the guard does not throttle it. A reload, restart or
update never switches anything for this. Going back to 0.10.2 is no removal: there only the step above helps.

## Learn and Off

**In Learn or Off nothing is switched. Do I see the new rules anyway?**
Yes for the plan: sun only when usable, plan follows the habit, fill with one trip, weekend and full charge deadlines, sun charging plan, costs. No for everything
that needs switching (mixed mode lines, start lead, current, safety net) and for the no-sun rule of start/stop wallboxes: they belong to *Direct*. In *Learn* the sensor *Would switch* and the card
*Learn mode* show what Plugwhen would decide.
