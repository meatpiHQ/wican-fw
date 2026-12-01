# A reply longer than 32 frames

Command: `.\test.ps1 longreply` (PC; it opens the tunnel and runs `python tools\testbench\obd\autopid_long_reply_bench.py [--dut localhost:18081] [--pcan PCAN_USBBUS1] [--watch 45]`)

Needs: PC + the PCAN on the DUT's bus + ECU sim v2 on the bus (the ACK source, and the standard rows' ECU); main fw on the DUT on the bench AP, the supply above the sleep voltage. Prints `AUTOPID LONG REPLY PASS`, 29 checks. About 1 min of bench, no restart, no setting changed, no write of the OBD chip. Two rows are added to the unit's table for the poll leg and taken out. `stats.replies_cut` counts since boot: it stays where the poll leg left it (8 or so).

The index row and the other stages: [../TESTING.md](../TESTING.md). The fix: `autopid_cut.c`, `autopid_resp.c` (`ap_resp_row_frames`), `autopid_resp_lines.c` (`ap_resp_collect_lines`), the three sizes in `autopid_private.h` and `autopid_resp_private.h`; the `autopid` README, "A reply longer than a row reads"; `components/HTTP_API.md`, the note of 2026-12-02 under `/api/autopid/test`. The host half: `.\test.ps1 host autopid` (`test_cut.c`, 6 cases, [host.md](host.md)). The page: `node tools\webui_preview\probe_test_cut.mjs` (12 checks).

## What it covers

GitHub issue #1114 (2026-12-01, a Nissan Ariya 2024 on 6.0.0-beta.16): several modules of that car keep a whole log as ONE service 22 record. The body control module's door and lock log is 120 time stamps of four bytes behind its identifier: 483 bytes, 70 CAN frames. A row of the table read the first 256 bytes of a reply as the chip prints it (32 frames of 8) and dropped the rest. Three fixed sizes sat on the reply's way, and none of them said anything when it was reached:

| Size | Until 2026-12-02 | Now |
|---|---|---|
| the chip's text (`AP_RESP_MAX`) | 2048 characters: 70 lines behind an 11-bit id (just), 55 behind a 29-bit id | 6144 |
| the lines of one reply (`AP_MAX_LINES`) | 64 | 160 |
| the bytes the expressions index (`AP_FRAMES_MAX`) | 256: 32 frames | 1280: 160 frames, B0 to B1279 |

A row reads 160 frames now (a record of 1119 bytes), and a reply beyond that is reported: the values in front of the cut are published as before, the test route answers `"cut": true` with a `note`, the poller counts the reply (`stats.replies_cut`, `stats.replies_cut_row`) and the log names the row once, at W.

