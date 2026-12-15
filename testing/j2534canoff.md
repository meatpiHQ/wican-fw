# A J2534 tool with the CAN interface switched off

Command: `.\test.ps1 j2534canoff` = `python tools\testbench\usb\j2534_can_off_bench.py --dut localhost:18081 --j2534 localhost:18534 --pcan <the PCAN channel on the DUT's bus>` (PC; two ssh forwards through rpi001: 18081 to the DUT's port 80, 18534 to its J2534 port 6809)

Needs: a firmware from 2026-12-15 on (`can_manager_tester_up()`) + PCAN on the DUT's bus (`WICAN_PCAN_DUT`) + the simulator answering 7DF and 7E0 at 500 kbit/s + rpi001 + for leg D the installed Windows driver and the 32-bit Python with udsoncan (skipped with a note when there is none).

The index row and the other stages: [../TESTING.md](../TESTING.md). The bit rate rule with the CAN interface on: [j2534auto.md](j2534auto.md).

## What it covers

A user's report of 2026-12-15 (Discord): J2534 needs the CAN interface switched on, else PassThruConnect returns 0x07 and Toyota's GTS+ crashes. The interface is off from the factory. The firmware now brings its CAN node up when a tool connects, at the tool's bit rate, and takes it down when the tool's last CAN channel closes; every other feature still finds the interface off (can_manager README, "A tester while the interface is off").

| Leg | What is checked |
|---|---|
| C | configures, one restart: the J2534 server on with `allow_lan`, the CAN interface off, Automate's groups paused so the bus stays quiet |
| Q | a quiet bus: HELLO and OPEN alone bring nothing up; CONNECT(CAN, 500000) is taken (0x07 before the fix: the reproduction); `/api/can` reads `enabled` false, `running`, `tester_only`, 500 kbit/s; a WRITE reaches the bus and is answered; a second channel (ISO15765) works beside it, one of the two closed leaves the node up, the last DISCONNECT takes it down; System logs has one line at each end |
| P | ISO15765 and TP2_0_PS as the only channel, up and down the same way; a protocol that is not served brings nothing up |
| W | 40 frames and the DISCONNECT in one go: all 40 reach the bus, in order, before the node goes |
| L | a live bus at 500 kbit/s: CONNECT at 250000 is ERR_INVALID_BAUDRATE and leaves no node behind, the CONNECT at 500000 behind it is taken and the frames arrive; nothing unreadable was counted, no bus-off |
| O | for the rest of the unit the interface stays off: the node's subscribers are the tool's alone, UDS stays on the OBD chip, `can.send` to `can` is refused as off |
| G | the tool goes without a DISCONNECT: CLOSE, and a connection that just ends |
| A | Automate in between, with two rows of the bench's own: it polls, rests while the tool is connected, and polls again after it; the table is put back |
| D | the report's own path: `PassThruConnect` of the installed driver, by udsoncan (10 03, the VIN, TesterPresent) |
| R | 40 sessions in a row while files are written to the flash: every one taken, internal RAM as before, at least 800 bytes of the session task's stack never used |
| S | `silent` (listen only) set, one restart: the channel opens, the WRITE is refused, nothing reaches the bus |
| X | the settings as found, one restart; only the planned restarts, no new E line, no new fault |

`--only-repro` runs C, the first checks of Q, the three CONNECTs and X: what a firmware without the fix answers.

## What it does not cover

- GTS+ or Techstream themselves, and a car. The driver is the installed one, the tool is udsoncan.
- The USB and Bluetooth transports: the runs went over WiFi. The channel code behind them is the same.
- The unit going to sleep with a tool connected. `can_manager_stop()` takes the tester's node down like the setting's own; no leg asserts it.
- A bus with traffic at a bit rate the tool does not name and the node cannot read.

## Records

**2026-12-15 23:13, the firmware before the fix (`v6.0.0p-beta.18-3-ge797b4e-dirty`), the reproduction: `J2534 CAN OFF FAIL`, as it must** (report `test-reports/2026-12-15_2313_j2534canoff.md`). CONNECT for CAN, ISO15765 and TP2_0_PS each 0x07 after 34 to 42 ms. The log blamed something else: `no CAN subscription for the channel (no queue or no free subscriber slot)`.

**2026-12-15 23:21, the first build with the fix: FAIL in leg R, the unit crashed** (report `test-reports/2026-12-15_2321_j2534canoff.md`). Every leg before R green. Not the new code's own fault but one it met: the CAN node's receive task ended by deleting itself and the next start used its static control block again after 20 ms, while the kernel still had it on its list of ended tasks (a flash write keeps the idle tasks from clearing that list). By hand, sessions in a row with files being written: crash at the 2nd of 300 before the change in `can_core.c`, 300 of 300 after it, with 219 files written.

**2026-12-15 23:35, the final sources (image `18ab3c2ff2938ab0`): `J2534 CAN OFF PASS`, 51 checks, 130 s** (report `test-reports/2026-12-15_2335_j2534canoff.md`). CONNECT took 440 to 475 ms on the quiet bus, 42 ms on the live one, 558 ms at most in leg R with 28 files written; internal RAM 80023 bytes before and after the 40 sessions; `j2534` kept 1340 bytes of its stack unused, `j2534_rx` 2740.

**2026-12-15 23:39, a check of the check: the same sources with the wait for the last frames set to 0: FAIL, W1 alone** (31 of 40 frames on the bus).

**2026-12-15 23:44 to 2026-12-16 00:50, the neighbours on the same image.** Green: `j2534std` 29 checks, `j2534tp20` 79, `j2534ext` 44, `j2534fc` 49, `j2534session` 44 (twice, after one red run: its page), `j2534auto` 26 (after a fix of the bench: its page), `canbusoff`, `udsconsole`, `slcan` 67, `cansend` 131, `canselftest` 62, `autobaud`, `flashlock -SkipSleep` 36, and `script_can_bench.py`. `cansend`, `canselftest` and `autobaud` were red before that for one reason: see the last trap.

## Traps

- With any row of Automate switched on, the quiet bus of leg Q is not quiet: leg C pauses the groups. Leg A brings its own two rows because the unit's table may have every row switched off (the first run counted no polls for that reason).
- `unexpected_resets` on the unit keeps counting a crash of leg R until its next power-on: X2 compares with the value at the start of the run.
- Leg R needs the files being written: without them the old receive task's fault did not show within the 40 sessions.
- A stage that needs Automate's polls (`cansend`, `canselftest`, `autobaud`) reads "0 answered, 0 failed" when the unit's current car is not the simulator's and that car's rows are switched off. On 2026-12-15 an earlier bench had left a Sprinter as the current car. A supply cut brings the simulator's car back: the unit identifies it again and loads its rows.
