# The IMU shaker checked on its own

Command: `python tools/testbench/imu/imu_shaker_check.py [--port COMx] [--serial MAC] [--skip-restart]`

Needs: the shaker on a USB port of the PC with its motor wired. No WiCAN, no
Pi, no bench lock: it can run while the bench is held by another run.
Expected: `IMU SHAKER CHECK PASS`, 39 checks, about 40 s; the motor runs for
about 8 s in all.

The index row and the other stages: [../TESTING.md](../TESTING.md). The
bench that uses the shaker on a unit: [imushake.md](imushake.md).

## The instrument

A Seeed XIAO ESP32-S3 that drives an LRA motor through a DFRobot DRI0056
(TM6605) haptic driver. The motor is fixed to the WiCAN's case; a bench tells
the shaker what to play over a command line on its USB port, and the shaker
keeps a record of every vibration with its own clock. Firmware, wiring, the
command reference and the scenarios:
`components/imu_manager/shaker/README.md` in the MeatPi components repo
(build and flash: `.\build.ps1 -Flash COMx` there).

On the PC:

| File | |
|---|---|
| `tools/testbench/lib/imu_shaker.py` | the client: finds the port, one command and its reply, the clock map, the record. Also a command line: `python tools/testbench/lib/imu_shaker.py find`, `... id`, `... knock 3 700` |
| `tools/testbench/instruments/imu_shaker/` | the BenchBoard chip (`id` and `status`, nothing vibrates) |
| `tools/testbench/detect_ports.py` | the role `imu_shaker` |
| `tools/testbench/imu/imu_shaker_check.py` | this check |

**How the port is found.** The shaker's console is the ESP32-S3's own USB
Serial/JTAG port: USB ids 303A:1001, the serial number is the board's MAC.
ECU sim v2's debug port has the same ids, and an open of that one with the
control lines driven resets the simulator, which powers the unit. So nothing
is ever opened to find out what it is: the shaker is the 303A:1001 port with
the USB serial number of the board on this bench (`DEFAULT_SERIAL` in
`lib/imu_shaker.py`). Another board: set `WICAN_SHAKER_SERIAL`, or name the
port in `WICAN_SHAKER_PORT`. Since the shaker has its own role, it no longer
counts as a second candidate for `ecu_sim_console`.

## What it covers

- **identity**: `id` names the firmware and the motor driver, the MAC it
  reports is the port's USB serial number, `scan` finds the driver alone on
  its I2C bus.
- **lists**: the 44 effects of the TM6605 (each number once, a length and a
  name), the eight scenarios, `help` names every command.
- **refusals**: eleven wrong lines (an unknown word, an effect the chip does
  not have, a missing argument, a buzz of 5 ms, a gap of 5 ms, a word where a
  number belongs, an unknown scenario, a count out of range, a wait of 1 ms,
  a line that is too long, `prog run` on an empty list), each answered with
  its error word; nothing played, the record untouched.
- **clock**: a `time` round trip under 20 ms, and the map of the shaker's
  clock on the PC's moves less than 3 ms in 10 s.
- **schedule**: five knocks 300 ms apart, a 300 ms buzz, three 200 ms buzzes
  150 ms apart, a stored list of three steps played three times (with the
  20 ms the firmware keeps between a buzz and the click behind it), `burst 5`
  and `levels`: every vibration is in the record, in order, within 2 ms of
  its planned start, a buzz within 2 ms of its length, the reply's total
  right.
- **busy, stop**: while a 3 s buzz runs, `status` says playing and counts
  down, a second play, `sleep` and `prog run` answer `busy`; `stop` ends it at
  once and the record has the length that was played.
- **armed**: `after 1500 knock` answers at once with the run armed, the knock
  comes 1.5 s later; a `stop` before the start plays nothing.
- **chip sleep**: `sleep`, then a knock wakes the driver by itself; `wake`.
- **record**: segments numbered without a gap, `log <first>` reads on, and
  300 reads of the full record in a row all come whole (the fault of
  2026-12-15, below).
