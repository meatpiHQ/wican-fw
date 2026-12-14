#!/usr/bin/env python3
"""The WiCAN's motion sensor against a motor that shakes it on command.

The IMU shaker (a Seeed XIAO ESP32-S3 + a TM6605 haptic driver, its LRA
motor fixed to the WiCAN's case; components/imu_manager/shaker in the MeatPi
components repo, lib/imu_shaker.py here) plays vibrations at known times and
keeps a record of them. This bench plays, reads what the unit published
(`GET /api/events/log`: `imu.bump`, `imu.motion`) and what it measured
(`GET /api/imu`), and holds one against the other:

  quiet      motor still: no bump, no motion event, activity `stationary`
  coupling   a 4 s buzz: the unit's own accelerometer must see it (the spread
             of its samples against the quiet spread and against the wake
             threshold). A motor that does not reach the sensor ends the run
             here as a fault of the rig, not of the firmware
  knocks     single knocks 2.5 s apart: one `imu.bump` per knock, none lost,
             none doubled; every bump within one 200 ms poll of the fastest;
             separate knocks are not sustained motion (no `imu.motion`).
             This leg also maps the unit's clock on the shaker's
  gate       20 clicks in 2 s: 2 to 5 bumps, never two within 500 ms
  levels     five effects of different strength: which of them is a bump at
             this threshold (a note for choosing thresholds, not judged)
  drive      20 s of vibration: bumps, never two within 500 ms, none behind
             it. And, when the unit reports sustained motion or with
             --expect-motion: `imu.motion active` within 10 s, no
             `stationary` while the motor runs, `stationary` at most
             `stationary_s` + 1.5 s after it stopped, one of each, and
             `/api/imu` says the same. A unit that reports none: a note
  the run    the 500 ms gate held for every bump of the run, the event
             manager dropped nothing, no restart, no new E line, quiet again
  WoM off    (--full) knocks with "wake on motion" off are no bumps

The motion sensor applies its settings at a start, so the bench stores
`wom` on, its threshold, `smd` on and `stationary_s`, submits (one planned
restart, none when the unit already has them) and puts the document back as
found at the end (a second restart), in the finally.

THE FIRST RUN ON A UNIT (2026-12-15, testing/imushake.md) failed, with the
motor's mount rattling: there is no PASS on a unit yet. It showed that the
motor reaches the sensor hard (1.4 g on one axis for a buzz), and that the
unit reported no sustained motion for any pattern of this motor (the chip's
detector is made for a moving vehicle; whether it answers real movement on
that unit was not shown that day). So a missing `imu.motion` in the drive
leg is a note unless --expect-motion asks for it. The stand-in (--dry-run,
imu_dut_standin.py) is the bench's own logic, nothing about the WiCAN.

Verdict line: IMU SHAKE PASS / FAIL (a dry run: IMU SHAKE DRY RUN PASS).
Exit 0 pass, 1 fail, 2 the rig (no shaker, no unit, no coupling). Events
with the motor still end the run as a FAIL: the desk may not be quiet, but
it is also what a firmware fault looks like.

python tools/testbench/imu/imu_shake_bench.py --dut localhost:18081 [--threshold 32] [--stationary 5] [--full]
python tools/testbench/imu/imu_shake_bench.py --dry-run [--standin-fault no_gate]
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import imu_shaker  # noqa: E402
from imu_shaker import ShakerError  # noqa: E402

A = None
SH = None
FAILS = []
GATE_MS = 500
POLL_MS = 200
MG_PER_LSB = 3.9
DUT_OFFSET = None      # the PC clock at the unit's ts_us = 0, from the knock leg


class Rig(Exception):
    """The bench cannot go on: a fault of the rig, not of the firmware."""


class Stop(Exception):
    """The later legs would mean nothing: the run ends as a FAIL."""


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


def wait_up(deadline_s=180):
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        try:
            code, _ = api("/api/info", timeout=4, retries=1)
            if code == 200:
                return time.time() - t0
        except Exception:
            pass
        time.sleep(2)
    return None


def clean(d):
    d = dict(d) if isinstance(d, dict) else {}
    for k in ("degraded", "pending_reboot"):
        d.pop(k, None)
    return d


def boots():
    code, h = api("/api/restart/history")
    return h.get("boot_count") if code == 200 and isinstance(h, dict) else None


def e_lines():
    try:
        code, t = api("/api/logs/ring", timeout=8, retries=2)
    except Exception:
        return []
    return [x.strip() for x in t.split("\n") if x.strip().startswith("E (")] if isinstance(t, str) else []


def imu():
    code, d = api("/api/imu", timeout=5, retries=2)
    return d if code == 200 and isinstance(d, dict) else {}


# ---- what the unit published ------------------------------------------------
class Events:
    """The unit's `imu` events since start(), each once, in the order of
    their time on the unit (`ts` in seconds), with the PC time they were
    first seen at."""

    def __init__(self):
        self.floor = 0.0
        self.keys = set()
        self.list = []
        self.dropped0 = None
        self.dropped = None

    def read(self):
        try:
            code, d = api("/api/events/log", timeout=6, retries=1)
        except Exception:
            return []
        if code != 200 or not isinstance(d, dict):
            return []
        self.dropped = (d.get("stats") or {}).get("dropped")
        return d.get("events") or []

    def start(self):
        evs = self.read()
        self.floor = max([e.get("ts_us", 0) for e in evs] or [0])
        self.dropped0 = self.dropped

    def poll(self):
        now = SH.clock()
        for e in self.read():
            key = (e.get("ts_us"), e.get("name"))
            if e.get("source") != "imu" or e.get("ts_us", 0) <= self.floor or key in self.keys:
                continue
            self.keys.add(key)
            self.list.append({"name": e.get("name"), "ts": e["ts_us"] / 1e6, "seen": now,
                              "data": e.get("data") or {}})
        self.list.sort(key=lambda x: x["ts"])

    def mark(self):
        self.poll()
        return max([e["ts"] for e in self.list] or [self.floor / 1e6])

    def since(self, mark, name=None):
        self.poll()
        return [e for e in self.list if e["ts"] > mark and (name is None or e["name"] == name)]


def at(event):
    """An event's time on the PC's clock: through the map of the knock leg,
    else by when it was first seen (within a poll of this bench)."""
    return DUT_OFFSET + event["ts"] if DUT_OFFSET is not None else event["seen"] - 0.25


def clock_map(starts, bumps, window=(POLL_MS + 80) / 1000.0):
    """The PC's clock at the unit's ts = 0, from vibrations and the bumps
    they made: the offset under which the most vibrations have a bump right
    behind them (within one poll), the fastest of those bumps taken as its
    vibration's own time. A bump that belongs to no vibration, a second bump
    for one vibration and a vibration without a bump do not move it (the
    first run on a unit, 2026-12-15: the map was taken from the first bump
    alone when the counts differed, that bump was not a knock's, and every
    later time was 0.6 to 1.1 s off). None without a bump."""
    best = None
    for s in starts:
        for b in bumps:
            off = s - b["ts"]
            hits = sum(1 for k in starts if any(-0.001 <= off + x["ts"] - k <= window for x in bumps))
            if best is None or (hits, off) > best:
                best = (hits, off)
    return best[1] if best else None


def seg_start(seg):
    return SH.pc_time(seg["t_ms"])


def seg_end(seg):
    return SH.pc_time(seg["t_ms"]) + seg["ms"] / 1000.0


def watch(col, tail=1.0, each=None):
    """Until the shaker ended its program and `tail` seconds more: read the
    unit's events twice a second (`each()` runs at every turn)."""
    end = None
    while True:
        col.poll()
        if each:
            each()
        if end is None and SH.status()["state"] == "idle":
            end = SH.clock() + tail
        if end is not None and SH.clock() >= end:
            return
        time.sleep(0.4)


