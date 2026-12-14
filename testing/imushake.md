# The motion sensor, shaken on command

Command: `.\test.ps1 imushake [-DriveArgs '...']` = `python tools/testbench/imu/imu_shake_bench.py --dut localhost:18081 [--threshold 32] [--stationary 5] [--knocks 6] [--knock-gap 2500] [--drive 20] [--drive-as drive|rumble] [--active-within 10] [--expect-motion] [--quiet 20] [--skip-drive] [--full] [--ignore-tag <tag>]` through the runner's tunnel

Needs: the IMU shaker on a USB port of the PC with its motor fixed flat and
tight to the unit's case, or to the box the unit is plugged into (this rig)
([imu_shaker_check.md](imu_shaker_check.md) first), the DUT on the bench AP,
a desk that stands still and nobody's hands on the box while it runs. About
2 to 4 min (the first run on a unit took 126 s), two planned restarts (the
motion sensor applies its settings at a start), the settings back as found.

**Status on 2026-12-15: it has run on a unit once and FAILED there. There is
no PASS on a unit yet.** That morning the motor was held by sticky tape on
the box the unit is plugged into and rattled (Ali, by ear), and the run
counted some knocks twice. The mount is to be redone before the next run.
What that run and the measurements behind it showed: "What the first runs on
a unit showed". The bench was changed after that run (the clock map, the
drive leg); those changes have run against the stand-in with a simulated
shaker only, not with the motor.

The index row and the other stages: [../TESTING.md](../TESTING.md).

## What it covers

The shaker plays vibrations at known times and keeps a record of them
(`components/imu_manager/shaker/README.md` in the MeatPi components repo).
The bench plays, reads what the unit published (`GET /api/events/log`:
`imu.bump`, `imu.motion`) and what it measured (`GET /api/imu`), and holds
one against the other. It stores `wom` on, `wom_threshold`, `smd` on,
`smd_sensitivity` 0 and `stationary_s` for the run, submits (a restart only
when something changed) and puts the stored document back in its finally.

- **quiet**: 20 s with the motor still: no bump, no motion event, activity
  `stationary`. Events here end the run as a FAIL: the desk may not be quiet,
  but it is also what the fault of 2026-11-06 looked like (a bump every
  600 ms with nothing moving).
- **coupling**: a 4 s buzz while `GET /api/imu` is read as fast as it
  answers: on its strongest axis the samples must spread at least the wake
  threshold (`wom_threshold` x 3.9 mg) and four times the quiet spread. A
  motor that does not reach the sensor ends the run here with exit 2, a
  fault of the rig. The line also says which axis the motor shakes and by
  how many mg.
- **knocks**: six single knocks 2.5 s apart: six `imu.bump`, none lost, none
  doubled; every bump within one 200 ms poll of the fastest one; every bump
  names an axis; no `imu.motion` (separate knocks are not sustained motion:
  loading the trunk is not driving). When the count is wrong, a line says
  which knock got which bumps, in ms from the knock. This leg also maps the
  unit's clock on the shaker's (below).
- **gate**: 20 clicks in 2 s: 2 to 5 bumps, never two within 500 ms, all
  inside the burst.
- **levels**: five effects of different strength 1.5 s apart; the line says
  which of them was a bump at this threshold. A note for choosing a
  threshold, not judged.
- **drive**: 20 s of continuous vibration (`--drive-as rumble`: 0.3 s on,
  0.2 s off). Always judged: the vibration is bumps, never two within
  500 ms, and none later than 0.5 s after the motor stopped. Then the
  detector of sustained motion. When the unit reports `imu.motion`, or with
  `--expect-motion`: `imu.motion active` within 10 s of the start, no
  `stationary` while the motor runs, `stationary` at most `stationary_s` +
  1.5 s after it stopped, one of each (no flapping), and `GET /api/imu` says
  `active` near the end of the drive and `stationary` after it. When the
  unit reports none and `--expect-motion` was not given: a note, and
  `GET /api/imu` must have said `stationary` throughout. The unit of
  2026-12-15 reported none for this motor (below), which is why the missing
  event is a note by default.
- **the run**: the 500 ms gate held for every bump of the whole run; quiet
  again 8 s after the last vibration; the event manager dropped nothing; the
  unit's boot count did not move; no new E line in its log; the shaker's
  driver took every command.
