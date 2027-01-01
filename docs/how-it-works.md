# How it works: a plain-language guide

This is the mental model of the whole system, not a code walkthrough. Read it to know roughly
where to look when something seems off, or to get someone else up to speed. Keep it current:
when a method or an assumption changes, update the matching section here in the same commit.

---

## The whole thing in one paragraph

The TTC publishes where every streetcar is, about every 30 seconds, and throws it away. A
Raspberry Pi at home records it. Each night the Pi lines up every recorded position against a
map of the track, works out how long each car took over every 25 m, and compares that with
how fast cars manage that stretch on a good run. The difference is **delay**. It also records
when cars leave each stop, to measure **waits** (how evenly cars are spaced), and how many cars
were out against the schedule. It builds the website from that and publishes it, and a bot
posts a short summary to Bluesky the next day.

---

## The journey of one position

```mermaid
flowchart TD
    A[TTC live feed<br>vehicle positions, every ~30 s] -->|logger, every 20 s| B[(Daily file on the Pi<br>data/YYYY-MM-DD.csv)]
    S[TTC schedule<br>published every ~6 weeks] -->|snapshot, daily 3:40 am| T[(Saved schedules<br>static/)]
    T --> N[Track map<br>pieces of track, cut into 25 m slices]
    B --> P[Nightly processing<br>4:20 am]
    N --> P
    T --> P
    P --> D[(Per-day results<br>agg/YYYY-MM-DD.json.gz)]
    D --> W[Site build<br>combine days into windows]
    W --> Site[Website on GitHub Pages]
    W --> Dr[Bot drafts]
    Dr -->|7:45, 12:15, 5:15| Bsky[Bluesky @stuckin.to]
```

Step by step, for one streetcar position:

1. **Logged.** The logger keeps only streetcar routes (5xx and their overnight 3xx twins), so
   buses running on streetcar routes are logged too. Their fleet number tells them apart:
   Flexity streetcars are 4400 to 4699, anything else is a bus.
2. **Snapped to the track.** The position is matched to the nearest piece of track within
   35 m that runs the same direction (the car's heading must be within 60° of the track's),
   and placed at the closest point of it. A car carrying on along a piece takes the closest
   point of the first stretch of that piece ahead of it, which keeps loops, where a piece
   comes past the same spot twice, in order. Where a track branches, the first positions past
   the junction, still close to the track being left, are moved onto the branch.
   No match means "off track" (see the track check below).
3. **Joined into a pass.** Consecutive matched positions of the same car on the same trip
   become a *pass* along a piece of track. Standing still for over 3 minutes is a layover
   and gets cut out.
4. **Turned into times.** The time between two positions is shared out over the 25 m slices
   the car covered. A pass that fully crosses a slice gives one sample: seconds spent there.
5. **Summed per day.** Each slice gets that day's samples (as a histogram and as sums by time
   of day). Nothing per car is kept beyond this; days are small and add up.
6. **Combined.** The site build adds days together into windows (yesterday, and the last 7,
   30 and 90 days) and works out the clean run and the delay for each slice. It reads one day
   at a time into running totals, so it uses the same memory however long the archive gets.

---

## What runs on the Pi, and when

