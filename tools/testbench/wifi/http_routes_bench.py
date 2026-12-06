#!/usr/bin/env python3
"""Which route answers a request, on the web server -> HTTP ROUTES PASS.

Since 2026-12-03 the web server is given only the WebSocket routes and one
wildcard; a request on the wildcard is matched by `http_server_manager`
against its own route table (PSRAM). Before, the server held a record and a
copy of the path for every route in internal RAM (8.5 KB for 153 routes).
The rule is the server's own, so no answer may change. This bench asks for
every kind of answer and reads nothing but the answers, so it passes on a
firmware from before the change too: that run is the reference.

  G1  a route answers its path, with a query string too
  G2  a specific route registered before the wildcard of its family answers
      its own path (`/api/fs/list` before `/api/fs/*`), the wildcard the rest
      (`/api/settings/<name>`)
  G3  a path without a wildcard is exact: one character more is another
      path (`/api/scripts/` is not `/api/scripts`)
  A1  behind the table stands the asset server: `/` is the page, a path
      nothing has is its 404, and so is a GET on a path that only has other
      methods (`/api/auth/token`)
  M1  a method no route has on a path is 405, on a route's path and on a
      path nothing has alike (the asset catch-all knows every path)
  M2  the server ends the session after a 405 (a body sent with it is never
      read as a second request)
  P1  an absolute target, what a proxy sends, reaches the same route
  K1  three requests on one session are all answered
  W1  a WebSocket handshake is accepted and frames flow; POST on its path
      is 405; a path nothing has is no WebSocket
  L1  300 requests over the routes above, every one answered as expected
  S1  the route table as found (`/api/status` health.caps.http_routes, at
      least 2 free), no restart, no new E line

Nothing is written and nothing restarts: the bench only asks.

  python http_routes_bench.py --dut localhost:18081
Expected final line: HTTP ROUTES PASS
"""
import argparse
import base64
import json
import os
import socket
import struct
import sys
import time

WS_PATH = "/ws/obd"
NOPE = "/hsm-routes-bench-nope"
LOAD_N = 300

fails = []
passes = []


def check(name, ok, detail=""):
    print(("PASS: " if ok else "FAIL: ") + name + ("  [" + str(detail) + "]" if detail != "" else ""), flush=True)
    (passes if ok else fails).append(name)
    return ok


class Reply:
    def __init__(self, status, headers, body, closed):
        self.status, self.headers, self.body, self.closed = status, headers, body, closed

    def json(self):
        try:
            return json.loads(self.body.decode(errors="replace"))
        except ValueError:
            return None

    def __repr__(self):
        return "%s %s" % (self.status, self.body[:40])


class Dut:
    """Requests written by hand on a socket: any method, any target, and the
    session's end seen as it is."""

    def __init__(self, base):
        self.host = base.split(":")[0]
        self.port = int(base.split(":")[1]) if ":" in base else 80

    def connect(self, timeout=10):
        return socket.create_connection((self.host, self.port), timeout=timeout)

    def send(self, s, method, target, body=None, extra=""):
        head = "%s %s HTTP/1.1\r\nHost: %s\r\n%s" % (method, target, self.host, extra)
        if body is not None:
            head += "Content-Type: application/json\r\nContent-Length: %d\r\n" % len(body)
        s.sendall((head + "\r\n").encode() + (body or b""))

    def read(self, s, method="GET"):
        """One answer off the session: Reply, or None when the server closed
        without one."""
        buf = b""
        while b"\r\n\r\n" not in buf:
            d = s.recv(4096)
            if not d:
                return None
            buf += d
        head, rest = buf.split(b"\r\n\r\n", 1)
        lines = head.decode(errors="replace").split("\r\n")
        status = int(lines[0].split(" ")[1])
        headers = {}
        for ln in lines[1:]:
            k, _, v = ln.partition(":")
            headers[k.strip().lower()] = v.strip()
        body, closed = rest, False
        if method == "HEAD" or status in (101, 204, 304):
            return Reply(status, headers, b"", False)
        if headers.get("transfer-encoding", "").lower() == "chunked":
            raw, body = rest, b""
            while True:
                while b"\r\n" not in raw:
                    d = s.recv(4096)
                    if not d:
                        return Reply(status, headers, body, True)
                    raw += d
                size_s, raw = raw.split(b"\r\n", 1)
                size = int(size_s.split(b";")[0], 16)
                while len(raw) < size + 2:
                    d = s.recv(4096)
                    if not d:
                        return Reply(status, headers, body + raw, True)
                    raw += d
                body += raw[:size]
                raw = raw[size + 2:]
                if size == 0:
                    break
        elif "content-length" in headers:
            n = int(headers["content-length"])
            while len(body) < n:
                d = s.recv(65536)
                if not d:
                    closed = True
                    break
                body += d
        else:
            while True:
                d = s.recv(65536)
                if not d:
                    closed = True
                    break
                body += d
        return Reply(status, headers, body, closed)

    def ask(self, method, target, body=None, extra=""):
        """One request on a session of its own."""
        s = self.connect()
        try:
            self.send(s, method, target, body, extra)
            r = self.read(s, method)
            return r if r is not None else Reply(0, {}, b"", True)
        finally:
            s.close()

    def closed_after(self, s, secs=3.0):
        """True when the server ends the session within `secs`."""
        s.settimeout(secs)
        try:
            return s.recv(1) == b""
        except socket.timeout:
            return False
        except OSError:
            return True


