#!/usr/bin/env python3
"""The WiCAN J2534 driver DLL over Bluetooth LE, from this PC's own adapter  ->  BLE J2534 DLL PASS

What a J2534 application gets through the driver (wican-j2534-driver from 1.11) when the
transport is Bluetooth: the DLL is called with ctypes under the 32-bit Python (it is 32-bit),
the PC's own Bluetooth adapter is the central, and the unit is prepared and paired the way the
WiCAN J2534 Configurator does it (the J2534 server and Bluetooth on, `security_request` off,
a WinRT pairing that gives the unit's passkey).

  L1  PassThruOpen, the versions, PassThruClose
  L2  an ISO15765 channel at 500k, a flow control filter 7E8 / 7E0, --rounds requests
      22 F1 90, every one answered; METRIC the time from PassThruWriteMsgs to the answer
  L3  one program closes and opens again at once, five times
  L4  a program that leaves without PassThruClose ends (driver 1.11's first build stayed in
      the task list for ever and kept the link)
  L5  three requests of 4000 bytes written without reading in between, three answers
  L6  the link drops in the middle of a session (this PC's Bluetooth is switched off): the
      driver's log says so, PassThruDisconnect returns ERR_DEVICE_NOT_CONNECTED, the program ends
  L7  Bluetooth off on the PC: PassThruOpen names that
  L8  the PC paired while the unit's J2534 server was off, the server switched on afterwards:
      PassThruOpen says the WiCAN does not offer J2534 over Bluetooth (Windows remembers the
      layout of the pairing; only a new pairing shows FFF5 and FFF6). Two planned restarts;
      --skip-layout leaves the leg out
  L9  the pairing removed: PassThruOpen says the WiCAN is not paired

The unit's two settings objects, this PC's pairing and the state of its Bluetooth radio are
put back at the end, a failed run included. While a Bluetooth central is connected the unit
suspends its WiFi (`interface_manager.sta_ble_handover`), so the web API is asked between
the legs, not during them.

usage:  python ble_j2534_dll_pc.py --dut localhost:18081 --dll <wican_j2534.dll>
                                   [--py32 <32-bit python>] [--rounds 20] [--skip-layout]
One "OK: ..." or "BAD: ..." line per check, then BLE J2534 DLL PASS or BLE J2534 DLL FAIL.
"""
import argparse
import asyncio
import ctypes
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from stored_settings import as_stored, bench_passkey, no_pairing_window  # noqa: E402

word = ctypes.c_ulong
ISO15765, FLOW_CONTROL_FILTER, ISO15765_FRAME_PAD = 6, 3, 0x40
TX_MSG_TYPE, START_OF_MESSAGE, TX_DONE = 0x01, 0x02, 0x08
ERR_DEVICE_NOT_CONNECTED, ERR_TIMEOUT, ERR_BUFFER_EMPTY = 0x08, 0x09, 0x10
bad = []


def say(name, ok, detail=""):
    print(("OK: " if ok else "BAD: ") + name + ("  [" + str(detail) + "]" if detail != "" else ""), flush=True)
    if not ok:
        bad.append(name)
    return ok


# ---- the child: the DLL called like an application (32-bit Python) ------------------------

class Msg(ctypes.Structure):
    _fields_ = [("ProtocolID", word), ("RxStatus", word), ("TxFlags", word), ("Timestamp", word),
                ("DataSize", word), ("ExtraDataIndex", word), ("Data", ctypes.c_ubyte * 4128)]


def iso_msg(can_id, payload=b""):
    m = Msg()
    m.ProtocolID, m.TxFlags = ISO15765, ISO15765_FRAME_PAD
    data = can_id.to_bytes(4, "big") + payload
    m.DataSize = len(data)
    ctypes.memmove(m.Data, data, len(data))
    return m


