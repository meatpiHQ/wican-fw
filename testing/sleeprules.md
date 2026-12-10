# Rules that run while the unit sleeps

Command: `.\test.ps1 sleeprules` (PC; it opens the tunnel and runs `python tools\testbench\sleep\sleep_rules_bench.py [--dut localhost:18081] [--pi rpi001] [--only S23,S4]`)

Needs: DUT on the bench AP through rpi001, on the ECU sim v2 supply (the bench moves the voltage), an SD card in the slot, its MQTT on the Pi's broker. Prints `SLEEP RULES PASS`. About 27 min, nine planned restarts (four of them short wakes, two wakes by voltage). The settings, this run's log file and the supply are as found afterwards. No car and no PCAN: the request "to the car" is `ATRV`, which the OBD chip answers by itself (its own reading of the battery).

The index row and the other stages: [../TESTING.md](../TESTING.md). The change: Ali's decisions of 2026-12-10 after the reports of GitHub issues #1126 to #1128; the `event_manager` README, "While the unit sleeps", and the `sleep_manager` README, "The short wake and the battery alerts". The host half: `.\test.ps1 host event_manager` (`test_asleep.c`, 9 tests: the two keys, the validation against the action's class, the floor under a cooldown, the gate, the store) and `.\test.ps1 host sleep_manager` (the guards of a wake).

## What it covers

Until this change every rule fired while the unit slept, whenever an event reached the rule engine between two naps, and its action ran into outputs that were switched off. Now a rule runs asleep only when its user says so, per rule (`asleep`, "Runs while WiCAN sleeps", off by default), and a rule whose action reaches the car needs a second switch (`wake_car`, "May wake the car"). What a rule can do asleep follows its action: a local action (a log row, a console note) runs between two naps and wakes nothing; an action that sends is kept and the unit wakes for a moment to send it (the short wake of the stage [sleepalert](sleepalert.md)), the first of a sleep at once, the next ones `wake_gap_min` apart, none at or under the battery protection's 11.9 V; an action for the car gets its wake only at or above `car_wake_mv`.

Asleep the unit cannot be asked anything. What it does there is read from the outside, as in `sleepalert`: the supply's current gives every wake its begin and its end, the broker on the Pi has every message with its arrival time, and the logger's files are read after the last wake. The messages of the bench's rules carry the unit's own clock (`${time.epoch}`) from the moment the rule fired, so "rendered asleep, delivered at the wake" and "the newest firing" are read from the payload.

The settings the bench stages (restored at the end): a sleep delay of 1 min, 5 min between two wakes, the low-battery warning off (so that every wake of the run is a rule's), the logger on (sqlite), and its rules, all named `sr_...`:

| Rule | Trigger | Action | Switches |
|---|---|---|---|
| `sr_log` | a 10 s timer | `logger.write` `sr.asleep` = the battery voltage | `asleep` |
| `sr_ctl` | the same timer | `logger.write` `sr.awake` | none (the control) |
| `sr_net` | a 120 s timer | `mqtt.publish` to `<prefix>/sleeprules/net`, the voltage and the time | `asleep` |
| `sr_protect` | `battery.protect` | `mqtt.publish` to `<prefix>/sleeprules/protect` | `asleep` |
| `sr_car` (leg S4) | a 100 s timer | `obd.request` `ATRV` | `asleep`, `wake_car` |
| `sr_car_say` (leg S4) | `obd.response` | `mqtt.publish` to `<prefix>/sleeprules/car`, the chip's answer | `asleep` |

| Leg | What is done | What must hold |
|---|---|---|
| S0 | as found; `GET /api/events/actions`; four PUTs of the rule settings | every action carries its class (`no`, `local`, `net`, `car`); refused with HTTP 400: `asleep` on an action that cannot run asleep, an action for the car without `wake_car`, `wake_car` without `asleep`, `wake_car` on an action that does not reach the car; the stored rules unchanged |
| S1 | the staged settings (one restart) | the engine's mode is `awake`, three rules may run asleep, nothing is kept |
| S2 | asleep at 12.9 V (by the sleep delay) | the first firing of `sr_net` wakes the unit at once; the wake is a short one; the broker has ONE message, rendered when the rule fired; the next wake comes 5 min after the first and not at the rule's next firing; it delivers one message, the newest of the firings in between |
| S3 | still asleep, then 11.7 V | no wake for `sr_net` under the floor; ONE wake at the protection's 300 s, which hands out `sr_protect`'s message with the reading and what `sr_net` had kept; then no wake whatever fires; 14.0 V wakes it for good and the firing kept under the floor goes out; the history names three short wakes; the protection's note counted once; the logger file has `sr.asleep` rows stamped inside the sleep, a minute apart at the closest within a boot (a short wake is a restart and starts a rule's minute again: one closer pair per short wake is expected, no other), and no `sr.awake` row there, with its rows from before the sleep on the card |
| S4 | the car's rules (one restart); asleep at 12.9 V; then 12.0 V | the rule gets its wake, a short one, in which the chip is asked and the second rule reports its answer (a voltage) on the broker; the log names the wake as one in which the car may be asked; at 12.0 V, under `car_wake_mv` (12.2 V), no wake for longer than the gap; back by voltage |
| R | the supply and the settings as found (one restart), this run's log files removed | the settings read back the same; no reset of the unit's own; no E line of `sleep_manager`, `event_manager`, `data_logger`, `mqtt_manager`, `obd_chip`; the stacks of `sleep_state` and `em_dispatch` keep 512 bytes; the heap floor |

