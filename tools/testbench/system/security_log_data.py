#!/usr/bin/env python3
"""The security log's third class, `data` (2026-12-05): leg m of
security_log_bench.py, which calls data_leg() while its password is on.

Who read the recorded data is filed in a class of its own (128 records, a
file of its own): a log file handed out through the file routes, the logged
values or a GPS track read through the logger's routes, and the logger
removing its oldest file to make room. A reader that comes after every
drive (the Home Assistant integration reads the export) fills this class
and no other. A log file that somebody replaced or removed and a format of
the SD card are changes: no reader pushes them out.

  m1  a file put into /sd/logs that replaces none files nothing; a download
      of it is one `data_read` of the class `data` with the file's name and
      the sender; a second download raises that record's count
  m2  an upload that replaces the file and the delete that removes it are
      one `data_deleted` of the class `change` with the name and the count 2
  m3  the same four requests on a file beside the folder file nothing, and
      a format of the card that is mounted is refused (409) and files
      nothing
  m4  the logger on (jsonl; one file at most when the card held no log file
      as found) and rows typed in at the console: the logged values read
      twice are one `data_read` `export` with the count 2, a read from the
      cursor at the tail (an app's idle poll: no row) files nothing, a GPS
      track is a `data_read` `track`
  m5  the format changed to csv: the logger starts a new file and removes
      the one before, filed as `data_expired` by the device itself with
      `oldest file, to make room` (left out when the card held log files as
      found: this bench removes no file but its own)
  m6  the logger's settings as found again and the files this run made
      removed (each one a `data_deleted` with its name): /sd/logs as found
  m7  ?class=data gives that class and no other (the reads and the
      logger's removal, not the files this bench removed), the counts name
      it, the console's `seclog -c data` prints it

Not reachable on this rig: a format that is accepted (the firmware formats
only a card it cannot read, and the bench has none). The listener is the
one the refused format stops short of (external_storage_http.c).

A run that is killed between m4 and m6 leaves the logger on: put
/api/settings/data_logger back by hand (the stage's snapshot has it).
"""
import time
import urllib.error
import urllib.parse
import urllib.request

import http_auth_bench as ha
import pcbench

DIR = "/sd/logs"
NAME = "seclog_bench.txt"
BESIDE = "/sd/" + NAME
ROWS = 20
ROOM = "oldest file, to make room"


def raw_post(dut, path, data, headers, timeout=60):
    """a body as it is: (status, the answer's text)"""
    h = {"Content-Type": "application/octet-stream"}
    h.update(headers or {})
    req = urllib.request.Request(dut.base + path, data=data, method="POST", headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError) as e:
        return 0, str(e)


def listing(c):
    """the names in /sd/logs, sorted"""
    st, _, text = c.dut.req("/api/fs/list?path=" + DIR, headers=c.auth)
    doc = ha.jbody(text) if st == 200 else {}
    return sorted(e["name"] for e in doc.get("entries", []) if not e.get("dir"))


def logger_cfg(c):
    cfg = c.dut.api("/api/settings/data_logger", pw=c.pw)
    cfg.pop("degraded", None)
    cfg.pop("pending_reboot", None)
    return cfg


def logger_set(c, cfg, why):
    """the logger's settings stored and applied: the unit is back when this returns"""
    c.dut.api("/api/settings/data_logger", "PUT", cfg, pw=c.pw)
    if c.dut.api("/api/settings/submit", "POST", pw=c.pw).get("reboot"):
        print("restart (%s)..." % why, flush=True)
        time.sleep(6)
        c.restarts[0] += 1
        c.back()


def queue(c, args, rows):
    """`logger test`: the rows were queued"""
    out = c.con.cmd(("logger test %d %s" % (rows, args)).strip(), 4.0)
    return any("queued %d/%d" % (rows, rows) in ln for ln in out)


def settle(c, rows, secs=25):
    """the writer has written @p rows since the start and holds none back"""
    end = time.time() + secs
    s = {}
    while time.time() < end:
        st, _, text = c.dut.req("/api/logger", headers=c.auth)
        s = ha.jbody(text) if st == 200 else {}
        if s.get("written", 0) >= rows and s.get("queued", 1) == 0:
            break
        time.sleep(1)
    time.sleep(c.flush_s + 1.5)           # what is written is on the card after one flush period
    return s


