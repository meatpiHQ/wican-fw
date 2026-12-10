# The system clock across the first nap of a boot

Command: `.\test.ps1 sleepclock` (PC; it opens the tunnel and runs `python tools\testbench\system\sleep_clock_bench.py [--dut localhost:18081] [--cool 60] [--min-uptime 600] [--sleep 30]`)

Needs: DUT on the bench AP through rpi001, the supply above the wake voltage (the sleeps are by request with a wake time, and the unit must come back at that time). Prints `SLEEP CLOCK PASS`. Two planned restarts (two wakes): a first sleep so that the boot under test starts as a wake does, then 10 minutes awake, then the sleep that is measured. About 13 min. No setting changes, no supply moves, no car.

The index row and the other stages: [../TESTING.md](../TESTING.md). The change: GitHub issue #1127; the `sleep_manager` README, "Entry sequence" (`clock_settle()`, `sleep_manager_nap.c`). No host half: the fix is two calls into ESP-IDF with no logic of its own.

## What it covers

The report (2026-12-08, a WiCAN PRO on 6.0.0-beta.17): the unit had been awake for 2.2 days, went to sleep, and the rows its rules logged from inside the sleep were stamped two hours early. No clock step was recorded anywhere.

The cause is in how this build keeps time. The wall clock is a boot time + an offset + the high-resolution timer, and the offset is read from the RTC slow counter: once at boot, then at the end of every light sleep. That counter runs on the chip's internal RC oscillator. While the unit is awake nobody reads it, so the first nap of a boot turned the ticks of the whole uptime into time with the period measured at boot, and the wall clock jumped by the oscillator's error over that uptime. Nobody had set the clock, so no step was counted. The boot after the wake then put the clock back from the RTC chip.

Since the change the sleep entry settles the clock as its last step (`esp_sync_timekeeping_timers()`, then the offset read again), so every nap, the first included, finds a counter that was read moments ago.

How it is measured, with no setting changed and nothing but the HTTP API:

- **Before the sleep**: the wall clock (`GET /api/rtc`, whole seconds) and the uptime (`GET /api/status`, whole seconds) are each read in a loop until they move to their next second, so each is known to about 0.1 s. Wall clock minus uptime is the second the unit booted at, as its clock says it now. It is read twice; the two readings must agree within 0.25 s.
- **Inside the sleep**: the wake's restart record (`GET /api/restart/history` after the wake) holds `request_time` (the wall clock, whole seconds) at `request_uptime_ms`, stamped by the sleep task when it leaves the nap loop. Wall clock minus uptime again.
- The difference of the two is how far the clock moved at the first nap. The record's second is cut, so a clock that did not move reads between -1.1 s and +0.1 s; the window is -1.3 s to +0.3 s.
- **After the wake** the boot restores the clock from the RTC chip and records the step it made. The chip holds whole seconds and was written with whole seconds, so it is behind the clock by a part of a second, and the restore reads whole seconds again: a clock that was right is stepped back by that lag plus up to a second (a plain restart on this unit: -0.7 s). A clock the first nap had moved back by the oscillator's error is stepped forward instead. The bench measures the chip's lag before the sleep and judges the step against it. This is the second witness, not the first: it also holds the naps' own drift over the sleep.

