#!/usr/bin/env python3
"""The script engine's ECU flash lock on the device -> FLASH LOCK PASS.

A script that flashes an ECU calls flash_commit() at its point of no return
(meatpi-components pull request 18, bachajon, 2026-11-27). From there until
the run ends well the device is locked: only the script runner transmits,
the OBD chip sends nothing, and changes over HTTP are refused. A run that
fails, or a restart in the middle, keeps the bus locked (`failed`,
`recovery`) until a recovery run ends well or somebody releases it.

The legs are that contract, and the four points our review of the pull
request found on the unit and fixed on top (2026-11-30):

  P  the unit answers, the script engine on with Allow reflash, the lock idle
  A  a committed run (it asks the simulator `01 00` in a loop): the status
     says `committed`; a settings PUT, a restart and a synchronous run get
     423 with a sentence that says what to do; reads pass; a frame from the
     console is refused by the transmit gate (`tx_gated`); an app's bytes on
     /ws/obd are refused by the chip's bus lock (`bus_lock.refused`); the
     chip's own words still pass (`GET /api/obd_chip/report` reads the chip:
     POINT 1). Then Stop: an abort request, the script ends itself, `failed`
  B  `failed`: the bus stays locked (the console's frame is still refused, a
     synchronous run does not start), and the device stays manageable (a
     settings PUT is taken: POINT 3; until 2026-11-30 every change got 423
     there). The console's `script status` names the lock. Then a test sleep
     with the lock held: the chip is put to sleep by its word (`chip asleep
     by command`, not `did not take STSLEEP0`: POINT 1 on the sleep path)
  C  the wake is a restart in the middle: `recovery`, the label read back
     from NVS; still manageable; a release wants {"ack": true} (400 without),
     opens the lock, and a second one finds nothing (409)
  D  Stop inside a long wait before any commit: a `flash_can_recv` of 20 s,
     Stop 2 s in: the run ends within 1.5 s of the Stop and is not reported
     ok (POINT 4; in one piece the wait ended at 20.2 s and reported ok)
  E  a recovery run: a run that fails behind its commit, then an async run
     that commits and ends well opens the lock by itself
  F  a sleep entry while a flash is being written (the third gate, the sleep
     manager's busy check): a test sleep asked for under a committed run
     waits and says so (`ECU flash in progress: sleep waits for it`), the
     unit stays awake with the run going; with the run stopped the sleep goes
     on, and the wake is in `recovery`
  R  settings as found, planned restarts only, no new E line

  python flash_lock_bench.py --dut localhost:18081 [--skip-sleep]
The tunnel to the unit's port 80 is the caller's. Needs the unit's own CAN
node on (can_manager) and the simulator answering `7E0 01 00` on that bus.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from dp_bench import Checks, Dut, Staged  # noqa: E402
from wsmin import WS, OP_TEXT  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")
ck = Checks("FLASH LOCK")
LABEL = "bench lock"

HOLD = """
var h = flash_isotp(0x7E0, 0x7E8)
flash_commit('%s')
flash_state('loader')
var i = 0
var okc = 0
while i < 80 && !flash_abort_requested()
  flash_send(h, bytes('0100'), 500)
  if flash_recv(h, 500) != nil okc += 1 end
  i += 1
  flash_progress(i, 80)
  sleep_ms(300)
end
print('loops', i, 'answered', okc)
if flash_abort_requested() raise 'flash_error', 'aborted by the bench' end
flash_state('untouched')
""" % LABEL

FAIL = """
flash_commit('%s')
raise 'flash_error', 'the bench asked for a failure'
""" % LABEL

RECOVER = """
var h = flash_isotp(0x7E0, 0x7E8)
flash_commit('recovery')
flash_send(h, bytes('0100'), 500)
print('0100 ->', flash_recv(h, 500))
flash_state('untouched')
"""

WAIT = """
print('waiting 20 s for a frame that never comes')
var f = flash_can_recv(20000, [0x555])
print('back', f)
"""


class Api:
    """the unit's web API with the status code kept (a 423 is an answer)"""

    def __init__(self, base):
        self.base = "http://" + base

    def call(self, method, path, body=None, timeout=10):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")
        except Exception as e:  # noqa: BLE001
            return 0, str(e)

    def js(self, path):
        st, txt = self.call("GET", path)
        try:
            return json.loads(txt) if st == 200 else {}
        except ValueError:
            return {}

    def status(self):
        return self.js("/api/scripts/status")

    def run_async(self, src):
        return self.call("POST", "/api/scripts/run", {"src": src, "async": True})

    def wait(self, pred, secs):
        """the status once pred(status) holds, None after secs"""
        end = time.time() + secs
        while time.time() < end:
            s = self.status()
            if s and pred(s):
                return s
            time.sleep(0.25)
        return None


