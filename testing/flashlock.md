
# The ECU flash lock of the script engine, on the device

Command: `.\test.ps1 flashlock [-SkipSleep]` (= `python tools\testbench\obd\flash_lock_bench.py --dut localhost:18081 [--skip-sleep]`; the stage opens the tunnel through rpi001 for the web API).

Needs: the main firmware on the unit, reachable through rpi001; the unit's own CAN node on (`can_manager` enabled) and ECU sim v2 answering `7E0 01 00` on that bus. The bench switches the script engine on with Allow reflash for the run and puts the settings back. Prints `FLASH LOCK PASS`, about 1.5 min, four planned restarts (the staged settings, two wakes from a test sleep of 8 s, the restore). No console capture: the test sleeps take the port away. No ECU is written: the scripts commit, ask the simulator `01 00` in a loop and end.

The index row and the other stages: [../TESTING.md](../TESTING.md). The web page's notice for the same lock: [probe_flash_lock.md](probe_flash_lock.md). The rules themselves (pure, host-tested): [host.md](host.md), `script_engine` and `obd_chip`.

## What it answers

Whether the device is locked the way the feature says while a script writes an ECU, whether it stays usable when such a run fails, and whether its owner can get out of that state.

A script that flashes an ECU calls `flash_commit(label)` at its point of no return (meatpi-components pull request 18, by bachajon, 2026-11-27). From there until the run ends the device is `committed`: WiCAN's own CAN node transmits for the script runner only, the OBD chip takes no request, changes over HTTP are refused with 423, and a sleep entry waits. A run that fails behind its commit leaves the lock `failed`; a restart in the middle comes back in `recovery` (the label is in NVS). In both the vehicle bus stays locked until a recovery run commits and ends well, or somebody releases the lock.

The review of the pull request on this bench (2026-11-28 and 2026-11-30) found four points, fixed on top of the contributor's commits, and each has a check here:

1. **The chip's own words were refused under the lock, the sleep word included.** The lock kept every command from the OBD chip. With a lock held (which can last days) the chip report read `ESP_ERR_INVALID_STATE` and a sleep entry logged `chip did not take STSLEEP0 (ESP_ERR_INVALID_STATE)`, leaving the chip to the pin alone. Now only what reaches the bus is refused (checks `A8`, `A9`, `B5`, `B6`).
2. **A lock whose NVS record could not be erased could not be left** (the release answered 500 and kept the lock). The rule is host-tested and the page's dialog is probed over the mock; this bench does not break NVS.
3. **A failed flash left the whole device unmanageable**: every setting, file, update and restart got 423 in `failed` and `recovery` too. Now only a run that is writing refuses them (checks `B3`, `C2`), and a page that shows the lock exists ([probe_flash_lock.md](probe_flash_lock.md)).
4. **Stop was not served inside a long wait before the commit**: a `flash_can_recv` of 20 s, stopped 2 s in, ended at 20 s and the run was reported ok (checks `D1`, `D2`).

## What it covers

