# The security log: what is filed, that nothing erases it, what a restart and a power cut leave

Command: `.\test.ps1 seclog -Port <COMn>` (= `python tools\testbench\system\security_log_bench.py --dut localhost:18081 --console <COMn> --image <build\...bin> [--no-powercut] [--restore-only]`; the stage opens the tunnel through rpi001 and names the image itself).

Needs: rpi001 (the tunnel: the unit sees the Pi's address as the sender of every request), the unit's serial console (no tail beside it), the bench power supply for one power cut (ECU sim v2's OBD pin 16), and the plain build on the PC (`.\build.ps1`), which must be the build that runs on the unit. Prints `SECURITY LOG PASS`, 40 checks, four planned restarts and one power cut, about 3 minutes.

The index row and the other stages: [../TESTING.md](../TESTING.md). The feature: `security_log`'s README in the components repo (the events, the record, the two files, when a file is written); the route: `components/HTTP_API.md` section 1c. The pure half (the record's bytes, the ring, the fold, a file's image, the start's number, the time a record gets once the clock is known) is tested on the host (`.\test.ps1 host security_log`, 19 tests). The page's view is the probe's subject (`node tools\webui_preview\probe_security_log.mjs`, `SECURITY LOG PROBE PASS`, 41 checks over the mock API).

## What it answers

Item F1 of the EU cybersecurity list (EN 18031): the device keeps a small log of its own about who got in, who was turned away and what was changed, with the time, kept across power-off, and not erasable by the routes that clear the ordinary log. The stage asks the unit for every kind of event that can be asked for over HTTP and then tries to lose or erase the result.

## What it covers

- **a** as found: the route's shape (the capacity, the clock, the counters, the start's number, the records newest first), `Cache-Control: no-store`, no damaged record.
- **b** a settings change is filed with the document's name and the sender's address and is there after the restart that followed; the start line on the console counts what the route counts; a `PUT` that changes nothing files nothing.
- **c** with the password on, one record each, in order, with its class, its way, the sender, the detail and the count: the password set, two wrong passwords (one record, count 2), a login, a logout, an app token made, the token reads the log, the token revoked, the revoked token shown three times (one record, count 3), a change asked by another site's page (the `Origin` as the detail), a backup download, the older settings export, and 8 KB that are no firmware (`firmware_refused`, `not an application image`). Every record has the event's time and the start it happened in. No password, no session and no token is anywhere in the answer.
- **d** the views: 401 without the password, `?limit=`, `?class=`, 400 for a class that is none.
- **e** nothing erases it: `DELETE`, `POST` and `PUT` on the route are 405, the file routes answer 404 for the folder (a listing, a download, an upload, two deletes) and leave it out of the listing of `/data`, and `DELETE /api/logs/ring` leaves every record.
- **f** the console: `seclog -n 3`, `seclog -c change -n 2`, `seclog --flush`, with no secret on the console.
- **g** a planned restart half a second behind an access event: the record is there (the write before the restart), the numbers go on, the start's number is one more.
- **h** a power cut: an access record older than five seconds and a change one second old are there, no record is damaged, and the start's number went on although the restart tracker's own count read 1 again. An access record made 300 ms before the cut is a metric, not a check (by design it may be gone: a new access record is written within 5 seconds).
- **u** the running build uploaded again: `firmware_installed` with the version and the sender, there after the restart.
- **k** 140 refusals from 140 different sites: the access class holds its 128 newest, the change class lost nothing, no event was dropped.
- **close** the password removed and the gate off again (both filed), the settings as found, the log whole, **no record that no leg asked for**, only the planned restarts, the writer task's stack headroom and the internal heap's floor, no crash line and no E line on the console.

## What it does not cover

- **Bluetooth**: `ble_paired`, `ble_pair_failed` and `ble_passkey` need a phone or the Pi's radio on the air. Not run.
- **`firmware_rollback`**: its subject is the stage `fwupdate` (leg f10 makes an update crash three times; [fwupdate.md](fwupdate.md)).
- **A signed firmware, a refused signature, developer mode**: the stage `fwsign` reads its own records ([fwsign.md](fwsign.md)).
- **A factory reset and the first setup**: the stage `factory` reads the log behind a reset ([factory.md](factory.md)). A factory reset from safe mode is not run anywhere.
- **A backup restore**: not asked for here (it would change the unit's settings).
- **A file that cannot be written** (a full or broken `/data`): the counters and the retry are in the component, not provoked on a unit.
- **The page on the unit**: the view is the probe's subject. Nobody opened it in a browser against the unit in this stage.

## Traps

- **The records stay.** Nothing erases the log, so every run leaves about 160 records in the bench unit's log (the flood alone fills the access class). A later reader of that unit's log sees the benches, not an attack. Other benches add to it too: `pcbench.Dut.settings()` reads `GET /api/settings/backup`, which is filed as `backup_export` with the detail `settings`.
- **The start's number is the log's own**, not `boot_count` of `GET /api/status`. The restart tracker keeps its count in RAM that a power cut empties and that a firmware with another external-RAM layout cannot read (the console then says `restart_tracker: prev state invalid`, a W line that leg h expects). The check z4 therefore counts restarts from the tracker's own records since the cut.
- **The last check of the restore files one wrong password.** `http_auth_bench.py`'s restore, which this bench uses, tries its second password before the first. The close expects that `login_failed`.
- **A stale update job in NVS.** The first run of this stage found a `firmware_rollback` that never happened: the job record of a rollback test of days before was still in NVS, and after the upload of leg u the unit ran from the other slot, which was all the first rule asked. The rule now also asks that the slot of the image that went back is still marked invalid; an old record is marked as seen without a word. The check z9 is the guard: any record that no leg asked for fails the run.
- **A run that dies leaves the password on.** `python tools\testbench\system\security_log_bench.py --dut <host:port> --restore-only` removes it and switches the gate off (so does `http_auth_bench.py --restore-only`: the password is the same).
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
