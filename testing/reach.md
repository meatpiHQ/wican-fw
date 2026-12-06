# Who a server without a password answers

Command: `.\test.ps1 reach` (= `python tools\testbench\wifi\reach_bench.py --dut localhost:18081 --dut-ip <the unit as the Pi sees it> --pi rpi001 [--join-ifname wtest1] [--no-ap] [--no-weak]`; the stage opens the tunnel and tails the console).

Needs: rpi001 with `sudo -n` (for `ip route` and `nmcli`), and a free radio on it (`wtest1`) that can join the unit's own access point. Nothing on the CAN bus. Prints `REACH PASS`, 31 checks, about 5 min, four planned restarts of the DUT (the run's servers closed, the switches on, a version 1 settings document restored, the settings as found).

The index row and the other stages: [../TESTING.md](../TESTING.md). The same rule on the web server's side (the admin password): [httpauth.md](httpauth.md). The log tail's other bench: [logtail.md](logtail.md).

## What it answers

Whether the servers that ask for no password answer only the people who are at the unit.

The TCP and UDP servers of `socket_manager` (an OBD app on port 35000, slcan on 3333) and the log tail of `log_sinks` (TCP 5515) take no credential: the programs on the other end have no place to send one. Until 6.0.0-beta.17 each of them answered every network the unit was on, so anyone on the home network, on an uplink or on the VPN could send requests to the car, or read the log. Since 2026-12-04 (the EU cybersecurity list, EN 18031, items B1 and B3) such a server answers the unit's own access point, the USB network link and the unit itself, and every other network only when its own switch says so: `allow_lan` of a socket server ("Reachable from" on Settings > Connections), `tcp_allow_lan` of the log tail.

Where a connection comes from is decided by the `net_origin` component. Its README says why a listener bound to one address would not do (the unit takes a packet for any of its addresses on any interface) and why a datagram is judged by the interface it arrived on.

## What it covers