| When | What | Notes |
|---|---|---|
| Always | **Logger** (`ttc-streetcars.service`) | Positions every 20 s, alerts every 2 min. A new file each service day at 4:00 am. |
| Daily ~3:40 am | **Schedule snapshot** (`ttc-gtfs-snapshot.timer`) | Saves a new TTC schedule only when one is published. |
| Hourly at :35 | **Backup** (`ttc-backup.timer`) | Copies `~/ttc-streetcars` to the SSD (`/mnt/strada/ttc-backup/current`), and once a day keeps a dated snapshot (90 days). See *Backups* below. |
| Daily 4:20 am | **Nightly build** (`ttc-delays-nightly.timer`) | Pulls the latest code from GitHub, processes yesterday, rebuilds and publishes the site, writes the bot drafts and the track check, and redraws the link-preview card (`data/card.png`). |
| 7:45 am | **Bot, morning** | Summary, then slowest spot with image (starts the day's thread). |
| 12:15 pm | **Bot, midday** | Waits at stops. |
| 5:15 pm | **Bot, evening** | Cars in service. |

The laptop only edits code. Changes go to GitHub; the Pi picks them up at the next nightly run
(or when a rebuild is started by hand).

---

## The key ideas

### Track pieces and slices
The track map is built from the shapes in every saved TTC schedule, both streetcar routes and
replacement-bus routings (because the schedule sometimes calls a stretch "bus" while
streetcars still run it). Each direction of track is a separate *piece*, cut into 25 m
*slices*. Pieces are never changed or deleted once made, so a slice means the same thing
forever; new track just adds pieces. Track no streetcar has ever used is hidden on the map.

The TTC's shapes run through every stop's pole, which stands at the curb, so the raw line bends
up to ~15 m sideways at each stop. Only the drawing straightens this (`PathGeom.straightened`,
used for the page's slices and the replay): on straight track, each point is moved onto the
line the track follows for 100 m+ either way; curves, corners and the ends of pieces are left
as they are. Matching and measuring still use the raw line, and the slices stay the same.

### Clean run and delay
For each slice, the **clean run** is how fast the quickest 10% of real daytime passes got
through it, plus a normal stop at the passenger stop if there is one. It's measured from real
cars, not a theoretical speed. **Delay** is the average time minus the clean run, shown as
seconds lost per 100 m. So delay means "slower than this spot manages on a good run", which is
why slowness every car shares (a sharp curve, a slow order) is invisible here and shows in the
*clean-run speed* view instead.

### Stops, signals, everything else
Each slice is labelled using the City's traffic signal list: near a **stop**, approaching a
**signal**, **both**, or **elsewhere**. That's what the "where the time is lost" breakdown and
the transit-priority comparison use. Tunnel signals (cars pass underneath) are excluded by hand.

A **stop** here is a passenger stop: one whose stop code is the number on its pole. The TTC's
schedule also lists a few internal timing points with letter codes, and those are ignored
(`network.internal_point`). On 31 Dec 2026 one of them, `S_FLST` at the Strachan Ave light on
Fleet St, was briefly taken for a stop, which hid that approach (one of the most held) from the
signal rankings and lowered the 509 and 511 signal lines on Trends for a day.

### Which track belongs to which route
**Observed, not scheduled** (since 2 Nov 2026). The schedule's route shapes can be wrong for
weeks: in November 2026 they had the 501 via Gerrard and the 504 via Queen West, diversions not
yet running. So every trip records the track it actually used, and a
route's line is the set of slices at least 30% of that route-direction's trips went through
in the last 3 days. A new routing shows up after about a day and an abandoned one drops off
after about two; a few cars on a short detour never count. Route filters, route cards, trip
totals and the bot all use this.

Note that **delay belongs to the track, not the route**. On track shared by two routes (King
and Queen downtown), both routes' cars feed the same slices.

### Waits (headway regularity)
Every vehicle on a route, buses included, gets a time for leaving each stop. The gap to the
next car on the same route is the *headway*. From those:
- **Average wait** for someone arriving at a random moment. Long gaps count for more, because
  you're more likely to arrive during one.
- **Excess wait**: that average minus what it would be if cars came exactly as scheduled
  (Transport for London's standard measure). Split into *uneven spacing* and *missing cars*.
- **Bunched**: a car under half the scheduled gap behind the one ahead. **Big gap**: over 1.5×.
- **Chance of waiting over 10 min**: for someone arriving at a random moment, the time spent more
  than 10 minutes before the next car, over all the time measured: the sum of max(gap − 10, 0)
  over the sum of gaps, from the raw headways. The scheduled figure is the same sum over the
  scheduled headways, not assumed to be zero (frequent service has gaps of up to 12 minutes).

The stop card and the longest-wait post explain excess wait against what the wait should have
been (25 Nov 2026: "10.4 min" read as normal service where cars were due every 10):
- **"A car was due about every N min"** takes N as twice the scheduled average wait, so "half of
  that" is the scheduled wait even where the schedule changes through the day. It can be up to
  about 2 minutes longer than the plain average scheduled gap.
- **Words for the ratio** only where it supports them: nearly double 1.75–1.9×, about double
  1.9–2.15×, more than double 2.15–2.75×, about triple 2.75–3.25×, more than triple above.
  Below that, just the minutes. It's about waiting time only: never say half the cars were missing.
- **A cause** ("mostly uneven spacing" or "mostly missing cars") only when the excess is at least
  1 min and that part is at least 1 min and twice the other.
- A stop shared by several routes gets a short entry per route (no bars or spread chart); show
  one route for the full card.
- The rules are written twice, in `drafts.py` (post) and `app.js` (card): change both.
- The 10-minute sums were added on 25 Nov 2026. A window holding a day processed before then
  leaves the chance out (`long_waits` in `headways-<window>.json`) until a rebuild.

Only frequent service counts (scheduled every 12 minutes or better). A stop where fewer than a
third of the scheduled cars showed up that day is treated as diverted and left out, and so is
one where streetcars made under a third of that day's departures: replacement buses ran it
(the 505's Dundas stops during a weekend diversion), which isn't streetcar service. A route's
waits are shown only at stops on its own streetcar path (the patterns cars actually ran):
buses filling in among streetcars count, but a replacement-bus routing doesn't show as the
route, even where it passes another line's stop (the 506B bus up Spadina in November 2026).

### Signals: held 90 s+
For every signal and direction, each streetcar's time through the approach (100 m before the
signal to 20 m past it) is compared with a clean approach (the quickest 10% of daytime passes).
More than 90 s longer means it most likely missed the first green it could have made: 90 s is
about a typical Toronto cycle, a stand-in, since each signal's real cycle isn't published in
usable form (shares over 60 s and 120 s are shown too). The **held 90 s+ rate** per approach, and two ranked lists
(priority that isn't delivering; no priority, held most), show *where* streetcars wait, not *why*.
Each ranked signal has a "By hour" heat map: the share of each hour's streetcars in each band of
extra time, all days pooled (`signal-hours-<window>.json`, loaded only when opened). A steady
band at one wait length through the day points at signal timing rather than traffic.
Approaches with a stop in them are shown faded and left out of the rankings; a signal within
~120 m downstream is flagged, since its queue may spill back.

### Cars in service
At every feed fetch, count the distinct streetcars (and buses) signed on to each route, and
average over 10-minute steps. The schedule's vehicle assignments give the scheduled count. Cars
going to or from the yard aren't in the feed, so this is cars carrying passengers.

### Short turns
A short turn is a car sent back before the end of the line, usually to fill a gap going the
other way. Riders further along lose that car. The live feed says which scheduled trip each
car is on (it matches the schedule about 99% of the time), so for every trip we know where it
*should* have ended. A trip counts as short-turned when the car got no closer than 1 km to
that end and then, within 20 minutes, came back past a stop at least 400 m behind the furthest
one it reached, without first carrying on 500 m or more past it. (A new trip number alone
isn't enough: the feed sometimes moves a car to its next trip early, a couple of kilometres
before the end of the line, and it finishes the run anyway.) That last check came from Steve
Munro's suggestion to count cars on either side of common turn spots: the counts agreed at the
real turn spots but not at Dundas & Parliament, where every car had in fact carried on. Those
counts mislead where cars join or leave between the two lines (Coxwell, on the way to and from
Russell carhouse), which is why we check each car's path rather than counting. Diversions
aren't short turns either, though the schedule doesn't know about them: a car that goes more
than 1.5 km off its trip's path before coming back was diverted (turn-back loops seen so far
go up to about 1.2 km), and a spot where 30% or more of a direction's trips stopped short that
day was where the line ended that day. That's how the 505's weekend diversion on 7 November
2026, turning at Bathurst Station via College while buses ran Dundas, stays out of the
counts (it's counted as "diverted"). A long diversion needs one more check, because it can
slip under that 30%: from 23 November 2026, Harbourfront track work ended the 510B (scheduled
to Queens Quay) at Charlotte Loop, its cars last reaching a stop at either Queen or King, and
the 510A's southbound trips diluted both. The bot reported "1 in 6 trips sent back" for two
days (23 and 24 November). So when under 10% of a branch's trips (one direction to one
destination, at least 10 trips) reach its destination, the line ended early for that branch all
day: trips stopping within 1 km of the point 30% of them got to, or beyond it, are "diverted",
and only those stopping further back still count. Replayed over 1–25 November, this changed
23–25 November only (all routes' short turns on those days: 4.9–6.9% of trips before, 2.0–4.2% after). A
diversion that starts partway through a day, like this one on the night of the 22nd, still
counts that evening's turns as short turns. The place shown is the last scheduled stop the car reached,
not the exact turning spot, which can be a loop or a block further on. Trips the schedule itself ends early
aren't short turns. A car that just disappears is counted separately as "ended early" (taken out
of service, or lost from the feed); one heading for a yard isn't counted at all.

On the map they're yellow ⚠ marks in the Waits view (only spots with repeat turn-backs), and
each route card gives the share of trips short-turned. The replay pops a ⚠ over the car at the
moment it turns. Data starts 1 November 2026, the first day a saved schedule covers.

### Trends
A separate page (`trends.html`) charts each route day by day: time lost to delays, seconds lost
per signal (priority signals and the rest, the TSP check), excess wait, short turns and cars in
service, for all day or the AM/PM peaks. Every day is measured against **today's** baseline (the
90-day clean runs and signal approaches) and the whole series is rebuilt each night, so days
compare fairly but recent values can shift a little while the baseline settles. A dashed line
marks each new TTC schedule. Excess wait counts every vehicle (riders take whatever comes); a
stop-day served mostly by replacement buses is already left out stop by stop (see *Waits*), so
a route with buses on part of it keeps its streetcar stops. Where buses run alongside streetcars
(the 509 between Bathurst and Spadina from 22 Nov 2026) they count too, and that can show more
service than scheduled.

Delay is measured on each route's **usual track**: the slices of its observed patterns (where
cars ran over the last 3 days) that had data on at least two-thirds of the days the route ran
in the window. Every day is measured on that same stretch, so when a route's end changes for
weeks (the 510 turning back at Queens Quay loop instead of Union from 22 Nov 2026), days before
and after compare like for like. A day measured on under half of it is left out; one under
90% (a short detour, a gap in the log) is scaled up from what it did measure and drawn as a
hollow ring, with the share in the tooltip. The usual track can change as days enter and leave
the window, which moves a route's whole delay line at once: the 506 ran off Carlton St until
3 Dec 2026, so Carlton is left out until it has been run on two-thirds of the days in the
window (about mid-February), when the 506's line steps up and the days before 3 Dec become
hollow rings. Before 18 Dec 2026 a day's delay was scaled up to the whole observed pattern
from whatever share it measured (half needed): the 506 read about 4 min higher, with Carlton
counted (and scaled up from a trip that didn't run there before 3 Dec), while the 509 and 510
barely moved,
since their observed patterns already left out Queens Quay East.

The signal charts compare each route on its **usual signals**: the approaches (without a stop)
measured, with at least 20 passes, on 80% of the days the route ran in the window. Each keeps a
fixed weight, its share of the route's passes over the window, and one not measured on a day
counts at its own window average; a day with under half the weight measured is left out, and one
under 90% is a hollow ring. So the line moves when holds change, not when the route passes
different signals. Before 26 Dec 2026 every pass at any signal was pooled: when the 509 turned back
at Spadina (22 Nov to 18 Dec 2026) the Queens Quay signals, which rarely hold streetcars, left its
average and its priority line jumped from 8% to 20% held 90 s+, then fell to 6% when they came
back. On its usual signals it was about 19% throughout and 10 to 14% from 19 Dec. The level is
therefore that of the usual signals, not of every signal the route passes today. The share is 80%
rather than the delay's two-thirds so that Queens Quay doesn't join (and blank the turn-back days)
while those weeks still fill much of the window; when it does join, around the end of February, the
509's whole line steps down at once.

So that one odd day (a detour, a storm) doesn't flatten every other line, each chart's axis
fits the typical range once it shows 10 days or more: the 5th to 95th percentile of all the
daily values and every 7-day average, plus 30% of that range on each side. A day beyond it is
drawn as an arrow at the chart's edge with its value beside it (hollow on a service-change
day), and the tooltip shows it as usual. Before 18 Dec 2026 the axis ran to the highest day,
so one 507 detour day (21 min extra wait) squeezed every route into the bottom fifth.

Toronto's daily weather (Environment Canada, station Toronto City)
runs along the top. The station only reports melted-down (liquid-equivalent) precipitation, which
the page never shows: days that stayed at or below about freezing count as snow, with depth
**estimated** from the water and the day's mean temperature (US National Weather Service
snowfall-to-meltwater table: about 10:1 near 0 °C, 15:1 to −7 °C, 20:1 colder, capped); days
above freezing are rain in mm; days that crossed freezing are "rain, possibly with some snow".
❄ marks days below −15 °C. It covers the 90-day window.

