#!/usr/bin/env python3
"""The admin password on the web server and on a WebSocket -> HTTP AUTH PASS.

With `http_server_manager.auth_enabled` on, every request and every
WebSocket handshake must carry the password. This bench switches it on with
a password of its own, checks both sides, and switches it off again:

  A1  a request without the password is answered 401 with the Basic prompt
  A2  the same request with `Authorization: Basic` (any user name) is 200
  A3  with the `wican_auth` cookie it is 200
  A4  a wrong password is 401
  W1  a WebSocket handshake without the password is refused
  W2  a WebSocket session opened WITH the password stays a WebSocket: the
      frames the client sends afterwards are answered with frames, and no
      HTTP text ever arrives in the stream
  T1  an app token (GitHub issue #1106, 2026-11-29): `POST /api/auth/token`
      with the password hands out `wct_` + 32 hex digits, and the token is
      accepted as Bearer, as the Basic password and as the cookie; a token
      with one digit changed is 401
  T2  the list (`GET /api/auth/tokens`, asked with the token) has the name,
      its creation time and its uses, and no secret
  T3  a token cannot create tokens (403), nobody can without a secret
      (401), a name that is none is refused (400)
  T4  the same name again gets a new token and the old one stops working
  T5  a WebSocket handshake with the token is accepted
  T6  a restart asked for with the token: the token still works after it
  T7  eight names are taken, the ninth is refused with 507
  T8  a token revokes itself and nothing else (403), an unknown name is 404
  T9  a change of the admin password revokes every token (one restart)
  R   the settings back as found, only the planned restarts, no new E line,
      and with the password off no token is left and none is handed out
      (409)

W2 is why the bench exists (2026-11-18): the password check ran again for
every data frame of an open session, found no HTTP headers on a frame, and
wrote `HTTP/1.1 401 Unauthorized` into the WebSocket stream.

If the bench dies with the password still on, the unit asks for it: the
password is the constant BENCH_PW below (BENCH_PW2 after T9; any user
name), and `--restore-only` switches it off (it tries both).

  python http_auth_bench.py --dut localhost:18081 [--restore-only]
Expected final line: HTTP AUTH PASS
"""
import argparse
import base64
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
BENCH_PW2 = "bench-auth-2026-b"     # the password T9 changes to
WS_PATH = "/ws/obd"
TOKEN_RE = re.compile(r"^wct_[0-9a-f]{32}$")
TOKEN_CAP = 8
ODD_NAME = "bench #8 & co"          # a name the query string must encode

fails = []
passes = []


def check(name, ok, detail=""):
    print(("PASS: " if ok else "FAIL: ") + name + ("  [" + str(detail) + "]" if detail != "" else ""), flush=True)
    (passes if ok else fails).append(name)
    return ok


def basic(pw, user="bench"):
    return "Basic " + base64.b64encode(("%s:%s" % (user, pw)).encode()).decode()


class Dut:
    def __init__(self, base):
        self.host, self.port = base.split(":")[0], int(base.split(":")[1]) if ":" in base else 80
        self.base = "http://" + base

    def req(self, path, method="GET", body=None, headers=None, timeout=10):
        """(status, headers, text); the status of a refusal too"""
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                return resp.status, dict(resp.headers), resp.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read().decode(errors="replace")

    def api(self, path, method="GET", body=None, pw=None):
        st, _, text = self.req(path, method, body, {"Authorization": basic(pw)} if pw else None)
        if st != 200:
            raise RuntimeError("%s %s -> HTTP %d %s" % (method, path, st, text[:80]))
        return json.loads(text) if text.strip().startswith(("{", "[")) else text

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


def bearer(secret):
    return {"Authorization": "Bearer " + secret}


def token_new(dut, name, secret):
    """POST /api/auth/token: (status, the token or None, the body)"""
    st, _, text = dut.req("/api/auth/token", "POST", {"name": name}, bearer(secret) if secret else None)
    try:
        tok = json.loads(text).get("token") if st == 200 else None
    except ValueError:
        tok = None
    return st, tok, text


def token_list(dut, secret):
    """GET /api/auth/tokens: (status, the parsed body or {}, the raw body)"""
    st, _, text = dut.req("/api/auth/tokens", headers=bearer(secret) if secret else None)
    try:
        return st, (json.loads(text) if st == 200 else {}), text
    except ValueError:
        return st, {}, text


