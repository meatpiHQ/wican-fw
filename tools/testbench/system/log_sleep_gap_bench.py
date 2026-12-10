#!/usr/bin/env python3
"""The data logger and a sleep (issue #1128, 2026-12-10): the bench.

The report: a WiCAN PRO whose rules log the 12 V battery every 5 s, also while
the unit sleeps. Nobody had meant the unit to log asleep: the writer is
stopped at the sleep entry, but between two naps of a sleep whatever is ready
runs for a moment, a rule that writes a row among it, and such rows queued
behind the stopped writer until the boot after the wake wrote them. The queue
holds 2048 rows and drops its oldest: a sleep of 13 hours came back with its
last 2.8 hours, `dropped` 0 on `GET /api/logger`, nothing in the file where
9,000 rows were missing, and in one of two such sleeps without the row a rule
writes at `sleep.state` = `sleeping`.

The claim since (Ali, 2026-12-10: the unit does not log while it sleeps):

  - the sleep entry closes the logger's intake, then stops the writer, and the
    stop writes what is queued: the rows from before the sleep are on the card
    when the unit goes down, the row of `sleeping` among them (it is published
    before the entry sequence in every path);
  - no row is taken while the unit sleeps: the file holds no row stamped
    inside a sleep, also not the row of `wake_pending` (that state is reached
    asleep), and the rows go on with the boot after the wake;
  - a queue that overflows awake (a card that is away, the logger paused) is
    no longer silent: the count of the boot before is on `/api/logger` after
    a restart (`dropped_last_boot`) and in the log, and the file holds one
    row `logger.dropped` = the number of rows missing, in front of the first
    row that was kept.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP through an
ssh tunnel, `--dut localhost:18081`; test.ps1 opens it), an SD card in the
slot, the unit on the simulator's supply (lib/bench_psu.py). No car, no PCAN.
The rows come from rules: a 1 s timer and RULES rules that each write one row
per tick, and one rule that writes `sleep.<state>` at every `sleep.state`
event, the reporter's own. Awake that is RULES rows a second. Asleep the
rules got a few milliseconds between two naps: before the change that was
about 1.6 rows a second into the queue (measured 2026-12-10). Since the
rules-asleep change of the same day a rule runs asleep only with its own
switch (`asleep`), which none of this bench's rules has: the rule engine no
longer fires them there, and the logger's closed intake is the second lock
behind it. The stage `sleeprules` has the rule that logs asleep on purpose.

A file is read in the order its rows were written (rowid). The rows a wake
carried over (`salvaged` on `/api/logger`) are written in one block before the
first row of the new boot: a row in front of that block was on the card
before the unit went down. Where a sleep begins is read at the supply (its
current falls) and put on the unit's clock with the offset read before it.

Legs:
  L0  as found; the logger on (sqlite; a flush every 60 s and batches of 1024
      rows, so that a row waits in the queue long enough to tell whether the
      stop wrote it), the timer and the rules, a 1 min sleep delay; one restart
  L1  awake: rows are queued and written, nothing dropped, and `/api/logger`
      has `dropped_last_boot` and `can.frames_dropped_last_boot`
  L2  a sleep by request, asked for right behind a write of the queue (so
      what the stop has to write is the rows of the entry, some hundreds):
      nothing dropped, no marker row, the row of `sleeping` with every row
      before it on the card before the unit went down, NO row stamped inside
      the sleep, and rows again after the wake
  L3  the queue full: the gate closed until the queue has dropped rows
      (`dropped` counts them), then a restart. After it the count is on
      `/api/logger` (`dropped_last_boot`) and in the log, the file holds ONE
      marker row with the number of rows missing in front of the first row
      kept, and that number is as large as the hole is long
  L4  a sleep by voltage (the supply under the sleep voltage, the 1 min
      delay, then above the wake voltage): as L2, and no row of
      `wake_pending`
  L5  restore: the supply, the settings (one restart), this run's files; no
      reset of its own, no E line of the logger, the sleep manager or the
      rules, the writer's stack headroom, the heap floor

  python tools/testbench/system/log_sleep_gap_bench.py [--dut localhost:18081]
         [--only L2,L3] [--keep DIR]

Five planned restarts (two of them wakes), about 13 minutes. Prints
`LOG SLEEP GAP PASS`.
"""
import argparse
import calendar
import os
import sqlite3
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "lib"))
import pcbench  # noqa: E402
from bench_psu import open_psu  # noqa: E402

