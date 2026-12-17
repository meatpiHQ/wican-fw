#!/usr/bin/env python3
"""A firmware that makes the admin password mandatory -> FIRST PASSWORD PASS.

Items A2 and A5 of the EU cybersecurity list (2026-12-04). A plain build
leaves the admin password to its owner: "Require a password" is a switch and
the password can be removed. A build with the first-use rules
(`.\\build.ps1 -SetupRequired`, CONFIG_WICAN_SETUP_REQUIRED) makes it
mandatory:

  - a unit that was in use without a password (every unit that is updated)
    shows nothing after the update: its page asks for the first password,
    and every other request is refused with 401 until it is set;
  - a stored password is asked for whatever the switch says, and it can be
    changed but not removed.

The bench puts the build with the rules on the unit the way a user's update
arrives (POST /api/ota/upload), runs the legs, and puts the plain build back
the same way, with the password. Both files come from the Pi.

Legs (each check prints PASS/FAIL; the verdict is the last line):
  P   as found: the plain build, no password asked for and none stored
  U   the update: the unit comes back and says `mandatory`
  F1  the state before a login: a password is required, none is set, nobody
      is logged in
  F2  nothing else answers: the status, the settings, a settings write, the
      submit, the log, the token route are 401; the body says why, the
      challenge is Bearer (a browser's own prompt could not answer it)
  F3  a password that is shown means nothing and is not counted as a wrong
      one: no wait after five; a token that is none is 401
  F4  the page itself is served, a path that is no file of it is not
  F5  a WebSocket handshake is refused with 401
  F6  the first password is not taken from another site's page (403), too
      short (400), empty (400), and none is stored by any of them
  F7  the first password is set without a current one, and the device asks
      for it at once: 401 without it, 200 with it
  F8  the stored switch "Require a password" is off, as found, and has no
      say; the log of that boot has the line that said the page asks
  F9  the password cannot be removed (400), with the right current one or
      without; it still opens the device
  F10 it can be changed, with the current one: the old one is 401
  F11 a restart: the password is asked for after it
  R   the plain build back (the upload carries the password), the password
      removed there, the settings as found, only the planned restarts, no
      reset of its own, no new E line

If the bench dies with the rules' build on the unit: the password is
BENCH_PW or BENCH_PW2 of http_auth_bench.py (any user name), or none is set
yet; `--restore-only` puts the plain build back and removes the password.

  python first_password_bench.py --dut localhost:18081 --dut-ip 10.42.1.41
         --pi rpi001 --image-setup <file> --image-plain <file> [--restore-only]
The tunnel is the caller's (ssh -N -L 18081:<unit>:80 rpi001).
Expected final line: FIRST PASSWORD PASS
"""
import argparse
import hashlib
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import http_auth_bench as hab  # noqa: E402
from http_auth_bench import BENCH_PW, BENCH_PW2, EVIL, basic, bearer, check, jbody  # noqa: E402

FIRST_ERR = "no admin password yet"
ON_PI = {"setup": "/tmp/first_password_setup.bin", "plain": "/tmp/first_password_plain.bin"}


def pi(a, cmd, timeout=60):
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", a.pi, cmd], capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stage_images(a):
    """both files onto the Pi; {kind: sha256}"""
    shas = {}
    for kind, path in (("setup", a.image_setup), ("plain", a.image_plain)):
        if not path or not os.path.isfile(path):
            raise RuntimeError("no %s image at %r (.\\build.ps1%s)" % (kind, path, " -SetupRequired" if kind == "setup" else ""))
        shas[kind] = sha256_of(path)
        subprocess.run(["scp", "-q", "-o", "BatchMode=yes", path, a.pi + ":" + ON_PI[kind]], check=True, timeout=180)
        rc, out = pi(a, "sha256sum %s | cut -d' ' -f1" % ON_PI[kind])
        if out.strip() != shas[kind]:
            raise RuntimeError("the %s image did not arrive whole on the Pi" % kind)
        print("%s image: %s, %d bytes, sha256 %s..." % (kind, os.path.basename(path), os.path.getsize(path), shas[kind][:12]),
              flush=True)
    if shas["setup"] == shas["plain"]:
        raise RuntimeError("the two images are the same file")
    return shas


