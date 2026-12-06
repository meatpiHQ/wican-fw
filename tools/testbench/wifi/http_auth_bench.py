#!/usr/bin/env python3
"""The admin password on the web server and on a WebSocket -> HTTP AUTH PASS.

With `http_server_manager.auth_enabled` on and a password stored, every
request and every WebSocket handshake must show that it may pass. The
password is no setting (since 2026-12-04, the EU cybersecurity list's items
E1, A3, A4): the device keeps a salted hash, a new password is set with
`POST /api/auth/password` and holds at once, the page logs in once and gets
a session cookie, wrong passwords are slowed down per client address, and a
request another site's page made is refused. This bench switches the gate
on, sets a password of its own, checks all of it and leaves the unit as
found:

  P1  as found: no password is asked for and none is stored (the state route)
  P2  "Require a password" on with no password stored: the device stays
      open and says so in one W line at boot
  P3  a password that breaks the rule is refused (7 characters, a control
      character, no `new`) and none is stored
  P4  a password is set by the route: 200, and it holds at once, without a
      restart (the next request without it is 401)
  P5  the password is no setting: the settings have the switch and no
      password (since 2026-12-05 also `https` and `plain_http`), and a
      settings document that brings a password is refused with the route
  A1  a request without the password is answered 401 with the Basic prompt;
      the page's own request (X-WiCAN-Page) gets no Basic prompt
  A2  with `Authorization: Basic` (any user name) or Bearer it is 200
  A3  the cookie `wican_auth` of the first design is not read any more
  A4  a wrong password is 401
  A5  without a login: the page itself and the state route are served, a
      path that is no file of the page is not
  W1  a WebSocket handshake without the password is refused with the 401 a
      route gives (since 2026-12-04; before, the connection was closed
      without an answer), and its challenge is Bearer, not Basic
  W2  a WebSocket session opened WITH the password stays a WebSocket: the
      frames the client sends afterwards are answered with frames, and no
      HTTP text ever arrives in the stream
  W3  the session's end: the client's close frame is answered with a close
      frame, and no HTTP text arrives in the stream then either
  S1  a login with a wrong password is 401 and sets no cookie; with the
      right one it is 200 and sets `wican_session` (32 hex digits; Path=/,
      HttpOnly, SameSite=Strict)
  S2  the cookie opens a route and the state says "session"; one digit
      changed is 401
  S3  a WebSocket handshake with the cookie is accepted
  S4  a logout ends the login it is asked with, and no other
  X1  a change with another site's Origin is refused with 403, before the
      password is looked at; with this host's Origin, and with none, it passes
  X2  a route asked for with Sec-Fetch-Site cross-site or same-site is 403,
      same-origin and none pass; the page itself may be opened from anywhere
  X3  behind a reverse proxy: the first X-Forwarded-Host stands for the
      Host, and the browser's own same-origin passes where the names differ
  X4  a WebSocket handshake with another site's Origin is refused, with
      this host's it is accepted
  T1  an app token (GitHub issue #1106, 2026-11-29): `POST /api/auth/token`
      with the password hands out `wct_` + 32 hex digits, and the token is
      accepted as Bearer and as the Basic password; a token with one digit
      changed is 401; a token cannot log in
  T2  the list (`GET /api/auth/tokens`, asked with the token) has the name,
      its creation time and its uses, and no secret
  T3  a token cannot create tokens (403), nobody can without a secret
      (401), a name that is none is refused (400); a login can
  T4  the same name again gets a new token and the old one stops working
  T5  a WebSocket handshake with the token is accepted
  T6  a restart asked for with the token: the token and the password hold
      after it, a login from before it does not
  T7  eight names are taken, the ninth is refused with 507
  T8  a token revokes itself and nothing else (403), an unknown name is 404
  D1  three wrong passwords in a row are judged at once (401 each)
  D2  from then on the address has to wait, longer every time; during the
      wait no password is judged, the right one included (429 with
      Retry-After), on a route and on the login alike
  D3  a login and an app token are not held up by the wait
  D4  the wait over, the right password is 200 and the count starts anew
  D5  a token that is none is 401 and counts for nothing
  C1  the password is changed by the route: a token cannot (403), a wrong
      current password cannot (403), a new one that breaks the rule cannot
      (400)
  C2  the right current password changes it at once, without a restart:
      the old one is 401, the new one 200, every app token is revoked, every
      other login ends, the login that changed it stays
  C3  the log says who changed it, and no password is in the log
  R   the password removed, the switch off, the settings as found, only the
      planned restarts, no new E line, no token left and none handed out
      (409)

W2 is why the bench exists (2026-11-18): the password check ran again for
every data frame of an open session, found no HTTP headers on a frame, and
wrote `HTTP/1.1 401 Unauthorized` into the WebSocket stream. W3 is the rest
of it (2026-12-05): the same happened to a session's last frame, the close
frame, because the server counts a session as "no WebSocket" from the moment
that frame arrives; the client got the 401 text where it waited for the
answer to its close frame.

If the bench dies with the password still on, the unit asks for it: the
password is the constant BENCH_PW below (BENCH_PW2 after C2; any user
name), and `--restore-only` removes it and switches the gate off (it tries
both).

  python http_auth_bench.py --dut localhost:18081 [--restore-only]
Expected final line: HTTP AUTH PASS
"""
import argparse
import base64
import gzip
import json
import os
import re
import socket
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BENCH_PW = "bench-auth-2026"
BENCH_PW2 = "bench-auth-2026-b"     # the password C2 changes to
WS_PATH = "/ws/obd"
TOKEN_RE = re.compile(r"^wct_[0-9a-f]{32}$")
SESSION_RE = re.compile(r"wican_session=([0-9a-f]{32})(;|$)")
TOKEN_CAP = 8
ODD_NAME = "bench #8 & co"          # a name the query string must encode
EVIL = "http://evil.example"
PAGE = {"X-WiCAN-Page": "1"}

