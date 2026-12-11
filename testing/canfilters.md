# The CAN filters of Automate, on the device

Command: `.\test.ps1 canfilters` (the bench unit: `-DeviceId 14c19f457fd9`), or by hand `python tools/testbench/obd/can_filters_bench.py [--dut localhost:18081] [--pcan PCAN_USBBUS1] [--no-page] [--out DIR]` behind `ssh -N -L 18081:<the unit's address>:80 rpi001`

Needs: the main firmware on the unit on the bench AP, ECU sim v2 as the car, the PC's PCAN on the unit's bus at 500 kbit/s, the supply above the sleep voltage; for the page leg node, Chrome and the Playwright devDependency of tools/webui_preview

The index row and the other stages: [../TESTING.md](../TESTING.md).

## Tools, wiring, procedure

- **Tools:** a PEAK PCAN-USB on the PC with python-can 4.6.1 (`interface="pcan"`); ECU sim v2 (firmware v1.00-16 on the day of the record) with its HS CAN at 500 kbit/s, 11-bit OBD answers on; Python 3 on the PC; for the page leg node 20 or later, Chrome and Playwright (`npm install` once in `tools/webui_preview`).
- **Wiring:** the unit in ECU sim v2's OBD socket (pins 6 and 14 = HS CAN, pin 16 = the supply); one PCAN channel on the simulator's DB9 J2, which is that same bus. The other PCAN channel sits on DB9 J3 (MS CAN, 125 kbit/s) and is not used: the bench finds the right channel by listening, so swapped plugs do no harm. The bus is terminated by the simulator.
- **Host setup:** the unit reachable through the bench Pi (`rpi001`); `test.ps1` opens the tunnel on port 18081 itself.
- **Procedure:** `.\test.ps1 canfilters -DeviceId <id>`; nothing to prepare on the unit, its tables and autopid settings are saved first and put back at the end.
- **Pass:** the last line is `CAN FILTERS PASS` (every check `[ok]`, the planned restarts counted, no new E line, no new fault, no unexpected restart). Any `[FAIL]` line names the check; the answers of the test route and the page's screenshots are in the run's folder.

## What it covers

The firmware's half of the CAN filters list the web UI got on 2026-11-14
([probe_can_filters.md](probe_can_filters.md) has the page over the mock),
and the page itself on the unit.

