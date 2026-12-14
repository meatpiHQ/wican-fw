#!/usr/bin/env python3
"""Data destinations: when to send, on the real device (2026-12-14, Ali:
"option per destination", "also add on data change, data change does not
include timestamp"; from a field report: with the engine off the device kept
sending the last values every period).

A destination carries two rules, both off by default: `only_car_online`
(send only while the car answers: autopid_ecu_online(), an answer within the
last 30 s) and `only_on_change` (a period in which no value changed is
skipped; the `timestamp` is not a value). This bench runs four HTTP rows at
once against the Pi's receiver (actors/dd_receiver.py on rpi001, port 8199,
reached from here over ssh), each on its own path, period 2 s:

  r-off     no rule            r-car     only_car_online
  r-change  only_on_change     r-both    both rules

and takes the car (ECU sim v2, reached on its USB network link) through:

  answers       the simulator answers, its values at rest: r-off and r-car
                deliver every period; r-change and r-both sent their first
                message after the start and now count `skipped_unchanged`
  change        one value moves on the simulator (the engine speed, set live):
                r-change and r-both deliver it, then rest again
  silent        the simulator acknowledges and answers nothing: `car_online`
                goes false within the 30 s window; r-off keeps sending the
                last values (the behaviour of a destination without rules is
                unchanged); r-car and r-both stop and count
                `skipped_car_silent`, never a failure; r-change stays at rest;
                the ring has the "the car is silent" line; Test still delivers
  again         the simulator answers again: `car_online` true, r-car
                resumes, the ring's "the car answers again" line; a new value
                reaches r-change and r-both

One settings PUT + submit at the start and one at the end (two planned
restarts); the simulator is made silent and put back (two reboots of the
simulator, the device rides through: its boot count is checked). The
destinations, the simulator's answers and its engine speed go back as found
(the restore runs in the finally). Verdict line: DEST RULES PASS / FAIL.

python tools/testbench/system/dest_rules_bench.py --dut localhost:18081 --pi rpi001 --pi-ip 10.42.1.1 [--observe 20]
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import bench_bus  # noqa: E402

A = None
FAILS = []
PERIOD = 2
ROWS = {"r-off": (False, False), "r-car": (True, False), "r-change": (False, True), "r-both": (True, True)}
RPM_MOVED = (1500, 2100)


def check(name, ok, detail=""):
    print(("PASS" if ok else "FAIL") + ": " + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        FAILS.append(name)
    return ok


def note(msg):
    print("  .. " + msg, flush=True)


def api(path, method="GET", body=None, timeout=10, retries=6):
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for _ in range(retries):
        req = urllib.request.Request(f"http://{A.dut}{path}", data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                t = r.read().decode()
                return r.status, (json.loads(t) if t.strip().startswith(("{", "[")) else t)
        except urllib.error.HTTPError as e:
            t = e.read().decode()
            return e.code, (json.loads(t) if t.strip().startswith(("{", "[")) else t)
        except (urllib.error.URLError, OSError) as e:
            last = e
            time.sleep(2)
    raise last


def pi(cmd, timeout=60):
    for _ in range(3):
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", A.pi, cmd],
                           capture_output=True, text=True, timeout=timeout)
        if r.returncode != 255:
            return r.returncode, (r.stdout + r.stderr).strip()
        time.sleep(2)
    return 255, (r.stdout + r.stderr).strip()


def wait_up(deadline_s=180):
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        try:
            code, _ = api("/api/info", timeout=4, retries=1)
            if code == 200:
                return time.time() - t0
        except Exception:
            pass
        time.sleep(3)
    return None


def clean(d):
    d = dict(d.get("values", d)) if isinstance(d, dict) else d
    for k in ("degraded", "pending_reboot"):
        d.pop(k, None)
    return d


def boots():
    code, h = api("/api/restart/history")
    return h.get("boot_count") if code == 200 and isinstance(h, dict) else None


# ---- the receiver on the Pi ----------------------------------------------------
def dump(since=0):
    rc, out = pi(f"curl -s -m 6 'http://{A.pi_ip}:8199/__dump?since={since}'")
    if rc != 0 or not out.strip().startswith(("{", "[")):
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def records(d):
    if d is None:
        return []
    return d.get("records", d) if isinstance(d, dict) else d


def receiver_start():
    if dump(0) is not None:
        note("a receiver already answers on the Pi's 8199: using it")
        return True, False
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(here, "..", "actors", "dd_receiver.py")
    subprocess.run(["scp", "-q", src, f"{A.pi}:/tmp/dd_receiver_rules.py"], check=True, timeout=30)
    pi("sudo -n systemctl stop dd_receiver_rules 2>/dev/null; "
       "sudo -n systemd-run --unit=dd_receiver_rules --collect -p User=meatpi -p WorkingDirectory=/home/meatpi "
       "python3 -u /tmp/dd_receiver_rules.py --no-tls")
    for _ in range(10):
        if dump(0) is not None:
            return True, True
        time.sleep(1)
    rc, out = pi("systemctl is-active dd_receiver_rules; sudo -n journalctl -u dd_receiver_rules --no-pager -n 3")
    note("receiver not reachable: " + " | ".join(out.splitlines())[:300])
    return False, True


def receiver_stop():
    pi("sudo -n systemctl stop dd_receiver_rules 2>/dev/null; true")


def mark():
    """The receiver's record count now: the start of a window."""
    return len(records(dump(0)))


