#!/usr/bin/env python3
"""The motion sensor's live data on a unit that lies still -> IMU LIVE PASS.

The setting `live` of imu_manager (2026-12-16, a user's request for the gyro
and a fast stream): gyro, acceleration and temperature together 25 to 200
times a second, on GET /api/imu and over the WebSocket /ws/imu, plus "level"
(up and the gyro's zero, measured in three seconds of rest). Run from the PC,
the unit through the tunnel; nothing is moved, no car, no simulator. The
Bluetooth half is ble/ble_imu_pi.py (`.\\test.ps1 bleimu`).

  off     as shipped: no gyro in the answer, `live` false, the chip's gyro
          without power (its own register, `imu -x`), level refused with 409,
          /ws/imu open and silent
  on      from there straight to the fastest: 200 a second, 2000 degrees/s,
          16 g (a chip in low power did not survive that change until
          2026-12-16): the answer's fields, 1 g, no rotation at rest, the
          registers say what was set
  stream  what the client got is what the unit counted: no gap in the frame
          numbers, the same number of samples, none dropped, the steps
          between them one period long but for the erases of the unit's own
          flash (each stops it for about 25 ms); twice
  two     a second client beside the first: both get everything
  level   refused words, then three seconds of rest: found, the samples carry
          the yaw rate from there on, it reads 0 at rest; cancel keeps it
  kept    level is there after a restart; the same stream at 50 a second,
          500 degrees/s and 2 g, where 1 g must still read 1 g; twice;
          level measured again at this rate
  clear   level forgotten
  end     the settings as found, the gyro without power again, no restart but
          the planned ones, no E line, the tasks' stacks, the registries

Three planned restarts. A level that was set up on the unit before is lost
(it cannot be read out); the bench says so. Exit 0 pass, 1 fail, 2 the rig.

  python tools/testbench/imu/imu_live_bench.py --dut localhost:18081 [--secs 20] [--asleep]
"""
import argparse
import math
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from imu_stream import ST_CAR, ST_YAW, Reader, mean, paced, spacing  # noqa: E402
from pcbench import Bench, Dut, Run  # noqa: E402
from wsmin import OP_BIN, OP_TEXT, WS  # noqa: E402

COMP = "imu_manager"
OWN_TAGS = ("imu_manager", "websocket_manager", "ICM42670", "i2c_bus", "flash_jobs")
TASKS = ("imu_detector", "imu_live", "imu_ws")
GYRO_FS = {0: 2000, 1: 1000, 2: 500, 3: 250}      # GYRO_CONFIG0 [6:5]
ACCEL_FS = {0: 16, 1: 8, 2: 4, 3: 2}              # ACCEL_CONFIG0 [6:5]
# WS.pump() reads until the socket is quiet for its timeout: shorter than the
# 40 ms between two frames, or it never comes back
QUIET = 0.01
ODR = {5: 1600, 6: 800, 7: 400, 8: 200, 9: 100, 10: 50, 11: 25}


