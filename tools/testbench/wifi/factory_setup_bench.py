#!/usr/bin/env python3
"""The factory default mode -> FACTORY SETUP PASS.

Item A1 of the EU cybersecurity list (2026-12-04). A build with the first-use
rules (`.\\build.ps1 -SetupRequired`, CONFIG_WICAN_SETUP_REQUIRED) starts no
radio and no service on a unit whose access point still has the factory
password. Holding the button 5 s opens a setup window: the access point with
the factory password, WPA3 only, one station, and a page that asks for the
access point's new password and the admin password. They are stored when the
button is pressed once more; the unit restarts into normal use. A window
nobody uses closes after 3 minutes with a restart back into the mode.

The bench has no finger: the console command `setup open` stands in for the
hold and `setup press` for the press (the serial port, which this bench owns
for the whole run: test.ps1 starts no console tail beside it). The button
itself is not run here.

The way in is the product's: the build with the rules arrives as an update
(the unit then asks for its first admin password), and a factory reset makes
the unit a unit from the factory. The way back: the setup itself, then every
part of the settings and files from the copy on the SD card (the factory
reset's undo, config_backup), then the plain build as an update.

Legs (each check prints PASS/FAIL; the verdict is the last line):
  P   as found: the plain build, open; the copies refreshed, a card in
  U   the update to the build with the rules; the first admin password (the
      reset route answers nobody before it)
  X   the factory reset
  I   the mode, idle: its boot line, no WICAN BOOT line, `setup` says idle;
      the unit is gone from the bench network and its access point is in no
      fresh scan; a press with nothing to confirm is refused
  O   the window: `setup open`; the access point is in the scan with SAE and
      without PSK; a join that offers WPA2 only fails; a join with SAE and
      the factory password works (protected management frames); a second
      station is refused, and the same radio joins once the first has left;
      the page is served, the state says `setup`; the setup state; every
      other route is 403 and says why; each rule break of the two passwords
      is 400 with its reason, another site's page is 403; nothing of it left
      the unit waiting for the button
  T   nothing is stored without the press, and the window's clock: the right
      passwords are taken (the unit waits for the button); the clock runs
      down without a request and starts again with one; left alone, the
      window closes with a planned restart back into the mode, the access
      point is gone, and the next window still asks for both passwords
  S   the store: the passwords again, `setup press`, the unit says stored
      and restarts into normal use (WICAN BOOT); the factory password no
      longer joins its access point and the new one does; the admin password
      is asked for and opens the unit
  R   the way back: the card's copy from before the reset is held (not
      overwritten by the fresh defaults), every part restored from it, the
      unit back on the bench network; the plain build back, the password
      removed; every part equal to the as-found document; no crash line and
      no E line on the console over the whole run

If the bench dies on the way: `--restore-only` finds out where the unit is
(the bench network, the factory default mode, its own access point) and
walks the rest of the way back. The passwords it may have set are AP_PW
below and BENCH_PW of http_auth_bench.py.

  python factory_setup_bench.py --dut localhost:18081 --dut-ip 10.42.1.41
         --pi rpi001 --port COM116 --image-setup <file> --image-plain <file>
         [--logdir DIR] [--restore-only]
The tunnel is the caller's (ssh -N -L 18081:<unit>:80 rpi001).
Expected final line: FACTORY SETUP PASS
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "system"))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import http_auth_bench as hab  # noqa: E402
from http_auth_bench import BENCH_PW, BENCH_PW2, EVIL, basic, check, jbody  # noqa: E402
import first_password_bench as fpb  # noqa: E402
from config_backup_bench import FILE_PARTS, part_diff, part_equal  # noqa: E402
from bench_console import CRASH, ELINE, Console  # noqa: E402

FACTORY_PW = "@meatpi#"             # public: the same on every unit, printed in the manual
AP_PW = "bench-setup-ap-2026"       # the access point password this bench sets
RADIO, RADIO2 = "wtest1", "wtest0"  # the Pi's two spare radios
PROFILE, PROFILE2 = "wican-setup-bench", "wican-setup-bench-2"
SETUP_403 = "this WiCAN is being set up"
BOOT_LINE = r"WICAN (SETUP|BOOT) id="


# ---- the Pi: its radios, and requests over the unit's own access point ----------------------

def pi(a, cmd, timeout=90, data=None):
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", a.pi, cmd], input=data, capture_output=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace").strip()


def fresh_scan(a, radio, ssid):
    """the flags of @p ssid in a scan that starts from an empty list ('' = not in it). The
    list fills when the scan is over, about 10 s on the Pi's radios (measured 2026-12-04:
    empty at 6 s, 17 networks at 10 s)."""
    w = "sudo -n wpa_cli -i %s" % radio
    rc, out = pi(a, "t0=$(date +%%s); %s bss_flush 0 >/dev/null; %s scan >/dev/null; "
                    "for i in 1 2 3 4 5 6 7 8 9; do sleep 2; "
                    "[ $(%s scan_results | wc -l) -gt 1 ] && break; done; sleep 1; "
                    "%s scan_results; "
                    "for b in $(%s scan_results | awk -F'\\t' -v s=%s '$5==s{print $1}'); do "
                    "echo \"AGE $b $(%s bss $b | sed -n 's/^age=//p') $(( $(date +%%s) - t0 ))\"; done"
                 % (w, w, w, w, w, shlex.quote(ssid), w))
    lines = out.splitlines()
    if len([ln for ln in lines if "\t" in ln]) < 1:
        raise RuntimeError("the scan on %s brought no network at all: no verdict from it" % radio)
    # The kernel hands out what it heard in the last 30 s, whatever was flushed above: an
    # access point that went away a moment ago is still in the list of the next scan (seen
    # 2026-12-04, 15 s after a restart). An entry counts when it was heard during THIS scan.
    heard = set()
    for ln in lines:
        m = re.match(r"AGE (\S+) (\d+) (\d+)$", ln)
        if m and int(m.group(2)) <= int(m.group(3)) + 1:
            heard.add(m.group(1))
    for ln in lines:
        col = ln.split("\t")
        if len(col) >= 5 and col[4] == ssid and col[0] in heard:
            return col[3]
    return ""


def seen(a, radio, ssid, want, tries):
    """scan until the access point is (not) in the list: the flags, or '' """
    flags = ""
    for _ in range(tries):
        flags = fresh_scan(a, radio, ssid)
        if bool(flags) == want:
            break
    return flags


def leave(a, profile):
    pi(a, "sudo -n nmcli con down %s >/dev/null 2>&1; sudo -n nmcli con delete %s >/dev/null 2>&1" % (profile, profile))


def join(a, radio, profile, ssid, psk, kind, wait=30):
    """Join the unit's access point. @p kind: 'sae' (WPA3 only: protected management frames
    required), 'wpa2' (WPA2 only: the frames off, so SAE cannot be what joins), 'any'
    (NetworkManager's WPA2 profile, which also offers SAE).
    Returns (joined, {key_mgmt, pmf, wpa_state, gw})."""
    sec = {"sae": "wifi-sec.key-mgmt sae wifi-sec.pmf 3", "wpa2": "wifi-sec.key-mgmt wpa-psk wifi-sec.pmf 1",
           "any": "wifi-sec.key-mgmt wpa-psk"}[kind]
    leave(a, profile)
    rc, out = pi(a, "sudo -n nmcli con add type wifi ifname %s con-name %s ssid %s %s wifi-sec.psk %s ipv4.method auto "
                    "ipv4.never-default yes connection.autoconnect no >/dev/null && "
                    "sudo -n nmcli --wait %d con up %s 2>&1 | tail -1"
                 % (radio, profile, shlex.quote(ssid), sec, shlex.quote(psk), wait, profile), timeout=wait + 40)
    rc2, st = pi(a, "sudo -n wpa_cli -i %s status | grep -E '^(key_mgmt|pmf|wpa_state)='; "
                    "nmcli -t -f DHCP4 dev show %s | grep -E 'dhcp_server_identifier|routers' | head -1" % (radio, radio))
    info = {}
    for ln in st.splitlines():
        if "=" in ln and not ln.startswith("DHCP4"):
            k, v = ln.split("=", 1)
            info[k.strip()] = v.strip()
        m = re.search(r"(dhcp_server_identifier|routers) = ([0-9.]+)", ln)
        if m:
            info["gw"] = m.group(2)
    ok = rc == 0 and "successfully activated" in out and info.get("wpa_state") == "COMPLETED" and "gw" in info
    if not ok:
        info["said"] = out[-120:]
    return ok, info


class Ap:
    """Requests to the unit over its own access point, made on the Pi (curl bound to the
    radio: the unit's subnet may exist a second time on the Pi's other networks)."""

    def __init__(self, a, radio, gw, pw=None):
        self.a, self.radio, self.gw, self.pw = a, radio, gw, pw

    def req(self, path, method="GET", body=None, headers=None, timeout=12, raw=None):
        """(status, text); 0 when nothing answered"""
        h = dict(headers or {})
        if self.pw and "Authorization" not in h:
            h["Authorization"] = basic(self.pw)
        # --compressed: the page is stored gzipped and sent so
        cmd = ("curl -s --compressed -m %d --interface %s -o - -w '\\n%%{http_code}' -X %s "
               % (timeout, self.radio, method))
        data = None
        if raw is not None:
            data = raw
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if data is not None:
            h.setdefault("Content-Type", "application/json")
            cmd += "--data-binary @- "
        for k, v in h.items():
            cmd += "-H %s " % shlex.quote("%s: %s" % (k, v))
        cmd += shlex.quote("http://%s%s" % (self.gw, path))
        try:
            rc, out = pi(self.a, cmd, timeout=timeout + 25, data=data)
        except subprocess.TimeoutExpired:
            return 0, ""
        text, _, code = out.rpartition("\n")
        return (int(code) if code.strip().isdigit() else 0), text

    def get(self, path):
        st, text = self.req(path)
        return jbody(text) if st == 200 else {}


# ---- the setup, as a user without a finger does it -------------------------------------------

def boot_line(con, mark, secs=90):
    """the next boot's line: ('setup' | 'normal' | None, the line)"""
    ln = con.wait(BOOT_LINE, secs, mark)   # it may follow the console's prompt on its line
    if ln is None:
        return None, ""
    return ("setup" if "WICAN SETUP id=" in ln else "normal"), ln


def phase_of(con):
    """the mode as the console says it: 'idle', 'open', 'pending', 'stored', or '' (no such command)"""
    for ln in con.cmd("setup", 1.5):
        m = re.search(r"factory default mode: (\w+)", ln)
        if m:
            return m.group(1)
    return ""


def open_window(a, con, ssid):
    """`setup open`, then the Pi's first radio joined with SAE: (Ap or None, the join's facts)"""
    m = con.mark()
    con.cmd("setup open", 1.0)
    if con.wait(r"the setup window is open", 25, m) is None:
        return None, {"said": "no 'the setup window is open' line"}
    seen(a, RADIO, ssid, True, 6)
    ok, info = join(a, RADIO, PROFILE, ssid, FACTORY_PW, "sae")
    return (Ap(a, RADIO, info["gw"]) if ok else None), info


def finish_setup(a, con, ssid):
    """From the factory default mode to normal use with the bench's passwords. For the way
    back of a run that died there."""
    ph = phase_of(con)
    ap = None
    if ph == "idle":
        ap, info = open_window(a, con, ssid)
    elif ph in ("open", "pending"):
        ok, info = join(a, RADIO, PROFILE, ssid, FACTORY_PW, "sae")
        ap = Ap(a, RADIO, info["gw"]) if ok else None
    if ap is None:
        raise RuntimeError("the setup window could not be reached (the mode says %r)" % ph)
    st = ap.get("/api/setup/state")
    body = {"ap_password": AP_PW} if st.get("admin_set") else {"ap_password": AP_PW, "admin_password": BENCH_PW}
    code, text = ap.req("/api/setup/passwords", "POST", body)
    if code != 200:
        raise RuntimeError("the passwords were not taken: HTTP %d %s" % (code, text[:120]))
    m = con.mark()
    con.cmd("setup press", 1.0)
    leave(a, PROFILE)
    kind, _ = boot_line(con, m, 60)
    if kind != "normal":
        raise RuntimeError("no normal start after the press (%r)" % kind)


def restore_parts(a, ap, card):
    """every part back from the card's copy (or the as-found document): True when the unit restarts"""
    if card:
        code, text = ap.req("/api/backup/copies/sd", timeout=60)
    else:
        with open(os.path.join(a.logdir, "as_found_plain.json"), "rb") as f:
            code, text = ap.req("/api/backup/inspect?name=as_found_plain.json", "POST", raw=f.read(), timeout=60)
    man = jbody(text)
    if code != 200 or "settings" not in (man.get("parts") or {}) or man.get("refused"):
        raise RuntimeError("the copy could not be staged: HTTP %d %s" % (code, text[:160]))
    code, text = ap.req("/api/backup/restore", "POST",
                        {"include": list(man["parts"]), "keep_identity": True, "keep_vpn_keys": False}, timeout=120)
    if code == 200 and not text.strip():
        # The unit answers and restarts a second later. Over its own access point the answer's
        # body did not arrive once (the third run of 2026-12-04: status 200, nothing behind it,
        # while the console said "restored from sd ... restarting"). What the restore did is
        # judged by what follows: the planned restart, the bench network, every part as found.
        print("note: the restore answered 200 without a body (the unit restarted before it arrived); "
              "judged by what follows", flush=True)
    elif code != 200 or jbody(text).get("reboot") is not True:
        raise RuntimeError("the restore was refused: HTTP %d %s" % (code, text[:160]))
    return list(man["parts"])


def wait_lan(dut, secs):
    """the unit answers on the bench network within @p secs"""
    end = time.time() + secs
    while True:
        try:
            if dut.state():
                return True
        except Exception:
            pass
        if time.time() >= end:
            return False
        time.sleep(3)


def way_back(a, con, dut, shas, ssid, card):
    """Wherever the unit is, back to: the bench network, the plain build, no password.
    Returns the last status."""
    on_lan = wait_lan(dut, 20)
    if not on_lan:
        if phase_of(con) in ("idle", "open", "pending"):
            print("way back: the unit is in the factory default mode; the setup first", flush=True)
            finish_setup(a, con, ssid)
            time.sleep(10)
        print("way back: over the unit's own access point", flush=True)
        seen(a, RADIO, ssid, True, 8)
        ok, info = join(a, RADIO, PROFILE, ssid, AP_PW, "any")
        if not ok:
            raise RuntimeError("the unit's access point could not be joined with the bench's password: %s" % info)
        ap = Ap(a, RADIO, info["gw"], BENCH_PW)
        for _ in range(20):
            if ap.req("/api/status")[0] == 200:
                break
            time.sleep(3)
        time.sleep(25)                       # the copies' first pass decides the hold 20 s in
        restore_parts(a, ap, card)
        leave(a, PROFILE)
        print("restart (the parts restored: back to the bench network)...", flush=True)
        if not wait_lan(dut, 180):
            raise RuntimeError("the unit did not come back to the bench network after the restore")
        time.sleep(6)
    _, status = fpb.restore(a, dut, shas)
    return status


# ---- the run -------------------------------------------------------------------------------

def main():
    ap_ = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap_.add_argument("--dut", default="localhost:18081")
    ap_.add_argument("--dut-ip", required=True, help="the unit's address as the Pi reaches it")
    ap_.add_argument("--pi", default="rpi001")
    ap_.add_argument("--port", required=True, help="the unit's serial console (COMn)")
    ap_.add_argument("--image-setup", help="the build with the first-use rules (build_setup\\...)")
    ap_.add_argument("--image-plain", help="the plain build (build\\...)")
    ap_.add_argument("--logdir", default=os.path.join(HERE, "..", "..", "..", "test-reports", "logs", "factory_setup"))
    ap_.add_argument("--restore-only", action="store_true")
    a = ap_.parse_args()
    os.makedirs(a.logdir, exist_ok=True)
    dut = hab.Dut(a.dut)
    t0 = time.time()

    try:
        con = Console(a.port, os.path.join(a.logdir, "console_factory_setup.log"), who="factory_setup_bench")
    except Exception as e:
        print("FACTORY SETUP FAIL: the console %s cannot be opened (%s): a console tail or a monitor holds it?"
              % (a.port, e))
        sys.exit(1)

    shas = fpb.stage_images(a)

    if a.restore_only:
        ok = False
        try:
            rc, out = pi(a, "curl -s -m 5 http://%s/api/info" % a.dut_ip)
            dev = jbody(out).get("device_id") or ""
            ssid_file = os.path.join(a.logdir, "ssid.txt")
            if not dev and os.path.isfile(ssid_file):
                ssid = open(ssid_file, encoding="utf-8").read().strip()
            else:
                ssid = "WiCAN_" + dev
            card = not os.path.isfile(os.path.join(a.logdir, "no_card"))
            status = way_back(a, con, dut, shas, ssid, card)
            st = dut.state()
            ok = bool(status) and st.get("mandatory") is False and st.get("password_set") is False
        except Exception as e:
            print("restore: %s: %s" % (type(e).__name__, e))
        finally:
            leave(a, PROFILE)
            leave(a, PROFILE2)
            con.close()
        print("FACTORY SETUP RESTORE " + ("DONE" if ok else "FAILED"))
        sys.exit(0 if ok else 1)

    # ---- P: as found ----
    state = None
    for _ in range(20):                      # the caller's tunnel may not stand yet
        try:
            state = dut.state()
            break
        except Exception:
            time.sleep(2)
    if not state or not check("P1 as found: the plain build, no password asked for and none stored",
                              state.get("mandatory") is False and state.get("required") is False
                              and state.get("password_set") is False, state):
        print("FACTORY SETUP FAIL: the unit is not as this bench needs it (a bench that died: --restore-only)")
        con.close()
        sys.exit(1)
    status = dut.api("/api/status")
    info = dut.api("/api/info")
    dev = info.get("device_id")
    ssid = "WiCAN_%s" % dev
    with open(os.path.join(a.logdir, "ssid.txt"), "w", encoding="utf-8") as f:
        f.write(ssid)
    unexp0 = status.get("unexpected_resets")
    print("dut: %s id=%s boot_count=%s" % (status.get("version"), dev, status.get("boot_count")), flush=True)
    got = dut.api("/api/backup/copies/refresh", "POST", {})
    time.sleep(2)
    copies = dut.api("/api/backup/status").get("copies") or {}
    card = bool((copies.get("sd") or {}).get("card")) and bool((copies.get("sd") or {}).get("present"))
    if not card:
        open(os.path.join(a.logdir, "no_card"), "w").close()
    st, _, text = dut.req("/api/backup", timeout=60)
    ref = jbody(text)
    with open(os.path.join(a.logdir, "as_found_plain.json"), "w", encoding="utf-8") as f:
        f.write(text)                        # the way back without a card; never printed (it holds the secrets)
    if not check("P2 the copies are fresh, a card is in, and the as-found document is kept beside the run",
                 "internal" in (got.get("written") or []) and st == 200 and "settings" in (ref.get("parts") or {}),
                 {"written": got.get("written"), "card": card, "parts": sorted(ref.get("parts") or {})}):
        print("FACTORY SETUP FAIL: no way back could be prepared; nothing was changed")
        con.close()
        sys.exit(1)

    flags = seen(a, RADIO, ssid, True, 3)
    check("P3 the scan sees this unit's access point when there is one (as found)", bool(flags), flags)

    try:
        # ---- U: the build with the rules, and the first admin password ----
        m = con.mark()
        got = fpb.upload(a, "setup", shas["setup"])
        print("restart (the build with the first-use rules)...", flush=True)
        time.sleep(8)
        state = fpb.wait_state(dut, True)
        kind, _ = boot_line(con, m, 20)
        if not check("U1 the update is taken; the unit, in use, starts normally and asks for its first admin password",
                     bool(got.get("ok")) and state is not None and kind == "normal"
                     and state.get("password_set") is False, (got, state, kind)):
            raise RuntimeError("the build with the rules is not on the unit")
        time.sleep(4)
        st, body = hab.password_set(dut, BENCH_PW)
        if not check("U2 the first admin password is set", st == 200 and body.get("password_set") is True, (st, body)):
            raise RuntimeError("the first password did not hold")

        # ---- X: the factory reset ----
        m = con.mark()
        st, _, text = dut.req("/api/settings/factory_reset", "POST", {"confirm": "factory-reset"},
                              {"Authorization": basic(BENCH_PW)}, timeout=60)
        check("X1 the factory reset is taken", st == 200, (st, text[:80]))
        print("restart (the factory reset)...", flush=True)
        kind, line = boot_line(con, m, 120)

        # ---- I: the mode, idle ----
        if not check("I1 the unit starts into the factory default mode: its boot line, every part of it up",
                     kind == "setup" and ("id=%s " % dev) in line and " mode=1 " in line and "led=1" in line
                     and "sleep=1" in line and "cli=1" in line, line or kind):
            raise RuntimeError("the unit is not in the factory default mode")
        time.sleep(3)
        said = [ln for ln in con.since(m) if "factory default mode" in ln or "not set up" in ln]
        normal = [ln for ln in con.since(m) if "WICAN BOOT id=" in ln]
        check("I2 it says so on the console (W lines), and no normal start follows", len(said) >= 2
              and all("W (" in ln for ln in said) and not normal, said[:3])
        check("I3 `setup` says idle", phase_of(con) == "idle")
        rc, out = pi(a, "curl -s -m 5 -o /dev/null -w '%%{http_code}' http://%s/api/auth/state; "
                        "ping -c 2 -W 2 %s >/dev/null 2>&1; echo \" ping=$?\"" % (a.dut_ip, a.dut_ip))
        flags = [fresh_scan(a, RADIO, ssid) for _ in range(3)]
        check("I4 no radio: the unit is gone from the bench network, and its access point is in none of three fresh "
              "scans", out.startswith("000") and "ping=0" not in out and flags == ["", "", ""], (out, flags))
        got = con.cmd("setup press", 1.5)
        check("I5 a press with nothing to confirm is refused", any("nothing waits for the press" in ln for ln in got)
              and phase_of(con) == "idle", got[:2])

        # ---- O: the window ----
        m = con.mark()
        got = con.cmd("setup open", 1.0)
        opened = con.wait(r"the setup window is open", 25, m)
        check("O1 `setup open`: the window opens (a W line says how long)", opened is not None and "W (" in opened
              and "3 min" in opened and "10 min" in opened, opened or got)
        flags = seen(a, RADIO, ssid, True, 6)
        check("O2 its access point is in the scan: SAE, and no PSK (WPA3 only)", "SAE" in flags and "PSK" not in flags
              and "WPA-" not in flags, flags)
        ok, facts = join(a, RADIO, PROFILE, ssid, FACTORY_PW, "wpa2", wait=25)
        check("O3 a join that offers WPA2 only fails", not ok and facts.get("wpa_state") != "COMPLETED", facts)
        ok, facts = join(a, RADIO, PROFILE, ssid, FACTORY_PW, "sae")
        if not check("O4 a join with SAE and the factory password works: protected management frames, an address",
                     ok and facts.get("key_mgmt") == "SAE" and facts.get("pmf") in ("1", "2"), facts):
            raise RuntimeError("the window's access point cannot be joined")
        ap = Ap(a, RADIO, facts["gw"])
        first = ap.get("/api/setup/state")   # the first request of the page: the clock starts again
        ok2, facts2 = join(a, RADIO2, PROFILE2, ssid, FACTORY_PW, "sae", wait=25)
        still = ap.get("/api/setup/state")
        check("O5 a second station is refused while the first is joined, and the first stays",
              not ok2 and facts2.get("wpa_state") != "COMPLETED" and still.get("phase") == "open", facts2)
        leave(a, PROFILE2)

        st, text = ap.req("/")
        auth = ap.get("/api/auth/state")
        check("O6 the page is served, and the state says `setup`", st == 200 and "<html" in text[:600].lower()
              and auth.get("setup") is True and auth.get("mandatory") is True, (st, auth))
        check("O7 the setup state: open, the time left, both passwords asked for, their limits",
              first.get("phase") == "open" and 150 <= first.get("left_s", 0) <= 180 and first.get("admin_set") is False
              and (first.get("ap_min"), first.get("ap_max"), first.get("admin_min"), first.get("admin_max"))
              == (8, 63, 8, 64) and first.get("error") == "", first)
        check("X2 the factory reset removed the admin password (the window asks for both)",
              first.get("admin_set") is False and auth.get("password_set") is False, (first.get("admin_set"), auth))

        ws = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
              "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}
        got = {"status": ap.req("/api/status"), "info": ap.req("/api/info"), "settings": ap.req("/api/settings"),
               "write": ap.req("/api/settings/wifi_manager", "PUT", {"mode": "ap"}),
               "submit": ap.req("/api/settings/submit", "POST", {}), "log": ap.req("/api/logs/ring"),
               "login": ap.req("/api/auth/login", "POST", {"password": BENCH_PW}),
               "password": ap.req("/api/auth/password", "POST", {"new": BENCH_PW}),
               "token": ap.req("/api/auth/token", "POST", {"name": "nobody"}),
               "backup": ap.req("/api/backup"), "upload": ap.req("/api/ota/upload?sha256=00", "POST", raw=b"x"),
               "file": ap.req("/no-such-file.txt"), "ws": ap.req("/ws/cli", headers=ws),
               "with a password": ap.req("/api/status", headers={"Authorization": basic(BENCH_PW)})}
        check("O8 nothing else answers: 403 on every other route, with a password too, and the body says that the "
              "unit is being set up", all(v[0] == 403 and SETUP_403 in v[1] and jbody(v[1]).get("setup") is True
                                          for v in got.values()), {k: v[0] for k, v in got.items()})

        good = {"ap_password": AP_PW, "admin_password": BENCH_PW}
        rules = [("no body", None, "is needed"), ("no JSON", b"x", "is needed"),
                 ("an empty document", {}, "password for the access point is needed"),
                 ("7 characters for the access point", dict(good, ap_password="1234567"), "too short: 8"),
                 ("64 characters for the access point", dict(good, ap_password="a" * 64), "too long: 63"),
                 ("the factory password for the access point", dict(good, ap_password=FACTORY_PW), "factory password"),
                 ("a letter outside ASCII for the access point", dict(good, ap_password="pässwört-2026"),
                  "plain keyboard"),
                 ("no admin password", {"ap_password": AP_PW}, "an admin password is needed"),
                 ("7 characters for the admin password", dict(good, admin_password="1234567"),
                  "admin password is too short"),
                 ("65 characters for the admin password", dict(good, admin_password="a" * 65), "too long: 64"),
                 ("the factory password as the admin password", dict(good, admin_password=FACTORY_PW),
                  "choose another admin password"),
                 ("a number for the access point", dict(good, ap_password=12345678), "must be a text in quotes"),
                 ("no text for the admin password", dict(good, admin_password=None), "must be a text in quotes")]
        bad = {}
        for name, body, why in rules:
            if body is None:
                st, text = ap.req("/api/setup/passwords", "POST")
            elif isinstance(body, bytes):
                st, text = ap.req("/api/setup/passwords", "POST", raw=body)
            else:
                st, text = ap.req("/api/setup/passwords", "POST", body)
            if st != 400 or why not in jbody(text).get("error", ""):
                bad[name] = (st, text[:90])
        check("O9 each of %d rule breaks is 400 with its reason" % len(rules), not bad, bad)
        st, text = ap.req("/api/setup/passwords", "POST", good, {"Origin": EVIL, "Sec-Fetch-Site": "cross-site"})
        after = ap.get("/api/setup/state")
        took = [ln for ln in con.since(m) if "the passwords are in" in ln]
        check("O10 the right passwords from another site's page: 403; the unit waits for no button after all of it",
              st == 403 and after.get("phase") == "open" and not took, (st, text[:60], after.get("phase"), took))
        got = con.cmd("setup press", 1.5)
        check("O11 a press before the page sent anything is refused", any("nothing waits for the press" in ln
                                                                           for ln in got), got[:2])

        # the second radio joins once the first has left: its refusal was the one-station limit
        leave(a, PROFILE)
        ok2, facts2 = join(a, RADIO2, PROFILE2, ssid, FACTORY_PW, "sae")
        ap2 = Ap(a, RADIO2, facts2.get("gw", facts["gw"]))
        check("O12 the second radio joins once the first has left (its refusal was the limit of one station)",
              ok2 and ap2.get("/api/setup/state").get("phase") == "open", facts2)
        leave(a, PROFILE2)
        ok, facts = join(a, RADIO, PROFILE, ssid, FACTORY_PW, "sae")
        ap = Ap(a, RADIO, facts.get("gw", ap.gw))

        # ---- T: nothing is stored without the press; the clock ----
        m = con.mark()
        st, text = ap.req("/api/setup/passwords", "POST", good)
        body = jbody(text)
        took = con.wait(r"the passwords are in", 5, m)
        check("T1 the right passwords are taken: the unit waits for the button", st == 200 and body.get("ok") is True
              and body.get("phase") == "pending" and took is not None and phase_of(con) == "pending", (st, body))
        secret = [ln for ln in con.since(0) if AP_PW in ln or BENCH_PW in ln]
        check("T2 no password is on the console", not secret, len(secret))
        time.sleep(20)
        left1 = next((int(x.group(1)) for x in (re.search(r"closes in (\d+) s", ln) for ln in con.cmd("setup", 1.5))
                      if x), -1)
        ap.get("/api/setup/state")
        left2 = next((int(x.group(1)) for x in (re.search(r"closes in (\d+) s", ln) for ln in con.cmd("setup", 1.5))
                      if x), -1)
        check("T3 the clock runs down without a request and starts again with one (the console's reading)",
              140 <= left1 <= 162 and 172 <= left2 <= 180, (left1, left2))
        print("the window is left alone, the station still joined: 3 minutes...", flush=True)
        t_last = time.time()
        ran_out = con.wait(r"the setup window ran out with nothing stored", 215, m)
        waited = time.time() - t_last
        kind, line = boot_line(con, m, 60)
        crash = [ln for ln in con.since(m) if CRASH.search(ln)]
        check("T4 left alone it closes after 3 minutes (a W line), with a planned restart back into the mode",
              ran_out is not None and "W (" in ran_out and 165 <= waited <= 200 and kind == "setup" and not crash,
              ("%.0f s" % waited, kind, crash[:1]))
        leave(a, PROFILE)
        time.sleep(3)
        flags = [fresh_scan(a, RADIO, ssid) for _ in range(2)]
        check("T5 the access point is gone again, and `setup` says idle", flags == ["", ""] and phase_of(con) == "idle",
              flags)

        # ---- S: the store ----
        ap, facts = open_window(a, con, ssid)
        if not check("S1 the window opens again, with the factory password (nothing was stored)", ap is not None, facts):
            raise RuntimeError("the second window did not open")
        st = ap.get("/api/setup/state")
        check("S2 it still asks for both passwords", st.get("phase") == "open" and st.get("admin_set") is False, st)
        code, text = ap.req("/api/setup/passwords", "POST", good)
        m = con.mark()
        # the unit says `stored` for 3 s, then it restarts: the page's reads run from before the press
        reads = {}
        poll = threading.Thread(target=lambda: reads.update(out=pi(
            a, "for i in 1 2 3 4 5 6 7 8 9 10 11 12; do curl -s -m 3 --interface %s http://%s/api/setup/state; "
               "echo; sleep 0.5; done" % (RADIO, ap.gw), timeout=90)[1]))
        poll.start()
        time.sleep(1.5)
        got = con.cmd("setup press", 0.6)
        said = con.wait(r"the passwords are stored", 8, m)
        poll.join(95)
        phases = [jbody(ln).get("phase") for ln in reads.get("out", "").splitlines() if ln.startswith("{")]
        order = [p for i, p in enumerate(phases) if i == 0 or p != phases[i - 1]]
        check("S3 the passwords again, `setup press`: the page reads `pending`, then `stored`; the console says so",
              code == 200 and order == ["pending", "stored"] and said is not None, (code, order, got[:2]))
        leave(a, PROFILE)
        kind, line = boot_line(con, m, 60)
        crash = [ln for ln in con.since(m) if CRASH.search(ln)]
        if not check("S4 the unit restarts into normal use (WICAN BOOT), no crash line",
                     kind == "normal" and not crash, (kind, crash[:1])):
            raise RuntimeError("no normal start after the store")
        time.sleep(8)
        flags = seen(a, RADIO, ssid, True, 8)
        ok_old, facts_old = join(a, RADIO, PROFILE, ssid, FACTORY_PW, "any", wait=25)
        ok_new, facts_new = join(a, RADIO, PROFILE, ssid, AP_PW, "any")
        if not check("S5 its access point: the factory password no longer joins, the new one does",
                     bool(flags) and not ok_old and ok_new, (flags, facts_old.get("wpa_state"), facts_new)):
            raise RuntimeError("the unit's access point cannot be joined with the new password")
        ap = Ap(a, RADIO, facts_new["gw"])
        for _ in range(15):
            auth = ap.get("/api/auth/state")
            if auth:
                break
            time.sleep(3)
        bare = ap.req("/api/status")[0]
        withpw = Ap(a, RADIO, facts_new["gw"], BENCH_PW)
        # The POST goes without a body. A path no route has with that method is the server's own
        # 405, and the server ends such a session without reading a body. With the passwords as
        # the body this request got no status at all in the first run with this check
        # (2026-12-04; 405 in 40 of 40 tries on the bench network afterwards, not explained).
        gone = (withpw.req("/api/setup/state")[0], withpw.req("/api/setup/passwords", "POST")[0])
        check("S6 normal use: no `setup` in the state, the admin password is set and asked for: 401 without, 200 with; "
              "the setup's two routes are gone (the GET 404, the POST 405)",
              not auth.get("setup") and auth.get("password_set") is True and auth.get("mandatory") is True
              and bare == 401 and withpw.req("/api/status")[0] == 200 and gone == (404, 405), (auth, bare, gone))
        # the security log (2026-12-04): the reset erased it with everything else in /data, and
        # the start behind the reset filed the reset as the new log's first record. The log
        # counts its own starts: the mode twice (the window ran out once), normal use is the third
        code, text = withpw.req("/api/security/log?class=change")
        sl = jbody(text)
        recs = sorted(sl.get("events") or [], key=lambda e: e.get("seq", 0))
        told = [(e.get("event"), e.get("detail"), e.get("via")) for e in recs]
        starts = [e.get("boot") for e in recs]
        check("S8 the security log started over with the factory reset and has the setup: the reset as number 1, "
              "the window opened twice, the access point's password, the admin password, done",
              code == 200 and told == [("factory_reset", "", "http"), ("setup", "window open", "device"),
                                       ("setup", "window open", "device"),
                                       ("setup", "access point password", "device"),
                                       ("password", "set by the setup", "device"), ("setup", "done", "device")]
              and recs[0].get("seq") == 1 and starts == [1, 1, 2, 2, 2, 2] and sl.get("boot") == 3
              and sl.get("bad_records") == 0 and sl.get("write_fails") == 0,
              (code, told, starts, sl.get("boot")))
        # every one of them has its time (2026-12-04). The reset's record is filed before the
        # clock chip is read and gets its time a moment later; the mode's own records had none
        # at all until the mode read the chip: "the admin password was set", and no word on when
        times = [e.get("time") or 0 for e in recs]
        now = sl.get("now") or 0
        check("S8b each of those records carries its time: none without, in order, all within this run",
              bool(times) and all(t > 0 for t in times) and times == sorted(times)
              and sl.get("clock_set") is True and 0 <= now - times[0] < 1500 and 0 <= now - times[-1] < 300,
              ([now - t if t else None for t in times], sl.get("clock_set")))
        code, text = withpw.req("/api/backup", timeout=60)
        doc = jbody(text)
        wm = (((doc.get("parts") or {}).get("settings") or {}).get("wifi_manager") or {}).get("data") or {}
        check("S7 the stored settings: the access point's password is the new one, everything else a default",
              code == 200 and wm.get("ap_password") == AP_PW and wm.get("sta_ssid", "") == "",
              (code, sorted(wm)[:4]))

        # ---- R: the way back ----
        time.sleep(25)                       # the copies' first pass decides the hold 20 s into the boot
        cs = withpw.get("/api/backup/status").get("copies") or {}
        if card:
            check("R1 the card's copy from before the reset is held (the fresh defaults did not replace it)",
                  (cs.get("sd") or {}).get("held") is True, cs.get("sd"))
        m = con.mark()
        parts = restore_parts(a, withpw, card)
        leave(a, PROFILE)
        print("restart (the parts restored: back to the bench network)...", flush=True)
        back = wait_lan(dut, 180)
        check("R2 every part is restored from the %s, and the unit is back on the bench network"
              % ("card's copy" if card else "as-found document"),
              set(parts) >= set(FILE_PARTS if card else ["settings"]) and back, (parts, back))
        time.sleep(6)
    except Exception as e:
        check("the legs ran to the end", False, "%s: %s" % (type(e).__name__, e))
    finally:
        print("== the way back", flush=True)
        leave(a, PROFILE2)
        try:
            status = way_back(a, con, dut, shas, ssid, card)
            leave(a, PROFILE)
            state = dut.state()
            check("R3 the unit is back on the bench network on the plain build, no password stored and none asked for",
                  state.get("mandatory") is False and state.get("password_set") is False
                  and state.get("required") is False, state)
            time.sleep(4)
            st, _, text = dut.req("/api/backup", timeout=60)
            now = jbody(text)
            diffs = {n: part_diff(n, (now.get("parts") or {}).get(n), (ref.get("parts") or {}).get(n))
                     for n in FILE_PARTS
                     if not part_equal(n, (now.get("parts") or {}).get(n), (ref.get("parts") or {}).get(n))}
            check("R4 every part (the settings with their secrets, the vehicles, the databases, the scripts, the "
                  "dashboard) is as found", st == 200 and not diffs, diffs)
            check("R5 no reset of its own", status.get("unexpected_resets") in (0, unexp0),
                  {"unexpected": (unexp0, status.get("unexpected_resets")), "boot_count": status.get("boot_count")})
            time.sleep(25)
            held = (dut.api("/api/backup/status").get("copies") or {})
            check("R6 the hold is released after the restore", (held.get("sd") or {}).get("held") is False
                  and (held.get("internal") or {}).get("held") is False, {k: (v or {}).get("held") for k, v in held.items()
                                                                          if isinstance(v, dict)})
        except Exception as e:
            check("the way back ran to the end", False, "%s: %s (run again with --restore-only)" % (type(e).__name__, e))
        finally:
            leave(a, PROFILE)
            pi(a, "rm -f %s %s" % (fpb.ON_PI["setup"], fpb.ON_PI["plain"]))
        lines = con.since(0)
        crash = [ln for ln in lines if CRASH.search(ln)]
        elines = [ln for ln in lines if ELINE.search(ln)]
        boots = [re.search(BOOT_LINE, ln).group(1) for ln in lines if re.search(BOOT_LINE, ln)]
        check("R7 the console over the whole run: no crash line, no E line (%d lines, starts: %s)"
              % (len(lines), " ".join(boots)), not crash and not elines, (crash[:2], elines[:3]))
        con.close()

    print("%d checks, %d failed, %.0f s" % (len(hab.passes) + len(hab.fails), len(hab.fails), time.time() - t0), flush=True)
    if hab.fails:
        print("FACTORY SETUP FAIL: " + ", ".join(hab.fails))
        sys.exit(1)
    print("FACTORY SETUP PASS")


if __name__ == "__main__":
    main()
