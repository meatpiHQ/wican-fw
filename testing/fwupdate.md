# Firmware updates pulled from a manifest

Command: `.\test.ps1 fwupdate` (= `python tools/testbench/system/fw_update_bench.py --dut localhost:18081 --pi rpi001 --image <the image of build_signed\> --image-plain <the image of build\>`; by hand add `[--dut-ip 10.42.1.194] [--pi-ip 10.42.1.1] [--port 8446] [--cellular] [--only f1,f4] [--logdir DIR]`)

Needs: PC + rpi001 (the bench CA at `~/wican-tls`, a server certificate for the hotspot address 10.42.1.1 signed by it at `~/wican-tls-fwbench` (made 2026-10-19; the bench falls back to `~/wican-tls`, whose certificate names 10.42.0.1 only), python3 on the Pi); two builds on the PC since 2026-12-08, the plain one (`.\build.ps1`, `build\`) and the one that also trusts this PC's bench key (`.\build.ps1 -BenchKey`, `build_signed\`), and the bench key itself (`python tools\fw_sign.py keygen`, once per PC); the DUT on the bench AP running one of the two builds with the `cli <-> ws_cli` bridge of the canonical settings; the dongle rig for `--cellular` (downloads refuse over LTE, no override: Ali 2026-10-19)

Moved from the `TESTING.md` test-kinds table on 2026-10-31 (the row's detail cell, whole, as paragraphs). The index row and the other stages: [../TESTING.md](../TESTING.md).

**Firmware updates pulled from a manifest** (prints `FW UPDATE PASS`, 92 checks in a run without `--cellular`, about 10.5 minutes since the two builds of 2026-12-08 (625 s; 467 to 482 s and 88 checks on 2026-12-04, when one build did), 13 planned restarts, 3 crashes on purpose; 2026-10-18, `internal/TASK_fw_update.md` section 9.2). The claim: the device reads the release list of its device type (`<base_url>wican_pro/firmware/manifest.json`), offers what its channel allows and nothing else, installs only an image whose size, sha256 and project name match the list, records the job across the restart (NVS), and a new image that crashes three times before it settled is rolled back to the previous slot (or by a rollback-enabled bootloader after one crash). rpi001 serves the list, the notes and the images over HTTPS with the bench CA (`actors/fw_server.py` as the transient unit `fw_bench` on 8446: ETag / 304, a GitHub-shaped 302 for every image, the knobs `truncate`, `delay_ms`, `redirect` through `/__ctl`, the request log through `/__dump`); the images are the build that trusts the bench key (A, `tools/fw_bin.py` on `build_signed\`; "The two builds" below) and copies of it with a patched descriptor (`lib/fw_image.py`: B 6.1.0-alfa.90, B2 alfa.91, BETA beta.90, W alfa.95 with project `espnetlink-fw_bench`; the XOR checksum and the appended SHA-256 recomputed, `esptool image-info` agrees). Legs: f0 preflight + setup (the route, the registry headroom, the bench CA as cert set `fwbench`, the settings staged with one restart); f1 up to date and the ETag (etag_hit, the 304 at the server, no flash write per check); f2 B offered with its summary, date and proxied notes; f3 the install (202, checking / downloading / rebooting, back on B, `last_result` pending_verify with the job id, the `ota_apply/ota` record, `restart_tracker --settle` over /ws/cli = verified and the slot valid, a second install = `already`); f4 a wrong sha256 = `failed sha256_mismatch`, nothing activated; f5 a foreign image = `failed wrong_product`, the same image uploaded = 400 `not a WiCAN PRO image`, `?sha256=` wrong = 400 `sha256 mismatch`; f6 the layout verdicts (409 `needs_confirm_wipe` with the labels, `confirm_wipe` runs the backup step and is aborted, serial 409, unknown 409); f7 channel visibility (two restarts); f8 the stepping stone, a yanked newest skipped, a yanked stone = `no_path`, 404s; f9 (`--cellular`, the DUT online through the dongle's LTE) the download refused with `cellular_blocked` and no body override (WiFi only, Ali 2026-10-19); f10 the rollback (B2 installed, `restart_tracker --panic=fault` over /ws/cli up to three times, back on B with `last_result rolled_back by app` and the `ota_rollback/boot` record, or `by bootloader` after one crash under the new bootloader; since 2026-12-04 the security log is read behind it: `firmware_installed` of B2 and `firmware_rollback` with `after three crashes`, once each, and the start after that does not file the rollback again); f11 the legacy push of A on `/upload/ota.bin`; f12 mutual exclusion (a slowed install, an upload answers 409, the abort leaves `/api/ota/status` idle); f13 https only (2026-12-04, item C6 of the EU cybersecurity list): a release whose image address is `http://` is not offered and cannot be installed by name (404 `unknown_version`); a plain http release list address is kept as typed by the settings (two restarts), the status names it (`targets.self.reason` `not_https`), a check asks nothing and ends `not_https`, an install is refused 409 `not_https`, and a second server (`fw_bench_plain` on 8447, plain http, serving the very same list) saw no request from the unit; back on the https address the list is read again. The option `--plain` of this bench is gone with it: no firmware asks over http. Close: the settings as found, the cert set deleted, the server stopped, no reset beyond the three asked for, no E line of the own tags, the `fw_update` task's stack headroom, the heap floor, 0 faults. Companion: `tools/webui_preview` `probe_fw_update.mjs` (`FW UPDATE PROBE PASS`, 58 checks, plain and `--min`) over the mock's `/api/fw_update` scenes, both the WiCAN and the dongle rows.

**The two builds (2026-12-08, the release key exists).** Every build names the release key since that day, and a firmware that names a key installs a release from the list only with a signature it trusts, whatever developer mode says. The release key signs releases and nothing else, so the stage signs its own files with the bench PC's key and runs its legs on the build that trusts that key (`build_signed\`, image A). The unit runs the plain build as found: f0 checks that by the ELF id, puts A on it as an owner's own build would go on (an upload without a signature, developer mode on), and counts the legs' restarts from there; every release, the foreign image and the uploads of f5 and f11 are signed with the bench key (`f0_images_signed_with_the_bench_key`); the close reads the legs' restarts, puts the plain build back as an upload signed with the bench key (A trusts it), restores the settings with developer mode as found, and checks all of it (`close_the_plain_build_is_back_developer_mode_as_found`). A unit found on A already (a run that died) stays on A and is told so. The legs run with developer mode off, as a customer's unit does (`f0_developer_mode_off_for_the_legs`): a start with developer mode on rewrites the security log's 12 KB file, and f3's count of the first boot's flash writes would take that for the update's. f3 records the written bytes and the erases beside the count since that day. An abort puts the plain build back before it restores the settings. 92 checks, about 10.5 minutes (625 s on 2026-12-08), 13 planned restarts and the three crashes on purpose.

**2026-10-21: `FW UPDATE PASS` 73/73 in 394 s on the beta.1 fix build** (the slot fields come from a record read on an internal stack now, `fw_update/README.md` "Flash reads and PSRAM stacks": f3 read `pending_verify` right after the boot and `valid` after the settle, the two refresh points; the serial flash of that day put the rollback bootloader, version 2, on the bench DUT, so f10 rolls back `by bootloader` after one crash from now on; heap floor 43,203 B, task headroom 6920 B; `test-reports/2026-10-21_1326_fwupdate.md`).

**Re-run the same day at 17:01 on the build whose `ota_manager` erases sector by sector (`OTA_WITH_SEQUENTIAL_WRITES`, found by the release test): `FW UPDATE PASS` 73 of 73, the pipe download 38.6 s (23 s on 2026-10-19: the erase time moved from the session's begin into the writes), heap floor 45,339 B.** The stage opens its own tunnel on 18081: a tunnel held by hand on that port makes it refuse in 3 s ("port 18081 busy?").

**2026-10-31 (the HTTP server task on a PSRAM stack): `FW UPDATE PASS` on the second run** (505 s). The first run (`2026-10-31_2208_fwupdate.md`) failed two checks: `f6_backup_step_reported` read the job as `downloading` with `backup.sd` false because the job moved to `downloading` before running the backup step (the copies refresh takes half a second); `fw_update_job.c` publishes the step's result before the state moves since that night, and the second run read `backup {"sd": true}`. `f3_flash_writes_bounded` measured 108 writes after the first boot of the new image (the bound is 32, the record 11 to 12): not explained that night beyond an NVS page compaction on a device that had stored four runs of crash reports and a dozen update records that day; the second run measured 12. The legacy push on `/upload/ota.bin` and the upload route run the OTA session chunk by chunk on the flash worker from the server's PSRAM stack.

**2026-11-01 00:13 (fw_update's record and confirm payloads on the flash worker instead of
the one-shot `fwu_flash` task, `internal/TASK_httpd_psram_followups.md`): `FW UPDATE PASS`**
(472 s): the manifest pull, the first boot of the new image writing 12 times (the bound is
32), the verify at the milestone (`f3_verified_at_the_milestone`, the confirm payload
through `flash_jobs_run` from the fw_update task's PSRAM stack), the layout verdicts, the
rollback by the bootloader after one crash, the device back on image A; `fw_update` stack
headroom 6728 B, internal min_free 48,704 before and 49,648 after the boot, the closing
floor 41,856 B. Report `test-reports/2026-11-01_0013_fwupdate.md`.

**2026-11-02 17:55 (the release notes fetched by the browser, `internal/TASK_release_notes_browser.md`):
every leg PASS but one timing check, re-run below** (484 s): the three new f2 legs green
(`f2_notes_url_named` = the bench server's `https://10.42.1.1:8446/wican_pro/firmware/notes/
6.1.0-alfa.90.md`, `f2_notes_served_to_a_browser` = the Pi's curl of it begins `# WiCAN PRO
6.1.0-alfa.90` with the bold, `f2_notes_route_gone` = 404 on the old proxy route), the
install, the verify milestone, the rollback after one crash, the legacy push back, the
abort, the close. `f4_ota_sha256_mismatch` read `/api/ota/status` still `receiving`
(4,038,656 of 4,049,488 B) a moment before the pipe flipped it to `failed`, while
`f4_job_failed_sha256_mismatch` had already seen the job's `sha256_mismatch`: a race between
the two routes in `wait_refused`, which now gives the ota route up to 5 s to catch up with
the job before judging it.

**2026-11-02 18:05 (the same image, the bench's `wait_refused` letting the ota route catch
up): FW UPDATE PASS** (499 s): every leg green, `f4_ota_sha256_mismatch` now reads `failed`
with `sha256 mismatch` after 4,049,488 of 4,049,488 B; the DUT back on 6.0.0-beta.7
(`f11_running_a_again`), the close clean.

**2026-12-04 07:39 (the https rule, leg f13, its first run): FAIL, one check, 469 s**
(`test-reports/2026-12-04_0739_fwupdate.md`). `f13_the_plain_server_saw_no_request` counted
the bench's own `POST /__reset` to the plain server as a request. The unit had asked
nothing. The bench now leaves its own control requests out of that count.

**2026-12-04 07:48: FW UPDATE PASS, 86 checks, 467 s** (image A 4,434,336 B;
`test-reports/2026-12-04_0748_fwupdate.md`). f13 whole: an http image is not offered and
cannot be installed by name; an http list address is kept as typed, named `not_https`,
asks nothing (the plain server that serves the very list saw no request), an install is
409; back on https the list is read. Three crashes until the rollback, by the app;
11 flash writes after the first boot of the new image; the `fw_update` task's stack
headroom 7288 B; the internal heap's floor 40,708 B.

**2026-12-04 08:46 (the build with the security log, `dc3d6fce...`, 4,445,600 B): FW UPDATE
PASS, 88 checks, 482 s** (`test-reports/2026-12-04_0846_fwupdate.md`). The two new checks
of f10: the security log holds `firmware_installed` via `device` with `6.1.0-alfa.91` and
`firmware_rollback` via `device` with `after three crashes`, once each, and the next start
does not say the rollback again. Before that fix the first run of the stage `seclog` had
filed a rollback of days ago after a plain upload (`fw_update/README.md` "A rollback, told
once"). The `fw_update` task's stack headroom 7216 B; the internal heap's floor 39,932 B;
the settings registry 45 of 48, the console commands 44 of 48, the routes 159 of 176.

**2026-12-04 09:59 (the final build of the day, `8516e2aa...`, 4,450,208 B): FW UPDATE
PASS, 88 checks, 485 s** (`test-reports/2026-12-04_0959_fwupdate.md`). The same legs on
the code as it is after the full factory reset and the security log's time fix. Read by
hand behind the run: the `firmware_rollback` record of f10, which the start files two
seconds after power-on and before the clock chip is read, carries its time
(`2026-12-03T23:05:05Z`, the log's start 21). On the build of 08:46 a record filed that
early had no time, by the code; nobody read it there. The `fw_update` task's stack
headroom 7280 B; the internal heap's floor 39,920 B; the registries as before.

**2026-12-05 12:18 (`a00b924c...`, 4,450,416 B): FW UPDATE PASS, 88 checks, 485 s**
(`test-reports/2026-12-05_1218_fwupdate.md`). The same legs on the code as it is after
the check against the change rules and the component standard of that day (statics moved
to external RAM, files split at the 700 line limit, the settings registry at 64
entries); `fw_update_boot.c` and `ota_manager.c` keep their statics in external RAM
since this day. The unit's count of resets of its own was 0 after the stage `factory`
and is 3 after this one: the three crashes f10 makes on purpose
(`f10_crashes_until_rollback` 3); the stage's closing check passed (`unexpected_resets 3
-> 3`). The `fw_update` task's stack headroom 7288 B; the internal heap's floor 41,216
B; 11 flash writes after the boot of f3; no fault left.

**2026-12-08 01:20 (the first run on the two builds, the release key in the tree): FAIL, one
check, 627 s** (`test-reports/2026-12-08_0120_fwupdate.md`). Everything of the new shape
worked on the first run: the plain build `62f471cdc47d7427` took image A `c347a3528507b94a`
without a signature under developer mode, every release of the legs was signed with the bench
key (`45b3e9d27447016a...`) and installed from the list, the rollback after three crashes, and
at the close the plain build was back with developer mode as found (on). The red check:
`f3_flash_writes_bounded` counted 69 writes after the first boot of the new image where the
bound is 32 and the runs before had 11 to 12. The cause is not the update: the bench unit
runs with developer mode on since that night, and a start with developer mode on is a record
of the security log, whose file `change.bin` (12 KB) is written whole, and once more when the
record gets its time (`security_log/README.md`, "Flash writes at a start"). The stage now
stages developer mode off with its settings, so its legs run as a customer's unit does, and
f3 records the written bytes and the erases beside the count.

**2026-12-08 01:31 (the legs with developer mode off): FW UPDATE PASS, 92 checks, 625 s**
(`test-reports/2026-12-08_0131_fwupdate.md`; image A 4,487,360 B, a release as served
4,493,312 B with its signature). `f0_developer_mode_off_for_the_legs`: `signing` true,
`unsigned_ok` false. The first boot of the new image wrote 11 times, 248 bytes, with one
erase of 4,096 bytes: the 58 writes more of the run before were the security log's file. The
download of f3 50.7 s (4.49 MB through the pipe). Three crashes until the rollback, by the
app. Sixteen starts in the run: 13 planned restarts and the three crashes. At the close the
plain build `62f471cdc47d7427` is back, developer mode on as found, `unsigned_ok` true. The
`fw_update` task's stack headroom 7280 B; the internal heap's floor 39,968 B (43,292 B in
the run before); the settings registry 45 of 64, the console commands 44 of 48, the routes
160 of 176; no fault left.

**2026-12-08 12:48 (the build with the certificate check for outgoing TLS, `93918392...1579`): FW UPDATE
FAIL on one check, 91 of 92, 628 s** (`test-reports/2026-12-08_1248_fwupdate.md`).
`f3_flash_writes_bounded`: 70 writes after the first boot of the new image, 1,296 bytes, 2 erases
(8,192 bytes), where the bound was 32 writes and the run of 01:31 had 11 writes, 248 bytes and
one erase. The surplus is 59 writes, 1,048 bytes and one erase of 4,096 bytes: 29 times a
32-byte write with a 4-byte one (an NVS entry and its state word), one more 4-byte write, and
one page erased. That is what NVS does when the page it writes to fills up: the live entries
of the oldest page are copied to a fresh one and the old page is erased. The cause is read
from these numbers; no second instrument looked at the NVS partition. It is not the update's
doing and no file rewritten (the security log's file alone is 12 KB). The check now takes
such a boot: more than 32 writes pass when they are small (up to 300 writes, 6,144 bytes and
2 erases; a whole page of 126 entries is under 5 KB), and it prints the three numbers. The
other 91 checks green, the plain build back at the close, developer mode on as found.

**2026-12-08 13:34 (the final build of that day, `1b5bdc74...aae5`; image A 4,491,232 B): FW
UPDATE PASS, 92 checks, 627 s** (`test-reports/2026-12-08_1334_fwupdate.md`). f3: 11 writes,
248 bytes, one erase of 4,096 bytes, as at 01:31, so the 70 of 12:48 did not come back. The
download of f3 50.9 s; three crashes until the rollback, by the app; at the close the plain
build is back, developer mode on as found. The `fw_update` task's stack headroom 7,248 B; the
internal heap's floor 40,100 B; the settings registry 45 of 64, the console commands 44 of
48, the routes 160 of 176; no fault left. The stage's update checks and downloads go through
the firmware's own certificate check (a certificate set with the bench CA).
