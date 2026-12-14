# Plugwhen: manual

The complete reference in English: what it needs, how it plans, the warning, the potential calculator, evcc, the dashboard,
the learn mode and the entities. For a short overview see the [README](../README.md). Deutsch: [ANLEITUNG.md](ANLEITUNG.md).

## What is this for?

A Home Assistant integration that makes the electric car **ready at departure with as little grid power as possible and
without load peaks**. Unlike a hand-made schedule it **learns from the car**: how many kilometres it drives per weekday,
when it leaves and **where** it is charged (at home or away). From that it plans the charging until the next departure.

- **For whom:** anyone with an EV and Home Assistant, in any country, with or without solar, with any wallbox and any car
  that Home Assistant can read. It works on its own and can cooperate with the *Viertelstunden-Wächter* (quarter-hour peak
  guard) by choosing it in the settings.
- **What you get:** per car the energy still needed, the target state of charge, the expected departure, a charge plan,
  *Ready for departure* with a warning on the phone, the learned week, how the car is really plugged in, and a calculator that
  shows from your own history what spreading the charging would bring. A ready-made dashboard.
- **What it is not:** no replacement for evcc, no wallbox or car drivers (it reads Home Assistant entities only), no tariff
  comparison, no planning of fast charging on the road.

## What it needs

Only entities, from any integration:

| Entity | Required | Used for |
|---|---|---|
| Odometer (km or miles, with long-term statistics) | yes | learning trips per weekday, departure times |
| State of charge (%) | yes | the energy still needed |
| Plug sensor (car plugged in) | recommended | warning *plug in*, recorded plug-in times |
| Wallbox energy counter | recommended | home or away charging, potential calculator |
| Charging sensor | optional | a state of charge that is old while charging is not believed |
| Departure (time or date-time entity) | optional | replaces the learned departure |
| Notify services (comma list) | optional | the warning (for example two phones) |

Per car you set capacity, reserve (km), consumption until the car's own value is learned, and the **wallbox power** (highest
and lowest, for example 11 or 22 kW and 1.4 kW for one phase at 6 A). Nothing assumes a brand.

## How it plans

1. **Need:** the trip of the day (the weekday's learned high value, with *Learn kilometres per weekday*) **plus the reserve**: the
   reserve is left after the trip (default from 0.10). If you want it as before, choose *Least range at the departure* for the car:
   then the reserve is the floor that already contains the trip. Target state of charge = state of charge needed for that range;
   energy = what is missing, with charging losses.
   **Plan with the longest day (from 0.11.0, switch per car, default on):** on, a learned weekday counts with its high value (the
   longest usual day, as before); off, with its usual kilometres, so less is charged for days that are only sometimes long (a longer
   day may then need a charge in between). It acts on the plan in every mode (also the target written into evcc) and only with
   *Learn kilometres per weekday* on. A trip from the calendar with kilometres always counts with its range (kilometres plus 15 %, at
   least the reserve); the switch does not change it.
   **Pre-climatise before the departure (from 0.11.0, experimental, switch per car, default off):** not tested on any real car; only
   for cars for which Home Assistant offers a start action. In the car's settings choose the start action (a button is pressed, a switch,
   climate or input_boolean switched on, a script run, or an action `domain.service` with a target entity), optionally a stop action,
   the minutes before the departure (default 30) and *when*: always (default) or only when cold (outdoor temperature below the
   threshold, default 0 °C; without a known temperature it does not start). The switch *Pre-climatise* turns it on and off at any time,
   the select *Pre-climatise at* (any temperature / only when cold, start value from the settings, then your choice) sits right
   below it, the number *Pre-climatise threshold* (shown only with *only when cold*) changes the threshold. It starts only before a departure from the departure entity or the
   calendar (a learned one only with its own option), while the car is home and plugged in, at most once per departure and never after
   it; a failure (also a timeout of 30 s) is told once, without a second try; an action that is briefly not available is tried again
   until the departure. The stop action runs at most until 30 minutes after the departure and never after the car left. The heating at the plug is a normal load; the guard may still throttle the wallbox.
   **For several days at once (from 0.10):** charging starts only when the battery is below what the next trip needs, and then fills
   for the trips of the next days (setting *Charge for this many days at once*, default 3; 1 = every day on its own), at most up to
   the *everyday limit* (default 80 %; a long trip or the weekly full charge go above). Fewer and larger charges, and nobody has to
   plug in every day: the warning, the promise and the safety check only look at the next trip. **With a solar plant the sun comes
   first:** what the forecast promises for the time the car stands at home between the coming trips **and is usually plugged in**
   (learned from the recorded plug-in times, after about two weeks) is left to the sun; only the rest comes from the grid. Only
   what can be planned is counted. The next trip is always charged in time. Solar power that comes while the car is plugged in is
   always used, with or without a plan: the wallbox's sun mode stays in charge, Plugwhen never limits it. If the charge for
   several days no longer fits before the departure it is cut to what fits; the next trip always comes first.
   **The sun counts only when the car can use it (0.11.0):** only while the car is at home (not on a trip) and usually plugged in
   at that weekday and hour. Until about two weeks of plug-in times are recorded (14 days) no sun is counted at all: the plan is
   made as if there were none (attribute `sun_basis` of the look-ahead: `none`; with a learned habit `plug_times`). Sun that comes
   anyway is still used by the wallbox's sun mode.
   **The plan to the next departure follows the same habit (0.11.0):** the charge plan (windows, latest start, grid share) counts the
   forecast sun only in hours in which the car is usually plugged in. The running plug-in time stays in full (the car stands there
   now), also when its plug state is not known; if the car is not plugged in, the sun counts from now on only as often as the car is
   usually plugged in at that weekday and hour. Without a learned habit only the sun of today counts. The plan thus takes more from
   the grid on a day the car is away by day; sun that comes anyway is still used by the wallbox's sun mode. A failure in the habit
   never stops the plan (then as without a habit). A wallbox with start/stop only plans grid only, as before.
   **One trip ahead (0.11.0):** with *Charge for this many days at once* above 1 and only one trip in those days, a charge that
   starts anyway (the battery below what that trip needs) now fills up to the *limit for several days*. The sun until that
   departure is no longer taken off: the plan to that departure charges it first anyway (before, it counted twice and the car came
   short by about the sun). The next trip stays a must; without any trip nothing is filled; the fill ends near the
   limit or when the car is unplugged, as with several trips. No new setting.
   **Comfort sun first (0.11.0):** only what the next trip needs (must) has the deadline of the next departure and may come from
   the grid. The part above it (comfort, for the days after) belongs to the trip that really needs it: its grid comes at the
   latest sensible time before that trip (counted back in the time the car is at home, at the preferred power, plus 1 hour), before
   that only the sun is planned for it. With only one trip in those days no trip needs it: sun only. If the sun is not enough,
   comfort stays partly uncharged, never below must. The wallbox's next-trip energy and evcc get must (plus a comfort grid part once
   it is due). Without a solar forecast or at a start/stop wallbox nothing changes. Attributes in `ahead`: `deadline`, `grid_from`,
   `sun_first`, `wish_soc`.
   **Sun charging plan (0.11.0):** the view *Week* shows a graphic for the next 3 to 7 days (as many as *days at once*, at least 3):
   per day the usable sun (planned and not used), the rest from the grid and the state of charge at the departure; an orange "!"
   marks a day with much sun that does not reach the car, with the reason below (car mostly away, at home but usually not plugged
   in, no plug-in times learned yet, or a wallbox with start/stop only and no solar mode: there Plugwhen plans grid only). With the
   mode *Via evcc* a line says that evcc charges by its own plan and the bars show what Plugwhen expects. Only shown, no message, no table; without a solar forecast there is no card. The plan
   sensor carries it as `sun_plan`, `sun_plan_chart` and `sun_plan_alt` (not in the recorder). Create the dashboard again.
2. **Sun first:** while the car is at home, the expected solar surplus is used first. It comes from the **solar forecast of the
   Energy dashboard** (any forecast set up there: Forecast.Solar, Solcast, Open-Meteo ...) minus a deduction for the house and a
   home battery (default 0.5 kW). An *availability* sensor (for example an energy community or a tariff signal, attributes
   `schema`, `valid_until`, `forecast`) can be added; per quarter hour the larger value counts.
3. **The rest spread:** what the sun does not cover is spread over the parking time with the **lowest even grid import**: house and
   car are topped up to one common level, quiet quarter hours get more, busy ones less or nothing, never above the peak target.
   Quarter hours where the car would get less than the wallbox minimum are dropped. Without solar only this step remains.
4. **Honest:** if the target cannot be reached by departure the plan says how much is missing.

Why spreading: a wallbox "ready by" at full power charges late and hard (for example 10 kW from 4 to 6 in the morning) and
sets the monthly peak. Spread over the night the same energy needs 2-3 kW.