def sample(col, seconds):
    """Accelerometer samples as fast as the route answers."""
    out = []
    end = SH.clock() + seconds
    turn = 0
    while SH.clock() < end:
        d = imu()
        acc = d.get("accel") or {}
        if isinstance(acc, dict) and "x" in acc:
            out.append((acc["x"], acc["y"], acc["z"], d.get("activity")))
        turn += 1
        if turn % 10 == 0:
            col.poll()
        time.sleep(0.02)
    return out


def spread_mg(samples):
    if not samples:
        return [0.0, 0.0, 0.0]
    return [(max(s[i] for s in samples) - min(s[i] for s in samples)) * 1000.0 for i in range(3)]


def fmt(v):
    return " ".join(f"{x:.0f}" for x in v)


# ---- settings ---------------------------------------------------------------
def apply(doc, what):
    """Store the document and submit: the unit restarts only for a change."""
    code, r = api("/api/settings/imu_manager", "PUT", doc)
    check(f"{what}: the settings are accepted ({code})", code == 200, str(r)[:160])
    code, s = api("/api/settings/submit", "POST", {})
    reboot = bool(isinstance(s, dict) and s.get("reboot"))
    if not reboot:
        note(f"{what}: nothing changed, no restart")
        return False
    time.sleep(6)
    t = wait_up()
    check(f"{what}: the unit is back after its restart", t is not None, f"{t + 6:.0f} s" if t else "")
    ready = False
    for _ in range(20):
        if isinstance(imu().get("accel"), dict):
            ready = True
            break
        time.sleep(1)
    check(f"{what}: the motion sensor answers after the restart", ready)
    time.sleep(4)        # the start's own lines and events are out
    return True


