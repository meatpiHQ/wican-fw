# The data logger and a sleep

Command: `.\test.ps1 logsleep` (PC; it opens the tunnel and runs `python tools\testbench\system\log_sleep_gap_bench.py [--dut localhost:18081] [--only L2,L3] [--keep <folder>]`)

Needs: DUT on the bench AP through rpi001, an SD card in the slot, the unit on the ECU sim v2 supply (the voltage leg moves it, and both sleep legs read its current); no car, no PCAN. Prints `LOG SLEEP GAP PASS`. About 13 min, five planned restarts (two of them wakes). The settings, this run's files and the supply are as found afterwards.

The index row and the other stages: [../TESTING.md](../TESTING.md). The change: GitHub issue #1128; the `data_logger` README, "Sleep" and "A full queue"; the `sleep_manager` README, "Entry sequence"; `components/HTTP_API.md`, `/api/logger`. The host half: `.\test.ps1 host data_logger` (`test_gap_marker_takes_the_next_records_place_and_carries_the_count`, [host.md](host.md)).

## What it covers

The report (2026-12-08, a WiCAN PRO on 6.0.0-beta.17): rules log the 12 V battery every 5 s, also while the unit sleeps. A sleep of 13 hours came back with its last 2.8 hours, `dropped` 0 on `GET /api/logger`, nothing in the file where 9,000 rows were missing, and in one of two such sleeps without the row a rule writes at `sleep.state` = `sleeping`.

What that was. Nobody had meant the unit to log asleep: the sleep entry stops the writer. But between two naps of a sleep whatever is ready runs for a few milliseconds, a rule that writes a row among it, and such rows queued behind the stopped writer until the boot after the wake wrote them. The queue holds 2048 rows and drops its oldest. Around that:

- The stop of the writer at the sleep entry closed the file without writing what was queued. The newest rows from before the sleep were then the oldest of the queue, the first ones a long sleep dropped.
- A sleep by request, by the critical floor or by the boot-loop guard published `sleep.state` = `sleeping` behind the entry sequence, when the logger was already stopped. (A sleep by the sleep delay published it before.)
- The count of dropped rows lived in the queue's header, and the boot after the wake set it to 0. Nothing in the file said where rows were missing.

Since the change (Ali, 2026-12-10: the unit does not log while it sleeps): the sleep entry closes the logger's intake and then stops the writer, and the stop writes what is queued; `sleeping` is published before the entry sequence in every path; no row is taken while the unit sleeps, so a file holds the rows up to the sleep and then the rows of the boot after the wake. A queue that overflows awake says so: the count of the boot before is on `/api/logger` (`dropped_last_boot`, `can.frames_dropped_last_boot`) and in the log, and the file holds one row `logger.dropped` = the number of rows missing, in front of the first row that was kept.

