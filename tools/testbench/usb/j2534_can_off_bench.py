#!/usr/bin/env python3
"""A J2534 tool with the CAN interface switched off -> J2534 CAN OFF PASS.

A Discord report (2026-12-15): with the CAN interface off in the settings
(the factory default) PassThruConnect answered 0x07 (ERR_FAILED), nothing
told the user why, and Toyota's GTS+ crashed on it. The PassThru server now
brings the CAN node up for the tool and takes it down when the tool's last
CAN channel closes; for everything else on the unit the interface stays off.

Legs (each check prints PASS/FAIL; the verdict is the last line):
  C  configure (one restart): j2534_server on with allow_lan, can_manager off,
     autopid's group paused so the bus stays quiet.
  Q  a quiet bus: CONNECT(CAN, 500000) is taken (before the fix: 0x07, the
     reproduction), the node is up for the tool only (/api/can enabled false,
     running, tester_only), the WRITE goes out and the simulator answers; a
     second channel (ISO15765) works beside it and its DISCONNECT leaves the
     node up; the last DISCONNECT takes it down.
  P  TP2_0_PS and ISO15765 as the only channel: up and down the same way; a
     protocol that is not served brings nothing up.
  W  the last words: 40 frames and the DISCONNECT in one go, all 40 reach the
     bus before the node goes.
  L  a live bus (PCAN sends at 500 kbit/s): CONNECT at 250000 is
     ERR_INVALID_BAUDRATE and the node is down again, the CONNECT at 500000
     behind it is taken and the frames arrive (a tool that tries the rates).
  O  everything else still finds the interface off: the subscribers of the
     node are the tool's, UDS stays on the OBD chip, can.send to `can` is
     refused as "off".
  G  the tool goes: CLOSE without DISCONNECT, and a connection that just
     ends, both take the node down.
  A  Automate in between (two rows of the bench's own): its polls stop while
     the tool is connected and go on after it, the node down.
  D  the report's own path: PassThruConnect of the installed Windows driver,
     by udsoncan under the 32-bit Python (SKIP without one).
  R  40 CONNECT / DISCONNECT in a row with files being written to flash:
     internal RAM as before, no restart. On 2026-12-15 the unit crashed at the
     second one: the CAN node's receive task was started again on the memory of
     the last one while the kernel still had that on a list (can_core.c).
  S  `silent` (listen only) set: the channel opens, the WRITE is refused,
     nothing reaches the bus (one restart).
  X  settings back as found (one restart), planned restarts only, E lines,
     faults and unexpected resets unchanged.

  python j2534_can_off_bench.py --dut localhost:18081 --j2534 localhost:18534
         [--pcan PCAN_USBBUS1] [--only-repro]
--only-repro: legs C, the first checks of Q, and X: what a firmware without
the fix answers. test.ps1 j2534canoff holds the tunnel (ports 80 and 6809 of
the DUT) and the console. Needs python-can on the PC (the IDF venv) and the
simulator answering 7DF and 7E0 on the bench bus at 500 kbit/s.
"""
import argparse
import json
import os
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import j2534_auto_baud_bench as ab  # noqa: E402  (Dut, Pcan, the write helpers)

b = ab.b
check = ab.check

PROT_TP2_0 = 0x800E
LAST_ID = 0x321
STRESS_FILE = "/data/bench_can_off.bin"
NOERROR = 0
ERR_FAILED = 0x07
GEN_FPS = 100.0
TESTER_NAMES = ("j2534", "j2534_iso", "j2534_tp20", "isotp")
RING_UP = "up for a tester"
RING_DOWN = "the tester is gone"
CAN_KEYS = ("enabled", "running", "tester_only", "state", "baud_kbps", "verified", "adopted", "listen_only")


def hx(v):
    return hex(v) if isinstance(v, int) else v


def open_tool(host, port):
    cl = b.Client(host, port)
    cl.call(b.HELLO)
    cl.call(b.OPEN)
    return cl


def connect_timed(cl, proto, baud):
    t = time.time()
    st, ch = ab.connect(cl, proto, baud)
    return st, ch, int((time.time() - t) * 1000)


def wait_can(dut, want, within=3.0):
    """/api/can until every key of @p want has its value; the last look"""
    end = time.time() + within
    while True:
        c = dut.can(*CAN_KEYS)
        if all(c.get(k) == v for k, v in want.items()) or time.time() > end:
            return c
        time.sleep(0.1)