fails = []
passes = []


def check(name, ok, detail=""):
    print(("PASS: " if ok else "FAIL: ") + name + ("  [" + str(detail) + "]" if detail != "" else ""), flush=True)
    (passes if ok else fails).append(name)
    return ok


def basic(pw, user="bench"):
    return "Basic " + base64.b64encode(("%s:%s" % (user, pw)).encode()).decode()


def bearer(secret):
    return {"Authorization": "Bearer " + secret}


def cookie(session):
    return {"Cookie": "theme=dark; wican_session=" + session}


def jbody(text):
    try:
        got = json.loads(text)
        return got if isinstance(got, dict) else {}
    except ValueError:
        return {}


class Dut:
    def __init__(self, base):
        self.host, self.port = base.split(":")[0], int(base.split(":")[1]) if ":" in base else 80
        self.base = "http://" + base          # also the Origin of a page of this host

    def req(self, path, method="GET", body=None, headers=None, timeout=15):
        """(status, headers, text); the status of a refusal too"""
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":     # the page itself is served packed
                    raw = gzip.decompress(raw)
                return resp.status, dict(resp.headers), raw.decode(errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read().decode(errors="replace")

    def api(self, path, method="GET", body=None, pw=None):
        """a request that has to work: a wait the device asks for is sat out"""
        for _ in range(4):
            st, hdr, text = self.req(path, method, body, {"Authorization": basic(pw)} if pw else None)
            if st != 429:
                break
            time.sleep(int(hdr.get("Retry-After", "1")) + 1)
        if st != 200:
            raise RuntimeError("%s %s -> HTTP %d %s" % (method, path, st, text[:80]))
        return json.loads(text) if text.strip().startswith(("{", "[")) else text

    def api_ok(self, pw):
        try:
            self.api("/api/status", pw=pw)
            return True
        except RuntimeError:
            return False

    def wait_up(self, pw=None, secs=150):
        end = time.time() + secs
        while time.time() < end:
            try:
                return self.api("/api/status", pw=pw)
            except Exception:
                time.sleep(2)
        return None

    def settings(self, pw=None):
        s = self.api("/api/settings/http_server_manager", pw=pw)
        s.pop("degraded", None)
        s.pop("pending_reboot", None)
        return s

    def submit(self, obj, pw, why):
        self.api("/api/settings/http_server_manager", "PUT", obj, pw=pw)
        r = self.api("/api/settings/submit", "POST", pw=pw)
        if r.get("reboot"):
            print("restart (%s)..." % why, flush=True)
            time.sleep(6)
            return True
        return False

    def state(self, headers=None):
        """GET /api/auth/state: {} on a firmware without the route"""
        st, _, text = self.req("/api/auth/state", headers=headers)
        return jbody(text) if st == 200 else {}

    def ring(self, pw):
        return self.req("/api/logs/ring", headers={"Authorization": basic(pw)} if pw else None)[2]


def status_with(dut, headers):
    return dut.req("/api/status", headers=headers)[0]


def password_set(dut, new, current=None, headers=None):
    """POST /api/auth/password: (status, the parsed body)"""
    body = {"new": new}
    if current is not None:
        body["current"] = current
    st, _, text = dut.req("/api/auth/password", "POST", body, headers)
    return st, jbody(text)


def login(dut, password, headers=None):
    """POST /api/auth/login: (status, the session or None, Set-Cookie, the parsed body)"""
    st, hdr, text = dut.req("/api/auth/login", "POST", {"password": password}, headers)
    setc = hdr.get("Set-Cookie", "")
    m = SESSION_RE.search(setc)
    return st, (m.group(1) if m and st == 200 else None), setc, jbody(text)


def sit_out(dut):
    """until this address may show a password again (the device counts whole seconds)"""
    for _ in range(40):
        left = dut.state().get("retry_after", 0)
        if not left:
            return
        time.sleep(min(left, 5) + 0.2)


def token_new(dut, name, secret, headers=None):
    """POST /api/auth/token: (status, the token or None, the body)"""
    st, _, text = dut.req("/api/auth/token", "POST", {"name": name},
                          headers if headers is not None else (bearer(secret) if secret else None))
    tok = jbody(text).get("token") if st == 200 else None
    return st, tok, text


def token_list(dut, secret):
    """GET /api/auth/tokens: (status, the parsed body or {}, the raw body)"""
    st, _, text = dut.req("/api/auth/tokens", headers=bearer(secret) if secret else None)
    return st, (jbody(text) if st == 200 else {}), text


def token_del(dut, name, secret):
    st, _, _ = dut.req("/api/auth/token?name=" + urllib.parse.quote(name), "DELETE",
                       headers=bearer(secret) if secret else None)
    return st


def ws_open(dut, pw=None, auth=None, extra=None):
    """(socket or None, the first line of the unit's answer)"""
    s = socket.create_connection((dut.host, dut.port), timeout=8)
    key = base64.b64encode(os.urandom(16)).decode()
    head = ("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n" % (WS_PATH, dut.host, key))
    if auth:
        head += "Authorization: %s\r\n" % auth
    if pw:
        head += "Authorization: %s\r\n" % basic(pw)
    for k, v in (extra or {}).items():
        head += "%s: %s\r\n" % (k, v)
    s.sendall((head + "\r\n").encode())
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
    ws_open.head = got.decode(errors="replace")      # the whole answer head of the last handshake
    if b" 101 " not in got.split(b"\r\n")[0]:
        s.close()
        return None, first
    return s, first


def ws_ok(dut, **kw):
    """whether the handshake was accepted, and the first line of the answer"""
    s, first = ws_open(dut, **kw)
    if s is not None:
        s.close()
    return s is not None, first


def ws_text(payload):
    mask = os.urandom(4)
    return struct.pack("!BB", 0x81, 0x80 | len(payload)) + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(payload))