**Once a week full (from 0.9.2).** Many makers advise charging the battery full now and then (for example so that the shown state
of charge stays right). Per car there is the switch *Once a week full* (default off), the days as a bar
*Mo Tu We Th Fr Sa Su* to tap (one switch per weekday, default Saturday and Sunday; no day ticked means no full charge) and the *Target of the weekly full charge* (default 100 %). With a solar forecast Plugwhen takes the
allowed day still ahead this week with the most sun, without solar the first one. A plan that includes that day gets the higher
target: sun first, the rest from the grid, so that the car really gets full. As always the plan puts the grid part into the quiet
hours before the departure, so the battery does not sit full for long. Without a departure that day the car is full by 8 pm.
Once per week (Monday to Sunday): when the target is reached the normal target counts again until next week.
A change of the days after a full charge opens the week again when a day is ticked in addition or the day of the full charge is
unticked (from 0.10.2); a week stored as done before the update to 0.10.2 stays done, switching the switch off and on opens it. The card
*Settings* shows for which day the full charge is planned.

**Weekend: grid as late as possible (from 0.11.0).** With a solar forecast the plan to the first departure after Sunday midnight
(mostly Monday morning, after a holiday the day it really is) gets a deadline: Plugwhen computes the plan as always and then once more so
that the grid part starts at the earliest at *departure − grid energy / preferred power − 1 hour* (the lower of the car's preferred
power and the planning power, 4 kW by default). Before that the plan takes only the sun. A sunny weekend fills the car without the grid,
a dull one takes the grid only in the night to Monday (example: 13.3 kWh, departure 07:00 → grid from 02:40). A trip on the weekend
comes first: the plan to it is the normal one, after it the deadline counts again. If the late plan cannot reach the target, the normal
one stays; without a forecast, without a known departure in 7 days or after the Monday departure everything is as before. There is no
new setting; the deadline is planning only and carried out in the mode *Direct* (with the mixed mode: Saturday Eco, Sunday Eco and the
base setting next trip, the grid in Default only in the night). evcc gets target and departure as before. The attribute `deadline` of
the charge plan shows the deadline and the latest grid start (`grid_from`): the deadline less the grid energy plus 30 % of the planned
sun (it may not come) at the preferred power, less one hour. A departure from an entity wins here too: a learned departure before it
does not count. Without a known departure the weekly full charge starts on the evening (18:00) before the first ticked day. Known difference: the sun charging plan of the view *Week*
still computes its grid part per day without the deadline and may show "grid" on Saturday although the plan moved it into the night to
Monday.

**Full charge with a deadline and a sun bonus (from 0.11.0).** The weekly full charge now has a deadline: the first known departure
after the last ticked day (example Sa and Su ticked: Monday 07:00), without a departure 8 pm that day. Until then the full target
counts, also across a restart; an earlier departure (say Sunday) keeps it, only a later one drops it. The plan to the deadline is
computed twice as for the weekend: the grid part at the earliest at *deadline − grid energy / preferred power − 1 hour*, before that
only the sun; if the late plan cannot reach the target, the normal one stays. When the weekend and the full charge fall on the same
departure, the full charge counts. In the mixed mode there is also the sun bonus: on a ticked day before the deadline Plugwhen also
switches to the solar mode (for example Eco) in sun quarter hours the plan did not use, when a charging habit is learned, at least
4 kWh of usable sun come today, at least 1 kW of sun is there right now and the battery is still below the target. The bonus never
counts as need and never as next-trip energy; it only takes what the sun brings anyway. No new setting. The card *Settings* shows
"Full charge by Monday 07:00: the sun of the ticked days first, the grid as late as possible.", the attribute `deadline` of the switch
*Once a week full* and of the charge plan (kind `weekly_full`) shows the deadline, the bug report "bis Mo (Sa, So)". The known
difference of the sun charging plan (above) applies here too.

**Sun charging: only sun or sun plus minimum current (from 0.11.0).** The select *Sun charging* per car has *Only sun* (default,
as before) and *Sun plus minimum current*. The second is offered only with a current setting on the wallbox (or with evcc). In the
mode *Direct* the wallbox then charges in its grid mode with its minimum current where it would otherwise charge only with the sun
(good for cars that break off a charge at every pause; under a cloud it takes grid power): at a next-trip or mode-change wallbox in
the planned sun quarter hours (Default instead of Eco), at *Start/stop only* and a switch (no solar mode of their own) with sun
between the windows while something is to be charged. Not where the forecast now is below 1 kW, not when you hold the wallbox's mode
yourself, not at a wallbox two cars use. The switch *Charging current to plan* is not needed for it (the choice is the consent:
Plugwhen sets the current also with that switch off); the current goes back afterwards. Plugwhen switches to the grid mode (or start,
on) only when the minimum current is really on the wallbox; with another value below the maximum there (by hand or by the guard)
Plugwhen writes nothing and stays in the solar mode as with *Only sun* - otherwise the wallbox would charge from the grid with it.
With evcc Plugwhen only gives a hint in *Plan for evcc* (set the loadpoint to Min+PV, or back to PV); it never changes the loadpoint.

**Costs in € (from 0.11.0).** In the connections (*Configure*) you can enter *Energy price per kWh* and *Feed-in tariff per kWh*.
With an energy price the section *Charge plan and wallbox* shows under *Sun share of charging* the costs of the last 8 weeks as bars (grid blue, sun yellow) and the
latest charge below; the sensor *Sun share charging* has them as the attribute `costs` (per charge and per week). The rule is the
same for every mode, from the local charge log: grid kWh times the energy price plus sun kWh times the feed-in tariff (the sun the car
took was not sold). A charge without a sun measurement counts as grid in full. Empty energy price: no costs; empty feed-in tariff:
the sun costs nothing. evcc's own session costs are not read.