class Unit(Dut):
    def __init__(self, hostport):
        super().__init__(hostport, own_tags=OWN_TAGS, tasks=TASKS)
        host, _, port = hostport.partition(":")
        self.host, self.port = host, int(port or 80)

    def ws(self, path, timeout=8):
        return WS(self.host, self.port, path, timeout=timeout)

    def cli(self, cmd, wait=4.0):
        """One console command over /ws/cli, its answer up to OK."""
        ws = self.ws("/ws/cli")
        ws.settimeout(0.3)
        out = ""
        try:
            ws.send((cmd + "\r\n").encode(), OP_TEXT)
            t0 = time.time()
            while time.time() - t0 < wait and not re.search(r"^(OK|Error)", out, re.M):
                for _op, p in ws.pump():
                    out += p.decode("utf-8", "replace")
                out = out.replace("\r", "")
        finally:
            ws.close()
        return out

    def regs(self):
        """The chip's own registers: what runs, at which rate and range."""
        out = ""
        for _ in range(3):
            out = self.cli("imu -x")
            if "GYRO_CONFIG0" in out:
                break
            time.sleep(1)
        r = {k: int(v, 16) for k, v in re.findall(r"(\w+_(?:MGMT0|CONFIG0|CONFIG1)) 0x([0-9A-F]{2})", out)}
        if "PWR_MGMT0" not in r or "GYRO_CONFIG0" not in r:
            raise Bench("`imu -x` over /ws/cli gave no registers: " + repr(out[:200]))
        return {"accel_mode": r["PWR_MGMT0"] & 3, "gyro_mode": (r["PWR_MGMT0"] >> 2) & 3,
                "gyro_range": GYRO_FS[(r["GYRO_CONFIG0"] >> 5) & 3], "gyro_odr": ODR.get(r["GYRO_CONFIG0"] & 15),
                "accel_range": ACCEL_FS[(r["ACCEL_CONFIG0"] >> 5) & 3], "accel_odr": ODR.get(r["ACCEL_CONFIG0"] & 15)}

    def erases(self):
        return self.get("/api/status")["health"]["flash"]["erases"]

    def imu(self):
        return self.get("/api/imu")

    def level(self, action):
        return self.api("/api/imu/level", "POST", {"action": action})


def drain(ws, reader, secs):
    end = time.time() + secs
    while time.time() < end:
        for op, p in ws.pump():
            if op == OP_BIN:
                reader.feed(p)