def ws_read(s, secs):
    """everything the unit sends in `secs`: (raw bytes, payloads of the frames
    that parse, True when all of it parsed as frames)"""
    raw = b""
    s.settimeout(0.3)
    end = time.time() + secs
    while time.time() < end:
        try:
            d = s.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            break
        if not d:
            break
        raw += d
    payloads, rest = [], raw
    while len(rest) >= 2:
        op, n, off = rest[0] & 0x0F, rest[1] & 0x7F, 2
        if rest[0] & 0x70 or rest[1] & 0x80 or op not in (0, 1, 2, 8, 9, 10):
            return raw, payloads, False          # not a frame a server sends
        if n == 126:
            if len(rest) < 4:
                break
            n, off = struct.unpack("!H", rest[2:4])[0], 4
        elif n == 127:
            return raw, payloads, False
        if len(rest) < off + n:
            break
        payloads.append(rest[off:off + n])
        rest = rest[off + n:]
    return raw, payloads, len(rest) == 0


# ---- the legs ---------------------------------------------------------------------

def gate_legs(dut):
    """A1..A5, W1, W2 with the password BENCH_PW on"""
    st, hdr, _ = dut.req("/api/status")
    st2, hdr2, _ = dut.req("/api/status", headers=PAGE)
    check("A1 a request without the password: 401 with the Basic prompt; the page's own request gets no Basic prompt",
          st == 401 and "Basic" in hdr.get("WWW-Authenticate", "")
          and st2 == 401 and "Basic" not in hdr2.get("WWW-Authenticate", "Basic"),
          (st, hdr.get("WWW-Authenticate"), st2, hdr2.get("WWW-Authenticate")))
    got = (status_with(dut, {"Authorization": basic(BENCH_PW, "anyone")}), status_with(dut, bearer(BENCH_PW)))
    check("A2 with Authorization Basic (any user name) and with Bearer: 200", got == (200, 200), got)
    st = status_with(dut, {"Cookie": "wican_auth=" + BENCH_PW})
    check("A3 the cookie wican_auth is not read any more: 401", st == 401, st)
    st = status_with(dut, {"Authorization": basic(BENCH_PW + "x")})
    check("A4 a wrong password: 401", st == 401, st)
    status_with(dut, bearer(BENCH_PW))           # the right one: this address's count starts anew

    st, _, page = dut.req("/")
    state = dut.state()
    got = (st, "<html" in page.lower(), state.get("required"), state.get("authenticated"), state.get("how"),
           dut.req("/cache/no-such-file.js")[0], dut.req("/no-such-page")[0])
    check("A5 without a login: the page and the state route are served, a path that is no file of the page is not",
          got == (200, True, True, False, "none", 401, 401), got)

    ok, first = ws_ok(dut)
    head = ws_open.head.lower()
    check("W1 a WebSocket handshake without the password is refused with 401 as a route is, and with no Basic "
          "challenge (no browser prompt could answer it)",
          not ok and " 401 " in first and "www-authenticate: bearer" in head and "basic" not in head,
          (first, [ln for ln in ws_open.head.split("\r\n") if ln.lower().startswith("www-")]))

    s, first = ws_open(dut, BENCH_PW)
    if check("W2 a WebSocket handshake with the password is accepted", s is not None, first):
        ws_read(s, 1.0)                      # whatever the chip had to say first
        s.sendall(ws_text(b"\r"))            # wake the chip's prompt
        time.sleep(0.5)
        s.sendall(ws_text(b"ATI\r"))
        raw, payloads, clean = ws_read(s, 4.0)
        text = b"".join(payloads)
        check("W2 the frames sent on the open session are answered with frames, no HTTP text in the stream",
              clean and b"HTTP/1." not in raw and len(text) > 0,
              {"bytes": len(raw), "frames": len(payloads), "http_in_stream": b"HTTP/1." in raw,
               "start": raw[:60].decode(errors="replace")})
        # the session's end: a close frame (no status code), and its answer
        s.sendall(struct.pack("!BB", 0x88, 0x80) + os.urandom(4))
        raw, payloads, clean = ws_read(s, 2.0)
        check("W3 the client's close frame is answered with a close frame, no HTTP text in the stream",
              clean and b"HTTP/1." not in raw and raw.endswith(b"\x88\x00"),
              {"bytes": len(raw), "http_in_stream": b"HTTP/1." in raw, "end": raw[-40:].decode(errors="replace")})
        s.close()


