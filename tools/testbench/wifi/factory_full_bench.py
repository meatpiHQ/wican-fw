#!/usr/bin/env python3
"""The full factory reset -> FULL RESET PASS.

Item F2 of the EU cybersecurity list (2026-12-04): the owner's way to delete
the personal data before the device changes hands. A factory reset keeps
the SD card and the key of the device's encrypted backups. The full reset
(`POST /api/settings/factory_reset` with `"full": true`, the tick in the
page's dialog, `factoryreset --full` on the console) drops the key and has
the start behind it remove what the device wrote to the card: /sd/logs (the
data logger: values, positions, GPX tracks, recorded CAN frames), /sd/devlog
(the device log) and /sd/backups (the backup copies). Nothing else on the
card. The removal runs before anything that writes to the card is started;
a note in NVS carries it over the restart, and over a power cut.

THIS BENCH ERASES THOSE THREE FOLDERS ON THE BENCH UNIT'S CARD. That is the
subject. It writes the names and sizes of what was there into the run's log
first (card_before.json). The unit's settings and files come back from the
as-found document the bench downloads at the start; the card's backup copy
is made again at the end, under a new key.

Rig: the unit on the bench network (--dut, the caller's tunnel), its serial
console (--port), the Pi's spare radio for the unit's own access point after
the reset (the factory password, which is public), the unit's supply for
one power cut (--psu auto; --no-powercut leaves that leg out). A card must
be in the slot. The plain build.

Legs (each check prints PASS/FAIL; the verdict is the last line):
  P   as found: the plain build, open, a card mounted; the copies fresh and
      one on the card; the as-found document kept beside the run; the key's
      date; what the three folders hold (into the log); marker files in
      /sd/logs (one in a folder of its own), /sd/devlog, and two files of
      the owner's outside them
  N   what is refused: "full" that is no boolean is 400 and nothing happens
  X   the full reset: 200 with "full": true; the console says what it does
  B   the start behind it: it says that it removes the card's folders, then
      that they are removed and how many files, before the start line; no
      E line
  C   over the unit's own access point: the marker files are gone, the
      owner's two files are there with their content; the security log
      starts with the reset as number 1, via http, `full, card erased`; the
      key is another one; the unit is a unit at its defaults; its HTTPS
      certificate is another one, made at that start (2026-12-05)
  K   the note survives a power cut: new marker files, the full reset
      again, the power off right behind the answer; the next start removes
      them; one record; a restart after that removes nothing more
  R   the way back: every part restored from the as-found document, the
      unit back on the bench network, every part as found, the owner's
      files tidied away, a copy on the card again, no crash line and no E
      line on the console over the whole run

If the bench dies on the way: `--restore-only` finds the unit (the bench
network, or its own access point with the factory password) and restores it
from the as-found document of the last run in --logdir.

  python factory_full_bench.py --dut localhost:18081 --dut-ip 10.42.1.41
         --pi rpi001 --port COM116 [--no-powercut] [--logdir DIR] [--restore-only]
Expected final line: FULL RESET PASS
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "system"))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import http_auth_bench as hab  # noqa: E402
from http_auth_bench import check, jbody  # noqa: E402
import factory_setup_bench as fsb  # noqa: E402
from factory_setup_bench import FACTORY_PW, PROFILE, RADIO, Ap, join, leave, pi, seen, wait_lan  # noqa: E402
from config_backup_bench import FILE_PARTS, part_diff, part_equal  # noqa: E402
from security_log_bench import raw_post  # noqa: E402
from bench_console import CRASH, ELINE, Console  # noqa: E402

CARD_DIRS = ("/sd/logs", "/sd/devlog", "/sd/backups")
KEEP_TEXT = b"the owner's own file: a full reset leaves it alone\n"
GONE = [("/sd/logs/f2_bench.csv", b"time,value\n1,2\n"),
        ("/sd/logs/f2_bench/2026-12-04.log", b"a file in a folder of its own\n"),
        ("/sd/devlog/f2_bench.log", b"I (1) bench: a line\n")]
GONE2 = [("/sd/logs/f2_bench2.csv", b"time,value\n3,4\n"), ("/sd/devlog/f2_bench2.log", b"I (2) bench: a line\n")]
KEEP = [("/sd/f2_keep/mine.txt", KEEP_TEXT), ("/sd/f2_mine.txt", KEEP_TEXT)]
SAID_START = "factory reset, full: this start removes"
SAID_DONE = r"factory reset, full: the SD card's logs and backup copies are removed \((\d+) file"
BOOT = "WICAN BOOT id="


def q(path):
    return urllib.parse.quote(path, safe="/")


def listing(get, path):
    """the names in a folder: {name: size or 'dir'}, None when the folder is not there"""
    st, text = get("/api/fs/list?path=" + q(path))
    if st != 200:
        return None
    return {e.get("name"): ("dir" if e.get("dir") else e.get("size")) for e in jbody(text).get("entries") or []}


def lan_get(dut):
    def get(path):
        st, _, text = dut.req(path, timeout=30)
        return st, text
    return get


def put_lan(dut, files):
    out = []
    for path, data in files:
        folder = path.rsplit("/", 1)[0]
        if folder != "/sd":
            dut.req("/api/fs/mkdir?path=" + q(folder), "POST")
        out.append(raw_post(dut, "/api/fs/upload?path=" + q(path), data, None)[0])
    return out


def put_ap(ap, files):
    out = []
    for path, data in files:
        folder = path.rsplit("/", 1)[0]
        if folder != "/sd":
            ap.req("/api/fs/mkdir?path=" + q(folder), "POST")   # the reset before removed the folder
        out.append(ap.req("/api/fs/upload?path=" + q(path), "POST", raw=data,
                          headers={"Content-Type": "application/octet-stream"}, timeout=30)[0])
    return out


def ap_of(a, ssid, tries=8):
    """join the unit's own access point at its defaults: the Ap, or an error"""
    seen(a, RADIO, ssid, True, tries)
    ok, info = join(a, RADIO, PROFILE, ssid, FACTORY_PW, "any")
    if not ok:
        raise RuntimeError("the unit's access point could not be joined with the factory password: %s" % info)
    ap = Ap(a, RADIO, info["gw"], None)
    for _ in range(20):
        if ap.req("/api/status")[0] == 200:
            return ap
        time.sleep(3)
    raise RuntimeError("the unit does not answer over its own access point")


