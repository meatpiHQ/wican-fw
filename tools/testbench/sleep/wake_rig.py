#!/usr/bin/env python3
"""What the benches of a wake that sends share (2026-12-10).

A unit that sleeps answers nothing, and a short wake lasts seconds: the
benches of the battery alerts and of the rules that run asleep read what the
unit did from the outside.

  CurrentLog  the supply's current, sampled for the whole run: asleep the
              unit draws about 4.5 mA, awake about 46 mA, so every wake is a
              span on that line, with its length
  Collector   mosquitto_sub on the Pi for the whole run: every message under
              the unit's topic prefix with the PC's time
  Receiver    Home Assistant's stand-in on the Pi: a server that takes the
              unit's pushes (and a rule's http.post), answers 200 and notes
              per push the Pi's time and the sleep keys of `status`

The Pi is reached by ssh (BatchMode); the supply is the simulator's
(lib/bench_psu.py).
"""
import json
import os
import subprocess
import sys
import threading
import re
import time
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import pcbench  # noqa: E402

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
V_AWAKE = 14.0          # above the wake voltage (13.2 V)
ASLEEP_A = 0.015        # awake about 46 mA, asleep about 4.5 mA at the pin
RECV_PORT = 8209
RECV_LOG = "/tmp/sleep_wake_recv.log"
RECV_PY = "/tmp/sleep_wake_recv.py"
# the bracket keeps pkill -f from matching the shell that runs the command
RECV_KILL = "pkill -f '[s]leep_wake_recv.py' 2>/dev/null"
SHORT_MAX_S = 45        # SM_SHORT_WAKE_MAX_MS
ENTRY_S = 15            # the sleep entry behind a short wake (the pushes, MQTT, the radios)
V_REST = 12.9           # under the sleep voltage (13.1 V): the unit sleeps after its delay
STATUS_KEYS = ("sleep_state", "sleep_cause", "short_wake", "battery_low", "battery_protect",
               "battery_protect_v", "battery_protect_time", "battery_low_last_v", "battery_low_last_time")

RECV = r'''import gzip, http.server, json, time
LOG = "%s"
KEYS = %r
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); b = self.rfile.read(n)
        if self.headers.get("Content-Encoding") == "gzip":
            try: b = gzip.decompress(b)
            except Exception: pass
        rec = {"t": time.time(), "path": self.path}
        try:
            d = json.loads(b)
            st = d.get("status") if isinstance(d, dict) else None
            if isinstance(st, dict): rec["status"] = {k: st[k] for k in KEYS if k in st}
            else: rec["body"] = b.decode("utf-8", "replace")[:300]
        except Exception:
            rec["body"] = b.decode("utf-8", "replace")[:300]
        open(LOG, "a").write(json.dumps(rec) + "\n")
        self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("0.0.0.0", %d), H).serve_forever()
''' % (RECV_LOG, STATUS_KEYS, RECV_PORT)


def pi(host, cmd, timeout=30, data=None):
    """One command on the Pi; the text it printed ('' on a timeout)."""
    for _ in range(2):              # a cold ssh handshake stalls now and then
        try:
            p = subprocess.run(SSH + [host, cmd], capture_output=True, timeout=timeout,
                               input=data, stdin=None if data is not None else subprocess.DEVNULL)
            return (p.stdout + p.stderr).decode("utf-8", "replace").strip()
        except subprocess.TimeoutExpired:
            pass
    return ""


def broker_host(mqtt_settings):
    """The Pi as the unit sees it: the host of the broker it is set to."""
    return urllib.parse.urlparse(mqtt_settings.get("url") or "").hostname or ""


