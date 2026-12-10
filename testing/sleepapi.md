# A client's sleep requests: keep awake, sleep now, a wake time

Command: `.\test.ps1 sleepapi` (= `python tools\testbench\sleep\sleep_api_bench.py --dut localhost:18081 --pi rpi001 --pi-ip 10.42.1.1 [--psu auto] [--skip-floor] [--only A,E]`; the stage opens the tunnel through rpi001 for the web API, `-DriveArgs '--skip-floor'` and `-DriveArgs '--only A,E'` pass the bench's own arguments).

Needs: the unit on ECU sim v2's supply (`lib/bench_psu.py`) + rpi001 with python3 and its port 8199 free (the receiver that stands in for Home Assistant, started over ssh). Prints `SLEEP API PASS`, 70 checks, about 16 min, ten planned restarts of the unit (the staged sleep delay, seven wakes, sleep mode off, the settings as found). No PCAN, no console (what the unit said on its way down is read from its log ring after the wake).

The index row and the other stages: [../TESTING.md](../TESTING.md). The sleep ladder itself: [sleep.md](sleep.md). The countdown bar over the mock: [probe_sleep_soon.md](probe_sleep_soon.md). The routes: `components/HTTP_API.md`, section 6e8. The rules: sleep_manager's README, "A client's requests".

## What it answers

Whether an app or Home Assistant can keep the device awake, put it to sleep, put it to sleep with a wake time, and hear from the device that it is going to sleep (Ali, 2026-12-01), on the real unit, with the battery voltage moved by the supply.

Until that day the firmware had one console command that forced a sleep for the bench (`sleep test <secs>`), a hold that only worked once a countdown ran (ten minutes, three per boot) and no word to Home Assistant about a sleep: the integration read it from minutes of silence.

## What it covers

The bench is the client. "Asleep" is read from the supply current at the unit's pin (about 46 mA awake, about 4.5 mA asleep; the gate is 15 mA, held for a second), since a unit that sleeps answers nothing. The receiver on the Pi takes the unit's pushes every 5 s; a push in `changed` mode carries only what changed, so the bench merges them the way the integration does.

| Check | What is asserted |
|---|---|
| `P1` to `P3` | the unit answers and `GET /api/sleep` has `keep_awake_s`; a 1 min sleep delay staged; the receiver registered as the webhook and its first push carries all five sleep keys, `sleep_state: awake` |
| `A1` | at 14.0 V a sleep without a wake time is refused: 409, the answer names `wake_after_s` (Ali: refuse it; nothing would wake the unit on a steady supply) |
| `A2` to `A5` | a wake time under 10 s or over 7 days, a body that is not JSON, a lease without seconds, of 0 s, over 24 h, without a body: 400 each |
| `A6` to `A8` | ending a lease that does not run is a 200; none of the refusals left a countdown or a request; the unit is awake |
| `B1` | a lease of 150 s asked for on a healthy battery: counted, and who asked is kept without the characters that do not belong in JSON (`bench "B" <1>` reads `bench B 1`) |
| `B2`, `B3` | the supply at 12.5 V: the countdown names the lease's end, not the 1 min delay; 75 s in, the delay long over, the unit is awake |
| `B4` | the pushes say so: `awake`, `sleep_cause: delay`, `keep_awake_s` and `sleep_in_s` above 0 |
| `B5`, `B6` | renewed with 20 s the lease is the new, shorter one; it runs out by itself and the unit sleeps then (18 to 55 s after the renewal: the lease, then the way down) |
| `B7` | the last push before the unit went quiet says `sleep_state: sleeping`, cause `delay`, `sleep_in_s` 0 |
| `B8` to `B10` | 14.0 V wakes it (`power_wake`); nothing is kept awake after the wake; the first push of the new boot is a whole one and says `awake` |
| `C1` to `C6` | a lease of 10 min, 72 s under the sleep voltage, then `DELETE`: the lease gone, the delay due, the unit asleep within 30 s, the last push `sleeping`, the wake |
| `D1` to `D6` | Ali: low battery always wins. A lease of an hour at 11.6 V: the countdown names the floor, the lease runs beside it untouched, the unit is awake a minute before the floor's time and asleep at it (the device's own `critical_s`, 300 s, minus 20 to plus 60 s), the last push says `critical` |
| `E1`, `E2` | `POST /api/sleep/now {"wake_after_s":40}` at 14.0 V: 200, `pending: request`, the entry 3 s away or less, the wake time and who asked; a keep-awake in those seconds is refused with `going to sleep` |
| `E3` to `E5` | asleep within 35 s of the request; the last push says `sleeping`, `request`, `wake_after_s: 40`; 25 s after the request the unit is asleep although the supply is above the wake voltage |
| `E6`, `E7` | it answers again by itself, not before grace + wake time and not later than a minute after: a planned `timer_wake` restart, source `sleep_mode` |
| `E8`, `E9` | the first push after the wake says `awake`; the unit's own lines name who asked and the wake |
| `F1` to `F5` | the same sleep with a 15 min wake time: 15 s on at 14.0 V it sleeps, the supply drops to 12.5 V, and the next rise wakes it at once (`power_wake`), 15 min before its timer: the voltage wake was armed by the drop |
| `G1` to `G6` | sleep mode switched off in the settings (one planned restart): nothing counts at 12.5 V; a sleep without a wake time is taken all the same, the unit sleeps, stays asleep, and the rise wakes it |
| `H1` to `H7` | a Home Assistant that answers late: the receiver holds its answer to a `sleeping` push for 9 s (a push's own timeout is 6 s). The unit is asleep 9 to 18 s after the request (the grace, the push's 6 s, the stops; 6 to 8 s when the answer comes at once), the push reached the receiver, the unit stays asleep when the late answer comes, and its own log of the way down (the ring, read after the wake) has one W line `webhook POST failed` with the reason, no E line and no `the last push was not over`; the rise wakes it and the next push is taken |
| `I1` to `I5` | a keep-awake keeps the car polled (Ali: "optional, on by default"). At 12.5 V with no lease AutoPID's own stats read `paused_voltage` and no answered request in 5 s; with a lease that says nothing about polling `keep_awake_poll` is true and the requests go on (3 or more in 5 s); the same lease with `"poll":false` keeps the unit awake and the requests paused; asked for again they go on, and they stop when the lease is ended; a `poll` that is not true or false is a 400 and sets no lease. Skipped on a unit whose AutoPID asks nothing at 14 V |
| `R1` to `R5` | the settings and the webhook as found, only the planned restarts and no reset of its own, no E line in any boot of the run, the receiver answered every time it was read |

