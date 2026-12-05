#!/usr/bin/env python3
"""Home Assistant and a device with its admin password on (GitHub issue #1106).

The report (2026-11-28): with "Require a password" on, the Home Assistant
integration had no way to give the password, so everything it asks the device
for was refused with 401: the capability probe (read as "old firmware"), the
history catch-up, the buttons, the webhook registration. The device's own
pushes kept arriving, so nothing looked wrong.

Since 6.0.0-beta.16 the device hands an app a secret of its own for the
password (an app token, `POST /api/auth/token`), and the integration asks for
the password once, exchanges it and keeps only the token. This bench runs
that against a real Home Assistant on rpi001 and the bench WiCAN PRO:

  p0  the rig: the device has the token routes and asks for no password, the
      Home Assistant is up (started here when it is not, with `--integration`
      on a copy of the integration under test), no entry for this device
  p1  the device: the admin password set by its route (the bench's own; it
      is no setting since 6.0.0-beta.18) and "Require a password" on, the
      logger as JSON lines with every sample, one custom AutoPID row
      (EngineRPM, 010C), the console's WebSocket; one planned restart
  p2  adding the device with the password on: the config flow asks for the
      password (step `auth`), a wrong one is refused in the form, the right
      one creates the entry; the device lists a token named `Home Assistant
      <8 hex>`, the entry keeps a token and no password, the diagnostics show
      neither, the probe finds firmware 6 with the data logger, the webhook is
      registered and a push delivered
  p3  the catch-up with the password on: 1200 rows three hours back (`logger
      test` over the console, with the password in the handshake), the Catch
      up history button, the recorder holds the hour exactly, the device
      counted the reads and the token's uses
  p4  a token that stopped working: the token is revoked on the device; the
      next request of the integration is refused, Home Assistant opens ONE
      re-authentication flow (and no second one), keeps the device's
      capabilities, raises no "device unreachable" repair, and the pushes go
      on; the dialog refuses a wrong password and takes the right one; the
      entry holds a new token and the catch-up runs again (1200 rows two
      hours back, exact in the recorder)
  p5  removing the entry gives the token back and clears the webhook
  p6  restore: the device's table, webhook and settings as found (the
      password removed and off, one planned restart), no token and no log file of the
      run left (the clock journal included, when the card had none as found:
      the logger makes one when this run switches it on), no unexpected
      reset, no E line; the run's statistics deleted,
      the Home Assistant stopped when this run started it and its installed
      integration back in place

  python tools/testbench/ha/ha_admin_password_bench.py --dut localhost:18086 \
      --dut-ip 10.42.1.41 [--integration <folder with manifest.json>]

Needs: the DUT on the bench AP through rpi001 (the tunnel), the ECU simulator
answering 010C, a Home Assistant on rpi001 (`--ha-install fresh`, the 2026.11
one, or `bench`). Two planned restarts, about 8 minutes. If the run dies with
the password on: the password is `bench-auth-2026` (any user name) and
`python tools/testbench/wifi/http_auth_bench.py --restore-only` removes it
and switches the gate off. Verdict line: HA PASSWORD PASS / FAIL.
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import ha_history_backfill_bench as hb  # noqa: E402
from wsmin import OP_TEXT, WS  # noqa: E402

check, log, metric = hb.check, hb.log, hb.metric

BENCH_PW = "bench-auth-2026"            # http_auth_bench.py's, so its --restore-only fits
TOKEN_NAME = re.compile(r"^Home Assistant [0-9a-f]{8}$")
TAGS = ("ha_webhooks", "data_logger", "http_server_manager", "autopid")
SETTINGS = ("data_logger", "autopid", "websocket_manager", "ha_webhooks", "bridge_manager",
            "http_server_manager")
# the Home Assistants on rpi001 (ha_drive_backfill_bench.py has the same two)
HA_INSTALLS = {
    "bench": {"unit": "ha-bench", "config": "/home/meatpi/.homeassistant", "bin": "/home/meatpi/ha/bin/hass",
              "login": None},
    "fresh": {"unit": "ha-fresh", "config": "/home/meatpi/ha_fresh/config",
              "bin": "/home/meatpi/ha_fresh/venv/bin/hass", "login": "~/pushreply/fresh/login.json"},
}


class Dut(hb.Dut):
    """The backfill bench's Dut, presenting a secret (the admin password) once
    one is set: every request, and the console's WebSocket handshake."""

    def __init__(self, hostport):
        super().__init__(hostport)
        self.secret = None

    def _headers(self):
        return {"Authorization": "Bearer " + self.secret} if self.secret else None

    def api(self, path, method="GET", body=None, timeout=15, tries=3):
        last = None
        for _ in range(tries):
            try:
                return hb.http(self.base + path, method, body, headers=self._headers(), timeout=timeout)
            except (urllib.error.URLError, OSError, ValueError) as e:
                last = e
                time.sleep(2)
        return 0, str(last)

    def cli(self, cmd, marker, timeout=60):
        ws = WS(self.host, self.port, "/ws/cli", timeout=10, headers=self._headers())
        try:
            ws.send((cmd + "\n").encode(), opcode=OP_TEXT)
            out = ""
            end = time.time() + timeout
            while time.time() < end:
                try:
                    op, payload = ws.recv_frame()
                except Exception:  # noqa: BLE001  (a quiet second on the socket)
                    continue
                if op in (OP_TEXT, 2):
                    out += payload.decode("utf-8", "replace")
                    if marker in out:
                        return out
            raise TimeoutError(f"cli {cmd!r}: no {marker!r} in {out[-200:]!r}")
        finally:
            try:
                ws.s.close()
            except Exception:  # noqa: BLE001
                pass

    def e_lines(self):
        """The E lines of this bench's components in the log ring."""
        code, ring = self.api("/api/logs/ring", timeout=10)
        if code != 200:
            return None
        return [ln.strip() for ln in str(ring).splitlines()
                if "E (" in ln and any(t + ":" in ln for t in TAGS)]

    def tokens(self):
        code, r = self.api("/api/auth/tokens")
        return (r.get("tokens") or []) if code == 200 and isinstance(r, dict) else None


