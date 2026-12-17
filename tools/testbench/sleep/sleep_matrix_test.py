#!/usr/bin/env python3
"""Sleep robustness matrix runner, see SLEEP_MATRIX.md for the map.

Per scenario: configure the subsystem, hold its live condition, drop to
12.5 V (sleep_delay_min=1), prove entry by supply-current delta, soak
asleep watching for spurious wakes, restore 14.0 V, prove the wake, then
run forensics: zero unexpected resets, exactly one new restart record
(power_wake/sleep_mode), /api/faults empty. A failed scenario recovers
the DUT (COM7 reset pulse: that port's open resets it anyway) and the
suite moves on. `wifi_ghost` runs LAST (its restore goes through the
DUT's own AP via the Pi).

Usage:  python tools/testbench/sleep_matrix_test.py
            [--only baseline,mqtt,...] [--psu-port auto|COMx]
            [--bench-host rpi001] [--elm-port auto|COMx]
Expected final line: SLEEP MATRIX PASS
"""
import argparse
import json
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))          # sleep_bench_test
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import bench_ports  # noqa: E402  (COM ports by role, tools/testbench/detect_ports.py)
import sim_net  # noqa: E402  (the simulator's own link on any LAN)

from bench_psu import open_psu          # noqa: E402  (ECU sim v2's OBD pin 16)
from sleep_bench_test import PiHttp, mA  # noqa: E402
from stored_settings import as_stored, bench_passkey  # noqa: E402

sim_net.install()

V_AWAKE = 14.0
V_SLEEPY = 12.5

results = []   # (key, verdict, detail)


def pi_sh(host, cmd, stdin=None, timeout=60):
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", host, cmd],
                       input=stdin, capture_output=True, text=True,
                       timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


class Rig:
    """Everything a scenario needs: PSU, DUT-over-Pi, local serial."""

    def __init__(self, args):
        self.args = args
        self.psu = open_psu(args.psu_port)
        self.dut = PiHttp(args.bench_host, "auto")
        self.reboots = 0  # config reboots we caused (forensics budget)
        # the WiCAN console (2026-10-02): without it the 2026-10-01 runs could
        # not say WHY a scenario failed (the critical-floor "no entry" was a
        # VPN restart panic resetting the floor's timer). A console open may
        # reset the DUT once; recover() needs the port too, so the Dut there
        # reopens it only while this is closed.
        self.con = None
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wifi"))
            from wican_fresh_bench import Console
            self.con = Console(bench_ports.resolve("auto", ("wican_console", "ch342_console"), "COM7"), 2000000)
            print("console captured for forensics")
        except Exception as e:  # noqa: BLE001
            print(f"(no console capture: {e})")
        self.con_mark = 0.0
        self.expected_panics = 0  # bootloop_guard injects its own
        self.awake_ref_a = None   # awake at V_AWAKE after a power cycle
        self._bench_ap_active = None

    def take_awake_ref(self):
        """What the device draws awake right after a POWER CYCLE, at V_AWAKE:
        the reference every wake of the suite is held against. A wake is a
        reboot, and what a sleep entry latched off (a pad hold outlives a
        reset) is only back after power was really gone."""
        self.psu.set_voltage(V_AWAKE)
        self.psu.output(False)
        time.sleep(4)
        self.psu.output(True)
        assert self.dut.wait_up(180), "DUT lost after the reference power cycle"
        time.sleep(15)  # WiFi, the OBD chip and the USB port are up
        self.awake_ref_a = statistics.mean(self.psu.sample_current(8))
        print(f"reference: awake {mA(self.awake_ref_a)} at {V_AWAKE} V "
              f"after a power cycle")

    def bench_ap(self, cmd, timeout=60):
        """A console command to the bench_ap P4 instrument (via the Pi's
        daemon). Since 2026-10-02 this is the ONLY access point the runner
        touches: the Pi's mt76 radios (assoc-status stall, reason 204, the
        twin-hotspot re-activation) are no longer part of the bench."""
        return self.pi("python3 ~/wican/tools/testbench/pi/bench_ap_cli.py "
                       f"'{cmd}'", timeout=timeout)

    def bench_ap_active(self):
        """True when the Pi serves the DUT through the P4 (wican-bench-usb)."""
        if self._bench_ap_active is None:
            rc, _ = self.pi("nmcli -t -f NAME con show --active "
                            "| grep -qx wican-bench-usb")
            self._bench_ap_active = (rc == 0)
        return self._bench_ap_active

    def cli(self, line, pattern, timeout=6.0):
        """A bench CLI line to the DUT over the held console; the line the
        reply matches, or None. The ws_cli channel is parked by default
        (/ws/cli answers 404), so without a console the scenario is skipped
        rather than guessed."""
        if not self.con:
            raise SkipScenario("needs the console (ws_cli ships parked: "
                               "/ws/cli is a 404 unless enabled)")
        return self.con.cmd(line, pattern, timeout)

    def mark(self):
        """Remember where the console is (start of a scenario)."""
        snap = self.con.snapshot() if self.con else []
        self.con_mark = snap[-1][0] if snap else 0.0
        self.expected_panics = 0

    def forensics(self, key):
        """Panics since the mark are failures; print the lines that explain one."""
        if not self.con:
            return None
        lines = [(t, x) for t, x in self.con.snapshot() if t >= self.con_mark]
        # the whole capture of the scenario, not only the lines picked below:
        # the 2026-10-05 bootloop_guard failure could not be read from 14
        # "telling" lines
        out = Path(__file__).resolve().parents[3] / "test-reports" / "logs" / \
            f"sleep_matrix_console_{key}_{time.strftime('%Y%m%d_%H%M%S')}.log"
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("".join(f"{t:9.3f} {x}\n" for t, x in lines),
                           encoding="utf-8", errors="replace")
            print(f"  console ({key}): all {len(lines)} lines in {out}")
        except OSError as e:
            print(f"  console ({key}): could not save the capture: {e}")
        # not the restart tracker's own lines: since 2026-10-05 the boot after
        # a crash quotes it (`previous run crashed: abort: abort() was called
        # ...`), which counted every injected panic twice
        panics = [x for _, x in lines
                  if ("Guru Meditation" in x or "assert failed" in x or "abort()" in x)
                  and "restart_tracker:" not in x]
        if self.expected_panics and len(panics) <= self.expected_panics:
            print(f"  console ({key}): {len(panics)} injected panic(s), as the scenario intended")
            panics = []
        # the crash park (2026-10-05): a DUT that parked looks asleep on the
        # supply (47 mA) and never wakes on voltage; its console says so once
        parked = [x for _, x in lines if "WICAN PARK" in x]
        if parked:
            print(f"  console ({key}): THE DUT PARKED ITSELF ({parked[-1].strip()}): "
                  "three crashes in a row before any run settled. TESTING.md, "
                  "\"When the DUT disappears in the middle of a test\"")
        keep = [x for _, x in lines if re.search(r"Guru|Backtrace|panic|assert|abort\(\)|sleep_manager|vpn_manager|tailscale|boot #|critical battery|crash-loop brake|WICAN PARK| park: ", x)]
        if keep:
            print(f"  console ({key}): {len(lines)} lines since the scenario started; the telling ones:")
            for x in keep[-14:]:
                print("    ", x.strip()[:150])
        return panics

    # ---- DUT config ------------------------------------------------------

    def put_settings(self, comp, patch, wait=True):
        """Merge-PUT one component's settings; submit-reboot if changed.
        wait=False for changes that knowingly take the DUT offline
        (e.g. the ghost-SSID scenario)."""
        cur = self.dut.get(f"/api/settings/{comp}")
        assert cur, f"{comp} settings unreachable"
        cur.pop("degraded", None)
        cur.pop("pending_reboot", None)
        cur.update(patch)
        r = self.dut.put_json(f"/api/settings/{comp}", cur)
        assert r is not None and "error" not in r, f"{comp} PUT: {r}"
        if not r.get("changed"):
            return False
        r = self.dut.post("/api/settings/submit")
        assert r and r.get("reboot"), f"submit: {r}"
        self.reboots += 1
        time.sleep(8)
        if wait:
            assert self.dut.wait_up(120), "DUT lost after submit-reboot"
        return True

    def pi(self, cmd, stdin=None, timeout=60):
        return pi_sh(self.args.bench_host, cmd, stdin, timeout)

    def dut_gw(self):
        """The bench-hotspot gateway serving the DUT (10.42.X.1)."""
        ip = self.dut.base.split("//")[1]
        return ".".join(ip.split(".")[:3]) + ".1"

    def recover(self):
        """Whatever state the DUT is in: hard reset via COM7 + 13.5 V."""
        self.psu.set_voltage(13.5)
        self.psu.output(True)
        had_con = self.con is not None
        self.console_pause()
        try:
            from dut import Dut
            d = Dut(bench_ports.resolve("auto", ("wican_console", "ch342_console"), "COM7"), 2000000)
            d.hard_reset()
            d.expect(r"WICAN BOOT", 40)
            d.close()
        except Exception as e:
            print(f"  (recover: console reset failed: {e})")
        if had_con:
            try:
                from wican_fresh_bench import Console
                self.con = Console(bench_ports.resolve("auto", ("wican_console", "ch342_console"), "COM7"), 2000000)
            except Exception as e:  # noqa: BLE001
                print(f"  (recover: console not reopened: {e})")
        if self.dut.wait_up(90) is None:
            # The console reset above can leave the chip in the ROM's download
            # mode (2026-10-05, twice in a row: silent, 73 mA, esptool syncs
            # with `--before no-reset`). A power cycle boots the app whatever
            # the adapter's lines did; only then is the AP worth a suspicion.
            print("  (recover: DUT still away; power cycle)")
            self.psu.output(False)
            time.sleep(4)
            self.psu.output(True)
        if self.dut.wait_up(120) is None:
            # the DUT cannot rejoin: cycle the bench AP, i.e. the bench_ap P4
            # (a console command). Nothing here touches the Pi's own radios.
            if self.bench_ap_active():
                print("  (recover: DUT still away; cycling bench_ap)")
                self.bench_ap("ap off")
                time.sleep(3)
                self.bench_ap("ap on")
            else:
                print("  (recover: DUT still away and no bench_ap instrument "
                      "is serving; the Pi radios are not used)")
            self.dut.wait_up(150)

    def console_pause(self):
        if self.con:
            self.con.close()
            self.con = None


