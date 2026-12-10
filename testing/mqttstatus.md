# The MQTT status topic when the unit ends its broker session itself

Command: `.\test.ps1 mqttstatus` (= `python tools\testbench\sleep\mqtt_status_bench.py --dut localhost:18081 --pi rpi001 [--psu auto]`; the stage opens the tunnel through rpi001 for the web API).

Needs: the unit on ECU sim v2's supply (`lib/bench_psu.py`) + rpi001 with mosquitto, its clients and `sudo -n` (the broker the unit's `mqtt_manager` already points at, which must be enabled). Prints `MQTT STATUS PASS`, 30 checks, about 2.5 min, four planned restarts of the unit (the staged sleep delay, the wake, the frozen broker, the settings as found). No PCAN, no console.

The index row and the other stages: [../TESTING.md](../TESTING.md). The quiet restart this builds on: [restart_mqtt_quiet_bench.md](restart_mqtt_quiet_bench.md). The sleep entry itself: [sleep.md](sleep.md).

## What it answers

Whether the status topic `<prefix>/status` says `offline` when the unit goes to sleep or restarts on purpose, and `online` again when it is back.

GitHub issue 1111 (6.0.0-beta.16): "The mqtt status is always online, even when the device goes to sleep". The topic holds a retained `{"status": "online"}` from every connect, and the session's last will is a retained `{"status": "offline"}`. A broker publishes a will only for a session that died: one the client ends with a DISCONNECT packet has its will thrown away (MQTT 3.1.1, 3.14.4). `mqtt_manager_stop()` ended the session that way, in the sleep entry's teardown and, since the pre-restart hook of 2026-10-27, before every planned restart. So nothing ever said `offline`. The 4.x firmware never said DISCONNECT: WiFi went down under its client, and the broker published the will 1.5 keepalives (45 s) later.

Since 2026-11-30 `mqtt_manager_stop()` publishes the retained `offline` itself first, at QoS 1, waits up to 2 s for the broker's acknowledgement of that message, and stops the client then (the component's README, "The status topic when the device ends the session itself").

## What it covers

A collector (`mosquitto_sub` on the Pi) stays on the topic for the whole run; "a new client" is a second `mosquitto_sub` that connects, takes the retained message and leaves, which is what a dashboard opened at that moment is handed.

| Check | What is asserted |
|---|---|
| `P1` to `P3` | the unit answers, its broker session is up, the collector runs |
| `A1 awake: a new client reads the retained online` | the starting point |
| `B1`, `B2` a planned restart | the settings submit that stages a 1 min sleep delay (or `POST /api/restart` when the unit already has it): `offline` on the topic first, `online` once the unit is back |
| `C0 the unit is asleep by its supply current` | the supply at 12.5 V, the unit's own current at the pin under 15 mA (awake about 46 mA, asleep about 4.5 mA) |
| `C1 offline on the topic by the sleep entry` | the collector has an `offline` between the supply step and 5 s after the current fell |
| `C2 asleep: a new client reads the retained offline` | 8 s into the sleep. When `C1` or `C2` fails the bench waits out the will's time (1.5 keepalives) and 30 s more, and prints what the topic holds then |
| `C3 the unit is still asleep` | the `offline` belongs to a sleeping unit |
| `D0`, `D1` the wake | 14.0 V, the unit back, the newest restart record a planned `power_wake` |
| `D3`, `D4` | `online` on the topic after the wake, and retained for a new client |
| `D5 no E line between the sleep entry and the wake` | the ring log from `entering sleep` to `waking by reboot` |
| `D6 the unit's own word` | `mqtt_manager: status offline (acknowledged by the broker in N ms)` in that stretch of the ring |
| `E1` to `E5` a broker that does not answer | mosquitto frozen on the Pi for 7 s (`kill -STOP`; the same shell thaws it), a planned restart inside that time: the unit's W line `the broker did not acknowledge "offline" in 2000 ms`, 2.5 to 4.5 s from the request to `stopped before the restart` (about 1 s with a broker that answers), no E line around the restart, and the message the unit wrote is the first thing the thawed broker hands out (`offline`, then `online`) |
| `R1` to `R3` | settings back as found, only the planned restarts, no new E line in any boot of the run |
| `R5`, `R6` | the restart of the restore says `offline` then `online` once more |

