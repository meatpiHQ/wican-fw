#!/usr/bin/env python3
"""A JSON text that nests too deep, sent to the web server -> NESTING PASS.

Two bounds, found missing on 2026-12-03 (the EN 18031 list's item G1: the
vulnerability check named CVE-2026-67216 of cJSON, and reading it led here):

  the parser   reads at most 24 levels (CONFIG_CJSON_NESTING_LIMIT; the
               library's default is 1000). It calls itself once per level: 64
               bytes of the web server task's stack per level were measured,
               and that stack has 12 KB.
  a settings   may nest 12 levels (settings_manager, SM_JSON_MAX_DEPTH; the
  document     deepest real one has 4). A document may hold keys no schema
               describes, and the library's compare took twice as long with
               every level under such a key: 4.8 s for a second save of a
               20-level document, with the settings lock held, and 1.3 s for
               every read of the component once 18 levels were stored and the
               unit had restarted. The manager compares with a walk of its
               own now.

The legs (the probe component is `mdns_manager`, the key `zz_nesting_bench`):

  N0  the unit as found: the component's document, the stack headroom of the
      task `httpd`
  S1  a document of 13 levels is refused with the reason, nothing is stored.
      A firmware that takes it FAILS here, is put back, and the bench sends
      nothing deeper (the legs below would cost such a firmware its stack)
  P1  a text of 24 levels is read by the parser (the settings bound refuses
      it), one of 25 levels is refused by the parser itself
  P2  texts of 100, 1000 and 15000 levels (arrays, objects, on the settings
      route and on the backup route) are refused and cost the task no more
      stack than the 24 levels did
  S2  a document of exactly 12 levels is taken; the same document again is
      found equal (no write), in well under a second
  S3  after a restart with it stored the component's answer and the list of
      all components come at once, and nothing is pending (the compare of
      what is stored with what was applied)
  S4  a backup that carries a 13-level document for the component is
      refused as a whole
  L9  restore: the document as found, one restart, no unexpected reset, no E
      line of the settings manager or the web server, the stack headroom

With --pi (the stage passes it) also the second place the library's compare
was reached, found the same day: the push to Home Assistant sends only what
changed, and it compared every top-level member of the Automate config file
(`/data/autopid/config.json`, written through `PUT /api/autopid/config`, which
keeps keys it does not know) with the one of the push before. A member of 18
levels cost the push task 643 ms of CPU at every push where 42 ms is usual
(measured; twice that with every level more). The push compares with the
settings manager's walk now. The receiver is this
bench's own stand-in for Home Assistant on the Pi (plain http; it keeps the
names of the sections of each push, never the values).

  H0  as found: no webhook registered, the Automate config file as it is
  H1  a webhook registered at the Pi, a push every 2 s: the CPU time of the
      task `ha_webhook` per push with the config as found (the baseline)
  H2  a member of 10 levels added to the config: sent once, then left out of
      the pushes (equal to the push before), at the baseline's cost
  H3  a member of 18 levels: the cost per push stays at the baseline. A
      firmware whose pushes get slower FAILS here and nothing deeper is
      sent. Past the compare's bound of 12 levels a member counts as changed,
      so it goes out with every push
  H4  a member of 22 levels (the config as a whole then has 23, the parser
      reads 24): the same; a config of 25 levels is refused
  H9  the config file as found (byte for byte), the webhook removed, the
      receiver stopped; the webhook's settings go back with L9's restart

Two planned restarts, about 2 minutes with the push legs.

  python settings_nesting_bench.py --dut localhost:18081 [--pi rpi001 --pi-ip 10.42.1.1]
Expected final line: NESTING PASS
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import pcbench  # noqa: E402

COMP = "mdns_manager"
KEY = "zz_nesting_bench"
PARSER_LEVELS = 24
SETTINGS_LEVELS = 12
TASK = "httpd"
REASON = "nested deeper than %d levels" % SETTINGS_LEVELS
STACK_SLACK_B = 256             # other requests of the bench on the same task
STACK_FLOOR_B = 2048

HA_TASK = "ha_webhook"
HA_COMP = "ha_webhooks"
AP_CONFIG = "/api/autopid/config"
PUSH_S = 2                      # the push interval of the H legs
PUSH_SLACK_MS = 300             # CPU per push over the baseline that fails a leg
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]

# The stand-in for Home Assistant: answers every push and keeps, per push, its
# size and the NAMES of its sections and of the config section's members.
RECEIVER = r'''
import http.server, json, sys, time
posts = []
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        rec = {"t": round(time.time(), 2), "bytes": n}
        try:
            d = json.loads(raw)
            cfg = d.get("config")
            rec["sections"] = sorted(d.keys())
            rec["config"] = sorted(cfg.keys()) if isinstance(cfg, dict) else None
        except Exception as e:
            rec["error"] = str(e)[:80]
        posts.append(rec)
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def do_GET(self):
        out = json.dumps(posts).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)
    def log_message(self, *a): pass
http.server.HTTPServer(("0.0.0.0", int(sys.argv[1])), H).serve_forever()
'''


def nest(levels, leaf=1):
    """A value of `levels` levels: 0 is the leaf, n is {"a": <n - 1>}."""
    v = leaf
    for _ in range(levels):
        v = {"a": v}
    return v


def with_key(found, inner_levels, leaf=1):
    """The component's document with the bench key: inner_levels + 1 levels."""
    doc = dict(found)
    doc[KEY] = nest(inner_levels, leaf)
    return doc