# ---- the sleep/soak/wake core (shared by every scenario) -----------------

def starts_whole(rig, awake_a, volts, online=True):
    """Before a scenario sleeps the device: it must draw what it drew after
    the suite's power cycle (rig.awake_ref_a), or an earlier wake left
    something off and this scenario would compare against a device that is
    already short of a load. `online` False: the scenario runs the device in
    another state on purpose (WiFi suspended, off the bench net)."""
    ref = rig.awake_ref_a
    if not ref or not online:
        return
    want = ref * V_AWAKE / volts
    assert awake_a >= 0.8 * want, \
        f"starts at only {mA(awake_a)} at {volts} V: after a power cycle " \
        f"the device drew {mA(ref)} at {V_AWAKE} V (about {mA(want)} " \
        f"here); a load is off, left so by an earlier wake"


def back_to_awake(rig, awake_a, volts_before, online=True):
    """After a wake the device must draw again what it drew before it slept
    (`awake_a` at `volts_before`; the PSU is at V_AWAKE now) and what it
    drew after the suite's power cycle. Until 2026-10-05 a wake was only
    judged as "more than asleep", and a load that stays OFF after a wake
    passed every scenario: the USB rail, 76 mA, latched low by the sleep
    entry's pad hold and never released (awake 89 mA after a wake against
    165 mA after a power cycle; `bootloop_guard` only tripped over it because
    its threshold was a sample from the teardown ramp). Constant power is
    close enough for the voltage; 20 % covers what legitimately differs after
    a reboot (a client that is gone, traffic)."""
    time.sleep(10)  # this boot's WiFi and USB are up
    after_a = statistics.mean(rig.psu.sample_current(8))
    want = awake_a * volts_before / V_AWAKE
    if rig.awake_ref_a and online:
        want = max(want, rig.awake_ref_a)
    assert after_a >= 0.8 * want, \
        f"awake again at only {mA(after_a)}: before the sleep it drew " \
        f"{mA(awake_a)} at {volts_before} V, after a power cycle " \
        f"{mA(rig.awake_ref_a or 0)} at {V_AWAKE} V; something stays off " \
        f"after a wake"
    print(f"  back at {mA(after_a)} (before the sleep: {mA(awake_a)} at "
          f"{volts_before} V)")


