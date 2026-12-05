# Firmware updates pulled from a manifest

Command: `.\test.ps1 fwupdate` (= `python tools/testbench/system/fw_update_bench.py --dut localhost:18081 --pi rpi001`; by hand add `[--dut-ip 10.42.1.194] [--pi-ip 10.42.1.1] [--port 8446] [--cellular] [--only f1,f4] [--logdir DIR] [--image build/x.bin]`)

Needs: PC + rpi001 (the bench CA at `~/wican-tls`, a server certificate for the hotspot address 10.42.1.1 signed by it at `~/wican-tls-fwbench` (made 2026-10-19; the bench falls back to `~/wican-tls`, whose certificate names 10.42.0.1 only), python3 on the Pi); the DUT on the bench AP running this build with the `cli <-> ws_cli` bridge of the canonical settings; the dongle rig for `--cellular` (downloads refuse over LTE, no override: Ali 2026-10-19)

Moved from the `TESTING.md` test-kinds table on 2026-10-31 (the row's detail cell, whole, as paragraphs). The index row and the other stages: [../TESTING.md](../TESTING.md).

**Firmware updates pulled from a manifest** (prints `FW UPDATE PASS`, 88 checks in a run without `--cellular`, about 8 minutes (467 to 482 s on 2026-12-04; the "~22 min" this line said until then was never measured), 8 to 10 planned restarts, 3 crashes on purpose; 2026-10-18, `internal/TASK_fw_update.md` section 9.2). The claim: the device reads the release list of its device type (`<base_url>wican_pro/firmware/manifest.json`), offers what its channel allows and nothing else, installs only an image whose size, sha256 and project name match the list, records the job across the restart (NVS), and a new image that crashes three times before it settled is rolled back to the previous slot (or by a rollback-enabled bootloader after one crash). rpi001 serves the list, the notes and the images over HTTPS with the bench CA (`actors/fw_server.py` as the transient unit `fw_bench` on 8446: ETag / 304, a GitHub-shaped 302 for every image, the knobs `truncate`, `delay_ms`, `redirect` through `/__ctl`, the request log through `/__dump`); the images are the current build (A, `tools/fw_bin.py`; the DUT must run it) and copies of it with a patched descriptor (`lib/fw_image.py`: B 6.1.0-alfa.90, B2 alfa.91, BETA beta.90, W alfa.95 with project `espnetlink-fw_bench`; the XOR checksum and the appended SHA-256 recomputed, `esptool image-info` agrees). Legs: f0 preflight + setup (the route, the registry headroom, the bench CA as cert set `fwbench`, the settings staged with one restart); f1 up to date and the ETag (etag_hit, the 304 at the server, no flash write per check); f2 B offered with its summary, date and proxied notes; f3 the install (202, checking / downloading / rebooting, back on B, `last_result` pending_verify with the job id, the `ota_apply/ota` record, `restart_tracker --settle` over /ws/cli = verified and the slot valid, a second install = `already`); f4 a wrong sha256 = `failed sha256_mismatch`, nothing activated; f5 a foreign image = `failed wrong_product`, the same image uploaded = 400 `not a WiCAN PRO image`, `?sha256=` wrong = 400 `sha256 mismatch`; f6 the layout verdicts (409 `needs_confirm_wipe` with the labels, `confirm_wipe` runs the backup step and is aborted, serial 409, unknown 409); f7 channel visibility (two restarts); f8 the stepping stone, a yanked newest skipped, a yanked stone = `no_path`, 404s; f9 (`--cellular`, the DUT online through the dongle's LTE) the download refused with `cellular_blocked` and no body override (WiFi only, Ali 2026-10-19); f10 the rollback (B2 installed, `restart_tracker --panic=fault` over /ws/cli up to three times, back on B with `last_result rolled_back by app` and the `ota_rollback/boot` record, or `by bootloader` after one crash under the new bootloader; since 2026-12-04 the security log is read behind it: `firmware_installed` of B2 and `firmware_rollback` with `after three crashes`, once each, and the start after that does not file the rollback again); f11 the legacy push of A on `/upload/ota.bin`; f12 mutual exclusion (a slowed install, an upload answers 409, the abort leaves `/api/ota/status` idle); f13 https only (2026-12-04, item C6 of the EU cybersecurity list): a release whose image address is `http://` is not offered and cannot be installed by name (404 `unknown_version`); a plain http release list address is kept as typed by the settings (two restarts), the status names it (`targets.self.reason` `not_https`), a check asks nothing and ends `not_https`, an install is refused 409 `not_https`, and a second server (`fw_bench_plain` on 8447, plain http, serving the very same list) saw no request from the unit; back on the https address the list is read again. The option `--plain` of this bench is gone with it: no firmware asks over http. Close: the settings as found, the cert set deleted, the server stopped, no reset beyond the three asked for, no E line of the own tags, the `fw_update` task's stack headroom, the heap floor, 0 faults. Companion: `tools/webui_preview` `probe_fw_update.mjs` (`FW UPDATE PROBE PASS`, 58 checks, plain and `--min`) over the mock's `/api/fw_update` scenes, both the WiCAN and the dongle rows.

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
