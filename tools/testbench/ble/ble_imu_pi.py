#!/usr/bin/env python3
"""The motion sensor's live data over Bluetooth (FFF9 / FFFA) -> BLE IMU PASS.

Runs ON rpi001 (UB500 + bleak + the D-Bus passkey agent), the unit lying
still. The WebSocket half is imu/imu_live_bench.py; the contract is
IMU_STREAM_PROTOCOL.md of the components repo. Stages (state in
/tmp/ble_imu_bench.json; a baseline already there is KEPT across re-runs):

  configure : keep the settings; with live data off the channel `imu` is not
              there; then live data at 50 a second, Bluetooth on with a
              passkey, ble_http on (B1 looks at its place in the table),
              interface_manager.sta_ble_handover off so WiFi stays up as the
              witness; restart.
  ble       : connect + pair, then
              B1 FFF9 notifies, FFFA takes writes, nobody listens yet; the
                 pair lies behind all others, so a phone that was paired
                 before finds those where they were
              B2 50 a second: every frame, every sample the unit counted
              B3 bytes written to FFFA change nothing
              B4 unsubscribed: the unit stops, nothing comes any more
              B5 subscribed again beside a WebSocket client: both get the
                 same samples, starting now and not with the past
              B6 a link that is gone: the unit stops
              B7 200 a second (one more restart) with level measured, the
                 largest samples there are: every frame, none dropped
              B8 right after the subscribe (the Bluetooth host stores it) the
                 whole settings backup read three times over WiFi: the
                 unit's own work at its flash does not push the sampler
                 aside for longer than one erase takes
  restore   : settings back, restart, no E line of ours, no reset but the
              planned ones -> BLE IMU RESTORED

  sudo env PYTHONPATH=/home/meatpi/.local/lib/python3.11/site-packages \\
      python3 -u ble_imu_pi.py --dut 10.42.1.41 [--stage configure|ble|restore]
`.\\test.ps1 bleimu` does all three from the PC.
"""
import argparse
import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from imu_stream import Reader, paced, spacing  # noqa: E402
from stored_settings import as_stored, no_pairing_window  # noqa: E402
from wsmin import OP_BIN, WS  # noqa: E402
from ble_link import (Stream, api, bt_identity, clean, connect, find_dut,  # noqa: E402
                      prep_adapter, ring_errors, submit_and_wait, uuid16)

STATE = "/tmp/ble_imu_bench.json"
OUT, IN = uuid16(0xFFF9), uuid16(0xFFFA)
KEPT = ("imu_manager", "ble_manager", "ble_http", "interface_manager")
OWN = ("imu_manager", "ICM42670", "i2c_bus")
STACK_FLOOR = 512              # the floor of the stack audit
fails = []


def check(name, ok, detail=""):
    print(("PASS" if ok else "FAIL") + f": {name}" + (f"  ({detail})" if detail != "" else ""), flush=True)
    if not ok:
        fails.append(name)
    return ok


def settings(ip, comp):
    return as_stored(clean(api(ip, "/api/settings/" + comp)[1]), comp, lambda: api(ip, "/api/settings/backup")[1])


def put(ip, comp, doc):
    st, body = api(ip, "/api/settings/" + comp, "PUT", doc)
    return check(f"settings of {comp} taken", st == 200, "" if st == 200 else f"{st} {body}")


def channel(ip):
    """(GET /api/ble answered, the unit's channel `imu` or None)"""
    st, body = api(ip, "/api/ble", timeout=6)
    ch = body.get("channels") if st == 200 and isinstance(body, dict) else None
    return ch is not None, next((c for c in ch or [] if c.get("name") == "imu"), None)


async def imu(ip):
    """GET /api/imu over WiFi; the notifications go on being read meanwhile."""
    for _ in range(4):
        st, d = await asyncio.to_thread(api, ip, "/api/imu")
        if st == 200 and isinstance(d, dict):
            return d
        await asyncio.sleep(0.5)
    raise RuntimeError(f"GET /api/imu over WiFi: {st} {d}")


async def erases(ip):
    """Sectors of its flash the unit erased since it started: each stops it."""
    st, d = await asyncio.to_thread(api, ip, "/api/status")
    return d["health"]["flash"]["erases"] if st == 200 else 0


