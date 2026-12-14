#!/usr/bin/env python3
"""A stand-in for the WiCAN's motion sensor, for a DRY RUN of
imu_shake_bench.py while the real unit is not free.

It answers the routes the bench uses (`/api/info`, `/api/imu`,
`/api/events/log`, `/api/settings/imu_manager`, `/api/settings/submit`,
`/api/restart/history`, `/api/logs/ring`) on 127.0.0.1 and "feels" the real
shaker by reading the shaker's own record: a poll every 200 ms, one
`imu.bump` per poll that saw the motor run, at most one per 500 ms; motion
that lasts 2.5 s is "sustained" (`imu.motion active`), repeated every second
while it lasts, `stationary` after `stationary_s` of quiet. A settings
change needs its submit and a 3 s "restart", as on the unit.

IT PROVES NOTHING ABOUT THE WICAN. It is the documented behaviour written a
second time, so the bench's own flow, its clock mapping, its settings change
and restore and its verdict can run before the first real run. `fault`
breaks one rule on purpose so each check of the bench can be seen to fail:

  no_gate   a bump at every poll (the 500 ms gate gone)
  deaf      no bump at all
  flap      sustained motion is reported once and never again
  late      `stationary` comes 4 s late
  noisy     a bump every 3 s with the motor still
  loose     the motor does not reach the sensor (no vibration in /api/imu)

and one that is no fault but what the first unit did (2026-12-15):

  nosmd     no sustained motion is ever reported, whatever the motor plays
"""
import json
import random
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

POLL_S = 0.2
GATE_S = 0.5
SUSTAIN_S = 2.5
SMD_EVERY_S = 1.0
RESTART_S = 3.0
RING = 32
FAULTS = ("", "no_gate", "deaf", "flap", "late", "noisy", "loose", "nosmd")
DEFAULTS = {"enabled": True, "smd": True, "wom": False, "smd_sensitivity": 0, "wom_threshold": 32,
            "stationary_s": 3, "cli": True}


