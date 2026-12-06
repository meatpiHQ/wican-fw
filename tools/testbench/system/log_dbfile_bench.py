#!/usr/bin/env python3
"""The data logger and a database file that is not its own: the bench.

The finding (2026-12-03, the EN 18031 list's item G2): the logger goes on in
the newest file of its stream, and a file can reach the card from outside
(the card comes out of the unit; a file can be uploaded). A database file
carries SQL of its own: its schema. The firmware up to 6.0.0-beta.17 opened
such a file with SQLite 3.25.2 of 2018 as it was, so a trigger in the file
ran with every row the logger wrote, an SQL function of the SQLite port
(shox96, a decompressor that trusts a length inside its data) could be called
from there, and a file with a view in a table's place stopped the stream for
as long as it was the newest.

The claim since: the logger goes on only in a file whose schema is its own,
word for word. Any other database file is set aside as `<name>.corrupt`, the
rows SQLite can read are copied into a fresh file of the old name, the fault
`logger_file_corrupt` says so, and logging goes on in a new file. No SQL from
a file on the card runs.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP and the
console's WebSocket through an ssh tunnel, `--dut localhost:18081`; test.ps1
opens it), an SD card in the slot, the unit's clock valid (without a clock the
logger starts a new file every time and never goes on in one). No car, no
simulator, no PCAN: the frames come from the console command
`logger frametest <n>`.

Legs:
  L0  the unit as found; the run's settings (the logger on, the CAN stream in
      the SQLite format, a flush every 300 ms, the unit's CAN node on), one
      restart. The run stops here when the card holds set-aside files: the
      unit keeps two per stream and this run's would push them out. Database
      files the card holds as found are taken off it for the run and kept on
      this PC (the logger goes on in the newest file of a stream, and the
      run's frames must not land in a file that is not the run's)
  C0  the logger's own file: 200 frames into a fresh file, the writer parked
      and started again, 200 more. Judged: the logger went on in the same
      file, it holds the 400 frames, nothing was set aside. Its schema is
      what the other cases are built from
  C1  a trigger: the logger's schema, three rows, and one trigger that writes
      a row of its own for every frame. Judged: the file is set aside, the
      fault names it, the 200 frames are in a file of the logger's own, no
      row of the trigger exists anywhere, the three rows are copied into a
      file of the old name whose schema is the logger's
  C2  a function of the port: the same with a trigger that calls
      `shox96_0_2c`. Judged like C1
  C3  a view in a table's place: `frames` is a view. Judged: set aside, the
      fault, the 200 frames in a file of the logger's own (nothing can be
      copied out of this one)
  C4  a file that asks for the write-ahead log: the unit's own file with
      the two version bytes of its header set to 2. This build of SQLite
      has no write-ahead log and says "not a database". Judged like C3
      (the firmware up to 6.0.0-beta.17 set this one aside too: the case is
      here so that it stays so)
  C5  a file an earlier firmware wrote (fixtures/can_6.0.0-beta.17.db: 400
      frames, written by a 6.0.0-beta.17 build with SQLite 3.25.2):
      uploaded as the newest of the stream. Judged: the logger goes on in
      it, it then holds the 600 frames, nothing is set aside. This is the
      guard on the schema's wording: a file of a unit in the field must
      stay the logger's own after every update
  L9  restore: the settings as found (one restart), this run's files
      removed, the card's own database files put back byte for byte, the
      fault cleared when no fault was there as found; no
      unexpected reset, the stack headroom of the writer and the drain task,
      the heap floor. The E lines of data_logger are this run's own doing
      and are not judged

  python tools/testbench/system/log_dbfile_bench.py [--dut localhost:18081]
                                                    [--keep-own-file <path>]

`--keep-own-file` saves the file of C0 (the unit's own, 400 frames): that is
how the fixture of C5 was made, with a firmware of before the change on the
unit.

Two planned restarts, about 3 minutes. Prints `LOG DBFILE PASS`.
"""
import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.error
import urllib.request

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_here, "..", "lib"))
import pcbench  # noqa: E402
from wsmin import WS, OP_TEXT  # noqa: E402

FRAMES = 200                # one chunk of the console command: numbers 0..199
QUEUED = f"queued {FRAMES}/{FRAMES}"
FAULT = "logger_file_corrupt"
SEED = [(1700000000000 + k, 0x7E8 + k, bytes([0x5E, 0xED, k, 0, 0, 0, 0, 0]))
        for k in range(3)]  # the rows a stranger brings along
