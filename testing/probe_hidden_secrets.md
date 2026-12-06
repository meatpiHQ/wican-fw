# The secrets the device no longer returns, on the page: probe

Command: `cd tools/webui_preview && MEATPI_COMPONENTS_PATH=<live components tree> python make_preview.py --fresh && node probe_hidden_secrets.mjs`

Needs: nothing but Node and the preview (no device). The index row and the other stages: [../TESTING.md](../TESTING.md). The device side of the same change: leg `b10` of [backup.md](backup.md) and the check `s0_hidden_keys_are_served_hidden` of [settings_sweep_bench.md](settings_sweep_bench.md).

**What it covers** (prints `HIDDEN SECRETS PROBE PASS`, 26 checks). Since 2026-12-03 a settings answer hides four keys besides the passwords: the Bluetooth passkey (`ble_manager.passkey`, a number, served as `null`), the dongle's SIM PIN (`espnetlink.sim_pin`) and the two Home Assistant webhook addresses (`ha_webhooks.url`, `url2`), served as `""`. The same value sent back keeps what the device holds; a key left out of a save takes its default. The probe drives the three pages over the mock API, which hides and keeps these keys the way the device does and records the body of the last save (`__mockState.lastPut`).

The story: a field that the device answers with a blank looks empty, and a page that sent a blank for "no value" could no longer take a stored value away. So the page had to say that a value is stored without showing it, and had to get another way to remove one.

- The Bluetooth passkey (Settings > Bluetooth): the field is empty and its hint reads "unchanged, type to replace"; the stored number is nowhere in the page; a save that changes another key of the card sends `null` for the passkey and the device keeps its own; a typed passkey goes out as a number and is stored; a passkey typed and blanked again is `null` (keep), never 0, which would be the passkey 000000.
- The SIM PIN (USB > Settings): a masked field, empty, with the same hint, with Show and Remove; the help says a blank keeps it and Remove means no PIN; a save that does not touch it sends `""` and the device keeps its PIN; Remove changes the hint to "Will be removed when saved" and leaves the key out of the save, after which the device holds none; typing after Remove takes the Remove back; a typed PIN is sent and stored.
- The webhook addresses (Automate > Home Assistant): two plain text fields (an address is typed in clear), empty, with the hint, each with Remove and without Show; a save that does not touch them sends `""` for both and the device keeps both; Remove on the failover address leaves it out and keeps the first; a typed address replaces the stored one.
- No script error on any of the three pages.

Only `ble_manager.passkey` is treated as a hidden number (the page's `HIDDEN_NUM`). Another key named `passkey` (`ble_central_bench.passkey`, a bench component) is a plain number the device returns: a blank there is still 0.

## Records

- 2026-12-03, the first run with the change: `HIDDEN SECRETS PROBE PASS` (26 checks). The probes of the neighbouring pages beside it, all green: `probe_automate.mjs`, `probe_ble_ram.mjs`, `probe_espnetlink.mjs`, `probe_ap_password.mjs`, `probe_push_reason.mjs`, `probe_destinations.mjs`, `probe_backup.mjs`.

## Traps

- The mock must hide the four keys itself (`tools/webui_preview/mock_api.js`): over a mock that returned them, the page would show the stored values and every check on the hint would fail for the wrong reason.
- `preview.html` is generated: run `make_preview.py --fresh` after a change of the page or of the mock, or the probe reads the old page.
- A save goes through the restart question: the probe clicks Submit, then Continue, and reads the body the mock kept.
