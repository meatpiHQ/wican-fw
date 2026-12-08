# The Certificates card says how certificate dates are treated: probe

Command: `cd tools/webui_preview && MEATPI_COMPONENTS_PATH=<live components tree> python make_preview.py --fresh && node probe_cert_dates.mjs`

Needs: nothing but Node and the preview (no device). The index row and the other stages: [../TESTING.md](../TESTING.md). The device side of the same change: [tlsout.md](tlsout.md).

**What it covers** (prints `CERT DATES PROBE PASS`, 15 checks). The Certificates card of the System page over the mock's `/api/certs`.

The story: since 2026-12-08 the unit checks the dates of a server's certificate (the EU cybersecurity list's item C6). It needs its clock for that. A unit whose clock is not set does not judge the dates until it is (Ali's decision of that day: "check once the clock is set"), except that a certificate that ran out before the firmware was built is refused either way. `dates` of `GET /api/certs` says which of the two holds (`judged`) and the day (`floor`). The card follows Ali's rule for the pages, simple and clean: nothing new while the dates are judged, ONE note while they are not.

- The clock set (`dates.judged` true): the card as it was, its list of sets, no note.
- The clock not set: one note of the warning kind (not a red one, nothing is broken). It reads: `WiCAN's clock is not set, so it does not check the dates of a server's certificate yet. Connections still work. A certificate that ran out before 2026-12-07 is refused all the same. The dates are checked as soon as the time is known (it is set from the internet when WiCAN is online).` The list of sets stays under it. No long dash in it.
- No floor day in the answer (`floor` empty): the note without the sentence about it.
- A firmware that sends no `dates` (older): the card as it was, no note, no script error, also with the clock not set.
- The Status page's Clock row is the sentence it was (`not set, waiting for an internet time sync (log rows carry the uptime since boot)`): the note lives on the Certificates card only. A first draft put the words about certificates into that row too; it was taken out again before the first run (the row is read at a glance, and `probe_logger_clock.mjs` holds its sentence).

The words for a refused certificate on the Home Assistant card are [probe_push_reason.md](probe_push_reason.md); the Updates card's sentences for the update server's certificate are five scenes of `probe_fw_update.mjs` (`cert_expired`, `cert_future`, `cert_name`, `cert_untrusted`, `cert`: the check line reads the sentence, not the device's code).

## Records

- 2026-12-08, the first run: `CERT DATES PROBE PASS` (15 checks). Beside it, on the same preview: `PUSH REASON PROBE PASS` (39 checks, 35 before: the one scene of `cert` became five), `FW UPDATE PROBE PASS` (68 checks, ten of them the new scenes), `LOGGER CLOCK PROBE PASS`, `probe_automate.mjs` `PROBE PASS`, `smoke.mjs` `SMOKE PASS: 24 routes, 0 errors`.

## Traps

- The mock's `dates` follows the clock preset (`__mockPreset.clockUnset`). `__mockPreset.certDates` replaces it: an object to set `judged` and `floor`, `null` to take the key away (the older firmware).
- The card is on the System page under its Certificates tab; it is in the document whichever tab shows, so the probe finds it by its title and does not click the tab.
- The note is looked for inside `.cert-dates` of the card: other notes of the page (the admin password's, the https one) are not it.
