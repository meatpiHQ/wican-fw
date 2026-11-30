#!/usr/bin/env python3
"""The MQTT status topic says `offline` when the unit ends its broker session
itself (a sleep, a planned restart) -> MQTT STATUS PASS.

GitHub issue 1111 (6.0.0-beta.16): "The mqtt status is always online, even
when the device goes to sleep". The status topic `<prefix>/status` holds a
retained `{"status": "online"}` from every connect, and the session's last
will is a retained `{"status": "offline"}`. A broker publishes a will only
for a session that DIED: one the client ends with a DISCONNECT packet has its
will thrown away (MQTT 3.1.1, 3.14.4). The firmware stops its client that way
in the sleep entry's teardown, and since 2026-10-27 before a planned restart
too, so the retained `online` stood for as long as the unit slept. The 4.x
firmware never said DISCONNECT (WiFi went down under the client) and its
broker published the will 1.5 keepalives later.

Legs (each check prints PASS/FAIL; the verdict is the last line):
  P  the unit answers, its broker session is up, the supply answers; a
     collector (mosquitto_sub on the Pi) on the status topic for the run
  A  awake: a new client reads the retained `online`
  B  a planned restart (the submit that stages a 1 min sleep delay, or
     POST /api/restart when the unit already has it): `offline` first, then
     `online` once the unit is back
  C  the sleep entry: the supply under the sleep voltage, the unit asleep by
     its own supply current; `offline` on the topic by the entry, and a new
     client reads the retained `offline` while the unit sleeps. When that
     fails the bench waits out the will's time (1.5 keepalives) and half a
     minute more and says what the topic holds then.
  D  the wake: the supply above the wake voltage, a `power_wake` restart,
     `online` again (live and retained), no E line between the entry and
     the wake in the ring log, and the unit's own line: the broker
     acknowledged `offline`
  E  a broker that does not answer: mosquitto frozen on the Pi for 7 s
     (SIGSTOP, and the same shell there thaws it), a planned restart inside
     that time. The unit waits its 2 s, says so at W, restarts all the same
     and logs no E line; the message it wrote is the first thing the thawed
     broker hands out (`offline`, then `online`).
  R  settings as found (a planned restart, `offline` then `online` once
     more), the supply as found, planned restarts only, no new E line

  python mqtt_status_bench.py --dut localhost:18081 --pi rpi001 [--psu auto]
The tunnel to the unit's port 80 is the caller's (ssh -N -L
18081:<unit>:80 rpi001). Needs mosquitto with its clients on the Pi, the
broker the unit's mqtt_manager already points at, and the unit on the
simulator's supply (lib/bench_psu.py).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from bench_psu import open_psu  # noqa: E402
from dp_bench import Checks, Dut, Staged  # noqa: E402

V_AWAKE = 14.0      # above the wake voltage (13.2 V) with room for the harness
V_SLEEPY = 12.5     # under the sleep voltage (13.1 V) by the same room
ASLEEP_A = 0.015    # awake about 46 mA, asleep about 4.5 mA at the pin
ANSI = re.compile(r"\x1b\[[0-9;]*m")
ck = Checks("MQTT STATUS")


def pi(host, cmd, timeout=40):
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", host, cmd], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p.stdout


def status_word(payload):
    try:
        return str(json.loads(payload).get("status"))
    except (ValueError, AttributeError):
        return "?" + payload.strip()[:40]


class Collector(threading.Thread):
    """mosquitto_sub on the Pi for the whole run: (PC time, status word) for
    every message on the topic. `up` is set once the shell that starts it
    runs there (an ssh to the Pi does not begin at once). The first message
    is the retained one the broker hands a new subscriber."""

    def __init__(self, host, topic, secs):
        super().__init__(daemon=True)
        self.up = threading.Event()
        self.events = []
        self.p = subprocess.Popen(
            ["ssh", "-o", "BatchMode=yes", host,
             "echo SUBSCRIBER_UP; exec timeout %d mosquitto_sub -h localhost -t '%s' -F %%r,%%p 2>/dev/null"
             % (secs, topic)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace")
        self.start()

    def run(self):
        for ln in self.p.stdout:
            if not self.up.is_set() and ln.strip() == "SUBSCRIBER_UP":
                self.up.set()
                continue
            if "," in ln:
                self.events.append((time.time(), status_word(ln.split(",", 1)[1])))
        self.p.wait()

    def since(self, t0, t1=None):
        return [(t, w) for t, w in list(self.events) if t >= t0 and (t1 is None or t <= t1)]

    def stop(self):
        try:
            self.p.kill()
        except OSError:
            pass


def retained(host, topic):
    """what a client that connects now is handed: the retained status word"""
    out = pi(host, "timeout 5 mosquitto_sub -h localhost -C 1 -W 3 -t '%s' -F %%r,%%p 2>/dev/null" % topic)
    for ln in out.splitlines():
        if ln.startswith("1,"):
            return status_word(ln[2:])
    return "nothing retained"


def broker_log(host, client_id, n=4):
    """the broker's own last words about the unit's client (needs sudo -n on the Pi)"""
    out = pi(host, "sudo -n tail -n 400 /var/log/mosquitto/mosquitto.log 2>/dev/null | grep -F '%s' | tail -n %d"
             % (client_id, n))
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


def mqtt_up(dut, secs=60):
    end = time.time() + secs
    while time.time() < end:
        if ((dut.get("/api/status", timeout=5) or {}).get("bits") or {}).get("mqtt_connected"):
            return True
        time.sleep(1)
    return False


def offline_then_online(col, t0, first, second, what):
    """the two checks of a planned restart: `offline` first, `online` after it"""
    end = time.time() + 30
    while time.time() < end and not any(w == "online" for _, w in col.since(t0)):
        time.sleep(1)
    ev = col.since(t0)
    words = [w for _, w in ev]
    t_off = next((t for t, w in ev if w == "offline"), None)
    ck.check("%s `offline` on the topic at %s" % (first, what), t_off is not None,
             "%.1f s after the request" % (t_off - t0) if t_off else "the topic said: %s" % (words or "nothing"))
    t_on = next((t for t, w in ev if w == "online" and (t_off is None or t > t_off)), None)
    ck.check("%s `online` again once the unit is back from %s" % (second, what), t_on is not None and t_off is not None,
             "%.1f s after the request" % (t_on - t0) if t_on else "the topic said: %s" % (words or "nothing"))


def freeze_broker(host, secs):
    """mosquitto on the Pi stopped for @p secs: its sockets stay open and
    take bytes, it answers nothing. The shell that freezes it thaws it, so a
    bench that dies here leaves no frozen broker. The process, once frozen;
    None when it could not be (no sudo -n on the Pi)."""
    p = subprocess.Popen(
        ["ssh", "-o", "BatchMode=yes", host,
         "pid=$(pidof mosquitto) && sudo -n kill -STOP $pid && echo FROZEN && sleep %d; "
         "sudo -n kill -CONT $pid; echo THAWED" % secs],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace")
    if p.stdout.readline().strip() == "FROZEN":
        return p
    p.wait()
    return None


def ring_lines(dut):
    """the ring log, oldest line first (it survives a warm restart)"""
    try:
        return [ANSI.sub("", ln) for ln in dut.api("/api/logs/ring", raw=True).splitlines()]
    except Exception:  # noqa: BLE001
        return []


def is_e(line):
    return " E (" in line or line.startswith("E (")


def ring_between(dut, start, stop):
    """the ring log's lines from the last @p start marker to the first @p stop
    marker behind it; None without the start marker"""
    lines = ring_lines(dut)
    at = max((i for i, ln in enumerate(lines) if start in ln), default=-1)
    if at < 0:
        return None
    out = []
    for ln in lines[at:]:
        out.append(ln)
        if stop in ln:
            break
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", default="localhost:18081", help="host:port of the unit (the caller's tunnel)")
    ap.add_argument("--pi", default="rpi001", help="ssh name of the Pi with the broker")
    ap.add_argument("--psu", default="auto", help="auto (ECU sim v2's supply), http://host, or an OWON's COM port")
    a = ap.parse_args()
    dut = Dut(a.dut)

    # ---- P ----
    h = dut.health(wait_s=40)
    if not ck.check("P1 the unit answers", h["boot_count"] is not None, h.get("version") or "no answer at " + a.dut):
        return ck.finish()
    mm = dut.settings("mqtt_manager")
    info = dut.get("/api/info") or {}
    prefix = mm.get("topic_prefix") or "wican/%s" % info.get("device_id")
    client_id = mm.get("client_id") or "wican_%s" % info.get("device_id")
    topic = prefix + "/status"
    keepalive = int(mm.get("keepalive_s") or 30)
    if not ck.check("P2 the broker session is up", mm.get("enabled") is True and mqtt_up(dut, 20),
                    "%s, topic %s, keepalive %d s" % (mm.get("url"), topic, keepalive)):
        return ck.finish()
    psu = open_psu(a.psu)
    v_found = psu.voltage_setpoint()
    st = Staged(dut, ["sleep_manager"], ck.verdict)
    col = Collector(a.pi, topic, 1500)
    slept = False
    try:
        if not ck.check("P3 the collector on the Pi started", col.up.wait(40)):
            return ck.finish()
        psu.set_voltage(V_AWAKE)
        time.sleep(2)

        # ---- A ----
        ck.check("A1 awake: a new client reads the retained `online`", retained(a.pi, topic) == "online",
                 retained(a.pi, topic))

        # ---- B ----
        print("== B: a planned restart", flush=True)
        sm = st.copy("sleep_manager")
        sm.update({"enabled": True, "sleep_mv": 13100, "wake_mv": 13200, "sleep_delay_min": 1,
                   "periodic_wakeup": False})
        t0 = time.time()
        if not st.submit({"sleep_manager": sm}, "a 1 min sleep delay"):
            st.restart("the unit already had the 1 min delay")
        ck.check("B0 the broker session is up again", mqtt_up(dut))
        offline_then_online(col, t0, "B1", "B2", "a planned restart")
        print("   the broker's log: %s" % broker_log(a.pi, client_id), flush=True)

        # ---- C ----
        print("== C: the sleep entry (%.1f V, a 1 min delay)" % V_SLEEPY, flush=True)
        dut.settled(20)
        awake_a = psu.meas_current()
        e_last = dut.health()["log_errors"]
        t_low = time.time()
        psu.set_voltage(V_SLEEPY)
        gate = min(ASLEEP_A, awake_a / 2)
        end = time.time() + 180
        amps = None
        while time.time() < end:
            amps = psu.meas_current()
            if amps < gate:
                break
            if time.time() - t_low < 45:    # the boot's E count while the unit surely answers: no
                e_now = dut.health()["log_errors"]              # request hangs across the entry
                e_last = e_now if e_now is not None else e_last
                time.sleep(4)
            time.sleep(0.5)
        t_entry = time.time()
        slept = ck.check("C0 the unit is asleep by its supply current", amps is not None and amps < gate,
                         "%.0f mA awake, %.1f mA %.0f s after the supply step" % (awake_a * 1000, (amps or 0) * 1000,
                                                                                  t_entry - t_low))
        if slept:
            ev = col.since(t_low, t_entry + 5)
            t_off = next((t for t, w in ev if w == "offline"), None)
            c1 = ck.check("C1 `offline` on the topic by the sleep entry", t_off is not None,
                          "%.1f s before the supply current fell" % (t_entry - t_off) if t_off
                          else "the topic said: %s" % ([w for _, w in ev] or "nothing"))
            time.sleep(8)
            word = retained(a.pi, topic)
            c2 = ck.check("C2 asleep: a new client reads the retained `offline`", word == "offline", word)
            if not (c1 and c2):
                wait = t_entry + 1.5 * keepalive + 30 - time.time()
                print("   waiting out the will's time (1.5 x %d s keepalive) and 30 s more..." % keepalive, flush=True)
                time.sleep(max(0, wait))
                print("   INFO: %.0f s after the entry the topic holds `%s`, the unit draws %.1f mA"
                      % (time.time() - t_entry, retained(a.pi, topic), psu.meas_current() * 1000), flush=True)
            ck.check("C3 the unit is still asleep", psu.meas_current() < gate, "%.1f mA" % (psu.meas_current() * 1000))
            print("   the broker's log: %s" % broker_log(a.pi, client_id), flush=True)

            # ---- D ----
            print("== D: the wake (%.1f V)" % V_AWAKE, flush=True)
            t_wake = time.time()
            psu.set_voltage(V_AWAKE)
            back = dut.wait_up(120)
            slept = False
            st.woke("the wake from the sleep", e_last)
            rec = {}
            if ck.check("D0 the unit is back", back, "%.0f s after the supply step" % (time.time() - t_wake)):
                recs = (dut.get("/api/restart/history") or {}).get("records") or []
                rec = max(recs, key=lambda r: r.get("seq") or 0) if recs else {}
            ck.check("D1 the wake is a planned `power_wake` restart",
                     rec.get("planned") is True and rec.get("planned_reason") == "power_wake",
                     {k: rec.get(k) for k in ("planned", "planned_reason", "source")})
            ck.check("D2 the broker session is up again", mqtt_up(dut))
            time.sleep(2)
            ck.check("D3 `online` on the topic after the wake", any(w == "online" for _, w in col.since(t_wake)),
                     [w for _, w in col.since(t_wake)])
            ck.check("D4 awake: a new client reads the retained `online`", retained(a.pi, topic) == "online",
                     retained(a.pi, topic))
            nap = ring_between(dut, "sleep_manager: entering sleep", "sleep_manager: waking by reboot")
            if nap is None:
                ck.skip("D5 no E line between the sleep entry and the wake", "the ring no longer holds the entry")
            else:
                e_lines = [ln for ln in nap if is_e(ln)]
                ck.check("D5 no E line between the sleep entry and the wake", not e_lines, e_lines[:3] or "")
                said = [ln.strip()[:120] for ln in nap if "mqtt_manager" in ln]
                ck.check("D6 the unit's own word: the broker acknowledged `offline`",
                         any("status offline (acknowledged" in ln for ln in said), said[:3] or "no mqtt_manager line")

        # ---- E ----
        print("== E: a broker that does not answer", flush=True)
        if mqtt_up(dut, 30):
            dut.settled(20)
            ice = freeze_broker(a.pi, 7)
            if ice is None:
                ck.skip("E the unit's wait for a broker that does not answer", "mosquitto on the Pi could not be frozen")
            else:
                t0 = time.time()
                st.restart("with the broker frozen")
                ice.wait(timeout=30)
                ck.check("E0 the broker session is up again", mqtt_up(dut))
                lines = ring_lines(dut)
                at = max((i for i, ln in enumerate(lines) if "restart_tracker: restarting:" in ln), default=-1)
                before = lines[max(0, at - 20):max(0, at)]      # the request, the manager's lines, the marker
                said = [ln.strip()[:130] for ln in before if "mqtt_manager" in ln]
                ck.check("E1 the unit said at W that the broker did not acknowledge `offline`",
                         any("W (" in ln and "did not acknowledge" in ln for ln in said), said or "no mqtt_manager line")

                def stamp(needle):      # the log time in ms of the last line that holds needle
                    hits = [re.search(r"\((\d+)\)", ln) for ln in before if needle in ln]
                    return int(hits[-1].group(1)) if hits and hits[-1] else None

                asked, stopped = stamp("reboot requested"), stamp("mqtt_manager: stopped before the restart")
                held = (stopped - asked) / 1000.0 if asked is not None and stopped is not None else -1
                ck.check("E2 the restart waited its 2 s and no longer", 2.5 <= held <= 4.5,
                         "%.1f s from the request to `stopped before the restart` (about 1 s with a broker that answers)"
                         % held)
                e_lines = [ln for ln in lines[max(0, at - 20):] if is_e(ln)]
                ck.check("E3 no E line around that restart", at >= 0 and not e_lines, e_lines[:3] or "")
                offline_then_online(col, t0, "E4", "E5", "a restart with the broker frozen")
        else:
            ck.skip("E the unit's wait for a broker that does not answer", "no broker session")

        # ---- R ----
        print("== R: the settings as found", flush=True)
        t0 = time.time()
        changed = st.found["sleep_manager"] != dut.settings("sleep_manager")
        st.restore(ck)
        if changed:
            ck.check("R4 the broker session is up again", mqtt_up(dut))
            offline_then_online(col, t0, "R5", "R6", "the restart of the restore")
    finally:
        try:
            psu.set_voltage(V_AWAKE if slept else v_found)
            if slept:                   # a failed run left the unit asleep: wake it, then the supply as found
                dut.wait_up(120)
                psu.set_voltage(v_found)
            print("supply: %.2f V as found" % v_found, flush=True)
        finally:
            psu.close()
            col.stop()
    return ck.finish()


if __name__ == "__main__":
    sys.exit(main())
