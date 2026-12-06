#!/usr/bin/env python3
"""HTTPS on the web server -> HTTPS PASS.

Since 2026-12-05 (the EU cybersecurity list's items C2 to C4) the unit also
answers at https:// (port 443) with a certificate it made for itself, kept
across restarts. The same routes, the same gates, the same WebSocket
channels; one request at a time across both servers. A setting says what a
request in clear from the home network gets: an answer, or the https address
to go to (the unit's own access point is always answered in clear). This
bench asks both servers and leaves the unit as found:

  S1  the state route names HTTPS: on, running, port 443, a fingerprint of
      32 pairs, the certificate's last day; `secure` says how the question
      itself arrived
  H1  the handshake: TLS 1.3 (or 1.2), and the certificate's SHA-256 is the
      fingerprint the state route shows, in clear and over https
  H2  the certificate as OpenSSL on the Pi reads it: ECDSA P-256 signed with
      SHA-256, issued by itself, the unit's name with `.local` and bare and
      the access point's address among its names, 2025 to 2049, no CA, for a
      server's use only
  H3  a client that trusts this certificate and nothing else verifies the
      unit by its `.local` name, and refuses it without that trust
  R1  a route answers over https as it does in clear (status, settings, the
      WebSocket list, a 404, a 405, a POST with a body)
  R2  the page arrives over https byte for byte as in clear
  R3  60 requests on one TLS session are all answered
  C1  four TLS sessions at once are all served; a fifth is taken in and the
      one that was idle longest ends
  C2  both servers under load at once (3 clients each, mixed routes): every
      answer is its route's own, none is lost
  C3  a client that opens port 443 and says nothing is closed after the
      handshake limit; the server in clear is not held up meanwhile
  C4  plain http spoken to port 443 is closed, and the server answers on;
      both handshakes that did not end are counted by the unit (`http auth`)
      and are no E lines of it: the lines the stacks write for them are
      left out, and counted (health.log_muted of the status)
  C5  a session the client resets, while idle and in the middle of the
      page: the server answers on, no E line (left out, counted)
  W1  a WebSocket over wss: the handshake, a console command and its answer
      (the same bytes as in clear); a wss client that is torn away while
      nothing flows is forgotten, no E line (left out, counted)
  M1  what four TLS sessions cost (internal and external RAM), and that it
      is given back when they end; 30 handshakes in a row leave nothing
  U1  the largest transfer: the firmware image sent over https with a digest
      that is not its own is taken to its last byte and refused (400); the
      same in clear for the comparison (both times are a metric)
  U2  the unit is as it was after it: no update pending, the same slot, no
      restart
  T1  a client that stops in the middle of an upload does not hold the
      servers for longer than 30 s of silence: a file's body sent over https
      stops after 60 KB of 200 KB, and a request to the server in clear,
      which waits behind it, is answered once the client was silent that
      long; the upload is answered 400 and its connection closed
  T2  the same for a file sent as a form (multipart) in clear, with the
      request waiting on the HTTPS server
  T3  the same for a firmware image over https (only with --image)
  T4  no part of the file is kept, no update is pending behind the image
  T5  a client that is only slow is waited for, on both servers alike: a
      file whose sender pauses for 12 s in the middle (two of the server's
      read timeouts of 5 s) arrives whole over https and in clear, as a raw
      body and as a form (the page's way). Until
      2026-12-06 the HTTPS server reported a read that timed out as a broken
      connection, and such an upload ended after 5 s over https
  T6  a request whose head stops in the middle is answered 408 on both
      servers (over https the connection was just closed until then)
  M2  the stacks: the handlers that go deepest (a PID tested through the
      OBD chip, the settings export, the task list, a folder) are asked over
      https; the HTTPS task's stack is in external RAM and 2 KB of it were
      never used, after each half of the run; the same for the task that
      read (or made) the certificate at this start (console: http auth)
  U3  (only when --image is the build the unit runs, by the ELF hash both
      name: nothing else is ever installed) the image installed over https:
      taken, one restart, the same build from the other slot, the same
      certificate
  X1  (only with --console, the capture of the unit's serial console) a
      planned restart while clients hold the HTTPS server: two idle
      sessions, clients on the Pi that asked for the page and read nothing
      (a write that cannot go on), more of them waiting to be taken in. The
      unit takes its network down under all of them, and writes no E line
      for it
  -- then one planned restart with: the password asked for, plain http sent
     on to https, the log's WebSocket sink on --
  K1  the certificate is the same after the restart (kept, not made anew)
  P1  a GET in clear from the home network is 307 with the https address
      built from its Host header (the port dropped, the query kept), before
      anything of it is judged (no 401 although a password is asked for)
  P2  a POST in clear is 307 too, its body is not read as a request, and
      nothing of it is judged
  P3  a request without a Host header, or with one that is no host, is 403
      with the reason, not a redirect
  P4  a WebSocket handshake in clear is 307 and no WebSocket
  P5  over https the same routes are served
  P6  the unit's own access point is answered in clear whatever the setting
      says (a route is judged there: 401, not 307), HTTPS answers there too,
      and the access point's address is a name of the certificate
  A1  a login over https sets `wican_session_tls` with Secure, HttpOnly and
      SameSite=Strict; the cookie opens a route over https; one digit
      changed is 401
  A2  Basic over https is 200, nothing is 401, a wrong password is 401
  W2  the log's lines over wss: 300 numbered lines arrive in order, none
      missing (written by the HTTPS server's own task)
  W3  a wss client that stops reading: the server keeps answering over https
      and in clear meanwhile, the client is closed after 10 s without
      progress, the frames it missed are counted, the log says so
  W4  a wss client that is torn away while lines flow (its connection
      reset) is forgotten, the server answers on, and it is no E line
  Z   the password removed, the settings as found, the certificate still the
      same, only the planned restarts, no new E line
  Z3  (only with --console) no E line on the unit's console in the whole
      run: the unit's own count is per boot and its ring is lost at a
      restart, so what it writes while it goes down is seen here only

Both servers are reached through the caller's tunnel (ssh -N -L
18081:<unit>:80 -L 18443:<unit>:443 rpi001), so every request arrives from
the Pi: the home network. The legs H2, H3, C5, P6, W1 to W4 and X1 run a
command on the Pi (OpenSSL, curl, https_ws_client.py,
https_stalled_reader.py: a client that stops reading or resets its
connection has to stand next to the unit, the tunnel would hide it). P6
needs a free radio on the Pi and sudo -n there (dut_ap_join.sh); without it
the leg is skipped.

If the bench dies after the restart, the unit asks for the password
BENCH_PW below and sends plain http on to https: `--restore-only` removes
the password and puts the two settings back to their defaults.

  python https_bench.py --dut localhost:18081 --tls localhost:18443
         --dut-ip 10.42.1.41 [--pi rpi001] [--join-ifname wtest1] [--no-ap]
         [--image build/wican-fw_obd_pro.bin] [--console <capture>]
         [--only T,X] [--restore-only]
Expected final line: HTTPS PASS
"""
import argparse
import base64
import hashlib
import json
import os
import re
import socket
import ssl
import statistics
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from dp_bench import Checks, Dut, Staged  # noqa: E402

BENCH_PW = "bench-https-2026"
NOPE = "/hsm-https-bench-nope"
FP_RE = re.compile(r"^([0-9A-F]{2}:){31}[0-9A-F]{2}$")
TLS_COOKIE = re.compile(r"wican_session_tls=([0-9a-f]{32})(;|$)")
WS_CLIENT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "https_ws_client.py")
STALLED_READER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "https_stalled_reader.py")
AP_JOIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi", "dut_ap_join.sh")
HANDSHAKE_LIMIT_S = 8        # http_server_manager_tls.c TLS_HANDSHAKE_MS
STALL_CLOSE_S = 10           # websocket_manager WSM_STALL_CLOSE_MS
TLS_SESSIONS = 4             # http_server_manager_tls.c TLS_SESSIONS
TLS_STACK = 16384            # http_server_manager_tls.c TLS_STACK_BYTES
STACK_FLOOR = 2048           # of a stack, never used: less is too close
SILENT_S = 30                # api_http API_BODY_SILENT_READS, multipart_upload MP_SILENT_READS: 6 reads of 5 s
STALL_NAME = "https_bench_stall.bin"
SLOW_NAME = "https_bench_slow.bin"
PAUSE_S = 12                 # two of the server's read timeouts of 5 s, well inside SILENT_S
ck = Checks("HTTPS")