def session_legs(dut):
    """S1..S4. Returns a session that is still logged in (None when S1 failed)."""
    st, ses, setc, body = login(dut, BENCH_PW + "x")
    check("S1 a login with a wrong password: 401, no cookie", st == 401 and ses is None and "wican_session" not in setc
          and body.get("retry_after") == 0, (st, setc[:40], body))
    st, ses, setc, _ = login(dut, BENCH_PW)
    if not check("S1 a login with the right password: 200 and the cookie wican_session (Path=/, HttpOnly, SameSite=Strict)",
                 st == 200 and ses is not None and "Path=/" in setc and "HttpOnly" in setc and "SameSite=Strict" in setc
                 and "Secure" not in setc and BENCH_PW not in setc, (st, re.sub(r"=[0-9a-f]{32}", "=<32 hex>", setc))):
        return None

    wrong = ses[:-1] + ("0" if ses[-1] != "0" else "1")
    state = dut.state(cookie(ses))
    got = (status_with(dut, cookie(ses)), state.get("authenticated"), state.get("how"),
           status_with(dut, cookie(wrong)), status_with(dut, {"Cookie": "xwican_session=" + ses}))
    check("S2 the cookie opens a route and the state says session; one digit off, or another cookie's name, is 401",
          got == (200, True, "session", 401, 401), got)

    ok, first = ws_ok(dut, extra=cookie(ses))
    check("S3 a WebSocket handshake with the cookie is accepted", ok, first)

    st, other, _, _ = login(dut, BENCH_PW)
    st2, hdr, _ = dut.req("/api/auth/logout", "POST", {}, cookie(other or "x"))
    got = (st, st2, "Max-Age=0" in hdr.get("Set-Cookie", ""), status_with(dut, cookie(other or "x")),
           status_with(dut, cookie(ses)))
    check("S4 a logout ends the login it is asked with (its cookie is 401, the browser is told to drop it) and no other",
          got == (200, 200, True, 401, 200), got)
    return ses


def site_legs(dut, ses):
    """X1..X4: requests another site's page made. The logout route is the
    change to try with: it needs no login and ends none without a cookie."""
    pw = {"Authorization": basic(BENCH_PW)}

    def post(extra):
        h = dict(pw)
        h.update(extra)
        return dut.req("/api/auth/logout", "POST", {}, h)

    st, _, text = post({"Origin": EVIL})
    got = (st, "another site" in text, post({"Origin": "null"})[0], post({"Origin": dut.base})[0], post({})[0],
           dut.req("/api/auth/logout", "POST", {}, {"Origin": EVIL})[0])
    check("X1 a change with another site's Origin: 403 (with and without the password); this host's Origin and none pass",
          got == (403, True, 403, 200, 200, 403), got)

    def get(site, auth=True, path="/api/status"):
        h = dict(pw) if auth else {}
        h["Sec-Fetch-Site"] = site
        return dut.req(path, headers=h)[0]

    got = (get("cross-site"), get("same-site"), get("same-origin"), get("none"), get("cross-site", auth=False),
           get("cross-site", auth=False, path="/"))
    check("X2 a route asked for from another site: 403, before the password; same-origin and none: 200; "
          "the page itself may be opened from anywhere", got == (403, 403, 200, 200, 403, 200), got)

    got = (post({"Origin": "https://car.example", "X-Forwarded-Host": "car.example"})[0],
           post({"Origin": "https://car.example", "X-Forwarded-Host": "other.example"})[0],
           post({"Origin": "https://car.example", "Sec-Fetch-Site": "same-origin"})[0],
           post({"Origin": dut.base, "Sec-Fetch-Site": "cross-site"})[0])
    check("X3 behind a reverse proxy: X-Forwarded-Host stands for the Host, and the browser's same-origin passes "
          "where the names differ; its cross-site is refused whatever the Origin", got == (200, 403, 200, 403), got)

    bad, first = ws_ok(dut, extra=dict(cookie(ses), Origin=EVIL))
    good, first2 = ws_ok(dut, extra=dict(cookie(ses), Origin="http://" + dut.host))
    check("X4 a WebSocket handshake with another site's Origin is refused (403), with this host's it is accepted",
          not bad and " 403 " in first and good, (first, first2))

    said = [ln for ln in dut.ring(BENCH_PW).splitlines() if "made by another site's page" in ln]
    check("X  the log has the refusals (W lines, not one for every request)", 1 <= len(said) <= 8 and "W (" in said[0],
          (len(said), said[:1]))


