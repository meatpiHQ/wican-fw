#!/usr/bin/env python3
"""The data logger's database file and a power cut in the middle of writing: the count.

The question (2026-12-03, the EN 18031 list's item G2; the component's
ROBUSTNESS.md, case 1 and "What the SQLite port does not do"): the SQLite
port runs no PRAGMA and keeps its rollback journal in RAM, so a commit is not
atomic on the card. How often does a power cut during writing damage the
file, does the firmware notice, and what is lost? This bench cuts the supply
while the writer commits batch after batch, as often as it is told, and reads
every file the cut left with SQLite on this PC.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP and the
console's WebSocket through an ssh tunnel, `--dut localhost:18081`), an SD
card in the slot, the DUT's supply from ECU sim v2's OBD socket
(lib/bench_psu.py: `hold_off` is a cut of a stated length). No car, no PCAN:
the frames come from the console command `logger frametest 20000`, which
queues them the way the CAN drain task does. A frame carries its number (0
to 255, then over again).

Legs:
  L0  the unit as found; the run's settings (the logger on, the CAN stream in
      the SQLite format, the unit's CAN node on), one restart. Database files
      the card holds as found are taken off it for the run and kept on this
      PC; the run stops when the card holds set-aside files. One burst is
      written whole and timed: the cuts are aimed inside that time, and the
      file is the first one read on this PC
  C1..Cn  a cut. With --load burst (the default) a burst is started, the
      bench waits for the unit's first commit of it (the writer then commits
      batch after batch, about one a second) and cuts at a random time in
      the 4 s behind it. With --load poller there is no burst: the file takes
      what the bus carries (the unit's own poller, a few frames a second, a
      commit every `flush_ms`), and the cut comes 1 to 11 s after the file was
      opened. Right before the cut the unit is asked what it has written (the
      file's name and the rows it counts as written: a row is counted when
      its commit returned). Then the supply is off for --off-s seconds. When
      the unit is back: what it did with the file (went on in it, set it
      aside, started another), its fault list, the logger's W and E lines of
      the boot. Then the file is read on this PC behind the paused writer:
        the integrity check (PRAGMA integrity_check)
        the rows that were in the file before this cut are there, unchanged
        the rows of this burst: the frames' numbers run on without a gap
        the rows the unit had counted as written are in the file. The rows
          the next boot added do not count for that: with a burst they are
          the rows behind the burst's last frame, without one the rows whose
          time is later than the cut (the unit's clock is read every boot)
      A cut is CLEAN (all four hold, the unit went on in the file), NOTICED
      (the unit set the file aside: the fault, a fresh file), or SILENT (one
      of the four fails and the unit said nothing: neither when it opened
      the file again nor at its first writes of the new boot). For a file
      that fails the integrity check the bench also says whether REINDEX on
      a copy repairs it (then only the time index is wrong) and whether a
      read by time still works. The files of a cut that is not clean are
      kept in --logdir
  L9  restore: the settings as found (one restart), this run's files removed,
      the card's own database files put back byte for byte, the faults as
      found; every boot of the run a planned restart or a power-on, the
      stack headroom of the writer and the drain task, the heap floor

  python tools/testbench/system/log_powercut_bench.py --dut localhost:18081
      [--cuts 250] [--load burst|poller] [--off-s 3] [--seed N]
      [--logdir DIR] [--psu auto]

About 30 s a cut. A file named STOP in --logdir ends the run behind the cut
in progress, with the count and the restore (never kill the run: the restore
is its last leg). Prints the counts and `LOG POWERCUT PASS` when every cut
was clean, `LOG POWERCUT FAIL: ...` with the counts otherwise.
"""
import argparse
import calendar
import hashlib
import json
import os
import random
import sqlite3
import statistics
import sys
import tempfile
import time

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_here, "..", "lib"))
import pcbench  # noqa: E402
from bench_psu import open_psu  # noqa: E402
from wsmin import WS, OP_TEXT  # noqa: E402
import log_dbfile_bench as dbf  # noqa: E402  (the gate, the listing, the download: the same card)