**Charge curve from 80 % (from 0.11.0, only written down).** Plugwhen notes per car the mean power it really charges with in the
state-of-charge bands 80–85, 85–90, 90–95 and 95–100 %: energy, time, minutes per percent, number of pieces and charges, phases.
A piece is the time between two changes of the state of charge. It does not count when the power was artificially low (the guard
throttled, Plugwhen's own current, a current below the maximum set by hand, sun or mixed mode, evcc PV) or the data are unclear
(state of charge old, jumping or across a band border, a gap, a pause, a change of phases, a restart, a shared wallbox); such pieces
are counted with their reason (`skipped`, `skipped_why`). You see it in the attribute `charge_curve` of the sensor *Sun share
charging*, gliding over the latest 20 charges. The planning does not use the values yet, and nothing of it is sent.

**Charging current to the planned power (from 0.11.0).** With the switch *Charging current to plan* (per car, default off)
Plugwhen sets the wallbox's current to the power it planned for the quarter hour, in the mode *Direct* and only while it lets the
wallbox charge from the grid itself: with *Mode change* in the grid quarter hours, with *Start/stop only* between start and stop, at a
next-trip wallbox (Wattpilot) only in the grid quarter hours of the mixed mode (Default) - never in Eco and never in next trip, where
the wallbox plans its start with the full current. The current is planned kW · 1000 / (230 V · phases), rounded down, at least 6 A
(the wallbox's minimum), and up to 0.5 kW below the full power simply the maximum; example on three phases: 7.4 kW gives 10 A
(6.9 kW). The phases come from the wallbox's phase sensor, else from the car's charging power and the wallbox's maximum. A list
("6 A", "8 A", ...) gets its next smaller entry. At the window's beginning the current is set first, then the mode or start; at its
end the mode or stop first, then the current back. The guard keeps the last word: Plugwhen does not start when the current is below
the maximum already (the guard holds it), never raises what someone else lowered, and after a change from outside keeps its hands
off until the window ends. It gives back only its own value (at the end, with a pause, *Learn*, *Off*, *Via evcc*, unplugging and
*Charge now*, which first gives the full current back). If the current is still lower then because the guard throttles, Plugwhen
waits (up to 6 hours): the guard gives back to Plugwhen's value, which it took as its original, and once that value stood for one
run (5 minutes) Plugwhen restores its own original. If someone raises the current meanwhile, their value stays. A current clearly
below the maximum that is not Plugwhen's value makes the latest start and the safety check count with its power instead of the full
charging power: set by hand or in the wallbox's app at once, held by the guard only after an hour (a short throttle is in the start
lead). *Ready to
switch?* shows what Plugwhen found and whether it sets it; with several current settings and no linked guard it sets none. The
attribute `current` of the charge plan shows the entity, the value written, the original and the window's end. Not yet checked at a
real wallbox: whether the phases switch automatically at low currents (the power is then lower than planned; the next run plans the
rest again) and how the guard behaves when Plugwhen lowers before its first intervention.

**Safety check before every departure (from 0.9.2).** From three hours before every departure Plugwhen checks every day whether
the car still reaches the promised target. If the planned target fell, the wallbox does not charge although the plan says so, or
time is getting short, Plugwhen switches to "charge now" in the modes *direct* and *evcc* and sends a message with the reason to
the car's notify services; the same message is in Home Assistant's notifications. There is a message only when Plugwhen really
acts, once per departure and reason. "Charge now" ends at the target, at the departure or when the car is unplugged. In the modes *off* and
*learn* Plugwhen does not touch the wallbox; there the warning tells as before when the car will not be ready.

## Plug-in times

Home Assistant keeps the history of a plug sensor only for a few days and binary sensors have no long-term statistics, so
Plugwhen writes the plug-in and unplug times down itself (about a year; the first start takes what the recorder still has).
The sensor *Ready for departure* shows them in the attribute `plugging`: plug-ins and nights plugged in over four weeks, the
typical plug-in and unplug time. **Nobody has to plug in every day:** the warning *plug in* only comes when the reserve would
not last until the next departure.

## The warning

*Ready for departure* is `ready`, or what to do: `plug_in`, `low` (plug state unknown), `too_late` (not enough time even at
full power), `not_reachable`, or `unknown` (no fresh state of charge). From a chosen evening hour on (earlier for a departure
within 12 hours), once per departure and kind, to every notify service set. A car known not to be plugged in that was warned
during the day gets one reminder from the evening hour on; with `not_reachable` and `too_late` it asks to plug in all the
same (Plugwhen charges as much as it can). German and English texts.

**Car on the road or away from home (since 0.10.3).** Plugwhen does not know where the car is. If the field *Location or phone at home*
names the car's `device_tracker` (or your phone, a person), that counts. Without it Plugwhen goes by the plug and the odometer: unplugged
and the odometer at least 1 km above the one at the last plug-in means the car was driven, and it counts as away **until it is plugged in
again** (on the road while the odometer still changes). The card *What to do today* then says "The car is on the road" or "The car is not
at home" instead of asking to plug in, followed by when to plug in after coming back. The reminders wait only when a location signal says
so: if the field *Location or phone at home* says "not home", "Please plug in" and the evening reminder wait until you are home. If "on
the road" rests on the odometer alone, they come as before (the car may be parked at home unplugged). "Too late" and "not reachable"
always come. Without a plug sensor (and without evcc) or without an odometer nothing changes. A
restart during the trip keeps the state. **The charge planning and the switching of the wallbox and its next-trip mode do not change.**
The sensor *Charge plan* shows it in the attribute `car_location` (`home`, `away`, `driving` or empty, with the source `plug`, `presence`
or `odometer`).

## Potential calculator

Sensor *Potential of spreading the charging* and service `plugwhen.calculate_potential` (administrators): it replays your own
history (90 days of grid import counter, wallbox counter and odometer) with four ways of charging and compares the highest
quarter hour per month, the demand charge and how often the car would not have been ready:

| Way of charging | What it means |
|---|---|
| as it was | what really happened |
| peak guard only | as it was, but every quarter hour held below the guard's limit (only when the guard is chosen) |
| wallbox ready-by, low current | the wallbox's own "ready by" at 4.1 kW |
| spread | Plugwhen's way: the energy evenly over the parking window |

The parking window is the real one when plug-in times are recorded, otherwise "plugged in from arrival".
Result: *worth it*, *setting is enough* (the wallbox's own function gets almost the same without missing the
departure), *little* (less than 1 kW difference), *too little data* (fewer than 14 days or 5 sessions) or *data missing*.

**Prices.** Monthly cost = (peak up to the threshold x price up to the threshold + rest above x price above) / 12; per year =
the average of the months x 12. The peak of a month = the highest hour of the house plus 0.7 kW (how far a quarter hour lies
above its hourly mean) plus the car in that way of charging. The prices come from the Plugwhen settings (demand charge per kW and
year up to the threshold, above it, the threshold; 0 = one price) or, if empty, from the chosen peak guard. **Without any prices
only kW are shown**; the verdict still works because it depends on kW. It is an estimate from hourly values, not a bill.

## Trips from a calendar, stock

**Why?** Plugwhen learns your typical week. A trip that does not fit (a long drive on a Saturday, a holiday) it cannot foresee.
Put it in the calendar and the car is still ready in time.

- **Calendar with trips** (per car, optional): every event in a calendar of Home Assistant is a trip. Start = departure. Kilometres written
  in the title or description ("Linz 200 km") win; otherwise the route from home to the event's location via the **Waze travel time**
  integration (switch, default off; add the integration once, no account; home and destination go to Waze), there and back unless it says
  "one way". Range at departure = kilometres plus 15 %, at least the reserve. The trip replaces the learned departure of its day.
- **Stock** (per car, minimum state of charge, default off): Plugwhen never plans below it, for unplanned trips.

## With evcc (optional)

- evcc is **optional** and only **read**, through its address (evcc may run anywhere on the network). The address comes from the
  quarter-hour peak guard or is entered in Plugwhen's settings; an evcc on the same machine (add-on) is suggested. A **password** for
  evcc is always entered in Plugwhen itself: Plugwhen never reads a password stored by another integration (the guard included).
- Odometer and state of charge stay the car's own sensors: Plugwhen cannot calculate without them (evcc usually asks the car only
  while it is plugged in, so it cannot tell the kilometres per day).
- Adding a vehicle offers evcc's cars (the one at a loadpoint first) and fills in name, capacity and the charging power of the loadpoint.
  Plugged in and charging come from evcc as long as no sensor is set for them; a sensor always wins.
