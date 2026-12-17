# A connection that stays open between two pushes

Command: `.\test.ps1 keepopen` = `python tools/testbench/ha/keep_open_bench.py --dut localhost:18086 --pi rpi001 --pi-ip 10.42.1.1 --dut-ip <the unit's address> [--port 8500] [--only k1,k2]` through the runner's tunnel

Needs: the DUT on the bench AP; rpi001 over ssh with `python3`, its `cryptography` and `sudo -n tc` (nine small far ends under `/tmp/wican_keepopen` on ports 8501 to 8509; an ingress qdisc on the interface to the unit; both removed at the end); for w1 and w2 the access point's daemon (`bench_ap_net.sh up`; without it they are skipped and the verdict is PARTIAL); for v1 the WireGuard server `wg-bench` on the Pi

The index row and the other stages: [../TESTING.md](../TESTING.md). The switch on the web page over the mock: `probe_keep_open.mjs` and `probe_destinations.mjs` in `tools/webui_preview`. On the road with an ESPNetLink: the last section.

## What it covers

GitHub issue 1042 (6.0.0-beta.7): a Home Assistant webhook set to one second arrived every 3 to 4 seconds over https. Measured on the bench unit before the change: every 2.9 s (a P-256 certificate under two P-384 authorities, the report's kind), 1.5 s with RSA-2048, 1.05 s over http. Every push opened a connection of its own, the handshake took about 1.9 s, and the poster waited a second after each push.

Since 2026-12-16 the connection stays open between two pushes (`keep_open`: on by default for the webhook, off by default for an HTTP or HTTPS data destination and two of them at most; an interval of 60 s or less). What can go wrong with a connection that is held is the stage's subject: the far ends are the bench's own, one per way a server or the network between can treat it, and each logs every push with the connection it came on and a print of its body. So a push that got lost, came twice or opened a connection shows.

| Leg | The far end, or what happens | Expected |
|---|---|---|
| k1 | http, every second | every 1.000 s, one connection |
| k2 | https, every second | every 1.000 s, one connection |
| k3 | https, every 5 s | every 5.000 s, one connection |
| k4 | a reply with a body, chunked | as k2 |
| k5 | closes a connection that is idle for 0.6 s | a connection for each push, none lost, none sent twice, the pause of a second after each as before the change |
| k6 | says `Connection: close` | the same |
| k7 | takes every fifth request and closes without an answer | that push goes out again at once on a new connection; no failure; its body arrives twice |
| k8 | answers after 3.5 s now and then | waited for, not sent twice |
| k9 | the network forgets the connection (`tc` on the Pi drops its packets, the server keeps running) | the push goes out again on a new connection within its 6 s; no failure |
| k10 | nothing gets through for 12 s | one to three failures, then every second again |
| k11 | two addresses, the first one refuses | the second one's connection stays open although the first is tried before every push |
| k12 | another address; the certificate set's CA replaced while a push is under way; the webhook deleted | the old connection closes each time, the next push verifies the server with the new CA |
| k13 | the network forgets every connection | after two in a row none is held for 30 s, then for twice as long each time the next one is dead too (ten minutes at most): two or three pushes sent again in the minute, not one each |
| k14 | the interval goes from 1 s to 60 s while the connection is open | the task of the pushes rests until the next one: its CPU time |
| k15 | every packet to the unit takes 0.95 s (`tc netem` on the Pi), as over an ESPNetLink's LTE | one round trip a push, so about every second; the slow connection is not taken for a dead one: one connection, nothing sent twice |
| k16 | the same, and the network forgets the connection once | one push sent again, none failed: the new connection has the push's whole timeout |
| w1 | the access point goes off for 20 s | back on a new connection, then every second |
| w2 | the access point throws the unit off once | the same |
| v1 | through a WireGuard tunnel: 150 s (past the tunnel's new keys after 120 s), then the tunnel goes down with the WiFi | one connection for the 150 s; after the teardown a new one, then every second |
| d1 | four data destinations every second, three with the switch; then two of them beside the webhook | the first two keep their connection, the third and the one without the switch connect each time; with three https connections open the internal memory is recorded |
| o1 | the switch off | a connection for each push, every 2.9 s; a registration from Home Assistant leaves the switch off |
| t9 | | the settings, the certificate sets, the destinations and the VPN as found |

Also asserted: no reset nobody asked for, no E line of `ha_webhooks`, `http_client_manager`, `data_destinations` and, except in the legs whose address does not answer, of the IDF's HTTP client; the stack headroom of both posters and the internal heap's floor.

## Records

- **Before the change** (2026-12-16 21:00, the bench unit 14c19f457fd9, the same far ends by hand): the median time between two pushes at an interval of one second: http 1.052 s; https 2.916 s with the report's kind of chain, 3.112 s with TLS 1.2, 1.488 s with RSA-2048, 3.175 s with 100 ms of round trip. At 5 and 10 s over https: 4.920 and 9.915 s.
- 2026-12-16 22:31, the first run of the failure legs: the period was right and no push was lost, and five checks were red. What they were, all three in the new code:
  - **Pushes in pairs** (k4, k5, k7, k13). A push that had to open a connection takes 1.9 s, so the next one was late, and the schedule caught up with a third one 0.1 s later. At a server that closes idle connections that went on for good: two pushes 0.1 s apart every three seconds. Now a push that is late by half an interval or more starts a new count, and the count in milliseconds holds only after a push that needed no new connection.
  - **A replaced CA that went unnoticed** (k12, not in every run). The slot took the print of "which certificates" after the reply; a CA replaced while a push was under way was then written on the connection the old one had let in, and that connection stayed in use. Reproduced on purpose (the far end holds a reply back for 3.5 s, the upload comes in between): the leg does it that way since. Now the print is taken once, before the request.
  - **The pause went along to another network** (w1 and w2 after k13, 23:15). What two dead connections teach counts for the network and the address it was learned on now; before, a mobile network that drops connections would have kept the WiFi at home waiting for up to ten minutes.
- 2026-12-17 00:47, found by reading the code again and not by a leg: **the task ran a lap every 20 ms after the interval was made longer** while the connection was open (the wait took the last push's interval, the question "is it due" the new one). Reproduced by k14, written for it: 4,115 us of CPU time in a second between two pushes; with one interval for both 244 us.
- 2026-12-17 00:53 to 01:19, `.\test.ps1 keepopen -DeviceId 14c19f457fd9` on the final code (`test-reports/2026-12-17_0053_keepopen.md`, seven planned restarts): **`KEEP OPEN PASS`**, every check green. https every second: 1.000 s; every 5 s: 5.000 s. k5 and k6 2.92 s, as before the change. k7 seven pushes sent again, none failed. k8 the longest gap 3.578 s, nothing sent twice. k9 the longest gap 4.848 s. k10 one failure, 15.7 s without a push for 12 s without a way through. k14 251 us. w1 two failures, 36.3 s for 20 s without WiFi (27.7 s in the run before: the station's own search for the network); w2 none, 10.9 s. v1 149 pushes on one connection through the tunnel and its new keys, 8.0 s when the tunnel went down. o1 2.894 s. Stack headroom 10,456 B (`ha_webhook`) and 27,876 B (`data_dest`), internal heap floor 40,528 B. The run before it (00:14, without the fix of k14): the same picture, PASS.
- The stages beside it on the same code, 2026-12-17 01:19 to 01:58, all PASS: `pushfail`, `pushreply`, `destrules`, `destnets`, `sleepapi`, `tlsbyip`, `stackaudit`; `tlsout` on the build before it (00:42). `hasleep` PASS at 02:23 with `--integration` (the first try at 01:52 was red at p0: the public release on the Pi has no sleep requests, [hasleep.md](hasleep.md)).
- **A real Home Assistant** (2026.11.2 on the Pi, http, 2026-12-17 02:13, by hand, the unit's own counters): 60 pushes at an interval of one second, 6 at 15 s and 4 at 60 s, each on one connection, none failed. Home Assistant behind a proxy that ends the https is not covered.
- **Internal memory** (2026-12-16 23:33 to 23:55, by hand, the same settings with a connection for each send and with connections that stay open, between two sends every 10 s): https 1,232 B for one connection and 3,612 B for three (PSRAM 36 KB and 109 KB), http 836 B and 2,540 B. A new https connection takes 5.7 KB from its handshake to the end of the first request, as it did before the change.
- **With everything on** (2026-12-17 00:00, Bluetooth, the WireGuard tunnel, the webhook and two destinations every second over https, the unit's https page loaded without a break for 90 s): internal memory free 49,563 B with the connections open and 47,527 B without (Bluetooth profile Lean), 46,363 B and 43,179 B (Full); the lowest point 35,640 B in all four; 131 pushes against 29 in the same time, 126 page requests against 105, nothing failed, no E line.
- **Six hours** (2026-12-17 02:28 to 08:29, by hand on the same image, all over https): the webhook every second 21,632 pushes, a destination every second 21,633 sends, a destination every 30 s 722, **each on one connection from the first to the last, none failed, none sent twice**. Mean 1.000 s, 1.000 s and 30.0 s, the longest gap 1.157 s, 1.170 s and 30.138 s. Internal memory free 77,403 B in the first hour and in the last, its floor 40,912 B, the largest block 31,744 B throughout; no reset but the two planned ones, no E line.
- **2026-12-17, the changes for LTE** (what was wrong: the last section). k15 and k16 on the code before them (10:29): **FAIL**, every 2.019 s, a live connection taken for a dead one and a push twice; with them every 1.019 s on one connection, nothing twice. 13:55 to 14:23, `.\test.ps1 keepopen -DeviceId 14c19f457fd9` on the final code: **`KEEP OPEN PASS`**, every check green. https 1.000 s; k9 the longest gap 4.823 s; k13 three pushes sent again in the minute (two, a pause of 30 s, the trial after it); k14 227 us; k15 1.023 s; k16 7.842 s, none failed; w1 30.5 s, w2 10.1 s, v1 149 on one connection and 12.1 s when the tunnel went down; o1 2.881 s. With three https connections open 77,535 B of internal memory free, the floor of the run 40,568 B. Beside it, 14:24 to 15:09, all PASS: `pushfail`, `pushreply`, `destrules`, `destnets`, `tlsout`, `tlsbyip`, `sleepapi`, `hasleep` (with `--integration`), `stackaudit`. The six hours above ran on the code before these changes.
- **2026-12-18 05:07, the build of 6.0.0-beta.19 with an ESPNetLink with LTE plugged into the unit: FAIL at w1, v1 and the E lines, every other check green**; 06:24, the legs w1 and v1 alone with the unit's USB role on `device` (no dongle): both green. The unit goes over to LTE when the home network is away, and the bench's far ends are on the home network: w1 four failed pushes (three are allowed) with a gap of 33.2 s, v1 one connection more (three) with none failed and a shorter gap (8.4 s against 12.1 s), and one E line of the IDF for an address that cannot be reached that way. Without the dongle: w1 one failed and 29.8 s, v1 two connections and 12.1 s. **Run the stage with no dongle on the unit, or with the USB role on `device`.** The way with the dongle has its own bench (below).
- Beside it: `.\test.ps1 host http_client_manager` 17 tests, `host ha_webhooks` 17, `host data_destinations` 33 ([host.md](host.md)); `probe_keep_open.mjs`, `probe_destinations.mjs`, `probe_automate.mjs` and `probe_push_reason.mjs` PASS.

## Traps

- **The body says whether a push came twice.** Two pushes less than a second apart can carry the same body (the times in it count seconds), and then look like one sent twice. The first version of the schedule did send two that close together (above), so a `twice` above `resent` points at the schedule, not at the connection.
- **The network that forgets** is `tc` with a drop filter for the one connection (the unit's address and port). It acts on what the unit sends; the far end hears nothing and keeps its side. A filter stays until the leg removes the qdisc.
- **k10 and k11 print E lines of the IDF** (`HTTP_CLIENT: Connection failed`, `transport_base: ...`) for an address that does not answer, as every firmware did. The bench leaves them out for those legs only.
- **The access point gone (w1) costs up to three failures**: it sends no goodbye, and the station notices after some seconds.
- **The run can leave the fault `flash_churn`** (2026-12-18: "erases rising 10x60s (now 57)", twelve minutes into the run): the bench stores a new webhook for every leg, about one a minute, and ten minutes in a row with an erase are what the firmware's flash watch reports. The unit at rest erases nothing (4 erases after one minute and after five). The fault stays until it is cleared and makes stages red that want none (`groupdefault`, `connections`, `crashnote`): `POST /api/faults/clear`.
- **`-DeviceId`**: the runner's default is another unit; pass the bench unit's id, or the stage ends with a unit that does not answer.

## On the road, with an ESPNetLink

Command: `python tools/testbench/wifi/espnetlink_keep_open_bench.py --dut localhost:18086 [--mode usb_rndis|wifi_modem] [--idle-min 12] [--only e1,e2]` (by hand, through a tunnel to the unit; prints `ESPNL KEEP OPEN PASS`, about 35 min)

Needs, besides the above: an ESPNetLink on the unit's USB port, registered on LTE; betty over ssh (the far ends run there, reached at its public address from both networks; the address is never printed)

| Leg | What happens | Expected |
|---|---|---|
| e1 | at home | every second on one connection |
| e2 | the home network goes away for 3 minutes | the pushes go on over LTE on a new connection; the gap is recorded |
| e3 | home again | back on the home address on a new connection; the gap is recorded |
| e4 | away, a push every 60 s for 12 minutes | no push lost; the number of connections says whether the mobile network keeps one that is idle for a minute |
| e5 | away, the connection lost once at the far end's side | sent again on a new one; the gap is recorded |

- **2026-12-17 09:42, `--mode usb_rndis`, the production dongle `14c19f44ff05` (1.23.1, eMTC, a round trip of 0.96 s): FAIL at e2 and e5, three faults of the new code that no leg at home had shown.** What each was comes from captures at the server (`tcpdump` on betty):
  - **Two round trips a push**: every 1.92 s instead of every second. The head arrived, the body one round trip later, every time: TCP held the small second piece back until the first was acknowledged. `TCP_NODELAY` now, on every connection of `http_client_manager`. Leg k15 (2.019 s before, 1.019 s after).
  - **A live connection taken for a dead one**: nothing acknowledged within 2 s meant dead, and a push took 1.92 s. Such a push arrived twice. Now any acknowledged byte means alive, and the wait follows what a reply takes there. Leg k15 as well (33 pushes, one of them twice, before; none after).
  - **The second try had only the rest of the push's 6 s**: a handshake over LTE takes about 4.4 s. One of nine connections lost on purpose cost a push and 15.3 s. With the whole timeout for the second try: nine of nine, none failed, 6.8 to 9.3 s.
  - Beside them the pause after two dead connections in a row: ten minutes at once were too much when LTE stalled for four seconds right after a lost connection (that was e5's red). 30 s now, doubling while they keep dying.
- **A fault of the bench** in that run: its server closed an idle connection after 15 s, so e4 said "12 connections for 12 pushes", which told nothing about the mobile network. It waits 75 s now (nginx's default). The gap of e5 lay before the first gap that was counted; it counts now.
- **Without the switch over the same LTE** (2026-12-17 10:10): every 6.4 s, a connection each.
- **2026-12-17 11:44, `--mode usb_rndis`, the fixed code: `ESPNL KEEP OPEN PASS`.** e1 1.000 s; e2 60 pushes in a minute over LTE on one connection, mean 1.001 s, the longest 1.084 s; e3 back home, 2.5 s without a push; e4 12 pushes in 12 minutes on ONE connection, so this network keeps one that is idle for a minute; e5 sent again on a new one.
- **2026-12-17 12:22, `--mode wifi_modem`: every leg green.** e2 mean 1.001 s, the longest 1.397 s; e4 12 on one; e5 the longest gap 6.872 s; the way home 20.3 s without a push (the station searches for the home network from the dongle's). The verdict was red for a restart the bench did not count: the pairing stores the dongle's network and restarts the unit by itself; it is counted now, and the stored network taken out again at the end.
- **From home to LTE with and without the switch** (2026-12-17 12:10, three times each, USB): 14.8 to 15.2 s without a push and one failure with it, 15.6 to 22.9 s and three to five failures without.

The garage story ([garage.md](garage.md): home, LTE, the dongle's power cycle, sleep, the VPN) runs with such connections too: `python tools/testbench/wifi/espnetlink_garage_bench.py --keep-open` switches them on for its two destinations and asserts that they were used, away and at the end.

- **2026-12-17 12:57 and 13:14, both modes, VPN variant A, `--console none`: the story holds with the switch on** (USB: the tunnel 14.3 s after the home WiFi went, 17.8 s after the dongle's power cycle, home 11.2 s; WiFi modem: 26.5, 29.4 and 19.3 s; asleep after 63 to 67 s, awake at home and away; six restarts, all planned). Red were the GPS fix with the wire live (known, [garage.md](garage.md)) and the new check itself: the bench's receiver spoke HTTP/1.0, which closes after every reply.
- **13:32 and 13:41, the same without g5 and g6, with a receiver that keeps connections: `ESPNL GARAGE PARTIAL PASS` in both modes.** Away over LTE the row to the public address 2 connections for 16 sends (USB) and 2 for 14 (WiFi modem), the row through the VPN 1 for 9 and 1 for 12.