def stream(dut, run, name, rate, secs):
    """One client for `secs`: the client's count against the unit's."""
    e0, s0 = dut.erases(), dut.imu()
    ws = dut.ws("/ws/imu")
    ws.settimeout(QUIET)
    r = Reader()
    try:
        drain(ws, r, secs)
        mid = dut.imu()
        # the unit counts a frame when it hands it over: read on for a moment,
        # then close, and only then compare
        drain(ws, r, 0.6)
    finally:
        ws.close()
    time.sleep(1.5)
    drain_to, erases = dut.imu(), dut.erases() - e0
    w0, w1 = s0["streams"]["websocket"], drain_to["streams"]["websocket"]
    sent = w1["samples"] - w0["samples"]
    # what was on its way when the client closed: at most the frames of one
    # second (the sender looks for clients every 40 ms, the link has a queue)
    tail = sent - r.count
    hz, shortest, longest = spacing(r.samples)
    run.check(f"{name}: the unit saw the client", mid["streams"]["websocket"]["listening"] is True)
    run.check(f"{name}: every frame arrived, none in pieces", r.seq_gaps == 0 and r.resyncs == 0 and r.unknown == 0 and r.frames > 0,
              f"{r.frames} frames, gaps {r.seq_gaps}, resyncs {r.resyncs}")
    run.check(f"{name}: the samples the client got are those the unit sent", 0 <= tail <= rate,
              f"client {r.count}, unit {sent}, under way at the close {tail}")
    run.check(f"{name}: none dropped, no read error", w1["dropped"] == w0["dropped"] and drain_to["errors"] == s0["errors"],
              f"dropped {w1['dropped'] - w0['dropped']}, errors {drain_to['errors'] - s0['errors']}")
    ok, seen = paced(r.samples, rate, erases)
    run.check(f"{name}: one period apart, whatever the flash does", ok, seen)
    late = drain_to["late"] - s0["late"]
    run.check(f"{name}: the unit counts the late ones", late <= 2 * erases + r.count // 100, f"{late} of {r.count}")
    run.metric(f"{name}_samples_per_s".replace(" ", "_"), round(hz, 2), "1/s")
    run.metric(f"{name}_longest_step".replace(" ", "_"), round(longest, 1), "ms")
    run.metric(f"{name}_bytes_per_s".replace(" ", "_"), round(r.bytes / secs), "B/s")
    return r


def at_rest(run, name, r):
    """1 g whatever the range, next to no rotation: the scales are right."""
    a, g = mean(r.samples, "accel"), mean(r.samples, "gyro")
    size = math.sqrt(sum(x * x for x in a))
    run.check(f"{name}: at rest the acceleration is 1 g", 0.93 <= size <= 1.07, "%.3f (%.3f %.3f %.3f)" % ((size,) + a))
    run.check(f"{name}: at rest nothing turns", max(abs(x) for x in g) < 3.0, "%.2f %.2f %.2f deg/s" % g)
    # a gyro that is stuck reads the same count for ever
    run.check(f"{name}: both sensors are alive", len({s["gyro"] for s in r.samples}) > 3 and len({s["accel"] for s in r.samples}) > 3,
              f"{len({s['gyro'] for s in r.samples})} different readings of {r.count}")
    return a


def leg_off(dut, run):
    d = dut.imu()
    run.check("off: the answer says so and carries no gyro", d.get("live") is False and "gyro" not in d and "level" not in d and "streams" not in d, sorted(d))
    run.check("off: acceleration and temperature as before", isinstance(d.get("accel"), dict) and isinstance(d.get("temp"), (int, float)))
    regs = dut.regs()
    run.check("off: the gyro has no power, the accelerometer runs in low power", regs["gyro_mode"] == 0 and regs["accel_mode"] == 2, regs)
    code, body = dut.level("measure")
    run.check("off: level is refused with 409 and the reason", code == 409 and "live" in str(body), f"{code} {body}")
    ws = dut.ws("/ws/imu")
    ws.settimeout(QUIET)
    r = Reader()
    drain(ws, r, 3)
    ws.close()
    run.check("off: /ws/imu opens and stays silent", r.bytes == 0, f"{r.bytes} bytes")


def leg_on(dut, run, want):
    d = dut.imu()
    need = {"activity", "accel", "temp", "live", "ts_ms", "gyro", "rate", "accel_range", "gyro_range", "level", "car", "bump", "samples", "errors", "late", "streams"}
    run.check("on: the answer carries every field", need <= set(d), sorted(need - set(d)))
    run.check("on: rate and ranges as set", (d["rate"], d["gyro_range"], d["accel_range"]) == want, (d["rate"], d["gyro_range"], d["accel_range"]))
    t0, n0 = d["ts_ms"], d["samples"]
    time.sleep(3)
    d = dut.imu()
    run.check("on: the reading moves on by itself", d["ts_ms"] - t0 >= 2000 and d["samples"] - n0 >= 2 * want[0], f"{d['ts_ms'] - t0} ms, {d['samples'] - n0} samples")
    regs = dut.regs()
    run.check("on: the chip runs both sensors in low noise", regs["gyro_mode"] == 3 and regs["accel_mode"] == 3, regs)
    run.check("on: the chip holds the ranges", (regs["gyro_range"], regs["accel_range"]) == want[1:], regs)
    run.check("on: the chip measures faster than it is read", min(regs["gyro_odr"], regs["accel_odr"]) > want[0], regs)
    for name, val in (("accel", 1.0), ("gyro", 0.0)):
        size = math.sqrt(sum(d[name][k] ** 2 for k in "xyz"))
        run.check(f"on: {name} at rest", abs(size - val) < (0.08 if name == "accel" else 4.0), d[name])


def leg_two(dut, run, rate):
    a, b = dut.ws("/ws/imu"), dut.ws("/ws/imu")
    ra, rb = Reader(), Reader()
    for w in (a, b):
        w.settimeout(QUIET)
    end = time.time() + 8
    while time.time() < end:
        for w, r in ((a, ra), (b, rb)):
            for op, p in w.pump():
                if op == OP_BIN:
                    r.feed(p)
    a.close()
    b.close()
    ta, tb = {s["t_ms"] for s in ra.samples}, {s["t_ms"] for s in rb.samples}
    both = len(ta & tb)
    run.check("two clients: both get every sample", both >= 6 * rate and len(ta ^ tb) <= rate and ra.seq_gaps == rb.seq_gaps == 0,
              f"{len(ta)} and {len(tb)}, {both} the same, gaps {ra.seq_gaps} {rb.seq_gaps}")


def leg_level(dut, run):
    for word in ("", "now", None):
        code, _ = dut.level(word)
        run.check(f"level: {word!r} is refused", code == 400, code)
    ws = dut.ws("/ws/imu")
    ws.settimeout(QUIET)
    r = Reader()
    drain(ws, r, 1)
    raw = r.last
    t0 = time.time()
    code, d = dut.level("measure")
    run.check("level: the start is answered with the state", code == 200 and d["level"]["state"] == "measuring", f"{code} {d.get('level') if isinstance(d, dict) else d}")
    seen = []
    while time.time() - t0 < 20:
        drain(ws, r, 0.3)
        lv = dut.imu()["level"]
        seen.append(lv["progress"])
        if lv["state"] != "measuring":
            break
    took = time.time() - t0
    run.check("level: found in about three seconds of rest", lv["state"] == "level" and 2.5 <= took <= 9, f"{lv['state']} after {took:.1f} s, progress {seen}")
    run.check("level: the progress went up", max(seen) >= 30 and seen[:-1] == sorted(seen[:-1]), seen)
    run.check("level: nothing learned yet, dated", lv["starts"] == 0 and lv["bend"] is False and (lv["time"] == 0 or abs(lv["time"] - time.time()) < 86400 * 2), lv)
    n = len(r.samples)
    drain(ws, r, 6)
    late = r.samples[n + 2 * raw["rate"]:]
    yaw = sum(s.get("yaw_rate", 99) for s in late) / max(1, len(late))
    run.check("level: the samples grow by the car's values, the raw ones stay", raw["size"] == 14 and r.last["size"] == 24 and r.last["status"] & ST_YAW and not r.last["status"] & ST_CAR and r.seq_gaps == 0,
              f"{raw['size']} -> {r.last['size']} bytes, status {r.last['status']}")
    g = mean(late, "gyro")
    run.check("level: the yaw rate is 0 at rest, also where the raw gyro is not", abs(yaw) < 0.1, "%.3f deg/s, raw %.2f %.2f %.2f" % ((yaw,) + g))
    run.metric("yaw_rate_at_rest", round(yaw, 3), "deg/s")
    car = dut.imu()["car"]
    run.check("level: the other four values wait for forward", car and car["accel"] is None and car["corner"] is None and car["pitch"] is None and car["roll"] is None, car)
    ws.close()
    dut.level("measure")
    time.sleep(0.5)
    code, d = dut.level("cancel")
    run.check("level: a cancelled new measurement keeps what was there", code == 200 and d["level"]["state"] == "level", d.get("level") if isinstance(d, dict) else d)


def axes(run, a):
    """Which way the unit lies, in the words of the protocol document."""
    names = ("the side on the right, the card slot on the left (+X)", "the OBD plug (+Y)", "the top (+Z)")
    i = max(range(3), key=lambda k: abs(a[k]))
    opposite = {0: "the card slot's side (-X)", 1: "the end with the USB connector (-Y)", 2: "the bottom (-Z)"}
    print(f"  .. this unit lies with {names[i] if a[i] > 0 else opposite[i]} up: {a[0]:+.2f} {a[1]:+.2f} {a[2]:+.2f} g", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--secs", type=float, default=20, help="length of one stream leg")
    ap.add_argument("--asleep", action="store_true", help="only the leg of a unit that sleeps (imu_sleep_leg.py), about 6 min")
    args = ap.parse_args()
    run = Run("IMU LIVE")
    dut = Unit(args.dut)
    found = None
    try:
        st0 = dut.get("/api/status")
        dut.as_found()
        found = dut.settings(COMP)
        if "live" not in found:
            raise Bench("this firmware has no live data (imu_manager has no setting `live`)")
        had = dut.imu()
        if (had.get("level") or {}).get("state") in ("level", "ready"):
            print("  .. level and direction were set up on this unit: they are measured anew and cleared", flush=True)
        if args.asleep:
            from imu_sleep_leg import leg_asleep  # noqa: PLC0415  (needs the simulator's supply)
            found = None
            leg_asleep(dut, run)
            dut.reset_check(run, st0)
            dut.passing_checks(run)
            return 0 if run.verdict() else 1
        if found["live"] or not found["enabled"]:
            dut.restart({COMP: {"enabled": True, "live": False}})
        leg_off(dut, run)

        dut.restart({COMP: {"enabled": True, "live": True, "live_rate": "200", "gyro_range": "2000", "accel_range": "16"}})
        time.sleep(3)
        leg_on(dut, run, (200, 2000, 16))
        a = at_rest(run, "200 a second", stream(dut, run, "200 a second", 200, args.secs))
        axes(run, a)
        leg_two(dut, run, 200)
        leg_level(dut, run)
        r = stream(dut, run, "200 a second again", 200, args.secs)
        run.check("200 a second: the car's samples", r.last["size"] == 24, r.last)

        dut.restart({COMP: {"live_rate": "50", "gyro_range": "500", "accel_range": "2"}})
        time.sleep(3)
        lv = dut.imu()["level"]
        run.check("kept: level is there after a restart", lv["state"] == "level", lv)
        leg_on(dut, run, (50, 500, 2))
        b = at_rest(run, "50 a second", stream(dut, run, "50 a second", 50, args.secs))
        run.check("50 a second: the same 1 g on the same axes as at 16 g", max(abs(x - y) for x, y in zip(a, b)) < 0.05,
                  "%.3f %.3f %.3f against %.3f %.3f %.3f" % (a + b))
        stream(dut, run, "50 a second again", 50, args.secs)
        dut.level("measure")
        t0 = time.time()
        while time.time() - t0 < 12 and dut.imu()["level"]["state"] == "measuring":
            time.sleep(0.3)
        lv = dut.imu()["level"]
        run.check("50 a second: level measured at this rate as well", lv["state"] == "level" and lv["failed"] is False, f"{time.time() - t0:.1f} s, {lv}")
        code, d = dut.level("clear")
        run.check("clear: forgotten at once", code == 200 and d["level"]["state"] == "none" and d["car"] is None, f"{code} {d.get('level') if isinstance(d, dict) else d}")
        time.sleep(1)
        caps = dut.get("/api/status").get("health", {}).get("caps", {})
        tight = {k: v for k, v in caps.items() if v["cap"] - v["used"] < 2}
        run.check("every registry keeps two places free", bool(caps) and not tight, tight or f"{len(caps)} registries")
        flash = dut.get("/api/status").get("flash")
        if flash is not None:
            print(f"  .. flash since this boot: {flash}", flush=True)
        dut.restart({COMP: found})
        left = found
        found = None
        d = dut.imu()
        if not left["live"]:
            regs = dut.regs()
            run.check("end: live off again, the gyro without power", d["live"] is False and regs["gyro_mode"] == 0 and regs["accel_mode"] == 2, regs)
        else:
            run.check("end: level stays forgotten after the restart", d["level"]["state"] == "none", d["level"])
        run.check("end: the settings as found", dut.settings(COMP) == left)
        dut.reset_check(run, st0)
        dut.tasks = TASKS
        dut.passing_checks(run)
    except Bench as e:
        run.check("the bench could go on", False, str(e))
    finally:
        if found is not None:
            print("  .. putting the settings back", flush=True)
            try:
                if dut.imu().get("live"):
                    dut.level("clear")
                dut.restart({COMP: found})
            except Exception as e:  # noqa: BLE001
                print(f"  .. NOT PUT BACK ({e}): imu_manager was {found}", flush=True)
    return 0 if run.verdict() else 1


if __name__ == "__main__":
    sys.exit(main())
