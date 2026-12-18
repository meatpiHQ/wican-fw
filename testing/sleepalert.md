# The battery alerts: a low battery and the battery protection, awake and asleep

Command: `.\test.ps1 sleepalert` (PC; it opens the tunnel and runs `python tools\testbench\sleep\sleep_alert_bench.py [--dut localhost:18081] [--pi rpi001] [--only A,BC,D,E]`)

Needs: DUT on the bench AP through rpi001, on the ECU sim v2 supply (the bench moves the voltage), its MQTT on the Pi's broker. Home Assistant is the bench's own stand-in on the Pi (`wake_rig.py`, port 8209). Prints `SLEEP ALERT PASS`. About 36 min, ten planned restarts (four of them short wakes, three wakes by voltage). The settings and the supply are as found afterwards. No car, no PCAN, no SD card.

The index row and the other stages: [../TESTING.md](../TESTING.md). The change: Ali's decisions of 2026-12-10 after the reports of GitHub issues #1126 to #1128; the `sleep_manager` README, "The short wake and the battery alerts". The host half: `.\test.ps1 host sleep_manager` (`test_alert.c`, 15 tests on the tracker, the guards, the record across the restart and the short wake's end).

## What it covers

A user wants to hear that the car's battery is low, through Home Assistant or MQTT, and wants to be told when the battery protection acts (under 11.90 V for 5 minutes the unit goes to sleep whatever its settings say). Asleep the unit has no network, so an alert needs a wake, and a wake costs battery. What was built: the switch "Warn me when the battery is low" (off by default), a wake that lasts seconds and goes back into the sleep it left (the short wake, restart reason `alert_wake`), one wake and then silence under the protection's level, and an alert that is kept when it could not be delivered.

Asleep the unit cannot be asked anything. What it does there is read from the outside:

- **the supply's current**, sampled all the time (`wake_rig.CurrentLog`): asleep the unit draws about 5 mA, awake about 50, so every wake is a span with a begin and an end on the PC's clock;
- **the broker** on the Pi (`mosquitto_sub` there, every message with its arrival time): the alert on `<prefix>/events`, and `online` / `offline` on the status topic;
- **the stand-in for Home Assistant** on the Pi, which logs every push with its status keys;
- after the last wake: `/api/sleep`, the restart history, and the log ring. The lines the unit wrote asleep are read from the ring during each short wake: two boots later the ring of 16 KB has rolled past them.

The settings the bench stages (one restart, restored at the end): the switch on, the level at 12.5 V (so that a step to 12.2 V is a fall and 12.9 V is recovered), a sleep delay of 1 min, 5 min between two wakes (the lowest), the pushes to the stand-in with the default interval of 60 s. That interval is the point of check A3: a short wake is over long before a minute has passed, so the alert asks the poster for a push at once.

| Leg | What is done | What must hold |
|---|---|---|
| P | as found; the staged settings | MQTT connected; the switch ships off and `/api/sleep` has the new fields; `battery.low` and `battery.protect` are rule sources; the stand-in gets pushes with the new keys (the record of the last warning among them) |
| A | awake under a keep-awake lease: 12.2 V for two minutes, 12.9 V, 12.2 V again | one `battery_low` on `<prefix>/events` 60 s after the step, with the reading, the level and the time; Home Assistant's push says `battery_low` within seconds and carries the record of that warning (`battery_low_last_v`, `battery_low_last_time`); `/api/sleep` says the warning stands, with the same record (`battery_low_last`); nothing more while the battery stays low; over at 0.3 V above the level, and the record stays; the next fall is told again |
| B | asleep (by the sleep delay, at 12.9 V), then 12.2 V | the unit wakes by itself a minute later, the wake is a short one (45 s and the entry at most); the broker has the warning once; the status topic says `online` then `offline`; the push says `battery_low` and `short_wake`, the last push `sleeping`; no second wake for the same fall |
| C | still asleep, then 11.7 V | no wake until the protection's 300 s, then ONE; `battery_protect` on the broker with the reading and 11.9 as its level, no second `battery_low`; the push says `battery_protect` with the reading; then no wake for as long as the bench waits; 14.0 V wakes it for good (`power_wake`); the note on `/api/sleep` is closed, counted once, with the reading and the time; the history names both short wakes `alert_wake`; the log has the fall, the protection, the wakes and their end; the next push says the protection is over |
| D | asleep; the stand-in down and the broker frozen (`SIGSTOP`, its sockets stay open) for 175 s; 12.2 V | the wake cannot deliver and lasts the limit; nothing reached the stand-in; both back: the next try comes 5 min after the first wake and not before; it delivers the warning with the reading and the time of the fall, not of the delivery; the push says `battery_low`; that wake is short again |
| E | the switch off; asleep; 12.2 V, then 11.7 V past the protection's time | no wake at either; back by voltage: the note was written without a wake; `battery_protect` goes out now, once, marked `"recovered":true`, with the time it happened; no `battery_low` at all |
| R | the supply and the settings as found (one restart) | the settings read back the same; no reset of the unit's own; no E line of `sleep_manager`, `event_manager`, `ha_webhooks`, `mqtt_manager`; the stack of `sleep_state` keeps 512 bytes (the note's NVS write and the hooks run on it); the heap floor |

## Records

**2026-12-10, bench DUT 14c19f457fd9, on the ECU sim v2 supply (v1.00-30), 13.50 V as found, its MQTT on the Pi's broker, Home Assistant = the stand-in on the Pi.**

