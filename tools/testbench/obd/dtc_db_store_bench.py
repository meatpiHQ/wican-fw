#!/usr/bin/env python3
"""DTC databases read where they are stored  ->  DTC DB STORE PASS / FAIL   (2026-12-11)

Components pull request 22 (overkillthemighty): a DTC database is no longer
loaded into RAM. It stays in its file, in flash (`/data/autopid/dtc_db`) or
on the SD card (`/sd/autopid/dtc_db`, `POST ...?to=sd`), and a lookup, a
search and the list read the file when they are asked. This bench is the
device's side of it: the format bench (dtc_db_bench_test.py) and the host
suite hold the parsing.

It works on a database of 10,000 codes (about 620 KB as uploaded), the size
of the report that started the pull request, once in flash and once on the
card. Every code and its text is made here, so every answer is known. Its
own databases are named `bq_...` and removed at the end; the unit's own are
left alone.

Legs:
  q0  preflight: the unit, the list as found (a card mounted?), leftovers of
      an earlier run removed, the settings saved
  q1  store: the big database in flash, the list (entries, bytes, where);
      16 codes looked up in one request, each with its own text, 4 absent
      ones null; how long that took (three runs, the middle one)
  q2  search in flash: a code prefix (the run of matches, paged), a word
      that stands in three lines at the start, the middle and the end of
      the file (the whole file is read: how long, and in how many jobs of
      the flash worker), a word of every line (the total, a page from the
      middle), two words with a space between them
  q3  the same on the card (skipped with a NOTE when no card is mounted):
      the store with `to=sd`, the list, the lookup and the whole-file search
      with their times
  q4  one name in the other place: `bq_dup` in flash, then stored with
      `to=sd`: one row, on the card, and the lookup answers the new text
  q5  the report's descriptions: three trouble codes on the simulator, a
      scan, `GET /api/autopid/dtc` carries `desc` for them; ten polls of it
      afterwards cost the flash worker (almost) nothing; a database stored
      over one of the codes shows in the next poll
  q6  the eight places: filled up, a ninth name is refused with 409 and its
      sentence, a name that is stored is replaced
  q7  what is refused: `to=` with another word than sd or flash (also a
      long one) 400 and nothing stored, a name with a slash 400, a file
      without a code 400
  q8  files nobody stored through the route, put on the card by the file
      route: one that is no database (listed as `unreadable`, with no
      count), one of 3 MB (not taken for a database: `too_large` 1, not
      listed, and a search is as fast as before); a name that differs by
      its capitals only (the card's file system takes them for one name)
  q9  a script: `dtc_desc()` answers a stored code and nil for an absent
      one; the same code asked 400 times reads the files once; a loop that
      asks another code every time is stopped at `max_runtime_ms`
  q10 restore: the bench's databases and files gone, the list as found, the
      settings and the simulator's codes as found, no E line of the own
      tags, no task watchdog line, the flash worker's stack headroom, the
      heap floor, only the planned restarts

usage: dtc_db_store_bench.py [--dut localhost:18081] [--only q1,q2] [--out DIR]
  Runs on the PC (the simulator through sim_net); the unit through an ssh
  tunnel (`ssh -N -L 18081:<its address>:80 rpi001`) or by address.
Needs: the main firmware on the unit on the bench AP, ECU sim v2 as the car
on its OBD socket (for q5), an SD card in the unit (for q3, q4 and q8).
About 5 min, two planned restarts.
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import bench_bus  # noqa: E402
import pcbench    # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
OWN_TAGS = ("autopid", "flash_jobs", "filesystem", "script_engine")
N = 10000
RARE = (7, N // 2, N - 3)               # the lines with the rare word
SIM_CODES = ["P0420", "P0171", "P0300"]
SLOTS = 8                               # AP_DTC_DB_MAX
SD_DIR = "/sd/autopid/dtc_db"

# what the unit may take (seconds): set from the first fixed build's times
# with room, far under what the build as merged needed
T_LOOKUP = 1.5      # 20 codes in one request
T_SEARCH = 4.0      # a word of three lines: the whole 620 KB file is read
T_POLL = 0.5        # one GET /api/autopid/dtc with three codes in the report


def code_of(i, letter="P"):
    return "%s%04X" % (letter, i)


def text_of(i, tag, letter="P"):
    return "%s %s sensor circuit range or performance bank %d%s" % (
        tag, code_of(i, letter), i % 2 + 1, " zebra" if i in RARE else "")


def make_db(tag, letter="P", n=N):
    lines = ["code,description"]
    for i in range(n):
        lines.append("%s,%s" % (code_of(i, letter), text_of(i, tag, letter)))
    return ("\n".join(lines) + "\n").encode()


class Unit:
    """The routes of this bench over pcbench.Dut, with a raw body where the
    route wants the file itself."""

    def __init__(self, dut):
        self.dut = dut

    def raw(self, path, body, method="POST", timeout=120):
        req = urllib.request.Request(self.dut.base + path, data=body, method=method,
                                     headers={"Content-Type": "application/octet-stream"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                code, text = r.status, r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            code, text = e.code, e.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, OSError) as e:
            return 0, str(e), time.time() - t0
        try:
            return code, json.loads(text), time.time() - t0
        except ValueError:
            return code, text, time.time() - t0

    def timed(self, path, method="GET", body=None, timeout=120):
        t0 = time.time()
        code, r = self.dut.api(path, method, body, timeout=timeout)
        return code, r, time.time() - t0

    def store(self, name, data, to=None):
        q = "/api/autopid/dtc/db?name=" + name + (("&to=" + to) if to else "")
        return self.raw(q, data)

    def dbs(self):
        code, r = self.dut.api("/api/autopid/dtc/db", timeout=30)
        return r if code == 200 and isinstance(r, dict) else {}

    def rows(self):
        return {(d.get("name"), d.get("where")): d for d in self.dbs().get("dbs", [])}

    def delete(self, name):
        return self.dut.api("/api/autopid/dtc/db?name=" + name, "DELETE", timeout=30)

    def lookup(self, codes):
        return self.timed("/api/autopid/dtc/lookup?codes=" + ",".join(codes))

    def search(self, q, db=None, offset=None, limit=None):
        path = "/api/autopid/dtc/db/search?q=" + urllib.parse.quote(q)
        if db:
            path += "&db=" + db
        if offset is not None:
            path += "&offset=%d" % offset
        if limit is not None:
            path += "&limit=%d" % limit
        return self.timed(path)

    def jobs(self):
        st = self.dut.get("/api/status")
        return ((st.get("health") or {}).get("flash_jobs") or {})

    def fs_put(self, path, data):
        return self.raw("/api/fs/upload?path=" + urllib.parse.quote(path), data)

    def fs_del(self, path):
        return self.dut.api("/api/fs/file?path=" + urllib.parse.quote(path), "DELETE",
                            timeout=30)


def middle(times):
    return sorted(times)[len(times) // 2]


def jobs_of(u, fn, rounds=3):
    """The flash worker's jobs one call of `fn` costs: the least of a few
    rounds. The counter is the unit's as a whole, and other work passes
    through the worker at its own times (the copies of a changed file for
    the configuration backup, for one): that only ever adds."""
    least = None
    for _ in range(rounds):
        j0 = u.jobs().get("marshalled", 0)
        fn()
        d = u.jobs().get("marshalled", 0) - j0
        least = d if least is None else min(least, d)
    return least


def clean(u):
    """Remove what this bench stores: its `bq_` databases and its files."""
    gone = []
    for (name, _where) in list(u.rows()):
        if name and name.lower().startswith("bq_"):
            u.delete(name)
            gone.append(name)
    for f in ("bq_hand.db", "bq_huge.db"):
        code, _ = u.fs_del(SD_DIR + "/" + f)
        if code == 200:
            gone.append(f)
    return gone


def lookup_leg(run, u, leg, tag, letter):
    picks = [0, 1, 7, 255, 256, 4095, 4096, N // 2, N - 3, N - 1, 0x420, 0x171, 0x300,
             1000, 2000, 3000]
    hits = [code_of(i, letter) for i in picks]
    miss = [code_of(N + 5, letter), code_of(0x3FFF, letter), "U3FFF", "C0001"]
    times = []
    r = {}
    for _ in range(3):
        code, r, secs = u.lookup(hits + miss)
        times.append(secs)
        if code != 200 or not isinstance(r, dict):
            break
    ok = isinstance(r, dict) and all(r.get(code_of(i, letter)) == text_of(i, tag, letter)[:95]
                                     for i in picks)
    run.check("%s_lookup_16_codes_each_its_own_text" % leg, ok,
              "" if ok else json.dumps(r)[:200])
    run.check("%s_lookup_absent_codes_null" % leg,
              isinstance(r, dict) and all(r.get(c, "x") is None for c in miss),
              json.dumps({c: r.get(c, "(missing)") for c in miss}) if isinstance(r, dict) else "")
    # the first run reads the files, the next two are answered from what
    # the unit keeps of the last codes asked for: the first one is judged
    run.metric("%s_lookup_20_codes_s" % leg, round(times[0], 2), "s")
    run.metric("%s_lookup_20_codes_again_s" % leg, round(middle(times[1:] or times), 2), "s")
    run.check("%s_lookup_within_%.1f_s" % (leg, T_LOOKUP), times[0] <= T_LOOKUP,
              "%.2f s (runs: %s)" % (times[0], ", ".join("%.2f" % x for x in times)))


def whole_file_search(run, u, leg, db, tag, letter):
    j0 = u.jobs().get("marshalled", 0)
    code, r, secs = u.search("zebra", db=db)
    j1 = u.jobs().get("marshalled", 0)
    items = r.get("items", []) if isinstance(r, dict) else []
    want = [code_of(i, letter) for i in RARE]
    run.check("%s_word_of_three_lines_found" % leg,
              code == 200 and r.get("total") == 3 and [x.get("code") for x in items] == want
              and not r.get("incomplete"),
              "%s total %s %s" % (code, r.get("total") if isinstance(r, dict) else r,
                                  [x.get("code") for x in items]))
    run.metric("%s_whole_file_search_s" % leg, round(secs, 2), "s")
    run.check("%s_whole_file_search_within_%.0f_s" % (leg, T_SEARCH), secs <= T_SEARCH,
              "%.2f s" % secs)
    return j1 - j0, secs


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--only", default="", help="comma list of legs (q1..q9)")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    only = [x.strip() for x in a.only.split(",") if x.strip()]
    want = lambda leg: not only or leg in only  # noqa: E731
    out = a.out or os.path.join(REPO, "test-reports", "logs",
                                "dtc_db_store_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out, exist_ok=True)
    print("DTC DB STORE bench: dut=%s out=%s" % (a.dut, out), flush=True)

    run = pcbench.Run("DTC DB STORE")
    dut = pcbench.Dut(a.dut, own_tags=OWN_TAGS, tasks=("autopid",))
    u = Unit(dut)
    found = {}
    found_rows = None
    found_sim = None
    st0 = None
    card = False
    exit_code = 1
    big_p = make_db("flash", "P")
    try:
        # ---- q0 ---------------------------------------------------------------------
        print("q0 preflight", flush=True)
        info = dut.get("/api/info")
        st0 = dut.get("/api/status")
        dut.as_found()
        print("DUT %s %s" % (info.get("device_id"), info.get("fw_version")), flush=True)
        left = clean(u)
        if left:
            print("  removed leftovers of an earlier run: %s" % ", ".join(left), flush=True)
        lst = u.dbs()
        found_rows = sorted(u.rows())
        card = bool(lst.get("sd"))
        run.check("q0_list_answers", "dbs" in lst and lst.get("max") == SLOTS,
                  json.dumps({k: v for k, v in lst.items() if k != "dbs"}))
        print("as found: %d database(s) %s, card %s" % (
            len(found_rows), found_rows, "mounted" if card else "NOT mounted"), flush=True)
        found["autopid"] = dut.settings("autopid")
        found["script_engine"] = dut.settings("script_engine")
        run.check("q0_flash_worker_counters_in_the_status", "marshalled" in u.jobs(),
                  json.dumps(u.jobs()))
        run.metric("upload_size_kb", round(len(big_p) / 1024.0, 1), "KB")

        # ---- q1 ---------------------------------------------------------------------
        if want("q1") or want("q2") or want("q5"):
            print("q1 the big database in flash", flush=True)
            code, r, secs = u.store("bq_flash", big_p)
            run.check("q1_stored_in_flash", code == 200 and isinstance(r, dict)
                      and r.get("entries") == N and r.get("where") == "flash",
                      "%s %s" % (code, str(r)[:160]))
            run.metric("q1_store_flash_s", round(secs, 1), "s")
            row = u.rows().get(("bq_flash", "flash"), {})
            run.check("q1_listed_with_entries_bytes_where",
                      row.get("entries") == N and row.get("bytes", 0) > 500000, json.dumps(row))
        if want("q1"):
            lookup_leg(run, u, "q1", "flash", "P")

        # ---- q2 ---------------------------------------------------------------------
        if want("q2"):
            print("q2 search in flash", flush=True)
            code, r, secs = u.search("P01", db="bq_flash")
            items = r.get("items", []) if isinstance(r, dict) else []
            run.check("q2_code_prefix_the_run_of_matches",
                      code == 200 and r.get("total") == 256 and len(items) == 50
                      and items[0].get("code") == "P0100" and items[-1].get("code") == "P0131",
                      "%s total %s first %s last %s in %.2f s" % (
                          code, r.get("total") if isinstance(r, dict) else r,
                          items[:1] and items[0].get("code"),
                          items[-1:] and items[-1].get("code"), secs))
            code, r, _ = u.search("P01", db="bq_flash", offset=250, limit=50)
            items = r.get("items", []) if isinstance(r, dict) else []
            run.check("q2_code_prefix_last_page", code == 200 and len(items) == 6
                      and items[-1].get("code") == "P01FF",
                      "%s %s" % (code, [x.get("code") for x in items]))
            whole_file_search(run, u, "q2", "bq_flash", "flash", "P")
            jobs_prefix = jobs_of(u, lambda: u.search("P01", db="bq_flash"))
            jobs = jobs_of(u, lambda: u.search("zebra", db="bq_flash"))
            run.metric("q2_whole_file_search_flash_jobs", jobs)
            run.metric("q2_prefix_search_flash_jobs", jobs_prefix)
            # the flash worker serves everything that writes: a search of a
            # whole file is cut into slices, a job each, so the others get
            # their turn between two. The prefix search reads a few lines
            # in one job: what the whole file takes more is its slices
            run.check("q2_whole_file_search_runs_in_slices", jobs - jobs_prefix >= 5,
                      "%d job(s) of the flash worker for the whole file of %d KB, %d for "
                      "a code prefix" % (jobs, len(big_p) // 1024, jobs_prefix))
            code, r, secs = u.search("sensor", db="bq_flash", offset=N - 10, limit=50)
            items = r.get("items", []) if isinstance(r, dict) else []
            run.check("q2_word_of_every_line_total_and_last_page",
                      code == 200 and r.get("total") == N and len(items) == 10
                      and items[-1].get("code") == code_of(N - 1),
                      "%s total %s, %d items, last %s, %.2f s" % (
                          code, r.get("total") if isinstance(r, dict) else r, len(items),
                          items[-1:] and items[-1].get("code"), secs))
            code, r, _ = u.search("bank 2 zebra", db="bq_flash")
            run.check("q2_two_words_with_a_space",
                      code == 200 and r.get("total") == sum(1 for i in RARE if i % 2 == 1),
                      "%s total %s" % (code, r.get("total") if isinstance(r, dict) else r))

        # ---- q3 ---------------------------------------------------------------------
        if want("q3") and not card:
            print("q3 NOTE: no SD card mounted: the card legs (q3, q4, q8) were not run",
                  flush=True)
        if want("q3") and card:
            print("q3 the same on the card", flush=True)
            code, r, secs = u.store("bq_card", make_db("card", "B"), to="sd")
            run.check("q3_stored_on_the_card", code == 200 and isinstance(r, dict)
                      and r.get("entries") == N and r.get("where") == "sd",
                      "%s %s" % (code, str(r)[:160]))
            run.metric("q3_store_card_s", round(secs, 1), "s")
            row = u.rows().get(("bq_card", "sd"), {})
            run.check("q3_listed_on_the_card", row.get("entries") == N, json.dumps(row))
            lookup_leg(run, u, "q3", "card", "B")
            whole_file_search(run, u, "q3", "bq_card", "card", "B")
        run.metric("card_mounted", 1 if card else 0)

        # ---- q4 ---------------------------------------------------------------------
        if want("q4") and card:
            print("q4 one name, then stored in the other place", flush=True)
            u.store("bq_dup", b"code,description\nC1234,the flash copy\n")
            code, r, _ = u.store("bq_dup", b"code,description\nC1234,the card copy\n", to="sd")
            rows = [k for k in u.rows() if k[0] == "bq_dup"]
            run.check("q4_one_row_on_the_card", code == 200 and rows == [("bq_dup", "sd")],
                      "%s %s" % (code, rows))
            code, r, _ = u.lookup(["C1234"])
            run.check("q4_lookup_answers_the_new_copy",
                      isinstance(r, dict) and r.get("C1234") == "the card copy", str(r))
            u.delete("bq_dup")

        # ---- q5 ---------------------------------------------------------------------
        if want("q5") or want("q9"):
            print("q5 the report's descriptions", flush=True)
            found_sim = bench_bus.sim_dtcs()
            bench_bus.sim_dtcs(stored=SIM_CODES, pending=[], mil=True)
            dut.restart({"autopid": {"enabled": True, "dtc_enabled": True},
                         "script_engine": {"enabled": True, "max_runtime_ms": 3000}})
            time.sleep(8)
        if want("q5"):
            report = {}
            for attempt in range(6):
                code, r = dut.api("/api/autopid/dtc/scan", "POST", {})
                if code == 202:
                    for _ in range(60):
                        time.sleep(0.5)
                        code, g = dut.api("/api/autopid/dtc")
                        if code == 200 and isinstance(g, dict) and not g.get("scanning"):
                            report = g.get("report", {})
                            break
                    if report.get("valid") and report.get("stored"):
                        break
                time.sleep(5)
            desc = report.get("desc", {})
            run.check("q5_scan_reads_the_simulators_codes",
                      sorted(report.get("stored", [])) == sorted(SIM_CODES),
                      json.dumps(report.get("stored")))
            run.check("q5_report_carries_the_descriptions",
                      all(desc.get(c) == text_of(int(c[1:], 16), "flash")[:95]
                          for c in SIM_CODES), json.dumps(desc)[:200])
            time.sleep(1)
            times = []
            same = [True]

            def ten_polls():
                for _ in range(10):
                    code, g, secs = u.timed("/api/autopid/dtc")
                    times.append(secs)
                    same[0] = same[0] and isinstance(g, dict) and \
                        (g.get("report") or {}).get("desc") == desc
                    time.sleep(0.3)

            j0, j1 = 0, jobs_of(u, ten_polls)
            same = same[0]
            run.metric("q5_flash_jobs_for_ten_polls", j1 - j0)
            run.metric("q5_poll_s", round(middle(times), 3), "s")
            run.check("q5_ten_polls_same_descriptions", same)
            run.check("q5_ten_polls_leave_the_flash_worker_alone", j1 - j0 <= 4,
                      "%d job(s) of the flash worker for ten polls" % (j1 - j0))
            run.check("q5_poll_within_%.1f_s" % T_POLL, middle(times) <= T_POLL,
                      "%.3f s (the slowest %.3f s)" % (middle(times), max(times)))
            # a database that comes before in name order, with one of the codes
            code, r, _ = u.store("bq_0first", b"code,description\nP0420,the new text\n")
            code, g = dut.api("/api/autopid/dtc")
            d2 = (g.get("report") or {}).get("desc", {}) if isinstance(g, dict) else {}
            run.check("q5_stored_database_shows_in_the_next_poll",
                      d2.get("P0420") == "the new text"
                      and d2.get("P0171") == desc.get("P0171"), json.dumps(d2)[:160])
            u.delete("bq_0first")
            code, g = dut.api("/api/autopid/dtc")
            d3 = (g.get("report") or {}).get("desc", {}) if isinstance(g, dict) else {}
            run.check("q5_and_goes_with_its_delete", d3.get("P0420") == desc.get("P0420"),
                      str(d3.get("P0420")))

        # ---- q6 ---------------------------------------------------------------------
        if want("q6"):
            print("q6 the eight places", flush=True)
            n_now = len(u.rows()) + u.dbs().get("hidden", 0)
            filled = []
            for i in range(SLOTS - n_now):
                name = "bq_s%d" % i
                code, r, _ = u.store(name, b"code,description\nU0%03d,slot %d\n" % (i, i))
                if code == 200:
                    filled.append(name)
            run.check("q6_filled_to_eight", len(u.rows()) == SLOTS,
                      "%d listed after %d stored" % (len(u.rows()), len(filled)))
            code, r, _ = u.store("bq_ninth", b"code,description\nU0999,one too many\n")
            said = r.get("error", "") if isinstance(r, dict) else str(r)
            run.check("q6_ninth_name_refused_409",
                      code == 409 and "all 8 database slots in use" in said,
                      "%s %s" % (code, said[:100]))
            run.check("q6_and_not_stored", ("bq_ninth", "flash") not in u.rows())
            if filled:
                code, r, _ = u.store(filled[0], b"code,description\nU0000,replaced\n")
                code2, r2, _ = u.lookup(["U0000"])
                run.check("q6_stored_name_replaced", code == 200 and isinstance(r2, dict)
                          and r2.get("U0000") == "replaced", "%s %s" % (code, r2))
            for name in filled + ["bq_ninth"]:
                u.delete(name)

        # ---- q7 ---------------------------------------------------------------------
        if want("q7"):
            print("q7 what is refused", flush=True)
            tiny = b"code,description\nU0111,a refused upload\n"
            for word in ("card", "sdcard01", "FLASH", "x"):
                code, r, _ = u.store("bq_to", tiny, to=word)
                said = r.get("error", "") if isinstance(r, dict) else str(r)
                run.check("q7_to_%s_refused_400" % word, code == 400 and "to=sd|flash" in said,
                          "%s %s" % (code, str(r)[:100]))
            run.check("q7_nothing_stored_by_them",
                      not [k for k in u.rows() if k[0] == "bq_to"],
                      str([k for k in u.rows() if k[0] == "bq_to"]))
            u.delete("bq_to")
            code, r, _ = u.store("bq%2Fevil", tiny)
            run.check("q7_name_with_a_slash_400", code == 400, "%s %s" % (code, str(r)[:80]))
            code, r, _ = u.store("bq_bad", b"hello world\nno codes here\n")
            run.check("q7_file_without_a_code_400",
                      code == 400 and "no valid entries" in str(r), "%s %s" % (code, str(r)[:80]))

        # ---- q8 ---------------------------------------------------------------------
        if want("q8") and card:
            print("q8 files on the card that nobody stored through the route", flush=True)
            code, r, _ = u.fs_put(SD_DIR + "/bq_hand.db", b"this is no database\n")
            lst = u.dbs()
            hand = [d for d in lst.get("dbs", []) if d.get("name") == "bq_hand"]
            run.check("q8_file_put_on_the_card", code == 200, "%s %s" % (code, str(r)[:80]))
            run.check("q8_listed_as_unreadable_without_a_count",
                      len(hand) == 1 and hand[0].get("unreadable") is True
                      and "entries" not in hand[0]
                      and not any(isinstance(d.get("entries"), int) and d["entries"] < 0
                                  for d in lst.get("dbs", [])),
                      json.dumps(hand)[:160])
            u.fs_del(SD_DIR + "/bq_hand.db")
            huge = ("#dtcdb1 30000\n" + "".join(
                "%s\t%s\n" % (code_of(i % 0x4000, "U"), "x" * 95) for i in range(30000))).encode()
            code, r, secs = u.fs_put(SD_DIR + "/bq_huge.db", huge)
            run.check("q8_3_mb_file_put_on_the_card", code == 200,
                      "%s, %d KB in %.0f s" % (code, len(huge) // 1024, secs))
            lst = u.dbs()
            run.check("q8_3_mb_file_is_no_database",
                      not [d for d in lst.get("dbs", []) if d.get("name") == "bq_huge"]
                      and lst.get("too_large") == 1,
                      json.dumps({k: v for k, v in lst.items() if k != "dbs"}))
            code, r, secs = u.search("zebra")
            run.check("q8_search_does_not_read_it",
                      code == 200 and secs <= 2 * T_SEARCH
                      and not [x for x in (r.get("items", []) if isinstance(r, dict) else [])
                               if x.get("db") == "bq_huge"], "%s in %.2f s" % (code, secs))
            u.fs_del(SD_DIR + "/bq_huge.db")
            # one name in two spellings: the card's file system knows one file
            u.store("bq_Case", b"code,description\nC0001,capital C\n", to="sd")
            code, r, _ = u.store("bq_case", b"code,description\nC0001,small c\n", to="sd")
            rows = [k for k in u.rows() if k[0].lower() == "bq_case"]
            code2, r2, _ = u.lookup(["C0001"])
            run.check("q8_two_spellings_one_database_on_the_card",
                      code == 200 and len(rows) == 1 and isinstance(r2, dict)
                      and r2.get("C0001") == "small c", "%s rows %s lookup %s" % (code, rows, r2))
            code, r = u.delete("bq_case")
            run.check("q8_deleted_by_either_spelling",
                      code == 200 and not [k for k in u.rows() if k[0].lower() == "bq_case"],
                      "%s %s" % (code, str(r)[:80]))
            u.delete("bq_Case")

        # ---- q9 ---------------------------------------------------------------------
        if want("q9"):
            print("q9 a script", flush=True)
            code, r, _ = u.timed("/api/scripts/run", "POST",
                                 {"src": "log(str(dtc_desc('p0171'))) log(str(dtc_desc('P3FFE')))"})
            said = r.get("output", "") if isinstance(r, dict) else str(r)
            run.check("q9_dtc_desc_hit_and_miss",
                      text_of(0x171, "flash")[:95] in said and "nil" in said,
                      said.replace("\n", " | ")[:200])
            # the same code again and again: the files are read once
            code, r, secs = u.timed("/api/scripts/run", "POST", {
                "src": "var i = 0 while i < 400 dtc_desc('P0420') i += 1 end log('done ' + str(i))"},
                timeout=300)
            said = (r.get("output", "") + " " + str(r.get("error", ""))) if isinstance(r, dict) \
                else str(r)
            run.metric("q9_loop_of_400_lookups_of_one_code_s", round(secs, 1), "s")
            run.check("q9_one_code_400_times_reads_the_files_once",
                      secs <= 2.5 and "done 400" in said,
                      "%.1f s: %s" % (secs, said.replace("\n", " | ")[:160]))
            # another code every time: each call reads the files, and the
            # script is stopped at max_runtime_ms (3 s for this boot)
            code, r, secs = u.timed("/api/scripts/run", "POST", {
                "src": "var i = 0 while i < 5000 dtc_desc('P1' + str(100 + i % 900)) i += 1 end "
                       "log('done ' + str(i))"}, timeout=300)
            said = (r.get("output", "") + " " + str(r.get("error", ""))) if isinstance(r, dict) \
                else str(r)
            run.metric("q9_loop_of_other_codes_stopped_after_s", round(secs, 1), "s")
            run.check("q9_loop_stopped_at_max_runtime_ms",
                      2.5 <= secs <= 6.0 and "max_runtime_ms" in said and "done" not in said,
                      "%.1f s: %s" % (secs, said.replace("\n", " | ")[:160]))
        exit_code = 0
    except pcbench.Bench as e:
        print("BENCH: %s" % e, flush=True)
        exit_code = 2
    finally:
        # ---- q10 --------------------------------------------------------------------
        print("q10 restore", flush=True)
        try:
            clean(u)
            if found_rows is not None:
                now_rows = sorted(u.rows())
                run.check("q10_list_as_found", now_rows == found_rows,
                          "%s" % now_rows if now_rows != found_rows else "%d row(s)" % len(now_rows))
            if found_sim is not None:
                d = (found_sim or {}).get("dtcs", {})
                bench_bus.sim_dtcs(stored=d.get("stored", []), pending=d.get("pending", []),
                                   permanent=d.get("permanent", []),
                                   mil=(found_sim or {}).get("mil_on"))
            if found:
                if any(dut.settings(n) != v for n, v in found.items()):
                    dut.restart(found)
                    time.sleep(8)
                now = {n: dut.settings(n) for n in found}
                run.check("q10_settings_as_found", now == found,
                          "" if now == found else json.dumps(now)[:300])
            wdt = [ln for ln in dut.ring_lines() if ln not in dut.ring0 and "task_wdt" in ln]
            run.check("q10_no_task_watchdog_line", not wdt, wdt[:2])
            fj = u.jobs()
            run.metric("flash_worker_stack_headroom_b", fj.get("stack_hw_min", 0))
            run.check("q10_flash_worker_not_refused", fj.get("refusals") == 0, json.dumps(fj))
            if st0 is not None:
                dut.reset_check(run, st0)
                dut.passing_checks(run)
        except pcbench.Bench as e:
            print("BENCH: %s" % e, flush=True)
            exit_code = 2
    if exit_code == 2:
        run.verdict()
        print("DTC DB STORE FAIL: bench", flush=True)
        return 2
    return run.verdict(partial=("legs: " + " ".join(only)) if only else "")


if __name__ == "__main__":
    sys.exit(main())