def is_(c, want):
    return all(c.get(k) == v for k, v in want.items())


DOWN = {"enabled": False, "running": False, "tester_only": False}
UP = {"enabled": False, "running": True, "tester_only": True}


def post_expect(dut, path, body):
    """(HTTP status, text) of a POST that may be refused"""
    req = urllib.request.Request(dut.base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")


class Traffic:
    """frames at 500 kbit/s from the PCAN for as long as it is held"""

    def __init__(self, pcan):
        self.pcan = pcan
        self._halt = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        i = 0
        while not self._halt.is_set():
            try:
                self.pcan.bus.send(self.pcan.can.Message(arbitration_id=ab.GEN_ID, is_extended_id=False,
                                                         data=[i & 0xFF, (i >> 8) & 0xFF, 0xAA, 0x55, 0, 0, 0, 0]),
                                   timeout=0.5)
            except Exception:
                time.sleep(0.05)
            i += 1
            time.sleep(1.0 / GEN_FPS)

    def __enter__(self):
        self._t.start()
        time.sleep(0.3)
        return self

    def __exit__(self, *_):
        self._halt.set()
        self._t.join(2)


def flow_filter(cl, ch, tx=0x7E0, rx=0x7E8):
    mask = b.MSG.pack(b.PROT_ISO15765, 0, 0, 0, 0, 4) + struct.pack(">I", 0xFFFFFFFF)
    patt = b.MSG.pack(b.PROT_ISO15765, 0, 0, 0, 0, 4) + struct.pack(">I", rx)
    flow = b.MSG.pack(b.PROT_ISO15765, 0, b.TX_PAD, 0, 0, 4) + struct.pack(">I", tx)
    st, fid, _ = cl.call(ab.START_FILTER, ch, struct.pack("<I", 3) + mask + patt + flow)
    return st


def collect(cl, secs, can_id):
    """raw CAN frames with @p can_id that arrive within @p secs"""
    n = 0
    end = time.time() + secs
    cl.s.settimeout(0.5)
    try:
        while time.time() < end:
            try:
                rt, _, _, body = cl._read_frame()
            except Exception:
                break
            if rt == b.RX_MSG:
                size = b.MSG.unpack_from(body, 0)[5]
                d = body[b.MSG.size:b.MSG.size + size]
                if struct.unpack(">I", d[:4])[0] == can_id:
                    n += 1
    finally:
        cl.s.settimeout(5)
    return n


def leg_q(dut, pcan, jh, jp, only_repro):
    print("== Q: the interface off, a quiet bus", flush=True)
    c0 = dut.can(*CAN_KEYS)
    check("Q1 the CAN interface is off before the tool comes", c0.get("enabled") is False and c0.get("running") is False, c0)
    up0, down0 = dut.ring_count(RING_UP), dut.ring_count(RING_DOWN)
    cl = open_tool(jh, jp)
    c1 = dut.can(*CAN_KEYS)
    check("Q2 HELLO and OPEN alone leave it off", c1.get("running") is False, c1)
    st, ch, ms = connect_timed(cl, b.PROT_CAN, 500000)
    check("Q3 CONNECT(CAN, 500000) is taken", st == NOERROR, "%s after %d ms" % (hx(st), ms))
    if st != NOERROR:
        st2, _, ms2 = connect_timed(cl, b.PROT_ISO15765, 500000)
        st3, _, ms3 = connect_timed(cl, PROT_TP2_0, 500000)
        print("the report reproduced: CONNECT(CAN) %s, CONNECT(ISO15765) %s after %d ms, CONNECT(TP2_0_PS) %s after %d ms"
              % (hx(st), hx(st2), ms2, hx(st3), ms3), flush=True)
        for ln in dut.api("/api/logs/ring", raw=True).splitlines()[-40:]:
            if "j2534" in ln or "can_" in ln:
                print("  ring:", ln.strip()[:200], flush=True)
        cl.call(b.CLOSE)
        cl.s.close()
        return False
    c2 = wait_can(dut, dict(UP, state="running"))
    check("Q4 /api/can: up for the tool only, 500 kbit/s, may talk",
          is_(c2, UP) and c2.get("state") == "running" and c2.get("baud_kbps") == 500 and c2.get("listen_only") is False, c2)
    check("Q5 the ring says so", dut.ring_count(RING_UP) > up0, (up0, dut.ring_count(RING_UP)))
    pcan.clear()
    ack, got = ab.can_write(cl, ch, 0x7DF, [2, 1, 0, 0, 0, 0, 0, 0])
    on_7e8 = [d for cid, d in got if cid == 0x7E8]
    check("Q6 the WRITE goes out and the simulator answers",
          ack == NOERROR and pcan.saw(0x7DF, "0201") and any(d.startswith("064100") for d in on_7e8),
          {"ack": hx(ack), "7E8": on_7e8[:2], "bus": {hex(k): v[:1] for k, v in pcan.seen.items()}})
    if only_repro:
        cl.call(b.CLOSE)
        cl.s.close()
        return True
    st, ch2, _ = connect_timed(cl, b.PROT_ISO15765, 500000)
    fst = flow_filter(cl, ch2) if st == NOERROR else None
    check("Q7 a second channel (ISO15765) with its FLOW_CONTROL filter", st == NOERROR and fst == NOERROR, (hx(st), hx(fst)))
    st, rx = cl.write_uds(ch2, bytes([0x10, 0x02]))
    check("Q8 ISO15765 10 02 answered 50 02", st == NOERROR and any(m[:2] == b"\x50\x02" for m in rx), (hx(st), [m.hex() for m in rx][:2]))
    cl.call(b.DISCONNECT, channel=ch2)
    c3 = dut.can(*CAN_KEYS)
    check("Q9 one channel closed, the other open: the node stays", is_(c3, UP), c3)
    ack, got = ab.can_write(cl, ch, 0x7DF, [2, 1, 0, 0, 0, 0, 0, 0])
    check("Q10 and still serves it", ack == NOERROR and any(cid == 0x7E8 for cid, _ in got), hx(ack))
    cl.call(b.DISCONNECT, channel=ch)
    c4 = wait_can(dut, DOWN)
    check("Q11 the last DISCONNECT takes it down", is_(c4, DOWN), c4)
    check("Q12 the ring says so", dut.ring_count(RING_DOWN) > down0, (down0, dut.ring_count(RING_DOWN)))
    cl.call(b.CLOSE)
    cl.s.close()
    return True


def leg_p(dut, jh, jp):
    print("== P: ISO15765 and TP2_0_PS as the only channel", flush=True)
    cl = open_tool(jh, jp)
    st, ch, ms = connect_timed(cl, b.PROT_ISO15765, 500000)
    up = dut.can(*CAN_KEYS)
    check("P1 ISO15765 alone: taken, the node up", st == NOERROR and is_(up, UP), (hx(st), ms, up))
    fst = flow_filter(cl, ch)
    st, rx = cl.write_uds(ch, bytes([0x10, 0x02]))
    check("P2 10 02 answered 50 02", fst == NOERROR and st == NOERROR and any(m[:2] == b"\x50\x02" for m in rx), [m.hex() for m in rx][:2])
    cl.call(b.DISCONNECT, channel=ch)
    down = wait_can(dut, DOWN)
    check("P3 down again", is_(down, DOWN), down)
    st, ch, ms = connect_timed(cl, PROT_TP2_0, 500000)
    up = dut.can(*CAN_KEYS)
    check("P4 TP2_0_PS alone: taken, the node up", st == NOERROR and is_(up, UP), (hx(st), ms, up))
    cl.call(b.DISCONNECT, channel=ch)
    down = wait_can(dut, DOWN)
    check("P5 down again", is_(down, DOWN), down)
    st, ch, _ = connect_timed(cl, 2, 41600)   # J1850 PWM: not built
    down = dut.can(*CAN_KEYS)
    check("P6 a protocol that is not served leaves it off", st == b.ERR_NOT_SUPPORTED and is_(down, DOWN), (hx(st), down))
    cl.call(b.CLOSE)
    cl.s.close()


def leg_w(dut, pcan, jh, jp):
    print("== W: the last words before a DISCONNECT", flush=True)
    cl = open_tool(jh, jp)
    st, ch, _ = connect_timed(cl, b.PROT_CAN, 500000)
    pcan.clear()
    n = 40
    msgs = b""
    for i in range(n):
        d = struct.pack(">I", LAST_ID) + bytes([i, 0x55, 0xAA, 0, 0, 0, 0, 0])
        msgs += b.MSG.pack(b.PROT_CAN, 0, 0, 0, 0, len(d)) + d
    body = struct.pack("<I", n) + msgs
    # one segment, no waiting for the WRITE's answer: the node would go with
    # the frames still in the controller's queue
    cl.s.sendall(b.HDR.pack(b.MAGIC, 1, b.WRITE_MSGS, 901, ch, len(body)) + body
                 + b.HDR.pack(b.MAGIC, 1, b.DISCONNECT, 902, ch, 0))
    acks = []
    while len(acks) < 2:
        rt, rseq, _, pl = cl._read_frame()
        if rt == b.ACK:
            acks.append((rseq, struct.unpack_from("<I", pl, 0)[0]))
    time.sleep(0.5)
    got = [int(x[:2], 16) for x in pcan.seen.get(LAST_ID, [])]
    check("W1 all %d frames reached the bus, in order" % n, st == NOERROR and acks == [(901, 0), (902, 0)] and got == list(range(n)),
          {"acks": acks, "on the bus": len(got), "missing": sorted(set(range(n)) - set(got))[:8]})
    down = wait_can(dut, DOWN)
    check("W2 down again", is_(down, DOWN), down)
    cl.call(b.CLOSE)
    cl.s.close()


def leg_l(dut, pcan, jh, jp):
    print("== L: a live bus at 500 kbit/s, the tool tries the rates", flush=True)
    with Traffic(pcan):
        cl = open_tool(jh, jp)
        st, _, ms = connect_timed(cl, b.PROT_CAN, 250000)
        check("L1 CONNECT at 250000 is ERR_INVALID_BAUDRATE", st == b.ERR_INVALID_BAUDRATE, (hx(st), ms))
        down = wait_can(dut, DOWN)
        check("L2 the refused CONNECT left no node behind", is_(down, DOWN), down)
        st, ch, ms = connect_timed(cl, b.PROT_CAN, 500000)
        c = dut.can(*CAN_KEYS)
        check("L3 the CONNECT at 500000 behind it is taken, the rate verified", st == NOERROR and is_(c, UP) and c.get("verified") is True, (hx(st), ms, c))
        n = collect(cl, 2.0, ab.GEN_ID)
        check("L4 the frames of the bus arrive (about %d a second)" % GEN_FPS, n > GEN_FPS, n)
        bad = dut.can("rx_bad", "tx_errors", "bus_off")
        check("L5 nothing unreadable, no bus-off", bad.get("bus_off") == 0 and bad.get("tx_errors") == 0, bad)
        cl.call(b.DISCONNECT, channel=ch)
        cl.call(b.CLOSE)
        cl.s.close()
    down = wait_can(dut, DOWN)
    check("L6 down again", is_(down, DOWN), down)


def leg_o(dut, jh, jp):
    print("== O: for everything else the interface stays off", flush=True)
    uds0 = dut.get("/api/uds") or {}
    cl = open_tool(jh, jp)
    st, ch, _ = connect_timed(cl, b.PROT_ISO15765, 500000)
    fst = flow_filter(cl, ch)
    time.sleep(3.0)   # whoever tries again every few seconds has had its try
    names = [s.get("name") for s in (dut.get("/api/can") or {}).get("subscribers", [])]
    check("O1 the node's subscribers are the tool's", st == NOERROR and fst == NOERROR and names and all(n in TESTER_NAMES for n in names), names)
    uds1 = dut.get("/api/uds") or {}
    check("O2 UDS stays on the OBD chip", uds1.get("backend_active", uds1.get("active")) == uds0.get("backend_active", uds0.get("active")),
          {k: (uds0.get(k), uds1.get(k)) for k in uds1 if "back" in k or "active" in k or "can" in k})
    code, text = post_expect(dut, "/api/can/send", {"bus": "can", "id": "123", "data": "0102"})
    check("O3 can.send to the CAN interface is refused as off", code >= 400 and "off" in text, (code, text[:160]))
    cl.call(b.CLOSE)
    cl.s.close()
    down = wait_can(dut, DOWN)
    check("O4 down again", is_(down, DOWN), down)


def leg_g(dut, jh, jp):
    print("== G: the tool goes without a DISCONNECT", flush=True)
    cl = open_tool(jh, jp)
    st, ch, _ = connect_timed(cl, b.PROT_CAN, 500000)
    cl.call(b.CLOSE)
    down = wait_can(dut, DOWN)
    check("G1 CLOSE takes the node down", st == NOERROR and is_(down, DOWN), down)
    cl.s.close()
    time.sleep(0.5)
    cl = open_tool(jh, jp)
    st, ch, _ = connect_timed(cl, b.PROT_CAN, 500000)
    up = dut.can(*CAN_KEYS)
    cl.s.close()
    down = wait_can(dut, DOWN, within=5.0)
    check("G2 a connection that ends takes it down", st == NOERROR and is_(up, UP) and is_(down, DOWN), (up, down))


def polls(dut):
    s = (dut.get("/api/autopid") or {}).get("stats") or {}
    return s.get("polls_ok")


def leg_a(dut, jh, jp, pause_autopid):
    print("== A: Automate before, during and after", flush=True)
    table = dut.get("/api/autopid/config")
    own = {"groups": [], "pids": [
        {"name": "BenchRPM", "type": "std", "cmd": "010C", "group": "default", "enabled": True,
         "parameters": [{"name": "BenchRPM", "expression": "[B3:B4]*0.25", "unit": "rpm", "class": "speed", "min": 0, "max": 16384}]},
        {"name": "BenchSpeed", "type": "std", "cmd": "010D", "group": "default", "enabled": True,
         "parameters": [{"name": "BenchSpeed", "expression": "B3", "unit": "km/h", "class": "speed", "min": 0, "max": 255}]}]}
    try:
        dut.api("/api/autopid/config", "PUT", own)
        pause_autopid(True)
        time.sleep(8.0)
        p0 = polls(dut)
        time.sleep(6.0)
        p1 = polls(dut)
        check("A1 Automate polls with the interface off", p0 is not None and p1 > p0, (p0, p1))
        cl = open_tool(jh, jp)
        st, ch, ms = connect_timed(cl, b.PROT_CAN, 500000)
        c = dut.can(*CAN_KEYS)
        check("A2 a tool is served in the middle of it", st == NOERROR and is_(c, UP), (hx(st), ms, c))
        time.sleep(1.0)
        ack, got = ab.can_write(cl, ch, 0x7DF, [2, 1, 0, 0, 0, 0, 0, 0])
        check("A3 its WRITE is answered", ack == NOERROR and any(cid == 0x7E8 for cid, _ in got), (hx(ack), got[:2]))
        p2 = polls(dut)
        time.sleep(6.0)
        p3 = polls(dut)
        check("A4 Automate is off the bus meanwhile (Exclusive bus)", p3 == p2, (p2, p3))
        cl.call(b.DISCONNECT, channel=ch)
        cl.call(b.CLOSE)
        cl.s.close()
        down = wait_can(dut, DOWN)
        time.sleep(12.0)
        p4 = polls(dut)
        check("A5 the tool gone: Automate polls again, the node down", p4 > p3 and is_(down, DOWN), (p3, p4, down))
    finally:
        pause_autopid(False)
        time.sleep(1.0)
        dut.api("/api/autopid/config", "PUT", table)
        time.sleep(2.0)
        check("A6 the table back as found", dut.get("/api/autopid/config") == table)


def leg_d(dut, py32, jh, jp):
    print("== D: PassThruConnect of the installed Windows driver", flush=True)
    if not py32 or not os.path.exists(py32):
        print("SKIP: no 32-bit Python at %r (--py32)" % py32, flush=True)
        return
    env = dict(os.environ, WICAN_J2534_HOST="127.0.0.1" if jh == "localhost" else jh, WICAN_J2534_PORT=str(jp),
               WICAN_UDS_TXID="7E0", WICAN_UDS_RXID="7E8")
    p = subprocess.run([py32, "-I", os.path.join(HERE, "j2534_udsoncan_check.py")], env=env, capture_output=True, text=True, timeout=90)
    out = (p.stdout + p.stderr).rstrip()
    for ln in out.splitlines()[-6:]:
        print("   " + ln[:200], flush=True)
    check("D1 udsoncan over wican_j2534.dll: connected, 10 03, the VIN and TesterPresent answered", p.returncode == 0 and out.count("OK: ") == 3, p.returncode)
    down = wait_can(dut, DOWN)
    check("D2 the node is down behind it", is_(down, DOWN), down)


def internal_free(dut):
    return (((dut.get("/api/status") or {}).get("memory") or {}).get("internal") or {}).get("free")


class FlashWrites:
    """files to the unit's flash for as long as it is held"""

    def __init__(self, dut):
        self.dut = dut
        self.n = 0
        self._halt = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        blob = os.urandom(48 * 1024)
        while not self._halt.is_set():
            try:
                req = urllib.request.Request(self.dut.base + "/api/fs/upload?path=" + STRESS_FILE, data=blob, method="POST",
                                             headers={"Content-Type": "application/octet-stream"})
                urllib.request.urlopen(req, timeout=15).read()
                self.n += 1
            except Exception:
                time.sleep(0.3)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *_):
        self._halt.set()
        self._t.join(20)
        try:
            self.dut.api("/api/fs/file?path=" + STRESS_FILE, "DELETE")
        except Exception as e:
            print("the bench's file is still there:", STRESS_FILE, e, flush=True)


