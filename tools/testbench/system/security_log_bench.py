#!/usr/bin/env python3
"""The security log -> SECURITY LOG PASS.

Item F1 of the EU cybersecurity list (2026-12-04). The firmware keeps a
small log of its own about who got in, who was turned away and what was
changed (components/security_log): three classes of 128 records each,
`access`, `change` and (2026-12-05) `data`, who read the recorded data, in
three files under /data/seclog that no route reads, lists or
deletes, served by GET /api/security/log and the console command `seclog`.
A change is written at once, a new access record within 5 s, a repeat of the
last record raises its count; a planned restart writes what is still in RAM.

Rig (TESTING.md): the DUT on the bench AP reached over HTTP through an ssh
tunnel (--dut localhost:18081, test.ps1 opens it: the unit sees the Pi's
address as the sender of every request), its serial console (--console
COMn: the command, the start line, crash and E lines), the unit's supply
for one power cut (--psu auto: ECU sim v2's OBD pin 16), the build that runs
on the unit as a file (--image: one leg uploads it again).
No PCAN, no car.

The bench switches the admin password on with one of its own (the one
http_auth_bench.py uses, so its --restore-only works here too) and removes
it at the end. The records it made stay in the unit's log: nothing erases
them, which is the point.

Legs:
  a   as found: the route's shape (capacity, the clock, the counters, the
      start's number, the records newest first), no-store
  b   a settings change is filed with the document's name and the sender's
      address and is there after the restart that followed; a PUT that
      changes nothing files nothing
  c   with the password on, one record each, in order, with its class, its
      way, the address, the detail and the count: the password set, two
      wrong passwords (one record, count 2), a login, a logout, an app token
      made, the token reads the log, the token revoked, the revoked token
      shown three times (count 3), a change asked by another site's page,
      a backup download, the older settings export, a file that is no
      firmware; no secret is in the log
  d   the views: 401 without the password, ?limit=, ?class=, 400 for a class
      that is none
  e   nothing erases it: no DELETE and no POST on the route, the file routes
      answer 404 for the folder and leave it out of a listing, clearing the
      log ring leaves it alone
  f   the console: `seclog -n 3`, `seclog -c change -n 2`, `seclog --flush`
  m   the recorded data (security_log_data.py): a log file downloaded,
      the logged values and a GPS track read and the logger making room
      are records of the class `data`, a log file replaced or removed is a
      change; a file beside the log folder and a refused format of the
      card file nothing
  g   a planned restart half a second after an access event: the record is
      there (the pre-restart write), the numbers go on, the start's number
      is one more, the start line counts what the route counts (and the
      route holds the start's own record more, when developer mode is on)
  h   a power cut: an access record older than five seconds and a change
      one second old are there, no record is damaged, and the start's
      number went on although the restart tracker's own count starts over
      (a fresh access record of the last half second may be gone: a metric)
  u   the running build uploaded again: `firmware_installed` with the
      version and the sender, there after the restart
  k   140 refusals of 140 different sites: the access class holds its 128
      newest, the change class and the data class lost nothing, nothing was
      dropped
  close: the password removed and the gate off again (both filed), the
      settings as found, only the planned restarts, no record in the log
      that no leg asked for (the first run had a `firmware_rollback` that
      never happened), no crash line and no E line on the console, the
      writer task's stack headroom, the internal heap's floor

Developer mode (2026-12-08). A unit that runs with developer mode on files
one record at every start, `developer_mode` via `device` with the detail
`on at this start`, behind its start line (a bench unit runs so since every
build names the release key). The bench reads the setting as found and
leaves it alone. With it on, the start line checks (b2, g3, h4) and g2 want
exactly that one record more than the start line counted, and the close
wants every start of the run in the log once (z10). With it off a start
files nothing, as before, and such a record is one nobody asked for (z9).

  python tools/testbench/system/security_log_bench.py --dut localhost:18081
      --console COM7 --image build\\wican-fw_obd_pro.bin [--psu auto]
      [--peer 10.42.1.1] [--logdir DIR] [--no-powercut] [--restore-only]

Prints `SECURITY LOG PASS` (`SECURITY LOG PARTIAL PASS` when a leg had to be
left out: no console, no image, --no-powercut, no card, a card that holds
log files).
"""
import argparse
import json
import os
import re
import sys
import time
import types
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, os.path.join(HERE, "..", "wifi"))
import http_auth_bench as ha  # noqa: E402
import pcbench  # noqa: E402
from bench_console import CRASH, ELINE, Console  # noqa: E402
from security_log_data import data_leg, raw_post  # noqa: E402

PW = ha.BENCH_PW
ROUTE = "/api/security/log"
KEYS = ("seq", "class", "event", "via", "who", "detail", "time", "iso", "boot", "uptime_s", "count", "span_s")
TOP = ("capacity", "clock_set", "now", "uptime_s", "boot", "next_seq", "dropped", "write_fails", "bad_records",
       "loaded", "you", "counts", "events")