The rows come from rules: a 1 s timer and 14 rules that each write one row per tick (`gap.r00` to `gap.r13`, the value is the tick's second), and one rule that writes `sleep.<state>` at every `sleep.state` event, the reporter's own. The logger is staged with a flush every 60 s and batches of 1024 rows, so that a row waits in the queue long enough to tell whether the stop wrote it. Each sleep leg begins right behind one of those writes (the bench waits for `queued` to fall): what the stop then has to write is the rows of the sleep entry, a few hundred, whatever the boot or an earlier run left in the queue.

Awake that is 14 rows a second. Asleep the rules get a few milliseconds between two naps of 2 s: before the change that was about 1.6 rows a second into the queue (measured 2026-12-10), which is what the check "no row stamped inside the sleep" turns red on.

How a file is read: its rows in the order they were written (`rowid`). The rows a wake carried over in the queue (`salvaged` on `/api/logger`) are written in one block, in front of the first row of the new boot. A row in front of that block was on the card before the unit went down. Where a sleep begins is read at the supply (the current falls under 15 mA) and put on the unit's clock with the offset between the two clocks read before the sleep; where it ends is the wake's restart record (`request_time`). Both are good to a second, so the stretch that must be empty starts 2 s after the one and ends 1 s before the other.

| Leg | What is done | What must hold |
|---|---|---|
| L0 | as found; the logger, the timer, the rules and a 1 min sleep delay staged; one restart | the logger runs with a file open |
| L1 awake | 10 s of rows | about 14 rows a second, `dropped` 0; `/api/logger` has `dropped_last_boot` and `can.frames_dropped_last_boot` (their values are the boot before's, whoever ran it) |
| L2 a sleep by request | right behind a write of the queue: `POST /api/sleep/now {"wake_after_s":60}` (the time runs from the request, and the entry takes up to 20 s of it); after the wake one flush period, then the file | back as `timer_wake`; the sleep dropped nothing (`dropped_last_boot` is what the boot had counted before it, `dropped` 0), no marker row; ONE row `sleep.sleeping`, in front of the block the wake carried over; no row stamped before it inside that block (the stop wrote the queue); NO row stamped inside the sleep (15 s asleep at least); 14 or more rows of the rules stamped after the wake |
| L3 the queue full awake | the gate closed (`POST /api/logger/gate`) until `dropped` passes 280 (at most 200 s); then a restart; after it the file | the count grew; after the restart `dropped_last_boot` is that count or more; one `W` line `the last boot's queues were full`; ONE row `logger.dropped` whose value is `dropped_last_boot` plus what was dropped since the boot (less what the boot before had dropped before the gate closed: an earlier marker holds those), in front of the first row kept and with its stamp; the value within 44 rows of the hole's length times 14 |
| L4 a sleep by voltage | right behind a write of the queue: the supply to 12.5 V, the 1 min delay (the next write falls a few seconds before its end), asleep for 40 s, the supply to 14.0 V | back as `power_wake`; as L2; and no row `sleep.wake_pending` (that state is reached asleep) |
| L5 restore | the supply, the settings and one restart, this run's files removed | as found; no reset of its own, no E line of `data_logger`, `sleep_manager` or `event_manager`, the stack headroom of `dl_writer`, the heap floor |

## Records

**2026-12-10 02:15 to 12:03, bench DUT 14c19f457fd9, an SD card in the slot, on the ECU sim v2 supply (v1.00-30), 13.50 V as found.**

- **Red on the firmware before the change** (`v6.0.0p-beta.17-38-gafbda71-dirty`, the build the unit ran), 02:15, the stage in its first form (`test-reports/2026-12-10_0215_logsleep.md`; the checks are in `test-reports/logs/2026-12-10_0215_logsleep/log_sleep_gap.log`). `/api/logger` had no `dropped_last_boot`. At the sleep by request none of the 1031 queued rows was on the card when the unit went down, the row of `sleeping` among them. A full queue came back with `salvaged` 2048, `dropped` 0, no line in the log and no row in the file. At the sleep by voltage the `sleeping` row was the first row of the block the wake carried over.
- **Green in that first form** (the rows from before the sleep on the card, `sleeping` said before the stop, the count and the marker over a sleep that outlasts the queue): 02:34 and 02:46 on elf `47aeaa690990b59b`, 06:34 on elf `5951c405b0b64e0d` (`test-reports/2026-12-10_0234_logsleep.md`, `2026-12-10_0246_logsleep.md`, `2026-12-10_0634_logsleep.md`). Those builds still took rows while the unit slept.
- **Red of the stage as it is now, on the last of those builds** (elf `5951c405b0b64e0d`: everything of the change but the closed intake), 07:49: `LOG SLEEP GAP FAIL` (`test-reports/2026-12-10_0749_logsleep.md`). 55 rows were stamped inside 38 s of sleep in L2 (about 1.5 a second, against 14 awake), 65 inside 43 s in L4, and L4 had one row `sleep.wake_pending`. Every other check passed.
- **Green on the build with the closed intake** (elf `5216938190bf8e13`, `dev-v6` @ `1d100b0` + the change, by upload), 08:40: `LOG SLEEP GAP PASS`, 710 s (`test-reports/2026-12-10_0840_logsleep.md`).
  - L1: 140 rows in 10 s, `dropped` 0.
  - L2: back as `timer_wake`, nothing dropped, no marker row. The `sleeping` row is row 910 of the file; the block the wake carried over starts at row 1110 and has 81 rows, none stamped before `sleeping` (see Traps for those 81). 0 rows stamped inside 35 s of sleep, 882 rows of the rules after the wake.
  - L3: 304 rows dropped behind the closed gate after 157 s; after the restart `dropped_last_boot` 332, `salvaged` 2048, the `W` line, one marker row of 332 in a hole of 24.0 s (about 336 rows).
  - L4: back as `power_wake`, nothing carried over the wake, 0 rows stamped inside 42 s of sleep, no row of `wake_pending`, 854 rows after the wake.
  - Five planned restarts, `unexpected_resets` 0, no E line, `dl_writer` stack headroom 5760 bytes, heap floor 44.0 KB, settings and supply as found.
- **Green again on the day's last build** (elf `a2935429277cfbdf`: the 08:40 build plus the rule of issue #1126 for AutoPID's first contact, the logger and the sleep entry are the same code), 12:03: `LOG SLEEP GAP PASS`, 711 s (`test-reports/2026-12-10_1203_logsleep.md`).
  - L1: 140 rows in 10 s, `dropped` 0.
  - L2: back as `timer_wake`, nothing dropped, no marker row. The `sleeping` row is row 896 of the file; the block the wake carried over starts at row 1110 and has 81 rows, none stamped before `sleeping`. 0 rows stamped inside 38 s of sleep, 882 rows of the rules after the wake.
  - L3: 318 rows dropped behind the closed gate after 157 s; after the restart `dropped_last_boot` 346, `salvaged` 2048, the `W` line, one marker row of 346 in a hole of 25.0 s (about 350 rows).
  - L4: back as `power_wake`, nothing carried over the wake, 0 rows stamped inside 42 s of sleep, no row of `wake_pending`, 854 rows after the wake.
  - Five planned restarts, `unexpected_resets` 0, no E line, `dl_writer` stack headroom 5760 bytes, heap floor 43.9 KB, settings as found. The supply stood at 13.80 V at that hour and the stage left it there: the `j1939` stage of 09:55 had restarted the simulator, which comes back with its own default. It was set back to the bench's 13.50 V at the end of the day's work.

## Traps

- **A sleep leg begins right behind a write of the queue.** With a flush every 60 s the queue holds up to 840 rows, more than the stop writes in its 1.5 s (two to three batches of 256 on the bench card). The stop writes the oldest rows first, so with a queue that full the `sleeping` row would stay queued and the leg would fail for the staging's reason. The bench waits for `queued` to fall and asks for the sleep then.
- **Rows can still be carried over a wake: the ones of the sleep entry.** Between `sleeping` and the stop of the logger the entry sequence takes up to 20 s (it waits for AutoPID), and the rules go on logging in it: about 280 rows here. The stop wrote all of them in L4 and left 81 for the boot after the wake in L2. Those rows are stamped before the unit slept and they are written, after the wake. What must be empty is the stretch from 2 s after the supply says asleep to 1 s before the wake's record.
- **Where a sleep begins is read at the supply.** The web API dies with the unit's WiFi several seconds before the first nap. The current falls under 15 mA when the unit naps (about 46 mA awake, 4.5 mA asleep at the pin).
- **L3 does not sleep.** A queue overflows awake when the writer cannot write; the bench closes the logger's gate (`POST /api/logger/gate`) for that and restarts. The marker's value is the count of the boot before plus what was dropped since, less what was dropped before the gate closed (an earlier marker holds those).
- **The unit sleeps for real, twice.** For about 60 s (L2) and for the 1 min delay's end plus 40 s (L4) it is off the network; another session's request in that time fails. The stage holds the bench lock.
- **The stage stages the 1 min sleep delay and moves the supply.** Both are put back in L5, also when a leg throws. A run that was stopped by hand leaves the supply where the leg had it: 13.50 V is the bench's own.
- **16 rules at the most.** 14 write the rows and one is the sleep rule; a unit with rules of its own gets them back in L5.
