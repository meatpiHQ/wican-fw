# Which route answers a request (the web server's route matching)

Command: `.\test.ps1 routes` (= `python tools\testbench\wifi\http_routes_bench.py --dut localhost:18081`; the stage opens the tunnel through rpi001).

Needs: rpi001 (the tunnel). Prints `HTTP ROUTES PASS`, 15 checks, about 40 seconds. The bench only asks: it writes nothing, changes no setting and restarts nothing.

The index row and the other stages: [../TESTING.md](../TESTING.md). The feature: `http_server_manager`'s README in the components repo, "Routes are matched by the manager". The pure half has host tests (`.\test.ps1 host http_server_manager`, the 11 route cases), the component's own target app has the registration legs (`.\test.ps1 target http_server_manager`).

## What it covers

Until 2026-12-03 every route of the firmware was registered with the web server, which keeps a record and a copy of the path for each one in internal RAM: 8.5 KB for 153 routes. Since then the server is given the WebSocket routes and one wildcard, and `http_server_manager` matches a request on that wildcard against its own table in PSRAM, by the server's own rule. No answer may differ from a server that holds every route. The bench asks for every kind of answer and reads nothing else, so it passes on a firmware from before the change too. That run is the reference.

| Check | What is asserted |
|---|---|
| G1 | `GET /api/status` is 200 with the status, and so is the same path with a query string and a fragment behind it |
| G2 | a specific route registered before the wildcard of its family answers its own path: `GET /api/fs/list?path=/data` is the folder list, not the file route `/api/fs/*`; the wildcard answers the rest of its family: `GET /api/settings/http_server_manager` is that group's settings |
| G3 | a path without a wildcard is exact: `/api/scripts` is 200, `/api/scripts/` and `/api/script` are not that route (the asset server's 404) |
| A1 | behind the table stands the asset server: `GET /` is the page (`text/html`, more than 1000 bytes), a path nothing has is 404, and so is a GET on a path that only has other methods (`/api/auth/token`, POST and DELETE) |
| M1 | a method no route has is 405, on a route's path and on a path nothing has alike: `POST /api/status`, `POST` on an unknown path, `PUT /`, `DELETE /index.html`, `HEAD /`, `OPTIONS /api/status`, `PATCH /api/settings/http_server_manager`, `POST /api/scripts/` |
| M2 | after a 405 the server ends the session (a POST with a body: the answer comes, then the socket is closed) |
| P1 | an absolute target, `GET http://<host>/api/status?via=proxy` (what a proxy sends), reaches the same route |
| K1 | three requests on one session are all answered (the session stays open behind a route's answer) |
| W1 | a WebSocket handshake on `/ws/obd` is accepted (101) and a ping frame is answered with a pong; `POST /ws/obd` is 405; an upgrade on a path nothing has is answered 404, no WebSocket |
| L1 | 300 requests in a row over ten of the cases above (200, 404 and 405 mixed), every one answered as expected |
| S1 | the route table reads as it did at the start (`/api/status`, `health.caps.http_routes`) with at least 2 rows free; the boot count and the unexpected resets did not move; no new E line |

Why 405 and never 404 for another method: the asset catch-all is a GET on every path, so to the server every path is known and only the method is not. That is the server's own answer from before the change, and the reference run shows it.

## Records

**2026-12-03, the reference: 6.0.0-beta.17 as released (every route registered with the server): `HTTP ROUTES PASS`, 15 checks, 38 s.** 300 requests in 34.8 s, 116 ms each through the tunnel. Routes 153 of 160.

**2026-12-03, the build with the manager's own matching (firmware `dcdeac0` plus the change, image `1c5b8c21...`, uncommitted): `HTTP ROUTES PASS`, 15 checks, 36 s and 37 s (two runs).** The same 15 answers. 300 requests in 33.0 s and 33.5 s, 110 and 112 ms each. Routes 153 of 160. Report `test-reports/2026-12-03_1611_routes.md`.

The internal RAM, measured beside it with `tools/testbench/system/heap_probe.py --only found` (two restarts a side, read 156 s after each boot, Bluetooth off):

| | Free at idle | Lowest since boot |
|---|---|---|
| 6.0.0-beta.17 as released | 78,699 B, 78,703 B | 41,840 B, 41,772 B |
| with the manager's own matching | 86,911 B, 86,935 B | 46,568 B, 46,592 B |

8.2 KB more free at idle, 4.7 KB more at the lowest point of the boot.

Beside it on the same build: `.\test.ps1 httpauth` (the gates and the app tokens behind the new matching): `HTTP AUTH PASS`, 23 checks (`test-reports/2026-12-03_1612_httpauth.md`).

**2026-12-03 16:56, the build of the whole step (the matching, the upload route's check, the hidden secrets, no MQTT bench surface; image `c237cb94...`, uncommitted): `HTTP ROUTES PASS`, 15 checks, 37 s.** The same 15 answers, 300 requests in 33.4 s, 111 ms each, routes 153 of 160 (`test-reports/2026-12-03_1656_routes.md`). Beside it: `httpauth` 23 checks PASS (`2026-12-03_1657_httpauth.md`), `stackaudit` PASS with the httpd stack at 8,524 B of headroom (`2026-12-03_1658_stackaudit.md`), and the WebSocket latency of the perf stage the same as on the released firmware (p50 11.2 ms against 11.1 ms, [perf.md](perf.md)).

**2026-12-04 10:26, the final build of the password, update and reset work (image `8516e2aa...`, uncommitted): `HTTP ROUTES PASS`, 15 checks, 34 s.** The same 15 answers, 300 requests in 31.0 s, 103 ms each, routes 159 of 176, no restart and no new E line (`test-reports/2026-12-04_1025_routes.md`).

## Traps

- **The unit must ask for no password.** The bench stops at once with `the unit asks for a password` when `/api/status` answers 401 (a `httpauth` run that died leaves the password on: `python tools\testbench\wifi\http_auth_bench.py --restore-only`).
- **The first draft asked for a route that does not exist.** A check for a template with an optional last character (`/api/scripts/?`) failed on the released firmware: the firmware has no such template (`/api/scripts` is an exact route), the pattern came from the component's host test. The reference run caught it. A check that is new here is run on a released firmware first.
- M1 and the 405 rows of L1 each write W lines on the unit (`httpd_txrx: 405 Method Not Allowed`, and since the change `httpd_uri: uri handler execution failed`, the server's word for a handler that ends the session). They are W, the bench counts E lines only.
- W1 needs the WebSocket channel `/ws/obd` (the factory bridge `br_obd`). It sends a ping, so it does not depend on what the OBD chip answers.

**2026-12-05 11:59 (the plain build `a00b924c...`, 4,450,416 bytes, the code as it is after the check against the change rules and the component standard of that day (statics moved to external RAM, files split at the 700 line limit, the settings registry at 64 entries; no behaviour changed but the two login lines, which are DEBUG now)): `HTTP ROUTES PASS`, 15 checks, 36 s.** The same 15 answers, 300 requests in 32.3 s, 108 ms each, routes 159 of 176, no restart and no new E line (`test-reports/2026-12-05_1159_routes.md`).

**2026-12-05 16:28 (the plain build `89df7c3c...`, 4,451,600 bytes, with the security log's additions of that day (the data class: a third ring in external RAM, the logger and the card telling `main` what was read, removed or formatted, the file routes filing a log file read or removed)): `HTTP ROUTES PASS`, 15 checks, 38 s.** The same 15 answers, 300 requests in 34.7 s, 116 ms each, routes 159 of 176 (`?class=data` is a query of the security log's one route), no restart and no new E line (`test-reports/2026-12-05_1628_routes.md`).

**2026-12-05 18:18 (the plain build `7c6902ca...`, 4,461,680 bytes, with the Bluetooth pairing window of that day): `HTTP ROUTES PASS`, 15 checks, 37 s.** The same 15 answers, 300 requests in 34.3 s, 114 ms each, routes 160 of 176 (one more: `POST /api/ble/pairing`), no restart and no new E line (`test-reports/2026-12-05_1818_routes.md`). That route has a POST only: a GET on it is 404, the answer check A1 of this stage describes (a GET nothing took goes to the page's files), which `blesec`'s first run of that day had expected as 405.
