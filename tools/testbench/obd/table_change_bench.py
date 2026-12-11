#!/usr/bin/env python3
"""A reading asked from the tables before is not stored once the tables were
replaced -> TABLE CHANGE PASS.

Found on 2026-12-11 by a page leg of the CAN filters stage: a standard PID
read its old limit once more right after the table without that limit was
applied. The poller copies the row it asks and the row's parameters, asks
outside the lock and stores the value when the reply is in. A table that
arrived in between (Apply Configuration, a profile import, a restore) cleared
the stored values, and the late reading was stored behind it: at the old row's
position, which may be another parameter of the new table, judged by the old
row's limits. A parameter nobody answers kept it. Since the fix a row knows
the tables it is from (their generation), and a reading of replaced tables is
dropped and counted (`stats.late_readings` of GET /api/autopid).

The car is ECU sim v2 (it answers 010C, the engine speed, far below 100000).
Nothing sends the CAN ID 0x6F1.

  t0  the unit, its tables and autopid settings saved; Automate on with the
      standard and the custom switch on
  t1  another parameter's place. Table A: one standard PID (EngineRPM, Min
      100000, a 100 ms cycle), so its value reads 100000 and a request is out
      nearly all the time. Table B: no PID, one CAN filter on 0x6F1 with the
      parameter GHOST; its place in the value store is EngineRPM's of table
      A. Each round: A, wait for 100000, then B at a random moment; GHOST is
      looked at for 3 s and must stay empty, every round
  t2  a PID switched off. Table A, then the same table with the PID's
      switch off: nothing asks it any more, so EngineRPM must stay empty for
      the 3 s looked at, every round (what a user does who switches a PID off
      and presses Apply Configuration)
  t3  the same place, the old limit. Table A, then the same table without
      the Min: no value from then on may be 100000, and the car's own value
      arrives, every round. The next request follows within a few hundred
      milliseconds here, so a late reading shows for that long only: the
      looks come as fast as the unit answers for the first 1.5 s
  t4  the unit counted readings of replaced tables (`stats.late_readings`
      rose): the rounds did meet a request that was out
  t5  the tables and the settings go back and are read back as found; no new
      E line, no new fault, no restart beyond the planned ones

  python table_change_bench.py [--dut localhost:18081] [--rounds 20]
         [--same-rounds 10] [--out DIR]
Behind `ssh -N -L 18081:<the unit's address>:80 rpi001` (test.ps1 opens it).
About 4 minutes, no restart unless a switch was off at the start. Expected
final line: TABLE CHANGE PASS
"""
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
LIMIT = 100000          # above any engine speed: a standard PID is set to it
GHOST_ID = 0x6F1        # nobody sends it
PLANNED = [0]


def http(base, method, path, body=None, timeout=30):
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


def get_json(base, path, timeout=30):
    st, body = http(base, "GET", path, timeout=timeout)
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
                               (": " + str(detail)) if detail != "" else ""),
              flush=True)
        return bool(ok)

    def failed(self):
        return [n for n, ok, _ in self.rows if not ok]


def e_lines(base):
    """The E lines of the unit's log ring (plain text, it spans restarts)."""
    st, ring = http(base, "GET", "/api/logs/ring", timeout=30)
    return set(ln.strip()[-150:] for ln in ring.splitlines()
               if ln.lstrip("\x1b[0;31m").startswith("E ("))


def restart(base, action):
    """A planned restart: `action` (a settings submit), then the wait for the
    next boot with the OBD chip ready."""
    st, h = get_json(base, "/api/restart/history")
    b0 = (h or {}).get("boot_count")
    if not action():
        return False
    PLANNED[0] += 1
    time.sleep(6)
    t0 = time.time()
    while time.time() - t0 < 150:
        st, h = get_json(base, "/api/restart/history", timeout=4)
        st2, oc = get_json(base, "/api/obd_chip", timeout=4)
        if isinstance(h, dict) and h.get("boot_count") not in (None, b0) and \
                isinstance(oc, dict) and oc.get("ready"):
            print("  back after %.0f s" % (time.time() - t0 + 6))
            return True
        time.sleep(1)
    print("  the unit did not come back within 150 s")
    return False


