#!/usr/bin/env python3
"""The data logger's name table (issue #1107, 2026-11-29): the bench.

The report: a WiCAN PRO with an AutoPID config of 351 parameters logged 256
names; 118 parameters were polled, had values and never reached the SD log,
with `dropped` 0, `errors` 0 and no line in the device log. Names of an
older config kept their slots through uploads, restarts and new files; only
a power cut freed them.

The claim since: the table holds 2304 names (AutoPID's 2048 and room for the
device's own), a name it does not take is counted (`names.refused` on
`GET /api/logger`), said once in the log and, for a full table, latched as
the fault `logger_names_full`; a restart frees every name nothing queued
points at, and a record queued over that restart is still written under its
own name.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP and the
console's WebSocket through an ssh tunnel, `--dut localhost:18081`; test.ps1
opens it), an SD card in the slot. No car, no simulator, no PCAN: the names
come from the console command `logger names <n> <source> <prefix>`, which
calls data_logger_register_param(), the function the AutoPID value sink
calls for every sample, and queues one record per name (its number).

Legs:
  L0  the unit as found; the reporter's settings (enabled, sqlite,
      autopid_log changed), one restart; the logger runs with a file open
  L1  the surfaces: `names` {used, cap, refused} on /api/logger, the cap at
      least AutoPID's 2048 + 64, the console's `names:` line
  L2  the report: 400 new names are all held, `names.used` grows by 400,
      nothing is refused, and the file's `params` table holds every one of
      them with its record (a firmware without `logger names`: one console
      command per name, so the old firmware's count is on record)
  L3  the full table: names up to the cap and 50 beyond; exactly 50 are
      refused and counted, the table is at its cap, the log has ONE line
      about it (a W, with the first refused name) and no E line, the fault
      `logger_names_full` is latched with that name, and every held name's
      record is in the file
  L4  a restart frees the names: 5 records queued behind the paused gate
      under a name of L2 ride over a plain restart; after it `salvaged`
      counts them, the table holds the unit's own few names, a new name is
      taken, and the 5 values are in the file under their own name
  L5  restore: the fault this run latched cleared (when the list was empty
      as found), the settings as found (one restart), this run's files
      removed; no unexpected reset, no E line of data_logger, the writer's
      stack headroom, the heap floor

  python tools/testbench/system/log_names_bench.py [--dut localhost:18081]

Three planned restarts, about 4 minutes. Prints `LOG NAMES PASS`.
"""
import argparse
import os
import re
import sqlite3
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "lib"))
import pcbench  # noqa: E402
from wsmin import WS, OP_TEXT  # noqa: E402

OWN_TAGS = ("data_logger",)
SOURCE = "lognames"
AUTOPID_MAX = 2048          # AP_MAX_PARAMS: what one AutoPID config can hold
REPORT_N = 400              # more names than the report's 351
BEYOND = 50                 # names past the cap in L3
REFUSED_TEXT = "param registration failed"
FULL_TEXT = "name table is full"
FAULT = "logger_names_full"


def cli(hostport, cmd, markers, timeout=90):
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


def names_cmd(hostport, n, prefix):
    """`logger names`: (held, refused), or None on a firmware without it
    (the command then prints the logger's status)."""
    out = cli(hostport, f"logger names {n} {SOURCE} {prefix}",
              ("names: ", "export:"), timeout=240)
    m = re.search(r"names: (\d+) held, (\d+) refused", out)
    return (int(m.group(1)), int(m.group(2))) if m else None


def one_name(hostport, name, rows=1):
    """`logger test`: True when the name was taken and its rows queued."""
    out = cli(hostport, f"logger test {rows} {SOURCE} {name}",
              ("queued ", REFUSED_TEXT))
    return REFUSED_TEXT not in out


def wait_logger(dut, secs=40):
    st = {}
    end = time.time() + secs
    while time.time() < end:
        st = dut.get("/api/logger")
        if st.get("running") and st.get("storage_ok") and st.get("file"):
            return st
        time.sleep(1.5)
    return st


def settled_names(dut, secs=20):
    """`names` once the unit's own producers have given theirs (two equal
    reads 3 s apart)."""
    last = None
    end = time.time() + secs
    while time.time() < end:
        n = dut.get("/api/logger").get("names")
        if n is None or (last is not None and n.get("used") == last.get("used")):
            return n
        last = n
        time.sleep(3)
    return last


def log_files(dut):
    code, r = dut.api("/api/fs/list?path=/sd/logs")
    if code != 200 or not isinstance(r, dict):
        return []
    return sorted(e["name"] for e in r.get("entries", []) if not e.get("dir"))