def leg_r(dut, jh, jp):
    print("== R: 40 times in a row, files being written to flash", flush=True)
    cl = open_tool(jh, jp)
    st, ch, _ = connect_timed(cl, b.PROT_CAN, 500000)   # what the first one leaves allocated for good
    cl.call(b.DISCONNECT, channel=ch)
    time.sleep(1.0)
    f0 = internal_free(dut)
    bad, slow = [], 0
    with FlashWrites(dut) as fw:
        for i in range(40):
            proto = (b.PROT_CAN, b.PROT_ISO15765, PROT_TP2_0)[i % 3]
            st, ch, ms = connect_timed(cl, proto, 500000)
            slow = max(slow, ms)
            if st != NOERROR:
                bad.append((i, hx(st)))
                continue
            if proto == b.PROT_ISO15765 and flow_filter(cl, ch) != NOERROR:
                bad.append((i, "filter"))
            cl.call(b.DISCONNECT, channel=ch)
        wrote = fw.n
    check("R1 every one taken, files written meanwhile", not bad and wrote > 0, bad or "the slowest %d ms, %d files" % (slow, wrote))
    time.sleep(2.0)
    f1 = internal_free(dut)
    check("R2 internal RAM as before (within 4 KB)", f0 is not None and abs(f1 - f0) < 4096, (f0, f1))
    down = wait_can(dut, DOWN)
    check("R3 the node is down", is_(down, DOWN), down)
    tasks = (dut.get("/api/status/tasks") or {}).get("tasks", [])
    hw = {x["name"]: x.get("stack_hw") for x in tasks if x.get("name") in ("j2534", "j2534_rx", "can_core_rx")}
    check("R4 the session task has stack left (more than 800 bytes never used)", (hw.get("j2534") or 0) > 800, hw)
    cl.call(b.CLOSE)
    cl.s.close()