def ms_of(line):
    m = re.search(r"\((\d+)\)", line)
    return int(m.group(1)) if m else None


def start_report(con, mark, secs=120):
    """what the start behind a full reset says: (the line that it removes, the line that it has,
    the files, the start line, the lines between the two)"""
    done = con.wait(SAID_DONE, secs, mark)
    boot = con.wait(BOOT, secs, mark)
    lines = con.since(mark)
    first = next((ln for ln in lines if SAID_START in ln), None)
    files = int(re.search(SAID_DONE, done).group(1)) if done else -1
    order = [("start" if SAID_START in ln else "done" if re.search(SAID_DONE, ln) else "boot")
             for ln in lines if SAID_START in ln or re.search(SAID_DONE, ln) or BOOT in ln]
    return first, done, files, boot, order


def restore(a, dut, ssid):
    """wherever the unit is: back on the bench network with its parts from the as-found document"""
    if wait_lan(dut, 20):
        return True
    print("way back: over the unit's own access point", flush=True)
    ap = ap_of(a, ssid)
    time.sleep(25)                           # the copies' first pass decides the hold 20 s into the boot
    parts = fsb.restore_parts(a, ap, False)
    leave(a, PROFILE)
    print("restart (the parts restored: back to the bench network)...", flush=True)
    if not wait_lan(dut, 180):
        raise RuntimeError("the unit did not come back to the bench network after the restore")
    time.sleep(6)
    return parts


def timed(log, rec):
    """How many seconds before the log's answer a record was filed, by the
    unit's own clock; None when the record carries no time."""
    t, now = rec.get("time") or 0, log.get("now") or 0
    return (now - t) if (t > 0 and now > 0 and log.get("clock_set")) else None