## Records

Newest first.

**2026-12-10 18:49, the regression run on the build with the battery alerts and the rules while asleep (elf `a0809c2be73b307d`, uncommitted): `SLEEP API PASS`, 70 checks, 0 failed, 956 s, ten planned restarts, no reset of its own, no E line, the receiver answered every read.** No check of the stage changed. The sleep manager under it did: a short wake, the wake requests of rules, the battery alerts (off as shipped, so no wake of theirs in this run), and a battery reading that waits for a nap's entry. The protection acted in the floor leg (18:59:42) and wrote its note; Home Assistant showed that time in the run of [hasleep](hasleep.md) that followed. Report `test-reports/2026-12-10_1849_sleepapi.md`.

**2026-12-01 18:18, a keep-awake keeps the car polled (leg I, new): `SLEEP API PASS`, 70 checks, 0 failed, 953 s, ten planned restarts, no reset of its own, no E line, the receiver answered every read.** What led to it: asked whether an automation can keep WiCAN awake while the car charges, the bench was put to 12.5 V under a lease on the build of that afternoon: the unit stayed awake, AutoPID read `paused_voltage: true` and its count of answered requests stood still for 20 s. Awake, and no values. Ali's choice: a keep-awake keeps the car polled, optional, on by default. Leg I on the build with it: no lease, 0 answers in 5 s; a lease, 14 in 5 s; `"poll":false`, 0 in 5 s with 90 s of lease left; asked for again, 12 in 4 s; ended, 0 in 5 s. The legs before it read as in the run of 16:35 (`C4` 2 s, `B6` 23 s, `D4` 304 s, `E3` 26 s, `G3` 6 s, `H2` 12 s): a lease that polls does not make the way down longer, the pause is back within the poller's next pass. Report `test-reports/2026-12-01_1818_sleepapi.md`.

