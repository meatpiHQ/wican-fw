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
| k13 | the network forgets every connection | after two in a row none is held for ten minutes: two pushes sent again, not one each |
| k14 | the interval goes from 1 s to 60 s while the connection is open | the task of the pushes rests until the next one: its CPU time |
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
- Beside it: `.\test.ps1 host http_client_manager` 17 tests, `host ha_webhooks` 17, `host data_destinations` 33 ([host.md](host.md)); `probe_keep_open.mjs`, `probe_destinations.mjs`, `probe_automate.mjs` and `probe_push_reason.mjs` PASS.

## Traps

- **The body says whether a push came twice.** Two pushes less than a second apart can carry the same body (the times in it count seconds), and then look like one sent twice. The first version of the schedule did send two that close together (above), so a `twice` above `resent` points at the schedule, not at the connection.
- **The network that forgets** is `tc` with a drop filter for the one connection (the unit's address and port). It acts on what the unit sends; the far end hears nothing and keeps its side. A filter stays until the leg removes the qdisc.
- **k10 and k11 print E lines of the IDF** (`HTTP_CLIENT: Connection failed`, `transport_base: ...`) for an address that does not answer, as every firmware did. The bench leaves them out for those legs only.
- **The access point gone (w1) costs up to three failures**: it sends no goodbye, and the station notices after some seconds.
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
| e5 | away, the connection lost once at the far end's side | sent again on a new one |

**2026-12-17 02:26: e1 alone, PASS** (no ESPNetLink was on the bench unit): over the internet to betty, 78 pushes on one connection, none failed, mean 1.000 s, the longest gap 1.023 s. **e2 to e5 have not run yet**, in neither of the dongle's modes.

The garage story ([garage.md](garage.md): home, LTE, the dongle's power cycle, sleep, the VPN) runs with such connections too: `python tools/testbench/wifi/espnetlink_garage_bench.py --keep-open` switches them on for its two destinations and asserts that they were used. Not run with it yet either.
