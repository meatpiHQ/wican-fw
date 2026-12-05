# The admin password: the stored hash, the logins, the delay, requests from another site, the app tokens

Command: `.\test.ps1 httpauth` (= `python tools\testbench\wifi\http_auth_bench.py --dut localhost:18081 [--restore-only]`; the stage opens the tunnel through rpi001).

Needs: rpi001 (the tunnel). Prints `HTTP AUTH PASS`, 50 checks, three planned restarts of the DUT (the switch on, a restart asked for with a token, the switch off). The run sits out the delays it provokes itself (1, 2 and 4 s, some of them twice).

The index row and the other stages: [../TESTING.md](../TESTING.md). The feature: `http_server_manager`'s README in the components repo, "Admin password" and "App tokens"; the routes: `components/HTTP_API.md` section 1b. The page's side of it (the login form, the password dialog) is checked without a unit: `node tools\webui_preview\probe_login.mjs`.

## What it covers

`http_server_manager.auth_enabled` ("Require a password") ships off and the unit stores no password. The bench switches it on, sets a password of its own with the route (`bench-auth-2026`, the constant `BENCH_PW` of the script), checks every side of it, and leaves the unit as found in its `finally`: the password removed (`POST /api/auth/password` with an empty `"new"`), the switch off.

| Check | What is asserted |
|---|---|
| P1 | as found: `GET /api/auth/state` says no password is asked for and none is stored (`how` is `open`, `min_length` 8) |
| P2 | the switch on with no password stored: the device stays open, and the boot says so in ONE line, a W |
| P3 | a password that breaks the rule is refused with the reason (7 characters, a tab inside, no `"new"` at all) and none is stored |
| P4 | a password set by the route holds at once, without a restart: the next request without it is 401 |
| P5 | the password is no setting: the settings document has the switch and no key with `password` in its name (since 2026-12-05 it also holds `https` and `plain_http`), and a document that brings `auth_password` is refused (400) with the route's name in the reason |
| A1 | a request without the password is answered 401 with `WWW-Authenticate: Basic`; the page's own request (`X-WiCAN-Page`) gets `Bearer` instead, so the browser's prompt stays away |
| A2 | with `Authorization: Basic` (any user name) and with `Bearer` it is 200 |
| A3 | the cookie `wican_auth` of the first design is not read any more: 401 |
| A4 | a wrong password is 401 |
| A5 | without a login the page itself and the state route are served; a path that is no file of the page is not |
| W1 | a WebSocket handshake on `/ws/obd` without the password is refused with the `401` a route gives, and its challenge is `Bearer`, not `Basic` (since 2026-12-04; before, the connection was closed without an answer) |
| W2 | a handshake with the password is accepted, and the session then stays a WebSocket: a carriage return and `ATI` sent as frames are answered with frames, everything the unit sends parses as frames, no `HTTP/1.` text anywhere in the stream |
| W3 | the session's end (since 2026-12-05): the client's close frame is answered with a close frame of two bytes, and no `HTTP/1.` text follows it in the stream |
| S1 | `POST /api/auth/login` with a wrong password: 401 and no cookie; with the right one: 200 and `wican_session` (32 hex digits; `Path=/`, `HttpOnly`, `SameSite=Strict`) |
| S2 | the cookie opens a route and the state says `session`; one digit off, or the same value under another cookie's name, is 401 |
| S3 | a WebSocket handshake with the cookie is accepted |
| S4 | a logout ends the login it is asked with (its cookie is 401 afterwards, the browser is told to drop it) and no other |
| X1 | a change with another site's `Origin` is refused with 403, with and without the password; with this host's `Origin`, and with none, it passes |
| X2 | a route asked for with `Sec-Fetch-Site: cross-site` or `same-site` is 403, before the password is looked at; `same-origin` and `none` are 200; the page itself may be opened from anywhere |
| X3 | behind a reverse proxy: the first `X-Forwarded-Host` stands for the `Host`, and the browser's own `same-origin` passes where the two names differ |
| X4 | a WebSocket handshake with another site's `Origin` is refused (403), with this host's it is accepted |
| X | the log has the refusals: W lines, and not one for every request |
| T1 | `POST /api/auth/token` with the password answers a token of the form `wct_` + 32 hex digits; the token is accepted as Bearer and as the Basic password, not as a cookie; one digit off is 401; a token cannot log in |
| T2 | `GET /api/auth/tokens`, asked with the token: the name, a creation time, its uses, and neither the token nor a hash in the body |
| T3 | a token cannot create tokens (403), a request without a secret cannot (401), a name that is none is refused (400); a login can (200) |
| T4 | the same name again: a new token, the old one is 401, still one name |
| T5 | a WebSocket handshake with the token as Bearer is accepted |
| T6 | `POST /api/restart` asked for with the token restarts the unit; the token and the password are accepted after the boot (the NVS records), a login from before it is not (the logins are kept in RAM) |
| T7 | eight names are taken (one of them `bench #8 & co`: a space, a `#` and an `&`) and every one of the eight tokens is accepted; the ninth name is refused with 507 |
| T8 | a token revokes itself (200, then 401) and no other name (403); an unknown name is 404; the name with the space, the `#` and the `&` is revoked by its encoded name |
| D1 | three wrong passwords in a row are judged at once: 401 each |
| D2 | from the third on the address has to wait, longer every time (1, 2, 4 s): during a wait no password is judged, the right one included, and the answer is 429 with `Retry-After`, on a route and on the login alike; the state route shows the same number |
| D3 | a login and an app token are not held up by the wait |
| D4 | the wait over: the right password is 200 and the count starts anew (the next wrong one is 401 without a wait) |
| D5 | a token that is none is 401 and counts for nothing: no wait after five |
| D | the log has the wrong passwords with the address, the count and the wait (W lines), and not the password that was tried |
| C1 | the password is not changed by a token (403), with a wrong or a missing current password (403), or to one of 7 characters (400) |
| C2 | the right current password changes it (`bench-auth-2026-b`): 200, at once and without a restart; the old password is 401, the new one 200, every app token is revoked, the other login ends, the login that changed it stays |
| C3 | the log says who changed it, in one line, and no password, no token and no session value is in the log |
| R1 to R4 | the password removed and the switch off again with the settings as found, only the three planned restarts, no new E line, and with the password off no token is left and none is handed out (409) |