OWN_TAGS = ("data_logger", "sleep_manager", "event_manager")
RING = 2048                 # DL_RING_LEN: the rows the queue holds
RULES = 14                  # rows per second (16 rules at most; one is the sleep rule)
SLEEP_S = 60                # a sleep by request; its time runs from the request, and the
                            # entry takes up to 20 s of it (the wait for AutoPID)
ASLEEP_S = 40               # the voltage leg: this long asleep before the supply rises
FLUSH_S = 60                # the staged flush period
GATE_S = 200                # L3: the gate closed at most this long (2048 rows are 146 s)
GATE_LOST = 20 * RULES      # L3: ... until the queue has dropped this many
V_AWAKE = 14.0              # above the wake voltage (13.2 V)
V_SLEEPY = 12.5             # under the sleep voltage (13.1 V)
ASLEEP_A = 0.015            # awake about 46 mA, asleep about 4.5 mA at the pin
SRC = "gap"
MARK = ("logger", "dropped")
LOST_TEXT = "the last boot's queues were full"


def staged_rules():
    rules = [{"name": "gap%02d" % i, "on": "timer.tick", "match": {"timer": "gap"},
              "do": "logger.write",
              "with": {"source": SRC, "name": "r%02d" % i, "value": "${time.epoch}"}}
             for i in range(RULES)]
    rules.append({"name": "gapsleep", "on": "sleep.state", "do": "logger.write",
                  "with": {"source": "sleep", "name": "${state}", "value": "${volts}"}})
    return rules


def unit_epoch(dut):
    t = dut.get("/api/rtc").get("time", "")
    return calendar.timegm(time.strptime(t, "%Y-%m-%dT%H:%M:%SZ"))


def uptime_s(dut):
    h, m, s = [int(x) for x in dut.get("/api/status").get("uptime", "0:0:0").split(":")]
    return h * 3600 + m * 60 + s


def log_files(dut):
    code, r = dut.api("/api/fs/list?path=/sd/logs")
    if code != 200 or not isinstance(r, dict):
        return []
    return sorted(e["name"] for e in r.get("entries", []) if not e.get("dir"))


def wait_logger(dut, secs=60):
    st = {}
    end = time.time() + secs
    while time.time() < end:
        st = dut.get("/api/logger")
        if st.get("running") and st.get("storage_ok") and st.get("file"):
            return st
        time.sleep(1.5)
    return st


def newest_record(dut):
    recs = dut.get("/api/restart/history").get("records", [])
    return max(recs, key=lambda r: r.get("seq") or 0) if recs else {}


def read_rows(dut, hostport, files, keep=""):
    """Every row of `files` (this run's .db files, oldest first) in the order
    it was written: (ts_ms, source, name, value). The writer is parked for
    the downloads (the active file is locked). `keep`: a folder that gets a
    copy of each file as it was read."""
    rows = []
    dut.api("/api/logger/gate", "POST", {"enabled": False})
    time.sleep(1.5)
    try:
        for fname in files:
            with urllib.request.urlopen(
                    f"http://{hostport}/api/fs/download?path=/sd/logs/{fname}",
                    timeout=120) as r:
                blob = r.read()
            if keep:
                os.makedirs(keep, exist_ok=True)
                with open(os.path.join(keep, fname), "wb") as f:
                    f.write(blob)
            fd, path = tempfile.mkstemp(suffix=".db")
            os.write(fd, blob)
            os.close(fd)
            try:
                db = sqlite3.connect(path)
                rows += db.execute(
                    "SELECT r.ts, p.source, p.name, r.value FROM records r "
                    "JOIN params p ON p.id = r.param_id ORDER BY r.rowid").fetchall()
                db.close()
            finally:
                os.unlink(path)
    finally:
        dut.api("/api/logger/gate", "POST", {"enabled": True})
    return rows


