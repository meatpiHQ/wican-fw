#!/usr/bin/env python3
"""A client's sleep requests on the real unit -> SLEEP API PASS.

Ali, 2026-12-01: "apps and Home Assistant put the device to sleep, prevent it
from sleeping, put it to sleep and wake it after a time, and know that it is
going to sleep". Three routes (`POST` and `DELETE /api/sleep/keep_awake`,
`POST /api/sleep/now`), four more keys on `GET /api/sleep`, five keys in the
push to Home Assistant and one last push at the sleep entry.

The bench is the client: it calls the routes through the caller's tunnel,
sets the battery voltage with the simulator's supply, reads "asleep" from the
supply current (a unit that sleeps answers nothing) and reads the pushes on a
receiver on the Pi that stands in for Home Assistant.

Legs (each check prints PASS/FAIL; the verdict is the last line):
  P  the unit answers and has the routes, the supply answers, the receiver
     runs; a 1 min sleep delay staged (one planned restart), the receiver
     registered as the webhook, 5 s between pushes
  A  what is refused: a sleep without a wake time above the wake voltage,
     wake times and lease times out of range, a body that is not JSON
  B  keep awake, asked for ahead on a healthy battery: the battery drops,
     the countdown names the lease's end and not the 1 min delay, the unit
     is still awake when the delay is long over, the pushes say so; renewed
     shorter, the lease runs out by itself and the unit sleeps then; the
     last push says `sleeping`; a wake by voltage, the lease gone
  C  keep awake ended by its owner: the unit, whose delay ran out under the
     lease, is asleep seconds after the DELETE
  D  low battery always wins: under the critical floor a lease of an hour
     does not move the floor's 5 min (skipped with --skip-floor: 6 min)
  E  sleep with a wake time, asked for above the wake voltage: the answer,
     a keep-awake refused in the grace, asleep within seconds, the last push
     (`sleeping`, `request`, the wake time), still asleep at 14 V, and back
     by itself at its time: a planned `timer_wake` restart
  F  the same sleep ended by the voltage: it began above the wake voltage,
     so the battery has to drop first; then the rise wakes it long before
     its timer (`power_wake`)
  G  sleep without a wake time, with sleep mode switched OFF in the
     settings (two planned restarts): nothing counts at 12.5 V, the request
     puts the unit to sleep all the same, the next rise wakes it
  H  a Home Assistant that answers the last push 9 s late: the unit is
     asleep when the push's own time is over (6 s), the push reached the
     receiver, and the unit's own log of the way down has one W line for it
     and no E line (a push the radios go down under ends in IDF's E line)
  I  a keep-awake keeps the car polled (AutoPID's pause under the sleep
     voltage waits for the lease's end), `poll: false` keeps the unit awake
     and leaves the pause, and the pause is back when the lease is ended;
     skipped on a unit whose AutoPID asks nothing
  R  the settings, the webhook and the supply as found, planned restarts
     only, no E line in any boot of the run, the receiver answered every
     read

  python sleep_api_bench.py --dut localhost:18081 --pi rpi001 [--pi-ip 10.42.1.1]
The tunnel to the unit's port 80 is the caller's (ssh -N -L
18081:<unit>:80 rpi001). Needs the unit on the simulator's supply
(lib/bench_psu.py) and python3 on the Pi (the receiver, port 8199).
"""
import argparse
import json
import os
import re
import sys
import time
import types
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, os.path.join(HERE, "..", "ha"))
from bench_psu import open_psu  # noqa: E402
from dp_bench import Checks, Dut, Staged  # noqa: E402
import ha_webhook_gate_bench as gate  # noqa: E402  (the receiver on the Pi)

V_AWAKE = 14.0      # above the wake voltage (13.2 V) with room for the harness
V_SLEEPY = 12.5     # under the sleep voltage (13.1 V) by the same room
V_FLOOR = 11.6      # under the critical floor (11.9 V)
ASLEEP_A = 0.015    # awake about 46 mA, asleep about 4.5 mA at the pin
GRACE_S = 3         # a sleep request to its entry (SM_REQUEST_GRACE_MS)
PUSH_S = 5          # the bench's post interval
HOLD_S = 9          # leg H: the receiver's late answer, longer than a push's own timeout (6 s)
ck = Checks("SLEEP API")