def sleep_cycle(rig, key, soak_s=90, entry_extra_s=90, offline_ok=False,
                wake_http=True, seq_base=None, before_wake=None):
    """Drop -> entry -> soak -> wake -> forensics. Raises on failure.
    offline_ok: don't require HTTP to be answering before/after (BLE
    suspends WiFi; the ghost DUT is off the bench net entirely).
    wake_http=False skips every HTTP assert (current-only cycle);
    seq_base overrides the forensic baseline captured here;
    before_wake runs after the clean soak, before the voltage rises
    (wifi_ghost brings the bench AP back while the DUT still sleeps)."""
    dut, psu = rig.dut, rig.psu

    # forensic baseline right before the drop
    hist = (dut.get("/api/restart/history") or {}) if wake_http else {}
    seq0 = seq_base if seq_base is not None else \
        ((hist.get("records") or [{}])[0]).get("seq", -1)
    unexpected0 = hist.get("unexpected_resets", -1)

    awake_a = statistics.mean(psu.sample_current(4))
    starts_whole(rig, awake_a, V_AWAKE, online=not offline_ok)
    gate = awake_a - 0.030
    print(f"  awake {mA(awake_a)}; dropping to {V_SLEEPY} V")
    psu.set_voltage(V_SLEEPY)
    t0 = time.time()

    entry = psu.wait_current(lambda a: a < gate,
                             timeout_s=60 + entry_extra_s)
    took = time.time() - t0
    assert entry is not None, \
        f"no sleep entry (never below {mA(gate)} in {took:.0f} s)"
    sleep_a = statistics.mean(psu.sample_current(6))
    print(f"  asleep after {took:.0f} s, {mA(sleep_a)} "
          f"(delta {mA(awake_a - sleep_a)}); soaking {soak_s} s")

    # soak: watch for spurious wakes (sustained current rise) and for
    # the DUT answering HTTP (it must be gone)
    wake_thresh = sleep_a + 0.025
    high = 0
    t_soak = time.time()
    next_http = t_soak + 45
    while time.time() - t_soak < soak_s:
        a = psu.meas_current()
        high = high + 1 if a > wake_thresh else 0
        assert high < 4, \
            f"spurious wake during soak ({mA(a)} sustained at " \
            f"t+{time.time() - t_soak:.0f}s)"
        if not offline_ok and time.time() >= next_http:
            next_http += 60
            if dut.get("/api/sleep", timeout_s=3) is not None:
                raise AssertionError("DUT answering HTTP mid-soak")
        time.sleep(2)

    if before_wake is not None:
        before_wake()
        time.sleep(5)
    print(f"  soak clean; waking at {V_AWAKE} V")
    psu.set_voltage(V_AWAKE)
    awake = psu.wait_current(lambda a: a >= sleep_a + 0.030, timeout_s=60)
    assert awake is not None, "no wake current on voltage recovery"
    if not wake_http:
        print(f"  wake current {mA(awake)} (HTTP checks deferred)")
        return
    st = dut.wait_up(120)
    assert st, "DUT unreachable after wake"
    assert st.get("state") in ("normal", "wake_pending"), st
    back_to_awake(rig, awake_a, V_AWAKE, online=not offline_ok)

    # forensics
    hist = dut.get("/api/restart/history") or {}
    recs = hist.get("records") or []
    assert recs, "no restart records after wake"
    newest = recs[0]
    assert newest.get("planned_reason") == "power_wake" \
        and newest.get("source") == "sleep_mode", \
        f"wrong wake record: {json.dumps(newest)[:100]}"
    assert newest.get("seq") == seq0 + 1, \
        f"extra reboots during scenario (seq {seq0} -> " \
        f"{newest.get('seq')}): crash/recovery in between?"
    assert hist.get("unexpected_resets") == unexpected0, \
        f"unexpected resets grew: {unexpected0} -> " \
        f"{hist.get('unexpected_resets')}"
    for r in recs:
        if r.get("seq", 0) <= seq0:
            continue  # the ring keeps older sessions' records
        assert r.get("planned_reason") != "internal_recovery", \
            "OBD chip refused to stay asleep (internal_recovery)"
    faults = (dut.get("/api/faults") or {}).get("faults")
    assert faults == [], f"latched faults: {faults}"
    print(f"  wake clean ({mA(awake)}), forensics clean")


# ---- scenarios -----------------------------------------------------------

def s_baseline(rig):
    sleep_cycle(rig, "baseline")


def s_mqtt(rig):
    rig.put_settings("mqtt_manager",
                     {"enabled": True,
                      "url": f"mqtt://{rig.dut_gw()}:1883",
                      "client_id": "wican-sleep-matrix"})
    time.sleep(5)  # let it connect
    try:
        sleep_cycle(rig, "mqtt")
    finally:
        rig.put_settings("mqtt_manager", {"enabled": False, "url": ""})


def _start_tcp_poll(rig):
    """Continuous 010C polling over TCP:35000 from the Pi, background.
    Runs until the connection dies (sleep kills it) or 300 s."""
    ip = rig.dut.base.split("//")[1]
    script = (
        "import socket,time\n"
        "s=socket.create_connection(('%s',35000),timeout=5)\n"
        "s.settimeout(2)\n"
        "t=time.time()\n"
        "while time.time()-t<300:\n"
        "    try:\n"
        "        s.sendall(b'010C\\r')\n"
        "        s.recv(256)\n"
        "    except OSError:\n"
        "        break\n"
        "    time.sleep(0.2)\n" % ip)
    rig.pi("cat > /tmp/sleep_poll.py && "
           "nohup python3 /tmp/sleep_poll.py >/dev/null 2>&1 &",
           stdin=script)
    time.sleep(3)


def s_tcp_poll(rig):
    _start_tcp_poll(rig)
    sleep_cycle(rig, "tcp_poll")


def s_net_traffic(rig):
    ip = rig.dut.base.split("//")[1]
    rig.pi(f"nohup sh -c 'for i in $(seq 1 300); do "
           f"curl -s -m 2 http://{ip}/api/status >/dev/null; "
           f"sleep 0.2; done' >/dev/null 2>&1 &")
    _start_tcp_poll(rig)  # held socket too
    sleep_cycle(rig, "net_traffic")


def s_logger_can(rig):
    rig.put_settings("data_logger",
                     {"enabled": True, "format": "sqlite",
                      "can_log": True})
    _start_tcp_poll(rig)  # generate CAN traffic to log
    try:
        sleep_cycle(rig, "logger_can")
    finally:
        rig.put_settings("data_logger",
                         {"enabled": False, "can_log": False})


def s_elm_monitor(rig):
    import serial
    ser = serial.Serial(f"\\\\.\\{rig.args.elm_port}", 2000000,
                        timeout=0.2)
    try:
        ser.write(b"ATZ\r")
        time.sleep(1.5)
        ser.reset_input_buffer()
        ser.write(b"ATMA\r")  # monitor-all: chip streams until stopped
        time.sleep(1)
        sleep_cycle(rig, "elm_monitor")
    finally:
        try:
            ser.write(b" ")  # legacy: SPACE stops a monitor
            ser.close()
        except Exception:
            pass


def _ble_on(rig):
    """Bluetooth on for a scenario. Returns (changed, the passkey the unit
    held). Since 2026-12-04 a unit refuses `enabled: true` with the factory
    passkey ("Bluetooth needs a passkey of your own"), and its settings
    answer hides the passkey, so the one it holds is read from the export.
    The switch goes out with the bench's passkey when the unit holds the
    factory one (lib/stored_settings.bench_passkey), as blesec and blehttp
    do it."""
    doc = rig.dut.get("/api/settings/ble_manager") or {}
    as_stored(doc, "ble_manager",
              lambda: rig.dut.get("/api/settings/backup", timeout_s=20))
    held = doc.get("passkey")
    changed = rig.put_settings("ble_manager",
                               {"enabled": True, "passkey": bench_passkey(doc)})
    return changed, held


def _ble_off(rig, held):
    """Bluetooth off again, with the passkey the unit held: `enabled: false`
    with the factory passkey is a state the unit accepts."""
    patch = {"enabled": False}
    if held not in (None, ""):
        patch["passkey"] = held
    rig.put_settings("ble_manager", patch)


def s_ble_client(rig):
    rc, _ = rig.pi("python3 -c \"import sys; sys.path.append("
                   "'/home/meatpi/.local/lib/python3.11/site-packages');"
                   " import bleak\"")
    if rc != 0:
        raise SkipScenario("bleak not importable on the Pi")
    _, held = _ble_on(rig)
    script = (
        "import sys,asyncio\n"
        "sys.path.append('/home/meatpi/.local/lib/python3.11/"
        "site-packages')\n"
        "from bleak import BleakScanner, BleakClient\n"
        "async def main():\n"
        "    d=await BleakScanner.find_device_by_filter(\n"
        "        lambda dev,ad: (dev.name or '').startswith('WiC_'),"
        "timeout=20)\n"
        "    if not d: return\n"
        "    async with BleakClient(d) as c:\n"
        "        await asyncio.sleep(240)\n"
        "asyncio.run(main())\n")
    rig.pi("bluetoothctl devices 2>/dev/null | awk '/WiC_/{print $2}' | "
           "xargs -r -n1 bluetoothctl remove >/dev/null 2>&1; "
           "cat > /tmp/sleep_ble.py && "
           "nohup python3 /tmp/sleep_ble.py >/dev/null 2>&1 &",
           stdin=script)
    time.sleep(25)  # scan + connect window
    try:
        # a connected central may suspend WiFi (interface_manager),
        # verify by current only
        sleep_cycle(rig, "ble_client", offline_ok=True)
    finally:
        rig.pi("pkill -f sleep_ble.py 2>/dev/null; true")
        _ble_off(rig, held)