The stage plays one ECU on the PCAN (`actors/pcan_profile_ecu.py`: real ISO 15765-2, it waits for the chip's flow control) on 745 / 765 and on 18DA40F1 / 18DAF140. Its records are `62 <did>` and time stamps of four bytes, one hour apart, so every frame holds a value of its own that the bench knows:

| Request | Record | Frames |
|---|---|---|
| `22 0123` | 483 bytes | 70: the report's record |
| `22 0125` | 1119 bytes | 160: what a row reads to |
| `22 0124` | 1126 bytes | 161: one frame more |
| `22 0126` | 1500 bytes | 215: far beyond (asked on the 29-bit ids) |

| Leg | What is asked | What must be read |
|---|---|---|
| L0 | nothing played | the unit answers, no app on the chip, the table saved, `NO DATA` for `22 0123` on 745 |
| L1 | the 70-frame record, three shots of the test route | every frame asked for gives its value (0, 1, 10, 20, 31, 32, 40, 50, 62, 63, 64, 66, 68, 69), 70 lines of text, 560 bytes for the expressions, `cut` false |
| L2 | the same record on 29-bit ids | the same |
| L3 | the 160-frame record | every frame asked for (0, 1, 31, 32, 63, 64, 100, 158, 159), 160 lines, 1280 bytes, `cut` false |
| L4 | the 161-frame record; the 215-frame record on 29-bit ids | `cut` true with the sentence; frames 0 to 159 good, frame 160 (and 200) none, no wrong value |
| L5 | the poller, 45 s: a row on the 70-frame record with parameters on frames 1, 31, 32, 63, 64, 68; a row on the 161-frame record with parameters on frames 1, 159, 160 | the first row publishes all six; the second publishes frames 1 and 159 and never 160, every one of its polls is counted in `replies_cut`, `replies_cut_row` names it, the log names it once (a W line of `autopid` with the sentence) and never the first row; no poll fails, no E line of AutoPID or the chip driver |
| L6 | restore | the table as found, `0100` answered by the simulator |

L1 to L4 go through `POST /api/autopid/test` with the row's type, which is the poller's own path. L5 is the poller.

What the stage does not play: an ECU that is slow between its frames. The whole reply must arrive within the request's 1.5 s (measured by hand on 2026-12-02, before the fix, with `internal/issue_1114/tools/repro_1114.py`: 70 frames with 20 ms between them took 1432 ms and were read, with 25 ms the request ended at 1500 ms as `request failed/timeout`). That limit is not changed.

## Records

**2026-12-02 01:24 to 01:27, bench DUT 14c19f457fd9, `v6.0.0p-beta.16-11-g19ca2bd-dirty` (before the fix): the report reproduced**, by hand with `internal/issue_1114/tools/repro_1114.py` (the same ECU and record; captures under `internal/issue_1114/captures/`). The 70-frame record through the test route, 3 shots of 3: `ok` true, 2028 characters of text in 70 lines, 256 bytes for the expressions, values for frames 0, 1, 10, 20 and 31, `null` for frames 32, 40, 50, 62, 63, 64, 66 and 68, no `error`. 32 frames (223 bytes) were read whole and 33 frames lost the last one. 1024 bytes (147 frames): the text cut at 2047 characters in the middle of line 71 (`765 26 96 90 65 5`). The 70 frames on 29-bit ids: the text cut at 2047 characters, 56 of 70 lines, the last one the id alone. The poller, 50 s: a row with parameters on frames 1, 31, 32, 63, 64 and 68 published frames 1 and 31 nine times each and the other four never, and counted as good polls; a row with parameters on frames 40 and 68 only never published and counted in `polls_failed` (7); no line of the log named either row.

**2026-12-02 02:03, the same unit, image sha256 `675382c3` (`v6.0.0p-beta.16-14-g4a1af9a-dirty` with the fix): `AUTOPID LONG REPLY PASS`, 29 checks, 64 s** through the runner (`test-reports/2026-12-02_0203_longreply.md`). L1: all fourteen frames, 3 shots of 3, 142 to 146 ms a shot. L2: the same on 29-bit ids, 138 ms. L3: 160 frames whole in 279 ms, 160 lines, 1280 bytes. L4: 161 frames `cut` with the sentence, frames 0 to 159 good and frame 160 none (292 ms); 215 frames on 29-bit ids `cut`, 166 lines of text left of them, frames 0 to 159 good (367 ms). L5: the 70-frame row published all six parameters 7 times each at least; the 161-frame row published frames 1 and 159 and never 160, `replies_cut` +8 for its 8 polls, `replies_cut_row` `LONG_REPLY_CUT`, ONE line in the log (`W (52585) autopid: LONG_REPLY_CUT: the reply is longer than a row reads (1280 bytes, 160 frames of 8): what is behind B1279 is not read`), `polls_ok` +257, `polls_failed` +0. The table back at 29 rows, `0100` answered `7E8 06 41 00 18 3F 80 03`.

**2026-12-02 02:05, the same image: `AUTOPID LONG REPLY FAIL`, 28 of 29, on the second run of one boot** (`test-reports/2026-12-02_0205_longreply.md`): `the log names the row once`: 0 lines. The row had come back at the table index it left a minute before, and the firmware's once-per-row memory, kept per index, still held it: the row was counted (`replies_cut` +8) and named by `replies_cut_row`, and not named in the log. A defect of the fix, not of the bench: any row put where a cut row had stood was never named. Fixed the same night: the memory is cleared when the tables are loaded (`ap_cut_reset()` from `arm_scheduler()` in `autopid.c`), and the host case `test_cut_a_row_is_named_once` plays it.

**2026-12-02 02:16 and 02:17, the same unit, the final image sha256 `7a37e5f0`: `AUTOPID LONG REPLY PASS`, 29 checks, twice in a row on one boot** (67 s and 68 s; `test-reports/2026-12-02_0216_longreply.md`, `2026-12-02_0217_longreply.md`). Both runs named the row once (`W (39282)` and `W (108651)`, each 8 s behind its own table load). The first: seven readings of every parameter of the 70-frame row at least, `replies_cut` +8 for 8 polls, `polls_ok` +256, `polls_failed` +0. The second: five readings, `replies_cut` +5 for 5 polls, `polls_ok` +159, `polls_failed` +0 (the unit's configuration backup refreshed its copies in that watch, see the traps). 160 frames whole in 287 ms, 161 frames cut in 291 ms, 215 frames on 29-bit ids cut in 375 ms.

**The other stages on the final image (2026-12-02), every row goes through the changed reader:** `twoecus` 28 checks (02:18, `test-reports/2026-12-02_0218_twoecus.md`); `profilee2e` 40 checks, no warning (02:20: the Leaf ZE1 profile with its 28-frame reply); `stackaudit` PASS (02:22, the same four warnings as the day before: the idle and ipc tasks); `kline` 58 checks (02:24, with Automate switched off for it: a pre-CAN reply's one view, and the headers-off path); `multibus` 169 checks (02:30, Automate off: the rows of another bus through the same reader); `host autopid` 215 tests (02:13); the page probes `PROBE TEST CUT PASS` (12 checks), `CAN FILTERS PROBE PASS` 86/86, `ROW BUS PROBE PASS`, `FILTER BUS PROBE PASS` (28 checks) and `SMOKE PASS: 24 routes, 0 errors` on the page with the dialog's new line, and that page read back from the unit. The unit afterwards: Automate on again, its 44 settings groups and 29 rows as found, 0 E lines since its last start, 0 faults, 0 unexpected resets; three restarts of mine (two flashes counted as one each, Automate off and on) beside the stages' own.

## Traps

- **The second run on one boot polls less.** A table load makes the unit's configuration backup refresh its copies a little later (`config_backup: copies refreshed (flash + card)` in the log), and the poller rests while the flash is written: 159 polls in the watch against 256. The bench asks for three readings of a parameter, not for a rate.
- **`kline` and `multibus` want Automate off at the start** and end in three seconds on a unit that has it on (`switch Automate off for the run`). The setting is `autopid.enabled`, one planned restart each way; `internal/issue_1114/tools/automate_switch.py off` / `restore` did it that night and compared the group afterwards.
- **The bench AP was off the Pi that night** (its USB hub had left the Pi at 01:18): the unit sat on the Pi's own radio (`wican-bench-w0`, 10.42.0.x) and the runner's lease lookup returned the old address of the other network, so the stage was run with `-DutIp 10.42.0.41`. The unit's MQTT broker address (10.42.1.1) was unreachable there until the Pi was given that address too, and the MQTT client wrote three E lines every 17 s meanwhile. That is why the bench looks for E lines of `autopid` and `obd_chip` in the log ring and not at the unit's count of all E lines.
- **The ring keeps colour codes.** A line is matched after they are taken out (`W (52585) autopid:` does not stand at a line's start).
- **`replies_cut` and the played ECU's count differ by the test shots.** The test route reports a cut in its answer and does not count it; the bench compares the counter with the requests of the watch alone.
- **A text limit that bites first cannot be played with CAN lines.** 160 lines behind a 29-bit id are 5920 characters, under the 6144 of the text: the line table always ends a CAN reply first. The half line a full text ends in is covered by the host test (`test_cut_text_drops_the_half_line`), with the bench's own cut line.