class Rig:
    def __init__(self, dut, hostport, psu, run, files0, keep=""):
        self.dut, self.hp, self.psu, self.run, self.files0 = dut, hostport, psu, run, files0
        self.keep = keep

    def mine(self):
        return [f for f in log_files(self.dut) if f not in self.files0 and f.endswith(".db")]

    def ready(self):
        """past the boot grace (a request in the first 15 s waits for the sleep
        task to arm), the logger running, rows flowing"""
        end = time.time() + 60
        while time.time() < end and uptime_s(self.dut) < 25:
            time.sleep(2)
        return wait_logger(self.dut)

    def after_a_lap(self):
        """Wait for the writer's next write of the queue (one per staged flush
        period) and come back right behind it: from here the queue holds only
        what is logged from now on, whatever an earlier run or the boot left
        in it, and that is what the stop has to write."""
        prev = self.dut.get("/api/logger").get("queued") or 0
        end = time.time() + FLUSH_S + 30
        while time.time() < end:
            time.sleep(1)
            q = self.dut.get("/api/logger").get("queued") or 0
            if q < prev - 3 * RULES:
                return q
            prev = q
        raise pcbench.Bench(f"the writer wrote nothing in {FLUSH_S + 30} s (queued {prev})")

    def clock_offset(self):
        """the unit's clock minus this PC's, to the second (the unit says its
        time in whole seconds)"""
        return unit_epoch(self.dut) - time.time()

    def wait_asleep(self, secs):
        """the PC's time at which the supply's current says asleep, or None"""
        t0 = time.time()
        while time.time() - t0 < secs:
            if self.psu.meas_current() < ASLEEP_A:
                t = time.time()
                time.sleep(1.0)
                if self.psu.meas_current() < ASLEEP_A:
                    return t
            time.sleep(0.4)
        return None

    def wait_wake(self, b0, secs):
        """the boot after the sleep; the wake's restart record"""
        end = time.time() + secs
        while time.time() < end:
            b = self.dut.boot_count()
            if b is not None and b != b0:
                self.dut.restarts += 1
                return newest_record(self.dut)
            time.sleep(2)
        raise pcbench.Bench(f"the unit did not wake within {secs} s" + pcbench.GONE_HINT)

    def written_rows(self):
        """the rows of this run once everything queued before the last boot is
        on the card: one flush period after the boot"""
        end = time.time() + FLUSH_S + 40
        while time.time() < end and uptime_s(self.dut) < FLUSH_S + 12:
            time.sleep(3)
        return read_rows(self.dut, self.hp, self.mine(), self.keep)

    def sleep_by_request(self, secs):
        """(the unit's time of the request, the unit's time at which it was
        asleep, the wake's record)"""
        self.ready()
        self.after_a_lap()
        self.dut.sweep()
        b0 = self.dut.boot_count()
        off = self.clock_offset()
        t_req = unit_epoch(self.dut)
        code, r = self.dut.api("/api/sleep/now", "POST", {"wake_after_s": secs, "by": "logsleep"})
        if code != 200:
            raise pcbench.Bench(f"POST /api/sleep/now: HTTP {code} {r}")
        t_pc = self.wait_asleep(secs - 10)
        if t_pc is None:
            raise pcbench.Bench(f"not asleep {secs - 10} s after the request")
        return t_req, t_pc + off, self.wait_wake(b0, secs + 150)

    def sleep_by_voltage(self, secs):
        self.ready()
        self.after_a_lap()      # the next one comes before the 1 min delay is over
        self.dut.sweep()
        b0 = self.dut.boot_count()
        off = self.clock_offset()
        t_low = unit_epoch(self.dut)
        self.psu.set_voltage(V_SLEEPY)
        t_pc = self.wait_asleep(150)
        if t_pc is None:
            self.psu.set_voltage(V_AWAKE)
            raise pcbench.Bench("not asleep 150 s after the supply went under the sleep voltage")
        print(f"asleep by voltage; {secs} s of rules into a logger that sleeps...", flush=True)
        time.sleep(secs)
        self.psu.set_voltage(V_AWAKE)
        return t_low, t_pc + off, self.wait_wake(b0, 150)


def before_the_wake_block(rows, rec, salvaged, what):
    """Is the row `what` (source, name) of this sleep in front of the block of
    rows the wake carried over? (index of the row, index the block starts at).
    The block ends where the new boot's rows begin: the first row stamped
    later than 2 s after the wake (the boot needs longer for its first)."""
    t_wake_ms = ((rec.get("request_time") or 0) + 2) * 1000
    new_boot = next((i for i, r in enumerate(rows) if r[0] > t_wake_ms), len(rows))
    block = new_boot - (salvaged or 0)
    at = [i for i, r in enumerate(rows[:new_boot]) if (r[1], r[2]) == what]
    return (at[-1] if at else None), block


