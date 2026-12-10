# Home Assistant and the sleep requests

Command: `.\test.ps1 hasleep -DriveArgs '--integration <folder with manifest.json>'` (= `python tools\testbench\ha\ha_sleep_bench.py --dut localhost:18088 --dut-ip <the unit on the bench AP> --pi rpi001 [--integration <folder>] [--ha-install fresh|bench] [--keep-ha]`; the stage opens the tunnel through rpi001 for the web API).

Needs: the unit on the bench AP through rpi001 and on ECU sim v2's supply (`lib/bench_psu.py`) + a Home Assistant on rpi001 (`ha-fresh`, the 2026.11 one, by default; the bench starts it when it is not running and stops it again). Prints `HA SLEEP PASS`, about 6 min, two planned restarts of the unit (the staged sleep delay and the settings as found; none when the unit already had the delay) and three wakes (one by voltage, two at their wake time). No PCAN, no console.

The index row and the other stages: [../TESTING.md](../TESTING.md). The firmware's side, with the bench as the client: [sleepapi.md](sleepapi.md). The integration's own suite: `tests/test_sleep_requests.py` in the ha-wican repository (37 tests over its device simulator).

## What it answers

Whether a real Home Assistant, running the integration under test, can keep the real unit awake, put it to sleep, put it to sleep with a wake time, and shows that the unit sleeps at the moment it does (Ali, 2026-12-01).

The integration's suite runs against a simulator that was written from the firmware's documents. This stage is the two real ends together, which is where a first setup differs from the simulator (the rule since the app token work of 2026-11-29: a change to the integration that touches setup, registration or pushes is played on a real Home Assistant with the real unit).

## What it covers

"Asleep" on the unit's side is the supply current at its pin (under 15 mA, held for a second), as in `sleepapi`. Home Assistant's side is read over its REST and WebSocket API: the entities of the entry from the entity registry (by their unique ids), their states, and the integration's lines in `home-assistant.log`.

| Check | What is asserted |
|---|---|
| `p0` | the unit has the sleep requests, the supply answers, the integration on the Pi has `sleep.py`, Home Assistant answers |
| `p1` | a 1 min sleep delay staged; the unit added through the config flow; the Keep awake switch, the Sleep now button and the Sleep state sensor exist (the sensor comes with the first push); `awake`, the switch off, Connected on. Since 2026-12-10, on a unit and an integration that have the battery alerts (`battery_low_last` on `GET /api/sleep`, `BATTERY_LOW_KEY` in the integration's `const.py`): the four entities that come with the first push are there, Battery low and Battery protection say what the unit says, and the two records ("Battery protection last acted", "Battery low last warned") carry the unit's times, `unknown` for a time of 0. With an older unit or integration the run says that it did not check them |
| `p2` | the switch on: the unit's own `GET /api/sleep` shows a lease of 840 to 900 s by `Home Assistant`; 75 s at 12.5 V the unit is awake with the delay over, and the car is still polled (AutoPID's stats: answered requests in 5 s, `paused_voltage` false, the unit's `keep_awake_poll` and the switch's `polling` attribute true; not checked on a unit whose AutoPID asks nothing); the sensor says `countdown` with the cause `delay` and `kept_awake_until` |
| `p3` | the switch off: the unit asleep within 30 s; the sensor `asleep` and Connected off within 20 s of that (the staleness check alone would take two minutes or more); one info line `went to sleep (delay)` in Home Assistant's log; no line at warning or error from the integration since the unit was added |
| `p4` | 14.0 V: the unit back, the sensor `awake`, Connected on |
| `p5` | `wican.sleep` with `wake_after` 45 s at 14 V: taken, the unit asleep; the sensor `asleep` with the cause `request` and `wakes_at`; the unit answers again by itself 45 to 115 s after the action, restart reason `timer_wake`; `awake` again |
| `p6` | the Sleep now button at 14 V: refused, the unit awake, and the error Home Assistant gives says that the battery is not under the wake-up voltage (the translated message, or its key `sleep_needs_wake_time`) |
| `p7` | the unit put to sleep for 40 s, the switch turned on while it sleeps: no error, the switch on; after the wake the unit's `GET /api/sleep` shows the lease by `Home Assistant`; the switch off ends it |
| `p8` | the entry removed; the unit's settings and webhook as found; nothing kept awake and nothing pending on the unit; no E line in its ring; no unexpected reset; the supply as found; Home Assistant stopped when the run started it and its installed integration back in place |

## Records

Newest first.

