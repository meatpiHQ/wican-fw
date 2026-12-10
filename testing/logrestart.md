# The last log lines before a planned restart

Command: `.\test.ps1 logrestart` (PC; it opens the tunnel and runs `python tools\testbench\system\log_restart_bench.py [--dut localhost:18081] [--restarts 2] [--wakes 3] [--sleep 30]`)

Needs: DUT on the bench AP through rpi001, the supply above the wake voltage (the sleeps are by request with a wake time, and the unit must come back at that time). Prints `LOG RESTART PASS`. Five planned restarts (three of them wakes), no setting changed, no supply moved, about 4 minutes. `-DriveArgs '--wakes 5'` passes the bench's own arguments.

The index row and the other stages: [../TESTING.md](../TESTING.md). The change: the `log_manager` README, "The log before a restart" (`log_manager_flush()`), and the `restart_tracker` README, "Dependencies" (`restart_tracker_restart()`). The host half: `.\test.ps1 host log_manager` (the flush's question, 5 tests). On target: `.\test.ps1 target log_manager` (the marker `FLUSH ok=1 all=1 ring=1 waited=1 idle=1`).

## What it covers

Found on 2026-12-10 while the battery alerts were tested: a wake's restart came, and the lines the firmware had logged right before it were on no sink.

The log manager's hook only queues a line. A task of low priority (3) writes the queue to the sinks: the console, the log ring that survives a restart (`GET /api/logs/ring`, the Logs page), the others. `restart_tracker_restart()` logged `restarting: <reason>/<source>` and called `esp_restart()` at once, so that line, and whatever was queued in front of it, left with the queue. The ring is what a user sends on after "it restarted by itself", and its last lines are the ones that say why.

How long `esp_restart()` takes decides what was lost. With WiFi up, its shutdown handler stops WiFi, which takes tens of milliseconds, and the log task writes the queue meanwhile: a restart from the web UI kept its line. A wake from a sleep is a restart with WiFi down already and nothing else running: it is through in no time, and the line was missing at every wake.

Since the change `restart_tracker_restart()` calls `log_manager_flush(RESTART_TRACKER_LOG_FLUSH_MS)` behind its line: it returns when every line logged before the call is written, after 250 ms at the most. Every planned restart goes through that function. What the shutdown handlers of `esp_restart()` log after it (WiFi going down) is not waited for.

How it is read, with no setting changed and nothing but the HTTP API: the ring holds 16 KiB and the boot that follows writes into it too, so the bench reads it as soon as the unit answers again and looks at the last 30 lines in front of the last boot mark (`---- boot ----`), which are the end of the boot before.

| Leg | What is done | What must hold |
|---|---|---|
| R0 | as found | - |
| R1 | `--restarts` (2) restarts by request, `POST /api/restart` | the end of the boot before holds `restarting: user_request/web_ui`. This leg passed before the change too (5 of 5 on the old build, the record below); it is here so that it stays so |
| R2 | `--wakes` (3) sleeps by request with a wake time, `POST /api/sleep/now {"wake_after_s":30}` | the end of the boot before holds the sleep manager's `waking by reboot (...)` and, behind it, `restarting: timer_wake/sleep_mode`. Red before the change at every wake |
| R3 | the closing checks | no reset of its own, no E line of `log_manager`, `restart_tracker` or `sleep_manager`, the heap floor |
| R9 | only when the ring holds no boot mark with lines in front of it (read too late, or the unit was powered on in between) | a failure of its own: such a ring proves nothing either way |

Not covered here: a restart with a sink that hangs (the flush gives up after 250 ms; the function's return values are the host and target tests' matter), and a crash, which waits for nothing.

## Traps

- **A line behind `restarting:` is no failure.** The shutdown handlers of `esp_restart()` log after it (`wifi:flush txq`, `wifi_manager: AP stopped`), so the tracker's line is not the last one of a restart from the web UI. The check looks for it among the last 30 lines and prints how many came behind it (6 on the bench).
- **The first form of the check was wrong in exactly that way**: it asked for `restarting:` as the last line, and R1 went red on a build that had the line (2026-12-10 21:01, the run before the change). Its R2 result stands: there the line was not in the ring at all.
- **The sleep manager had a wait of its own for one afternoon** (`SM_LOG_MOMENT_MS`, 20 ms in front of a wake's restart, 2026-12-10): it saved the line in front of the restart and not the tracker's own. It is gone since the tracker waits for the log.
- **The uptime of `/api/status` gets a day count after 24 hours** (`1d 02:03:04`). The bench reads it through `pcbench.uptime_s()`, which takes both forms and stops with a sentence on anything else.
- **A ring read late proves nothing.** The boot that follows writes into the same 16 KiB, and a busy start pushes the end of the boot before out of it. The bench reads the ring as soon as the unit answers, tries five times, and fails with R9 when it finds no boot mark with lines in front of it.

## Records

**2026-12-10: the gap, the change and the regression** (the bench unit, supply 13.50 V; an image is told by its elf id in `GET /api/restart/history`).

- **Before the change, elf `a0809c2be73b307d`** (the tree of that evening's commits, the sleep manager's own 20 ms wait still in it). 21:01, with the check's first form: both wakes without `restarting: timer_wake/sleep_mode` in the ring. 23:32, the same image again, by hand with the bench as it is now (`--restarts 5 --wakes 2`): `LOG RESTART FAIL`. R1 5 of 5 with `restarting: user_request/web_ui` in the ring (5 or 6 lines behind it). R2 0 of 2: the ring of the boot before ends with `I (51994) sleep_manager: waking by reboot (the wake time of the request)`, and the tracker's line is not among its last 30. Log: `test-reports/logs/2026-12-10_2327_logrestart_old_build_by_hand/` (local only).
- **The first build with the change, elf `a595249c41920ea3`**, 21:17: `LOG RESTART PASS`, R1 2 of 2, R2 3 of 3 (`I (51918) sleep_manager: waking by reboot (the wake time of the request)`, then `I (51920) restart_tracker: restarting: timer_wake/sleep_mode`). `logburst` 21:21 and `stackaudit` 21:25 PASS.
- **The final build, elf `b7bea5d3004600b7`** (the review's changes in `log_manager.c`: what the flush answers after a stop), 21:43: `LOG RESTART PASS` in 210 s, R1 2 of 2 (6 lines behind the tracker's line), R2 3 of 3 (no line behind it), no reset of its own, heap floor 41,452 B. Report `test-reports/2026-12-10_2140_logrestart.md`.
- **The regression on the final build**, 21:41 to 23:15, each through `test.ps1`: `logburst` 21:47, `stackaudit` 21:48, `sleepclock` 22:08, `logsleep` 22:20, `sleep` 22:39 and `sleepalert` 23:15 (its C10, the log says what happened: every line) PASS. `crashnote` 21:56 FAIL in six checks of a start's flash writes, which was the stage and not the change (developer mode on the bench unit; [crashnote.md](crashnote.md), the record of that day), and PASS at 23:20 once the stage ran its legs with developer mode off.
- **Host and target.** `.\test.ps1 host log_manager` 18 tests (23:28, the final sources), `restart_tracker` 49 and `sleep_manager` 65 (21:13, their sources unchanged since). On target: [target.md](target.md), the record of the same day.
- **The last run, 23:38 to 23:41**, after the serial flash that put the final build back behind the on-target runs (the same elf id, `SNAPSHOT SAME` against the settings saved before): `LOG RESTART PASS` in 208 s, R1 2 of 2, R2 3 of 3, heap floor 41,452 B. Report `test-reports/2026-12-10_2338_logrestart.md`.