class Dll:
    def __init__(self, path):
        self.d = ctypes.WinDLL(path)
        self.dev, self.ch = word(0), word(0)

    def err(self):
        buf = ctypes.create_string_buffer(600)
        self.d.PassThruGetLastError(buf)
        return buf.value.decode("latin-1")

    def open(self):
        t0 = time.perf_counter()
        st = self.d.PassThruOpen(None, ctypes.byref(self.dev))
        ms = (time.perf_counter() - t0) * 1000
        print("OPEN %d %.0f %s" % (st, ms, self.err() if st else ""), flush=True)
        return st

    def channel(self):
        st = self.d.PassThruConnect(self.dev, ISO15765, 0, 500000, ctypes.byref(self.ch))
        if st == 0:
            fid = word(0)
            mask, pat, fc = iso_msg(0xFFFFFFFF), iso_msg(0x7E8), iso_msg(0x7E0)
            st = self.d.PassThruStartMsgFilter(self.ch, FLOW_CONTROL_FILTER, ctypes.byref(mask),
                                               ctypes.byref(pat), ctypes.byref(fc), ctypes.byref(fid))
        print("CHANNEL %d %s" % (st, self.err() if st else ""), flush=True)
        return st

    def write(self, payload):
        m, n = iso_msg(0x7E0, payload), word(1)
        return self.d.PassThruWriteMsgs(self.ch, ctypes.byref(m), ctypes.byref(n), 0)

    def answer(self, budget_s):
        """The first message that is neither an indication nor an echo: (status, bytes or None)."""
        end = time.perf_counter() + budget_s
        while time.perf_counter() < end:
            m, n = Msg(), word(1)
            st = self.d.PassThruReadMsgs(self.ch, ctypes.byref(m), ctypes.byref(n), 200)
            if st or n.value == 0:
                if st not in (0, ERR_BUFFER_EMPTY, ERR_TIMEOUT):
                    return st, None
                continue
            if m.RxStatus & (TX_MSG_TYPE | START_OF_MESSAGE | TX_DONE):
                continue
            return 0, bytes(m.Data[:m.DataSize])
        return ERR_TIMEOUT, None

    def close(self):
        if self.ch.value:
            print("DISCONNECT %d" % self.d.PassThruDisconnect(self.ch), flush=True)
        print("CLOSE %d" % self.d.PassThruClose(self.dev), flush=True)


def child(a):
    d = Dll(a.dll)
    for name in ("PassThruOpen", "PassThruClose", "PassThruConnect", "PassThruDisconnect", "PassThruReadMsgs",
                 "PassThruWriteMsgs", "PassThruStartMsgFilter", "PassThruReadVersion", "PassThruGetLastError"):
        getattr(d.d, name).restype = ctypes.c_long
    mode = a.child
    if mode == "reopen":
        good = 0
        for _ in range(a.rounds):
            if d.open() == 0:
                good += 1
                d.close()
        print("REOPENED %d %d" % (good, a.rounds), flush=True)
        return 0
    if d.open():
        return 1
    fw, dll, api = (ctypes.create_string_buffer(120) for _ in range(3))
    st = d.d.PassThruReadVersion(d.dev, fw, dll, api)
    print("VERSIONS %d|%s|%s|%s" % (st, fw.value.decode(), dll.value.decode(), api.value.decode()), flush=True)
    if mode == "open":
        d.close()
        return 0
    if mode == "noclose":
        print("LEAVING", flush=True)
        return 0
    if d.channel():
        d.close()
        return 1
    if mode == "session":
        times, answers = [], set()
        for _ in range(a.rounds):
            t0 = time.perf_counter()
            if d.write(bytes.fromhex("22F190")):
                break
            st, data = d.answer(5.0)
            if data is None:
                continue
            times.append((time.perf_counter() - t0) * 1000)
            answers.add(data.hex())
        times.sort()
        print("ANSWERED %d %d" % (len(times), a.rounds), flush=True)
        if times:
            print("RTT %.0f %.0f %.0f %.0f" % (times[0], statistics.median(times),
                                             times[max(0, int(len(times) * 0.95) - 1)], times[-1]), flush=True)
        print("ANSWERS %s" % ",".join(sorted(answers)), flush=True)
    elif mode == "burst":
        sent = sum(1 for _ in range(a.rounds) if d.write(bytes.fromhex("3E00") + b"\xAA" * 3998) == 0)
        got = 0
        while got < sent:
            st, data = d.answer(6.0)
            if data is None:
                break
            got += 1
        print("BURST %d %d" % (got, sent), flush=True)
    elif mode == "hold":
        print("HOLDING", flush=True)
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < a.hold:
            m, n = Msg(), word(1)
            d.d.PassThruReadMsgs(d.ch, ctypes.byref(m), ctypes.byref(n), 500)
            time.sleep(0.1)
        print("HELD %.0f" % (time.perf_counter() - t0), flush=True)
    d.close()
    return 0