def got(since):
    """{row name: [the values of each delivery since `since`, in order]}: a
    delivery's values are its `autopid_data` without the timestamp."""
    out = {n: [] for n in ROWS}
    for r in records(dump(since)):
        name = (r.get("path") or "").rsplit("/", 1)[-1]
        if name not in out:
            continue
        try:
            vals = dict(json.loads(r.get("body") or "{}").get("autopid_data") or {})
        except ValueError:
            vals = {}
        vals.pop("timestamp", None)
        out[name].append(vals)
    return out


def ring():
    try:
        code, t = api("/api/logs/ring", timeout=8, retries=2)
        return t if isinstance(t, str) else ""
    except Exception:
        return ""


def e_lines(text):
    return [l.strip() for l in text.split("\n") if l.strip().startswith("E (")]


def new_lines(before, after, text):
    """The ring's lines with `text` that were not there in `before` (a line
    carries its time, so the same event is one line in both)."""
    old = set(before.split("\n"))
    return [l for l in after.split("\n") if text in l and l not in old]


# ---- the device's view ----------------------------------------------------------
def status():
    code, st = api("/api/destinations")
    st = st if code == 200 and isinstance(st, dict) else {}
    return st, {d.get("name"): d for d in (st.get("destinations") or [])}


def wait_car(want, deadline_s):
    """Seconds until GET /api/destinations says car_online == want; None on
    the deadline."""
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        st, _ = status()
        if st.get("car_online") is want:
            return time.time() - t0
        time.sleep(1)
    return None


def window(seconds):
    """Watch `seconds`: (deliveries per row, the counters' moves per row)."""
    _, r0 = status()
    m = mark()
    time.sleep(seconds)
    _, r1 = status()
    keys = ("success", "fail", "skipped_car_silent", "skipped_unchanged")
    moved = {n: {k: (r1.get(n, {}).get(k) or 0) - (r0.get(n, {}).get(k) or 0) for k in keys} for n in ROWS}
    return got(m), moved


def row_doc(name):
    car, change = ROWS[name]
    return {"name": name, "type": "http", "enabled": True, "url": f"http://{A.pi_ip}:8199/rules/{name}",
            "period_s": PERIOD, "auth": "none", "auth_token": "", "auth_name": "", "basic_username": "",
            "basic_password": "", "api_key": "", "query": "", "cert_set": "", "car_model": "", "retain": True,
            "full_first": False, "networks": "", "only_car_online": car, "only_on_change": change}


# ---- the simulator ---------------------------------------------------------------
def sim_api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(bench_bus.SIM_URL + path, data=data, method=method)
    with urllib.request.urlopen(req, timeout=8) as r:
        t = r.read().decode()
        return json.loads(t) if t.strip().startswith("{") else t


def sim_answers():
    """True while the simulator's HS CAN answers OBD requests."""
    return any(b.startswith("hs") for b in bench_bus.sim_bus_live(bench_bus.sim_status()))


def sim_rpm():
    doc = sim_api("/api/ecu/pids")
    for p in doc.get("standard", []) if isinstance(doc, dict) else []:
        if p.get("mode") == "01" and str(p.get("pid", "")).upper() in ("C", "0C"):
            for x in p.get("params", []):
                if x.get("name") == "rpm":
                    return x.get("value")
    return None


def sim_set_rpm(rpm):
    sim_api("/api/ecu/pids/01/0C", "POST", {"rpm": rpm})


def wait_value(since, names, rpm, deadline_s=30):
    """Seconds until every row in `names` delivered EngineRPM == rpm."""
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        g = got(since)
        if all(any(v.get("EngineRPM") == rpm for v in g[n]) for n in names):
            return time.time() - t0, g
        time.sleep(2)
    return None, got(since)


