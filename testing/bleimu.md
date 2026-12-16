# The motion sensor's live data over Bluetooth

Command: `.\test.ps1 bleimu` = `tools/testbench/ble/ble_imu_pi.py` on rpi001, in three steps (`configure`, `ble`, `restore`) through `ble_pi_run.py`

Needs: a firmware from 2026-12-16 on + the DUT on the bench AP + rpi001 (UB500, bleak, python3-dbus). The unit lies still.

Expected: `BLE IMU PASS` and `BLE IMU RESTORED`, about 3 min, three planned restarts. The bench sets a passkey of its own, switches `interface_manager.sta_ble_handover` off so that WiFi stays up as the witness, switches `ble_http` on so that its pair is in the table, and puts `imu_manager`, `ble_manager`, `ble_http` and `interface_manager` back.

The index row and the other stages: [../TESTING.md](../TESTING.md). The WebSocket half: [imulive.md](imulive.md). The contract: `ble_manager/BLE_API.md` 4.6 and `imu_manager/IMU_STREAM_PROTOCOL.md` in the components repo.

## What it covers

| Step | What is checked |
|---|---|
| configure | with live data off `GET /api/ble` has no channel `imu`; after the restart with it on it is there |
| B1 | FFF9 notifies and does not indicate, FFFA takes writes; the pair lies behind all the others in the table, FFF3 and FFF4 among them (a phone that was paired before finds those where they were); connected and paired, nobody listens yet |
| B2 | 20 s at 50 samples a second: every frame arrives whole and in order, the app's count is the unit's, none dropped, one period apart but for the flash erases; 1 g and no rotation |
| B3 | 1600 bytes written to FFFA change nothing |
| B4 | unsubscribed: the unit stops sending |
| B5 | subscribed again beside a WebSocket client: both get the same samples, from now on and not from the past |
| B6 | the link gone: the unit stops |
| B7 | one more restart, 200 samples a second with level measured, the largest samples there are (24 bytes), twice 20 s: every frame, none dropped |
| B8 | subscribed again, and from the first second on the whole settings backup is read three times over WiFi (about a dozen erases and hundreds of flash reads in a second): every frame, and no step longer than one erase takes |
| each count | the task `imu_ble` keeps at least 512 bytes of its stack |
| restore | no E line of the component, no restart but the planned ones, the settings as found |

## What it does not cover

- **A phone.** The central is the Pi with an MTU of 517. A phone with a smaller MTU gets a frame in pieces: the cutting is in the host tests, not on the air here.
- A link at the edge of its range. What a slow link cannot take is counted in `streams.bluetooth.dropped`; no leg makes that happen.

## Records

Bench unit `14c19f457fd9`, firmware `dev-v6` at `8d5e0e7` with the live data uncommitted.

**2026-12-16 09:06 and 09:58: FAIL, both put right the same morning.** 09:06: level was never found at 200 samples a second (the unit's fault: rest was judged on single samples, [imulive.md](imulive.md)), and a limit for samples left out that did not know about the flash erases. 09:58: the same limit again, for the longest step (84 ms, several erases in a row). The bench counts the erases since. (What made the 84 ms was found the same noon, below.)

**2026-12-16 10:04 and 10:14, the final sources: `BLE IMU PASS`, `BLE IMU RESTORED`, 175 s** (`test-reports/2026-12-16_1004_bleimu.md`, `2026-12-16_1014_bleimu.md`). The second run, MTU 517:

| | 50 a second | 200 a second, with the car's values |
|---|---|---|
| samples the app got, of those the unit sent | 1028 of 1032, the rest under way at the goodbye | 4122 of 4146, then 4110 of 4134 |
| gaps, dropped | 0, 0 | 0, 0 |
| bytes a second | 1334 | 5562, 5546 |
| longest step between two samples | 37.4 ms (a flash erase) | 5.5 ms |

Stack of `imu_ble` never used: 2144 bytes, 2048 in the run on the last build of the day (10:44, PASS, `test-reports/2026-12-16_1044_bleimu.md`). The app and the WebSocket client of B5 had 498 samples in common, all the app got.

**2026-12-16 10:47, the stage after this one, [blehttp.md](blehttp.md), FAIL: `Invalid Handle` at the subscribe of FFF3.** The motion sensor starts before `ble_http`, so its pair was laid into the table first and moved FFF3 to FFF6 for every phone paired before. The table is in the order of the UUIDs since; B1 holds the place of the pair, and `blehttp` run directly after `bleimu`, with the same pairing, is the proof (10:58 and 13:23, PASS).

**2026-12-16 10:55: FAIL, one step of 86 ms with a single erase.** Not a limit that was too tight: the flash worker (`flash_jobs`) ran far above its callers. Found with a trap in the sampler that named the tasks that had run; the record is in `flash_jobs/README.md`. Two causes, two rules: the worker's priority is set for every job and no longer only raised (B8 is the test), and it follows the caller's own priority, not an inherited one (13:13: 101 ms in the first 200 a second stream, the one that overlaps the backup copies).

**2026-12-16 11:51 to 12:33: B8 FAIL three times, the sampler's own fault.** Right after a late sample the next one followed within 1.0 to 1.6 ms, and the chip had nothing new to say yet. A sample that would follow by less than half a period is not taken since, and `paced()` of `lib/imu_stream.py` asks for it.

**2026-12-16 14:17 to 14:27, the last build of the day (`d6e660a7...`, 4,570,480 bytes): PASS, PASS, FAIL, FAIL, and the two reds were the bench's own limit.** Both at the first 200 a second: two steps of 8.2 and 8.4 ms with no erase. `paced()` said "no step longer than two and a half periods without an erase" and counted every step over one and a half. It counts by its own rule since, with one in a hundred allowed between the two; the streams of this day's real faults (81 ms for one erase, the same reading twice, a pause with no erase) are its own check now and stay red: `python tools/testbench/lib/imu_stream.py`. What held those two samples up for 3 ms was not looked into.

**2026-12-16 15:18 to 15:28, the same image: `BLE IMU PASS`, `BLE IMU RESTORED`, four times in a row** (`test-reports/2026-12-16_1518_bleimu.md`, `_1521_`, `_1525_`, `_1528_`). All eight runs on this image together: no gap and no sample dropped; the longest step of B8 26.6 to 32.5 ms with 9 to 15 erases in four seconds; the longest step of all 44.4 ms, at 50 a second (a period and an erase); `imu_ble` with 2000 bytes of its stack never used at the least.

## Traps

- A central that was paired before live data was switched on does not see FFF9: BlueZ, iOS and Windows remember the table. The bench drops its pairing first.
- The bench needs `lib/imu_stream.py` on the Pi: `ble_pi_run.py` copies `tools/testbench/lib/` along since this day.