def token_legs(dut, ses):
    """T1..T8 with the password BENCH_PW on. Returns (the planned restarts,
    a token that still works), None on a firmware without the route."""
    st, tok, text = token_new(dut, "bench one", BENCH_PW)
    if not check("T1 the password gets an app token: wct_ and 32 hex digits",
                 st == 200 and bool(tok) and TOKEN_RE.match(tok) is not None, (st, text[:60] if st != 200 else "")):
        return None
    wrong = tok[:-1] + ("0" if tok[-1] != "0" else "1")
    got = (status_with(dut, bearer(tok)), status_with(dut, {"Authorization": basic(tok, "ha")}),
           status_with(dut, {"Cookie": "wican_auth=" + tok}), status_with(dut, bearer(wrong)), login(dut, tok)[0])
    check("T1 the token is accepted as Bearer and as the Basic password, not as a cookie; one digit off is 401; "
          "a token cannot log in", got == (200, 200, 401, 401, 401), got)
    status_with(dut, bearer(BENCH_PW))           # the login try counted as a wrong password: the count starts anew

    st, lst, raw = token_list(dut, tok)
    rows = lst.get("tokens") or []
    check("T2 the list has the name, its creation time and its uses, and no secret",
          st == 200 and lst.get("auth_enabled") is True and lst.get("cap") == TOKEN_CAP
          and [r.get("name") for r in rows] == ["bench one"] and rows[0].get("created", 0) > 0
          and rows[0].get("uses", 0) >= 3 and tok not in raw and "hash" not in raw, (st, raw[:160]))

    got = (token_new(dut, "by a token", tok)[0], token_new(dut, "by nobody", None)[0],
           token_new(dut, "", BENCH_PW)[0], token_new(dut, "n" * 32, BENCH_PW)[0],
           token_new(dut, 'a"b', BENCH_PW)[0], token_new(dut, "by a login", None, cookie(ses))[0],
           token_del(dut, "by a login", BENCH_PW), token_list(dut, BENCH_PW)[1].get("tokens"))
    check("T3 a token cannot create tokens (403), nobody without a secret (401), a bad name is 400; a login can (200)",
          got[:7] == (403, 401, 400, 400, 400, 200, 200) and len(got[7] or []) == 1, got[:7] + (len(got[7] or []),))

    st, tok2, _ = token_new(dut, "bench one", BENCH_PW)
    got = (st, status_with(dut, bearer(tok)), status_with(dut, bearer(tok2 or "x")),
           len(token_list(dut, BENCH_PW)[1].get("tokens") or []))
    check("T4 the same name again: a new token, the old one is 401, still one name",
          got == (200, 401, 200, 1) and tok2 != tok, got)
    tok = tok2 or tok

    ok, first = ws_ok(dut, auth="Bearer " + tok)
    check("T5 a WebSocket handshake with the token is accepted", ok, first)

    boot = dut.api("/api/status", pw=BENCH_PW).get("boot_count")
    try:
        st = dut.req("/api/restart", "POST", {}, bearer(tok))[0]
    except (urllib.error.URLError, OSError):
        st = 0                           # the reply lost to the restart
    print("restart (asked for with the token)...", flush=True)
    time.sleep(6)
    status = dut.wait_up(BENCH_PW) or {}
    time.sleep(2)
    st2, lst, _ = token_list(dut, tok)
    check("T6 the token survives a restart it asked for, and so does the password",
          st in (200, 0) and status.get("boot_count") == boot + 1 and st2 == 200
          and [r.get("name") for r in lst.get("tokens") or []] == ["bench one"],
          (st, (boot, status.get("boot_count")), st2))
    st = status_with(dut, cookie(ses))
    check("T6 a login from before the restart is gone: the logins are kept in RAM", st == 401, st)

    more = [token_new(dut, "bench %d" % i, BENCH_PW) for i in range(2, TOKEN_CAP)] + [token_new(dut, ODD_NAME, BENCH_PW)]
    st9, _, text9 = token_new(dut, "bench 9", BENCH_PW)
    names = [r.get("name") for r in token_list(dut, BENCH_PW)[1].get("tokens") or []]
    check("T7 eight names are taken (one with a space, # and &), the ninth is refused with 507",
          [m[0] for m in more] == [200] * (TOKEN_CAP - 1) and st9 == 507 and len(names) == TOKEN_CAP and ODD_NAME in names,
          ([m[0] for m in more], st9, text9[:60], len(names)))
    all_ok = all(status_with(dut, bearer(m[1] or "x")) == 200 for m in more)
    check("T7 every one of the eight tokens is accepted", all_ok and status_with(dut, bearer(tok)) == 200)

    got = (token_del(dut, "bench 2", tok), token_del(dut, "bench one", tok), status_with(dut, bearer(tok)),
           token_del(dut, "no such name", BENCH_PW), token_del(dut, "bench 2", BENCH_PW),
           status_with(dut, bearer(more[0][1] or "x")), len(token_list(dut, BENCH_PW)[1].get("tokens") or []))
    check("T8 a token revokes itself (200, then 401) and no other (403); an unknown name is 404; "
          "the password revokes any", got == (403, 200, 401, 404, 200, 401, TOKEN_CAP - 2), got)
    got = (token_del(dut, ODD_NAME, BENCH_PW), status_with(dut, bearer(more[-1][1] or "x")),
           len(token_list(dut, BENCH_PW)[1].get("tokens") or []))
    check("T8 a name with a space, # and & is revoked by its encoded name", got == (200, 401, TOKEN_CAP - 3), got)
    return 1, more[1][1]                 # "bench 3" is still there


