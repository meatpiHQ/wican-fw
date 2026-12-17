# Host unit suites (components/*/host_test, 526 tests across 44 components as of 2026-07-26

Command: `.\test.ps1 host [component]`

Needs: `ssh rpi001` reachable (the WSL form: gcc in WSL, the IDF tree on C:)

Moved from the `TESTING.md` test-kinds table on 2026-10-31 (the row's detail cell, whole, as paragraphs). The index row and the other stages: [../TESTING.md](../TESTING.md).

Host **unit** suites (`components/*/host_test`, 526 tests across 44 components as of 2026-07-26; the summary prints a per-suite and TOTAL count) on the bench Pi's IDF linux target, syncs sources automatically (the tree it syncs is printed as `components: <path>`: since 2026-10-29 the dev layout's live tree by default, `MEATPI_COMPONENTS_PATH` to override, and nothing found stops the run; before that an unset variable silently synced the stale `components/meatpi` clone, which is gone). Optional component name runs just that suite.

**Pi offline:** `bash tools/testbench/host_gcc_wsl.sh <vpn_manager|config_backup>` from WSL compiles that PURE suite with the system gcc + Unity under ASan/UBSan (no IDF build; 2026-10-16, issues #985 to #989: `vpn_manager` 11, `config_backup` 24; add a case per IDF-free suite)

**2026-12-16, a connection that stays open between two pushes (GitHub issue 1042): `host http_client_manager` PASS, 17 tests (8 new), `host ha_webhooks` PASS, 17 tests (6 new), `host data_destinations` PASS, 33 tests (4 new)**
(`test-reports/2026-12-16_2328_host_http_client_manager.md`, `2026-12-17_0053_host_ha_webhooks.md`,
`2026-12-16_2235_host_data_destinations.md`). New in `http_client_manager` (`test_keep.c`): which request a held connection is for, when it
may be used and when it is held, the pause after two dead ones and where it counts, the times, whether the server keeps it. In
`ha_webhooks` (`test_pace.c`): when the next push goes out, with and without such a connection, after a slow
push, asked for early, with the interval changed while one runs. In `data_destinations` (`test_keep.c`): which rows get one, where their period counts
from. The device half: [keepopen.md](keepopen.md).
**2026-12-17, the same over LTE: `host http_client_manager` PASS, 19 tests (2 new), `host ha_webhooks` PASS, 17**
(`test-reports/2026-12-17_1123_host_http_client_manager.md`, `2026-12-17_1124_host_ha_webhooks.md`). New: how long a
far end may stay silent where a reply takes a second, and the pause that grows only while connections keep dying.

**2026-12-16 10:17 to 10:19, the motion sensor's live data (a user's request for the gyro and a fast stream), uncommitted: `host imu_manager` PASS, 67 tests (36 new), `host websocket_manager` PASS, 10 tests (1 new), `host ble_manager` PASS, 36 tests (none new)**
(`test-reports/2026-12-16_1019_host_imu_manager.md`, `2026-12-16_1018_host_websocket_manager.md`,
`2026-12-16_1018_host_ble_manager.md`). New in `imu_manager`: rest, level, forward and the car's values
against a simulated car (`test_car.c`, 29), the frames byte for byte (`test_frame.c`, 7). New in
`websocket_manager`: the channel `ws_imu` appended to a stored version 2 object. The first run at 10:17
did not link (`sqrtf` and its like): the linux target wants the maths library named in the test's
`CMakeLists.txt`, the gcc run in WSL names it by itself.

**2026-12-16 10:54 and 14:17, two faults the live data brought to light: `host ble_manager` PASS, 37 tests (1 new), `host flash_jobs` PASS, 11 tests (1 new)**
(`test-reports/2026-12-16_1054_host_ble_manager.md`, `2026-12-16_1417_host_flash_jobs.md`). New:
`test_channels_go_into_the_table_by_uuid` (a channel that starts early does not move the others, [blehttp.md](blehttp.md))
and `test_every_job_runs_one_above_its_own_caller` (the flash worker's priority goes down again, [bleimu.md](bleimu.md)).

**2026-12-15 13:25, `.\test.ps1 host data_logger`: PASS, 64 tests (5 new)**
(`test-reports/2026-12-15_1325_host_data_logger.md`), the export route's file list (a user's Store and
forward that stopped after a few days; the device half is the stage `logexport`). New, all in
`test_export.c`: the files a request lists start at the request (a cursor's file, a moment in time's
file, the oldest when nothing is asked) and the list says when the card holds newer ones; the list is
the same whatever order the folder hands the files over in; a walk over 500 files with 64 a request
reaches every file once, in 8 requests; the edges (exactly as many files as the list holds, one more,
an empty card, a moment in time with a full list behind its file, a list without room); one answered
request as the JSON of `export.recent[]`, with its longest form (239 characters)
fitting `DL_EXPORT_READ_JSON_MAX`. The first run of the day (13:17, 1 failure) was that last case
against a buffer of 200 bytes: the longest entry did not fit what the callers gave it, and they now
share the constant.