def s_wg_soak(rig):
    kg = rig.dut.post("/api/vpn/keygen")
    assert kg and kg.get("public_key"), f"keygen: {kg}"
    dut_pub = kg["public_key"]
    rc, srv_pub = rig.pi("sudo cat /etc/wireguard/wg-bench-server.pub")
    assert rc == 0 and len(srv_pub) == 44, srv_pub
    rc, base = rig.pi("sudo sed -n '1,/^\\[Peer\\]/p' "
                      "/etc/wireguard/wg-bench.conf")
    base = base.split("[Peer]")[0].rstrip()
    conf = f"{base}\n\n[Peer]\nPublicKey = {dut_pub}\n" \
           f"AllowedIPs = 10.66.0.2/32\n"
    rig.pi("sudo tee /etc/wireguard/wg-bench.conf >/dev/null",
           stdin=conf)
    rig.pi("sudo wg-quick down wg-bench 2>/dev/null; "
           "sudo wg-quick up wg-bench")
    rig.put_settings("vpn_manager",
                     {"enabled": True, "type": "wireguard",
                      "peer_public_key": srv_pub, "private_key": "",
                      "address": "10.66.0.2",
                      "routes": "10.66.0.0/24",
                      "endpoint": rig.dut_gw(), "port": 51821,
                      "keepalive_s": 5, "default_route": False})
    state = None
    for _ in range(45):
        st = rig.dut.get("/api/vpn") or {}
        state = st.get("state")
        if state == "connected":
            break
        time.sleep(2)
    assert state == "connected", f"WG never connected: {state}"
    print("  WireGuard connected; long soak (the delayed-panic window)")
    try:
        sleep_cycle(rig, "wg_soak", soak_s=600)
    finally:
        rig.put_settings("vpn_manager", {"enabled": False})
        rig.pi("sudo wg-quick down wg-bench 2>/dev/null; true")


def s_ts_soak(rig):
    raise SkipScenario("local headscale leg superseded on this bench "
                       "by ts_betty_soak (public control server)")


def _soak_sh(rig, script, up_args=""):
    """Run a betty public-soak script verb from the repo checkout
    (bash; drives betty + the Pi over ssh). Returns (rc, output)."""
    env = f"DUT_IP={rig.dut.base.split('//')[1]} "
    # GIT Bash explicitly (plain "bash" resolves to WSL's, which can't
    # see c:/ paths), forward slashes for its benefit
    bash = r"C:\Program Files\Git\bin\bash.exe"
    if not Path(bash).exists():
        bash = "bash"
    path = (Path(__file__).resolve().parents[1] / "vpn" / script).as_posix()
    p = subprocess.run([bash, "-c", f"{env}bash '{path}' {up_args}"],
                       capture_output=True, text=True, timeout=420)
    # without grep's own warnings about the scripts' patterns: on 2026-12-12
    # they filled the whole tail and the skip said nothing of the leg that
    # had failed
    out = "\n".join(line for line in (p.stdout + p.stderr).splitlines()
                    if "grep: warning:" not in line)
    return p.returncode, out[-2000:]


def s_wg_betty_soak(rig):
    """WireGuard against the PUBLIC betty endpoint (real internet path)
    + the 10-min asleep soak: the closest reproduction of the
    historical delayed-panic conditions."""
    rc, out = _soak_sh(rig, "wg_public_soak.sh", "up split")
    if rc != 0:
        raise SkipScenario(f"betty WG up failed: {out[-200:]}")
    try:
        # `up` submits and returns while the DUT reboots, wait for it,
        # then for the handshake
        time.sleep(8)
        assert rig.dut.wait_up(120), "DUT lost after WG submit-reboot"
        st = {}
        for _ in range(45):
            st = rig.dut.get("/api/vpn") or {}
            if st.get("state") == "connected":
                break
            time.sleep(2)
        assert st.get("state") == "connected", f"WG not connected: {st}"
        sleep_cycle(rig, "wg_betty_soak", soak_s=600)
    finally:
        # --wipe also disables/blanks the DUT's vpn config, without it
        # the DUT keeps dialing the (now dead) betty endpoint forever
        _soak_sh(rig, "wg_public_soak.sh", "down --wipe")
        # `down` submits and returns while the DUT reboots, as `up` does. The
        # next scenario's first request must not meet that restart
        # (2026-12-12: ts_betty_soak was skipped within a second, and the
        # PUT of kitchen_sink behind it got no answer)
        time.sleep(8)
        rig.dut.wait_up(120)


def s_ts_betty_soak(rig):
    """Tailscale via the PUBLIC headscale on betty + 10-min asleep
    soak. `up` also runs the register/tailnet/tunnel legs itself."""
    rc, out = _soak_sh(rig, "ts_public_soak.sh", "up")
    if rc != 0:
        # an `up` whose legs failed leaves the rig up and the DUT joined:
        # `down` puts the DUT's settings back (and does no harm when `up`
        # never got that far), then the DUT restarts
        _soak_sh(rig, "ts_public_soak.sh", "down")
        time.sleep(8)
        rig.dut.wait_up(120)
        raise SkipScenario(f"betty TS up failed: {out[-300:]}")
    try:
        st = rig.dut.get("/api/vpn") or {}
        assert st.get("state") == "connected", f"TS not connected: {st}"
        sleep_cycle(rig, "ts_betty_soak", soak_s=600)
    finally:
        _soak_sh(rig, "ts_public_soak.sh", "down")


def s_kitchen_sink(rig):
    rig.put_settings("mqtt_manager",
                     {"enabled": True,
                      "url": f"mqtt://{rig.dut_gw()}:1883",
                      "client_id": "wican-sleep-matrix"})
    rig.put_settings("data_logger",
                     {"enabled": True, "format": "sqlite",
                      "can_log": True})
    _start_tcp_poll(rig)
    time.sleep(5)
    try:
        sleep_cycle(rig, "kitchen_sink", soak_s=300)
    finally:
        rig.put_settings("data_logger",
                         {"enabled": False, "can_log": False})
        rig.put_settings("mqtt_manager", {"enabled": False, "url": ""})