W2 is why the bench exists. The password check sits at one choke point, a trampoline in front of every handler, and the web server calls a WebSocket route's handler again for every data frame of an open session. A frame has no HTTP headers, so the check found no password and answered the frame with a complete HTTP 401, written into the WebSocket stream. With the password on, no WebSocket channel worked: the terminal, the CAN monitor, the live values and the log tail of the web page all run on one. Since 2026-11-18 the frames of a session that passed its handshake are not checked again.

The T legs came with GitHub issue #1106 (2026-11-29): the Home Assistant integration had no way to send the admin password, so with it on its catch-up, its buttons, its firmware update and its webhook registration were all refused. The device now hands an app a secret of its own for the password, shown once, and keeps only its hash.

The P, S, X, D and C legs came with the EU cybersecurity list (2026-12-04, the items E1, A3 and A4): the password is kept as a salted hash in NVS and is no setting any more, the page logs in once and holds a session cookie, wrong passwords are slowed down per client address, and a request made by another site's page is refused. Three legs of before changed their meaning with it: A3 was "the cookie `wican_auth` is accepted" and now asserts the opposite; T1 no longer accepts a token as a cookie; T9 (a change of the password in the settings, one restart, the tokens revoked at the boot) became C1 to C3 (a change by the route, no restart).

## What it does not cover

- **The update from a firmware that kept the password in its settings** (6.0.0-beta.17 and older): the boot after the update turns the stored password into the hash and keeps the app tokens. That is a check of its own with two images, in the records below (2026-12-04, "the real update"); the document step of it has host tests (`.\test.ps1 host http_server_manager`, `test_migrate.c`).
- The 15 minutes after which an address's wrong passwords are forgotten, the hour after which an unused login ends, the eight logins and the eight addresses the tables hold: host tests (`test_session.c`).
- The longest waits (8 to 64 s): the bench stops at 4 s; the doubling up to 64 is a host test.
- What the page does with all of it: `probe_login.mjs` in the preview, and by eye on the unit.

## Records

**2026-11-18 11:17, the firmware before the fix (image `c7da4e55...`): `HTTP AUTH FAIL`, 9 of 10.** A1 to A4, W1 and the handshake of W2 green; W2's frames red: 3,610 bytes came back, none of them a frame, starting `HTTP/1.1 401 Unauthorized\r\nContent-Type: application/json`. Report `test-reports/2026-11-18_1117_httpauth.md`.

**2026-11-18 11:22, with the fix (image `b4037fdd...`, uncommitted): `HTTP AUTH PASS`, 10 checks, 27 s.** W2: two frames, 28 bytes, `STOPPED` with the prompt (AutoPID had the chip) and `ELM327 v2.3` with the prompt. Report `test-reports/2026-11-18_1122_httpauth.md`.

**2026-11-29 17:25, the token legs on a firmware without the routes (image `13e46235...`, the build before them): `HTTP AUTH FAIL`, 10 of 11.** A1 to W2 green; T1 red: `POST /api/auth/token` with the right password is answered `405 Specified method is invalid for this resource`. The other T legs do not run without a token. Report `test-reports/2026-11-29_1725_httpauth.md`.