The frames come from the PC's PCAN, so every value is known: 0x284 (the
vehicle's filter, `02 1E 02 1F 0B 7C 4E 20` = 30 km/h, later 60), 0x3B3 (a
custom filter, 5 then 7), 0x4D0 (a custom filter on a multiplexed message:
page 1 reads 40, page 2 reads 80), the 29-bit 0x18FEE000 (a custom filter,
34; until 2026-12-03 the frame was 0x18DAF110, which the OBD chip takes for
an ECU's answer, see the record of that day), each every 50 ms; 0x6F1 is
sent by nobody. ECU sim v2 acknowledges
them and answers the standard PID; the unit's own protocol on it is the
11-bit one at 500 kbit/s (6).

- **f0** the unit, its tables and autopid settings saved; the PCAN channel
  on the unit's bus found by listening while the unit asks the car one
  standard request (the adapter's two plugs may be swapped: the bench
  takes the other channel by itself and says so); Automate on with its
  three switches on.
- **f1** a table of five filters and nothing else, across a planned
  restart: the four values of the 11-bit IDs arrive, the 29-bit ID is
  read too (the window opens on the protocol of the ID's width), the ID
  nobody sends stays empty.
- **f2** Test for a filter (`POST /api/autopid/test` with `filter`): the
  frame whole with its data and two values, the exchange (`ATH1`,
  `ATCRA284`, `ATCAF0`, `ATMA`, the frame, `ATCAF1`, `ATCRA`); a
  multiplexed message read page by page, with no value for a page that
  never comes; a 29-bit ID with `ATTP7` ahead of its receive filter and
  `ATTP6` at the end; a filter without parameters shows the frame; an ID
  nobody sends answers not ok with the reason after the listen time; the
  four refusals (no ID, an ID beyond 29 bits, a listen time of 10 ms, an
  expression that does not parse) are 400 with a reason.
- **f3** a standard PID beside the filters is read between the windows,
  and the filters' values follow the bus (30 to 60, 5 to 7).
- **f3b** behind a row that leaves the chip on the 29-bit protocol: a
  custom row whose init is `ATSP7` and no other PID (so nothing brings
  the car's protocol back); the PCAN hears that row go out as a 29-bit
  request and nothing else from the unit (nobody answers the row, so the
  unit sends no flow control); the 11-bit filters go on following the bus
  (60 to 30, 7 to 5) and the 29-bit one reads; then the table with the
  standard PID again: the filters follow the bus and the PID is read (its
  first reading may come a moment behind the filters' values and is waited
  for, 15 s at most).
- **f3p** the unit's own page in Chrome (`can_filters_page.mjs`, skipped
  with `--no-page`): the CAN filters list on Custom PIDs with its live
  values (the 29-bit ID's too); Add CAN filter, the ID typed as a plain
  `644` reads `0x284` (decimal, as on the 4.x page) and as `0x284` the
  same, a listen time, an expression and a unit; Test shows the whole
  frame and 60 km/h; Apply Configuration, the unit's table carries the
  filter as typed with no tag, the unit reads it and the row shows it
  live; on Vehicle Specific the vehicle's filter under its name, and a
  filter added there arrives tagged `profile` and is read. Since
  2026-11-23 (p6, a user's report: "Rejected: filter 0: frame_id required"
  under Standard PIDs): Add CAN filter on Custom PIDs and no ID typed, then
  Apply on Standard PIDs sends nothing to the unit and its table is as it
  was; the page opens Custom PIDs with the cursor in that filter's ID
  field, the line under the list names the filter, the toast names the
  tab, nothing reads "Rejected"; the row is removed again, so the table
  stays as the legs before left it. Since 2026-12-11 (p8 and p9, the line
  with Class, Min and Max of a parameter,
  [probe_param_class.md](probe_param_class.md)): the parameter row of the
  filter added before ends in an arrow, closed and not marked, with
  nothing of the line in the page; opened, the line has the three fields,
  empty; Class "Speed", Min 0 and Max 250 typed in and applied are on the
  unit as `speed`, 0 and 250 (numbers), the rest of the parameter as it
  was, and the unit goes on reading 60; with Max 50 the unit takes no
  reading of the filter in 12 s (none at all: one asked before the table
  changed is not stored either) while the vehicle's filter on the same
  frame reads 60; with Max emptied the key is gone from the unit's table,
  the class and Min stay and the value is back. On Standard PIDs the
  standard PID's parameter has the line too: with Min 100000 the unit sets
  the value to the limit (a standard PID is not dropped), with Min emptied
  the parameter is on the unit as it was and the first value the unit
  shows is the car's own.
  No page error. Screenshots in the run's folder.
- **f4** the switches, a planned restart each: `specific_enabled` off =
  the vehicle's filters rest (the page's one too) while the custom filters
  and the PID go on, and Test still reads a resting filter's frame;
  `custom_enabled` off = the opposite.
- **f5** the tables and the settings go back and are read back as found;
  no new E line in the unit's log ring, no new fault, no restart beyond
  the planned ones.

The run puts its own table in before anything is listened for, so that no
row of the unit's own tables decides what the chip is on.

## What it does not cover

- **A car.** The car is ECU sim v2 and the broadcast frames come from the
  PC's PCAN: four IDs at 20 frames a second each, the 29-bit one among the
  11-bit ones on the same bus at the same time. A car's bus carries a
  thousand frames a second and more. The window's receive filter is the
  chip's own; what a flood does to the monitor path is the subject of
  [atma_flood.md](atma_flood.md), not of this bench.
- **250 kbit/s.** The pair 8 and 9 is in the mapping
  (`ap_flt_window_proto()`, the host test `test_flt_window_proto`) and has
  not been on a bus.
- **A car whose own OBD protocol is the 29-bit one.** Leg f3b puts the
  chip there with a row's `ATSP7`; ECU sim v2 stayed set to its 11-bit
  answers.
- **A bus on which something keeps sending frames to the tester's
  address.** The stage's own frames are chosen so that the chip takes none
  of them for an answer. A request that draws such frames without end is
  held for up to 10 s (the record of 2026-12-03); how the unit polls on
  such a bus is not measured here.

## Records

**2026-12-11 13:32, `.\test.ps1 canfilters -DeviceId 14c19f457fd9`: `CAN
FILTERS PASS`, 84 checks, four planned restarts, 172 s** (report
`test-reports/2026-12-11_1332_canfilters.md`), on the build in which a
reading is stored only in the tables it was asked from (image 4,533,136
bytes, sha256 `a564c45d50fe...`, [tablechange.md](tablechange.md)), with
p8 and p9 strict: with Max 50 the filter's parameter showed no reading at
all in 12 s (the run of 12:53 allowed one that had been asked before the
table changed), and with Min emptied the first value `EngineRPM` showed
was 800, after 1 s (100000 first in the run of 12:53).

**2026-12-11 12:53, `.\test.ps1 canfilters -DeviceId 14c19f457fd9`: `CAN
FILTERS PASS`, 84 checks, four planned restarts, 171 s** (report
`test-reports/2026-12-11_1253_canfilters.md`), on the build with the line
for Class, Min and Max of a parameter (image 4,532,656 bytes, sha256
`e625738ef14c...`, put on the unit with `upload_confirm_bench.py --no-cut
--no-sleep`: `UPLOAD CONFIRM PASS`, 4 checks, slot `ota_1`). The 19 new
checks are p8's and p9's. p8: the filter's parameter on the unit as
`{"name":"NewFilter","expression":"[B4:B5]/98","unit":"km/h","class":"speed","min":0,"max":250}`,
60 read 1 s after Apply; with Max 50 no reading in 12 s, the vehicle's
filter on the same frame at 60; with Max emptied
`{..."class":"speed","min":0}` and 60 again. p9: `EngineRPM` with Min
100000 read 100000; with Min emptied the parameter as before and 800 after
2 s.

**2026-12-11 12:45, the first run with the new legs: `CAN FILTERS FAIL`, 2
of 84** (the last check of p9 and with it the page leg's verdict; report
`test-reports/2026-12-11_1245_canfilters.md`). The check read `EngineRPM`
once, right after the table without Min was applied, and found 100000. The
page and the table were right (the unit's table had no `min`). What it
met is the poller's: a reading that was asked from the table before lands
after the tables were replaced. The poller copies the row it asks and its
parameters, asks outside the lock, and stores the value at the row's old
position when the reply is in (`autopid_poller.c`, `ap_runner_publish()`);
a table that comes in between clears the stored values first
(`autopid_reload_config()`), and the late reading is stored behind it,
judged by the old row's limits. Here the position was the same parameter,
so the old limit stood for one more reading (the run of 12:53 saw it too:
100000 first, 800 two seconds later). By hand the same day, 20 table
changes from a table with one standard PID (Min 100000, a 100 ms cycle) to
a table with no PID and one CAN filter on an ID nobody sends (0x6F1): **in
17 of 20 the filter's parameter read 100000**, from 0.03 to 0.68 s after
the table was taken, with one time stamp, and kept it for the 3 s watched
(nothing reads that filter, so nothing replaces it). The firmware of that
run was as it had been, and the two checks that can meet the reading let
it stand for the run of 12:53: p8 let one reading stand that was there at
the first look and whose time stamp never moved, p9 waited for the car's
own value (25 s at most) and printed the first value it saw. Fixed the
same day as a change of its own (a reading is stored only in the tables it
was asked from; the stage `tablechange`, [tablechange.md](tablechange.md),
has those steps as its t1), and the two checks are strict since the run of
13:32.

**2026-12-11 09:03, `CAN FILTERS PASS`: 65 checks, 4 planned restarts, 145 s** (`test-reports/2026-12-11_0903_canfilters.md`), on the tree with components pull requests 19, 20 and 22 (overkillthemighty) merged, our part on top and the two parts built from pull request 21 (the while rules on a group, the car's-bus filters read by the CAN interface; the pull request itself is not merged), uncommitted, every new setting at its default (image 4,531,280 bytes). With `filters_via_can` off, as here, a filter is read in the OBD chip's windows as before; the setting itself is judged by `.\test.ps1 grouprules`.

**2026-12-03 01:50, `.\test.ps1 canfilters -DeviceId 14c19f457fd9`: `CAN
FILTERS PASS`, 65 checks, four planned restarts, 149 s**, on the
6.0.0-beta.17 release image (sha256 `6a7c9f0c`), with the bench's 29-bit
frame changed to 0x18FEE000 that night. Leg f3b: the filters went on
reading 1 s after the row's table, the PCAN heard `18DB33F1` from the unit
and nothing else; back on the first table the filters followed after 1 s
and `EngineRPM` 800 was read 1 s behind them.

**2026-12-03 00:25, the stage as it was, on that image: `CAN FILTERS FAIL`,
1 of 64 checks** (leg f3b, "back on the table with the standard PID": the
filters' values there, `EngineRPM` not yet read). The cause was the bench's
own frame, not the filters. 0x18DAF110 has the tester's address (F1) where
an ECU's answer has it, and its first data byte, `11`, reads as the first
frame of a long answer. With the row on the 29-bit protocol asking `0100`,
the OBD chip (MIC3624 V2.3.24) took the bench's frame for that row's
answer, sent flow control to 0x18DA10F1 at every frame and printed for as
long as the unit listened, about 5,300 bytes in one request. Since the fix
for GitHub issue #1114 a request waits while the chip keeps printing, up to
10 s (it ended after 1.5 s before, whatever the chip was printing). From a
restart, 6 of 6 cycles: the filters back 10.0 to 10.4 s after the table
change, the standard PID 12.3 to 12.4 s (2 s on 6.0.0-beta.16, 2026-11-30).
A frame on another ID with F1 in that byte and a first-frame byte
(0x18FEF100) was taken the same way (flow control to 0x18FE00F1);
0x18FEE000 is not taken. The check had also read the PID at the very moment
the filters' values arrived, which the 2 s had hidden: it waits for the PID
now. The firmware is as it was built.

**2026-11-27 00:04, `.\test.ps1 canfilters -DeviceId 14c19f457fd9`: `CAN
FILTERS PASS`, 64 checks, four planned restarts, 146 s** (report
`test-reports/2026-11-27_0004_canfilters.md`), on components pull request 15
(a filter listens on its bus) with our part on top, image sha256 `24c65fc1`.
The same on the pull request's image alone (`743608a3`, 2026-11-26 22:50,
`test-reports/2026-11-26_2250_canfilters.md`): 64 checks, 145 s. The stage's
filters are all on the car's own bus, which that change leaves as it was; a
filter on MS, single-wire or CH CAN is the leg `listen` of
[autopid_bus_bench.md](autopid_bus_bench.md), and the Bus field of a filter
on the page is `tools/webui_preview/probe_filter_bus.mjs` (28 checks).

**2026-11-23 10:29, `.\test.ps1 canfilters -DeviceId 14c19f457fd9`: `CAN
FILTERS PASS`, 64 checks, four planned restarts, 144 s** (report
`test-reports/2026-11-23_1029_canfilters.md`), on the build with the page's
check for a CAN filter without an ID (image sha256 `0d8ab3014c05...`, put on
the unit with `upload_confirm_bench.py --no-cut --no-sleep`: `UPLOAD CONFIRM
PASS`, 4 checks, slot `ota_0`). The five new checks are p6's: no table sent,
Custom PIDs open with the cursor in the CAN ID field of `NewFilter_2`, the
line "Not sent: the CAN filter NewFilter_2 has no CAN ID. Enter the ID of the
frame it reads, or remove the filter, then Apply Configuration again.", the
toast naming Custom PIDs, nothing reading "Rejected".

**2026-11-23 10:12 and 10:29, the report reproduced on the unit's own page,
by hand in Chrome, before and after.** A user's report: on Standard PIDs,
seven scanned PIDs ticked, Apply Configuration answered "Rejected: filter 0:
frame_id required"; the same PIDs added one by one afterwards went through.
The steps: Custom PIDs, one click on Add CAN filter, no ID typed, then
Standard PIDs and Apply Configuration. On the unit as found (6.0.0-beta.14,
build `v6.0.0p-beta.14-5-ga1ebe97-dirty`, slot `ota_1`, 29 PIDs and no
filter in its table): the page sent the table with
`{"name":"NewFilter","frame_id":0,...}` in `filters`, the unit answered HTTP
400 `{"error":"filter 0: frame_id required"}`, the line under the Standard
PIDs table read "Rejected: filter 0: frame_id required" and the toast
"Config rejected: filter 0: frame_id required"; the unit's table was byte
for byte as before; after a reload Custom PIDs showed no filter (the row was
never stored), which is why the reporter's second try worked. On the build
with the fix the same steps sent no table: Custom PIDs opened, the cursor in
the CAN ID field of NewFilter, the line and the toast as in p6.

**2026-11-14 04:23: `CAN FILTERS PASS`, 59 checks, 152 s, on the final
image of the day** (report `test-reports/2026-11-14_0423_canfilters.md`).
The same morning the AutoPID matrix bench ran on that code as the
window's regression: its filter leg green (the simulator's broadcast on
0x0C0 decoded, an ID nobody sends empty), see
[autopid_matrix_bench.md](autopid_matrix_bench.md) for its other legs.

**2026-11-14 04:05, `.\test.ps1 canfilters -DeviceId 14c19f457fd9`: `CAN
FILTERS PASS`, 59 checks, four planned restarts, 153 s** (report
`test-reports/2026-11-14_0405_canfilters.md`), on the build with the
legacy firmware's two window rules back (the formatting off, the protocol
of the ID's width). The 29-bit ID read within a second of the restart; its
test: `ATTP7`, `ATCRA18DAF110`, `ATCAF0`, `ATMA`, `18DAF110 11 22 33 44`,
`ATCAF1`, `ATCRA`, `ATTP6`; behind the `ATSP7` row the 11-bit values
followed the bus within a second. Stack headroom read on the unit after
filter windows and filter tests: the poller 9,208 B, the HTTP server task
7,224 B.

**2026-11-14 03:55, the same bench with `--no-page` on the build before
that one: 5 of 42 red, the reproduction.** Ali had asked how v4.50 handled
the filters: it tried protocol 7 for a 29-bit ID and 6 for an 11-bit one
(8 and 9 likewise) before the receive filter, and v6 did not. On that
build the 29-bit filter never got a value on this 11-bit car, its test
found no frame (no `ATTP` in the exchange), and behind the `ATSP7` row the
11-bit filters went stale: 60 and 7 stayed while the bus said 30 and 5.

**2026-11-14 03:39: `CAN FILTERS PASS`, 52 checks, 141 s**, the first
complete run (before the 29-bit legs existed).

**What the bench found on the way to that first run:**

- **Run 1 (03:21, 8 of 36 red), a defect older than this change.** The
  speed frame arrived as `02 1E 02` and the multiplexed pages as `01 28`
  and `02 50 00`: the window monitored with the OBD chip's CAN auto
  formatting on, which reads a frame's first byte as a length. `[B4:B5]`
  had no bytes, so the vehicle's filter never got a value. The frames of
  the earlier benches all started with a byte that is no valid length
  (they came whole, tagged `<DATA ERROR`). Fixed in `autopid_filter.c`:
  `ATCAF0` for the window, `ATCAF1` behind it, as v4.50 had it.
- **The same run:** its first tests ran on the unit's own tables, whose
  rows set `ATSP7`, and a test of an 11-bit ID found no frame while the
  chip sat on that protocol. Taken for the bench's own mistake then; it
  was the second thing v4.50 did and v6 did not (the record of 03:55).
- **Run 2 (03:30, 1 of 36 red), a defect of the new test route.** The
  multiplexed test answered `[40, null, null]` with both pages in its
  exchange: the handler let the poller go before it read the frames out,
  and the poller's next window took the same slots. The handler reads them
  first now.
- **Run 3 (03:35): PASS, 36 checks**, before the page leg was added.

## Traps

- The PCAN's two plugs are swapped on this bench at the moment. The bench
  listens before it sends, so it never puts 500 kbit/s frames on the
  simulator's MS CAN.
- A bench with broadcast frames should use first bytes 01 to 07 on
  purpose: a first byte that is no valid length hides the formatting
  defect of run 1.
- A bench's own 29-bit frame must not look like an answer to the tester: no
  F1 in the byte of the address it is sent to. On the 29-bit protocol the
  chip takes any such frame for the reply to the request that is out,
  whatever its ID, and a first data byte of `1x` makes it a long reply that
  never ends (the record of 2026-12-03).
- A probe of leg f3b must restart the unit first, as the stage does:
  without it a row whose init is `ATSP7` alone asks on the header that the
  unit's own table left behind, and nothing reproduces.
- The log ring spans restarts: the bench compares it with what it held at
  the start instead of counting from zero.
- `test.ps1` holds port 18081 for its tunnel: a second session's tunnel on
  that port makes the stage stop at once.
- On a build older than 2026-12-11 a value read right after a table was
  applied may be a reading asked from the table before (the record of
  12:45 that day): there, wait for the next reading before judging what the
  new table does. Since the fix ([tablechange.md](tablechange.md)) such a
  reading is not stored, and p8 and p9 judge the first thing the unit
  shows. For a parameter that is to stay empty look at the time stamp
  (`ts_us` of `GET /api/autopid`) too, not at the value alone.
