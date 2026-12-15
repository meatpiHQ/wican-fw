#!/usr/bin/env python3
"""The export route and a card with many log files: the bench.

The report (2026-12-15): a user's Home Assistant filled in the time the car
was away for a few days (Store and forward), then stopped doing so. Nothing
in any log said why.

The finding: `GET /api/logger/export` listed at most 64 files of the
parameter log, and it took the first 64 the card's folder gave it, which is
the order the files were made in. The logger keeps up to `max_files` (100
unless set) of them. From the 65th file on, the file being written was not
in the list: the route answered "no rows, nothing more" with the cursor at
the end of the 64th file, for every pull, and the reader (the Home Assistant
integration, the web dashboard's charts) had no way to tell that from a car
that had recorded nothing. Once the logger began to delete its oldest files
the new ones took their places in the folder, so later files were served
again and the ones between were passed over.

The claim since: the route serves every file of the parameter log in the
order of their names, however many the card holds and wherever they sit in
the folder; a request lists the 64 files from its `since` on and says
`more` when the card holds newer ones. The track route (`/api/logger/gpx`)
walks the same list and is judged the same way. A second fault of the same
loop is judged too: a page whose row budget ran out exactly at a file's end
answered with that file's start and "nothing more".

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP through an
ssh tunnel, `--dut localhost:18081`; test.ps1 opens it), an SD card in the
slot, the unit's clock valid. No car, no simulator, no PCAN: the files are
uploaded to the card with the writer parked, the live rows are the unit's
own battery voltage (one every 10 s).

Legs:
  L0  the unit as found; the run's settings (the logger on, the parameter
      log as JSON lines, every value logged, a flush every 300 ms), one
      restart. The logger runs with a file open
  L1  the card: with the writer parked, FILES (80) files are uploaded in the
      order of their names, each newer than the logger's own and each with
      five known rows and one GPS fix. The writer goes on in the newest of
      them
  L2  the walk: the export from the start, page by page, until it says
      there is no more. Judged: every file of the card is served, in the
      order of the names; every seeded row comes exactly once; the walk
      ends in the file being written; the track route, document by
      document, carries every file's fix once
  L3  the next pull: from the cursor of L2, after the unit wrote new rows.
      Judged: the rows written since are served (this is what failed in
      the field: no rows, for ever)
  L4  the two ways to name a start: a moment in time inside a late file
      starts at that file; a cursor at a file that is not on the card
      starts at the next newer one; a page that takes exactly one file's
      rows names the next file and says there is more, and three such
      pages serve three files
  L5  the order on the card is not the order of the names: with the writer
      parked the ten oldest seeded files are removed and ten newer ones are
      uploaded (they take the freed places at the start of the folder).
      Judged: the pull from the cursor of L3 serves the ten new files' rows
      exactly once and ends in the file being written; a walk from the
      start serves every file in the order of the names
  L6  what the unit says about it: `/api/logger` `export{}` carries the
      last requests (what was asked, what was served, how many files the
      card held, where it ended), and the log has one line for the reader
      that started to catch up, not one per request; on a firmware without
      them the leg says so and fails
  L9  restore: the settings as found (one restart), this run's files
      removed (the folder too when the card had none), no unexpected
      reset, no E line of data_logger, the stack headroom of the writer,
      the heap floor

  python tools/testbench/system/log_export_bench.py [--dut localhost:18081]
                                                    [--files 80]
                                                    [--max-files 100]

`--max-files 500 --files 400` is the same run on a card as full as the
setting allows it (by hand, about 10 minutes: every file is uploaded and
removed one by one). The metrics `walk_seconds` and `slowest_page_seconds`
say what a request costs with that many files in the folder.

Two planned restarts, about 4 minutes. Prints `LOG EXPORT PASS`.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_here, "..", "lib"))
import pcbench  # noqa: E402

OWN_TAGS = ("data_logger",)
LOGGER = {"enabled": True, "format": "jsonl", "autopid_log": "all",
          "flush_ms": 300, "max_files": 100}
LISTED = 64                 # the files one request lists (DL_EXPORT_MAX_FILES)
ROWS = 5                    # seeded rows per file
LINES = ROWS + 2            # and its lines: the rows and one GPS fix (two rows)
STEP = 10                   # seconds between two seeded files' names
SWAPPED = 10                # L5: files removed at the old end, added at the new
SEED = "logexport.seed"
LIVE = "device.batt_voltage"
JOURNAL = "clock.jsonl"
DIR = "/sd/logs"


def fname(epoch):
    return f"dl_{epoch:010d}.jsonl"


def epoch_of(name):
    digits = name[3:13] if isinstance(name, str) else ""
    return int(digits) if digits.isdigit() else None


def seed_blob(index, epoch):
    """The rows of seeded file `index`: the value names the file and the row;
    then one GPS fix whose position names the file (the track route)."""
    rows = [{"ts": epoch * 1000 + k, "param": SEED, "value": index * 100 + k}
            for k in range(ROWS)]
    rows += [{"ts": epoch * 1000 + ROWS, "param": f"gps.gps_{axis}",
              "value": round(base + index / 1000, 6)}
             for axis, base in (("latitude", 10), ("longitude", 20))]
    return "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows).encode()


def listing(dut):
    """The names in /sd/logs, in the order the unit lists them (the folder's)."""
    code, r = dut.api(f"/api/fs/list?path={DIR}")
    if code != 200 or not isinstance(r, dict):
        return None
    return [e["name"] for e in r.get("entries", []) if not e.get("dir")]


def params_files(dut):
    return sorted(f for f in (listing(dut) or [])
                  if f.startswith("dl_") and f.endswith(".jsonl"))


def gate(dut, on):
    dut.api("/api/logger/gate", "POST", {"enabled": on})
    time.sleep(1.5)


def upload(hostport, name, blob):
    req = urllib.request.Request(
        f"http://{hostport}/api/fs/upload?path={DIR}/{name}", data=blob,
        method="POST", headers={"Content-Type": "application/octet-stream"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status
        except urllib.error.HTTPError as e:
            if e.code != 503 or attempt == 2:     # 503: another transfer runs
                return e.code
        except (urllib.error.URLError, OSError):
            if attempt == 2:
                return 0
        time.sleep(1.0)
    return 0


def wait_logger(dut, want_file=None, secs=40):
    st = {}
    end = time.time() + secs
    while time.time() < end:
        st = dut.get("/api/logger")
        if st.get("running") and st.get("storage_ok") and st.get("file") \
                and (want_file is None or st.get("file") == want_file):
            return st
        time.sleep(1.5)
    return st


def wait_written(dut, more, secs=45):
    """Until the writer has put `more` rows on the card beyond now's count."""
    base = dut.get("/api/logger").get("written", 0)
    end = time.time() + secs
    now = base
    while time.time() < end:
        now = dut.get("/api/logger").get("written", 0)
        if now - base >= more:
            time.sleep(1.0)              # one flush period and a bit
            return now - base
        time.sleep(1.5)
    return now - base


def page(hostport, since, limit=2000):
    """One answer of the export: (files named, rows as (file, row), cursor,
    more). Bench when the unit does not answer 200."""
    url = f"http://{hostport}/api/logger/export?stream=params&limit={limit}"
    if since:
        url += f"&since={since}"
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            text = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise pcbench.Bench(f"export since={since}: HTTP {e.code} "
                            f"{e.read()[:120]!r}") from e
    except (urllib.error.URLError, OSError) as e:
        raise pcbench.Bench(f"export since={since}: {e}") from e
    files, rows, cursor, more, cur = [], [], None, False, None
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if "_file" in obj:
            cur = obj["_file"]
            files.append(cur)
        elif "_cursor" in obj:
            cursor, more = obj["_cursor"], bool(obj.get("more"))
        else:
            rows.append((cur, obj))
    return files, rows, cursor, more


def walk(hostport, since=None, pages_max=400):
    """Page after page from `since` until the unit says there is no more."""
    files, rows, pages, slowest = [], [], 0, 0.0
    cursor, more = since, True
    while more and pages < pages_max:
        t0 = time.time()
        got_files, got_rows, nxt, more = page(hostport, cursor)
        slowest = max(slowest, time.time() - t0)
        pages += 1
        for f in got_files:
            if not files or files[-1] != f:
                files.append(f)
        rows += got_rows
        if nxt is None or (more and nxt == cursor):
            break                        # no cursor line, or one that stands still
        cursor = nxt
    return {"files": files, "rows": rows, "cursor": cursor, "more": more,
            "pages": pages, "slowest": slowest}


def track(hostport, since=None, docs_max=20):
    """The track route from `since`, document after document, until it says
    there is no more: the files the points name (by their latitude)."""
    fixes, docs = [], 0
    cursor, more = since, True
    while more and docs < docs_max:
        url = f"http://{hostport}/api/logger/gpx"
        if cursor:
            url += f"?since={cursor}"
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                text = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise pcbench.Bench(f"gpx since={cursor}: HTTP {e.code} "
                                f"{e.read()[:120]!r}") from e
        except (urllib.error.URLError, OSError) as e:
            raise pcbench.Bench(f"gpx since={cursor}: {e}") from e
        docs += 1
        lats = [float(lat) for lat in re.findall(r'<trkpt lat="([-0-9.]+)"', text)]
        fixes += [round((lat - 10) * 1000) for lat in lats
                  if 10.0005 <= lat < 10.9995]     # the seeded ones, not a real fix
        tail = re.search(r'<!-- cursor="([0-9:]+)" more="(true|false)"', text)
        if tail is None:
            break
        more = tail.group(2) == "true"
        if more and tail.group(1) == cursor:
            break                        # a cursor that stands still
        cursor = tail.group(1)
    return {"fixes": fixes, "cursor": cursor, "more": more, "docs": docs}


def catch_up_lines(dut):
    """The log ring's lines about a reader that started to catch up."""
    return [ln for ln in dut.ring_lines() if "reads the recorded" in ln]


def seeded(rows):
    return [r["value"] for _, r in rows if r.get("param") == SEED]


def wanted(indices):
    return [i * 100 + k for i in indices for k in range(ROWS)]


def first_miss(have, want):
    """The first few names of `want` that `have` lacks, as text."""
    miss = [w for w in want if w not in set(have)]
    return f"{len(miss)} missing" + (f", first {miss[0]}, last {miss[-1]}" if miss else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--files", type=int, default=80,
                    help="seeded files (more than 64, fewer than max_files)")
    ap.add_argument("--max-files", type=int, default=LOGGER["max_files"],
                    help="the logger's max_files for the run (100; up to 500)")
    args = ap.parse_args()
    hp = args.dut
    n = args.files
    logger = dict(LOGGER, max_files=args.max_files)
    if not LISTED + SWAPPED < n < logger["max_files"] - SWAPPED:
        raise pcbench.Bench(f"--files must be {LISTED + SWAPPED + 1} to "
                            f"{logger['max_files'] - SWAPPED - 1}")

    run = pcbench.Run("LOG EXPORT")
    dut = pcbench.Dut(hp, own_tags=OWN_TAGS, tasks=("dl_writer",))

    # ---- L0: as found, the run's settings ---------------------------------------
    st0 = dut.get("/api/status")
    found = dut.settings("data_logger")
    files0 = listing(dut)
    had_dir = files0 is not None
    files0 = files0 or []
    dut.as_found()
    print(f"L0 as found: {st0.get('version')}, logger enabled {found.get('enabled')}, "
          f"format {found.get('format')}, autopid_log {found.get('autopid_log')}, "
          f"/sd/logs {'with ' + str(len(files0)) + ' file(s)' if had_dir else 'not there'}")
    if any(f.startswith("dl_") and f.endswith(".jsonl") for f in files0):
        raise pcbench.Bench("the card holds parameter log files as found: this run "
                            "counts the files it serves; move them off the card first")

    try:
        dut.restart({"data_logger": logger})
        lg = wait_logger(dut)
        own = lg.get("file") or ""
        run.check("L0 the logger runs with a file open", bool(own),
                  f"file {own!r}, storage_ok {lg.get('storage_ok')}")
        clock_ok = bool((lg.get("clock") or {}).get("valid"))
        run.check("L0 the unit's clock is valid (the logger goes on in a file)",
                  clock_ok, str(lg.get("clock")))
        base = epoch_of(own) or int(time.time())
        epochs = {i: base + STEP * i for i in range(1, n + SWAPPED + 1)}

        # ---- L1: the card ---------------------------------------------------------
        gate(dut, False)
        failed = [i for i in range(1, n + 1)
                  if upload(hp, fname(epochs[i]), seed_blob(i, epochs[i])) != 200]
        newest = fname(epochs[n])
        gate(dut, True)
        lg = wait_logger(dut, want_file=newest)
        on_card = params_files(dut)
        run.check(f"L1 {n} files uploaded beside the logger's own",
                  not failed and len(on_card) == n + 1,
                  f"{len(failed)} upload(s) failed, {len(on_card)} parameter files on the card")
        run.check("L1 the writer goes on in the newest file", lg.get("file") == newest,
                  f"writes {lg.get('file')!r}, newest {newest!r}")
        order = listing(dut) or []
        run.metric("newest_file_place_in_folder",
                   order.index(newest) + 1 if newest in order else -1)
        run.metric("files_on_card", len(on_card))
        grew = wait_written(dut, 1)
        run.check("L1 the unit writes rows of its own into it", grew >= 1,
                  f"{grew} row(s) in 45 s")

        # ---- L2: the walk -------------------------------------------------------------
        said0 = len(catch_up_lines(dut))     # the ring survives a restart: an older run's
        t0 = time.time()
        w = walk(hp)
        run.metric("walk_seconds", round(time.time() - t0, 1))
        run.metric("slowest_page_seconds", round(w["slowest"], 2))
        run.metric("walk_pages", w["pages"])
        run.metric("walk_files_served", len(w["files"]))
        run.check("L2 every file on the card is served, in the order of the names",
                  w["files"] == on_card,
                  f"{len(w['files'])} of {len(on_card)} served; "
                  + first_miss(w["files"], on_card))
        got = seeded(w["rows"])
        want = wanted(range(1, n + 1))
        run.check("L2 every seeded row comes exactly once, in order", got == want,
                  f"{len(got)} of {len(want)} rows; " + first_miss(got, want))
        run.check("L2 the walk ends in the file being written, with nothing more",
                  epoch_of(newest) == int(str(w["cursor"] or "0:").split(":")[0] or 0)
                  and not w["more"],
                  f"cursor {w['cursor']}, more {w['more']}, the unit writes {newest}")
        t = track(hp)
        run.metric("track_documents", t["docs"])
        run.check("L2 the track route carries every file's fix once, in order",
                  t["fixes"] == list(range(1, n + 1)) and not t["more"],
                  f"{len(t['fixes'])} of {n} fixes in {t['docs']} document(s); "
                  + first_miss(t["fixes"], list(range(1, n + 1)))
                  + f"; cursor {t['cursor']}, more {t['more']}")

        # ---- L3: the next pull ---------------------------------------------------------
        grew = wait_written(dut, 2)
        nxt = walk(hp, w["cursor"])
        live = [r for _, r in nxt["rows"] if r.get("param") == LIVE]
        run.metric("next_pull_rows", len(nxt["rows"]))
        run.check("L3 the next pull from the kept cursor gets the rows written since",
                  len(live) >= 1 and nxt["files"][-1:] == [newest],
                  f"the unit wrote {grew} row(s); the pull got {len(nxt['rows'])} "
                  f"({len(live)} of {LIVE}) from {nxt['files'][-1:]}, cursor "
                  f"{w['cursor']} -> {nxt['cursor']}")
        kept = nxt["cursor"] or w["cursor"]

        # ---- L4: the two ways to name a start --------------------------------------------
        late = n - 6                     # a file past the first 64
        files, _, _, _ = page(hp, str(epochs[late] + 1), limit=1)
        run.check("L4 a moment in time inside a late file starts at that file",
                  files[:1] == [fname(epochs[late])],
                  f"since={epochs[late] + 1} started at {files[:1]}, "
                  f"want {fname(epochs[late])}")
        files, rows, _, _ = page(hp, f"{epochs[late] + 1}:0", limit=1)
        run.check("L4 a cursor at a file that is not on the card starts at the next newer",
                  files[:1] == [fname(epochs[late + 1])]
                  and seeded(rows) == [(late + 1) * 100],
                  f"since={epochs[late] + 1}:0 started at {files[:1]} with "
                  f"{seeded(rows)}, want {fname(epochs[late + 1])}")
        early = 3                        # among the first 64 of the folder
        start = f"{epochs[early]}:0"
        _, rows, cur, more = page(hp, start, limit=LINES)
        run.check("L4 a page that takes exactly one file's rows names the next file "
                  "and says there is more",
                  seeded(rows) == wanted([early]) and cur == f"{epochs[early + 1]}:0"
                  and more,
                  f"since={start} limit={LINES}: {len(rows)} row(s), cursor {cur}, "
                  f"more {more}, want {epochs[early + 1]}:0 and more")
        got, cur = [], start
        for _ in range(3):
            _, rows, nxt, more = page(hp, cur, limit=LINES)
            got += seeded(rows)
            if not nxt:
                break
            cur = nxt
        want = wanted(range(early, early + 3))
        run.check("L4 three such pages serve three files, each row once", got == want,
                  f"{len(got)} rows, {len(set(got))} different, of {len(want)}; "
                  f"the third page ended at {cur}")

        # ---- L5: the folder's order is not the names' order ----------------------------
        gate(dut, False)
        gone = [i for i in range(1, SWAPPED + 1)
                if dut.api(f"/api/fs/file?path={DIR}/{fname(epochs[i])}",
                           "DELETE")[0] == 200]
        added = [i for i in range(n + 1, n + SWAPPED + 1)
                 if upload(hp, fname(epochs[i]), seed_blob(i, epochs[i])) == 200]
        newest = fname(epochs[n + SWAPPED])
        gate(dut, True)
        lg = wait_logger(dut, want_file=newest)
        on_card = params_files(dut)
        order = listing(dut) or []
        run.metric("newest_file_place_in_folder_after_swap",
                   order.index(newest) + 1 if newest in order else -1)
        run.check(f"L5 the {SWAPPED} oldest seeded files removed, {SWAPPED} newer uploaded",
                  len(gone) == SWAPPED and len(added) == SWAPPED
                  and lg.get("file") == newest and len(on_card) == n + 1,
                  f"{len(gone)} removed, {len(added)} uploaded, the unit writes "
                  f"{lg.get('file')!r}, {len(on_card)} parameter files")
        wait_written(dut, 1)
        nxt = walk(hp, kept)
        got = seeded(nxt["rows"])
        want = wanted(range(n + 1, n + SWAPPED + 1))
        run.check("L5 the pull from the kept cursor serves the new files' rows once",
                  got == want, f"{len(got)} of {len(want)} rows; " + first_miss(got, want))
        run.check("L5 it ends in the file being written",
                  epoch_of(newest) == int(str(nxt["cursor"] or "0:").split(":")[0] or 0)
                  and not nxt["more"], f"cursor {nxt['cursor']}, more {nxt['more']}")
        w = walk(hp)
        run.check("L5 a walk from the start serves every file in the order of the names",
                  w["files"] == on_card,
                  f"{len(w['files'])} of {len(on_card)} served; "
                  + first_miss(w["files"], on_card))
        got = seeded(w["rows"])
        want = wanted(range(SWAPPED + 1, n + SWAPPED + 1))
        run.check("L5 and every seeded row of them exactly once", got == want,
                  f"{len(got)} of {len(want)} rows; " + first_miss(got, want))
        t = track(hp)
        want = list(range(SWAPPED + 1, n + SWAPPED + 1))
        run.check("L5 the track route carries every file's fix once, in order",
                  t["fixes"] == want and not t["more"],
                  f"{len(t['fixes'])} of {len(want)} fixes in {t['docs']} document(s); "
                  + first_miss(t["fixes"], want))

        # ---- L6: what the unit says about it ----------------------------------------------
        w = walk(hp)
        ex = dut.get("/api/logger").get("export") or {}
        recent = ex.get("recent")
        last = recent[-1] if isinstance(recent, list) and recent else {}
        keys = ("age_s", "route", "since", "rows", "bytes", "files", "cursor", "more",
                "gone", "peer")
        run.check("L6 export{} keeps the last requests: what was asked, what was served",
                  isinstance(recent, list) and 2 <= len(recent) <= 8
                  and all(k in e for e in recent for k in keys),
                  f"{len(recent) if isinstance(recent, list) else 'no'} entries, "
                  f"the last: {last}")
        run.check("L6 the last request is this run's walk: it ended where the walk did",
                  last.get("route") == "export" and last.get("cursor") == w["cursor"]
                  and last.get("more") is False and last.get("gone") is False,
                  f"last {last.get('route')!r} {last.get('cursor')!r} more "
                  f"{last.get('more')!r}, the walk {w['cursor']!r}")
        run.check("L6 it counts the files the card held",
                  last.get("files") == len(on_card),
                  f"files {last.get('files')!r}, the card holds {len(on_card)}")
        routes = [e.get("route") for e in recent] if isinstance(recent, list) else []
        run.check("L6 a track request is among them, named as one", "gpx" in routes,
                  f"routes {routes}")
        said = catch_up_lines(dut)[said0:]
        run.check("L6 the log says once that a reader started to catch up, not per request",
                  len(said) == 1 and said[0].lstrip().startswith("I "),
                  f"{len(said)} line(s) for {ex.get('reads')} requests: {said[:2]}")
    finally:
        # ---- L9: restore ---------------------------------------------------------------
        try:
            gate(dut, True)
            dut.restart({"data_logger": found})
            back = dut.settings("data_logger")
            run.check("L9 the logger's settings are as found", back == found, str(back))
            mine = [f for f in (listing(dut) or []) if f not in files0
                    and (f.startswith("dl_") or f == JOURNAL)]
            bad = [f for f in mine
                   if dut.api(f"/api/fs/file?path={DIR}/{f}", "DELETE")[0] != 200]
            if not had_dir and not (listing(dut) or []):
                code, _ = dut.api(f"/api/fs/file?path={DIR}", "DELETE")
                print(f"L9 the card had no {DIR} as found: removed (HTTP {code})")
            left = listing(dut)
            run.check("L9 this run's files are off the card",
                      not bad and sorted(left or []) == sorted(files0)
                      and (left is not None) == had_dir,
                      f"{len(mine)} removed, {len(bad)} refused, now "
                      f"{'no folder' if left is None else left}")
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("L9 restore", False, str(e))

    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"LOG EXPORT FAIL: {e}")
        sys.exit(1)