| Leg | What is done | What must hold |
|---|---|---|
| C0 | as found; a first sleep, `POST /api/sleep/now {"wake_after_s":60}`; then the bench waits until the unit has been awake for `--min-uptime` seconds (600) | back from the first sleep as `timer_wake` |
| C1 | the clock against the uptime, twice; `POST /api/sleep/now {"wake_after_s":30}`; the wake's record | the two readings agree; back as `timer_wake`; the clock inside the sleep moved by -1.3 s to +0.3 s |
| C2 | before the sleep: how far the RTC chip is behind the system clock (`rtc` against `time` of `GET /api/rtc`, each at its second's edge); after the wake: the step the boot's restore from the RTC chip recorded (`clock.last_step` while it is the restore's, its log line `system time restored from RTC: ... (the clock moved N ms)` once a sync has taken that place) | the step is the chip's own lag and up to a second more, back: between -(lag + 1.5 s) and -(lag - 0.5 s). The oscillator's error would show as a step forward |
| C3 | the closing checks | no reset of its own, no E line of `sleep_manager` or `rtc_manager`, the heap floor |

Why a first sleep and 10 minutes: the oscillator's period is measured once, at the boot, so the error is how far the oscillator has moved since, times the uptime. Its frequency follows the chip's temperature. A unit that wakes from a sleep or is powered on starts cool and warms up: 0.6 % and 1.1 % of the uptime on this unit. A unit that restarts warm has next to nothing to drift (Records: 0.2 % at the most on a build without the fix, which the stage in its first form passed). A unit in a car always starts as a wake does, so the stage makes the boot under test a wake. 600 s at 0.6 % are 3.6 s, well outside the window; a unit that just started would pass on a firmware with the fault.

## Records

**2026-12-10 01:22 to 12:28, bench DUT 14c19f457fd9 on the ECU sim v2 supply (v1.00-30), 13.50 V, every setting as found.**

- **Red by hand on the firmware before the change** (`v6.0.0p-beta.17-38-gafbda71-dirty`, the build the unit ran), the clock against the uptime read as the stage reads them: the clock moved -5.3 s at the first nap after 492 s awake behind a power-on (1.07 %), and -7.2 s after 1201 s awake behind a wake (0.60 %). No step was counted in either.
- **The stage in its first form passed on a build without the fix**, 03:00 (`test-reports/2026-12-10_0300_sleepclock.md`). The build: the final sources without `clock_settle()` (elf `97577c38c8a53b74`), by upload, so the boot under test was a warm restart. After 603 s awake the clock moved -1.07 s (-0.18 %), inside the window, and the restore's step was -519 ms with the chip 0.72 s behind. A stage that passes with the fault in the firmware proves nothing: the first sleep (C0) was added.
- **Red with the first sleep, on the same build without the fix**, 03:12: `SLEEP CLOCK FAIL` in C1 and C2 (`test-reports/2026-12-10_0312_sleepclock.md`). After 603 s awake behind a wake the clock moved -5.08 s at the first nap (-0.84 %), and the boot after the wake stepped it +2926 ms forward, against a window of -2688 to -688 ms (the chip 1.19 s behind before the sleep).
- **Green on the first build with the fix** (elf `47aeaa690990b59b`, `dev-v6` @ `1d100b0` + the change, by upload), 03:28: `SLEEP CLOCK PASS`, 8 checks, 0 failed, 718 s (`test-reports/2026-12-10_0328_sleepclock.md`). After 605 s awake behind a wake the clock inside the sleep read -0.82 s against the one before it (the record's cut second: a clock that did not move reads -1.1 to +0.1 s), and the restore's step was -727 ms with the chip 0.56 s behind (window -2062 to -62 ms), which is what a plain restart shows.
- **Green again on the two later builds of the day** (the changes for issues #1126 and #1128 went on; the clock settle is the same code in all three): 06:46 on elf `5951c405b0b64e0d`, 727 s, the clock inside the sleep -0.71 s after 604 s awake, the restore's step -1879 ms with the chip 1.07 s behind (`test-reports/2026-12-10_0646_sleepclock.md`); 08:52 on elf `5216938190bf8e13`, 727 s, -0.44 s after 604 s awake (-0.07 %), the step -1420 ms with the chip 1.09 s behind, window -2594 to -594 ms (`test-reports/2026-12-10_0852_sleepclock.md`).
- **Green again on the day's last build** (elf `a2935429277cfbdf`: the 08:52 build plus the rule of issue #1126 for AutoPID's first contact, the clock settle is the same code), 12:15: `SLEEP CLOCK PASS`, 718 s (`test-reports/2026-12-10_1215_sleepclock.md`). After 603 s awake behind a wake the clock inside the sleep read -0.84 s against the one before it (-0.14 %, window -1.3 to +0.3 s), and the restore's step was -960 ms with the chip 0.24 s behind (window -1742 to +258 ms). The supply stood at 13.80 V at that hour (the simulator's own default since the `j1939` stage of 09:55 restarted it) and was set back to the bench's 13.50 V afterwards.
- Every run of the final form: two planned restarts, both `timer_wake`, `unexpected_resets` 0, no E line of `sleep_manager` or `rtc_manager`, the heap floor 48.4 to 48.8 KB.
- **Green on the build with the battery alerts and the rules while asleep** (elf `a0809c2be73b307d`, uncommitted: the nap now holds off a battery reading for its entry and its exit, and every wake's restart waits 20 ms for the log; the clock settle is the same code), 19:45: `SLEEP CLOCK PASS`, 725 s (`test-reports/2026-12-10_1945_sleepclock.md`). After 603 s awake behind a wake the clock inside the sleep read -0.55 s against the one before it (-0.091 %, window -1.3 to +0.3 s), and the restore's step was -621 ms with the chip 0.28 s behind. Two planned restarts, both `timer_wake`, no reset of its own, no E line, heap floor 48.0 KB.

## Traps

- **A warm restart shows nothing, and neither does a short uptime.** See above. Do not drop the first sleep (`--cool 0`) or lower `--min-uptime` to save time: the stage would pass on a firmware with the fault. A longer first sleep and a higher uptime make the red record redder.
- **The oscillator's error is not a constant.** It depends on the temperature against the temperature at boot: 1.07 % behind a power-on and 0.60 % behind a wake on the same unit within the hour. The bench prints the percentage it found.
- **The unit sleeps for real.** For 30 s plus the entry it is off the network; another session's request in that time fails. The stage holds the bench lock.
- **Above the wake voltage only.** Under it the unit would wake by voltage or stay asleep; the preflight's supply reading tells.
