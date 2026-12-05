# The data logger's database file and a power cut while it is written

Command, by hand (no stage: a run takes hours and its verdict today is a count, not a pass):

```powershell
python tools\testbench\lib\bench_lock.py take --owner <you> --ttl-min 240 --what "the logger power-cut test"
python tools\testbench\system\log_powercut_bench.py --dut localhost:18081 --cuts 250 --load burst --logdir <folder>
python tools\testbench\system\log_powercut_analyse.py <folder> --recover
python tools\testbench\lib\bench_lock.py release --owner <you>
```

Needs: DUT on the bench AP through rpi001 (an ssh tunnel to its port 80 as `localhost:18081`, ws_cli up), an SD card in the slot, the DUT's supply from ECU sim v2's OBD socket (`lib/bench_psu.py`: the cut). No car, no PCAN.

The index row and the other stages: [../TESTING.md](../TESTING.md).

**What it answers.** The SQLite port runs no PRAGMA and keeps its rollback journal in RAM (`sqlite3/PROVENANCE.md` "What the port does not do", `data_logger/ROBUSTNESS.md` case 1), so a commit is not atomic on the card. How often does a power cut during writing damage the file, does the firmware notice, and what is lost? The bench cuts the supply while the writer commits, as often as it is told, and reads every file a cut left with SQLite on the PC.

**The legs.**

- **L0** the unit as found; the run's settings (the logger on, the CAN stream in the SQLite format, the unit's CAN node on), one restart. Database files the card holds as found are taken off it for the run and kept on the PC. One burst of 20000 frames (`logger frametest 20000`) is written whole and timed, and its file is the first one read on the PC.
- **C1..Cn** a cut. With `--load burst` a burst is started, the bench waits for the unit's first commit of it and cuts at a random time in the 4 s behind it (the writer commits batches of 256 rows, about 0.8 commits a second). With `--load poller` there is no burst: the file takes what the bus carries (the unit's own poller, a few frames a second, a commit every `flush_ms` = 5 s), and the cut comes 1 to 11 s after the file was opened. Right before the cut the unit is asked for the file's name and the rows it counts as written (a row is counted when its commit returned). The supply is off for 3 s. When the unit is back: what it did with the file, its faults, the logger's W and E lines of the boot. Then the file is read on the PC behind the paused writer:
  - SQLite's integrity check;
  - the rows that were in the file before this cut are there, unchanged;
  - the rows of this burst: the frames' numbers run on without a gap;
  - the rows the unit had counted as written are in the file.
- A cut is **clean** (all four hold and the unit went on in the file), **noticed** (the unit set the file aside as `<name>.corrupt`, raised the fault and started a fresh file) or **silent** (one of the four fails and the unit said nothing). For a file that fails the integrity check the bench also says whether `REINDEX` on a copy repairs it (then only the time index is wrong) and whether a read by time still works. The files of a cut that is not clean are kept in `--logdir`.
- **L9** restore: the settings as found (one restart), this run's files removed (since 2026-12-05 also the clock journal `clock.jsonl`, when the card had none as found and the unit made one in this run; NOT run since that change, the same function ran in the stage `logdbfile` that day), the card's own database files put back byte for byte, the faults as found; every boot of the run a planned restart or a power-on, the stack headroom of the writer and the drain task, the heap floor.

A file named `STOP` in `--logdir` ends the run behind the cut in progress, with the count and the restore. Never kill the run: the restore is its last leg.

`log_powercut_analyse.py <folder>` counts what a run left (its `cuts.jsonl`), with the 95 % range of every share; `--recover` also runs `tools/db_recover.py` on every kept file.

## The record: 2026-12-04, 350 cuts

Firmware: the working build of 2026-12-04 on 6.0.0-beta.17 (the image `1322e2b165494019...`, SQLite 3.54.1, the port as it has always been). `flush_ms` 5000, `batch_rows` 256. The bench unit, its own SD card. Every boot behind a cut was a power-on; the unit was back in 8.1 s (median).

