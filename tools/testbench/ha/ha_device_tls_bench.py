#!/usr/bin/env python3
"""Home Assistant and a device with its encrypted connection -> HA TLS PASS.

Since 6.0.0-beta.18 the unit answers at https:// (port 443) with a
certificate it made for itself, and it can send plain http from the home
network on to https. The Home Assistant integration keeps the certificate's
SHA-256 at the first contact and from then on speaks https to the unit, to
that certificate only (item C5 of the EU cybersecurity list). This bench
runs that against a real Home Assistant on rpi001 and the bench WiCAN PRO,
with a real TLS handshake on both sides:

  p0  the rig: the unit is open, serves https and names its certificate
      (the handshake's SHA-256 is the fingerprint the state route shows),
      plain http is served; the Home Assistant is up (started here when it
      is not, with `--integration` on a copy of the integration under
      test), no entry for this unit
  p1  adding the device: the entry is created without a question, it keeps
      the unit's fingerprint (the diagnostics' `tls` block and the entry's
      data), the probe finds firmware 6, the webhook is registered and a
      push delivered
  p2  "Plain http from the home network: Redirected" on the unit (one
      planned restart): a request in clear from the bench is 307 with the
      https address, so everything Home Assistant gets answered from here
      on went over https: a button press (Sync time), a reload of the entry
      (the probe and the registration again), and the same certificate
  p3  the entry removed and the device added again while it redirects: the
      removal clears the unit's webhook, the config flow keeps the
      certificate, the registration works
  p4  another certificate: with the Home Assistant stopped, the fingerprint
      in its stored entry is replaced by one the unit never had (what a
      factory reset of the unit looks like from the Home Assistant, without
      resetting the bench unit). After its start: ONE re-authentication
      flow at the step `certificate` that shows the kept and the shown
      fingerprint, the diagnostics say so, no "unreachable" repair, the
      unit's pushes go on; Submit keeps the shown one, the flow is gone and
      the probe finds firmware 6 again
  p5  HTTPS switched off on the unit (one planned restart, plain http
      served again): after a reload the flow is at `certificate_off`, no
      "unreachable" repair; Submit drops the certificate and the entry
      speaks plain http (the probe finds firmware 6, the webhook registers)
  p6  HTTPS switched on again (the settings as found, one planned
      restart): after a reload the entry keeps the certificate again,
      without a question, and it is the same one
  p7  removing the entry clears the unit's webhook
  p8  restore: the unit's web server settings and webhook settings as found
      (a registration sets the push interval), the card's log folder as
      found (this run writes nothing there), the statistics the recorder
      made from this run's sensors deleted, no unexpected reset,
      no E line on the console during the run; the Home Assistant stopped
      when this run started it and its installed integration back in place

  python tools/testbench/ha/ha_device_tls_bench.py --dut localhost:18086 \
      --tls localhost:18443 --dut-ip <the unit on the bench AP> \
      [--integration <folder with manifest.json>] [--console <capture>] \
      [--restore-only]

Needs: the DUT on the bench AP through rpi001 (two tunnels: its port 80 and
its port 443), a Home Assistant on rpi001 (`--ha-install fresh` or `bench`).
Four planned restarts of the unit (three of the legs, one for the restore of
the webhook settings), one restart of the Home Assistant, about 3 minutes. If the run dies with plain http sent on or HTTPS off:
`--restore-only` (with the two tunnels up) puts `https` on and `plain_http`
to `serve` again, over whichever of the two links answers; the unit's page
does the same (All Settings > Web server). Verdict line: HA TLS PASS / FAIL.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, os.path.join(HERE, "..", "wifi"))
import ha_admin_password_bench as pw  # noqa: E402
import ha_history_backfill_bench as hb  # noqa: E402
import https_bench as hs  # noqa: E402

check, log, metric = hb.check, hb.log, hb.metric
flows, flow_step, wait_for = pw.flows, pw.flow_step, pw.wait_for

FAKE = "5a" * 32                 # a fingerprint the unit never had
E_TAGS_IGNORED = ()              # no E line is expected from anything
PIN_EDIT = '''
import json, sys
path, entry_id, value = sys.argv[1:4]
doc = json.load(open(path, encoding="utf-8"))
hit = 0
for e in doc["data"]["entries"]:
    if e.get("entry_id") == entry_id:
        e["data"]["tls_fingerprint"] = value
        hit += 1
json.dump(doc, open(path, "w", encoding="utf-8"), indent=2)
print("edited", hit)
'''


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):   # a 307 is an answer here, not a way
        return None


def request(url, method="GET", body=None, timeout=15):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=hs.no_check()))
    try:
        with opener.open(req, timeout=timeout) as r:
            code, text = r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode("utf-8", "replace")
    if text.strip().startswith(("{", "[")):
        try:
            return code, json.loads(text)
        except ValueError:
            pass
    return code, text


class Dut(hb.Dut):
    """The backfill bench's Dut on two tunnels: in clear, and over https once
    the unit sends plain http on."""

    def __init__(self, clear, tls):
        super().__init__(clear)
        self.clear, self.secure = "http://" + clear, "https://" + tls

    def use_tls(self, on):
        self.base = self.secure if on else self.clear

    def api(self, path, method="GET", body=None, timeout=15, tries=3):
        last = None
        for _ in range(tries):
            try:
                return request(self.base + path, method, body, timeout)
            except (urllib.error.URLError, OSError, ValueError) as e:
                last = e
                time.sleep(2)
        return 0, str(last)

    def submit(self, tls_after, window=150):
        """Submit over the link in use, then wait for the unit on the link
        the new settings leave."""
        code, r = self.api("/api/settings/submit", "POST", {})
        if code != 200:
            raise RuntimeError(f"submit: {code} {r}")
        self.use_tls(tls_after)
        if not (isinstance(r, dict) and r.get("reboot")):
            log("submit: nothing to apply, no restart")
            return True
        self.restarts += 1
        t0 = time.time()
        time.sleep(6)
        while time.time() - t0 < window:
            code, _ = self.api("/api/info", timeout=5, tries=1)
            if code == 200:
                time.sleep(5)
                log(f"the DUT is back {time.time() - t0:.0f} s after the submit")
                return True
            time.sleep(2)
        return False

    def https_state(self):
        code, st = self.api("/api/auth/state")
        return (st.get("https") or {}) if code == 200 and isinstance(st, dict) else {}


def shown_fingerprint(tls):
    """The SHA-256 of the certificate a handshake with the unit shows."""
    s = hs.Link(tls, tls=True).open()
    try:
        return ":".join("%02X" % b for b in hashlib.sha256(s.getpeercert(binary_form=True)).digest())
    finally:
        s.close()


def tls_of(ha, entry_id):
    d = ha.diagnostics(entry_id) or {}
    return d.get("tls") or {}, d.get("capabilities") or {}, d


def repairs(ha):
    return [i.get("issue_id") for i in (ha.ws_call({"type": "repairs/list_issues"}).get("issues") or [])
            if i.get("domain") == "wican"]


def registered(dut):
    code, r = dut.api("/api/webhook")
    return r if code == 200 and isinstance(r, dict) and r.get("url") and r.get("success_count", 0) > 0 else None


def sd_logs(dut):
    """The names in /sd/logs, None without a card."""
    code, r = dut.api("/api/fs/list?path=/sd/logs")
    if code != 200 or not isinstance(r, dict):
        return None
    return sorted(e.get("name") for e in r.get("entries", []) if isinstance(e, dict))


def console_e_lines(path):
    """The E lines the unit wrote on its console during the run."""
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        return [ln.strip()[:160] for ln in f if " E (" in ln and not any(t + ":" in ln for t in E_TAGS_IGNORED)]


def ha_start(args, inst):
    hb.pi(args.pi, f"sudo -n systemd-run --unit={inst['unit']} --collect -p User=meatpi "
                   f"-p WorkingDirectory=/home/meatpi {inst['bin']} -c {inst['config']}")


def link_that_answers(dut):
    """The Dut on whichever of its two links the unit answers: in clear
    (HTTPS off, or plain http served) or over https (plain http sent on)."""
    for on in (False, True):
        dut.use_tls(on)
        if dut.api("/api/info", timeout=5, tries=1)[0] == 200:
            return True
    return False


def restore_only(dut):
    """The web server's two settings on their defaults again, whatever a run left."""
    if not link_that_answers(dut):
        print("HA TLS FAIL: the unit answers neither in clear nor over https (a password? the tunnels?)")
        return 1
    s = dut.settings("http_server_manager")
    if s.get("https") is not True or s.get("plain_http") != "serve":
        dut.put_settings("http_server_manager", {**s, "https": True, "plain_http": "serve"})
        if not dut.submit(tls_after=False):
            print("HA TLS FAIL: the unit did not come back after the submit")
            return 1
    print("restored: https on, plain_http serve (the entry in Home Assistant and the unit's webhook are not touched)")
    return 0


