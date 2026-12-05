# The full factory reset: the SD card's logs and backup copies and the backup key go too

Command: `.\test.ps1 fullreset -Port COMn` (= `python tools\testbench\wifi\factory_full_bench.py --dut localhost:18081 --dut-ip <the DUT on the bench AP> --pi rpi001 --port <the DUT's serial console> --logdir <a folder> [--no-powercut] [--restore-only]`; the stage opens the tunnel through rpi001 and hands over its console port and its log folder). Prints `FULL RESET PASS`.

Needs: rpi001 with a spare WiFi radio (`wtest1` joins the unit's own access point after the reset), the unit's serial console on the PC (no console tail beside it: the bench owns the port), the bench power supply (one power cut; `--no-powercut` leaves that leg out), an SD card in the unit, and the plain build on the unit (`.\build.ps1`, no admin password stored).

**This stage erases three folders on the unit's SD card: `/sd/logs`, `/sd/devlog` and `/sd/backups`.** That is its subject. The names and sizes of what was there are written into the run's log folder first (`card_before.json`); the files themselves are not kept.

The index row and the other stages: [../TESTING.md](../TESTING.md). The plain factory reset and the factory default mode: [factory.md](factory.md). The route: `components/HTTP_API.md`, `POST /api/settings/factory_reset`. The page's dialog is checked without a device: `node tools\webui_preview\probe_factory_reset.mjs` (`FACTORY RESET PROBE PASS`, 29 checks in Chrome over the mock API). The tree removal is a host test of `filesystem` (`.\test.ps1 host filesystem`).

## What it answers

Item F2 of the EU cybersecurity list (EN 18031, the deletion of personal data): the owner of a WiCAN that changes hands can delete what the device kept about them. A factory reset erases the settings, the data partition and NVS, and keeps two things on purpose: the SD card (the owner's storage, and the configuration's way back) and the key of the device's encrypted backups (so that a backup made before the reset still opens). The full reset is the same reset with those two exceptions removed:

- the backup key is not written back, the device makes a new one when it next needs one;
- the start behind the reset removes what WiCAN itself wrote to the card: `/sd/logs` (the data logger: values, positions, GPX tracks, recorded CAN frames and the journal), `/sd/devlog` (the device log's files) and `/sd/backups` (the backup copies of every device that used the card). Nothing else on the card is touched.

It is asked for in three places: `POST /api/settings/factory_reset` with `{"confirm":"factory-reset","full":true}`, the tick in the page's Factory Reset dialog, and `factoryreset --full` then `factoryreset --confirm` on the console.

## Why the card's part runs at the next start

The logger, the device log and the backup copies hold files open on the card while the device runs. A file deleted under an open handle on FAT is written to afterwards, and stopping every writer for the reset would be a second shutdown path to keep right. The reset therefore leaves a note in the fresh NVS (namespace `main_factory`, key `card`), and the next start removes the folders right after the security log is loaded and before anything that writes to the card is started. The note is cleared last: a power cut in the middle repeats the removal at the start after it. This also holds for a build with the factory default mode (`-SetupRequired`): the removal runs before the mode's branch.

## What it covers

- **P** as found: the plain build, open, a card mounted; the copies refreshed and one on the card; the as-found document kept in the run's log folder (`as_found_plain.json`, with its secrets: it never leaves the PC and is never printed); the backup key's date; what the three folders hold (into `card_before.json`); marker files written into `/sd/logs` (one of them in a folder of its own) and `/sd/devlog`, and two files that stand for the owner's (`/sd/f2_mine.txt`, `/sd/f2_keep/mine.txt`).
- **N** what is refused: a `full` that is no boolean is 400 `full is true or false`, a `full` without the word is 400, and nothing happens to the unit.
- **X** the full reset is taken: 200 with `"reboot":true,"full":true`; the console says that the key goes and that the card's folders go at the restart.
- **B** the start behind it: the console says that this start removes the card's folders, then that they are removed and how many files, and only then the start line; no E line. Metrics: `card_removal_ms`, `card_files_removed`.
- **C** over the unit's own access point (the factory password): the marker files are gone, the owner's two files are on the card with their content; the security log starts with the reset as record 1, via `http`, detail `full, card erased`, and the record carries its time (C3b: it is filed before the clock chip is read and gets its time a moment later); the backup key is another one (or none yet) and was not downloaded; the unit is at its defaults. Since 2026-12-05 (C6, C6b): the unit's HTTPS certificate is another one than before the reset (the fingerprint of `GET /api/auth/state`), the console's `http auth` says that it was made new at this start, and the task that made the pair left 2 KB of its stack unused (metric `certificate_made_stack_never_used_bytes`).
- **K** the note survives a power cut: new marker files, the full reset again, the power off right behind the answer. The folders are removed at a start behind the reset, to the end once; the second set of marker files is gone and the owner's files are still there; the log has one record of the reset (via `http`, or via `device` when the cut ate the restart's own record), with its time although the start behind a cut begins without a clock (K3b); the restart after that removes nothing more. Metric: `removal_after_the_cut` (whether the cut came before the removal or after it).
- **R** the way back: every part restored from the as-found document, the unit back on the bench network on the plain build with no password, every part as found (the settings with their secrets, the vehicles, the databases, the scripts, the dashboard, the certificates), the owner's stand-in files tidied away, a backup copy on the card again, no reset of the unit's own, and no crash line and no E line on the console over the whole run.

## What it does not cover

- **No card in the slot, and a card the device cannot read.** The start then files `full, no readable card` and removes nothing; a card put in later is not touched. The code path is short (a wait of 2 s for an empty slot, 5 s for a mount) and the page says it in the dialog, but nobody pulled the card on the bench.
- **A card that mounts and then fails in the middle.** The start files `full, card not erased` with an E line for the folder that could not be removed whole, and does not try again. Not provoked.
- **Safe mode.** Its factory reset has no full option: safe mode mounts no card. A note left by a full reset is still honoured by the next normal start.
- **The button.** No button gesture asks for a full reset.
- **The page on a unit.** The dialog is the probe's subject; the bench sends the dialog's request with curl.
- **The build with the factory default mode.** The removal is placed before the mode's branch, so the same code runs; the stage itself needs the plain build (it reads the card over the open unit).
- **The files are deleted, not overwritten.** The stage proves that the names are gone, not that the bytes are. The page and the manual say so: a card that leaves with the device is to be erased in a computer.
- **More than 7 levels of folders below one of the three.** The removal follows the root and seven levels below it (a host test proves both sides); what lies deeper stays and the folder is reported as not removed whole. The device writes two levels at most.

## Traps

- **The bench unit's card loses its logs, device logs and backup copies.** Only bench artefacts were there on 2026-12-04; look at `card_before.json` of the run if something is missed.
- **The bench unit has a new backup key after the run.** An encrypted backup of the bench unit made before the run opens only with the key file that was downloaded then.
- **The way back is the as-found document, not the card's copy** (the copy is exactly what the reset removes). A run that dies leaves the unit reset and off the bench network: `python tools\testbench\wifi\factory_full_bench.py --dut localhost:18081 --dut-ip <address> --pi rpi001 --port <COMn> --logdir <the same folder> --restore-only` finds it (the bench network, or its own access point) and restores it from `as_found_plain.json` of that folder.
- **The `factory` stage needs a copy on the card** as its own way back. This stage makes one again at its end (R5); after a run that died, make one (`POST /api/backup/now`) before `factory` is run.
- **The factory reset erases NVS**, as in [factory.md](factory.md): the restart history, paired Bluetooth devices, app tokens, the keys of a Tailscale node and the HTTPS certificate's key do not come back with the restore. The unit has a new certificate fingerprint after the run.
- **The Pi's Bluetooth bond with the unit is stale after the run.** The unit forgot the bond with the reset, the Pi did not. The next Bluetooth stage that keeps the bond (`blehttp`: `keeping the DUT's bond ..., paired=True`) then fails at its first connect (`L0_link_gate`: `failed to discover services, device disconnected`). On the Pi: `bluetoothctl remove <the unit's Bluetooth address>`, then run the stage again; it pairs anew. Seen 2026-12-05 21:28.
- **The power cut is timed, not placed.** The supply goes off right behind the route's answer; whether that is before the restart, in the removal or after it differs from run to run. The checks hold for all three, and the metric says which one it was.
- **The console port must be free**, and the unit must not be poked by hand while the stage runs.

## Records

**2026-12-04 09:35, the final build: `FULL RESET PASS`, 26 checks, none failed, 212 s** (the plain build `8516e2aa...`, 4,450,208 bytes; `test-reports/2026-12-04_0935_fullreset.md`). The first run with the two checks of the record's time (C3b, K3b), on the build that gives a record filed before the clock is read its time afterwards.

- **X, B:** the reset answered `{"reboot":true,"full":true}`; the start behind it removed 10 files in 201 ms (2 files and 2 folders in `/sd/logs`, 1 and 1 in `/sd/devlog`, 7 and 3 in `/sd/backups`: the card held only what the unit had written since the run before), no E line.
- **C:** record 1 of the new security log `factory_reset`, via `http`, `full, card erased`, **with its time**: 19 s before the route's `now`, the clock set. The console says when it got it: `security_log: the clock is known: 1 change record(s) of this start have their time`, 2.3 s behind the removal. The backup key of 2026-12-03T22:35:53Z in place of the one of 22:17:02Z, not downloaded.
- **K:** 3.7 s without power right behind the answer; the removal ran at the start after the cut (9 files), once; the record is via `device`, `full, card erased`, and has its time (16 s old when read) although that start began with no clock and no restart record.
- **R:** every part back from the as-found document and as found, a copy on the card again, four starts, 1632 console lines, no crash line, no E line.

**2026-12-04 09:15, the first run: `FULL RESET PASS`, 24 checks, none failed, 222 s** (the plain build `ab7e17b5...`, 4,449,744 bytes; `test-reports/2026-12-04_0915_fullreset.md`).

- **As found:** the card held `/sd/logs/clock.jsonl` (41,652 bytes), two device log files in `/sd/devlog` (76,413 and 23,635 bytes) and the backup copies; the backup key was of 2026-11-21.
- **B:** the start behind the reset said `this start removes the SD card's logs and backup copies before anything else is started` 6.95 s in, right behind the security log's start line, and `the SD card's logs and backup copies are removed (34 file(s))` 405 ms later, the card's mount included: 3 files and 2 folders in `/sd/logs`, 3 and 1 in `/sd/devlog`, 28 and 9 in `/sd/backups` (the copies of every device that ever used this card). Then the card was unmounted and the start went on as any other.
- **C:** no marker file left, the owner's two files there with their content; record 1 of the new security log `factory_reset`, via `http`, `full, card erased`; the backup key of 2026-12-03T22:15:56Z in place of the one of 2026-11-21, not downloaded; the unit at its defaults.
- **K:** the supply was off for 3.7 s right behind the answer. The removal ran at the start after the cut (9 files: what the unit had written since the first reset, and the second set of marker files), once, to its end; the record is via `device` (the cut ate the restart's own record); the restart after that removed nothing.
- **R:** every part back from the as-found document and as found, a copy on the card again, four starts on the console in all, 1632 lines, no crash line, no E line.

What this run did to the bench unit: its card's three folders are gone as described, it has a new backup key, and its security log started over twice (the false rollback record of the stage `seclog`'s first run went with it).

**2026-12-05 12:03: `FULL RESET PASS`, 26 checks, none failed, 227 s** (the plain build `a00b924c...`, 4,450,416 bytes; `test-reports/2026-12-05_1203_fullreset.md`). The same 26 checks on the code as it is after the check against the change rules and the component standard of that day (statics moved to external RAM, files split at the 700 line limit, the settings registry at 64 entries). `main_factory.c`'s note of what the start did with the card and the console's `--full` flag are in external RAM since this day: the security log's first record after the reset still reads `full, card erased` with its time, the owner's two files stayed on the card, every part was restored and is as found, no reset of the unit's own, no crash line and no E line on the console (1631 lines, 4 starts).

**2026-12-05 21:13: `FULL RESET PASS`, 28 checks, none failed, 230 s** (the build with HTTPS, 4,486,144 bytes; `test-reports/2026-12-05_2113_fullreset.md`). The first run with C6 and C6b: the certificate's fingerprint before the reset began `75:FB:61:B4`, the one behind it `3F:D2:9D:82`, the console said `it was made new`, and making the pair left 7,900 of the task's 12,288 bytes of stack unused (4.4 KB used; reading a stored pair uses 3.2 KB, [https.md](https.md)). The reset behind the power cut made a third one. The card's part as before: 10 files removed in 201 ms, the removal finished after the cut, every part restored and as found.