def basic(pw):
    return "Basic " + base64.b64encode(("bench:" + pw).encode()).decode()


def no_check():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class Reply:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    def json(self):
        try:
            return json.loads(self.body.decode(errors="replace"))
        except ValueError:
            return {}

    def __repr__(self):
        return "%s %s" % (self.status, self.body[:60])


class Link:
    """One of the two servers: requests written by hand on a connection, so
    a redirect, a cookie and a session's end are seen as they are."""

    def __init__(self, base, tls=False):
        self.host = base.split(":")[0]
        self.port = int(base.split(":")[1])
        self.tls = tls

    def open(self, timeout=15):
        s = socket.create_connection((self.host, self.port), timeout=timeout)
        if self.tls:
            s = no_check().wrap_socket(s, server_hostname=self.host)
        return s

    def ask(self, method, target, body=None, headers=None, sock=None, host="wican.test", http10=False):
        """One request and its answer; on @p sock when given (kept open),
        else on a connection of its own. None when the server said nothing."""
        s = sock or self.open()
        try:
            head = "%s %s HTTP/%s\r\n" % (method, target, "1.0" if http10 else "1.1")
            if host is not None:
                head += "Host: %s\r\n" % host
            for k, v in (headers or {}).items():
                head += "%s: %s\r\n" % (k, v)
            if body is not None:
                head += "Content-Type: application/json\r\nContent-Length: %d\r\n" % len(body)
            s.sendall((head + "\r\n").encode() + (body or b""))
            return read_reply(s)
        finally:
            if sock is None:
                s.close()


def read_reply(s):
    buf = b""
    while b"\r\n\r\n" not in buf:
        try:
            d = s.recv(4096)
        except OSError:
            return None
        if not d:
            return None
        buf += d
    head, body = buf.split(b"\r\n\r\n", 1)
    lines = head.decode(errors="replace").split("\r\n")
    status = int(lines[0].split(" ")[1])
    headers = {}
    for ln in lines[1:]:
        k, _, v = ln.partition(":")
        headers[k.strip().lower()] = v.strip()
    if status in (101, 204, 304):
        return Reply(status, headers, body)
    if headers.get("transfer-encoding", "").lower() == "chunked":
        raw, body = body, b""
        while True:
            while b"\r\n" not in raw:
                d = s.recv(4096)
                if not d:
                    return Reply(status, headers, body)
                raw += d
            size_s, raw = raw.split(b"\r\n", 1)
            size = int(size_s.split(b";")[0], 16)
            while len(raw) < size + 2:
                d = s.recv(65536)
                if not d:
                    return Reply(status, headers, body + raw)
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
                break
            body += d
    return Reply(status, headers, body)


class TlsDut(Dut):
    """The unit's web API over https: what the shared helpers (the settings
    staged and put back, the restarts, the health) ask goes this way, with
    the bench's password once the unit asks for one."""

    def __init__(self, base):
        super().__init__(base)
        self.base = "https://" + base
        self.auth = None

    def api(self, path, method="GET", body=None, timeout=10, raw=False):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self.auth:
            headers["Authorization"] = self.auth
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout, context=no_check()) as r:
            t = r.read().decode(errors="replace")
        if raw:
            return t
        return json.loads(t) if t.strip().startswith(("{", "[")) else t


def pi(a, cmd, timeout=60):
    """one command on the Pi: (exit code, stdout)"""
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", a.pi, cmd],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        return -1, "%s: %s" % (type(e).__name__, e)
    return r.returncode, r.stdout