def can_counters(api):
    c = api.js("/api/can")
    return {k: c.get(k) for k in ("tx", "tx_gated")}


def chip_lock(api):
    return (api.js("/api/obd_chip").get("bus_lock") or {})


def app_bytes(dut, text):
    """an app's bytes on the chip's WebSocket bridge (the chip's raw-send path)"""
    try:
        ws = WS(dut.host, dut.port, "/ws/obd", timeout=6)
        ws.send(text.encode(), opcode=OP_TEXT)
        time.sleep(0.8)
        ws.close()
        return True
    except Exception:  # noqa: BLE001
        return False


def chip_report(api):
    st, txt = api.call("GET", "/api/obd_chip/report", timeout=30)
    try:
        items = json.loads(txt).get("items", []) if st == 200 else []
    except ValueError:
        items = []
    return {i.get("cmd"): (i.get("resp") or "", i.get("err") or "") for i in items}


def ring(dut):
    try:
        return [ANSI.sub("", ln) for ln in dut.api("/api/logs/ring", raw=True).splitlines()]
    except Exception:  # noqa: BLE001
        return []


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--skip-sleep", action="store_true", help="leave the test sleep out (leg B's last check)")
    a = ap.parse_args()
    dut, api = Dut(a.dut), Api(a.dut)

    # ---- P ----
    h = dut.health(wait_s=40)
    if not ck.check("P1 the unit answers", h["boot_count"] is not None, h.get("version") or "no answer at " + a.dut):
        return ck.finish()
    st = Staged(dut, ["script_engine"], ck.verdict)
    se = st.copy("script_engine")
    if not (se.get("enabled") and se.get("allow_reflash")):
        se.update({"enabled": True, "allow_reflash": True})
        st.submit({"script_engine": se}, "the script engine on, Allow reflash")
    s = api.status()
    if not ck.check("P2 the script engine answers and the lock is idle", s.get("lock") == "idle",
                    {k: s.get(k) for k in ("lock", "commit", "running")}):
        return ck.finish()
    has_reader = "held" in chip_lock(api)
    try:
        # ---- A ----
        print("== A: a committed run", flush=True)
        c0, r0 = can_counters(api), chip_lock(api).get("refused")
        code, txt = api.run_async(HOLD)
        ck.check("A0 the async run started", code == 202, "%s %s" % (code, txt[:120]))
        s = api.wait(lambda x: x.get("lock") == "committed", 15)
        if ck.check("A1 the status says committed, with the label", bool(s) and s.get("commit") == LABEL,
                    {k: (s or {}).get(k) for k in ("lock", "commit", "running", "ecu_state")}):
            code, txt = api.call("PUT", "/api/settings/script_engine", st.found["script_engine"])
            ck.check("A2 a settings PUT is refused with 423", code == 423, "%s %s" % (code, txt[:140]))
            ck.check("A3 the 423 says what to do (a script is writing an ECU, stop it)",
                     "writing an ECU" in txt and "/api/scripts/stop" in txt, txt[:160])
            code, txt = api.call("POST", "/api/restart", {})
            ck.check("A4 a restart is refused with 423", code == 423, code)
            code, txt = api.call("POST", "/api/scripts/run", {"src": "print(1)"})
            ck.check("A5 a synchronous run is refused with 423", code == 423, code)
            code, _ = api.call("GET", "/api/status")
            ck.check("A6 reads pass", code == 200, code)
            dut.cli("can send 7DF 0201050000000000")
            c1 = can_counters(api)
            ck.check("A7 a frame from the console is refused by the transmit gate (tx_gated)",
                     (c1["tx_gated"] or 0) > (c0["tx_gated"] or 0), {"before": c0, "after": c1})
            if has_reader:
                app_bytes(dut, "0100\r")
                r1 = chip_lock(api)
                ck.check("A8 an app's bytes are refused by the chip's bus lock", r1.get("held") is True
                         and (r1.get("refused") or 0) > (r0 or 0), {"before": r0, "after": r1})
            else:
                ck.skip("A8 an app's bytes are refused by the chip's bus lock", "this firmware has no bus_lock reader")
            rep = chip_report(api)
            own = {k: rep.get(k) for k in ("ATI", "VTVERS", "ATRV")}
            ck.check("A9 the chip's own words pass under the lock (the report reads the chip)",
                     all(v and v[0] and not v[1] for v in own.values()), own)
            code, txt = api.call("POST", "/api/scripts/stop")
            ck.check("A10 Stop is an abort request, not a kill", code == 200 and "abort_requested" in txt, txt[:80])
        s = api.wait(lambda x: not x.get("running") and "result" in x, 25)
        ck.check("A11 the run ended failed and the lock is kept", bool(s) and s.get("lock") == "failed"
                 and (s.get("result") or {}).get("ok") is False,
                 {k: (s or {}).get(k) for k in ("lock", "result")})

        # ---- B ----
        print("== B: a flash that failed", flush=True)
        c0 = can_counters(api)
        dut.cli("can send 7DF 0201050000000000")
        c1 = can_counters(api)
        ck.check("B1 the bus stays locked: the console's frame is refused", (c1["tx_gated"] or 0) > (c0["tx_gated"] or 0),
                 {"before": c0, "after": c1})
        code, txt = api.call("POST", "/api/scripts/run", {"src": "print(1)"})
        ck.check("B2 a synchronous run does not start", code == 423, "%s %s" % (code, txt[:100]))
        code, txt = api.call("PUT", "/api/settings/script_engine", dut.settings("script_engine"))
        ck.check("B3 the device stays manageable: a settings PUT is taken", code == 200, "%s %s" % (code, txt[:140]))
        out = dut.cli("script status")
        ck.check("B4 the console's `script status` names the lock", "failed" in out and LABEL in out,
                 " ".join(out.split())[:160])
        rep = chip_report(api)
        ck.check("B5 the chip still reads under the kept lock", bool(rep.get("ATI", ("", ""))[0]), rep.get("ATI"))
        e_last = dut.health()["log_errors"]
        if a.skip_sleep:
            ck.skip("B6 the chip is put to sleep by its word under the lock", "--skip-sleep")
            code, _ = api.call("POST", "/api/restart", {})
            ck.check("B7 a restart is taken", code == 200, code)
            time.sleep(6)
            dut.wait_up(120)
            st.woke("a restart with the lock kept", e_last)
        else:
            out = dut.cli("sleep test 8", marker="test sleep", quiet_s=3)
            ck.check("B6a the console took `sleep test 8`", "entering test sleep" in out, " ".join(out.split())[:120])
            time.sleep(14)
            back = dut.wait_up(150)
            st.woke("the wake from the test sleep", e_last)
            ck.check("B6b the unit is back", back)
            lines = ring(dut)
            at = max((i for i, ln in enumerate(lines) if "sleep_manager: entering sleep" in ln
                      or "TEST sleep" in ln), default=-1)
            entry = [ln for ln in lines[max(0, at):] if "obd_chip" in ln or "sleep_manager" in ln][:14]
            ok = any("chip asleep by command" in ln for ln in entry)
            no = [ln for ln in entry if "did not take STSLEEP0" in ln]
            ck.check("B6 the chip is put to sleep by its word under the lock", at >= 0 and ok and not no,
                     (no or [ln.strip()[:110] for ln in entry if "chip" in ln] or "no entry in the ring")[:3])
        time.sleep(3)

        # ---- C ----
        print("== C: a restart in the middle", flush=True)
        s = api.wait(lambda x: "lock" in x, 30) or {}
        ck.check("C1 the unit is back in recovery, the label read from NVS", s.get("lock") == "recovery"
                 and s.get("commit") == LABEL, {k: s.get(k) for k in ("lock", "commit", "ecu_state")})
        code, txt = api.call("PUT", "/api/settings/script_engine", dut.settings("script_engine"))
        ck.check("C2 still manageable: a settings PUT is taken", code == 200, "%s %s" % (code, txt[:120]))
        c0 = can_counters(api)
        dut.cli("can send 7DF 0201050000000000")
        c1 = can_counters(api)
        ck.check("C3 and the bus is still locked", (c1["tx_gated"] or 0) > (c0["tx_gated"] or 0),
                 {"before": c0, "after": c1})
        code, txt = api.call("POST", "/api/scripts/release", {})
        ck.check("C4 a release without the acknowledgement is refused (400)", code == 400, "%s %s" % (code, txt[:90]))
        code, txt = api.call("POST", "/api/scripts/release", {"ack": True})
        ck.check("C5 the release opens the lock", code == 200 and api.status().get("lock") == "idle",
                 "%s %s -> %s" % (code, txt[:90], api.status().get("lock")))
        code, txt = api.call("POST", "/api/scripts/release", {"ack": True})
        ck.check("C6 a second release finds nothing (409)", code == 409, code)
        c0 = can_counters(api)
        dut.cli("can send 7DF 0201050000000000")
        c1 = can_counters(api)
        ck.check("C7 the bus is open again: the console's frame goes out", (c1["tx"] or 0) > (c0["tx"] or 0)
                 and c1["tx_gated"] == c0["tx_gated"], {"before": c0, "after": c1})

        # ---- D ----
        print("== D: Stop inside a long wait, before any commit", flush=True)
        code, txt = api.run_async(WAIT)
        t0 = time.time()
        time.sleep(2.0)
        t_stop = time.time()
        api.call("POST", "/api/scripts/stop")
        s = api.wait(lambda x: not x.get("running") and "result" in x, 30)
        took = time.time() - t_stop
        res = (s or {}).get("result") or {}
        ck.check("D1 the run ends within 1.5 s of the Stop", bool(s) and took <= 1.5,
                 "Stop %.1f s into the run, the run ended %.1f s behind it" % (t_stop - t0, took))
        ck.check("D2 and is not reported ok", res.get("ok") is False, res)
        ck.check("D3 the lock is untouched", api.status().get("lock") == "idle", api.status().get("lock"))

        # ---- E ----
        print("== E: a recovery run", flush=True)
        api.run_async(FAIL)
        s = api.wait(lambda x: not x.get("running") and "result" in x and x.get("lock") != "idle", 15)
        ck.check("E1 a run that fails behind its commit leaves `failed`", bool(s) and s.get("lock") == "failed",
                 (s or {}).get("lock"))
        code, txt = api.run_async(RECOVER)
        s = api.wait(lambda x: not x.get("running") and (x.get("result") or {}).get("ok") is not None
                     and x.get("lock") == "idle", 20)
        ck.check("E2 an async run that commits and ends well opens the lock", bool(s),
                 {k: (api.status() or {}).get(k) for k in ("lock", "result")})

        # ---- F ----
        if a.skip_sleep:
            ck.skip("F a sleep entry waits for a flash that is being written", "--skip-sleep")
        else:
            print("== F: a sleep entry while a flash is being written", flush=True)
            api.run_async(HOLD)
            s = api.wait(lambda x: x.get("lock") == "committed", 15)
            ck.check("F0 a second flash is committed", bool(s), (s or {}).get("lock"))
            e_last = dut.health()["log_errors"]
            out = dut.cli("sleep test 8", marker="test sleep", quiet_s=3)
            ck.check("F1 the console took `sleep test 8`", "entering test sleep" in out, " ".join(out.split())[:120])
            time.sleep(6)
            s = api.status()
            waits = [ln.strip()[:120] for ln in ring(dut) if "ECU flash in progress: sleep waits" in ln]
            ck.check("F2 the sleep entry waits for the flash, and says so", bool(waits), waits[-1:] or "no such line in the ring")
            ck.check("F3 6 s on the unit is awake and the flash still runs", s.get("lock") == "committed"
                     and s.get("running") is True, {k: s.get(k) for k in ("lock", "running")})
            t_stop = time.time()
            api.call("POST", "/api/scripts/stop")
            gone = False
            while time.time() - t_stop < 20 and not gone:
                gone = api.call("GET", "/api/status", timeout=2)[0] != 200
                time.sleep(0.5)
            ck.check("F4 with the run over the sleep goes on: the unit is away", gone,
                     "%.1f s behind the Stop" % (time.time() - t_stop))
            time.sleep(8)
            back = dut.wait_up(150)
            st.woke("the wake from the sleep that waited", e_last)
            s = api.wait(lambda x: "lock" in x, 30) or {}
            ck.check("F5 back from it in recovery", back and s.get("lock") == "recovery", s.get("lock"))
            code, txt = api.call("POST", "/api/scripts/release", {"ack": True})
            ck.check("F6 released", code == 200 and api.status().get("lock") == "idle", "%s %s" % (code, txt[:60]))
    finally:
        s = api.status()
        if s.get("lock") in ("failed", "recovery"):
            print("   the lock was left %s: releasing it" % s.get("lock"), flush=True)
            api.call("POST", "/api/scripts/release", {"ack": True})
        elif s.get("lock") == "committed":
            api.call("POST", "/api/scripts/stop")
            time.sleep(3)
            api.call("POST", "/api/scripts/release", {"ack": True})

    # ---- R ----
    print("== R: the settings as found", flush=True)
    st.restore(ck)
    ck.check("R4 the lock is idle at the end", api.status().get("lock") == "idle", api.status().get("lock"))
    return ck.finish()


if __name__ == "__main__":
    sys.exit(main())