def ws_open(dut, path):
    """(socket or None, the status line)"""
    s = dut.connect(8)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall(("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, dut.host, key)).encode())
    got = b""
    try:
        while b"\r\n\r\n" not in got and len(got) < 4096:
            d = s.recv(1)
            if not d:
                break
            got += d
    except OSError:
        pass
    first = got.split(b"\r\n")[0].decode(errors="replace")
    if b" 101 " not in got.split(b"\r\n")[0]:
        s.close()
        return None, first
    return s, first


def ws_frame(opcode, payload):
    mask = os.urandom(4)
    return struct.pack("!BB", 0x80 | opcode, 0x80 | len(payload)) + mask + \
        bytes(b ^ mask[i & 3] for i, b in enumerate(payload))


def ws_read_frames(s, secs):
    """(opcodes of the frames that parse, True when all the bytes were frames)"""
    raw = b""
    s.settimeout(0.3)
    end = time.time() + secs
    while time.time() < end:
        try:
            d = s.recv(65536)
        except socket.timeout:
            if raw:
                break
            continue
        except OSError:
            break
        if not d:
            break
        raw += d
    ops, rest = [], raw
    while len(rest) >= 2:
        op, n, off = rest[0] & 0x0F, rest[1] & 0x7F, 2
        if rest[0] & 0x70 or rest[1] & 0x80 or op not in (0, 1, 2, 8, 9, 10):
            return ops, False
        if n == 126:
            if len(rest) < 4:
                break
            n, off = struct.unpack("!H", rest[2:4])[0], 4
        elif n == 127:
            return ops, False
        if len(rest) < off + n:
            break
        ops.append(op)
        rest = rest[off + n:]
    return ops, len(rest) == 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    a = ap.parse_args()
    dut = Dut(a.dut)
    t0 = time.time()

    r = dut.ask("GET", "/api/status")
    if r.status == 401:
        print("HTTP ROUTES FAIL: the unit asks for a password (switch it off: http_auth_bench.py --restore-only)")
        sys.exit(1)
    st0 = r.json() or {}
    health0 = st0.get("health") or {}
    routes0 = (health0.get("caps") or {}).get("http_routes") or {}
    print("dut: %s boot_count=%s routes=%s/%s log_errors=%s" % (
        st0.get("version"), st0.get("boot_count"), routes0.get("used"), routes0.get("cap"),
        health0.get("log_errors")), flush=True)

    # G1 ------------------------------------------------------------------
    r2 = dut.ask("GET", "/api/status?bench=1&x=%2Fa#frag")
    check("G1 a route answers its path, with a query string too",
          r.status == 200 and "version" in st0 and r2.status == 200 and "version" in (r2.json() or {}),
          (r.status, r2.status))

    # G2 ------------------------------------------------------------------
    lst = dut.ask("GET", "/api/fs/list?path=/data")
    one = dut.ask("GET", "/api/settings/http_server_manager")
    lj, oj = lst.json(), one.json()
    check("G2 a specific route before the wildcard of its family answers its own path (/api/fs/list)",
          lst.status == 200 and isinstance(lj, (dict, list)), (lst.status, lst.body[:60]))
    check("G2 the wildcard answers the rest of its family (/api/settings/<name>)",
          one.status == 200 and isinstance(oj, dict) and "auth_enabled" in oj, (one.status, one.body[:60]))

    # G3 ------------------------------------------------------------------
    s1, s2, s3 = dut.ask("GET", "/api/scripts"), dut.ask("GET", "/api/scripts/"), dut.ask("GET", "/api/script")
    check("G3 a path without a wildcard is exact: one character more or less is another path",
          s1.status == 200 and s1.json() is not None and s2.status == 404 and s3.status == 404,
          (s1.status, s2.status, s3.status))

    # A1 ------------------------------------------------------------------
    page, nope, other = dut.ask("GET", "/"), dut.ask("GET", NOPE), dut.ask("GET", "/api/auth/token")
    check("A1 the asset server behind the table: / is the page",
          page.status == 200 and "text/html" in page.headers.get("content-type", "") and len(page.body) > 1000,
          (page.status, page.headers.get("content-type"), len(page.body)))
    check("A1 a path nothing has is 404, and so is a GET on a path that only has other methods",
          nope.status == 404 and other.status == 404, (nope.status, other.status))

    # M1 ------------------------------------------------------------------
    asks = [("POST", "/api/status"), ("POST", NOPE), ("PUT", "/"), ("DELETE", "/index.html"),
            ("HEAD", "/"), ("OPTIONS", "/api/status"), ("PATCH", "/api/settings/http_server_manager"),
            ("POST", "/api/scripts/")]
    got = [dut.ask(m, t).status for m, t in asks]
    check("M1 a method no route has on a path is 405 (a route's path and an unknown one alike)",
          got == [405] * len(asks), list(zip([m + " " + t for m, t in asks], got)))

    # M2 ------------------------------------------------------------------
    s = dut.connect()
    try:
        dut.send(s, "POST", "/api/status", b'{"bench":1}')
        first = dut.read(s, "POST")
        ended = dut.closed_after(s)
    finally:
        s.close()
    check("M2 the server ends the session after a 405", first is not None and first.status == 405 and ended,
          (first.status if first else None, ended))

    # P1 ------------------------------------------------------------------
    absolute = dut.ask("GET", "http://%s/api/status?via=proxy" % dut.host)
    check("P1 an absolute target reaches the same route", absolute.status == 200
          and "version" in (absolute.json() or {}), (absolute.status, absolute.body[:40]))

    # K1 ------------------------------------------------------------------
    s = dut.connect()
    seen = []
    try:
        for target in ("/api/status", "/api/settings/http_server_manager", "/api/status"):
            dut.send(s, "GET", target)
            rr = dut.read(s)
            seen.append(rr.status if rr is not None else None)
            if rr is None or rr.closed:
                break
    finally:
        s.close()
    check("K1 three requests on one session are all answered", seen == [200, 200, 200], seen)

    # W1 ------------------------------------------------------------------
    ws, first = ws_open(dut, WS_PATH)
    ok_frames, ops = False, []
    if ws is not None:
        try:
            ws.sendall(ws_frame(0x9, b"bench"))          # a ping: the server answers a pong
            ops, ok_frames = ws_read_frames(ws, 3)
        finally:
            ws.close()
    check("W1 a WebSocket handshake is accepted and frames flow", ws is not None and ok_frames and 0xA in ops,
          (first, ops, ok_frames))
    post_ws = dut.ask("POST", WS_PATH).status
    none_ws, first_none = ws_open(dut, NOPE)
    if none_ws is not None:
        none_ws.close()
    check("W1 POST on a WebSocket path is 405, a path nothing has is no WebSocket",
          post_ws == 405 and none_ws is None and " 404 " in first_none + " ", (post_ws, first_none))

    # L1 ------------------------------------------------------------------
    load = [("GET", "/api/status", 200), ("GET", "/api/settings/http_server_manager", 200),
            ("GET", "/api/fs/list?path=/data", 200), ("GET", "/api/scripts", 200), ("GET", NOPE, 404),
            ("POST", NOPE, 405), ("GET", "/api/status/tasks", 200), ("GET", "/api/auth/tokens", 200),
            ("DELETE", "/api/status", 405), ("GET", "/api/ota/status", 200)]
    wrong, t_load = [], time.time()
    for i in range(LOAD_N):
        m, t, want = load[i % len(load)]
        try:
            st = dut.ask(m, t).status
        except OSError as e:
            st = "OSError %s" % e
        if st != want:
            wrong.append((i, m, t, st))
    dt = time.time() - t_load
    check("L1 %d requests over the routes, every one answered as expected" % LOAD_N, not wrong,
          wrong[:4] if wrong else "%.1f s, %.0f ms each" % (dt, dt * 1000 / LOAD_N))

    # S1 ------------------------------------------------------------------
    st1 = dut.ask("GET", "/api/status").json() or {}
    health1 = st1.get("health") or {}
    routes1 = (health1.get("caps") or {}).get("http_routes") or {}
    free = (routes1.get("cap") or 0) - (routes1.get("used") or 0)
    check("S1 the route table as found, at least 2 free", routes1 == routes0 and routes1.get("used", 0) > 0
          and free >= 2, routes1)
    check("S1 no restart, no new E line",
          st1.get("boot_count") == st0.get("boot_count")
          and st1.get("unexpected_resets") == st0.get("unexpected_resets")
          and health1.get("log_errors") == health0.get("log_errors"),
          ("boot", st0.get("boot_count"), st1.get("boot_count"), "E", health0.get("log_errors"),
           health1.get("log_errors")))

    print("%d checks, %d failed, %.0f s" % (len(passes) + len(fails), len(fails), time.time() - t0))
    if fails:
        print("HTTP ROUTES FAIL: " + "; ".join(fails))
        sys.exit(1)
    print("HTTP ROUTES PASS (%d checks, routes %s/%s)" % (len(passes), routes1.get("used"), routes1.get("cap")))


if __name__ == "__main__":
    main()