def raw(hostport, method, path, body, timeout=30):
    """(status, text, milliseconds) of one request with `body` sent as it is."""
    req = urllib.request.Request("http://" + hostport + path, data=body.encode() if body else None, method=method,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code, text = r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError) as e:
        code, text = 0, str(e)
    return code, text, (time.time() - t0) * 1000


def headroom(dut):
    code, t = dut.api("/api/status/tasks")
    if code == 200 and isinstance(t, dict):
        for x in t.get("tasks", []):
            if x.get("name") == TASK:
                return x.get("stack_hw")
    return None


def served(dut):
    """The component's answer as the route serves it, and how long it took."""
    t0 = time.time()
    doc = dut.get(f"/api/settings/{COMP}")
    return doc, (time.time() - t0) * 1000


# ---- the push to Home Assistant (the H legs) -----------------------------------

class Receiver:
    """The stand-in for Home Assistant on the Pi, run in the foreground of an
    ssh this process holds open."""

    def __init__(self, pi, port):
        self.pi, self.port, self.proc = pi, port, None

    def ssh(self, cmd, text=None, timeout=30):
        r = subprocess.run(SSH + [self.pi, cmd], input=text, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout

    def start(self):
        self.stop()
        self.ssh("cat > /tmp/nesting_recv.py", RECEIVER)
        self.proc = subprocess.Popen(SSH + [self.pi, f"python3 -u /tmp/nesting_recv.py {self.port}"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(10):
            time.sleep(1)
            if self.posts() is not None:
                return True
        return False

    def posts(self):
        for _ in range(3):
            code, out = self.ssh(f"curl -s -m 5 http://127.0.0.1:{self.port}/")
            if code == 0 and out.strip().startswith("["):
                return json.loads(out)
            time.sleep(1)
        return None

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        # the brackets keep pkill from matching the shell that runs it
        self.ssh("pkill -f 'nesting_rec[v].py' 2>/dev/null; rm -f /tmp/nesting_recv.py; true")


def runtime_ms(dut):
    """The CPU time the push task has used since the boot."""
    for x in dut.get("/api/status/tasks").get("tasks", []):
        if x.get("name") == HA_TASK:
            return x.get("runtime_us", 0) / 1000.0
    raise pcbench.Bench(f"no task {HA_TASK} in the task list")


def pushes(dut, n, timeout_s):
    """Wait for n delivered pushes: (CPU ms of the push task per push, pushes
    delivered, pushes failed)."""
    w0 = dut.get("/api/webhook")
    r0 = runtime_ms(dut)
    w = w0
    t_end = time.time() + timeout_s
    while time.time() < t_end and w.get("success_count", 0) - w0.get("success_count", 0) < n:
        time.sleep(1)
        w = dut.get("/api/webhook")
    got = w.get("success_count", 0) - w0.get("success_count", 0)
    cost = (runtime_ms(dut) - r0) / got if got else None
    return cost, got, w.get("fail_count", 0) - w0.get("fail_count", 0)


def put_config(hp, text):
    return raw(hp, "PUT", AP_CONFIG, text, timeout=60)


def config_with(found_text, levels):
    """The config as found plus the bench's member of `levels` levels."""
    doc = json.loads(found_text)
    doc[KEY] = nest(levels)
    return json.dumps(doc)


def ha_push_legs(run, dut, hp, pi, pi_ip, port):
    w = dut.get("/api/webhook")
    code, found_text, _ = raw(hp, "GET", AP_CONFIG, "")
    vehicles0 = dut.api("/api/fs/list?path=/data/autopid/vehicles")
    try:
        top = json.loads(found_text)
    except ValueError:
        top = None
    if not run.check("H0 no webhook is registered, the Automate config is readable",
                     not w.get("url") and not w.get("enabled") and code == 200 and isinstance(top, dict)
                     and KEY not in top,
                     f"webhook enabled: {w.get('enabled')}, an address set: {bool(w.get('url'))}, "
                     f"config HTTP {code}, {len(found_text)} bytes"):
        return
    rx = Receiver(pi, port)
    changed = registered = False
    try:
        if not run.check("H0 the receiver on the Pi is up", rx.start(), f"{pi} port {port}"):
            return

        # H1 ----------------------------------------------------------------
        code, r = dut.api("/api/webhook", "POST", {"url": f"http://{pi_ip}:{port}/hook", "enabled": True,
                                                   "interval": PUSH_S})
        registered = code in (200, 201)
        run.check("H1 the webhook is registered", registered, f"HTTP {code}")
        if not registered:
            return
        _, got, _ = pushes(dut, 2, 40)                       # the snapshot and the first diff
        base, got, failed = pushes(dut, 4, 40)
        if not run.check("H1 pushes arrive, the baseline is taken", got >= 4 and failed == 0 and base is not None,
                         f"{got} pushes, {failed} failed, {base if base is None else round(base)} ms of CPU per push"):
            return
        run.metric("push_cpu_ms_config_as_found", round(base), "ms")
        limit = base + PUSH_SLACK_MS

        def leg(name, levels, each_push):
            """One member of `levels` levels in the config: the cost per push,
            and whether the member goes out once or with every push."""
            n0 = len(rx.posts() or [])
            code, text, ms = put_config(hp, config_with(found_text, levels))
            if not run.check(f"{name} a config with a member of {levels} levels is taken", code == 200,
                             f"HTTP {code} {text[:60]!r} {ms:.0f} ms"):
                return False
            pushes(dut, 2, 40)                               # the push that carries the change
            cost, got, failed = pushes(dut, 4, 60)
            ok = run.check(f"{name} the cost per push stays at the baseline",
                           got >= 4 and failed == 0 and cost is not None and cost <= limit,
                           f"{got} pushes, {failed} failed, {cost if cost is None else round(cost)} ms of CPU per push "
                           f"(baseline {base:.0f} ms, limit {limit:.0f} ms)")
            if cost is not None:
                run.metric(f"push_cpu_ms_member_of_{levels}_levels", round(cost), "ms")
            seen = [KEY in (p.get("config") or []) for p in (rx.posts() or [])[n0:]]
            if each_push:
                run.check(f"{name} past the compare's bound the member goes out with every push",
                          len(seen) >= 4 and all(seen[-4:]), f"the member in the last pushes: {seen[-6:]}")
            else:
                run.check(f"{name} the member is sent once and then left out",
                          any(seen) and len(seen) >= 4 and not any(seen[-3:]),
                          f"the member in the pushes since the change: {seen}")
            return ok

        changed = True
        # H2, H3, H4 ----------------------------------------------------------
        if not leg("H2", 10, False):
            return
        if not leg("H3", 18, True):
            print("STOPPED: the pushes got slower with a member of 18 levels: nothing deeper is sent", flush=True)
            return
        leg("H4", 22, True)
        code, text, ms = put_config(hp, config_with(found_text, PARSER_LEVELS))
        run.check("H4 a config of 25 levels is refused", code == 400, f"HTTP {code} {text[:60]!r} {ms:.0f} ms")
    finally:
        # H9 ------------------------------------------------------------------
        if changed:
            code, text, _ = put_config(hp, found_text)
            _, now_text, _ = raw(hp, "GET", AP_CONFIG, "")
            run.check("H9 the Automate config is as found, byte for byte", code == 200 and now_text == found_text,
                      f"PUT HTTP {code}, {len(now_text)} bytes against {len(found_text)}")
            vehicles1 = dut.api("/api/fs/list?path=/data/autopid/vehicles")
            run.check("H9 the stored cars' files are as found (names and sizes)", vehicles1 == vehicles0,
                      f"{vehicles1}"[:120])
        if registered:
            code, _ = dut.api("/api/webhook", "DELETE")
            w = dut.get("/api/webhook")
            run.check("H9 the webhook is removed", not w.get("url") and not w.get("enabled"),
                      f"DELETE HTTP {code}, status {w.get('status')}")
        rx.stop()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--pi", default="", help="the bench Pi (ssh name): with it the push legs H0 to H9 run")
    ap.add_argument("--pi-ip", default="10.42.1.1", help="the Pi's address as the DUT reaches it")
    ap.add_argument("--port", type=int, default=8233, help="the receiver's port on the Pi")
    a = ap.parse_args()
    hp = a.dut
    run = pcbench.Run("NESTING")
    dut = pcbench.Dut(hp, own_tags=("settings_manager", "api_http", "http_server_manager", "ha_webhooks"),
                      tasks=(TASK, HA_TASK) if a.pi else (TASK,))
    t_run = time.time()

    st0 = dut.get("/api/status")
    dut.as_found()
    found = dut.settings(COMP)
    found_ha = dut.settings(HA_COMP)
    doc0, _ = served(dut)
    h0 = headroom(dut)
    print(f"dut: {st0.get('version')} boot_count={st0.get('boot_count')} {COMP}={found} "
          f"{TASK} headroom={h0} B", flush=True)
    stored = KEY in found
    n0 = run.check("N0 the unit is as a bench needs it", not stored and not doc0.get("pending_reboot")
                   and isinstance(h0, int),
                   f"key in the document: {stored}, pending_reboot: {doc0.get('pending_reboot')}, headroom: {h0}")
    if not n0 and not stored:
        return run.verdict()
    if stored:
        # a run that died left its key behind: "as found" is the document without it
        found = {k: v for k, v in found.items() if k != KEY}

    try:
        if stored:
            raise pcbench.Bench("the bench key of an earlier run is in the document: restoring only")

        # S1 ----------------------------------------------------------------
        code, text, ms = raw(hp, "PUT", f"/api/settings/{COMP}", json.dumps(with_key(found, SETTINGS_LEVELS)))
        refused = code == 400 and REASON in text
        if code == 200:
            stored = True
        run.check("S1 a document of 13 levels is refused with the reason", refused,
                  f"HTTP {code} {text[:70]!r} {ms:.0f} ms")
        now, _ = served(dut)
        run.check("S1 nothing of it is stored", KEY not in now and not now.get("pending_reboot"),
                  f"key stored: {KEY in now}, pending_reboot: {now.get('pending_reboot')}")
        if not refused:
            raise pcbench.Bench("this firmware takes a document of 13 levels: nothing deeper is sent")

        # P1 ----------------------------------------------------------------
        code, text, ms = raw(hp, "PUT", f"/api/settings/{COMP}",
                             json.dumps(with_key(found, PARSER_LEVELS - 1)))
        run.check("P1 a text of 24 levels is read by the parser (the settings bound refuses it)",
                  code == 400 and REASON in text, f"HTTP {code} {text[:70]!r} {ms:.0f} ms")
        h1 = headroom(dut)
        code, text, ms = raw(hp, "PUT", f"/api/settings/{COMP}", json.dumps(with_key(found, PARSER_LEVELS)))
        parser = code == 400 and "body is not JSON" in text
        run.check("P1 a text of 25 levels is refused by the parser", parser,
                  f"HTTP {code} {text[:70]!r} {ms:.0f} ms")
        if not parser:
            raise pcbench.Bench("the parser reads more than 24 levels on this firmware: nothing deeper is sent")

        # P2 ----------------------------------------------------------------
        deep = [("an array of 100 levels", "PUT", f"/api/settings/{COMP}", "[" * 100 + "]" * 100),
                ("an array of 1000 levels", "PUT", f"/api/settings/{COMP}", "[" * 1000 + "]" * 1000),
                ("an object of 1000 levels", "PUT", f"/api/settings/{COMP}", '{"a":' * 1000 + "1" + "}" * 1000),
                ("an array of 15000 levels on the backup route", "POST", "/api/settings/backup",
                 "[" * 15000 + "]" * 15000)]
        got = []
        for what, method, path, body in deep:
            code, text, ms = raw(hp, method, path, body)
            got.append((what, code, round(ms)))
        run.check("P2 deeper texts are refused", all(code == 400 for _, code, _ in got), str(got))
        h2 = headroom(dut)
        run.check("P2 they cost the task no more stack than the 24 levels did",
                  isinstance(h1, int) and isinstance(h2, int) and h2 >= h1 - STACK_SLACK_B and h2 >= STACK_FLOOR_B,
                  f"{TASK} headroom: {h0} B as found, {h1} B after 24 levels, {h2} B after the deep texts")
        run.metric("httpd_headroom_after_deep_texts", h2, "B")
        now, _ = served(dut)
        run.check("P2 nothing of them is stored", KEY not in now and not now.get("pending_reboot"), str(now)[:80])

        # S2 ----------------------------------------------------------------
        body12 = json.dumps(with_key(found, SETTINGS_LEVELS - 1))
        code, text, ms1 = raw(hp, "PUT", f"/api/settings/{COMP}", body12)
        if code == 200:
            stored = True
        run.check("S2 a document of exactly 12 levels is taken", code == 200 and '"changed":true' in text.replace(" ", ""),
                  f"HTTP {code} {text[:60]!r} {ms1:.0f} ms")
        code, text, ms2 = raw(hp, "PUT", f"/api/settings/{COMP}", body12)
        run.check("S2 the same document again is found equal, at once",
                  code == 200 and '"changed":false' in text.replace(" ", "") and ms2 < 1000,
                  f"HTTP {code} {text[:60]!r} {ms2:.0f} ms")
        now, ms = served(dut)
        run.check("S2 the unit holds it and says a restart is pending",
                  now.get(KEY) == nest(SETTINGS_LEVELS - 1) and now.get("pending_reboot") is True,
                  f"pending_reboot: {now.get('pending_reboot')}, {ms:.0f} ms")

        # S3 ----------------------------------------------------------------
        dut.restart()
        now, ms_one = served(dut)
        t0 = time.time()
        lst = dut.get("/api/settings")
        ms_all = (time.time() - t0) * 1000
        run.check("S3 after a restart the document is still there and nothing is pending",
                  now.get(KEY) == nest(SETTINGS_LEVELS - 1) and now.get("pending_reboot") is False
                  and not now.get("degraded"),
                  f"pending_reboot: {now.get('pending_reboot')}, degraded: {now.get('degraded')}")
        run.check("S3 the component's answer and the list of all components come at once",
                  ms_one < 1000 and ms_all < 2000 and isinstance(lst, (list, dict)),
                  f"{ms_one:.0f} ms and {ms_all:.0f} ms")
        run.metric("settings_get_with_12_levels_stored", round(ms_one), "ms")

        # S4 ----------------------------------------------------------------
        bk = dut.get("/api/settings/backup")
        entry = (bk.get("components") or {}).get(COMP) or {}
        doc = {"wican_backup": bk.get("wican_backup"),
               "components": {COMP: {"version": entry.get("version"), "data": with_key(found, SETTINGS_LEVELS)}}}
        code, text, ms = raw(hp, "POST", "/api/settings/backup", json.dumps(doc))
        if code == 200:
            stored = True
        run.check("S4 a backup with a 13-level document is refused as a whole",
                  code == 400 and REASON in text, f"HTTP {code} {text[:110]!r} {ms:.0f} ms")
        now, _ = served(dut)
        run.check("S4 the unit holds what it held", now.get(KEY) == nest(SETTINGS_LEVELS - 1)
                  and now.get("pending_reboot") is False, f"pending_reboot: {now.get('pending_reboot')}")

        if a.pi:
            ha_push_legs(run, dut, hp, a.pi, a.pi_ip, a.port)
    except pcbench.Bench as e:
        print(f"STOPPED: {e}", flush=True)
        if not run.fails:
            run.check("the run went through its legs", False, str(e))
    finally:
        # L9 ------------------------------------------------------------------
        try:
            cur = dut.settings(COMP)
            # a registration leaves its interval in the webhook's settings
            ha = {} if dut.settings(HA_COMP) == found_ha else {HA_COMP: found_ha}
            if stored or cur != found or ha:
                code, r = dut.api(f"/api/settings/{COMP}", "PUT", found)
                if code != 200:
                    raise pcbench.Bench(f"PUT of the document as found: HTTP {code} {r}")
                dut.restart(ha)
            back, _ = served(dut)
            run.check("L9 the document is as found, nothing pending",
                      dut.settings(COMP) == found and back.get("pending_reboot") is False
                      and not back.get("degraded"), f"{dut.settings(COMP)} pending_reboot: {back.get('pending_reboot')}")
            back_ha = dut.get(f"/api/settings/{HA_COMP}")
            run.check("L9 the webhook's settings are as found, nothing pending",
                      dut.settings(HA_COMP) == found_ha and back_ha.get("pending_reboot") is False,
                      f"pending_reboot: {back_ha.get('pending_reboot')}")
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("L9 restore", False, str(e))

    print(f"{dut.restarts} planned restarts, {time.time() - t_run:.0f} s")
    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"NESTING FAIL: {e}")
        sys.exit(1)