The bench also prints the broker's own last four log lines about the unit's client (`sudo -n tail` of `/var/log/mosquitto/mosquitto.log`) after legs B and C.

## What it does not cover

- A session that dies inside the 2 s wait (the unit's third end, a W line and the broker's will): the rule for it is in the host suite (`mm_bye_step()`, `test_bye_waits_for_its_own_ack`), the event that feeds it is not provoked here.
- A TLS broker, a broker on the internet (the acknowledgement takes a round trip to it; the wait is 2 s).
- A unit whose uplink goes away (the link task stops the client there and says nothing: the broker publishes the will when the keepalive runs out), a crash, a power cut.
- A unit with `connect_on` = `wifi` whose station leaves while the broker stays reachable another way (USB Ethernet): the link task's stop sends a DISCONNECT there too and says nothing first. Not reproduced, not changed.

## Records

**2026-11-30 09:53, bench unit 14c19f457fd9 on the RELEASED 6.0.0-beta.16 image (`v6.0.0p-beta.16`, elf `b315b6e172e095c8`), default sleep settings, the bench by hand through a tunnel: `MQTT STATUS FAIL`, 6 of 23 checks** (the bench had no leg E and no `D6` yet; log `test-reports/logs/2026-11-30_0953_mqttstatus_red_beta16/mqttstatus.log`).

