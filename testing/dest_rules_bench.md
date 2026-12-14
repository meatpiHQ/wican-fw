# Data destinations: when to send

Command: `.\test.ps1 destrules` = `python tools/testbench/system/dest_rules_bench.py --dut localhost:18081 --pi rpi001 [--pi-ip 10.42.1.1] [--observe 20] [--ignore-tag <tag>]` through the runner's tunnel

Needs: the DUT on the bench AP with AutoPID polling the simulator's engine speed (`EngineRPM`), rpi001 over ssh (the receiver `tools/testbench/actors/dd_receiver.py` is copied there and run as a transient systemd unit on port 8199, plain HTTP; a receiver already answering on 8199 is used as it is), ECU sim v2 on its USB network link

The index row and the other stages: [../TESTING.md](../TESTING.md).

## What it covers

The two rules of a destination of 2026-12-14 (`only_car_online`,
`only_on_change`, both off by default), from a field report: with the
engine off and the device awake, a destination kept sending the last values
every period under a new `timestamp`. Four HTTP rows run at once against
the receiver, each on its own path, every 2 s: `r-off` (no rule), `r-car`
(only while the car answers), `r-change` (only when a value changed),
`r-both`. One settings PUT + submit at the start and one at the end (two
planned restarts); the simulator is made silent and put back (two reboots
of the simulator, the device rides through).

- **answers**: the simulator answers and its values are at rest:
  `car_online` true; the four rows report their rules; `r-off` and `r-car`
  deliver every period; `r-change` and `r-both` sent their first messages
  after the start and now send nothing, the laps counted in
  `skipped_unchanged`; `r-off`'s messages carry the same values, only the
  `timestamp` moves.
- **change**: the engine speed is set to another value on the simulator
  (live, `POST /api/ecu/pids/01/0C`): `r-change` and `r-both` deliver it
  (one message, two at most) and rest again.
- **silent**: the simulator acknowledges and answers nothing
  (`bench_bus.sim_set(enabled=False)`): `car_online` goes false within the
  30 s window; `r-off` keeps sending the last values (a destination without
  rules is unchanged); `r-car` sends nothing and counts
  `skipped_car_silent`, no failure; `r-change` stays at rest; `r-both`
  sends nothing and counts `skipped_car_silent` only (the car rule is asked
  first); the ring has `<name>: the car is silent: sending waits` once per
  row with the car rule; a Test on `r-car` and on `r-change` delivers one
  message each.
- **again**: the simulator answers again: `car_online` true, `r-car`
  delivers every period, the ring has `<name>: the car answers again` once
  per row; a second new engine speed reaches `r-change` and `r-both`.
- the end: the device's boot count did not move across the simulator's
  reboots; no new E line in the ring; the restore puts the simulator's
  answers, its engine speed and the destinations back and reads the stored
  document back equal.

A firmware without the rules stops at the start (`GET /api/destinations`
has no `car_online`): `DEST RULES FAIL`, exit 2, nothing changed.

## Records

- 2026-12-14 20:21 (unit 14c19f457fd9 on a build of the working tree,
  `v6.0.0p-beta.18-dirty`, ELF `250b5d849687d9aa`): **DEST RULES PASS**, 40
  checks, 190 s (`test-reports/2026-12-14_2021_destrules.md`). answers:
  `r-off` and `r-car` 10 deliveries each in 20 s, `r-change` and `r-both` 0
  (4 messages each while AutoPID's table filled after the start); change:
  the engine speed 1500 delivered once by each of the two rows, 5 s after
  it was set; silent: `car_online` false 32 s after the simulator went
  quiet, `r-off` 10 deliveries in 20 s, `r-car` 0 with 10 laps counted as
  car silent, `r-change` 0 with 10 laps counted as unchanged, `r-both` 0
  with 10 laps counted as car silent, the ring's line once per row, both
  Tests delivered (18 ms); again: `r-car` 10 deliveries in 20 s, the engine
  speed 2100 delivered once by each of the two rows, 9 s after it was set;
  boot count 13 before and after; 0 new E lines; the restore read back
  equal. The same result on the two builds before it (19:48 and 19:55,
  `test-reports/2026-12-14_1948_destrules.md`, `..._1955_destrules.md`).
- 2026-12-14 20:28, the same unit back on the 6.0.0-beta.18 release image
  (no rules): **DEST RULES FAIL** in 3.5 s at the start, as it must
  (`GET /api/destinations has no car_online`), nothing changed on the unit
  (`test-reports/2026-12-14_2028_destrules.md`).
- 2026-12-14, the report's own case by hand (the reporter's destination:
  MQTT, 1 s, retained; a subscriber on the Pi's broker; the simulator
  silent for 2 to 5 min). Without a rule (the beta.18 release image): 299
  messages in 299 s of silence, all 30 values unchanged, a new `timestamp`
  in each. With `only_car_online`: 24 messages in 121 s of silence, the
  last one 23 s after the simulator was silent, then 105 s without a
  message, the next one 8 s after the simulator was told to answer again.
  With `only_on_change`: 4 messages while the table filled after the
  start, then none in 4 min (the simulator answering, silent and answering
  again), 259 laps counted as unchanged, 0 failures.

## Traps

- The simulator's values are at rest on the bench profile, which is what
  makes "nothing is sent" a hard check; a profile whose values move would
  let `r-change` send in the first window.
- After a start AutoPID's table fills over a few seconds: every lap that
  sees a new value is a change, so a row with `only_on_change` sends a few
  messages before it rests (4 on the bench profile).
- A change that lands between the comparison and the build of the payload
  is sent twice (the print is taken first, so that no change is lost): the
  bench allows two messages per change.
- `sim_set(enabled=False)` reboots the simulator (about 8 s each way). The
  bench does not rely on what that reboot does to a value set live: it
  sets a second engine speed after the simulator answers again and puts
  the speed it found at the start back at the end.
- The receiver is reached from the PC over ssh (`curl` on the Pi), like in
  `destnets`; the main destinations bench's receiver unit (`dd_receiver`)
  holds 8199 while it runs and is then used instead of an own one.
