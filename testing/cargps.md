# The car's own GPS as a position source, on the device

Command: `.\test.ps1 cargps` (the bench unit: `-DeviceId 14c19f457fd9`), or by hand `python tools/testbench/obd/car_gps_bench.py [--dut localhost:18081] [--pcan PCAN_USBBUS1] [--usb-wait 45] [--no-page] [--out DIR]` behind `ssh -N -L 18081:<the unit's address>:80 rpi001`

Needs: the main firmware on the unit on the bench AP, ECU sim v2 as the car, the PC's PCAN on the unit's bus at 500 kbit/s, the supply above the sleep voltage; for the page leg node, Chrome and the Playwright devDependency of tools/webui_preview. A USB GPS receiver on the unit's connector with a view of the sky adds one check (below); the stage passes without it and says so.

The index row and the other stages: [../TESTING.md](../TESTING.md).

**The car's own GPS** (prints `CAR GPS PASS`; about 3 min, three planned restarts, four when the USB receiver has a fix; components pull requests 19 and 20 by overkillthemighty with wican-fw 1117, taken over 2026-12-11). The claim: a car whose AutoPID table has parameters named `GPS_LAT` and `GPS_LON` gives the unit a position (the component `car_gps`), with `GPS_ALT`, `GPS_SPEED`, `GPS_HEADING` and `GPS_HDOP` when the table has them; `usb_acm_cli.gps_sources` says which source `GET /api/gps` serves (the first of the list with a live fix, default `usb,link,car`), and the source that is served is the one published as the `gps_*` values.

## Tools, wiring, procedure

