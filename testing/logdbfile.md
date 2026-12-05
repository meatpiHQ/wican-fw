# A database file on the SD card that is not the logger's

Command: `.\test.ps1 logdbfile` (= `python tools/testbench/system/log_dbfile_bench.py --dut localhost:18081`)

Needs: DUT on the bench AP through rpi001 (ws_cli up), an SD card in the slot; no car, no simulator, no PCAN

The index row and the other stages: [../TESTING.md](../TESTING.md).

**A database file on the card that is not the logger's** (prints `LOG DBFILE PASS`, ~3 min, 2 planned restarts; `data_logger/ROBUSTNESS.md` "A database file that is not the logger's", `sqlite3/PROVENANCE.md`). The finding of 2026-12-03: with the SQLite format the logger goes on in the newest `.db` file of its series, and a SQLite file carries SQL of its own (its schema: triggers, views). The firmware ran it: a file put on the card had its trigger run with every frame the logger wrote, and a view in a table's place stopped the stream without a fault. The fix: a file is resumed only when its schema is the logger's own, word for word; every connection has SQLite's settings for a file that is not trusted; the port's own SQL functions are gone; SQLite is 3.54.1 in place of 3.25.2 of 2018. This is also the stage that proves a SQLite update: its last case is a file written by an earlier firmware.

The bench needs no car: the frames come from the console command `logger frametest <n>`. Every case puts a file on the card under the name the logger would go on in (uploaded behind the paused gate), starts the logger, sends 200 frames and reads back what is on the card. The run's settings: the logger on, the CAN stream in the SQLite format, a flush every 300 ms, the unit's CAN node on at 500 kbit/s.