- **WoM off** (`--full`, one more restart): with "wake on motion" off, four
  knocks are no bumps.
- the restore: the stored document read back equal to what was found.

How the two clocks meet: the shaker's record is mapped on the PC's clock by
`time` round trips (0.3 to 0.6 ms each, so good to a fraction of a
millisecond); the unit's events carry its own uptime (`ts_us`), and the
knock leg finds the offset: the one under which the most knocks have a bump
right behind them (within one poll), the fastest of those bumps taken as its
knock's own time. A bump that belongs to no knock, a second bump for one
knock and a knock without a bump do not move the map. Latencies are
therefore relative to the fastest knock, not absolute.

## What the first runs on a unit showed (2026-12-15)

The rig: bench unit `14c19f457fd9` on `v6.0.0p-beta.18`, the motor on the
box the unit is plugged into, held by sticky tape and rattling,
`wom_threshold` 32 (125 mg), `stationary_s` 5. Everything below was measured
with that mount, so a firm mount may read differently.

- **The motor reaches the sensor, hard.** A buzz spread the samples 1429,
  199 and 283 mg on x, y and z (5, 6 and 8 mg with the motor still): 11.5
  times the wake threshold. Part of that may be the rattle.
- **A knock's vibration is gone 300 ms after it began.** By hand, 6 or 8
  vibrations 2.5 s apart per effect, `GET /api/imu` read about 10 times a
  second, the samples sorted by the time since their vibration began (3 to
  10 samples per cell, so the cells are coarse):

  | Effect | x spread, 0 to 99 ms | 100 to 199 ms | 200 to 299 ms | from 300 ms | Bumps |
  |---|---|---|---|---|---|
  | flash strike (24, 20 ms) | 171 mg | 55 | 6 | 2 to 4 | 5 for 6 |
  | light tap (7, 130 ms) | 340 mg | 89 | 12 | 0 to 5 | 6 for 6 |
  | medium click (21, 65 ms) | 508 mg | 262 | 8 | 2 to 5 | 6 for 6 |
  | sharp click (1, 65 ms, the knock) | 824 mg | 152 | 11 | 2 to 5 | 8 for 8 |
  | strong alert (14, 190 ms) | 1409 mg | 390 | 515 | 19, then 1 to 5 | 6 for 6 |

  The flash strike is the edge of threshold 32 on this mount: one of six
  was no bump.
- **One bump per knock, by hand: 8 for 8 and 6 for 6**, the bumps 0 to
  165 ms behind the fastest, as a 200 ms poll makes them. **The bench's own
  run before that: 10 bumps for 6 knocks.** Not explained. The ring-down
  above is too short for a second bump 600 ms later, so it was not the
  knock itself: a loose motor that moves again after it stopped, or a hand
  on the box, are what is left.
- **A vibration that lasts is one bump every 600 ms** (the 200 ms poll
  under the 500 ms gate), and the bumps end with it: `drive 10` gave 18
  bumps from 0.0 to 10.2 s, `rumble 10` gave 18 from 0.1 to 10.3 s.
- **No `imu.motion active`, for any pattern.** The bench's 20 s buzz, and
  by hand 15 s each of: a continuous buzz, 0.3 s on 0.2 s off, 0.5 s on
  0.5 s off, 1 s on 1 s off, knocks twice a second, 0.1 s on 0.1 s off,
  2 s on 1 s off. `GET /api/imu` said `stationary` throughout. The
  activity state follows the chip's own detector of sustained motion
  (`smd`, sensitivity 0 = the most sensitive), which is made for a moving
  vehicle; a motor that shakes at 140 to 220 Hz may be exactly what it is
  made to ignore. **That is a reading, not a finding:** nobody moved the
  unit by hand that day to show that the detector answers real movement on
  this unit (a 20 min watch of `GET /api/imu` saw the box at rest all the
  time). Until that control is made, the missing event says nothing about
  the firmware.
- **Two of the run's failures were the bench's own.** With 10 bumps for 6
  knocks the bench took its clock map from the first bump alone, that bump
  was not a knock's, and every later time was off by 0.6 to 1.1 s: `levels`
  said "no" for all five effects and one bump of the gate leg was placed
  outside the burst. The map no longer depends on the counts (above).