def settle(col):
    """Until the unit is stationary again and its event for it is out: a
    vibration of some seconds may count as sustained motion, and its
    `stationary` must not fall into the next leg."""
    for _ in range(A.stationary + 10):
        if imu().get("activity") == "stationary":
            break
        time.sleep(1)
    time.sleep(1.0)
    col.poll()
    return imu().get("activity") == "stationary"


# ---- the legs ---------------------------------------------------------------
def leg_quiet(col):
    mark = col.mark()
    note(f"quiet: {A.quiet} s with the motor still")
    samples = sample(col, A.quiet)
    new = col.since(mark)
    ok = check(f"quiet: no bump and no motion event in {A.quiet} s", not new,
               f"{len(new)} event(s): " + " ".join(e["name"] for e in new[:8]) if new else "")
    act = samples[-1][3] if samples else "?"
    check("quiet: activity is stationary", act == "stationary", str(act))
    quiet = spread_mg(samples)
    note(f"quiet: the samples spread {fmt(quiet)} mg on x y z ({len(samples)} samples)")
    if not ok:
        raise Stop("the unit reports motion with the motor still: a desk that is not quiet, a "
                   "threshold below the sensor's noise, or the fault of 2026-11-06 (a bump every 600 ms)")
    return quiet


def leg_coupling(col, quiet):
    mark = col.mark()
    info = SH.play("buzz 4000")
    time.sleep(0.3)
    samples = sample(col, 3.2)
    SH.wait_idle()
    seg = SH.log(run=info["run"])
    buzz = spread_mg(samples)
    axis = max(range(3), key=lambda i: buzz[i])
    thr = A.threshold * MG_PER_LSB
    note(f"coupling: with the motor on the samples spread {fmt(buzz)} mg on x y z ({len(samples)} "
         f"samples), most on {'xyz'[axis]}; the wake threshold is {thr:.0f} mg")
    ok = check("coupling: the motor reaches the sensor (above the wake threshold and 4 times the quiet spread)",
               len(samples) >= 20 and buzz[axis] >= thr and buzz[axis] >= 4 * max(quiet[axis], 4.0)
               and len(seg) == 1 and seg[0]["ok"] == 1,
               f"{buzz[axis]:.0f} mg on {'xyz'[axis]}, {buzz[axis] / thr:.1f} times the threshold, "
               f"quiet {quiet[axis]:.0f} mg")
    if not ok:
        raise Rig("the motor does not reach the sensor: fix it flat and tight to the unit's case, "
                  "or lower --threshold")
    settle(col)
    states = [str(e["data"].get("state")) for e in col.since(mark, "motion")]
    note("coupling: the 4 s buzz " + ("counted as sustained motion (" + ", ".join(states) + ")" if states
                                     else "did not count as sustained motion"))
    return buzz