def ws_client(a, args, connected=None, timeout=60):
    """https_ws_client.py on the Pi with @p args: its RESULT, or {} with the
    reason. @p connected is called once it says it is connected."""
    p = subprocess.Popen(["ssh", "-o", "BatchMode=yes", a.pi, "python3 /tmp/https_ws_client.py " + args],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    lines = []

    def read():
        for ln in p.stdout:
            lines.append(ln.rstrip("\n"))
            if ln.startswith("EVENT connect") and connected is not None:
                try:
                    connected()
                except Exception as e:
                    print("   while the client was connected: %s: %s" % (type(e).__name__, e), flush=True)

    th = threading.Thread(target=read, daemon=True)
    th.start()
    try:
        p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
    th.join(timeout=10)
    for ln in lines:
        if ln.startswith("RESULT "):
            return json.loads(ln[7:])
    return {"error": "no RESULT from the client on the Pi: %s" % (lines[-2:] or "no word from it")}


def memory(dut, n=5, gap=1.0):
    """the unit's free memory, the median of @p n reads: (internal, psram)"""
    rows = []
    for _ in range(n):
        m = (dut.get("/api/status") or {}).get("memory") or {}
        if m:
            rows.append((m["internal"]["free"], m["psram"]["free"]))
        time.sleep(gap)
    if not rows:
        return None, None
    return int(statistics.median(r[0] for r in rows)), int(statistics.median(r[1] for r in rows))


def ws_stats(dut, name):
    for c in (dut.get("/api/ws") or {}).get("channels", []):
        if c.get("name") == name:
            return c.get("stats") or {}
    return {}


def health_of(dut):
    """the health part of the status: log_errors, log_muted (the E and W
    lines left out as a client's doing) and the rest"""
    return (dut.get("/api/status") or {}).get("health") or {}


def left_out(h0, h1, at_least):
    """no E line was added, and at least @p at_least lines were left out"""
    return (h1.get("log_errors") is not None and h1.get("log_errors") == h0.get("log_errors")
            and (h1.get("log_muted") or 0) >= (h0.get("log_muted") or 0) + at_least)


def counts(h0, h1):
    return {"E lines": (h0.get("log_errors"), h1.get("log_errors")),
            "left out": (h0.get("log_muted"), h1.get("log_muted"))}


def handshakes_broken(plain):
    """the unit's count of handshakes that did not end (console: http auth)"""
    m = re.search(r"(\d+) handshake\(s\) that did not end", plain.cli("http auth", marker="did not end"))
    return int(m.group(1)) if m else None


def tls_stack(dut):
    """the HTTPS server's task in the unit's task list: (the bytes of its
    stack it never used since the start, its stack is in external RAM)"""
    try:
        rows = (dut.api("/api/status/tasks") or {}).get("tasks", [])
    except Exception:
        rows = []
    for row in rows:
        if row.get("name") == "httpd_tls":
            return row.get("stack_hw"), row.get("stack_ext")
    return None, None


def deep_over_https(dut):
    """The handlers known to go deepest on the web server's task (the stack
    audit's list: a PID tested through the OBD chip, the whole settings
    export, the task list, a folder), asked over https: the HTTPS task runs
    them on its own stack, with a TLS record written from inside."""
    asked = {}
    for path, method, body in (("/api/autopid/test", "POST", {"cmd": "ATI"}),
                               ("/api/settings/backup", "GET", None),
                               ("/api/status/tasks", "GET", None),
                               ("/api/fs/list?path=/data", "GET", None)):
        try:
            dut.api(path, method, body, timeout=25, raw=True)
            asked[path] = "answered"
        except Exception as e:
            asked[path] = "%s: %s" % (type(e).__name__, e)
    return asked


def leg_stack(dut, after, plain=None):
    """M2: what is left of the stacks. @p plain (the console, in clear) for
    the certificate's task, which only the first half can ask."""
    left, ext = tls_stack(dut)
    print("METRIC httpd_tls_stack_never_used_bytes=%s (%s)" % (left, after), flush=True)
    ck.check("M2 the HTTPS task's stack is in external RAM and %d bytes of it were never used, %s"
             % (STACK_FLOOR, after), ext is True and (left or 0) >= STACK_FLOOR,
             {"never used": left, "of": TLS_STACK, "external": ext})
    if plain is None:
        return
    m = re.search(r"it was (made new|read from the store): (\d+) of (\d+) bytes",
                  plain.cli("http auth", marker="never used"))
    got = (m.group(1), int(m.group(2)), int(m.group(3))) if m else None
    if got:
        print("METRIC certificate_task_stack_never_used_bytes=%d (%s)" % (got[1], got[0]), flush=True)
    ck.check("M2 the certificate's task of this start left %d bytes of its stack unused" % STACK_FLOOR,
             got is not None and got[1] >= STACK_FLOOR, got)


class ELines:
    """Which leg added an E line: the closing check only has the sum, and
    the log's ring (16 KB) has long lost the line by then."""

    def __init__(self, dut):
        self.dut = dut
        self.last = dut.health()["log_errors"] or 0

    def leg(self, name):
        now = self.dut.health()["log_errors"]
        if now is None:
            return
        if now > self.last:
            try:
                ring = self.dut.api("/api/logs/ring", raw=True)
            except Exception:
                ring = ""
            lines = [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in ring.splitlines()]
            lines = [ln for ln in lines if ln.startswith("E (")]
            print("   E lines: +%d during %s: %s" % (now - self.last, name, lines[-(now - self.last):]), flush=True)
        self.last = now

    def restarted(self):
        self.last = 0


def fingerprint_of(link):
    """the SHA-256 of the certificate a handshake shows, as the unit writes
    it, the protocol and the certificate itself"""
    s = link.open()
    try:
        der = s.getpeercert(binary_form=True)
        return ":".join("%02X" % b for b in hashlib.sha256(der).digest()), s.version(), s.cipher()[0], der
    finally:
        s.close()


# ---- the legs with the unit as found -----------------------------------------

def leg_state_and_handshake(a, clear, tls):
    print("== S, H: the state and the handshake", flush=True)
    sc = clear.ask("GET", "/api/auth/state").json().get("https") or {}
    ck.check("S1 the state route names HTTPS: on, running, port 443, a fingerprint, the last day",
             sc.get("enabled") is True and sc.get("running") is True and sc.get("port") == 443
             and bool(FP_RE.match(sc.get("fingerprint", ""))) and sc.get("not_after") == "2049-12-31"
             and sc.get("plain_http") in ("serve", "redirect"), sc)
    st = tls.ask("GET", "/api/auth/state").json().get("https") or {}
    ck.check("S1 `secure` says how the question arrived: false in clear, true over https",
             sc.get("secure") is False and st.get("secure") is True, (sc.get("secure"), st.get("secure")))

    fp, version, cipher, der = fingerprint_of(tls)
    print("   handshake: %s %s, certificate %d bytes" % (version, cipher, len(der)), flush=True)
    ck.check("H1 the handshake is TLS 1.3 or 1.2", version in ("TLSv1.3", "TLSv1.2"), (version, cipher))
    ck.check("H1 the certificate's SHA-256 is the fingerprint of the state route, in clear and over https",
             fp == sc.get("fingerprint") == st.get("fingerprint"), fp)

    name = None
    if a.pi:
        _, text = pi(a, "echo | openssl s_client -connect %s:443 2>/dev/null > /tmp/https_bench_s.txt; "
                        "openssl x509 -in /tmp/https_bench_s.txt -outform PEM > /tmp/https_bench_cert.pem; "
                        "grep -a 'New, ' /tmp/https_bench_s.txt; "
                        "openssl x509 -in /tmp/https_bench_cert.pem -noout -text -fingerprint -sha256" % a.dut_ip)
        m = re.search(r"Subject: CN = (wican_[0-9a-f]{12}), O = MeatPi Electronics", text)
        name = m.group(1) if m else None
        ap_ip = (clear.ask("GET", "/api/wifi/status").json() or {}).get("ap_ip") or ""
        san = re.search(r"Subject Alternative Name: *\n *(.*)", text)
        names = sorted(x.strip() for x in san.group(1).split(",")) if san else []
        want = sorted(["DNS:%s" % name, "DNS:%s.local" % name] + (["IP Address:" + ap_ip] if ap_ip else []))
        ck.check("H2 OpenSSL: issued by itself to the unit's name", bool(name)
                 and ("Issuer: CN = %s, O = MeatPi Electronics" % name) in text, name or text[:120])
        ck.check("H2 OpenSSL: an ECDSA P-256 key, signed with SHA-256",
                 "NIST CURVE: P-256" in text and text.count("ecdsa-with-SHA256") >= 2)
        ck.check("H2 OpenSSL: its names are the unit's name bare and with .local, and the access point's address",
                 names == want, {"has": names, "want": want})
        ck.check("H2 OpenSSL: valid from 2025 to the end of 2049",
                 "Not Before: Jan  1 00:00:00 2025 GMT" in text and "Not After : Dec 31 23:59:59 2049 GMT" in text)
        ck.check("H2 OpenSSL: no CA, for a server's use only",
                 "CA:FALSE" in text and re.search(r"Key Usage: critical\s+Digital Signature\s", text) is not None
                 and "TLS Web Server Authentication" in text and "TLS Web Client Authentication" not in text)
        ck.check("H2 OpenSSL: the same fingerprint, over TLS 1.3",
                 ("Fingerprint=" + fp) in text and "New, TLSv1.3" in text)
        curl = ("curl -s -m 10 -o /dev/null -w '%%{http_code} %%{ssl_verify_result}' %s "
                "--resolve %s.local:443:%s https://%s.local/api/auth/state")
        _, pinned = pi(a, curl % ("--cacert /tmp/https_bench_cert.pem", name, a.dut_ip, name))
        _, bare = pi(a, curl % ("", name, a.dut_ip, name))
        ck.check("H3 a client that trusts this certificate and nothing else verifies the unit by its .local name",
                 pinned.strip() == "200 0", pinned.strip())
        ck.check("H3 without that trust the unit is refused", bare.strip().startswith("000"), bare.strip())
    else:
        ck.skip("H2, H3 the certificate as OpenSSL reads it", "no --pi")
    return sc.get("fingerprint"), name


def leg_routes(clear, tls):
    print("== R: the routes over https", flush=True)
    same = {}
    for method, target, body in (("GET", "/api/settings", None), ("GET", "/api/ws", None), ("GET", NOPE, None),
                                 ("DELETE", "/api/status", None), ("POST", "/api/auth/login", b'{"password":"x"}')):
        c, t = clear.ask(method, target, body), tls.ask(method, target, body)
        same["%s %s" % (method, target)] = (c.status, t.status, c.body == t.body)
    ck.check("R1 settings, the WebSocket list, a 404, a 405 and a POST with a body answer over https as in clear",
             all(v[0] == v[1] and v[2] for v in same.values())
             and [v[0] for v in same.values()] == [200, 200, 404, 405, 409], same)
    c, t = clear.ask("GET", "/api/status").json(), tls.ask("GET", "/api/status").json()
    ck.check("R1 the status over https is the unit's own", t.get("boot_count") == c.get("boot_count")
             and sorted(t) == sorted(c) and "memory" in t, sorted(t)[:6])

    c, t = clear.ask("GET", "/", headers={"Accept-Encoding": "gzip"}), \
        tls.ask("GET", "/", headers={"Accept-Encoding": "gzip"})
    ck.check("R2 the page arrives over https byte for byte as in clear",
             c.status == t.status == 200 and len(t.body) > 100000 and c.body == t.body
             and c.headers.get("content-encoding") == t.headers.get("content-encoding"),
             {"clear": len(c.body), "https": len(t.body), "encoding": t.headers.get("content-encoding")})

    s = tls.open()
    try:
        t0, got, took = time.time(), 0, []
        for i in range(60):
            t1 = time.time()
            r = tls.ask("GET", ("/api/status", "/api/ws", "/api/auth/state")[i % 3], sock=s)
            took.append(time.time() - t1)
            got += 1 if r is not None and r.status == 200 and r.json() else 0
        ck.check("R3 60 requests on one TLS session are all answered", got == 60,
                 "%d of 60 in %.1f s, median %.0f ms each" % (got, time.time() - t0, statistics.median(took) * 1000))
    finally:
        s.close()


def leg_sessions(a, clear, tls, plain):
    print("== C: sessions and load", flush=True)
    socks = [tls.open() for _ in range(TLS_SESSIONS)]
    try:
        first = [tls.ask("GET", "/api/ws", sock=s) for s in socks]
        ck.check("C1 four TLS sessions at once are all served",
                 all(r is not None and r.status == 200 for r in first), [r and r.status for r in first])
        # the first is now the one that was idle longest
        for s in socks[1:]:
            tls.ask("GET", "/api/ws", sock=s)
        fifth = tls.open()
        socks.append(fifth)
        r5 = tls.ask("GET", "/api/ws", sock=fifth)
        socks[0].settimeout(4)
        r1 = tls.ask("GET", "/api/ws", sock=socks[0])
        rest = [tls.ask("GET", "/api/ws", sock=s) for s in socks[1:TLS_SESSIONS]]
        ck.check("C1 a fifth is taken in, the session that was idle longest ends, the others go on",
                 r5 is not None and r5.status == 200 and r1 is None
                 and all(r is not None and r.status == 200 for r in rest),
                 {"fifth": r5 and r5.status, "first": r1 and r1.status, "others": [r and r.status for r in rest]})
    finally:
        for s in socks:
            try:
                s.close()
            except OSError:
                pass
    time.sleep(1)

    marks = {"/api/status": "boot_count", "/api/ws": "channels", "/api/settings": "components",
             "/api/auth/state": "password_set"}
    bad, done, lock = [], [0], threading.Lock()

    def load(link, n):
        try:
            s = link.open()
        except OSError as e:
            with lock:
                bad.append("connect: %s" % e)
            return
        try:
            for i in range(n):
                target = list(marks)[i % len(marks)]
                r = link.ask("GET", target, sock=s)
                ok = r is not None and r.status == 200 and marks[target] in r.json()
                with lock:
                    done[0] += 1
                    if not ok:
                        bad.append("%s %s: %s" % ("https" if link.tls else "http", target, r))
        except OSError as e:
            with lock:
                bad.append("%s: %s" % ("https" if link.tls else "http", e))
        finally:
            s.close()

    t0 = time.time()
    threads = [threading.Thread(target=load, args=(lk, 40)) for lk in (clear, tls) * 3]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=180)
    ck.check("C2 both servers under load at once: 240 answers, every one its route's own", done[0] == 240 and not bad,
             "%d answers in %.1f s, wrong: %s" % (done[0], time.time() - t0, bad[:3]))

    # a client that opens the port and says nothing
    h0, broken0 = health_of(plain), handshakes_broken(plain)
    silent = socket.create_connection((tls.host, tls.port), timeout=5)
    try:
        time.sleep(0.5)
        t1 = time.time()
        rc = clear.ask("GET", "/api/ws")
        clear_ms = (time.time() - t1) * 1000
        t1 = time.time()
        silent.settimeout(HANDSHAKE_LIMIT_S + 6)
        try:
            closed = silent.recv(64) == b""
        except OSError:
            closed = True
        held_s = time.time() - t1 + 0.5 + clear_ms / 1000
        ck.check("C3 a client that says nothing on port 443 is closed after the handshake limit",
                 closed and held_s <= HANDSHAKE_LIMIT_S + 3, "closed %s after %.1f s" % (closed, held_s))
        ck.check("C3 the server in clear answers meanwhile", rc is not None and rc.status == 200 and clear_ms < 2000,
                 "%.0f ms" % clear_ms)
    finally:
        silent.close()
    r = tls.ask("GET", "/api/ws")
    ck.check("C3 the HTTPS server answers after it", r is not None and r.status == 200, r)

    s = socket.create_connection((tls.host, tls.port), timeout=10)
    try:
        s.sendall(b"GET /api/status HTTP/1.1\r\nHost: wican.test\r\n\r\n")
        try:
            said = s.recv(256)
        except OSError:
            said = b""
        ck.check("C4 plain http spoken to port 443 gets no answer of a route", b"boot_count" not in said
                 and not said.startswith(b"HTTP/1.1 200"), said[:40])
    finally:
        s.close()
    r = tls.ask("GET", "/api/ws")
    ck.check("C4 the HTTPS server answers on", r is not None and r.status == 200, r)
    h1, broken1 = health_of(plain), handshakes_broken(plain)
    ck.check("C3, C4 the two handshakes that did not end are counted by the unit",
             broken0 is not None and broken1 == broken0 + 2, (broken0, broken1))
    ck.check("C3, C4 they are no E lines of this unit: the stacks' lines for them are left out, and counted",
             left_out(h0, h1, 2), counts(h0, h1))

    # a session the client resets: while idle, and in the middle of the page
    if not a.pi:
        ck.skip("C5 a session the client resets", "no --pi")
        return
    h0 = health_of(plain)
    idle = ws_client(a, "%s 443 /api/auth/state --http-take 4096 --read-s 1.5 --abrupt" % a.dut_ip)
    mid = ws_client(a, "%s 443 / --http-take 512 --read-s 0.3 --abrupt" % a.dut_ip)
    time.sleep(1)
    r = tls.ask("GET", "/api/ws")
    h1 = health_of(plain)
    ck.check("C5 a session the client resets, idle and in the middle of the page: the server answers on",
             idle.get("connected") is True and mid.get("connected") is True and r is not None and r.status == 200,
             {"idle": idle, "in the page": mid, "after": r and r.status})
    ck.check("C5 the two resets are no E lines of this unit (left out, counted)", left_out(h0, h1, 2), counts(h0, h1))