def add_device(ha, address):
    code, flow = ha.call("/api/config/config_entries/flow", {"handler": "wican", "show_advanced_options": False})
    res = flow_step(ha, flow.get("flow_id"), {"mdns": address, "host": address})
    return res, ((res.get("result") or {}).get("entry_id") if res.get("type") == "create_entry" else None)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", default="localhost:18086", help="the DUT's port 80 as reached from here (an ssh tunnel through the Pi)")
    ap.add_argument("--tls", default="localhost:18443", help="the DUT's port 443 as reached from here (a second tunnel)")
    ap.add_argument("--dut-ip", default="10.42.1.41", help="the DUT's address on the bench AP (what Home Assistant uses)")
    ap.add_argument("--pi", default="rpi001")
    ap.add_argument("--ha", default=None, help="the Home Assistant's base URL from here (default: http://<pi LAN ip>:8123)")
    ap.add_argument("--ha-install", choices=sorted(pw.HA_INSTALLS), default="fresh")
    ap.add_argument("--ha-user")
    ap.add_argument("--ha-pass")
    ap.add_argument("--integration", default=None,
                    help="a folder with the integration under test (manifest.json in it): copied to the Pi for the run, "
                         "the installed one put back afterwards; this run must then be the one that starts the Home Assistant")
    ap.add_argument("--console", default=None, help="the capture of the unit's serial console of this run (its E lines are counted)")
    ap.add_argument("--keep-ha", action="store_true", help="leave the Home Assistant running and the run's integration in place")
    ap.add_argument("--restore-only", action="store_true",
                    help="no run: `https` on and `plain_http` on `serve` again on the unit, over whichever link answers")
    ap.add_argument("--logdir", default=None)
    args = ap.parse_args()
    if args.restore_only:
        return restore_only(Dut(args.dut, args.tls))
    inst = pw.HA_INSTALLS[args.ha_install]
    cc = f"{inst['config']}/custom_components"
    logdir = args.logdir or os.path.join(hb.REPO, "test-reports", "logs", "hatls_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(logdir, exist_ok=True)

    dut = Dut(args.dut, args.tls)
    clear = hs.Link(args.dut)
    t_start = time.time()
    found, hooks0, files0, unexpected0 = None, None, None, None
    button = None
    ha, entry_id = None, None
    started_ha = swapped = False
    user = pw_ha = None

    def ha_up(leg):
        wait_for(ha.up, 240, 5)
        check(f"[{leg}] Home Assistant answers", ha.up(), f"{ha.base} ({args.ha_install}: {inst['unit']})")
        if not ha.up():
            raise RuntimeError("no Home Assistant")
        time.sleep(20)                  # the integrations finish loading behind the first answer
        ha.login(user, pw_ha)

    try:
        # ---- p0 the rig -------------------------------------------------------------------
        print("== p0 the rig")
        code, st = dut.api("/api/auth/state")
        https = (st.get("https") or {}) if code == 200 and isinstance(st, dict) else {}
        fp = https.get("fingerprint") or ""
        check("[p0] the unit is open, serves https and names its certificate",
              code == 200 and st.get("required") is False and https.get("running") is True and bool(hs.FP_RE.match(fp)),
              f"{code} required {st.get('required') if isinstance(st, dict) else '?'}, https {json.dumps(https)[:160]}")
        if not (code == 200 and https.get("running") is True and hs.FP_RE.match(fp)):
            raise RuntimeError("a unit without https (6.0.0-beta.18 has it), or one that asks for a password")
        if https.get("plain_http") != "serve":
            raise RuntimeError("plain http is sent on already (a run that died?): put `plain_http` back to `serve` first")
        shown = shown_fingerprint(args.tls)
        check("[p0] the certificate of a handshake is the one the unit names", shown == fp, f"{shown[:23]}... / {fp[:23]}...")
        info = dut.get("/api/info")
        device_id = info.get("device_id")
        found = dut.settings("http_server_manager")
        hooks0 = dut.settings("ha_webhooks")
        files0 = sd_logs(dut)
        unexpected0 = dut.get("/api/restart/history").get("unexpected_resets", 0)

        rc, pi_lan = hb.pi(args.pi, "hostname -I | awk '{print $1}'")
        ha = hb.Ha(args.ha or f"http://{pi_lan.strip().splitlines()[-1]}:8123")
        user, pw_ha = args.ha_user, args.ha_pass
        if not (user and pw_ha):
            if inst["login"]:
                rc, out = hb.pi(args.pi, f"cat {inst['login']}")
                cred = json.loads(out)
                user, pw_ha = cred.get("username") or cred.get("user"), cred.get("password")
            elif os.path.exists(hb.CRED_FILE):
                with open(hb.CRED_FILE) as f:
                    cred = json.load(f)
                user, pw_ha = cred.get("user"), cred.get("password")
        if not (user and pw_ha):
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
            pw.swap_integration(args, inst, src)
            swapped = True
        rc, has = hb.pi(args.pi, f"test -f {cc}/wican/device_tls.py && echo has")
        check("[p0] the integration on the Pi keeps a device's certificate (device_tls.py)", "has" in has,
              f"{cc}/wican" + ("" if swapped else " (the installed one: --integration puts another in for the run)"))
        if running:
            raise RuntimeError(f"{inst['unit']} is running: this run restarts the Home Assistant and must be the one that starts it")
        log(f"{inst['unit']} is not running: starting it for this run")
        ha_start(args, inst)
        started_ha = True
        ha_up("p0")
        code, cfg = ha.call("/api/config")
        log(f"Home Assistant {cfg.get('version') if isinstance(cfg, dict) else '?'}")
        titles = (args.dut_ip, f"wican_{device_id}.local")
        for e in [e for e in ha.entries() if e.get("title") in titles]:
            code, _ = ha.call(f"/api/config/config_entries/entry/{e['entry_id']}", method="DELETE")
            log(f"an entry for this device was there ({e.get('title')}): removed for the run ({code})")
            time.sleep(5)
        for f in flows(ha):
            ha.call("/api/config/config_entries/flow/" + f["flow_id"], method="DELETE")

        # ---- p1 adding the device ----------------------------------------------------------
        print("== p1 adding the device: its certificate is kept")
        res, entry_id = add_device(ha, args.dut_ip)
        check("[p1] the config flow creates the entry without a question", bool(entry_id),
              json.dumps({k: res.get(k) for k in ("type", "step_id", "reason", "errors")}))
        if not entry_id:
            raise RuntimeError("no entry: nothing to go on with")
        wait_for(lambda: tls_of(ha, entry_id)[1].get("api_level") == 6, 60)
        tls, caps, diag = tls_of(ha, entry_id)
        check("[p1] the entry keeps the unit's certificate (the diagnostics show its fingerprint)",
              tls == {"certificate_kept": True, "fingerprint": fp, "certificate_changed": False}, json.dumps(tls)[:200])
        kept = ((diag.get("entry") or {}).get("data") or {}).get("tls_fingerprint")
        check("[p1] the entry's data holds it as plain hex, readable in the diagnostics (it is no secret)",
              kept == fp.replace(":", "").lower(), str(kept)[:24])
        check("[p1] the probe finds firmware 6", caps.get("api_level") == 6,
              f"api_level {caps.get('api_level')}, {len(caps.get('components') or [])} components")
        reg = wait_for(lambda: registered(dut), 90, 5)
        check("[p1] the webhook is registered on the unit and a push delivered", bool(reg),
              json.dumps({k: (reg or dut.get("/api/webhook")).get(k) for k in ("status", "success_count", "fail_count")}))
        button = next((e for e in (diag.get("entities") or {}) if e.startswith("button.") and e.endswith("_sync_time")), None)
        check("[p1] the control buttons are there (Sync time)", bool(button), str(button))

        # ---- p2 plain http sent on ---------------------------------------------------------
        print("== p2 the unit sends plain http on to https")
        dut.put_settings("http_server_manager", {**found, "plain_http": "redirect"})
        check("[p2] `plain_http` on `redirect`, submit and the planned restart", dut.submit(tls_after=True))
        r = clear.ask("GET", "/api/status", host=args.dut_ip)
        check("[p2] a request in clear from the home network is 307 with the https address",
              r is not None and r.status == 307 and r.headers.get("location") == f"https://{args.dut_ip}/api/status",
              f"{r.status if r else None} {r.headers.get('location') if r else ''}")
        check("[p2] the certificate is the same after the restart", dut.https_state().get("fingerprint") == fp)
        time.sleep(10)                  # the unit's first push after its start
        code, r = ha.press(button) if button else (0, "no button")
        check("[p2] a button of the device works from Home Assistant (it can only have gone over https)",
              code == 200, f"{button} {code} {str(r)[:100]}")
        pushes0 = dut.get("/api/webhook").get("success_count", 0)
        code, r = ha.reload(entry_id)
        check("[p2] the entry reloaded", code == 200, f"{code} {str(r)[:80]}")
        wait_for(lambda: tls_of(ha, entry_id)[1].get("api_level") == 6, 60)
        tls, caps, _ = tls_of(ha, entry_id)
        check("[p2] after the reload: firmware 6 again, the certificate kept, nobody asked",
              caps.get("api_level") == 6 and tls.get("certificate_kept") is True and not tls.get("certificate_changed")
              and flows(ha, entry_id) == [], json.dumps([caps.get("api_level"), tls, flows(ha, entry_id)])[:240])
        pushes1 = wait_for(lambda: (lambda n: n if n > pushes0 else 0)(dut.get("/api/webhook").get("success_count", 0)), 60, 5)
        check("[p2] the unit's pushes go on", bool(pushes1), f"{pushes0} -> {pushes1}")
        check("[p2] no repair is raised", not any("webhook" in str(i) for i in repairs(ha)), json.dumps(repairs(ha)))

        # ---- p3 removed and added again while it redirects -----------------------------------
        print("== p3 the device removed and added again while it redirects")
        code, _ = ha.call(f"/api/config/config_entries/entry/{entry_id}", method="DELETE")
        entry_id = None
        cleared = wait_for(lambda: not dut.get("/api/webhook").get("url"), 40)
        check("[p3] the removal cleared the unit's webhook (over https)", code == 200 and bool(cleared),
              f"{code} {str(dut.get('/api/webhook').get('url'))[:60]}")
        res, entry_id = add_device(ha, args.dut_ip)
        check("[p3] the config flow creates the entry of a device that redirects", bool(entry_id),
              json.dumps({k: res.get(k) for k in ("type", "step_id", "reason", "errors")}))
        if not entry_id:
            raise RuntimeError("no entry: nothing to go on with")
        wait_for(lambda: tls_of(ha, entry_id)[1].get("api_level") == 6, 60)
        tls, caps, _ = tls_of(ha, entry_id)
        check("[p3] it keeps the certificate and the probe finds firmware 6",
              tls.get("fingerprint") == fp and caps.get("api_level") == 6, json.dumps([tls, caps.get("api_level")])[:200])
        check("[p3] the webhook is registered and a push delivered", bool(wait_for(lambda: registered(dut), 90, 5)))

        # ---- p4 another certificate ------------------------------------------------------------
        print("== p4 the unit does not show the certificate Home Assistant kept")
        hb.pi(args.pi, f"sudo -n systemctl stop {inst['unit']}")
        time.sleep(3)
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", args.pi,
                            f"python3 - {inst['config']}/.storage/core.config_entries {entry_id} {FAKE}"],
                           input=PIN_EDIT.encode(), capture_output=True, timeout=60)
        check("[p4] the kept fingerprint replaced in the stopped Home Assistant's entry (one the unit never had)",
              r.returncode == 0 and b"edited 1" in r.stdout, (r.stdout + r.stderr).decode(errors="replace").strip()[:120])
        pushes0 = dut.get("/api/webhook").get("success_count", 0)
        ha_start(args, inst)
        ha_up("p4")
        fake_text = ":".join(FAKE[i:i + 2] for i in range(0, 64, 2)).upper()
        mine = wait_for(lambda: [f for f in flows(ha, entry_id) if f["source"] == "reauth"], 90)
        check("[p4] Home Assistant opens ONE re-authentication flow, at the step `certificate`",
              len(mine or []) == 1 and mine[0]["step_id"] == "certificate", json.dumps(mine))
        tls, caps, _ = tls_of(ha, entry_id)
        check("[p4] the diagnostics say the certificate changed, and still show the kept one",
              tls == {"certificate_kept": True, "fingerprint": fake_text, "certificate_changed": True}, json.dumps(tls)[:200])
        check("[p4] no 'device unreachable' repair is raised for a device that answers",
              not any("webhook" in str(i) for i in repairs(ha)), json.dumps(repairs(ha)))
        pushes1 = wait_for(lambda: (lambda n: n if n > pushes0 else 0)(dut.get("/api/webhook").get("success_count", 0)), 90, 5)
        check("[p4] the unit's own pushes go on meanwhile", bool(pushes1), f"{pushes0} -> {pushes1}")
        if mine:
            code, form = ha.call("/api/config/config_entries/flow/" + mine[0]["flow_id"])
            ph = (form.get("description_placeholders") or {}) if isinstance(form, dict) else {}
            check("[p4] the dialog shows the kept fingerprint and the one the unit shows now",
                  ph.get("kept") == fake_text and ph.get("shown") == fp, json.dumps(ph)[:240])
            res = flow_step(ha, mine[0]["flow_id"], {})
            check("[p4] Submit keeps the shown certificate (certificate_accepted)",
                  res.get("type") == "abort" and res.get("reason") == "certificate_accepted",
                  json.dumps({k: res.get(k) for k in ("type", "reason", "errors")}))
        wait_for(lambda: (lambda t, c, _d: t.get("fingerprint") == fp and not t.get("certificate_changed")
                          and c.get("api_level") == 6)(*tls_of(ha, entry_id)), 60)
        tls, caps, _ = tls_of(ha, entry_id)
        check("[p4] after the reload: the unit's certificate kept, firmware 6, no flow left",
              tls == {"certificate_kept": True, "fingerprint": fp, "certificate_changed": False}
              and caps.get("api_level") == 6 and flows(ha, entry_id) == [],
              json.dumps([tls, caps.get("api_level"), flows(ha, entry_id)])[:260])

        # ---- p5 HTTPS switched off on the unit ---------------------------------------------------
        print("== p5 HTTPS switched off on the unit")
        dut.put_settings("http_server_manager", {**found, "https": False, "plain_http": "serve"})
        check("[p5] `https` off (plain http served), submit and the planned restart", dut.submit(tls_after=False))
        check("[p5] the unit says so in clear", dut.https_state().get("running") is False, json.dumps(dut.https_state())[:120])
        ha.reload(entry_id)
        mine = wait_for(lambda: [f for f in flows(ha, entry_id) if f["source"] == "reauth"], 90)
        check("[p5] Home Assistant asks, at the step `certificate_off`",
              len(mine or []) == 1 and mine[0]["step_id"] == "certificate_off", json.dumps(mine))
        check("[p5] no 'device unreachable' repair is raised beside the question",
              not any("webhook" in str(i) for i in repairs(ha)), json.dumps(repairs(ha)))
        tls, _, _ = tls_of(ha, entry_id)
        check("[p5] the certificate is still kept until the user has decided",
              tls.get("certificate_kept") is True and tls.get("certificate_changed") is True, json.dumps(tls)[:160])
        if mine:
            res = flow_step(ha, mine[0]["flow_id"], {})
            check("[p5] Submit drops the certificate (certificate_dropped)",
                  res.get("type") == "abort" and res.get("reason") == "certificate_dropped",
                  json.dumps({k: res.get(k) for k in ("type", "reason", "errors")}))
        wait_for(lambda: (lambda t, c, _d: not t.get("certificate_kept") and c.get("api_level") == 6)(*tls_of(ha, entry_id)), 60)
        tls, caps, _ = tls_of(ha, entry_id)
        check("[p5] the entry speaks plain http again: no certificate kept, firmware 6, no flow left",
              tls == {"certificate_kept": False, "fingerprint": None, "certificate_changed": False}
              and caps.get("api_level") == 6 and flows(ha, entry_id) == [],
              json.dumps([tls, caps.get("api_level"), flows(ha, entry_id)])[:260])

        # ---- p6 HTTPS switched on again ---------------------------------------------------------
        print("== p6 HTTPS switched on again")
        dut.put_settings("http_server_manager", found)
        check("[p6] the web server's settings as found, submit and the planned restart", dut.submit(tls_after=False))
        check("[p6] the unit shows the same certificate as before", dut.https_state().get("fingerprint") == fp
              and shown_fingerprint(args.tls) == fp)
        ha.reload(entry_id)
        wait_for(lambda: tls_of(ha, entry_id)[0].get("certificate_kept"), 60)
        tls, caps, _ = tls_of(ha, entry_id)
        check("[p6] after a reload the entry keeps the certificate again, without a question",
              tls == {"certificate_kept": True, "fingerprint": fp, "certificate_changed": False}
              and flows(ha, entry_id) == [], json.dumps([tls, flows(ha, entry_id)])[:240])

        # ---- p7 removing the entry -----------------------------------------------------------------
        print("== p7 removing the entry")
        code, _ = ha.call(f"/api/config/config_entries/entry/{entry_id}", method="DELETE")
        check("[p7] the entry removed", code == 200, str(code))
        entry_id = None
        cleared = wait_for(lambda: not dut.get("/api/webhook").get("url"), 40)
        check("[p7] the unit's webhook is cleared", bool(cleared), str(dut.get("/api/webhook").get("url"))[:60])
    except Exception as e:  # noqa: BLE001
        check("[run] no exception", False, f"{type(e).__name__}: {e}")
    finally:
        # ---- p8 restore -------------------------------------------------------------------------
        print("== p8 restore")
        try:
            if ha is not None and ha.token and ha.up():
                for f in flows(ha):
                    ha.call("/api/config/config_entries/flow/" + f["flow_id"], method="DELETE")
                if entry_id:
                    code, _ = ha.call(f"/api/config/config_entries/entry/{entry_id}", method="DELETE")
                    log(f"the entry this run added is removed: {code}")
                    time.sleep(8)
                if button:
                    # the recorder makes statistics from the sensors' live states
                    # by itself; an hour of them left here makes the seeded hours
                    # of the next `hapassword` run "too old" for the catch-up
                    ids = ha.clear_statistics_of("sensor." + button[len("button."):-len("sync_time")])
                    log(f"{len(ids)} statistics of this run's sensors deleted from the recorder")
            if found is not None:
                link_that_answers(dut)      # the run may have died on either
                # the webhook settings as a whole: a registration by Home
                # Assistant sets the push interval, and a removal leaves it
                as_found = {"http_server_manager": found, "ha_webhooks": hooks0}
                changed = [n for n, doc in as_found.items() if doc is not None and dut.settings(n) != doc]
                for n in changed:
                    dut.put_settings(n, as_found[n])
                if changed:
                    check(f"[p8] the settings as found ({', '.join(changed)}), submit and the restart it takes",
                          dut.submit(tls_after=False))
                dut.use_tls(False)
                https = dut.https_state()
                check("[p8] the unit serves https and plain http as found",
                      https.get("running") is True and https.get("plain_http") == found.get("plain_http"),
                      json.dumps({k: https.get(k) for k in ("running", "plain_http")}))
                if hooks0 is not None:
                    now = dut.settings("ha_webhooks")
                    check("[p8] the webhook settings as found (the address, the push interval)", now == hooks0,
                          json.dumps({k: (hooks0.get(k), now.get(k)) for k in hooks0 if now.get(k) != hooks0.get(k)})[:200])
                if files0 is not None:
                    # the logger is off in this run: a clock that Home Assistant
                    # sets is not written down, and nothing else writes there
                    files1 = sd_logs(dut)
                    check("[p8] the card's log folder as found", files1 == files0,
                          json.dumps({"before": files0, "after": files1})[:200])
                if unexpected0 is not None:
                    hist1 = dut.get("/api/restart/history")
                    check("[p8] no unexpected reset", hist1.get("unexpected_resets", 0) == unexpected0,
                          f"{unexpected0} -> {hist1.get('unexpected_resets')}, planned restarts by this run: {dut.restarts}")
            e_lines = console_e_lines(args.console)
            if e_lines is None:
                log("no console capture given (--console): the unit's E lines were not counted")
            else:
                check("[p8] no E line on the unit's console during the run", not e_lines,
                      f"{len(e_lines)}: " + "; ".join(e_lines[:3]))
                metric("console_e_lines", len(e_lines))
            if started_ha and not args.keep_ha:
                hb.pi(args.pi, f"sudo -n systemctl stop {inst['unit']}")
                log(f"{inst['unit']} stopped (this run started it)")
            if swapped and not args.keep_ha:
                time.sleep(3)
                rc, out = hb.pi(args.pi, f"test -d {cc}/wican.installed && rm -rf {cc}/wican && mv {cc}/wican.installed {cc}/wican "
                                         f"&& grep -c version {cc}/wican/manifest.json")
                check("[p8] the installed integration is back in place", rc == 0, out.strip()[:80])
            elif swapped:
                log(f"the run's copy of the integration stays in place (--keep-ha): the installed one is {cc}/wican.installed")
        except Exception as e:  # noqa: BLE001
            check("[p8] restore", False, f"{type(e).__name__}: {e}")
        with open(os.path.join(logdir, "summary.json"), "w", encoding="utf-8") as f:
            json.dump({"fails": hb.fails, "secs": round(time.time() - t_start)}, f, indent=1)
        print(f"log dir: {logdir}")
        print(f"{round(time.time() - t_start)} s, planned restarts: {dut.restarts}")
        if hb.fails:
            print(f"HA TLS FAIL: {len(hb.fails)} failed: " + "; ".join(hb.fails[:6]))
        else:
            print("HA TLS PASS")
    return 1 if hb.fails else 0


if __name__ == "__main__":
    sys.exit(main())