**2026-11-29 17:27, with the app tokens (image `d190232c...`, uncommitted): `HTTP AUTH PASS`, 22 checks, 52 s.** T2's list: `{"auth_enabled":true,"cap":8,"tokens":[{"name":"bench one","created":1795933663,"uses":4}]}`; T3: 403, 401, 400, 400, 400; T6: boot_count 2 to 3 and the token accepted after it; T7: seven more names 200, the ninth `507 {"error":"all 8 tokens are in use: revoke one first"}`; T8: 403, 200, 401, 404, 200, 401, six names left; T9: `W (1453) http_server_manager: the admin password is not the one 7 app token(s) were made under: revoked`; R4: `{"auth_enabled":false,"cap":8,"tokens":[]}` and `409`; boot_count 1 to 5 for four planned restarts, no new E line. Report `test-reports/2026-11-29_1727_httpauth.md`.

**2026-11-29 18:36, the same with the web page's token list in the image and a name the query string must encode (image `3c2d06e3...`, uncommitted): `HTTP AUTH PASS`, 23 checks, 52 s.** T8's new check: `DELETE /api/auth/token?name=bench%20%238%20%26%20co` 200, that token 401 afterwards, five names left. The page's own list against the real routes was checked the same hour in Chrome on the unit (`internal/issue_1106/tools/page_on_unit.py`, `PAGE ON UNIT RUN PASS`: three apps listed with their times, a revoke of `Garage tablet #2 & co` from the page, a page signed in with an app token refused for another app's token). Report `test-reports/2026-11-29_1836_httpauth.md`.

The records up to here are of the bench as it was before 2026-12-04 (23 checks, the password a setting).

**2026-12-04 04:00, the real update from 6.0.0-beta.17 with a password, an app token and a login (by hand, the unit on the committed image `v6.0.0p-beta.17-2-gdcdeac0-dirty`).** On the old image: `auth_enabled` on with the password as the setting `auth_password`, one restart, the unit answers 401 without it and 200 with it; one app token made (`update check`). Then the new build through `POST /api/ota/upload` (4,426,048 bytes, with its SHA-256). At the first start the log says `the admin password of the settings file is now a salted hash in a record of its own`, `the admin password is stored as a salted hash (PBKDF2-HMAC-SHA256, 10000 rounds)`, `1 app token(s) stored`, and the boot pass of `http_server_manager` took 1,071 ms that one time (the hash). After it: `GET /api/auth/state` says `required` and `password_set` true; a route without a secret 401, with the password 200, with the app token of before 200 (its `uses` counts), with a token that is none 401; the stored document is version 2 and holds `auth_enabled` alone; a login with the password sets the cookie and the state says `session`. The password was then removed by its route (`tokens_revoked` 1, `sessions_ended` 1) and the switch put back. No fault, no E line.

One thing seen at that update that is not the password's: the restart history starts anew (`restart_tracker: prev state invalid`, `boot #1 (fresh state)`, the update's own restart reads `reset=software planned=none/unknown`). The tracker keeps its state in external RAM that is not cleared at a restart, at an address that follows the size of the image's other data there; the two images differ by 1,320 bytes in it, so the new image looks at another place. The stored crash report (NVS) and the crash-loop brake (RTC memory) are kept. True for any update between two images whose external-RAM data differ in size, so for nearly every release; not changed here.

**2026-12-04 04:03, the first run of the new stage on the unit: `HTTP AUTH FAIL`, 49 checks, 1 failed, 73 s** (the build `bec02f7f...`, `test-reports/2026-12-04_0403_httpauth.md`). Red: X4, a WebSocket handshake with another site's Origin. The device did refuse it, but by closing the connection without an answer, where the API list promises 403. The same was true of a handshake without the password (W1 only asked for "no 101" then, so it was green). The fault is older than the password work: the web server closes the connection when the handshake check says no, and the check never sent an answer of its own. Fixed in `http_server_manager` (the check sends the gate's 401, 403 or 429 first), W1 now asks for the 401 and its `Bearer` challenge. Everything else green: the password by its route, the logins, the eight app tokens, the waits after wrong passwords (1, 2, 4 s, 429 with Retry-After), the password change, the restore.

**2026-12-04 04:15: `HTTP AUTH PASS`, 49 checks, 74 s** (the build `da53b888...` with the handshake answer, put on the unit as an update; `test-reports/2026-12-04_0415_httpauth.md`). W1: `HTTP/1.1 401 Unauthorized` with `WWW-Authenticate: Bearer realm="WiCAN"`; X4: `HTTP/1.1 403 Forbidden` for the other site's page and `101 Switching Protocols` for this host's. Three planned restarts (boot count 8 to 11), no unexpected one, no new E line, the settings as found and no password stored at the end.