def leg_knocks(col):
    global DUT_OFFSET
    settle(col)
    mark = col.mark()
    info = SH.play(f"knock {A.knocks} {A.knock_gap}")
    watch(col, tail=1.2)
    segs = SH.log(run=info["run"])
    bumps = col.since(mark, "bump")
    motion = col.since(mark, "motion")
    starts = [seg_start(s) for s in segs]
    DUT_OFFSET = clock_map(starts, bumps)
    # every bump goes to the knock before it; one from before the first knock is nobody's
    own = [[] for _ in starts]      # per knock: ms from its start to each of its bumps
    stray = []
    for b in bumps:
        i = max((k for k, s in enumerate(starts) if at(b) >= s - 0.05), default=None)
        if i is None:
            stray.append((at(b) - starts[0]) * 1000.0)
        else:
            own[i].append((at(b) - starts[i]) * 1000.0)
    ok = check(f"knocks: {A.knocks} knocks {A.knock_gap} ms apart are {A.knocks} bumps, none lost, none doubled",
               len(segs) == A.knocks and len(bumps) == A.knocks and all(len(o) == 1 for o in own),
               f"{len(bumps)} bumps for {len(segs)} knocks")
    if not ok and bumps and segs:
        note("knocks: ms from each knock to its bumps: "
             + ", ".join(f"{i + 1}: " + (" ".join(f"{x:+.0f}" for x in o) or "none") for i, o in enumerate(own))
             + ("; before the first knock: " + " ".join(f"{x:+.0f}" for x in stray) if stray else ""))
    if bumps and segs:
        late = [o[0] for o in own if o]
        if ok:
            check(f"knocks: every bump within one {POLL_MS} ms poll of the fastest",
                  max(late) <= POLL_MS + 80, "behind the fastest: " + " ".join(f"{x:.0f}" for x in late) + " ms")
        axes = sorted({int(b["data"].get("axes", 0)) for b in bumps})
        check("knocks: every bump names an axis (1 to 7)", all(1 <= a <= 7 for a in axes), f"axes {axes}")
    check("knocks: separate knocks are not sustained motion (no imu.motion event)", not motion,
          " ".join(str(e["data"].get("state")) for e in motion))
    return len(bumps)


def leg_gate(col):
    mark = col.mark()
    info = SH.play("play burst 20")
    watch(col, tail=1.4)
    segs = SH.log(run=info["run"])
    bumps = col.since(mark, "bump")
    gaps = [(b["ts"] - a["ts"]) * 1000.0 for a, b in zip(bumps, bumps[1:])]
    check("gate: 20 clicks in 2 s are 2 to 5 bumps", len(segs) == 20 and 2 <= len(bumps) <= 5,
          f"{len(bumps)} bumps")
    check(f"gate: never two bumps within {GATE_MS} ms", all(g >= GATE_MS - 20 for g in gaps),
          "gaps " + " ".join(f"{g:.0f}" for g in gaps) + " ms")
    if segs and bumps:
        first, last = seg_start(segs[0]), seg_end(segs[-1])
        out = [b for b in bumps if not first - 0.05 <= at(b) <= last + 0.5]
        check("gate: every bump falls into the burst", not out,
              f"{len(out)} outside {last - first:.2f} s of clicks")


def leg_levels(col, names):
    mark = col.mark()
    info = SH.play("play levels")
    watch(col, tail=1.0)
    segs = SH.log(run=info["run"])
    bumps = col.since(mark, "bump")
    said = []
    for s in segs:
        hit = any(-0.05 <= at(b) - seg_start(s) <= 0.5 for b in bumps)
        said.append(f"{names.get(s['effect'], s['effect'])} ({s['ms']} ms) {'yes' if hit else 'no'}")
    note(f"levels: a bump at threshold {A.threshold}? " + ", ".join(said))