# ---- the parent: the unit, this PC's Bluetooth, the legs ------------------------------------

class Unit:
    def __init__(self, host):
        self.base = "http://" + host

    def call(self, path, method="GET", body=None, timeout=8):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def get(self, path, window=90):
        """A GET that rides out the unit's WiFi being suspended behind a Bluetooth link."""
        end = time.time() + window
        while True:
            try:
                st, body = self.call(path)
                if st == 200:
                    return json.loads(body)
            except (OSError, ValueError):
                pass
            if time.time() > end:
                raise RuntimeError("the unit does not answer %s" % path)
            time.sleep(2)

    def settings(self, name):
        return {k: v for k, v in self.get("/api/settings/" + name).items() if k not in ("degraded", "pending_reboot")}

    def put(self, name, obj):
        st, body = self.call("/api/settings/" + name, "PUT", obj)
        if st != 200:
            raise RuntimeError("PUT %s: %d %s" % (name, st, body))

    def submit(self):
        st, body = self.call("/api/settings/submit", "POST")
        if st != 200:
            raise RuntimeError("submit: %d %s" % (st, body))
        if json.loads(body).get("reboot"):
            time.sleep(6)
            self.get("/api/settings/j2534_server", window=180)
            time.sleep(6)       # the Bluetooth stack comes up behind the web server
            return True
        return False


async def radio_state(want=None):
    """This PC's Bluetooth radio: its state as 'on' / 'off', switched to `want` first when given."""
    from winrt.windows.devices.bluetooth import BluetoothAdapter
    from winrt.windows.devices.radios import Radio, RadioState
    adapter = await BluetoothAdapter.get_default_async()
    if adapter is None or not adapter.is_low_energy_supported:
        raise RuntimeError("this PC has no Bluetooth LE adapter")
    radio = await adapter.get_radio_async()
    if want is not None:
        await Radio.request_access_async()
        await radio.set_state_async(RadioState.ON if want == "on" else RadioState.OFF)
        await asyncio.sleep(3)
    return "on" if radio.state == RadioState.ON else "off"


async def unpair(addr):
    from winrt.windows.devices.bluetooth import BluetoothLEDevice
    dev = await BluetoothLEDevice.from_bluetooth_address_async(addr)
    if dev is not None and dev.device_information.pairing.is_paired:
        await dev.device_information.pairing.unpair_async()
        await asyncio.sleep(4)


async def pair(addr, passkey):
    """The configurator's pairing: a WinRT custom pairing that gives the unit's passkey. A first
    try that fails at once is tried again (seen right after the unit restarted)."""
    from winrt.windows.devices.bluetooth import BluetoothLEDevice
    from winrt.windows.devices.enumeration import (DevicePairingKinds, DevicePairingProtectionLevel,
                                                   DevicePairingResultStatus)

    def handler(_sender, args):
        if args.pairing_kind == DevicePairingKinds.PROVIDE_PIN:
            args.accept_with_pin("%06d" % passkey)
        else:
            args.accept()

    status = None
    for attempt in (1, 2):
        dev = await BluetoothLEDevice.from_bluetooth_address_async(addr)
        if dev is None:
            raise RuntimeError("Windows does not see the unit at %012X" % addr)
        if dev.device_information.pairing.is_paired:
            return True
        custom = dev.device_information.pairing.custom
        token = custom.add_pairing_requested(handler)
        try:
            res = await custom.pair_with_protection_level_async(
                DevicePairingKinds.PROVIDE_PIN | DevicePairingKinds.CONFIRM_ONLY
                | DevicePairingKinds.CONFIRM_PIN_MATCH | DevicePairingKinds.DISPLAY_PIN,
                DevicePairingProtectionLevel.ENCRYPTION_AND_AUTHENTICATION)
        finally:
            custom.remove_pairing_requested(token)
        status = res.status
        if status == DevicePairingResultStatus.PAIRED:
            await asyncio.sleep(8)      # Windows lets the pairing's own link go
            return True
        await asyncio.sleep(3)
    raise RuntimeError("the pairing failed: %s" % status)