ACCESS = ("login", "login_failed", "logout", "token_refused", "cross_site_refused", "ble_paired", "ble_pair_failed")
DATA = ("data_read", "data_expired")
ADDR = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
TOKEN = "seclog bench"
TOKEN_CUT = "seclog cut"
FLOOD = 140
STARTED = re.compile(r"security_log: started: (\d+) access, (\d+) change and (\d+) data record\(s\), "
                     r"start (\d+), next number (\d+)")
LINE = re.compile(r"^\[(\d+)\] (\S+(?: \d+ \+\d+ s)?) (access|change|data) (\S+) via (\S+)")


def cls_of(event):
    return "access" if event in ACCESS else "data" if event in DATA else "change"


def told(doc):
    """what the start line has to say about the log of @p doc"""
    return (doc["counts"]["access"], doc["counts"]["change"], doc["counts"].get("data"), doc["boot"],
            doc["next_seq"])


def brief(e):
    return "%s:%s/%s/%s/%s/x%s" % (e.get("seq"), e.get("event"), e.get("via"), e.get("who"), e.get("detail"),
                                   e.get("count"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--console", default="")
    ap.add_argument("--image", default="")
    ap.add_argument("--psu", default="auto")
    ap.add_argument("--peer", default="")
    ap.add_argument("--logdir", default="")
    ap.add_argument("--no-powercut", action="store_true")
    ap.add_argument("--restore-only", action="store_true")
    a = ap.parse_args()
    dut = ha.Dut(a.dut)
    run = pcbench.Run("SECURITY LOG")
    t0 = time.time()
    auth = {"Authorization": ha.basic(PW)}

    try:
        st = dut.req("/api/status")[0]
    except (urllib.error.URLError, OSError) as e:
        print("SECURITY LOG FAIL: the unit does not answer on %s (%s)" % (a.dut, e))
        sys.exit(1)
    locked = st == 401
    if a.restore_only or locked:
        left = (not locked) and (dut.state().get("password_set") or dut.settings().get("auth_enabled"))
        if not locked and not left:
            print("SECURITY LOG: the unit asks for no password and stores none, nothing to restore")
            return
        try:
            _, status = ha.restore(dut, {"auth_enabled": False})
            ok = bool(status) and not dut.state().get("password_set")
        except Exception as e:  # noqa: BLE001
            print("restore: %s: %s" % (type(e).__name__, e))
            ok = False
        print("SECURITY LOG RESTORE " + ("DONE" if ok else "FAILED"))
        sys.exit(0 if ok and a.restore_only else 1)

    status0 = dut.api("/api/status")
    found = dut.settings()
    state = dut.state()
    print("dut: %s boot_count=%s; as found: auth_enabled=%s, password_set=%s"
          % (status0.get("version"), status0.get("boot_count"), found.get("auth_enabled"), state.get("password_set")),
          flush=True)
    if found.get("auth_enabled") or state.get("password_set"):
        print("SECURITY LOG FAIL: the gate is on or a password is stored, and it is not this bench's "
              "(a bench that died: --restore-only)")
        sys.exit(1)

    con = None
    if a.console:
        logpath = os.path.join(a.logdir, "seclog_console.log") if a.logdir else ""
        con = Console(a.console, logpath, "seclog bench")
    image = None
    if a.image:
        with open(a.image, "rb") as f:
            image = f.read()
    left_out = [w for w, miss in (("the console", con is None), ("the upload", image is None),
                                  ("the power cut", a.no_powercut)) if miss]

    base = {"boot_count": status0.get("boot_count"), "unexpected": status0.get("unexpected_resets")}
    planned = 0                 # restarts asked for since `base` was read
    restarts = 0                # over the whole run
    stack_min = [None]
    heap_min = [None]
    extras = []                 # records nobody here asked for
    done = [0]                  # the highest number matched so far
    peer = [a.peer]
    secrets = [PW, "not-the-password"]

    # ---- helpers -------------------------------------------------------------------

    def log(query="", headers=None, pw=True):
        """(status, the document or {}, the answer's headers)"""
        h = dict(auth) if pw and headers is None else dict(headers or {})
        st, hdr, text = dut.req(ROUTE + query, headers=h)
        return st, ha.jbody(text), hdr

    def events(doc):
        """the records, oldest first"""
        return sorted(doc.get("events", []), key=lambda e: e.get("seq", 0))

    def want(event, detail="", count=1, via="http", who=None):
        return {"event": event, "class": cls_of(event), "via": via, "detail": detail, "count": count,
                "who": (peer[0] if via == "http" else "") if who is None else who}

    def expect(doc, wants):
        """each of `wants`, in order, among the records not matched yet:
        (the records found, what is missing)"""
        got, missing = [], []
        evs = events(doc)
        for w in wants:
            hit = next((e for e in evs if e["seq"] > done[0] and all(e.get(k) == v for k, v in w.items())), None)
            if hit is None:
                missing.append("%s/%s/x%s" % (w["event"], w["detail"], w["count"]))
                continue
            extras.extend(brief(e) for e in evs if done[0] < e["seq"] < hit["seq"])
            done[0] = hit["seq"]
            got.append(hit)
        return got, missing

    def shown(doc, n=14):
        return [brief(e) for e in events(doc)[-n:]]

    def sample(pw=True):
        """the writer task's stack headroom and the internal heap's floor, as they are now"""
        try:
            t = dut.api("/api/status/tasks", pw=PW if pw else None)
            for x in t.get("tasks", []) if isinstance(t, dict) else []:
                if x.get("name") == "security_log" and isinstance(x.get("stack_hw"), int):
                    stack_min[0] = x["stack_hw"] if stack_min[0] is None else min(stack_min[0], x["stack_hw"])
            s = dut.api("/api/status", pw=PW if pw else None)
            low = s.get("memory", {}).get("internal", {}).get("min_free")
            if isinstance(low, int):
                heap_min[0] = low if heap_min[0] is None else min(heap_min[0], low)
        except Exception:  # noqa: BLE001
            pass

    def back(pw=True, secs=150):
        """the unit answers again after a restart: its status, or Bench"""
        time.sleep(4)
        s = dut.wait_up(pw=PW if pw else None, secs=secs)
        if s is None:
            raise pcbench.Bench("the unit did not come back")
        time.sleep(3)
        return s

    def start_line(mark):
        """what the firmware said about the log at this start: (access, change, data, start, next) or None"""
        if con is None:
            return None
        ln = con.wait(STARTED.pattern, 20, mark)
        m = STARTED.search(ln or "")
        return tuple(int(x) for x in m.groups()) if m else None

    def same_list(before, after):
        """the records of `before` (from this run on) are in `after`, unchanged but for the
        count of a start record, which a later start with developer mode on raises in place"""
        b = {e["seq"]: e for e in events(before) if e["seq"] >= seq0}
        aft = {e["seq"]: e for e in events(after)}
        return [brief(e) for s, e in b.items()
                if aft.get(s) != e and not (dev_on and is_start(e) and is_start(aft.get(s) or {}))]

    def is_start(e):
        """the record of a start with developer mode on (main_seclog.c): the only record a
        start files by itself, behind its start line"""
        return (e.get("event"), e.get("via"), e.get("who"), e.get("detail")) == START_OWN

    def start_filed(before, doc, more):
        """the start between `before` and `doc` is in the log as it has to be. `more` are the
        records filed since `before` beyond the ones the leg asked for: none with developer
        mode off; with it on the start record, or none when the newest change record was
        the start record already and its count went up by one"""
        if not dev_on:
            return not more
        if len(more) == 1 and is_start(more[0]):
            return True
        b = [e for e in events(before) if e["class"] == "change"]
        d = [e for e in events(doc) if e["class"] == "change"]
        return (not more and bool(b) and bool(d) and is_start(b[-1]) and d[-1]["seq"] == b[-1]["seq"]
                and d[-1]["count"] == b[-1]["count"] + 1)

    def own_of(line, doc):
        """the records the route holds beyond the start line's next number: the start's own"""
        return [e for e in events(doc) if e["seq"] >= line[4]]

    def agrees(line, doc):
        """the start line against the route: the same start, and the route holds the start's
        own records more. With developer mode off that is none; with it on it is the one
        start record, or none when that record was the newest change already (its count is
        raised in place then)"""
        own = own_of(line, doc)
        chg = [e for e in events(doc) if e["class"] == "change"]
        folded = dev_on and not own and bool(chg) and is_start(chg[-1])
        if not ((dev_on and len(own) == 1 and is_start(own[0])) or folded or (not dev_on and not own)):
            return False
        more = {c: sum(1 for e in own if e["class"] == c) for c in ("access", "change", "data")}
        return told(doc) == (min(doc["capacity"], line[0] + more["access"]),
                             min(doc["capacity"], line[1] + more["change"]),
                             min(doc["capacity"], line[2] + more["data"]), line[3], line[4] + len(own))

    # a unit that checks signatures and runs with developer mode on (a bench unit does since
    # 2026-12-08) files one record at every start; with it off a start files nothing
    START_OWN = ("developer_mode", "device", "", "on at this start")
    dev_on = dut.api("/api/settings/fw_update").get("developer_mode") is True
    print("developer mode as found: %s (%s)" % ("on" if dev_on else "off", "every start is a record of the "
          "change class" if dev_on else "a start by itself files nothing"), flush=True)

    seq0 = 0
    try:
        # ---- a: as found ------------------------------------------------------------
        print("== a: as found", flush=True)
        st, doc, hdr = log(pw=False)
        evs = events(doc)
        seqs = [e.get("seq") for e in doc.get("events", [])]
        counts = doc.get("counts", {})
        shape = (st == 200 and all(k in doc for k in TOP) and doc.get("capacity") == 128 and doc.get("loaded") is True
                 and all(all(k in e for k in KEYS) for e in evs)
                 and seqs == sorted(seqs, reverse=True) and len(set(seqs)) == len(seqs)
                 and counts.get("access") == sum(1 for e in evs if e["class"] == "access")
                 and counts.get("change") == sum(1 for e in evs if e["class"] == "change")
                 and counts.get("data") == sum(1 for e in evs if e["class"] == "data")
                 and all(e["class"] == cls_of(e["event"]) or e["event"] == "unknown" for e in evs)
                 and doc.get("next_seq", 0) > max(seqs or [0]) and doc.get("boot", 0) >= 1)
        if not run.check("a1_the_route_gives_the_log_newest_first_with_its_counters", shape,
                         {k: doc.get(k) for k in TOP if k != "events"} if st == 200 else "HTTP %s" % st):
            raise pcbench.Bench("no security log on this firmware")
        run.check("a2_nothing_damaged_as_found_and_the_answer_is_not_stored",
                  doc.get("write_fails") == 0 and doc.get("bad_records") == 0
                  and hdr.get("Cache-Control") == "no-store",
                  (doc.get("write_fails"), doc.get("bad_records"), hdr.get("Cache-Control")))
        seq0 = doc["next_seq"]
        done[0] = seq0 - 1
        boot_a = doc["boot"]
        dropped0 = doc.get("dropped", 0)
        print("as found: %s access, %s change, %s data, start %s, next number %s, clock %s"
              % (counts.get("access"), counts.get("change"), counts.get("data"), boot_a, seq0,
                 doc.get("clock_set")), flush=True)
        sample(pw=False)

        # ---- b: a settings change, and the restart behind it ---------------------------
        print("== b: a settings change", flush=True)
        on = dict(found)
        on["auth_enabled"] = True
        mark = con.mark() if con else 0
        if dut.submit(on, None, "the gate on"):
            planned += 1
            restarts += 1
            back(pw=False)
        line = start_line(mark)
        st, doc, _ = log(pw=False)
        mine = [e for e in events(doc) if e["seq"] >= seq0]
        first = mine[0] if mine else {}
        if not peer[0]:
            peer[0] = first.get("who", "")
        got, missing = expect(doc, [want("settings", "http_server_manager")])
        run.check("b1_a_settings_change_is_filed_with_the_document_and_the_sender_and_kept_over_the_restart",
                  not missing and ADDR.match(peer[0] or "") is not None and got[0]["boot"] == boot_a
                  and doc.get("boot") == boot_a + 1, (missing, shown(doc, 3), peer[0], boot_a, doc.get("boot")))
        if line is not None:
            run.check("b2_the_start_line_counts_what_the_route_counts", agrees(line, doc),
                      (line, doc["counts"], doc["boot"], doc["next_seq"], [brief(e) for e in own_of(line, doc)]))
        # the page tells its own changes from the others' by this (the chip "changes since your last visit")
        run.check("b4_the_answer_names_who_asks_as_his_own_record_names_him",
                  bool(peer[0]) and doc.get("you") == peer[0], (doc.get("you"), peer[0]))
        n0 = doc["next_seq"]
        st2, _, text = dut.req("/api/settings/http_server_manager", "PUT", on)
        st, doc, _ = log(pw=False)
        run.check("b3_a_put_that_changes_nothing_files_nothing",
                  st2 == 200 and ha.jbody(text).get("changed") is False and doc.get("next_seq") == n0,
                  (st2, text[:40], n0, doc.get("next_seq")))

        # ---- c: one record each ------------------------------------------------------------
        print("== c: the events", flush=True)
        now_lo = doc.get("now", 0)
        st, body = ha.password_set(dut, PW)
        if st != 200:
            raise pcbench.Bench("the password was not set: HTTP %s %s" % (st, body))
        wrong = [ha.status_with(dut, {"Authorization": ha.basic("not-the-password")}) for _ in range(2)]
        ha.status_with(dut, ha.bearer(PW))                    # the count of this address starts anew
        st_in, ses, _, _ = ha.login(dut, PW)
        st_out = dut.req("/api/auth/logout", "POST", {}, ha.cookie(ses or ""))[0]
        st_tok, tok, _ = ha.token_new(dut, TOKEN, PW)
        secrets.extend(x for x in (ses, tok) if x)
        st_read = log(headers=ha.bearer(tok or ""))[0]
        st_del = ha.token_del(dut, TOKEN, PW)
        gone = [ha.status_with(dut, ha.bearer(tok or "")) for _ in range(3)]
        h = dict(auth)
        h["Origin"] = ha.EVIL
        st_site = dut.req("/api/auth/logout", "POST", {}, h)[0]
        st_bak = dut.req("/api/backup", headers=auth)[0]
        st_exp = dut.req("/api/settings/backup", headers=auth)[0]
        st_fw, fw_text = raw_post(dut, "/api/ota/upload", b"\x00" * 8192, auth)
        acts = (wrong, st_in, st_out, st_tok, st_read, st_del, gone, st_site, st_bak, st_exp, st_fw)
        run.check("c0_every_request_was_answered_as_expected",
                  acts == ([401, 401], 200, 200, 200, 200, 200, [401, 401, 401], 403, 200, 200, 400)
                  or acts[:-1] == ([401, 401], 200, 200, 200, 200, 200, [401, 401, 401], 403, 200, 200)
                  and st_fw in (400, 403), (acts, fw_text[:80]))
        time.sleep(1.5)
        st, doc, _ = log()
        text_c = json.dumps(doc)
        wants = [want("password", "set"), want("login_failed", "", 2), want("login"), want("logout"),
                 want("token_created", TOKEN), want("token_revoked", TOKEN), want("token_refused", "", 3),
                 want("cross_site_refused", ha.EVIL), want("backup_export", "plain"),
                 want("backup_export", "settings")]
        got, missing = expect(doc, wants)
        run.check("c1_one_record_each_in_order_with_class_way_sender_detail_and_count", not missing,
                  (missing, shown(doc)))
        refused = next((e for e in events(doc) if e["seq"] > done[0] and e["event"] == "firmware_refused"), None)
        run.check("c2_a_file_that_is_no_firmware_is_filed_as_refused_with_the_sender_and_the_reason",
                  refused is not None and refused["via"] == "http" and refused["who"] == peer[0]
                  and refused["detail"] != "", refused and brief(refused))
        if refused:
            done[0] = refused["seq"]
        now_hi = doc.get("now", 0)
        stamps = [(e["time"], e["iso"]) for e in got]
        run.check("c3_every_record_has_the_time_of_the_event_and_the_start_it_happened_in",
                  bool(got) and doc.get("clock_set") is True
                  and all(now_lo - 2 <= t <= now_hi + 2 for t, _ in stamps)
                  and all(iso == time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) for t, iso in stamps)
                  and all(e["boot"] == doc["boot"] and e["uptime_s"] <= doc["uptime_s"] for e in got)
                  and [e["seq"] for e in got] == sorted(e["seq"] for e in got),
                  (now_lo, now_hi, stamps[:2], doc.get("boot")))
        folded = next((e for e in got if e["event"] == "login_failed"), {})
        run.check("c4_a_repeat_is_one_record_with_a_count_and_the_span", folded.get("count") == 2
                  and 0 <= folded.get("span_s", -1) <= 10, brief(folded) if folded else "")
        leaked = [s[:6] + "..." for s in secrets if s and s in text_c]
        run.check("c5_no_password_no_session_and_no_token_is_in_the_log", not leaked, leaked)
        sample()

        # ---- d: the views ------------------------------------------------------------------
        print("== d: the views", flush=True)
        full = events(doc)
        st_no = log(pw=False)[0]
        _, d3, _ = log("?limit=3")
        _, da, _ = log("?class=access")
        _, dc, _ = log("?class=change")
        _, d1, _ = log("?limit=1&class=change")
        st_bad, dbad, _ = log("?class=nope")
        run.check("d1_the_log_needs_the_password", st_no == 401, st_no)
        run.check("d2_limit_gives_the_newest_and_class_gives_one_class",
                  [e["seq"] for e in d3.get("events", [])] == [e["seq"] for e in full[::-1][:3]]
                  and [e["seq"] for e in events(da)] == [e["seq"] for e in full if e["class"] == "access"]
                  and [e["seq"] for e in events(dc)] == [e["seq"] for e in full if e["class"] == "change"]
                  and [e["seq"] for e in d1.get("events", [])] == [e["seq"] for e in full[::-1]
                                                                 if e["class"] == "change"][:1],
                  (len(d3.get("events", [])), len(da.get("events", [])), len(dc.get("events", []))))
        run.check("d3_a_class_that_is_none_is_refused",
                  st_bad == 400 and "access, change or data" in dbad.get("error", ""), (st_bad, dbad))

        # ---- e: nothing erases it ------------------------------------------------------------
        print("== e: nothing erases it", flush=True)
        _, before, _ = log()
        tried = (dut.req(ROUTE, "DELETE", headers=auth)[0], dut.req(ROUTE, "POST", {}, auth)[0],
                 dut.req(ROUTE, "PUT", {}, auth)[0])
        st_ls, _, ls = dut.req("/api/fs/list?path=/data", headers=auth)
        files = (dut.req("/api/fs/list?path=/data/seclog", headers=auth)[0],
                 dut.req("/api/fs/download?path=/data/seclog/change.bin", headers=auth)[0],
                 dut.req("/api/fs/file?path=/data/seclog/change.bin", "DELETE", headers=auth)[0],
                 dut.req("/api/fs/file?path=/data/seclog", "DELETE", headers=auth)[0],
                 dut.req("/api/fs/upload?path=/data/seclog/change.bin", "POST", {"x": 1}, auth)[0])
        st_ring = dut.req("/api/logs/ring", "DELETE", headers=auth)[0]
        _, after, _ = log()
        run.check("e1_the_route_takes_no_delete_post_or_put", all(s in (404, 405) for s in tried), tried)
        run.check("e2_the_file_routes_do_not_know_the_folder",
                  st_ls == 200 and "seclog" not in ls and files == (404, 404, 404, 404, 404), (st_ls, files))
        run.check("e3_clearing_the_log_ring_leaves_the_security_log_alone",
                  st_ring == 200 and not same_list(before, after) and after.get("next_seq") == before.get("next_seq")
                  and after.get("counts") == before.get("counts"),
                  (st_ring, same_list(before, after), before.get("counts"), after.get("counts")))

        # ---- f: the console ---------------------------------------------------------------------
        if con is not None:
            print("== f: the console", flush=True)
            out = con.cmd("seclog -n 3", 2.5)
            recs = [LINE.match(ln.strip()) for ln in out]
            recs = [m for m in recs if m]
            newest = events(after)[-1]
            run.check("f1_seclog_prints_the_newest_records_and_OK",
                      len(recs) == 3 and int(recs[0].group(1)) == newest["seq"]
                      and recs[0].group(4) == newest["event"] and any(ln.strip() == "OK" for ln in out)
                      and any("security log: " in ln and "next number %d" % after["next_seq"] in ln for ln in out),
                      out[-6:])
            out = con.cmd("seclog -c change -n 2", 2.5)
            recs = [m for m in (LINE.match(ln.strip()) for ln in out) if m]
            run.check("f2_seclog_c_gives_one_class", len(recs) == 2 and all(m.group(3) == "change" for m in recs),
                      out[-4:])
            out = con.cmd("seclog --flush -n 1", 5.0)
            run.check("f3_seclog_flush_writes_the_files", any("flush: the files hold everything" in ln for ln in out),
                      out[-4:])
            leaked = [s[:6] + "..." for s in secrets if s and any(s in ln for ln in con.since(0))]
            run.check("f4_no_secret_on_the_console", not leaked, leaked)

        # ---- m: the recorded data (security_log_data.py) -------------------------------------
        print("== m: the recorded data", flush=True)
        ctx = types.SimpleNamespace(run=run, dut=dut, con=con, auth=auth, pw=PW, log=log, events=events, want=want,
                                    expect=expect, back=back, shown=shown, line=LINE, left_out=left_out,
                                    restarts=[0], flush_s=5.0)
        try:
            data_leg(ctx)
        finally:
            planned += ctx.restarts[0]
            restarts += ctx.restarts[0]
        sample()

        # ---- g: a planned restart right behind an access event ------------------------------
        print("== g: a planned restart", flush=True)
        _, before, _ = log()
        mark = con.mark() if con else 0
        h = dict(auth)
        h["Origin"] = "http://restart.example"
        dut.req("/api/auth/logout", "POST", {}, h)
        try:
            dut.req("/api/restart", "POST", {}, auth, timeout=6)
        except (urllib.error.URLError, OSError):
            pass
        planned += 1
        restarts += 1
        back()
        line = start_line(mark)
        _, doc, _ = log()
        got, missing = expect(doc, [want("cross_site_refused", "http://restart.example")])
        run.check("g1_an_access_record_half_a_second_old_is_written_before_a_planned_restart", not missing,
                  (missing, shown(doc, 3)))
        # the refusal, and behind it the start's own record when developer mode is on
        new = [e for e in events(doc) if e["seq"] >= before.get("next_seq")]
        run.check("g2_after_the_restart_every_record_is_there_the_numbers_go_on_the_start_is_one_more",
                  not same_list(before, doc) and [e["event"] for e in new[:1]] == ["cross_site_refused"]
                  and start_filed(before, doc, new[1:])
                  and doc.get("next_seq") == before.get("next_seq") + len(new)
                  and doc.get("boot") == before.get("boot") + 1 and doc.get("bad_records") == 0
                  and doc.get("write_fails") == 0 and doc.get("loaded") is True,
                  (same_list(before, doc), before.get("next_seq"), doc.get("next_seq"), before.get("boot"),
                   doc.get("boot"), [brief(e) for e in new]))
        if line is not None:
            run.check("g3_the_start_line_counts_what_the_route_counts", agrees(line, doc),
                      (line, doc["counts"], doc["boot"], doc["next_seq"], [brief(e) for e in own_of(line, doc)]))
        sample()

        # ---- h: a power cut ---------------------------------------------------------------------
        if not a.no_powercut:
            print("== h: a power cut", flush=True)
            from bench_psu import open_psu   # late: --no-powercut needs no supply
            psu = open_psu(a.psu, verbose=False)
            try:
                h = dict(auth)
                h["Origin"] = "http://cut-early.example"
                dut.req("/api/auth/logout", "POST", {}, h)
                time.sleep(6.5)                               # a new access record: within 5 s
                st_tok, tok2, _ = ha.token_new(dut, TOKEN_CUT, PW)
                secrets.append(tok2 or "")
                time.sleep(1.0)                               # a change: at once
                _, before, _ = log()
                h["Origin"] = "http://cut-late.example"
                dut.req("/api/auth/logout", "POST", {}, h)
                time.sleep(0.3)
                mark = con.mark() if con else 0
                off_s = psu.hold_off(3.0)
            finally:
                psu.close()
            restarts += 1
            s = back()
            line = start_line(mark)
            _, doc, _ = log()
            got, missing = expect(doc, [want("cross_site_refused", "http://cut-early.example"),
                                        want("token_created", TOKEN_CUT)])
            run.check("h1_after_a_power_cut_the_change_of_a_second_ago_and_the_older_access_record_are_there",
                      st_tok == 200 and not missing, (st_tok, missing, shown(doc, 4)))
            run.check("h2_no_record_is_damaged_and_every_earlier_one_is_there",
                      doc.get("bad_records") == 0 and doc.get("write_fails") == 0 and doc.get("loaded") is True
                      and not same_list(before, doc), (doc.get("bad_records"), same_list(before, doc)))
            run.check("h3_the_start_number_went_on_while_the_restart_trackers_count_started_over",
                      doc.get("boot") == before.get("boot") + 1 and s.get("boot_count") == 1,
                      (before.get("boot"), doc.get("boot"), s.get("boot_count")))
            late = any(e["detail"] == "http://cut-late.example" for e in events(doc))
            run.metric("access_record_300_ms_before_the_cut_kept", int(late))
            run.metric("power_off_s", round(off_s, 1))
            if late:
                expect(doc, [want("cross_site_refused", "http://cut-late.example")])
            if line is not None:
                run.check("h4_the_start_line_counts_what_the_route_counts", agrees(line, doc),
                          (line, doc["counts"], doc["boot"], doc["next_seq"], [brief(e) for e in own_of(line, doc)]))
            base = {"boot_count": s.get("boot_count"), "unexpected": s.get("unexpected_resets")}
            planned = 0
            sample()

        # ---- u: the running build, uploaded again ------------------------------------------
        if image is not None:
            print("== u: a firmware upload (%d bytes)" % len(image), flush=True)
            # since 2026-12-08 every build names the release key: the bench's own build
            # carries no signature, so the unit takes it with developer mode on (a bench
            # unit runs so) and files it as unsigned
            ota = dut.api("/api/ota/status", pw=PW)
            unsigned = bool(ota.get("signing"))
            if unsigned and not ota.get("unsigned_ok"):
                raise pcbench.Bench("the unit takes signed firmware only and this build is not signed: "
                                    "developer mode is off (a bench unit runs with it on)")
            _, before, _ = log()
            mark = con.mark() if con else 0
            st_up, text = raw_post(dut, "/api/ota/upload", image, auth, timeout=300)
            if st_up != 200:
                raise pcbench.Bench("the upload was not taken: HTTP %s %s" % (st_up, text[:120]))
            planned += 1
            restarts += 1
            s = back()
            _, doc, _ = log()
            version = str(status0.get("version", ""))[:20] + (" unsigned" if unsigned else "")
            got, missing = expect(doc, [want("firmware_installed", version)])
            run.check("u1_an_upload_is_filed_with_the_version_and_the_sender_and_is_there_after_the_restart",
                      not missing and s.get("version") == status0.get("version") and not same_list(before, doc),
                      (missing, shown(doc, 3), s.get("version")))
            sample()

        # ---- k: a flood of refusals ---------------------------------------------------------
        print("== k: %d refusals of %d sites" % (FLOOD, FLOOD), flush=True)
        _, before, _ = log()
        h = dict(auth)
        t1 = time.time()
        sts = set()
        for i in range(FLOOD):
            h["Origin"] = "http://flood-%03d.example" % i
            sts.add(dut.req("/api/auth/logout", "POST", {}, h)[0])
        took = time.time() - t1
        time.sleep(1.5)
        _, doc, _ = log()
        acc = [e for e in events(doc) if e["class"] == "access"]
        chg_b = [e for e in events(before) if e["class"] == "change"]
        chg_a = [e for e in events(doc) if e["class"] == "change"]
        kept = [e for e in events(before) if e["class"] == "data"] == [e for e in events(doc) if e["class"] == "data"]
        run.check("k1_the_access_class_holds_its_128_newest_and_the_other_two_classes_lost_nothing",
                  sts == {403} and doc["counts"]["access"] == 128 and len(acc) == 128
                  and acc[-1]["detail"] == "http://flood-%03d.example" % (FLOOD - 1)
                  and acc[0]["detail"] == "http://flood-%03d.example" % (FLOOD - 128) and chg_a == chg_b and kept,
                  (sts, doc["counts"], acc[0]["detail"], acc[-1]["detail"], len(chg_b), len(chg_a), kept))
        run.check("k2_no_event_was_dropped_on_the_way", doc.get("dropped") == dropped0,
                  (dropped0, doc.get("dropped")))
        run.metric("flood_requests_per_s", round(FLOOD / took, 1))
        extras.extend(brief(e) for e in events(doc) if done[0] < e["seq"] <= acc[-1]["seq"]
                      and not e["detail"].startswith("http://flood-"))
        done[0] = max(done[0], acc[-1]["seq"])
        sample()
    except Exception as e:  # noqa: BLE001
        run.check("the_legs_ran_to_the_end", False, "%s: %s" % (type(e).__name__, e))
    finally:
        print("== close", flush=True)
        try:
            more, status = ha.restore(dut, found)
            planned += more
            restarts += more
            time.sleep(3)
            backset = dut.settings() if status else {}
            state = dut.state()
            run.check("z1_the_password_is_removed_and_the_gate_is_off_the_settings_as_found",
                      backset == found and state.get("password_set") is False and state.get("required") is False,
                      (backset, state))
            st, doc, _ = log(pw=False)
            if seq0:
                # the restore asks with http_auth_bench.py's second password first: one wrong password
                got, missing = expect(doc, [want("login_failed"), want("password", "removed"),
                                            want("settings", "http_server_manager")])
                run.check("z2_removing_the_password_and_the_gate_are_filed_too", st == 200 and not missing,
                          (missing, shown(doc, 4)))
                run.check("z3_the_log_is_whole_at_the_end", doc.get("bad_records") == 0
                          and doc.get("write_fails") == 0, (doc.get("bad_records"), doc.get("write_fails")))
                extras.extend(brief(e) for e in events(doc) if e["seq"] > done[0])
                if dev_on:
                    # every start of this run is in the log once: a record of its own, or one
                    # more in the count of the start record before it
                    starts = [e for e in events(doc) if e["seq"] >= seq0 and is_start(e)]
                    mark_s = ":%s/%s/%s/%s/x" % START_OWN
                    extras[:] = [x for x in extras if mark_s not in x]
                    run.check("z10_every_start_with_developer_mode_on_is_in_the_log_once",
                              sum(e["count"] for e in starts) == restarts,
                              (restarts, [brief(e) for e in starts]))
                run.check("z9_the_log_has_no_record_that_nobody_here_asked_for", not extras, extras[:8])
            run.check("z4_only_the_planned_restarts",
                      status.get("boot_count") == base["boot_count"] + planned
                      and status.get("unexpected_resets") == base["unexpected"],
                      {"boot_count": (base["boot_count"], status.get("boot_count")), "planned": planned,
                       "unexpected": (base["unexpected"], status.get("unexpected_resets"))})
            sample(pw=False)
            if stack_min[0] is not None:
                run.metric("stack_security_log_headroom_b", stack_min[0])
            run.check("z5_the_writer_tasks_stack_headroom_at_least_%d_B" % pcbench.STACK_FAIL_B,
                      stack_min[0] is not None and stack_min[0] >= pcbench.STACK_FAIL_B, stack_min[0])
            if heap_min[0] is not None:
                run.metric("internal_heap_floor_b", heap_min[0])
            run.check("z6_internal_heap_floor_at_least_%d_B" % pcbench.INT_MIN_FREE_B,
                      heap_min[0] is not None and heap_min[0] >= pcbench.INT_MIN_FREE_B, heap_min[0])
        except Exception as e:  # noqa: BLE001
            run.check("the_restore_ran_to_the_end", False,
                      "%s: %s (run again with --restore-only; the password is the one of http_auth_bench.py)"
                      % (type(e).__name__, e))
        if con is not None:
            time.sleep(1.0)
            lines = con.since(0)
            crashes = [ln for ln in lines if CRASH.search(ln)]
            elines = [ln for ln in lines if ELINE.search(ln)]
            run.check("z7_no_crash_line_on_the_console", not crashes, crashes[:3])
            run.check("z8_no_E_line_on_the_console", not elines, elines[:4])
            con.close()
        run.metric("restarts", restarts)

    print("%.0f s" % (time.time() - t0), flush=True)
    sys.exit(run.verdict("without " + ", ".join(left_out) if left_out else ""))


if __name__ == "__main__":
    main()