def set_switches(base, saved, **want):
    """The autopid switches (a settings PUT, a submit, the restart)."""
    st, cur = get_json(base, "/api/settings/autopid")
    new = {k: v for k, v in (cur or saved).items()
           if k not in ("degraded", "pending_reboot")}
    if all(new.get(k) == v for k, v in want.items()):
        return True
    new.update(want)
    st, body = http(base, "PUT", "/api/settings/autopid", new)
    if st != 200:
        print("  settings PUT -> %s %s" % (st, body.strip()[:120]))
        return False

    def submit():
        st2, body2 = http(base, "POST", "/api/settings/submit", {})
        return st2 == 200 and '"reboot":true' in body2.replace(" ", "")
    return restart(base, submit)


def table_a(with_min=True, enabled=True):
    prm = {"name": "EngineRPM", "expression": "[B3:B4]/4", "unit": "rpm"}
    if with_min:
        prm["min"] = LIMIT
    row = {"name": "EngineRPM", "type": "std", "cmd": "010C",
           "group": "default", "parameters": [prm]}
    if not enabled:
        row["enabled"] = False
    return {"groups": [{"name": "default", "enabled": True, "period_ms": 100}],
            "pids": [row], "filters": []}


def stays_empty(base, name, secs=3.0):
    """Looks at one parameter for `secs`: (it was listed, [(s after the
    table, value, ts_us)] for every look that found a value)."""
    t0 = time.time()
    seen, listed = [], False
    while time.time() - t0 < secs:
        p = look(base)[0].get(name)
        listed = listed or p is not None
        if p and p.get("value") is not None:
            seen.append((round(time.time() - t0, 2), p.get("value"), p.get("ts_us")))
        time.sleep(0.15)
    return listed, seen


def seen_text(seen):
    if not seen:
        return "empty"
    return "= %s from %.2f s to %.2f s after the table, %d stamp(s)" % (
        seen[0][1], seen[0][0], seen[-1][0], len({x[2] for x in seen}))


def table_b():
    return {"groups": [{"name": "default", "enabled": True, "period_ms": 1000}],
            "pids": [],
            "filters": [{"frame_id": GHOST_ID, "monitor_ms": 200,
                         "period_ms": 1000, "group": "default",
                         "parameters": [{"name": "GHOST", "expression": "B0"}]}]}


def look(base):
    """One look at the values: {name: the parameter's object}, the stats."""
    st, ap = get_json(base, "/api/autopid", timeout=6)
    ap = ap or {}
    return {p.get("name"): p for p in ap.get("params", [])}, ap.get("stats", {})


def wait_limit(base, secs=20):
    """Until EngineRPM reads the limit (table A is being polled)."""
    t0 = time.time()
    v = None
    while time.time() - t0 < secs:
        prm, _ = look(base)
        v = (prm.get("EngineRPM") or {}).get("value")
        if v == LIMIT:
            return True, v
        time.sleep(0.2)
    return False, v