### Service changes
The schedule doesn't know about detours, so on a detour day a route's numbers describe the
detour: a "short turn" may be where the diversion turned, a stop's waits may be replacement
buses. Rather than model every detour, `servicechanges.py` reads the TTC alerts the Pi saves
and flags a route-day when a detour, no-service or route-change alert covered at least 3 of
its service hours (6 am to midnight) and the change was temporary: planned for a week or less
(a weekend diversion) or an incident. Month-long construction changes count as the route's
normal for now; the observed route patterns already follow them (short turns are the exception,
measured against the schedule; see *Short turns* for how they handle it). Subway delays and station
elevator outages, which list connecting streetcar routes, are skipped. On flagged days the
bot doesn't name that route for its superlatives (hardest hit, most short-turned, worst stop,
furthest behind), and the trends page draws that day's point as a hollow ring, with the
alert in the tooltip.

### The bot
After the nightly build writes yesterday's drafts, the bot posts them as one thread spread over
the day. It only posts while the switch file `~/ttc-streetcars/delays/bot-enabled` exists.
Service-change notes are drafted but not posted.

The slowest-spot post names its stretch from where the time went. A stop-centred segment runs
halfway to the stops either side, so it can cross two or three lights. If one light's approach
holds 60% of the loss, it says "approaching" that light, plus whether it has transit priority.
If two or more lights hold 20% or more each, it says "between" the first and last of them, and
which one had the biggest share. Otherwise it says "at" the stop. Before, it took the first
light in the segment: on Nov 21 that put Spadina southbound "approaching Queen" (which has
priority), though the biggest share was further on, at Adelaide (which has none).