def delay_legs(dut, ses, tok):
    """D1..D5: wrong passwords from this address. Leaves the count at zero."""
    wrong = {"Authorization": basic("not-the-password")}
    right = {"Authorization": basic(BENCH_PW)}
    sit_out(dut)
    status_with(dut, right)                      # the count starts at zero

    t0 = time.time()
    got = [status_with(dut, wrong) for _ in range(3)]
    took = time.time() - t0
    check("D1 three wrong passwords in a row are judged at once: 401 each", got == [401, 401, 401],
          (got, "%.1f s" % took))

    # the fourth and the fifth, each after the wait before it: the wait doubles
    waits = [dut.state().get("retry_after", 0)]
    for _ in range(2):
        sit_out(dut)
        st = status_with(dut, wrong)
        waits.append(dut.state().get("retry_after", 0))
        if st != 401:
            break
    st, hdr, text = dut.req("/api/status", headers=wrong)
    after = int(hdr.get("Retry-After", "0") or 0)
    body = jbody(text)
    got = (st, 1 <= after <= 4, body.get("retry_after") == after, status_with(dut, right),
           login(dut, BENCH_PW)[0], dut.state().get("retry_after", 0) >= 1)
    check("D2 after the third the address has to wait, longer every time (1, 2, 4 s): during the wait no password "
          "is judged, the right one included: 429 with Retry-After, on a route and on the login",
          waits[0] in (0, 1) and waits[1] in (1, 2) and waits[2] in (3, 4) and got == (429, True, True, 429, 429, True),
          {"waits_seen": waits, "during": got, "retry_after": after})

    got = (status_with(dut, cookie(ses)), status_with(dut, bearer(tok)))
    check("D3 a login and an app token are not held up by the wait", got == (200, 200), got)

    sit_out(dut)
    got = (status_with(dut, right), status_with(dut, wrong), dut.state().get("retry_after", 0), status_with(dut, right))
    check("D4 the wait over: the right password is 200 and the count starts anew (a wrong one is 401, no wait)",
          got == (200, 401, 0, 200), got)

    bad = "wct_" + "0" * 32
    got = [status_with(dut, bearer(bad)) for _ in range(5)] + [dut.state().get("retry_after", 0), status_with(dut, right)]
    check("D5 a token that is none is 401 and counts for nothing: no wait after five", got == [401] * 5 + [0, 200], got)

    said = [ln for ln in dut.ring(BENCH_PW).splitlines() if "a wrong admin password from" in ln]
    check("D  the log has the wrong passwords with the address, the count and the wait (W lines)",
          len(said) >= 5 and "W (" in said[-1] and "in a row" in said[-1] and "not-the-password" not in "".join(said),
          (len(said), said[-1:]))