Both clients run on the Pi (`reach_client.py`): one on the unit's home network (the bench access point, where the Pi is the gateway) and one on the unit's own access point (the Pi's free radio joins it for the legs A, `tools/testbench/pi/dut_ap_join.sh`). The bench makes two servers for the run in slots that are switched off and that no connection row names: `reach_t` (TCP 3391) and `reach_u` (UDP 3392). No connection row uses them, so what they take in is counted (`bytes_in`) and dropped, and nothing reaches the car.

| Check | What is asserted |
|---|---|
| `G1` to `G3` | after the first restart: both servers up with `allow_lan` false, the log tail on, `refused_lan` 0 everywhere |
| `H1 home network, TCP: accepted and closed at once, nothing sent to it` | the client connects, the unit closes within 1.5 s, no byte arrives |
| `H2 it is counted in refused_lan and is no client` | `/api/sockets`: `refused_lan` +1, `clients` 0, `refused` (the count of clients over `max_clients`) and `bytes_in` unchanged |
| `H3 the log names the address` | one line `reach_t: refused <the Pi's address>, which is not on the unit's own access point or USB link ...` in the log ring |
| `H4 eight more attempts: all counted, one line in the log` | 11 s later, eight connections in a row: `refused_lan` +8, the log one line more (a client that keeps trying does not fill the log) |
| `H5 home network, UDP: the datagram is counted and not taken in` | `refused_lan` +1, `bytes_in` unchanged, the sender does not become the server's peer (`clients` 0) |
| `H6 home network, the log tail: closed at once, no line sent, counted, named in the log` | the same for TCP 5515: the console's `logsinks` reads `refused_lan` +1 and `clients=0`, the log has `the tcp tail refused <address> ...` |
| `W1 TCP for the access point's address through the station is not answered as local` | a route on the Pi sends packets for the access point's address to the unit's station address. The connection does not complete, or it is closed and counted: in no case does it stay open, and no byte is taken in |
| `W2 a datagram for the access point's address through the station is refused` | the datagram carries the access point's address as its destination and arrives on the station: `refused_lan` +1, `bytes_in` unchanged |
| `A0 the Pi is on the unit's own access point` | the Pi's radio joined, its gateway is the unit's access point address |
| `A1 own access point, TCP: the client stays connected and is a client` | `allow_lan` still false: the connection is open after 4 s, `clients` reads 1 while it is |
| `A2 its bytes are taken in, nothing is counted as refused` | `bytes_in` +12, `refused_lan` unchanged |
| `A3 own access point, UDP: the datagram is taken in` | `bytes_in` +20, `refused_lan` unchanged |
| `A4 own access point, the log tail: the client stays and gets the unit's lines` | lines of `logsinks emit` arrive, `refused_lan` unchanged |
| `O1` to `O4` | `allow_lan` and `tcp_allow_lan` on, one restart: the home network's TCP client stays and its bytes are taken in, its datagram is taken in, the log tail sends it lines, and `refused_lan` stays 0 |
| `M1 the version 1 documents are restored, the unit restarts for them` | `POST /api/settings/backup` with `socket_manager` and `log_sinks` as version 1 documents (no `allow_lan`, no `tcp_allow_lan`, as 6.0.0-beta.17 stored them; `reach_t` on, `reach_u` off, the log tail on). The restore runs the component's own migration, the code the first start after an update runs on the stored file |
| `M2 a server that was switched on stays open to every network` | `reach_t`: `allow_lan` true |
| `M3 a server that was switched off gets the new default` | `reach_u`: `allow_lan` false |
| `M4 every server: allow_lan is what its switch was` | all servers of the document |
| `M5 a log tail that was on stays open to every network` | `tcp_allow_lan` true |
| `M6 the home network still reaches the server that was in use` | a TCP client from the home network stays connected |
| `R1` to `R5` | settings back as found, only the planned restarts, no new E line, the servers are the ones found, no profile and no route of the run left on the Pi |

## What it does not cover

- **The USB network link** as a client's origin: the bench unit's USB port is not cabled as a network link to a machine the bench drives. The rule for it is the same code as for the access point with another interface key, and is covered by the host tests of `net_origin`.
- **A VPN peer**: no tunnel is up in this bench. That a peer of a tunnel is "elsewhere" follows from the rule (its address is in neither local network) and is host-tested with numbers; a tunnel's datagram arrives with no interface number, which reads as elsewhere.
- **A home network with the same numbers as the access point** (192.168.0.x on both sides). There a crafted packet's two addresses would read as local, and what keeps it out is that its connection cannot complete (the unit's answer leaves on the access point). Read from the code (`net_origin/README.md`), not provoked: it needs the bench's own network renumbered.
- **A real update from 6.0.0-beta.17** is no leg of the stage (leg M runs the migration through the restore route). It was done once by hand on 2026-12-04, see "The real update" below. What that run did not have: a log tail that was switched ON before the update (`tcp_allow_lan` true is leg M5 and the host test only).
- **The J2534 server.** It has a switch and a gate of its own, older than this rule and not changed (see "Traps").
- **The data path** of an allowed client. The run's servers carry no connection row on purpose; that a bridged server moves data is the subject of [slcan.md](slcan.md) and [connections.md](connections.md).

## The real update from 6.0.0-beta.17 (2026-12-04, by hand)

The bench unit ran the committed 6.0.0-beta.17 image (`v6.0.0p-beta.17-2-gdcdeac0-dirty`) with the settings it had been used with: `socket_manager` at version 1 with `obd0` (TCP 35000) on and `slcan0`, `gvret0`, `udp0` off, `log_sinks` at version 1 with the log tail off. The new build went in the way a user's does, `POST /api/ota/upload` with its SHA-256 (4,426,048 bytes), and the unit restarted into it.

After the first start, read from the settings export: `socket_manager` version 2 with `allow_lan` true for `obd0` and false for the three servers that were off; `log_sinks` version 2 with `tcp_allow_lan` false. Three stored documents differ from before the update, these two and `http_server_manager` ([httpauth.md](httpauth.md)); every other component's document is byte for byte what it was. `obd0: listening on tcp:35000` in the log, no fault, no E line. So a port that was on keeps answering every network after a real update, and a port that was off gets the new default: what leg M shows through the restore route.

## Traps