## Records

**2026-12-10, bench DUT 14c19f457fd9, an SD card in the slot, on the ECU sim v2 supply (v1.00-30), 13.50 V as found.**

- **Two runs of the legs S2 and S3 by hand while the change was built** (`sleep_rules_bench.py --only S23` through the tunnel, on elf `a8abbec7018f6620`, the build before the review's fixes; their logs were kept in the session's scratch folder only):
  - ended 16:26: seven checks red at once, all of S3, by one cause. The unit reset by itself under the floor (`interrupt watchdog, cause 6, at 0x40380623, core 1`). That was a battery reading under way on one core while the other entered a nap (battery_monitor's README, "No reading across a light sleep"): a fault older than this change, met here by chance and fixed the same day. See Traps for what such a reset does to the leg.
  - ended 16:48, the console captured: no reset, one check red, and that one by the bench's own judgment: "once a minute at most" found two `sr.asleep` rows 25 s apart (14 rows in 14 min asleep). A rule's minute is counted per boot and a short wake is a restart; the bench excuses one such pair per short wake since.
- **Green, the whole stage on the final build** (elf `a0809c2be73b307d`: `dev-v6` @ `a1212fe` + this change, by upload), 17:45: `SLEEP RULES PASS`, 1571 s, 35 checks (`test-reports/2026-12-10_1745_sleeprules.md`).
  - S0: 15 actions, each with its class. The four PUTs refused with HTTP 400 and their reason (`'autopid.group' cannot run while asleep`, `'obd.request' reaches the car: wake_car needed`, `wake_car needs asleep`, `'mqtt.publish' does not reach the car`), the stored rules unchanged (the unit's own three).
  - S2: the first firing asleep woke the unit 32 s after it fell asleep, awake 9 s; one message on the broker, stamped by the unit in the second the wake began. The second wake came 310 s after the first, awake 9 s, with one message: the newest of the two firings in between, 66 s old at the wake.
  - S3: at 11.7 V no wake until the protection's time (302 s after the step), then one, awake 10 s: `sr_protect`'s message with the reading (11.76 V) and the message `sr_net` had kept. After it no wake in 464 s. At 14.0 V back as `power_wake`, and the firing kept under the floor went out. The history: three `alert_wake`, then `power_wake`; the protection's note counted once. The logger file: 14 `sr.asleep` rows in 14 min asleep, 60 s apart at the closest within a boot, one pair across a short wake's restart (22 s); no row of the control rule inside the sleep, 8 in the minute before it.
  - S4: the car's rule got its wake 16 s after the unit fell asleep, awake 9 s; the chip answered `13.1V` and the second rule reported it on the broker. At 12.0 V no wake in 430 s. Back as `power_wake`. `the car may be asked` is in the ring read during the wake.
  - Nine planned restarts, no reset of the unit's own (`unexpected_resets` stayed at 1: the reset forced with a test build at 16:53, battery_monitor's README), no E line, stack headroom of the last boot `sleep_state` 1,768 bytes and `em_dispatch` 5,184, heap floor 43.2 KB, the settings and the supply as found.

## Traps

- **"Once a minute" is counted per boot.** A rule's state is RAM and a short wake is a restart, so the first `sr.asleep` row after a short wake may follow the last one before it by less than a minute (25 s in the run of 2026-12-10 16:32). The bench excuses one such pair per short wake it saw, and no other.
- **A reset of the unit's own in the middle of S3 turns four checks red at once** (two wakes counted under the floor, the last wake named `alert_wake`, rows 10 s apart, rows of the control rule "inside the sleep"): after such a reset the unit is simply awake. Read `no_unexpected_reset` first. The one time it happened (the run that ended 2026-12-10 16:26) it was the interrupt watchdog of a battery reading across a nap's entry (battery_monitor's README, "No reading across a light sleep"); that is fixed.
- **The collector on the Pi is one `mosquitto_sub` for the whole run.** By the end of S3 it is a quarter of an hour old and may be gone: the bench starts a new one before the last wake, and S4 again.
- **The log ring is read during the wake.** The lines the unit writes asleep are two boots old after the last wake, and the ring of 16 KB has rolled past them: `short_wake(..., ring=True)` reads it while the unit is up.
- **The restart history starts over after an upload of another build**, when the new image puts the tracker's state at another address (`prev state invalid`, `boot #1 (fresh state)`): the bench counts `alert_wake` records after its own first sequence number, not from 1.
- **`ATRV` is the car.** The request "to the car" in S4 is the OBD chip's own voltage reading: it needs no car and no simulator on the plug, and it still goes through everything a request to the car goes through (the chip woken for the wake, the answer as `obd.response`).