# ---- the legs ---------------------------------------------------------------------
def leg_answers():
    laps = A.observe // PERIOD
    most = max(3, int(laps * 0.6))
    t = wait_car(True, 60)
    check("answers: the status says the car answers (car_online true)", t is not None, f"{t:.0f} s" if t is not None else "")
    time.sleep(3 * PERIOD)                  # the first messages after the start are out
    _, rows = status()
    for n, (car, change) in ROWS.items():
        r = rows.get(n) or {}
        check(f"answers: {n} is applied and reports its rules",
              r.get("only_car_online") is car and r.get("only_on_change") is change,
              f"only_car_online={r.get('only_car_online')} only_on_change={r.get('only_on_change')}")
    check("answers: r-change and r-both sent their first message after the start",
          all((rows.get(n) or {}).get("success", 0) >= 1 for n in ("r-change", "r-both")),
          str({n: (rows.get(n) or {}).get("success") for n in ("r-change", "r-both")}))
    g, mv = window(A.observe)
    for n in ("r-off", "r-car"):
        check(f"answers: {n} delivers every period ({len(g[n])} in {A.observe} s)",
              len(g[n]) >= most and mv[n]["fail"] == 0 and mv[n]["skipped_car_silent"] == 0
              and mv[n]["skipped_unchanged"] == 0, str(mv[n]))
    for n in ("r-change", "r-both"):
        check(f"answers: {n} rests while no value changes ({len(g[n])} in {A.observe} s)",
              len(g[n]) == 0 and mv[n]["skipped_unchanged"] >= most and mv[n]["fail"] == 0
              and mv[n]["skipped_car_silent"] == 0, str(mv[n]))
    check("answers: r-off's messages carry the same values, only the timestamp moves",
          len(g["r-off"]) >= 2 and all(v == g["r-off"][0] for v in g["r-off"]) and len(g["r-off"][0]) > 0,
          f"{len(g['r-off'][0]) if g['r-off'] else 0} values")


def leg_change(label, rpm):
    m = mark()
    sim_set_rpm(rpm)
    t, g = wait_value(m, ("r-off", "r-change", "r-both"), rpm)
    check(f"{label}: the new engine speed ({rpm}) reaches r-change and r-both", t is not None,
          f"{t:.0f} s" if t is not None else str({n: len(g[n]) for n in g}))
    time.sleep(3 * PERIOD)
    g = got(m)
    for n in ("r-change", "r-both"):
        with_new = [v for v in g[n] if v.get("EngineRPM") == rpm]
        # one message per change; a second one is the documented case of a
        # value landing between the comparison and the payload
        check(f"{label}: {n} sent the change and rests again ({len(g[n])} message(s))",
              1 <= len(with_new) and len(g[n]) <= 2, str([v.get("EngineRPM") for v in g[n]]))
    g2, mv = window(4 * PERIOD)
    check(f"{label}: no further message once the value rests", len(g2["r-change"]) == 0 and len(g2["r-both"]) == 0,
          str({n: len(g2[n]) for n in ("r-change", "r-both")}))


def leg_silent():
    laps = A.observe // PERIOD
    most = max(3, int(laps * 0.6))
    note("the simulator stops answering (it keeps acknowledging; one reboot of the simulator)")
    log0 = ring()
    t_quiet = time.time()
    prev, _ = bench_bus.sim_set(enabled=False)
    t = wait_car(False, 75)
    check("silent: car_online goes false after the car's last answer",
          t is not None, f"{time.time() - t_quiet:.0f} s after the simulator went quiet" if t is not None else "")
    time.sleep(2 * PERIOD)
    g, mv = window(A.observe)
    check(f"silent: r-off keeps sending the last values, as before the rules ({len(g['r-off'])} in {A.observe} s)",
          len(g["r-off"]) >= most and all(v == g["r-off"][0] for v in g["r-off"]), str(mv["r-off"]))
    check(f"silent: r-car sends nothing ({len(g['r-car'])}) and counts the laps as car silent, never failures",
          len(g["r-car"]) == 0 and mv["r-car"]["skipped_car_silent"] >= most and mv["r-car"]["fail"] == 0
          and mv["r-car"]["success"] == 0, str(mv["r-car"]))
    check(f"silent: r-change stays at rest ({len(g['r-change'])})",
          len(g["r-change"]) == 0 and mv["r-change"]["skipped_unchanged"] >= most and mv["r-change"]["fail"] == 0,
          str(mv["r-change"]))
    check(f"silent: r-both sends nothing ({len(g['r-both'])}), counted as car silent (the car rule is asked first)",
          len(g["r-both"]) == 0 and mv["r-both"]["skipped_car_silent"] >= most
          and mv["r-both"]["skipped_unchanged"] == 0 and mv["r-both"]["fail"] == 0, str(mv["r-both"]))
    said = {n: len(new_lines(log0, ring(), f"{n}: the car is silent")) for n in ("r-car", "r-both")}
    check("silent: the ring says why, once per row", all(c == 1 for c in said.values()), str(said))
    for n in ("r-car", "r-change"):
        m = mark()
        code, r = api("/api/destinations/test", "POST", {"name": n})
        time.sleep(2)
        check(f"silent: Test on {n} is never held back (one message arrives)",
              code == 200 and isinstance(r, dict) and r.get("ok") is True and len(got(m)[n]) == 1, str(r)[:120])
    return prev