| Check | What is asserted |
|---|---|
| `P1`, `P2` | the unit answers; with the script engine on, `GET /api/scripts/status?brief=1` says `idle` |
| `A0`, `A1` a committed run | an async run that commits with the label `bench lock` and asks the simulator in a loop: the status says `committed` with that label |
| `A2` to `A5` | a settings PUT, a restart and a synchronous run get 423; the 423 names what is going on and what to do (`a script is writing an ECU`, `POST /api/scripts/stop`) |
| `A6` | reads pass |
| `A7` | a frame from the console (`can send`) is refused by the transmit gate: `tx_gated` of `GET /api/can` counts it |
| `A8` | an app's bytes on `/ws/obd` are refused by the chip's bus lock: `bus_lock.refused` of `GET /api/obd_chip` counts them, `held` is true (skipped on a firmware without the reader) |
| `A9` | **the chip's own words pass**: `GET /api/obd_chip/report` reads `ATI`, `VTVERS` and `ATRV` from the chip under the lock |
| `A10`, `A11` | Stop behind the commit is an abort request (`abort_requested`), the script ends itself, the run is not ok and the lock is `failed` |
| `B1`, `B2` a flash that failed | the bus stays locked (the console's frame is refused again), a synchronous run does not start (423: a recovery run is async) |
| `B3` | **the device stays manageable**: a settings PUT is taken (200) |
| `B4` | the console's `script status` names the lock and its label |
| `B5` | the chip still reads under the kept lock |
| `B6a`, `B6b`, `B6` | a test sleep of 8 s with the lock held: the unit sleeps and is back, and the entry in the ring log reads `chip asleep by command (STSLEEP0 answered OK)`, not `did not take STSLEEP0` |
| `C1` a restart in the middle | the wake is a restart with the record in NVS: the status says `recovery` with the label |
| `C2`, `C3` | still manageable (a settings PUT is taken), the bus still locked |
| `C4` to `C7` | a release without `{"ack": true}` is refused (400); with it the lock opens (200, `idle`); a second one finds nothing (409); the console's frame goes out again |
| `D1`, `D2`, `D3` Stop inside a long wait | a run waiting 20 s in `flash_can_recv` for a frame that never comes, Stop 2 s in: it ends within 1.5 s of the Stop, is reported not ok (`killed: script stopped by request`), and the lock is untouched |
| `E1`, `E2` a recovery run | a run that fails behind its commit leaves `failed`; an async run that commits and ends well opens the lock by itself |
| `F0` to `F3` a sleep entry while a flash is being written | a second committed run, then `sleep test 8` on the console: the ring log reads `ECU flash in progress: sleep waits for it (up to 180 s)`, and 6 s later the unit answers with the run still going |
| `F4`, `F5`, `F6` | with the run stopped the sleep goes on (the unit stops answering), the wake is in `recovery`, and the release opens it |
| `R1` to `R4` | settings back as found, only the planned restarts, no new E line in any boot of the run, the lock `idle` at the end |

`-SkipSleep` leaves out the test sleeps: `B6` and leg `F` are skipped and the restart in the middle is a `POST /api/restart` (taken, since the device is manageable in `failed`).

## What it does not cover

- **A real ECU.** Nothing is written anywhere: the lock, the gates and the ways out are what is tested, not a flash sequence (the transport's own tests: [be_reflash.md](be_reflash.md)).
- **A power cut or a crash while `committed`.** The restart in the middle here is the wake from a sleep entered in `failed`. The record that makes `recovery` is the same one (written at the commit), but the cut itself is not provoked.
- **An NVS that cannot write or erase the record** (point 2): `se_lock_record_found()`, `se_lock_refused_commit_keeps_record()` and the release rule are host-tested; the reply `{"ok", "record_kept", "note"}` is exercised by the page's probe over the mock, not on a unit.
- **The 180 s end of the sleep's wait.** Leg `F` stops the run after 6 s; a flash that runs longer than 180 s under a sleep entry is slept on (the same bound as a firmware update). Whether that bound is right for an ECU flash is an open question, not a tested behaviour.
- **Behind the commit a wait is not cut**: Stop is a request the script reads there, by design, and a script that does not read it runs to its end. Leg `A` reads it every loop.
- **The OBD chip on another bit rate than the flash.** The chip's CAN node stays on the bus (silent to requests); a flash at a bit rate other than the chip's protocol was not tried.

## Traps

- `A7`, `B1`, `C3`, `C7` use the console's `can send`: `can_manager` must be enabled, otherwise there is no `tx_gated` to count and they fail at once.
- The lock is released in a `finally` of the bench: a run that dies in the middle does not leave the unit locked. If it ever does (the bench killed from outside): `POST /api/scripts/release {"ack": true}`, or `script release yes` on the console.
- The ring log is read after the wake for `B6`: it survives the sleep. A unit that came back through a power cycle instead has an empty ring and `B6` fails with `no entry in the ring`.

## Records

**2026-11-30 13:39, bench unit 14c19f457fd9, the pull request exactly as submitted** (components `1754b05` with the firmware's own pull request 1103 at `5e41e9c`, built in a scratch tree: `v6.0.0p-beta.16-4-g355b834`, image sha256 `7416d988...c9dc5cc3`), the bench by hand through a tunnel: **`FLASH LOCK FAIL`, 37 checks, 9 failed, 1 skipped (`A8`: no reader in that build), 78 s.** Legs `A` to `E` only (leg `F` was added after this run).

| Check | Result |
|---|---|
| `A3` the 423 says what to do | FAIL: `{"error":"locked: an ECU is being flashed"}` |
| `A9` the chip's own words pass | FAIL: `ATI`, `VTVERS`, `ATRV` all `ESP_ERR_INVALID_STATE` |
| `B3` a settings PUT in `failed` | FAIL: 423 |
| `B4` the console's `script status` | FAIL: no such word (`usage: script run <name> \| test \| stop`) |
| `B5` the chip reads under the kept lock | FAIL: `ESP_ERR_INVALID_STATE` |
| `B6` the sleep word under the lock | FAIL: `W obd_chip: chip did not take STSLEEP0 (ESP_ERR_INVALID_STATE ''): the pin alone` |
| `C2` a settings PUT in `recovery` | FAIL: 423 |
| `D1` Stop inside a 20 s wait | FAIL: Stop 2.0 s into the run, the run ended 18.0 s behind it |
| `D2` and is not reported ok | FAIL: `{'run': 1, 'ok': True, 'error': ''}` |
| everything else | PASS: the committed state, the transmit gate, the 423 on changes, the abort request, `recovery` after the restart with the label, the release with its acknowledgement, the recovery run, settings as found, three planned restarts, no E line |

**2026-11-30 13:41, the same unit, our first build on top** (`take2`, sha256 `98997ec3...5f05f670`): 38 checks, **1 failed: `D2`**. The run ended 0.1 s behind the Stop (`D1` passed) and was still reported ok. The sliced wait ended on the Stop and handed the script a `nil`, as a timeout does; `killed` was only raised at the next I/O call, and this script ends there. Fixed the same hour: `flash_recv`, `flash_send` and `flash_can_recv` check for the Stop right behind a wait that brought nothing.

**2026-11-30 14:17, the same unit, the final build on top** (`v6.0.0p-beta.16-2-gb9418e5-dirty`, image sha256 `98901b24...938e9475`; the pull request's four commits and our changes in the working trees, nothing committed), `.\test.ps1 flashlock -DeviceId 14c19f457fd9`, report `test-reports/2026-11-30_1417_flashlock.md`: **`FLASH LOCK PASS`, 45 checks, 0 failed, 0 skipped, 89 s, four planned restarts, no new E line.**

| Check | Result |
|---|---|
| `A2`, `A3` | 423 `{"error":"locked: a script is writing an ECU. Wait for it to end, or ask it to stop (POST /api/scripts/stop)"}` |
| `A7` | `tx_gated` 0 to 1 for the console's frame; the runner's own frames went out (`tx` 0 to 8) |
| `A8` | `bus_lock` `{held: true, refused: 1}` after an app's `0100` on `/ws/obd` (0 before) |
| `A9` | `ATI` `ELM327 v2.3`, `VTVERS` `MIC3624 V2.3.24`, `ATRV` `13.5V`, all without an error |
| `B3`, `C2` | the settings PUT: 200 in `failed` and in `recovery` |
| `B4` | `ECU flash lock: failed ("bench lock")` and the sentence under it |
| `B6` | `I obd_chip: chip asleep by command (STSLEEP0 answered OK)`, then the wake: `chip woke: READY steady 799 ms behind the sleep pin` |
| `C1` | `recovery`, the label `bench lock` read back, `ecu_state` `unknown` |
| `D1`, `D2` | Stop 2.0 s into the run, the run ended 0.1 s behind it: `killed: script stopped by request` |
| `F2` | `W sleep_manager: ECU flash in progress: sleep waits for it (up to 180 s)` |
| `F3`, `F4`, `F5` | 6 s on: `committed`, running; the unit away 4.3 s behind the Stop; back in `recovery` |
| `R1` to `R4` | settings as found, boot count 10 to 14 with 0 unexpected, 0 E lines, `idle` |

Half an hour earlier, 13:45, on the build before leg `F` and before two small edits (`take3`, sha256 `511a0474...135a4400`): `FLASH LOCK PASS`, 38 checks (`test-reports/2026-11-30_1345_flashlock.md`). The two edits between the builds: the console says `send refused: the bus is locked` for a frame the gate refused (it said `bus down or TX queue full`), and the brief status gives no label while the lock is `idle`.

**The stages beside it, same day, same unit** (on `take3` unless said): `SCRIPT FILE PASS` ([script_file_bench.md](script_file_bench.md)); `APP CHIP PASS`, 49 checks with `-SkipCap` ([appchip.md](appchip.md)); `SLEEP BENCH PASS`, 65 checks, 1114 s, no console E line ([sleep.md](sleep.md)); `OBD SLEEP WORD PASS`, 37 checks, on the final build with AutoPID off for the run ([sleepword.md](sleepword.md): with AutoPID on, as found, one check of that stage goes red, as it did on 6.0.0-beta.11).
