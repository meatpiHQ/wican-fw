# A firmware that makes the admin password mandatory: the first password, no removal

Command: `.\test.ps1 firstpw` (= `python tools\testbench\wifi\first_password_bench.py --dut localhost:18081 --dut-ip <the DUT on the bench AP> --pi rpi001 --image-setup <build_setup\...bin> --image-plain <build\...bin> [--restore-only]`; the stage opens the tunnel through rpi001 and names the two images itself).

Needs: rpi001 (the tunnel, and the two firmware files are sent from it), and BOTH builds on the PC: `.\build.ps1` (the plain build in `build\`) and `.\build.ps1 -SetupRequired` (the build with the first-use rules in `build_setup\`). The unit must be on the plain build, with no password stored, at the start. Prints `FIRST PASSWORD PASS`, three planned restarts (the update, one asked for, the update back).

The index row and the other stages: [../TESTING.md](../TESTING.md). The feature: `http_server_manager`'s README in the components repo, "A mandatory password"; the routes: `components/HTTP_API.md` section 1b. The password as its owner's choice (a plain build) is the stage [httpauth.md](httpauth.md). The page's side (the form for the first password) is checked without a device: `node tools/webui_preview/probe_first_password.mjs` (`FIRST PASSWORD PROBE PASS`).

## What it answers

Items A2 and A5 of the EU cybersecurity list (EN 18031): the admin password is mandatory, and a unit that was in use without one keeps running after the update but shows nothing until its owner has set one. In the firmware this is the build option `CONFIG_WICAN_SETUP_REQUIRED`, off in a plain build (2026-12-04): a client that cannot give a password stops working on a unit with the rule, so the Home Assistant integration with app tokens has to be released first, and every bench has to carry a credential. The stage is how the rule is tested until then.

## What it covers

The bench sends the build with the rules to the unit the way a user's update arrives (`POST /api/ota/upload` with its SHA-256), so the unit in front of the legs is "a unit that was in use, after the update": its settings as they were, `auth_enabled` off, no password stored.

- **P** as found: the plain build (`"mandatory":false` in `GET /api/auth/state`), no password asked for and none stored. Anything else stops the run before it changes the unit.
- **U** the update is taken and the unit comes back saying `"mandatory":true`.
- **F1** the state before anything is set: `required` true, `password_set` false, `authenticated` false, `how` `none`.
- **F2** nothing else answers: the status, the settings list, a settings write, the submit, the log, the token route, and the status asked the way the page asks, are all 401 with the body that says no password is set yet and a `Bearer` challenge (never `Basic`: a browser's own prompt could not answer it). `POST /api/auth/login` is 409.
- **F3** a password that such a request shows opens nothing and is not counted as a wrong one (five in a row, no wait); a token that is none is 401.
- **F4** the page itself is served; a path that is no file of the page is 401.
- **F5** a WebSocket handshake is refused with 401.
- **F6** the first password is not taken from another site's page (403), too short (400), empty (400, with the word mandatory), or without a body (400); none is stored by any of them.
- **F7** the first password is set without a current one (`200`), and the device asks for it at once: 401 without it (the ordinary answer now, with the `Basic` challenge for a stock browser), 200 with it. The state says required, set, mandatory.
- **F8** the stored switch `auth_enabled` is off, as found, and has no say. The log of that boot has the one W line that said the page asks.
- **F9** the password cannot be removed: 400 with the right current password (the answer says mandatory), 403 without one. It still opens the device.
- **F10** it can be changed with the current one: the old one is 401, the new one 200.
- **F11** after a restart the password is asked for.
- **R** the way back: the plain build is uploaded with the password, the password is removed there (on a plain build with the switch off nothing asks for it), the settings are as found, only the planned restarts happened, no new E line.

## What it does not cover

- **The page in a browser on the unit**: the form is the probe's subject (`probe_first_password.mjs`, over the mock API). Nobody opened the unit's page in a browser in this stage.
- **Home Assistant against a unit that waits for its first password.** The integration gets 401 and is expected to open its password dialog; that is not run here. It belongs to item A8 (the clients first).
- **The other benches on a build with the rules.** They carry no credential and get 401 from such a build: by design the stage puts the plain build back. Before the option is switched on for a release, every bench needs a credential.
- **Bluetooth.** A request over a paired link is refused like any other while no password is set (the link can set the first one through the same route); not run here.
- **The factory default mode** (item A1: no radio until the button is held). Not built yet; this stage is the admin password alone.

## Traps

- **A run that dies leaves the build with the rules on the unit**, and every other bench then gets 401. `python tools\testbench\wifi\first_password_bench.py --dut <host:port> --dut-ip <address> --pi rpi001 --image-setup <file> --image-plain <file> --restore-only` puts the plain build back and removes the password. The password is `bench-auth-2026` or `bench-auth-2026-b` (any user name), or none is set yet (the restore then sets the first one, because no upload passes before it).
- **The plain build in `build\` must be the one the unit ran before**, or the unit ends on another firmware than it started on. The stage does not check that; the build's SHA-256 is in the stage's log.
- **`build_setup\` is a full second build tree** (about the size of `build\`). It is written new from the tracked `sdkconfig` plus the one option at every `.\build.ps1 -SetupRequired`, so it follows the release configuration.
- **The restart history can start anew at an update** (the external-RAM layout of two images differs: [httpauth.md](httpauth.md), the record of 2026-12-04). The check R2 then counts the restarts since and says so.

## Records

**2026-12-04 04:51, the first run: `FIRST PASSWORD PASS`, 18 checks, 0 failed, 135 s** (the build with the rules `4a674f5b...`, 4,427,392 bytes; the plain build `e6cddb0c...`, 4,427,264 bytes; `test-reports/2026-12-04_0451_firstpw.md`).

- **U:** the update was taken into `ota_0` and the unit came back saying `"required":true,"password_set":false,"authenticated":false,"how":"none","mandatory":true`.
- **F2:** the status, the settings list, a settings write, the submit, the log, the token route and the status asked the way the page asks: all seven 401 with the body that says no password is set yet and the `Bearer` challenge; the login route 409 (`no admin password is set yet: there is nothing to log in to`).
- **F3:** five requests in a row that showed a password: 401 each, no wait afterwards (`retry_after` 0); a token that is none: 401.
- **F4, F5:** the page's own file 200, a path that is no file of the page 401, a WebSocket handshake `HTTP/1.1 401 Unauthorized`.
- **F6:** from another site's page 403; `the password is too short: 8 characters at least` (400); empty: `the admin password is mandatory: it can be changed, not removed` (400); without a body 400; nothing stored by any of them.
- **F7:** the first password set with `{"new"}` alone (200); at once 401 without it, now with the `Basic` challenge, and 200 with it; the state `required`, `password_set`, `mandatory` true, `how` `password`.
- **F8:** the stored document still `{"auth_enabled":false}`; the boot's W line `no admin password is stored: the page asks for one, every other request is refused until it is set`.
- **F9, F10, F11:** the removal 400 with the right current password and 403 without one; the change 200, the old password 401, the new one 200; after a restart 401 without and 200 with it.
- **R:** the plain build back in `ota_1` (`"mandatory":false`), no password stored and none asked for, the settings as found, three planned restarts (boot count 41 to 44) and no other, no new E line. The restart history was kept across both updates this time (the two builds have the same external-RAM layout).

**2026-12-04 09:54, the final build of the day: `FIRST PASSWORD PASS`, 18 checks, 0 failed, 134 s** (the build with the rules `4a0d6ba7...`, 4,459,968 bytes; the plain build `8516e2aa...`, 4,450,208 bytes; `test-reports/2026-12-04_0954_firstpw.md`). The same 18 checks with the same answers on the code as it is after signed firmware, the security log and the full factory reset went in: the update taken into `ota_0`, seven routes 401 with the `Bearer` challenge and the login 409 while no password is set, the first password set and asked for at once, the removal refused (400 and 403), the change taken, the password asked for after a restart; the plain build back with no password stored, three planned restarts (boot count 3 to 6) and no other, no new E line.

**2026-12-05 11:50, after the compliance pass of that day: `FIRST PASSWORD PASS`, 18 checks, 0 failed, 138 s** (the build with the rules `224dd65c...`, 4,460,368 bytes; the plain build `a00b924c...`, 4,450,416 bytes; `test-reports/2026-12-05_1150_firstpw.md`). The code is the same as on 2026-12-04 but for what the check against the change rules and the component standard moved: `first_setup` has a settings document of its own now (`{cli}`, the console command `setup` is registered at its apply), statics went to external RAM, the settings registry holds 64 entries. The same 18 checks with the same answers: the update taken into `ota_1`, seven routes 401 with the `Bearer` challenge and the login 409 while no password is set, the first password set and asked for at once, the removal refused (400 and 403), the change taken, the password asked for after a restart; the plain build back with no password stored, three planned restarts and no other, no new E line. The restart history started anew at both updates this time (boot count 58 to 1): the build on the unit was the one of 2026-12-04, and the two builds of this day do not have the same external-RAM layout (the link maps: `.ext_ram.bss` starts at `0x3c420000` in the plain build and one 64 KB page later in the build with the rules, whose image is the larger one, and it is 280 bytes longer there, 267 of them the statics `first_setup` keeps in external RAM since this day). The bench says so and counts the restarts it asked for.