- **L0** the unit as found. A `.corrupt` file on the card stops the run (it would be counted as this run's). Database files of the logger that are on the card as found are downloaded, taken off the card for the run and put back at the end (up to 32 MB). The settings staged, one restart; the logger runs with a CAN file open.
- **C0** the logger's own file: two bursts of 200 frames into a new file, the logger paused and started between them; it goes on in the same file, nothing is set aside, the file holds the 400 frames. (`--keep-own-file <path>` saves this file: that is how a fixture for C5 is made.)
- **C1** a file with a trigger on `frames` that writes a row into a table of its own with every insert.
- **C2** the same with a trigger that calls a SQL function of the old port (`shox96_0_2c`).
- **C3** a file with a view in the place of the table `frames`.
- **C4** the logger's own file with its header changed to ask for the write-ahead log (bytes 18 and 19 set to 2).
  Judged for C1 to C4: the file is set aside as `<name>.corrupt`; the fault `logger_file_corrupt` names it; the 200 frames are in a file of the logger's, `errors` 0; no row was written by the file's own SQL, and the file set aside is byte for byte the one that was uploaded; for C1 and C2 the rows of the logger's own tables are copied into a file of the old name, whose schema is the logger's.
- **C5** a file an earlier firmware wrote (`tools/testbench/system/fixtures/can_6.0.0-beta.17.db`: 400 frames, written by 6.0.0-beta.17 with SQLite 3.25.2): the logger goes on in it, no fault, and it holds its 400 frames and the 200 new ones.
- **L9** restore: the settings as found (one restart), this run's files removed (since 2026-12-05 also the clock journal `clock.jsonl`, when the card had none as found and the unit made one in this run), the card's own database files put back byte for byte, the faults as found; no unexpected reset, the stack headroom of `dl_writer` and `dl_can`, the heap floor.

**2026-12-03 22:30: `LOG DBFILE PASS`** (35 checks, 118 s, this change with SQLite 3.54.1, the image `96616a1f...`, ELF `3ad613295f9470f6`; `test-reports/2026-12-03_2230_logdbfile.md`). What the unit said per case: C1 and C2 `not a file of the logger's (its schema holds the trigger 'card_sql' ...)`, `set aside as can_....db.corrupt`, `salvaged 3 row(s) from can_....db.corrupt into can_....db`; C3 the same with the view, nothing to copy; C4 `schema not read (file is not a database): not a file of the logger's`; C5 `logging to can_....db` with no other line. Stack headroom `dl_writer` 5280 B and `dl_can` 1008 B, the internal heap's floor 46 KB. On the same image `.\test.ps1 lognames` and `.\test.ps1 logburst` pass, the logger bench over the USB link passes (`DATALOG PASS`, 25 checks), and 10000 frames go into a new file at 263 frames/s (median of three rounds; 263 on 6.0.0-beta.17 as released, `internal/sqlite_update/sq_rate.py`).

**2026-12-03 about 21:10, the red record, on the firmware before the change** (the image `58e5ef90...`, SQLite 3.25.2; the bench had four cases then, the write-ahead log case came after): `LOG DBFILE FAIL`.

| Case | What happened |
|---|---|
| C1 a trigger | the logger went on in the file; 255 rows written by the file's own SQL; no fault |
| C2 a trigger that calls a function of the port | the same, 277 rows: the function ran |
| C3 a view in a table's place | the stream stood still: `views may not be indexed`, a retry every 10 s, 0 frames written, `errors` 7, no fault |
| an earlier firmware's file | pass |

**2026-12-03 about 21:20, the first build with SQLite 3.54.1** (the option list of 2018 kept): the unit restarted at the logger's first statement on the file that was on the card, at every boot, and parked after three crashes (the crash-loop brake). The backtrace ended in `sqlite3BtreeCursor` with a NULL database: `SQLITE_OMIT_TEMPDB` on the amalgamation (`sqlite3/PROVENANCE.md` "The build options"). A parked unit takes no upload: it was flashed over the serial port after a supply cycle. The option list was rewritten after this.

Traps:

- **A wrong SQLite build can park the unit.** The logger opens the newest file at every start, so a build that crashes in SQLite crashes at every boot. Have the serial port ready (`.\build.ps1 -Flash <port>`), and expect the restart history to be gone after the flash.
- **A run that dies leaves the logger on and its files on the card.** The restore is the run's last leg. After a run that ended early, put the settings back (`data_logger`: `enabled` and `can_log` false, the formats as they were) and remove the `can_*.db` and `.corrupt` files, or the next run starts with them: its first leg stops on a `.corrupt` file and takes the card's own database files off for the run.
- **The red record needs one call, first in the trigger.** On the old firmware a call inside a call in a trigger was refused before it ran ("parser stack overflow": SQLite 3.25.2's fixed parser stack of 20 entries), which looked like a pass. C2's trigger is `VALUES (shox96_0_2c('hello hello'), NEW.id, 'function ran')` for that reason.
- **On the fixed firmware C2 is set aside for its trigger, not for its function.** The function is gone from the port, but the verdict stops at the first object that is not the logger's. What C2 still proves there: nothing of the file ran.
- **`quick_check gave no answer (rc 101); trusting the file` is normal today.** The port answers every PRAGMA itself, so none runs (`sqlite3/PROVENANCE.md` "What the port does not do"). The line goes away the day the port passes them on.
- **The fixture is a file of one firmware.** When the logger's schema changes on purpose, a file of the last release before the change belongs beside it (`--keep-own-file` on that release), and the old one stays: units in the field hold files of every version.

**2026-12-05 12:48, red, and the fault was the bench's: `LOG DBFILE FAIL: L9 this run's files are removed (['clock.jsonl'])`** (the plain build `a00b924c...`, 4,450,416 bytes; `test-reports/2026-12-05_1248_logdbfile.md`). The other 34 checks passed, every case with the answers of 2026-12-03. The cause: the stage `fullreset` had run 45 minutes earlier, and the full factory reset empties `/sd/logs`, the clock journal with it. On a card without a journal the writer makes one at its first lap (read from the unit behind the run: a `boot` line of that boot and a `step` line of the time server's first answer, 240 bytes), and L9 counted every file that was not on the card as found, while it removed only the names `dl_` and `can_`. The bench had never run on a card without a journal.

**2026-12-05 12:53, with the bench's fix: `LOG DBFILE PASS`** (35 checks, 113 s, the same build and the card again without a journal, the file of the red run removed by hand under the bench lock; `test-reports/2026-12-05_1253_logdbfile.md`). L9 said `the card had no clock journal as found: the one the unit made in this run is removed (HTTP 200)` and found nothing left. The fix is the bench's alone (`remove_journal_made_here()` in `log_dbfile_bench.py`, called once at the end with the writer parked; the same in `log_burst_bench.py`, and `log_powercut_bench.py` calls this one): a journal that was on the card as found is never touched. The cases on the code as it is after the check against the change rules and the component standard of that day (`data_logger_db.c` split into three files at the 700 line limit, statics moved to external RAM): the same answers as on 2026-12-03, the salvage of C1 and C2 3 of 3 rows; `dl_writer` 5,296 B and `dl_can` 1,104 B of stack headroom, the internal heap's floor 45,516 B, 2 planned restarts and no other.