**2026-12-04 04:50: `HTTP AUTH PASS`, 49 checks, 74 s** (the plain build `e6cddb0c...`, which carries the code of the mandatory password with the rule off; `test-reports/2026-12-04_0450_httpauth.md`). The same 49 checks on the code as it is after that change: `GET /api/auth/state` now has `"mandatory":false`, and nothing else differs for a plain build. Three planned restarts (boot count 38 to 41), no unexpected one, no new E line, no password stored at the end. The build with the rule on is the stage [firstpw.md](firstpw.md).

**2026-12-04 09:56: `HTTP AUTH PASS`, 49 checks, 75 s** (the plain build `8516e2aa...`, 4,450,208 bytes; `test-reports/2026-12-04_0956_httpauth.md`). The same 49 checks on the code as it is after signed firmware, the security log and the full factory reset went in. The sign-ins, refusals and tokens of this stage are filed in the unit's security log now (the stage [seclog.md](seclog.md) reads them); nothing in this stage's answers differs.

## Traps

- **A run that dies in the middle leaves the password ON:** the unit then answers 401 to every bench. The password is `bench-auth-2026` with any user name (`bench-auth-2026-b` when the run died after C2), and `python tools\testbench\wifi\http_auth_bench.py --dut <host:port> --restore-only` removes it and switches the switch off (it tries both). The bench also does that by itself when it finds the unit locked at its start, and then ends red: run the stage again.
- **The bench does not start on a unit that has a password of its own,** or whose switch is on: it could not give the password back (nothing reads it out of the unit). So a unit that an integration is paired with by an app token is never touched; switch the password off and remove it by hand first, and expect to pair again afterwards.
- **After a run nothing of the bench is left:** no password, no token, no login. That is new: before 2026-12-04 the unit kept the bench's second password as its stored secret, switched off.
- **Every client behind the tunnel is one address for the unit** (rpi001's). While the D legs run, any other request from there that brings a password is answered 429 for up to 4 s: a second session's bench on the same unit would see it. The bench lock is what keeps the two apart.
- **"This host" is what the request's `Host` header says:** through the stage's tunnel that is `localhost:18081`, and the X legs build their own `Origin` from the `--dut` argument. A run against the unit's address directly works the same way.
- A firmware without the state route (before 6.0.0-beta.18) fails P1 with "no such route" and runs no further leg; the restore still runs.
- A firmware without the token routes answers T1 with 405 and the bench skips the T, D and C legs and R4.
- W2 reads the OBD chip through `/ws/obd`, so it needs the factory bridge `br_obd` (OBD chip to `ws_obd`). With AutoPID on the first answer is `STOPPED`: the check only asks for frames, not for a particular answer.
- The restart of T6 ends every login (they are kept in RAM): the bench logs in again before the D legs. A check added after T6 that still uses the first login's cookie fails with 401.

**2026-12-05 11:55: `HTTP AUTH PASS`, 49 checks, 75 s** (the plain build `a00b924c...`, 4,450,416 bytes, the code as it is after the check against the change rules and the component standard of that day (statics moved to external RAM, files split at the 700 line limit, the settings registry at 64 entries; no behaviour changed but the two login lines, which are DEBUG now); `test-reports/2026-12-05_1155_httpauth.md`). The same 49 checks with the same answers. The password's record, its copy for the write, the boot's key and the digest of the right password are in external RAM since this day: the password set, changed, removed and compared from there, and kept across the restarts of the run.

**2026-12-05 20:55: `HTTP AUTH FAIL`, 50 checks, 1 failed** (the build with HTTPS, 4,486,144 bytes; `test-reports/2026-12-05_2055_httpauth.md`). Red: P5, and the bench was wrong, not the unit: it asked for a settings document with the one key `auth_enabled`, and the document holds `https` and `plain_http` since that day. P5 now asks what it is there for: the switch is in the document, and no key with `password` in its name is.

**2026-12-05 20:57: `HTTP AUTH PASS`, 50 checks, 86 s** (the same build; `test-reports/2026-12-05_2057_httpauth.md`). The new check W3 was green in both runs: the close frame came back as two bytes and nothing behind it. It is the check for a fault the `https` stage found ([https.md](https.md)): with a password set, a WebSocket session's last frame was answered with `HTTP/1.1 401` in the stream, because the gates asked the IDF's server whether the session is a WebSocket and the IDF says "no" from the moment a close frame arrives. W2 never saw it: it reads the answers to its two commands and then drops the connection without a close frame. In every firmware from the fix of 2026-11-18 (6.0.0-beta.12) on. The web server keeps its own record of WebSocket sessions now.