class Legs:
    def __init__(self, a, addr_text, log):
        self.a, self.addr, self.log = a, addr_text, log

    def run(self, mode, timeout=120, rounds=None, hold=None, wait=None):
        """One program on the DLL: its lines, or None when it did not end in time."""
        env = dict(os.environ, WICAN_J2534_BLE=self.addr, WICAN_J2534_LOG=self.log)
        for k in ("WICAN_J2534_COM", "WICAN_J2534_HOST", "WICAN_J2534_PORT"):
            env.pop(k, None)
        cmd = [self.a.py32, "-I", os.path.abspath(__file__), "--child", mode, "--dll", self.a.dll,
               "--rounds", str(rounds or self.a.rounds), "--hold", str(hold or 20)]
        p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if wait:
            wait(p)
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            return None
        return out.splitlines()

    @staticmethod
    def field(lines, key):
        for ln in lines or []:
            if ln.startswith(key + " "):
                return ln[len(key) + 1:]
        return None

    def opened(self, lines):
        f = self.field(lines, "OPEN")
        return f is not None and f.split(" ", 2)[0] == "0"

    def open_error(self, lines):
        f = self.field(lines, "OPEN") or ""
        parts = f.split(" ", 2)
        return parts[2] if len(parts) > 2 else f

    def settle(self, seconds=25):
        """Windows may keep the link for the program that just closed: a second program is refused
        in that time (about 20 s in one state of this PC, under 3 s in another)."""
        time.sleep(seconds)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--dll", required=True)
    ap.add_argument("--py32", default=r"C:\Users\Ali\idf_tmp\py32\python.exe")
    ap.add_argument("--rounds", type=int, default=20)
    ap.add_argument("--hold", type=float, default=20.0)
    ap.add_argument("--skip-layout", action="store_true")
    ap.add_argument("--child", default="")
    a = ap.parse_args()
    if a.child:
        return child(a)

    unit = Unit(a.dut)
    found = {name: unit.settings(name) for name in ("j2534_server", "ble_manager")}
    radio_found = asyncio.run(radio_state())
    health0 = unit.get("/api/restart/history")
    print("as found: j2534_server.enabled=%s ble_manager.enabled=%s security_request=%s; this PC's Bluetooth %s"
          % (found["j2534_server"]["enabled"], found["ble_manager"]["enabled"],
             found["ble_manager"].get("security_request"), radio_found), flush=True)
    # the passkey as the unit holds it: the settings answer hides it since 2026-12-03 (null), the
    # settings export carries it. `found` stays the answer as served (it is compared at the end)
    stored_ble = as_stored(dict(found["ble_manager"]), "ble_manager", lambda: unit.get("/api/settings/backup"))
    # the factory passkey does not switch Bluetooth on (2026-12-04): the bench's own one then, and the
    # restore sends the passkey the unit held (the answer as served would keep the bench's)
    passkey = bench_passkey(stored_ble)
    log = os.path.join(tempfile.mkdtemp(prefix="ble_j2534_dll_"), "wican_j2534.log")
    addr = None
    restarts = 0
    try:
        # ---- the unit and the pairing, the way the configurator leaves them
        unit.put("j2534_server", dict(found["j2534_server"], enabled=True))
        # no pairing window for the run (2026-12-05): Windows pairs anew, later than a window lasts
        unit.put("ble_manager", no_pairing_window(dict(found["ble_manager"], enabled=True, security_request=False,
                                                       passkey=passkey)))
        restarts += 1 if unit.submit() else 0
        ble = unit.get("/api/ble")
        addr_text = ble["address"].upper()
        addr = int(addr_text.replace(":", ""), 16)
        say("the unit offers the J2534 channel over Bluetooth", any(c["name"] == "j2534" for c in ble["channels"]),
            addr_text)
        if radio_found != "on":
            asyncio.run(radio_state("on"))
        seen = asyncio.run(see_any(addr_text))
        say("this PC sees the unit advertise", seen is not None, seen or "not seen in 3 scans")
        asyncio.run(unpair(addr))
        say("paired with the unit's passkey", asyncio.run(pair(addr, passkey)))
        legs = Legs(a, addr_text, log)

        # ---- L1
        out = legs.run("open")
        f = legs.field(out, "OPEN") or "? ?"
        say("L1 PassThruOpen over Bluetooth", legs.opened(out), legs.open_error(out) if not legs.opened(out) else "")
        if legs.opened(out):
            print("METRIC open_ms %s" % f.split(" ")[1], flush=True)
        v = (legs.field(out, "VERSIONS") or "").split("|")
        say("L1 the versions", len(v) == 4 and v[0] == "0" and "WiCAN" in v[2], "|".join(v[1:]))
        say("L1 PassThruClose", legs.field(out, "CLOSE") == "0")
        if not legs.opened(out):
            raise RuntimeError("no open over Bluetooth: the legs behind it are left out")

        # ---- L2 (the same program would do; a second one shows the reopen by another program)
        legs.settle()
        out = legs.run("session")
        ans = (legs.field(out, "ANSWERED") or "0 0").split(" ")
        say("L2 every request 22 F1 90 answered", legs.opened(out) and ans[0] == ans[1] != "0", "%s of %s" % tuple(ans))
        rtt = legs.field(out, "RTT")
        if rtt:
            lo, med, p95, hi = rtt.split(" ")
            print("METRIC request_to_answer_ms min=%s median=%s p95=%s max=%s" % (lo, med, p95, hi), flush=True)
        answers = legs.field(out, "ANSWERS") or ""
        say("L2 the answer is the ECU's (7E8, 62 F1 90 and the VIN)", answers.startswith("000007e862f190")
            and "," not in answers, answers[:60])

        # ---- L3
        legs.settle()
        out = legs.run("reopen", rounds=5)
        say("L3 one program closes and opens again at once, five times", legs.field(out, "REOPENED") == "5 5",
            legs.field(out, "REOPENED"))

        # ---- L4
        legs.settle()
        t0 = time.time()
        out = legs.run("noclose", timeout=30)
        say("L4 a program that leaves without PassThruClose ends", out is not None and "LEAVING" in (out or []),
            "ended after %.1f s" % (time.time() - t0) if out is not None else "still running after 30 s: killed")

        # ---- L5
        legs.settle()
        out = legs.run("burst", rounds=3, timeout=180)
        say("L5 three requests of 4000 bytes written without reading, three answers",
            legs.field(out, "BURST") == "3 3", legs.field(out, "BURST"))
        ch = [c for c in unit.get("/api/ble")["channels"] if c["name"] == "j2534"]
        say("L5 the unit's receive buffer did not run over", bool(ch) and ch[0]["rx_overflow"] == 0,
            "rx %s B, overflow %s" % (ch[0]["rx_bytes"], ch[0]["rx_overflow"]) if ch else "no channel")

        # ---- L6
        legs.settle()

        def drop(p):
            time.sleep(10)
            asyncio.run(radio_state("off"))

        open(log, "a").close()
        before = len(open(log, encoding="latin-1").read())
        out = legs.run("hold", hold=18, wait=drop, timeout=90)
        text = open(log, encoding="latin-1").read()[before:]
        say("L6 the driver's log names the dropped link", "ble: the Bluetooth link dropped" in text)
        say("L6 PassThruDisconnect returns ERR_DEVICE_NOT_CONNECTED, the program ends",
            out is not None and legs.field(out, "DISCONNECT") == str(ERR_DEVICE_NOT_CONNECTED),
            legs.field(out, "DISCONNECT") if out is not None else "still running: killed")

        # ---- L7 (the radio is off from L6)
        out = legs.run("open")
        say("L7 Bluetooth off on the PC: PassThruOpen names it",
            not legs.opened(out) and "Bluetooth is switched off on this PC" in legs.open_error(out),
            legs.open_error(out)[:70])
        asyncio.run(radio_state("on"))
        time.sleep(6)

        # ---- L8
        if not a.skip_layout:
            asyncio.run(unpair(addr))
            unit.put("j2534_server", dict(found["j2534_server"], enabled=False))
            restarts += 1 if unit.submit() else 0
            asyncio.run(see_any(addr_text))
            asyncio.run(pair(addr, passkey))
            unit.get("/api/ble")
            unit.put("j2534_server", dict(found["j2534_server"], enabled=True))
            restarts += 1 if unit.submit() else 0
            out = legs.run("open")
            say("L8 paired before the J2534 server was on: PassThruOpen says the WiCAN does not offer it",
                not legs.opened(out) and "does not offer J2534 over Bluetooth" in legs.open_error(out),
                legs.open_error(out)[:70])

        # ---- L9
        asyncio.run(unpair(addr))
        out = legs.run("open")
        say("L9 the pairing removed: PassThruOpen says the WiCAN is not paired",
            not legs.opened(out) and "not paired with this PC" in legs.open_error(out), legs.open_error(out)[:70])

        # ---- the unit beside it
        ring = unit.call("/api/logs/ring", timeout=20)[1] if unit.get("/api/faults") is not None else ""
        e_lines = [ln for ln in ring.splitlines() if "E (" in ln[:14]
                   and any(t in ln for t in ("ble_manager", "ble_j2534", "j2534_server"))]
        say("the unit logged no error line of its Bluetooth or J2534 components", not e_lines, e_lines[:2] or "")
        health1 = unit.get("/api/restart/history")
        say("no restart the bench did not ask for", health1["unexpected_resets"] == health0["unexpected_resets"],
            "%s unexpected, %d planned by this run so far" % (health1["unexpected_resets"], restarts))
    except Exception as e:  # noqa: BLE001  (a leg that cannot run fails the bench, the restore still runs)
        say("the run", False, "%s: %s" % (type(e).__name__, e))
    finally:
        try:
            if addr is not None:
                if asyncio.run(radio_state()) != "on":
                    asyncio.run(radio_state("on"))
                asyncio.run(unpair(addr))
            if asyncio.run(radio_state()) != radio_found:
                asyncio.run(radio_state(radio_found))
            for name in ("j2534_server", "ble_manager"):
                unit.get("/api/settings/" + name)
                unit.put(name, stored_ble if name == "ble_manager" else found[name])
            restarts += 1 if unit.submit() else 0
            same = all(unit.settings(n) == found[n] for n in ("j2534_server", "ble_manager"))
            say("restore: the unit's settings as found, this PC unpaired, its Bluetooth %s again" % radio_found,
                same and asyncio.run(radio_state()) == radio_found, "%d planned restarts" % restarts)
        except Exception as e:  # noqa: BLE001
            say("restore", False, "%s: %s" % (type(e).__name__, e))
        print("the driver's log of this run: %s" % log, flush=True)

    print("BLE J2534 DLL PASS" if not bad else "BLE J2534 DLL FAIL (%d): %s" % (len(bad), "; ".join(bad)), flush=True)
    return 0 if not bad else 1


async def see_any(addr_text):
    """Scan until the unit's address shows up (its name is in the scan response)."""
    from bleak import BleakScanner
    for _ in range(3):
        found = await BleakScanner.discover(timeout=6.0, return_adv=True)
        for dev, adv in found.values():
            if dev.address.upper() == addr_text:
                return "%s %s" % (dev.address.upper(), adv.local_name or dev.name or "")
    return None


if __name__ == "__main__":
    sys.exit(main())