def flows(ha, entry_id=None):
    """The integration's flows in progress (a re-authentication one names its entry)."""
    out = []
    for f in ha.ws_call({"type": "config_entries/flow/progress"}):
        ctx = f.get("context") or {}
        if f.get("handler") == "wican" and (entry_id is None or ctx.get("entry_id") == entry_id):
            out.append({"flow_id": f.get("flow_id"), "step_id": f.get("step_id"), "source": ctx.get("source")})
    return out


def flow_step(ha, flow_id, data):
    code, res = ha.call("/api/config/config_entries/flow/" + flow_id, data)
    return res if isinstance(res, dict) else {"type": "http", "code": code, "text": str(res)[:160]}


def auth_of(ha, entry_id):
    d = ha.diagnostics(entry_id) or {}
    return d.get("auth") or {}, (d.get("capabilities") or {}), d


def wait_for(fn, secs, gap=3):
    """fn() until it is truthy or the time is up; its last value."""
    t0 = time.time()
    val = fn()
    while not val and time.time() - t0 < secs:
        time.sleep(gap)
        val = fn()
    return val


def past_the_hour_edge(dut):
    """Not across the top of an hour: the integration's follow-up for the
    hour in progress is booked 90 s past it, and a pull in the middle of a
    seeding would import half a series."""
    into = dut.now_s() % 3600
    if into >= 3480 or into <= 150:
        wait = (3600 - into if into >= 3480 else 0) + 160 - (into if into <= 150 else 0)
        log(f"{into // 60:02d}:{into % 60:02d} into the hour: waiting {wait} s for the top of the hour to pass")
        time.sleep(wait)