async def headroom(ip, name):
    """The least the task that sends over Bluetooth ever had left of its stack."""
    st, d = await asyncio.to_thread(api, ip, "/api/status/tasks")
    left = next((t.get("stack_hw") for t in d.get("tasks", []) if t.get("name") == "imu_ble"), None) if st == 200 else None
    print(f"METRIC ble_{name}_stack_imu_ble_headroom={left} B", flush=True)
    check(f"{name}: the stack of imu_ble keeps {STACK_FLOOR} B", isinstance(left, int) and left >= STACK_FLOOR, left)


class Live(Stream):
    """FFF9 into a Reader."""

    def __init__(self, client, cap):
        super().__init__(client, OUT, IN, cap)
        self.reader = Reader()

    def take(self):
        data = bytes(self.buf)
        self.buf.clear()
        self.reader.feed(data)

    async def read(self, secs):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            await asyncio.sleep(0.1)
            self.take()


async def counted(ip, client, cap, name, rate, secs, reads=0):
    """Subscribe for `secs`, unsubscribe, hold the client's count to the unit's.
    Meanwhile, from the first second on, read the settings backup `reads` times."""
    e0, b0 = await erases(ip), await imu(ip)
    live = Live(client, cap)
    await live.start()
    await live.read(1 if reads else secs)
    for _ in range(reads):
        job = asyncio.create_task(asyncio.to_thread(api, ip, "/api/settings/backup"))
        while not job.done():
            await live.read(0.1)
        check(f"{name}: the backup was read", job.result()[0] == 200, job.result()[0])
    if reads:
        await live.read(secs)
    mid = await imu(ip)
    await live.read(0.3)
    await live.stop()
    await asyncio.sleep(1.0)
    live.take()
    b1 = await imu(ip)
    r, s0, s1 = live.reader, b0["streams"]["bluetooth"], b1["streams"]["bluetooth"]
    sent = s1["samples"] - s0["samples"]
    hz, _shortest, longest = spacing(r.samples)
    check(f"{name}: the unit saw the listener", mid["streams"]["bluetooth"]["listening"] is True)
    check(f"{name}: every frame arrived whole", r.frames > 0 and r.seq_gaps == r.resyncs == r.unknown == 0,
          f"{r.frames} frames in {live.notifs} notifications, gaps {r.seq_gaps}, resyncs {r.resyncs}")
    # the last frames go out between the app's goodbye and the unit's
    check(f"{name}: the samples the app got are those the unit sent", 0 <= sent - r.count <= rate // 2, f"app {r.count}, unit {sent}")
    check(f"{name}: none dropped", s1["dropped"] == s0["dropped"], f"{s1['dropped'] - s0['dropped']}")
    ok, seen = paced(r.samples, rate, await erases(ip) - e0)
    check(f"{name}: one period apart, whatever the flash does", ok, seen)
    key = name.replace(" ", "_")
    print(f"METRIC ble_{key}_samples_per_s={hz:.2f} 1/s\nMETRIC ble_{key}_longest_step={longest:.1f} ms\nMETRIC ble_{key}_bytes_per_s={live.rx_bytes / secs:.0f} B/s", flush=True)
    await headroom(ip, key)
    return r


async def ble_leg(saved, ip, passkey, nm_profile):
    identity = bt_identity(saved["sta_mac"])
    name = f"WiC_{saved['device_id']}"
    bonded = prep_adapter(identity, nm_profile, drop_bond=True)   # the table has new entries
    client, cap = await connect(name, identity, passkey, bonded=bonded)
    try:
        ch = {c.uuid: c for s in client.services for c in s.characteristics}
        check("B1 FFF9 notifies, FFFA takes writes", OUT in ch and IN in ch and "notify" in ch[OUT].properties
              and "indicate" not in ch[OUT].properties and any("write" in p for p in ch[IN].properties),
              f"{ch[OUT].properties if OUT in ch else 'no FFF9'}, {ch[IN].properties if IN in ch else 'no FFFA'}")
        # the motion sensor starts first in main: in that order its pair moved
        # FFF3 away from under a paired central (2026-12-16, `blehttp` red)
        at = {c.uuid[4:8].upper(): c.handle for c in ch.values() if c.uuid.lower().startswith("0000fff")}
        rest = [h for u, h in at.items() if u not in ("FFF9", "FFFA")]
        check("B1 FFF9 and FFFA lie behind all others, FFF3 and FFF4 among them",
              {"FFF3", "FFF4", "FFF9", "FFFA"} <= set(at) and max(rest) < min(at["FFF9"], at["FFFA"]),
              ", ".join(f"{u} {h}" for u, h in sorted(at.items(), key=lambda x: x[1])))
        d = await imu(ip)
        check("B1 connected, nobody listens yet", d["streams"]["bluetooth"]["listening"] is False)
        r = await counted(ip, client, cap, "50 a second", 50, 20)
        size = sum(x * x for x in r.samples[-1]["accel"]) ** 0.5
        check("B2 the values make sense: 1 g, no rotation", 0.9 < size < 1.1 and max(abs(x) for x in r.samples[-1]["gyro"]) < 5,
              f"{size:.3f} g, {r.samples[-1]['gyro']}")
        check("B4 unsubscribed: the unit stopped", (await imu(ip))["streams"]["bluetooth"]["listening"] is False)
        last = r.samples[-1]["t_ms"]
        await asyncio.sleep(5)

        ws = await asyncio.to_thread(WS, ip, 80, "/ws/imu")
        ws.settimeout(0.02)
        live, wr = Live(client, cap), Reader()
        await live.start()
        for i in range(80):
            await live.read(0.1)
            if i % 10 == 5:                              # B3, while it streams
                await live.write(bytes(range(200)))
            for op, p in ws.pump():
                if op == OP_BIN:
                    wr.feed(p)
        a, b = {s["t_ms"] for s in live.reader.samples}, {s["t_ms"] for s in wr.samples}
        check("B3 1600 bytes written to FFFA change nothing", live.reader.seq_gaps == live.reader.resyncs == 0 and live.reader.count > 350,
              f"{live.reader.count} samples")
        check("B5 an app and a WebSocket client get the same samples", len(a & b) > 350 and len(a ^ b) < 50 and wr.seq_gaps == 0,
              f"{len(a)} and {len(b)}, {len(a & b)} the same")
        check("B5 the stream starts now, not with the past", live.reader.samples[0]["t_ms"] - last > 4000,
              f"{live.reader.samples[0]['t_ms'] - last:.0f} ms after the last one")
        ws.close()
    finally:
        await client.disconnect()
    await asyncio.sleep(2)
    n0 = (await imu(ip))["streams"]["bluetooth"]
    await asyncio.sleep(2)
    n1 = (await imu(ip))["streams"]["bluetooth"]
    check("B6 the link gone: the unit stopped", n1["listening"] is False and n1["samples"] == n0["samples"], n1)

    d = dict(saved["imu_manager"])
    d.update({"enabled": True, "live": True, "live_rate": "200", "gyro_range": "2000", "accel_range": "16"})
    put(ip, "imu_manager", d)
    ip, _ = submit_and_wait(ip, saved["device_id"], api(ip, "/api/status")[1].get("boot_count"))
    if not check("B7 the unit is back at 200 a second", ip is not None):
        return
    await asyncio.sleep(8)
    st, _ = api(ip, "/api/imu/level", "POST", {"action": "measure"})
    for _ in range(40):
        await asyncio.sleep(0.5)
        if (await imu(ip))["level"]["state"] != "measuring":
            break
    check("B7 level measured", st == 200 and (await imu(ip))["level"]["state"] == "level")
    client, cap = await connect(name, identity, passkey, bonded=True)
    try:
        r = await counted(ip, client, cap, "200 a second", 200, 20)
        check("B7 the largest samples", r.last["size"] == 24 and r.last["gyro_range"] == 2000 and r.last["accel_range"] == 16, r.last)
        await counted(ip, client, cap, "200 a second again", 200, 20)
        # past the 5 s the flash worker lives, then subscribe and read: until
        # 2026-12-16 the worker went on at the Bluetooth host's priority, with
        # steps of 94 to 167 ms here (22 ms with no subscribe before it)
        await asyncio.sleep(6)
        await counted(ip, client, cap, "B8 settings read beside it", 200, 2, reads=3)
    finally:
        await client.disconnect()
        api(ip, "/api/imu/level", "POST", {"action": "clear"})


def stage_configure(ip, passkey):
    st, status = api(ip, "/api/status")
    info = api(ip, "/api/info")[1]
    if os.path.exists(STATE):
        saved = json.load(open(STATE))
        print(f"  baseline kept from {STATE}", flush=True)
    else:
        saved = {c: settings(ip, c) for c in KEPT}
        saved.update({"device_id": info.get("device_id", ""), "sta_mac": info.get("mac", ""),
                      "unexpected": status.get("unexpected_resets", 0)})
        json.dump(saved, open(STATE, "w"))
    if not check("configure: live data in this firmware", "live" in saved["imu_manager"], saved["device_id"]):
        return ip
    answered, ch = channel(ip)
    if not saved["imu_manager"]["live"] and answered:
        check("configure: with live data off there is no channel `imu`", ch is None, ch)
    d = dict(saved["imu_manager"])
    d.update({"enabled": True, "live": True, "live_rate": "50", "gyro_range": "500", "accel_range": "2"})
    put(ip, "imu_manager", d)
    b = no_pairing_window(dict(saved["ble_manager"]))
    b.update({"enabled": True, "passkey": passkey})
    put(ip, "ble_manager", b)
    put(ip, "ble_http", dict(saved["ble_http"], enabled=True))
    put(ip, "interface_manager", dict(saved["interface_manager"], sta_ble_handover=False))
    nip, _ = submit_and_wait(ip, saved["device_id"], status.get("boot_count"))
    check("configure: the unit is back", nip is not None, nip)
    if nip:
        time.sleep(4)
        answered, ch = channel(nip)
        check("configure: the channel `imu` is there", answered and ch is not None, ch)
    return nip or ip


def stage_restore(hint):
    if not os.path.exists(STATE):
        print("nothing to restore", flush=True)
        return
    saved = json.load(open(STATE))
    ip, st = find_dut(saved.get("ip") or hint, saved["device_id"], window=150)
    if not check("restore: the unit answers", ip is not None, ip):
        print(f"RESTORE SKIPPED: the settings as found are in {STATE}", flush=True)
        return
    own, _other, errs = ring_errors(ip)
    mine = [e for e in errs or [] if any(t in e for t in OWN)]
    check("restore: no E line of ours", own is not None and not own and not mine, (own or [])[:2] + mine[:2])
    ok = all([put(ip, c, saved[c]) for c in KEPT])
    nip, st2 = submit_and_wait(ip, saved["device_id"], st.get("boot_count"))
    ok = check("restore: the unit is back", nip is not None, nip) and ok
    if nip:
        for c in KEPT:
            ok = check(f"restore: {c} as found", settings(nip, c) == saved[c]) and ok
        check("restore: no reset but the planned ones", st2.get("unexpected_resets", 0) == saved["unexpected"],
              f"{saved['unexpected']} at the start, {st2.get('unexpected_resets')} now")
    if ok:
        os.replace(STATE, STATE + ".done")
        print("BLE IMU RESTORED", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="10.42.1.41")
    ap.add_argument("--stage", choices=["all", "configure", "ble", "restore"], default="all")
    ap.add_argument("--passkey", type=int, default=421337)
    ap.add_argument("--nm-profile", default="wican-bench-ap")
    a = ap.parse_args()
    ip = a.dut
    if a.stage in ("all", "configure"):
        ip = stage_configure(ip, a.passkey)
        saved = json.load(open(STATE))
        saved["ip"] = ip
        json.dump(saved, open(STATE, "w"))
    if a.stage in ("all", "ble"):
        saved = json.load(open(STATE))
        try:
            asyncio.run(ble_leg(saved, saved.get("ip") or ip, a.passkey, a.nm_profile))
        except Exception as e:  # noqa: BLE001
            check("the bench could go on", False, f"{type(e).__name__}: {e}"[:200])
        print("BLE IMU FAIL: " + ", ".join(fails) if fails else "BLE IMU PASS", flush=True)
    if a.stage in ("all", "restore"):
        stage_restore(ip)
    if a.stage in ("configure", "restore"):
        print(f"STAGE {a.stage} " + ("FAIL: " + ", ".join(fails) if fails else "OK"), flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
