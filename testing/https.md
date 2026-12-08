# HTTPS on the web server

Command: `.\test.ps1 https` (= `python tools\testbench\wifi\https_bench.py --dut localhost:18081 --tls localhost:18443 --dut-ip <the unit as the Pi sees it> --pi rpi001 [--join-ifname wtest1] [--no-ap] [--image build\wican-fw_obd_pro.bin] [--console <the capture of the unit's console>] [--only T,X] [--restore-only]`; the stage opens the tunnel to both servers, hands over the build folder's image and the capture of the console it tails. `-DriveArgs '--only T,X'` runs those legs alone, puts the unit back and ends red on purpose: it is a tool for one fix, not the stage).

Needs: rpi001 with OpenSSL, curl and python3, `sudo -n` there and a free radio (`wtest1`) that can join the unit's own access point (leg P6; without it the leg is skipped and the stage says so in its note). Nothing on the CAN bus. Prints `HTTPS PASS`, 76 checks, about 7 min, three planned restarts of the DUT (the image installed over https, the password and the redirect on, the settings as found). **The stage installs a firmware image, and only the build the unit already runs**: the image in the build folder is installed when the ELF hash in its descriptor is the one the unit reports (`GET /api/restart/history`, `elf_sha`); with any other image the leg U3 is skipped and nothing is installed. The unit ends in its other slot (`ota_0` or `ota_1`) with the same build.

The index row and the other stages: [../TESTING.md](../TESTING.md). The password's own stage: [httpauth.md](httpauth.md). Who a server without a password answers: [reach.md](reach.md). A factory reset makes a new certificate: [fullreset.md](fullreset.md), check C6.

## What it answers

Whether the unit can be reached over an encrypted connection without anything else of the web server changing.

Since 2026-12-05 (the EU cybersecurity list, EN 18031, items C2 to C4) the unit also answers at `https://` on port 443, with a certificate it made for itself and keeps across restarts. The same routes, the same gates, the same WebSocket channels; one request at a time across both servers. The setting `plain_http` says what a request in clear from the home network gets: an answer (`serve`, the default) or the https address to go to (`redirect`). The unit's own access point and the USB link are always answered in clear. The design, the limits and what it costs: `http_server_manager/README.md`, section "HTTPS".

## What it covers

Both servers are reached through the stage's tunnel, so every request arrives from the Pi: the home network. The legs H2, H3, C5, P6 and W1 to W4 run a command on the Pi itself (OpenSSL, curl, `tools/testbench/wifi/https_ws_client.py`): a client that stops reading or resets its connection has to stand next to the unit, the tunnel would hide it.

| Check | What is asserted |
|---|---|
| `S1` | `GET /api/auth/state` names HTTPS: on, running, port 443, a fingerprint of 32 pairs, the certificate's last day; `secure` is false for the question in clear and true for the same question over https |
| `H1` | the handshake is TLS 1.3 (or 1.2), and the SHA-256 of the certificate the server shows is the fingerprint of the state route, in clear and over https |
| `H2` | the certificate as OpenSSL reads it: issued by itself, an ECDSA P-256 key signed with SHA-256, its names the unit's name bare and with `.local` and the access point's address, valid from 2025 to the end of 2049, no CA, for a server's use only |
| `H3` | a client that trusts this certificate and nothing else verifies the unit by its `.local` name; without that trust it refuses the unit |
| `R1` | settings, the WebSocket list, a 404, a 405 and a POST with a body answer over https as in clear; the status over https is the unit's own |
| `R2` | the page arrives over https byte for byte as in clear |
| `R3` | 60 requests on one TLS session are all answered |
| `C1` | four TLS sessions at once are all served; a fifth is taken in, the session that was idle longest ends, the other three go on |
| `C2` | both servers under load at once (3 clients each, mixed routes): 240 answers, every one its route's own |
| `C3` | a client that opens port 443 and says nothing is closed after the handshake limit; the server in clear answers meanwhile, the HTTPS server after it |
| `C4` | plain http spoken to port 443 gets no answer of a route, and the HTTPS server answers on; the two handshakes that did not end are counted by the unit (`http auth`) and are no E lines of it: the lines the IDF writes for them are left out and counted (`health.log_muted`) |
| `C5` | a session the client resets, idle and in the middle of the page: the server answers on, no E line (left out, counted) |
| `W1` | a WebSocket over wss: the handshake, a console command answered with the bytes it has in clear, the client's close frame answered with a close frame (over wss and in clear); a wss client torn away while nothing flows is forgotten, no E line |
| `M1` | four TLS sessions cost less than 8 KB of internal RAM and all of it is given back; 30 handshakes in a row leave nothing behind |
| `U1` | the largest transfer: the firmware image (4.5 MB) sent over https with a digest that is not its own (`?sha256=` of `ab`...) is taken to its last byte and refused with 400 `sha256 mismatch`; the same in clear for the comparison (both times are a metric) |
| `U2` | the unit is as it was after it: no update pending, the same slot, no restart |
| `T1` | a client that stops in the middle of an upload does not hold the servers for longer than 30 s of silence: a file's raw body over https stops after 60 KB of 200 KB, a request to the server in clear waits behind it (one request at a time across both servers) and is answered once the client was silent for 30 s (24 to 45 s is taken); the upload is answered 400 and its connection closed |
| `T2` | the same for a file sent as a form (multipart) in clear, with the request waiting on the HTTPS server |
| `T3` | the same for a firmware image over https |
| `T4` | no part of the file is kept, no update is pending behind the image |
| `T5` | a client that is only slow is waited for, on both servers alike: a file of 102,400 B whose sender pauses for 12 s in the middle (two of the server's read timeouts of 5 s) arrives whole over https and in clear, as a raw body and as a form (the page's way: `multipart_upload`'s read) |
| `T6` | the server's own read of a request's head follows the same rule: a request whose head stops in the middle is answered 408 after the read timeout of 5 s, over https and in clear |
| `M2` | the handlers that go deepest (a PID tested through the OBD chip, the settings export, the task list, a folder) are answered over https; the HTTPS task's stack is in external RAM and 2 KB of it were never used, after each half of the run; the task that read (or made) the certificate at this start left 2 KB of its stack unused (`http auth` on the console) |
| `U3` | (only when the image is the build the unit runs) the image installed over https: 200 with `"reboot":true`, one restart, the same build from the other slot, the same certificate |
| `X1` | (only with the capture of the unit's console) a restart while clients hold the HTTPS server: two idle TLS sessions, clients on the Pi that ask for the page and read nothing (`tools/testbench/wifi/https_stalled_reader.py`: the server's task is held in a write, more clients wait to be taken in), then `POST /api/restart`. The unit takes its network down under all of them and writes no E line for it. One planned restart |
| | *one planned restart with: the password asked for, plain http sent on to https, the log's WebSocket sink on* |
| `K1` | the certificate is the same after the restart (kept, not made anew) |
| `P1` | a GET in clear is 307 with the https address built from its `Host` (the port dropped, the query kept), before anything of it is judged: no 401 although a password is asked for, no data; the page in clear is sent on as well |
| `P2` | a POST in clear is 307 too, its body is not read as a request (the next request on the session gets its own answer), and its wrong password counted for nothing |
| `P3` | a request without a `Host` header, or with one that is no host, is 403 with the reason, not a redirect |
| `P4` | a WebSocket handshake in clear is 307 and no WebSocket |
| `P5` | over https the routes and the page are served |
| `P6` | on the unit's own access point (the Pi's free radio joins it, `tools/testbench/pi/dut_ap_join.sh`): the state route answers in clear whatever the setting says, a route is judged there (401: the password) and not sent on, and HTTPS answers there too under the access point's address, which is a name of the certificate |
| `A1` | a login over https sets `wican_session_tls` with `Secure`, `HttpOnly` and `SameSite=Strict`; the cookie opens a route over https and the state says `session`; one digit changed is 401; a logout ends it |
| `A2` | over https: nothing is 401, Basic is 200, a wrong password is 401 |
| `W2` | the log's lines over wss: 300 numbered lines arrive in order, none missing; with a password set the client's close frame is answered with a close frame, not with an HTTP answer in the stream |
| `W3` | a wss client that stops reading: the HTTPS server and the server in clear answer meanwhile, the client is closed once it took nothing for 10 s, the frames it missed are counted, the log says that it was dropped and why |
| `W4` | a wss client torn away while lines flow is forgotten, the server answers on, no E line (left out, counted) |
| `Z` | the settings back as found, only the planned restarts, no new E line in any boot of the run, no password stored and none asked for, the certificate still the one of the start; `Z3` (only with the capture of the unit's console): no E line on the console in the whole run. The unit's own count is per boot and its log ring does not outlive a restart, so what it writes while it goes down is seen in the capture only |

The stage keeps seven figures as `METRIC` lines in its report: the internal RAM free at idle, what one TLS session costs in internal and in external RAM, the handshake's median and slowest time, the time of the firmware image over https and in clear, the stack of the HTTPS task and of the certificate's task that was never used.

## What it does not cover

- A browser. What the page shows and does with HTTPS is the page probe's: `tools/webui_preview/probe_https.mjs` (`HTTPS PROBE PASS`).
- The certificate being made: the stage reads the one the unit has. `fullreset` (check C6) proves that a factory reset makes a new one and measures the stack of the task that makes it.
- The USB network link (always answered in clear, as the access point is): the bench unit's USB port is in the host role. The rule itself is the same call of `net_origin` (its host tests cover the link).
- The VPN as the origin of a request in clear (sent on like the home network: the host test "when a request in clear is sent on").
- A real IPv6 client. The servers listen for both families, an IPv4 client arrives as an IPv4-mapped address and is judged by the address inside (`net_origin`'s host test `test_ip4_inside_a_mapped_address`); a real IPv6 connection counts as coming from elsewhere.
- More than one handshake at a time, and a client that shakes hands slowly on purpose byte by byte.
- A WebSocket client over https while a long request runs (the firmware image): the HTTPS task empties no backlog meanwhile, so such a client is paused for that long (`websocket_manager/README.md`, "Clients over https"). Read from the code, not measured.
- HTTPS while Bluetooth is connected or the VPN is up, and connections resumed with session tickets (the build has them off).
- Home Assistant over https (item C5): the stage `hatls`, [hatls.md](hatls.md).
- A slow sender on a real mobile link. T5 is one pause of 12 s on the bench's Wi-Fi; the limit of 30 s of silence is a default, not a measured need.

## Records

**2026-12-05, the first runs of the stage, on the tree `12dc985` plus the uncommitted HTTPS work (image 4,486,144 bytes):**

| Report | Checks | Time | What was new in the run |
|---|---|---|---|
| `test-reports/2026-12-05_2049_https.md` | 67 passed, 0 skipped | 232 s | the first run through the stage, with the fix for the access point (P6 no longer sent on) |
| `test-reports/2026-12-05_2108_https.md` | 70 passed | 229 s | the stacks (M2) |
| `test-reports/2026-12-05_2118_https.md` | 71 passed | 227 s | the deepest handlers over https before the stack is read; the unit's certificate was a new one (the `fullreset` stage had run in between) |
| `test-reports/2026-12-05_2159_https.md` | 76 passed, 0 skipped | 396 s | the firmware image through TLS (U1 to U3): refused for its digest after 4,486,144 bytes in 47.7 s (46.0 s in clear), then installed in 48.6 s; the unit came back on `ota_0` with the same build (ELF `bda772acc96b7fea`) and the same certificate |

The figures of the four runs: internal RAM free at idle 84.1 to 84.5 KB; one TLS session 741 to 746 B of internal and 28.1 KB of external RAM, all given back; 30 handshakes with a median of 419 to 420 ms (the slowest 453 to 616 ms); 60 requests on one session in 4.3 to 4.4 s (69 to 71 ms each); both servers under load: 240 answers in 5.1 to 5.6 s; the silent client on port 443 closed after 10.0 s (the limit is 8 s, and the IDF looks at the clock only when a read comes back, every 5 s); the HTTPS task's stack: 12,432 to 12,444 of 16,384 bytes never used (3.9 KB used, the same with the firmware image received on it); the certificate's task, the pair read from the store: 9,060 to 9,068 of 12,288 bytes never used (3.2 KB used); the wss client that stopped reading missed 1,829 to 1,892 frames, all counted.

**What the server takes while it is up** (2026-12-05 22:10, by hand, `https` switched off for one start and on again, the memory read 75 s after each start, the median of seven reads): 1.4 KB of internal RAM (84,547 and 84,811 B free with it, 86,095 B without) and 20.7 KB of external RAM (1,999,872 and 2,000,048 B free with it, 2,020,700 B without); the heaps' sizes are the same both ways (211,811 B and 2,457,632 B). The 256 KB pool for WebSocket clients over https is `.bss` and is there both ways.

The console of the whole run: 0 E lines. The W lines are the ones the bench provokes (a refused password, a dropped WebSocket client).

Regression on the same image, the same evening: `httpauth` 50 checks, `routes` 15, `reach` 31 (0 skipped), `stackaudit`, `fullreset` 28, `seclog`, `connections` 24, `blehttp`, `logsinks`, all PASS; `live`: red in `stack_audit` only, the known one behind the DBC leg ([live.md](live.md)), now at 535,556 B (886,688 B on 2026-12-03: the external RAM that HTTPS and the security log take is missing there too).

**2026-12-06, the legs T, X and Z3 (a second round on the firmware; the tree `12dc985` plus the uncommitted work, image 4,486,640 bytes):**

| Report | Result | Time | What it shows |
|---|---|---|---|
| `test-reports/2026-12-06_0002_https.md` | red, as meant: the firmware WITHOUT the fixes, the legs T and X alone | 205 s | T2: no answer after 90 s (in clear an upload waited for a silent client without a limit). T1, T3: "200 after 4 s" and "after 5 s" with the upload answered 400 (over https a pause of 5 s ended an upload: the HTTPS server reported a read that timed out as a broken connection). X1: one E line, `esp-tls-mbedtls: write error :-0x004E` |
| `test-reports/2026-12-06_0014_https.md` | the same legs on the build with the fixes: 13 green, the 14th is the deliberate "not the stage" | 182 s | T1 and T2 answered after 29 s, T3 after 30 s, each upload 400 and closed; T5 whole on both servers; X1 no E line |
| `test-reports/2026-12-06_0022_https.md` | 87 passed, 0 skipped | 556 s | the whole stage on that build for the first time: 4 planned restarts, 7,544 console lines read, no E line |
| `test-reports/2026-12-06_0032_https.md` | the legs T alone with the new T6: 14 green, the 15th the deliberate "not the stage" | 162 s | T6: 408 after 5 s on both servers |
| `test-reports/2026-12-06_0051_https.md` | 89 passed, 0 skipped | 570 s | the whole stage with T6 |
| `test-reports/2026-12-06_0101_https.md` | the legs T alone with the form case of T5: 16 green, the 17th the deliberate "not the stage" | 190 s | a form whose sender pauses for 12 s arrives whole on both servers |
| `test-reports/2026-12-06_0105_https.md` | 91 passed, 0 skipped | 599 s | the whole stage as it stands, 4 planned restarts |

Regression on that build (ELF `0a3a450773402043`) the same night, all PASS: the host suites `http_server_manager` (62 tests), `log_manager` (13) and `api_http` (18); the on-target app of `http_server_manager` on the final sources ([target.md](target.md)); `routes` (15 checks), `httpauth` (50), `stackaudit`, the release test (74 passed, r12 BLE skipped with Bluetooth off in the bench's settings, 361 s; [release.md](release.md)), `hapassword` (57 checks, no E line on the console; [hapassword.md](hapassword.md)) and `hatls` (50 checks; [hatls.md](hatls.md)). Not run on this build: `live`, `reach`, `fullreset`, `seclog`, `connections`, `blehttp`, `logsinks` (they ran on the build of the evening before, above), `fwupdate`, `uploadconfirm`, `backup`, `fwsign`, `canmax`.

**2026-12-08 12:28, the build with the TLS library's options changed for the connections the unit OPENS (the EU cybersecurity list's C6: certificate dates checked, TLS 1.2 renegotiation compiled out; image 4,490,224 bytes, SHA-256 `16b6a9b1...06d5`):** the options are the library's, so the unit's own server is built with them too. The stage is unchanged: **`HTTPS PASS`, 91 checks, 0 failed, 0 skipped, 603 s** (report `test-reports/2026-12-08_1228_https.md`), 4 planned restarts, 7,573 console lines read, no E line. The handshake is TLS 1.3 (`TLS_AES_256_GCM_SHA384`) as before; one TLS session 740 B of internal and 28.1 KB of external RAM; 30 handshakes with a median of 472 ms (the slowest 530 ms; 419 to 420 ms on 2026-12-05: this run shared the PC with a firmware build, and the run of 13:24 the same day, with the PC to itself, read 422 ms again); the image refused for its digest after 48.2 s over https (45.5 s in clear) and installed in 48.8 s, the unit back on the other slot with the same build and the same certificate; the HTTPS task left 11,932 of its 16,384 bytes of stack unused.

**2026-12-08 13:24, the final build of that day (4,490,992 bytes, SHA-256 `1b5bdc74...aae5`: the certificate check for outgoing TLS after its review): `HTTPS PASS`, 91 checks, 0 failed, 0 skipped, 599 s** (report `test-reports/2026-12-08_1324_https.md`), 4 planned restarts, 7,576 console lines read, no E line. One TLS session 740 B of internal and 28.1 KB of external RAM; 30 handshakes with a median of 422 ms (the slowest 629 ms); the image refused for its digest after 48.4 s over https (45.9 s in clear) and installed in 48.7 s, the unit back on the other slot with the same build and the same certificate; the HTTPS task left 11,920 of its 16,384 bytes of stack unused.

**What the second round found in the firmware (2026-12-06, all fixed, each seen red first):**

- **An upload waited without a limit for a client that had stopped sending** (a phone that left the Wi-Fi, a laptop that went to sleep), and one request holds both servers: 17 minutes without the page in the release test's run of 2026-12-05 22:21. Older than HTTPS. The body reads of `api_http` and `multipart_upload` give a silent client 30 s now. Checks: `T1` to `T4`.
- **Over https a pause of 5 s ended an upload.** The IDF's HTTPS server hands the TLS library's "want read" through where the server in clear says "timed out". `http_server_manager` reads TLS sessions itself now and says it the server's way. Checks: `T5`, and `T1`, `T3` hold 30 s over https. The server's own 408 for a head that stops comes over https as well since (`T6`; that one was written after the fix and not seen red on the unit).
- **A unit that restarts as planned wrote E lines for the HTTPS sessions that were open** (`read error :-0x004C`, `write error :-0x004E`, `error in accept (128)`): three more lines left out for the HTTPS task, counted. Found by the Home Assistant stages, whose integration keeps sessions open. Checks: `X1`, `Z3`, and `hatls` p8.
- **The server's task kept a priority that was lent to it** (the request lock was a mutex; seen at 23 in a firmware upload, its own is 5). The lock is a binary semaphore with its owner now. Check: the on-target app of `http_server_manager` (`PRIO`).

**What the stage found in the firmware while it was written (all fixed before the first green run):**

- **With a password set, a WebSocket's last frame was answered with `HTTP/1.1 401` in the stream.** The gates asked the IDF's server whether a session is a WebSocket, and the IDF says "no" from the moment a close frame arrives, before the handler is called for it. In clear as well, since 6.0.0-beta.12. The component keeps its own record of WebSocket sessions now. Checks: `W2` here, `W3` of `httpauth`.
- **Over wss the answer to a client's close frame was thrown away.** The frame was queued for the HTTPS task and the session ended before the task wrote it. `websocket_manager` writes what is queued before it lets the session go (`wsm_secure_flush()`). Check: `W1`.
- **The unit's own access point was sent on to https.** The servers listen for both address families, a session's addresses are IPv4-mapped IPv6 ones, and `net_origin` took a socket that was not IPv4 for "elsewhere". Check: `P6`.
- **A client that resets its connection wrote E lines** (`esp-tls-mbedtls: read error :-0x0050`). They are a client's doing: left out for the HTTPS task and counted. Checks: `C5`, `W1`, `W4`.

## Traps

- **A run that dies after the restart leaves the unit asking for a password and sending plain http on.** `python tools\testbench\wifi\https_bench.py --dut localhost:18081 --tls localhost:18443 --dut-ip <address> --restore-only` through the two tunnels (`ssh -N -L 18081:<unit>:80 -L 18443:<unit>:443 rpi001`) removes the password (`bench-https-2026`, the bench's own), switches `auth_enabled` off and sets `plain_http` to `serve`, with one restart. It does not touch the log's WebSocket sink (`log_sinks.ws_enabled`): switch that off by hand if the unit had it off.
- **Port 18081 or 18443 busy on the PC:** a tunnel of an earlier run or one opened by hand is still there. The stage says so and stops; end that `ssh` process.
- **P6 skipped:** the Pi's free radio did not join the unit's access point (another stage's join still up, or the radio missing). The stage passes with a note; the rule for the access point is then NOT checked in that run.
- **The image in the build folder is not the build on the unit:** U3 is skipped and the stage says so in its note. Build and flash first, or accept the note; the stage never puts another firmware on the unit.
- **After a `fullreset` or `factory` stage the fingerprint is another one.** That is the reset (the certificate's key goes with the settings), not a fault of this stage.
- **The Pi keeps scratch files in `/tmp`** (`https_bench_s.txt`, `https_bench_cert.pem`, and the three scripts the stage copies there: `https_ws_client.py`, `https_stalled_reader.py`, `dut_ap_join.sh`): no secret in them (a certificate is public), overwritten by the next run.
