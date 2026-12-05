#!/usr/bin/env python3
"""BLE security + bonding end-to-end test (runs on the PC; orchestrates
the Pi's UB500 dongle over ssh + the DUT over the USB link).

Verifies the 2026-07-08 BLE hardening on real hardware:
  * gate:     a WRONG passkey cannot pair, so no characteristic is
              readable (item 4: chars only readable by an authenticated peer)
  * pair:     the CORRECT passkey pairs (MITM) and the gated Device-Info
              read succeeds
  * persist: after a DUT REBOOT the bonded central reconnects and reads
              WITHOUT re-pairing / re-entering the passkey (items 1 + 3:
              NVS bond persistence)

Since 2026-11-01 (the NimBLE host task on a PSRAM stack, its bond store's
NVS writes on the flash_jobs worker) the pair and persist legs also read
the firmware's side of the write: the `nimble_host` row of
/api/status/tasks (`stack_ext` true, at least 1 KB of headroom after the
pairing, the deepest path that task runs) and `health.flash_jobs` of
/api/status (the marshalled count grew across the pairing, no refusal),
and the log ring carries no E line from the Bluetooth tags (E lines of
other tags are reported, not failed: with WiFi off the bench DUT's other
clients complain).

Since 2026-12-04 (the EU cybersecurity list's item A7) three more legs:
  * guard:    wrong passkeys in a row cost a wait (two are free, the third
              costs 60 s, the fourth 240 s): after four the RIGHT passkey
              is turned away as well, GET /api/ble says how many failed
              and how long the wait still runs, a restart keeps the count
              and starts the wait again in full, POST
              /api/ble/pairing/reset lifts it and the right passkey pairs
  * bonds:    a new passkey ends the stored pairings: the unit says so in
              its log, the bonded central's reconnect no longer opens the
              link, a pairing with the new passkey does
  * factory:  switching Bluetooth on with the passkey 123456 is refused
              (400, in words)
One thing these legs do not show: that a phone that is paired keeps
connecting while a wait runs. The bench has one central, and the wrong
passkeys need it unpaired. That part is the component's host test
(test_pairguard.c) and the code path: the guard acts only where a passkey
comes into play.

Since 2026-12-05 (the pairing window): the legs above run without a window
(`pairing_window_min` 0, as before: the central pairs again and again), and
behind them come the window's own legs (ble_pairing_window_legs.py): which
start opens pairing, the owner's opening and closing, a pairing turned away
while it is closed, one phone an opening, a paired central while it is
closed, the time that ends it.

BLE + the full firmware composition sits on the internal-RAM cliff
(~2 KB free), so this test needs a BLE-focused profile: **WiFi off, BLE
on**. Pass --setup to switch the DUT into it: the found wifi_manager and
ble_manager documents are saved first (test-reports/logs/
ble_security_found.json) and --restore puts exactly those back (the bench
DUT runs in station mode; the earlier restore to apsta left it on a mode
it never had). The USB link (192.168.82.1, the device role's NCM
adapter) stays up with WiFi off, so the DUT is controllable throughout.

  python ble_security_test.py [--usb 192.168.82.1] [--bench rpi001]
                              [--passkey N] [--setup] [--restore] [--skip-guard]
                              [--skip-window]

Needs on the Pi: python3-dbus + bleak (see ble_bond_probe.py). The probe
is scp'd to the Pi automatically.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from stored_settings import as_stored  # noqa: E402
import ble_pairing_window_legs  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PP = "/home/meatpi/.local/lib/python3.11/site-packages"
FOUND = os.path.normpath(os.path.join(HERE, "..", "..", "..", "test-reports",
                                      "logs", "ble_security_found.json"))
# E lines of these tags fail the bench; the rest are reported
OWN_TAGS = ("ble_manager", "ble_http", "ble_j2534", "NimBLE", "BT_", "BLE_",
            "nimble", "flash_jobs", "bt_", "ble_hs", "ble_store")
fails = []


def check(name, ok, detail=""):
    print(("PASS" if ok else "FAIL") + ": " + name
          + (f"  ({detail})" if detail else ""))
    if not ok:
        fails.append(name)


def api(usb, path, method="GET", body=None, retries=3, raw=False, timeout=15):
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(
            "http://" + usb + path, data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                t = r.read().decode(errors="replace")
                if raw:
                    return r.status, t
                return r.status, (json.loads(t)
                                  if t.strip().startswith(("{", "["))
                                  else t)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")
        except Exception as e:  # timeout / USB-NCM re-enumeration blip
            last = e
            time.sleep(2)
    raise last


def wait_dut(usb, secs=180):
    # the USB-NCM link re-enumerates on a DUT reboot, so require TWO
    # consecutive good reads before calling it up. Bounded by the wall
    # clock (2026-11-01): the earlier loop counted tries, each a 15 s
    # timeout, and a dead link (a parked DUT) held the stage for 16 min
    deadline = time.time() + secs
    ok = 0
    while time.time() < deadline:
        try:
            api(usb, "/api/status", retries=1, timeout=5)
            ok += 1
            if ok >= 2:
                return True
        except Exception:
            ok = 0
        time.sleep(1.5)
    print(f"  DUT not back on {usb} within {secs} s")
    return False


def pi(bench, cmd, timeout=60):
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", bench, cmd],
                       capture_output=True, text=True, timeout=timeout)
    return (p.stdout + p.stderr)


def put_doc(usb, comp, doc):
    doc = dict(doc)
    for k in ("degraded", "pending_reboot"):
        doc.pop(k, None)
    st, body = api(usb, "/api/settings/" + comp, "PUT", doc)
    if st != 200:
        print(f"  PUT {comp} answered {st}: {str(body)[:160]}")
    return st == 200


def set_ble(usb, enabled, passkey):
    b = api(usb, "/api/settings/ble_manager")[1]
    b["enabled"] = enabled
    b["passkey"] = passkey
    if "pairing_window_min" in b:
        # no pairing window (2026-12-05): this bench's central pairs again and again, at any time
        b["pairing_window_min"] = 0
    put_doc(usb, "ble_manager", b)


def set_wifi_mode(usb, mode):
    w = api(usb, "/api/settings/wifi_manager")[1]
    w["mode"] = mode
    put_doc(usb, "wifi_manager", w)


def submit_reboot(usb):
    try:
        api(usb, "/api/settings/submit", "POST")
    except Exception:
        pass


def save_found(usb):
    found = {
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "wifi_manager": api(usb, "/api/settings/wifi_manager")[1],
        # the passkey as the unit holds it (the answer hides it since 2026-12-03): the restore puts it back
        "ble_manager": as_stored(api(usb, "/api/settings/ble_manager")[1], "ble_manager",
                                 lambda: api(usb, "/api/settings/backup")[1]),
    }
    if (os.path.exists(FOUND) and found["wifi_manager"].get("mode") == "off"
            and found["ble_manager"].get("enabled")):
        # a run that starts on a DUT already in the bench profile (the
        # earlier run never restored: a crash, a stopped stage) keeps the
        # documents that run found, so --restore still puts the real
        # ones back
        print(f"setup: the DUT is already in the bench profile; keeping "
              f"the found documents of the earlier run in {FOUND}")
        return
    os.makedirs(os.path.dirname(FOUND), exist_ok=True)
    with open(FOUND, "w") as f:
        json.dump(found, f, indent=1)
    print(f"setup: found documents saved (wifi mode "
          f"{found['wifi_manager'].get('mode')}, BLE "
          f"{'on' if found['ble_manager'].get('enabled') else 'off'}) -> {FOUND}")


def restore(usb):
    if os.path.exists(FOUND):
        found = json.load(open(FOUND))
        w, b = found["wifi_manager"], found["ble_manager"]
        ok = put_doc(usb, "wifi_manager", w) and put_doc(usb, "ble_manager", b)
        print(f"restoring: the found documents of {found.get('saved_at')} "
              f"(wifi mode {w.get('mode')}, BLE "
              f"{'on' if b.get('enabled') else 'off'}, passkey {b.get('passkey')})"
              + ("" if ok else " [a PUT failed]"))
    else:
        # the pre-2026-11-01 behaviour, for a run without --setup
        set_wifi_mode(usb, "apsta")
        set_ble(usb, False, 123456)
        print("restoring: no found documents; WiFi apsta + BLE off")
    submit_reboot(usb)
    print("  rebooting...")
    wait_dut(usb)


def scan_addr(bench, timeout=90):
    out = pi(bench,
             f"sudo PYTHONPATH={PP} timeout 25 python3 -c \""
             "import asyncio\n"
             "from bleak import BleakScanner\n"
             "async def m():\n"
             "    for d in await BleakScanner.discover(timeout=12):\n"
             "        if d.name and d.name.startswith('WiC_'):\n"
             "            print(d.address); return\n"
             "asyncio.run(m())\"", timeout=timeout)
    for line in out.splitlines():
        line = line.strip()
        if len(line) == 17 and line.count(":") == 5:
            return line
    return None


def probe(bench, addr, passkey, mode, timeout=70):
    cmd = (f"cd /tmp && sudo PYTHONPATH={PP} timeout {timeout - 5} "
           f"python3 -u ble_bond_probe.py --mac {addr} --passkey {passkey} "
           f"--mode {mode}")
    out = pi(bench, cmd, timeout=timeout)
    if "br-connection-canceled" in out:
        # BlueZ gave its own connect up before the link stood (seen on this bench in other
        # Bluetooth stages since 2026-09): no pairing was begun, so the unit has nothing to
        # count. Once more, and said, so that a unit that drops every connect still shows
        print("  the Pi's Bluetooth stack cancelled its connect (br-connection-canceled): once more")
        time.sleep(4)
        out = pi(bench, cmd, timeout=timeout)
    for line in out.splitlines():
        if line.startswith("RESULT:"):
            return line
    return "RESULT: (no output)\n" + out[-300:]


def remove_bond(bench, addr):
    pi(bench, f"bluetoothctl -- disconnect {addr} 2>/dev/null; "
              f"bluetoothctl -- remove {addr} 2>/dev/null; true")


# ---- the firmware's side of the bond write (2026-11-01) -------------------

def host_task_row(usb):
    try:
        st, body = api(usb, "/api/status/tasks")
    except Exception:
        return None
    if st != 200 or not isinstance(body, dict):
        return None
    return next((t for t in body.get("tasks", [])
                 if t.get("name") == "nimble_host"), None)


def flash_jobs(usb):
    try:
        st, body = api(usb, "/api/status")
    except Exception:
        return {}
    if st != 200 or not isinstance(body, dict):
        return {}
    return body.get("health", {}).get("flash_jobs", {}) or {}


def check_host_task(usb, when):
    row = host_task_row(usb)
    check(f"nimble_host on a PSRAM stack ({when})",
          row is not None and row.get("stack_ext") is True,
          f"stack_ext {row.get('stack_ext')} stack_hw {row.get('stack_hw')}"
          if row else "row not found")
    if row is not None:
        hw = row.get("stack_hw", 0)
        check(f"nimble_host headroom >= 1 KB ({when})", hw >= 1024,
              f"stack_hw {hw} B")


def check_worker(usb, before, when):
    after = flash_jobs(usb)
    grew = after.get("marshalled", 0) - before.get("marshalled", 0)
    check(f"bond written through the flash worker ({when})", grew >= 1,
          f"marshalled {before.get('marshalled')} -> {after.get('marshalled')}, "
          f"spawns {after.get('spawns')}, stack_hw_min {after.get('stack_hw_min')}")
    check(f"no flash job refused ({when})", after.get("refusals", 0) == 0,
          f"refusals {after.get('refusals')}")
    return after


# ---- the passkey rule, the pairing guard, the bonds rule (2026-12-04) -----

FACTORY = 123456
#: the guard's table (ble_manager_private.h): two failures are free, the
#: third costs 60 s, every further one four times as much, a day at most
def guard_wait(fails):
    return 0 if fails <= 2 else min(86400, 60 * 4 ** (fails - 3))


def ble_state(usb):
    st, body = api(usb, "/api/ble")
    return body if st == 200 and isinstance(body, dict) else {}


def ring_text(usb):
    try:
        st, txt = api(usb, "/api/logs/ring", raw=True)
    except Exception:
        return ""
    return txt if st == 200 else ""


def uptime_s(usb):
    """Seconds since boot, from the status answer ("00:00:41", "1d 02:03:04")."""
    text = str(api(usb, "/api/status")[1].get("uptime", ""))
    days = 0
    if "d " in text:
        d, text = text.split("d ", 1)
        days = int(d) if d.strip().isdigit() else 0
    try:
        h, m, sec = (int(x) for x in text.split(":"))
    except ValueError:
        return -1
    return days * 86400 + h * 3600 + m * 60 + sec


def turned_away(usb):
    """How many pairings the unit's log says it turned away."""
    return sum(1 for ln in ring_text(usb).splitlines() if "a pairing was turned away" in ln)