LOGGER = {"enabled": True, "format": "sqlite", "can_format": "sqlite",
          "can_log": True, "autopid_log": "off", "can_filter": "",
          "flush_ms": 300}
CAN = {"enabled": True, "baud": "500", "silent": False}
TRIGGER = ("CREATE TRIGGER card_sql AFTER INSERT ON frames BEGIN "
           "INSERT INTO clock_steps (ts, delta_ms, source) "
           "VALUES (NEW.ts, NEW.id, 'trigger ran'); END")
# One call, first in the list: the firmware up to 6.0.0-beta.17 parsed with a
# stack of 20 entries, and a call inside a call did not fit (it then said
# "malformed database schema, parser stack overflow" and set the file aside).
FUNCTION = ("CREATE TRIGGER card_fn AFTER INSERT ON frames BEGIN "
            "INSERT INTO clock_steps (ts, delta_ms, source) VALUES ("
            "shox96_0_2c('hello hello'), NEW.id, 'function ran'); END")
FIXTURE = os.path.join(_here, "fixtures", "can_6.0.0-beta.17.db")
CARD_ROWS = ("trigger ran", "function ran")
KEEP_MAX = 32 * 1024 * 1024  # the card's own database files, taken off for the run


def cli(hostport, cmd, markers, timeout=45):
    """One console command over /ws/cli; the output up to one of `markers`."""
    host, _, port = hostport.partition(":")
    ws = WS(host, int(port or 80), "/ws/cli", timeout=10)
    try:
        ws.send((cmd + "\n").encode(), opcode=OP_TEXT)
        out = ""
        end = time.time() + timeout
        while time.time() < end:
            try:
                op, payload = ws.recv_frame()
            except Exception:  # noqa: BLE001  (a quiet second on the socket)
                continue
            if op in (OP_TEXT, 2):
                out += payload.decode("utf-8", "replace")
                if any(m in out for m in markers):
                    return out
        raise pcbench.Bench(f"cli '{cmd}': none of {markers} in: {out[-200:]!r}")
    finally:
        try:
            ws.s.close()
        except Exception:  # noqa: BLE001
            pass


def gate(dut, on):
    """The writer parked (its files closed: they can be read, removed and
    replaced) or running again."""
    dut.api("/api/logger/gate", "POST", {"enabled": on})
    time.sleep(1.5)


def listing(dut):
    """{name: size} of /sd/logs."""
    code, r = dut.api("/api/fs/list?path=/sd/logs")
    if code != 200 or not isinstance(r, dict):
        return {}
    return {e["name"]: e.get("size", 0) for e in r.get("entries", [])
            if not e.get("dir")}


def remove_mine(dut, files0):
    """Remove the log files this run made (set-aside ones too). The gate is
    the caller's."""
    for f in sorted(listing(dut)):
        if f not in files0 and f.startswith(("dl_", "can_")):
            dut.api(f"/api/fs/file?path=/sd/logs/{f}", "DELETE")


#: the unit's own record of what its clock did (data_logger_journal.c)
JOURNAL = "clock.jsonl"


def remove_journal_made_here(dut, files0):
    """On a card without a clock journal the writer makes one at its first
    lap, as behind a full factory reset, which empties /sd/logs: then it is
    this run that caused the file, and as found means without it. Removed
    once, at the end (during the run the unit keeps its journal). The gate
    is the caller's: the writer parked."""
    if JOURNAL in files0 or JOURNAL not in listing(dut):
        return
    code, _ = dut.api(f"/api/fs/file?path=/sd/logs/{JOURNAL}", "DELETE")
    print(f"L9 the card had no clock journal as found: the one the unit made in "
          f"this run is removed (HTTP {code})")


def download(hostport, name):
    with urllib.request.urlopen(
            f"http://{hostport}/api/fs/download?path=/sd/logs/{name}",
            timeout=180) as r:
        return r.read()


