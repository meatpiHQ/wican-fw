# The motion sensor: the shared I2C bus with a line held low, and the live data

Command: `.\test.ps1 target imu_manager -Port COMx`.
Expected: the markers of `components/imu_manager/test_apps/README.md` in
order, then `TEST DONE`. The verdict line shows `errors=13 warnings=7`: the
app provokes real faults (the list is in that README).
About 80 s, 132 s with the build and the flash.
Index: [../TESTING.md](../TESTING.md).

## What it guards

The LED controller, the clock and the motion sensor share one I2C bus. Until
2026-12-14 the motion sensor's vendored driver gave its transfers no time
limit (the other two had 100 ms). With SDA or SCL held low the first transfer
of `imu_manager_start()` never returned and the boot stopped there: no LED,
no WiFi, no access point, no page, at any supply voltage, until the line was
free at a start. A field report of that day ("did not wake this morning,
totally dead, no LED") has this symptom; whether a held line was its cause
is not known (the reporter's event was not reproduced).

Since that day:

- every transfer of the motion sensor's driver has a time limit of 100 ms;
- `i2c_bus_start()` looks at the two lines before the three chips start,
  frees a chip that a reset cut off in a transfer (a bus clear), and names a
  line that stays low once, in one E line and in the fault code
  `i2c_bus_stuck` (detail `SDA low (GPIO 5)` or `SCL low (GPIO 6)`);
- the three chips' starts then fail "continuing degraded" and the unit
  comes up without them;
- a motion sensor that stops answering while the unit runs is asked every
  30 s in place of every 200 ms, and is set up again when it answers.

## What the app covers

One step per boot, the bus lines forced by the app itself (nothing is
wired): a line pulled low while the poll task runs, SDA low at the start,
SCL low at the start, a chip cut off in the middle of a read, and since
2026-12-16 the live data (a start at 200 samples a second from a chip that
runs in low power, the sensor lost and back with its gyro, the way to
sleep). The table of
steps, the markers and the E lines to expect are in the app's README. A
check that does not hold prints `TEST FAILED: steps 0x<mask>` in the place
of `TEST DONE`, so the stage says FAIL.

The host suite beside it (`.\test.ps1 host imu_manager`, 67 tests since
2026-12-16) covers the rule for a chip that
stops answering: lost after five failed polls in a row, asked once per 30 s
while lost, back at the first answer (15 tests with the settings and the
activity state), and the live data: rest, level, forward and the car's
values against a simulated car (29), the frames byte for byte (7). The other
16 are the pure logic of the IMU shaker's firmware, the bench instrument that shakes the unit on command:
[imu_shaker_check.md](imu_shaker_check.md), [imushake.md](imushake.md).
The live data on the composed firmware: [imulive.md](imulive.md),
[bleimu.md](bleimu.md).

## Records

**2026-12-14, the app written against the fault: red on the old driver,
green on the fix, red once more for the bus clear, green on the final
sources.** Bench unit `14c19f457fd9`, every run
`.\test.ps1 target imu_manager -Port COM470 -DeviceId 14c19f457fd9`.

- **16:01, the driver with its time limit taken out again (`-1`, for this
  run only): red, as meant.** Step 0: `RUN held lost=0 after_ms=6099` and
  `RUN held read returned=0` (the poll task waits for ever with the bus
  taken, and a second reader behind it never returns). Steps 1 and 2:
  `BUS start=ESP_FAIL held=1 fault=1 detail="SDA low (GPIO 5)"`, then
  `IMU START returned=0`: the start that stopped the boot. Step 3 passed.
  `TEST FAILED: steps 0x7`. `test-reports/2026-12-14_1601_target_imu_manager.md`.
- **16:02, the host suite: `15 Tests 0 Failures 0 Ignored`.**
  `test-reports/2026-12-14_1602_host_imu_manager.md`.
- **16:06, the fixed driver: `TEST DONE`, 65.5 s.**
  `RUN held lost=1 detail="SDA low (GPIO 5)" after_ms=1599`,
  `RUN held read returned=1 failed=1 ms=99`,
  `RUN back=1 apex_config1=0x42 after_ms=30179`,
  `STACK imu_detector free=944`; steps 1 and 2 `IMU START returned=1 ok=0
  ms=500`. Step 3 passed without proving anything: cut off in a read, the
  motion sensor let go of SDA by itself within 40 ms, so the bus clear never
  ran. The step cuts a read of the LED controller since, which keeps the
  line. `test-reports/2026-12-14_1606_target_imu_manager.md`.
- **16:09, step 3 on the LED controller, the bus clear done with the I2C
  driver's own `i2c_master_bus_reset()`: red.** `CUT acked=1 sda=0 scl=1
  sda_later=0`, then `BUS start=ESP_FAIL held=1 fault=1 detail="SDA low
  (GPIO 5)"`: the driver's bus clear, called before the first transfer, did
  not free the chip, and the bus latched a fault code for a line nothing was
  wrong with. `TEST FAILED: steps 0x8`.
  `test-reports/2026-12-14_1609_target_imu_manager.md`.
- **16:14, the bus clear done by hand on the two pads (nine clock pulses at
  most, then a STOP): `TEST DONE`, 64.3 s, `errors=11 warnings=1`.** Steps 0
  to 2 as at 16:06 (the bus's start takes 87 ms with a line held, the motion
  sensor's start 500 ms). Step 3: `CUT acked=1 sda=0 scl=1 sda_later=0`,
  `i2c_bus: a line was low at the start (a chip cut off in a transfer);
  freed by a bus clear`, `BUS start=ESP_OK held=0 fault=0 detail="" ms=40`,
  `IMU START returned=1 ok=1 ms=26`, `RUN read ok=1`.
  `test-reports/2026-12-14_1614_target_imu_manager.md`.

**2026-12-14 16:22 to 17:42, the composed firmware with the faults
put in from outside.** The firmware of that day plus three test components
kept outside the production trees (`internal/No-Wakeup-issue/overlay`,
built in a scratch copy, never part of a release): one holds SDA or SCL low
from the first instruction of every start until a power cut, one resets the
chip in the middle of reads of the three chips, lap after lap. The same
test components on 6.0.0-beta.17 gave a unit that answered nothing with a
line held (0 of 22 and 0 of 17 requests, about 25 mA).

- **16:24 to 16:36, a line held low from the first instruction:
  `RESULT: PASS`.** With SDA held the unit answered over HTTP 8.6 s after
  the restart: `WICAN BOOT ... led=0 rtc=0 imu=0` and every other part 1,
  `/api/faults` with `i2c_bus_stuck` (`SDA low (GPIO 5)`) and
  `boot_errors` (12 error lines at boot: the bus's, the fault's, two of the
  I2C driver, the three chips' own and main's four "continuing degraded"),
  `/api/imu` with no values. In the 86 s it then ran with the line held the
  log gained no E line from the bus or the three chips. A planned restart
  with the line held was back in 9.7 s. Then the report's own sequence: the
  battery low, asleep after 310 s (6.4 mA with the line held by the test
  component; a healthy unit sleeps at 4.2 to 4.6 mA), 90 s asleep, the wake
  voltage: **the unit answered 10.1 s later** (the restart record
  `power_wake` from `sleep_mode`), again without the three chips and with
  everything else. A 3 s power cut ended the hold: `led=1 rtc=1 imu=1`, the
  two fault codes still latched (count 3) until cleared by hand. With SCL
  held the same picture: an answer 9.2 s after the restart, `SCL low
  (GPIO 6)`, 10 error lines at boot, a planned restart back in 9.8 s, all
  three chips up after the power cut.
- **16:36 to 16:55, 87 abrupt resets in the middle of reads of the three
  chips: `RESULT: DONE`.** 87 of 87 boots reached `WICAN BOOT` with `led=1
  rtc=1 imu=1`, not one E line in any of them, no fault code afterwards,
  `unexpected_resets` 0. SDA was low at 6 of the starts when the test
  component looked (before the bus exists). At one of them it was still low
  two seconds later, when `i2c_bus_start()` looked: the bus clear freed it
  (`i2c_bus: a line was low at the start (a chip cut off in a transfer);
  freed by a bus clear`) and the three chips started right behind it. On
  6.0.0-beta.17 the same laps had SDA low at 8 of 86 starts and every boot
  up: the I2C driver clocks such a chip out at its first transfer. The
  bus's own clear is there so that its look at the lines does not call
  that a fault.
- **16:58 to 17:42, the firmware of that day without the test
  components (the regression).** A normal start: `led=1 rtc=1 imu=1`, not
  one E line, no fault code, `/api/imu` with its values, the poll task's
  stack with 1952 bytes free. Then the sleep stage ([sleep.md](sleep.md),
  the record of this day): every sleep entry, every wake and every restart
  reason passed and 11 boots in a row came up clean; its eight checks that
  read the console failed in the stage's own run because the rig's serial
  adapter carried no byte that day, and passed in a second run of the same
  bench with the console read from the unit's USB port: `SLEEP BENCH PASS`,
  65 checks, 0 failed, 0 E lines, asleep at 4 to 5 mA.

Logs of these runs: `internal/No-Wakeup-issue/bench/logs/fix_composed_*.log`
(the console capture among them); the record of the report:
`internal/No-Wakeup-issue/README.md`.

**2026-12-16 10:10, the app with the live data's step 4: `TEST DONE`, 132 s
with the build and the flash, `errors=13 warnings=7`**
(`test-reports/2026-12-16_1010_target_imu_manager.md`). Steps 0 to 3 as on
2026-12-14. Step 4: `LIVE start samples=200 differ=46 of 50 g=1.00`,
`LIVE held stale=1`, `LIVE back=1 modes=0x0f after_ms=27804`, `LIVE back
samples=204 differ=48 of 51`, `LIVE stopped=1 modes=0x02 apex_config1=0x42`;
stacks never used: `imu_detector` 944 bytes, `imu_live` 2904, `imu_ws` 3448.

**2026-12-16 10:36, the same app with the fix of the start taken out
(`sensors_stop()` not called, for this run only): red, as meant.** Steps 0 to
3 passed. Step 4: `imu_manager: DMP init did not complete`, the start
returns an error, no samples, `TEST FAILED: steps 0x10`
(`test-reports/2026-12-16_1036_target_imu_manager.md`).

**2026-12-15 09:28, the host suite with the shaker's 16 cases, on rpi001:
`31 Tests 0 Failures 0 Ignored`.** `.\test.ps1 host imu_manager`,
`test-reports/2026-12-15_0928_host_imu_manager.md`. The same sources had
passed with gcc in WSL (ASan and UBSan) at 01:40 that night.

## Putting the unit back

The serial flash of the app replaces the firmware and resets the OTA data.
`.\build.ps1 -Flash COMx` puts the build of `build\` back. When the unit
must keep the very image it ran (a release image that no folder can build
again), read it off the chip before the stage and write it back afterwards:

```powershell
python -m esptool --chip esp32s3 -p COMx -b 460800 read_flash 0x0 0x9000 boot_and_table.bin
python -m esptool --chip esp32s3 -p COMx -b 460800 read_flash 0xd000 0x2000 otadata.bin
python -m esptool --chip esp32s3 -p COMx -b 460800 read_flash 0x10000 0x4EE000 ota_0.bin
# ... the stage ...
python -m esptool --chip esp32s3 -p COMx -b 460800 write_flash --flash_mode keep --flash_freq keep --flash_size keep 0x0 boot_and_table.bin 0xd000 otadata.bin 0x10000 ota_0.bin
```

The app writes only `ota_0` (and the bootloader, the table and the OTA
data): an image in `ota_1`, the settings and the files stay. Done that way
on 2026-12-14: every part verified by its hash, the unit on its image by its
ELF id and from the slot it ran from before, all 45 settings groups equal to
the copy taken before, no fault code.

## Traps

- **A step that cannot fail proves nothing.** Step 3 passed at 16:06 with
  the bus clear never run. It now requires the line still low 60 ms after
  the cut and a start that took its full look at the lines.
- **The I2C driver's bus clear does nothing before the first transfer**
  (ESP-IDF 6.1 on the ESP32-S3, 16:09). `i2c_bus` does its own on the pads.
- **`errors=N` above 0 is this app's normal.** Read the E lines against the
  README's table; none may appear in step 0 before the line is pulled, nor
  in step 3.
- The app clears the fault code `i2c_bus_stuck` at the end of every step,
  also one latched before the run.
- A build of the app rewrites no tracked file; its build folder and its
  generated `sdkconfig` are ignored.