def leg_factory(usb):
    """Bluetooth on with the factory passkey: refused in words, nothing kept."""
    b = api(usb, "/api/settings/ble_manager")[1]
    b["enabled"] = True
    b["passkey"] = FACTORY
    for k in ("degraded", "pending_reboot"):
        b.pop(k, None)
    st, body = api(usb, "/api/settings/ble_manager", "PUT", b)
    check("factory: Bluetooth on with 123456 is refused in words",
          st == 400 and "passkey of your own" in str(body), f"{st} {str(body)[:110]}")
    check("factory: the unit still says its passkey is not the factory one",
          ble_state(usb).get("passkey_factory") is False, str(ble_state(usb).get("passkey_factory")))


def air_log(bench, start):
    """btmon on the Pi around one probe. Stopped, it returns the reasons of the disconnects it saw: what
    the unit's refusal looks like to a phone."""
    if start:
        pi(bench, "sudo pkill -x btmon; sudo rm -f /tmp/blesec_btmon.txt; "
                  "sudo sh -c 'nohup btmon > /tmp/blesec_btmon.txt 2>&1 &'; sleep 1; true")
        return ""
    return pi(bench, "sudo pkill -x btmon; sleep 1; grep -a -A4 'Disconnect Complete' /tmp/blesec_btmon.txt "
                     "| grep -a 'Reason:' | tail -4").strip()