def leg_again(prev):
    note("the simulator answers again (one reboot of the simulator)")
    log0 = ring()
    bench_bus.sim_set(**prev)
    t = wait_car(True, 60)
    check("again: car_online true with the car's next answer", t is not None, f"{t:.0f} s" if t is not None else "")
    time.sleep(2 * PERIOD)
    g, mv = window(A.observe)
    most = max(3, int((A.observe // PERIOD) * 0.6))
    check(f"again: r-car delivers again ({len(g['r-car'])} in {A.observe} s)",
          len(g["r-car"]) >= most and mv["r-car"]["skipped_car_silent"] == 0 and mv["r-car"]["fail"] == 0,
          str(mv["r-car"]))
    said = {n: len(new_lines(log0, ring(), f"{n}: the car answers again")) for n in ("r-car", "r-both")}
    check("again: the ring has the car's return, once per row", all(c == 1 for c in said.values()), str(said))


def main():
    global A
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", required=True, help="the DUT (through the tunnel: localhost:18081)")
    ap.add_argument("--pi", default="rpi001", help="ssh host running the receiver")
    ap.add_argument("--pi-ip", default="10.42.1.1", help="the Pi as the DUT sees it")
    ap.add_argument("--observe", type=int, default=20, help="seconds to watch each state")
    ap.add_argument("--ignore-tag", action="append", default=[], help="E-line tags to ignore (unrelated known faults)")
    A = ap.parse_args()

    if wait_up(30) is None:
        print("DEST RULES FAIL: the DUT does not answer")
        return 2
    code, info = api("/api/info")
    print("DUT:", info.get("device_id"), info.get("fw_build"), flush=True)
    st, _ = status()
    if "car_online" not in st:
        print("DEST RULES FAIL: GET /api/destinations has no car_online (a firmware before the rules)")
        return 2
    rpm0 = sim_rpm()
    check("preflight: the simulator answers on the bus and lists its engine speed",
          sim_answers() and rpm0 is not None, f"rpm {rpm0}")
    code, ap_doc = api("/api/autopid")
    names = [p.get("name") for p in (ap_doc.get("params") or [])] if isinstance(ap_doc, dict) else []
    check("preflight: the device polls the engine speed (EngineRPM in AutoPID's values)", "EngineRPM" in names,
          f"{len(names)} values")
    if FAILS:
        print("DEST RULES FAIL: " + "; ".join(FAILS))
        return 2
    code, dd0 = api("/api/settings/data_destinations")
    dd0 = clean(dd0)
    note(f"as found: {len(dd0.get('destinations') or [])} destination(s), the simulator's engine speed {rpm0}")
    e0 = e_lines(ring())
    up, started = receiver_start()
    check("the receiver answers on the Pi", up)
    prev = None
    try:
        code, r = api("/api/settings/data_destinations", "PUT",
                      {"enabled": True, "cli": True, "destinations": [row_doc(n) for n in ROWS]})
        check(f"the four rows are accepted ({code})", code == 200, str(r)[:160])
        api("/api/settings/submit", "POST", {})
        time.sleep(8)
        t = wait_up()
        check("the device is back after the restart", t is not None, f"{t:.0f} s" if t else "")
        b0 = boots()
        leg_answers()
        leg_change("change", RPM_MOVED[0])
        prev = leg_silent()
        leg_again(prev)
        prev = None
        leg_change("again", RPM_MOVED[1])
        check("the device rode through the simulator's two reboots (boot count unchanged)", boots() == b0,
              f"{b0} -> {boots()}")
        e1 = e_lines(ring())
        new = [l for l in e1 if l not in e0 and not any(t in l for t in A.ignore_tag)]
        check(f"no new E line in the ring ({len(new)})", not new, " | ".join(x[:100] for x in new[:4]))
    finally:
        print("restoring the simulator and the destinations as found", flush=True)
        try:
            if prev is not None:
                bench_bus.sim_set(**prev)
            sim_set_rpm(rpm0)
            check("restore: the simulator answers with its engine speed as found",
                  sim_rpm() == rpm0 and sim_answers(), f"rpm {sim_rpm()}")
            code, r = api("/api/settings/data_destinations", "PUT", dd0)
            api("/api/settings/submit", "POST", {})
            time.sleep(8)
            t = wait_up()
            check("restore: the destinations back as found and the device up", code == 200 and t is not None, f"{code}")
            code, dd1 = api("/api/settings/data_destinations")
            check("restore: the stored document matches what was found", clean(dd1) == dd0)
        except Exception as e:  # noqa: BLE001
            check("restore ran", False, str(e))
        if started:
            receiver_stop()
    print("DEST RULES " + ("PASS" if not FAILS else "FAIL: " + "; ".join(FAILS)), flush=True)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