def main():
    ap_ = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap_.add_argument("--dut", default="localhost:18081")
    ap_.add_argument("--dut-ip", required=True, help="the unit's address as the Pi reaches it")
    ap_.add_argument("--pi", default="rpi001")
    ap_.add_argument("--port", required=True, help="the unit's serial console (COMn)")
    ap_.add_argument("--psu", default="auto")
    ap_.add_argument("--no-powercut", action="store_true")
    ap_.add_argument("--logdir", default=os.path.join(HERE, "..", "..", "..", "test-reports", "logs", "factory_full"))
    ap_.add_argument("--restore-only", action="store_true")
    a = ap_.parse_args()
    os.makedirs(a.logdir, exist_ok=True)
    dut = hab.Dut(a.dut)
    t0 = time.time()
    ssid_file = os.path.join(a.logdir, "ssid.txt")
    doc_file = os.path.join(a.logdir, "as_found_plain.json")

    if a.restore_only:
        ok = False
        try:
            if not os.path.isfile(ssid_file) or not os.path.isfile(doc_file):
                raise RuntimeError("no as-found document of a run in %s" % a.logdir)
            restore(a, dut, open(ssid_file, encoding="utf-8").read().strip())
            ok = dut.state().get("password_set") is False
        except Exception as e:
            print("restore: %s: %s" % (type(e).__name__, e))
        finally:
            leave(a, PROFILE)
        print("FULL RESET RESTORE " + ("DONE" if ok else "FAILED"))
        sys.exit(0 if ok else 1)

    try:
        con = Console(a.port, os.path.join(a.logdir, "console_factory_full.log"), who="factory_full_bench")
    except Exception as e:
        print("FULL RESET FAIL: the console %s cannot be opened (%s): a console tail or a monitor holds it?"
              % (a.port, e))
        sys.exit(1)

    # ---- P: as found ----
    print("== P: as found", flush=True)
    state = None
    for _ in range(20):                      # the caller's tunnel may not stand yet
        try:
            state = dut.state()
            break
        except Exception:
            time.sleep(2)
    sd = {}
    try:
        sd = dut.api("/api/sdcard")
    except Exception:
        pass
    if not state or not check("P1 as found: the plain build, no password asked for and none stored, a card mounted",
                              state.get("mandatory") is False and state.get("required") is False
                              and state.get("password_set") is False and sd.get("state") == "mounted",
                              (state, sd.get("state"))):
        print("FULL RESET FAIL: the unit is not as this bench needs it (a bench that died: --restore-only)")
        con.close()
        sys.exit(1)
    status = dut.api("/api/status")
    info = dut.api("/api/info")
    ssid = "WiCAN_%s" % info.get("device_id")
    with open(ssid_file, "w", encoding="utf-8") as f:
        f.write(ssid)
    unexp0 = status.get("unexpected_resets")
    print("dut: %s id=%s boot_count=%s" % (status.get("version"), info.get("device_id"), status.get("boot_count")),
          flush=True)
    got = dut.api("/api/backup/copies/refresh", "POST", {})
    time.sleep(2)
    bs = dut.api("/api/backup/status")
    copies = bs.get("copies") or {}
    key0 = (bs.get("key") or {}).get("created")
    st, _, text = dut.req("/api/backup", timeout=60)
    ref = jbody(text)
    with open(doc_file, "w", encoding="utf-8") as f:
        f.write(text)                        # the way back; never printed (it holds the secrets)
    if not check("P2 the copies are fresh, one is on the card, the device has a backup key, and the as-found document "
                 "is kept beside the run",
                 "internal" in (got.get("written") or []) and bool((copies.get("sd") or {}).get("present"))
                 and bool(key0) and st == 200 and "settings" in (ref.get("parts") or {}),
                 {"written": got.get("written"), "sd": (copies.get("sd") or {}).get("present"), "key": key0,
                  "parts": sorted(ref.get("parts") or {})}):
        print("FULL RESET FAIL: no way back could be prepared; nothing was changed")
        con.close()
        sys.exit(1)

    get = lan_get(dut)
    before = {d: listing(get, d) for d in CARD_DIRS[:2]}
    with open(os.path.join(a.logdir, "card_before.json"), "w", encoding="utf-8") as f:
        json.dump(before, f, indent=1)       # what this run removes from the bench card, for the record
    print("the card before: %s (names and sizes in card_before.json; /sd/backups is not listed by the file routes)"
          % ", ".join("%s %s" % (d, "absent" if v is None else "%d entries, %d bytes in files"
                                 % (len(v), sum(x for x in v.values() if isinstance(x, int))))
                      for d, v in before.items()), flush=True)
    codes = put_lan(dut, GONE + KEEP)
    after_put = {d: listing(get, d) or {} for d in ("/sd/logs", "/sd/logs/f2_bench", "/sd/devlog", "/sd/f2_keep", "/sd")}
    check("P3 the marker files are on the card: three in the folders a full reset removes (one in a folder of its "
          "own), two of the owner's outside them",
          all(c == 200 for c in codes) and "f2_bench.csv" in after_put["/sd/logs"]
          and "2026-12-04.log" in after_put["/sd/logs/f2_bench"] and "f2_bench.log" in after_put["/sd/devlog"]
          and "mine.txt" in after_put["/sd/f2_keep"] and "f2_mine.txt" in after_put["/sd"], codes)

    psu = None
    try:
        # ---- N: what is refused ----
        print("== N: what is refused", flush=True)
        st1, _, t1 = dut.req("/api/settings/factory_reset", "POST", {"confirm": "factory-reset", "full": "yes"})
        st2, _, t2 = dut.req("/api/settings/factory_reset", "POST", {"full": True})
        time.sleep(3)
        still = listing(get, "/sd/logs") or {}
        check("N1 a full that is no boolean is 400 with its reason, a full without the word is 400, and nothing "
              "happened", st1 == 400 and "full is true or false" in t1 and st2 == 400 and "confirmation required" in t2
              and "f2_bench.csv" in still and dut.state().get("password_set") is False, (st1, t1[:60], st2, t2[:60]))

        # ---- X: the full reset ----
        print("== X: the full reset", flush=True)
        m = con.mark()
        st, _, text = dut.req("/api/settings/factory_reset", "POST", {"confirm": "factory-reset", "full": True},
                              timeout=60)
        check("X1 the full reset is taken: 200, a restart, full", st == 200 and jbody(text).get("reboot") is True
              and jbody(text).get("full") is True, (st, text[:80]))
        print("restart (the full factory reset)...", flush=True)
        first, done, files, boot, order = start_report(con, m)
        said = [ln for ln in con.since(m) if "factory reset, full: wiping" in ln]
        check("X2 the reset says on the console that the key goes and that the card's folders go at the restart",
              len(said) == 1 and "with the backup key" in said[0] and "go at the restart" in said[0], said[:1])

        # ---- B: the start behind it ----
        print("== B: the start behind it", flush=True)
        check("B1 the start says that it removes the card's folders, then that they are removed, then starts: at "
              "least the three marker files and the copy's", bool(first) and bool(done) and bool(boot)
              and order == ["start", "done", "boot"] and files >= 4, (order, files))
        if first and done and ms_of(first) is not None and ms_of(done) is not None:
            print("METRIC card_removal_ms=%d" % (ms_of(done) - ms_of(first)), flush=True)
            print("METRIC card_files_removed=%d" % files, flush=True)
        time.sleep(4)
        el = [ln for ln in con.since(m) if ELINE.search(ln)]
        check("B2 no E line in the reset and the start behind it", not el, el[:3])

        # ---- C: over the unit's own access point ----
        print("== C: the unit at its defaults, over its own access point", flush=True)
        ap = ap_of(a, ssid)

        def apget(path):
            return ap.req(path, timeout=30)

        logs, devlog, root = listing(apget, "/sd/logs"), listing(apget, "/sd/devlog"), listing(apget, "/sd") or {}
        check("C1 the marker files in the logger's and the device log's folders are gone",
              not any(n.startswith("f2_bench") for n in (logs or {})) and not any(n.startswith("f2_bench") for n in (devlog or {})),
              {"logs": logs, "devlog": devlog})
        kept = [ap.req("/api/fs/download?path=" + q(p), timeout=30) for p, _ in KEEP]
        check("C2 the owner's two files are on the card with their content", "f2_keep" in root and "f2_mine.txt" in root
              and all(c == 200 and t.encode() == KEEP_TEXT for c, t in kept), ([c for c, _ in kept], sorted(root)[:12]))
        code, text = ap.req("/api/security/log?class=change")
        sl = jbody(text)
        recs = sorted(sl.get("events") or [], key=lambda e: e.get("seq", 0))
        check("C3 the security log started over: number 1 is the factory reset, via http, `full, card erased`",
              code == 200 and bool(recs) and recs[0].get("seq") == 1 and recs[0].get("event") == "factory_reset"
              and recs[0].get("via") == "http" and recs[0].get("detail") == "full, card erased"
              and sl.get("bad_records") == 0, [(e.get("seq"), e.get("event"), e.get("via"), e.get("detail")) for e in recs[:3]])
        # the record is filed before the clock chip is read: it gets its time once the clock is known
        age = timed(sl, recs[0]) if recs else None
        check("C3b the record has its time, of this start", age is not None and 0 <= age < 300,
              {"age_s": age, "time": recs[0].get("time") if recs else None, "now": sl.get("now"), "clock_set": sl.get("clock_set")})
        time.sleep(22)                       # the copies' first pass, 20 s into the boot, makes a key when there is none
        key1 = (ap.get("/api/backup/status").get("key") or {})
        check("C4 the backup key is another one (or none yet), and it was not downloaded",
              key1.get("created") != key0 and key1.get("downloaded") is not True, (key0, key1))
        code, text = ap.req("/api/backup", timeout=60)
        wm = ((((jbody(text).get("parts") or {}).get("settings") or {}).get("wifi_manager") or {}).get("data") or {})
        auth = ap.get("/api/auth/state")
        check("C5 the unit is at its defaults: no network of the owner's stored, no admin password",
              code == 200 and wm.get("sta_ssid", "") == "" and auth.get("password_set") is False, (code, auth))
        # the unit's HTTPS certificate (a firmware of 2026-12-05 on): its key is
        # kept in the NVS that every factory reset erases, so the start behind
        # the reset makes a new pair. A fingerprint is no secret.
        fp0 = (state.get("https") or {}).get("fingerprint")
        if fp0:
            fp1 = (auth.get("https") or {}).get("fingerprint")
            made = re.search(r"it was (made new|read from the store): (\d+) of (\d+) bytes",
                             " ".join(con.cmd("http auth")))
            check("C6 the unit's HTTPS certificate is another one, made at the start behind the reset: the key "
                  "went with the reset", bool(fp1) and fp1 != fp0 and bool(made) and made.group(1) == "made new",
                  {"before": fp0[:23], "after": (fp1 or "")[:23], "console": made.group(0) if made else None})
            if made:
                print("METRIC certificate_made_stack_never_used_bytes=%s" % made.group(2), flush=True)
                check("C6b making the pair left 2 KB of its task's stack unused", int(made.group(2)) >= 2048,
                      (int(made.group(2)), int(made.group(3))))

        # ---- K: the note survives a power cut ----
        if a.no_powercut:
            print("== K: left out (--no-powercut)", flush=True)
        else:
            print("== K: the same with the power cut right behind the answer", flush=True)
            from bench_psu import open_psu   # late: --no-powercut needs no supply
            psu = open_psu(a.psu, verbose=False)
            codes = put_ap(ap, GONE2)
            there = (listing(apget, "/sd/logs") or {}, listing(apget, "/sd/devlog") or {})
            m = con.mark()
            code, text = ap.req("/api/settings/factory_reset", "POST", {"confirm": "factory-reset", "full": True},
                                timeout=60)
            off_s = psu.hold_off(3.0)
            m2 = con.mark()                  # what the console says from here on is after the cut
            leave(a, PROFILE)
            check("K1 new marker files, the full reset taken again, the power cut behind the answer",
                  all(c == 200 for c in codes) and "f2_bench2.csv" in there[0] and "f2_bench2.log" in there[1]
                  and code == 200, (codes, code, round(off_s, 1)))
            first, done, files, boot, order = start_report(con, m)
            time.sleep(3)
            late = any(re.search(SAID_DONE, ln) for ln in con.since(m2))
            print("METRIC power_off_s=%.1f" % off_s, flush=True)
            print("METRIC removal_after_the_cut=%d" % int(late), flush=True)
            # a cut in the middle of the removal shows the first line twice: the second start does it over
            check("K2 the card's folders are removed at a start behind the reset, to the end once: before the cut "
                  "or, from the note, after it", order.count("done") == 1 and files >= 2
                  and "start" in order[:order.index("done")], (order, files, "after the cut" if late else "before the cut"))
            ap = ap_of(a, ssid)
            logs, devlog = listing(apget, "/sd/logs"), listing(apget, "/sd/devlog")
            code, text = ap.req("/api/security/log?class=change")
            sl = jbody(text)
            recs = sorted(sl.get("events") or [], key=lambda e: e.get("seq", 0))
            told = [(e.get("event"), e.get("via"), e.get("detail")) for e in recs if e.get("event") == "factory_reset"]
            ages = [timed(sl, e) for e in recs if e.get("event") == "factory_reset"]
            check("K3 the second set of marker files is gone, the owner's files are still there, and the log has the "
                  "reset once with `full, card erased`",
                  not any(n.startswith("f2_bench") for n in (logs or {}))
                  and not any(n.startswith("f2_bench") for n in (devlog or {}))
                  and all(ap.req("/api/fs/download?path=" + q(p), timeout=30)[0] == 200 for p, _ in KEEP)
                  and len(told) == 1 and told[0][1] in ("http", "device") and told[0][2] == "full, card erased", told)
            # a start behind a power cut begins with no clock at all: the chip is read a moment later
            check("K3b the record has its time although the start behind the cut began without a clock",
                  len(ages) == 1 and ages[0] is not None and 0 <= ages[0] < 300, ages)
            m = con.mark()
            ap.req("/api/restart", "POST", {}, timeout=20)
            leave(a, PROFILE)
            boot = con.wait(BOOT, 120, m)
            again = [ln for ln in con.since(m) if "factory reset, full" in ln]
            check("K4 the note is gone: the next start removes nothing", bool(boot) and not again, again[:2])

        # ---- R: the way back ----
        print("== R: the way back", flush=True)
        parts = restore(a, dut, ssid)
        check("R1 every part is restored from the as-found document, and the unit is back on the bench network",
              parts is not True and "settings" in parts, parts)
    except Exception as e:
        check("the legs ran to the end", False, "%s: %s" % (type(e).__name__, e))
    finally:
        print("== the way back", flush=True)
        if psu is not None:
            try:
                psu.close()
            except Exception:
                pass
        try:
            restore(a, dut, ssid)
            leave(a, PROFILE)
            state = dut.state()
            check("R2 the unit is on the bench network, no password stored and none asked for",
                  state.get("password_set") is False and state.get("required") is False, state)
            time.sleep(4)
            st, _, text = dut.req("/api/backup", timeout=60)
            now = jbody(text)
            diffs = {n: part_diff(n, (now.get("parts") or {}).get(n), (ref.get("parts") or {}).get(n))
                     for n in FILE_PARTS
                     if not part_equal(n, (now.get("parts") or {}).get(n), (ref.get("parts") or {}).get(n))}
            check("R3 every part (the settings with their secrets, the vehicles, the databases, the scripts, the "
                  "dashboard) is as found", st == 200 and not diffs, diffs)
            tidy = [dut.req("/api/fs/file?path=" + q(p), "DELETE")[0] for p in ("/sd/f2_keep/mine.txt", "/sd/f2_keep",
                                                                                "/sd/f2_mine.txt")]
            root = listing(get, "/sd") or {}
            check("R4 the owner's files, which the resets left, are tidied away", all(c == 200 for c in tidy)
                  and "f2_keep" not in root and "f2_mine.txt" not in root, tidy)
            time.sleep(25)
            dut.api("/api/backup/copies/refresh", "POST", {})
            time.sleep(3)
            cs = dut.api("/api/backup/status").get("copies") or {}
            check("R5 a copy is on the card again and nothing is held", bool((cs.get("sd") or {}).get("present"))
                  and (cs.get("sd") or {}).get("held") is False and (cs.get("internal") or {}).get("held") is False,
                  {k: v for k, v in cs.items() if isinstance(v, dict)})
            status = dut.api("/api/status")
            check("R6 no reset of its own", status.get("unexpected_resets") in (0, unexp0),
                  {"unexpected": (unexp0, status.get("unexpected_resets")), "boot_count": status.get("boot_count")})
        except Exception as e:
            check("the way back ran to the end", False, "%s: %s (run again with --restore-only)" % (type(e).__name__, e))
        finally:
            leave(a, PROFILE)
        lines = con.since(0)
        crash = [ln for ln in lines if CRASH.search(ln)]
        elines = [ln for ln in lines if ELINE.search(ln)]
        check("R7 the console over the whole run: no crash line, no E line (%d lines, %d starts)"
              % (len(lines), len([ln for ln in lines if BOOT in ln])), not crash and not elines, (crash[:2], elines[:3]))
        con.close()

    print("%d checks, %d failed, %.0f s" % (len(hab.passes) + len(hab.fails), len(hab.fails), time.time() - t0), flush=True)
    if hab.fails:
        print("FULL RESET FAIL: " + ", ".join(hab.fails))
        sys.exit(1)
    print("FULL RESET PASS")


if __name__ == "__main__":
    main()