def upload(a, kind, sha, pw=None):
    """POST /api/ota/upload from the Pi: the parsed answer"""
    auth = ("-H 'Authorization: %s' " % basic(pw)) if pw else ""
    rc, out = pi(a, "curl -s -m 240 -X POST --data-binary @%s -H 'Content-Type: application/octet-stream' %s"
                    "'http://%s/api/ota/upload?sha256=%s'" % (ON_PI[kind], auth, a.dut_ip, sha), timeout=300)
    return jbody(out) or {"raw": out[:200]}


def wait_state(dut, want_mandatory, secs=150):
    """the state route answers before a login on either build: wait for the build that is wanted"""
    end = time.time() + secs
    while time.time() < end:
        try:
            st = dut.state()
            if st and bool(st.get("mandatory")) == want_mandatory:
                return st
        except Exception:
            pass
        time.sleep(2)
    return None


def refused(dut, path, method="GET", body=None, headers=None):
    """(status, says it is the first-password refusal, the challenge)"""
    st, hdr, text = dut.req(path, method, body, headers)
    return st, FIRST_ERR in jbody(text).get("error", "") and jbody(text).get("password_set") is False, \
        hdr.get("WWW-Authenticate", "")


def the_password(dut):
    """which of the bench's passwords the unit holds, None for neither"""
    hab.sit_out(dut)
    return next((p for p in (BENCH_PW2, BENCH_PW) if hab.status_with(dut, {"Authorization": basic(p)}) == 200), None)