class CurrentLog(threading.Thread):
    """The supply's current for the whole run. The supply is asked by this
    thread and by the bench (set_voltage): one at a time."""

    def __init__(self, psu, period_s=0.5):
        super().__init__(daemon=True)
        self.psu, self.period = psu, period_s
        self.lock = threading.Lock()
        self.samples = []           # (PC time, amps)
        self.on = True
        self.start()

    def run(self):
        while self.on:
            try:
                with self.lock:
                    a = self.psu.meas_current()
                self.samples.append((time.time(), a))
            except Exception:
                pass                # the supply did not answer this once
            time.sleep(self.period)

    def set_voltage(self, volts):
        with self.lock:
            self.psu.set_voltage(volts)

    def stop(self):
        self.on = False

    def asleep_now(self):
        last = [a for _t, a in self.samples[-3:]]
        return len(last) == 3 and all(a < ASLEEP_A for a in last)

    def wait_asleep(self, secs):
        """the PC's time at which the unit was asleep (three samples), or None"""
        end = time.time() + secs
        while time.time() < end:
            if self.asleep_now():
                return self.samples[-3][0]
            time.sleep(0.5)
        return None

    def wait_awake(self, secs, since=None):
        """the PC's time of the first of two samples above the sleep level
        after @p since (now), or None"""
        t0 = time.time() if since is None else since
        end = time.time() + secs
        while time.time() < end:
            sp = self.spans(t0)
            if sp:
                return sp[0][0]
            time.sleep(0.5)
        return None

    def spans(self, t_from, t_to=None):
        """The wakes between two times: [(begin, end or None while it lasts)].
        A wake begins with two samples above the sleep level in a row and
        ends with three under it."""
        out, begin, up, down, prev_t = [], None, 0, 0, None
        for t, a in list(self.samples):
            if t < t_from or (t_to is not None and t > t_to):
                continue
            if a >= ASLEEP_A:
                up, down = up + 1, 0
                if begin is None and up >= 2:
                    begin = prev_t if prev_t is not None else t
            else:
                down, up = down + 1, 0
                if begin is not None and down >= 3:
                    out.append((begin, t - 2 * self.period))
                    begin = None
            prev_t = t
        if begin is not None:
            out.append((begin, None))
        return out