def s_wifi_ghost(rig):
    """The configured network is ABSENT: the station's connect-retry loop
    is live at sleep entry. Since 2026-10-02 the bench_ap P4 plays the
    vanished network (`ap off`): no DUT setting changes, no Pi radio, no
    join of the DUT's own AP (the old restore needed the Pi's wtest0, a
    password that had rotated, and re-armed the hotspot's autoconnect).
    The AP comes back while the DUT sleeps (home again before the
    ignition); the wake reboot must rejoin on its own. Current-only
    cycle (the DUT is off the net); forensics deferred to the rejoin.
    RUNS LAST: the one scenario that takes the DUT off the bench net."""
    if not rig.bench_ap_active():
        raise SkipScenario("needs the bench_ap instrument (the Pi radios "
                           "are not used by this runner)")
    hist = rig.dut.get("/api/restart/history") or {}
    seq0 = ((hist.get("records") or [{}])[0]).get("seq", -1)
    unexpected0 = hist.get("unexpected_resets", -1)

    rc, out = rig.bench_ap("ap off")
    assert rc == 0, f"bench_ap 'ap off' failed: {out[-120:]}"
    print("  bench AP off; letting the DUT's retry loop get going")
    time.sleep(25)
    assert rig.dut.get("/api/sleep", timeout_s=3) is None, \
        "DUT still answering with the bench AP off"
    try:
        sleep_cycle(rig, "wifi_ghost", offline_ok=True, wake_http=False,
                    before_wake=lambda: rig.bench_ap("ap on"))
    finally:
        rig.bench_ap("ap on")  # idempotent on the P4
    st = rig.dut.wait_up(180)
    assert st, "DUT did not rejoin the bench AP after the wake reboot"

    # deferred forensics: exactly one reboot (the wake), zero unexpected
    hist = rig.dut.get("/api/restart/history") or {}
    recs = hist.get("records") or []
    newest = recs[0] if recs else {}
    assert newest.get("planned_reason") == "power_wake" \
        and newest.get("seq") == seq0 + 1, \
        f"wake record wrong (expected seq {seq0 + 1} power_wake): " \
        f"{json.dumps(newest)[:160]}"
    assert hist.get("unexpected_resets") == unexpected0, \
        f"unexpected resets grew: {unexpected0} -> " \
        f"{hist.get('unexpected_resets')}"
    for r in recs:
        if r.get("seq", 0) <= seq0:
            continue  # older sessions' records stay in the ring
        assert r.get("planned_reason") != "internal_recovery", \
            "OBD chip refused to stay asleep"
    print("  rejoined the bench AP after the wake; forensics clean")


def s_periodic_critical(rig):
    """Periodic check-in wake + the < 11.90 V CRITICAL floor.
    Control leg at 12.5 V: periodic_wakeup (5 min, the schema's minimum
    since 2026-09-06) MUST fire while sleeping (awake current burst).
    Critical leg at 11.75 V (DUT reads ~11.68 < SM_CRITICAL_V): periodic
    wake MUST stay suppressed for an interval and a half, only voltage
    recovery may touch a critical battery."""
    rig.put_settings("sleep_manager",
                     {"enabled": True, "periodic_wakeup": True,
                      "wakeup_interval_min": 5, "sleep_delay_min": 1})

    def enter_and_measure(v_hold):
        rig.psu.set_voltage(V_AWAKE)
        assert rig.dut.wait_up(120), "DUT not up pre-leg"
        time.sleep(5)
        awake_a = statistics.mean(rig.psu.sample_current(4))
        rig.psu.set_voltage(v_hold)
        entry = rig.psu.wait_current(lambda a: a < awake_a - 0.030,
                                     timeout_s=150)
        assert entry is not None, f"no sleep entry at {v_hold} V"
        sleep_a = statistics.mean(rig.psu.sample_current(6))
        return awake_a, sleep_a

    def burst_watch(sleep_a, secs):
        """True if a sustained awake burst (periodic wake) is seen."""
        high = 0
        t0 = time.time()
        while time.time() - t0 < secs:
            if rig.psu.meas_current() > sleep_a + 0.025:
                high += 1
                if high >= 3:
                    return True
            else:
                high = 0
            time.sleep(2)
        return False

    try:
        # control: periodic wake must fire within ~1 min of entry
        awake_a, sleep_a = enter_and_measure(V_SLEEPY)
        print(f"  control: asleep {mA(sleep_a)} at {V_SLEEPY} V; "
              f"watching for the 5-min periodic wake")
        assert burst_watch(sleep_a, 390), \
            "periodic wake never fired at 12.5 V"
        print("  control: periodic wake fired")

        # critical: below 11.90 V nothing may wake it but voltage
        awake_a, sleep_a = enter_and_measure(11.75)
        print(f"  critical: asleep {mA(sleep_a)} at 11.75 V; "
              f"an interval and a half of silence expected")
        assert not burst_watch(sleep_a, 450), \
            "periodic wake fired BELOW the critical floor"
        print("  critical: no periodic wake (correct)")

        rig.psu.set_voltage(V_AWAKE)
        awake = rig.psu.wait_current(lambda a: a >= sleep_a + 0.030,
                                     timeout_s=60)
        assert awake is not None, "no voltage wake from critical sleep"
        st = rig.dut.wait_up(120)
        assert st, "DUT unreachable after critical wake"
        hist = rig.dut.get("/api/restart/history") or {}
        newest = (hist.get("records") or [{}])[0]
        assert newest.get("planned_reason") == "power_wake", newest
        print("  voltage wake from critical sleep clean")
    finally:
        rig.psu.set_voltage(V_AWAKE)
        rig.dut.wait_up(120)
        rig.put_settings("sleep_manager",
                         {"periodic_wakeup": False,
                          "wakeup_interval_min": 30})


def _sim_rxlog_new(since_seq, want_id="7DF"):
    """Frames the ECU sim sniffed since seq (the DUT's own requests are
    id 7DF). The sim's REST rides its USB network link (sim_net finds it)."""
    import urllib.request
    with urllib.request.urlopen(
            sim_net.sim_url() + "/api/ecu/rxlog", timeout=5) as r:
        d = json.loads(r.read().decode())
    frames = [f for f in d.get("frames", [])
              if f.get("seq", 0) > since_seq
              and f.get("id", "").upper() == want_id]
    return d.get("seq", 0), len(frames)


def s_autopid_poll(rig):
    """REAL autopid polling (the configured vehicle profile + ECU sim):
    proves (1) polling live on the wire, (2) pause_follow_sleep stops
    REQUESTS below sleep_mv (legacy disable_pid_requests parity, via
    the sim's rxlog), (3) clean sleep entry mid-poll."""
    rig.put_settings("autopid", {"enabled": True})
    time.sleep(10)

    seq, _ = _sim_rxlog_new(0)
    time.sleep(6)
    seq, n_active = _sim_rxlog_new(seq)
    print(f"  polling live: {n_active} requests on the wire in 6 s")
    assert n_active >= 3, "autopid not polling the ECU"

    # pause_follow_sleep: disable sleep so the countdown can't race the
    # pause window, drop below sleep_mv, requests must stop
    rig.put_settings("sleep_manager", {"enabled": False})
    time.sleep(8)
    rig.psu.set_voltage(V_SLEEPY)
    time.sleep(12)  # watch: below_v 5 s hold + margin
    seq, _ = _sim_rxlog_new(seq)
    time.sleep(8)
    seq, n_paused = _sim_rxlog_new(seq)
    print(f"  below sleep_mv: {n_paused} requests in 8 s "
          f"(pause_follow_sleep)")
    assert n_paused == 0, \
        f"requests continued below sleep voltage ({n_paused} in 8 s)"

    rig.psu.set_voltage(V_AWAKE)
    time.sleep(12)  # +0.3 V hysteresis + resume
    seq, _ = _sim_rxlog_new(seq)
    time.sleep(6)
    seq, n_resumed = _sim_rxlog_new(seq)
    print(f"  recovered: {n_resumed} requests in 6 s (resumed)")
    assert n_resumed >= 3, "polling did not resume after recovery"

    # sleep entry mid-poll (the legacy 'sleeps while polling' breaker)
    rig.put_settings("sleep_manager", {"enabled": True,
                                       "sleep_delay_min": 1})
    try:
        sleep_cycle(rig, "autopid_poll")
    finally:
        rig.put_settings("autopid", {"enabled": False})


