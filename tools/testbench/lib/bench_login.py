#!/usr/bin/env python3
"""The admin password of the unit under test, for a bench (2026-12-18).

A release carries the first-use rules since 6.0.0-beta.19
(CONFIG_WICAN_SETUP_REQUIRED, `.\\build.ps1 -Release`): the unit answers 401
to everything until its first admin password is set, and asks for that
password from then on. A bench that tests a release therefore carries a
credential. It travels in ONE place, the environment:

    WICAN_ADMIN_PASSWORD=<password> WICAN_ADMIN_HOSTS=<unit> python some_bench.py

    import bench_login          # a process that has the variable logs in by
                                # itself: every urllib request to the unit
                                # carries `Authorization: Bearer <password>`
    bench_login.headers()       # the same header for a WebSocket handshake
    bench_login.log_in(base)    # set the unit's first password, or find out
                                # that the one we have is right

`pcbench` imports this module, so a bench built on `pcbench.Dut` needs
nothing more. Without the variable nothing changes: the benches run on a
plain build, which asks for no password.

The header goes to the unit and to nothing else a bench talks to. The unit's
names are those `log_in()` was given and those in WICAN_ADMIN_HOSTS (comma
separated, `host` or `host:port`). With no name there no request carries it;
`headers()` works either way.

`password_file()` keeps the password a bench gave a unit (test-reports/ is
not in the repository), so that the next run on the same unit can log in.
"""
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request

ENV_PW = "WICAN_ADMIN_PASSWORD"
ENV_HOSTS = "WICAN_ADMIN_HOSTS"
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))


def password():
    return os.environ.get(ENV_PW) or None


def headers():
    """The credential as headers ({} without one), for a WebSocket handshake."""
    pw = password()
    return {"Authorization": "Bearer " + pw} if pw else {}


def hosts():
    return [h.strip().lower() for h in os.environ.get(ENV_HOSTS, "").split(",") if h.strip()]


class _Login(urllib.request.BaseHandler):
    """Adds the credential to a request that goes to the unit and has none."""

    def http_request(self, req):
        pw = password()
        if pw and not req.has_header("Authorization"):
            netloc = urllib.parse.urlsplit(req.full_url).netloc.lower()
            if netloc in hosts() or netloc.split(":")[0] in hosts():
                req.add_unredirected_header("Authorization", "Bearer " + pw)
        return req

    https_request = http_request


def use(pw, *units):
    """Log in as `pw` at `units` (host or host:port) from here on, in this
    process and in every process it starts."""
    os.environ[ENV_PW] = pw
    os.environ[ENV_HOSTS] = ",".join(dict.fromkeys(hosts() + [u.lower() for u in units if u]))


def _ask(url, body=None, timeout=8):
    """(status, document) without this module's credential."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": "application/json"})
    opener = urllib.request.OpenerDirector()
    for h in (urllib.request.HTTPHandler, urllib.request.HTTPDefaultErrorHandler, urllib.request.HTTPErrorProcessor):
        opener.add_handler(h())
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return 0, {"error": str(e)}


def state(base):
    """GET /api/auth/state of the unit at `base` ("http://host:port"), or {}."""
    code, doc = _ask(base + "/api/auth/state")
    return doc if code == 200 and isinstance(doc, dict) else {}


def password_file(record_dir=None):
    return os.path.join(record_dir or os.path.join(REPO, "test-reports", "release"), "unit_admin_password.txt")


def kept(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def log_in(base, *units, keep=None):
    """Be able to talk to the unit at `base`: ("open", "") when it asks for no
    password, ("first", "") when this call set its first one, ("known", "")
    when the password we have is right, ("refused", reason) otherwise.
    `units`: other names of the same unit (its address as the Pi sees it).
    `keep`: a file for the password, so that a later run finds it."""
    st = state(base)
    if not st:
        return "refused", "no answer to GET /api/auth/state"
    if not st.get("required"):
        return "open", ""
    names = (urllib.parse.urlsplit(base).netloc,) + units
    pw = password() or (kept(keep) if keep else None)
    if not st.get("password_set"):
        pw = pw or "bench-" + secrets.token_hex(8)
        if keep:
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            with open(keep, "w", encoding="utf-8") as f:
                f.write(pw + "\n")
        code, doc = _ask(base + "/api/auth/password", {"new": pw})
        if code != 200:
            return "refused", "POST /api/auth/password: %s %s" % (code, doc.get("error", ""))
        use(pw, *names)
        return "first", ""
    if not pw:
        return "refused", "the unit has an admin password and the bench does not know it (%s)" % ENV_PW
    use(pw, *names)
    try:
        with urllib.request.urlopen(base + "/api/info", timeout=8) as r:
            return ("known", "") if r.status == 200 else ("refused", "GET /api/info: %s" % r.status)
    except (urllib.error.URLError, OSError) as e:
        return "refused", "the kept admin password is not this unit's: %s" % e


urllib.request.install_opener(urllib.request.build_opener(_Login()))
