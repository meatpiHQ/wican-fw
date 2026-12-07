# The security log: what is filed, that nothing erases it, what a restart and a power cut leave, who read the recorded data

Command: `.\test.ps1 seclog -Port <COMn>` (= `python tools\testbench\system\security_log_bench.py --dut localhost:18081 --console <COMn> --image <build\...bin> [--no-powercut] [--restore-only]`; the stage opens the tunnel through rpi001 and names the image itself).

Needs: rpi001 (the tunnel: the unit sees the Pi's address as the sender of every request), the unit's serial console (no tail beside it), the bench power supply for one power cut (ECU sim v2's OBD pin 16), the plain build on the PC (`.\build.ps1`), which must be the build that runs on the unit, and an SD card in the unit (leg m; without one the leg is left out and the verdict is `PARTIAL PASS`, which the stage counts as red). Prints `SECURITY LOG PASS`, 49 checks on a unit that runs with developer mode on (48 with it off), seven planned restarts and one power cut, about 4 minutes. Since 2026-12-08 every build names the release key: the stage's upload leg sends the build as it is, without a signature, so the unit has to run with developer mode on (the bench unit does; the stage stops with a sentence otherwise) and files the upload as `<version> unsigned`. A unit with developer mode on also files one record at every start, and the stage counts it: the records of 2026-12-08 below.

The index row and the other stages: [../TESTING.md](../TESTING.md). The feature: `security_log`'s README in the components repo (the events, the record, the three files, when a file is written); the route: `components/HTTP_API.md` section 1c. The pure half (the record's bytes, the ring, the fold, a file's image, the start's number, the three classes, when a class's file is due, the time a record gets once the clock is known) is tested on the host (`.\test.ps1 host security_log`, 21 tests; which folders hold recorded data: `.\test.ps1 host filesystem`, 21 tests). The page's view is the probe's subject (`node tools\webui_preview\probe_security_log.mjs`, `SECURITY LOG PROBE PASS`, 48 checks over the mock API).

## What it answers

Item F1 of the EU cybersecurity list (EN 18031): the device keeps a small log of its own about who got in, who was turned away and what was changed, with the time, kept across power-off, and not erasable by the routes that clear the ordinary log. The stage asks the unit for every kind of event that can be asked for over HTTP and then tries to lose or erase the result.

Since 2026-12-05 also the gap that the standard's guidance names (activities on the privacy assets: reading, removing, deleting): who took recorded data off the device, and that a log file was removed or the card formatted. The reads are a class of their own, `data`, because they are the frequent ones: an app that reads the logged values after every drive must not push a sign-in or a change out. A log file that somebody removed and a format are changes.

## What it covers

- **a** as found: the route's shape (the capacity, the clock, the counters, the start's number, the records newest first), `Cache-Control: no-store`, no damaged record.
- **b** a settings change is filed with the document's name and the sender's address and is there after the restart that followed; the start line on the console counts what the route counts; a `PUT` that changes nothing files nothing; the answer's `you` (2026-12-05) is the address that the unit's own record of the bench's change names as the sender (the page tells its own changes from the others' by it).
- **c** with the password on, one record each, in order, with its class, its way, the sender, the detail and the count: the password set, two wrong passwords (one record, count 2), a login, a logout, an app token made, the token reads the log, the token revoked, the revoked token shown three times (one record, count 3), a change asked by another site's page (the `Origin` as the detail), a backup download, the older settings export, and 8 KB that are no firmware (`firmware_refused`, `not an application image`). Every record has the event's time and the start it happened in. No password, no session and no token is anywhere in the answer.
- **d** the views: 401 without the password, `?limit=`, `?class=`, 400 for a class that is none.
- **e** nothing erases it: `DELETE`, `POST` and `PUT` on the route are 405, the file routes answer 404 for the folder (a listing, a download, an upload, two deletes) and leave it out of the listing of `/data`, and `DELETE /api/logs/ring` leaves every record.
- **f** the console: `seclog -n 3`, `seclog -c change -n 2`, `seclog --flush`, with no secret on the console.
- **m** the recorded data (`security_log_data.py`, 2026-12-05), with the password on:
  - m1 a file put into `/sd/logs` that replaces none files nothing; two downloads of it are one `data_read` of the class `data` with the file's name, the sender and the count 2;
  - m2 an upload that replaces it and the delete that removes it are one `data_deleted`, a change, with the name and the count 2;
  - m3 the same four requests on a file beside the folder (`/sd/seclog_bench.txt`) file nothing, and a format of the mounted card is refused with 409 and files nothing;
  - m4 the logger switched on (jsonl; one file at most), 40 rows typed in at the console (`logger test`, two GPS series on the same stamps): the logged values read twice are one `data_read` `export` with the count 2, a read from the cursor at the tail (no row) files nothing, the track is a `data_read` `track`;
  - m5 the format changed to csv: the logger starts a new file and removes the one before, filed as `data_expired` by the device itself with `oldest file, to make room`;
  - m6 the logger's settings as found again and the files the leg made removed (each a `data_deleted` with its name), `/sd/logs` as found;
  - m7 `?class=data` gives that class and no other, the counts name it, `seclog -c data` prints it.