def s_forced_sleep(rig):
    """`sleep test 30` over the console: the forced-entry bench hook, the
    full entry sequence + ~30 s of naps + wake-by-test-timer reboot.
    (Until 2026-10-02 this went over ws_cli, which ships parked: the
    "CLI refused" of the 2026-10-01 runs was its 404.)"""
    # before the command: the three seconds after it are the teardown, and a
    # mean over them is no awake current (it read 88 mA on 2026-10-05)
    awake_a = statistics.mean(rig.psu.sample_current(3))
    starts_whole(rig, awake_a, V_AWAKE)
    hit = rig.cli("sleep test 30", r"entering test sleep|TEST sleep", 8)
    assert hit, "the CLI did not acknowledge `sleep test 30`"

    entry = rig.psu.wait_current(lambda a: a < awake_a - 0.030,
                                 timeout_s=60)
    assert entry is not None, "forced entry never slept"
    t_entry = time.time()
    print(f"  forced entry ({mA(entry)}); timed wake expected ~30 s")
    sleep_a = statistics.mean(rig.psu.sample_current(5))
    awake = rig.psu.wait_current(lambda a: a >= sleep_a + 0.030,
                                 timeout_s=75)
    assert awake is not None, "no timed wake"
    took = time.time() - t_entry
    assert 20 <= took <= 70, f"wake after {took:.0f} s (expected ~30)"
    st = rig.dut.wait_up(120)
    assert st, "DUT unreachable after timed wake"
    back_to_awake(rig, awake_a, V_AWAKE)
    hist = rig.dut.get("/api/restart/history") or {}
    newest = (hist.get("records") or [{}])[0]
    assert newest.get("planned_reason") == "power_wake", newest
    print(f"  timed wake after {took:.0f} s, record clean")


def s_bootloop_guard(rig):
    """The LAST-LINE battery defense: >=3 unexpected resets below
    12.10 V must park the device asleep, with sleep DISABLED in
    settings (the guard is setting-independent, legacy parity).
    Panics are injected via `restart_tracker --panic` over the console."""
    rig.put_settings("sleep_manager", {"enabled": False})
    try:
        _bootloop_guard_body(rig)
    finally:
        # cleanup: re-enable sleep, then a REAL power cycle to wipe the
        # PSRAM-retained counter (warm resets keep it by design). In a finally
        # since 2026-10-02: a failed run left sleep DISABLED for every scenario
        # after it.
        rig.psu.set_voltage(V_AWAKE)
        rig.dut.wait_up(150)
        try:
            rig.put_settings("sleep_manager", {"enabled": True})
        except AssertionError as e:
            print(f"  (cleanup: could not re-enable sleep: {e})")
        rig.psu.output(False)
        time.sleep(3)
        rig.psu.set_voltage(V_AWAKE)
        rig.psu.output(True)
        assert rig.dut.wait_up(180), "DUT lost after counter power-cycle"
        assert (rig.dut.get("/api/restart/history") or {}).get(
            "unexpected_resets") == 0, "counter did not clear"


def aim_dut_voltage(rig, want, first, within=0.03):
    """Set the supply so that the DUT's OWN reading is `want`: the guard and
    the critical floor judge by that reading, and it is not the supply's
    set-point (it differs by unit and by supply). Until 2026-12-03 the
    scenario set 12.05 V and trusted the DUT to read about 11.98 V; the unit
    on the bench that day read 12.10 to 12.11 V there, on the guard's gate
    (`volts < 12.10`), and the guard never tripped. Returns the set-point."""
    v_set = first
    got = None
    for _ in range(4):
        rig.psu.set_voltage(v_set)
        time.sleep(8)  # the battery monitor reads every 3 s
        reads = []
        for _ in range(3):
            b = rig.dut.get("/api/battery") or {}
            if b.get("voltage") is not None:
                reads.append(b["voltage"])
            time.sleep(1.5)
        assert reads, "the DUT's own voltage reading is unreachable"
        got = statistics.mean(reads)
        if abs(got - want) <= within:
            print(f"  supply at {v_set:.2f} V: the DUT itself reads {got:.2f} V")
            return v_set
        v_set = round(v_set - (got - want), 2)
    raise AssertionError(f"the DUT's own reading could not be brought to "
                         f"{want:.2f} V (it reads {got:.2f} V)")


def _bootloop_guard_body(rig):
    # the DUT's own reading in the middle between the critical floor
    # (11.90 V) and the guard's gate (12.10 V)
    v_guard = aim_dut_voltage(rig, 12.00, 12.05)

    def count():
        h = rig.dut.get("/api/restart/history") or {}
        return h.get("unexpected_resets", -1)

    def panic():
        rig.expected_panics += 1  # forensics must not count these
        # Since 2026-10-05 three QUICK crashes in a row park the device (the
        # crash-loop brake, system/crash_park_bench.py), and a parked device
        # does not wake on voltage. This scenario is about the BATTERY guard,
        # which counts unexpected resets whatever their pace: each run is
        # marked healthy first, so the brake stays out of it.
        said = rig.cli("restart_tracker --settle", r"Run marked settled", 4)
        assert said, "the CLI did not take `restart_tracker --settle`"
        rig.cli("restart_tracker --panic", r"Guru Meditation|panic", 4)

    c0 = count()
    assert c0 >= 0, "restart history unreachable"
    awake_a = statistics.mean(rig.psu.sample_current(4))
    starts_whole(rig, awake_a, v_guard)
    print(f"  unexpected_resets={c0}, awake {mA(awake_a)}; "
          f"injecting panics at {v_guard:.2f} V")
    tries = 0
    while count() < 3 and tries < 5:
        tries += 1
        panic()
        time.sleep(10)
        if tries + c0 < 3:  # guard not due yet, device comes back
            assert rig.dut.wait_up(120), \
                f"DUT lost after panic #{tries}"
    # the boot that reaches count>=3 must trip the guard (~20 s after
    # boot: 15 s grace + eval) and go to sleep
    entry = rig.psu.wait_current(lambda a: a < awake_a - 0.030,
                                 timeout_s=120)
    assert entry is not None, "guard never slept the device"
    # `entry` is a point on the teardown's ramp (about 1.5 s from 175 to
    # 47 mA; 96, 70 and 73 mA in three runs of 2026-10-05). The reference
    # for the wake is the settled sleep current, as in sleep_cycle(): with
    # the ramp's sample the scenario passed or failed by where it landed.
    time.sleep(3)
    sleep_a = statistics.mean(rig.psu.sample_current(5))
    print(f"  guard slept the device ({mA(sleep_a)}, first reading under "
          f"the gate {mA(entry)}); soaking 60 s")
    t0 = time.time()
    while time.time() - t0 < 60:
        assert rig.psu.meas_current() < awake_a - 0.020, \
            "device woke during guard sleep"
        time.sleep(2)
    assert rig.dut.get("/api/sleep", timeout_s=3) is None, \
        "DUT answering HTTP while guard-asleep"

    print("  waking at 14.0 V")
    rig.psu.set_voltage(V_AWAKE)
    awake = rig.psu.wait_current(lambda a: a >= sleep_a + 0.030,
                                 timeout_s=60)
    assert awake is not None, "no wake on voltage recovery"
    st = rig.dut.wait_up(120)
    assert st, "DUT unreachable after guard wake"
    back_to_awake(rig, awake_a, v_guard)
    hist = rig.dut.get("/api/restart/history") or {}
    newest = (hist.get("records") or [{}])[0]
    assert newest.get("planned_reason") == "power_wake", newest
    print(f"  wake clean; unexpected_resets="
          f"{hist.get('unexpected_resets')}")