def wrong_key(usb, bench, addr, wrong):
    """One pairing with a wrong passkey; the guard's numbers behind it."""
    probe(bench, addr, wrong, "wrongkey")
    s = ble_state(usb)
    return s.get("pair_failed") or 0, s.get("pair_wait_s") or 0


def leg_guard(usb, bench, addr, passkey):
    """Wrong passkeys, the wait, the right passkey turned away, the restart,
    the reset. Returns the address the unit advertises with at the end."""
    s0 = ble_state(usb)
    check("guard: /api/ble carries the guard's fields, nothing failed after the pairing",
          s0.get("pair_failed") == 0 and s0.get("pair_wait_s") == 0, json.dumps(
              {k: s0.get(k) for k in ("passkey_factory", "pair_failed", "pair_wait_s")}))
    if "pair_failed" not in s0:
        return addr
    remove_bond(bench, addr)
    wrong = (passkey + 1) % 1000000
    seen = [wrong_key(usb, bench, addr, wrong) for _ in range(3)]
    check("guard: every wrong passkey is counted, two are free, the third costs 60 s",
          [n for n, _ in seen] == [1, 2, 3] and seen[0][1] == 0 and seen[1][1] == 0
          and guard_wait(3) - 30 <= seen[2][1] <= guard_wait(3), str(seen))
    # while the wait runs a pairing is turned away before the passkey comes into play: not counted
    away0 = turned_away(usb)
    n, wait = wrong_key(usb, bench, addr, wrong)
    check("guard: a wrong passkey while the wait runs is turned away, not counted",
          n == 3 and 0 < wait <= seen[2][1] and turned_away(usb) > away0,
          f"pair_failed {n}, pair_wait_s {seen[2][1]} -> {wait}, {turned_away(usb) - away0} turned away")
    time.sleep(wait + 3)
    s = ble_state(usb)
    check("guard: the wait ends by itself, the count stays",
          s.get("pair_failed") == 3 and s.get("pair_wait_s") == 0,
          f"pair_failed {s.get('pair_failed')}, pair_wait_s {s.get('pair_wait_s')}")
    n, wait = wrong_key(usb, bench, addr, wrong)
    t_failed = time.time()
    check("guard: the fourth failure costs 240 s", n == 4 and guard_wait(4) - 30 <= wait <= guard_wait(4),
          f"pair_failed {n}, pair_wait_s {wait}")
    # the right passkey while the wait runs
    away0 = turned_away(usb)
    air_log(bench, True)
    r = probe(bench, addr, passkey, "pair")
    reasons = air_log(bench, False)
    s = ble_state(usb)
    check("guard: the right passkey is turned away while the wait runs",
          "ok=True" not in r and turned_away(usb) > away0,
          r.strip().splitlines()[0][:90] + f"; {turned_away(usb) - away0} turned away in the log")
    check("guard: on the air the refusal is a disconnect with the reason Authentication Failure (0x05)",
          "(0x05)" in reasons, " | ".join(x.strip() for x in reasons.splitlines())[:160] or "no disconnect seen")
    check("guard: a pairing that was turned away does not prolong the wait",
          s.get("pair_failed") == n and 0 < (s.get("pair_wait_s") or 0) < wait,
          f"pair_failed {s.get('pair_failed')}, pair_wait_s {wait} -> {s.get('pair_wait_s')}")
    # a restart keeps the count and starts the wait again in full. 45 s behind the fourth failure a wait
    # that merely went on would stand at 195 s or less by the time the unit answers again
    time.sleep(max(0, 45 - (time.time() - t_failed)))
    before = ble_state(usb).get("pair_wait_s") or 0
    api(usb, "/api/restart", "POST")
    print(f"  rebooting the DUT with {before} s of the wait left...")
    time.sleep(14)
    if not wait_dut(usb):
        check("guard: the DUT came back after the restart", False)
        return addr
    time.sleep(5)
    s = ble_state(usb)
    up = uptime_s(usb)
    full = guard_wait(n)
    check("guard: a restart keeps the count and starts the wait again in full",
          s.get("pair_failed") == n and up >= 0 and full - up - 3 <= (s.get("pair_wait_s") or 0) <= full,
          f"pair_failed {s.get('pair_failed')}, pair_wait_s {before} -> {s.get('pair_wait_s')} "
          f"at {up} s of uptime")
    check("guard: the unit says so in its log after the restart",
          "failed pairings in a row are kept from before the restart" in ring_text(usb))
    addr = scan_addr(bench) or addr
    r = probe(bench, addr, passkey, "pair")
    check("guard: still turned away after the restart", "ok=True" not in r and turned_away(usb) > 0,
          r.strip().splitlines()[0][:90])
    # the owner lifts it
    st, body = api(usb, "/api/ble/pairing/reset", "POST")
    s = ble_state(usb)
    check("guard: POST /api/ble/pairing/reset lifts the wait",
          st == 200 and isinstance(body, dict) and body.get("ok") is True and body.get("forgotten") == n
          and s.get("pair_failed") == 0 and s.get("pair_wait_s") == 0,
          f"{st} {str(body)[:80]}; then pair_failed {s.get('pair_failed')}, pair_wait_s {s.get('pair_wait_s')}")
    remove_bond(bench, addr)
    r = probe(bench, addr, passkey, "pair")
    check("guard: the right passkey pairs again", "ok=True" in r, r.strip())
    return addr