def token_del(dut, name, secret):
    st, _, _ = dut.req("/api/auth/token?name=" + urllib.parse.quote(name), "DELETE",
                       headers=bearer(secret) if secret else None)
    return st


def status_with(dut, headers):
    return dut.req("/api/status", headers=headers)[0]


def token_legs(dut):
    """T1..T8 with the password BENCH_PW on. Returns the planned restarts,
    None on a firmware without the route (T1 is the red record then)."""
    st, tok, text = token_new(dut, "bench one", BENCH_PW)
    if not check("T1 the password gets an app token: wct_ and 32 hex digits",
                 st == 200 and bool(tok) and TOKEN_RE.match(tok) is not None, (st, text[:60] if st != 200 else "")):
        return None
    wrong = tok[:-1] + ("0" if tok[-1] != "0" else "1")
    got = (status_with(dut, bearer(tok)), status_with(dut, {"Authorization": basic(tok, "ha")}),
           status_with(dut, {"Cookie": "wican_auth=" + tok}), status_with(dut, bearer(wrong)))
    check("T1 the token is accepted as Bearer, as the Basic password and as the cookie; one digit off is 401",
          got == (200, 200, 200, 401), got)

    st, lst, raw = token_list(dut, tok)
    rows = lst.get("tokens") or []
    check("T2 the list has the name, its creation time and its uses, and no secret",
          st == 200 and lst.get("auth_enabled") is True and lst.get("cap") == TOKEN_CAP
          and [r.get("name") for r in rows] == ["bench one"] and rows[0].get("created", 0) > 0
          and rows[0].get("uses", 0) >= 3 and tok not in raw and "hash" not in raw, (st, raw[:160]))

    got = (token_new(dut, "by a token", tok)[0], token_new(dut, "by nobody", None)[0],
           token_new(dut, "", BENCH_PW)[0], token_new(dut, "n" * 32, BENCH_PW)[0],
           token_new(dut, 'a"b', BENCH_PW)[0], token_list(dut, BENCH_PW)[1].get("tokens"))
    check("T3 a token cannot create tokens (403), nobody without a secret (401), a bad name is 400",
          got[:5] == (403, 401, 400, 400, 400) and len(got[5] or []) == 1, got[:5] + (len(got[5] or []),))

    st, tok2, _ = token_new(dut, "bench one", BENCH_PW)
    got = (st, status_with(dut, bearer(tok)), status_with(dut, bearer(tok2 or "x")),
           len(token_list(dut, BENCH_PW)[1].get("tokens") or []))
    check("T4 the same name again: a new token, the old one is 401, still one name",
          got == (200, 401, 200, 1) and tok2 != tok, got)
    tok = tok2 or tok

    s, first = ws_open(dut, auth="Bearer " + tok)
    check("T5 a WebSocket handshake with the token is accepted", s is not None, first)
    if s is not None:
        s.close()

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
    check("T6 the token survives a restart it asked for",
          st in (200, 0) and status.get("boot_count") == boot + 1 and st2 == 200
          and [r.get("name") for r in lst.get("tokens") or []] == ["bench one"],
          (st, (boot, status.get("boot_count")), st2))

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
    return 1