def export(c, query):
    """(status, the rows the answer carried, the cursor behind them)"""
    st, _, text = c.dut.req("/api/logger/export?stream=params&" + query, headers=c.auth, timeout=60)
    rows, cursor = 0, ""
    for ln in text.splitlines():
        if ln.startswith('{"_cursor"'):
            cursor = ha.jbody(ln).get("_cursor", "")
        elif ln.strip() and not ln.startswith('{"_file"'):
            rows += 1
    return st, rows, cursor


def file_legs(c):
    run, dut, auth = c.run, c.dut, c.auth
    path = DIR + "/" + NAME
    _, d0, _ = c.log()
    up = raw_post(dut, "/api/fs/upload?path=" + path, b"seclog bench\n", auth)[0]
    _, d1, _ = c.log()
    reads = [dut.req("/api/fs/download?path=" + path, headers=auth)[0] for _ in range(2)]
    time.sleep(0.5)
    _, d2, _ = c.log()
    got, missing = c.expect(d2, [c.want("data_read", NAME, 2)])
    run.check("m1_a_new_file_in_the_log_folder_files_nothing_and_two_downloads_are_one_data_read_with_its_name",
              up == 200 and d1.get("next_seq") == d0.get("next_seq") and reads == [200, 200] and not missing
              and d2.get("next_seq") == d0.get("next_seq") + 1 and got[0]["class"] == "data",
              (up, reads, missing, d0.get("next_seq"), d1.get("next_seq"), d2.get("next_seq"), c.shown(d2, 3)))

    rep = raw_post(dut, "/api/fs/upload?path=" + path, b"seclog bench, again\n", auth)[0]
    rm = dut.req("/api/fs/file?path=" + path, "DELETE", headers=auth)[0]
    time.sleep(0.5)
    _, d3, _ = c.log()
    got, missing = c.expect(d3, [c.want("data_deleted", NAME, 2)])
    run.check("m2_a_file_replaced_and_then_removed_is_one_data_deleted_a_change_with_its_name_and_the_count_2",
              rep == 200 and rm == 200 and not missing and got[0]["class"] == "change" and NAME not in listing(c),
              (rep, rm, missing, c.shown(d3, 3)))

    acts = [raw_post(dut, "/api/fs/upload?path=" + BESIDE, b"x\n", auth)[0],
            dut.req("/api/fs/download?path=" + BESIDE, headers=auth)[0],
            raw_post(dut, "/api/fs/upload?path=" + BESIDE, b"y\n", auth)[0],
            dut.req("/api/fs/file?path=" + BESIDE, "DELETE", headers=auth)[0]]
    if acts == [200, 200, 200, 200]:      # written and read a moment ago: the card is mounted
        acts.append(dut.req("/api/sdcard/format", "POST", {"confirm": "format sdcard"}, auth)[0])
    time.sleep(0.5)
    _, d4, _ = c.log()
    run.check("m3_a_file_beside_the_log_folder_and_a_refused_format_of_the_mounted_card_file_nothing",
              acts == [200, 200, 200, 200, 409] and d4.get("next_seq") == d3.get("next_seq"),
              (acts, d3.get("next_seq"), d4.get("next_seq"), c.shown(d4, 2)))