def main():
    args = sys.argv[1:]
    opt = lambda k, d=None: args[args.index(k) + 1] if k in args else d  # noqa: E731
    if "-h" in args or "--help" in args:
        print(__doc__)
        return 2
    dut = opt("--dut", "localhost:18081")
    base = "http://" + dut.rstrip("/")
    rounds = int(opt("--rounds", "20"))
    same_rounds = int(opt("--same-rounds", "10"))
    ts = time.strftime("%Y%m%d_%H%M%S")
    out = opt("--out", os.path.join(REPO, "test-reports", "logs",
                                    "table_change_" + ts))
    os.makedirs(out, exist_ok=True)
    print("TABLE CHANGE bench: dut=%s rounds=%d+%d out=%s" % (dut, rounds, same_rounds, out),
          flush=True)
    c = Checks()
    saved_cfg = saved_settings = None
    e0 = set()
    h0 = faults0 = None
    log = []

    try:
        print("t0 preflight")
        st, info = get_json(base, "/api/info")
        if not c.add("the unit answers", st == 200 and info,
                     "%s %s %s" % (st, (info or {}).get("device_id"),
                                   (info or {}).get("fw_build"))):
            raise SystemExit(1)
        st, saved_cfg = get_json(base, "/api/autopid/config")
        c.add("tables saved", st == 200 and saved_cfg is not None)
        st, saved_settings = get_json(base, "/api/settings/autopid")
        c.add("settings saved", st == 200 and saved_settings is not None)
        for name, obj in (("saved_config.json", saved_cfg),
                          ("saved_settings.json", saved_settings)):
            with open(os.path.join(out, name), "w") as f:
                json.dump(obj, f)
        st, h0 = get_json(base, "/api/restart/history")
        st, faults0 = get_json(base, "/api/faults")
        e0 = e_lines(base)      # what the ring held before the run
        if c.failed():
            raise SystemExit(1)
        c.add("Automate on with the standard and the custom switch on",
              set_switches(base, saved_settings, enabled=True, std_enabled=True,
                           custom_enabled=True))
        _, stats0 = look(base)
        late0 = stats0.get("late_readings")

        print("t1 another parameter's place (%d rounds)" % rounds)
        hits, skipped = [], 0
        for n in range(rounds):
            st, body = http(base, "PUT", "/api/autopid/config", table_a())
            if st != 200:
                c.add("table A is accepted", False, "%s %s" % (st, body.strip()[:120]))
                raise SystemExit(1)
            ok, v = wait_limit(base)
            if not ok:
                skipped += 1
                log.append("t1 round %d: EngineRPM never read %d (%s)" % (n, LIMIT, v))
                continue
            time.sleep(random.uniform(0.3, 0.9))
            st, body = http(base, "PUT", "/api/autopid/config", table_b())
            listed, seen = stays_empty(base, "GHOST")
            line = "t1 round %2d: B %s; GHOST %s" % (n, st, seen_text(seen))
            log.append(line)
            print("  " + line, flush=True)
            if st != 200 or seen or not listed:
                hits.append(n)
        c.add("table A was polled in every round (EngineRPM read %d)" % LIMIT, skipped == 0,
              "%d of %d rounds skipped" % (skipped, rounds))
        c.add("a parameter nobody sends stays empty behind every table change",
              not hits and skipped < rounds,
              "GHOST had a value in %d of %d rounds%s" % (len(hits), rounds - skipped,
                                                          (": rounds %s" % hits) if hits else ""))

        print("t2 a PID switched off (%d rounds)" % same_rounds)
        hits, skipped = [], 0
        for n in range(same_rounds):
            st, body = http(base, "PUT", "/api/autopid/config", table_a())
            ok, v = wait_limit(base)
            if st != 200 or not ok:
                skipped += 1
                log.append("t2 round %d: table A %s, EngineRPM %s" % (n, st, v))
                continue
            time.sleep(random.uniform(0.3, 0.9))
            st, body = http(base, "PUT", "/api/autopid/config", table_a(enabled=False))
            listed, seen = stays_empty(base, "EngineRPM")
            line = "t2 round %2d: the table with the PID off %s; EngineRPM %s" % (n, st, seen_text(seen))
            log.append(line)
            print("  " + line, flush=True)
            if st != 200 or seen or not listed:
                hits.append(n)
        c.add("a PID switched off by the table change stays empty",
              not hits and skipped == 0,
              "EngineRPM had a value in %d of %d rounds%s, %d skipped" % (
                  len(hits), same_rounds - skipped, (": rounds %s" % hits) if hits else "", skipped))

        print("t3 the same place, the old limit (%d rounds)" % same_rounds)
        stale, late_s, skipped = [], [], 0
        for n in range(same_rounds):
            st, body = http(base, "PUT", "/api/autopid/config", table_a())
            ok, v = wait_limit(base)
            if st != 200 or not ok:
                skipped += 1
                log.append("t3 round %d: table A %s, EngineRPM %s" % (n, st, v))
                continue
            time.sleep(random.uniform(0.3, 0.9))
            st, body = http(base, "PUT", "/api/autopid/config", table_a(False))
            tput = time.time()
            vals, first_own = [], None
            while time.time() - tput < 4.0:
                p = look(base)[0].get("EngineRPM") or {}
                if p.get("value") is not None:
                    vals.append(p.get("value"))
                    if first_own is None and p.get("value") < LIMIT:
                        first_own = round(time.time() - tput, 2)
                if time.time() - tput > 1.5:
                    time.sleep(0.15)
            old = sum(1 for x in vals if x >= LIMIT)
            line = "t3 round %2d: the table without Min %s; %d looks with a value, %d of them the old limit, the car's own value %s" % (
                n, st, len(vals), old,
                ("after %.2f s" % first_own) if first_own is not None else "never")
            log.append(line)
            print("  " + line, flush=True)
            if st != 200 or old:
                stale.append(n)
            if first_own is None:
                late_s.append(n)
        c.add("the old limit is never applied behind the table that took it away",
              not stale and skipped < same_rounds,
              "the old limit showed in %d of %d rounds%s" % (len(stale), same_rounds - skipped,
                                                            (": rounds %s" % stale) if stale else ""))
        c.add("the car's own value arrives within 4 s in every round",
              not late_s and skipped == 0,
              "missing in rounds %s, %d skipped" % (late_s, skipped))

        print("t4 the unit's own count")
        _, stats1 = look(base)
        late1 = stats1.get("late_readings")
        c.add("the unit counts the readings of replaced tables it dropped, and the rounds met some",
              isinstance(late0, int) and isinstance(late1, int) and late1 > late0,
              "stats.late_readings %s -> %s" % (late0, late1))
    finally:
        print("t5 restore")
        with open(os.path.join(out, "rounds.txt"), "w") as f:
            f.write("\n".join(log) + "\n")
        if saved_cfg is not None:
            st, body = http(base, "PUT", "/api/autopid/config", saved_cfg)
            c.add("tables restored", st == 200, "%s %s" % (st, body.strip()[:80]))
            st, back = get_json(base, "/api/autopid/config")
            c.add("and read back as found", back == saved_cfg)
        if saved_settings is not None:
            restore = {k: v for k, v in saved_settings.items()
                       if k not in ("degraded", "pending_reboot")}
            st, cur = get_json(base, "/api/settings/autopid")
            cur = {k: v for k, v in (cur or {}).items() if k not in ("degraded", "pending_reboot")}
            if cur != restore:
                c.add("settings restored (a planned restart)",
                      set_switches(base, saved_settings, **restore))
            st, cur = get_json(base, "/api/settings/autopid")
            cur = {k: v for k, v in (cur or {}).items() if k not in ("degraded", "pending_reboot")}
            c.add("settings as found", cur == restore)
        new_e = sorted(e_lines(base) - e0)
        c.add("no new E line in the unit's log", not new_e, new_e[:3])
        st, h1 = get_json(base, "/api/restart/history")
        if isinstance(h0, dict) and isinstance(h1, dict):
            c.add("the unit rode through: only the planned restarts",
                  h1.get("boot_count") == h0.get("boot_count") + PLANNED[0] and
                  h1.get("unexpected_resets") == h0.get("unexpected_resets"),
                  "boot %s -> %s with %d planned, unexpected %s -> %s" % (
                      h0.get("boot_count"), h1.get("boot_count"), PLANNED[0],
                      h0.get("unexpected_resets"), h1.get("unexpected_resets")))
        st, faults1 = get_json(base, "/api/faults")
        c.add("no new fault", faults1 == faults0 or
              len((faults1 or {}).get("faults", [])) <= len((faults0 or {}).get("faults", [])),
              json.dumps(faults1)[:160])

    failed = c.failed()
    print("checks: %d, failed: %d, planned restarts: %d" % (len(c.rows), len(failed), PLANNED[0]))
    if failed:
        print("TABLE CHANGE FAIL: " + "; ".join(failed))
        return 1
    print("TABLE CHANGE PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