The same picks greet first-time visitors on the map page: `drafts.py` writes
`drafts/stories.json` (the newest finished day), and a plain visit (no link to a particular
view) shows them as a card until it's closed, coming back when there's a new day. Each story
opens `?story=<kind>` with the post's own view, framing the spot and pinning its tooltip.
"Yesterday's highlights" reopens the card. Time of day and direction are folded under
"More filters" unless a link sets them.

### The replay tour
`replay.html#tour=1` (or "Yesterday in 30 seconds" on the replay card, or "Watch yesterday in
30 seconds" on the map page's highlights card) plays yesterday's
picks as a short film (`site/tour.js`), about 30 s. It only runs when `stories.json` is
for the same day as `replay.json`.

Phones keep their screen on while it plays (the Screen Wake Lock API, in `replay.js`: Chrome
on Android, Safari 16.4+; other browsers ignore it). The tour holds the lock unless it's
paused. The replay plays on load and loops the day, so it holds it only for 10 minutes after
the viewer last touched the page. The browser drops the lock when the tab is hidden, and the
page asks again when it's back; a refused request waits for the next tap.
- **Opening (6 s, then 2 s held):** the whole network through the whole day. The trails fade
  back and the delay map rises out of the streets as 3D columns, one per slice, while a
  counter of hours lost climbs to the summary's figure (`stories.json` `lost_h`), with a
  count of short turns beside it (their warning signs stay off here: dozens at once is noise);
  the caption gives the total only once the counter lands.
  The close comes back to the finished columns.
- **Slower than walking** (first after the opening): someone on foot against a real
  streetcar, over a stretch where many cars that day were slower than walking. A viewer
  suggested it: a walker winning says "delay" to anyone, where minutes lost need explaining.
  It takes the slowest stretch's place in the tour (that story stays on the map's card); on a
  day with no pick, or its trip not in the replay, the slowest-stretch beat comes back.
  The pick is `walk.py`'s, written by `drafts.py` into `stories.json` as `walk`:
  - A ride is time on board: from the moment a car leaves stop A to the moment it comes
    within 30 m (a car length) of stop B on the same trip, not counting the wait for it
    (counting that, walking would win far more often; leaving it out keeps the claim on the
    safe side). The 30 m: cars often report standing a little short of the stop they're at,
    and the feed doesn't say where on the car the position is, so a car that close has
    arrived and its wait there isn't counted. The walker covers the
    track's length between the stops at a steady 4.5 km/h, a little under an ordinary pace,
    which allows for the odd wait at a crossing. Red lights aren't guessed: a walker going the
    same way mostly gets the car's greens and isn't stuck in its queue, and a walker who
    never stops is what makes the car's stops show.
  - Rides of 1,000 m to 1,500 m (far enough that you'd think of riding, short enough to frame
    in one view), daytime (06:00-22:00), not within 300 m of either end of a trip (terminal layovers:
    the 501 into Neville Park otherwise came up every day), not losing over 15 min against the
    clean run, on routes the day's service-change flags leave alone. Stops count where the
    path passes within 18 m going their way; stops within 60 m along a trip are one.
  - The stretch shown is the one with the most rides slower than walking; the ride shown
    there is the middle one by how much it lost to the walker, among those still 100 m or
    more short of B when the walker got there: the finish is what a viewer judges, and the
    streetcars are drawn far bigger than life, so a smaller gap looks like a tie (until 25
    Nov the 100 m could be anywhere on the way). The caption's count is all the slower rides
    against all rides that way.
  - The stretch needs at least 5 slower rides, or the day has no pick: one ride out of one
    says nothing about a street. The minimum length went from 800 m to 1,000 m on 26 Nov
    (the user's call: at some distances you'd just walk without thinking of the streetcar).
    The pick tends to sit near the floor, since a short stretch is easier to lose (a typical
    one was 872 m before, 1.18 km after).
  - Checked 26 Nov on the 27 days from Oct 29: 22 had a pick (none on Oct 29, Nov 6, 8, 15
    and 17), and in all 22 the shown car's own raw positions had it more than 100 m from B in
    a straight line when the walker arrived (112 to 415 m). On the days with a pick, 22 to 109
    trips had a 1 km+ stretch slower than walking. Nov 24's pick: the 505, McCaul St to
    Church St, 1,196 m, 18:32 on board against 15:57 on foot, 16 of 147 rides slower.
    Expect it to land on the 505 on Dundas often.
  - On screen: the camera holds still with both stops in frame and never zooms out past
    15.6, where the streetcar would fade to a dot (`ICON_ZOOM`, crossfading to 15.4). It
    starts from the spot beats' view (angled 60 degrees across the street, tilted 52; a
    phone starts turned to 25, the street running up its tall screen) and, while the stretch
    doesn't fit, tilts further (to 70) and then turns the street to run more up the screen,
    since tilt only shortens what runs up it. Each try is fitted as seen tilted, by setting
    the camera, projecting both stops and adjusting (cameraForBounds frames it flat). All 22
    picks above fit at 800x600, 1024x768, 1440x900 and 375x812 (a phone). A 1.4 km test
    stretch on a phone needed turning to 12 degrees and tilting to 64, the far end small but
    still drawn. If nothing fits, the zoom holds anyway and the ends sit near the frame's edges.
    The clock runs straight through, no real-time hold. The walker is a sprite in the
    Flexity's flat style (mustard coat, red toque), drawn far bigger than life, on the
    sidewalk to the right of travel, with a stride while walking; labels show each one's
    time so far ("Walking · 4.5 km/h" on the walker, so the pace is on screen whatever the
    caption), the walker's freezing, ticked, at B. The walker and labels draw over the
    streetcars, and the clock stops when the car comes within 30 m of B, so it doesn't drive
    on past the walker. Captions say walking, never "race", which reads as running.
  - Then a quick nod to the rest of the day (the user's idea: one stretch could look like a
    one-off): the camera pulls back to the network, the streets where a trip was slower than
    walking light up in the walker's coat colour, and a tally counts the trips, with the top
    three routes. Same measure as the pick, counted by trip: a trip counts once if any of
    its rides was slower than walking, against every daytime trip with a ride measured (Nov
    24: 89 of 1,843). The lit streets are each
    stop-to-stop piece a slower ride covered, wider where more trips were slow over it.
    `walk.py` gives them as `net.lines`; `drafts.py` moves them to their own file,
    `drafts/walk-lines.json` (about 20 KB), so the map page's `stories.json` stays small.
    Without that file the step still counts. The camera fits the lit streets as seen tilted
    (home view's bearing, pitch 35), between the tally and the caption; on a phone the
    network runs across the narrow screen, so it sits small.
- **Spot beats** (the signal story, and the slowest stretch when there's no walking beat, using `at` from
  `story_of`): only the routes through the spot (the story link's `r`), every car but the
  two being shown dimmed. The camera holds still, framed between the spot and where the
  stuck car stands, from an angle: tilted 52 degrees and turned so the street runs
  diagonally up the screen with the cars heading away to the right, not looking straight up
  the road (a step further out on phones). Two real passes of the same day run side by
  side, each starting the moment it reached the spot (`state.extra` in `replay.js` draws a
  trip at a moment of its own): the stuck car (the 90th-percentile pass) and the quickest
  pass the same way over about the same distance, within an hour of it (else three hours,
  and only if it took at most 60% as long). The quick one runs a lane over so they don't
  draw on top of each other. Each car is labelled with its number, when it was there and
  its time through the spot; the quick one's label freezes, ticked, where it left. When the
  stuck car stands still 25 s or more, 2 s run in real time with a "Standing still" clock,
  then the rest is sped through. Shown one after the other, the two cars didn't read as a
  comparison; side by side they do. No clean-run baseline on screen: a car-against-ghost
  stopwatch was tried, but the clean run is a number with nothing to see behind it, and
  over a few hundred metres the ghost never got far enough ahead to show. Signal stories
  carry the approach's direction (`at.dir`): a circle round a junction also catches cars
  going the other way, and the first version showed them. Where the story has a day total (`at.cars`,
  `at.total_h`: the segment post's "adds up to" and the signal approach's
  `hours_per_day`), the clock then sweeps the whole day at the spot while a tally of cars
  and hours lost climbs and the delay map's columns rise within 450 m, on the chosen car's
  side of the street (the tally is one direction). The stop-wait story isn't in the tour:
  its number is riders' waiting time, and a car standing at a stop doesn't show that.
- **Short turns:** the route alone, its busiest four hours sped through, and a count
  climbing. The "!" markers pop up where each turn was detected (`state.pinShort`) instead of
  riding along with the car, which at tour speed sent them flying up and down the line. A
  column at every stop on the route grows with the longest gap between the route's
  streetcars there so far (a car passing within 25 m, going the stop's way; yellow at 10 min
  to red at 30; a 40-minute gap or more stands a fifth of the screen high, so the scale follows
  the camera's zoom). It only grows, so it doesn't flicker as cars pass at tour speed, and it
  ends tallest past the turn spots, where cars stopped coming. On Nov 21's 510 (7 pm to 11 pm)
  that was about 27 min along Queens Quay and at Union, against 15 to 20 on Spadina.
  The columns are the subject: the camera frames the "hot" stops (by the beat's end, a gap
  at least 60% of the way from the middle stop's to the longest, which must be 4+ min
  longer), looking from them toward the turns, so the rest of the line and its warning signs
  sit behind. With no clear hot stretch it frames the turns. The payoff caption says what
  the columns are, with `{gap}` (the longest gap) and `{typ}` (the middle stop's) taken live
  from the columns, so the words match the tally.
- **End:** the story card (the map page's first-visit card) with "Pick a car" and "Watch again".

Which car: every daytime (06:00-22:00) pass through a 150 m circle round the spot (or along
the stretch, from its first slice to its last), measured as its time minus the ghost's over
that range; the tour shows the 90th percentile, a bad but ordinary pass rather than a one-off
breakdown. Passes losing over 15 min are left out (layovers, breakdowns). Spots are ordered by
the chosen car's longest stand; a spot within 400 m of one already in is dropped (the slowest
stretch often ends at the most-held signal); at most two, with the short turns between them.
With a walking beat the order is walking, short turns, then one spot beat.

The columns (`buildPeaks`): each slice's height ends on its delay-map total for the day
(`stats-d1.json`: seconds lost per 100 m per pass x passes; summed over the network that's the
headline's hours exactly). When it grows comes from the replay: every step where a car fell
behind the ghost is put on the nearest slice within 30 m on track running the same way, in
half-hour steps; slices the replay never matched take the network's overall timing. The
weekday time-of-day slots would be site data, but weekends have only one daytime slot, too
coarse to animate. The network view scales the sixth-tallest column to 1,400 m; the sweep's
local view scales its tallest to 170 m.

The tallies' shapes over the day come from the replay (each trip's or pass's loss against the
ghost), but they're scaled to land exactly on the site's figures, since the replay's
window-based measure isn't quite the delay map's. The car-against-ghost stopwatch is the
replay's own measure for that car. Captions (`CAPTIONS` in `tour.js`) come in a few variants
per beat (plain, before/after, wry, explaining what's on screen); the day picks which, so
everyone sees the same words that day, and "Watch again" moves on a step. Rules for new
ones: ten words or so, numbers exactly as on the site (no conversions like "40 days": tried,
not obvious), never a dig at the TTC or its staff. Skip is always there; a tap (or space) pauses; Escape skips.
With reduced motion the camera jumps instead of flying.

---

## Data rules

How routes, diversions and time are handled. When something new comes up, decide it against
these rather than case by case.

1. **Delay belongs to the track, not the route.** A stretch's numbers come from whatever
   streetcars actually ran over it in the chosen window. If nothing ran there, there's nothing
   to show. Diversions don't change what was measured; they change where measuring happened.
2. **Routes are a lens, worked out from observation.** A route's line is the track its cars
   actually used in the last 3 days. Diversions are never maintained by hand; the nightly
   **track check** flags anything the map can't see.
3. **Every number carries its time.** Track with no streetcars for 3 or more days is drawn
   faded, and its tooltip says when a streetcar was last there, with the route's latest TTC
   alert. Old data isn't wrong, but it's labelled as old.
4. **A long closure starts a fresh record.** If a stretch has no streetcars for 14 or more
   logged days and service then resumes, only data from after the reopening counts. Track
   that's been rebuilt is never averaged with how it was before. Service means at least 10
   passes in a day: a single car crossing a closed stretch (a yard move, like one on Queens
   Quay East on 16 Dec 2026) doesn't count as reopening and wipe its record.
5. **The window ages everything else out.** The site offers yesterday and the last 7, 30 and
   90 days (the default). There is deliberately no "all time" view: it would mix seasons,
   construction and track changes into one number. The raw archive is the long-term record,
   and anything longer-term can be rebuilt from it when it's actually wanted.

The aim is consistency, not completeness: the site shows what streetcars actually
experienced on each stretch of track, and when.

---

## Assumptions, and how you'd notice if one breaks

This is the most useful section when something looks wrong.

| The system assumes… | If it's wrong… | How you'd notice |
|---|---|---|
| Every street streetcars run on is in some saved schedule shape | Cars there match no track; that stretch has no data | **Track check** on the drafts page flags the route and place |
| The schedule's route shapes are what cars do | Route cards include track the route doesn't use | Fixed by observed patterns; a route card with odd length or totals |
| Fleet numbers 4400–4699 are streetcars | Buses counted as streetcars or vice versa | Odd "cars in service" or bus counts |
| The feed lists every car in service | Missing cars look like big gaps (waits too high) | "Cars seen" well under 100% at a stop while neighbours are fine |
| The schedule in effect is saved | No waits or scheduled counts that day | Waits view says "no headway data"; fleet post missing |
| Positions about every 30 s | Coarser timing, more smearing at stops | Very few samples; faint lines that stay faint |
| The Pi is on and online | Gaps in the archive | "Updated" date at the bottom of the panel is stale |

---

## Health checks

- **Site:** the panel's footer says when it was last updated. More than a day old means
  something stopped.
- **Drafts page** (`/drafts.html`): the **Track check** box at the top. "All streetcars stayed on
  known track" is healthy. A warning lists the route, *new* or *ongoing*, and where.
- **Waits tooltip:** "cars seen" should be roughly 85–100%. A single stop far below its
  neighbours is a detection problem, not real service.
- **Bluesky:** a thread each morning. No thread usually means no draft (nightly run failed) or
  the bot switch is off.

On the Pi (SSH), the quick looks:

```bash
systemctl list-timers --all | grep -E "ttc|bot"
journalctl -u ttc-delays-nightly.service -n 30
systemctl status ttc-streetcars.service
cat /mnt/strada/ttc-backup/last-backup.txt   # should be within the hour
```

---

## Known weak spots

- **Terminal layovers.** Waits under 3 minutes near the ends of a line can still show as delay.
- **Crowding.** The feed has a crowding field, but streetcars mostly report "empty" (their
  passenger counters may not be live). Not used.
- **A few odd stops** with low "cars seen" (e.g. King St East at Sumach on the 504) aren't
  explained yet.
- **Blockages and short detours count as long waits.** A stop is left out only when most of its
  day is missing. On Nov 24 the 506 had no car at Dundas East at Parliament from 17:33 to 18:53,
  around a blocked track and then a detour that passed the stop by: with that gap the average
  wait was 10.4 min (2.1× scheduled, 34% over 10 min), without it 8.3 (1.7×, 30%), and it was
  the day's longest-wait post. Riders did go without a car, though some may have been sent
  elsewhere during the detour. Handling detours separately is parked.
- **Power cuts leave junk in the day's file.** If the Pi loses power mid-write, the unflushed
  tail of the daily CSV comes back as a run of zero bytes stuck to the next row (Nov 30, a
  tripped breaker at about 10:03: one bad row, about 3 minutes of positions lost). The
  pipeline's reader (`read_positions` in `common.py`) skips any row that doesn't parse and
  prints how many it skipped, instead of stopping the nightly run. The raw file is left as it
  is. A large skip count in the log means something worse than a power cut.
- **No off-site copy.** The archive is backed up to an SSD on the same Pi (see *Backups*),
  but a fire or theft would take both. An off-site copy is still to do.
- **Early days.** Clean runs and "usual" comparisons settle after a few weeks of data. The
  bot's "usually" comparisons start after 7 days.
- **Lines 5 and 6** (Eglinton, Finch West) aren't in the TTC's live feed yet.

---

## Recipes

| To… | Do this |
|---|---|
| Pause the bot | Delete `~/ttc-streetcars/delays/bot-enabled` on the Pi (create it again to resume) |
| Apply a method change to past days | On the Pi: `cd ~/ttc-delays/pipeline && python3 nightly.py --rebuild --include-today` (~12 min). Or process on the laptop from copies of `data/`, `static/` and the work files (same code, same results), copy the new `agg/` files to the Pi, then run `nightly.py` there without `--rebuild`. Bump the replay cache name in `nightly.py` if the replay changes, and `MATCHING` in `build_site.py` if clean runs stop being comparable |
| Fix a stalled GitHub Pages deploy | `gh api -X POST repos/Freems88/ttc-streetcar-delays/pages/builds` |
| See what the bot would post | `python post.py morning --dry-run` on the Pi |
| Add a yard to ignore in the track check | `YARDS` in `pipeline/process_day.py` |
| Get a file back from the backup | Copy it from `/mnt/strada/ttc-backup/snapshots/<date>/…` (or `current/` for the latest) |

---

## Where things live

| Place | What |
|---|---|
| GitHub `Freems88/ttc-streetcar-delays` | All the code; the built site on the `gh-pages` branch |
| Domain `stuckin.to` | Points at GitHub Pages (A/AAAA records on the apex, `www` CNAME); `nightly.py` writes the `CNAME` file on each publish |
| Pi `~/ttc-streetcars/data/` | The raw archive: one file per day, plus alerts |
| Pi `~/ttc-streetcars/static/` | Saved TTC schedules |
| Pi `~/ttc-streetcars/delays/` | Working files: track map (`network.json`), per-day results (`agg/`), drafts, the built site |
| Pi `~/ttc-delays/` | The Pi's copy of the code, updated each night |
| Pi `~/ttc-streetcars/bot.env` | Bot login (owner-only; never in the repo or the backup) |
| Pi `/mnt/strada/ttc-backup/` | The backup on the 1 TB SSD: `current/` plus dated `snapshots/` |

### Backups

The logger writes to the SD card; the SSD (1 TB, ext4, label `strada`, mounted at
`/mnt/strada` by UUID with `nofail`, so the Pi still boots without it) holds the backup.
`pi/ttc-backup.sh` runs hourly:

- `current/` mirrors `~/ttc-streetcars`, minus the venv, the built site and the Bluesky secrets.
- The first run after 5 am makes `snapshots/YYYY-MM-DD`. Unchanged files are hard links to the
  previous snapshot, so each costs only what changed. Kept 90 days.
- The mirror follows deletions; the snapshots are what protect against a deleted or corrupted
  file. If the SSD is missing the run fails and logging carries on regardless.

Why this way round (SD primary, SSD backup): the archive is only about 2 GB a year, so space
isn't the issue, and a USB drive that drops out would stop the logger. Revisit if the archive
grows a lot (more systems), when the SSD becoming primary starts to make sense.

---

## Glossary

- **Clean run**: how fast the best 10% of real daytime passes get through a stretch, stop included.
- **Delay**: average time minus clean run, per 100 m.
- **Excess wait**: extra waiting at a stop compared with cars arriving exactly on schedule.
- **Headway**: the time between one car and the next on the same route at the same stop.
- **Pass**: one car's continuous trip along one piece of track.
- **Pattern**: the track one route uses in one direction.
- **Piece / slice**: a one-direction stretch of track / one 25 m bit of it.
- **Service day**: 4:00 am to 4:00 am, so late-night cars count with the evening before.
- **Track check**: the nightly warning about streetcars on track the map doesn't have.

---

## Decisions worth remembering

- **Observational only:** no dollar costs, no one-off traffic counts.
- **Colour scale:** magma, breaks at 0 / 8 / 15 / 30 / 60+ s per 100 m. Recheck once there are a
  few weeks of data, then keep fixed.
- **Route patterns observed, not scheduled** (2 Nov 2026, after the schedule's diversions were
  found to be pulling routes off where cars actually ran).
- **The data rules above** (2 Nov 2026): windows of yesterday / 7 / 30 / 90 days, no all-time
  view, stale track faded, a fresh record after 14+ days closed, routes from the last 3 days.
- **Bot posts yesterday, not today,** as one thread; no service-change posts.
- **Trends delay on each route's usual track** (18 Dec 2026), not scaled up from whatever was
  measured, after the 510/509 turn-backs of 22 Nov raised the question of whether the 510
  had really slowed. On track common to before and after it had, a little: cars queue to get
  into Queens Quay loop, now shared by the 510A and 509. The same look found Spadina's waits
  much steadier (excess wait at Spadina Station to Queen 1.48 to 0.82 min, 1-21 Nov against
  23 Nov-17 Dec, while other routes got slightly worse), which Trends' route-wide wait
  understates, because the stops south of King are measured against a schedule that still sends
  both branches there. The route-level "mostly buses" rule for waits was dropped then too: the
  stop-level rule already covered it, and it left the 509 with no waits at all.
- **Turn-ban and transit-priority comparisons** are shown with care: placement isn't random, so
  they describe, they don't prove.
- **Cars placed at the closest track** (25 Nov 2026). Until then a car carrying on along a
  piece was placed at the furthest-back track within 35 m, a median 32 m behind its own
  position, from the first day. A viewer's-eye check found it: the tour's walking beat showed
  the streetcar arriving about when the walker did, because a car standing at the far stop was
  drawn short of it and the wait there was counted as riding. Compared on the 27 days to
  Nov 24: the median matched position went from 32 m off the fix to 0.2 m; journey times over
  47 long stretches stayed within about 1% of timings taken straight from the raw log (as
  before); but the delay total fell 7% (24,011 h to 22,230 h), because stop time had been
  recorded about 32 m before the stop the clean run allows it at, showing as delay there while
  the allowance went unused. Average minus clean run, before the clipping at zero, barely moved
  (21,440 h to 21,374 h). Delay at signals now peaks 25-50 m before them, not 50-75 m.
  Short turns, cars in service and the track check are unchanged, and waits all but. All past
  days were reprocessed; the signal and stop zones kept their sizes.
- **Stop jogs straightened for drawing only** (17 Nov 2026): fixing the pieces themselves
  would break "pieces never change"; each jog adds only ~2 m of length, which doesn't matter
  to the delay numbers. A curve-fitting version caught a few more jogs on gentle bends but
  added wobbles of its own, so it's a straight-line fit. Some jogs are left on bends and near
  piece ends.
- **The replay never waits on the street map** (25 Nov 2026): the page used to show nothing,
  stuck on "Loading yesterday's streetcars", until the map from OpenFreeMap had fully loaded,
  so one slow or stalled request there held up everything. Now the map opens on a bare dark
  style of our own and the streets are swapped in when they arrive (three tries), alongside
  the data download. The bare style matters: until some style has loaded, MapLibre won't
  move the camera at all (no pan, ride-along or tour). The tour alone gives the streets up to
  4 s before starting. A failed data download is tried twice, then offers "Try again".
- **Replay cars** (17 Nov 2026): glowing dots when zoomed out (below zoom 15), where a 30 m car is
  a pixel or two and drawings would pile up; zoomed in, cartoon Flexitys in TTC livery. Each car
  is five upright sprites, one per section, placed along its own track, so it bends round
  corners by itself; each section is drawn from the nearest of 24 directions to the one it faces
  on screen, and turned on screen by what's left so the sections line up along the track
  rather than stepping like stairs. The drawings are made in the browser as needed by
  projecting a box at the map's tilt (in 10-degree steps; drawn for one tilt and seen at
  another, a car's sections no longer line up) and mapping flat drawings onto its faces
  (`replay.js`, `tramSprite`). Only two tilt steps' drawings are kept at once. Drawn from photos: white bands above and
  below the windows, black bellows, blunt ends, glare on the glass, grey roof equipment,
  pantograph on the short section behind the cab, and doors on the right side only (the cars
  run one way). A halo on the ground under each car (white under the followed one) and the
  trails carry the route or speed colour, so the trails stay the legend. They're sized in
  metres, so they grow with the map and shrink with distance, but larger than life: 5x at
  zoom 15, easing to life size by zoom 18.5 (`tramScale`; any larger and cars queued at a
  stop overlap, and their tails poke into intersections); a car's ends carry on straight past
  the ends of its trip's track. Following a car flies to zoom 16.
