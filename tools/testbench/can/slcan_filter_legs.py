"""Legs M and F of the slcan stage (2026-11-30): what one slcan connection is sent.

Born from a user's question: his client on TCP 3333 only listens, wants about
20 CAN IDs, and received all 1,130 frames a second of his car over WiFi. The
firmware absorbed the Lawicel filter commands, and a connection row had no
filter of its own.

Leg M, the client's own acceptance filter. `Mxxxxxxxx`, `mxxxxxxxx` and `W0` /
`W1` are the acceptance code, the acceptance mask and the filter mode of the
SJA1000 in the Lawicel adapters. The unit applies them in software to what
this connection is sent, and to nothing else. A filter ends with its client.

Leg F, a list of CAN IDs on the connection row (`can_ids` of a bridge row):
the CAN bus end hands that connection the frames of the list alone, counts
the rest as `held.a.not_listed` on /api/bridges, and every other consumer of
the bus keeps the whole of it. One planned restart (the row).

Both legs put a known mix on the bus with the PCAN: K frames of each of eight
IDs, 11-bit and 29-bit, a counter in the first two data bytes. A client must
receive every frame of the IDs that pass, in order, and no frame of any other
ID (the unit's own traffic on the bus included). The /ws/can monitor runs
beside the TCP client the whole time and must keep receiving 0x123, an ID that
neither filter lets through.

Called by slcan_bridge_test.py with the two connection rows of its leg B in
place (br_slcan = can <-slcan-> slcan0, br_can = can <-slcan-> ws_can). Run
alone with WICAN_SLCAN_LEGS=filter in the environment of `.\\test.ps1 slcan`
(the trap, these two legs, the restore).
"""
import json
import socket
import threading
import time
import urllib.error

K = 50                       # frames of each ID in one mix
MIX_FPS = 500.0
STD = [0x2FF, 0x300, 0x355, 0x3FF, 0x400, 0x123]
EXT = [0x18DAF110, 0x18DAF111]
MIX = [(False, i) for i in STD] + [(True, i) for i in EXT]
HELLO = b"C\rS6\r\rO\r"      # python-can's opening bytes: no filter command
LIST = "300, 355-3FF, 18DAF110"
IN_LIST = {(False, 0x300), (False, 0x355), (False, 0x3FF), (True, 0x18DAF110)}
SAID = "a client set its acceptance filter"


def parse_line(line):
    """one slcan frame line as (ext, id, data); None for anything else"""
    try:
        kind = line[:1]
        if kind in (b"t", b"r"):
            cid, at = int(line[1:4], 16), 4
        elif kind in (b"T", b"R"):
            cid, at = int(line[1:9], 16), 9
        else:
            return None
        dlc = int(line[at:at + 1], 16)
        data = bytes.fromhex(line[at + 1:at + 1 + 2 * dlc].decode()) if kind in (b"t", b"T") else b""
        return (kind in (b"T", b"R"), cid, data)
    except Exception:
        return None


class LineClient(threading.Thread):
    """a plain TCP slcan client: writes what it is told, keeps every frame line"""

    def __init__(self, host, port, hello=b""):
        super().__init__(daemon=True)
        self.s = socket.create_connection((host, port), timeout=5)
        self.s.settimeout(0.3)
        self.frames = []
        self.buf = b""
        self._lock = threading.Lock()
        self._halt = threading.Event()
        if hello:
            self.s.sendall(hello)
        self.start()

    def run(self):
        while not self._halt.is_set():
            try:
                d = self.s.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not d:
                break
            self.buf += d
            while b"\r" in self.buf:
                line, self.buf = self.buf.split(b"\r", 1)
                f = parse_line(line)
                if f is not None:
                    with self._lock:
                        self.frames.append(f)

    def say(self, data):
        self.s.sendall(data)

    def take(self):
        """the frames so far, and start again"""
        with self._lock:
            got, self.frames = self.frames, []
        return got

    def close(self):
        self._halt.set()
        self.join(timeout=2)
        try:
            self.s.close()
        except Exception:
            pass