**2026-12-11 09:21 to 09:25, six suites on the sources that go into the commits: components pull requests 19, 20 and 22 (overkillthemighty) merged with our part on top, and the two parts built from pull request 21 (the while rules on a group, the car's-bus filters read by the CAN interface; the pull request itself is not merged), uncommitted: all PASS.**
`host event_manager`: 47 tests (`test-reports/2026-12-11_0922_host_event_manager.md`; 40 before, 4 from pull request 21's `test_hold.c`, 3 new of ours: the rule of GitHub issue #1048 with its own trigger `autopid.param` let go for an old value and taken up again when the value is back as it was, not taken up after an undo its value asked for, and one event's "no" that a good live value outlives). With the pull request's own two lines put back in `event_manager_eval.c` (on the Pi's copy only, 03:45 that night) those three failed: red before, green after.
`host autopid`: 247 tests (`test-reports/2026-12-11_0921_host_autopid.md`; 221 before, 15 of pull request 22 (`test_dtc_db_find.c`, `test_dtc_db_split.c`, `test_dtc_db_lb.c`), 4 from pull request 21 (the three cases of `test_hs.c`: which filters the CAN interface feeds, nothing to feed, when a frame is evaluated; and the holds on a group), 1 new of ours on that part (`test_chip_quiet`: when the chip has nothing to ask, and whether that is for a group that is off), 6 new of ours in `test_dtc_db_names.c`: a database's name, a folder entry taken, left or too large, the 5 characters a code is keyed on, eight card names pushing a flash name out of the listing, how long looked-up descriptions hold, a query value decoded). The listing test first failed against the pull request's way of taking a card's entries out of a half-done listing: a flash database fell out with them. The listing is now put back as it stood with the flash folder alone.
`host usb_acm_cli`: 16 tests (`test-reports/2026-12-11_0923_host_usb_acm_cli.md`; 14 before, 1 of pull request 20 (the `gps_sources` parse), 1 new of ours: the walk over the order, with a live USB fix served before the car's and the car not even asked).
`host car_gps`: 9 tests (`test-reports/2026-12-11_0924_host_car_gps.md`; the component is new, pull request 19).
`host script_engine`: 51 tests, none new (`test-reports/2026-12-11_0925_host_script_engine.md`; `dtc_desc()` now checks Stop and the run time, which the stage `dtcdb` judges on the unit).
`host obd_chip`: 86 tests, none new (`test-reports/2026-12-11_0923_host_obd_chip.md`): the component is untouched. During the night it carried one change of ours for a chip request that met the chip parked on a second bus (87 tests at 03:49); that went out with the park.
The night's runs on the tree that still held all of pull request 21 (03:45 to 03:49: autopid 252 with `test_park.c` and the can.send keys, obd_chip 87) are in the test reports of that time.
The stages on the unit: [cargps.md](cargps.md), [dtcdb.md](dtcdb.md), [grouprules.md](grouprules.md).

**2026-12-10 13:28, `.\test.ps1 host autopid`: PASS, 221 tests (none new)**
(`test-reports/2026-12-10_1328_host_autopid.md`), on the sources with the review's one fix (the
watch for a J1939 vehicle's VIN asks nobody at a boot that kept the supply). The fix is in the
look at the J1939 listener, which the host build does not compile: its test is the stage `j1939`,
leg `a1b` ([j1939.md](j1939.md)), red at 12:54 and green at 13:03 that day.

**2026-12-10 10:19, `.\test.ps1 host autopid`: PASS, 221 tests (1 new)**
(`test-reports/2026-12-10_1019_host_autopid.md`), GitHub issue #1126: what a boot that takes the
stored car as the car on the plug still learns. In `test_vehicle.c`,
`test_veh_j1939_vin_owed_only_to_a_j1939_car_without_one` (`ap_veh_j1939_vin_owed()`): a vehicle
stored by its listener fingerprint, with no VIN, is owed one; the same vehicle with its VIN is
not; an EU truck (a J1939 network, but the chip's dialect and the chip's identity), a car and no
entry are not. The device half is the stage `j1939`, leg `a2` ([j1939.md](j1939.md)): its red run
of 09:55 the same day is the reproduction (a truck detected by hand with the listener off kept
its fingerprint key over a restart, because that boot no longer looked and so no longer listened
for the VIN either).

**2026-12-10 08:31 to 08:33, `.\test.ps1 host autopid`: PASS, 220 tests (4 new); `host data_logger`:
PASS, 59 tests (1 new); `host sleep_manager`: PASS, 50 tests**
(`test-reports/2026-12-10_0831_host_autopid.md`, `2026-12-10_0832_host_data_logger.md`,
`2026-12-10_0833_host_sleep_manager.md`). GitHub issues #1126, #1127 and #1128; the device halves are
[contactonce.md](contactonce.md), [sleepclock.md](sleepclock.md) and [logsleep.md](logsleep.md).
The five tests are of functions the changes add, so there is no red run of them: the red
records are the stages'.

- `autopid`, `test_vehicle.c` (the car over a restart, issue #1126):
  `test_veh_power_kept_only_for_the_chips_own_restarts` (`ap_veh_power_kept()`): only the seven
  reset reasons the chip gives itself with its supply on (a software restart, a panic, the three
  watchdogs, a deep sleep, a CPU lockup) keep the note of the car; a power-on, a brownout, a
  power glitch, the reset pin, USB, JTAG, "unknown" and a number no table knows yet do not.
  `test_veh_mark_names_the_identified_car_only`, `test_veh_mark_checks_itself` and
  `test_veh_mark_cleared_and_refused` (`ap_veh_mark_set()`, `ap_veh_mark_names()`): the note names
  the car it was set for and no other; every single flipped bit of it reads as no note (RTC memory
  behind a power loss is noise); no key, an empty key and a key too long for the store leave no
  note.
- `data_logger`, `test_recover.c`,
  `test_gap_marker_takes_the_next_records_place_and_carries_the_count`
  (`dl_recover_gap_marker()`): the row that marks dropped records carries the count as its value
  and the stamps and flags of the record behind the gap, for a record carried over a reset and
  for one of this boot; its name fits the table's rules.
- `data_logger`, the intake that closes for a sleep: no host test. It is one flag in front of the
  ways into the queue, in target code; the stage `logsleep` is its test (no row stamped inside a
  sleep).
- `sleep_manager`: no new test (the clock settle is two calls into ESP-IDF, the earlier
  `sleeping` is an order inside the task); the 50 are the regression.

**2026-12-02 08:03, `.\test.ps1 host obd_chip`: PASS, 86 tests (3 new); 08:09, `host autopid`:
PASS, 216 tests (1 new)** (`test-reports/2026-12-02_0803_host_obd_chip.md`,
`2026-12-02_0809_host_autopid.md`). How long a request waits for the chip, and a reply the chip
ended early (GitHub issue #1114, the second change of that day; the device half is legs L6 and L7
of [longreply.md](longreply.md)). **Red on the old request loop, 08:04: 2 failures of 86**
(`test-reports/2026-12-02_0804_host_obd_chip.md`: `Expected 0 Was 263`, the timeout, for the
answer that keeps arriving, and the timing check of the pause).

In `obd_chip`'s `test_reply_time.c`, on the production request engine with a slow ECU behind the
fake chip (its frames come one by one, as the chip prints them):

- `test_reply_time_an_answer_that_keeps_arriving_is_read_whole`: ten frames 30 ms apart, 300 ms
  on the wire, asked by a caller with 60 ms: `ESP_OK` and all ten in the answer.
- `test_reply_time_silence_ends_it`: a pause of 200 ms behind the fourth frame ends the request
  at four frames plus the caller's 60 ms, and the next word is answered.
- `test_reply_time_the_rule`: `obd_reply_deadline()`: the caller's time again behind a chunk,
  never past the cap of ten seconds.

In `autopid`'s `test_cut.c`, `test_cut_a_reply_that_ended_early`: the chip's own print of the
bench (two frames of a reply that announced 483 bytes) reads as 16 good bytes with 13 of 483
announced bytes, and the sentence says so; the same behind a 29-bit id, with headers off (the
length line) and behind an extended address byte (5 of 9, then 9 of 9 with the second frame); a
reply of one frame announces nothing; longer than a row reads comes first in the sentence; a
raw row's cleared count and no answer at all are whole. `test_cut_a_row_is_named_once` also
keeps the last reply's own figures for the status.

**2026-12-02 02:13, `.\test.ps1 host autopid`: PASS, 215 tests (6 new)**
(`test-reports/2026-12-02_0213_host_autopid.md`), a reply longer than a row reads (GitHub issue
#1114: a record of 483 bytes, 70 frames, gave values for its first 32 frames and nothing for the
rest, without a word; the device half and its records are in [longreply.md](longreply.md)). The
record is the bench's (`62 01 23` and time stamps of four bytes, one hour apart), printed the way
the chip printed it there. In `test_cut.c`:

- `test_cut_the_report_reads_whole`: 70 frames behind `765` (2029 characters) come back as 560
  bytes, the same as sent, not cut; the stamps of frame 31 (the last one read until this day),
  frame 32 (the first one lost) and frame 68 decode (`[B249:B252]`, `[B257:B260]`, `[B545:B548]`);
  the same behind `18 DA F1 40` (2589 characters, which the old 2048 cut at line 56).
- `test_cut_the_line_table_says_so`: 160 frames are read whole to B1279 and not cut; 161 frames
  give the same 1280 bytes and `cut`; of 170 lines ten are counted as dropped; an error line
  behind the table's end still fails the reply (the whole text is read now).
- `test_cut_the_frames_buffer_says_so`: a caller with the old 256 bytes gets 32 frames whole,
  and with 33 frames 256 good bytes, `cut`, and nothing written behind its buffer's end.
- `test_cut_headers_off_reads_whole`: the same record as `1E3` and rows `0:` to `F:` round again
  is rebuilt into the same 70 frames (from 128 payload bytes until this day).
- `test_cut_text_drops_the_half_line`: a text that fills its buffer loses its last line, a text
  with room is left alone; `765 22 0D 2` read as it stands is a frame whose last byte is 0x02
  (19 bytes), and 16 good bytes with the half line off.
- `test_cut_a_row_is_named_once`: a row's first cut reply is due in the log, the next ones are
  counted only; another row has its own turn; a whole reply or a table load makes it due again;
  the table's last index and no index; the counter, the last row's name and the sentence.

One older case changed with the limits: `test_frames_headers_off_rebuilt` expected 18 frames (152
bytes) for the Leaf ZE1's 28-row reply with headers off, the old cap of that path; it expects all
28 now (224 bytes). It was the suite's one failure on the first run (01:51,
`test-reports/2026-12-02_0151_host_autopid.md`).

**2026-11-30 13:02 and 13:12, `.\test.ps1 host obd_chip`: PASS, 83 tests (3 new); `host script_engine`:
PASS, 51 tests (15 new)** (`test-reports/2026-11-30_1302_host_obd_chip.md`,
`2026-11-30_1312_host_script_engine.md`). The ECU flash lock of the script engine (meatpi-components
pull request 18, by bachajon) with our fixes on top; the device half and its records are in
[flashlock.md](flashlock.md). `sleep_manager` is at 34 with the pull request's two tests (the busy check).
Run again 14:24 to 14:27 on the final code, all PASS: `script_engine` 51, `obd_chip` 83,
`can_manager` 53, `sleep_manager` 34, `http_server_manager` 27
(`test-reports/2026-11-30_1424_host_script_engine.md` to `2026-11-30_1426_host_http_server_manager.md`).

The pull request's, in `script_engine`'s `test_flash.c` (11): the lock's states and their strings, the transmit
rule, the HTTP rule, the ISO-TP framing of the flash transport. In `obd_chip`'s `test_bus_lock.c`
(1): a request is refused while the lock is held.

Ours, on top:

- `obd_chip`, `test_bus_lock_lets_the_chips_own_words_through` and `test_bus_lock_word_classes`:
  `obd_parse_bus_lock_refuses()`. Under the lock a request, a protocol switch and the wake-up
  message words are kept from the chip; `STSLEEP0`, `ATI`, `ATWS`, the reads and the resets pass.
  The lock refused every word before: a unit with a held lock could not put its chip to sleep by
  command.
- `script_engine`, `test_lock_http_gate` (rewritten) and
  `test_lock_http_gate_leaves_a_failed_flash_manageable`: `se_lock_http_allowed()` refuses changes
  only while a run is writing (`committed`), not in `failed` or `recovery`.
- `test_lock_record_verdict`: `se_lock_record_found()`. A record that reads, and a record that
  fails to read, lock the start; "not found" and a device with no NVS at all do not (a unit
  without NVS used to start locked for good).
- `test_lock_refused_commit_keeps_a_held_locks_record`: a commit refused while a lock is held
  must not erase that lock's record.
- `test_run_budget_long_only_for_async_runs`: `se_run_budget_ms()`. A synchronous run (it holds
  an HTTP worker) is capped at 120 s whatever `max_runtime_ms` says; an async one gets the
  setting.

**2026-11-30 10:03, `.\test.ps1 host mqtt_manager`: PASS, 15 tests (2 new)**
(`test-reports/2026-11-30_1003_host_mqtt_manager.md`), the status topic when the device ends its
broker session itself (GitHub issue 1111: the topic kept `online` through a sleep; the device half
and its records are in [mqttstatus.md](mqttstatus.md)). The suite's own header still said 11 tests
(it ran 13 before this change); it says 15 now. In `test_main.c`:

- `test_status_payloads_are_the_legacy_bytes`: `{"status": "online"}` and `{"status": "offline"}`,
  byte for byte (the space after the colon included): dashboards and availability templates match
  on them since the 4.x firmware.
- `test_bye_waits_for_its_own_ack`: the rule of the wait behind the `offline` the manager publishes
  before it stops its client (`mm_bye_step()`): another message's acknowledgement keeps it waiting,
  its own ends the wait, and a session that went away, or a publish that gave no message id, ends
  it as lost (the broker then publishes the will itself).

**2026-11-27 12:48, `.\test.ps1 host autopid`: PASS, 209 tests (1 new)**
(`test-reports/2026-11-27_1248_host_autopid.md`; the same sources green at 12:27 too), a
parameter's `min` / `max` written as a string is a bound. Every published vehicle profile writes
its bounds as strings and v6 read numbers alone, so no range of a profile was applied (a field
report: a Mitsubishi Outlander PHEV's odometer reading 16,777,215 km; the device half and its
records are in [autopid_bounds_bench.md](autopid_bounds_bench.md)). **Red without the parser
change, 12:33: 1 failure of 209**, the new case alone
(`test-reports/2026-11-27_1233_host_autopid.md`). In `test_bounds.c`:

- `test_bounds_a_profile_writes_them_as_strings`: the reporter's Odometer row as the web page
  stores it (`22F0D0`, `ATCRA18DAF1DB;`, `[B4:B6]`, `"min": "0"`, `"max": "1000000"`) through
  `ap_config_parse()` reads min 0 and max 1000000; 16777215 against it is dropped and 123456 is
  kept; `" -40 "` and `"215.5"` are read with the blanks around them, `"1e3"` is 1000; `""`,
  `"none"` and `"12abc"` are no bound, and so are `"-inf"`, `"nan"`, `true`, `null` and a missing
  key; a bound written as a number reads as before.

**2026-11-27 11:08, `.\test.ps1 host autopid`: PASS, 208 tests (2 new)**
(`test-reports/2026-11-27_1108_host_autopid.md`), a park of the bus guard is about the CAN pins
and leaves SAE J1850 and the K-line open to the detection job (GitHub issue #1022, a car with its
engine ECU on the K-line behind a body bus on pins 6 and 14; the device half and its records are in
[precan_contact_bench.md](precan_contact_bench.md)). The sources as they are after Ali's decision
of that day (the detection only: first contact and the poller stay parked, and their files and
`test_dialect.c` are as they were). Two earlier runs of the day belong to a build that also let
first contact look on those pins: 08:38 (208 tests, with the walk's rule taking the count of CAN
protocols a bus could be asked on) and 09:35 (209 tests, with a case that kept a parked poller's
candidates off every CAN protocol, written behind a regression the stage `autobaud` caught,
[autobaud.md](autobaud.md)); that code and its cases went out with the decision. In the new
`test_other_pins.c`:
`test_guard_a_park_for_can_leaves_the_other_pins_open` (`ap_guard_other_pins_open()`: open for
the chip's search and for a stored CAN protocol on traffic that cannot be read, also when a CAN
node of the unit's own said so; closed when the setting pins a CAN protocol, on unreadable
traffic and at the other bit rate; nothing to open without a park, and none for a car known on
the K-line, which is not parked at all) and `test_guard_the_parks_sentence_names_the_can_pins`
(the park's sentence word for word with "nothing is sent on CAN", a pinned CAN protocol at the
other bit rate still "nothing is transmitted", and the status of a car asked on a K-line or J1850
protocol behind such a bus: "protocol 5 is asked on other pins" where it read "vehicle bus not
probed"). `test_guard_a_fixed_nodes_unreadable_names_its_setting` (`test_bus_guard.c`) reads the
node's sentence with the new words. A host case cannot be red before code it does not compile
against: the red record of this change is the bench leg's.

**2026-11-27 01:22, `.\test.ps1 host autopid`: PASS, 206 tests (2 new)**
(`test-reports/2026-11-27_0122_host_autopid.md`), the ECU a row reads when several answer one
request (a field report of 2026-11-24, an odometer at FFFFFF = 16777215 km; the device half and
its records are in [twoecus.md](twoecus.md)). In `test_frames.c`:
`test_frames_row_reads_the_first_answer` (the bench's own print, `7EC 06 62 20 06 01 E2 40` then
`7EA 06 62 20 06 FF FF FF`: 123456 for a custom or vehicle row, 16777215 for a standard row and for
`ap_resp_frames`; the order turned round; a refusal behind the answer and ahead of it; the answer
to another identifier passed over; nobody answering, marked so; nothing to compare; a raw row's
request) and `test_frames_row_keeps_one_ecus_frames` (two long replies with their frames mixed,
29-bit ids, a headers-off reply and a pre-CAN reply with their one view, an error line, an empty
reply, a missing argument). The cross-talk guard moved to `autopid_resp_echo.c` unchanged: its
cases (`test_resp_raw_cmd_request`, `test_resp_raw_row_guard`) pass as they stood.

**2026-11-26 23:57, `.\test.ps1 host autopid`: PASS, 204 tests (1 more)**
(`test-reports/2026-11-26_2357_host_autopid.md`), components pull request 15 (overkillthemighty,
GitHub issue #1078: a filter listens on its bus) with our part on top; the device half and its
records are in [autopid_bus_bench.md](autopid_bus_bench.md). His, in `test_filter_type.c`:
`test_filter_on_its_bus` in place of pull request 11's case (a filter with `bus` `sw`, `ms`, `ch`
and a speed parsed into its bus and rate, a 29-bit ID with the slot of its width, the scheduler's
bus and class for it, a word that is no bus and a speed without a bus refused while the filter is
on and kept while it is off, the loader's repair once) and `test_filter_listens_through_the_pause`
(the class that the voltage pause leaves on under `requests_only`, the pick of such a filter there
and on its bus, nothing picked under `all`). Ours added no case: what we changed is the chip half
(the test of such a filter brings the chip home), which the bench holds (the leg `listen`), and the
page, which `probe_filter_bus.mjs` holds. The pull request's head alone and `main` before it, on
the Pi from a bundle: 204 and 203.

**2026-11-25 23:55, `.\test.ps1 host obd_chip`: PASS, 80 tests (13 new); `host bridge_manager`:
PASS, 27 tests (4 new); `host autopid`: PASS, 203 tests (2 new)**
(`test-reports/2026-11-25_2355_host_obd_chip.md`, `2026-11-25_2356_host_bridge_manager.md`,
`2026-11-25_2356_host_autopid.md`), components pull request 14 (overkillthemighty, GitHub issue
#1078) and what was built on top of it; the device half and its records are in
[appchip.md](appchip.md). His, in obd_chip's `test_client.c` (6 cases: the clock as before, a
monitor held to the cap, ended by the app's next byte and by the chip's prompt, the monitor words
and what opens none, a bare CR) and in autopid's `test_test_hold.c` (2 cases: the test route waits
for an app's hold as the poller does, a J1939 group's test does not, the 409's sentence). Ours, in
obd_chip's `test_client_turn.c` (7 cases: the connection that wrote last and has gone ends its
monitor's hold, another connection's leaving and an unnamed one change nothing, a connection gone
with no monitor open; the poller's turn refused while an app drives the chip by its last byte or by
its monitor; a write during a turn sees it, is not yet the app's command for the mute, and keeps the
next pass off; the mute, and its exception while an app's own command is under way up to the
prompt) and in bridge_manager's `test_peers.c` (4 cases: the source named for an endpoint that
asks and `send()` for one that does not, an end that empties reported once per time, a bridge
written either way round, an end that cannot count never reported). The first cut of the mute
marked an app's command as under way when its bytes arrived, not when they went out; the bench
found it (the tail of the poller's answer in front of the app's) and the case
`test_client_a_write_during_a_turn_sees_it_and_keeps_the_next_one_off` holds it now.

**2026-11-25 12:49, `.\test.ps1 host autopid`: PASS, 201 tests (2 new)**
(`test-reports/2026-11-25_1249_host_autopid.md`), components pull request 17 (overkillthemighty,
GitHub issue #1058); the device half and its records are in [groupdefault.md](groupdefault.md).
His two, in `test_group_default.c`: `test_group_default_words` (a group parsed with
`"enabled_default": false` is off, with `true` on; `"enabled"` the same, as before; with neither
word on; with both, one of them `false`, off whichever it is; a word that is no bool is ignored, as
a row's `enabled` is; the `default` group the parser adds is on) and
`test_group_default_through_the_scheduler` (what a boot and every PUT do, `ap_sched_reset`: the
group off and its row not due; `ap_sched_group_set` turns it on and the row is due;
`ap_sched_group_restore`, a rule's undo, puts the stored state back: off; the next reset leaves it
off). Against the parser of before both fail (`Expected FALSE Was TRUE`, his record; on the unit
the same six checks of the bench were red on beta.15). On top of his commit the public header
`include/autopid.h` says what a group's configured state is read from.

**2026-11-23 08:19, `.\test.ps1 host autopid`: PASS, 199 tests (3 new)**
(`test-reports/2026-11-23_0819_host_autopid.md`), components pull request 7 (joe-meyer, GitHub issue
#1077) and what went on top of it; the device half and its records are in
[autopid_bus_bench.md](autopid_bus_bench.md), leg `raw`. His two, in `test_main.c`:
`test_resp_raw_cmd_request` (the request a raw row's frame carries: `02010C` gives `010C`, with
spaces, with the frame padded to eight bytes and with a reply count behind it; a GMLAN `$AA` read, a
first frame, a length past the bytes, a zero length, one byte, an AT or ST command and the empty cmd
give nothing to compare) and `test_resp_raw_row_guard` (`7E8 04 41 0C ..` is refused against `02010C`
as written and taken against the request behind the length byte, another PID's answer is still refused,
a `$AA` answer on `54C` has no service at all). Ours, in `test_chain.c`:
`test_chain_moved_follows_the_formatting` (`ap_chain_moved`: a chain's bits are added to the ones
before; `ATCAF1` takes the raw bit back and that bit alone, whichever chain set it; in one chain the
last `ATCAF` word counts; a chain without one, a request, nothing and NULL leave it; `ATCAF`, `ATCAF12`
and `ATCAF2` are not that word; and the case it is for: `010C` with `ATCAF1` in its init behind a raw
row is compared as written, the raw row is raw again in the next round). Before our part a scratch case
on his head (199 with it, on the Pi) showed the two facts the bench then met on the unit: the bits a
runner adds up for `ATCAF0;` then `ATCAF1;ATSH7E0;` still said raw, and `010C` read as a raw frame is
"length 1, service 0C", so `41 0C` was refused. His head alone on `main`: 198; `main`: 196.

**2026-11-21:** can.send (GitHub issue #1072, the device half and its records are in
[cansend.md](cansend.md)). `autopid` 194 PASS through `.\test.ps1 host autopid` on the Pi
(`test-reports/2026-11-21_0151_host_autopid.md`, on the final sources), 8 new in `test_send.c`:
`test_send_hex` (hex text with spaces, commas and a prefix; half a byte, a ninth byte refused),
`test_send_parse_one_frame` (the issue's 29-bit frame on single-wire CAN, the wake frame, the id as a
number, a frame without data for WiCAN's own controller, a bus speed),
`test_send_parse_refusals` (every sentence the route answers 400 with),
`test_send_parse_sequence` (the issue's whole remote start as one request, one form or the other,
1 to 8 frames, the gaps),
`test_send_the_car_decides_obd` (no car known, a CAN car, a car before CAN: three header bytes and 1
to 7 data bytes),
`test_send_where_the_chip_goes` (the slot definitions: `VTSET_CAN B,01,04,MS_CAN` for 29 bits,
`VTSET_CAN F,81,0F,SW_CAN,2` for the wake mode, `VTSET_CAN D,81,02,HS_CAN` for `obd` on a 250 kbit/s
car; no row may name the HS slot, and a row's chain reads as before),
`test_send_words_are_ram_and_undone` (every word of the send is one `ap_chain_sets()` knows and
`ap_chain_restore()` undoes, none is a word the chip stores),
`test_send_what_the_chip_said` (`NO DATA` and an answer = sent, `CAN ERROR` = nobody acknowledged,
an error word, `?` or nothing = refused). The bus tests of 2026-11-11 (`test_bus.c`) pass unchanged:
the two new bits of a bus key and the HS slot change nothing for a row. `script_engine` 36 PASS
(the reference table's consistency test covers the new `can_send` entry).

**2026-11-14:** the logger on a unit short of internal RAM (a field report on
6.0.0-beta.5: `logger_storage_error` detail `params`, no file name, the
newest log not downloadable, `abort()` in task `dl_writer`; the device half
and its red reproductions are in [live.md](live.md)). Three suites through
`.\test.ps1 host <component>` on the Pi, all PASS:
`data_logger` 45 (3 new, `test_recover.c`:
`test_open_floor_is_one_kilobyte_in_one_block`, the report's 3.6 KB block
opens a file now that the stdio buffer is kept and nothing under
`DL_OPEN_RAM_MIN` does; `test_fault_detail_tells_the_memory_from_the_card`,
`params` and `can` as before, `params: out of internal RAM` for the heap, a
buffer too small answers an empty text and never a cut one;
`test_corrupt_is_no_verdict_under_the_floor`, an engine's "corrupt" counts
only while the unit can read its card), `filesystem` 17 (3 new,
`test_path.c`: the descriptor set of the card streams knows only what it was
told, forgets a closed descriptor and takes its next owner, and a descriptor
out of range is never a card stream, which sends it to the flash worker) and
`external_storage` 18 (4 new: the close guard's rule, a close that worked is
left alone, a failed close of a file FatFs still knows is made again without
the "modified" and "dirty" bits, an unknown file is not, and the two bits are
FatFs's own values). Reports `test-reports/2026-11-14_*_host_data_logger.md`,
`_host_filesystem.md`, `_host_external_storage.md`. A first run of the
logger's suite was a BUILD FAILED of my own making: a patch script sent
through a Bash heredoc had turned a `'\0'` into a NUL byte in
`data_logger_recover.c` (`null character(s) preserved in literal`); the line
reads `out[0] = 0;` now.

**2026-11-13:** `j2534_server` 31 PASS, including production READ_VBATT
conversion/rounding, a closed device, unavailable and invalid ADC readings.
Report `test-reports/2026-11-13_1554_host_j2534_server.md`; the device/DLL half
and its red reproductions are in [j2534vbat.md](j2534vbat.md). The suite uses
`isfinite`, `NAN` and `INFINITY`, and the IDF linux target links no libm: the
Pi (aarch64) inlines what the components repo's CI (x86-64) may have to link.
Gated the same evening in the CI's image, 31 PASS there too. From Git Bash on
the PC, Docker Desktop running, `MSYS_NO_PATHCONV=1` set: `docker run --rm -v
"<components repo>:/w" -w /w espressif/idf:v6.0.2 bash -c '(apt-get update -q
&& apt-get install -y -q libbsd-dev) > /tmp/apt.log 2>&1; bash
tools/run_host_tests.sh j2534_server'` (one suite, about 3 min; no argument
runs every suite, as the CI does). At 20:33 the suite grew to 32: the
byte-exact READ_VBATT request and replies of the wire protocol's section 3
are a vector now (the component standard, section 6c). 32 PASS through
`.\test.ps1 host j2534_server` on the Pi
(`test-reports/2026-11-13_2033_host_j2534_server.md`) and in the CI's image.

**2026-11-10:** `.\test.ps1 host obd_chip` compiles the production request
engine, claim model and fan-out against a fake chip since this date
(`test_request.c`: the words on the wire). The reproduction on the driver
before the fail-closed `ATM0`: 26 tests, 2 failures, the two expected (the
switch went out behind an `ATM0` answered `?`, and behind one that timed
out; report `test-reports/2026-11-10_1222_host_obd_chip.md`). With the
change: 33 tests PASS (`test-reports/2026-11-10_1228_host_obd_chip.md`), and
the whole host run 1176 tests PASS in 554 s
(`test-reports/2026-11-10_1229_host.md`).

**2026-11-10, later:** the protocol save's read-back (`obd_chip`). The
reproduction on the save before the change: 34 tests, 1 failure, the expected
one (`test_save_lost_answer_is_not_written_twice`: the fake chip took `ATSP6`,
its answer was lost, the second call of the boot wrote again, `Expected 1 Was
2`; report `test-reports/2026-11-10_1348_host_obd_chip.md`). With the change:
40 tests PASS (`test-reports/2026-11-10_1353_host_obd_chip.md`), autopid 148
PASS after it (`2026-11-10_1413_host_autopid.md`).

**2026-11-11:** the claim model's EXCLUSIVE holder may claim again (the
bring-up task takes the claim before it opens its gate; `testing/obdbringup.md`,
the check-first leg). `test_claim_exclusive_holder_claims_again`: the holder is
let in a second time, another task and a request are refused meanwhile, one
release frees the chip and no holder is remembered. `obd_chip` 41 tests PASS
(`test-reports/2026-11-11_0906_host_obd_chip.md`).

**2026-11-11, afternoon:** the bus of a row (`autopid`, `test_bus.c`, 11 cases;
the device half is [autopid_bus_bench.md](autopid_bus_bench.md)). The config
words and the refused ones, the speed of a bus as a divisor of 500 kbit/s (and
the 8/7 form for 95.2), the chain to MS, single-wire and CH CAN with no preset,
link word or stored protocol in it and the slot defined before it is chosen,
what a row of another bus may carry (a bit rate word yes, a protocol, a slot
definition or a reset no), the config parse, the scheduler asking the rows of
a bus together (two changes of bus where the plain order makes five), an
excursion asking every row of the other buses once, early by a quarter period
at most, and coming home with two buses at max rate, the rest after three
`CAN ERROR` replies (30 s, doubled to ten minutes, ended by one frame that
gets through), and the class that keeps such rows out of the HS bus guard's
hands. `autopid` 163 tests PASS (`test-reports/2026-11-11_1427_host_autopid.md`).

**2026-11-11, later:** the words the OBD chip stores every time it takes them
(`autopid`, `test_store_words.c`, 5 cases). Which words they are (`STP 53`,
`vtp 2c3`, `ATLNKMS PB`, anywhere in a chain) and which RAM words only look
like them (`STPBR 250000`, `STPTO`, `STPO`, `STPC`); no chain keeps one behind
the sanitizing every chain of the tables goes through; the parser refuses a row
that is switched on, names the row, the word and the Bus field, and lets a
switched-off row keep the word; a file as an earlier build stored it is
repaired once (the two rows that were on switched off, the clean row left on,
the word still in the file, a second pass a no-op); the settings migration
takes the word out of the three type inits and of nothing else. Written with
the change, so there is no red run before it: the parser accepted such a row
until then (the device half shows that, `testing/autopid_bus_bench.md`).
`autopid` 168 tests PASS (`test-reports/2026-11-11_1523_host_autopid.md`).

**2026-11-11, evening:** the settings migration is gone again and its case
with it (Ali: "keep STP53 and simply not send it": a type's init keeps the
word, it is never sent, and the rows behind it wait). In its place
`test_store_a_type_init_with_one_holds_its_rows`: with the hold on the custom
type the custom row of the car's protocol is not enabled and the scheduler
never picks it in twelve picks, while the custom row on MS CAN, a J1939 group
and a standard row are picked; the hold on the standard type holds the
standard row and not the custom one; released, the row is back; a row that is
switched off stays off whatever the hold says. `autopid` 168 tests PASS
(`test-reports/2026-11-11_2215_host_autopid.md`).

**2026-11-12:** the pre-CAN protocols (GitHub issue #1045; the device half is
[kline_accept_bench.md](kline_accept_bench.md)). `obd_chip`, `test_kline.c`,
7 cases: a K-line ECU behind the fake chip, its late answers sent from a
task. A request that starts the bus (`BUS INIT: ` in the answer so far)
outlives the caller's 1.5 s and comes back with the reply; a request that
starts none is still cut at the caller's time; `BUS INIT: ...ERROR` opens no
session; the same protocol chosen again keeps a session and another one ends
it; a bus request behind more than 4.5 s of silence gets `ATPC` first (the
words on the wire: `ATPC`, the request) and one in time does not; `NO DATA`
in a live session closes nothing; the rule's two parsers on the chip's own
texts (`FB ERROR` and `FC RX TIMEOUT` are no data lines). `obd_chip` 48 tests
PASS (`test-reports/2026-11-12_0203_host_obd_chip.md`). `autopid`,
`test_precan.c`, 6 cases: the protocol table, the request header of each
protocol (at the end of its prelude, and behind an init that takes the chip
there from another protocol: the reproduction of that one is the device
bench's, where the first build read `NO DATA` under the CAN header), the
report's own replies and the bench's on all five protocols decoded by the
expression that reads them on CAN (the first assertions read one the CAN way
and get a wrong engine speed: the defect), two ECUs by address, the VIN from
five messages and from one, and what the protocol hint must leave alone.
`autopid` 174 tests PASS (`test-reports/2026-11-12_0142_host_autopid.md`).

**2026-11-10, evening:** what the chip may learn (`autopid`,
`ap_veh_chip_learns`: only a protocol a standard request answered on, never
the protocol of a car confirmed by its profile). 149 tests PASS
(`test-reports/2026-11-10_1702_host_autopid.md`); the reproduction is the
device bench's (`testing/profile_protocol_bench.md`, the rule has no host
harness around the detection job).

**2026-11-03:** `.\test.ps1 host microlink` PASS, 8 tests. Compiles the
production DISCO pong module with transport, RNG and NaCl test doubles:
same-transport replies, exact UDP source, frame encoding, invalid addresses,
crypto and send failures, and no cross-transport fallback. Report:
`test-reports/2026-11-03_1549_host_microlink.md`.

**2026-11-10, night:** two rules of that evening's autopid changes (`ap_veh_dpn_is_search`: the chip's current protocol is its search's result only while no row of the tables pinned one; `ap_chain_reply_hint`: what a chain tells the reply parser, carried from chain to chain). 151 tests PASS (`test-reports/2026-11-10_2214_host_autopid.md`); the reproductions are the device bench's (`testing/profile_protocol_bench.md`).

**2026-11-10, late:** the profile probe's chains before the bus guard (`autopid`, `test_guard_the_profile_probes_chains`: the prelude of the profile's protocol is judged like a chain, refused on a live bus at another bit rate and on an unreadable one, sent on the bus's own protocols, on a silent bus and for K-line / J1850; the sentence the job hands on). 152 tests PASS (`test-reports/2026-11-10_2308_host_autopid.md`); the reproduction is the device bench's (`testing/autobaud.md`, leg `c5`).

**2026-11-12 15:13, `.\test.ps1 host obd_chip`: PASS, 58 tests (10 new).** Issue 1023, the device killer: `test_settle.c`, the READY settle logic against the traces measured on two units (a wake, a wake with the chip's store to tidy, a reset's boot, a chip that was awake, a stuck one, a restless one), with the fault itself as its first test (300 ms behind the sleep pin, and anywhere inside the chip's own boot, the verdict must not be READY), and the verdict on a `VTVERS` answer (`ERR82` behind stray bytes, a NUL among them, is a damaged store and not a chip to recover by a rewrite). Report `test-reports/2026-11-12_1513_host_obd_chip.md`.

**2026-11-12 15:57, `.\test.ps1 host obd_chip`: PASS, 61 tests (3 new).** The rule of the chip's reset line (`obd_settle_pulse_allowed`, issue 1023): `test_pulse_only_for_a_chip_that_does_not_answer` (READY not ready for a full second, or a chip found silent with READY at rest; never a chip that reads ready and was not found silent, never a READY that moves), `test_pulse_never_allowed_inside_a_measured_boot` (every measured boot, a wake, a wake with the store to tidy, a reset's boot with and without the tidying, sampled every 2 ms and asked for both reasons: no pulse before the boot is over and READY has rested) and `test_pulse_a_chip_asleep_gets_it_after_a_full_second`. Report `test-reports/2026-11-12_1557_host_obd_chip.md`.

**2026-11-12 16:19, `.\test.ps1 host obd_chip`: PASS, 62 tests.** The reset line as the last resort (Ali: "should not be allowed unless as a last resort", "remove it from API"): the rule takes one condition more, the chip found silent at both UART speeds, so `test_pulse_only_as_the_last_resort` and `test_pulse_a_silent_chip_asleep_waits_a_full_second` replace the two tests of 15:57 that allowed a pulse on READY alone, and `test_reset_line_has_one_driver_and_two_last_resort_calls` is new: the suite's CMakeLists counts, in the sources the component builds, who names the reset pin (one file), where it is pulled low (one place), who names the pulse (the pins file, the bring-up, its own header), who includes that header (two files), how often the bring-up calls it (twice) and whether `obd_chip.h` offers a hardware reset (no). The run of 16:17 failed on that count because the Pi's copy of the tree still held `obd_chip_sweep.c` of an old branch; the count went from the folder's files to the component's source list. Report `test-reports/2026-11-12_1619_host_obd_chip.md`.

**2026-11-12 16:43 and 16:44, `.\test.ps1 host obd_chip`: PASS, 64 tests (2 new); `.\test.ps1 host sleep_manager`: PASS, 32 tests (6 new).** The OBD chip's device fault codes. obd_chip: `test_fault_a_silent_chip_is_latched_however_it_ended` (no fault for a chip that answered; `obd_chip_silent` with one of three details for a chip that took the last resort, also when it came back; a short buffer is cut, not overrun) and `test_fault_codes_and_details_fit_the_fault_store` (the store's 24 and 48 characters). sleep_manager, a second test file `test_chip_watch.c` for the pure `sleep_manager_chip.c`: asleep through 20000 naps flags nothing; awake at the first nap, before it ever slept, is put back without a fault; a wake after sleeping is `obd_chip_woke` once per wake; six re-sleeps in a row end in the give-up (`obd_chip_no_sleep`), with or without a sleep before; a nap asleep in between starts the count again; the codes fit the store. Reports `test-reports/2026-11-12_1643_host_obd_chip.md` and `test-reports/2026-11-12_1644_host_sleep_manager.md`.

**2026-11-12 21:38, `.\test.ps1 host dev_status_manager`: PASS, 14 tests (8 new).** The cap of a fault code's count (Ali: "cap recurring faults at a certain number, there is no point to keep incrementing"; `dev_status_fault_count.c`, pure, `DEV_STATUS_FAULT_COUNT_MAX` 10): `test_fault_first_occurrence_is_counted_and_written`, `test_fault_recurrence_is_written_once_per_boot` (more of it in the same boot counts in RAM and is not written), `test_fault_count_stops_at_the_cap`, `test_fault_that_recurs_every_boot_stops_writing_at_the_cap` (ten boots, ten writes, then a thousand boots and not one), `test_fault_one_short_of_the_cap_is_still_written` (the store reads the cap, not one short of it), `test_fault_count_of_an_earlier_build_is_kept` (a stored 137 is neither cut down nor written), `test_fault_capped_says_this_many_or_more`, `test_fault_record_layout_is_the_stored_one` (84 bytes: the store's format is untouched). Report `test-reports/2026-11-12_2138_host_dev_status_manager.md`.

**2026-11-12 22:16, `.\test.ps1 host obd_chip`: PASS, 65 tests (1 new).** `test_question_alone_is_the_loaders_answer`: the reset word answered with `?` and nothing else (line ends, blanks, the prompt and a stray NUL aside) is the mark of a chip in its download mode, which the bring-up now names in one W line; a banner, an `OK`, the damaged chip's error text behind a `?`, `STOPPED` and no answer at all are not. Report `test-reports/2026-11-12_2216_host_obd_chip.md`.

**2026-11-12 23:27 and 23:41, `.\test.ps1 host autopid`: PASS, 175 tests (1 new).** `test_precan_trouble_codes_in_several_messages` (`test_precan.c`, 7 cases now): the trouble codes of a pre-CAN car come three a message with no count, and the reply reader kept the first message only, so a car with more than three codes showed three (the bench, 2026-11-12). The bench's own lines: five and seven stored codes and four pending ones joined into what a CAN ECU sends (`43 05` and the codes) and read by the DTC codec; one message with an unused place; no code at all (`43 00`); behind `BUS INIT: ...OK` and with headers off; two ECUs with their messages mixed, each with its own list; a refusal behind a list left out; forty-five messages, of which a payload holds 63 codes and says so; J1850 VPW under its CRC; ISO 14230 with seven data bytes a message, and with ECU sim v2's one long message that carries a count. Without the fix the case is red (`Expected 12 Was 7`, 23:28). `test_precan_vin_in_five_messages` gained the ISO 14230 VIN in five messages of seven data bytes (no such ECU on the bench).

**2026-11-14 04:26, `.\test.ps1 host autopid`: PASS, 186 tests (1 new), and in the CI image (x86-64) at 04:20: 186.** `test_flt_window_proto`: the protocol a CAN filter's window opens on, the legacy firmware's rule (v4.50 `send_can_filter_cmd`): the sibling of the id's width at the same bit rate (6 and 7, 8 and 9), nothing switched on any other protocol.

**2026-11-14 03:45, `.\test.ps1 host autopid`: PASS, 185 tests (4 new); the same suite in the CI image (x86-64, `espressif/idf:v6.0.2`) the same hour: 185.** `test_filter_type.c`: a CAN filter follows the switch of its table (`"profile": true` = the vehicle's set behind `specific_enabled`, every other one behind `custom_enabled`; the standard switch concerns none, a held type init holds no filter, a gated filter is never picked) and the transcript line of a captured frame, read back by the monitor-line parser. With the web UI's CAN filters list ([canfilters.md](canfilters.md)).

**2026-11-13 00:14, `.\test.ps1 host autopid`: PASS, 175 tests.** `test_precan.c` took the real cars' lines from GitHub issue #1045's thread: the 2005 Porsche Cayman S answers from address 0x11 (`48 6B 11 41 0C 0A 96 B1`, 677.5 rpm; `48 6B 11 41 05 7E 88`, 86 degrees), and with headers off its chip prints no checksum either (`41 0C 0A 9A`, `41 05 7E`). The ISO 14230 lines of the trouble code and VIN cases are what ECU sim v2 sends since its firmware of that night (seven data bytes a message); the one long message it sent before stays in the cases as the CAN way of answering.

**2026-11-13 14:41, `.\test.ps1 host autopid`: PASS, 181 tests (1 new).** `test_guard_a_fixed_nodes_unreadable_names_its_setting`: the sentence of a park on traffic that a CAN node of the unit's own, fixed at one bit rate, could not read (its bit rate and "set the CAN bit rate to Automatic", whole in the 176 bytes that keep it at 1000 kbit/s too; the listener's "not 250 or 500 kbit/s" unchanged; a chain's sentence; the same verdict). The first run of that build did not compile: the test files' `{ AP_BUS_LIVE, 500 }` initializers left the new field of `ap_bus_t` out, and the host build takes that warning for an error; they name their fields now.

**2026-11-13 13:30, `.\test.ps1 host autopid`: PASS, 180 tests (2 new).** `test_guard_a_picture_held_against_the_quiet` and `test_guard_who_was_heard_stays_heard_for_a_while`: what the quiet makes of a picture that may be the OBD chip's own doing (nothing heard = silent, frames the node read = "live" stands, noise = "live" turns into "unreadable" and "unreadable" stands; a picture that named the bus by itself is left alone), and how long noise heard with the chip quiet counts (ten seconds, started again by every hearing). The bench behind it: the stage `autobaud`, leg `c6`, and its record of that day.

**2026-11-13 10:04, `.\test.ps1 host autopid`: PASS, 178 tests (2 new).** `test_guard_sent_marks` and `test_guard_a_running_nodes_picture_may_be_the_chips_own`: where the OBD chip was let talk since the boot, and which pictures of a CAN node of the unit's own that runs may be the chip's own doing (frames at a bit rate the chip talked at, unreadable traffic once it talked on CAN; not frames at the other bit rate, which name the bus, and nothing before the chip talked). The bench behind it: the stage `precan`, legs `test` and `startup`.

**2026-11-13 01:13, `.\test.ps1 host autopid`: PASS, 176 tests (1 new).** `test_dialect_precan_candidates`: what first contact tries by itself behind the CAN candidates, SAE J1850 and the K-line in the detection's order when nobody else talks on the CAN pins, nothing when somebody does. `test_precan_protocol_table` holds the walk's new order (`21534`, SAE J1850 first: no start of the bus, 0.7 s to say nobody is there) and that every entry is a pre-CAN protocol. The rule that asks the bus (`ap_guard_others_on_can()`) is target code: `.\test.ps1 precan`.

**2026-11-30, three suites with the CAN ID list of a connection row and the slcan acceptance filter (uncommitted).** `.\test.ps1 host can_manager`: 61 tests, 0 failures (53 before; `test_id_list.c`, 8 tests: the list as text, `can_id_list.c`). `.\test.ps1 host bridge_manager`: 39 tests, 0 failures (27 before; `test_select.c`, 12 tests: a row's `can_ids` handed to the end that takes one, the codec's two contexts made ready, the codec told that the client left; `test_peers.c` now asserts what `bm_peers_poll()` returns). `.\test.ps1 host translator_slcan`: 36 tests, 0 failures (18 before; `test_accept.c`, 18 tests: the SJA1000's acceptance registers in software with the example of the Lawicel manuals, and `M` / `m` / `W` through the codec), run again after the log hook gained its `was_open` argument. Each run printed the live components tree as `components:`. Reports `2026-11-30_1836_host_can_manager.md`, `2026-11-30_1836_host_bridge_manager.md`, `2026-11-30_1837_host_translator_slcan.md`. Trap: the slcan tests took a codec context as `uint8_t[64]`; the context holds numbers and a pointer since that day and is 72 bytes on the host, so `ctx_init` would have written past the array. They take `uint64_t[32]` (`SLCAN_CTX`) since.