def leg_bonds(usb, bench, addr, passkey, submit):
    """A new passkey ends the stored pairings. The Pi holds the bond of the
    pairing just made; the unit must forget its side at the start that follows
    the new passkey. `submit`: put the bench's passkey back with a restart
    (a run without --setup; with it the restore that follows restarts)."""
    other = (passkey + 7919) % 1000000
    if other in (FACTORY, passkey):
        other = (other + 1) % 1000000
    set_ble(usb, True, other)
    submit_reboot(usb)
    print("  a new passkey stored, rebooting...")
    time.sleep(10)
    if not wait_dut(usb):
        check("bonds: the DUT came back with the new passkey", False)
        return
    time.sleep(6)
    ring = ring_text(usb)
    said = [ln for ln in ring.splitlines() if "the Bluetooth passkey is a new one" in ln]
    check("bonds: the unit forgot its stored pairings at the start with the new passkey",
          bool(said) and "forgotten, every phone pairs again" in said[0],
          said[0][-110:] if said else "no line in the log")
    addr = scan_addr(bench) or addr
    # the central still holds its bond: no pairing, the old key must not open the link. The agent would
    # answer the new passkey, so a pairing BlueZ starts by itself shows as agent_prompted, not as a bond
    r = probe(bench, addr, other, "reconnect")
    check("bonds: the bond made under the old passkey no longer opens the link",
          "bond_persisted=True" not in r, r.strip().splitlines()[0][:110])
    s = ble_state(usb)
    check("bonds: a reconnect with the old bond is no failed pairing for the guard",
          s.get("pair_failed") == 0, f"pair_failed {s.get('pair_failed')}, pair_wait_s {s.get('pair_wait_s')}")
    remove_bond(bench, addr)
    r = probe(bench, addr, other, "pair")
    check("bonds: a pairing with the new passkey works", "ok=True" in r, r.strip())
    remove_bond(bench, addr)
    # no value of the bench's stays: the passkey of this run back (the found one comes with --restore)
    set_ble(usb, True, passkey)
    if submit:
        submit_reboot(usb)
        time.sleep(10)
        wait_dut(usb)