## Open

- **A PASS on a unit.** The mount first: flat on the surface, thin
  double-sided tape pressed hard or glue, the two wires taped down a few
  centimetres away so they cannot slap the box.
- **The control for the detector of sustained motion:** the box moved by
  hand for 10 s must give `imu.motion active`. If it does, the drive leg's
  note stands and the activity state cannot be tested with this motor. If
  it does not, the detector is what needs looking at.
- **Whether the bench's edits of that morning hold with the motor** (the
  clock map, the per-knock line, the drive leg's bump checks and its note):
  they ran against the stand-in with a simulated shaker only (Records).
- One probe that read `GET /api/imu` 15 times a second while it counted
  bumps got counts that do not add up (18 bumps for a 15 s buzz, then 35
  and 36 for 15 s patterns, more than the gate allows while the motor
  ran). Not explained and not seen in the other measurements; hands were
  on the box around that time. The bench reads that fast only in the
  coupling leg, which counts nothing.
- The sensor samples at 50 Hz: single samples of a 170 Hz vibration look
  like noise of its size. The bench judges the spread of many samples.

## The dry run

`python tools/testbench/imu/imu_shake_bench.py --dry-run [--standin-fault <rule>]`
puts a stand-in in the unit's place (`imu_dut_standin.py`): the routes the
bench uses, answered in this process from the real shaker's record with the
documented behaviour (a poll every 200 ms, one bump per 500 ms, motion that
lasts 2.5 s is sustained, `stationary_s`, a settings change that needs its
restart). It proves the bench's own flow, clock map, settings change and
restore, and its verdict. **It proves nothing about the WiCAN**, and its
verdict line says so: `IMU SHAKE DRY RUN PASS (the stand-in, not a WiCAN)`,
which the runner does not take for `IMU SHAKE PASS`. The stand-in reports
sustained motion where the unit of 2026-12-15 did not: it is the documented
behaviour, not that unit's.

`--standin-fault` breaks one rule so each check can be seen to fail:
`no_gate`, `deaf`, `flap`, `late`, `noisy`, `loose`. One more is no fault
but what the first unit did: `nosmd`, a stand-in that never reports
sustained motion (the drive leg's note; a failure with `--expect-motion`).

## Records

- **2026-12-15 09:12, the first run on a unit: IMU SHAKE FAIL, 7 of 28
  checks, 126 s** (`test-reports/2026-12-15_0912_imushake.md`). Bench unit
  `14c19f457fd9`, `v6.0.0p-beta.18`, shaker firmware 1.0.0 on COM22, the
  defaults (threshold 32, `stationary_s` 5), the mount as described above.
  Passed: the setup and its restart (back after 9 s); quiet (no event in
  20 s, the samples spread 5, 6 and 8 mg, 215 samples); coupling (1429 mg
  on x, 38 samples; the 4 s buzz did not count as sustained motion); every
  bump names an axis (4, 5, 6, 7); no `imu.motion` for separate knocks; the
  gate leg's 4 bumps with gaps of 600 ms; the gate over the run's 66 bumps
  (the shortest gap 599 ms); quiet again after the last vibration; the
  event manager dropped nothing; boot count 4 before and after; no new E
  line; the shaker's driver took every command; the restore (the stored
  document equal to what was found). Failed: 10 bumps for 6 knocks; one
  gate bump outside the burst (the clock map, see above); the drive leg's
  five checks (no `imu.motion` at all). `levels` said "no" five times (the
  clock map again).
- **The same morning by hand, 09:17 to 09:25** (the bench lock taken by
  hand, the settings staged and put back with the bench's own code, two
  more planned restarts): the table of effects, the two clean knock runs,
  the bumps of `drive 10` and `rumble 10`, and the seven patterns that were
  not sustained motion, all under "What the first runs on a unit showed".
  The unit was left as found (`wom` off, `stationary_s` 3).