def judge_sleep(run, leg, rows, lg, rec, t_from, t_asleep, had):
    """A sleep: what was logged before it is on the card, nothing is logged
    in it, and the rows go on behind it. `t_from` = where the leg began,
    `t_asleep` = where the supply said asleep (both the unit's seconds),
    `had` = what the boot that slept had counted as dropped before the sleep
    (a wake with a full queue drops a few rows until its first batch: they
    are that boot's)."""
    t_wake = rec.get("request_time") or 0
    span = [r for r in rows if t_from * 1000 <= r[0] <= (t_wake + 5) * 1000]
    run.metric(f"{leg}_salvaged", lg.get("salvaged"))
    run.check(f"{leg} the sleep dropped nothing",
              lg.get("dropped_last_boot") == had and lg.get("dropped") == 0,
              f"dropped_last_boot {lg.get('dropped_last_boot')!r} ({had} before the sleep), "
              f"dropped {lg.get('dropped')} since the wake")
    marks = [r for r in span if (r[1], r[2]) == MARK]
    run.check(f"{leg} no marker row where nothing is missing", not marks,
              f"{len(marks)} row(s) of logger.dropped")
    n = len([r for r in span if (r[1], r[2]) == ("sleep", "sleeping")])
    at, block = before_the_wake_block(rows, rec, lg.get("salvaged"), ("sleep", "sleeping"))
    run.check(f"{leg} ONE row of `sleeping`, on the card before the unit went down",
              n == 1 and at is not None and at < block,
              f"{n} row(s); row {at} of the file, the rows carried over the wake start at {block} "
              f"({lg.get('salvaged')} of them)")
    late = [r for r in rows[block:] if at is not None and r[0] < rows[at][0]]
    run.check(f"{leg} and so is every row from before it (the stop wrote the queue)",
              at is not None and not late,
              f"{len(late)} row(s) stamped before it were carried over the wake")
    # the supply's word and the clock offset are each good to a second
    asleep_s = t_wake - t_asleep
    inside = [r for r in rows if (t_asleep + 2) * 1000 <= r[0] <= (t_wake - 1) * 1000]
    run.metric(f"{leg}_rows_stamped_asleep", len(inside))
    run.check(f"{leg} NO row is stamped inside the sleep ({asleep_s:.0f} s asleep, the rules have no `asleep`)",
              asleep_s >= 15 and not inside,
              f"{len(inside)} row(s)" + (f", the first {inside[0]}, the last {inside[-1]}" if inside else ""))
    after = [r for r in rows if r[1] == SRC and r[0] > (t_wake + 2) * 1000]
    run.check(f"{leg} the rows go on with the boot after the wake", len(after) >= RULES,
              f"{len(after)} row(s) of the rules stamped after the wake")