- **Tools:** a PEAK PCAN-USB on the PC with python-can (`interface="pcan"`); ECU sim v2 with its HS CAN at 500 kbit/s, 11-bit OBD answers on; Python 3 on the PC; for the page leg node 20 or later, Chrome and Playwright (`npm install` once in `tools/webui_preview`).
- **Wiring:** as for [canfilters](canfilters.md): the unit in ECU sim v2's OBD socket, one PCAN channel on the simulator's DB9 J2 (that same bus). The bench finds the channel by listening while the unit asks the car one request, so swapped plugs do no harm.
- **The car:** the PCAN sends two frames every 100 ms. `0x4A0` carries the latitude and the longitude as two signed 32-bit counts of microdegrees, `0x4A1` the heading (0.1 degree), the speed (km/h), the altitude (m + 1000) and the dilution of precision (0.1). The bench's table reads them with two CAN filters: `GPS_LAT` = `[S0:S3]/1000000`, `GPS_LON` = `[S4:S7]/1000000`, `GPS_HEADING` = `[B0:B1]/10`, `GPS_SPEED` = `B2`, `GPS_ALT` = `[B3:B4]-1000`, `GPS_HDOP` = `B5/10`, beside one standard PID so the poller has its usual work. The places are public ones (the Eiffel Tower, the Sydney Opera House), so every value is known. ECU sim v2 stays the bench car and acknowledges.
- **No position of the bench in the log:** a fix from another source than the car (the USB receiver's, when one is on the connector) is the bench's own place. The bench prints it as "valid, source usb, the position withheld" and never as numbers.

## Legs

| Leg | What |
|---|---|
| c0 | preflight: the unit, the build knows `gps_sources` (a build from before the pull requests stops here with a FAIL), the tables and the settings saved, the simulator's HS CAN at 500 kbit/s |
| c1 | the car first (`car,usb,link`, one restart): `GET /api/gps` answers `"source":"car"` with the place, the altitude, the speed in m/s, the heading, the accuracy (the dilution of precision x 5 m), `satellites` 0 and a fresh `age_ms`; `/api/autopid` has the table's own `GPS_*` values and the published `gps_latitude`, `gps_longitude`, `gps_altitude`, `gps_speed`, `gps_heading`, no `gps_satellites`; the standard PID is read between the windows; one I line `a fix from the car` and no line of the log with the place in it |
| c1p | the unit's own page in Chrome (`car_gps_page.mjs`; skipped with `--no-page`): the Status page's GPS row names the car and counts no satellites; a GPS receiver card, when a receiver is on the connector, does not show the car's place as the receiver's; USB > Settings has the GPS card with the receiver's switch and "GPS sources, in order", the three sources in the unit's order, ticked and numbered; Lower priority on the first one changes the rows and stages the new list into Submit Changes; a source unticked leaves the staged list; nothing is sent to the unit; no page error |
| c2 | the position follows the frame (the second place, a southern latitude and a longitude beyond 150) |
| c3 | what is no position: a latitude of 91 (the way a table marks a reading the car flagged invalid) is decoded by the table and refused as a position, 0/0 too; the last position stays served with a growing age and ends 60 s after the last good frame; `gps_latitude` keeps the last known place; a good frame brings the fix back |
| c4 | `usb,link` (one restart): the table still reads `GPS_LAT`, the car is never served and publishes no `gps_*` value |
| c5 | the default `usb,link,car` (one restart). With a USB fix: it is served before the car's, the car behind it publishes nothing, and with the receiver switched off (one more restart) the car is served from the third place. Without a USB fix: the car is served from the third place, and the bench prints a NOTE that the first case was not run (`c5_usb_fix_met` 0) |
| c6 | a list the unit cannot read is refused when it is saved: `usb,sat`, `car,car` and `usb,,car` each 400 with its sentence, the stored list as it was |
| c7 | restore: the tables and the settings as found, no E line of `car_gps`, `usb_acm_cli` and `autopid`, the poller's stack headroom, the internal heap's floor, only the planned restarts |

The order with two live sources is also a host test (`usb_acm_cli`, `test_gps_sources_walk`): the walk is pure since 2026-12-11, so "a live USB fix stands before the car's, and the car is not even asked" does not depend on the receiver seeing the sky on the day of a run.

## Records

**2026-12-11 02:19, `CAR GPS PASS`: 53 checks, 171.9 s, three planned restarts** (`test-reports/2026-12-11_0219_cargps.md`), on firmware `dev-v6` 5120264 with wican-fw 1117 and components `main` 62c0a24 with pull requests 19 and 20 and our part on top, uncommitted (image 4,516,128 bytes). The fix from the car 1.7 s after the unit answered again behind the restart (8.7 s after its boot by the log line), `{"valid":true,"source":"car","latitude":48.85837,"longitude":2.294481,"accuracy":6,"altitude":35,"speed":15.83,"heading":123.4,"satellites":0,"age_ms":497}`; the second place served 1 s after the frame changed; with a latitude of 91 and then 0/0 the last position aged to 59.5 s and ended, `gps_latitude` still the second place; back 1 s after a good frame; `usb,link`: valid false, no `gps_latitude`; the default order: the car from the third place. The three refusals: `gps_sources: unknown source "sat" (usb, link, car)`, `a source twice "car"`, `an empty item ""`. The page leg 10 checks (the Status row read "±6 m · Car's own GPS"). No E line, the poller's stack headroom 8,952 B, the internal heap's floor 42,856 B.
**Not run in it:** "a live USB fix comes before the car's" (`c5_usb_fix_met` 0). The bench unit's USB connector was cabled to the PC that day, no receiver on it. The host test above covers the order; the leg runs by itself the next time the u-blox is on the connector.

**2026-12-11 08:52, `CAR GPS PASS`: 53 checks, 172 s** (`test-reports/2026-12-11_0852_cargps.md`), on the image that goes into the commits: pull requests 19, 20 and 22 merged, our part on top, the two parts built from pull request 21, uncommitted (image 4,531,280 bytes).

**2026-12-11 04:26, `CAR GPS PASS` on the last image of the night, the tree with all four pull requests** (`test-reports/2026-12-11_0426_cargps.md`, 172 s): the fix 1.9 s after the unit answered again, the optional values 0.3 s behind it.

**2026-12-11 03:00, `CAR GPS PASS` again: 53 checks** (`test-reports/2026-12-11_0300_cargps.md`), on the tree with pull request 22 as well and the order walk of `usb_acm_cli` made pure.

**2026-12-11 03:49, `CAR GPS FAIL`, 2 checks of the bench's own** (`test-reports/2026-12-11_0349_cargps.md`), on the tree with all four pull requests: the fix was served with the first position, and the bench judged the altitude, the speed, the heading and the accuracy in the same look, before the second frame's filter had its window (`altitude 0 m, speed 0 m/s, heading 0`). That is how the component is meant to work (each optional value joins the fix when it arrives); the two runs before were quick enough by chance. The bench now waits for the optional values (up to 10 s, `c1_optional_values_after_the_fix_s`).

**2026-12-11 02:11, the same stage on the build before (firmware 5120264, components 62c0a24, no pull request): `CAR GPS FAIL: c0_the_build_knows_gps_sources`** (`test-reports/2026-12-11_0211_cargps.md`): `usb_acm_cli` has `cli`, `console`, `gps` and no `gps_sources`, `GET /api/gps` valid false. The stage stopped there and left the unit as found.

## Traps

- **The page mock missed the setting.** `tools/webui_preview/extract_mocks.py` builds the mock's settings from the C field tables and skipped a string whose default is a macro (`SETTINGS_STR("gps_sources", 24, USB_ACM_GPS_SOURCES_DEFAULT)`), silently: the mock page never drew the order rows, so the probe could not see them. The tool resolves such a macro since 2026-12-11 (the component's own `#define NAME "text"`) and stops with a sentence when it cannot. `fw_update.base_url` had been missing from the mock for the same reason.
- **A source named wrongly on the page as merged.** With the car as the source the Status row read "0 satellites · ±6 m · ESPNetLink" (or "USB receiver" with a receiver on the connector), and the GPS receiver card showed the car's place as the receiver's. Reproduced on the mock first (`probe_usb_gps.mjs`, three red checks on the page as merged), fixed in `web_ui_v2`, green on the mock and in leg c1p.
- **`usbgps` reads the card by its title.** The card on USB > Settings is "GPS" since pull request 20; `usb_gps_ui_check.mjs` looked for "USB GPS receiver" and is updated. The stage itself was not run on 2026-12-11 (it needs the u-blox on the connector).