class Collector(threading.Thread):
    """mosquitto_sub on the Pi for the whole run: (PC time, topic, payload)
    of every message under the prefix that was not a retained one handed to
    the new subscriber."""

    def __init__(self, host, prefix, secs):
        super().__init__(daemon=True)
        self.up = threading.Event()
        self.events = []
        self.p = subprocess.Popen(
            SSH + [host, "echo SUBSCRIBER_UP; exec timeout %d mosquitto_sub -h localhost -t '%s/#' "
                         "-F '%%r %%t %%p' 2>/dev/null" % (secs, prefix)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace")
        self.start()

    def run(self):
        for ln in self.p.stdout:
            if not self.up.is_set() and ln.strip() == "SUBSCRIBER_UP":
                self.up.set()
                continue
            parts = ln.rstrip("\n").split(" ", 2)
            if len(parts) == 3 and parts[0] == "0":
                self.events.append((time.time(), parts[1], parts[2]))
        self.p.wait()

    def since(self, t0, topic_end=None, t1=None):
        return [(t, tp, p) for t, tp, p in list(self.events)
                if t >= t0 and (t1 is None or t <= t1) and (topic_end is None or tp.endswith(topic_end))]

    def stop(self):
        try:
            self.p.kill()
        except OSError:
            pass


class Receiver:
    """Home Assistant's stand-in on the Pi. `skew` is the Pi's clock minus
    this PC's, so a push's time reads on the PC's clock."""

    def __init__(self, host, pi_ip):
        self.host, self.ip = host, pi_ip
        self.skew = 0.0

    def url(self, path="/api/webhook/sleepbench"):
        return "http://%s:%d%s" % (self.ip, RECV_PORT, path)

    def start(self, fresh=True):
        pi(self.host, RECV_KILL)
        if fresh:
            pi(self.host, "rm -f %s; cat > %s" % (RECV_LOG, RECV_PY), data=RECV.encode())
        pi(self.host, "nohup python3 %s >/dev/null 2>&1 &" % RECV_PY)
        for _ in range(10):
            if pi(self.host, "ss -ltn | grep -c ':%d '" % RECV_PORT).strip() == "1":
                break
            time.sleep(0.5)
        else:
            raise pcbench.Bench("the receiver on the Pi did not start (python3 there? port %d free?)" % RECV_PORT)
        t0 = time.time()
        out = pi(self.host, "date +%s.%N")
        t1 = time.time()
        try:
            self.skew = float(out) - (t0 + t1) / 2
        except ValueError:
            self.skew = 0.0

    def down(self):
        """nothing listens: a push is refused at once"""
        pi(self.host, RECV_KILL)

    def stop(self):
        pi(self.host, RECV_KILL + "; rm -f %s %s" % (RECV_PY, RECV_LOG))

    def records(self):
        out = pi(self.host, "cat %s 2>/dev/null" % RECV_LOG)
        recs = []
        for ln in out.splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            r["t"] = r.get("t", 0) - self.skew
            recs.append(r)
        return recs

    def pushes(self, t0, t1=None):
        """the unit's pushes (their `status` keys) between two PC times"""
        return [r for r in self.records()
                if "status" in r and r["t"] >= t0 and (t1 is None or r["t"] <= t1)]

    def posts(self, t0, path):
        """a rule's http.post bodies to @p path since a PC time"""
        return [r for r in self.records() if r.get("path") == path and r["t"] >= t0]


def alert_wakes(dut, since_seq):
    """The restart tracker's records of short wakes after record @p since_seq
    (it holds 8 boots)."""
    recs = dut.get("/api/restart/history").get("records", [])
    return [r for r in recs if (r.get("seq") or 0) > since_seq and r.get("planned_reason") == "alert_wake"]


def newest_record(dut):
    recs = dut.get("/api/restart/history").get("records", [])
    return max(recs, key=lambda r: r.get("seq") or 0) if recs else {}


def wait_up(dut, secs=150):
    """the unit answers again; its boot count"""
    end = time.time() + secs
    while time.time() < end:
        b = dut.boot_count()
        if b is not None:
            return b
        time.sleep(2)
    raise pcbench.Bench(f"the unit did not answer within {secs} s" + pcbench.GONE_HINT)


def uptime_s(dut):
    h, m, s = [int(x) for x in dut.get("/api/status").get("uptime", "0:0:0").split(":")]
    return h * 3600 + m * 60 + s


def past_grace(dut, secs=25):
    """past the boot grace of the sleep task (15 s)"""
    end = time.time() + 60
    while time.time() < end and uptime_s(dut) < secs:
        time.sleep(2)


def wait_for(fn, secs, step=1.0):
    end = time.time() + secs
    while time.time() < end:
        r = fn()
        if r:
            return r
        time.sleep(step)
    return fn()


class Rig:
    """The unit, the supply, the broker and the stand-in of one run."""

    def __init__(self, run, dut, cur, recv, pi_host, prefix):
        self.run, self.dut, self.cur, self.recv = run, dut, cur, recv
        self.pi, self.prefix = pi_host, prefix
        self.col = None
        self.new_collector()

    def new_collector(self):
        if self.col is not None:
            self.col.stop()
        self.col = Collector(self.pi, self.prefix, 3600)
        if not self.col.up.wait(40):
            raise pcbench.Bench("the collector on the Pi did not start (mosquitto_sub there?)")

    def awake(self):
        """above the wake voltage, answering, past the boot grace, the
        low-battery warning armed"""
        self.cur.set_voltage(V_AWAKE)
        wait_up(self.dut, 150)
        past_grace(self.dut)

    def to_sleep(self, volts=V_REST):
        """by the sleep delay; the PC's time at which the unit was asleep"""
        self.dut.sweep()
        self.cur.set_voltage(volts)
        t = self.cur.wait_asleep(170)
        if t is None:
            self.cur.set_voltage(V_AWAKE)
            raise pcbench.Bench(f"not asleep 170 s after the supply went to {volts} V")
        time.sleep(6)
        return t

    def short_wake(self, t_from, within, what, ring=False):
        """One short wake that begins within @p within s of @p t_from:
        (begin, end) on the PC's clock, or None. With @p ring the unit's log
        ring is read while it is up and left in `self.wake_ring` (the lines
        the unit wrote asleep, just before the wake, are a boot or two old
        by the time it is awake for good, and the ring of 16 KB has rolled
        past them then)."""
        self.wake_ring = ""
        t_wake = self.cur.wait_awake(within, since=t_from)
        if t_wake is None:
            return None
        self.dut.restarts += 1
        end = time.time() + SHORT_MAX_S + ENTRY_S + 25
        while time.time() < end:
            if ring:
                code, text = self.dut.api("/api/logs/ring", timeout=3)
                if code == 200 and isinstance(text, str) and text:
                    self.wake_ring = re.sub(r"\x1b\[[0-9;]*m", "", text)
            sp = [s for s in self.cur.spans(t_from) if s[0] >= t_wake - 1]
            if sp and sp[0][1] is not None:
                print(f"   {what}: awake {sp[0][1] - sp[0][0]:.0f} s, "
                      f"{sp[0][0] - t_from:.0f} s after the step", flush=True)
                return sp[0]
            time.sleep(1)
        return (t_wake, None)

    def quiet(self, t_from, secs):
        """no wake for @p secs from now; the wakes seen since @p t_from"""
        time.sleep(secs)
        return self.cur.spans(t_from)

    def back_by_voltage(self):
        """the supply above the wake voltage; the wake's restart record"""
        self.cur.set_voltage(V_AWAKE)
        wait_up(self.dut, 150)
        self.dut.restarts += 1
        past_grace(self.dut)
        return newest_record(self.dut)
