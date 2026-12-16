# The motion sensor's live data: the API, the WebSocket, level

Command: `.\test.ps1 imulive` = `python tools\testbench\imu\imu_live_bench.py --dut localhost:18081` (PC; one ssh forward through rpi001 to the DUT's port 80)

Needs: a firmware from 2026-12-16 on (the setting `live` of `imu_manager`) + the DUT on the bench AP + rpi001. The unit lies still for the whole run. No car, no simulator, nothing on the bus.

A unit that sleeps is a leg of its own: `.\test.ps1 imulive -DriveArgs '--asleep'` (about 6 min, the simulator's supply moves the voltage; `imu/imu_sleep_leg.py`).

Expected: `IMU LIVE PASS`, about 3 min, three planned restarts, the settings back as found. A level that was set up on the unit before is lost (it cannot be read out); the bench says so.

The index row and the other stages: [../TESTING.md](../TESTING.md). The same data over Bluetooth: [bleimu.md](bleimu.md). The bytes: `imu_manager/IMU_STREAM_PROTOCOL.md` in the components repo.

## What it covers

| Leg | What is checked |
|---|---|
| off | as shipped: `live` false, no gyro in the answer, acceleration and temperature as before; the chip's own registers (`imu -x`) say the gyro has no power; `POST /api/imu/level` is 409 with the reason; `/ws/imu` opens and stays silent |
| on | from there straight to 200 samples a second, 2000 degrees a second, 16 g: every field of the answer, the reading moves on, 1 g and no rotation at rest, the registers hold the ranges, the rates and the power modes |
| stream | what the client got is what the unit counted: no gap in the frame numbers, no sample dropped, the samples one period apart. A step that is longer must be paid for by an erase of the unit's own flash, counted by `/api/status` `health.flash.erases` |
| two | a second client beside the first: both get every sample |
| level | three refused bodies, then three seconds of rest: found, the samples grow from 14 to 24 bytes, the raw ones stay as they were, the yaw rate reads 0 where the raw gyro reads its zero offset, the other four values wait; a cancelled measurement keeps what was there |
| kept | level is there after a restart; the same legs at 50 samples a second, 500 degrees a second and 2 g, where 1 g must read the same as at 16 g; level measured again at this rate |
| clear, end | level forgotten; the settings as found, the gyro without power; only the planned restarts, no E line of the component, at least 512 bytes of each task's stack never used, two free places in every registry |

With `--asleep`, and nothing else then:

| Leg | What is checked |
|---|---|
| Z1 | 200 samples a second with a client listening, level measured, the supply under the sleep voltage: the client has every sample up to the sleep, the unit draws less than 5 mA |
| Z2 | woken by the supply (`power_wake`): live data is back with the gyro at its range, level is still there |
| Z3 | the same sleep with live data off: live data costs less than 0.08 mA more. A sleeping unit answers nothing, so this is how a gyro that stayed on shows |

## What it does not cover

- **A car.** Forward, braking, cornering, pitch and roll need one to drive. They are tested against a simulated car only (`.\test.ps1 host imu_manager`).
- **A movement of the unit.** Nothing turns or shakes it here, so the directions of the axes and the sign of a rotation are not checked: they come from the board's layout.
- How easily the bump detector fires while live data is on (the chip then samples faster and filtered). That needs the shaker: [imushake.md](imushake.md).

## Records

Bench unit `14c19f457fd9`, firmware `dev-v6` at `8d5e0e7` with the live data uncommitted.

**2026-12-16 08:42: FAIL, the unit did not come back.** The first image with live data on restarted three times in a row and was parked: the task `imu_ws` asked `websocket_manager_stats()` before that component had started, on a lock that did not exist yet. The call answers `ESP_ERR_INVALID_STATE` since.

**2026-12-16 08:50: FAIL, the bench's own fault** (the `WS.pump()` trap below). It read for 9.3 min without an end: 27,894 samples at 50.00 a second, none missing.

**The same morning, found with the bench's legs by hand.** At 200 samples a second the start failed from a chip in low power (6 of 6): the accelerometer stopped measuring and the initialisation of the chip's motion processor never ended. With the sensors stopped first: 32 of 32 changes of the rate, from off and back, at all four rates, with the sustained-motion detector on and off. And at 200 a second level was never found: the Z rotation is so noisy there that a unit lying still did not count as resting. Rest is judged on means of 40 ms since.

**2026-12-16 10:07, the final sources: `IMU LIVE PASS`, 166 s** (`test-reports/2026-12-16_1007_imulive.md`; PASS before that at 09:03 and 09:55).

| | 200 a second | 50 a second |
|---|---|---|
| samples the client got, of those the unit sent | 4116 of 4124, the rest under way at the close | 1028 of 1030 |
| gaps, dropped, read errors | 0, 0, 0 | 0, 0, 0 |
| longest step between two samples | 25.4 ms (flash erases), 5.7 ms without | 25.9 ms |
| bytes a second | 3492, with the car's values 5538 | 1846 with them |
| level found after | 3.6 s | 3.4 s |
| yaw rate at rest | 0.002 degrees a second (raw -1.20) | |

Stack never used: `imu_detector` 1816 bytes, `imu_live` 1424, `imu_ws` 2144. The lowest free internal RAM 42248 bytes.

**2026-12-16 10:21, `--asleep`: `IMU LIVE PASS`, 363 s** (`test-reports/2026-12-16_1021_imulive.md`). Asleep 63 s after the supply went to 12.9 V, the client with 12,138 samples and no gap up to then; 4.38 mA asleep after live data, 4.36 mA without it (81 readings each); woken by the supply, 2547 samples when the bench looked, level kept.

**The same leg on a firmware with the line that stops the live data taken out of `main_sleep.c`: FAIL at Z3, as it must:** 4.50 against 4.35 mA. The limit was 0.12 mA in these two runs and is 0.08 since.

**2026-12-16 10:41, the last build of the day: `IMU LIVE PASS`** (`test-reports/2026-12-16_1041_imulive.md`; the sources as in the working trees, the same numbers; `imu_ws` 2048 bytes never used).

One look at the pauses the same morning: 4 flash erases in a minute and 4 pauses of about 25 ms, each within a sample of its erase, none in the other 58 seconds.

**2026-12-16 12:04: `IMU LIVE FAIL`, steps of 1.0 ms,** with the check for short steps that had just been added (the sampler's fault, [bleimu.md](bleimu.md)). PASS since.

Over 200 s at 200 a second with a setting saved every two seconds: 303 flash erases, 303 late steps, 14.6 to 25.3 ms each, none without an erase.

**2026-12-16, the last build (`d6e660a7...`, 4,570,480 bytes): `IMU LIVE PASS`** at 14:46 and 15:31 (`test-reports/2026-12-16_1446_imulive.md`, `2026-12-16_1531_imulive.md`), **and with `--asleep` at 14:40** (`2026-12-16_1440_imulive.md`: 4.39 mA asleep after live data, 4.42 mA without it; 12,572 samples and no gap up to the sleep). At 15:31, 200 a second: 4108 samples of 4115, 7 late with 7 erases, the longest step 27.2 ms. Stack never used: `imu_detector` 1816 bytes, `imu_live` 1408, `imu_ws` 1872; the lowest free internal RAM 42,264 bytes.

## Traps

- **A sample that comes 25 ms late is not a fault.** Every erase of a 4 KB sector of the unit's own flash holds the sampler up. The bench counts the erases and allows two pauses for each, none longer than one erase takes; without an erase no step may be longer than two and a half periods (`paced()` of `lib/imu_stream.py`). Fixed limits for the longest step made the bench red at random.
- `WS.pump()` of `lib/wsmin.py` reads until the socket is quiet for its timeout. With a frame every 40 ms a timeout of 0.2 s never comes: the bench uses 0.01 s.
- A chip keeps running over a restart of the ESP32. Only a start that changes its way of running shows the fault of the first day, so the leg "on" must come from "off".
- A level measured before the run is lost.
- `-DriveArgs` with one word alone came through letter by letter until 2026-12-16 (PowerShell splats a string that way); the stage wraps it in `@( )` now, `imushake` too.