def run_mix(pcan):
    """K frames of every ID of MIX, interleaved, a counter in bytes 0..1"""
    period = 1.0 / MIX_FPS
    for n in range(K):
        for ext, cid in MIX:
            pcan.bus.send(pcan.can.Message(arbitration_id=cid, is_extended_id=ext,
                                           data=[n & 0xFF, n >> 8, 0xAA, 0x55]), timeout=0.5)
            time.sleep(period)


def verdict(frames, passing, allowed=None):
    """(ok, detail): every ID of `passing` whole and in order, and no other ID.
    `allowed(ext, id)` names what else the filter in force lets through: frames
    of the unit's own traffic that happen to lie inside it are not the mix's."""
    by_id = {}
    for ext, cid, data in frames:
        by_id.setdefault((ext, cid), []).append(data[0] | (data[1] << 8) if len(data) >= 2 else -1)
    whole = all(by_id.get(i) == list(range(K)) for i in passing)
    others = sorted(("%08X" if e else "%03X") % c for e, c in by_id
                    if (e, c) not in passing and not (allowed and allowed(e, c)))
    detail = {("%08X" if e else "%03X") % c: len(v) for (e, c), v in sorted(by_id.items())}
    return whole and not others, {"frames_by_id": detail, "other_ids": others}


def bridge_row(dut, name):
    bl = dut.get("/api/bridges") or {}
    return next((b for b in bl.get("bridges", []) if b.get("name") == name), {})


def put_refused(dut, body):
    """PUT a bridge_manager object that must be refused: (http status, the answer's text)"""
    try:
        dut.api("/api/settings/bridge_manager", "PUT", body)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    return 200, ""