def leg_drive(col):
    hold = A.stationary
    check("drive: activity is stationary before it starts", settle(col))
    mark = col.mark()
    acts = []
    info = SH.play(f"play {A.drive_as} {A.drive}")
    note(f"drive: `{A.drive_as} {A.drive}`, then {hold} s to stationary")
    watch(col, tail=hold + 6.0, each=lambda: acts.append((SH.clock(), imu().get("activity"))))
    segs = SH.log(run=info["run"])
    if not segs:
        check("drive: the shaker played it", False)
        return
    start, end = seg_start(segs[0]), seg_end(segs[-1])
    # what the wake detector makes of a vibration that lasts: bumps, throttled, and none behind it
    bumps = col.since(mark, "bump")
    gaps = [(b["ts"] - a["ts"]) * 1000.0 for a, b in zip(bumps, bumps[1:])]
    check(f"drive: the vibration is bumps, never two within {GATE_MS} ms",
          bool(bumps) and all(g >= GATE_MS - 20 for g in gaps),
          f"{len(bumps)} bumps in {end - start:.0f} s" + (f", the shortest gap {min(gaps):.0f} ms" if gaps else ""))
    behind = [at(b) - end for b in bumps if at(b) > end + 0.5]
    check("drive: the bumps end with the vibration", not behind,
          f"{len(behind)} later than 0.5 s after the motor stopped, the last {behind[-1]:.1f} s after it"
          if behind else "")
    motion = col.since(mark, "motion")
    if not motion and not A.expect_motion:
        # the chip's detector of sustained motion did not answer this motor
        # (the first runs on a unit, 2026-12-15: testing/imushake.md)
        note(f"drive: {end - start:.0f} s of vibration were not reported as sustained motion (no imu.motion "
             f"event); --expect-motion makes that a failure")
        said = sorted({str(a) for _, a in acts})
        check("drive: GET /api/imu says what the events say (stationary throughout)", said == ["stationary"],
              " ".join(said))
        return
    active = [e for e in motion if e["data"].get("state") == "active"]
    still = [e for e in motion if e["data"].get("state") == "stationary"]
    took = at(active[0]) - start if active else None
    check(f"drive: sustained vibration is reported as motion within {A.active_within} s",
          took is not None and -0.3 <= took <= A.active_within,
          f"{took:.1f} s after its start" if took is not None else "no imu.motion active")
    early = [e for e in still if at(e) < end - 0.3]
    check("drive: it stays active while the motor runs", bool(active) and not early,
          f"stationary {end - at(early[0]):.1f} s before the end" if early else "")
    after = [e for e in still if at(e) >= end - 0.3]
    delay = at(after[0]) - end if after else None
    check(f"drive: stationary at most {hold} + 1.5 s after the motor stopped",
          delay is not None and delay <= hold + 1.5,
          f"{delay:.1f} s after it" if delay is not None else "no imu.motion stationary")
    check("drive: one active and one stationary, no flapping", len(active) == 1 and len(still) == 1,
          f"{len(active)} active, {len(still)} stationary")
    near_end = [a for t, a in acts if end - 2.0 <= t <= end - 0.2]
    check("drive: GET /api/imu says active near the end of the drive and stationary after it",
          bool(near_end) and near_end[-1] == "active" and bool(acts) and acts[-1][1] == "stationary",
          f"near the end {near_end[-1] if near_end else '-'}, at the end of the leg {acts[-1][1] if acts else '-'}")


def leg_run(col, b0, e0):
    bumps = [e for e in col.list if e["name"] == "bump"]
    gaps = [(b["ts"] - a["ts"]) * 1000.0 for a, b in zip(bumps, bumps[1:])]
    check(f"the run: the {GATE_MS} ms gate held for every one of its {len(bumps)} bumps",
          all(g >= GATE_MS - 20 for g in gaps), f"the shortest gap {min(gaps):.0f} ms" if gaps else "")
    mark = col.mark()
    time.sleep(8)
    late = col.since(mark)
    check("the run: quiet again 8 s after the last vibration", not late, f"{len(late)} event(s)")
    check("the run: the event manager dropped nothing", col.dropped == col.dropped0,
          f"{col.dropped0} -> {col.dropped}")
    b1 = boots()
    check("the run: the unit did not restart", b1 == b0, f"boot count {b0} -> {b1}")
    new = [x for x in e_lines() if x not in e0 and not any(t in x for t in A.ignore_tag)]
    check(f"the run: no new E line in the unit's log ({len(new)})", not new, " | ".join(x[:100] for x in new[:4]))
    st = SH.status()
    check("the run: the shaker's driver took every command", st["i2c_err"] == 0 and st["chip"] == 1,
          f"i2c_err {st['i2c_err']}")


def leg_wom_off(want):
    apply(dict(want, wom=False), "WoM off")
    col = Events()
    col.start()
    mark = col.mark()
    SH.play("knock 4 1000")
    watch(col, tail=1.2)
    bumps = col.since(mark, "bump")
    check("WoM off: knocks are no bumps", not bumps, f"{len(bumps)} bumps")