def ws_open(dut, pw=None, auth=None):
    """(socket or None, the first line of the unit's answer)"""
    s = socket.create_connection((dut.host, dut.port), timeout=8)
    key = base64.b64encode(os.urandom(16)).decode()
    head = ("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n" % (WS_PATH, dut.host, key))
    if auth:
        head += "Authorization: %s\r\n" % auth
    if pw:
        head += "Authorization: %s\r\n" % basic(pw)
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
    if b" 101 " not in got.split(b"\r\n")[0]:
        s.close()
        return None, first
    return s, first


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


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--restore-only", action="store_true")
    a = ap.parse_args()
    dut = Dut(a.dut)
    t0 = time.time()

    st, _, _ = dut.req("/api/status")
    locked = st == 401
    if a.restore_only or locked:
        if not locked:
            print("HTTP AUTH: the unit asks for no password, nothing to restore")
            return
        print("the unit asks for a password: switching the bench's password off", flush=True)
        pw = BENCH_PW2 if status_with(dut, bearer(BENCH_PW2)) == 200 else BENCH_PW
        s = dut.settings(pw)
        s.update({"auth_enabled": False, "auth_password": ""})
        dut.submit(s, pw, "the password off")
        ok = dut.wait_up() is not None
        print("HTTP AUTH RESTORE " + ("DONE" if ok else "FAILED"))
        sys.exit(0 if ok and a.restore_only else 1)

    status = dut.api("/api/status")
    boot0, unexp0 = status.get("boot_count"), status.get("unexpected_resets")
    err0 = (status.get("health") or {}).get("log_errors")
    found = dut.settings()
    print("dut: %s boot_count=%s; as found: auth_enabled=%s" % (status.get("version"), boot0, found.get("auth_enabled")),
          flush=True)
    if found.get("auth_enabled"):
        print("HTTP AUTH FAIL: a password is already on and it is not this bench's")
        sys.exit(1)
    planned = 0
    cur_pw = BENCH_PW                    # the password the unit asks for now
    has_tokens = False                   # the firmware has the token routes

    try:
        on = dict(found)
        on.update({"auth_enabled": True, "auth_password": BENCH_PW})
        planned += 1 if dut.submit(on, None, "the password on") else 0
        if dut.wait_up(BENCH_PW) is None:
            raise RuntimeError("the unit did not come back with the password on")
        time.sleep(3)

        st, hdr, _ = dut.req("/api/status")
        check("A1 a request without the password: 401 with the Basic prompt",
              st == 401 and "Basic" in hdr.get("WWW-Authenticate", ""), (st, hdr.get("WWW-Authenticate")))
        st, _, _ = dut.req("/api/status", headers={"Authorization": basic(BENCH_PW, "anyone")})
        check("A2 with Authorization Basic (any user name): 200", st == 200, st)
        st, _, _ = dut.req("/api/status", headers={"Cookie": "wican_auth=" + BENCH_PW})
        check("A3 with the wican_auth cookie: 200", st == 200, st)
        st, _, _ = dut.req("/api/status", headers={"Authorization": basic(BENCH_PW + "x")})
        check("A4 a wrong password: 401", st == 401, st)

        s, first = ws_open(dut)
        check("W1 a WebSocket handshake without the password is refused", s is None and " 101 " not in first, first)
        if s is not None:
            s.close()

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
            s.close()

        restarts = token_legs(dut)
        has_tokens = restarts is not None
        planned += restarts or 0

        if has_tokens:
            st, tok9, _ = token_new(dut, "bench nine", BENCH_PW)
            ring0 = set(dut.req("/api/logs/ring", headers=bearer(BENCH_PW))[2].splitlines())
            other = dict(found)
            other.update({"auth_enabled": True, "auth_password": BENCH_PW2})
            planned += 1 if dut.submit(other, BENCH_PW, "another admin password") else 0
            cur_pw = BENCH_PW2
            if dut.wait_up(BENCH_PW2) is None:
                raise RuntimeError("the unit did not come back with the second password")
            time.sleep(3)
            left = token_list(dut, BENCH_PW2)[1].get("tokens")
            ring = dut.req("/api/logs/ring", headers=bearer(BENCH_PW2))[2]
            said = [ln for ln in ring.splitlines() if "app token(s) were made under" in ln and ln not in ring0]
            got = (st, status_with(dut, bearer(tok9 or "x")), status_with(dut, bearer(BENCH_PW)),
                   status_with(dut, bearer(BENCH_PW2)), left, len(said))
            check("T9 a change of the admin password revokes every token, and the log says so once (a W line)",
                  got == (200, 401, 401, 200, [], 1) and "W (" in said[0], got[:4] + (left, said[:1]))
    except Exception as e:
        check("the legs ran to the end", False, "%s: %s" % (type(e).__name__, e))
    finally:
        print("== restore", flush=True)
        try:
            off = dict(found)
            off.update({"auth_enabled": False, "auth_password": ""})
            planned += 1 if dut.submit(off, cur_pw, "the password off") else 0
            status = dut.wait_up() or {}
            back = dut.settings() if status else {}
            check("R1 the password is off again, the settings as found", back == found,
                  {k: back.get(k) for k in ("auth_enabled",)})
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
            check("the restore ran to the end", False, "%s: %s (run again with --restore-only; the password is %s)"
                  % (type(e).__name__, e, BENCH_PW))

    print("%d checks, %d failed, %.0f s" % (len(passes) + len(fails), len(fails), time.time() - t0), flush=True)
    if fails:
        print("HTTP AUTH FAIL: " + ", ".join(fails))
        sys.exit(1)
    print("HTTP AUTH PASS")


if __name__ == "__main__":
    main()