BURST = 20000               # the console command's limit for one burst
CHUNK = 256                 # the frames' numbers start over every chunk
LOGGER = {"enabled": True, "format": "sqlite", "can_format": "sqlite",
          "can_log": True, "autopid_log": "off", "can_filter": ""}
CAN = {"enabled": True, "baud": "500", "silent": False}
FILE_MAX_B = 1024 * 1024        # a file of the run larger than this is removed (short downloads)
BACK_S = 150
AIM_S = 4.0                 # a burst's cut: this long at most behind the unit's first commit
FIRST_COMMIT_S = 20         # ... which is waited for this long
SPLIT_S = 2.5               # a row this much later than the cut (the unit's clock) is the next boot's:
#                             the supply is off 3 s and the logger starts 3 s into a boot


def logger(dut):
    code, lg = dut.api("/api/logger", timeout=4)
    return lg if code == 200 and isinstance(lg, dict) else {}


def start_burst(hp):
    """The console command sent and not waited for: it runs on the unit."""
    host, _, port = hp.partition(":")
    ws = WS(host, int(port or 80), "/ws/cli", timeout=10)
    ws.send(f"logger frametest {BURST}\n".encode(), opcode=OP_TEXT)
    return ws


def close_ws(ws):
    try:
        ws.s.close()
    except Exception:  # noqa: BLE001
        pass


def wait_back(dut):
    """Seconds until the unit answers again (None: it did not). The supply was
    off for real (hold_off reads the pin), so any answer is a new boot's. The
    boot counter is no help here: it lives in RAM that a cut empties, so it
    reads 1 after every cut."""
    t0 = time.time()
    while time.time() - t0 < BACK_S:
        if dut.boot_count() is not None:
            return time.time() - t0
        time.sleep(1)
    return None


def read_db(blob):
    """What SQLite on this PC makes of a file: {"integrity": "ok" or the
    complaint, "rows": [(rowid, ts, id, ext, rtr, dlc, data)] or None (a walk
    of the table, never through an index), "error": why the rows could not be
    read, "by_time": "ok" or why a read through the time index fails,
    "reindex": for a file that fails the check, the check's answer after
    REINDEX on the copy ("ok": only the index was wrong)}."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.write(fd, blob)
    os.close(fd)
    out = {"integrity": "", "rows": None, "error": "", "by_time": "", "reindex": ""}
    try:
        con = sqlite3.connect(path)             # a copy: REINDEX below writes to it
        try:
            try:
                out["integrity"] = "; ".join(str(r[0]) for r in con.execute("PRAGMA integrity_check(20)"))
            except sqlite3.Error as e:
                out["integrity"] = f"the check itself failed: {e}"
            try:
                out["rows"] = list(con.execute(
                    "SELECT rowid, ts, id, ext, rtr, dlc, data FROM frames NOT INDEXED ORDER BY rowid"))
            except sqlite3.Error as e:
                out["error"] = str(e)
            try:
                n = con.execute("SELECT COUNT(*), COUNT(data) FROM frames INDEXED BY frames_ts "
                                "WHERE ts >= 0").fetchone()
                walk = out["rows"]
                same = walk is not None and tuple(n) == (len(walk), sum(r[6] is not None for r in walk))
                out["by_time"] = "ok" if same else f"{n[0]} rows, {n[1]} with their data"
            except sqlite3.Error as e:
                out["by_time"] = f"error: {e}"
            if out["integrity"] != "ok":
                try:
                    con.execute("REINDEX")
                    con.commit()
                    out["reindex"] = "; ".join(str(r[0]) for r in con.execute("PRAGMA integrity_check(20)"))
                except sqlite3.Error as e:
                    out["reindex"] = f"error: {e}"
        finally:
            con.close()
    except sqlite3.Error as e:
        out["error"] = str(e)
    finally:
        os.unlink(path)
    return out


def brief(db):
    """read_db()'s answer without the rows, for a record."""
    return {"integrity": db["integrity"][:120], "error": db["error"][:120],
            "rows": None if db["rows"] is None else len(db["rows"]),
            "by_time": db["by_time"][:80], "reindex": db["reindex"][:80]}