def main():
    global A, SH
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", help="the unit (through the tunnel: localhost:18081)")
    ap.add_argument("--dry-run", action="store_true", help="the stand-in in place of a unit (imu_dut_standin.py)")
    ap.add_argument("--standin-fault", default="",
                    help="dry run: break one rule (no_gate deaf flap late noisy loose), or nosmd: the stand-in "
                         "reports no sustained motion, as the unit did for this motor")
    ap.add_argument("--port", default="auto", help="the shaker's COM port (auto = by its USB serial number)")
    ap.add_argument("--serial", default=None, help="the shaker's USB serial number")
    ap.add_argument("--threshold", type=int, default=32, help="wom_threshold for the run, 1..255, x 3.9 mg")
    ap.add_argument("--stationary", type=int, default=5, help="stationary_s for the run")
    ap.add_argument("--quiet", type=int, default=20, help="seconds of the quiet leg")
    ap.add_argument("--knocks", type=int, default=6)
    ap.add_argument("--knock-gap", type=int, default=2500, help="ms between two knocks")
    ap.add_argument("--drive", type=int, default=20, help="seconds of the drive leg")
    ap.add_argument("--drive-as", default="drive", choices=("drive", "rumble"), help="the scenario that drives")
    ap.add_argument("--active-within", type=float, default=10.0, help="seconds until imu.motion active")
    ap.add_argument("--expect-motion", action="store_true",
                    help="the drive leg fails when the unit reports no sustained motion (without it: a note)")
    ap.add_argument("--skip-drive", action="store_true", help="leave out the drive leg")
    ap.add_argument("--full", action="store_true", help="also the WoM off leg (one more restart)")
    ap.add_argument("--ignore-tag", action="append", default=[], help="E-line tags to ignore")
    A = ap.parse_args()
    word = "IMU SHAKE DRY RUN" if A.dry_run else "IMU SHAKE"
    if not A.dry_run and not A.dut:
        ap.error("--dut or --dry-run")
    try:
        SH = imu_shaker.Shaker(A.port, A.serial)
    except ShakerError as e:
        print(f"{word} FAIL: the shaker: {e}")
        return 2
    standin = None
    rig = None
    try:
        st = SH.status()
        print(f"shaker: {SH.port} fw {SH.info.get('fw')} {st['state']}, driver {'present' if st['chip'] else 'ABSENT'}",
              flush=True)
        if st["state"] != "idle" or not st["chip"]:
            print(f"{word} FAIL: the shaker is {st['state']}" + ("" if st["chip"] else ", its motor driver does not answer"))
            return 2
        SH.sync()
        if A.dry_run:
            import imu_dut_standin
            standin = imu_dut_standin.StandIn(SH, A.standin_fault)
            A.dut = standin.address
            print(f"DRY RUN: the stand-in at {A.dut}" + (f", fault `{A.standin_fault}`" if A.standin_fault else "")
                  + ", NOT a WiCAN", flush=True)
        if wait_up(30) is None:
            print(f"{word} FAIL: the unit does not answer at {A.dut}")
            return 2
        code, info = api("/api/info")
        print("DUT:", info.get("device_id"), info.get("fw_build"), flush=True)
        code, found = api("/api/settings/imu_manager")
        imu0 = clean(found)
        if code != 200 or "wom_threshold" not in imu0 or not isinstance(imu().get("accel"), dict):
            print(f"{word} FAIL: no motion sensor on the unit (GET /api/settings/imu_manager {code}, "
                  f"GET /api/imu {imu()})")
            return 2
        note("as found: " + json.dumps(imu0, sort_keys=True))
        names = {e["effect"]: e["name"] for e in SH.effects()}
        want = dict(imu0, enabled=True, smd=True, wom=True, wom_threshold=A.threshold,
                    smd_sensitivity=0, stationary_s=A.stationary)
        try:
            apply(want, "setup")
            b0 = boots()
            e0 = e_lines()
            col = Events()
            col.start()
            quiet = leg_quiet(col)
            leg_coupling(col, quiet)
            leg_knocks(col)
            leg_gate(col)
            leg_levels(col, names)
            if not A.skip_drive:
                leg_drive(col)
            leg_run(col, b0, e0)
            if A.full:
                leg_wom_off(want)
        except Stop as e:
            check("the legs behind it were not run", False, str(e))
        except Rig as e:
            rig = str(e)
            check("the rig", False, rig)
        except ShakerError as e:
            rig = str(e)
            check("the shaker held through the run", False, rig)
        finally:
            print("restoring the motion sensor's settings as found", flush=True)
            try:
                try:
                    SH.stop()
                except ShakerError:
                    pass
                apply(imu0, "restore")
                code, back = api("/api/settings/imu_manager")
                check("restore: the stored document matches what was found", clean(back) == imu0)
            except Exception as e:  # noqa: BLE001
                check("restore ran", False, str(e))
    finally:
        if standin:
            standin.close()
        SH.close()
    print(f"{word} " + ("PASS" if not FAILS else "FAIL: " + "; ".join(FAILS))
          + (" (the stand-in, not a WiCAN)" if A.dry_run else ""), flush=True)
    if rig:
        return 2
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