# ---- scenarios added 2026-10-01 (the subsystems that arrived after July) ----

def s_usb_dongle(rig):
    """USB host active with a device on the connector at entry (the
    ESPNetLink dongle on this rig): the path that panicked on 2026-10-01
    (CherryUSB deinit inside a critical section; see cherryusb/PROVENANCE.md).
    Needs the dongle plugged; SKIP otherwise. After the wake the host must
    come back by itself."""
    usb = rig.dut.get("/api/usb") or {}
    if not usb.get("host_active"):
        raise SkipScenario("no USB device on the connector (host not active)")
    nl = rig.dut.get("/api/espnetlink") or {}
    print(f"  host active ({usb.get('vid')}:{usb.get('pid')}, driver {usb.get('driver')!r}), "
          f"espnetlink paired={nl.get('paired')} uplink={nl.get('uplink')}")
    mode0 = nl.get("mode")
    sleep_cycle(rig, "usb_dongle")
    t0 = time.time()
    while time.time() - t0 < 60:
        usb = rig.dut.get("/api/usb") or {}
        if usb.get("host_active"):
            break
        time.sleep(3)
    assert usb.get("host_active"), f"USB host did not come back after the wake: {usb}"
    print("  USB host back after the wake")
    # 2026-10-12: the wake re-boots the dongle too (same rail) and nothing
    # about a cut persists on it, so the WiCAN must pair it again by
    # itself: usb_rndis/usb_ncm = the wire up (ncm_up), wifi_modem = the
    # key re-read + cut (done) and the AP uplink when no home WiFi wins
    want = "ncm_up" if mode0 in ("usb_rndis", "usb_ncm") else "done"
    t0 = time.time()
    nl = {}
    while time.time() - t0 < 180:
        nl = rig.dut.get("/api/espnetlink") or {}
        if (nl.get("usb") or {}).get("pair_state") == want:
            break
        time.sleep(5)
    assert (nl.get("usb") or {}).get("pair_state") == want, \
        f"dongle not paired again after the wake ({mode0}): {nl.get('usb')}"
    print(f"  dongle paired again after the wake ({mode0}: {want}) "
          f"in {time.time() - t0:.0f} s, uplink={nl.get('uplink')}")
    if mode0 in ("usb_rndis", "usb_ncm"):
        # the dongle rebooted with the rail, so this is a cold fix with the
        # USB link live (the known GNSS desense): reported, not asserted
        # (2026-10-12: no fix in 180 s on the bench window, the wake itself
        # clean)
        t0 = time.time()
        while time.time() - t0 < 180:
            nl = rig.dut.get("/api/espnetlink") or {}
            if (nl.get("gps") or {}).get("valid"):
                break
            time.sleep(5)
        if (nl.get("gps") or {}).get("valid"):
            print(f"  GPS valid over the wire {time.time() - t0:.0f} s after the wake")
        else:
            print("  note: no GPS fix over the wire within 180 s of the wake "
                  "(a cold fix with the USB link live; the wake is judged above)")


def s_j2534_on(rig):
    """J2534 server listening (TCP 6809) at entry; restored off."""
    changed = rig.put_settings("j2534_server", {"enabled": True})
    try:
        st = rig.dut.get("/api/j2534") or {}
        assert st.get("listening"), f"J2534 not listening: {st}"
        sleep_cycle(rig, "j2534_on")
    finally:
        if changed:
            rig.put_settings("j2534_server", {"enabled": False})


def s_ble_idle_on(rig):
    """BLE platform on (ble_manager + the BLE channels) with NO central:
    advertising at entry. ble_client covers the connected case."""
    changed, held = _ble_on(rig)
    try:
        st = rig.dut.get("/api/ble") or {}
        assert st.get("enabled"), f"BLE not enabled: {st}"
        sleep_cycle(rig, "ble_idle_on", offline_ok=True)
    finally:
        if changed:
            _ble_off(rig, held)


def s_destinations(rig):
    """data_destinations publishing (the configured rows, MQTT to the Pi
    broker) at entry; SKIP when no row is configured."""
    st = rig.dut.get("/api/destinations")
    assert st is not None, "/api/destinations unreachable"
    rows = [d for d in (st.get("destinations") or []) if d.get("enabled")]
    if not rows:
        raise SkipScenario("no enabled destination configured on the DUT")
    rig.put_settings("mqtt_manager", {"enabled": True,
                                      "url": f"mqtt://{rig.dut_gw()}:1883"})
    changed = rig.put_settings("data_destinations", {"enabled": True})
    time.sleep(8)
    try:
        st = rig.dut.get("/api/destinations") or {}
        assert st.get("running"), f"destinations not running: {st}"
        sleep_cycle(rig, "destinations")
    finally:
        if changed:
            rig.put_settings("data_destinations", {"enabled": False})


def s_critical_floor(rig):
    """Sleep DISABLED in settings, 11.75 V: the critical floor (under 11.90 V
    for 5 min since 2026-10-06, 2 min before; the device states it as
    `critical_s` on /api/sleep) must put the device to sleep anyway, not
    before its delay ran out, keep it asleep, and 14 V must wake it
    (power_wake). Restores sleep enabled."""
    rig.put_settings("sleep_manager", {"enabled": False})
    try:
        st0 = rig.dut.wait_up(120)
        assert st0, "DUT not up with sleep disabled"
        floor_s = int(st0.get("critical_s", 120))    # no field = the 2 min firmware
        time.sleep(20)                               # past the 15 s boot grace
        awake_a = statistics.mean(rig.psu.sample_current(4))
        hist0 = rig.dut.get("/api/restart/history") or {}
        seq0 = ((hist0.get("records") or [{}])[0]).get("seq", -1)
        rig.psu.set_voltage(11.75)
        t0 = time.time()
        entry = None
        early = None
        while time.time() - t0 < floor_s + 90:
            a = rig.psu.meas_current()
            el = time.time() - t0
            if 30 <= el < floor_s - 20 and a < awake_a - 0.030 and early is None and rig.dut.get("/api/sleep", timeout_s=3) is None:
                early = el                           # asleep before the floor's delay: the old 2 min rule?
            if el >= floor_s - 20 and a < awake_a - 0.030 and rig.dut.get("/api/sleep", timeout_s=3) is None:
                entry = a
                break
            time.sleep(2)
        took = time.time() - t0
        assert early is None, f"asleep {early:.0f} s after the drop, before the floor's {floor_s} s"
        assert entry is not None, f"floor never slept the device ({took:.0f} s, awake {mA(awake_a)})"
        assert took <= floor_s + 80, f"floor took {took:.0f} s (expected ~{floor_s})"
        print(f"  asleep after {took:.0f} s with sleep DISABLED ({mA(entry)})")
        sleep_a = statistics.mean(rig.psu.sample_current(5))
        time.sleep(40)
        assert rig.dut.get("/api/sleep", timeout_s=3) is None, "woke up at 11.75 V"
        rig.psu.set_voltage(V_AWAKE)
        awake = rig.psu.wait_current(lambda a: a >= sleep_a + 0.030, timeout_s=60)
        assert awake is not None, "no wake on recovery"
        st = rig.dut.wait_up(150)
        assert st, "DUT unreachable after the wake"
        hist = rig.dut.get("/api/restart/history") or {}
        newest = (hist.get("records") or [{}])[0]
        assert newest.get("planned_reason") == "power_wake", f"wrong wake record: {json.dumps(newest)[:100]}"
        assert newest.get("seq") == seq0 + 1, f"extra reboots (seq {seq0} -> {newest.get('seq')})"
        assert hist.get("unexpected_resets") == hist0.get("unexpected_resets"), "unexpected resets grew"
        print(f"  wake clean ({mA(awake)}), record power_wake")
    finally:
        rig.psu.set_voltage(V_AWAKE)
        rig.dut.wait_up(150)
        rig.put_settings("sleep_manager", {"enabled": True})