- **The unit's access point password.** The legs A join with the password the unit holds (read from the unit's settings export, never printed) and fall back to the factory one. A unit whose access point is switched off (`mode` not `apsta`, or `ap_auto_disable` on) gets `apsta` for the run and its own setting back after it.
- **The Pi's radio.** `dut_ap_join.sh` uses `wtest1`. If that radio is busy or missing, the legs A are skipped and the verdict says so: the run is then no proof of the rule's permissive half. `--join-ifname` picks another radio.
- **The route of leg W** (`<access point address>/32 via <the unit's station address>`) is removed in a `finally`, and again before the restore. If a run is killed, remove it by hand on the Pi: `sudo ip route del 192.168.0.10/32`.
- **A bench whose client is on the home network needs the switch.** The benches that switch a server or the log tail on for their own run (`slcan`, `canmax`, `connections`, `logsinks`, `logtail`, `usbobd`, `j2534auto`, and `canfan_bench_test.py`) set `allow_lan` / `tcp_allow_lan` with it since 2026-12-04. A new bench that connects to a TCP or UDP server from the Pi or the PC has to do the same, or it reads "connected, then closed" and the unit's log says why.
- **Port 35000 on the bench unit** keeps answering the home network: the unit was in use at the update, and the migration keeps a server that was on open. After a factory reset it does not, until "Reachable from" is changed.
- **The J2534 server's own gate** judges a connection by the address it landed on alone. A VPN peer that addresses the access point's address through the tunnel would pass it. Read from the code on 2026-12-04, not reproduced, not changed.

## Records

**2026-12-04 04:21, the first run: `REACH PASS`, 31 checks, 0 failed, 0 skipped, 143 s** (the build `da53b888...`, put on the unit as an update; `test-reports/2026-12-04_0421_reach.md`). The numbers of that run:

- **H, the home network with the switches off:** the TCP client was accepted and closed by the unit after 4 ms (`Connection reset by peer`), nothing sent to it, `refused_lan` 0 to 1 and no client counted; the log named the address (`reach_t: refused 10.42.1.1, which is not on ...`); eight more attempts took `refused_lan` to 9 with one more line in the log; the datagram of 20 bytes was counted (0 to 1) and `bytes_in` stayed 0; the log tail closed its client after 47 ms without a line and counted it.
- **W, the access point's address through the station:** the TCP connection was not answered (the client timed out, `refused_lan` stayed 9), the datagram was refused (1 to 2).
- **A, the unit's own access point** (the Pi's `wtest1` joined it, address 192.168.0.11): the TCP client stayed connected and counted as a client, its 12 bytes were taken in, the datagram's 20 bytes too, the log tail sent 887 bytes with 10 of the bench's marks; nothing counted as refused.
- **O, the switches on:** the home network was answered by all three (TCP 12 bytes in, UDP 20 bytes in, the log tail 887 bytes), `refused_lan` 0.
- **M, a version 1 document restored:** `reach_t` (on) came back with `allow_lan` true, `reach_u` (off) with false, `obd0` true, `udp0` false; the log tail (on) with `tcp_allow_lan` true.
- **R:** the four documents as found, four planned restarts (boot count 13 to 17) and no other, no new E line, no profile and no route of the run left on the Pi.

**2026-12-04 10:28, the final build of the day (`8516e2aa...`): `REACH PASS`, 31 checks, 0 failed, 0 skipped, 141 s** (`test-reports/2026-12-04_1026_reach.md`). The same 31 checks on the code as it is with the mandatory password, the signed update, the security log and the full factory reset in it: the four documents as found, four planned restarts (boot count 32 to 36) and none of the unit's own, no new E line, no profile and no route of the run left on the Pi.

**2026-12-05 12:00 (the plain build `a00b924c...`, 4,450,416 bytes, the code as it is after the check against the change rules and the component standard of that day (statics moved to external RAM, files split at the 700 line limit, the settings registry at 64 entries; no behaviour changed but the two login lines, which are DEBUG now)): `REACH PASS`, 31 checks, 0 failed, 0 skipped, 141 s** (`test-reports/2026-12-05_1200_reach.md`). The same 31 checks with the same answers; `net_origin`'s two kept interface numbers are in external RAM since this day.