- Card **Plan for evcc**: the plan Plugwhen would write into evcc for the **first departure that needs charging** (from the look-ahead,
  so early, e.g. "34 % by Friday 07:00" already on Monday, and adjusted as things change), plus **repeating plans per weekday** from the
  learned week (evcc's `repeatingPlans`, equal times and targets grouped), each next to what evcc has now and whether they are the same. Notes from the car's loadpoint (only read, Plugwhen changes
  nothing there): ⚠️ when the loadpoint is *off* in evcc (the plan does not charge) or a charge limit in evcc or in the car is below the
  target (the charge stops there), and evcc's planned start next to the latest grid start Plugwhen counts on. Nothing is written yet (learn mode). A plan set in evcc by hand that differs is shown as
  your own plan, which Plugwhen would never overwrite. **Without evcc** Plugwhen will switch the wallbox itself later; in learn mode
  *Would switch* shows what it would do.
- **Mode "Via evcc"** (per car, next to off and learn, only for a car linked to evcc; kept over a restart; only one ever switches, evcc or later Plugwhen directly, you choose): the plan for the first needed departure is written into evcc and kept up to date;
  only plans Plugwhen wrote itself are changed, a plan set in evcc by hand is never touched.
- Card **Where the data comes from**: for every value whether it is a sensor, evcc or learned, the evcc connection, and what the car
  was set up with (guard, evcc, by hand).
- Several cars: each car has its own plan and its own proposal for evcc. Two cars sharing one wallbox are not planned together yet.

## Together with the quarter-hour peak guard

Both stay fully usable alone. Choosing the other integration in the settings is enough, no entities have to be picked:

- Plugwhen reads the guard's **load forecast** (expected import and peak target), its grid counter, prices and limit. These follow the
  guard: change the limit there and Plugwhen uses it at once.
- **Little to set:** if the guard is installed when Plugwhen is set up, it is connected right away. Adding a vehicle fills in the form
  with what the guard knows about the car and the wallbox (name, state of charge, capacity, charging power, plug sensor, notification, plus
  the odometer and energy counter on the same device). These are copied once, so Plugwhen keeps working if the guard is removed later.
  The departure is not taken over on purpose: a fixed departure time of the wallbox would replace the learned departures.
- The guard reads Plugwhen's **charge plans** (attribute `windows`) into its forecast and, from version 0.14, shows them on its
  dashboard instead of its own plan.
- **The guard always has the last word:** if a peak would come anyway, it throttles as usual. Plugwhen compares what really
  arrived with its plan and spreads the rest again.

## Dashboard

Service **Create dashboard** (`plugwhen.create_dashboard`, administrators) builds the dashboard with the entities of *your*
installation, all vehicles, in German or English and in your currency: next departure, charge plan (where the power comes from),
potential with the comparison table, plug-in times, settings and the learned week. Only standard cards.
**How to use it:** Developer tools → Actions → *Create dashboard*, copy the whole response (or the YAML from the notification). Then
Settings → Dashboards → Add dashboard, open it, three dots → Edit → three dots → Raw configuration editor, paste, save. The service
**never writes into an existing dashboard**. Create it again after adding a vehicle.

**Colour scheme of the graphics (from 0.10.2).** The graphics of the dashboard are images and cannot follow the theme of Home
Assistant. Settings → Devices & services → Plugwhen → *Configure* (the connections) → *Colour scheme of the graphics*:

| Choice | For | Text |
|---|---|---|
| Mid tones (default) | light and dark themes | the colours as before: existing installations look unchanged |
| Dark theme | a dark theme | light text, contrast at least 4.5:1 on a dark card |
| Light theme | a light theme | dark text, contrast at least 4.5:1 on a white card |

Status colours (green, blue, yellow, red), the accent and the alt texts stay the same in every scheme. In *Dark theme* and *Light
theme* the status chips are drawn saturated. The sensors draw the graphics anew right after saving; the dashboard does not need
to be created again (the cards only show the graphics of the sensors).

## Honest numbers: what is learned instead of set

Every number that depends on the house or the car has a default that works everywhere, and Plugwhen replaces it with a learned
value as soon as there is enough data (daily, in the background; the dashboard says which one is in use):

| Number | Default | Learned from |
|---|---|---|
| departure the plan aims at | learned median hour | the **early** departure (20th percentile of the weekday's first trips): a car ready at the median is late on about half of the early days |
| preferred lowest charging power | 4 kW (setting per car) | the plan spreads no flatter than this; the car's charger wastes more below a few kW; down to the minimum only if the energy does not fit |
| charging losses | 10 % | days with home charging only: rise of the state of charge x capacity against the wallbox energy (clamped 2 to 25 %) |
| deduction from the solar forecast | 0.5 kW | the night-time base load (median of the hours 1 to 5 of the grid import counter); a setting overrides it |
| quarter-hour add of the potential calculator | 0.7 kW | the 5-minute statistics of the grid import of the chosen peak guard, **for the house alone** (hours in which the wallbox delivered nothing) and **by load level** (quiet, medium, high hours): highest quarter hour above its hour's mean, 80th percentile; a level needs 12 hours, until then 0.7 kW applies there; the hours are collected for good |
| accuracy of the solar forecast | 1.0 | predicted against measured solar energy per day (the Energy dashboard's production statistic), median ratio of the last 30 days, 0.5 to 1.5; the plan uses the scaled forecast |
| effective capacity (from 0.10.3) | rated capacity / efficiency | the single charges of the last 30 days (see below) |

### Efficiency and effective capacity (from 0.10.3)

Plugwhen computes the energy from the wallbox as: missing percentage points x battery size / factor. The factor is the ratio of
"rise of the state of charge x battery size" to "energy from the wallbox".

- **Factor up to 1 = efficiency.** As before: on at least 5 days with home charging only the ratio lies between 0.6 and 1.02; the
  median counts (clamped to 0.75 .. 0.98). The dashboard shows the charging loss as "measured". This holds only when the single
  charges do not lie steadily above 1 (next point): the single charges are more exact than the days, on small charges the hourly
  means lose part of the rise.
- **Factor above 1 = effective capacity.** In some cars rated capacity and state of charge do not fit together: the wallbox delivers
  clearly less per percentage point than the rated capacity suggests (example: 0.54 instead of 0.74 kWh per point at 66 kWh). Up
  to 0.10.2 such charges counted as "charged elsewhere", nothing was learned, and plan and next-trip energy were about 35 % too
  high. Now: with at least 5 charges above 1.02 (up to 1.6) in the last 30 days, very steady (quartile distance at most 10 % of the
  median), and at most a third as many in the normal range, the median of these charges is the factor. It is counted per charge
  (from the hourly statistics: state of charge before the charge against the highest value in the two hours after it), not per
  day - a charge across midnight would otherwise be split into two odd halves.
- **What "above 1" means:** 1.22 means the car needs 66 / 1.22 = 54 kWh from the wallbox per 100 %. It is no gain: the real
  charging loss stays unknown, the dashboard keeps showing it as the default. Whether the battery is smaller or the car's state
  of charge works that way does not matter for the planning.
- **Safeguards:** the value rises at most 3 % per hour (it gets there in about half a day, after a restart it goes on from where
  it was) but falls at once. The energy per point never goes below 60 % of the rated calculation. The factor is used only when the
  consumption is learned from your own trips (then points, kilometres and wallbox energy fit together); with a typed-in or the
  fleet consumption Plugwhen keeps planning with the rated capacity, to be safe. Target state of charge, reserve, the minimum
  charge of the next trip and the safety check before the departure are unchanged: if the car charges worse after all, every run
  plans again from the real state of charge.
- **How to see it:** on the sensor *Energy to charge* the attributes `efficiency_kind` (`learned`, `learned_capacity` or
  `default`), `energy_per_pct_kwh` (wallbox kWh per percentage point the plan uses), `energy_per_pct_rated_kwh` (the same from the
  rated calculation), `capacity_factor`, `capacity_effective_kwh` and `efficiency_note`, e.g. "Plugwhen learned that your car
  needs about 0.54 kWh from the wallbox per percentage point (instead of 0.74 from the rated capacity)." In the timeline of the
  *Today* card the charge says "learned: 0.54 kWh per point" instead of a loss. No need to create the dashboard again.
- **The rated capacity stays** as you set it (the car's settings); Plugwhen does not change it and only shows the learned value
  next to it.

## Looking ahead: when must I charge at the latest?

The plan reaches the next departure; on the same day it is often too late. The **look-ahead** goes up to **fourteen days and ten
departures** ahead and answers, **for normal behaviour** (the learned trips): *until when does the charge last, and by when must
charging start at the latest?* For every departure it works out the energy that is missing (the car must leave with at least the range
the need asks for, after each trip it has used the expected energy) and the **latest start**: the departure minus the time needed
at the preferred power and at full power.

- **Charge ahead with the sun** (with a solar forecast, e.g. of the Energy dashboard): sun that is left over in an earlier window (for
  example the weekend) is used for the grid energy of a later departure (for example Wednesday), as far as the battery stays below
  80 % and the sun lasts. Example: *Saturday 10 to 13 h, 14 kWh, replaces grid energy before Wednesday 07:00.* The chart *The next
  departures* shows where the energy of each departure comes from: sun in the same window (yellow), sun charged ahead (orange), grid (blue); grey = grid, but the window lies beyond the end of the solar forecast, so the sun is not known yet.
- **A heads-up on the evening before:** from the evening hour of the warning on, Plugwhen tells you that **tomorrow** charging will be
  needed (with the latest start) or that charging ahead with the sun pays tomorrow. Once per day and kind. Charging that has to happen
  today is the job of the plug-in warning.
- **Sun windows:** a strip chart for the next five days: grey where the car is expected at home (red tick = departure), yellow where the
  sun delivers power in that time, an **orange frame where plugging in pays** (it covers a need or replaces grid energy before a later
  departure). Below it: *Best: Sat 10:00-13:00, up to 12 kWh.* Sun without a need is shown without a frame. Without a solar forecast the
  chart says so; nothing else in Plugwhen needs a plant. A recommendation only, nothing is switched. The data is in the attribute
  `sun_windows` (and `best_sun_window`) of the look-ahead.
- **Without a solar plant** nothing is pre-charged; the look-ahead then only says what each departure needs from the grid and by when.
- It **recommends only; nothing is switched.** Assumptions are open: the time the car is away follows from the length of the trip (3 h
  plus 1 h per 12 km, 3 to 10 h) until it is learned from the plug-in times; the trips are the typical ones. The solar forecast reaches as
  far as the forecast provider delivers it, beyond that the look-ahead counts on the grid.
- The plan chart shows the latest start at full power as a dashed line.

## When do you charge? (the charging habit)

Sensor **Charging habit** (the share of the energy charged at night, 20 to 7 h, over the last 90 days) and a chart per weekday: the
energy on an average Monday, Tuesday and so on, **during the day (9 to 17 h)**, **at night** and in between. It needs only the
energy counter of the wallbox, no solar plant, and it does not judge (with a night tariff, night charging is what you want). It shows where charging could
move: a weekday with much night charging is where grid energy and peaks come from. Fewer than 28 days of data give *too little data*.

## Does the learning help? (a check on your own history)

Sensor **Does learning help?** (and a card with two charts in the dashboard). It walks through the history of *your* car day by day,
and on each day the model only knows the days before it. Two questions:

- **Would the range have been enough?** With the fixed reserve alone (what a car without learning would keep) and with the reserve lifted
  by what was learned for that weekday (the larger of the reserve and the weekday's 80th percentile). Two bars show the share of days.
- **Would the car have been ready in time?** A plan that finishes at the usual (median) departure against one that finishes at the early
  departure (20th percentile), as two bars and then per weekday for the early plan. Real departures vary, so the useful number is not
  "guessed to the hour" but "ready in time"; that is why the plan aims at the early departure.

Verdict: **learning helps** (at least 5 percentage points more days covered), **helps with departure** (the kilometres hardly help,
but the early plan is ready in time on at least 10 points more days than the median plan), **reserve is enough** (less than 2 points: the reserve alone
does it, the learned value costs nothing but brings little), **little difference**, or **too little data** (fewer than 21 days could be
checked). Days without kilometres are not counted. On the author's car the reserve alone covers about 88 % of the days and with the
learned value about 90 %; the departure hour is what the history helps most with.

The learn mode card has a second chart: per day, the hours in which the plan and the wallbox agreed (green) and the hours in which they
differed (red).

## Learn mode

Per car the select *Mode* has the settings **Off**, **Learn** (default), **Via evcc** (only for a car linked to evcc) and **Direct**
(see below, only once *Ready to switch?* is green). The last choice is kept over a restart. In **Learn** mode Plugwhen **switches nothing**. It only works out, for every moment, what it *would* do and writes it down:

- the sensor **Would switch** says `charge`, `pause` or `none` (no decision), with the reason (in a planned window, waiting for the next
  window, the plan is done, the target is tight so as much as possible at once, state of charge unknown, car not plugged in, nothing
  needed), when it expects the decision to change, and the planned power;
- a **journal** of the last decisions (only changes are written down);
- a **comparison with reality** per day (kept for 60 days), if you set the *charging* entity and/or the *wallbox energy counter*: how long
  the decision and the wallbox agreed, how many hours the wallbox charged although Plugwhen would have paused, and how much energy came in
  those hours, and the other way round. Example: *would have paused 3 h, but 9 kWh came in*.

Unknown things are never decisions: unknown state of charge, car not plugged in, nothing to charge, no departure give *no decision* and
the wallbox keeps doing what it does. A target that cannot be reached by departure gives `charge` at once (never wait when time is short).

This is the evidence on which the mode **Direct** is offered: only when the comparison shows that Plugwhen's decisions would have been
right for several days. The dashboard has a *Learn mode* card with the decision, the comparison of the last 7 days and the journal.

## Ready to switch?

At the top of the overview each car has a checklist of when Plugwhen may switch the wallbox **itself** (mode *Direct*): trips learned on
every weekday the car is used (at least 3 examples), **7 days with a comparison** in learn mode (days on which it would charge or pause),
**at least 80 % decided like reality** and, with a solar plant, **5 days of checked solar forecast**. With an approximate date. When all
is met, a message comes once. Until then Plugwhen plans and warns, and in the mode *Via evcc* evcc charges according to the plan.

**A wallbox with its own next-trip mode** (Wattpilot *Next Trip*, shown as *the next-trip mode of the wallbox*; since 0.10.2): the
wallbox decides itself when it charges, so comparing Plugwhen's decision with its charging would measure the wallbox, not the plan.
Instead of *Days with a comparison* and *Decided the same* the checklist has **Departures measured** (at least 7 in the last 30 days) and
**Target reached at departure**: at least 80 % of these departures left with the planned target minus 3 percentage points or more.
While there are fewer than 7 the card shows "6 of 7 departures", then the share ("83 % · min. 80 %"). A departure is the first unplugging
after 03:00 of a day, with the state of charge read then and the target the plan charged to for it. A departure without a planned charge
(the car was full enough) or without a state of charge does not count; nothing is estimated. The values are kept in the local log only
(never sent); departures before 0.10.2 are not rebuilt, the count starts with the update. The expected date counts one departure per
weekday the car is driven.

**What this check measures in learn mode (described here since 0.10.3):** in learn mode Plugwhen writes **nothing** into the Wattpilot - no
departure time, no energy, no mode. The wallbox charges by **your own** next-trip settings (or its Eco/default mode), not by Plugwhen's plan.
*Target reached at departure* therefore compares what your settings really put into the car with the target Plugwhen would have planned
for that departure. If you charge full yourself or "ahead" to more, that counts against this planned target: charged higher is reached,
charged less (for example because your next-trip energy was smaller than Plugwhen's need) is not. Green means: with your settings so far
the car was often enough as full as Plugwhen would have planned - not that Plugwhen has already controlled the Wattpilot well. Two special
cases since 0.10.3: if you plug in again soon after unplugging (within 30 minutes, for example the car moved at 05:00), only the next
unplugging of that day counts as the departure. If two cars share one plug sensor, the unplugging counts only for the car whose state of
charge rose by at least 1 percentage point meanwhile; the other one gets no departure (and no failure). At a shared sensor a departure
after which the car did not charge at all does not count either.

## Mode "Direct": Plugwhen controls the wallbox

Offered only when *Ready to switch?* is green **and** the wallbox can be controlled. Plugwhen finds out from the device of the wallbox
what it can do (the card *Ready to switch?* shows it):

- **Departure mode of the wallbox** (for example Fronius Wattpilot "Next Trip"): Plugwhen only enters the departure time and the energy
  and switches to this mode when charging is needed for a departure in the next 24 hours. The wallbox still uses the sun first and
  charges the rest in time. Afterwards Plugwhen sets the wallbox to its solar mode (for example Eco). What exactly is written: see below.
- **Mode change** (charging mode with a solar and a grid mode): grid mode in the planned grid windows, otherwise back.
- **Start/stop only:** start at the beginning, stop at the end of a planned grid window. Without a solar mode the wallbox cannot charge
  with the sun on purpose, so Plugwhen plans no sun here, only grid (0.11.0).
- **Switch on/off (generic wallbox, 0.11.0):** a switch on the wallbox's device with a name like *laden*, *charging*, *allow*,
  *Freigabe* or *enable* (never a lock, a phase switch, a light or an LED). On in the planned grid quarter hours and in the safety
  net, otherwise off. Like *Start/stop only* without a solar mode: Plugwhen plans grid only. A wallbox without a device of its own
  (template, Shelly, an `input_boolean`) can be chosen by hand at the car: *Wallbox switch* (switch, input_boolean) and *Charging
  current* (number, input_number or a list in A). What is chosen there wins over what Plugwhen finds on the device. *Ready to
  switch?* shows the switch, so check it before you choose *Direct*. With *Charging current to plan* the current is set before
  switching on and given back after switching off, as with start/stop. Stopping with 0 A exists only for the wallbox driven by
  services (next point).
- **Wallbox driven by services (0.11.0, experimental):** for a wallbox without a charging current entity that is driven by
  actions (services) only, for example a KEBA P20/P30 through the keba integration (`keba.set_current` with the field `current`,
  `keba.enable`, `keba.disable`; the compatibility list says which boxes are known). At the car you enter: *Wallbox service for the
  charging current* (`domain.service`) and its *field* (default `current`), optional *Service to start* and *Service to stop* (only
  both together; without them the *Wallbox switch* stops, or without it 0 A), the *Sensor set current*, the range (default 6 to 16 A)
  and for a box with a failsafe *send again every* (shorter than the failsafe time) and the *fallback current*. The type *Service*
  then wins over everything Plugwhen finds on the device. In *Direct*: stopped outside the planned grid quarter hours, started in
  them, with *Charging current to plan* the current to the planned power first (rounded down, inside the range), at the end the stop
  first, then the current back; the safety net before the departure as for start/stop, grid only in the plan. **Checked at the
  sensor, not at the answer of the action:** when the box does not show a command after 30 seconds (start and stop: at the charging
  state, after 90 and 60 seconds), Plugwhen sends it once more, then a message (logbook, log, notification) and no further try.
  Without the sensor the current is not set (start and stop only). While Plugwhen holds a current it sends it again at the set
  interval; when the box falls back to its fallback current anyway, its own value goes out again once per intervention. A value set
  by hand or by the guard stays: Plugwhen leaves it until the window ends and gives back only its own. With the quarter-hour peak
  guard linked a lower value always counts as the guard's throttle, and a start that does not show is only reported, never sent
  again (the guard may have paused the box). With the guard linked Plugwhen never repeats a current over its throttle: no
  repetition while the box shows less than Plugwhen's value, also in the first 30 seconds after a change; with 0 A as the stop and
  no sensor Plugwhen cannot see a throttle, so its start current is repeated only while the guard's status says it does not
  intervene at this box (an observing, paused or locked guard never does; an older guard without that status: not repeated, one
  notification after about 5 minutes, closed when the status can be read again). *Learn*, *Off*, *Pause* and removing
  give back: the current from before the intervention, a stop of Plugwhen's with the start service (with 0 A the current from
  before; when it is not known - no sensor, or it showed 0 A - and the box stands at Plugwhen's 0 A, the maximum of the range, so
  a box never stays at Plugwhen's 0 A; a box Plugwhen had started gets nothing without a value from before, and with the guard
  linked and no sensor nothing at all, as the guard may have throttled it; a value set by someone else meanwhile stays). If the
  give-back fails, a notification says so once (closed when it works) and Plugwhen keeps trying. The box is matched to the
  guard's device by its current service only. A
  reload or restart gives nothing back; while Home Assistant is not running nothing is repeated, a box with a failsafe falls back to
  its fallback current then (after the start Plugwhen sends its value once more).
  **KEBA (not tested):** whether the sensor *set current* of the keba integration shows the current sent (the library sends it as
  `currtime`) is not confirmed; if the box reports commands as *not taken* although it charges, leave the sensor empty (then
  Plugwhen sets no current to plan, only start and stop). With the guard at the same KEBA, enter the start and stop services
  (`keba.enable`/`keba.disable`) in Plugwhen instead of 0 A as the stop, otherwise the box's current changes between Plugwhen's
  0 A and the guard's value (e.g. 8 A); the guard's documentation also says to leave its field *Set charging current* empty for
  KEBA for now.
  Not tested on a real wallbox; open are the reaction time of the box and whether `enable` charges without an authorisation (RFID).
- **Calm and safe for *Mode change* and *Start/stop only* too (0.11.0):** the same core as the mixed mode, without a switch. A change
  waits at least 10 minutes after the last one (from grid back to solar 30 minutes), a running grid window ends at its end or as soon
  as the energy planned for it is in (wallbox counter, else the state of charge), and right after every quarter-hour border
  Plugwhen runs once more. From the latest start (the energy at the full power of the wallbox before the real departure, less 20
  minutes) or when the plan cannot make it any more, the wallbox charges from the grid (grid mode, or start) and does not go back to
  the solar mode in between (safety net). It is computed for the energy of the next departure, not the whole wish of charging for
  several days, and with the start lead when the guard will throttle (as for next trip). Once that energy is in (the need, else the
  wallbox counter) the safety net ends and the plan's windows count again. Without a state of charge (unknown or stale) there is no
  safety net, as in 0.10.2. A gap of the state of charge under 10 minutes changes nothing, and a safety net that runs already goes
  on without it until the wallbox counter shows its energy. Unlike next trip this safety net needs Home Assistant
  running: without a departure mode in the wallbox nothing keeps going on its own. Only at a wallbox one car uses; two cars at one
  wallbox switch by the quarter hour as before.

Plugwhen only changes back what it set itself. If you change the wallbox yourself in between, Plugwhen leaves it alone until the
next departure; only the safety check ("charge now") still steps in. While the wallbox is not reachable, Plugwhen waits and
forgets nothing.

**The mode decides who controls, and sets the wallbox accordingly:** *Direct* sets the wallbox to its solar mode (for example Eco) as the
basic setting; evcc may then only **read** this wallbox (or not be there at all), because "Off" in evcc means "charging blocked", not
"evcc keeps out". If evcc controls the wallbox, *Via evcc* is the right mode; it sets the wallbox to its grid mode (for example Default)
and lets evcc control. *Off* and *Learn* give everything back. For trying it out, *Direct* can be **released early** in the settings,
before *Ready to switch?* is green.

### What *Direct* writes and switches at a wallbox with a next-trip mode

This applies when Plugwhen finds on the wallbox's device a charging mode with a next-trip and a solar option (for example "Next Trip" and
"Eco"), a time for the departure and an energy in Wh or kWh (for example the Fronius Wattpilot). Plugwhen looks at it in every run: every
five minutes, shortly after a change of the state of charge, the plug, charging or the departure, and right after a changed setting.

1. **When something is entered:** only when at least 0.5 kWh from the wallbox are missing for the next departure **and** that departure
   lies within the next 24 hours (the next-trip mode knows only a time of day, no date). The departure is the planned one; with "charge the
   evening before" the earlier departure it charges by. The energy is the whole need of the plan (wallbox energy including the charging
   loss; for a charge for several days that does not quite fit, the whole wish - the wallbox charges as much as it can).
2. **What is written:** the departure time (hour and minute) into the time entity and the energy (in kWh rounded to 0.1, or in Wh) into
   the energy entity. If the same value is there already, nothing is written. The energy is **not** written again when the new value is
   explained by the charging since the last write alone (less than 1.5 kWh difference) - every new value makes the Wattpilot stop and plan
   again - and never below what this charge has delivered already (the wallbox would take it as done and stop). If the state of charge is
   gone only for a moment (under 10 minutes), everything stays as it is.
3. **What is switched:** then the charging mode to the next-trip mode (for example "Next Trip"). From then on the wallbox decides itself
   when to charge; it still uses the sun first.
4. **Without a departure with a need in the next 24 hours:** the charging mode to the solar mode (for example "Eco") as the basic
   setting. Time and energy are **not** reset; they stay on the wallbox and are written anew for the next departure with a need (Plugwhen
   forgets what it wrote last). An evcc mode Plugwhen set earlier is given back.
5. **Your changes:** Plugwhen sets the charging mode the first time whatever was set before, and remembers the old value. If you change the
   mode yourself afterwards, Plugwhen leaves it alone until the next departure (24 hours without a known departure). While the wallbox is
   not reachable nothing is written and nothing is forgotten.
6. **Safety check** (only when the wallbox also has a grid mode): from three hours before the departure, while the car is plugged in,
   Plugwhen compares the highest target planned for this departure with the state of charge. If at least 0.5 kWh are still missing and the
   planned target fell more than 2 percentage points below it (the wallbox got too little energy), or the wallbox does not charge and at
   least 80 % of what still fits at full power until the departure is missing (if it already charges in its next-trip or grid mode, only the
   fallen target counts), Plugwhen sets the charging mode to the grid mode (for example "Default") - also against your own change - and
   sends a message (also as a Home Assistant notification). "Charge now" ends at the target (1 percentage point margin), at the departure or
   when unplugged; the next run then sets the next-trip or solar mode again. A planned window without charging is no stall with a next-trip
   mode, because the wallbox starts late on purpose.
7. **Back to *Learn* or *Off*:** Plugwhen sets the charging mode back to the value it had before Plugwhen - only if Plugwhen's value is
   still there. Time and energy stay as they were written last.
8. **Start lead for an expected throttling (0.11.0):** the wallbox plans its start with its full power. If the quarter-hour peak guard
   will hold it lower (its target after the house load and, with *Throttle ahead by forecast*, the reserve in its risk quarter hours),
   Plugwhen writes the departure time earlier by a lead, so the wallbox starts early enough; the energy stays the same and the wallbox
   stops by itself when it is done. The lead is the extra time at the expected mean power (plus 10 %), at most 3 hours, every day. Only
   when the guard is chosen in the connections, its mode is *active*, it is not paused, the switch *Throttle ahead by forecast* is on and
   the plan takes energy from the grid; otherwise, in a pause and with lead 0 the real departure is written. Only written while the car
   does not charge yet: a running charge in next trip keeps its time (until unplugged; while the car charges in the solar or grid
   mode of the mixed mode, the lead keeps following), and a moved time is never in the past (then the real departure).
   The dashboard shows "Start {n} min earlier because throttling is expected" (*Today* and the plan), the plan sensor the attributes
   `throttle_lead_min`, `p_eff_kw`, `throttle_reason` and `throttle_source`; no message is sent. The mode *Via evcc* is not changed.
   **Where the reserve comes from:** a guard with its own reserve plan (attribute `reserve_plan` of its status sensor) gives the target
   and the reserve per quarter hour; Plugwhen takes the power per quarter hour as the wallbox maximum or the guard's target less the
   house load and that reserve, whichever is lower (`throttle_source` *plan*). An empty plan (the guard does not throttle ahead, for
   example in its pause) means no throttling expected: lead 0. A quarter hour the plan does not hold takes the last target known from
   the plan without a reserve. An older guard without the plan, or a plan computed more than an hour ago: the estimate from its risk
   windows as before (`throttle_source` *estimate*).
9. **Mixed mode (0.11.0, switch *Mixed mode* per car, default on):** instead of the next-trip mode for the whole time before a
   departure, Plugwhen follows its plan quarter hour by quarter hour: the sun quarter hours in the solar mode (for example Eco), the grid
   quarter hours in the grid mode (for example Default), and the next-trip mode in between (the base setting) and as the safety net from
   the latest start on: 20 minutes before the time the energy needs at full power before the departure the wallbox was given (with the
   start lead), or before the start the wallbox is expected at by itself (learned), whichever is earlier. Time and energy are written at
   once as before (2.), so the safety net is ready. Once the next-trip mode was switched on for a departure (the latest start, a plan that
   cannot make it, or the wallbox charges in next trip by itself), it stays until that departure or the unplugging. A charge with
   the sun's surplus in Plugwhen's base setting (a gap between sun windows) does not count: the mixed mode goes on and the start lead
   keeps being updated (unless the latest start is less than an hour away); once the departure has
   passed and the car is still plugged in, Plugwhen plans quarter hour by quarter hour again. A change between solar,
   grid and base waits 10 minutes after Plugwhen's last switch (clouds; from grid back to solar 30 minutes), and a running window ends
   at its end, but a grid quarter hour ends a sun window at once, and a grid window ends as soon as the energy planned for it is in
   (wallbox counter, else the state of charge); at the quarter-hour border Plugwhen runs once more (2 seconds after it). In the mixed mode the safety check
   "time tight" only steps in when the energy no longer suffices even from the latest start. Your own change of the mode, a pause, *Learn*, *Off* and *Via evcc* work as before; a wallbox
   two cars use stays in next trip. The safety check counts the wallbox as "deciding itself" only while it is in next trip, and a window
   without charging counts as a stall only while Plugwhen holds the wallbox in the grid mode (a cloud in the sun is normal, and in the
   waiting time after a change the wallbox is still in the solar mode). Shown on *Today* and at the plan
   ("Sun: Eco until 15:00", "Grid in Default from 02:15", "Safety net Next Trip from 04:00") and as the attribute `mix` of *Charge plan*;
   no message. Switch it off and the wallbox is in next trip for the whole time again, as before. **Not yet checked at a real Wattpilot:**
   whether it keeps counting the next-trip energy after a part of the charge in Default, and whether switching Eco - next trip - Eco makes it
   start the session anew.

**With evcc, evcc controls; without evcc, Plugwhen does.** A car linked to an evcc vehicle gets the mode *Via evcc*, a car without that
link gets *Direct*. Never both. To test *Direct*, remove the evcc link of the car. The peak guard still has the last word.

## Pause and Charge now (0.11.0)

**Where are the messages?** Every Plugwhen message (warnings, reminders, pause, "Charge done") is in the card *Latest messages* (the last 10) and in the Home Assistant *Logbook* (entry "Plugwhen · car"), even if you swiped it away on the phone.

**The timeline:** the card *Latest messages* shows them as a vertical timeline, newest on top: a coloured dot per message (heads-up orange, reminder yellow, safety red, charge done green, pause blue, learn mode and notes grey), the time, the text cut to two lines and a separator per day. *Charge done* shows a small bar sun against grid and a pause its duration, only when the message says so. The full texts are the alternative text of the graphic. Without a message the card is hidden. Create the dashboard again after the update.


**Guests or a party: how do I pause Plugwhen?** Choose a time at *Pause* (settings of the dashboard, 1 to 24 hours). Plugwhen then
switches nothing and gives back what it set itself; with evcc set up it also gives back its plan and loadpoint mode, and evcc charges by
its own settings. The mode stays, the plan is only shown, reminders rest. At the end Plugwhen goes on as before by itself; *off* ends it
earlier. With the quarter-hour peak guard installed and *Link pause with Guard* on, the guard pauses at the same time (and the other way
round). If the pause reaches over the latest start of a departure that still needs energy, you get one message with the departure and
the missing energy (also for a pause taken over from the guard): during the pause Plugwhen also gives next trip back and checks
nothing, so end it earlier if the car is to be charged by then.

**What does Charge now do?** The button per car charges at once at full power up to the target (at least the everyday limit, or the
plan's higher target) or until the car is unplugged, then Plugwhen goes back to the plan. It works in the modes *Direct* and *Via evcc*;
in *Learn* and *Off* Plugwhen does not switch and only says so. With *Message: charge done* on, a message tells the energy, the sun share
and the battery after each charge.

## The new functions since 0.10.2 at a glance: when each one acts and how to switch it off

All of this is in the unreleased versions 0.10.3 and 0.11.0 (see the [changelog](../CHANGELOG.md)). The details of each function are in
the sections above; this section answers three questions per function: in which mode does it act, what does it never do, and how
do you switch it off. Short questions and answers: [FAQ](FAQ.md).

**The basic rule.** Only the modes *Direct* and *Via evcc* ever switch something, and *Via evcc* only writes into evcc. Plugwhen
never switches anything in *Learn* and *Off*; it gives back what it set itself. But **the plan and the display are computed in every
mode** (Direct, Via evcc, Learn, Off): the rules that only change the numbers apply everywhere. The rules that need to switch
the wallbox (and their lines on *Today*) belong to *Direct*.

| Function | Direct | Via evcc | Learn / Off | Switch it off |
|---|---|---|---|---|
| Sun counts only when the car can use it; plan follows the plug-in habit; fill with one trip; weekend deadline; full charge deadline | yes | yes (evcc gets target and departure as before) | planned and shown, nothing switched | no switch (see below) |
| Sun charging plan (graphic, view *Week*) | yes | yes, with the line "evcc charges by its own plan" | yes | no switch; without a solar forecast there is none |
| Start/stop and switch wallbox plan no sun | yes | no (plan as before) | no (plan as before) | not a setting: a property of the wallbox |
| Mixed mode (next-trip wallbox) | yes, switch *Mixed mode*, default on | no | no | switch *Mixed mode* off |
| Calm and safe switching, safety net (mode change, start/stop, switch) | yes | no | no | no switch |
| Start lead for an expected throttling | yes | no (evcc plans itself) | no (shown as "not used") | no own switch (see below) |
| Charging current to plan | yes, switch default **off** | no | no, given back | switch *Charging current to plan* off |
| Plan with the longest day (learned days) | yes | yes (the target for evcc) | planned and shown | switch *Plan with the longest day* off: the usual day instead (default on); calendar trips keep their range |
| Sun charging: sun plus minimum current | yes, select default *Only sun* | only a hint in *Plan for evcc* | no | select *Sun charging* to *Only sun* |
| Generic wallbox (switch on/off) | yes | no | no | do not choose *Direct*; or remove the fields *Wallbox switch* / *Charging current* |
| Wallbox driven by services (experimental) | yes | no | no | do not choose *Direct*; or empty the field *Wallbox service for the charging current* |
| Charge now | yes | yes (evcc mode `now`) | only a hint | do not press the button |
| Pause | all modes: nothing is switched, what Plugwhen set is given back | evcc plan and mode given back | nothing to give back | select *Pause* to *Off* |
| Message: charge done | yes | yes | yes | switch *Message: charge done* (default off) |
| Costs in € | all modes (from the local charge log) | yes (evcc's session costs are not read) | yes | leave *Energy price per kWh* empty |
| evcc notes (loadpoint *off*, charge limit, evcc's planned start) | only read | yes | yes, when evcc is set up | nothing is written, nothing to switch off |

**Which functions have no switch, and why.** *Honestly: for three of them there is none.* (B) The sun counts only when the car can use
it, (C) the fill with one trip ahead and (L1) the plan to the next departure that follows the plug-in habit are corrections of
the planning itself, not options. The only handle: with *Charge for this many days at once* set to **1** the plan for several
days does not exist, so rule B and rule C have nothing to act on; rule L1 stays (it concerns the plan to the next departure). The
weekend deadline and the full charge deadline have no switch of their own either: without a solar forecast they do nothing; the full
charge's deadline and its sun bonus go away with the switch *Once a week full* off. The start lead has no switch of its own: it
disappears when the guard is not chosen, not *active* or paused, or its switch *Throttle ahead by forecast* (in the guard) is off.

**What each function never does.**

- *Charging current to plan* never raises a current (neither one a person or the guard lowered), never starts a charge below the
  maximum current, never acts in the solar mode or in next trip, never writes in *Via evcc*, *Learn*, *Off* or during a pause, and
  never at a wallbox two cars use. It writes only in grid quarter hours (or between start and stop).
- *Mixed mode* never switches back from next trip once the safety net started for a departure (until the departure or the
  unplugging), switches at most every 10 minutes (from grid back to solar 30 minutes), and never touches a wallbox two cars use.
- *Start lead* writes nothing but the earlier departure time; the energy stays the same, the wallbox stops by itself. No message.
- *Weekend* and *Full charge deadline* never delay a trip: a trip on the weekend comes first, a plan that would miss the target
  falls back to the normal plan.
- *Sun plus minimum current* never switches below the minimum current really on the wallbox, never where the forecast now is below
  1 kW, never at a wallbox two cars use, and never changes an evcc loadpoint.
- *Generic wallbox* does not stop with 0 A (not built) and has no sun of its own: grid only in the plan.
- *Charge now*, *Pause* and the messages never charge or message in *Learn* and *Off* (a hint instead).
- *Costs* never read evcc's session costs and never show a cost without an energy price.

**The Learn and Off modes in detail.** *Learn* and *Off* switch nothing and give back everything Plugwhen set (wallbox modes, start/stop,
the switch, the current, next-trip values stay on the wallbox as written, evcc plan and mode). The plan, *Ready to switch?*, the
sun charging plan, the weekend and full charge deadlines, the costs and the look-ahead are still computed with the new rules, so
the card *Today* and the plan show what Plugwhen would plan. The one difference in the planning: a wallbox with *Start/stop only* or
a switch plans **no sun only in Direct**; in the other modes the plan counts the sun as before (the code applies this rule only when the mode is *Direct*). The switching lines ("Grid in Default from 02:15", "Safety net Start from 04:00",
the start lead) are shown only in *Direct*; in *Learn* the sensor *Would switch* says what Plugwhen would decide.

**Charging current to plan in detail (the case people ask most).**

- *When:* only in *Direct*, only with the switch on, and only while Plugwhen lets the wallbox charge from the grid itself:
  *Mode change* in grid quarter hours, *Start/stop only* and a switch between start and stop (current set before turning on, back
  after turning off), a next-trip wallbox only in the grid quarter hours of the mixed mode (Default). Never in the solar mode and never in next trip.
- *What it computes:* A = planned kW · 1000 / (230 V · phases), rounded down, at least 6 A, at most the maximum. Up to 0.5 kW
  below the full power counts as the full power (nothing written). Phases come from the wallbox's phase sensor, else from the car's
  power and the wallbox's maximum; a list entry is the next smaller one. Example three phases: 7.4 kW gives 10 A (6.9 kW).
- *Never raises:* Plugwhen only lowers. It never starts below the maximum current (a lower value is the guard's or yours, and the guard
  would take Plugwhen's value for its original), and never raises a value somebody else lowered. Its own value may go up again, never above the original.
- *Hand change:* a value that is not the one Plugwhen wrote counts as foreign when it is seen after the 120 seconds a written value
  may take to show up, or when it was seen before: from then on Plugwhen keeps its hands off until the window ends. The 120-second
  wait only decides whether a new value is already visible or still on its way.
- *The guard has the last word:* if the guard throttles the same current setting, its value wins at every moment. Plugwhen gives back
  at the end of the window, and while the value is still lower because the guard throttles, it waits for the guard to let go for up to
  6 hours and then restores its own original (so the guard never keeps Plugwhen's lowered value as its "original"). If somebody raises the
  current meanwhile, that value stays.
- *Give back:* at the window's end, at a pause, at *Learn*, *Off*, *Via evcc*, at unplugging and at *Charge now* (first the current, then
  full power), but only while the value is still Plugwhen's. After a restart only with the stored record.
- *Which entity:* a current setting that the guard regulates wins; else the one found on the wallbox's device; the field *Charging
  current* of the car wins over both. With **several candidates** and no guard Plugwhen shows them but **writes nothing**
  (*Ready to switch?* says so).
- *Assumptions to check at the car (not verified):* whether the wallbox's phases switch automatically at low currents (the power is
  then lower than planned; the next run plans the rest again), and how the guard behaves when Plugwhen lowers before its first intervention.

**Assumptions at a Wattpilot, to check at the car (not verified).** That the Wattpilot charges with the sun's surplus by itself in
*Eco* and in *Next Trip* (the manual says "the wallbox still uses the sun first" for next trip: that is the wallbox's documented
behaviour, not something Plugwhen measures). That it keeps counting the next-trip energy after a part of the charge in *Default*. That switching
Eco, next trip, Eco does not start the session anew. Until these are checked, Plugwhen reaches the target through the safety net
(next trip from the latest start on), not through these assumptions.

**Pause, Charge now and *Charge done* in a few more words.**

- *Pause* (select, off / 1 / 2 / 4 / 8 / 24 hours; the pause is kept over a restart and in Plugwhen's store, not in the select). While it
  runs: nothing is switched, Plugwhen gives back what it set (also evcc plan and loadpoint mode, only when evcc is set up), the
  start lead is 0, the safety check rests, reminders and messages rest, a pending *Charge done* message is dropped, planning and
  dashboard go on. Ending it: the time runs out (one message where it was entered) or *Off*. With the quarter-hour peak guard and
  *Link pause with Guard* on, the one set last wins, the other follows by reading `pause_until`, `pause_set_at`, `pause_source`.
- *Charge now* (button per car): full power up to the target (at least the everyday limit, default 80 %, or the plan's higher target)
  or until unplugged; the guard still limits the peak. During a pause it does nothing but say so.
- *Charge done* (switch, default off): one message per finished charge through the car's notify services (nothing without notify
  services), with energy, the sun share only when measured and the battery only when known.

**After updating:** create the dashboard again (*Create dashboard*) to get all new cards and lines.

## Going back to 0.10.2 or removing Plugwhen

0.10.2 does not know some of what 0.11.0 sets on the wallbox, above all a charging current lowered by *Charging current to plan*.
So **before** going back to 0.10.2 (or removing Plugwhen):

1. Set the mode of every car to *Learn* and wait one run (5 minutes). This gives back everything Plugwhen set: wallbox mode,
   start/stop, the switch and the charging current. While the guard still throttles, the current goes back only once it lets go,
   so check the current on the wallbox.
2. Then install 0.10.2 in the Marketplace (or remove the integration) and restart Home Assistant.
3. After going back **create the dashboard again** (*Create dashboard*): the new entities of 0.11.0 stay behind as unavailable.

Removing the integration also gives back a lowered charging current once by itself, but only where that is sure (the wallbox still
shows Plugwhen's own value and the guard does not throttle it); a reload, restart or update never switches anything for this. What
0.10.2 drops from the stores: the charge curve, the memory of the news (a note that shows for some days starts again) and the learned
effective capacity (learned anew). Your settings, cars and learned days stay.

## Entities per vehicle

| Entity | |
|---|---|
| `sensor` Energy to charge, Range needed, Target state of charge, Expected departure | the need |
| `sensor` Charge plan | `planned`, `not_needed`, `infeasible`, `no_departure`, `unknown_soc`; attributes `windows`, `needed_kwh`, `planned_kwh`, `available_kwh`, `grid_kwh`, `departure`, `ready_at`, `availability_source` |
| `sensor` Ready for departure | see *The warning*; attribute `plugging` |
| `sensor` Potential of spreading the charging | see *Potential calculator* |
| `sensor` Learned days | attribute `week` |
| `sensor` Would switch | learn mode: `charge`, `pause`, `none`, `off`; attributes `reason`, `planned_kw`, `until`, `summary`, `journal` |
| `select` Mode | `off`, `learn`, `evcc` (car linked to evcc) or `direct` (once offered) |
| `sensor` Charging habit | share of the energy charged at night; attributes `by_weekday`, `day_share_pct`, `weekend_share_pct`, `chart` |
| `sensor` Does learning help? | `learning_helps`, `reserve_enough`, `little`, `too_little_data`; attributes `coverage_reserve_pct`, `coverage_learned_pct`, `departure_right_pct`, `chart` |
| `button` Charge now, `switch` Message: charge done (0.11.0) | see *Pause and Charge now* |
| `number` Reserve, `switch` Learn kilometres per weekday, `switch` Plan with the longest day, `switch` Warn when the car will not be ready, `switch` Once a week full, `select` Days for the weekly full charge, `number` Target of the weekly full charge | settings |

## Limits

It controls only in the modes *Via evcc* and *Direct*; in the default *Learn* it switches nothing. The plan is based on habits and
forecasts, not a guarantee. Fast charging on the road is not planned, only recognised (the state of charge rises without the
wallbox counter).

The design is in [docs/ZUSCHNITT.md](ZUSCHNITT.md) (German).

## News (0.11.0)

The switch *News* on the integration's device (**default on**, independent of *Share anonymous data*) shows short notes from the
author on *Today*, for example about a new function or a known problem: at most 3, title and a few sentences, plain text
without links, in German or English. The card is there only while there is a note.

- **What is sent:** nothing. Plugwhen fetches one fixed file (`https://www.aiwhatelse.eu/nachrichten/v1/nachrichten.json`) with a
  plain GET, at most every 12 hours, in the background: no parameters, no id, no values, only `plugwhen` as User-Agent. Like
  every call of a web page, the web server sees the IP address of your connection.
- **Chosen here:** the file says for which product, versions, dates and set-up (wallbox, evcc, home battery, PV) a note is
  meant; Plugwhen decides in your Home Assistant which ones fit. The server learns nothing about your set-up.
- A note can have a number of days: it is then shown at most that many days from the day you first see it (kept across a
  restart, an update and switching off and on).
- **Never disturbs:** no connection, an error or a file that is too big (over 20 KB) or too slow (10 s) simply means no notes;
  planning and switching go on unchanged. A note that does not follow the rules (link, HTML, template code, too long) is dropped,
  never repaired. The text is shown as plain text, never as a template or Markdown.
- **Off:** no fetch, the notes are gone at once. Attributes `news` and `news_card` of the switch.

## Share anonymous data (voluntary) and feedback

**Off unless you switch it on.** The last step of the set-up asks, afterwards the switch *Share anonymous data* on the
integration's device. While it is on, this goes to `aiwhatelse.eu`:

| What | When | Content |
|---|---|---|
| Usage statistics | once a week | a random id that changes every month, versions, country and language, roughly how long Plugwhen has been running (0–1, 1–3, 3–6, more than 6 months), which kinds of devices and features are used, which integrations the entities come from (e.g. `shelly`); with a wallbox in the mode *Direct* its integration, model and firmware, how many commands it got, the share not taken within 2 minutes and the time until it showed the new value (median, 95th percentile); from 0.11.0 the sum of the last 7 days of the give-backs of the charging current per reason (e.g. `switch_off`: 3; only reasons from a fixed list and numbers, no times); from 0.11.0 the solar share of charging of the last 7 days as one of three rough classes (`unter_30`, `30_bis_60`, `ueber_60`; no kWh and no times, only from 5 kWh of measured charging on) |
| Trip days | once a day | per day with at least 30 km: car model (maker and model of the device with the state of charge), battery size, kilometres, consumption per km, mean outdoor temperature of the day, odometer only to the nearest 10,000 km |
| Charging days | once a day | per day charged only at home (at least 3 kWh and 20 % state of charge): car model, battery size, wallbox energy per full charge, mean outdoor temperature, odometer to the nearest 10,000 km. They give the charging losses and the ageing of the battery |
| Parked days | once a day | per whole day parked and not charged: car model, battery size, fall of the state of charge in % (to 0.5), mean outdoor temperature. It gives the loss while parked |

**Never sent:** names, entity ids, addresses, location, date or time of a trip, passwords, tokens. No IP address is stored.
Trip days have no id and are mixed, they cannot be traced to a car and therefore cannot be deleted either. Switching it off
sends a request to delete the usage statistics of each id still remembered (this month and the one before), and Plugwhen
forgets the fleet values. The service deletes the usage statistics after 60 days anyway.

**What it is for:** consumption values per car model (see below), seeing which devices work well, published summaries, and
summaries passed on to research or partners. Always from at least 10 installations, never single cars or households.

**What you get:** while your car has no values of its own yet, Plugwhen uses the consumption of many cars of the same model
(from 5 cars of a model, otherwise all cars), in cold and warm weather. Order: own curve, own model, all cars, start values. The
attribute `fleet` of the sensor *Learned days* shows what is used.

**Feedback.** Write into the text field *Feedback* on the integration's device and press *Send feedback*, or use the action
`send_feedback` (longer texts, an optional contact address, with or without the setup overview above). It goes to the author,
nothing else is sent.

**Bug report (from 0.9.1).** If something does not work as expected, press *Send bug report* (a text in the field *Feedback*
goes along but is not needed). It holds per car the mode, state of charge, target, plan, decision, the last actions on the wallbox,
how fast and reliably its settings answer, whether the sensors deliver values, and the last warnings. Names, entity ids, addresses
and clock times are removed. Afterwards a notification shows exactly what was sent. Independent of *Share anonymous data*.

## Safety and liability

In the modes **Via evcc** and **Direct** Plugwhen decides by itself when the car charges: it writes charging
plans into evcc or switches the wallbox. It is a free hobby project and comes **without any warranty**, as
stated in sections 15 and 16 of the AGPL-3.0. It can be wrong, charge late or not at all. The car may then have
less charge at departure than planned.

- Start in **Learn** and choose a controlling mode only when the plans look right to you.
- Check during the first days that it charges as intended, and charge yourself when it is urgent.
- Your installation and your car stay your responsibility. Liability that the law does not allow to be excluded
  (for example for intent or gross negligence) is not affected.

## Licence

Dual licence: AGPL-3.0 and a commercial licence, see [LICENSING.md](../LICENSING.md).
