#!/usr/bin/env python3
"""CAN auto-baud and bus-guard bench (TASK_j1939_wwh.md, phase 2).

The claim under test: the DUT never destroys the traffic of a bus it cannot
read, with its native CAN controller or through the OBD chip, and it finds
the bitrate of a live bus by listening.

A CAN node at the wrong bitrate answers every frame with an error frame; the
sender retransmits until it is bus-off (measured before the fix: 445 error
frames a second with the DUT at 500k on a 250k bus, listen-only included).
So the judge is the wire, not the DUT's word: the PCAN adapter keeps the bus
alive (29-bit id 18FF1021, --fps frames a second), the ECU simulator at the
same bitrate is the ACK source, and the adapter counts the error frames it
sees and the frames of its own that made it. Every leg stages settings on
the DUT, submits (the DUT restarts), and asserts the observed state in
/api/can and /api/autopid plus the error frames on the wire, across the
restart and in a steady window.

Legs (bus / DUT setting):
  native controller (can_manager), autopid off
   n1  500k live / 500 normal   running, bitrate proven by frames, receives
   n2  500k live / 250 normal   mismatch: listen-only, nothing destroyed; the
                                restart out of a running normal node is clean
   n3  500k live / 250 silent   mismatch, nothing destroyed
   n4  500k live / auto         detects 500, runs
   n5  the bus moves to 250k under the running auto node: demoted, detects
                                250 (METRIC: what the demotion cost)
   n6  250k live / 500 normal   mismatch, nothing destroyed
   n7  250k live / 500 silent   mismatch, nothing destroyed
   n8  250k live / 250 normal   running, bitrate proven by frames
   n9  250k silent / auto       stays listen-only without a bitrate; traffic
                                starts: detected (METRIC: detection time)
   n10 250k silent / 500 normal runs as configured (a gatewayed OBD port
                                is silent); 250k traffic starts: demoted
                                (METRIC: cost) and it stays listen-only when
                                the bus falls silent again
   n11 auto + silent, the adapter alone talks at every bitrate of the
                                setting in turn (125, 1000, 100, 83.3, 95.2,
                                33.3, 500, 250): each one is found and read
                                (the walk, the bit timing of every rate)
   n12 auto + silent, traffic at 800k (no candidate reads it): every
                                candidate is tried, round after round, the
                                node never claims a bitrate
   n13 the same bouncing node, its status asked for from four threads at
                                once (GET /api/can) for a minute: no reset.
                                Until 2026-10-05 a status read on a node the
                                link policy was deleting loaded through a
                                NULL register pointer: about one panic in
                                150 s of this (and the "unexplained" reset
                                of the EU truck bench's first run)
  OBD chip (autopid's bus guard), can_manager off
   c0  500k live / protocol Automatic: polls answered, the vehicle store
                                holds protocol 6
   c1  250k live / protocol 6 (pinned): parked before the first request,
                                nothing written to the chip, chip jobs
                                refused with the guard's sentence
   c2  250k live / Automatic, the store says 6, a POWER-ON (the boot in
                                which the unit looks for the car, since
                                2026-12-10): the chip's search is used,
                                polls answered, the store learns 8
   c3  250k silent at boot / protocol 6, then traffic: parked at the first
                                look that reads frames (METRIC: cost)
   c4  silent at boot / protocol 6, then traffic at 800k (neither 500 nor
                                250 reads it): parked as unreadable although
                                the chip's own unanswered requests sound the
                                same; polling resumes when the traffic stops
   c5  250k live / Automatic, nothing standard answers (the simulator only
                                acknowledges: a J1939 truck's bus as the chip
                                sees it); a detection that names a car
                                profile pinned on protocol 6, as the Quick
                                Setup sends it: the profile's protocol and
                                requests stay off the bus, the guard counts
                                the refusal and the job says why. Until
                                2026-11-10 the job's profile probe did not
                                ask the guard. The simulator's K-line and
                                J1850 ECUs are off for the leg (a detection
                                walks those buses behind CAN)
  OBD chip (autopid's bus guard), can_manager ON (2026-11-13)
   c6  250k silent at boot / the unit's own CAN node at 500 normal, protocol
                                6, then thin traffic (20 frames a second):
                                the node cannot read it and its counters may
                                be deaf by then (the chip's own unanswered
                                requests are an error storm to it); the guard
                                hears the RX line itself with the chip quiet
                                and parks, and stays parked
  restore: the simulator, the vehicle store's protocol and every setting as
  found.

Run on the PC (IDF venv python: python-can + the PCAN on the DUT's bus, the
simulator's REST over its USB network link, the DUT's HTTP through the tunnel):
  python can_autobaud_bench.py [dut host[:port]] [--sim http://10.8.8.1]
        [--pcan PCAN_USBBUS1] [--fps 200] [--window 8] [--only n1,c3,...]
Takes about 10 minutes (21 DUT restarts, 2 power-ons, 5 simulator restarts).

The simulator cannot leave the bus (its CAN controller survives a software
restart and keeps acknowledging at its last bitrate, "enabled": false or
not), so the legs at other bitrates run with the DUT listen-only: there the
adapter's frames go unacknowledged and it repeats them at line rate, which
a listener reads as traffic.
Expected final line: CAN AUTOBAUD PASS   (--only prints CAN AUTOBAUD PARTIAL)
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import can

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "lib"))
import bench_bus  # noqa: E402
import bench_psu  # noqa: E402
from pcbench import boots_settled, unplanned_boots  # noqa: E402

DUT = "localhost:8081"
SIM = bench_bus.SIM_URL
PCAN = bench_bus.PCAN_DUT_BUS   # PCAN_USBBUS1, or the WICAN_PCAN_DUT variable
FPS = 200
WINDOW = 8.0
ONLY = None
args = sys.argv[1:]
i = 0
while i < len(args):
    if args[i] == "--sim":
        SIM = args[i + 1]; i += 2
    elif args[i] == "--pcan":
        PCAN = args[i + 1]; i += 2
    elif args[i] == "--fps":
        FPS = int(args[i + 1]); i += 2
    elif args[i] == "--window":
        WINDOW = float(args[i + 1]); i += 2
    elif args[i] == "--only":
        ONLY = [x.strip() for x in args[i + 1].split(",") if x.strip()]; i += 2
    else:
        DUT = args[i]; i += 1
BASE = "http://" + DUT

ALL_LEGS = ["c0", "n1", "n2", "n3", "n4", "n5", "n6", "n7", "n8", "n9", "n10",
            "n11", "n12", "n13", "c1", "c2", "c3", "c4", "c5", "c6"]
LEG_BUS = {"c0": 500, "n1": 500, "n2": 500, "n3": 500, "n4": 500, "n5": 500,
           "n6": 250, "n7": 250, "n8": 250, "n9": 250, "n10": 250,
           "n11": 250, "n12": 250, "n13": 250, "c1": 250, "c2": 250, "c3": 250,
           "c4": 250, "c5": 250, "c6": 250}
# c5: a car profile as the Quick Setup names it with a detection, pinned on
# a 500 kbit/s protocol (its init, and a request's own init)
PROFILE_500 = {"profile": "Bench: a car at 500 kbit/s", "name": "Bench 500",
               "protocol": "6", "init": "ATSP6;ATAT1;",
               "cmds": [{"cmd": "2101", "init": "ATSP6;ATSH7E4;"}, "220101",
                        {"cmd": "22F190", "init": "ATSH7E0;"}]}
# n11: the adapter's bitrates in the order the node does NOT try them, the
# bus's own last (the simulator, at 250k, acknowledges there again)
WALK_RATES = [125, 1000, 100, 83, 95, 33, 500, 250]

# Limits. A node that already transmits (normal mode) and meets traffic it
# cannot read destroys frames until the link policy takes its TX pin away:
# CAN_AB_BAD_MIN (8) receive errors wake the RX task, the node is rebuilt
# listen-only. The cost on the wire is the frames destroyed until then.
DEMOTE_BOUND = 16     # measured 5 and 6 (2026-10-03)
# The chip's request that is on the wire at the moment a silent bus wakes up
# cannot be called back; every later one is preceded by a look at the bus.
# Such a request, acknowledged by nobody, repeats at line rate for about
# 60 ms: 280 to 1100 bus errors as the adapter counts them, one request every
# 670 ms (measured 2026-11-13; until then the limit was taken for "one
# request's attempts" and passed whenever the traffic began between two
# requests, nine runs in ten). c3 starts its traffic right behind a request,
# so whatever the wire shows after that is a request the guard let out.
CHIP_BOUND = 40       # far below one request; measured 0
# c5: the simulator's ECUs on the other pins (their settings groups and the
# key that takes each one off the bus)
PRECAN_OFF = {"kline": {"enabled": False}, "j1850": {"mode": "off"}}
# c6: the unit's own CAN node as its owner would switch it on, and traffic
# ten times thinner than the other legs'. Where that node still talks when
# the traffic starts it destroys the first frame until its watch window ends
# (measured 127 bus errors in 20 ms, the node's own part: n10 measures a
# node alone); nothing of that is the chip's.
NODE_500 = {"enabled": True, "baud": "500", "silent": False}
THIN_FPS = 20
NODE_BOUND = 200
# tags whose E lines are this feature's (a bench fails on its own tags only)
OWN_TAGS = ("can_manager", "can_core", "autopid", "obd_chip", "twai",
            "esp_twai")

fails = []
metrics = []


class Bench(Exception):
    """The rig did not do what a step needs: the run cannot go on."""


def check(name, ok, detail=""):
    print(("PASS" if ok else "FAIL") + ": " + name
          + (f"  ({detail})" if detail != "" else ""), flush=True)
    if not ok:
        fails.append(name)
    return ok


def metric(name, value, unit=""):
    metrics.append((name, value, unit))
    print(f"METRIC {name}={value}{(' ' + unit) if unit else ''}", flush=True)


# ---- the DUT over HTTP ----------------------------------------------------------

def api(path, method="GET", body=None, timeout=8):
    """(status, json or text); (0, reason) when the DUT does not answer."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code, text = r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError, ValueError) as e:
        return 0, str(e)
    if text.strip().startswith(("{", "[")):
        try:
            return code, json.loads(text)
        except ValueError:
            pass
    return code, text