def check_ring(usb):
    try:
        st, txt = api(usb, "/api/logs/ring", raw=True)
    except Exception as e:
        check("log ring readable", False, str(e))
        return
    if st != 200:
        check("log ring readable", False, f"status {st}")
        return
    errs = [l for l in txt.splitlines() if "E (" in l]
    own = [l for l in errs if any(t in l for t in OWN_TAGS)]
    check("no E line from the Bluetooth tags", not own,
          f"{len(errs)} E lines total, {len(own)} own"
          + (f": {own[0][:120]}" if own else ""))
    other = [l for l in errs if l not in own]
    if other:
        print(f"  WARN: {len(other)} E line(s) of other tags in the ring "
              f"(WiFi is off for this bench): {other[0][:120]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--usb", default="192.168.82.1")
    ap.add_argument("--bench", default="rpi001")
    ap.add_argument("--passkey", type=int, default=421337)
    ap.add_argument("--setup", action="store_true",
                    help="save the found documents, then WiFi off / BLE on")
    ap.add_argument("--restore", action="store_true",
                    help="put the found documents back, then exit")
    ap.add_argument("--skip-guard", action="store_true",
                    help="without the legs of 2026-12-04 (the passkey rule, the pairing guard, "
                         "the bonds rule): they add about seven minutes and two restarts")
    ap.add_argument("--skip-window", action="store_true",
                    help="without the legs of 2026-12-05 (the pairing window): they add about "
                         "six minutes and four restarts")
    args = ap.parse_args()

    if args.restore:
        restore(args.usb)
        sys.exit(0)

    # push the probe
    subprocess.run(["scp", "-q", os.path.join(HERE, "ble_bond_probe.py"),
                    f"{args.bench}:/tmp/ble_bond_probe.py"], check=True)

    if args.setup:
        save_found(args.usb)
        set_wifi_mode(args.usb, "off")
        set_ble(args.usb, True, args.passkey)
        submit_reboot(args.usb)
        print("setup: WiFi off, BLE on, rebooting...")
        if not wait_dut(args.usb):
            check("DUT came back after setup", False)
            sys.exit(1)
        time.sleep(5)

    # failed pairings an earlier run left behind (the count survives a restart) would turn this run's
    # pairings away: lifted first, and said
    left = ble_state(args.usb)
    if left.get("pair_failed"):
        print(f"  {left.get('pair_failed')} failed pairings were left by an earlier run "
              f"({left.get('pair_wait_s')} s of wait): lifted")
        api(args.usb, "/api/ble/pairing/reset", "POST")

    st = api(args.usb, "/api/status")[1]
    check("BLE enabled + off the RAM cliff",
          st["bits"]["ble_enabled"] and st["memory"]["internal"]["free"] >
          20000, f"free={st['memory']['internal']['free']}")
    check_host_task(args.usb, "before the pairing")

    addr = scan_addr(args.bench)
    check("DUT advertising (scannable)", addr is not None, addr or "no adv")
    if addr is None:
        print("BLE SECURITY FAIL:", ", ".join(fails))
        sys.exit(1)

    # 1) GATE: wrong passkey must be refused, nothing readable
    remove_bond(args.bench, addr)
    r = probe(args.bench, addr, (args.passkey + 1) % 1000000, "wrongkey")
    check("gate: wrong passkey blocked (no char readable unpaired)",
          "wrongkey_read=blocked" in r, r.strip())

    # 2) PAIR: correct passkey pairs (MITM) + gated read works
    remove_bond(args.bench, addr)
    fj0 = flash_jobs(args.usb)
    r = probe(args.bench, addr, args.passkey, "pair")
    check("pair: correct passkey pairs + gated Device-Info read",
          "ok=True" in r, r.strip())
    check_worker(args.usb, fj0, "the pairing")
    check_host_task(args.usb, "after the pairing")

    # 3) PERSIST: reboot the DUT, reconnect with NO re-pair
    api(args.usb, "/api/restart", "POST")
    print("  rebooting DUT to test bond persistence...")
    time.sleep(14)
    if not wait_dut(args.usb):
        check("DUT came back after reboot", False)
        sys.exit(1)
    time.sleep(5)
    fj1 = flash_jobs(args.usb)
    addr2 = scan_addr(args.bench) or addr
    r = probe(args.bench, addr2, args.passkey, "reconnect")
    check("persist: bond survives reboot, reconnect w/o passkey",
          "bond_persisted=True" in r, r.strip())
    # a bonded peer's CCCD subscription is a store write too
    fj2 = flash_jobs(args.usb)
    print(f"  flash worker after the reconnect: marshalled "
          f"{fj1.get('marshalled')} -> {fj2.get('marshalled')}, refusals "
          f"{fj2.get('refusals')}, stack_hw_min {fj2.get('stack_hw_min')}")
    check("no flash job refused (the reconnect)", fj2.get("refusals", 0) == 0,
          f"refusals {fj2.get('refusals')}")
    check_host_task(args.usb, "after the reconnect")

    # 4) to 6) the passkey rule, the pairing guard, the bonds rule (2026-12-04)
    addr3 = addr2
    if not args.skip_guard:
        leg_factory(args.usb)
        addr3 = leg_guard(args.usb, args.bench, addr2, args.passkey)
        # with the window's legs behind it the run's passkey must be in force again: their first start
        # is to be the one behind "Bluetooth switched on" and no other
        leg_bonds(args.usb, args.bench, addr3, args.passkey,
                  submit=not args.setup or not args.skip_window)
    # 7) the pairing window (2026-12-05)
    if not args.skip_window:
        ble_pairing_window_legs.leg_window(sys.modules[__name__], args.usb, args.bench, addr3,
                                           args.passkey)
        if not args.setup:
            submit_reboot(args.usb)     # the run's passkey and no window, as found by the legs
            time.sleep(10)
            wait_dut(args.usb)
    check_ring(args.usb)

    if fails:
        print("BLE SECURITY FAIL:", ", ".join(fails))
        sys.exit(1)
    print("BLE SECURITY PASS")


if __name__ == "__main__":
    main()