- **2026-12-15, the bench as edited after that run, against the stand-in
  with a SIMULATED shaker** (a scratch script outside the repo put a model
  of the shaker's schedule in the board's place, so the motor did not play
  while its mount was being redone; shorter legs: `--quiet 5 --knocks 4
  --knock-gap 1500 --drive 8 --stationary 3`). It shows that the edited
  code runs and judges, nothing more:

  | Stand-in | Exit | Verdict |
  |---|---|---|
  | as documented | 0 | `IMU SHAKE DRY RUN PASS`, 35 checks: 4 bumps for 4 knocks 0, 35, 70 and 105 ms behind the fastest, `levels` "yes" five times, 14 bumps in the 8 s drive with gaps of 600 ms and none behind it, active 2.7 s into the drive, stationary 2.7 s after it |
  | `nosmd` | 0 | `IMU SHAKE DRY RUN PASS`, 31 checks: the drive leg's note ("8 s of vibration were not reported as sustained motion"), `GET /api/imu` stationary throughout |
  | `nosmd` with `--expect-motion` | 1 | the drive leg's five motion checks failed, the two bump checks passed |
  | `no_gate` | 1 | 7 bumps for 4 knocks with the new line "ms from each knock to its bumps: 1: +0 +200, 2: +35 +235, 3: +70 +270, 4: +105"; 11 bumps for the 20 clicks, gaps of 200 ms; the drive leg's new bump check; the gate over the run's 86 bumps |

- **2026-12-15 01:45, dry run with the real shaker, firmware 1.0.0 on
  COM22, `--full`, the bench as it was that night: IMU SHAKE DRY RUN PASS,
  33 checks, 133 s.** The stand-in's bumps came 0 to 165 ms behind the
  fastest (its 200 ms poll), 4 bumps for the 20 clicks with gaps of 600 ms,
  active 2.6 s into the drive, stationary 4.6 s after it, 56 bumps in the
  run with the shortest gap 600 ms, no bump for a knock with wake on motion
  off, the stand-in's settings read back as found. The same verdict at
  01:30 (active 2.7 s, stationary 4.7 s).
- **The same night, the six faults, each caught by the check meant for it**
  (shorter legs: `--quiet 5 --knocks 4 --knock-gap 1500 --drive 8
  --stationary 3`; the bench as it was that night, not run again with the
  motor since the edits of the morning):

  | Fault of the stand-in | Exit | What failed |
  |---|---|---|
  | `no_gate` (a bump at every poll) | 1 | 6 bumps for 4 knocks; 11 bumps for the 20 clicks; gaps of 200 ms; the gate over the run |
  | `deaf` (no bump) | 1 | 0 bumps for 4 knocks; 0 bumps for the 20 clicks |
  | `flap` (sustained motion reported once) | 1 | stationary 2.4 s before the drive's end; no stationary after it; `/api/imu` stationary near the end |
  | `late` (stationary 4 s late) | 1 | stationary 6.7 s after the motor stopped, 4.5 allowed |
  | `noisy` (bumps with the motor still) | 1 | 2 events in the quiet leg; the legs behind it not run |
  | `loose` (the motor does not reach the sensor) | 2 | 4 mg on the strongest axis; the rig |

- **What the dry runs found in the bench itself**, fixed that night: the 4 s
  coupling buzz counts as sustained motion on the stand-in, and its
  `stationary` event fell into the knock leg (the bench now waits for
  stationary before a leg that judges motion events); and the shaker's
  first firmware lost reply bytes under load
  ([imu_shaker_check.md](imu_shaker_check.md)).

## Traps

- The motor must be tight on its surface. A loose motor rattles: knocks of
  its own after it stopped, which the knock leg counts as doubled bumps
  (the first run on a unit).
- Hands off the box while it runs: a touch is a bump, and the bench cannot
  tell it from the motor's.
- A unit clamped to a heavy desk barely moves. Let it lie on something soft.
- Other sources publish events too. The bench reads the last 32 events twice
  a second and keeps the `imu` ones; a unit that publishes more than 32
  events in half a second would lose some to the ring, and the count legs
  would say "lost".
- A buzz longer than 8 s has a dip of a few milliseconds every 8 s (the
  shaker starts the chip's 10 s effect again). The drive leg does not care;
  a new leg that counts bumps inside a long buzz would.
- Opening the shaker's port with another program while the bench runs can
  restart the shaker; the bench then ends with "the shaker held through the
  run" failed.