def legs_filter(a, dut, pcan, submit, sl_host, sl_port, ws_host, ws_port, check, WsClient, Stream):
    counters_ok = lambda lst, n: lst == list(range(n))  # noqa: E731

    # ---- leg M: the client's own acceptance filter ---------------------------------
    print("== M: an slcan client's own acceptance filter (M, m, W)", flush=True)
    row0 = bridge_row(dut, "br_slcan")
    said0 = dut.ring_count(SAID)
    wsc = WsClient(ws_host, ws_port)
    # the example of the Lawicel CAN232 / CANUSB manuals, in their order: closed,
    # speed, code, mask, open. Dual filter mode: the 11-bit IDs 300 to 3FF.
    c = LineClient(sl_host, sl_port, b"C\rS6\rM00006000\rm00001FF0\rO\r")
    time.sleep(1.0)
    run_mix(pcan)
    time.sleep(1.5)
    ok, det = verdict(c.take(), {(False, 0x300), (False, 0x355), (False, 0x3FF)},
                      allowed=lambda e, i: not e and 0x300 <= i <= 0x3FF)
    check("M1 the Lawicel manuals' example (M00006000 m00001FF0): the IDs 300 to 3FF whole and in order, no other ID",
          ok, det)
    check("M2 the monitor beside it received all %d frames of 0x123" % K, counters_ok(wsc.got, K), "%d frames" % len(wsc.got))
    said1 = dut.ring_count(SAID)
    check("M3 the log says that a client set its filter", said1 > said0 >= 0, "%d -> %d" % (said0, said1))

    # single filter mode, one ID: the code is the ID << 21 (355 << 21 = 6AA00000)
    c.say(b"W1\rM6AA00000\rm001FFFFF\r")
    time.sleep(0.5)
    c.take()
    run_mix(pcan)
    time.sleep(1.5)
    ok, det = verdict(c.take(), {(False, 0x355)})
    check("M4 W1 and one ID (M6AA00000 m001FFFFF): the ID 355 alone", ok, det)

    pcan.clear_seen()
    c.say(b"t3281AB\r")
    check("M5 what the client sends is not filtered (0x328 on the bus)", pcan.saw(0x328, "ab"), dict(pcan.seen))

    # the client goes; the next one says nothing about a filter
    c.close()
    time.sleep(1.5)
    c2 = LineClient(sl_host, sl_port, HELLO)
    time.sleep(1.0)
    run_mix(pcan)
    time.sleep(1.5)
    ok, det = verdict(c2.take(), set(MIX))
    # the unit's own traffic on the bus may be there too: only the mix is judged
    whole = all(n == K for n in (det["frames_by_id"].get(("%08X" if e else "%03X") % i) for e, i in MIX))
    check("M6 the next client receives every ID again: a filter ends with its client", whole, det["frames_by_id"])
    c2.close()
    row1 = bridge_row(dut, "br_slcan")
    st0, st1 = row0.get("stats", {}), row1.get("stats", {})
    check("M7 no filter command was counted as refused, nothing was dropped",
          st1.get("codec_errors") == st0.get("codec_errors") and st1.get("send_errors") == st0.get("send_errors")
          and row1.get("losses") == row0.get("losses") and "held" not in row1,
          {"codec_errors": (st0.get("codec_errors"), st1.get("codec_errors")), "losses": row1.get("losses"),
           "held": row1.get("held")})

    # ---- leg F: a list of CAN IDs on the connection row ----------------------------
    print("== F: a list of CAN IDs on the connection row (can_ids)", flush=True)
    cur = dut.settings("bridge_manager")
    bad = json.loads(json.dumps(cur))
    next(b for b in bad["bridges"] if b["name"] == "br_slcan")["can_ids"] = "300, XYZ"
    code, text = put_refused(dut, bad)
    check("F1 a text that is no list of CAN IDs is refused with the row and the reason",
          code >= 400 and "br_slcan" in text and "'XYZ' is not a CAN ID" in text, (code, text[:160]))
    other = next((b for b in cur["bridges"] if "can" not in (b.get("a"), b.get("b"))), None)
    if other is not None:
        bad = json.loads(json.dumps(cur))
        next(b for b in bad["bridges"] if b["name"] == other["name"])["can_ids"] = "300"
        code, text = put_refused(dut, bad)
        check("F2 a list on a row without the CAN bus is refused", code >= 400 and "needs the CAN bus" in text,
              (other["name"], code, text[:160]))
    check("F3 a refused text stored nothing", dut.settings("bridge_manager") == cur)

    br3 = json.loads(json.dumps(cur))
    next(b for b in br3["bridges"] if b["name"] == "br_slcan")["can_ids"] = LIST
    submit(br=br3, why="the list of CAN IDs on br_slcan")
    row = bridge_row(dut, "br_slcan")
    mon = bridge_row(dut, "br_can")
    held = (row.get("held") or {}).get("a") or {}
    check("F4 /api/bridges: br_slcan up with its list and a not_listed count, br_can without one",
          row.get("up") is True and row.get("can_ids") == LIST and "not_listed" in held and "held" not in mon
          and mon.get("up") is True, {"br_slcan": {k: row.get(k) for k in ("up", "can_ids", "held")}, "br_can held": mon.get("held")})
    check("F5 the log says that a connection takes a list of 3 entries",
          dut.ring_count("list of CAN IDs only (3 entries)") >= 1)

    wsc.close()
    wsc = WsClient(ws_host, ws_port)
    c = LineClient(sl_host, sl_port, HELLO)
    time.sleep(1.0)
    rx0 = (dut.get("/api/can") or {}).get("rx", 0)
    nl0 = ((bridge_row(dut, "br_slcan").get("held") or {}).get("a") or {}).get("not_listed", 0)
    run_mix(pcan)
    time.sleep(1.5)
    rx1 = (dut.get("/api/can") or {}).get("rx", 0)
    row = bridge_row(dut, "br_slcan")
    nl1 = ((row.get("held") or {}).get("a") or {}).get("not_listed", 0)
    frames = c.take()
    ok, det = verdict(frames, IN_LIST, allowed=lambda e, i: not e and 0x355 <= i <= 0x3FF)
    check("F6 the client receives the IDs of the list whole and in order (%s), no other ID" % LIST, ok, det)
    check("F7 the monitor beside it received all %d frames of 0x123" % K, counters_ok(wsc.got, K), "%d frames" % len(wsc.got))
    outside = K * (len(MIX) - len(IN_LIST))
    # the two counters are read one after the other while the unit's own
    # traffic may go on: a few frames of slack, none for the mix itself
    slack = (rx1 - rx0) - (nl1 - nl0) - len(frames)
    check("F8 every frame the bus carried was delivered or counted as not_listed",
          nl1 - nl0 >= outside and abs(slack) <= 25,
          {"bus rx": rx1 - rx0, "not_listed": nl1 - nl0, "delivered": len(frames), "mix outside the list": outside})
    check("F9 the list dropped nothing: no loss counter moved", row.get("losses", {}).get("a", {}).get("rx_drops") == 0,
          row.get("losses"))

    # the row's list and the client's own filter together
    c.say(b"W1\rM6AA00000\rm001FFFFF\r")
    time.sleep(0.5)
    c.take()
    run_mix(pcan)
    time.sleep(1.5)
    ok, det = verdict(c.take(), {(False, 0x355)})
    check("F10 the list and the client's own filter together: the ID 355 alone", ok, det)
    c.say(b"M24600000\r")           # the ID 123: the client asks for one the list does not carry
    time.sleep(0.5)
    c.take()
    run_mix(pcan)
    time.sleep(1.5)
    got = c.take()
    check("F11 a client filter for an ID outside the list receives nothing", got == [], "%d frames" % len(got))
    pcan.clear_seen()
    c.say(b"t3291CD\r")
    check("F12 what the client sends reaches the bus (0x329)", pcan.saw(0x329, "cd"), dict(pcan.seen))

    # the list on a busy bus (the component standard: a path is tested at the rate
    # it has to carry). 2,000 frames a second of 0x123, an ID outside the list, and
    # the mix in the middle of it: the listed frames must all arrive, in order, and
    # every other frame must be counted, none lost on the way to the jack.
    c.say(b"M00000000\rmFFFFFFFF\rW0\r")      # the client's own filter off again
    time.sleep(0.5)
    c.take()
    can0 = dut.get("/api/can") or {}
    nl0 = ((bridge_row(dut, "br_slcan").get("held") or {}).get("a") or {}).get("not_listed", 0)
    t0 = time.time()
    stream = Stream(pcan, 2000.0)
    try:
        time.sleep(1.0)
        run_mix(pcan)
        time.sleep(2.0)
    finally:
        stream.close()
    secs = time.time() - t0
    time.sleep(1.5)
    can1 = dut.get("/api/can") or {}
    row = bridge_row(dut, "br_slcan")
    nl1 = ((row.get("held") or {}).get("a") or {}).get("not_listed", 0)
    frames = c.take()
    ok, det = verdict(frames, IN_LIST, allowed=lambda e, i: not e and 0x355 <= i <= 0x3FF)
    rx = can1.get("rx", 0) - can0.get("rx", 0)
    slack = rx - (nl1 - nl0) - len(frames)
    quiet = all(can1.get(k) == can0.get(k) for k in ("rx_missed", "dispatch_drops"))
    check("F13 the list on a bus of %d frames a second: the listed frames whole and in order, every other frame counted, none lost"
          % round(rx / secs),
          ok and nl1 - nl0 >= stream.sent + outside and abs(slack) <= 25 and quiet
          and row.get("losses", {}).get("a", {}).get("rx_drops") == 0,
          {"bus rx": rx, "stream sent": stream.sent, "not_listed": nl1 - nl0, "delivered": len(frames),
           "rx_missed": (can0.get("rx_missed"), can1.get("rx_missed")),
           "dispatch_drops": (can0.get("dispatch_drops"), can1.get("dispatch_drops")), "by_id": det["frames_by_id"]})
    c.close()
    wsc.close()