def restore(a, dut, shas):
    """the plain build back and no password stored: (planned restarts, the last status)"""
    planned = 0
    state = dut.state()
    pw = None
    if state.get("password_set"):
        pw = the_password(dut)
        if pw is None and (state.get("required") or state.get("mandatory")):
            raise RuntimeError("the unit holds a password that is not this bench's")
    if state.get("mandatory"):
        if not state.get("password_set"):
            # no upload passes before the first password: set the bench's
            st, body = hab.password_set(dut, BENCH_PW)
            if st != 200:
                raise RuntimeError("the first password could not be set for the way back: HTTP %d %s" % (st, body))
            pw = BENCH_PW
        got = upload(a, "plain", shas["plain"], pw)
        if not got.get("ok"):
            raise RuntimeError("the plain build was not taken: %s" % got)
        planned += 1
        print("restart (the plain build back)...", flush=True)
        time.sleep(8)
        state = wait_state(dut, False)
        if state is None:
            raise RuntimeError("the unit did not come back on the plain build")
    if dut.state().get("password_set"):
        pw = pw or the_password(dut)
        st, body = hab.password_set(dut, "", pw, bearer(pw) if pw else None)
        if st != 200 or body.get("password_set") is not False:
            raise RuntimeError("the password could not be removed on the plain build: HTTP %d %s" % (st, body))
    return planned, dut.wait_up() or {}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--dut-ip", required=True, help="the unit's address as the Pi reaches it")
    ap.add_argument("--pi", default="rpi001")
    ap.add_argument("--image-setup", help="the build with the first-use rules (build_setup\\...)")
    ap.add_argument("--image-plain", help="the plain build (build\\...)")
    ap.add_argument("--restore-only", action="store_true")
    a = ap.parse_args()
    dut = hab.Dut(a.dut)
    t0 = time.time()

    state = None
    for _ in range(20):                      # the caller's tunnel may not stand yet
        try:
            state = dut.state()
            break
        except Exception:
            time.sleep(2)
    if not state:
        print("FIRST PASSWORD FAIL: no unit at %s, or a firmware without GET /api/auth/state" % a.dut)
        sys.exit(1)
    shas = stage_images(a)

    if a.restore_only:
        try:
            _, status = restore(a, dut, shas)
            st = dut.state()
            ok = bool(status) and st.get("mandatory") is False and st.get("password_set") is False
        except Exception as e:
            print("restore: %s: %s" % (type(e).__name__, e))
            ok = False
        print("FIRST PASSWORD RESTORE " + ("DONE" if ok else "FAILED"))
        sys.exit(0 if ok else 1)

    if not check("P1 as found: the plain build, no password asked for and none stored",
                 state.get("mandatory") is False and state.get("required") is False and state.get("password_set") is False
                 and state.get("how") == "open", state):
        print("FIRST PASSWORD FAIL: the unit is not as this bench needs it (a bench that died: --restore-only)")
        sys.exit(1)
    status = dut.api("/api/status")
    boot0, unexp0 = status.get("boot_count"), status.get("unexpected_resets")
    err0 = (status.get("health") or {}).get("log_errors")
    found = dut.settings()
    print("dut: %s boot_count=%s; as found: auth_enabled=%s" % (status.get("version"), boot0, found.get("auth_enabled")), flush=True)
    planned = 0

    try:
        got = upload(a, "setup", shas["setup"])
        planned += 1 if got.get("ok") else 0
        print("restart (the build with the first-use rules)...", flush=True)
        time.sleep(8)
        state = wait_state(dut, True)
        if not check("U1 the update is taken and the unit comes back with the rules", bool(got.get("ok")) and state is not None,
                     (got, state)):
            raise RuntimeError("the build with the rules is not on the unit")
        time.sleep(4)                        # the rest of the start

        state = dut.state()
        check("F1 before a login: a password is required, none is set, nobody is logged in",
              state.get("required") is True and state.get("password_set") is False and state.get("authenticated") is False
              and state.get("how") == "none" and state.get("mandatory") is True, state)

        got = {"status": refused(dut, "/api/status"), "settings": refused(dut, "/api/settings"),
               "write": refused(dut, "/api/settings/wifi_manager", "PUT", {"mode": "ap"}),
               "submit": refused(dut, "/api/settings/submit", "POST"), "log": refused(dut, "/api/logs/ring"),
               "token": refused(dut, "/api/auth/token", "POST", {"name": "nobody"}),
               "page": refused(dut, "/api/status", headers=hab.PAGE)}
        check("F2 nothing else answers: 401 on every route, the body says that no password is set yet, the challenge is "
              "Bearer and never Basic", all(v[0] == 401 and v[1] and v[2].startswith("Bearer") for v in got.values()),
              {k: (v[0], v[1], v[2][:6]) for k, v in got.items()})
        st, _, text = dut.req("/api/auth/login", "POST", {"password": BENCH_PW})
        check("F2 there is nothing to log in to (409)", st == 409 and "no admin password is set yet" in text, (st, text[:70]))

        shown = [hab.status_with(dut, {"Authorization": basic("some-password-%d" % i)}) for i in range(5)]
        tok = hab.status_with(dut, bearer("wct_" + "0" * 32))
        check("F3 a password that is shown opens nothing and counts for nothing (no wait after five); a token that is "
              "none is 401", shown == [401] * 5 and dut.state().get("retry_after") == 0 and tok == 401,
              (shown, dut.state().get("retry_after"), tok))

        st, hdr, text = dut.req("/")
        st2 = dut.req("/no-such-file.txt")[0]
        check("F4 the page itself is served, a path that is no file of it is not",
              st == 200 and "<html" in text[:400].lower() and st2 == 401, (st, text[:40], st2))

        ok, first = hab.ws_ok(dut)
        head = hab.ws_open.head.lower()
        check("F5 a WebSocket handshake is refused with 401", not ok and " 401 " in first and "www-authenticate: bearer" in head,
              first)

        cross = {"Origin": EVIL, "Sec-Fetch-Site": "cross-site"}
        got = (hab.password_set(dut, BENCH_PW, headers=cross)[0], hab.password_set(dut, "1234567"),
               hab.password_set(dut, ""), dut.req("/api/auth/password", "POST", {})[0], dut.state().get("password_set"))
        check("F6 the first password is not taken from another site's page (403), too short (400), empty (400, it is "
              "mandatory), without a body (400): none is stored",
              got[0] == 403 and got[1][0] == 400 and "8" in got[1][1].get("error", "") and got[2][0] == 400
              and "mandatory" in got[2][1].get("error", "") and got[3:] == (400, False),
              (got[0], got[1], got[2], got[3], got[4]))

        st, body = hab.password_set(dut, BENCH_PW)
        st_bare, hdr_bare, text_bare = dut.req("/api/status")
        got = (st, body.get("required"), body.get("password_set"), st_bare, "password required" in text_bare,
               hdr_bare.get("WWW-Authenticate", "")[:5], hab.status_with(dut, {"Authorization": basic(BENCH_PW)}))
        if not check("F7 the first password is set without a current one and asked for at once: 401 without it (the "
                     "ordinary answer now), 200 with it", got == (200, True, True, 401, True, "Basic", 200), got):
            raise RuntimeError("the first password did not hold")
        state = dut.state({"Authorization": basic(BENCH_PW)})
        check("F7 the state says so: required, set, mandatory, this request authenticated by the password",
              state.get("required") is True and state.get("password_set") is True and state.get("mandatory") is True
              and state.get("how") == "password", state)

        s = dut.settings(BENCH_PW)
        said = [ln for ln in dut.ring(BENCH_PW).splitlines() if "no admin password is stored" in ln]
        check("F8 the stored switch is off, as found, and has no say; the log of this boot has the W line that said "
              "the page asks", s.get("auth_enabled") is False and found.get("auth_enabled") is False and len(said) == 1
              and "W (" in said[0], (s, said[:1]))

        got = (hab.password_set(dut, "", BENCH_PW, bearer(BENCH_PW)), hab.password_set(dut, "", None, bearer(BENCH_PW))[0],
               hab.status_with(dut, {"Authorization": basic(BENCH_PW)}), dut.state().get("password_set"))
        check("F9 the password cannot be removed: 400 with the right current one (it says mandatory), 403 without; it "
              "still opens the device", got[0][0] == 400 and "mandatory" in got[0][1].get("error", "")
              and got[1:] == (403, 200, True), got)
        hab.status_with(dut, bearer(BENCH_PW))       # the count of this address starts anew

        st, body = hab.password_set(dut, BENCH_PW2, BENCH_PW, bearer(BENCH_PW))
        got = (st, hab.status_with(dut, {"Authorization": basic(BENCH_PW)}),
               hab.status_with(dut, {"Authorization": basic(BENCH_PW2)}))
        check("F10 it can be changed with the current one: the old one is 401, the new one 200", got == (200, 401, 200), got)

        try:
            dut.req("/api/restart", "POST", {}, {"Authorization": basic(BENCH_PW2)})
        except Exception:
            pass                             # the reply lost to the restart
        planned += 1
        print("restart (asked for with the password)...", flush=True)
        time.sleep(8)
        state = wait_state(dut, True)
        got = (hab.status_with(dut, None), hab.status_with(dut, {"Authorization": basic(BENCH_PW2)}),
               (state or {}).get("password_set"), (state or {}).get("required"))
        check("F11 after a restart the password is asked for", got == (401, 200, True, True), got)
    except Exception as e:
        check("the legs ran to the end", False, "%s: %s" % (type(e).__name__, e))
    finally:
        print("== restore", flush=True)
        try:
            more, status = restore(a, dut, shas)
            planned += more
            state = dut.state()
            back = dut.settings() if status else {}
            check("R1 the plain build is back, no password is stored and none is asked for; the settings as found",
                  state.get("mandatory") is False and state.get("password_set") is False and state.get("required") is False
                  and back == found, (state, back))
            # an update between two images whose external-RAM data differ in size starts the restart
            # history anew (testing/httpauth.md, 2026-12-04): the count is then the restarts since
            anew = (status.get("boot_count") or 0) <= min(boot0, planned)   # equal too: a unit that was found at its first start
            check("R2 only the planned restarts (%d), no reset of its own%s"
                  % (planned, " (the restart history started anew at an update)" if anew else ""),
                  (status.get("boot_count") <= planned and status.get("unexpected_resets") == 0) if anew
                  else (status.get("boot_count") == boot0 + planned and status.get("unexpected_resets") == unexp0),
                  {"boot_count": (boot0, status.get("boot_count")), "unexpected": (unexp0, status.get("unexpected_resets"))})
            err1 = (status.get("health") or {}).get("log_errors")
            check("R3 no new E lines", err1 == err0, (err0, err1))
        except Exception as e:
            check("the restore ran to the end", False, "%s: %s (run again with --restore-only; the password is %s or %s, "
                  "or none is set yet)" % (type(e).__name__, e, BENCH_PW, BENCH_PW2))
        pi(a, "rm -f %s %s" % (ON_PI["setup"], ON_PI["plain"]))

    print("%d checks, %d failed, %.0f s" % (len(hab.passes) + len(hab.fails), len(hab.fails), time.time() - t0), flush=True)
    if hab.fails:
        print("FIRST PASSWORD FAIL: " + ", ".join(hab.fails))
        sys.exit(1)
    print("FIRST PASSWORD PASS")


if __name__ == "__main__":
    main()