def get(path, tries=6):
    """GET that rides out a WiFi hiccup; Bench when the DUT stays away."""
    last = None
    for _ in range(tries):
        code, r = api(path)
        if code == 200:
            return r
        last = (code, r)
        time.sleep(1.5)
    raise Bench(f"GET {path}: {last}")


def settings(name):
    doc = get(f"/api/settings/{name}")
    return {k: v for k, v in doc.items()
            if k not in ("degraded", "pending_reboot")}


def stage(name, vals):
    """GET, modify, PUT, read back. True when something changed."""
    cur = settings(name)
    new = dict(cur)
    new.update(vals)
    if new == cur:
        return False
    code, r = api(f"/api/settings/{name}", "PUT", new)
    if code != 200:
        raise Bench(f"PUT {name}: HTTP {code} {r}")
    back = settings(name)
    bad = {k: back.get(k) for k in vals if back.get(k) != vals[k]}
    if bad:
        raise Bench(f"{name} did not stage {vals}: reads {bad}")
    return True


def boot_count():
    code, st = api("/api/status", timeout=4)
    return st.get("boot_count") if code == 200 and isinstance(st, dict) \
        else None


restarts = [0]
cuts = []                       # power_on(): the status on both sides of each cut
cut_notes = []                  # unplanned boots the tracker named before a cut
kept_e = set()                  # E lines read before a cut: the cut empties the log ring
psu_box = [None]                # the bench supply, opened at the first cut
st_start = [None]               # /api/status as found (main)


def power_on(why, hold_s=4.0):
    """A real power-on: the bench supply off for `hold_s` seconds and on
    again. Returns the time the DUT answered again.

    The vehicle store follows the car at a LOOK, and the unit looks behind a
    power-on only (2026-12-10, GitHub issue #1126: after a restart it takes
    the car it identified as the car on the plug and asks nothing of its
    own). So a leg that wants the store to learn another protocol (c2, and
    the restore's way back) cuts the supply; with a restart the store kept
    its 6 on the 250k bus. The cut empties the log ring and the unit counts
    its boots from 1 again: the ring's E lines are kept before it, and the
    closing check settles the counts at every cut (pcbench.boots_settled)."""
    kept_e.update(own_e_lines())
    before = get("/api/status")
    base = cuts[-1]["after"] if cuts else st_start[0]
    lost = unplanned_boots(api("/api/restart/history", timeout=15)[1],
                           (base or {}).get("boot_count", 0))
    if lost:
        cut_notes.append(f"before the power-on for {why}{lost}")
    if psu_box[0] is None:
        psu_box[0] = bench_psu.open_psu(verbose=False)
    psu_box[0].hold_off(hold_s)
    end = time.time() + 150
    while time.time() < end:
        code, st = api("/api/status", timeout=4)
        if code == 200 and isinstance(st, dict) and isinstance(st.get("boot_count"), int):
            cuts.append({"why": why, "before": before, "after": st, "restarts": restarts[0]})
            return time.time()
        time.sleep(1)
    raise Bench(f"the DUT did not come back within 150 s of the power-on for {why}")


def apply(changes, fresh=False):
    """Stage `changes` ({component: {key: value}}) and submit: the DUT
    restarts. Returns (t_submit, t_back). When the settings already were
    what the leg needs: (now, now) and no restart, unless `fresh` asks for
    one (a leg that judges what happens from boot)."""
    changed = [n for n, v in changes.items() if stage(n, v)]
    if not changed and not fresh:
        now = time.time()
        return now, now
    b0 = boot_count()
    if b0 is None:
        raise Bench("no boot_count before a restart")
    t_submit = time.time()
    # the reply can lose to the restart
    api("/api/settings/submit" if changed else "/api/restart", "POST", {})
    time.sleep(3)
    while time.time() - t_submit < 150:
        b = boot_count()
        if b is not None and b != b0:
            restarts[0] += 1
            return t_submit, time.time()
        time.sleep(1)
    raise Bench("the DUT did not come back within 150 s of a restart")


def can_state():
    return get("/api/can")


def can_wait(pred, secs, step=0.25):
    """Poll /api/can until pred holds. (last answer, held, seconds)."""
    t0 = time.time()
    st = {}
    while True:
        code, r = api("/api/can", timeout=4)
        if code == 200 and isinstance(r, dict):
            st = r
            if pred(st):
                return st, True, time.time() - t0
        if time.time() - t0 >= secs:
            return st, False, time.time() - t0
        time.sleep(step)


def autopid():
    return get("/api/autopid")


def autopid_wait(pred, secs, step=0.5):
    t0 = time.time()
    ap = {}
    while True:
        code, r = api("/api/autopid", timeout=6)
        if code == 200 and isinstance(r, dict):
            ap = r
            if pred(ap):
                return ap, True, time.time() - t0
        if time.time() - t0 >= secs:
            return ap, False, time.time() - t0
        time.sleep(step)


def chip_tx():
    """Bytes written to the OBD chip since boot."""
    return get("/api/obd_chip")["uart"]["tx_bytes"]