- **Runs by leg while the change was built** (`sleep_alert_bench.py --only <legs>` by hand through the tunnel, each on the build of its hour; their logs were kept in the session's scratch folder only):
  - 15:28, leg A: every check of the leg green (the warning 60 s after the step, the push 0 s after the message). Red: the bench's own count of restarts (a planned restart it had not counted), fixed in the bench.
  - 15:43, legs B and C: green but for C10. The bench read the log after the last wake, and by then the ring had rolled past everything the unit wrote asleep. The ring is read during each wake since.
  - 16:06, legs D and E: `SLEEP ALERT PARTIAL PASS`, 23 checks.
  - 17:12, legs A, B and C on a build with a stack probe (elf `92fc4627dd64e52f`): three checks red. C10 again, in its new form: `a short wake to send, asked by battery` was on the console and not in the ring, at both wakes. The line is written right before the wake's restart, and the restart took the log task's queue with it; every wake's restart waited 20 ms from then on (replaced the same evening by the restart tracker's wait for the log: [logrestart.md](logrestart.md)). P4 and A3b: the stand-in on the Pi logged a fixed list of status keys, without the two new ones (`wake_rig.py`), the list was extended. The same run gave the stack figures of the sleeping task boot by boot (sleep_manager's README, Footprint).
- **Green, the whole stage on the final build** (elf `a0809c2be73b307d`: `dev-v6` @ `a1212fe` + this change, by upload), 18:12: `SLEEP ALERT PASS`, 2182.6 s, 52 checks (`test-reports/2026-12-10_1812_sleepalert.md`).
  - P: the switch off as shipped; the unit carried the record of an earlier run's warning (11.76 V), and the first push had it.
  - A: `battery_low` on the broker 60 s after the step to 12.2 V (`{"event": "battery_low", "voltage": 12.28, "level": 12.5, "ts": "2026-12-10T07:14:33Z"}`); the push said so 0 s after the message and carried the record (12.29 V and the time); one message while the battery stayed there; over at 12.9 V with the record kept; the next fall told again.
  - B: asleep, the unit woke 62 s after the step, awake 12 s; the warning once on the broker; `online` then `offline` on the status topic; the pushes `battery_low` with `short_wake`, then `sleeping`; one wake for the fall.
  - C: at 11.7 V no wake until 302 s after the step, then one, awake 12 s: `battery_protect` with 11.75 V and the level 11.9, no second `battery_low`; no further wake in 465 s; 14.0 V brought it back as `power_wake`; the note closed, counted once; both wakes `alert_wake` in the history; every line of C10 in the log; the next push said the protection was over.
  - D: with the stand-in down and the broker frozen the wake lasted 56 s and nothing reached the stand-in; the next try came 356 s after the first wake, awake 12 s, and delivered the warning with the time of the fall (`07:32:08Z`, the second before the first wake began), the push `battery_low`.
  - E: the switch off: no wake at 12.2 V, none at 11.7 V past the protection's time; back by voltage the note had been written without a wake (counted once more), and `battery_protect` went out then, once, with `"recovered": true` and the time it had happened; no `battery_low`.
  - Ten planned restarts, no reset of the unit's own (`unexpected_resets` stayed at 1: the reset forced with a test build at 16:53, battery_monitor's README), no E line, stack headroom of the last boot `sleep_state` 1,768 bytes, heap floor 43.3 KB, the settings and the supply as found.

**2026-12-18 08:30, the plain build of the sources of 6.0.0-beta.19 (elf `2c61cd2f5532b3e0`), in the sweep before the release:** `SLEEP ALERT FAIL`, 2182.9 s, 51 checks green, one red: C10 (`test-reports/2026-12-18_0830_sleepalert.md`). One line of its six was missing, `short wake over ... (all sent)`: it had left the log ring of 16 KB. A start logs about 16.7 KB now (15.8 KB at 6.0.0-beta.18), so the ring read during a wake no longer reaches back into the start before it. Every alert arrived. A limit of the bench, not of the alert. Open: the bench reads that line during the wake it belongs to, and the ring may grow (external RAM).

## Traps

- **The level is staged at 12.5 V**, not the 12.1 V it ships with: a step to 12.2 V is then a fall, 12.9 V is recovered (0.3 V above the level and still under the wake voltage), and the supply never has to sit close to the floor outside leg C.
- **The record of the last warning lives in RTC memory.** It comes through restarts and wakes, not through a power cut. A unit that has had power since an earlier run carries that run's record in its first push: P4 asks for the two keys, not for zeros.
- **The times are the unit's.** `ts` and `battery_low_last_time` are compared with the PC's clock within 180 s; the unit's clock follows the Pi (`logclock`'s restore). A unit whose clock was never set sends `ts` "" and the time 0, and fills them in once it has one.
- **Leg D freezes the broker with `SIGSTOP`** (its sockets stay open, so the unit's connect hangs as it does behind a dead uplink) and needs `sudo -n` on the Pi. A run that is cut there leaves the broker stopped: `sudo pkill -CONT mosquitto` on the Pi.
- **The log ring is read during the wake** (two boots later the ring of 16 KB has rolled past the lines the unit wrote asleep). The line that names who asked for a wake (`a short wake to send, ..., asked by battery`) is the last one before the wake's restart: it is in the ring only because the restart waits for the log task first (on 2026-12-10 a wait of 20 ms in the sleep manager, `SM_LOG_MOMENT_MS`; since the same evening `log_manager_flush()` in `restart_tracker_restart()`, for every planned restart: [logrestart.md](logrestart.md)). C10 is the check that turns red without it.
- **A reset of the unit's own turns the checks of the leg it falls in red in a way that looks like a logic fault** (a wake too many, `alert_wake` where `power_wake` was due). Read `no_unexpected_reset` first.