| | Under a burst (`--load burst`) | Light traffic (`--load poller`) |
|---|---|---|
| Cuts | 250 | 100 |
| Clean | 86 (34 %, 95 % range 29 to 40 %) | 90 (90 %, 83 to 94 %) |
| Damaged | 164 (66 %, 60 to 71 %) | 10 (10 %, 6 to 17 %) |
| of them noticed by the unit | 30 (12 % of the cuts) | 2 (2 %) |
| of them silent | 134 (54 %, 47 to 60 %) | 8 (8 %, 4 to 15 %) |
| Cuts that lost rows the unit had counted as written | 57 (23 %, 18 to 28 %): 2118 rows, median 42 per cut, 1 to 79 | 2: 81 rows (26 and 55) |
| Silent files whole again after `REINDEX` (only the time index was wrong) | 90 of 134 | 6 of 8 |
| Silent files with damage in the table or the tree | 44 of 134 | 2 of 8 |
| Silent files a read by time fails on with an error | 46 of 134 | 4 of 8 |
| Silent files a read by time gives another row count for than the table holds | 84 of 134 | 4 of 8 |
| Noticed, and no row of the file readable any more, on the unit or on the PC | 2 (1024 and 1280 rows had been counted as written) | 1 (69 rows) |

What the numbers say:

- **A cut while the logger writes damages the file often.** Two cuts in three under a full-rate burst, one in ten at a few frames a second. The light-traffic number is the one a car in use is closer to; the burst is the worst case the firmware can produce.
- **The firmware notices one damaged file in five** (30 of 164, 2 of 10). It notices when its table scan at the reopen or a later write meets the damage: the file is set aside and its rows are copied into a fresh one (28 of the 30 under the burst), or it is taken for a file that is not the logger's (2). In every silent case (134 of 134, 8 of 8) the unit went on writing in the damaged file. Its line at the reopen is `quick_check gave no answer (rc 101); trusting the file`: the check it asks for is one of the PRAGMAs that do not run.
- **Rows the unit had counted as written can be gone** (57 cuts of 250, all of them silent): a commit that returned is not on the card for certain.
- **A batch is not all or nothing.** In a clean file, rows of the batch that was in flight are there in part (86 of 86 clean files under the burst, median 34 rows).
- **The rows are nearly always still readable.** `tools/db_recover.py` read every row a walk of the table reads from each of the 142 silent files and from 29 of the 32 files the unit had set aside, and each recovered file passes the integrity check.
- **In 3 cuts of 350 a whole file was lost.** The unit took it for a file that is not the logger's (`schema not read (database disk image is malformed)`) and set it aside without copying a row, and the PC tool reads no row from it either. The files were 82 and 94 KB under the burst; the unit had counted 1024, 1280 and 69 rows as written.
- With light traffic, 3 of the 26 cuts that came before the first commit of that opening also left a damaged file.

The bench's verdict was `LOG POWERCUT FAIL: no cut damaged a file` both times. That check is the finding. Every other check passed in both runs: every cut judged (250 of 250, 100 of 100), every boot behind a cut a power-on, the settings, the files and the faults as found at the end, no E line of the firmware's own, stack headroom `dl_writer` 5200 and 5248 B, `dl_can` 880 and 1008 B, the internal heap's floor 47332 and 47380 B.

Two short runs came first (18 and 8 cuts) while the bench's checks were completed (the rows the unit had counted, the read by time). Their cuts are not in the table; they showed the same picture (8 cuts: 2 clean, 1 noticed, 5 silent).

**The port was not changed.** These numbers are the base for that decision (a journal on the card, the PRAGMAs passed on, a check at the reopen), and for the repeat run behind whatever is changed.

**Decided on 2026-12-04: the port stays as it is for now**, and the manual's Logger page says what a power cut can do to a SQLite file and names `tools/db_recover.py`. What was looked into instead, with nothing built: a watch on the supply voltage that holds the next write back when the voltage falls (`data_logger/ROBUSTNESS.md`, behind its count). This bench would be its proof too, with a second kind of cut: a supply that sags slowly.

## What it does not cover

- One unit, one SD card, one firmware build.
- A hard cut of the supply (the simulator's output switched off for 3 s). A supply that sags slowly (a starter motor, a weak battery) was not tried.
- The SQLite format only. The text formats and `.wdl` have their own recovery at the reopen (`data_logger/ROBUSTNESS.md` cases 2 and 3), which this bench does not exercise.
- The cut times are spread over the first seconds of a file's opening, not over a long drive.

## Traps

- The bench's clock for "which rows are the next boot's" is the unit's clock, read every boot; a run on a unit whose clock is not valid cannot split the rows by time with `--load poller`.
- A `.corrupt` file on the card at L0 stops the run: it would be counted as this run's.
- The run holds the bench for hours and cuts the unit's supply: take the bench lock first.
- About 30 s a cut under a burst, about 50 s with light traffic.