**2026-12-10 19:06, the battery alerts in Home Assistant: `HA SLEEP PASS`, 32 checks, 0 failed, 363 s.** Bench unit `14c19f457fd9` on the build with the battery alerts and the rules while asleep (elf `a0809c2be73b307d`, uncommitted), Home Assistant 2026.11.2 (`ha-fresh`, started by the run), the integration's working tree of `meatpi-multi-device` with the two binary sensors and the two records (uncommitted, given with `--integration`, 36 files, the same bytes as the tree on the development machine). The two new checks of `p1`: Battery low and Battery protection are there, both `off` as on the unit; "Battery protection last acted" and "Battery low last warned" carry the unit's own times (the protection that acted at 18:59 in the floor leg of [sleepapi](sleepapi.md), the warning of 18:32 from [sleepalert](sleepalert.md), both stages run before this one). The rest as before: 18 answered requests in 5 s under the lease at 12.5 V, asleep 3 s after the switch off, Home Assistant `asleep` 4 s after the switch, back 9 s after the supply's step, answering again 60 s after `wican.sleep` (`timer_wake`), the lease 897 s by `Home Assistant` after a wake, nothing at warning or error from the integration. Report `test-reports/2026-12-10_1906_hasleep.md`.

**2026-12-01 18:34, the Keep awake switch keeps the car polled: `HA SLEEP PASS`, 30 checks, 0 failed, 352 s.** The firmware and the integration with the polling option of that evening (both uncommitted; Ali: optional, on by default). With the switch on at 12.5 V and the 1 min delay long over: 25 answered requests in 5 s, `paused_voltage` false, the unit's `keep_awake_poll` true and the switch's `polling` attribute true (the new check of `p2`). The rest as before: asleep 3 s after the switch off, Home Assistant `asleep` 4 s after the switch, answering again 59 s after `wican.sleep` (`timer_wake`), the lease 900 s by `Home Assistant` after a wake. Report `test-reports/2026-12-01_1834_hasleep.md`.

**2026-12-01 16:50, the final build of that day (the last push bounded, [sleepapi.md](sleepapi.md)): `HA SLEEP PASS`, 29 checks, 0 failed, 373 s.** The same unit, Home Assistant and integration as the first run. Asleep 3 s after the switch off, Home Assistant `asleep` 4 s after the switch, back 8 s after the rise, asleep 26 s after `wican.sleep`, answering again 59 s after it (`timer_wake`), the lease 898 s by `Home Assistant` after a wake. Since this run the check `[p8] no E line on the device` can see one: the ring keeps the colour codes in front of a line's `E (`, and the first run's match looked for a line that begins with it, so that run's pass on this one check proved nothing. Report `test-reports/2026-12-01_1650_hasleep.md`.

**2026-12-01 15:30, the first run: `HA SLEEP PASS`, 29 checks, 0 failed, 341 s.** Bench unit `14c19f457fd9` on the build with the requests (uncommitted, flashed over serial), Home Assistant 2026.11.2 (`ha-fresh`, started and stopped by the run) with the integration's working tree of that day (`--integration`, the branch `app-tokens` plus the sleep requests, uncommitted). Two planned restarts (the staged delay, the settings as found) and three wakes (one by voltage, two at their wake time), no reset of its own, nothing at warning or error from the integration (the check for an E line on the unit could not see one in this run: the record above). Report `test-reports/2026-12-01_1530_hasleep.md`. The numbers of that run:

| What | Measured |
|---|---|
| `p2` the lease behind the switch | 900 s by `Home Assistant`; 75 s at 12.5 V the unit awake at 56 mA, `sleep_in_s` 825 = `keep_awake_s` 825 |
| `p3` asleep after the switch off (the delay long over) | 3 s |
| `p3` Home Assistant `asleep` and not connected | 4 s after the switch; the log line `went to sleep (delay); it wakes by its battery voltage` |
| `p4` back after the rise to 14.0 V | 10 s |
| `p5` asleep after `wican.sleep` with 45 s at 14.0 V | 26 s (AutoPID polling: the entry waits for the poller) |
| `p5` answering again | 57 s after the action, restart reason `timer_wake` |
| `p6` the button's refusal as Home Assistant gives it | `The device did not go to sleep: its battery is not under the wake-up voltage (the engine is running ...` |
| `p7` the lease after a wake, asked for while the unit slept | 900 s by `Home Assistant`; the switch off: 0 |

## Traps

- **Without `--integration` the stage tests the integration that is installed on the Pi.** `ha-fresh` holds the public release: the stage is red at `p0` there until that release has the sleep requests.
- **`--integration` needs a Home Assistant that is not running.** The copy is swapped in before the start, so the run must be the one that starts it (`sudo -n systemctl stop ha-fresh` on rpi001 first when it runs). The installed copy waits as `custom_components/wican.installed` and is put back in `p8`; a run that died leaves it there, and the next run puts it back before it starts.
- **Home Assistant's access token lasts 30 min.** The run is well under that.
- **The error of a refused action is cut.** The WebSocket helper keeps the first 200 characters of an error; the translated message's first words fit, its last do not. `p6` looks for the beginning of the message, or the translation key.
- **The lease after a wake comes with a push, not at once.** The integration asks the unit for the lease when the unit pushes and its last request is more than 30 s old; `p7` waits up to 90 s.
- **A killed run** leaves the supply where it stood, the entry in Home Assistant and the unit's 1 min delay: by hand, the supply to 14 V, remove the device in Home Assistant, put the settings back (the run prints them as found at `p1`).