- **g** a planned restart half a second behind an access event: the record is there (the write before the restart), the numbers go on, the start's number is one more.
- **h** a power cut: an access record older than five seconds and a change one second old are there, no record is damaged, and the start's number went on although the restart tracker's own count read 1 again. An access record made 300 ms before the cut is a metric, not a check (by design it may be gone: a new access record is written within 5 seconds).
- **u** the running build uploaded again: `firmware_installed` with the version and the sender, there after the restart.
- **k** 140 refusals from 140 different sites: the access class holds its 128 newest, the change class and the data class lost nothing, no event was dropped.
- **close** the password removed and the gate off again (both filed), the settings as found, the log whole, **no record that no leg asked for**, only the planned restarts, the writer task's stack headroom and the internal heap's floor, no crash line and no E line on the console.

## What it does not cover

- **Bluetooth**: `ble_paired`, `ble_pair_failed` and `ble_passkey` need a phone or the Pi's radio on the air. Not run.
- **`firmware_rollback`**: its subject is the stage `fwupdate` (leg f10 makes an update crash three times; [fwupdate.md](fwupdate.md)).
- **A signed firmware, a refused signature, developer mode**: the stage `fwsign` reads its own records ([fwsign.md](fwsign.md)).
- **A factory reset and the first setup**: the stage `factory` reads the log behind a reset ([factory.md](factory.md)). A factory reset from safe mode is not run anywhere.
- **A backup restore**: not asked for here (it would change the unit's settings).
- **A format that is accepted** (`card_format`): the firmware formats only a card it cannot read, and the bench has none. The leg runs the request up to its refusal on the mounted card; the listener is called on the line behind that refusal. The stage `sdformat` formats a card made unreadable on a computer and does not read the security log.
- **When the data class's file is written** (a new record within 5 s, a raised count within ten minutes): the host test's subject. On the unit the records are read from RAM through the route, and the restart legs behind leg m show them kept.
- **A reader over many minutes** (the dashboard's history while the car drives, a backfill of a long drive): not run. The ten minutes of the rule are there for it (a write a minute would be the pattern the flash watch latches as `flash_churn`).
- **A file that cannot be written** (a full or broken `/data`): the counters and the retry are in the component, not provoked on a unit.
- **The page on the unit**: the view is the probe's subject. Nobody opened it in a browser against the unit in this stage.

## Traps

- **The records stay.** Nothing erases the log, so every run leaves about 160 records in the bench unit's log (the flood alone fills the access class). A later reader of that unit's log sees the benches, not an attack. Other benches add to it too: `pcbench.Dut.settings()` reads `GET /api/settings/backup`, which is filed as `backup_export` with the detail `settings`.
- **The start's number is the log's own**, not `boot_count` of `GET /api/status`. The restart tracker keeps its count in RAM that a power cut empties and that a firmware with another external-RAM layout cannot read (the console then says `restart_tracker: prev state invalid`, a W line that leg h expects). The check z4 therefore counts restarts from the tracker's own records since the cut.
- **The last check of the restore files one wrong password.** `http_auth_bench.py`'s restore, which this bench uses, tries its second password before the first. The close expects that `login_failed`.
- **A stale update job in NVS.** The first run of this stage found a `firmware_rollback` that never happened: the job record of a rollback test of days before was still in NVS, and after the upload of leg u the unit ran from the other slot, which was all the first rule asked. The rule now also asks that the slot of the image that went back is still marked invalid; an old record is marked as seen without a word. The check z9 is the guard: any record that no leg asked for fails the run.
- **A run that dies leaves the password on.** `python tools\testbench\system\security_log_bench.py --dut <host:port> --restore-only` removes it and switches the gate off (so does `http_auth_bench.py --restore-only`: the password is the same).
- **A run that dies inside leg m can leave the logger on** (`enabled`, `format` jsonl or csv, `max_files` 1) and a file or two in `/sd/logs`. `--restore-only` does not know the logger: put `/api/settings/data_logger` back by hand and remove the files (each removal is a `data_deleted` in the log).
- **Leg m sets `max_files` to 1 to see the logger make room, and only on a card without log files.** On a card that holds `dl_` files as found the bench leaves `max_files` alone and leaves m5 out (`PARTIAL PASS`): it removes no file but its own.
- **A plain number as `since` is a moment, not a cursor.** `GET /api/logger/export?since=<a moment in the future>` gives the newest file whole (the export picks the file by the moment and does not look into the rows). The leg's read without a row therefore takes the `_cursor` of the read before it. The first run of the leg learned this (below).
- **The logger makes a clock journal** (`/sd/logs/clock.jsonl`) on a card without one; the leg removes it with its log file when the card had none as found.
- **`--image` must be the build that runs on the unit**, or the unit ends on another firmware than it started on. The stage takes `build\wican-fw_obd_pro.bin`.
- **The registry headroom fault.** The log takes a pre-restart hook of the restart tracker. With the table at four it was the third, and the boot's check (`cap - used < 2`) latched the fault `registry_headroom` with an E line. The table is six now. A latched fault of an earlier build stays until it is cleared (`POST /api/faults/clear`).

## Records

**2026-12-04 09:51, the final build: `SECURITY LOG PASS`, 40 checks, 0 failed, 155 s** (the plain build `8516e2aa...`, 4,450,208 bytes, the one with the time a record gets once the clock is known; `test-reports/2026-12-04_0951_seclog.md`). The same legs on a log that the stages `fullreset` and `factory` of the same morning had started over.

- **As found:** 2 access and 11 change records, start 5, next number 14, the clock set, nothing damaged.
- **b to g:** the settings change as record 14, there in start 6; the unchanged `PUT` filed nothing; records 15 to 26 for the events of leg c and the restart leg, the numbers and the start going on (start 7).
- **h:** 3.7 s without power: the access record 27 and the change 28 (a token made one second before the cut) there, nothing damaged, start 8 while `boot_count` read 1; the access record of 300 ms before the cut gone, as designed.
- **u, k:** `firmware_installed`, `6.0.0-beta.17`, record 29; 140 refusals at 16.8 a second, the access class with its 128 newest, the change class with its 20, `dropped` 0.
- **close:** records 170 to 172 for the restore, no record that nobody asked for, the writer task's stack headroom 4,796 bytes of 6,144, the internal heap's floor 44,868 bytes, five restarts (four planned, one power cut), no crash line, no E line.

**2026-12-04 08:43, an earlier build of the same day: `SECURITY LOG PASS`, 40 checks, 0 failed, 155 s** (the plain build `dc3d6fce...`, 4,445,600 bytes; `test-reports/2026-12-04_0843_seclog.md`).

- **As found:** 128 access and 15 change records of the run before, start 8, next number 164, the clock set, nothing damaged.
- **b:** the settings change as record 164 from `10.42.1.1`, start 8, there after the restart into start 9; the start line `128 access and 16 change record(s), start 9, next number 165`; the `PUT` of the same document answered `{"changed":false}` and the next number stayed 165.
- **c:** the requests answered 401, 401, 200 (login), 200, 200, 200, 200, three times 401, 403, 200, 200, 400 `{"error":"not an application image"}`; records 165 to 175: `password` set, `login_failed` x2, `login`, `logout`, `token_created` and `token_revoked` (`seclog bench`), `token_refused` x3, `cross_site_refused` (`http://evil.example`), `backup_export` (`plain`), `backup_export` (`settings`), `firmware_refused` (`not an application image`), all via http from `10.42.1.1`.
- **d, e:** 401 without the password; `?limit=3` gave 3, `?class=access` 128, `?class=change` 22; the other methods 405 three times; the file routes 404 five times; the ring cleared with 200 and the counts stayed 128 and 22.
- **f:** `security log: 128 access, 22 change (each 128 at most), start 9, next number 176`, the three newest records, `OK`.
- **g:** record 176 (`http://restart.example`) made half a second before the restart was there in start 10, the next number 177.
- **h:** 3.7 s without power. The access record 177 (6.5 s old) and the change 178 (a token made one second before the cut) were there, no record damaged, the start went from 10 to 11 while `boot_count` read 1. The access record of 300 ms before the cut was gone (the metric reads 0), as designed.
- **u:** `firmware_installed`, `6.0.0-beta.17`, via http from `10.42.1.1`, record 179, there after the restart.
- **k:** 140 times 403 at 17.1 requests a second; the access class held `http://flood-012.example` to `http://flood-139.example`, the change class kept its 24, `dropped` 0.
- **close:** the password removed and the gate off (records 320 to 322 with the restore's one wrong password), no record that nobody asked for, the stack headroom of the writer task 4,796 bytes of 6,144, the internal heap's floor 45,448 bytes, five restarts (four planned, one power cut), no crash line, no E line.

**2026-12-04 08:23, the first run: `SECURITY LOG PASS`, 154 s** (an earlier build of the same day, `159276bc...`; `test-reports/2026-12-04_0823_seclog.md`). Every check was green and the list of records the run printed held one that no leg had asked for: `firmware_rollback`, `after three crashes`, after the upload of leg u. That is the stale job record of the traps above. The rule was corrected (`fw_update`'s decision table, with its host test), the bench got the check z9, and the run of 08:43 is the first on the corrected build. The false record itself stayed in the bench unit's log (its number 19), since nothing short of a factory reset erases it; the stage `fullreset` of the same morning reset the unit, and the log with it.

Before the first run, on the first build with the log (2026-12-04, by hand): the update to it started with `restart_tracker: prev state invalid` (the build added 44 KB of external-RAM data, so the tracker's state of the firmware before could not be read), which is why the log counts its starts itself; and the boot latched `registry_headroom: rt_hooks at 3/4`, which is why the hook table is six.

**2026-12-05 11:56: `SECURITY LOG PASS`, 40 checks, 0 failed, 161 s** (the plain build `a00b924c...`, 4,450,416 bytes, the code as it is after the check against the change rules and the component standard of that day (statics moved to external RAM, files split at the 700 line limit, the settings registry at 64 entries; no behaviour changed but the two login lines, which are DEBUG now); `test-reports/2026-12-05_1156_seclog.md`). The same legs. The counters, the handles and the command's argument table are in external RAM since this day; the writer's stack had 4,792 bytes of headroom, the internal heap's floor was 46,652 bytes, 5 restarts (the planned ones and the power cut), the log whole at the end, no record that nobody asked for, no crash line and no E line. The flood: 16.2 requests a second; the unit was without power for 3.7 s.

**2026-12-05 16:59, with the answer's `you`: `SECURITY LOG PASS`, 48 checks, 0 failed, 250 s** (the plain build `83bfa54f...`, 4,456,224 bytes; `test-reports/2026-12-05_1659_seclog.md`). Seven planned restarts and one power cut.

- **The new check:** `you` read `10.42.1.1`, the address in `who` of the record of the bench's own settings change (record 722). In this run the check still carried the number b3, which the check behind it has too; it is b4 since.
- **As found:** 128 access, 128 change and 32 data records, start 101, next number 720. The start line of leg b: start 102, next number 723, what the route counts.
- **The rest as in the run of 16:10:** leg m filed records 734 to 743 (36 data records at its end), the start line behind the power cut read start 107, next number 747, the flood ran at 15.5 requests a second and left the 128 changes and the 36 data records as they were.
- **close:** no record that nobody asked for, the writer task's stack headroom 4,796 bytes of 6,144, the internal heap's floor 46,628 bytes, eight restarts (seven planned, one power cut), no crash line, no E line.

**2026-12-05 16:10, with the recorded data (leg m): `SECURITY LOG PASS`, 47 checks, 0 failed, 244 s** (the plain build `89df7c3c...`, 4,451,600 bytes; `test-reports/2026-12-05_1610_seclog.md`). Seven planned restarts and one power cut.

- **As found:** 128 access, 128 change and 14 data records (the data records of the two runs of the first cut, below), start 88, next number 502. The start line of leg b: `128 access, 128 change and 14 data record(s), start 89, next number 503`, what the route counts.
- **m1 to m3:** the new file in `/sd/logs` filed nothing; record 514 `data_read`, `seclog_bench.txt`, count 2, via http from `10.42.1.1`, class data; record 515 `data_deleted`, the same name, count 2, class change; the four requests on `/sd/seclog_bench.txt` answered 200 and the format of the mounted card 409, and the next number stayed 516.
- **m4:** record 516 `settings` `data_logger`; 40 rows queued and written; the export gave 40 rows twice (cursor `1796447502:2454`): record 517 `data_read` `export`, count 2; the read from that cursor gave no row and no record; the track had 20 points: record 518 `data_read` `track`.
- **m5:** record 519 `settings`; record 520 `data_expired` via device, `oldest file, to make room`; `/sd/logs` held `dl_1796447534.csv` alone of the logger's files.
- **m6, m7:** record 521 `settings` (the logger as found), records 522 and 523 `data_deleted` for `clock.jsonl` and `dl_1796447534.csv`, `/sd/logs` empty as found; `?class=data` gave the 18 data records and no other, the counts 128, 128 and 18; `seclog -c data -n 2` printed two lines of the class.
- **g, h, u, k:** as in the runs before; the start line behind the power cut `128 access, 128 change and 18 data record(s), start 94, next number 527`; the flood at 15.0 requests a second left the 128 changes and the 18 data records as they were.
- **close:** no record that nobody asked for, the writer task's stack headroom 4,588 bytes of 6,144, the internal heap's floor 46,644 bytes, eight restarts (seven planned, one power cut), no crash line, no E line. Afterwards the settings equal to the copy taken before, `/sd/logs` empty, no fault latched.

**The first cut of the same afternoon, 15:54 and 15:59, and why it was changed.** In the first cut the removal of a log file and a format of the card were records of the data class, and the logger's own removal was a `data_deleted` via device.

- **15:54: `SECURITY LOG FAIL` (2 of 47): m4 and z9, the bench's own mistake.** The read "without a row" asked the export with `since=<tomorrow>`; a plain number is a moment, the export gave the newest file whole, and the record's count read 3 where the bench expected 2 (the traps above). `test-reports/2026-12-05_1554_seclog.md`.
- **15:59: `SECURITY LOG PASS`, 47 checks, 244 s**, the read without a row taken from the cursor. `test-reports/2026-12-05_1559_seclog.md`.
- **Then two faults of the design, found by reading and not by a run.** One: the reads share the ring with the removals, and reads are frequent. The Home Assistant integration reads the logged values as often as every hour, so the record of a log file that somebody removed would have left the log within about five days, and somebody who asks for the export and a track in turn (two records that never fold into each other) would have pushed it out in a minute. Two: a raised count was written within 60 s, a page that reads the logged values while the car drives raises one count for hours, and a write in each of ten minutes running is what the firmware's flash watch latches as `flash_churn`. Now `data_deleted` and `card_format` are changes, the logger's own removal is `data_expired` in the data class, and a raised count of the data class is written within ten minutes. The host suite has both (`test_data_flood_leaves_the_rest`, `test_write_within`).
- **What stays on the bench unit:** the 14 data records of those two runs. Their numbers were given by the first cut, where 65 was a removal: the eight of them that were removals (four a run) read `data_expired` on this firmware. The first cut was never committed and ran on the bench unit alone.

**2026-12-05 18:14 (the plain build `7c6902ca...`, 4,461,680 bytes, with the Bluetooth pairing window of that day): `SECURITY LOG PASS`, 48 checks, 249 s** (`test-reports/2026-12-05_1814_seclog.md`). The component has one event more since that day, `ble_pairing` (47, a change: pairing opened or closed, with who asked or why the unit did it itself), and one detail more for `ble_pair_failed` (`pairing is closed`). This stage runs with Bluetooth off and makes neither, so its counts are the ones of the run before it: the same 48 checks, `b4` (the answer names who asks as his own record names him) among them, the security log task's stack with 4,788 bytes of headroom, the internal heap's floor 46,328 bytes, 8 planned restarts, no E line. The two records are `blesec`'s to prove ([blesec.md](blesec.md)); the host suite has their names and classes (`.\test.ps1 host security_log`, 21 tests).

**2026-12-08 01:41 (the release key in the tree, the bench unit with developer mode on): FAIL, five
checks, 250 s** (`test-reports/2026-12-08_0141_seclog.md`). Every red check was the same fact, and
it is the firmware doing what its README says: a start with developer mode on is a record
(`developer_mode` via `device`, `on at this start`), filed behind the start line. The stage was
written when a start by itself filed nothing, so the start line counted one number less than the
route (`b2`, `g3`, `h4`), the planned restart added two numbers where one was expected (`g2`), and
the close found eight records nobody had asked for, one per start (`z9`). The upload leg was green on
its first run with the new expectation: the build nobody signed is filed as
`firmware_installed` with `6.0.0-beta.17 unsigned`.

**2026-12-08 01:49 (the stage knows the start record): `SECURITY LOG PASS`, 49 checks, 0 failed,
247 s** (`test-reports/2026-12-08_0149_seclog.md`; the plain build `572d249e...`, 4,487,136 bytes,
ELF `62f471cdc47d7427`). The stage reads developer mode as found and leaves it alone. With it on,
each start line check wants exactly the one start record more than the line counted
(`828:developer_mode/device//on at this start/x1` behind the line of start 173, and so on), and a
new check at the close wants every start of the run in the log once
(`z10_every_start_with_developer_mode_on_is_in_the_log_once`: 8 restarts, 8 records of count 1).
With it off a start files nothing, as before, and such a record is one nobody asked for. Seven
planned restarts and one power cut (3.7 s off; the access record of 300 ms before the cut was not
kept, which the leg allows); the security log task's stack headroom 3,916 bytes (4,788 on
2026-12-05: a start record is filed on every start now); the internal heap's floor 44,436 bytes;
no E line, no crash line.

**2026-12-08 08:20, by hand: what a start writes to flash, with developer mode on and off.** Asked
by Ali ("Is there a possibility the security logs keeps writing every start that might kill the
flash ?"). The plain build of that day (ELF `62f471cdc47d7427`), the bench lock held, the counters
`health.flash` of `GET /api/status` read 45 s after each start:

| Start | Flash writes | Bytes written | Blocks erased (4 KB each) | The newest record after it |
|---|---|---|---|---|
| Developer mode on, a plain restart | 29 | 12,928 | 4 | `developer_mode`, `on at this start`, count 2 |
| Developer mode on, a plain restart | 29 | 13,312 | 7 | the same record, count 3 |
| The restart that switches it off (a settings change before it) | 29 | 11,264 | 4 | - |
| Developer mode off, a plain restart | 0 | 0 | 0 | - |
| Developer mode off, a plain restart | 0 | 0 | 0 | - |
| The restart that switches it back on | 87 | 37,120 | 12 | a new start record |

With developer mode off (every unit unless its owner switched it on) a start files nothing and
writes nothing. With it on, each start rewrites the log's 12 KB file once (the record of the start
before it gets its count raised); the first start after the switch writes it twice and the
configuration backup once. The data file system is LittleFS on 1,472 blocks of 4 KB with about
1,430 free (`GET /api/fs/info?path=/data`: 6,029,312 B in all, 172,032 B used), and LittleFS puts
each rewrite on other free blocks. An estimate, not a measurement: 7 blocks a start over 1,430
blocks of 100,000 cycles each (the usual figure for this kind of flash, the chip's own not looked
up) is about 20 million starts. Nothing was changed. The unit was left with developer mode on, as
found.