def store_protocol():
    v = get("/api/autopid/vehicles")
    for e in v.get("vehicles", []):
        if e.get("current"):
            return e.get("protocol")
    return None


def link(st):
    return (f"state={st.get('state')} listen_only={st.get('listen_only')} "
            f"verified={st.get('verified')} baud={st.get('baud_kbps')} "
            f"detected={st.get('baud_detected')}")


def guard(ap):
    g = ap.get("bus_guard", {})
    s = ap.get("stats", {})
    return (f"bus={g.get('bus')}/{g.get('bus_kbps')} "
            f"verdict={g.get('verdict')} parked={g.get('parked')} "
            f"paused_bus={s.get('paused_bus')} polls_ok={s.get('polls_ok')} "
            f"failed={s.get('polls_failed')}")


def own_e_lines():
    """E lines of this feature's tags in the DUT's log ring."""
    code, t = api("/api/logs/ring", timeout=15)
    if code != 200 or not isinstance(t, str):
        return []
    out = []
    for ln in t.splitlines():
        ln = ln.replace("\x1b[0;31m", "").replace("\x1b[0m", "")
        if not ln.startswith("E ("):
            continue
        tag = ln.split(") ", 1)[1].split(":", 1)[0].strip() if ") " in ln \
            else ""
        if tag in OWN_TAGS:
            out.append(ln)
    return out


# ---- the wire: PCAN as traffic source and judge -------------------------------------

class Wire:
    """PCAN reports two things as error frames: a bus error it saw (the id
    is the kind: 1 bit, 2 form, 4 stuff, 8 other) and, with id 0, every
    later change of its error counters. One frame destroyed on the bus is
    one bus error and eight count-downs; only bus errors are counted."""
    ID = 0x18FF1021

    def __init__(self, channel):
        self.channel = channel
        self.bus = None
        self.kbit = 0
        self.fps = 0
        self.lock = threading.Lock()
        self.err = []       # arrival time of every bus error
        self.echo = []      # ... of every frame of ours that made it
        self.sent = []      # when each frame was handed to the adapter
        self.tx_fail = 0
        self._stop = None
        self._threads = []

    def open(self, kbit):
        self.close()
        self.bus = can.Bus(interface="pcan", channel=self.channel,
                           bitrate=kbit * 1000, auto_reset=True,
                           receive_own_messages=True)
        self.kbit = kbit
        self.fps = 0
        self._stop = threading.Event()
        self._threads = [threading.Thread(target=self._send, daemon=True),
                         threading.Thread(target=self._recv, daemon=True)]
        for t in self._threads:
            t.start()

    def close(self):
        if self.bus is None:
            return
        self._stop.set()
        for t in self._threads:
            t.join(timeout=2)
        try:
            self.bus.shutdown()
        except can.CanError:
            pass
        self.bus = None
        self.fps = 0

    def traffic(self, fps):
        """Frames a second from now on; 0 = the adapter only listens."""
        self.fps = fps

    def _send(self):
        n = 0
        nxt = time.perf_counter()
        while not self._stop.is_set():
            fps = self.fps
            if fps <= 0:
                time.sleep(0.01)
                nxt = time.perf_counter()
                continue
            try:
                self.bus.send(can.Message(
                    arbitration_id=self.ID, is_extended_id=True,
                    data=n.to_bytes(4, "little") + b"\x00" * 4))
                n += 1
                with self.lock:
                    self.sent.append(time.time())
            except can.CanError:
                with self.lock:
                    self.tx_fail += 1
                time.sleep(0.002)
            nxt += 1.0 / fps
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)
            elif d < -0.05:
                nxt = time.perf_counter()   # far behind (a busy PC): no burst

    def _recv(self):
        while not self._stop.is_set():
            try:
                m = self.bus.recv(timeout=0.05)
            except can.CanError:
                continue
            if m is None:
                continue
            now = time.time()
            with self.lock:
                if m.is_error_frame:
                    if m.arbitration_id != 0:
                        self.err.append(now)
                elif m.arbitration_id == self.ID and m.is_extended_id:
                    self.echo.append(now)

    def behind_a_burst(self, secs=3.0, quiet=0.03):
        """Wait until bus errors were seen and then none for `quiet` seconds:
        the moment right behind a burst (a request of the OBD chip that nobody
        acknowledges repeats at line rate, and a listening adapter at another
        bitrate counts it as one). False when none came within `secs`."""
        t0 = time.time()
        while time.time() - t0 < secs:
            with self.lock:
                last = self.err[-1] if self.err else 0
            if last >= t0 and time.time() - last >= quiet:
                return True
            time.sleep(0.002)
        return False

    def errors(self, t0, t1=None):
        t1 = time.time() if t1 is None else t1
        with self.lock:
            return sum(1 for t in self.err if t0 <= t < t1)

    def error_span(self, t0, t1=None):
        """'first..last' offsets (s after t0) of the error frames in a
        window, for the detail of a failed check."""
        t1 = time.time() if t1 is None else t1
        with self.lock:
            ts = [t - t0 for t in self.err if t0 <= t < t1]
        return f"at +{ts[0]:.2f}..+{ts[-1]:.2f} s" if ts else ""

    def on_bus(self, t0, t1=None):
        t1 = time.time() if t1 is None else t1
        with self.lock:
            return sum(1 for t in self.echo if t0 <= t < t1)

    def given(self, t0, t1=None):
        """Frames handed to the adapter in a window."""
        t1 = time.time() if t1 is None else t1
        with self.lock:
            return sum(1 for t in self.sent if t0 <= t < t1)

    def flows(self, t0, t1=None):
        """(ok, text): the traffic of a window made it to the bus. Judged
        against what the adapter was given (a busy PC sends less than --fps)
        with a few frames of slack for the window's edges."""
        t1 = time.time() if t1 is None else t1
        k, n = self.on_bus(t0, t1), self.given(t0, t1)
        ok = n >= 0.5 * FPS * (t1 - t0) and k >= 0.97 * n - 5
        return ok, f"{k} of {n} frames on the bus in {t1 - t0:.0f} s"


def bus_healthy(wire, tag):
    """The precondition of a live-bus leg: the traffic flows, nothing on the
    bus objects (the simulator ACKs, the DUT is harmless)."""
    t0 = time.time()
    time.sleep(3)
    e = wire.errors(t0)
    ok, text = wire.flows(t0)
    good = check(f"{tag}_bus_healthy", e == 0 and ok,
                 f"{wire.kbit}k: {text}, {e} error frames")
    if not good and wire.on_bus(t0) < 0.1 * wire.given(t0):
        # 2026-11-13: a whole run was red from here, and its detections
        # moved the chip's stored protocol, because channel 1 sat on the
        # simulator's other connector
        print(f"NOTE: next to nothing of the adapter's traffic was "
              f"acknowledged on {wire.channel}: it is not on the DUT's bus. "
              f"Its two plugs may be swapped (channel 1 belongs on the "
              f"simulator's DB9 J2, channel 2 on J3): swap them back, or "
              f"run on the other channel (--pcan PCAN_USBBUS2 here, the "
              f"variable WICAN_PCAN_DUT for the stage). No line below this "
              f"one says anything about the DUT.", flush=True)
    return good


