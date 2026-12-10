# DTC databases read where they are stored, on the device

Command: `.\test.ps1 dtcdb` (the bench unit: `-DeviceId 14c19f457fd9`), or by hand `python tools/testbench/obd/dtc_db_store_bench.py [--dut localhost:18081] [--only q1,q2] [--out DIR]` behind `ssh -N -L 18081:<the unit's address>:80 rpi001`

Needs: the main firmware on the unit on the bench AP, ECU sim v2 as the car on its OBD socket (for the scan of leg q5), an SD card in the unit (for the card legs q3, q4 and q8; without one they are skipped with a NOTE and `card_mounted` 0)

The index row and the other stages: [../TESTING.md](../TESTING.md).

**DTC databases read where they are stored** (prints `DTC DB STORE PASS`; about 1.5 min, two planned restarts; components pull request 22 by overkillthemighty, taken over 2026-12-11). The claim of the pull request: a trouble-code database is no longer loaded into RAM, it stays in its file in flash or on the SD card (`POST /api/autopid/dtc/db?name=&to=sd|flash`), and a lookup, a search and the list read the file when they are asked. The format parsing has its own bench (`tools/testbench/obd/dtc_db_bench_test.py`, by hand) and the host suite; this stage is the device's side: flash and card, the times, the flash worker, the limits.

## Procedure

- **The database:** 10,000 codes made by the bench (`P0000` to `P270F`, on the card `B0000` to `B270F`), each with its own text, 596 KB as uploaded (CSV) and 610 KB stored. Three lines carry the word `zebra` (the 8th, the middle one, the third from the end), every line carries `sensor`, so every answer is known. The bench's databases are named `bq_...`; it removes leftovers of an earlier run first and its own at the end, and leaves the unit's own databases alone.
- **The flash worker's jobs** are read from `GET /api/status` (`health.flash_jobs.marshalled`). The counter is the unit's as a whole, and other work passes through the worker at its own times (the copies of a changed file for the configuration backup, for one), so the bench takes the least of three rounds for what a call costs: other work only ever adds.
- **The scan** of q5 uses ECU sim v2's own trouble codes (set to `P0420`, `P0171`, `P0300` for the leg and put back), with `dtc_enabled` on for that boot; the script legs run with `script_engine` on and `max_runtime_ms` 3000 for the same boot.
- **The stray files** of q8 are put on the card through `POST /api/fs/upload?path=/sd/autopid/dtc_db/...`, the way somebody copies a file there by hand.

## Legs

| Leg | What |
|---|---|
| q0 | preflight: the unit, the list as found and whether a card is mounted, the settings saved, the flash worker's counters in the status |
| q1 | the big database stored in flash; the list (entries, bytes, where); 16 codes spread over the file in one lookup, each with its own text, 4 absent ones `null`; the time of that lookup (the first of three: it reads the files; the next two are answered from what the unit keeps) |
| q2 | search in flash: a code prefix (`P01`: 256 matches, the first page and the last), the word of three lines (the whole file is read: the time), the flash worker's jobs for that search against a prefix search (the file is read in slices), the word of every line (the total, a page from the end), two words with a space between them |
| q3 | the same on the card: stored with `to=sd`, listed, the lookup and the whole-file search with their times |
| q4 | one name in the other place: `bq_dup` in flash, then stored with `to=sd`: one row, on the card, the lookup answers the new text |
| q5 | the report's descriptions: a scan reads the simulator's three codes, `GET /api/autopid/dtc` carries `desc` for them; ten polls of it give the same descriptions, cost the flash worker nothing and take under 0.5 s each; a database stored over one of the codes shows in the very next poll, and goes with its delete |
| q6 | the eight places: filled up, a ninth name is refused (409 `all 8 database slots in use`) and not stored, a stored name is replaced |
| q7 | what is refused: `to=card`, `to=sdcard01`, `to=FLASH`, `to=x` each 400 `to=sd\|flash` and nothing stored; a name with a slash 400; a file without a code 400 |
| q8 | files nobody stored through the route: one that is no database (listed `unreadable`, no count); one of 3 MB (`too_large` 1, not listed, a search as fast as before); `bq_Case` then `bq_case` on the card (one database, the newer text, deleted by either spelling) |
| q9 | a script: `dtc_desc()` answers a stored code and `nil` for an absent one; the same code 400 times reads the files once; a loop that asks another code every time is stopped at `max_runtime_ms` |
| q10 | restore: the bench's databases and files gone, the list as found, the settings and the simulator's codes as found, no task watchdog line, the flash worker never refused and its stack headroom, no E line of `autopid`, `flash_jobs`, `filesystem`, `script_engine`, the internal heap's floor, only the planned restarts |