| Check | Result |
|---|---|
| `B1 offline at a planned restart` | FAIL: the topic said `online` only (8.4 s after the request) |
| `C0` asleep | PASS: 46 mA awake, 4.5 mA 65 s after the supply step |
| `C1 offline by the sleep entry` | FAIL: the topic said nothing |
| `C2 asleep: a new client reads the retained offline` | FAIL: `online` |
| the wait behind it | 75 s after the entry (the will's time is 45 s) the topic still held `online`, the unit at 4.4 mA |
| the broker's log at the entry | `Client wican_14c19f457fd9 disconnected.`, mosquitto's line for a DISCONNECT packet (a session that dies reads `has exceeded timeout` or `closed its connection`) |
| `D0` to `D5`, `R1` to `R3` | PASS: `power_wake`, `online` again, no E line, settings as found |
| the restart of the restore | FAIL: `online` only |

**2026-11-30 10:07, the same unit, the build with the fix (`v6.0.0p-beta.16-2-gb9418e5-dirty`, image sha256 `56dc63e8...5e4e9f`, elf `81d13b37b9d929c0`, by upload): `MQTT STATUS PASS`, 24 checks, 124 s** (`test-reports/2026-11-30_1007_mqttstatus.md`; before leg E). `offline` 1.3 s after the request of a planned restart and `online` at 8.3 s; at the sleep entry `offline` 2.0 s before the supply current fell, a new client read `offline` from the sleeping unit (4.5 mA), `online` after the `power_wake`; the unit's line `status offline (acknowledged by the broker in 6 ms)`.

**2026-11-30 10:11, the same unit and build, with leg E: `MQTT STATUS PASS`, 30 checks, 151 s** (`test-reports/2026-11-30_1011_mqttstatus.md`).

| Leg | Figures |
|---|---|
| B, a planned restart | `offline` 1.5 s after the request, `online` at 8.5 s |
| C, the sleep entry | asleep 65 s after the supply step (46 mA to 4.4 mA), `offline` 2.1 s before the current fell, retained `offline` for a new client |
| D, the wake | back 8 s after the supply step, `power_wake`, `online`, no E line, `status offline (acknowledged by the broker in 12 ms)` |
| E, the broker frozen | `W ... the broker did not acknowledge "offline" in 2000 ms: the status topic may keep "online"`, 3.1 s from the request to `stopped before the restart`, no E line; `offline` reached the topic 7.0 s after the request (the thaw) and `online` at 9.9 s |
| R | settings as found, 4 planned restarts (boot 6 to 10), 0 unexpected, 0 E lines; `offline` at 1.3 s, `online` at 8.3 s |

**2026-11-30 10:36, the same unit, the final image (sha256 `9e33ca73...ecc100`, elf `ae32f09d199b0212`): `MQTT STATUS PASS`, 30 checks, 151 s** (`test-reports/2026-11-30_1036_mqttstatus.md`). Two small changes separate it from the 10:11 build: the topic's name sits in PSRAM, and a publish the library does not take has a W line of its own. B: `offline` at 1.3 s, `online` at 8.4 s. C: asleep 65 s after the supply step (47 mA to 4.7 mA), `offline` 2.0 s before the current fell, retained `offline` for a new client. D: back after 9 s, `power_wake`, `status offline (acknowledged by the broker in 8 ms)`, no E line. E: the W line, 3.6 s from the request to `stopped before the restart`, `offline` at 7.0 s and `online` at 10.4 s. R: settings as found, 4 planned restarts, 0 unexpected, 0 E lines. `restart_mqtt_quiet_bench.py --restarts 2` right behind it: PASS, acknowledged in 5 ms both times. The host suite on those sources at 10:35: 15 tests.

**2026-11-30 10:14 to 10:33, the sleep bench as the regression run (`.\test.ps1 sleep`, on the 10:11 build): `SLEEP BENCH PASS`, 65 checks, 0 console E lines** ([sleep.md](sleep.md)).

**2026-11-30 10:56, one restart this page does not explain.** The unit was taken from the final image back to the released 6.0.0-beta.16 image by upload (`POST /api/ota/upload`), and the released image recorded its first start as `wdt` (the RTC watchdog), `unexpected_resets` 1, no crash note. The broker's log has that session closed by a DISCONNECT and the unit back 8 s later, where every other restart of the day took 7 s. So the code of this change had run to its end, and the restart behind it needed the one-second watchdog that IDF arms in `esp_restart_noos()`. It did not come again: 74 further swaps of the two images by upload, 37 of them out of the final image, were plain software restarts (`reset=software`, 0 unexpected). Six of them repeated what could be named of that restart's conditions (a boot behind a settings submit, 12 s, `GET /api/obd_chip/report`, then the upload). Sixty ran as one soak with the console captured: 60 boots `reset=software`, no crash line, 0 E lines, `offline` acknowledged in 5 to 25 ms (median 5) at each of the 30 restarts out of the final image. What was particular to the one: it was the first restart behind an hour of K-line requests through the ELM327 port, with Automate switched on again 70 s before. Nothing measured ties it to this change, and nothing rules a rare fault of the restart path out (logs, local only: `test-reports/logs/2026-11-30_1123_ota_swap_soak/`, with the loop `ota_loop.py`).

**2026-11-30 about 10:10, the 10:11 build, `restart_mqtt_quiet_bench.py --restarts 2`: `RESTART MQTT QUIET PASS`.** The lines before each restart marker now read `status offline (acknowledged by the broker in 6 ms)` (5 ms at the second), `stopped before the restart`, `restarting:`; no E line, both records planned.

**2026-12-10 19:12, the regression run on the build with the battery alerts and the rules while asleep (elf `a0809c2be73b307d`, uncommitted): `MQTT STATUS PASS`, 30 checks, 152 s** (`test-reports/2026-12-10_1912_mqttstatus.md`). That day's change publishes in new moments (the alerts' own message on `<prefix>/events`, a rule's kept message sent in a short wake) and touched the MQTT manager little (`mqtt_manager_enabled()`, and what its rule action says about the broker link); the status topic behaves as before, `offline` 1.5 s and `online` 8.7 s after the request of the last restart. A short wake's own `online` and `offline` are checked by [sleepalert](sleepalert.md) (B4).

## Traps

- A sleep is asked of the unit by its supply voltage only. The bench stages `sleep_delay_min` 1 (the floor) and waits about 65 s; the entry is read from the supply current, never from the web API, which dies with the unit's WiFi.
- The collector stamps a message with the PC's clock when its line arrives through ssh. The figures above are good to a second, not to a millisecond.
- `%r` of `mosquitto_sub -F` is 1 only for the message a new subscriber is handed from the retained store. A live message published with the retain flag arrives with 0. So "retained" is always read with a new client.
- Leg E freezes the bench's broker for 7 s. The freeze and the thaw are one shell command on the Pi, so a bench that dies in between leaves no frozen broker. Other clients of that broker see a 7 s pause.
- The frozen broker's kernel still takes the unit's bytes, so the publish and the DISCONNECT are written; the broker reads them at the thaw. That is why `E4` passes although the unit never got its acknowledgement, and why the W line says the topic "may" keep `online`.
- The stage takes no console capture: opening the console port can reset the unit, and the port dies in the naps.