def steady(wire, tag, t_submit, extra=""):
    """A steady window on a live bus: (before, after) of /api/can, with the
    two wire checks every live-bus leg makes."""
    a = can_state()
    t0 = time.time()
    time.sleep(WINDOW)
    t1 = time.time()
    b = can_state()
    e_restart = wire.errors(t_submit, t0)
    e_steady = wire.errors(t0, t1)
    k = wire.on_bus(t0, t1)
    ok, text = wire.flows(t0, t1)
    check(f"{tag}_wire_restart", e_restart == 0,
          f"{e_restart} error frames from the submit to the steady window "
          f"{wire.error_span(t_submit, t0)}")
    check(f"{tag}_wire_steady", e_steady == 0 and ok,
          f"{e_steady} error frames, {text}{extra}")
    return a, b, k


# ---- native controller legs ----------------------------------------------------------

def running_at(kbit):
    return lambda s: (s.get("state") == "running" and s.get("verified")
                      and not s.get("listen_only")
                      and s.get("baud_detected") == kbit)


def mismatched(s):
    return (s.get("state") == "mismatch" and s.get("listen_only")
            and not s.get("verified"))


def native(tag, wire, baud, silent, want_run):
    print(f"--- {tag}: bus {wire.kbit}k live, can_manager baud={baud} "
          f"silent={silent}", flush=True)
    t_submit, _ = apply({"autopid": {"enabled": False},
                         "can_manager": {"enabled": True, "baud": str(baud),
                                         "silent": silent}})
    pred = running_at(wire.kbit) if want_run else mismatched
    st, ok, took = can_wait(pred, 15)
    check(f"{tag}_state", ok, f"{link(st)} after {took:.1f} s")
    a, b, k = steady(wire, tag, t_submit)
    drx = b.get("rx", 0) - a.get("rx", 0)
    dbad = b.get("rx_bad", 0) - a.get("rx_bad", 0)
    if want_run:
        check(f"{tag}_receives", 0.9 * k <= drx <= 1.1 * k + 20,
              f"rx +{drx} for {k} frames on the bus, rx_bad +{dbad}")
    else:
        check(f"{tag}_reads_nothing", drx == 0 and dbad > 0 and mismatched(b),
              f"rx +{drx}, rx_bad +{dbad}, {link(b)}")
    return b


def leg_n5(wire):
    print("--- n5: the bus moves to 250k under the running auto node",
          flush=True)
    a = can_state()
    if not check("n5_precondition", running_at(500)(a) and a.get("baud_auto"),
                 link(a)):
        return
    wire.traffic(0)
    time.sleep(0.5)
    wire.close()
    bench_bus.sim_set(bitrate=250, base=SIM)
    wire.open(250)
    time.sleep(1)
    quiet = can_state()
    check("n5_silence_keeps_the_node", running_at(500)(quiet), link(quiet))
    t_live = time.time()
    wire.traffic(FPS)
    st, ok, took = can_wait(running_at(250), 15, step=0.1)
    time.sleep(0.5)
    cost = wire.errors(t_live)
    check("n5_redetected", ok, f"{link(st)} after {took:.1f} s")
    metric("n5_demotion_cost", cost, "error frames")
    metric("n5_redetect_ms", int(took * 1000))
    check("n5_cost_bounded", cost <= DEMOTE_BOUND,
          f"{cost} error frames {wire.error_span(t_live)}, "
          f"limit {DEMOTE_BOUND}")
    check("n5_demoted_once",
          st.get("link_demotions", 0) - a.get("link_demotions", 0) == 1,
          f"link_demotions {a.get('link_demotions')} -> "
          f"{st.get('link_demotions')}")
    t0 = time.time()
    time.sleep(WINDOW)
    e = wire.errors(t0)
    ok, text = wire.flows(t0)
    check("n5_wire_steady", e == 0 and ok, f"{e} error frames, {text}")


def leg_n9(wire):
    print("--- n9: silent 250k bus, can_manager baud=auto; then traffic",
          flush=True)
    wire.traffic(0)
    time.sleep(0.5)
    apply({"autopid": {"enabled": False},
           "can_manager": {"enabled": True, "baud": "auto", "silent": False}},
          fresh=True)
    time.sleep(4)
    st = can_state()
    check("n9_silent_stays_listening",
          st.get("state") == "detecting" and st.get("listen_only")
          and not st.get("verified") and st.get("baud_detected") == 0,
          link(st))
    t_live = time.time()
    wire.traffic(FPS)
    st, ok, took = can_wait(running_at(250), 15, step=0.1)
    check("n9_detected", ok, f"{link(st)} after {took:.2f} s")
    metric("n9_detect_ms", int(took * 1000))
    time.sleep(WINDOW)
    e = wire.errors(t_live)
    check("n9_wire", e == 0, f"{e} error frames since the traffic started "
          f"{wire.error_span(t_live)}")


def leg_n10(wire):
    print("--- n10: silent 250k bus, can_manager baud=500 normal; then "
          "250k traffic", flush=True)
    wire.traffic(0)
    time.sleep(0.5)
    apply({"autopid": {"enabled": False},
           "can_manager": {"enabled": True, "baud": "500", "silent": False}},
          fresh=True)
    st, ok, took = can_wait(
        lambda s: s.get("state") == "running" and not s.get("listen_only"), 10)
    check("n10_silent_runs_as_configured", ok and not st.get("verified"),
          f"{link(st)} after {took:.1f} s")
    a = st
    t_live = time.time()
    wire.traffic(FPS)
    st, ok, took = can_wait(lambda s: s.get("listen_only"), 10, step=0.1)
    time.sleep(0.5)
    cost = wire.errors(t_live)
    check("n10_demoted", ok and mismatched(st),
          f"{link(st)} after {took:.2f} s")
    metric("n10_demotion_cost", cost, "error frames")
    check("n10_cost_bounded", cost <= DEMOTE_BOUND,
          f"{cost} error frames {wire.error_span(t_live)}, "
          f"limit {DEMOTE_BOUND}")
    t0 = time.time()
    time.sleep(WINDOW)
    e = wire.errors(t0)
    ok, text = wire.flows(t0)
    check("n10_wire_steady", e == 0 and ok, f"{e} error frames, {text}")
    # the bus falls silent again: a node that was bitten keeps listening
    wire.traffic(0)
    time.sleep(3)
    st = can_state()
    check("n10_stays_listen_only_after_silence", st.get("listen_only"),
          link(st))
    t1 = time.time()
    wire.traffic(FPS)
    time.sleep(3)
    e = wire.errors(t1)
    st = can_state()
    check("n10_second_wave_untouched",
          e == 0 and st.get("link_demotions", 0)
          - a.get("link_demotions", 0) == 1,
          f"{e} error frames, link_demotions "
          f"{a.get('link_demotions')} -> {st.get('link_demotions')}")


def leg_n11(wire):
    print("--- n11: can_manager baud=auto silent; the adapter alone at every "
          "bitrate of the setting", flush=True)
    wire.traffic(0)
    time.sleep(0.5)
    apply({"autopid": {"enabled": False},
           "can_manager": {"enabled": True, "baud": "auto", "silent": True}})
    slowest = 0

    for kbit in WALK_RATES:
        wire.open(kbit)
        a = can_state()
        wire.traffic(40)
        st, ok, took = can_wait(
            lambda s, k=kbit: s.get("verified") and s.get("listen_only")
            and s.get("baud_detected") == k, 15, step=0.2)
        slowest = max(slowest, took)
        time.sleep(2)
        b = can_state()
        wire.traffic(0)
        time.sleep(0.2)
        drx = b.get("rx", 0) - a.get("rx", 0)
        dbad = b.get("rx_bad", 0) - a.get("rx_bad", 0)
        check(f"n11_reads_{kbit}k", ok and drx >= 50 and b.get("listen_only"),
              f"{link(st)} after {took:.1f} s, rx +{drx}, rx_bad +{dbad}, "
              f"switches {a.get('link_switches')} -> "
              f"{b.get('link_switches')}")

    metric("n11_slowest_detect_ms", int(slowest * 1000))
    # the walk's 1000 kbit/s candidate on a slow bus hears a bit error every
    # few bit times: a receive-error storm that starved the tick and reset
    # the chip (interrupt watchdog) until 2026-10-03; the driver now masks the
    # controller's interrupts past 20 000 errors/s and the policy bounces the
    # deaf node. The storms must be counted (the throttle engaged) and the
    # DUT must not have rebooted (the closing no_unexpected_reset check)
    st = can_state()
    metric("n11_error_storms", st.get("rx_storms", 0))
    check("n11_error_storms_throttled", st.get("rx_storms", 0) >= 1,
          f"rx_storms {st.get('rx_storms')} (absent = older firmware)")
    wire.close()