def clock_offset(dut):
    """The unit's clock minus this PC's, in seconds (None: the unit has no
    valid clock or gave no answer). The route gives whole seconds."""
    t0 = time.time()
    code, r = dut.api("/api/rtc", timeout=6)
    t1 = time.time()
    if code != 200 or not isinstance(r, dict) or not r.get("valid"):
        return None
    try:
        unit = calendar.timegm(time.strptime(r["time"], "%Y-%m-%dT%H:%M:%SZ"))
    except (KeyError, TypeError, ValueError):
        return None
    return unit + 0.5 - (t0 + t1) / 2


def is_bench(row):
    """A frame of the bench's burst (not the bus's own traffic)."""
    _, _, can_id, ext, rtr, _, data = row
    d = bytes(data) if data is not None else b""
    return not ext and not rtr and len(d) == 8 and d[4:7] == b"\xAB\xCD\xEF" and 0x100 <= can_id <= 0x10F


def at_the_cut(new, cut_ms):
    """Of the rows a cut's boot added to the file, how many were there when
    the supply went (the rest is the next boot's): (by the burst's frames or
    None, by the clock or None). The burst's frames fill the unit's queue
    until long after the cut, so the last of them in the file is the last row
    from before the cut, and nothing of a burst outlives a cut (the queue is
    in RAM). By the clock: the rows whose time is not later than the cut."""
    last = max((i for i, r in enumerate(new) if is_bench(r)), default=None)
    by_frames = None if last is None else last + 1
    by_clock = None if cut_ms is None else sum(1 for r in new if r[1] is not None and r[1] <= cut_ms)
    return by_frames, by_clock


def listing(dut):
    """{name: size} of the log folder; asked again when the answer is empty
    (a file must not count as gone because one request failed)."""
    for _ in range(3):
        now = dbf.listing(dut)
        if now:
            return now
        time.sleep(1.5)
    return {}


def digest(rows):
    h = hashlib.sha1()
    for r in rows:
        h.update(repr(tuple(bytes(x) if isinstance(x, (bytes, memoryview)) else x for x in r)).encode())
    return h.hexdigest()


def burst_rows(rows):
    """Of rows: (the numbers of the bench's frames in file order, how many of
    its frames are damaged, how many other frames)."""
    numbers, damaged, other = [], 0, 0
    for _, _, can_id, ext, rtr, _, data in rows:
        d = bytes(data) if data is not None else b""
        if ext or rtr or len(d) != 8 or d[4:7] != b"\xAB\xCD\xEF" or not 0x100 <= can_id <= 0x10F:
            other += 1
            continue
        i = int.from_bytes(d[0:4], "little")
        if i >= CHUNK or can_id != 0x100 + (i & 0x0F) or d[7] != i ^ 0xFF:
            damaged += 1
            continue
        numbers.append(i)
    return numbers, damaged, other


def gaps(numbers, runs_allowed=1):
    """Places where the frames' numbers do not run on. A burst starts at 0 and
    counts 0..255 over and over, so the rows of one burst are one run; frames
    the unit saved over the cut (the ring in PSRAM) would be a run before it."""
    out = []
    runs = 1 if numbers else 0
    if numbers and numbers[0] != 0 and runs_allowed < 2:
        out.append(f"the first new frame carries {numbers[0]}, not 0")
    for k in range(1, len(numbers)):
        if numbers[k] == (numbers[k - 1] + 1) % CHUNK:
            continue
        if numbers[k] == 0 and runs < runs_allowed:
            runs += 1                    # the burst behind the saved frames
            continue
        out.append(f"new frame {k}: {numbers[k]} follows {numbers[k - 1]}")
    return out