def read_rows(dut, hostport, fname):
    """{name: [values]} of this bench's source in the sqlite file `fname`,
    and how many names the file holds in all. The writer is parked for the
    download (the active file is locked)."""
    end = time.time() + 40
    while time.time() < end and dut.get("/api/logger").get("queued", 0) > 0:
        time.sleep(0.7)
    time.sleep(6.5)                      # one flush period (flush_ms 5000)
    dut.api("/api/logger/gate", "POST", {"enabled": False})
    time.sleep(1.5)
    try:
        with urllib.request.urlopen(
                f"http://{hostport}/api/fs/download?path=/sd/logs/{fname}",
                timeout=90) as r:
            blob = r.read()
    finally:
        dut.api("/api/logger/gate", "POST", {"enabled": True})
    fd, path = tempfile.mkstemp(suffix=".db")
    os.write(fd, blob)
    os.close(fd)
    try:
        db = sqlite3.connect(path)
        total = db.execute("SELECT count(*) FROM params").fetchone()[0]
        rows = db.execute(
            "SELECT p.name, r.value FROM records r JOIN params p ON p.id = r.param_id "
            "WHERE p.source = ? ORDER BY r.rowid", (SOURCE,)).fetchall()
        db.close()
    finally:
        os.unlink(path)
    by_name = {}
    for name, value in rows:
        by_name.setdefault(name, []).append(value)
    return by_name, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    args = ap.parse_args()
    hp = args.dut

    run = pcbench.Run("LOG NAMES")
    dut = pcbench.Dut(hp, own_tags=OWN_TAGS, tasks=("dl_writer",))

    # ---- L0: as found, the reporter's settings ---------------------------------
    st0 = dut.get("/api/status")
    found = dut.settings("data_logger")
    files0 = log_files(dut)
    faults0 = dut.get("/api/faults").get("faults", [])
    dut.as_found()
    print(f"L0 as found: {st0.get('version')}, logger enabled {found.get('enabled')}, "
          f"format {found.get('format')}, autopid_log {found.get('autopid_log')}, "
          f"{len(faults0)} fault(s), files {files0}")
    mine = []                            # the log files this run made

    try:
        dut.restart({"data_logger": {"enabled": True, "format": "sqlite",
                                     "autopid_log": "changed"}})
        lg = wait_logger(dut)
        run.check("L0 the logger runs with a file open", bool(lg.get("file")),
                  f"file {lg.get('file')!r}, storage_ok {lg.get('storage_ok')}")

        # ---- L1: the surfaces -------------------------------------------------------
        names = settled_names(dut)
        run.check("L1 /api/logger carries names {used, cap, refused}",
                  isinstance(names, dict) and all(k in names for k in ("used", "cap", "refused")),
                  str(names))
        names = names or {}
        cap = names.get("cap") or 0
        run.check(f"L1 the table holds AutoPID's {AUTOPID_MAX} names and 64 more",
                  cap >= AUTOPID_MAX + 64, f"cap {cap}")
        run.check("L1 nothing refused at the start", names.get("refused") == 0,
                  str(names.get("refused")))
        out = cli(hp, "logger", ("export:",))
        run.check("L1 the console's status has the names line",
                  re.search(r"names:\s+\d+ of \d+, refused \d+", out) is not None,
                  (re.search(r"names:.*", out) or [""])[0] if "names:" in out else "no line")
        used0 = names.get("used") or 0
        run.metric("names_used_at_start", used0)

        # ---- L2: the report: 400 new names -------------------------------------------
        got = names_cmd(hp, REPORT_N, "a")
        by_hand = got is None            # a firmware before the command
        if by_hand:
            held = sum(1 for i in range(REPORT_N) if one_name(hp, f"a{i:04d}"))
            got = (held, REPORT_N - held)
            print("L2 no `logger names` on this firmware: one console command per name")
        run.metric("report_names_held", got[0])
        run.metric("report_names_refused", got[1])
        run.check(f"L2 {REPORT_N} new names are all held", got == (REPORT_N, 0),
                  f"{got[0]} held, {got[1]} refused")
        run.check("L2 a name for the restart leg is held", one_name(hp, "keep"))
        n2 = dut.get("/api/logger").get("names") or {}
        run.check(f"L2 names.used grew by {REPORT_N + 1}, nothing refused",
                  n2.get("used") == used0 + REPORT_N + 1 and n2.get("refused") == 0,
                  f"{used0} -> {n2.get('used')}, refused {n2.get('refused')}")
        lg = dut.get("/api/logger")
        mine = [f for f in log_files(dut) if f not in files0]
        rows, total = read_rows(dut, hp, lg["file"]) if lg.get("file") else ({}, 0)
        # `logger names` writes the name's number, `logger test 1` writes 0
        want = {f"a{i:04d}": [0.0 if by_hand else float(i)] for i in range(REPORT_N)}
        got_rows = {k: v for k, v in rows.items() if k.startswith("a")}
        bad = [k for k in want if got_rows.get(k) != want[k]]
        run.metric("report_names_in_file", len(got_rows))
        run.check(f"L2 the file holds every one of the {REPORT_N} names with its record",
                  not bad and len(got_rows) == REPORT_N,
                  f"{len(got_rows)} names of this leg in the file ({total} in all), "
                  f"{len(bad)} wrong or missing: {bad[:4]}")
        run.check("L2 nothing dropped, no storage error",
                  lg.get("dropped") == 0 and lg.get("errors") == 0,
                  f"dropped {lg.get('dropped')}, errors {lg.get('errors')}")

        # ---- L3: the full table ---------------------------------------------------------
        if cap:
            used = (dut.get("/api/logger").get("names") or {}).get("used", 0)
            room = cap - used
            t0 = time.time()
            got = names_cmd(hp, room + BEYOND, "f") or (0, 0)
            run.metric("fill_s", round(time.time() - t0, 1))
            run.check(f"L3 the table takes names up to its cap and refuses the {BEYOND} beyond",
                      got == (room, BEYOND), f"room {room}: {got[0]} held, {got[1]} refused")
            late = one_name(hp, "late")
            n3 = dut.get("/api/logger").get("names") or {}
            run.check("L3 the table is at its cap and every refusal is counted",
                      n3.get("used") == cap and n3.get("refused") == BEYOND + 1 and not late,
                      f"used {n3.get('used')} of {cap}, refused {n3.get('refused')} "
                      f"(want {BEYOND + 1}), one more name {'taken' if late else 'refused'}")
            first = f"{SOURCE}.f{room:04d}"
            ring = [ln for ln in dut.ring_lines() if ln not in dut.ring0]
            said = [ln for ln in ring if FULL_TEXT in ln]
            run.check("L3 the log says it once, as a warning, with the first refused name",
                      len(said) == 1 and said[0].startswith("W (") and first in said[0],
                      f"{len(said)} line(s): {said[0][:160] if said else ''}")
            faults = dut.get("/api/faults").get("faults", [])
            hit = [f for f in faults if f.get("code") == FAULT]
            run.check(f"L3 the fault {FAULT} is latched with that name",
                      len(hit) == 1 and hit[0].get("detail") == first,
                      str(hit[:1]))
            lg = dut.get("/api/logger")
            rows, total = read_rows(dut, hp, lg["file"]) if lg.get("file") else ({}, 0)
            fill_rows = {k: v for k, v in rows.items() if k.startswith("f")}
            bad = [k for k in (f"f{i:04d}" for i in range(room)) if fill_rows.get(k) != [float(k[1:])]]
            run.metric("fill_names_in_file", len(fill_rows))
            run.check("L3 every held name's record is in the file, no refused name is",
                      not bad and len(fill_rows) == room,
                      f"{len(fill_rows)} of {room} names ({total} in the file), wrong or missing: {bad[:4]}")
        else:
            run.check("L3 the full table", False, "no cap on /api/logger: not run")

        # ---- L4: a restart frees the names, a queued record keeps its own ------------
        dut.api("/api/logger/gate", "POST", {"enabled": False})
        time.sleep(1.5)
        queued = one_name(hp, "keep", rows=5)
        q = dut.get("/api/logger").get("queued", 0)
        run.check("L4 5 records wait behind the paused gate", queued and q >= 5, f"queued {q}")
        dut.restart()
        lg = wait_logger(dut)
        mine = [f for f in log_files(dut) if f not in files0]
        n4 = settled_names(dut) or {}
        run.metric("names_used_after_restart", n4.get("used"))
        run.check("L4 the restart carried the queued records", (lg.get("salvaged") or 0) >= 5,
                  f"salvaged {lg.get('salvaged')}, salvage_dropped {lg.get('salvage_dropped')}")
        run.check("L4 the restart freed the names: the table holds the unit's own few",
                  isinstance(n4.get("used"), int) and n4["used"] <= used0 + 8 and n4.get("refused") == 0,
                  f"used {n4.get('used')} (at the start {used0}, full {cap}), refused {n4.get('refused')}")
        run.check("L4 a new name is taken, with no power cut", one_name(hp, "fresh"))
        keep = []
        for f in mine:
            if f.endswith(".db"):
                rows, _ = read_rows(dut, hp, f)
                keep += rows.get("keep", [])
        run.check("L4 the carried records are in the file under their own name",
                  sorted(keep) == [0.0, 0.0, 0.5, 1.0, 1.5, 2.0], f"keep = {sorted(keep)}")
    finally:
        # ---- L5: restore ---------------------------------------------------------------
        try:
            faults = dut.get("/api/faults").get("faults", [])
            if any(f.get("code") == FAULT for f in faults):
                if not faults0 and all(f.get("code") == FAULT for f in faults):
                    code, r = dut.api("/api/faults/clear", "POST", {})
                    print(f"L5 the fault this run latched cleared: HTTP {code} {r}")
                else:
                    print(f"L5 {FAULT} LEFT latched: other faults are stored, the clear takes all "
                          f"(as found {faults0}, now {faults})")
            dut.restart({"data_logger": found})
            back = dut.settings("data_logger")
            run.check("L5 the logger's settings are as found", back == found, str(back))
            for f in [x for x in log_files(dut) if x not in files0]:
                code, _ = dut.api(f"/api/fs/file?path=/sd/logs/{f}", "DELETE")
                print(f"L5 removed /sd/logs/{f}: HTTP {code}")
            left = dut.get("/api/faults").get("faults", [])
            run.check("L5 the fault list is as found",
                      sorted(f.get("code") for f in left) == sorted(f.get("code") for f in faults0),
                      str([f.get("code") for f in left]))
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("L5 restore", False, str(e))

    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"LOG NAMES FAIL: {e}")
        sys.exit(1)