def leg_n12(wire):
    print("--- n12: can_manager baud=auto silent; traffic at 800k, which no "
          "candidate reads", flush=True)
    apply({"autopid": {"enabled": False},
           "can_manager": {"enabled": True, "baud": "auto", "silent": True}})
    wire.open(800)
    a = can_state()
    wire.traffic(40)
    # the node may still run at the last bitrate it proved (n11 ends at 250k)
    st, gone, took = can_wait(lambda s: not s.get("verified"), 5, step=0.1)
    check("n12_lets_go_of_the_old_bitrate", gone,
          f"{link(st)} after {took:.1f} s")
    claimed = []
    states = set()
    end = time.time() + 10

    while time.time() < end:
        st = can_state()
        states.add(st.get("state"))

        if st.get("verified") or not st.get("listen_only"):
            claimed.append(link(st))

        time.sleep(0.25)

    b = can_state()
    wire.traffic(0)
    time.sleep(0.2)
    wire.close()
    dsw = b.get("link_switches", 0) - a.get("link_switches", 0)
    check("n12_never_claims_a_bitrate", not claimed and
          b.get("baud_detected") in (0, 250),
          claimed[0] if claimed else link(b))
    check("n12_tries_every_candidate", dsw >= 8,
          f"link_switches +{dsw} in 10 s, rx +"
          f"{b.get('rx', 0) - a.get('rx', 0)}, rx_bad +"
          f"{b.get('rx_bad', 0) - a.get('rx_bad', 0)}, rx_deaf +"
          f"{b.get('rx_deaf', 0) - a.get('rx_deaf', 0)}")
    check("n12_says_unreadable", "mismatch" in states,
          f"states seen: {sorted(x for x in states if x)}")
    wire.open(250)      # the bus as the next leg expects it


STATUS_READERS = 4
STATUS_READ_S = 60