**2026-12-01 16:35, the final build of that day (the last push bounded, see the record below): `SLEEP API PASS`, 65 checks, 0 failed, 899 s, ten planned restarts, no reset of its own, no E line in any boot, the receiver answered every read.** `B2` 148 s, `B6` 23 s, `C4` 3 s, `D4` 307 s, `E3` 26 s, `E6` 50 s, `F5` 9 s after the rise, `G3` 6 s, and leg H: asleep 12 s after the request with the answer held back 9 s, the way down's one line `W ha_webhooks: webhook POST failed: http=-1 (1 no_reply [no status])`. Report `test-reports/2026-12-01_1635_sleepapi.md`.

**2026-12-01 15:53, a full run with two red checks, and what came out of looking into them: a defect of the firmware and two of the bench.** `G4` read `0 pushes` with an empty merged status, and `R3` counted 3 E lines. An empty merged status cannot come from the unit: the bench merges every push since its start. The receiver did not answer the bench at that moment, and the bench read that as "no posts". Leg G alone, run right after, passed (13 checks), so the run could not be repeated on demand; the unit's log of it was gone. What was established by playing the suspected case on purpose:

- **The firmware (fixed).** A receiver that held back its answer to the last push for 8 s: `W ha_webhooks: the last push was not over after 3000 ms`, the way down went on, and the radios stopped under the open request: `E transport_base: tcp_read error, errno=Software caused connection abort`. One E line of IDF's at every sleep entry whose last push Home Assistant answers late or not at all, which is the normal case of a car away from home with a network (a LAN address that nothing answers). A push that simply runs into its own timeout prints no E line (three in a row, awake: the E count stayed 0). So the push that the entry asks for now gets what is left of the entry's wait (`HA_WEBHOOKS_FLUSH_MS`, 7 s; 6 s for the push) and ends by itself, an address is not tried with less than 300 ms left, and with no network nothing is waited for (by the code, the poster's lap waited up to 3 s for a network before: as long as the old wait). Leg H is the late answer.
- **By hand, with no network** (the bench access point off, `sleep now 30` typed on the console, a webhook set): `wifi_manager: stopped` 20.5 s behind `entering sleep` (the 20 s for the poller and nothing for the push), no line of `ha_webhooks` and no E line in the way down, the wake at its time (`timer_wake`).
- **The bench's receiver (fixed).** It served one connection at a time and waited for it without a limit: one client that connected and sent half a request, or nothing, held it for good; the unit's pushes then failed and the bench's reads came back empty. It has a thread per connection and a 20 s read timeout now (`ha_webhook_gate_bench.py`, used by other stages too).
- **The bench's reading (fixed).** A read the receiver does not answer is counted and the last list stands in (`R5`), so "no answer" no longer reads as "no posts".

What is NOT established: which connection held the receiver in that run, and where its 3 E lines came from (a failed connect prints three of IDF's).

**2026-12-01, the build with the requests (uncommitted, flashed over serial), bench unit `14c19f457fd9`: `SLEEP API PASS`, 57 checks, 0 failed, 835 s, nine planned restarts (the staged delay, six wakes, sleep mode off, the settings as found), no reset of its own, no E line in any boot.** The numbers of that run:

| What | Measured |
|---|---|
| awake / asleep at the pin | 46 mA / 4.1 to 4.6 mA |
| `B2` the countdown under a 150 s lease | 148 s (the lease's end), not the 1 min delay |
| `B6` asleep after a lease renewed to 20 s ran out | 23 s after the renewal |
| `C4` asleep after `DELETE` (the delay long over) | 3 s |
| `D4` asleep under an hour's lease at 11.6 V | 304 s after the supply step (the floor: 300 s) |
| `E3` asleep after `POST /api/sleep/now` at 14.0 V | 26 s (AutoPID polling: the entry waits for the poller) |
| `E6` answering again, wake time 40 s | 50 s after the request, restart reason `timer_wake` |
| `F5` the rise after a drop, 15 min wake time | back 9 s after the rise, 63 s after the request, `power_wake` |
| `G3` asleep with sleep mode off, at 12.5 V | 6 s (the poller is paused under the sleep voltage) |

**The run before it on the same day (the first full one): 57 checks, 5 failed, all five on the pushes, and two different things behind them.** Four were the bench's: it merged only the pushes of a leg, and a push in `changed` mode does not repeat `sleep_cause` or `wake_after_s` when they did not change in that leg (the first trap below). The fifth was the firmware's: at the critical floor's entry the last push still said `keep_awake_s: 3300`, a lease that was over. The floor's trip and the boot-loop guard set the state themselves and did not end the lease as the ladder's entry and a requested sleep do; both call `sm_keep_end()` since, and `last_push` holds `keep_awake_s == 0` in every leg. A third change came out of reading that run: `sleep_state` goes into EVERY push (the identity overlay of `ha_webhooks_payload.c`), because a regular push and the entry's last push can both fall into the entry, and the second would not repeat an unchanged `sleeping`.

**The first run of all (legs A and E only, `-DriveArgs '--only A,E'`): `SLEEP API PASS`, 24 checks, 117 s.**

## Traps

- **The 15 s boot grace.** The sleep task arms 15 s after a boot; a request made earlier is taken and waits. Every leg starts with the unit up for 25 s (`Rig.ready()`), or the "asleep within seconds" checks measure the grace.
- **The way down takes up to half a minute with AutoPID on.** The entry sequence waits for the poller to go idle (20 s at most), then the last push, then the ordered stops. `E3` on the bench unit: 26 s from the request to the supply current falling.
- **A push in `changed` mode repeats nothing.** The last push carries `sleep_state: sleeping` and `sleep_in_s: 0`; a `sleep_cause` that was already `delay` in the pushes before is not in it. Judge the merged status, and the last push only for what changed in it.
- **The first push of a boot may arrive before the unit answers its web API.** The bench counts the receiver's posts when the unit goes quiet (`Rig.n_asleep`), not after the wake.
- **`DELETE` and the state task race by design.** After the `DELETE` in leg C the answer says the delay is due, or, when the task took the entry in the same second, that the state is `sleeping`. Both are right.
- **Under the floor the supply current gate still holds.** At 11.6 V the awake current is a little higher than at 14 V; the gate is half the awake current measured at the start, 15 mA at most.
- **Leg I needs a car that answers.** It reads AutoPID's `polls_ok` and `paused_voltage` (`GET /api/autopid`, `stats`), so the simulator has to answer the unit's rows; with AutoPID off, or nothing on the bus, the leg says so and is skipped.
- **A late answer is not an error.** With the answer held back the unit prints `W webhook POST failed ... no_reply` in its way down. That line is wanted in leg H and would be a finding in any other leg.
- **The ring is read right after the wake.** Leg H judges the way down from `GET /api/logs/ring` of the next boot, which keeps the lines of the boot before for a while; a read that comes late no longer holds them, and the check then fails by saying so.
- **A killed run leaves the test state.** The supply may stand at 12.5 V or 11.6 V with the unit asleep, the 1 min delay staged and the receiver registered as the webhook. By hand: the supply to 14 V, wait for the unit, `PUT` the settings back (the bench prints them as found at its start) and `POST /api/settings/submit`.