def judge_gap(run, leg, rows, lg, t_from, t_boot, ring_new, rate=None, marked=0):
    """A boot that came back with rows missing. `rows` = every row of the
    run, `t_from` .. `t_boot` = the stretch in the unit's own seconds, `rate`
    = rows a second in the hole, `marked` = what the boot before had dropped
    before this stretch (an earlier marker row holds those)."""
    lost = lg.get("dropped_last_boot")
    now = lg.get("dropped") or 0
    run.metric(f"{leg}_dropped_last_boot", lost)
    run.metric(f"{leg}_salvaged", lg.get("salvaged"))
    run.check(f"{leg} /api/logger says what the boot before dropped",
              isinstance(lost, int) and lost > 0,
              f"dropped_last_boot {lost}, dropped {now} since the boot, salvaged {lg.get('salvaged')}")
    said = [ln for ln in ring_new if LOST_TEXT in ln]
    run.check(f"{leg} the log says it, as a warning",
              bool(said) and said[-1].startswith("W ("), said[-1][:150] if said else "no line")
    span = [(i, r) for i, r in enumerate(rows)
            if t_from * 1000 <= r[0] <= (t_boot + 5) * 1000]
    marks = [(i, r) for i, r in span if (r[1], r[2]) == MARK]
    # a full queue goes on dropping after the boot until the writer's first
    # batch: those rows are in the same hole, so in the same marker
    want = (lost if isinstance(lost, int) else 0) + now - (marked or 0)
    run.check(f"{leg} ONE marker row `logger.dropped` in the file, with the number of rows missing",
              len(marks) == 1 and want > 0 and int(marks[0][1][3]) == want,
              f"{len(marks)} row(s), value(s) {[m[1][3] for m in marks]}; dropped_last_boot {lost} "
              f"+ {now} since the boot - {marked or 0} from before")
    if len(marks) == 1:
        i = marks[0][0]
        before = rows[i - 1] if i > 0 else None
        after = rows[i + 1] if i + 1 < len(rows) else None
        ok = before is not None and after is not None and after[0] == marks[0][1][0] \
            and before[0] <= after[0]
        hole_s = (after[0] - before[0]) / 1000.0 if ok else -1
        run.check(f"{leg} the marker stands in the hole, with the stamp of the first row kept",
                  ok, f"row before {before}, marker {marks[0][1]}, row after {after}")
        run.metric(f"{leg}_hole_s", round(hole_s, 1))
        if rate:
            run.check(f"{leg} the number is as large as the hole is long ({rate} rows a second)",
                      ok and abs(want - hole_s * rate) <= 3 * rate + 2,
                      f"{want} missing, {hole_s:.1f} s without a row = about {hole_s * rate:.0f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--psu", default="auto")
    ap.add_argument("--only", default="", help="legs to run, e.g. L2,L3")
    ap.add_argument("--keep", default="", help="a folder for a copy of the files as they were read")
    args = ap.parse_args()
    hp = args.dut
    only = {x.strip().upper() for x in args.only.split(",") if x.strip()}

    def on(leg):
        return not only or leg in only

    run = pcbench.Run("LOG SLEEP GAP")
    dut = pcbench.Dut(hp, own_tags=OWN_TAGS, tasks=("dl_writer",))
    psu = open_psu(args.psu)
    v_found = psu.voltage_setpoint()

    st0 = dut.get("/api/status")
    comps = ("data_logger", "event_manager", "sleep_manager")
    found = {c: dut.settings(c) for c in comps}
    files0 = log_files(dut)
    dut.as_found()
    print(f"L0 as found: {st0.get('version')}, logger enabled {found['data_logger'].get('enabled')}, "
          f"{len(found['event_manager'].get('rules', []))} rule(s), sleep delay "
          f"{found['sleep_manager'].get('sleep_delay_min')} min, supply {v_found:.2f} V, files {files0}")
    rig = Rig(dut, hp, psu, run, files0, args.keep)

    try:
        psu.set_voltage(V_AWAKE)
        dut.restart({
            "data_logger": {"enabled": True, "format": "sqlite", "autopid_log": "off",
                            "can_log": False, "batch_rows": 1024, "flush_ms": FLUSH_S * 1000},
            "event_manager": {"enabled": True, "timers": [{"name": "gap", "period_s": 1}],
                              "rules": staged_rules()},
            "sleep_manager": {"enabled": True, "sleep_mv": 13100, "wake_mv": 13200,
                              "sleep_delay_min": 1, "periodic_wakeup": False},
        })
        lg = rig.ready()
        run.check("L0 the logger runs with a file open", bool(lg.get("file")),
                  f"file {lg.get('file')!r}, storage_ok {lg.get('storage_ok')}")

        # ---- L1: awake -----------------------------------------------------------
        a = dut.get("/api/logger")
        time.sleep(10)
        b = dut.get("/api/logger")
        moved = (b.get("queued", 0) + b.get("written", 0)) - (a.get("queued", 0) + a.get("written", 0))
        run.check(f"L1 the rules log about {RULES} rows a second, nothing dropped",
                  7 * RULES <= moved <= 13 * RULES and b.get("dropped") == 0,
                  f"{moved} rows in 10 s, dropped {b.get('dropped')}")
        # their values are the boot before's, whoever ran it
        run.check("L1 /api/logger has dropped_last_boot and can.frames_dropped_last_boot",
                  isinstance(b.get("dropped_last_boot"), int)
                  and isinstance((b.get("can") or {}).get("frames_dropped_last_boot"), int),
                  f"dropped_last_boot {b.get('dropped_last_boot')!r}, "
                  f"can.frames_dropped_last_boot {(b.get('can') or {}).get('frames_dropped_last_boot')!r}")

        # ---- L2: a sleep by request ----------------------------------------------------
        if on("L2"):
            had = dut.get("/api/logger").get("dropped")
            t_req, t_asleep, rec = rig.sleep_by_request(SLEEP_S)
            lg = rig.ready()
            run.check("L2 back by itself at its time", rec.get("planned_reason") == "timer_wake",
                      str({k: rec.get(k) for k in ("planned", "planned_reason", "source")}))
            judge_sleep(run, "L2", rig.written_rows(), dut.get("/api/logger"), rec, t_req, t_asleep, had)

        # ---- L3: the queue full awake, then a restart ------------------------------------
        if on("L3"):
            rig.ready()
            ring_before = set(dut.ring_lines())
            had = dut.get("/api/logger").get("dropped") or 0
            t_gate = unit_epoch(dut)
            code, r = dut.api("/api/logger/gate", "POST", {"enabled": False})
            if code != 200:
                raise pcbench.Bench(f"POST /api/logger/gate: HTTP {code} {r}")
            lost0 = 0
            end = time.time() + GATE_S
            while time.time() < end and lost0 < GATE_LOST:
                time.sleep(5)
                lost0 = dut.get("/api/logger").get("dropped") or 0
            run.check("L3 behind the closed gate the full queue drops its oldest rows and counts them",
                      lost0 >= GATE_LOST, f"dropped {lost0} after {unit_epoch(dut) - t_gate} s")
            dut.restart()
            rec = newest_record(dut)
            rig.ready()
            ring_new = [ln for ln in dut.ring_lines() if ln not in ring_before]
            rows = rig.written_rows()
            lg = dut.get("/api/logger")
            run.check("L3 the count of the boot before the restart is the one it had counted, or more",
                      isinstance(lg.get("dropped_last_boot"), int) and lg["dropped_last_boot"] >= lost0,
                      f"dropped_last_boot {lg.get('dropped_last_boot')!r}, {lost0} before the restart")
            judge_gap(run, "L3", rows, lg, t_gate - FLUSH_S - 5, rec.get("request_time") or 0,
                      ring_new, rate=RULES, marked=had)

        # ---- L4: a sleep by voltage ---------------------------------------------------------
        if on("L4"):
            had = dut.get("/api/logger").get("dropped")
            t_low, t_asleep, rec = rig.sleep_by_voltage(ASLEEP_S)
            lg = rig.ready()
            run.check("L4 the voltage woke it", rec.get("planned_reason") == "power_wake",
                      str({k: rec.get(k) for k in ("planned", "planned_reason", "source")}))
            rows = rig.written_rows()
            judge_sleep(run, "L4", rows, dut.get("/api/logger"), rec, t_low, t_asleep, had)
            t_wake = rec.get("request_time") or 0
            pend = [r for r in rows if (r[1], r[2]) == ("sleep", "wake_pending")
                    and t_low * 1000 <= r[0] <= (t_wake + 5) * 1000]
            run.check("L4 no row of `wake_pending`: that state is reached asleep", not pend, str(pend))
    finally:
        # ---- L5: restore ----------------------------------------------------------------
        try:
            psu.set_voltage(V_AWAKE)
            if not dut.api("/api/status", timeout=4)[0]:
                time.sleep(60)          # asleep under a failed leg: the voltage wakes it
            dut.restart(found)
            back = {c: dut.settings(c) for c in comps}
            run.check("L5 the settings are as found", back == found,
                      str({c: "same" if back[c] == found[c] else "DIFFERS" for c in comps}))
            for f in [x for x in log_files(dut) if x not in files0]:
                code, _ = dut.api(f"/api/fs/file?path=/sd/logs/{f}", "DELETE")
                print(f"L5 removed /sd/logs/{f}: HTTP {code}")
            psu.set_voltage(v_found)
            run.check("L5 the supply is as found", abs(psu.voltage_setpoint() - v_found) < 0.05,
                      f"{psu.voltage_setpoint():.2f} V, found {v_found:.2f} V")
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("L5 restore", False, str(e))
        finally:
            psu.close()

    return run.verdict("legs: " + ",".join(sorted(only)) if only else "")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"LOG SLEEP GAP FAIL: {e}")
        sys.exit(1)