def leg_memory(dut, tls):
    print("== M: memory", flush=True)
    i0, p0 = memory(dut)
    socks = [tls.open() for _ in range(TLS_SESSIONS)]
    try:
        for s in socks:
            tls.ask("GET", "/api/ws", sock=s)
        i1, p1 = memory(dut)
    finally:
        for s in socks:
            s.close()
    time.sleep(2)
    i2, p2 = memory(dut)
    print("   idle: internal %d, external %d; with %d TLS sessions: internal %d (%+d, %+d each), "
          "external %d (%+d, %+d each); after: internal %d (%+d), external %d (%+d)" % (
              i0, p0, TLS_SESSIONS, i1, i1 - i0, (i1 - i0) // TLS_SESSIONS, p1, p1 - p0,
              (p1 - p0) // TLS_SESSIONS, i2, i2 - i0, p2, p2 - p0), flush=True)
    print("METRIC internal_free_idle_bytes=%d" % i0, flush=True)
    print("METRIC tls_session_internal_bytes=%d" % ((i0 - i1) // TLS_SESSIONS), flush=True)
    print("METRIC tls_session_external_bytes=%d" % ((p0 - p1) // TLS_SESSIONS), flush=True)
    ck.check("M1 four TLS sessions cost less than 8 KB of internal RAM", i0 - i1 < 8192, i0 - i1)
    ck.check("M1 the memory is given back when they end", abs(i2 - i0) < 2048 and abs(p2 - p0) < 16384,
             {"internal": i2 - i0, "external": p2 - p0})
    took = []
    for _ in range(30):
        t1 = time.time()
        s = tls.open()
        took.append(time.time() - t1)
        tls.ask("GET", "/api/auth/state", sock=s)
        s.close()
    time.sleep(2)
    i3, p3 = memory(dut)
    print("   30 handshakes: median %.0f ms, slowest %.0f ms" % (statistics.median(took) * 1000, max(took) * 1000),
          flush=True)
    print("METRIC tls_handshake_ms median=%.0f max=%.0f" % (statistics.median(took) * 1000, max(took) * 1000),
          flush=True)
    ck.check("M1 30 handshakes in a row leave nothing behind", abs(i3 - i0) < 2048 and abs(p3 - p0) < 16384,
             {"internal": i3 - i0, "external": p3 - p0})


def put_image(base, image, query=""):
    """POST an image to the upload route: (status, body, seconds)"""
    req = urllib.request.Request(base + "/api/ota/upload" + query, data=image, method="POST",
                                 headers={"Content-Type": "application/octet-stream"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=300,
                                    context=no_check() if base.startswith("https") else None) as r:
            code, text = r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode(errors="replace")
    except Exception as e:
        code, text = None, "%s: %s" % (type(e).__name__, e)
    return code, text, time.time() - t0


def image_elf_sha(image):
    """The ELF hash an image file names in its descriptor (esp_app_desc_t
    behind the image header and the first segment's header), as hex."""
    if len(image) < 32 + 176 or struct.unpack("<I", image[32:36])[0] != 0xABCD5432:
        return ""
    return image[32 + 144:32 + 176].hex()


def slot_of(plain):
    return (plain.get("/api/info") or {}).get("partition")


def leg_upload(a, dut, plain):
    """U1, U2: the largest transfer through TLS, with nothing installed. The
    image carries a digest that is not its own, so the unit takes every byte
    into the update session and refuses it at the end. The image's bytes,
    or None when there is no file."""
    print("== U: the firmware image over https", flush=True)
    if not a.image or not os.path.isfile(a.image):
        ck.skip("U the firmware image over https", "no image file (--image)")
        return None
    with open(a.image, "rb") as f:
        image = f.read()
    wrong = "?sha256=" + "ab" * 32
    h0, slot0 = plain.health(), slot_of(plain)
    code, text, secs = put_image(dut.base, image, wrong)
    c_code, c_text, c_secs = put_image(plain.base, image, wrong)
    print("METRIC firmware_upload_s https=%.1f clear=%.1f (%d bytes, refused for its digest at the end)"
          % (secs, c_secs, len(image)), flush=True)
    ck.check("U1 the image sent over https with a digest that is not its own is taken to its last byte "
             "and refused (400)", code == 400 and "sha256 mismatch" in text,
             "%s %s, %d bytes in %.1f s" % (code, text[:80], len(image), secs))
    ck.check("U1 the same in clear, for the comparison", c_code == 400 and "sha256 mismatch" in c_text,
             "%s %s, %.1f s" % (c_code, c_text[:80], c_secs))
    h1, ota = plain.health(), plain.get("/api/ota/status") or {}
    ck.check("U2 the unit is as it was: no update pending, the same slot, no restart",
             ota.get("state") in ("idle", "failed") and slot_of(plain) == slot0
             and h1["boot_count"] == h0["boot_count"],
             {"ota": ota.get("state"), "slot": (slot0, slot_of(plain)),
              "boot_count": (h0["boot_count"], h1["boot_count"])})
    return image


def stalled_upload(link, other, head, first):
    """An upload on @p link that stops after its head and the first bytes of
    its body, and one request on @p other, the other server, right behind
    it. (the seconds until that request is answered, its reply; what the
    upload's own connection was told, whether the unit closed it)"""
    up, ask = link.open(), other.open()
    try:
        up.sendall(head + first)
        time.sleep(1.0)                 # the handler has read what came and waits for more
        t0 = time.time()
        ask.settimeout(SILENT_S + 60)
        r = other.ask("GET", "/api/info", sock=ask)
        waited = time.time() - t0
        up.settimeout(20)
        told = read_reply(up)
        closed = False
        try:
            closed = up.recv(1) == b""
        except TimeoutError:
            pass
        except OSError:
            closed = True               # reset, or the TLS session ended without its last record
        return waited, r, told, closed
    finally:
        up.close()
        ask.close()


def paused_upload(link, head, body, at):
    """An upload on @p link whose client pauses for PAUSE_S after @p at bytes
    of its body and then sends the rest. The reply, None for none."""
    up = link.open()
    try:
        up.sendall(head + body[:at])
        time.sleep(PAUSE_S)
        up.sendall(body[at:])
        up.settimeout(30)
        return read_reply(up)
    except OSError:
        return None                     # the unit had closed the connection in the pause
    finally:
        up.close()


def leg_stalled_uploads(clear, tls, plain, image):
    """T: the three bodies that are read in pieces (a file's raw body, a
    form, a firmware image), each stopped by its client in the middle."""
    print("== T: a client that stops in the middle of an upload", flush=True)
    folder = "/sd" if isinstance(plain.get("/api/fs/list?path=/sd"), dict) else "/data"
    path = folder + "/" + STALL_NAME
    total, part = 200000, b"\x5a" * 60000
    head = "POST /api/fs/upload?path=%s HTTP/1.1\r\nHost: wican.test\r\nContent-Type: %%s\r\nContent-Length: %d\r\n\r\n" \
        % (path, total)
    form = (b"--hsbench\r\nContent-Disposition: form-data; name=\"file\"; filename=\"" + STALL_NAME.encode()
            + b"\"\r\nContent-Type: application/octet-stream\r\n\r\n")
    cases = [("T1 a file's body over https, the server in clear behind it", tls, clear,
              (head % "application/octet-stream").encode(), part),
             ("T2 a file as a form in clear, the HTTPS server behind it", clear, tls,
              (head % "multipart/form-data; boundary=hsbench").encode(), form + part)]
    if image:
        cases.append(("T3 a firmware image over https, the server in clear behind it", tls, clear,
                      ("POST /api/ota/upload HTTP/1.1\r\nHost: wican.test\r\nContent-Type: application/octet-stream\r\n"
                       "Content-Length: %d\r\n\r\n" % len(image)).encode(), image[:60000]))
    else:
        ck.skip("T3 a firmware image that stops in the middle", "no image file (--image)")
    for name, link, other, hd, first in cases:
        waited, r, told, closed = stalled_upload(link, other, hd, first)
        ck.check("%s: answered once the client was silent for %d s" % (name, SILENT_S),
                 r is not None and r.status == 200 and SILENT_S - 6 <= waited <= SILENT_S + 15,
                 "%s after %.0f s" % (r.status if r is not None else "no answer", waited))
        ck.check("%s: the upload is answered 400 and its connection closed" % name.split(",")[0],
                 told is not None and told.status == 400 and closed, "%s, closed: %s" % (told, closed))
        time.sleep(2)
    names = [e.get("name") for e in (plain.get("/api/fs/list?path=" + folder) or {}).get("entries", [])]
    ota = plain.get("/api/ota/status") or {}
    ck.check("T4 no part of the file is kept, no update is pending", STALL_NAME not in names
             and ota.get("state") in ("idle", "failed"), {"in " + folder: STALL_NAME in names, "ota": ota.get("state")})
    # T5: a client that is only slow
    data = bytes(range(256)) * 400
    slow = folder + "/" + SLOW_NAME
    as_form = (b"--hsbench\r\nContent-Disposition: form-data; name=\"file\"; filename=\"" + SLOW_NAME.encode()
               + b"\"\r\nContent-Type: application/octet-stream\r\n\r\n" + data + b"\r\n--hsbench--\r\n")
    kinds = (("a file's body", "application/octet-stream", data),
             ("a file as a form", "multipart/form-data; boundary=hsbench", as_form))
    for where, link in (("over https", tls), ("in clear", clear)):
        for kind, ctype, body in kinds:
            hd = ("POST /api/fs/upload?path=%s HTTP/1.1\r\nHost: wican.test\r\nContent-Type: %s\r\n"
                  "Content-Length: %d\r\n\r\n" % (slow, ctype, len(body))).encode()
            r = paused_upload(link, hd, body, 40000)
            kept = [e.get("size") for e in (plain.get("/api/fs/list?path=" + folder) or {}).get("entries", [])
                    if e.get("name") == SLOW_NAME]
            ck.check("T5 %s %s whose sender pauses for %d s in the middle is waited for: the file arrives whole"
                     % (kind, where, PAUSE_S), r is not None and r.status == 200 and kept == [len(data)],
                     "%s, %s of %d bytes kept" % (r.status if r is not None else "no answer", kept, len(data)))
            plain.api("/api/fs/file?path=" + urllib.parse.quote(slow), "DELETE")
            time.sleep(1)
    # T6: the server's own read of a request's head
    for where, link in (("over https", tls), ("in clear", clear)):
        half = link.open()
        try:
            half.sendall(b"GET /api/info HTTP/1.1\r\nHost: wican.test\r\n")
            half.settimeout(15)
            t0 = time.time()
            r = read_reply(half)
            ck.check("T6 a request whose head stops in the middle is answered 408 %s" % where,
                     r is not None and r.status == 408,
                     "%s after %.0f s" % (r.status if r is not None else "no answer", time.time() - t0))
        finally:
            half.close()
        time.sleep(1)


def console_e_lines(path, skip=0):
    """The E lines in the capture of the unit's console behind its first
    @p skip lines, and how many lines it holds: (lines, count). (None, 0)
    without a capture."""
    if not path or not os.path.isfile(path):
        return None, 0
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    return [ln.strip()[:150] for ln in lines[skip:] if " E (" in ln], len(lines)


def leg_restart_under_clients(a, tls, plain, st):
    """X1: the unit takes its network down under open sessions of its HTTPS
    server. True when the unit restarted for it."""
    print("== X: a restart while clients hold the HTTPS server", flush=True)
    _, seen = console_e_lines(a.console)
    if not seen or not a.pi:
        ck.skip("X1 a restart while clients hold the HTTPS server",
                "no capture of the unit's console (--console)" if a.pi else "no Pi")
        return False
    idle = [tls.open() for _ in range(2)]
    for sock in idle:
        tls.ask("GET", "/api/info", sock=sock)
    errors = plain.health()["log_errors"]
    reader = threading.Thread(target=pi, args=(a, "python3 /tmp/https_stalled_reader.py %s 26" % a.dut_ip, 60),
                              daemon=True)
    reader.start()
    time.sleep(7)                       # two of its clients are in, the HTTPS task is in a write
    try:
        # in clear: it waits for the request the HTTPS task is held in, and
        # the next client that reads nothing is served behind it
        plain.api("/api/restart", "POST", {}, timeout=25)
    finally:
        for sock in idle:
            sock.close()
    st.woke("a restart while clients hold the HTTPS server", errors)
    time.sleep(6)
    if not plain.wait_up():
        raise RuntimeError("the unit did not come back from the restart under clients")
    reader.join(timeout=40)
    time.sleep(3)
    new, _ = console_e_lines(a.console, seen)
    ck.check("X1 the unit takes its network down under two idle sessions, a write that cannot go on and "
             "clients waiting to be taken in, and writes no E line for it", not new,
             "%d: %s" % (len(new), "; ".join(new[:4])))
    return True


def leg_install(image, dut, plain, tls, st, fp0):
    """U3: the image installed over https, and ONLY the build the unit
    already runs (the stage must not change the firmware under test). True
    when the unit restarted for it."""
    on_unit = (plain.get("/api/restart/history") or {}).get("elf_sha") or ""
    in_file = image_elf_sha(image)
    if not on_unit or not in_file.startswith(on_unit):
        ck.skip("U3 the image installed over https",
                "the image file is not the build on the unit (the file %s, the unit %s): nothing is installed"
                % (in_file[:16] or "no descriptor", on_unit or "unknown"))
        return False
    slot0, errors = slot_of(plain), plain.health()["log_errors"]
    code, text, secs = put_image(dut.base, image)
    took = code == 200 and '"reboot":true' in text.replace(" ", "")
    ck.check("U3 the unit's own build sent over https is taken, and a restart announced", took,
             "%s %s, %.1f s" % (code, text[:100], secs))
    if not took:
        return False
    st.woke("the firmware image installed over https", errors)
    time.sleep(6)
    if not plain.wait_up():
        raise RuntimeError("the unit did not come back behind the upload")
    time.sleep(3)
    after = (plain.get("/api/restart/history") or {}).get("elf_sha")
    fp, _, _, _ = fingerprint_of(tls)
    ck.check("U3 it runs the same build from the other slot, and the certificate is the same",
             slot_of(plain) not in (None, slot0) and after == on_unit and fp == fp0,
             {"slot": (slot0, slot_of(plain)), "build": (on_unit, after), "certificate": fp == fp0})
    return True


def leg_ws_console(a, plain):
    print("== W1: a WebSocket over wss", flush=True)
    if not a.pi:
        ck.skip("W1 a WebSocket over wss", "no --pi")
        return
    over = ws_client(a, "%s 443 /ws/cli --read-s 4 --send 'version\\n'" % a.dut_ip)
    in_clear = ws_client(a, "%s 80 /ws/cli --plain --read-s 4 --send 'version\\n'" % a.dut_ip)
    ck.check("W1 the handshake over wss is accepted on TLS 1.3 or 1.2", over.get("connected") is True
             and over.get("tls") in ("TLSv1.3", "TLSv1.2"), over)
    ck.check("W1 a console command is answered over wss with the bytes it has in clear",
             (over.get("bytes") or 0) > 40 and over.get("bytes") == in_clear.get("bytes"),
             {"wss": (over.get("frames"), over.get("bytes")), "ws": (in_clear.get("frames"), in_clear.get("bytes"))})
    ck.check("W1 the unit answers a client's close frame with one of its own, over wss and in clear",
             over.get("close_echo") is True and in_clear.get("close_echo") is True,
             {"wss": (over.get("close_echo"), over.get("after_close")),
              "ws": (in_clear.get("close_echo"), in_clear.get("after_close"))})
    h0 = health_of(plain)
    torn = ws_client(a, "%s 443 /ws/cli --read-s 2 --abrupt" % a.dut_ip)
    time.sleep(1)
    h1, left = health_of(plain), ws_stats(plain, "ws_cli").get("clients")
    ck.check("W1 a wss client that is torn away while nothing flows is forgotten",
             torn.get("connected") is True and left == 0, {"connected": torn.get("connected"), "clients": left})
    ck.check("W1 it is no E line of this unit (left out, counted)", left_out(h0, h1, 1), counts(h0, h1))


# ---- the legs after the restart: a password, plain http sent on --------------

def leg_redirect(a, clear, tls, auth):
    print("== P: plain http from the home network is sent on", flush=True)
    r = clear.ask("GET", "/api/status?x=1", host="wican.test:8080")
    ck.check("P1 a GET in clear is 307 with the https address of its Host (the port dropped, the query kept)",
             r is not None and r.status == 307 and r.headers.get("location") == "https://wican.test/api/status?x=1",
             r and (r.status, r.headers.get("location")))
    ck.check("P1 nothing of it was judged: no password prompt, no data", r is not None
             and "www-authenticate" not in r.headers and b"boot_count" not in r.body
             and "https" in r.json().get("error", ""), r and r.body[:90])
    r = clear.ask("GET", "/", host="10.42.1.41")
    ck.check("P1 the page in clear is sent on as well", r is not None and r.status == 307
             and r.headers.get("location") == "https://10.42.1.41/", r and (r.status, r.headers.get("location")))

    s = clear.open()
    try:
        r = clear.ask("POST", "/api/auth/login", b'{"password":"wrong-password"}', sock=s)
        r2 = clear.ask("GET", "/api/auth/state", sock=s)
        ck.check("P2 a POST in clear is 307 too, and no password was judged",
                 r is not None and r.status == 307 and r.headers.get("location") == "https://wican.test/api/auth/login"
                 and b"wrong" not in r.body, r and (r.status, r.body[:60]))
        ck.check("P2 its body is not read as a request: the next request on the session gets its own answer",
                 r2 is not None and r2.status == 307
                 and r2.headers.get("location") == "https://wican.test/api/auth/state", r2)
    finally:
        s.close()
    st = tls.ask("GET", "/api/auth/state").json()
    ck.check("P2 the wrong password in clear counted for nothing", st.get("retry_after") == 0, st.get("retry_after"))

    r = clear.ask("GET", "/api/status", host=None, http10=True)
    ck.check("P3 a request without a Host header is 403 with the reason, not a redirect",
             r is not None and r.status == 403 and "location" not in r.headers
             and "https only" in r.json().get("error", ""), r)
    r = clear.ask("GET", "/api/status", host="wican.test/evil")
    ck.check("P3 a Host that is no host is 403 as well", r is not None and r.status == 403
             and "location" not in r.headers, r)

    r = clear.ask("GET", "/ws/cli", headers={"Upgrade": "websocket", "Connection": "Upgrade",
                                              "Sec-WebSocket-Key": base64.b64encode(os.urandom(16)).decode(),
                                              "Sec-WebSocket-Version": "13"})
    ck.check("P4 a WebSocket handshake in clear is 307 and no WebSocket", r is not None and r.status == 307
             and r.headers.get("location") == "https://wican.test/ws/cli", r and (r.status, r.headers.get("location")))

    r = tls.ask("GET", "/api/status", headers={"Authorization": auth})
    r2 = tls.ask("GET", "/")
    ck.check("P5 over https the routes and the page are served", r is not None and r.status == 200
             and "boot_count" in r.json() and r2 is not None and r2.status == 200, (r and r.status, r2 and r2.status))


def leg_own_ap(a, dut):
    print("== P6: the unit's own access point", flush=True)
    if a.no_ap or not a.pi:
        ck.skip("P6 the unit's own access point", "--no-ap" if a.no_ap else "no --pi")
        return
    wifi = dut.settings("wifi_manager")
    info = dut.get("/api/info") or {}
    ap_ip = wifi.get("ap_ip") or "192.168.0.10"
    ssid = wifi.get("ap_ssid") or ("WiCAN_%s" % info.get("device_id"))
    # the access point's password as the unit holds it: read from the unit's
    # own export, handed to the Pi as an argument and printed nowhere
    try:
        exp = dut.api("/api/settings/backup")
        psk = (((exp.get("components") or {}).get("wifi_manager") or {}).get("data") or {}).get("ap_password") or ""
    except Exception:
        psk = ""
    if not (dut.get("/api/wifi/status") or {}).get("ap_started") or not psk:
        ck.skip("P6 the unit's own access point", "the access point is off, or its password could not be read")
        return
    rc, out = pi(a, "bash /tmp/dut_ap_join.sh up '%s' '%s' %s"
                 % (ssid, psk.replace("'", "'\\''"), a.join_ifname), timeout=260)
    try:
        if rc != 0 or ("gateway " + ap_ip) not in out:
            ck.skip("P6 the unit's own access point", "the Pi did not join %s on %s: %s"
                    % (ssid, a.join_ifname, out.strip()[-120:]))
            return
        curl = "curl -s -m 10 -o /dev/null -w '%%{http_code} %%{redirect_url}' --interface %s " % a.join_ifname
        _, state = pi(a, curl + "http://%s/api/auth/state" % ap_ip)
        _, route = pi(a, curl + "http://%s/api/status" % ap_ip)
        ck.check("P6 on its own access point the unit answers in clear whatever the setting says",
                 state.strip() == "200", state.strip())
        ck.check("P6 a route is judged there (401: the password), not sent on", route.strip() == "401", route.strip())
        _, tls_state = pi(a, "curl -s -m 10 --cacert /tmp/https_bench_cert.pem --interface %s "
                             "https://%s/api/auth/state" % (a.join_ifname, ap_ip))
        ck.check("P6 HTTPS answers there too, and the access point's address is a name of the certificate",
                 '"secure":true' in tls_state, tls_state.strip()[:80])
    finally:
        pi(a, "bash /tmp/dut_ap_join.sh down %s" % a.join_ifname, timeout=60)


def leg_login(tls, auth):
    print("== A: the password over https", flush=True)
    r = tls.ask("POST", "/api/auth/login", json.dumps({"password": BENCH_PW}).encode(), headers={"X-WiCAN-Page": "1"})
    setc = (r.headers.get("set-cookie") or "") if r is not None else ""
    m = TLS_COOKIE.search(setc)
    ck.check("A1 a login over https sets wican_session_tls with Secure, HttpOnly and SameSite=Strict",
             r is not None and r.status == 200 and m is not None and "; Secure" in setc and "HttpOnly" in setc
             and "SameSite=Strict" in setc and "Path=/" in setc and "wican_session=" not in setc,
             re.sub(r"=[0-9a-f]{32}", "=<32 hex>", setc))
    if m:
        cookie = m.group(1)
        ok = tls.ask("GET", "/api/status", headers={"Cookie": "wican_session_tls=" + cookie})
        how = tls.ask("GET", "/api/auth/state", headers={"Cookie": "wican_session_tls=" + cookie}).json()
        off = cookie[:-1] + ("0" if cookie[-1] != "0" else "1")
        bad = tls.ask("GET", "/api/status", headers={"Cookie": "wican_session_tls=" + off})
        ck.check("A1 the cookie opens a route over https and the state says session; one digit changed is 401",
                 ok is not None and ok.status == 200 and how.get("how") == "session"
                 and bad is not None and bad.status == 401, (ok and ok.status, how.get("how"), bad and bad.status))
        out = tls.ask("POST", "/api/auth/logout", b"{}", headers={"Cookie": "wican_session_tls=" + cookie})
        gone = tls.ask("GET", "/api/status", headers={"Cookie": "wican_session_tls=" + cookie})
        ck.check("A1 a logout ends it", out is not None and out.status == 200 and gone is not None
                 and gone.status == 401, (out and out.status, gone and gone.status))
    r0 = tls.ask("GET", "/api/status")
    r1 = tls.ask("GET", "/api/status", headers={"Authorization": auth})
    r2 = tls.ask("GET", "/api/status", headers={"Authorization": basic("not-the-password")})
    ck.check("A2 over https: nothing is 401, Basic is 200, a wrong password is 401",
             (r0 and r0.status, r1 and r1.status, r2 and r2.status) == (401, 200, 401),
             (r0 and r0.status, r1 and r1.status, r2 and r2.status))


def leg_ws_stream(a, dut, tls, clear, auth):
    print("== W2, W3: the log's lines over wss", flush=True)
    if not a.pi:
        ck.skip("W2, W3 the log over wss", "no --pi")
        return
    hdr = " --basic '%s'" % BENCH_PW

    def emit(n, gap):
        ws_client(a, "%s 443 /ws/cli --read-s %d --send 'logsinks emit %d %d\\n'%s"
                  % (a.dut_ip, int(n * gap / 1000) + 4, n, gap, hdr), timeout=n * gap / 1000 + 40)

    s0 = ws_stats(dut, "ws_log")
    res = ws_client(a, "%s 443 /ws/log --read-s 18%s" % (a.dut_ip, hdr), connected=lambda: emit(300, 10))
    s1 = ws_stats(dut, "ws_log")
    ck.check("W2 300 numbered lines arrive over wss in order, none missing",
             res.get("connected") is True and res.get("numbered") == 300 and res.get("first") == 1
             and res.get("last") == 300 and res.get("gaps") == 0
             and (s1.get("tx_drops") or 0) == (s0.get("tx_drops") or 0),
             {k: res.get(k) for k in ("numbered", "first", "last", "gaps", "frames", "error")})
    ck.check("W2 with a password set, the client's close frame is answered with a close frame (no HTTP answer in the "
             "stream)", res.get("close_echo") is True, (res.get("close_echo"), res.get("after_close")))

    # a client that stops reading, while lines keep coming. The lines end
    # (8 s) before the unit gives the client up (about 12 s): the log's ring
    # holds 16 KB, and the line that says so must still be in it afterwards
    seen = {}

    def meanwhile():
        th = threading.Thread(target=emit, args=(4000, 2), daemon=True)
        th.start()
        time.sleep(5)
        t1 = time.time()
        r = tls.ask("GET", "/api/ws", headers={"Authorization": auth})
        seen["https_ms"] = (time.time() - t1) * 1000
        seen["https"] = r.status if r is not None else None
        t1 = time.time()
        r = clear.ask("GET", "/api/ws")
        seen["clear_ms"] = (time.time() - t1) * 1000
        seen["clear"] = r.status if r is not None else None
        seen["clients"] = ws_stats(dut, "ws_log").get("clients")

    res = ws_client(a, "%s 443 /ws/log --read-s 2 --stall-s 22%s" % (a.dut_ip, hdr), connected=meanwhile, timeout=90)
    time.sleep(1)
    s2 = ws_stats(dut, "ws_log")
    ck.check("W3 while a wss client does not read, the HTTPS server and the server in clear answer",
             seen.get("https") == 200 and seen.get("clear") == 307 and seen.get("https_ms", 9e9) < 3000
             and seen.get("clear_ms", 9e9) < 3000, {k: (round(v) if isinstance(v, float) else v) for k, v in seen.items()})
    ck.check("W3 the client is closed once it took nothing for %d s" % STALL_CLOSE_S,
             res.get("closed") is True and s2.get("clients") == 0, {k: res.get(k) for k in ("closed", "pending", "error")})
    ck.check("W3 the frames it missed are counted", (s2.get("tx_drops") or 0) > (s1.get("tx_drops") or 0),
             (s1.get("tx_drops"), s2.get("tx_drops")))
    said = dut.ring_count("ws_log: client dropped (took no data for")
    ck.check("W3 the log says that the client was dropped, and why", said >= 1, said)

    # a client that is torn away (its connection reset) while lines flow
    h0 = health_of(dut)
    flow = threading.Thread(target=emit, args=(1500, 2), daemon=True)
    res = ws_client(a, "%s 443 /ws/log --read-s 2 --abrupt%s" % (a.dut_ip, hdr), connected=flow.start)
    flow.join(timeout=40)
    time.sleep(1)
    r = tls.ask("GET", "/api/ws", headers={"Authorization": auth})
    s3, h1 = ws_stats(dut, "ws_log"), health_of(dut)
    ck.check("W4 a wss client that is torn away while lines flow is forgotten, and the server answers on",
             res.get("connected") is True and (res.get("numbered") or 0) > 100 and s3.get("clients") == 0
             and r is not None and r.status == 200,
             {"numbered": res.get("numbered"), "clients": s3.get("clients"), "https": r and r.status})
    ck.check("W4 it is no E line of this unit (left out, counted)", left_out(h0, h1, 1), counts(h0, h1))


# ---- the run -----------------------------------------------------------------

def restore_only(dut):
    """the unit open and on its defaults again, whatever a run left"""
    for pw in (None, BENCH_PW):
        dut.auth = basic(pw) if pw else None
        try:
            state = dut.api("/api/auth/state")
            dut.api("/api/status")
            break
        except Exception:
            state = None
    if state is None:
        print("HTTPS FAIL: the unit does not answer over https, or asks for a password that is not this bench's")
        return 1
    if state.get("password_set"):
        dut.api("/api/auth/password", "POST", {"new": "", "current": BENCH_PW})
        dut.auth = None
    s = dut.settings("http_server_manager")
    if s.get("auth_enabled") or s.get("plain_http") != "serve":
        s.update({"auth_enabled": False, "plain_http": "serve"})
        dut.api("/api/settings/http_server_manager", "PUT", s)
        dut.api("/api/settings/submit", "POST")
        time.sleep(6)
        dut.wait_up()
    print("restored: no password, auth_enabled off, plain_http serve (log_sinks.ws_enabled is not touched)")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081", help="host:port of the server in clear (a tunnel)")
    ap.add_argument("--tls", default="localhost:18443", help="host:port of the HTTPS server (a tunnel)")
    ap.add_argument("--dut-ip", required=True, help="the unit's address on its home network, as the Pi sees it")
    ap.add_argument("--pi", default="rpi001", help="the Pi (ssh): '' to skip the legs that run a command there")
    ap.add_argument("--join-ifname", default="wtest1", help="the Pi radio that joins the unit's own access point")
    ap.add_argument("--no-ap", action="store_true", help="skip the leg on the unit's own access point")
    ap.add_argument("--image", default="", help="the firmware image of the build the unit runs "
                    "(build/wican-fw_obd_pro.bin): without it the upload legs are skipped")
    ap.add_argument("--console", default="", help="the capture of the unit's serial console of this run, "
                    "written while it runs: the E lines the unit writes while it goes down are seen there only")
    ap.add_argument("--only", default="", help="of the legs before the restart with the password, run these "
                    "alone (T, X): to try a change. The verdict then says so")
    ap.add_argument("--restore-only", action="store_true")
    a = ap.parse_args()
    only = {x for x in a.only.upper().split(",") if x}

    clear, tls, dut, plain = Link(a.dut), Link(a.tls, tls=True), TlsDut(a.tls), Dut(a.dut)
    if a.restore_only:
        return restore_only(dut)

    h = plain.health(wait_s=30)
    if h["boot_count"] is None:
        print("HTTPS FAIL: the unit does not answer at %s" % a.dut)
        return 1
    try:
        dut.api("/api/status")
    except Exception as e:
        print("HTTPS FAIL: the unit does not answer over https at %s (%s: %s)" % (a.tls, type(e).__name__, e))
        return 1
    print("== https bench: unit %s, firmware %s, boot %s, E lines %s ==" % (
        a.dut_ip, h["version"], h["boot_count"], h["log_errors"]), flush=True)
    if a.pi:
        # this run's own copies: the Pi's checkout may be an older one
        subprocess.run(["scp", "-q", WS_CLIENT, STALLED_READER, AP_JOIN, a.pi + ":/tmp/"], check=True, timeout=30)

    st = Staged(dut, ("http_server_manager", "log_sinks"), "HTTPS")
    found = st.found["http_server_manager"]
    print("as found: %s, log_sinks.ws_enabled %s" % (found, st.found["log_sinks"].get("ws_enabled")), flush=True)
    if found.get("auth_enabled") or found.get("plain_http") != "serve" or found.get("https") is False \
            or (dut.api("/api/auth/state") or {}).get("password_set"):
        print("HTTPS FAIL: the bench wants the unit open, HTTPS on and plain http answered (as found: %s)" % found)
        return 1

    auth = basic(BENCH_PW)
    fp0 = None
    el = ELines(dut)
    if only:
        # the legs named, the unit as found behind them, and no PASS
        try:
            fp0, _, _, _ = fingerprint_of(tls)
            image = None
            if a.image and os.path.isfile(a.image):
                with open(a.image, "rb") as f:
                    image = f.read()
            if "T" in only:
                leg_stalled_uploads(clear, tls, plain, image)
                el.leg("T")
            if "X" in only and leg_restart_under_clients(a, tls, plain, st):
                el.restarted()
        finally:
            st.restore(ck)
        ck.check("the legs %s alone: not the stage" % ", ".join(sorted(only)), False, "run it without --only")
        return ck.finish()
    try:
        fp0, _ = leg_state_and_handshake(a, clear, tls)
        el.leg("S, H")
        leg_routes(clear, tls)
        el.leg("R")
        leg_sessions(a, clear, tls, plain)
        el.leg("C")
        leg_ws_console(a, plain)
        el.leg("W1")
        plain.settled(45)
        # read in clear: a read over https would be a fifth TLS session
        leg_memory(plain, tls)
        el.leg("M1")
        image = leg_upload(a, dut, plain)
        el.leg("U1, U2")
        leg_stalled_uploads(clear, tls, plain, image)
        el.leg("T")
        deep = deep_over_https(dut)
        ck.check("M2 the handlers that go deepest are answered over https",
                 all(v == "answered" for v in deep.values()), deep)
        leg_stack(plain, "after the routes, the sessions, the load, the handshakes, the firmware image "
                         "and the deepest handlers", plain)
        el.leg("M2")
        if image and leg_install(image, dut, plain, tls, st, fp0):
            el.restarted()
        if leg_restart_under_clients(a, tls, plain, st):
            el.restarted()

        hs = st.copy("http_server_manager")
        hs.update({"auth_enabled": True, "plain_http": "redirect"})
        ls = st.copy("log_sinks")
        ls["ws_enabled"] = True
        st.submit({"http_server_manager": hs, "log_sinks": ls},
                  "the password asked for, plain http sent on to https, the log's WebSocket sink")
        r = tls.ask("POST", "/api/auth/password", json.dumps({"new": BENCH_PW}).encode())
        dut.auth = auth
        if r is None or r.status != 200:
            raise RuntimeError("the bench's password was not taken: %s" % r)
        el.restarted()

        fp1, _, _, _ = fingerprint_of(tls)
        ck.check("K1 the certificate is the same after the restart", fp1 == fp0, fp1)
        leg_redirect(a, clear, tls, auth)
        el.leg("K, P1 to P5")
        leg_own_ap(a, dut)
        el.leg("P6")
        leg_login(tls, auth)
        el.leg("A")
        dut.settled(30)
        leg_ws_stream(a, dut, tls, clear, auth)
        leg_stack(dut, "after the logins and the log's lines over wss")
        el.leg("W2 to W4")
    finally:
        print("== Z: the unit as found", flush=True)
        try:
            if (dut.api("/api/auth/state") or {}).get("password_set"):
                dut.auth = auth
                dut.api("/api/auth/password", "POST", {"new": "", "current": BENCH_PW})
            dut.auth = None
            st.restore(ck)
            state = clear.ask("GET", "/api/auth/state").json()
            ck.check("Z1 no password is stored and none is asked for, in clear again",
                     state.get("password_set") is False and state.get("required") is False
                     and (state.get("https") or {}).get("plain_http") == "serve", state)
            fp2, _, _, _ = fingerprint_of(tls)
            ck.check("Z2 the certificate is still the one of the start", fp2 == fp0, fp2)
            e_lines, seen = console_e_lines(a.console)
            if e_lines is None:
                ck.skip("Z3 no E line on the unit's console in the whole run", "no capture (--console)")
            else:
                ck.check("Z3 no E line on the unit's console in the whole run (%d lines read)" % seen,
                         not e_lines, "%d: %s" % (len(e_lines), "; ".join(e_lines[:4])))
        except Exception as e:
            ck.check("Z the unit as found", False, "%s: %s (python https_bench.py --restore-only)" % (type(e).__name__, e))
    return ck.finish()


if __name__ == "__main__":
    sys.exit(main())