Limits of the stage, each fixed by reading and said so in the component's README: a delete of the copy in the other place that fails, a file that cannot be opened for the read-back, two uploads of new names at the same moment through the two HTTP servers, a card whose folder cannot be listed. The bench has no way to make these happen.

## Records

**2026-12-11 08:55, `DTC DB STORE PASS`: 59 checks, 94 s** (`test-reports/2026-12-11_0855_dtcdb.md`), on the image that goes into the commits: pull requests 19, 20 and 22 merged, our part on top, the two parts built from pull request 21, uncommitted (image 4,531,280 bytes).

**2026-12-11 03:52, `DTC DB STORE PASS` again on the tree with all four pull requests: 59 checks, 92.2 s** (`test-reports/2026-12-11_0352_dtcdb.md`): 20 codes 0.37 s from flash and 0.28 s from the card (0.06 s while the answer is kept), the whole-file search 0.58 s and 0.29 s, 9 flash jobs against 2, ten polls 0 jobs, the script loop stopped at 3.2 s, the flash worker's headroom 1,600 B.

**2026-12-11 02:58, `DTC DB STORE PASS`: 59 checks, 94.1 s, two planned restarts** (`test-reports/2026-12-11_0258_dtcdb.md`), on firmware `dev-v6` 5120264 and components `main` 62c0a24 with pull requests 19, 20 and 22, wican-fw 1117 and our part on top, uncommitted (image 4,522,496 bytes).

| What | Pull request 22 as merged (02:35) | With our part (02:58) |
|---|---|---|
| 20 codes in one lookup, flash | 2.17 s | 0.38 s (0.06 s while the answer is kept) |
| 20 codes in one lookup, card | 2.70 s | 0.29 s (0.06 s) |
| search of the whole 610 KB file, flash | 14.29 s | 0.61 s, in 9 flash jobs (a code prefix: 2) |
| search of the whole 600 KB file, card | 17.11 s | 0.30 s |
| ten polls of the report with three codes | 58 flash jobs, 0.62 s a poll | 0 flash jobs, 0.06 s a poll |
| a text search with a 3 MB stray file on the card | 119.3 s | 0.74 s (the file is no database: `too_large` 1) |
| `to=sdcard01` | 200, stored in flash | 400 `to=sd\|flash` |
| a stray `.db` file in the list | `"entries": -1` | `"unreadable": true` |
| two words in a search (`bank 2 zebra`) | 0 matches | 2 matches |
| 400 `dtc_desc()` calls for one code, limit 3 s | 95.9 s, then ended by the route | 0.2 s (`done 400`) |
| a loop of `dtc_desc()` over other codes, limit 3 s | (as above: never stopped by the limit) | stopped at 3.1 s, `timeout: script exceeded max_runtime_ms` |

The store itself: 6.6 s for the 596 KB upload into flash, 1.1 s onto the card. The flash worker's stack headroom 1,520 B or more of 4 KB through both runs, never refused; no task watchdog line; the internal heap's floor 43,988 B; no E line.

**2026-12-11 02:35, the same stage on pull request 22 as merged (before our part): `DTC DB STORE FAIL`, 13 checks red of 58, 372.5 s** (`test-reports/2026-12-11_0235_dtcdb.md`): the left column above. Red: the two lookup times, the two search times, the two words, the flash jobs and the time of the polls, `to=sdcard01` and what it stored, the negative count, the 3 MB file listed and read, the script loop. Green already then: every answer's content, the pages of a prefix search, one name in the other place, the eight places, the other refusals, the two spellings on the card.

**2026-12-11 02:55, an in-between run: 2 checks red, both the bench's own.** The job counts for a search and for the polls were read once each and came out at 12 against 13 and at 36: other work was passing through the flash worker at that moment. By hand a status call costs no job, a prefix search 2, the whole-file search 8 to 9, a poll of the report 0. The bench takes the least of three rounds since.

## Traps

- **`health.flash_jobs.marshalled` counts the whole unit.** A count read once around a call can be anything. Read it over several rounds and take the least.
- **The first lookup is the one to time.** The unit keeps the descriptions of the last codes asked for (30 s, or until a store or a delete): a second lookup of the same codes says nothing of the files.
- **A loop of `dtc_desc()` with one code never reaches `max_runtime_ms`** since the answer is kept: it ends in 0.2 s. To see the limit take hold the script asks another code every time.
- **The older format bench** (`dtc_db_bench_test.py`) plays the car with a PCAN actor for its scan leg and was not run on 2026-12-11; its format legs are the host suite's as well.
