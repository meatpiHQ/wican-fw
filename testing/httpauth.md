# The admin password, on the web server and on a WebSocket, and the app tokens

Command: `.\test.ps1 httpauth` (= `python tools\testbench\wifi\http_auth_bench.py --dut localhost:18081 [--restore-only]`; the stage opens the tunnel through rpi001).

Needs: rpi001 (the tunnel). Prints `HTTP AUTH PASS`, 23 checks, about a minute, four planned restarts of the DUT (the password on, a restart asked for with a token, another password, the password off).

The index row and the other stages: [../TESTING.md](../TESTING.md). The feature: `http_server_manager`'s README in the components repo, "Admin password" and "App tokens"; the routes: `components/HTTP_API.md` section 1b.

## What it covers

`http_server_manager.auth_enabled` ships off. The bench switches it on with a password of its own (`bench-auth-2026`, the constant `BENCH_PW` of the script), checks both sides, and switches it off again in its `finally`.

| Check | What is asserted |
|---|---|
| A1 | a request without the password is answered 401 with `WWW-Authenticate: Basic` (the browser's own prompt) |
| A2 | the same request with `Authorization: Basic`, any user name, is 200 |
| A3 | with the `wican_auth` cookie it is 200 |
| A4 | a wrong password is 401 |
| W1 | a WebSocket handshake on `/ws/obd` without the password is refused |
| W2 | a handshake with the password is accepted, and the session then stays a WebSocket: a carriage return and `ATI` sent as frames are answered with frames (the OBD chip's prompt and identification), everything the unit sends parses as frames, no `HTTP/1.` text anywhere in the stream |
| T1 | `POST /api/auth/token` with the password answers a token of the form `wct_` + 32 hex digits; the token is accepted as Bearer, as the Basic password and as the cookie; the same token with its last digit changed is 401 |
| T2 | `GET /api/auth/tokens`, asked with the token: the name, a creation time, at least three uses, `cap` 8, and neither the token nor a hash in the body |
| T3 | a token cannot create tokens (403), a request without a secret cannot (401), an empty name, a name of 32 characters and a name with a double quote are refused (400), and the table still holds one name |
| T4 | the same name again: a new token, the old one is 401, still one name |
| T5 | a WebSocket handshake with the token as Bearer is accepted |
| T6 | `POST /api/restart` asked for with the token restarts the unit, and the token is accepted after the boot (the NVS record) |
| T7 | eight names are taken (one of them `bench #8 & co`: a space, a `#` and an `&`) and every one of the eight tokens is accepted; the ninth name is refused with 507 |
| T8 | a token revokes itself (200, then 401) and no other name (403); an unknown name is 404; the password revokes any name, the one with the space, the `#` and the `&` by its encoded name |
| T9 | the admin password is changed (`bench-auth-2026-b`, one restart): every token is 401, the old password is 401, the list is empty, and the boot wrote ONE line about it, a W |
| R1 to R4 | the password off again and the settings as found, only the four planned restarts, no new E line, and with the password off no token is left and none is handed out (409) |

W2 is why the bench exists. The password check sits at one choke point, a trampoline in front of every handler, and the web server calls a WebSocket route's handler again for every data frame of an open session. A frame has no HTTP headers, so the check found no password and answered the frame with a complete HTTP 401, written into the WebSocket stream. With the password on, no WebSocket channel worked: the terminal, the CAN monitor, the live values and the log tail of the web page all run on one. Since 2026-11-18 the frames of a session that passed its handshake are not checked again.

The T legs came with GitHub issue #1106 (2026-11-29): the Home Assistant integration had no way to send the admin password, so with it on its catch-up, its buttons, its firmware update and its webhook registration were all refused. The device now hands an app a secret of its own for the password, shown once, and keeps only its hash.

## Records

**2026-11-18 11:17, the firmware before the fix (image `c7da4e55...`): `HTTP AUTH FAIL`, 9 of 10.** A1 to A4, W1 and the handshake of W2 green; W2's frames red: 3,610 bytes came back, none of them a frame, starting `HTTP/1.1 401 Unauthorized\r\nContent-Type: application/json`. Report `test-reports/2026-11-18_1117_httpauth.md`.

**2026-11-18 11:22, with the fix (image `b4037fdd...`, uncommitted): `HTTP AUTH PASS`, 10 checks, 27 s.** W2: two frames, 28 bytes, `STOPPED` with the prompt (AutoPID had the chip) and `ELM327 v2.3` with the prompt. Report `test-reports/2026-11-18_1122_httpauth.md`.

**2026-11-29 17:25, the token legs on a firmware without the routes (image `13e46235...`, the build before them): `HTTP AUTH FAIL`, 10 of 11.** A1 to W2 green; T1 red: `POST /api/auth/token` with the right password is answered `405 Specified method is invalid for this resource`. The other T legs do not run without a token. Report `test-reports/2026-11-29_1725_httpauth.md`.

**2026-11-29 17:27, with the app tokens (image `d190232c...`, uncommitted): `HTTP AUTH PASS`, 22 checks, 52 s.** T2's list: `{"auth_enabled":true,"cap":8,"tokens":[{"name":"bench one","created":1795933663,"uses":4}]}`; T3: 403, 401, 400, 400, 400; T6: boot_count 2 to 3 and the token accepted after it; T7: seven more names 200, the ninth `507 {"error":"all 8 tokens are in use: revoke one first"}`; T8: 403, 200, 401, 404, 200, 401, six names left; T9: `W (1453) http_server_manager: the admin password is not the one 7 app token(s) were made under: revoked`; R4: `{"auth_enabled":false,"cap":8,"tokens":[]}` and `409`; boot_count 1 to 5 for four planned restarts, no new E line. Report `test-reports/2026-11-29_1727_httpauth.md`.

**2026-11-29 18:36, the same with the web page's token list in the image and a name the query string must encode (image `3c2d06e3...`, uncommitted): `HTTP AUTH PASS`, 23 checks, 52 s.** T8's new check: `DELETE /api/auth/token?name=bench%20%238%20%26%20co` 200, that token 401 afterwards, five names left. The page's own list against the real routes was checked the same hour in Chrome on the unit (`internal/issue_1106/tools/page_on_unit.py`, `PAGE ON UNIT RUN PASS`: three apps listed with their times, a revoke of `Garage tablet #2 & co` from the page, a page signed in with an app token refused for another app's token). Report `test-reports/2026-11-29_1836_httpauth.md`.

## Traps

- A run that dies between the first and the last restart leaves the password ON: the unit then answers 401 to every bench. The password is `bench-auth-2026` with any user name (`bench-auth-2026-b` when the run died after T9), and `python tools\testbench\wifi\http_auth_bench.py --dut <host:port> --restore-only` switches it off (it tries both). The bench also does that by itself when it finds the unit locked at its start.
- The bench refuses to start when a password is already on and it is not its own: it cannot restore what it cannot read (`GET` returns `auth_password` as an empty string, and an empty string on `PUT` keeps the stored one).
- After a run the unit keeps the bench's second password as its stored secret, switched off. That is the settings contract (an empty string keeps the secret); nothing asks for it while `auth_enabled` is false.
- **The run revokes every app token the unit held.** A token lives under the admin password it was made under, and the bench sets its own. A unit that an integration was paired with (a Home Assistant on the bench) has to be paired again afterwards.
- A firmware without the token routes answers T1 with 405 and the bench skips T2 to T9 and R4: ten checks pass, one fails. That is the record of 17:25, not a rig fault.
- W2 reads the OBD chip through `/ws/obd`, so it needs the factory bridge `br_obd` (OBD chip to `ws_obd`). With AutoPID on the first answer is `STOPPED`: the check only asks for frames, not for a particular answer.
