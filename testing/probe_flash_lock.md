# ECU flash lock bar probe

Command: `cd tools/webui_preview && MEATPI_COMPONENTS_PATH=<live components tree> python make_preview.py --fresh && node probe_flash_lock.mjs`

Needs: PC, node + jsdom. The path is the folder that holds `web_ui_v2` (the repository's `components` folder, not its root: with the root `make_preview.py` stops with "no components tree with web_ui_v2 found" and a probe run after it reads the old `preview.html`).

The index row and the other stages: [../TESTING.md](../TESTING.md). The lock itself on a unit: [flashlock.md](flashlock.md).

**ECU flash lock bar probe** (prints `FLASH LOCK PROBE PASS`, 42 checks, ~70 s: one leg waits for the page's own 30 s read; 2026-11-30).

## What it answers

Whether the web page tells its user that the vehicle bus is locked by an ECU flash, on every view, and lets them leave that state.

A script that flashes an ECU locks the device from its point of no return (meatpi-components pull request 18). A run that fails there, or a restart in the middle, keeps the bus locked: no polling, no OBD app, and until this bar a web page that looked like any other day (the way out was a POST by hand). The bar sits under the header, reads `GET /api/scripts/status?brief=1` at the page's start, every 30 s and at once when the device comes back, and shows while the lock is not `idle`:

- `failed`, `recovery` (the fault kind): `An ECU flash did not finish ("<label>"). The vehicle bus is locked: no polling and no OBD apps until the flashing tool recovers it, or you release the lock.` with one button on the right, `Release…`. The button opens a dialog that names the flash, says the ECU may not start, points at the tool's recovery first, and posts `/api/scripts/release {"ack": true}` on `Release the lock`.
- `committed` (the warning kind, no button): `A script is writing an ECU ("<label>"). Settings cannot be saved and WiCAN cannot be restarted until it ends.`

## What it covers

| Leg | What is asserted |
|---|---|
| `A` an idle device | the page asks for the lock in its brief form at the start; the bar sits in the content area above the page; nothing shows |
| `B` a flash fails | the page finds out by its own read within 36 s, with one read and not a flood; the text, the label, the fault kind, one button on the right; the bar stays on Quick Setup, Automate, Settings and Status |
| `C` Release asks first | the dialog's title, the label, `That ECU may not start`, the recovery hint; two actions with the release as the danger one; Cancel posts nothing; the confirmation posts once with `{"ack": true}`, the bar goes, `Lock released` |
| `D` a restart in the middle, a record that will not erase | `recovery` shows the bar; the dialog says a restart interrupted it; the device's answer `record_kept` gets a dialog of its own with the device's sentence (`released for this start; ... the next start locks again`), not a passing toast |
| `E` a flash being written | the warning text, the warning kind, no Release; it clears when the flash ends well |
| `F` the lock is gone by the time the owner confirms | a flash without a label reads without brackets; the device's 409 is shown in its own words (`Not released: nothing to release ...`) and the bar follows the device |
| `G` a label is text | a label with markup in it is shown as text in the bar and in the dialog, no element is made of it |
| `H` the device goes away and comes back locked | the bar is there within 6 s of the page being online again (measured 2.9 s), not at the next 30 s read |
| `I` a device without the route | no bar, and a bar that was up comes down when the route stops answering (a 404) |
| last | no page errors |

After leg `B` the lock's changes are followed through the page's own `refreshFlashLock()`, so the probe does not wait 30 s nine times.

## What it does not cover

- A real device: the lock's states, the gates and the release on a unit are [flashlock.md](flashlock.md) (the bench asks the same brief status, check `P2`).
- The Scripts page: it has no view of a running flash (progress, a prompt's answer); a flashing tool drives those over the API.
- A browser's layout: jsdom has none. The bar reuses the SD card bar's style rules.

## Records

**2026-11-30, the page with the bar over the mock: `FLASH LOCK PROBE PASS`, 42 checks.** Beside it on the same page: `SMOKE PASS: 24 routes, 0 errors`, the Scripts page probe (`PROBE: all checks passed`), `NEWCAR PROBE PASS (14 checks)`, and `SD CARD PROBE PASS` twice.

**The SD card probe on the way (same day).** With the bar in the page, `probe_sdcard.mjs` failed one check every time (`the bar stays for the still unreadable card`), and on the page without the bar it failed two others and stopped with an exception (the File Manager tile). Both were samples at a fixed instant: the first compared the page's 3 s read of the device with the mock's 600 ms format, 7 to 31 ms apart on the old page; the bar's extra request at the start moved the page's read by about 70 ms, into the format. The page itself behaves as before (the SD bar hides while a card formats and is back at the next read). Those two checks wait for the page now: [sdformat.md](sdformat.md).