def change_legs(dut, ses, tok):
    """C1..C3: the password changed by the route, BENCH_PW -> BENCH_PW2.
    Returns True when the unit asks for BENCH_PW2 from here on."""
    ring0 = set(dut.ring(BENCH_PW).splitlines())
    boot = dut.api("/api/status", pw=BENCH_PW).get("boot_count")
    st, other, _, _ = login(dut, BENCH_PW)
    n_tok = len(token_list(dut, BENCH_PW)[1].get("tokens") or [])

    got = (password_set(dut, BENCH_PW2, BENCH_PW, bearer(tok))[0],
           password_set(dut, BENCH_PW2, "not-the-password", cookie(ses))[0],
           password_set(dut, BENCH_PW2, None, cookie(ses))[0],
           password_set(dut, "short12", BENCH_PW, cookie(ses))[0],
           status_with(dut, bearer(BENCH_PW)))
    check("C1 a token cannot change the password (403), a wrong or a missing current password cannot (403), "
          "a new one of 7 characters cannot (400): the password stands", got == (403, 403, 403, 400, 200), got)

    st, body = password_set(dut, BENCH_PW2, BENCH_PW, cookie(ses))
    changed = st == 200
    check("C2 the right current password changes it: 200, every app token revoked, the other login ended",
          changed and body.get("ok") is True and body.get("required") is True and body.get("password_set") is True
          and body.get("tokens_revoked") == n_tok and body.get("sessions_ended") == 1, (st, body, n_tok))
    if not changed:
        return False
    got = (status_with(dut, bearer(BENCH_PW)), status_with(dut, bearer(BENCH_PW2)), status_with(dut, cookie(ses)),
           status_with(dut, cookie(other or "x")), status_with(dut, bearer(tok)),
           token_list(dut, BENCH_PW2)[1].get("tokens"), dut.api("/api/status", pw=BENCH_PW2).get("boot_count") == boot)
    check("C2 at once and without a restart: the old password is 401, the new one 200, the login that changed it "
          "stays, the other login and the token are 401, no token is left",
          got == (401, 200, 200, 401, 401, [], True), got)

    ring = dut.ring(BENCH_PW2)
    new = [ln for ln in ring.splitlines() if ln not in ring0]
    said = [ln for ln in new if "the admin password was changed from" in ln]
    check("C3 the log says who changed it (one line), and no password and no token is in the log",
          len(said) == 1 and BENCH_PW not in ring and "not-the-password" not in ring and tok not in ring
          and ses not in ring, (said[:1], BENCH_PW in ring))
    return True