def leg_n13(wire):
    print("--- n13: the bouncing node of n12, GET /api/can from "
          f"{STATUS_READERS} threads for {STATUS_READ_S} s", flush=True)
    apply({"autopid": {"enabled": False},
           "can_manager": {"enabled": True, "baud": "auto", "silent": True}})
    wire.open(800)
    a = can_state()
    st0 = get("/api/status")
    wire.traffic(40)
    answers = [0] * STATUS_READERS
    silent = [0] * STATUS_READERS
    end = time.time() + STATUS_READ_S

    def reader(n):
        while time.time() < end:
            code, r = api("/api/can", timeout=4)
            if code == 200 and isinstance(r, dict):
                answers[n] += 1
            else:
                silent[n] += 1
                time.sleep(0.05)

    threads = [threading.Thread(target=reader, args=(n,), daemon=True)
               for n in range(STATUS_READERS)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(STATUS_READ_S + 30)
    wire.traffic(0)
    time.sleep(0.2)
    wire.close()
    b = can_state()             # (rides out the reboot of a device that fell)
    st1 = get("/api/status")
    dsw = b.get("link_switches", 0) - a.get("link_switches", 0)
    same_boot = st1.get("boot_count") == st0.get("boot_count")
    metric("n13_status_reads", sum(answers))
    metric("n13_link_switches", dsw if same_boot else -1)
    check("n13_status_reads_against_a_bouncing_node",
          same_boot and sum(answers) >= 300 and dsw >= 40,
          f"{sum(answers)} answers ({sum(answers) / STATUS_READ_S:.0f}/s), "
          f"{sum(silent)} unanswered, link_switches +{dsw}, boot_count "
          f"{st0.get('boot_count')} -> {st1.get('boot_count')}")
    wire.open(250)      # the bus as the next leg expects it


# ---- chip legs (autopid's bus guard) -----------------------------------------------------

CAN_OFF = {"enabled": False}


def polls(ap):
    s = ap.get("stats", {})
    return s.get("polls_ok", 0), s.get("polls_failed", 0)


def leg_c0(wire):
    print("--- c0: bus 500k live, autopid on, protocol Automatic", flush=True)
    t_submit, _ = apply({"can_manager": CAN_OFF,
                         "autopid": {"enabled": True, "std_protocol": "0"}})
    # a store left at a 250k protocol is re-learned here (the chip's search),
    # at a look: a power-on, and only when the store was left so
    if store_protocol() != "6":
        time.sleep(4)
        power_on("c0: the store was left on another protocol")
    ap, ok, took = autopid_wait(lambda a: polls(a)[0] >= 20, 90)
    check("c0_polls_answered", ok, f"{guard(ap)} after {took:.0f} s")
    end = time.time() + 60
    proto = store_protocol()
    while proto != "6" and time.time() < end:
        time.sleep(2)
        proto = store_protocol()
    check("c0_store_protocol_6", proto == "6", f"store protocol {proto}")
    a = autopid()
    t0 = time.time()
    time.sleep(WINDOW)
    b = autopid()
    g = b.get("bus_guard", {})
    check("c0_guard_allows",
          not g.get("parked") and not b["stats"].get("paused_bus")
          and g.get("bus") == "live" and g.get("bus_kbps") == 500, guard(b))
    check("c0_polling", polls(b)[0] > polls(a)[0]
          and polls(b)[1] == polls(a)[1],
          f"polls_ok +{polls(b)[0] - polls(a)[0]}, "
          f"failed +{polls(b)[1] - polls(a)[1]} in {WINDOW:.0f} s")
    e_restart, e_steady = wire.errors(t_submit, t0), wire.errors(t0)
    check("c0_wire", e_restart == 0 and e_steady == 0,
          f"{e_restart} error frames across the restart "
          f"{wire.error_span(t_submit, t0)}, {e_steady} in the window")


def leg_c1(wire):
    print("--- c1: bus 250k live, autopid on, protocol 6 pinned", flush=True)
    t_submit, _ = apply({"can_manager": CAN_OFF,
                         "autopid": {"enabled": True, "std_protocol": "6",
                                     "dtc_enabled": True,
                                     "dtc_allow_clear": True}},
                        fresh=True)
    ap, ok, took = autopid_wait(
        lambda a: a.get("bus_guard", {}).get("parked"), 20)
    g = ap.get("bus_guard", {})
    check("c1_parked", ok and g.get("verdict") == "park"
          and g.get("bus") == "live" and g.get("bus_kbps") == 250
          and ap["stats"].get("paused_bus"),
          f"{guard(ap)} after {took:.1f} s")
    check("c1_reason", "250" in g.get("reason", "")
          and "Automatic" in g.get("reason", ""), g.get("reason", ""))
    check("c1_never_polled", polls(ap) == (0, 0),
          f"polls_ok {polls(ap)[0]}, failed {polls(ap)[1]} since boot")
    tx0 = chip_tx()
    t0 = time.time()
    time.sleep(WINDOW)
    b = autopid()
    tx1 = chip_tx()
    check("c1_chip_untouched", tx1 == tx0 and polls(b) == (0, 0),
          f"chip tx_bytes +{tx1 - tx0}, polls {polls(b)}")
    # one-shot chip jobs ask the guard too
    jobs = [("detect", "/api/autopid/vehicles/detect", {}),
            ("std_scan", "/api/autopid/std_scan", {}),
            ("test_pid", "/api/autopid/test", {"cmd": "010C"}),
            ("dtc_scan", "/api/autopid/dtc/scan", {}),
            ("dtc_clear", "/api/autopid/dtc/clear", {"confirm": True})]
    for name, path, body in jobs:
        code, r = api(path, "POST", body)
        err = r.get("error", "") if isinstance(r, dict) else str(r)
        check(f"c1_job_refused_{name}", code == 409 and "250" in err,
              f"HTTP {code}: {err}")
    time.sleep(2)
    tx2 = chip_tx()
    check("c1_jobs_wrote_nothing", tx2 == tx1, f"chip tx_bytes +{tx2 - tx1}")
    e_restart, e_steady = wire.errors(t_submit, t0), wire.errors(t0)
    k = wire.on_bus(t0)
    check("c1_wire", e_restart == 0 and e_steady == 0,
          f"{e_restart} error frames across the restart "
          f"{wire.error_span(t_submit, t0)}, {e_steady} in the window "
          f"({k} frames on the bus)")


def leg_c2(wire):
    print("--- c2: bus 250k live, autopid on, protocol Automatic, the store "
          "says 6", flush=True)
    before = store_protocol()
    check("c2_precondition_store_6", before == "6", f"store protocol {before}")
    t_submit, _ = apply({"can_manager": CAN_OFF,
                         "autopid": {"enabled": True, "std_protocol": "0",
                                     "dtc_enabled": False,
                                     "dtc_allow_clear": False}})
    # the unit as it comes up on this bus: a power-on, the boot in which it
    # looks for the car and the store can learn (behind the submit's restart
    # the car is taken as given, with its 6)
    time.sleep(4)
    power_on("c2: the unit on a 250k car's plug, the store says 6")
    ap, ok, took = autopid_wait(lambda a: polls(a)[0] >= 20, 90)
    check("c2_polls_answered", ok, f"{guard(ap)} after {took:.0f} s")
    end = time.time() + 60
    proto = store_protocol()
    while proto != "8" and time.time() < end:
        time.sleep(2)
        proto = store_protocol()
    check("c2_store_learns_8", proto == "8", f"store protocol {proto}")
    a = autopid()
    t0 = time.time()
    time.sleep(WINDOW)
    b = autopid()
    g = b.get("bus_guard", {})
    check("c2_guard_allows",
          not g.get("parked") and not b["stats"].get("paused_bus")
          and g.get("bus") == "live" and g.get("bus_kbps") == 250, guard(b))
    # A row of the unit's own tables that pins a 500 kbit/s protocol (a
    # vehicle profile's `ATSP6` / `ATSP7`) is refused by the guard on this
    # bus, by design, and counts as a failed poll: one refusal a try
    # (`bus_guard.refused`). Those are not the leg's business; a failed poll
    # the guard did not refuse is. Until 2026-11-27 the check wanted no failed
    # poll at all and was red whenever the bench unit carried such a profile
    # (13 rows of the Audi MEB one, each tried twice in the window: +26).
    failed = polls(b)[1] - polls(a)[1]
    refused = (g.get("refused") or 0) - (a.get("bus_guard", {}).get("refused") or 0)
    check("c2_polling", polls(b)[0] > polls(a)[0] and failed == refused,
          f"polls_ok +{polls(b)[0] - polls(a)[0]}, failed +{failed} in "
          f"{WINDOW:.0f} s, of which rows the guard refused (their own init "
          f"pins a protocol at the other bit rate): +{refused}")
    metric("c2_failed_polls_until_contact", polls(b)[1])
    e_restart, e_steady = wire.errors(t_submit, t0), wire.errors(t0)
    check("c2_wire", e_restart == 0 and e_steady == 0,
          f"{e_restart} error frames across the restart "
          f"{wire.error_span(t_submit, t0)}, {e_steady} in the window")


def leg_c3(wire):
    print("--- c3: bus 250k silent at boot, autopid on, protocol 6 pinned; "
          "then traffic", flush=True)
    wire.traffic(0)
    time.sleep(0.5)
    apply({"can_manager": CAN_OFF,
           "autopid": {"enabled": True, "std_protocol": "6",
                       "dtc_enabled": False}}, fresh=True)
    # a silent bus is polled as configured (a gatewayed port answers only
    # when asked); here nobody answers at 500k
    ap, ok, took = autopid_wait(lambda a: polls(a)[1] >= 3, 30)
    check("c3_silent_bus_is_polled",
          ok and not ap.get("bus_guard", {}).get("parked"),
          f"{guard(ap)} after {took:.0f} s")
    # the traffic starts right behind a request of the chip (see CHIP_BOUND):
    # the next one is the guard's to stop
    behind = wire.behind_a_burst()
    t_live = time.time()
    wire.traffic(FPS)
    check("c3_traffic_starts_behind_a_request", behind,
          "" if behind else "the adapter saw no request of the chip in 3 s")
    ap, ok, took = autopid_wait(
        lambda a: a.get("bus_guard", {}).get("parked"), 10, step=0.1)
    time.sleep(0.5)
    cost = wire.errors(t_live)
    g = ap.get("bus_guard", {})
    check("c3_parked", ok and g.get("bus") == "live"
          and g.get("bus_kbps") == 250, f"{guard(ap)} after {took:.2f} s")
    metric("c3_park_ms", int(took * 1000))
    metric("c3_cost", cost, "error frames")
    check("c3_cost_bounded", cost <= CHIP_BOUND,
          f"{cost} error frames {wire.error_span(t_live)}, "
          f"limit {CHIP_BOUND}")
    a = autopid()
    tx0 = chip_tx()
    t0 = time.time()
    time.sleep(WINDOW)
    b = autopid()
    tx1 = chip_tx()
    e = wire.errors(t0)
    flows, text = wire.flows(t0)
    check("c3_wire_steady", e == 0 and flows, f"{e} error frames, {text}")
    check("c3_chip_untouched", tx1 == tx0 and polls(b) == polls(a),
          f"chip tx_bytes +{tx1 - tx0}, polls {polls(a)} -> {polls(b)}")


def leg_c4(wire):
    print("--- c4: bus silent at boot, autopid on, protocol 6 pinned; then "
          "traffic at 800k", flush=True)
    wire.traffic(0)
    time.sleep(0.5)
    apply({"can_manager": CAN_OFF,
           "autopid": {"enabled": True, "std_protocol": "6",
                       "dtc_enabled": False}}, fresh=True)
    ap, ok, took = autopid_wait(lambda a: polls(a)[1] >= 3, 30)
    check("c4_silent_bus_is_polled",
          ok and not ap.get("bus_guard", {}).get("parked"),
          f"{guard(ap)} after {took:.0f} s")
    # the adapter alone at 800k: nobody acknowledges, its frame repeats at
    # line rate, and neither listener bitrate reads it
    wire.open(800)
    wire.traffic(40)
    ap, ok, took = autopid_wait(
        lambda a: a.get("bus_guard", {}).get("parked"), 15, step=0.2)
    g = ap.get("bus_guard", {})
    check("c4_parked_on_unreadable", ok and g.get("bus") == "unreadable"
          and "could not be read" in g.get("reason", ""),
          f"{guard(ap)} after {took:.1f} s: {g.get('reason', '')}")
    metric("c4_park_ms", int(took * 1000))
    a = autopid()
    tx0 = chip_tx()
    time.sleep(WINDOW)
    b = autopid()
    tx1 = chip_tx()
    check("c4_chip_untouched", tx1 == tx0 and polls(b) == polls(a)
          and b.get("bus_guard", {}).get("parked"),
          f"chip tx_bytes +{tx1 - tx0}, polls {polls(a)} -> {polls(b)}, "
          f"{guard(b)}")
    # the traffic stops: a silent bus is polled again
    wire.traffic(0)
    time.sleep(0.2)
    wire.close()
    ap, ok, took = autopid_wait(
        lambda x: not x.get("bus_guard", {}).get("parked")
        and polls(x)[1] > polls(b)[1], 20)
    check("c4_resumes_when_the_traffic_stops", ok,
          f"{guard(ap)} after {took:.1f} s")
    wire.open(250)


def leg_c5(wire):
    print("--- c5: bus 250k live, nothing standard answers; a detection that "
          "names a car profile pinned on protocol 6", flush=True)
    # the simulator acknowledges and answers nothing; the bus has no ACK
    # source while it restarts, so the adapter is quiet meanwhile. Nothing
    # answers on the other pins either: a detection walks SAE J1850 and the
    # K-line behind CAN (since 2026-11-12), and the simulator plays those
    # buses too (run of 2026-11-13: the job found its J1850 ECU, never came
    # to the profile, and the chip kept protocol 2)
    wire.traffic(0)
    time.sleep(0.3)
    bench_bus.sim_patch(PRECAN_OFF, SIM)
    bench_bus.sim_set(bitrate=250, enabled=False, base=SIM)
    wire.traffic(FPS)
    apply({"can_manager": CAN_OFF,
           "autopid": {"enabled": True, "std_protocol": "0",
                       "dtc_enabled": False}}, fresh=True)
    ap, ok, took = autopid_wait(
        lambda a: a.get("bus_guard", {}).get("bus") == "live"
        and a.get("bus_guard", {}).get("bus_kbps") == 250, 30)
    check("c5_bus_read", ok, f"{guard(ap)} after {took:.1f} s")
    # the chip's search with nobody answering leaves the bus alone
    bus_healthy(wire, "c5_before_the_job")
    v0 = get("/api/autopid/vehicles")
    keys0 = [e.get("key") for e in v0.get("vehicles", [])]
    refused0 = autopid().get("bus_guard", {}).get("refused", 0)
    t0 = time.time()
    code, r = api("/api/autopid/vehicles/detect", "POST", PROFILE_500)
    check("c5_job_started", code == 202, f"HTTP {code}: {r}")
    st = {}
    end = time.time() + 90
    while time.time() < end:
        code, st = api("/api/autopid/std_scan", timeout=6)
        if code == 200 and isinstance(st, dict) \
                and st.get("status") in ("done", "failed"):
            break
        time.sleep(1)
    time.sleep(1)
    t1 = time.time()
    e = wire.errors(t0, t1)
    flows, text = wire.flows(t0, t1)
    metric("c5_error_frames", e)
    check("c5_wire", e == 0 and flows,
          f"{e} error frames {wire.error_span(t0, t1)}, {text}")
    g = autopid().get("bus_guard", {})
    why = g.get("refused_reason", "")
    check("c5_profile_refused", g.get("refused", 0) > refused0
          and "profile" in why and "250" in why,
          f"refused {refused0} -> {g.get('refused', 0)}: {why}")
    # a network the job only heard may make it "done" (the adapter's frames
    # read as a J1939 source); a job that found nothing must say why
    check("c5_job_says_why", st.get("status") == "done"
          or ("profile" in str(st.get("error", ""))
              and "250" in str(st.get("error", ""))),
          json.dumps(st)[:200])
    # the store as before the leg (such a network would be a new vehicle)
    for ent in get("/api/autopid/vehicles").get("vehicles", []):
        if ent.get("key") not in keys0:
            code, _ = api("/api/autopid/vehicles/"
                          + urllib.parse.quote(ent["key"], safe=""), "DELETE")
            print(f"c5: forgot {ent.get('key')} ({ent.get('name')}): {code}")
    if v0.get("current") \
            and get("/api/autopid/vehicles").get("current") != v0["current"]:
        api(f"/api/autopid/vehicles/{v0['current']}/activate", "POST", {})
    v1 = get("/api/autopid/vehicles")
    check("c5_store_as_before",
          [x.get("key") for x in v1.get("vehicles", [])] == keys0
          and v1.get("current") == v0.get("current"),
          f"current {v1.get('current')}, "
          f"{[x.get('key') for x in v1.get('vehicles', [])]}")


def leg_c6(wire):
    print("--- c6: bus 250k silent at boot, the unit's own CAN node on (500 "
          "normal), autopid on, protocol 6 pinned; then thin traffic",
          flush=True)
    wire.traffic(0)
    time.sleep(0.5)
    apply({"can_manager": NODE_500,
           "autopid": {"enabled": True, "std_protocol": "6",
                       "dtc_enabled": False}}, fresh=True)
    # the node is part of the bus: it acknowledges the chip's requests and
    # reads them as frames, or (a third node at 250k objects to them) takes
    # them for traffic it cannot read. Neither parks the chip: nobody else
    # is heard while it is quiet
    ap, ok, took = autopid_wait(lambda a: polls(a)[1] >= 3, 40)
    st = can_state()
    check("c6_silent_bus_is_polled",
          ok and not ap.get("bus_guard", {}).get("parked"),
          f"{guard(ap)} after {took:.0f} s; node {link(st)}, rx_storms "
          f"{st.get('rx_storms')}")
    behind = wire.behind_a_burst()
    t_live = time.time()
    wire.traffic(THIN_FPS)
    check("c6_traffic_starts_behind_a_request", behind,
          "" if behind else "the adapter saw no request of the chip in 3 s")
    ap, ok, took = autopid_wait(
        lambda a: a.get("bus_guard", {}).get("parked"), 10, step=0.1)
    time.sleep(0.5)
    cost = wire.errors(t_live)
    g = ap.get("bus_guard", {})
    check("c6_parked", ok and g.get("bus") == "unreadable",
          f"{guard(ap)} after {took:.2f} s")
    # the sentence names who could not read the bus and the setting that
    # helps (until 2026-11-13 it said "not 250 or 500 kbit/s", on a 250k bus)
    why = g.get("reason", "")
    check("c6_reason", "CAN controller, set to 500 kbit/s" in why
          and "set the CAN bit rate to Automatic" in why
          and "not 250" not in why, why)
    metric("c6_park_ms", int(took * 1000))
    metric("c6_cost", cost, "error frames")
    check("c6_cost_bounded", cost <= NODE_BOUND,
          f"{cost} error frames {wire.error_span(t_live)}, limit "
          f"{NODE_BOUND}")
    a = autopid()
    tx0 = chip_tx()
    t0 = time.time()
    time.sleep(WINDOW)
    t1 = time.time()
    b = autopid()
    tx1 = chip_tx()
    e = wire.errors(t0, t1)
    k, n = wire.on_bus(t0, t1), wire.given(t0, t1)
    check("c6_wire_steady",
          e == 0 and n >= 0.5 * THIN_FPS * (t1 - t0) and k >= n - 2,
          f"{e} error frames {wire.error_span(t0, t1)}, {k} of {n} frames "
          f"on the bus in {t1 - t0:.0f} s")
    check("c6_chip_untouched", tx1 == tx0 and polls(b) == polls(a)
          and b.get("bus_guard", {}).get("parked"),
          f"chip tx_bytes +{tx1 - tx0}, polls {polls(a)} -> {polls(b)}, "
          f"{guard(b)}")


# ---- the run -----------------------------------------------------------------------------

def sim_precan():
    """The simulator's K-line and J1850 ECUs as they are set (the keys of
    PRECAN_OFF): c5 takes them off, the restore puts them back."""
    return {name: {k: bench_bus.sim_get(name, SIM).get(k) for k in keys}
            for name, keys in PRECAN_OFF.items()}


def to_bus(wire, kbit, live):
    """Bring the whole bench bus to `kbit`: simulator (the ACK source),
    PCAN, traffic. The DUT's chip is idle whenever this is called (autopid
    off or parked, and every DUT restart resets the chip)."""
    st = bench_bus.sim_status(SIM)
    if st is None or st.get("bitrate") != kbit * 1000 or not st.get("running"):
        wire.close()
        bench_bus.sim_set(bitrate=kbit, enabled=True, base=SIM)
    if wire.bus is None or wire.kbit != kbit:
        wire.open(kbit)
    wire.traffic(FPS if live else 0)


def main():
    legs = ONLY if ONLY else ALL_LEGS
    unknown = [x for x in legs if x not in ALL_LEGS]
    if unknown:
        print(f"unknown leg(s) {unknown}; legs: {' '.join(ALL_LEGS)}")
        return 2

    # ---- as found ----------------------------------------------------------------
    st0 = get("/api/status")
    st_start[0] = st0
    found = {"can_manager": settings("can_manager"),
             "autopid": settings("autopid")}
    found_sim = bench_bus.sim_get("ecu_sim", SIM)
    found_precan = sim_precan()
    found_proto = store_protocol()
    print(f"DUT {DUT}: boot_count {st0.get('boot_count')}, unexpected_resets "
          f"{st0.get('unexpected_resets')}, version {st0.get('version')}")
    print(f"as found: can_manager {json.dumps(found['can_manager'])}")
    print(f"as found: autopid enabled={found['autopid'].get('enabled')} "
          f"std_protocol={found['autopid'].get('std_protocol')!r}, vehicle "
          f"store protocol {found_proto}")
    print(f"as found: simulator {json.dumps(found_sim)}")
    e_lines0 = set(own_e_lines())

    wire = Wire(PCAN)
    seen_e = set()
    done = 0
    try:
        for leg in legs:
            # n5 moves the bus itself; n9, n10 and c3 start on a silent bus
            if leg == "n5":
                to_bus(wire, 500, True)
            else:
                live = leg not in ("n9", "n10", "n11", "n12", "n13", "c3", "c4",
                                   "c6")
                moved = wire.bus is None or wire.kbit != LEG_BUS[leg]
                if moved:
                    # nothing of the DUT may sit on the bus at the old
                    # bitrate while it moves
                    apply({"autopid": {"enabled": False},
                           "can_manager": CAN_OFF})
                to_bus(wire, LEG_BUS[leg], live)
                if moved and live:
                    bus_healthy(wire, leg)
            if leg == "c0":
                leg_c0(wire)
            elif leg == "n1":
                native("n1", wire, 500, False, True)
            elif leg == "n2":
                native("n2", wire, 250, False, False)
            elif leg == "n3":
                native("n3", wire, 250, True, False)
            elif leg == "n4":
                st = native("n4", wire, "auto", False, True)
                check("n4_auto", st.get("baud_auto") is True, link(st))
            elif leg == "n5":
                if ONLY:
                    native("n5_setup", wire, "auto", False, True)
                leg_n5(wire)
            elif leg == "n6":
                native("n6", wire, 500, False, False)
            elif leg == "n7":
                native("n7", wire, 500, True, False)
            elif leg == "n8":
                native("n8", wire, 250, False, True)
            elif leg == "n9":
                leg_n9(wire)
            elif leg == "n10":
                leg_n10(wire)
            elif leg == "n11":
                leg_n11(wire)
                wire.open(250)
            elif leg == "n12":
                leg_n12(wire)
            elif leg == "n13":
                leg_n13(wire)
            elif leg == "c1":
                leg_c1(wire)
            elif leg == "c2":
                if ONLY and store_protocol() != "6":
                    print("c2 alone: the store must say 6 first (run c0)")
                leg_c2(wire)
            elif leg == "c3":
                leg_c3(wire)
            elif leg == "c4":
                leg_c4(wire)
            elif leg == "c5":
                leg_c5(wire)
            elif leg == "c6":
                leg_c6(wire)
            seen_e |= set(own_e_lines())
            done += 1
            print(f"PROGRESS {done}/{len(legs)}", flush=True)
    except Bench as e:
        check("bench_ran_to_the_end", False, str(e))
    finally:
        # ---- restore, as found ------------------------------------------------
        print("--- restore", flush=True)
        try:
            wire.traffic(0)
            time.sleep(0.3)
            wire.close()
            if bench_bus.sim_get("ecu_sim", SIM) != found_sim:
                # the bus moves back: nothing of the DUT may sit on it at
                # the old bitrate meanwhile
                apply({"autopid": {"enabled": False}, "can_manager": CAN_OFF})
                bench_bus.sim_set(bitrate=found_sim["bitrate"],
                                  id_format=found_sim["id_format"],
                                  enabled=found_sim["enabled"], base=SIM)
            if sim_precan() != found_precan:
                bench_bus.sim_patch(found_precan, SIM)      # c5's
            if found_proto is not None and store_protocol() != found_proto:
                # the store learns from the car: let it meet the bus as
                # found (live, so the chip's search is quick), behind a
                # power-on (the boot in which the unit looks)
                wire.open(int(found_sim["bitrate"]))
                wire.traffic(FPS)
                apply({"autopid": {"enabled": True, "std_protocol": "0"}})
                time.sleep(4)
                power_on("the restore: the store back on the car's protocol")
                end = time.time() + 120
                while store_protocol() != found_proto and time.time() < end:
                    time.sleep(3)
                wire.traffic(0)
                time.sleep(0.3)
                wire.close()
            apply(found)
            now = {"can_manager": settings("can_manager"),
                   "autopid": settings("autopid")}
            check("restored_settings", now == found,
                  "" if now == found else json.dumps(now))
            check("restored_vehicle_store", store_protocol() == found_proto,
                  f"protocol {store_protocol()}, found {found_proto}")
            sim_now = bench_bus.sim_get("ecu_sim", SIM)
            pre_now = sim_precan()
            check("restored_simulator",
                  sim_now == found_sim and pre_now == found_precan,
                  "" if sim_now == found_sim and pre_now == found_precan
                  else json.dumps(pre_now) + " " + json.dumps(sim_now))
            st1 = get("/api/status")
            ok, _boots, text = boots_settled(st0, st1, cuts, restarts[0])
            since = cuts[-1]["after"] if cuts else st0
            check("no_unexpected_reset", ok,
                  text + "".join("; " + x for x in cut_notes)
                  + unplanned_boots(api("/api/restart/history", timeout=15)[1],
                                    since.get("boot_count", 0)))
            seen_e |= set(own_e_lines()) | kept_e
            new_e = sorted(seen_e - e_lines0)
            check("no_own_E_lines", not new_e, " | ".join(new_e)[:400])
        except Bench as e:
            check("restore", False, str(e))

    for name, value, unit in metrics:
        print(f"  {name} = {value}{(' ' + unit) if unit else ''}")
    word = "PARTIAL" if ONLY else ""
    if fails:
        print(f"CAN AUTOBAUD {word + ' ' if word else ''}FAIL: "
              + ", ".join(fails))
        return 1
    print("CAN AUTOBAUD PARTIAL PASS (legs: " + " ".join(legs) + ")" if ONLY
          else "CAN AUTOBAUD PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