class StandIn:
    def __init__(self, shaker, fault=""):
        self.sh = shaker
        self.fault = fault
        self.stored = dict(DEFAULTS)     # what the next start will apply
        self.applied = dict(DEFAULTS)
        self.dirty = False
        self.boots = 1
        self.boot_pc = shaker.clock()
        self.segs = {}                   # the shaker's record, read on from its last entry
        self.lock = threading.Lock()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.address = f"127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()

    # ---- the model ---------------------------------------------------------
    def driven(self, now):
        """[(start, end)] on the PC's clock: when the motor ran since the start."""
        out = []
        last = max(self.segs) if self.segs else None
        for s in self.sh.log(first=last):    # the last one again: a running buzz gets its length
            self.segs[s["seg"]] = s
        for s in self.segs.values():
            a = self.sh.pc_time(s["t_ms"])
            b = min(a + s["ms"] / 1000.0, now)
            if b > self.boot_pc and b > a:
                out.append((max(a, self.boot_pc), b))
        return out

    def events(self, now):
        """Every event published from the start until `now`, and the state."""
        driven = self.driven(now)
        cfg = self.applied
        out = []
        last_pub = None
        moving_since = None
        last_moving = None
        last_smd = None
        smd_count = 0
        last_motion = 0.0
        active = False
        ticks = int((now - self.boot_pc) / POLL_S)
        for k in range(1, ticks + 1):
            t = self.boot_pc + k * POLL_S
            moved = any(a < t and b + 0.03 > t - POLL_S for a, b in driven)
            if self.fault == "noisy" and k % 15 == 0:
                moved = True
            bump = moved and cfg["wom"] and cfg["enabled"] and self.fault != "deaf"
            if bump and (last_pub is None or t - last_pub >= GATE_S - 1e-6 or self.fault == "no_gate"):
                last_pub = t
                out.append((t, "bump", {"axes": 4}))
            if moved:
                if moving_since is None or t - last_moving > 2 * POLL_S + 1e-6:
                    moving_since = t
                    smd_count = 0
                    last_smd = None
                last_moving = t
                due = (last_smd is None and t - moving_since >= SUSTAIN_S - 1e-6) or \
                      (last_smd is not None and t - last_smd >= SMD_EVERY_S - 1e-6)
                if due and cfg["smd"] and cfg["enabled"] and self.fault != "nosmd" \
                        and not (self.fault == "flap" and smd_count):
                    last_smd = t
                    smd_count += 1
                    last_motion = t
                    if not active:
                        active = True
                        out.append((t, "motion", {"state": "active"}))
            hold = cfg["stationary_s"] + (4.0 if self.fault == "late" else 0.0)
            if active and t - last_motion >= hold - 1e-6:
                active = False
                out.append((t, "motion", {"state": "stationary"}))
        return out, active

    # ---- the routes --------------------------------------------------------
    def get(self, path):
        now = self.sh.clock()
        if path == "/api/info":
            return 200, {"device_id": "standin00000", "fw_build": "stand-in (not a WiCAN)"}
        if path == "/api/restart/history":
            return 200, {"boot_count": self.boots}
        if path == "/api/logs/ring":
            return 200, "I (1000) imu_manager: started (stand-in)\n"
        if path == "/api/settings/imu_manager":
            return 200, dict(self.stored, degraded=False, pending_reboot=self.dirty)
        if path == "/api/events/log":
            evs, _ = self.events(now)
            ring = [{"source": "imu", "name": name, "ts_us": round((t - self.boot_pc) * 1e6),
                     "data": data, "fired": []} for t, name, data in evs][-RING:]
            return 200, {"stats": {"running": True, "published": len(evs), "dropped": 0}, "events": ring}
        if path == "/api/imu":
            _, active = self.events(now)
            shaken = any(a <= now <= b for a, b in self.driven(now)) and self.fault != "loose"
            amp = 0.35 if shaken else 0.002
            accel = {"x": round(0.012 + random.uniform(-amp, amp) / 6, 3),
                     "y": round(-0.031 + random.uniform(-amp, amp) / 6, 3),
                     "z": round(0.998 + random.uniform(-amp, amp), 3)}
            return 200, {"activity": "active" if active else "stationary", "accel": accel, "temp": 24.5}
        return 404, {"error": "not found"}

    def put(self, path, body):
        if path != "/api/settings/imu_manager" or not isinstance(body, dict):
            return 404, {"error": "not found"}
        doc = {k: body[k] for k in DEFAULTS if k in body}
        doc = dict(DEFAULTS, **doc)
        if not 1 <= int(doc["wom_threshold"]) <= 255 or not 1 <= int(doc["stationary_s"]) <= 3600:
            return 400, {"error": "out of range"}
        changed = doc != self.stored
        self.stored = doc
        self.dirty = self.dirty or changed
        return 200, {"ok": True, "changed": changed}

    def post(self, path):
        if path != "/api/settings/submit":
            return 404, {"error": "not found"}
        reboot = self.dirty
        if reboot:
            self.dirty = False
            self.applied = dict(self.stored)
            self.boots += 1
            self.boot_pc = self.sh.clock() + RESTART_S
        return 200, {"ok": True, "reboot": reboot}

    def _handler(self):
        standin = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):   # quiet
                pass

            def _reply(self, method):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                with standin.lock:
                    if standin.sh.clock() < standin.boot_pc:
                        code, body = 503, {"error": "restarting"}
                    elif method == "GET":
                        code, body = standin.get(self.path)
                    elif method == "PUT":
                        code, body = standin.put(self.path, json.loads(raw or b"{}"))
                    else:
                        code, body = standin.post(self.path)
                text = body if isinstance(body, str) else json.dumps(body)
                self.send_response(code)
                self.send_header("Content-Type", "text/plain" if isinstance(body, str)
                                 else "application/json")
                self.send_header("Content-Length", str(len(text.encode())))
                self.end_headers()
                self.wfile.write(text.encode())

            def do_GET(self):
                self._reply("GET")

            def do_PUT(self):
                self._reply("PUT")

            def do_POST(self):
                self._reply("POST")

        return Handler


if __name__ == "__main__":
    print(__doc__)