def restore(dut, found):
    """the unit as found, whatever state the legs left: (the restarts, the last status)"""
    planned = 0
    st = status_with(dut, None)
    pw = None
    if st == 401:
        sit_out(dut)
        pw = next((p for p in (BENCH_PW2, BENCH_PW) if dut.api_ok(p)), None)
        if pw is None:
            raise RuntimeError("the unit asks for a password that is not this bench's")
    if dut.state(bearer(pw) if pw else None).get("password_set"):
        st, body = password_set(dut, "", pw, bearer(pw) if pw else None)
        if st != 200 or body.get("password_set") is not False:
            raise RuntimeError("the password could not be removed: HTTP %d %s" % (st, body))
    off = dict(found)
    off["auth_enabled"] = found.get("auth_enabled", False) if found else False
    if dut.settings() != off:
        planned += 1 if dut.submit(off, None, "the gate off") else 0
    return planned, dut.wait_up() or {}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--restore-only", action="store_true")
    a = ap.parse_args()
    dut = Dut(a.dut)
    t0 = time.time()

    st, _, _ = dut.req("/api/status")
    locked = st == 401
    left_over = (not locked) and (dut.state().get("password_set") is True)
    if a.restore_only or locked:
        if not locked and not left_over and not dut.settings().get("auth_enabled"):
            print("HTTP AUTH: the unit asks for no password and stores none, nothing to restore")
            return
        print("the unit %s: removing the bench's password, the gate off"
              % ("asks for a password" if locked else "has a password or the gate left over"), flush=True)
        try:
            _, status = restore(dut, {"auth_enabled": False})
            ok = bool(status) and not dut.state().get("password_set")
        except Exception as e:
            print("restore: %s: %s" % (type(e).__name__, e))
            ok = False
        print("HTTP AUTH RESTORE " + ("DONE" if ok else "FAILED"))
        sys.exit(0 if ok and a.restore_only else 1)

    status = dut.api("/api/status")
    boot0, unexp0 = status.get("boot_count"), status.get("unexpected_resets")
    err0 = (status.get("health") or {}).get("log_errors")
    found = dut.settings()
    state = dut.state()
    print("dut: %s boot_count=%s; as found: auth_enabled=%s, password_set=%s"
          % (status.get("version"), boot0, found.get("auth_enabled"), state.get("password_set")), flush=True)
    if found.get("auth_enabled") or state.get("password_set"):
        print("HTTP AUTH FAIL: the gate is on or a password is stored, and it is not this bench's "
              "(a bench that died: --restore-only)")
        sys.exit(1)
    planned = 0
    has_tokens = False                   # the firmware has the token routes

    try:
        if not check("P1 as found: no password is asked for and none is stored (GET /api/auth/state)",
                     state.get("required") is False and state.get("password_set") is False
                     and state.get("authenticated") is True and state.get("how") == "open"
                     and state.get("min_length") == 8, state or "no such route: a firmware before 6.0.0-beta.18"):
            raise RuntimeError("no state route")

        on = dict(found)
        on["auth_enabled"] = True
        planned += 1 if dut.submit(on, None, "the gate on, no password stored yet") else 0
        if dut.wait_up() is None:
            raise RuntimeError("the unit did not come back with the gate on")
        time.sleep(3)
        state = dut.state()
        said = [ln for ln in dut.ring(None).splitlines() if "no password is stored" in ln]
        check("P2 Require a password on with no password stored: the device stays open, one W line at boot says so",
              dut.settings().get("auth_enabled") is True and state.get("required") is False
              and status_with(dut, None) == 200 and len(said) == 1 and "W (" in said[0], (state, said[:1]))

        got = (password_set(dut, "1234567"), password_set(dut, "tab\tinside1"), dut.req("/api/auth/password", "POST", {})[0],
               dut.req("/api/auth/password", "POST", {"current": "x"})[0], dut.state().get("password_set"))
        check("P3 a password that breaks the rule is refused with the reason, and none is stored",
              got[0][0] == 400 and "8" in got[0][1].get("error", "") and got[1][0] == 400 and got[2:] == (400, 400, False),
              (got[0], got[1][0]) + got[2:])

        st, body = password_set(dut, BENCH_PW)
        got = (st, body.get("required"), body.get("password_set"), status_with(dut, None),
               status_with(dut, bearer(BENCH_PW)), dut.api("/api/status", pw=BENCH_PW).get("boot_count") == boot0 + planned)
        if not check("P4 a password set by the route holds at once, without a restart: the next request without it is 401",
                     got == (200, True, True, 401, 200, True), got):
            raise RuntimeError("the password did not hold")

        s = dut.settings(BENCH_PW)
        bad = dict(s)
        bad["auth_password"] = BENCH_PW2
        st, _, text = dut.req("/api/settings/http_server_manager", "PUT", bad, {"Authorization": basic(BENCH_PW)})
        check("P5 the password is no setting: the settings have the switch and no password, a document that brings "
              "a password is refused and names the route",
              "auth_enabled" in s and not any("password" in k for k in s) and st == 400
              and "/api/auth/password" in text and status_with(dut, bearer(BENCH_PW2)) == 401, (sorted(s), st, text[:90]))
        status_with(dut, bearer(BENCH_PW))       # the count of this address starts anew

        gate_legs(dut)
        ses = session_legs(dut)
        if ses is None:
            raise RuntimeError("no login")
        site_legs(dut, ses)

        got = token_legs(dut, ses)
        has_tokens = got is not None
        if has_tokens:
            planned += got[0]
            tok = got[1]
            st, ses, _, _ = login(dut, BENCH_PW)     # the restart of T6 ended the login
            delay_legs(dut, ses, tok)
            change_legs(dut, ses, tok)
    except Exception as e:
        check("the legs ran to the end", False, "%s: %s" % (type(e).__name__, e))
    finally:
        print("== restore", flush=True)
        try:
            more, status = restore(dut, found)
            planned += more
            back = dut.settings() if status else {}
            state = dut.state()
            check("R1 the password is removed and the gate is off again: the settings as found, none stored",
                  back == found and state.get("password_set") is False and state.get("required") is False,
                  ({k: back.get(k) for k in ("auth_enabled",)}, state))
            if has_tokens:
                st, lst, raw = token_list(dut, None)
                st2, _, text2 = token_new(dut, "nobody", None)
                check("R4 with the password off no token is left and none is handed out (409)",
                      st == 200 and lst.get("auth_enabled") is False and lst.get("tokens") == [] and st2 == 409,
                      (st, raw[:80], st2, text2[:60]))
            check("R2 only the planned restarts (%d)" % planned,
                  status.get("boot_count") == boot0 + planned and status.get("unexpected_resets") == unexp0,
                  {"boot_count": (boot0, status.get("boot_count")), "unexpected": (unexp0, status.get("unexpected_resets"))})
            err1 = (status.get("health") or {}).get("log_errors")
            check("R3 no new E lines", err1 == err0, (err0, err1))
        except Exception as e:
            check("the restore ran to the end", False, "%s: %s (run again with --restore-only; the password is %s or %s)"
                  % (type(e).__name__, e, BENCH_PW, BENCH_PW2))

    print("%d checks, %d failed, %.0f s" % (len(passes) + len(fails), len(fails), time.time() - t0), flush=True)
    if fails:
        print("HTTP AUTH FAIL: " + ", ".join(fails))
        sys.exit(1)
    print("HTTP AUTH PASS")


if __name__ == "__main__":
    main()
