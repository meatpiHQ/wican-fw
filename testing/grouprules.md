# A group held by a rule, and the car's-bus filters read by the CAN interface

Command: `.\test.ps1 grouprules` (the bench unit: `-DeviceId 14c19f457fd9`), or by hand `python tools/testbench/obd/group_rules_bench.py [--dut localhost:18081] [--pcan PCAN_USBBUS1] [--only r,h] [--out DIR]` behind `ssh -N -L 18081:<the unit's address>:80 rpi001`

Needs: the main firmware on the unit on the bench AP, ECU sim v2 as the car on its OBD socket, the PC's PCAN on the unit's bus at 500 kbit/s

The index row and the other stages: [../TESTING.md](../TESTING.md).

**A group held by a rule, and the car's-bus filters read by the CAN interface** (prints `GROUP RULES PASS`; about 4 min, four planned restarts). Two things that came out of components pull request 21 by overkillthemighty. The pull request itself was not merged (Ali, 2026-12-11): these two parts were built on their own, and its third part, the OBD chip listening on a second bus while nothing is polled, was left out.

- **A while rule may wait before its undo (`hold_s`) and ignore a value that got old (`fresh_s`)**, so a group of the tables polls only while the car says it is on (GitHub issue #1048). A rule that let its group go because the value got old takes hold again when the value comes back as it was. With every group switched off, nothing is asked of the car: no periodic fault code scan and no search for the car either.
- **With `filters_via_can` on, the CAN filters of the car's own bus are read by WiCAN's CAN interface**, which hears the bus all the time, so a frame a car sends once is not missed between two windows of the OBD chip (GitHub issue #1109).

## Procedure

- **The car's value:** the PC's PCAN sends frame `0x4B0` on the unit's bus (the bench finds the channel by listening), its first byte the "power mode": every 200 ms for the rule legs, one frame at a time for the legs about a frame sent once. A CAN filter of the table reads it as `BQ_PWR`.
- **What the unit asks of the car** is read on the same PCAN channel: every frame to `0x7DF` and to `0x7E0` to `0x7E7`, with its service byte and the time. That is how the silence is judged, and how the fault code scan (service 03) is told from the polling (service 01).
- **The rule of issue 1048**, with short times: `{"on": "autopid.param", "match": {"param": "BQ_PWR"}, "when": [{"value": "${autopid.BQ_PWR}", "op": ">=", "val": 1}], "do": "autopid.group", "with": {"group": "bq_drv", "enabled": true}, "undo": true, "hold_s": 4, "fresh_s": 6}`. The group `bq_drv` is off at start and holds one standard PID.
- **The rule of issue 1109:** `{"on": "autopid.param", "match": {"param": "BQ_PWR"}, "do": "autopid.group", "with": {"group": "bq_drv", "enabled": true}, "cooldown_ms": 10000}`: the car announces itself once, the polling starts.
- **For the feed** the unit's CAN interface is switched on in listen-only mode at 500 kbit/s, and the periodic fault code scan is set to 1 minute, so that a scan is due while every group is off.
- The unit's own rules, tables and settings are put away for the run and put back.

## Legs

| Leg | What |
|---|---|
| r0 | preflight: the unit, the build knows `filters_via_can`, the tables and the settings saved |
| r1 | the rule (one restart): the group off at start and the rule listed, not active; power mode 1: the group is switched on, the rule active, the group's PID read |
| r2 | the bus goes quiet with 1 as the last value: `GET /api/events/rules` shows `undo_in_s` counting, the group goes off between 8 and 16 s after the last frame (`fresh_s` 6 + `hold_s` 4), the rule is not active |
| r3 | the same value comes back: the group is on again within 12 s |
| r4 | the value says off (0): the group goes off after the hold; on (1): on again |
| r5 | new tables while the rule is active (the same ones, applied again): the group is switched on again within 8 s |
| r6 | for comparison, no verdict: ten frames sent once each, 1.5 s apart, each with a value of its own, read through the OBD chip's windows (300 ms every second). How many reached the filter is a metric |
| h1 | the feed (one restart: `filters_via_can` on, the CAN interface on in listen-only mode): `stats.filters_via_can` says active with one subscription; the group is off |
| h2 | silence: until 80 s after the restart, past the minute at which the periodic scan is due, the PCAN sees no frame from the unit; the filter has no value, the group is off |
| h3 | ONE frame: the filter has its value within 3 s, the rule switches the group on within 4 s, the feed's counters rose by one frame, the unit asks the car (service 01), and the fault code scan that was due comes (service 03) |
| h4 | ten frames sent once each while the chip polls: all ten reach the filter, none dropped |
| h5 | the feed follows Automate (one restart, Automate off): while frames go by for 5 s the feed is not active and counts nothing |
| z | restore: the tables and the settings as found, no E line of `autopid`, `event_manager`, `obd_chip`, the poller's stack headroom, the heap's floor, only the planned restarts |

Not in the stage, each a host test: one event's "no" that a good live value outlives (`event_manager`, `test_an_events_no_does_not_outlive_a_good_live_value`); when the chip has nothing to ask and whether that is for a group that is off (`autopid`, `test_chip_quiet`); which filters the CAN interface feeds and when a frame is evaluated (`autopid`, `test_hs.c`). Not in any test: the feed in a voltage pause with pause mode "everything" and asleep (read, not run: the same line of code as Automate off, which leg h5 holds).

## Records

**2026-12-11 08:48, `GROUP RULES PASS`: 34 checks, 203 s, four planned restarts** (`test-reports/2026-12-11_0848_grouprules.md`), on firmware `dev-v6` 5120264 with wican-fw 1117 and components `main` 62c0a24 with pull requests 19, 20 and 22 and our part on top, uncommitted (image 4,531,280 bytes).

| What | Measured |
|---|---|
| the group on after the car's first frame | 3.5 s |
| the group off after the last frame (6 s of age, 4 s of hold, the 1 s pass) | 11.5 s |
| the group on again after the same value came back | 3.4 s |
| off after the value said 0, on after it said 1 | 5.1 s, 1.2 s |
| switched on again after new tables | 0.6 s |
| ten frames sent once each, through the OBD chip's windows | 0 of 10 reached the filter |
| ten frames sent once each, through the CAN interface, while the chip polled | 10 of 10, none dropped |
| frames from the unit with every group off, the periodic scan at 1 minute | 0 in 79 s |
| one frame: the filter's value, the group on | 0.31 s, 0.5 s |
| the fault code scan that was due, after the group came on | 1.5 s |
| Automate off, frames going by for 5 s | not active, 0 frames counted |

No E line, the poller's stack headroom 9,192 B, the heap's floor 41,412 B. The "0 of 10" through the chip's windows is one run: the window is open for about a third of the time at best, so some runs will catch a frame or two.

**The rule legs before the cut, 2026-12-11 03:41 to 04:24** (the stage was called `parkrules` then and ran on the whole of pull request 21; `test-reports/2026-12-11_0341_parkrules.md`, `_0347_`, `_0424_`). On an image with the pull request's own code at the place in question, the group was still off 12.4 s after the same value came back and the rule was not active: a value is announced when it changes, so its return as the same number made no event. With our part it was on after 2.9 s (03:47) and 4.6 s (04:24). That is leg r3.

## Traps

- **The two PCAN plugs get swapped.** The bench listens on the channel it was given for the unit's own request and tries the other one when it hears nothing; the result line says which it took.
- **The group reads "off" for an instant after new tables** when the look falls before the 1 s pass: the rule's action is applied again by the next pass (leg r5 waits for it).
- **The silence leg needs the periodic scan at 1 minute**, or it proves nothing: with the scan off (the default) a unit with every group off was silent before this work too. The first scan is due one period after the start, which is why the leg watches until 80 s after the restart.
- **A restart is not a power-on:** the unit looks for the car only after a power-on (GitHub issue #1126), so the leg does not show first contact's probe being held back. The host test `test_chip_quiet` and the poller's one condition cover it.