def upload(hostport, name, blob):
    req = urllib.request.Request(
        f"http://{hostport}/api/fs/upload?path=/sd/logs/{name}", data=blob,
        method="POST", headers={"Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def can_stream(dut, secs=40):
    """/api/logger once the logger runs with a CAN file open ({} if not)."""
    st = {}
    end = time.time() + secs
    while time.time() < end:
        st = dut.get("/api/logger")
        can = st.get("can") or {}
        if st.get("running") and st.get("storage_ok") and can.get("enabled") \
                and can.get("file"):
            return st
        time.sleep(1.5)
    return st


def written(dut):
    return (dut.get("/api/logger").get("can") or {}).get("frames_written", 0)


def burst(dut, hp, secs=30):
    """200 frames queued and written; (queued?, written by this burst,
    the logger's last word)."""
    base = written(dut)
    try:
        out = cli(hp, f"logger frametest {FRAMES}",
                  (QUEUED, "CAN stream off", "frames must be"))
    except pcbench.Bench as e:
        return False, 0, str(e)[:160]
    lg = {}
    end = time.time() + secs
    while time.time() < end:
        lg = dut.get("/api/logger")
        can = lg.get("can") or {}
        if can.get("frames_written", 0) - base >= FRAMES and can.get("queued") == 0:
            break
        time.sleep(1)
    time.sleep(1)                        # one flush period and a bit
    return QUEUED in out, ((lg.get("can") or {}).get("frames_written", 0) - base), lg


def with_db(blob, fn):
    """fn(connection) on a copy of a downloaded database, read only."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.write(fd, blob)
    os.close(fd)
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return fn(con)
    except sqlite3.Error as e:
        return e
    finally:
        con.close()
        os.unlink(path)


def schema_of(con):
    return sorted((t, n, s) for t, n, s in
                  con.execute("SELECT type, name, sql FROM sqlite_master"))


def bench_frames(con):
    """The numbers of the console command's frames, in file order."""
    out = []
    for can_id, data in con.execute("SELECT id, data FROM frames ORDER BY rowid"):
        if data is None or len(data) != 8 or data[4:7] != b"\xAB\xCD\xEF" \
                or not 0x100 <= can_id <= 0x10F:
            continue
        out.append(int.from_bytes(data[0:4], "little"))
    return out


def seed_frames(con):
    return [(ts, i, bytes(d)) for ts, i, d in con.execute(
        "SELECT ts, id, data FROM frames ORDER BY rowid") if bytes(d)[:2] == b"\x5E\xED"]


def card_rows(con):
    return con.execute("SELECT count(*) FROM clock_steps WHERE source IN (?, ?)",
                       CARD_ROWS).fetchone()[0]


def make_db(own_schema, extra=(), view=False):
    """A database file with the logger's schema (as the unit wrote it), the
    seed rows, and what makes it a stranger."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.unlink(path)
    con = sqlite3.connect(path)
    try:
        con.create_function("shox96_0_2c", 1, lambda x: x)   # a stand-in to get the trigger stored
        con.execute("PRAGMA page_size=512")
        # the tables before their indexes
        for _, name, sql in sorted(own_schema, key=lambda x: x[0] != "table"):
            if sql is None:
                continue
            if view and name == "frames_ts":
                continue                  # no index on a view
            if view and name == "frames":
                sql = sql.replace("CREATE TABLE frames ", "CREATE TABLE frames_t ", 1)
            con.execute(sql)
        if view:
            con.execute("CREATE VIEW frames AS SELECT * FROM frames_t")
        target = "frames_t" if view else "frames"
        con.executemany(f"INSERT INTO {target} (ts, id, ext, rtr, dlc, data) "
                        "VALUES (?, ?, 0, 0, 8, ?)", SEED)
        for sql in extra:
            con.execute(sql)
        con.commit()
    finally:
        con.close()
    with open(path, "rb") as f:
        blob = f.read()
    os.unlink(path)
    return blob


def next_name(dut):
    """A CAN file name newer than every file on the card."""
    newest = int(time.time())
    for f in listing(dut):
        digits = f[4:14]
        if f.startswith("can_") and digits.isdigit():
            newest = max(newest, int(digits))
    return f"can_{newest + 5:010d}.db"


def faults(dut):
    code, r = dut.api("/api/faults")
    return r.get("faults", []) if code == 200 and isinstance(r, dict) else []


def drain(dut, files0):
    """Frames a case left in the queue go into a file of this run, which is
    removed: nothing is carried into the next case or left for the unit."""
    remove_mine(dut, files0)
    gate(dut, True)
    end = time.time() + 30
    while time.time() < end:
        if (dut.get("/api/logger").get("can") or {}).get("queued") == 0:
            break
        time.sleep(1)
    time.sleep(1)
    gate(dut, False)
    remove_mine(dut, files0)


def own_file(run, dut, hp, files0, keep=None):
    """C0; the schema of a file the unit wrote ([] when it wrote none) and
    the file itself."""
    gate(dut, False)
    remove_mine(dut, files0)
    gate(dut, True)
    name = (can_stream(dut).get("can") or {}).get("file")
    queued1, n1, _ = burst(dut, hp)
    gate(dut, False)
    gate(dut, True)
    again = (can_stream(dut).get("can") or {}).get("file")
    queued2, n2, lg = burst(dut, hp)
    gate(dut, False)
    files = listing(dut)
    run.check("C0 two bursts of 200 frames are queued and written",
              queued1 and queued2 and n1 >= FRAMES and n2 >= FRAMES,
              f"written {n1} and {n2}")
    run.check("C0 the logger goes on in its own file", bool(name) and again == name,
              f"{name!r} then {again!r}" + ("" if again == name else
                                            " (is the unit's clock valid?)"))
    aside = [f for f in files if f not in files0 and f.endswith(".corrupt")]
    run.check("C0 nothing is set aside", not aside, str(aside))
    if not name or name not in files:
        run.check("C0 the file holds the 400 frames", False, f"no file {name!r}: {sorted(files)}")
        return [], b""
    blob = download(hp, name)
    got = with_db(blob, bench_frames)
    want = list(range(FRAMES)) * 2
    run.check("C0 the file holds the 400 frames", got == want,
              f"{len(got)} frames" if isinstance(got, list) else f"not read: {got}")
    schema = with_db(blob, schema_of)
    if keep and got == want:
        with open(keep, "wb") as f:
            f.write(blob)
        print(f"C0 the unit's file is kept as {keep} ({len(blob)} B)")
    return (schema if isinstance(schema, list) else []), blob


def earlier_file(run, dut, hp, files0):
    """C5: a file an earlier firmware wrote is gone on in."""
    if not os.path.isfile(FIXTURE):
        run.check("C5 an earlier firmware's file: the fixture is there", False, FIXTURE)
        return
    with open(FIXTURE, "rb") as f:
        blob = f.read()
    had = with_db(blob, bench_frames)
    remove_mine(dut, files0)
    name = next_name(dut)
    ring0 = set(dut.ring_lines())
    code = upload(hp, name, blob)
    if code != 200:
        run.check("C5 an earlier firmware's file is on the card", False, f"upload HTTP {code}")
        return
    faults_before = [f.get("code") for f in faults(dut)]
    gate(dut, True)
    lg = can_stream(dut, secs=20)
    queued, n, _ = burst(dut, hp)
    gate(dut, False)
    files = listing(dut)
    mine = sorted(f for f in files if f not in files0 and f.startswith("can_"))
    print(f"C5 an earlier firmware's file: uploaded {name}; the logger's file "
          f"{(lg.get('can') or {}).get('file')!r}; on the card after the burst: {mine}")
    for ln in [x for x in dut.ring_lines() if x not in ring0 and "data_logger:" in x][:14]:
        print(f"    the unit: {ln[:230]}")
    run.check("C5 an earlier firmware's file: the logger goes on in it",
              (lg.get("can") or {}).get("file") == name and mine == [name], str(mine))
    run.check("C5 an earlier firmware's file: no fault",
              [f.get("code") for f in faults(dut)] == faults_before,
              str([f.get("code") for f in faults(dut)]))
    got = with_db(download(hp, name), bench_frames) if name in files else []
    want = (had if isinstance(had, list) else []) + list(range(FRAMES))
    run.check("C5 an earlier firmware's file: it holds its 400 frames and the 200 new ones",
              queued and isinstance(had, list) and len(had) == 2 * FRAMES and got == want,
              f"{len(got) if isinstance(got, list) else got} frames, written by the burst {n}")
    drain(dut, files0)


def stranger(run, dut, hp, tag, what, blob, files0, own_schema, copied):
    """One file that is not the logger's; `copied`: its rows can be read."""
    remove_mine(dut, files0)
    name = next_name(dut)
    ring0 = set(dut.ring_lines())
    code = upload(hp, name, blob)
    if code != 200:
        run.check(f"{tag} {what}: the file is on the card", False, f"upload HTTP {code}")
        return
    gate(dut, True)
    lg = can_stream(dut, secs=20)
    queued, n, lg2 = burst(dut, hp)
    gate(dut, False)
    files = listing(dut)
    mine = sorted(f for f in files if f not in files0 and f.startswith("can_"))
    print(f"{tag} {what}: uploaded {name}; the logger's file {(lg.get('can') or {}).get('file')!r}; "
          f"on the card after the burst: {mine}")
    said = [ln for ln in dut.ring_lines() if ln not in ring0 and "data_logger:" in ln]
    for ln in said[:14]:
        print(f"    the unit: {ln[:230]}")

    run.check(f"{tag} {what}: the file is set aside", name + ".corrupt" in files, str(mine))
    hit = [f for f in faults(dut) if f.get("code") == FAULT]
    run.check(f"{tag} {what}: the fault names the file",
              bool(hit) and hit[0].get("detail") == name,
              str(hit[0]) if hit else "no fault logger_file_corrupt")

    got, card, unread, aside = [], 0, [], "not there"
    for f in mine:
        if not f.endswith((".db", ".db.corrupt")):
            continue
        b = download(hp, f)
        if f.endswith(".corrupt"):
            # nothing was written into it: byte for byte what came onto the card
            if f == name + ".corrupt":
                aside = "unchanged" if b == blob else "CHANGED"
            continue
        r = with_db(b, bench_frames)
        if isinstance(r, list):
            got.extend(r)
        else:
            unread.append(f"{f}: {r}")
        r = with_db(b, card_rows)
        if isinstance(r, int):
            card += r
        else:
            unread.append(f"{f}: {r}")
    run.check(f"{tag} {what}: the 200 frames are in a file of the logger's",
              queued and got == list(range(FRAMES)),
              f"{len(got)} frames, written by the burst {n}"
              + (f", errors {lg2.get('errors')}" if isinstance(lg2, dict) else f", {lg2}"))
    run.check(f"{tag} {what}: no SQL of the file ran",
              card == 0 and not unread and aside != "CHANGED",
              f"{card} row(s) written by the file's own SQL; the file set aside is {aside}"
              + (f"; {unread}" if unread else ""))

    if copied:
        if name in files:
            b = download(hp, name)
            seeds = with_db(b, seed_frames)
            schema = with_db(b, schema_of)
            run.check(f"{tag} {what}: its rows are copied into a file of the old name",
                      seeds == SEED, f"{len(seeds) if isinstance(seeds, list) else seeds} of {len(SEED)} rows")
            run.check(f"{tag} {what}: that file's schema is the logger's",
                      isinstance(schema, list) and set(schema) <= set(own_schema),
                      str([x[1] for x in schema if x not in own_schema]) if isinstance(schema, list) else str(schema))
        else:
            run.check(f"{tag} {what}: its rows are copied into a file of the old name",
                      False, f"no file {name}")
    drain(dut, files0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--keep-own-file", default=None,
                    help="save the unit's own file of C0 here (how the fixture of C5 is made)")
    args = ap.parse_args()
    hp = args.dut

    run = pcbench.Run("LOG DBFILE")
    dut = pcbench.Dut(hp, own_tags=(), tasks=("dl_writer", "dl_can"))

    # ---- L0: as found, the run's settings ---------------------------------------
    st0 = dut.get("/api/status")
    found = {"data_logger": dut.settings("data_logger"),
             "can_manager": dut.settings("can_manager")}
    files0 = set(listing(dut))
    faults0 = faults(dut)
    dut.as_found()
    print(f"L0 as found: {st0.get('version')}, logger enabled "
          f"{found['data_logger'].get('enabled')}, files {sorted(files0)}, "
          f"faults {[f.get('code') for f in faults0]}")
    aside0 = sorted(f for f in files0 if f.endswith(".corrupt"))
    if aside0:
        run.check("L0 the card holds no set-aside files", False,
                  f"{aside0}: the unit keeps two per stream and this run's would "
                  "push them out; move them off the card first")
        return run.verdict()

    held = sorted(f for f in files0
                  if f.startswith(("dl_", "can_")) and f.endswith(".db"))
    sizes0 = listing(dut)
    if sum(sizes0.get(f, 0) for f in held) > KEEP_MAX:
        run.check("L0 the card's own database files can be taken off for the run", False,
                  f"{sum(sizes0.get(f, 0) for f in held)} B in {len(held)} files: more "
                  f"than {KEEP_MAX} B; move them off the card first")
        return run.verdict()
    kept_dir, kept = None, {}

    try:
        if held:
            gate(dut, False)
            kept_dir = tempfile.mkdtemp(prefix="logdbfile_as_found_")
            for f in held:
                blob = download(hp, f)
                with open(os.path.join(kept_dir, f), "wb") as fh:
                    fh.write(blob)
                kept[f] = len(blob)
                dut.api(f"/api/fs/file?path=/sd/logs/{f}", "DELETE")
            print(f"L0 the card's own database files are off the card for the run, "
                  f"kept in {kept_dir}: {kept}")
            gate(dut, True)
        dut.restart({"data_logger": LOGGER, "can_manager": CAN})
        lg = can_stream(dut)
        run.check("L0 the logger runs with a CAN file open",
                  bool((lg.get("can") or {}).get("file")),
                  f"file {(lg.get('can') or {}).get('file')!r}, storage_ok {lg.get('storage_ok')}")

        own_schema, own_blob = own_file(run, dut, hp, files0, keep=args.keep_own_file)
        if not own_schema:
            run.check("C0 the unit's own file gives the schema for the other cases", False,
                      "no file of the unit's to build them from")
        else:
            print("C0 the schema of the unit's file: " + ", ".join(
                f"{t} {n}" for t, n, _ in own_schema))
            stranger(run, dut, hp, "C1", "a trigger",
                     make_db(own_schema, extra=(TRIGGER,)), files0, own_schema, True)
            stranger(run, dut, hp, "C2", "a function of the port",
                     make_db(own_schema, extra=(FUNCTION,)), files0, own_schema, True)
            stranger(run, dut, hp, "C3", "a view in a table's place",
                     make_db(own_schema, view=True), files0, own_schema, False)
            wal = bytearray(own_blob)
            wal[18] = wal[19] = 2         # the header's write and read version
            stranger(run, dut, hp, "C4", "a file that asks for the write-ahead log",
                     bytes(wal), files0, own_schema, False)
            # after the strangers: their fault is cleared so that this case's
            # "no fault" is its own
            if not faults0:
                dut.api("/api/faults/clear", "POST", {})
            earlier_file(run, dut, hp, files0)
    finally:
        # ---- L9: restore ---------------------------------------------------------------
        try:
            dut.get("/api/status", tries=40)
            gate(dut, False)
            drain(dut, files0)
            dut.restart(found)
            back = {n: dut.settings(n) for n in found}
            run.check("L9 the settings are as found", back == found,
                      "" if back == found else str(back)[:300])
            gate(dut, False)
            remove_mine(dut, files0)
            remove_journal_made_here(dut, files0)
            if kept:
                bad = []
                for f in kept:
                    with open(os.path.join(kept_dir, f), "rb") as fh:
                        code = upload(hp, f, fh.read())
                    if code != 200:
                        bad.append(f"{f}: upload HTTP {code}")
                bad += [f"{f}: differs" for f in kept
                        if not any(b.startswith(f) for b in bad)
                        and download(hp, f) != open(os.path.join(kept_dir, f), "rb").read()]
                run.check("L9 the card's own database files are back, byte for byte",
                          not bad, "; ".join(bad) or f"{sorted(kept)}")
                if not bad:
                    shutil.rmtree(kept_dir, ignore_errors=True)
                    kept = {}
            gate(dut, True)
            left = sorted(f for f in listing(dut) if f not in files0)
            # a logger that is on as found opens its files again: those stay
            run.check("L9 this run's files are removed",
                      not left or bool(found["data_logger"].get("enabled")), str(left))
            now = faults(dut)
            if not faults0 and now:
                dut.api("/api/faults/clear", "POST", {})
                now = faults(dut)
            elif faults0 and any(f.get("code") == FAULT for f in now) \
                    and not any(f.get("code") == FAULT for f in faults0):
                print(f"L9 the fault {FAULT} of this run stays: other faults were "
                      "there as found, and the unit clears all of them or none")
            run.check("L9 the faults are as found",
                      [f.get("code") for f in now] == [f.get("code") for f in faults0]
                      or bool(faults0), str([f.get("code") for f in now]))
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("L9 restore", False, str(e))
        if kept:
            print(f"L9 the card's own database files are NOT back on the card; "
                  f"they are kept on this PC in {kept_dir}: {sorted(kept)}")

    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"LOG DBFILE FAIL: {e}")
        sys.exit(1)