def call(dut, method, path, body=None, raw=None, timeout=10):
    """One request; (status code, parsed JSON or text). A 4xx is an answer."""
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(dut.base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code, text = r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode(errors="replace")
    except Exception as e:  # noqa: BLE001
        return 0, "%s: %s" % (type(e).__name__, e)
    try:
        return code, json.loads(text)
    except ValueError:
        return code, text


def err_of(body):
    return body.get("error", "") if isinstance(body, dict) else str(body)


class Pushes:
    """The receiver's posts, and the status a client keeps by merging them
    (a push in `changed` mode carries only what changed)."""

    def __init__(self, dump):
        self.dump = dump
        self.blind = 0          # reads the receiver did not answer
        self._last = []

    def all(self):
        """every post so far. A receiver that does not answer is counted
        (`blind`, the check R5) and the last list it gave stands in: "no
        answer" must not read as "no posts" (2026-12-01)."""
        for _ in range(2):
            got = gate.fetch(self.dump)
            if got is not None:
                self._last = got
                return got
            time.sleep(1)
        self.blind += 1
        return self._last

    def hold(self, secs):
        """the receiver answers a push that says `sleeping` @p secs late; 0:
        at once again. True when it took the order."""
        req = urllib.request.Request(self.dump.rsplit("/", 1)[0] + "/__hold", method="POST",
                                     data=json.dumps({"s": secs}).encode())
        try:
            with urllib.request.urlopen(req, timeout=6) as r:
                return r.status == 204
        except Exception:  # noqa: BLE001
            return False

    def count(self):
        return len(self.all())

    def since(self, n0):
        return self.all()[n0:]

    def status(self):
        """the status as a client holds it: every push merged over the ones
        before (the first push of a boot is a whole one, so what a restart
        dropped does not linger)"""
        out = {}
        for p in self.all():
            out.update(p.get("status") or {})
        return out


class Rig:
    def __init__(self, dut, psu, pushes, st):
        self.dut, self.psu, self.pushes, self.st = dut, psu, pushes, st
        self.gate_a = ASLEEP_A
        self.asleep = False
        self.e_last = 0
        self.n_asleep = 0       # the receiver's count when the unit last went quiet

    def sleep_status(self):
        return self.dut.get("/api/sleep") or {}

    def note_errors(self):
        """the E count of this boot, read while the unit surely answers"""
        e = self.dut.health()["log_errors"]
        self.e_last = e if e is not None else self.e_last

    def wait_asleep(self, secs):
        """seconds until the supply current says asleep; None when it never did"""
        t0 = time.time()
        while time.time() - t0 < secs:
            if self.psu.meas_current() < self.gate_a:
                time.sleep(1.0)
                if self.psu.meas_current() < self.gate_a:      # not one low sample
                    self.asleep = True
                    return time.time() - t0 - 1.0
            time.sleep(0.4)
        return None

    def still_awake(self):
        return self.psu.meas_current() >= self.gate_a and bool(self.dut.get("/api/status", timeout=5))

    def wake(self, why, volts=V_AWAKE):
        """the supply above the wake voltage; the newest restart record"""
        t0 = time.time()
        self.psu.set_voltage(volts)
        back = self.dut.wait_up(120)
        self.asleep = not back
        self.st.woke(why, self.e_last)
        return back, time.time() - t0, self.last_restart() if back else {}

    def last_restart(self):
        recs = (self.dut.get("/api/restart/history") or {}).get("records") or []
        return max(recs, key=lambda r: r.get("seq") or 0) if recs else {}

    def ready(self, volts):
        """the supply at @p volts, the unit past its boot grace (a request in
        the first 15 s of a boot waits for the sleep task to arm)"""
        self.psu.set_voltage(volts)
        self.dut.settled(25)
        self.note_errors()


def reason_of(rec):
    return {k: rec.get(k) for k in ("planned", "planned_reason", "source")}


def leg_a(rig):
    print("== A: what is refused (%.1f V)" % V_AWAKE, flush=True)
    dut = rig.dut
    code, body = call(dut, "POST", "/api/sleep/now")
    ck.check("A1 a sleep without a wake time above the wake voltage: 409, the answer names wake_after_s",
             code == 409 and "wake_after_s" in err_of(body), "%s %s" % (code, err_of(body)))
    code, body = call(dut, "POST", "/api/sleep/now", {"wake_after_s": 5})
    ck.check("A2 a wake time under 10 s: 400", code == 400, "%s %s" % (code, err_of(body)))
    code, body = call(dut, "POST", "/api/sleep/now", {"wake_after_s": 700000})
    ck.check("A3 a wake time over 7 days: 400", code == 400, "%s %s" % (code, err_of(body)))
    code, body = call(dut, "POST", "/api/sleep/now", raw=b"sleep please")
    ck.check("A4 a body that is not JSON: 400", code == 400, "%s %s" % (code, err_of(body)))
    codes = [call(dut, "POST", "/api/sleep/keep_awake", b)[0] for b in ({}, {"seconds": 0}, {"seconds": 86401})]
    codes.append(call(dut, "POST", "/api/sleep/keep_awake")[0])
    ck.check("A5 a lease without seconds, of 0 s, over 24 h, without a body: 400 each", codes == [400] * 4, codes)
    code, body = call(dut, "DELETE", "/api/sleep/keep_awake")
    ck.check("A6 ending a lease that does not run: 200, nothing kept awake",
             code == 200 and isinstance(body, dict) and body.get("keep_awake_s") == 0, "%s %s" % (code, body))
    st = rig.sleep_status()
    ck.check("A7 nothing of it left a trace: no countdown, no request", st.get("pending") == "none"
             and st.get("wake_after_s") == 0 and st.get("request_by") == "", st)
    ck.check("A8 the unit is still awake", rig.still_awake())


def leg_b(rig):
    print("== B: keep awake, asked for ahead; it runs out by itself", flush=True)
    dut = rig.dut
    rig.ready(V_AWAKE)
    code, st = call(dut, "POST", "/api/sleep/keep_awake", {"seconds": 150, "by": 'bench "B" <1>'})
    ck.check("B1 a lease of 150 s on a healthy battery: 200, counted, named, nothing counting",
             code == 200 and 146 <= st.get("keep_awake_s", 0) <= 150 and st.get("keep_awake_by") == "bench B 1"
             and st.get("pending") == "none", "%s %s" % (code, st))
    t_low = time.time()
    rig.psu.set_voltage(V_SLEEPY)
    st = {}
    while time.time() - t_low < 20 and st.get("pending") != "delay":
        time.sleep(1)
        st = rig.sleep_status()
    left = 150 - (time.time() - t_low)
    ck.check("B2 the battery drops: the countdown names the lease's end, not the 1 min delay",
             st.get("pending") == "delay" and st.get("state") == "low_voltage"
             and abs(st.get("sleep_in_s", 0) - left) <= 8 and st.get("sleep_in_s", 0) > 65,
             "sleeps in %s s, lease %s s, about %.0f s expected" % (st.get("sleep_in_s"), st.get("keep_awake_s"), left))
    time.sleep(max(0, 75 - (time.time() - t_low)))
    st = rig.sleep_status()
    ck.check("B3 75 s under the sleep voltage, the 1 min delay long over: still awake under the lease",
             rig.still_awake() and st.get("keep_awake_s", 0) > 0 and st.get("pending") == "delay",
             "%.0f mA, %s" % (rig.psu.meas_current() * 1000, {k: st.get(k) for k in ("pending", "sleep_in_s", "keep_awake_s")}))
    m = rig.pushes.status()
    ck.check("B4 the pushes say so: awake, the delay counting, a lease running",
             m.get("sleep_state") == "awake" and m.get("sleep_cause") == "delay" and (m.get("keep_awake_s") or 0) > 0
             and (m.get("sleep_in_s") or 0) > 0, {k: m.get(k) for k in SLEEP_KEYS})
    rig.note_errors()
    n1 = rig.pushes.count()
    code, st = call(dut, "POST", "/api/sleep/keep_awake", {"seconds": 20, "by": "bench"})
    ck.check("B5 renewed shorter: the lease is the new one (20 s)",
             code == 200 and 17 <= st.get("keep_awake_s", 0) <= 20 and st.get("sleep_in_s", 99) <= 20,
             "%s lease %s s, sleeps in %s s" % (code, st.get("keep_awake_s"), st.get("sleep_in_s")))
    took = rig.wait_asleep(70)
    ck.check("B6 the lease runs out by itself and the unit sleeps then, not before",
             took is not None and 18 <= took <= 55,
             "asleep %.0f s after the renewal" % took if took is not None else "still awake after 70 s")
    time.sleep(2)
    last_push(rig, n1, "B7", "delay", 0)
    back, secs, rec = rig.wake("the wake by voltage after the lease ran out")
    ck.check("B8 the rise wakes it: a planned `power_wake` restart",
             back and rec.get("planned_reason") == "power_wake", "%.0f s, %s" % (secs, reason_of(rec)))
    st = rig.sleep_status()
    ck.check("B9 after the wake nothing is kept awake (a restart drops a lease)",
             st.get("keep_awake_s") == 0 and st.get("keep_awake_by") == "", st)
    first_push_awake(rig, "B10")


SLEEP_KEYS = ("sleep_state", "sleep_cause", "sleep_in_s", "keep_awake_s", "wake_after_s")


def last_push(rig, n0, tag, cause, wake_after_s):
    """the last push before the radios stopped says `sleeping`, with the cause"""
    posts = rig.pushes.since(n0)
    m = rig.pushes.status()
    last = (posts[-1].get("status") or {}) if posts else {}
    rig.n_asleep = n0 + len(posts)      # what arrives from here on is the next boot's
    ck.check("%s the last push before the unit went quiet says `sleeping` (%s)" % (tag, cause),
             last.get("sleep_state") == "sleeping" and m.get("sleep_cause") == cause
             and m.get("wake_after_s") == wake_after_s and m.get("sleep_in_s") == 0
             and m.get("keep_awake_s") == 0,     # a lease ends with any entry, the floor's too
             "%d pushes, the last one: %s; merged: %s" % (len(posts), {k: last.get(k) for k in SLEEP_KEYS if k in last},
                                                        {k: m.get(k) for k in SLEEP_KEYS}))


def first_push_awake(rig, tag):
    """the first push of the new boot is a whole one: `awake` again"""
    n0 = rig.n_asleep
    end = time.time() + 60
    posts = []
    while time.time() < end and not posts:
        time.sleep(2)
        posts = rig.pushes.since(n0)
    stat = (posts[0].get("status") or {}) if posts else {}
    ck.check("%s the first push after the wake says `awake`, with all five keys" % tag,
             stat.get("sleep_state") == "awake" and all(k in stat for k in SLEEP_KEYS),
             {k: stat.get(k) for k in SLEEP_KEYS} if posts else "no push in 60 s")


def leg_c(rig):
    print("== C: keep awake ended by its owner", flush=True)
    dut = rig.dut
    rig.ready(V_AWAKE)
    code, st = call(dut, "POST", "/api/sleep/keep_awake", {"seconds": 600, "by": "bench"})
    ck.check("C1 a lease of 10 min", code == 200 and st.get("keep_awake_s", 0) > 590, "%s %s" % (code, st.get("keep_awake_s")))
    rig.psu.set_voltage(V_SLEEPY)
    time.sleep(72)
    ck.check("C2 72 s under the sleep voltage: awake under the lease", rig.still_awake(),
             "%.0f mA" % (rig.psu.meas_current() * 1000))
    rig.note_errors()
    n0 = rig.pushes.count()
    code, st = call(dut, "DELETE", "/api/sleep/keep_awake")
    # the state task may take the entry between the DELETE and the answer's read
    due = (st.get("pending") == "delay" and st.get("sleep_in_s", 9) <= 1) or st.get("state") == "sleeping"
    ck.check("C3 DELETE: 200, the lease gone, the delay due", code == 200 and st.get("keep_awake_s") == 0 and due,
             "%s %s" % (code, {k: st.get(k) for k in ("state", "pending", "sleep_in_s", "keep_awake_s")}))
    took = rig.wait_asleep(40)
    ck.check("C4 the delay ran out under the lease: asleep seconds after the DELETE",
             took is not None and took <= 30, "asleep %.0f s after it" % took if took is not None else "still awake after 40 s")
    time.sleep(2)
    last_push(rig, n0, "C5", "delay", 0)
    back, secs, rec = rig.wake("the wake by voltage after the DELETE")
    ck.check("C6 the rise wakes it (`power_wake`)", back and rec.get("planned_reason") == "power_wake",
             "%.0f s, %s" % (secs, reason_of(rec)))


def leg_d(rig):
    print("== D: low battery always wins (%.1f V, the floor's 5 min)" % V_FLOOR, flush=True)
    dut = rig.dut
    rig.ready(V_AWAKE)
    code, st = call(dut, "POST", "/api/sleep/keep_awake", {"seconds": 3600, "by": "bench"})
    ck.check("D1 a lease of an hour", code == 200 and st.get("keep_awake_s", 0) > 3590, "%s %s" % (code, st.get("keep_awake_s")))
    n0 = rig.pushes.count()
    t_low = time.time()
    rig.psu.set_voltage(V_FLOOR)
    st = {}
    while time.time() - t_low < 25 and st.get("pending") != "critical":
        time.sleep(1)
        st = rig.sleep_status()
    floor_s = st.get("critical_s") or 300
    ck.check("D2 under the floor the countdown names the floor, the lease runs beside it",
             st.get("pending") == "critical" and st.get("sleep_in_s", 0) <= floor_s and st.get("keep_awake_s", 0) > 3500,
             {k: st.get(k) for k in ("pending", "sleep_in_s", "keep_awake_s", "voltage")})
    time.sleep(max(0, floor_s - 60 - (time.time() - t_low)))
    st = rig.sleep_status()
    ck.check("D3 a minute before the floor's time: awake, the floor counting, the lease untouched",
             rig.still_awake() and st.get("pending") == "critical" and st.get("keep_awake_s", 0) > 3200,
             {k: st.get(k) for k in ("pending", "sleep_in_s", "keep_awake_s")})
    rig.note_errors()
    took = rig.wait_asleep(150)
    total = time.time() - t_low
    ck.check("D4 the floor puts the unit to sleep at its own time, the lease notwithstanding",
             took is not None and floor_s - 20 <= total <= floor_s + 60,
             "asleep %.0f s after the supply step (the floor: %d s)" % (total, floor_s) if took is not None
             else "still awake %.0f s after the step" % total)
    time.sleep(2)
    last_push(rig, n0, "D5", "critical", 0)
    back, secs, rec = rig.wake("the wake by voltage after the floor")
    ck.check("D6 the rise wakes it (`power_wake`)", back and rec.get("planned_reason") == "power_wake",
             "%.0f s, %s" % (secs, reason_of(rec)))


def leg_e(rig):
    print("== E: sleep with a wake time, asked for above the wake voltage", flush=True)
    dut = rig.dut
    rig.ready(V_AWAKE)
    wake_s = 40
    n0 = rig.pushes.count()
    t_req = time.time()
    code, st = call(dut, "POST", "/api/sleep/now", {"wake_after_s": wake_s, "by": "bench"})
    ck.check("E1 the answer: 200, `request` pending, the entry %d s away or less, the wake time, who asked" % GRACE_S,
             code == 200 and st.get("pending") == "request" and st.get("sleep_in_s", 9) <= GRACE_S
             and st.get("wake_after_s") == wake_s and st.get("request_by") == "bench",
             "%s %s" % (code, {k: st.get(k) for k in ("pending", "sleep_in_s", "wake_after_s", "request_by")}
                        if isinstance(st, dict) else st))
    code, body = call(dut, "POST", "/api/sleep/keep_awake", {"seconds": 600})
    ck.check("E2 a keep-awake in the grace does not undo it: 409 `going to sleep`",
             code == 409 and err_of(body) == "going to sleep", "%s %s" % (code, err_of(body)))
    took = rig.wait_asleep(45)
    ck.check("E3 asleep within seconds of the request, at %.1f V" % V_AWAKE, took is not None and took <= 35,
             "asleep %.0f s after it" % took if took is not None else "still awake after 45 s")
    time.sleep(2)
    last_push(rig, n0, "E4", "request", wake_s)
    time.sleep(max(0, 25 - (time.time() - t_req)))
    amps = rig.psu.meas_current()
    ck.check("E5 25 s after the request: still asleep, the %.1f V notwithstanding" % V_AWAKE, amps < rig.gate_a,
             "%.1f mA" % (amps * 1000))
    back = dut.wait_up(wake_s + 90)
    total = time.time() - t_req
    rig.asleep = not back
    rig.st.woke("the wake at the request's time", rig.e_last)
    rec = rig.last_restart() if back else {}
    ck.check("E6 back by itself at its time: not before %d s, not long after" % (GRACE_S + wake_s),
             back and GRACE_S + wake_s - 2 <= total <= GRACE_S + wake_s + 60, "answering again %.0f s after the request" % total)
    ck.check("E7 a planned `timer_wake` restart of the sleep manager",
             rec.get("planned") is True and rec.get("planned_reason") == "timer_wake" and rec.get("source") == "sleep_mode",
             reason_of(rec))
    first_push_awake(rig, "E8")
    ring = dut.api("/api/logs/ring", raw=True) if back else ""
    ck.check("E9 the unit's own lines: who asked, and the wake", "sleep asked for by bench" in ring
             and "waking by reboot (the wake time of the request)" in ring,
             [ln.strip()[-110:] for ln in ring.splitlines() if "sleep asked" in ln or "waking by reboot" in ln][-2:])


def leg_f(rig):
    print("== F: the voltage ends a sleep with a wake time: a drop first, then the rise", flush=True)
    dut = rig.dut
    rig.ready(V_AWAKE)
    t_req = time.time()
    code, st = call(dut, "POST", "/api/sleep/now", {"wake_after_s": 900, "by": "bench"})
    ck.check("F1 a sleep with a 15 min wake time at %.1f V: 200" % V_AWAKE, code == 200, "%s %s" % (code, err_of(st)))
    took = rig.wait_asleep(45)
    ck.check("F2 asleep", took is not None, "%.0f s after the request" % took if took is not None else "still awake")
    time.sleep(15)
    ck.check("F3 15 s on at %.1f V: the voltage it began with does not wake it" % V_AWAKE,
             rig.psu.meas_current() < rig.gate_a, "%.1f mA" % (rig.psu.meas_current() * 1000))
    rig.psu.set_voltage(V_SLEEPY)       # the engine goes off
    time.sleep(12)
    ck.check("F4 the battery drops: still asleep", rig.psu.meas_current() < rig.gate_a,
             "%.1f mA" % (rig.psu.meas_current() * 1000))
    back, secs, rec = rig.wake("the wake by voltage inside a timed sleep")
    total = time.time() - t_req
    ck.check("F5 the next rise wakes it, 15 min before its timer: a planned `power_wake` restart",
             back and rec.get("planned_reason") == "power_wake" and total < 300,
             "%.0f s after the rise, %.0f s after the request, %s" % (secs, total, reason_of(rec)))


def leg_g(rig):
    print("== G: sleep without a wake time, sleep mode switched off", flush=True)
    dut, st = rig.dut, rig.st
    rig.psu.set_voltage(V_AWAKE)
    sm = dut.settings("sleep_manager")
    sm["enabled"] = False
    st.submit({"sleep_manager": sm}, "sleep mode off")
    rig.ready(V_SLEEPY)
    time.sleep(12)
    s = rig.sleep_status()
    ck.check("G1 sleep mode off at %.1f V: nothing counts" % V_SLEEPY, s.get("enabled") is False and s.get("pending") == "none", s)
    n0 = rig.pushes.count()
    rig.note_errors()
    code, s = call(dut, "POST", "/api/sleep/now", {"by": "bench"})
    ck.check("G2 a sleep without a wake time under the wake voltage: 200, `request`",
             code == 200 and s.get("pending") == "request" and s.get("wake_after_s") == 0, "%s %s" % (code, err_of(s)))
    took = rig.wait_asleep(45)
    ck.check("G3 asleep, whatever the setting says", took is not None and took <= 35,
             "asleep %.0f s after it" % took if took is not None else "still awake after 45 s")
    time.sleep(2)
    last_push(rig, n0, "G4", "request", 0)
    time.sleep(10)
    ck.check("G5 it stays asleep at %.1f V" % V_SLEEPY, rig.psu.meas_current() < rig.gate_a,
             "%.1f mA" % (rig.psu.meas_current() * 1000))
    back, secs, rec = rig.wake("the wake by voltage with sleep mode off")
    ck.check("G6 the rise wakes it (`power_wake`)", back and rec.get("planned_reason") == "power_wake",
             "%.0f s, %s" % (secs, reason_of(rec)))


def plain(line):
    """a log line without its colour codes"""
    return re.sub(r"\x1b\[[0-9;]*m", "", line).strip()


def leg_h(rig):
    """A push the radios go down under ends in IDF's own E line
    (`transport_base: tcp_read error`), and a Home Assistant that answers
    late or not at all is nothing unusual (the car is away from home, the
    address a LAN one). The last push gets what is left of the entry's wait,
    6 s at most, and ends by itself."""
    print("== H: a Home Assistant that answers the last push late (%d s)" % HOLD_S, flush=True)
    dut = rig.dut
    rig.ready(V_SLEEPY)
    time.sleep(8)
    held = rig.pushes.hold(HOLD_S)
    n0 = rig.pushes.count()
    rig.note_errors()
    code, s = call(dut, "POST", "/api/sleep/now", {"by": "bench"})
    ck.check("H1 the receiver holds its answer to a `sleeping` push; a sleep asked for under the wake voltage: 200",
             held and code == 200 and isinstance(s, dict) and s.get("pending") == "request",
             "hold %s, %s %s" % ("taken" if held else "NOT taken", code, err_of(s)))
    took = rig.wait_asleep(45)
    # the grace, the push's own 6 s, the stops; 7 to 8 s when the answer comes at once (G3)
    ck.check("H2 asleep when the push's own time is over (6 s), the late answer not waited for",
             took is not None and GRACE_S + 6 <= took <= GRACE_S + 6 + 9,
             "asleep %.0f s after the request" % took if took is not None else "still awake after 45 s")
    time.sleep(2)
    posts = rig.pushes.since(n0)
    said = [p.get("status") or {} for p in posts if (p.get("status") or {}).get("sleep_state") == "sleeping"]
    rig.n_asleep = n0 + len(posts)
    ck.check("H3 the push reached the receiver all the same: `sleeping`, once",
             len(said) == 1, "%d pushes, %d of them `sleeping`" % (len(posts), len(said)))
    time.sleep(HOLD_S)                  # the late answer goes to a unit that sleeps: nothing wakes
    ck.check("H4 it stays asleep", rig.psu.meas_current() < rig.gate_a, "%.1f mA" % (rig.psu.meas_current() * 1000))
    back, secs, rec = rig.wake("the wake behind a late answer")
    lines = [plain(ln) for ln in (dut.api("/api/logs/ring", raw=True) if back else "").splitlines()]
    at = [i for i, ln in enumerate(lines) if "entering sleep" in ln]
    way = lines[at[-1]:] if at else []
    end = [i for i, ln in enumerate(way) if "components down" in ln]
    way = way[:end[0] + 1] if end else []
    bad = [ln[-120:] for ln in way if re.match(r"E \(\d+\)", ln) or "the last push was not over" in ln]
    told = [ln[-100:] for ln in way if "webhook POST failed" in ln]
    ck.check("H5 the way down in the unit's own log: the push ended by itself (one W line with its reason), "
             "no E line, nothing cut by the radios",
             bool(way) and len(told) == 1 and not bad,
             (bad or told) if way else "the ring no longer holds the way down (%d lines)" % len(lines))
    ck.check("H6 the rise wakes it (`power_wake`)", back and rec.get("planned_reason") == "power_wake",
             "%.0f s, %s" % (secs, reason_of(rec)))
    rig.pushes.hold(0)
    first_push_awake(rig, "H7")


def polled(dut, secs):
    """AutoPID's own word over @p secs: the requests the car answered in
    them, and whether the voltage pause is on at their end"""
    def read():
        a = dut.get("/api/autopid") or {}
        st = a.get("stats") if isinstance(a.get("stats"), dict) else a
        return int(st.get("polls_ok") or 0), bool(st.get("paused_voltage"))
    n0, _ = read()
    time.sleep(secs)
    n1, paused = read()
    return n1 - n0, paused


def leg_i(rig):
    """Ali, 2026-12-01: a keep-awake keeps the car polled, "optional, on by
    default". AutoPID pauses its requests under the sleep voltage so that a
    parked car's control units are not kept awake; a unit that is kept awake
    for its values (a charging session) stayed awake and read nothing."""
    print("== I: a keep-awake keeps the car polled, unless it says no", flush=True)
    dut = rig.dut
    rig.ready(V_AWAKE)
    n, paused = polled(dut, 5)
    if n < 3 or paused:
        ck.skip("I a keep-awake keeps the car polled",
                "AutoPID asks nothing on this unit at %.1f V (%d answers in 5 s): off, or no car" % (V_AWAKE, n))
        return
    rig.psu.set_voltage(V_SLEEPY)
    time.sleep(10)                      # the battery watch holds a drop for 5 s
    n, paused = polled(dut, 5)
    ck.check("I1 under the sleep voltage, no lease: the requests are paused", paused and n <= 1,
             "%d answers in 5 s, paused_voltage %s" % (n, paused))
    code, s = call(dut, "POST", "/api/sleep/keep_awake", {"seconds": 90, "by": "bench"})
    time.sleep(2)
    n, paused = polled(dut, 5)
    ck.check("I2 a lease that says nothing about polling: `keep_awake_poll` true, the requests go on",
             code == 200 and isinstance(s, dict) and s.get("keep_awake_poll") is True and not paused and n >= 3,
             "%s, poll %s, %d answers in 5 s, paused_voltage %s" % (
                 code, s.get("keep_awake_poll") if isinstance(s, dict) else s, n, paused))
    code, s = call(dut, "POST", "/api/sleep/keep_awake", {"seconds": 90, "by": "bench", "poll": False})
    time.sleep(2)
    n, paused = polled(dut, 5)
    ck.check("I3 the lease again with `poll: false`: awake, and the requests paused",
             code == 200 and isinstance(s, dict) and s.get("keep_awake_poll") is False
             and s.get("keep_awake_s", 0) > 80 and paused and n <= 1 and rig.still_awake(),
             "%s, poll %s, lease %s s, %d answers in 5 s, paused_voltage %s" % (
                 code, s.get("keep_awake_poll") if isinstance(s, dict) else s,
                 s.get("keep_awake_s") if isinstance(s, dict) else "-", n, paused))
    code, s = call(dut, "POST", "/api/sleep/keep_awake", {"seconds": 90, "by": "bench", "poll": True})
    time.sleep(2)
    n, paused = polled(dut, 4)
    code2, _ = call(dut, "DELETE", "/api/sleep/keep_awake")
    time.sleep(2)
    n2, paused2 = polled(dut, 5)
    ck.check("I4 asked for again the requests go on, and they stop when the lease is ended",
             code == 200 and not paused and n >= 2 and code2 == 200 and paused2 and n2 <= 1,
             "with the lease %d answers in 4 s (paused_voltage %s); ended: %d in 5 s (paused_voltage %s)" % (
                 n, paused, n2, paused2))
    code, body = call(dut, "POST", "/api/sleep/keep_awake", {"seconds": 90, "poll": "yes"})
    ck.check("I5 a `poll` that is not true or false: 400, and no lease",
             code == 400 and rig.sleep_status().get("keep_awake_s") == 0, "%s %s" % (code, err_of(body)))
    rig.psu.set_voltage(V_AWAKE)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", default="localhost:18081", help="host:port of the unit (the caller's tunnel)")
    ap.add_argument("--pi", default="rpi001", help="ssh name of the Pi the receiver runs on")
    ap.add_argument("--pi-ip", default="10.42.1.1", help="the Pi's address as the unit sees it")
    ap.add_argument("--port", type=int, default=8199, help="the receiver's port on the Pi")
    ap.add_argument("--psu", default="auto", help="auto (ECU sim v2's supply), http://host, or an OWON's COM port")
    ap.add_argument("--skip-floor", action="store_true", help="leave leg D out (the critical floor's 5 min)")
    ap.add_argument("--only", default="", help="legs to run, e.g. A,E (P and R always run)")
    a = ap.parse_args()
    only = {x.strip().upper() for x in a.only.split(",") if x.strip()}
    dut = Dut(a.dut)

    # ---- P ----
    h = dut.health(wait_s=40)
    if not ck.check("P1 the unit answers", h["boot_count"] is not None, h.get("version") or "no answer at " + a.dut):
        return ck.finish()
    s0 = dut.get("/api/sleep") or {}
    if not ck.check("P2 the firmware has a client's requests (`keep_awake_s` on GET /api/sleep)", "keep_awake_s" in s0,
                    sorted(s0.keys())):
        return ck.finish()
    psu = open_psu(a.psu)
    v_found = psu.voltage_setpoint()
    st = Staged(dut, ["sleep_manager", "ha_webhooks"], ck.verdict)
    print("as found: sleep_manager %s" % json.dumps(st.found["sleep_manager"]), flush=True)
    print("as found: ha_webhooks url %r, enabled %s, interval_s %s" % (
        st.found["ha_webhooks"].get("url"), st.found["ha_webhooks"].get("enabled"),
        st.found["ha_webhooks"].get("interval_s")), flush=True)
    recv_args = types.SimpleNamespace(receiver=None, serve=None, pi=a.pi, pi_ip=a.pi_ip, port=a.port)
    rig = None
    try:
        psu.set_voltage(V_AWAKE)
        base, dump = gate.start_receiver(recv_args)
        rig = Rig(dut, psu, Pushes(dump), st)
        sm = st.copy("sleep_manager")
        sm.update({"enabled": True, "sleep_mv": 13100, "wake_mv": 13200, "sleep_delay_min": 1,
                   "periodic_wakeup": False})
        if not st.submit({"sleep_manager": sm}, "a 1 min sleep delay"):
            print("the unit already had the 1 min delay", flush=True)
        dut.settled(25)
        code, body = call(dut, "POST", "/api/webhook", {"url": base + "/hook", "enabled": True, "interval": PUSH_S,
                                                       "manual_override": False})
        n0 = rig.pushes.count()
        end = time.time() + 40
        while time.time() < end and rig.pushes.count() - n0 < 2:
            time.sleep(2)
        first = (rig.pushes.since(n0) or [{}])[0].get("status") or {}
        if not ck.check("P3 the receiver stands in for Home Assistant: registered, pushes arrive with the five sleep keys",
                        code in (200, 201) and all(k in first for k in SLEEP_KEYS) and first.get("sleep_state") == "awake",
                        "POST %s, %d pushes, %s" % (code, rig.pushes.count() - n0, {k: first.get(k) for k in SLEEP_KEYS})):
            return ck.finish()
        awake_a = psu.meas_current()
        rig.gate_a = min(ASLEEP_A, awake_a / 2)
        print("awake: %.0f mA, asleep under %.1f mA" % (awake_a * 1000, rig.gate_a * 1000), flush=True)

        legs = [("A", leg_a), ("B", leg_b), ("C", leg_c), ("D", leg_d), ("E", leg_e), ("F", leg_f), ("G", leg_g), ("H", leg_h), ("I", leg_i)]
        for name, fn in legs:
            if only and name not in only:
                continue
            if name == "D" and a.skip_floor:
                ck.skip("D low battery always wins", "--skip-floor")
                continue
            fn(rig)
            if rig.asleep:
                print("the unit is still asleep after leg %s: the run ends here" % name, flush=True)
                break

        # ---- R ----
        print("== R: as found", flush=True)
        if not rig.asleep:
            psu.set_voltage(V_AWAKE)
            dut.settled(20)
            st.restore(ck)
            wh = dut.get("/api/webhook") or {}
            ck.check("R4 the webhook as found", (wh.get("url") or "") == (st.found["ha_webhooks"].get("url") or ""),
                     wh.get("url") or "(none)")
        ck.check("R5 the receiver answered every time it was read", rig.pushes.blind == 0,
                 "%d reads without an answer" % rig.pushes.blind)
    finally:
        try:
            psu.set_voltage(V_AWAKE if (rig is not None and rig.asleep) else v_found)
            if rig is not None and rig.asleep:      # a failed run left the unit asleep: wake it, then as found
                dut.wait_up(150)
                psu.set_voltage(v_found)
            print("supply: %.2f V as found" % v_found, flush=True)
        finally:
            psu.close()
            gate.stop_receiver(recv_args)
    return ck.finish()


if __name__ == "__main__":
    sys.exit(main())