class Card:
    """What this PC knows of the file the logger writes: its rows as last read."""

    def __init__(self):
        self.name, self.rows, self.sha = None, 0, None

    def take(self, name, rows):
        self.name, self.rows, self.sha = name, len(rows), digest(rows)

    def forget(self):
        self.name, self.rows, self.sha = None, 0, None


def judge(known, name, db, counted, cut_ms=None):
    """The four checks on a file read after a cut: (problems, facts). The
    facts: rows (in the file), new_rows (since this PC last read it),
    at_cut (of those, the rows from before the cut), split (how that was
    told: "frames" or "clock"), lost (rows the unit had counted as written
    that are not there), plus the two ways of telling when both exist."""
    bad = []
    if db["rows"] is None:
        return [f"SQLite cannot read the file: {db['error'] or db['integrity']}"], \
            {"rows": 0, "new_rows": 0, "at_cut": None, "lost": None}
    if db["integrity"] != "ok":
        bad.append("integrity check: " + db["integrity"][:160])
    rows = db["rows"]
    old = known.rows if known.name == name else 0
    if old:
        if len(rows) < old:
            bad.append(f"{len(rows)} rows where {old} were there before the cut")
            old = len(rows)
        elif digest(rows[:old]) != known.sha:
            bad.append(f"the {old} rows from before the cut have changed")
    new = rows[old:]
    numbers, damaged, _ = burst_rows(new)
    if damaged:
        bad.append(f"{damaged} frames of the burst damaged")
    g = gaps(numbers)
    if g:
        bad.append(f"{len(g)} gaps in the burst's numbers ({g[0]})")
    by_frames, by_clock = at_the_cut(new, cut_ms)
    at_cut = by_frames if by_frames is not None else by_clock
    facts = {"rows": len(rows), "new_rows": len(new), "at_cut": at_cut,
             "split": "frames" if by_frames is not None else ("clock" if by_clock is not None else None),
             "at_cut_by_frames": by_frames, "at_cut_by_clock": by_clock, "lost": None}
    if counted is not None and at_cut is not None:
        facts["lost"] = max(0, counted - at_cut)
        if facts["lost"]:
            bad.append(f"{facts['lost']} rows the unit had counted as written are not in the file "
                       f"({at_cut} of {counted})")
    return bad, facts


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--cuts", type=int, default=250)
    ap.add_argument("--load", choices=("burst", "poller"), default="burst",
                    help="what the logger writes when the supply goes: a burst of frames (a commit about "
                         "every second) or only what the bus carries (a commit every flush_ms)")
    ap.add_argument("--off-s", type=float, default=3.0, help="seconds without power per cut")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--psu", default="auto")
    ap.add_argument("--logdir", default=None, help="where the files of a cut that is not clean are kept")
    a = ap.parse_args()
    hp = a.dut
    seed = a.seed if a.seed is not None else int(time.time())
    rng = random.Random(seed)
    logdir = a.logdir or tempfile.mkdtemp(prefix="logpowercut_")
    os.makedirs(logdir, exist_ok=True)
    journal = open(os.path.join(logdir, "cuts.jsonl"), "a", encoding="utf-8")

    run = pcbench.Run("LOG POWERCUT")
    dut = pcbench.Dut(hp, own_tags=(), tasks=("dl_writer", "dl_can"))
    psu = open_psu(a.psu, verbose=False)

    # ---- L0: as found, the run's settings ---------------------------------------
    st0 = dut.get("/api/status")
    found = {"data_logger": dut.settings("data_logger"), "can_manager": dut.settings("can_manager")}
    files0 = set(dbf.listing(dut))
    faults0 = dbf.faults(dut)
    dut.as_found()
    print(f"L0 as found: {st0.get('version')} boot {st0.get('boot_count')}, logger enabled "
          f"{found['data_logger'].get('enabled')}, flush_ms {found['data_logger'].get('flush_ms')}, "
          f"batch_rows {found['data_logger'].get('batch_rows')}, files {sorted(files0)}, "
          f"faults {[f.get('code') for f in faults0]}; seed {seed}, records in {logdir}", flush=True)
    aside0 = sorted(f for f in files0 if f.endswith(".corrupt"))
    if aside0:
        run.check("L0 the card holds no set-aside files", False,
                  f"{aside0}: the unit keeps two per stream and this run's would push them out")
        return run.verdict()
    held = sorted(f for f in files0 if f.startswith(("dl_", "can_")) and f.endswith(".db"))
    sizes0 = dbf.listing(dut)
    if sum(sizes0.get(f, 0) for f in held) > dbf.KEEP_MAX:
        run.check("L0 the card's own database files can be taken off for the run", False,
                  f"{sum(sizes0.get(f, 0) for f in held)} B in {len(held)} files")
        return run.verdict()
    kept_dir, kept = None, {}
    cuts = []                   # one record per cut
    stopped = ""
    cut_restarts = None         # the planned restarts counted at the last cut

    def mine_removed():
        """This run's files off the card (behind the paused writer), the
        writer running again in a fresh file."""
        dbf.gate(dut, False)
        dbf.remove_mine(dut, files0)
        dbf.gate(dut, True)

    def fetch(name):
        dbf.gate(dut, False)
        try:
            return dbf.download(hp, name)
        finally:
            dbf.gate(dut, True)

    try:
        if held:
            dbf.gate(dut, False)
            kept_dir = tempfile.mkdtemp(prefix="logpowercut_as_found_")
            for f in held:
                blob = dbf.download(hp, f)
                with open(os.path.join(kept_dir, f), "wb") as fh:
                    fh.write(blob)
                kept[f] = len(blob)
                dut.api(f"/api/fs/file?path=/sd/logs/{f}", "DELETE")
            print(f"L0 the card's own database files are off the card for the run, kept in {kept_dir}: {kept}")
            dbf.gate(dut, True)
        dut.restart({"data_logger": LOGGER, "can_manager": CAN})
        lg = dbf.can_stream(dut)
        name = (lg.get("can") or {}).get("file")
        if not run.check("L0 the logger runs with a CAN file open", bool(name),
                         f"file {name!r}, storage_ok {lg.get('storage_ok')}, clock {lg.get('clock')}"):
            raise pcbench.Bench("no CAN file to write to")

        # one burst written whole: its time aims the cuts
        w0 = (lg.get("can") or {}).get("frames_written", 0)
        t0 = time.time()
        ws = start_burst(hp)
        took = None
        while time.time() - t0 < 120:
            can = logger(dut).get("can") or {}
            if can.get("frames_written", 0) - w0 >= BURST and can.get("queued") == 0:
                took = time.time() - t0
                break
            time.sleep(0.5)
        close_ws(ws)
        if not run.check("L0 one burst is written whole", took is not None,
                         f"{BURST} frames in {took if took is None else round(took, 1)} s"):
            raise pcbench.Bench("the burst was not written")
        time.sleep(1.5)
        name = (logger(dut).get("can") or {}).get("file")
        db = read_db(fetch(name))
        known = Card()
        bad, facts = judge(known, name, db, None)
        run.check("L0 the file of that burst reads clean on this PC", not bad and facts["new_rows"] >= BURST,
                  f"{name}: {facts['rows']} rows, integrity {db['integrity'][:40]!r}, a read by time "
                  f"{db['by_time']!r}" + ("; " + "; ".join(bad) if bad else ""))
        run.metric("burst_s", round(took, 1), "s")
        run.metric("commits_per_s_in_a_burst", round(BURST / (found['data_logger'].get('batch_rows') or 256) / took, 1))
        mine_removed()
        known.forget()
        stop_file = os.path.join(logdir, "STOP")

        # ---- the cuts ---------------------------------------------------------------
        for k in range(1, a.cuts + 1):
            if os.path.exists(stop_file):
                stopped = f"asked to stop before C{k} (the file {stop_file})"
                break
            rec = {"cut": k, "load": a.load}
            lg = dbf.can_stream(dut)
            name = (lg.get("can") or {}).get("file")
            if not name:
                stopped = f"C{k}: the logger has no CAN file open (storage_ok {lg.get('storage_ok')})"
                break
            if known.name != name:
                known.forget()
                size = listing(dut).get(name, 0)
                if size > 4096:             # a file with rows nobody has read yet
                    known.take(name, read_db(fetch(name))["rows"] or [])
            offset = clock_offset(dut)      # this boot's clock: it tells the next boot's rows apart
            t_start = time.time()
            ws = None
            if a.load == "burst":
                ws = start_burst(hp)
                first = None
                while time.time() - t_start < FIRST_COMMIT_S:
                    if (logger(dut).get("can") or {}).get("file_rows"):
                        first = time.time() - t_start
                        break
                    time.sleep(0.15)
                rec["first_commit_s"] = None if first is None else round(first, 2)
                time.sleep(rng.uniform(0.0, AIM_S))
            else:
                time.sleep(rng.uniform(1.0, 11.0))
            last = logger(dut)
            can = last.get("can") or {}
            t_cut = time.time()
            rec.update({"delay_s": round(t_cut - t_start, 2), "file": can.get("file") or name,
                        "counted": can.get("file_rows") if can.get("file") else None,
                        "queued": can.get("queued"), "writing": bool(can.get("queued")),
                        "clock_offset_s": None if offset is None else round(offset, 1)})
            cut_ms = None if offset is None else int((t_cut + offset + SPLIT_S) * 1000)
            try:
                rec["off_s"] = round(psu.hold_off(a.off_s), 1)
            except OSError as e:
                close_ws(ws)
                stopped = f"C{k}: the supply: {e}"
                break
            close_ws(ws)
            back = wait_back(dut)
            cut_restarts = dut.restarts
            if back is None:
                stopped = f"C{k}: the unit did not answer within {BACK_S} s of the power coming back"
                rec["back_s"] = None
                cuts.append(rec)
                break
            rec["back_s"] = round(back, 1)
            lg2 = dbf.can_stream(dut, 60)
            can2 = lg2.get("can") or {}
            code, h = dut.api("/api/restart/history", timeout=15)
            latest = max((r for r in (h.get("records", []) if code == 200 and isinstance(h, dict) else [])
                          if isinstance(r.get("seq"), int)), key=lambda r: r["seq"], default={})
            rec["reset"] = latest.get("reason")
            now = listing(dut)
            aside = sorted(f for f in now if f.endswith(".corrupt") and f not in files0)
            rec.update({"storage_ok": lg2.get("storage_ok"), "file_after": can2.get("file"),
                        "corrupt": lg2.get("corrupt"), "salvaged": lg2.get("salvaged"),
                        "clock_valid": (lg2.get("clock") or {}).get("valid"), "aside": aside,
                        "fault": any(f.get("code") == dbf.FAULT for f in dbf.faults(dut)),
                        "lines": [ln[:200] for ln in dut.ring_lines()
                                  if "data_logger" in ln and ln[:1] in ("W", "E")][-6:]})
            if not lg2.get("storage_ok") or not can2.get("file"):
                stopped = (f"C{k}: after the cut the logger does not write (storage_ok {lg2.get('storage_ok')}, "
                           f"file {can2.get('file')!r})")
                cuts.append(rec)
                break
            target = rec["file"]
            noticed = bool(aside) or bool(lg2.get("corrupt")) or rec["fault"]
            blobs = {}
            if target in now:
                blobs[target] = fetch(target)
            for f in aside:
                blobs[f] = fetch(f)
            db = read_db(blobs[target]) if target in blobs else {
                "integrity": "", "rows": None, "by_time": "", "reindex": "",
                "error": "the file is gone from the card"}
            bad, facts = judge(known, target, db, rec["counted"], cut_ms)
            rec.update(facts)
            rec.update({"problems": bad, "went_on": can2.get("file") == target,
                        "integrity": db["integrity"][:200], "by_time": db["by_time"][:80],
                        "reindex": db["reindex"][:80]})
            if noticed:
                # the unit set the file aside and copied what it could read into
                # a fresh file of the old name: that copy is what the owner keeps,
                # so it is the file judged above (its rows against the rows from
                # before the cut and against the unit's count)
                asides = {f: read_db(blobs[f]) for f in aside}
                rec["aside_pc"] = {f: brief(d) for f, d in asides.items()}
                rec["aside_rows"] = max((len(d["rows"]) for d in asides.values() if d["rows"] is not None),
                                        default=None)
                rec["verdict"] = "noticed"
            else:
                rec["verdict"] = "silent" if bad else "clean"
            if rec["verdict"] != "clean":
                for f, blob in blobs.items():
                    with open(os.path.join(logdir, f"C{k:03d}_{f}"), "wb") as fh:
                        fh.write(blob)
                if not faults0:
                    dut.api("/api/faults/clear", "POST", {})
                mine_removed()
                known.forget()
            elif db["rows"] is not None:
                known.take(target, db["rows"])
                # a file that grew large, or one the unit left for a new one:
                # off the card, so the downloads stay short and the card tidy
                if len(blobs[target]) > FILE_MAX_B or not rec["went_on"]:
                    mine_removed()
                    known.forget()
            cuts.append(rec)
            journal.write(json.dumps(rec) + "\n")
            journal.flush()
            print(f"C{k:03d} {rec['verdict']:7s} cut {rec['delay_s']:5.2f} s in "
                  f"({'writing' if rec['writing'] else 'idle'}, {rec['counted']} rows counted), back in {rec['back_s']} s, "
                  f"reset {rec['reset']}, {rec.get('rows')} rows (+{rec.get('new_rows')}, {rec.get('at_cut')} at the cut"
                  f" by the {rec.get('split')})" +
                  (f", set aside {aside} ({rec.get('aside_rows')} rows in a walk)" if noticed else "") +
                  ("; " + "; ".join(p[:150] for p in rec["problems"]) if rec["problems"] else "") +
                  (f"; after REINDEX: {rec['reindex'][:40]}; a read by time: {rec['by_time'][:50]}"
                   if rec["integrity"] != "ok" else ""), flush=True)
            dut.sweep()
    except pcbench.Bench as e:
        stopped = stopped or str(e)
    finally:
        journal.close()
        if stopped:
            print(f"STOPPED: {stopped}", flush=True)
        # ---- the count ------------------------------------------------------------------
        done = [c for c in cuts if c.get("verdict")]
        writing = [c for c in done if c.get("writing")]
        clean = [c for c in done if c["verdict"] == "clean"]
        noticed = [c for c in done if c["verdict"] == "noticed"]
        silent = [c for c in done if c["verdict"] == "silent"]
        other_resets = sorted({str(c.get("reset")) for c in done if c.get("reset") != "poweron"})
        backs = [c["back_s"] for c in done if c.get("back_s") is not None]
        hurt = noticed + silent
        lost = [c for c in hurt if c.get("lost")]
        index_only = [c for c in silent if c.get("integrity") != "ok" and c.get("reindex") == "ok"]
        no_time = [c for c in silent if str(c.get("by_time", "")).startswith("error")]
        print(f"\n{len(done)} cuts judged, load {a.load} ({len(writing)} while the writer had frames queued): "
              f"{len(clean)} clean, {len(noticed)} noticed by the unit (file set aside), {len(silent)} silent")
        print(f"of the {len(hurt)} that are not clean: {len(lost)} lost rows the unit had counted as written"
              + (f" (median {statistics.median(c['lost'] for c in lost):.0f}, most {max(c['lost'] for c in lost)})"
                 if lost else "")
              + f"; of the {len(silent)} silent: {len(index_only)} are whole again after REINDEX, "
                f"{len(no_time)} cannot be read by time as they are")
        if backs:
            print(f"back after a cut: median {statistics.median(backs):.0f} s, longest {max(backs):.0f} s")
        both = [c for c in done if c.get("at_cut_by_frames") is not None and c.get("at_cut_by_clock") is not None]
        apart = [c["cut"] for c in both if c["at_cut_by_frames"] != c["at_cut_by_clock"]]
        if both:
            print(f"the rows from before a cut, told by the burst's frames and by the clock: the same in "
                  f"{len(both) - len(apart)} of {len(both)} cuts" + (f" (apart: {apart[:20]})" if apart else ""))
        for c in hurt:
            print(f"  C{c['cut']:03d} {c['verdict']}: {c.get('problems')} {c.get('aside_pc') or ''} lines {c.get('lines')}")
        run.metric("cuts", len(done))
        run.metric("cuts_while_writing", len(writing))
        run.metric("clean", len(clean))
        run.metric("noticed", len(noticed))
        run.metric("silent", len(silent))
        run.metric("cuts_that_lost_counted_rows", len(lost))
        run.metric("silent_whole_after_reindex", len(index_only))
        run.metric("silent_unreadable_by_time", len(no_time))
        run.check("every cut was judged", not stopped and len(done) == a.cuts, stopped or f"{len(done)} of {a.cuts}")
        run.check("no cut damaged a file", not noticed and not silent,
                  f"{len(noticed)} noticed, {len(silent)} silent, of {len(done)}")
        run.check("every boot behind a cut was a power-on", not other_resets, str(other_resets))

        # ---- L9: restore ----------------------------------------------------------------
        try:
            dut.get("/api/status", tries=60)
            boots_cut = len([c for c in cuts if c.get("back_s") is not None])
            dbf.gate(dut, False)
            dbf.drain(dut, files0)
            dut.restart(found)
            back = {n: dut.settings(n) for n in found}
            run.check("L9 the settings are as found", back == found, "" if back == found else str(back)[:300])
            dbf.gate(dut, False)
            dbf.remove_mine(dut, files0)
            dbf.remove_journal_made_here(dut, files0)
            if kept:
                bad = []
                for f in kept:
                    with open(os.path.join(kept_dir, f), "rb") as fh:
                        code = dbf.upload(hp, f, fh.read())
                    if code != 200:
                        bad.append(f"{f}: upload HTTP {code}")
                bad += [f"{f}: differs" for f in kept if not any(b.startswith(f) for b in bad)
                        and dbf.download(hp, f) != open(os.path.join(kept_dir, f), "rb").read()]
                run.check("L9 the card's own database files are back, byte for byte", not bad,
                          "; ".join(bad) or f"{sorted(kept)}")
                if not bad:
                    kept = {}
            dbf.gate(dut, True)
            left = sorted(f for f in dbf.listing(dut) if f not in files0)
            run.check("L9 this run's files are removed", not left or bool(found["data_logger"].get("enabled")),
                      str(left))
            now = dbf.faults(dut)
            if not faults0 and now:
                dut.api("/api/faults/clear", "POST", {})
                now = dbf.faults(dut)
            run.check("L9 the faults are as found",
                      [f.get("code") for f in now] == [f.get("code") for f in faults0] or bool(faults0),
                      str([f.get("code") for f in now]))
            st1 = dut.get("/api/status")
            if cut_restarts is None:
                boots = st1.get("boot_count") - st0.get("boot_count")
                run.check("L9 every boot of the run was a planned restart", boots == dut.restarts,
                          f"boot_count +{boots} for {dut.restarts} restarts")
            else:
                # the counter starts at 1 behind a cut
                since = dut.restarts - cut_restarts
                run.check("L9 every boot since the last cut was a planned restart",
                          st1.get("boot_count") == 1 + since,
                          f"boot_count {st1.get('boot_count')} behind {boots_cut} cuts, {since} restarts since the last")
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("L9 restore", False, str(e))
        if kept:
            print(f"L9 the card's own database files are NOT back on the card; they are kept on this PC "
                  f"in {kept_dir}: {sorted(kept)}")
        try:
            psu.close()
        except Exception:  # noqa: BLE001
            pass

    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"LOG POWERCUT FAIL: {e}")
        sys.exit(1)