def logger_legs(c, cfg0, files0):
    run, dut, auth = c.run, c.dut, c.auth
    room = not any(n.startswith("dl_") for n in files0)
    on = dict(cfg0)
    on.update({"enabled": True, "format": "jsonl"})
    if room:
        on["max_files"] = 1
    c.flush_s = on.get("flush_ms", 5000) / 1000.0
    try:
        logger_set(c, on, "the logger on, jsonl")
        _, doc, _ = c.log()
        t_rows = doc.get("now", 0) - 60                 # the unit's own clock: a minute back
        queued = [queue(c, "gps gps_latitude @%d 1000" % t_rows, ROWS),
                  queue(c, "gps gps_longitude @%d 1000" % t_rows, ROWS)]
        stats = settle(c, 2 * ROWS)
        reads = [export(c, "limit=500") for _ in range(2)]
        empty = export(c, "limit=500&since=" + urllib.parse.quote(reads[-1][2], safe=""))
        st_gpx, _, gpx = dut.req("/api/logger/gpx?since=%d&limit=100" % (t_rows - 5), headers=auth, timeout=60)
        time.sleep(0.5)
        _, d5, _ = c.log()
        _, missing = c.expect(d5, [c.want("settings", "data_logger"), c.want("data_read", "export", 2),
                                   c.want("data_read", "track")])
        run.check("m4_the_logged_values_read_twice_are_one_data_read_export_and_a_track_is_a_data_read_track",
                  all(queued) and all(st == 200 and n >= 2 * ROWS and cur for st, n, cur in reads)
                  and empty[:2] == (200, 0)
                  and st_gpx == 200 and gpx.count("<trkpt") >= ROWS - 1 and not missing,
                  (queued, stats.get("written"), reads, empty, st_gpx, gpx.count("<trkpt"), missing, c.shown(d5, 4)))
        if not room:
            c.left_out.append("the logger making room (the card holds log files)")
            return
        csv = dict(on)
        csv["format"] = "csv"
        logger_set(c, csv, "the logger's format csv")
        more = queue(c, "", 5)
        settle(c, 5)
        _, d6, _ = c.log()
        _, missing = c.expect(d6, [c.want("settings", "data_logger"), c.want("data_expired", ROOM, 1, via="device")])
        logs = [n for n in listing(c) if n.startswith("dl_")]
        run.check("m5_the_logger_making_room_for_a_new_file_is_a_data_expired_by_the_device_itself",
                  more and not missing and len(logs) == 1 and logs[0].endswith(".csv"),
                  (more, missing, logs, c.shown(d6, 3)))
    finally:
        try:
            logger_set(c, cfg0, "the logger as found")
            parked = bool(cfg0.get("enabled"))          # a logger that runs holds its files open
            if parked:
                dut.req("/api/logger/gate", "POST", {"enabled": False}, auth)
                time.sleep(1.5)
            mine = [n for n in listing(c) if n not in files0]
            gone = [dut.req("/api/fs/file?path=%s/%s" % (DIR, n), "DELETE", headers=auth)[0] for n in mine]
            if parked:
                dut.req("/api/logger/gate", "POST", {"enabled": True}, auth)
            time.sleep(0.5)
            _, d7, _ = c.log()
            _, missing = c.expect(d7, [c.want("settings", "data_logger")] + [c.want("data_deleted", n) for n in mine])
            run.check("m6_the_loggers_settings_and_the_log_folder_are_as_found_and_each_file_removed_is_filed",
                      logger_cfg(c) == cfg0 and listing(c) == files0 and all(s == 200 for s in gone)
                      and not missing, (mine, gone, missing, listing(c), c.shown(d7, 4)))
        except Exception as e:  # noqa: BLE001
            run.check("m6_the_loggers_settings_and_the_log_folder_are_as_found_and_each_file_removed_is_filed",
                      False, "%s: %s (put /api/settings/data_logger back by hand: %s)"
                      % (type(e).__name__, e, {k: cfg0.get(k) for k in ("enabled", "format", "max_files")}))


def data_leg(c):
    """Leg m. @p c carries the bench's own helpers (run, dut, con, auth, pw,
    log, events, want, expect, back, shown, line), the list `left_out` and
    the counter `restarts` this leg adds its restarts to."""
    card = ha.jbody(c.dut.req("/api/sdcard", headers=c.auth)[2])
    if not card.get("mounted"):
        c.left_out.append("the recorded data (no card that can be read)")
        return
    files0 = listing(c)
    cfg0 = logger_cfg(c)
    file_legs(c)
    if c.con is None:
        c.left_out.append("the logger's records")
    else:
        logger_legs(c, cfg0, files0)

    _, full, _ = c.log()
    _, only, _ = c.log("?class=data")
    _, one, _ = c.log("?class=data&limit=1")
    data = [e["seq"] for e in c.events(full) if e["class"] == "data"]
    printed = []
    if c.con is not None:
        out = c.con.cmd("seclog -c data -n 2", 2.5)
        printed = [m.group(3) for m in (c.line.match(ln.strip()) for ln in out) if m]
    c.run.check("m7_class_data_gives_that_class_only_the_counts_name_it_and_the_console_prints_it",
                len(data) >= 2 and [e["seq"] for e in c.events(only)] == data
                and [e["seq"] for e in one.get("events", [])] == data[-1:]
                and full.get("counts", {}).get("data") == len(data) and only.get("counts") == full.get("counts")
                and (c.con is None or printed == ["data", "data"]),
                (len(data), len(only.get("events", [])), full.get("counts"), printed))
