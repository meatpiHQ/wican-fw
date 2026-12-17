#!/usr/bin/env python3
"""A reply longer than 32 frames  ->  AUTOPID LONG REPLY PASS / FAIL

GitHub issue #1114 (2026-12-01, a Nissan Ariya): a body control module keeps
its door and lock log as ONE ReadDataByIdentifier record of 483 bytes, 70
frames. A row read the first 256 bytes of a reply (32 frames of 8) and
dropped the rest without a word: three fixed sizes on the reply's way (2048
characters of chip text, 64 lines, 256 bytes for the expressions), none of
which reported anything. The row counted as a good poll, the parameters in
the first 32 frames had values and the others never got one.

Since 2026-12-02 a row reads 160 frames (6144 characters, 160 lines, 1280
bytes), and a reply beyond that is REPORTED: the values in front of the cut
are published as before, `POST /api/autopid/test` answers `"cut": true` with
a `note`, the poller counts it (`stats.replies_cut`, `replies_cut_row` and
`replies_cut_note` on `GET /api/autopid`) and names the row once in the log
(a W line).

Two more things of that day. The whole reply had to arrive within the 1.5 s
a request waited, although the OBD chip ends a reply by itself (`ATST` is its
wait for the NEXT frame): 70 frames with 25 ms between them, 1.8 s on the
wire, failed as `request failed/timeout`. A request now waits while the chip
keeps printing (1.5 s of silence, ten seconds in all). And a reply the chip
ended early (the ECU paused longer than the chip waits) reached a row as a
short reply with no word about it: it is reported like a cut one, with how
many of the announced bytes came.

One ECU is played on the PCAN (`actors/pcan_profile_ecu.py`, real ISO
15765-2 with flow control) on 745 / 765 and on 18DA40F1 / 18DAF140. Its
records are `62 <did>` and time stamps of four bytes, one hour apart:
  22 0123   483 bytes,  70 frames   the report's record
  22 0125  1119 bytes, 160 frames   what a row reads to
  22 0124  1126 bytes, 161 frames   one frame more
  22 0126  1500 bytes, 215 frames   far beyond (asked on the 29-bit ids)
  22 0127    34 bytes,   5 frames   a short one, for the reply that ends early

Legs:
  L0 preflight: the device answers, no app or diagnostic tool holds the
     chip, the table is saved, nobody but the played ECU answers 22 0123 on
     745 (a shot with no ECU played reads NO DATA).
  L1 the report: 70 frames through the test route, three shots: every frame
     asked for gives its value (0, 1, 31, 32, 63, 64 and the last ones),
     all 70 lines in the chip's text, 560 bytes for the expressions, `cut`
     false.
  L2 the same record on 29-bit ids (the chip prints four id bytes a line).
  L3 what a row reads to: 160 frames whole, 1280 bytes, `cut` false.
  L4 beyond it: 161 frames, and 215 frames on 29-bit ids: `cut` true with
     the sentence, every frame up to the 160th still good, the 161st none.
  L5 the poller, --watch seconds: a row on the 70-frame record publishes
     every parameter, behind frame 31 too; a row on the 161-frame record
     publishes the ones in front of the cut and never the one behind it, is
     counted in `replies_cut` and named by `replies_cut_row`, and the log
     names it ONCE however often it was polled. No poll fails, no E line.
  L6 a slow ECU: the 70 frames with 25 ms between them (1.8 s on the wire)
     are read whole through the test route, `cut` false.
  L7 a reply that ended early: the ECU pauses 300 ms between its frames and
     the row tells the chip to wait 100 ms (`ATAT0;ATST19` in its init), so
     the chip ends the reply behind the second frame. The test route says
     `cut` and `the reply ended early: 13 of 34 bytes came (...)`, the two
     frames that came give their values; the same record by a row without
     those words is whole again (they were undone); the poller publishes the
     frame that came, counts the reply, names the row and the reason, and
     the log names the row once.
  L8 restore: the table as found, `0100` answered by the simulator.

usage: autopid_long_reply_bench.py [--dut localhost:18081]
          [--pcan PCAN_USBBUS1] [--watch 45] [--out DIR]
  Runs on the PC (python-can + PCAN); the DUT through an ssh tunnel
  (`ssh -N -L 18081:<dut>:80 rpi001`) or by address.
Needs: the main firmware on the DUT on the bench AP, the PCAN on the DUT's
bus, ECU sim v2 on the bus (the ACK source and the standard rows' ECU), the
supply above the sleep voltage. ~2 min, no restart, no setting changed (rows
added to the table and taken out). `replies_cut` counts since boot: it stays
where the poll legs left it.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import chip_free  # noqa: E402

ACTOR = os.path.join(HERE, "..", "actors", "pcan_profile_ecu.py")
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
ID11 = {"req": 0x745, "resp": 0x765,
        "init": "ATSP6;ATSH745;ATFCSH745;ATFCSD300000;ATFCSM1;ATCRA765;"}
ID29 = {"req": 0x18DA40F1, "resp": 0x18DAF140,
        "init": "ATSP7;ATCP18;ATSHDA40F1;ATFCSH18DA40F1;ATFCSD300000;"
                "ATFCSM1;ATCRA18DAF140;"}
REC = {"0123": 483, "0125": 1119, "0124": 1126, "0126": 1500, "0127": 34}
READS_FRAMES = 160              # AP_MAX_LINES; AP_FRAMES_MAX is 8 times it
# a row that tells the chip to wait 100 ms for the next frame and no longer
# (adaptive timing off, ATST19): an ECU that pauses 300 ms loses its reply
# behind the second frame, every time
INIT_EARLY = ID11["init"] + "ATAT0;ATST19;"
EARLY = ("the reply ended early: 13 of 34 bytes came (the next frame did not "
         "come within the OBD chip's wait: ATST in the row's init sets it, "
         "ATAT0 keeps it from shrinking)")
ROW_EARLY = "LONG_REPLY_EARLY"
SENTENCE = ("the reply is longer than a row reads (1280 bytes, 160 frames of "
            "8): what is behind B1279 is not read")
ROW_WHOLE = "LONG_REPLY_WHOLE"
ROW_CUT = "LONG_REPLY_CUT"


def http(base, method, path, body=None, timeout=40):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except (urllib.error.URLError, OSError, ValueError) as e:
        return 0, str(e)


def get_json(base, path):
    st, body = http(base, "GET", path)
    try:
        return st, json.loads(body)
    except ValueError:
        return st, None


class Checks:
    def __init__(self):
        self.rows = []

    def add(self, name, ok, detail=""):
        self.rows.append((name, bool(ok), detail))
        print("  [%s] %s%s" % ("ok" if ok else "FAIL", name,
                               (": " + detail) if detail else ""), flush=True)
        return bool(ok)

    def failed(self):
        return [n for n, ok, _ in self.rows if not ok]


def record(did, total):
    """The reply payload: 62 <did> + time stamps of four bytes, one hour
    apart, cut to @p total bytes."""
    out = bytearray(bytes([0x62]) + bytes.fromhex(did))
    i = 0
    while len(out) < total:
        out += (1700000000 + 3600 * i).to_bytes(4, "big")
        i += 1
    return bytes(out[:total])


def frames_view(payload):
    """The frames the ECU sends for @p payload, each padded to 8 bytes with
    0x00 as the actor pads: what the chip prints behind the id, headers on."""
    n = len(payload)
    fr = [bytes([0x10 | (n >> 8), n & 0xFF]) + payload[:6]]
    rest, sn = payload[6:], 1
    while rest:
        cf = bytes([0x20 | (sn & 0x0F)]) + rest[:7]
        fr.append(cf + b"\x00" * (8 - len(cf)))
        rest, sn = rest[7:], sn + 1
    return fr


FRAMES = {did: frames_view(record(did, n)) for did, n in REC.items()}


def probe(did, f):
    """An expression over frame @p f (0-based) of the record @p did, and the
    value it must give."""
    fr = FRAMES[did]
    if f == 0:
        return "[B2:B4]", int.from_bytes(fr[0][2:5], "big")
    a = 8 * f + 1
    return "[B%d:B%d]" % (a, a + 3), int.from_bytes(fr[f][1:5], "big")


class Actor:
    """pcan_profile_ecu.py with every record on both id pairs, and
    @p gap_ms between the frames of a reply."""

    def __init__(self, pcan, out, gap_ms=1, tag="ecu"):
        script = os.path.join(out, tag + ".json")
        responses = {"22" + d: record(d, n).hex() for d, n in REC.items()}
        with open(script, "w") as f:
            json.dump({"ecus": [{"req_id": hex(i["req"]),
                                 "resp_id": hex(i["resp"]),
                                 "fc_from": hex(i["req"]),
                                 "responses": responses}
                                for i in (ID11, ID29)],
                       "broadcasts": [], "cf_gap_ms": gap_ms}, f)
        self.log = open(os.path.join(out, tag + ".log"), "w")
        self.lines = []
        self.p = subprocess.Popen(
            [sys.executable, "-u", ACTOR, script, "900", "--pcan", pcan],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.t = threading.Thread(target=self._read, daemon=True)
        self.t.start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.append(line.rstrip())
            self.log.write(line)
            self.log.flush()

    def up(self):
        time.sleep(2.0)
        return self.p.poll() is None

    def count(self, key, did=None):
        return sum(1 for ln in self.lines if ln.startswith(key) and
                   (did is None or ln.rstrip().endswith("22" + did)))

    def stop(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()
        self.log.close()
        time.sleep(0.8)         # the PCAN channel free for the next one


def shot(base, did, ids, frames_asked, init=None):
    """One shot of the test route for the record @p did; returns the status,
    the answer and, per frame asked, the value against the one it must be."""
    picks = [(f, probe(did, f)) for f in frames_asked]
    st, text = http(base, "POST", "/api/autopid/test",
                    {"cmd": "22" + did, "type": "custom",
                     "init": init or ids["init"],
                     "expressions": [e for _, (e, _) in picks]}, timeout=60)
    try:
        t = json.loads(text)
    except ValueError:
        t = {"error": text[:160]}
    vals = t.get("values") or []
    good, none, wrong = [], [], []
    for (f, (_, want)), v in zip(picks, vals + [None] * len(picks)):
        if v is None:
            none.append(f)
        elif int(v) == want:
            good.append(f)
        else:
            wrong.append((f, int(v), want))
    raw = str(t.get("raw", ""))
    return st, t, {
        "good": good, "none": none, "wrong": wrong,
        "lines": len([x for x in raw.replace("\n", "\r").split("\r")
                      if x.strip()]),
        "bytes": len(str(t.get("payload", "")).replace("...", "").split())}


def says(st, t, r):
    return ("http %s ok=%s cut=%s %.0f ms, %d lines, %d bytes, values for "
            "frames %s, none for %s%s%s"
            % (st, t.get("ok"), t.get("cut"), t.get("elapsed_ms", 0),
               r["lines"], r["bytes"], r["good"] or "-", r["none"] or "-",
               (", WRONG %s" % r["wrong"]) if r["wrong"] else "",
               (", error=%r" % t.get("error")) if t.get("error") else ""))


def error_lines(ring):
    """The E lines of AutoPID and of the chip driver in a log ring's text
    (the ring keeps colour codes; a rig without its broker fills the log
    with the MQTT client's own E lines, which are not this bench's)."""
    plain = re.sub(r"\x1b\[[0-9;]*m", "", ring)
    return set(ln.strip() for ln in plain.splitlines()
               if re.search(r"\bE \(\d+\) (autopid|obd_chip)\w*:", ln))


def failed_polls(s1, s2):
    """The polls that failed between two reads of the stats, as (its own,
    all, late readings). A watch here starts with a PUT of the tables, and
    since 2026-12-11 the answer of a row that was out at that moment is left
    out of the store: it counts in `polls_failed`, one per change at most,
    with `stats.late_readings` beside it (the autopid README, "A reading
    asked from the tables before"). That one is not a poll of the row under
    test and is taken off; a firmware without the counter gives none."""
    failed = s2.get("polls_failed", 0) - s1.get("polls_failed", 0)
    late = s2.get("late_readings", 0) - s1.get("late_readings", 0)
    return failed - (1 if failed > 0 and late > 0 else 0), failed, late


def main():
    args = sys.argv[1:]
    opt = lambda k, d=None: args[args.index(k) + 1] if k in args else d
    if "-h" in args or "--help" in args:
        print(__doc__)
        return 2
    dut = opt("--dut", "localhost:18081")
    base = "http://" + dut.rstrip("/")
    pcan = opt("--pcan", os.environ.get("WICAN_PCAN_DUT", "PCAN_USBBUS1"))
    watch_s = float(opt("--watch", 45))
    ts = time.strftime("%Y%m%d_%H%M%S")
    out = opt("--out", os.path.join(REPO, "test-reports", "logs",
                                    "autopid_long_reply_" + ts))
    os.makedirs(out, exist_ok=True)
    print("AUTOPID LONG REPLY bench: dut=%s pcan=%s watch=%.0f s out=%s"
          % (dut, pcan, watch_s, out), flush=True)
    c = Checks()
    actor = None
    saved = None
    table_changed = False

    try:
        # ---- L0 preflight ------------------------------------------------
        print("L0 preflight")
        st, info = None, None
        t_end = time.time() + 40    # the tunnel may not stand yet
        while time.time() < t_end:
            st, info = get_json(base, "/api/info")
            if st == 200 and info:
                break
            time.sleep(2.0)
        if not c.add("dut answers", st == 200 and info,
                     "%s %s %s" % (st, (info or {}).get("fw_version"),
                                   (info or {}).get("fw_build"))):
            raise SystemExit(1)
        waited = chip_free.wait(dut)
        st, ap = get_json(base, "/api/autopid")
        stats = (ap or {}).get("stats", {})
        c.add("no app or diagnostic hold on the chip",
              waited is not None and not stats.get("paused_client") and
              not stats.get("paused_diag"),
              json.dumps({k: stats.get(k) for k in
                          ("running", "paused_client", "paused_diag",
                           "paused_voltage", "paused_bus")}))
        st, saved = get_json(base, "/api/autopid/config")
        names = [p.get("name") for p in (saved or {}).get("pids", [])]
        c.add("table saved", st == 200 and saved is not None and
              not any(x in names for x in (ROW_WHOLE, ROW_CUT, ROW_EARLY)),
              "%d pids, %d filters" % (len(names),
                                       len((saved or {}).get("filters", []))))
        with open(os.path.join(out, "saved_config.json"), "w") as f:
            json.dump(saved, f)
        st, t, r = shot(base, "0123", ID11, [0])
        c.add("nobody but the played ECU answers 22 0123 on 745",
              st == 200 and "NO DATA" in str(t.get("raw", "")) and
              not r["good"], "%s raw=%r" % (st, str(t.get("raw", ""))[:40]))
        if c.failed():
            raise SystemExit(1)
        actor = Actor(pcan, out)
        c.add("the ECU is played on the PCAN (745 / 765 and 18DA40F1 / "
              "18DAF140)", actor.up())

        # ---- L1 the report -----------------------------------------------
        print("L1 the report: 483 bytes, 70 frames")
        want = [0, 1, 10, 20, 31, 32, 40, 50, 62, 63, 64, 66, 68, 69]
        for i in range(3):
            st, t, r = shot(base, "0123", ID11, want)
            c.add("shot %d: every frame asked for gives its value" % (i + 1),
                  st == 200 and t.get("ok") and r["good"] == want and
                  not r["wrong"], says(st, t, r))
            if i == 0:
                c.add("the answer carries `cut`, and it is false",
                      t.get("cut") is False and "note" not in t,
                      "cut=%r note=%r (a firmware without the fix has no "
                      "`cut`)" % (t.get("cut"), t.get("note")))
                c.add("all 70 lines in the chip's text, 560 bytes for the "
                      "expressions", r["lines"] == 70 and r["bytes"] == 560,
                      "%d lines, %d bytes" % (r["lines"], r["bytes"]))
            time.sleep(0.4)

        # ---- L2 29-bit ids -----------------------------------------------
        print("L2 the same record on 29-bit ids")
        st, t, r = shot(base, "0123", ID29, want)
        c.add("29-bit ids: every frame asked for gives its value, `cut` false",
              st == 200 and t.get("ok") and r["good"] == want and
              t.get("cut") is False and r["lines"] == 70 and
              r["bytes"] == 560, says(st, t, r))

        # ---- L3 what a row reads to --------------------------------------
        print("L3 what a row reads to: 1119 bytes, 160 frames")
        want = [0, 1, 31, 32, 63, 64, 100, 158, 159]
        st, t, r = shot(base, "0125", ID11, want)
        c.add("160 frames whole: every frame asked for, `cut` false",
              st == 200 and t.get("ok") and r["good"] == want and
              t.get("cut") is False and "note" not in t, says(st, t, r))
        c.add("160 lines in the chip's text, 1280 bytes for the expressions",
              r["lines"] == 160 and r["bytes"] == 1280,
              "%d lines, %d bytes" % (r["lines"], r["bytes"]))

        # ---- L4 beyond it ------------------------------------------------
        print("L4 beyond it: 161 frames, and 215 frames on 29-bit ids")
        want = [0, 1, 31, 32, 100, 159]
        st, t, r = shot(base, "0124", ID11, want + [160])
        c.add("161 frames: `cut` true, and the sentence says why",
              st == 200 and t.get("ok") and t.get("cut") is True and
              t.get("note") == SENTENCE,
              "cut=%r note=%r" % (t.get("cut"), t.get("note")))
        c.add("161 frames: every frame up to the 160th good, the 161st none",
              r["good"] == want and r["none"] == [160] and not r["wrong"],
              says(st, t, r))
        st, t, r = shot(base, "0126", ID29, want + [160, 200])
        c.add("215 frames on 29-bit ids: `cut` true with the sentence, the "
              "front good, nothing wrong behind it",
              st == 200 and t.get("ok") and t.get("cut") is True and
              t.get("note") == SENTENCE and r["good"] == want and
              r["none"] == [160, 200] and not r["wrong"], says(st, t, r))
        c.add("the played ECU answered every request whole",
              actor.count("REQ") == 7 and
              sum(1 for ln in actor.lines if " done (" in ln) == 7,
              "requests %d, replies done %d, flow controls %d"
              % (actor.count("REQ"),
                 sum(1 for ln in actor.lines if " done (" in ln),
                 actor.count("FC ")))

        # ---- L5 the poller -----------------------------------------------
        print("L5 the poller, %.0f s" % watch_s)
        whole = [1, 31, 32, 63, 64, 68]
        cutf = [1, 159, 160]
        cfg = json.loads(json.dumps(saved))
        group = (cfg.get("groups") or [{}])[0].get("name") or "default"

        def row(name, did, frames_asked):
            return {"cmd": "22" + did, "group": group, "init": ID11["init"],
                    "name": name, "period_ms": 1000, "type": "custom",
                    "parameters": [{"expression": probe(did, f)[0],
                                    "unit": "s", "name": "%s_F%03d" % (name, f)}
                                   for f in frames_asked]}

        cfg.setdefault("pids", []).append(row(ROW_WHOLE, "0123", whole))
        cfg["pids"].append(row(ROW_CUT, "0124", cutf))
        st, ap1 = get_json(base, "/api/autopid")
        s1 = (ap1 or {}).get("stats", {})
        st, ring1 = http(base, "GET", "/api/logs/ring")
        named1 = len(re.findall(re.escape(ROW_CUT) + ": the reply is longer",
                                ring1))
        asked1 = actor.count("REQ", "0124")
        table_changed = True    # before the write: the restore must run
        st, body = http(base, "PUT", "/api/autopid/config", cfg)
        c.add("two rows put into the table", st == 200,
              "%s %s" % (st, body.strip()[:80]))
        seen = {}
        t_end = time.time() + watch_s
        while time.time() < t_end:
            st, ap = get_json(base, "/api/autopid")
            for p in (ap or {}).get("params", []):
                if str(p.get("name", "")).startswith("LONG_REPLY_") and \
                        p.get("value") is not None:
                    seen.setdefault(p["name"], {})[p.get("ts_us")] = \
                        int(p["value"])
            time.sleep(1.0)
        st, ap2 = get_json(base, "/api/autopid")
        s2 = (ap2 or {}).get("stats", {})

        def published(name, did, f):
            got = seen.get("%s_F%03d" % (name, f), {})
            return len(got), sorted(set(got.values())), probe(did, f)[1]

        bad = []
        for f in whole:
            n, vals, w = published(ROW_WHOLE, "0123", f)
            if n < 3 or vals != [w]:
                bad.append("F%03d: %d readings %s, want %d" % (f, n, vals, w))
        c.add("the 70-frame row publishes every parameter, behind frame 31 "
              "too", not bad, "; ".join(bad) or
              "frames %s, %d readings each at least"
              % (whole, min(published(ROW_WHOLE, "0123", f)[0]
                            for f in whole)))
        bad = []
        for f in (1, 159):
            n, vals, w = published(ROW_CUT, "0124", f)
            if n < 3 or vals != [w]:
                bad.append("F%03d: %d readings %s, want %d" % (f, n, vals, w))
        c.add("the 161-frame row publishes what is in front of the cut",
              not bad, "; ".join(bad) or "frames 1 and 159")
        c.add("and never what is behind it",
              published(ROW_CUT, "0124", 160)[0] == 0,
              "%d readings" % published(ROW_CUT, "0124", 160)[0])
        d_cut = s2.get("replies_cut", 0) - s1.get("replies_cut", 0) \
            if "replies_cut" in s2 else None
        asked = actor.count("REQ", "0124") - asked1
        c.add("every cut reply is counted (`stats.replies_cut`)",
              d_cut is not None and d_cut >= 3 and abs(d_cut - asked) <= 1,
              "replies_cut +%s, the poller asked the ECU for the long record "
              "%d times in the watch" % (d_cut, asked))
        c.add("and the row is named (`stats.replies_cut_row`)",
              s2.get("replies_cut_row") == ROW_CUT,
              "%r" % s2.get("replies_cut_row"))
        st, ring2 = http(base, "GET", "/api/logs/ring")
        with open(os.path.join(out, "log_ring.txt"), "w", encoding="utf-8",
                  errors="replace") as f:
            f.write(ring2)
        named = len(re.findall(re.escape(ROW_CUT) + ": the reply is longer",
                               ring2)) - named1
        line = next((re.sub(r"\x1b\[[0-9;]*m", "", ln)
                     for ln in ring2.splitlines()
                     if ROW_CUT + ": the reply is longer" in ln), "")
        c.add("the log names the row once, with the sentence, as a warning",
              named == 1 and SENTENCE in line and
              re.search(r"\bW \(\d+\) autopid:", line) is not None,
              "%d line(s): %s" % (named, line.strip()[-150:]))
        c.add("the 70-frame row is not named",
              ROW_WHOLE + ": the reply is longer" not in ring2)
        own, failed, late = failed_polls(s1, s2)
        c.add("no poll failed in the watch",
              own == 0 and
              s2.get("polls_ok", 0) - s1.get("polls_ok", 0) > 0,
              "polls_ok +%s, polls_failed +%s, late_readings +%s (the poll "
              "that was out when the tables were put is not counted)"
              % (s2.get("polls_ok", 0) - s1.get("polls_ok", 0), failed, late))
        new_errs = sorted(error_lines(ring2) - error_lines(ring1))
        c.add("no E line of AutoPID or of the chip driver in the watch",
              not new_errs, "; ".join(x[-110:] for x in new_errs[:3]))
        c.add("the status says how the last one came short "
              "(`stats.replies_cut_note`)",
              s2.get("replies_cut_note") == SENTENCE,
              "%r" % s2.get("replies_cut_note"))
        st, body = http(base, "PUT", "/api/autopid/config", saved)
        st2, now = get_json(base, "/api/autopid/config")
        c.add("the two rows out of the table again",
              st == 200 and now == saved, "%s %s" % (st, body.strip()[:60]))
        table_changed = not (st == 200 and now == saved)

        # ---- L6 a slow ECU -----------------------------------------------
        print("L6 a slow ECU: the 70 frames with 25 ms between them")
        actor.stop()
        actor = Actor(pcan, out, gap_ms=25, tag="ecu_slow")
        c.add("the ECU is played with 25 ms between its frames", actor.up())
        want = [0, 1, 31, 32, 68, 69]
        st, t, r = shot(base, "0123", ID11, want)
        c.add("a reply that takes longer than 1.5 s is read whole",
              st == 200 and t.get("ok") and r["good"] == want and
              t.get("cut") is False and r["lines"] == 70 and
              1500 < t.get("elapsed_ms", 0) < 3500, says(st, t, r))

        # ---- L7 a reply that ended early ---------------------------------
        print("L7 a reply the chip ends early: 300 ms between the ECU's "
              "frames, a row that lets the chip wait 100 ms (ATAT0;ATST19)")
        actor.stop()
        actor = Actor(pcan, out, gap_ms=300, tag="ecu_pause")
        c.add("the ECU is played with 300 ms between its frames", actor.up())
        st, t, r = shot(base, "0127", ID11, [0, 1, 2, 3], init=INIT_EARLY)
        c.add("the test route says `cut` and that the reply ended early",
              st == 200 and t.get("ok") and t.get("cut") is True and
              t.get("note") == EARLY,
              "cut=%r note=%r" % (t.get("cut"), t.get("note")))
        c.add("the two frames that came give their values, the others none",
              r["good"] == [0, 1] and r["none"] == [2, 3] and not r["wrong"]
              and r["lines"] == 2, says(st, t, r))
        time.sleep(1.5)         # the ECU's last frames off the bus
        st, t, r = shot(base, "0127", ID11, [0, 1, 2, 3, 4])
        c.add("the same record by a row that leaves the chip its own wait: "
              "whole (the row's ATAT0 and ATST19 were undone)",
              st == 200 and t.get("ok") and t.get("cut") is False and
              r["good"] == [0, 1, 2, 3, 4], says(st, t, r))
        time.sleep(1.5)
        cfg = json.loads(json.dumps(saved))
        early_row = row(ROW_EARLY, "0127", [1, 3])
        early_row["init"] = INIT_EARLY
        cfg.setdefault("pids", []).append(early_row)
        st, ap1 = get_json(base, "/api/autopid")
        s1 = (ap1 or {}).get("stats", {})
        st, ring1 = http(base, "GET", "/api/logs/ring")
        named1 = len(re.findall(re.escape(ROW_EARLY) + ": the reply ended",
                                ring1))
        table_changed = True    # before the write: the restore must run
        st, body = http(base, "PUT", "/api/autopid/config", cfg)
        c.add("a row that reads it so put into the table", st == 200,
              "%s %s" % (st, body.strip()[:80]))
        seen = {}
        t_end = time.time() + 36     # three rounds of a 30-row table
        while time.time() < t_end:
            st, ap = get_json(base, "/api/autopid")
            for p in (ap or {}).get("params", []):
                if str(p.get("name", "")).startswith(ROW_EARLY) and \
                        p.get("value") is not None:
                    seen.setdefault(p["name"], {})[p.get("ts_us")] = \
                        int(p["value"])
            time.sleep(1.0)
        st, ap2 = get_json(base, "/api/autopid")
        s2 = (ap2 or {}).get("stats", {})
        n1, vals1, w1 = published(ROW_EARLY, "0127", 1)
        c.add("the poller publishes the frame that came, never the one that "
              "did not", n1 >= 2 and vals1 == [w1] and
              published(ROW_EARLY, "0127", 3)[0] == 0,
              "frame 1: %d readings %s, frame 3: %d readings"
              % (n1, vals1, published(ROW_EARLY, "0127", 3)[0]))
        d_cut = s2.get("replies_cut", 0) - s1.get("replies_cut", 0)
        c.add("counts each such reply, names the row and says why",
              d_cut >= 2 and s2.get("replies_cut_row") == ROW_EARLY and
              s2.get("replies_cut_note") == EARLY,
              "replies_cut +%s, row %r, note %r"
              % (d_cut, s2.get("replies_cut_row"),
                 str(s2.get("replies_cut_note"))[:44]))
        st, ring2 = http(base, "GET", "/api/logs/ring")
        with open(os.path.join(out, "log_ring_early.txt"), "w",
                  encoding="utf-8", errors="replace") as f:
            f.write(ring2)
        named = len(re.findall(re.escape(ROW_EARLY) + ": the reply ended",
                               ring2)) - named1
        line = next((re.sub(r"\x1b\[[0-9;]*m", "", ln)
                     for ln in ring2.splitlines()
                     if ROW_EARLY + ": the reply ended" in ln), "")
        c.add("the log names the row once, with that sentence, as a warning",
              named == 1 and EARLY in line and
              re.search(r"\bW \(\d+\) autopid:", line) is not None,
              "%d line(s): %s" % (named, line.strip()[-120:]))
        new_errs = sorted(error_lines(ring2) - error_lines(ring1))
        own, failed, late = failed_polls(s1, s2)
        c.add("no poll failed and no E line beside such a row",
              own == 0 and
              s2.get("polls_ok", 0) - s1.get("polls_ok", 0) > 0 and
              not new_errs,
              "polls_ok +%s, polls_failed +%s, late_readings +%s%s"
              % (s2.get("polls_ok", 0) - s1.get("polls_ok", 0), failed, late,
                 "; " + new_errs[0][-90:] if new_errs else ""))
    finally:
        # ---- L8 restore ---------------------------------------------------
        print("L8 restore")
        if actor is not None:
            actor.stop()
        if table_changed and saved is not None:
            st, body = http(base, "PUT", "/api/autopid/config", saved)
            st2, now = get_json(base, "/api/autopid/config")
            c.add("the table as found", st == 200 and now == saved,
                  "%s %s; %d pids" % (st, body.strip()[:60],
                                      len((now or {}).get("pids", []))))
        if saved is not None:
            time.sleep(1.0)
            st, text = http(base, "POST", "/api/autopid/test",
                            {"cmd": "0100"}, timeout=40)
            try:
                raw = " ".join(str(json.loads(text).get("raw", "")).split())
            except ValueError:
                raw = text[:60]
            c.add("the chip is back on the baseline (0100 answered by the "
                  "simulator)", st == 200 and
                  "064100" in raw.replace(" ", ""), "raw=%r" % raw[:40])

    failed = c.failed()
    print("checks: %d, failed: %d" % (len(c.rows), len(failed)))
    if failed:
        print("AUTOPID LONG REPLY FAIL: " + "; ".join(failed))
        return 1
    print("AUTOPID LONG REPLY PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