def s_script_engine(rig):
    """A Berry script mid-run at entry (POST /api/scripts/run with a loop
    that sleeps up to the engine's runtime cap); SKIP when scripts are off."""
    ref = rig.dut.get("/api/scripts")
    assert ref is not None, "/api/scripts unreachable"
    if not ref.get("enabled"):
        raise SkipScenario("script_engine disabled")
    lim = ((rig.dut.get("/api/scripts/reference") or {}).get("limits") or {})
    step = min(int(lim.get("sleep_max_ms") or 1000), 1000)
    src = "var i = 0\nwhile i < 400\n  sleep_ms(%d)\n  i += 1\nend\n" % step
    ip = rig.dut.base.split("//")[1]
    script = "\n".join([
        "import json,urllib.request",
        "req=urllib.request.Request('http://%s/api/scripts/run',data=json.dumps({'src':%r}).encode(),headers={'Content-Type':'application/json'})" % (ip, src),
        "try:",
        "    print(urllib.request.urlopen(req,timeout=2).read()[:80])",
        "except Exception as e:",
        "    print('started (no reply in 2 s is expected):',e)",
    ]) + "\n"
    rig.pi("nohup python3 - >/tmp/sleep_script.log 2>&1 &", stdin=script)
    time.sleep(4)
    st = rig.dut.get("/api/scripts") or {}
    assert st.get("busy"), f"script not running: {st}"
    try:
        sleep_cycle(rig, "script_engine")
    finally:
        rig.dut.post("/api/scripts/stop")


class SkipScenario(Exception):
    pass


SCENARIOS = [
    ("baseline", s_baseline),
    ("mqtt", s_mqtt),
    ("net_traffic", s_net_traffic),
    ("tcp_poll", s_tcp_poll),
    ("logger_can", s_logger_can),
    ("elm_monitor", s_elm_monitor),
    ("ble_client", s_ble_client),
    ("wg_soak", s_wg_soak),
    ("ts_soak", s_ts_soak),
    ("wg_betty_soak", s_wg_betty_soak),
    ("ts_betty_soak", s_ts_betty_soak),
    ("kitchen_sink", s_kitchen_sink),
    ("autopid_poll", s_autopid_poll),
    ("forced_sleep", s_forced_sleep),
    ("periodic_critical", s_periodic_critical),
    ("bootloop_guard", s_bootloop_guard),
    # 2026-10-01: the subsystems that arrived after July
    ("usb_dongle", s_usb_dongle),
    ("j2534_on", s_j2534_on),
    ("ble_idle_on", s_ble_idle_on),
    ("destinations", s_destinations),
    ("script_engine", s_script_engine),
    ("critical_floor", s_critical_floor),
    ("wifi_ghost", s_wifi_ghost),   # keep LAST (takes the DUT off the net)
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--psu-port", default="auto")
    ap.add_argument("--bench-host", default="rpi001")
    ap.add_argument("--elm-port", default="auto")
    ap.add_argument("--only", default="",
                    help="comma-separated scenario keys")
    args = ap.parse_args()
    args.elm_port = bench_ports.resolve(args.elm_port, "ch342_obd", "COM6")
    only = {k.strip() for k in args.only.split(",") if k.strip()}

    rig = Rig(args)
    # The bench AP's levers go through its daemon on the Pi, which the Pi's
    # boot does not start. Without it wifi_ghost fails as the LAST scenario
    # (2026-12-03: 115 minutes into the run) and recover() cannot cycle the
    # AP, so the question is asked before anything runs.
    if (not only or "wifi_ghost" in only) and rig.bench_ap_active():
        rc, out = rig.bench_ap("ap")
        if rc != 0:
            rig.console_pause()
            rig.psu.close()
            print("the bench AP serves, but its daemon on the Pi does not answer "
                  f"({out[-100:]}).\nStart it well before the run (the start resets "
                  "the AP once), then wait until `ap` says `stations: 1`:\n"
                  f"  ssh {args.bench_host} 'setsid nohup python3 "
                  "~/wican/tools/testbench/pi/bench_ap_daemon.py >/dev/null 2>&1 "
                  "</dev/null &'\n"
                  f"  ssh {args.bench_host} 'python3 "
                  "~/wican/tools/testbench/pi/bench_ap_cli.py ap'")
            print("SLEEP MATRIX NOT RUN")
            return 2
    rig.psu.set_voltage(V_AWAKE)
    rig.psu.output(True)
    assert rig.dut.wait_up(120), "DUT offline at suite start"

    print("setting sleep_delay_min=1 for the suite ...")
    rig.put_settings("sleep_manager", {"enabled": True,
                                       "sleep_delay_min": 1})
    rig.take_awake_ref()

    for key, fn in SCENARIOS:
        if only and key not in only:
            continue
        print(f"\n=== {key} ===")
        if rig.dut.wait_up(60) is None:
            print("  DUT unreachable before the scenario; recovering first")
            rig.recover()
            if rig.dut.wait_up(60) is None:
                print("  FAIL: DUT unreachable (not run)")
                results.append((key, "FAIL", "DUT unreachable before the scenario (not run)"))
                continue
        rig.mark()
        try:
            fn(rig)
            panics = rig.forensics(key) or []
            if panics:
                print(f"  FAIL: {len(panics)} panic(s) on the console during the scenario")
                results.append((key, "FAIL", f"{len(panics)} panic(s) on the console: {panics[0][:80]}"))
            else:
                results.append((key, "PASS", ""))
        except SkipScenario as e:
            print(f"  SKIP: {e}")
            results.append((key, "SKIP", str(e)))
        except Exception as e:
            print(f"  FAIL: {e}")
            rig.forensics(key)
            results.append((key, "FAIL", str(e)[:120]))
            rig.recover()

    print("\nrestoring sleep_delay_min=5 ...")
    try:
        rig.put_settings("sleep_manager", {"sleep_delay_min": 5})
    except Exception as e:
        print(f"restore failed: {e}")
    rig.psu.set_voltage(13.5)
    rig.psu.output(True)
    rig.psu.close()

    print("\n==== SLEEP MATRIX ====")
    for key, verdict, detail in results:
        print(f"{verdict:4s} {key:14s} {detail}")
    failed = [r for r in results if r[1] == "FAIL"]
    print("SLEEP MATRIX " + ("FAIL" if failed else "PASS"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