- **restart**: `reboot`: the client notices a restarted shaker
  (`ShakerError("reset")`), which is back within 4 s with its record and run
  numbers begun again.
- no I2C write failed, no reply line was dropped, the shaker's own log has
  no E and no W line (its restart included), the stored list and the echo
  setting are back as found.

**What it does not show: that the motor moved.** The TM6605 cannot be read,
so the record is what the shaker sent, stamped with its own clock. That the
mass moves was seen once by eye (2026-12-15, Ali: the motor vibrates in step
with the LED, 1 s on and 1 s off); how hard, and what reaches the sensor, is
the coupling leg of [imushake.md](imushake.md) (first measured on
2026-12-15: about 1.4 g on one axis for a buzz, with a mount that rattled).

## Records

- **2026-12-15, shortly before 09:12, with the motor on the box the unit is
  plugged into (the same board and build, COM22, up for 7 h): IMU SHAKER
  CHECK PASS, 39 checks.** Round trip of `time` 0.22 ms, the clock map moved
  0.04 ms in 10 s; knocks `[1, 366, 731, 1096, 1461]` ms, the stored list
  `[2, 266, 436, 701, 871, 1136]`, `levels` `[1, 1521, 3151, 4716, 6281]`;
  a 3 s buzz stopped after 403 ms; the armed knock 1501 ms after its
  command; 300 reads of a record of 128 segments, every one whole; back
  3.2 s after `reboot`; no I2C write failed, no reply line dropped, no E and
  no W line.

- **2026-12-15 01:48, firmware `imu_shaker` 1.0.0 (ESP-IDF 6.1, image
  211,616 bytes) on the XIAO `44:B1:76:AD:34:74`, COM22: IMU SHAKER CHECK
  PASS, 39 checks, 37 s.** Round trip of `time` 0.26 ms, the clock map moved
  0.28 ms in 10 s. Starts against the plan: knocks `[1, 366, 731, 1096,
  1461]` ms for `[0, 365, 730, 1095, 1460]`, the stored list `[1, 266, 436,
  701, 871, 1136]` for `[0, 265, 435, 700, 870, 1135]`, `levels` `[1, 1521,
  3151, 4716, 6281]`; buzz lengths 299, 200, 200, 200 ms; a 3 s buzz stopped
  after 404 ms; the armed knock 1501 ms after its command; back 3.2 s
  after `reboot`; no E and no W line in the shaker's log. The same verdict
  on the three runs before it that night (01:11 on the first build, 36
  checks; 01:28 and 01:42 on the final build, 38 checks, before the log
  check was added).
- **2026-12-15, the fault this check now guards: a reply cut in its
  middle.** The first build wrote its replies through stdio. With the USB
  Serial/JTAG driver installed, ESP-IDF's stdout sends character by character
  and drops what the PC did not take within 50 ms
  (`usb_serial_jtag_vfs.c`, `TX_FLUSH_TIMEOUT_US`). Seen three times: two
  `log` reads in a dry run of the bench got no answer in 10 s, and in a
  direct test 1 of 20 reads of a full record (9197 bytes, 129 lines) came
  back with 8051 bytes and 114 lines and still ended in `OK`. The firmware
  now hands each line to the driver in one piece and waits up to 2 s for
  room; `status` counts dropped lines (`out_dropped`); the client refuses a
  record with a gap in its numbering. On the fixed build: 50 reads with the
  PC pausing up to 1.5 s before it reads and 1390 reads back to back
  (20 s, about 12 MB), every one whole, `out_dropped` 0; a full read takes
  14 ms where it took 131 ms. The path that counts a dropped line was not
  made to happen on the board: the PC's own driver takes the bytes even
  when the program does not read.
- **2026-12-15, the port detector with the shaker on the PC**
  (`python tools/testbench/detect_ports.py --no-write`): `imu_shaker COM22`,
  and `ecu_sim_console COM125` alone again. With a serial number that is not
  there (`WICAN_SHAKER_SERIAL=00:11:22:33:44:55`): the role absent, the probe
  `IMU SHAKER absent` with the two 303A:1001 ports it saw, nothing opened.