def leg_s(dut, pcan, jh, jp):
    print("== S: listen only set, the interface off", flush=True)
    cl = open_tool(jh, jp)
    st, ch, _ = connect_timed(cl, b.PROT_CAN, 500000)
    c = dut.can(*CAN_KEYS)
    check("S1 the channel opens, the node listens only", st == NOERROR and is_(c, UP) and c.get("listen_only") is True, (hx(st), c))
    pcan.clear()
    ack, _ = ab.can_write(cl, ch, 0x7DF, [2, 1, 0, 0, 0, 0, 0, 0])
    check("S2 the WRITE is refused, nothing on the bus", ack == ERR_FAILED and not pcan.saw(0x7DF, within=0.5), hx(ack))
    cl.call(b.CLOSE)
    cl.s.close()
    down = wait_can(dut, DOWN)
    check("S3 down again", is_(down, DOWN), down)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--j2534", default="localhost:18534")
    ap.add_argument("--pcan", default=os.environ.get("WICAN_PCAN_DUT", "PCAN_USBBUS1"))
    ap.add_argument("--py32", default=r"C:\Users\Ali\idf_tmp\py32\python.exe")
    ap.add_argument("--only-repro", action="store_true")
    a = ap.parse_args()

    dut = ab.Dut(a.dut)
    jh, jp = a.j2534.split(":")[0], int(a.j2534.split(":")[1])
    t0 = time.time()
    planned = 0
    st = dut.get("/api/status")
    if not st:
        print("J2534 CAN OFF FAIL: no DUT at", a.dut)
        sys.exit(1)
    boot0, unexp0 = st.get("boot_count"), st.get("unexpected_resets")
    err0 = (st.get("health") or {}).get("log_errors")
    faults0 = dut.get("/api/faults")
    info = dut.get("/api/info") or {}
    print("dut: %s (%s) boot_count=%s unexpected=%s log_errors=%s" % (st.get("version"), info.get("fw_build"), boot0, unexp0, err0), flush=True)
    found = {c: dut.settings(c) for c in ("j2534_server", "can_manager")}
    groups = (dut.get("/api/autopid") or {}).get("groups", [])
    group_on = [g["name"] for g in groups if g.get("enabled")]
    print("as found: j2534=%s can=%s groups on=%s" % (found["j2534_server"], found["can_manager"], group_on), flush=True)
    try:
        pcan = ab.Pcan(a.pcan)
    except Exception as e:
        print("J2534 CAN OFF FAIL: PCAN %s not usable: %s" % (a.pcan, e))
        sys.exit(1)

    def submit(objs, why):
        nonlocal planned
        for comp, obj in objs.items():
            dut.api("/api/settings/" + comp, "PUT", obj)
        r = dut.api("/api/settings/submit", "POST")
        if r.get("reboot"):
            planned += 1
            print("restart %d (%s)..." % (planned, why), flush=True)
            time.sleep(6)
            if not dut.wait_up():
                print("J2534 CAN OFF FAIL: the DUT did not come back (%s)" % why)
                sys.exit(1)
            time.sleep(3)

    def pause_autopid(on):
        for g in group_on:
            try:
                dut.api("/api/autopid/group", "POST", {"name": g, "enabled": on})
            except Exception:
                pass

    print("== C: configure", flush=True)
    j = dict(found["j2534_server"], enabled=True, allow_lan=True, exclusive=True)
    can = dict(found["can_manager"], enabled=False, silent=False)
    try:
        submit({"j2534_server": j, "can_manager": can}, "the CAN interface off, the J2534 server on")
        pause_autopid(False)
        time.sleep(2.0)
        fixed = leg_q(dut, pcan, jh, jp, a.only_repro)
        if fixed and not a.only_repro:
            leg_p(dut, jh, jp)
            leg_w(dut, pcan, jh, jp)
            leg_l(dut, pcan, jh, jp)
            leg_o(dut, jh, jp)
            leg_g(dut, jh, jp)
            leg_a(dut, jh, jp, pause_autopid)
            leg_d(dut, a.py32, jh, jp)
            leg_r(dut, jh, jp)
            submit({"can_manager": dict(can, silent=True)}, "listen only")
            pause_autopid(False)
            time.sleep(2.0)
            leg_s(dut, pcan, jh, jp)
    except Exception as e:
        check("the legs ran to the end", False, "%s: %s" % (type(e).__name__, e))

    print("== X: restore", flush=True)
    submit(found, "the settings as found")
    pause_autopid(True)
    back = {c: dut.settings(c) for c in found}
    check("X1 settings back as found", back == found, {c: "same" if back[c] == found[c] else "DIFFERS" for c in found})
    st = dut.get("/api/status") or {}
    check("X2 only the planned restarts (%d)" % planned,
          st.get("boot_count") == boot0 + planned and st.get("unexpected_resets") == unexp0,
          {"boot_count": (boot0, st.get("boot_count")), "unexpected": (unexp0, st.get("unexpected_resets"))})
    err1 = (st.get("health") or {}).get("log_errors")
    check("X3 no new E lines", err1 == err0, (err0, err1))
    check("X4 no new faults", dut.get("/api/faults") == faults0, dut.get("/api/faults"))
    pcan.close()

    print("%d checks, %d failed, %.0f s" % (len(ab.passes) + len(ab.fails), len(ab.fails), time.time() - t0), flush=True)
    if ab.fails:
        print("J2534 CAN OFF FAIL: " + ", ".join(ab.fails))
        sys.exit(1)
    print("J2534 CAN OFF PASS" if not a.only_repro else "J2534 CAN OFF REPRO PASS")


if __name__ == "__main__":
    main()