def seed_and_catch_up(leg, dut, ha, entry_id, entity, button, hours_back):
    """1200 rows `hours_back` hours ago, the button, and the hour in the
    recorder. Returns the expected buckets."""
    past_the_hour_edge(dut)
    now = dut.now_s()
    t0_s = (now // 3600) * 3600 - hours_back * 3600 + 300
    w0 = dut.get("/api/logger").get("written", 0)
    reads0 = (dut.get("/api/logger").get("export") or {}).get("reads", 0)
    ok, line = hb.seed(dut, 1200, now - t0_s)
    check(f"[{leg}] 1200 rows recorded {hours_back} hours back (the console, with the password)", ok, line)
    written = hb.wait_written(dut, w0 + 1200, 90)
    check(f"[{leg}] the rows written to the card", written >= w0 + 1200, f"written {written} (was {w0})")
    exp = hb.expected_buckets(t0_s, 1200, 1)
    fin0 = hb.last_finished(ha, entry_id)
    code, r = ha.press(button)
    check(f"[{leg}] the Catch up history button pressed", code == 200, f"{button} {code} {str(r)[:80]}")
    hs = hb.wait_sync(ha, entry_id, fin0, 150, leg)
    check(f"[{leg}] the catch-up ran through the export route, no errors",
          hs is not None and hs.get("source") == "export" and not hs.get("errors"),
          json.dumps({k: (hs or {}).get(k) for k in ("source", "rows_fetched", "hours_imported", "errors")}))
    stats = wait_for(lambda: {h: v for h, v in ha.statistics(entity, min(exp) - 3600).items() if h in exp}, 30)
    for h, (mean, mn, mx) in sorted(exp.items()):
        got = (stats or {}).get(h)
        good = bool(got) and abs(got["mean"] - mean) < 1e-6 and abs(got["min"] - mn) < 1e-9 and abs(got["max"] - mx) < 1e-9
        check(f"[{leg}] the recorder holds hour {time.strftime('%H:%M', time.gmtime(h))}Z exactly "
              f"(mean {mean:.3f}, min {mn}, max {mx})", good, json.dumps(got))
    reads1 = (dut.get("/api/logger").get("export") or {}).get("reads", 0)
    check(f"[{leg}] the device counted the reads", reads1 > reads0, f"{reads0} -> {reads1}")
    return exp


def swap_integration(args, inst, src):
    """The integration under test onto the Pi, the installed one set aside
    (the drive bench's convention: `wican.installed`)."""
    cc = f"{inst['config']}/custom_components"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(src, arcname="wican", filter=lambda ti: None if "__pycache__" in ti.name else ti)
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", args.pi,
                        f"rm -rf {cc}/wican.run && mkdir -p {cc}/wican.run && tar xzf - -C {cc}/wican.run && "
                        f"mv {cc}/wican {cc}/wican.installed && mv {cc}/wican.run/wican {cc}/wican && rmdir {cc}/wican.run"],
                       input=buf.getvalue(), capture_output=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"--integration: the copy to the Pi failed: {(r.stdout + r.stderr).decode(errors='replace')[:200]}")
    log(f"the integration for this run: {src} ({len(buf.getvalue()) // 1024} KB), the installed one set aside")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", default="localhost:18086", help="the DUT as reached from here (an ssh tunnel through the Pi)")
    ap.add_argument("--dut-ip", default="10.42.1.41", help="the DUT's address on the bench AP (what Home Assistant uses)")
    ap.add_argument("--pi", default="rpi001")
    ap.add_argument("--ha", default=None, help="the Home Assistant's base URL from here (default: http://<pi LAN ip>:8123)")
    ap.add_argument("--ha-install", choices=sorted(HA_INSTALLS), default="fresh")
    ap.add_argument("--ha-user")
    ap.add_argument("--ha-pass")
    ap.add_argument("--integration", default=None,
                    help="a folder with the integration under test (manifest.json in it): copied to the Pi for the run, "
                         "the installed one put back afterwards; this run must then be the one that starts the Home Assistant")
    ap.add_argument("--keep-ha", action="store_true", help="leave the Home Assistant running and the run's integration in place")
    ap.add_argument("--logdir", default=None)
    args = ap.parse_args()
    inst = HA_INSTALLS[args.ha_install]
    cc = f"{inst['config']}/custom_components"
    logdir = args.logdir or os.path.join(hb.REPO, "test-reports", "logs", "hapassword_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(logdir, exist_ok=True)

    dut = Dut(args.dut)
    t_start = time.time()
    found, saved_cfg, reg_before, files_before = {}, None, None, None
    journal_before = None
    unexpected0, ring0 = None, []
    ha, entry_id, entity = None, None, None
    started_ha = swapped = False

    try:
        # ---- p0 the rig -------------------------------------------------------------------
        print("== p0 the rig")
        code, st = dut.api("/api/status")
        if code == 401:
            raise RuntimeError("the unit asks for a password already: python tools/testbench/wifi/http_auth_bench.py "
                               "--restore-only switches the bench's own off")
        info = dut.get("/api/info")
        device_id = info.get("device_id")
        code, tk = dut.api("/api/auth/tokens")
        check("[p0] the device has the app token routes and asks for no password",
              code == 200 and isinstance(tk, dict) and tk.get("auth_enabled") is False and "cap" in tk,
              f"{info.get('fw_version') or info.get('version')}: GET /api/auth/tokens {code} {str(tk)[:80]}")
        if code != 200:
            raise RuntimeError("a firmware without the app tokens (6.0.0-beta.16 has them)")
        unexpected0 = dut.get("/api/restart/history").get("unexpected_resets", 0)
        ring0 = dut.e_lines() or []

        rc, pi_lan = hb.pi(args.pi, "hostname -I | awk '{print $1}'")
        ha = hb.Ha(args.ha or f"http://{pi_lan.strip().splitlines()[-1]}:8123")
        user, pw = args.ha_user, args.ha_pass
        if not (user and pw):
            if inst["login"]:
                rc, out = hb.pi(args.pi, f"cat {inst['login']}")
                cred = json.loads(out)
                user, pw = cred.get("username") or cred.get("user"), cred.get("password")
            elif os.path.exists(hb.CRED_FILE):
                with open(hb.CRED_FILE) as f:
                    cred = json.load(f)
                user, pw = cred.get("user"), cred.get("password")
        if not (user and pw):
            raise RuntimeError("no Home Assistant login: --ha-user / --ha-pass")
        rc, active = hb.pi(args.pi, f"systemctl is-active {inst['unit']}")
        running = active.strip() == "active"
        rc, left = hb.pi(args.pi, f"test -d {cc}/wican.installed && echo left")
        if "left" in left and not running:
            hb.pi(args.pi, f"rm -rf {cc}/wican && mv {cc}/wican.installed {cc}/wican")
            log("an earlier run left its copy of the integration in place: the installed one is back")
        if args.integration:
            src = os.path.abspath(args.integration)
            if not os.path.isfile(os.path.join(src, "manifest.json")):
                raise RuntimeError(f"--integration: no manifest.json in {src}")
            if running:
                raise RuntimeError(f"--integration: {inst['unit']} is running; this run must be the one that starts it")
            swap_integration(args, inst, src)
            swapped = True
        rc, has = hb.pi(args.pi, f"grep -c async_step_reauth {cc}/wican/config_flow.py")
        check("[p0] the integration on the Pi has the re-authentication flow", has.strip().isdigit() and int(has.strip()) > 0,
              f"{cc}/wican" + ("" if swapped else " (the installed one: --integration puts another in for the run)"))
        if not running:
            log(f"{inst['unit']} is not running: starting it for this run")
            hb.pi(args.pi, f"sudo -n systemd-run --unit={inst['unit']} --collect -p User=meatpi "
                           f"-p WorkingDirectory=/home/meatpi {inst['bin']} -c {inst['config']}")
            started_ha = True
        wait_for(ha.up, 240, 5)
        check("[p0] Home Assistant answers", ha.up(), f"{ha.base} ({args.ha_install}: {inst['unit']})")
        if not ha.up():
            raise RuntimeError("no Home Assistant")
        if started_ha:
            time.sleep(20)              # the integrations finish loading behind the first answer
        ha.login(user, pw)
        code, cfg = ha.call("/api/config")
        log(f"Home Assistant {cfg.get('version') if isinstance(cfg, dict) else '?'}")
        titles = (args.dut_ip, f"wican_{device_id}.local")
        for e in [e for e in ha.entries() if e.get("title") in titles]:
            code, _ = ha.call(f"/api/config/config_entries/entry/{e['entry_id']}", method="DELETE")
            log(f"an entry for this device was there ({e.get('title')}): removed for the run ({code})")
            time.sleep(5)
        for f in flows(ha):
            ha.call("/api/config/config_entries/flow/" + f["flow_id"], method="DELETE")
        rc, pi_now = hb.pi(args.pi, "date -u +%s")
        dut_now = dut.now_s()
        check("[p0] the DUT's and the Pi's clocks within 60 s", abs(int(pi_now) - dut_now) < 60, f"{dut_now - int(pi_now):+d} s")

        # ---- p1 the device: the password on ---------------------------------------------
        print("== p1 the device: the admin password on")
        for name in SETTINGS:
            found[name] = dut.settings(name)
        saved_cfg = dut.get("/api/autopid/config")
        code, reg_before = dut.api("/api/webhook")
        reg_before = reg_before if code == 200 and isinstance(reg_before, dict) else {}
        files_before = dut.log_files()
        journal_before = dut.has_journal()
        dl = dict(found["data_logger"])
        dl.update({"enabled": True, "format": "jsonl", "autopid_log": "all"})
        dut.put_settings("data_logger", dl)
        apd = dict(found["autopid"])
        apd["enabled"] = True
        dut.put_settings("autopid", apd)
        wsm = json.loads(json.dumps(found["websocket_manager"]))
        for ch in wsm.get("channels", []):
            if ch.get("name") == "ws_cli":
                ch["enabled"] = True
        dut.put_settings("websocket_manager", wsm)
        brm = json.loads(json.dumps(found["bridge_manager"]))
        if not any(b.get("a") == "cli" and b.get("b") == "ws_cli" for b in brm.get("bridges", [])):
            brm.setdefault("bridges", []).append(
                {"name": "br_cli_ws", "a": "cli", "b": "ws_cli", "translator": "raw", "enabled": True})
            dut.put_settings("bridge_manager", brm)
        # the password is no setting (since 6.0.0-beta.18): it is set by its route, on the open device,
        # and the switch goes on with the restart below
        code, r = dut.api("/api/auth/password", "POST", {"new": BENCH_PW})
        check("[p1] the admin password is set by its route", code == 200 and isinstance(r, dict) and r.get("password_set") is True,
              f"{code} {str(r)[:80]}")
        hsm = dict(found["http_server_manager"])
        hsm.update({"auth_enabled": True})
        dut.put_settings("http_server_manager", hsm)
        dut.secret = BENCH_PW           # an open device ignores it; after the restart it is asked for
        check("[p1] the settings staged, submit and the planned restart", dut.submit_and_wait())
        t_back = time.time()
        code401, _ = hb.http(dut.base + "/api/status")
        check("[p1] the device asks for its password now (401 without one, 200 with it)",
              code401 == 401 and dut.api("/api/status")[0] == 200, f"{code401}")
        t0 = time.time()
        while time.time() - t0 < 120:
            code, scan = dut.api("/api/autopid/std_scan")
            if code == 200 and scan.get("status") == "idle" and time.time() - t_back >= 30:
                break
            time.sleep(3)
        cfg_row = {"groups": [{"name": hb.GROUP, "enabled": True, "period_ms": 1000}],
                   "pids": [{"name": hb.SEED_NAME, "type": "custom", "cmd": hb.ROW_CMD, "group": hb.GROUP,
                             "parameters": [{"name": hb.SEED_NAME, "expression": hb.ROW_EXPR, "unit": "rpm",
                                             "min": 0, "max": 16384}]}],
                   "filters": []}
        code, r = dut.api("/api/autopid/config", "PUT", cfg_row)
        check("[p1] the custom row EngineRPM (010C) applied", code == 200, f"{code} {str(r)[:80]}")
        lg = dut.get("/api/logger")
        check("[p1] the logger runs as jsonl on the card",
              bool(lg.get("enabled") and lg.get("storage_ok")) and lg.get("format") == "jsonl",
              json.dumps({k: lg.get(k) for k in ("enabled", "storage_ok", "format", "autopid_log", "file")}))
        check("[p1] live AutoPID rows reach the card (the simulator answers 010C)", hb.wait_written(dut, 5, 60) >= 5)

        # ---- p2 adding the device with the password on -------------------------------------
        print("== p2 adding the device to Home Assistant with the password on")
        code, flow = ha.call("/api/config/config_entries/flow", {"handler": "wican", "show_advanced_options": False})
        fid = flow.get("flow_id")
        res = flow_step(ha, fid, {"mdns": args.dut_ip, "host": args.dut_ip})
        check("[p2] the config flow asks for the device's password (step auth)",
              res.get("type") == "form" and res.get("step_id") == "auth",
              json.dumps({k: res.get(k) for k in ("type", "step_id", "reason", "errors")}))
        if res.get("type") == "create_entry":
            # an integration without the password step adds the device as if
            # it were open (the report's state): the entry is kept for the
            # checks below, which then say what does not work
            log("the entry was created without a question about the password")
        else:
            res = flow_step(ha, fid, {"password": BENCH_PW + "x"})
            check("[p2] a wrong password is refused in the form (invalid_auth)",
                  res.get("type") == "form" and (res.get("errors") or {}).get("base") == "invalid_auth",
                  json.dumps({k: res.get(k) for k in ("type", "step_id", "errors")}))
            res = flow_step(ha, fid, {"password": BENCH_PW})
        entry_id = (res.get("result") or {}).get("entry_id") if res.get("type") == "create_entry" else None
        check("[p2] the right password creates the entry", bool(entry_id),
              json.dumps({k: res.get(k) for k in ("type", "step_id", "reason", "errors")}))
        if not entry_id:
            raise RuntimeError("no entry: nothing to go on with")
        toks = dut.tokens() or []
        mine = [t for t in toks if TOKEN_NAME.match(str(t.get("name")))]
        ha_name = mine[0]["name"] if mine else None
        check("[p2] the device lists one token, named `Home Assistant <8 hex>`", len(toks) == 1 and len(mine) == 1, json.dumps(toks))
        def registered():
            code, r = dut.api("/api/webhook")
            return r if code == 200 and isinstance(r, dict) and r.get("url") and r.get("success_count", 0) > 0 else None

        reg = wait_for(registered, 90, 5)
        check("[p2] the webhook is registered on the device and a push delivered (the registration carried the token)",
              bool(reg), json.dumps({k: (reg or dut.get("/api/webhook")).get(k) for k in ("status", "success_count", "fail_count")}))
        wait_for(lambda: auth_of(ha, entry_id)[1].get("api_level") == 6, 60)
        auth, caps, diag = auth_of(ha, entry_id)
        check("[p2] the entry keeps a token and the device does not ask", auth == {"token_stored": True, "auth_required": False},
              json.dumps(auth))
        entry_data = (diag.get("entry") or {}).get("data") or {}
        dump = json.dumps(diag)
        check("[p2] the diagnostics show neither the token nor the password",
              entry_data.get("token") == "**REDACTED**" and "password" not in entry_data and "wct_" not in dump
              and BENCH_PW not in dump, json.dumps({k: entry_data.get(k) for k in ("token", "password")}))
        check("[p2] the probe finds firmware 6 with the data logger (not legacy firmware)",
              caps.get("api_level") == 6 and "data_logger" in (caps.get("components") or []),
              f"api_level {caps.get('api_level')}, {len(caps.get('components') or [])} components")
        entity = wait_for(lambda: hb.entity_for(ha, entry_id, "_enginerpm"), 120, 5)
        check("[p2] Home Assistant has the EngineRPM sensor from the push", bool(entity), str(entity))
        if not entity:
            raise RuntimeError("no entity for the seeded parameter: nothing to import into")
        button = next((e for e in (ha.diagnostics(entry_id) or {}).get("entities", {})
                       if e.startswith("button.") and e.endswith("_catch_up_history")), None)
        check("[p2] the control buttons are there (Catch up history)", bool(button), str(button))
        if not button:
            raise RuntimeError("no Catch up history button")
        wait_for(lambda: hb.last_finished(ha, entry_id), 30)     # the pull the first probe books

        # ---- p3 the catch-up with the password on ---------------------------------------------
        print("== p3 the history catch-up with the password on")
        uses0 = next((t.get("uses", 0) for t in dut.tokens() or [] if t.get("name") == ha_name), 0)
        # The recorder makes an hour for this sensor by itself from live states
        # (an earlier run's, or another stage's on the same Home Assistant), and
        # the catch-up imports nothing older than the newest hour it finds
        # there: the seeded hours start from a sensor without any.
        past_the_hour_edge(dut)
        stale = sorted(ha.statistics(entity, dut.now_s() - 24 * 3600))
        ha.ws_call({"type": "recorder/clear_statistics", "statistic_ids": [entity]})
        if stale:
            gone = wait_for(lambda: not ha.statistics(entity, dut.now_s() - 24 * 3600), 30)
            check("[p3] the hours the recorder held for this sensor from before the run are deleted first", bool(gone),
                  json.dumps([time.strftime("%H:%M", time.gmtime(h)) + "Z" for h in stale]))
        exp3 = seed_and_catch_up("p3", dut, ha, entry_id, entity, button, 3)
        uses1 = next((t.get("uses", 0) for t in dut.tokens() or [] if t.get("name") == ha_name), 0)
        check("[p3] the reads went on the token (its uses on the device grew)", uses1 > uses0, f"{uses0} -> {uses1}")
        metric("p3_token_uses", uses1)

        # ---- p4 a token that stopped working ---------------------------------------------------
        print("== p4 a token that stopped working: the re-authentication dialog")
        created0 = next((t.get("created", 0) for t in dut.tokens() or [] if t.get("name") == ha_name), 0)
        code, _ = dut.api("/api/auth/token?name=" + urllib.parse.quote(ha_name or "-"), "DELETE")
        check("[p4] the token revoked on the device (with the password)", code == 200 and dut.tokens() == [], f"{code} {dut.tokens()}")
        pushes0 = dut.get("/api/webhook").get("success_count", 0)
        code, r = ha.press(button)
        log(f"the button with the dead token: HTTP {code} {str(r)[:120]}")
        mine = wait_for(lambda: [f for f in flows(ha, entry_id) if f["source"] == "reauth"], 40)
        check("[p4] Home Assistant opens a re-authentication flow for the entry", bool(mine) and mine[0]["step_id"] == "reauth_confirm",
              json.dumps(mine))
        ha.press(button)
        time.sleep(6)
        again = [f for f in flows(ha, entry_id) if f["source"] == "reauth"]
        check("[p4] a second refused request opens no second flow", len(again) == 1, json.dumps(again))
        auth, caps, _ = auth_of(ha, entry_id)
        check("[p4] the diagnostics say the device asks (a token is stored, it is refused)",
              auth == {"token_stored": True, "auth_required": True}, json.dumps(auth))
        check("[p4] the device's capabilities are kept, not dropped to legacy firmware", caps.get("api_level") == 6,
              f"api_level {caps.get('api_level')}")
        issues = [i.get("issue_id") for i in (ha.ws_call({"type": "repairs/list_issues"}).get("issues") or [])
                  if i.get("domain") == "wican"]
        check("[p4] no 'device unreachable' repair is raised for a device that answers",
              not any("webhook" in str(i) for i in issues), json.dumps(issues))
        pushes1 = wait_for(lambda: (lambda n: n if n > pushes0 else 0)(dut.get("/api/webhook").get("success_count", 0)), 45, 5)
        check("[p4] the device's own pushes go on meanwhile", bool(pushes1), f"{pushes0} -> {pushes1}")
        if again:
            res = flow_step(ha, again[0]["flow_id"], {"password": "not-" + BENCH_PW})
            check("[p4] the dialog refuses a wrong password (invalid_auth)",
                  res.get("type") == "form" and (res.get("errors") or {}).get("base") == "invalid_auth",
                  json.dumps({k: res.get(k) for k in ("type", "step_id", "errors")}))
            res = flow_step(ha, again[0]["flow_id"], {"password": BENCH_PW})
            check("[p4] the dialog takes the right password (reauth_successful)",
                  res.get("type") == "abort" and res.get("reason") == "reauth_successful",
                  json.dumps({k: res.get(k) for k in ("type", "reason", "errors")}))
        wait_for(lambda: (lambda a, c, _d: a.get("token_stored") and not a.get("auth_required") and c.get("api_level") == 6)(
            *auth_of(ha, entry_id)), 60)
        auth, caps, _ = auth_of(ha, entry_id)
        check("[p4] after the reload the entry holds a token, the device does not ask, firmware 6",
              auth == {"token_stored": True, "auth_required": False} and caps.get("api_level") == 6,
              json.dumps([auth, caps.get("api_level")]))
        toks = dut.tokens() or []
        check("[p4] the device lists the new token under the same name",
              len(toks) == 1 and toks[0].get("name") == ha_name and toks[0].get("created", 0) >= created0, json.dumps(toks))
        check("[p4] no flow is left open", flows(ha, entry_id) == [], json.dumps(flows(ha, entry_id)))
        wait_for(lambda: hb.last_finished(ha, entry_id), 30)     # the pull the reload's probe books
        exp4 = seed_and_catch_up("p4", dut, ha, entry_id, entity, button, 2)
        stats = ha.statistics(entity, min(exp3) - 3600)
        check("[p4] the hour imported before is still there", all(h in stats for h in exp3), json.dumps(sorted(stats)))
        del exp4

        # ---- p5 removing the entry ----------------------------------------------------------------
        print("== p5 removing the entry")
        code, _ = ha.call(f"/api/config/config_entries/entry/{entry_id}", method="DELETE")
        check("[p5] the entry removed", code == 200, str(code))
        gone = wait_for(lambda: dut.tokens() == [], 40)
        check("[p5] Home Assistant gave its token back to the device", bool(gone), json.dumps(dut.tokens()))
        cleared = wait_for(lambda: not dut.get("/api/webhook").get("url"), 40)
        check("[p5] the device's webhook is cleared", bool(cleared), str(dut.get("/api/webhook").get("url"))[:60])
        entry_id = None
    except Exception as e:  # noqa: BLE001
        check("[run] no exception", False, f"{type(e).__name__}: {e}")
    finally:
        # ---- p6 restore -------------------------------------------------------------------------
        print("== p6 restore")
        try:
            if ha is not None and ha.token:
                for f in flows(ha):
                    ha.call("/api/config/config_entries/flow/" + f["flow_id"], method="DELETE")
                if entry_id:
                    code, _ = ha.call(f"/api/config/config_entries/entry/{entry_id}", method="DELETE")
                    log(f"the entry this run added is removed: {code}")
                    time.sleep(8)
                if entity:
                    ha.ws_call({"type": "recorder/clear_statistics", "statistic_ids": [entity]})
                    log(f"the statistics of {entity} deleted")
            for t in dut.tokens() or []:
                code, _ = dut.api("/api/auth/token?name=" + urllib.parse.quote(t["name"]), "DELETE")
                log(f"the token '{t['name']}' left on the device revoked: {code}")
            ring_end = dut.e_lines()
            new_e = [ln for ln in (ring_end or []) if ln not in ring0]
            check("[p6] no E line from the components involved during the run", ring_end is not None and not new_e,
                  "; ".join(new_e[:4]))
            if saved_cfg is not None:
                code, r = dut.api("/api/autopid/config", "PUT", saved_cfg)
                check("[p6] the AutoPID table as found", code == 200, str(code))
            if reg_before is not None:
                if reg_before.get("url"):
                    dut.api("/api/webhook", "POST", {"url": reg_before["url"], "enabled": bool(reg_before.get("enabled", True)),
                                                    "interval": reg_before.get("interval", hb.PUSH_INTERVAL),
                                                    "manual_override": False})
                elif dut.get("/api/webhook").get("url"):
                    code, _ = dut.api("/api/webhook", "DELETE")
                    log(f"the webhook registration deleted (none was there before): {code}")
            if dut.secret:
                # the password leaves the device by its route: the device is open from then on
                code, r = dut.api("/api/auth/password", "POST", {"current": dut.secret, "new": ""})
                log(f"the admin password removed: {code} {str(r)[:80]}")
            changed = False
            for name in SETTINGS:
                if name in found and found[name] != dut.settings(name):
                    dut.put_settings(name, found[name])
                    changed = True
            if changed:
                check("[p6] the settings as found (the password off) and the planned restart", dut.submit_and_wait())
            if found:
                code_open, _ = hb.http(dut.base + "/api/status")
                _, state = hb.http(dut.base + "/api/auth/state")
                check("[p6] the device asks for no password again and stores none",
                      code_open == 200 and isinstance(state, dict) and state.get("password_set") is False,
                      f"{code_open} {str(state)[:80]}")
                check("[p6] no token is left on the device", dut.tokens() == [], json.dumps(dut.tokens()))
            if files_before is not None:
                gone = 0
                for name in dut.log_files():
                    if name not in files_before:
                        code, _ = dut.api("/api/fs/file?path=" + urllib.parse.quote("/sd/logs/" + name), "DELETE")
                        gone += code in (200, 204)
                log(f"{gone} log file(s) of this run deleted from the card")
                # the logger is off again here (the settings as found, the restart behind them)
                code = dut.remove_journal_made_here(journal_before)
                if code is not None:
                    check("[p6] the clock journal the logger made in this run on a card without one is removed",
                          code == 200 and dut.has_journal() is False, f"HTTP {code}")
            if unexpected0 is not None:
                hist1 = dut.get("/api/restart/history")
                check("[p6] no unexpected reset", hist1.get("unexpected_resets", 0) == unexpected0,
                      f"{unexpected0} -> {hist1.get('unexpected_resets')}, planned restarts by this run: {dut.restarts}")
            if started_ha and not args.keep_ha:
                hb.pi(args.pi, f"sudo -n systemctl stop {inst['unit']}")
                log(f"{inst['unit']} stopped (this run started it)")
            if swapped and not args.keep_ha:
                time.sleep(3)
                rc, out = hb.pi(args.pi, f"test -d {cc}/wican.installed && rm -rf {cc}/wican && mv {cc}/wican.installed {cc}/wican "
                                         f"&& grep -c version {cc}/wican/manifest.json")
                check("[p6] the installed integration is back in place", rc == 0, out.strip()[:80])
            elif swapped:
                log(f"the run's copy of the integration stays in place (--keep-ha): the installed one is {cc}/wican.installed")
        except Exception as e:  # noqa: BLE001
            check("[p6] restore", False, f"{type(e).__name__}: {e}")
        with open(os.path.join(logdir, "summary.json"), "w", encoding="utf-8") as f:
            json.dump({"fails": hb.fails, "secs": round(time.time() - t_start)}, f, indent=1)
        print(f"log dir: {logdir}")
        print(f"{round(time.time() - t_start)} s, planned restarts: {dut.restarts}")
        if hb.fails:
            print(f"HA PASSWORD FAIL: {len(hb.fails)} failed: " + "; ".join(hb.fails[:6]))
        else:
            print("HA PASSWORD PASS")
    return 1 if hb.fails else 0


if __name__ == "__main__":
    sys.exit(main())
