"""The motion sensor's live data and a unit that sleeps.

The leg behind `imu_live_bench.py --asleep` (`.\\test.ps1 imulive -DriveArgs
'--asleep'`, about 6 min, the simulator's supply moves the voltage). The gyro
is to go off on the way to sleep and the live data is to be back after the
wake. A sleeping unit answers nothing, so the proof is its current at the OBD
pin: the same sleep twice, once from live data at its fastest with a client
listening, once with live data off, and the two currents compared.

  Z1  asleep with live data on and a client on /ws/imu: the stream ends
  Z2  woken by the supply: live data back with the gyro, level still there
  Z3  asleep with live data off: the current to compare with
"""
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sleep"))
import wake_rig as wr  # noqa: E402
from bench_psu import open_psu  # noqa: E402
from imu_stream import Reader  # noqa: E402
from pcbench import Bench  # noqa: E402
from wsmin import OP_BIN  # noqa: E402

IMU, SLEEP = "imu_manager", "sleep_manager"
LIVE = {"enabled": True, "live": True, "live_rate": "200", "gyro_range": "2000", "accel_range": "16"}
SHORT = {"enabled": True, "sleep_mv": 13100, "wake_mv": 13200, "sleep_delay_min": 1, "periodic_wakeup": False}
ASLEEP_MA = 5.0         # the floor of the sleep stage: a healthy unit 4.2 to 4.6 mA
# measured 2026-12-16: 0.15 mA more at the pin with a gyro that stayed on (the
# line that stops it taken out of main_sleep.c), 0.02 mA with the line in
GYRO_MA = 0.08


def asleep(dut, cur, ws=None, reader=None, quiet=0.01):
    """Supply under the sleep voltage, wait, then the median current in mA.
    With @p ws the client keeps reading until the unit is gone."""
    t0 = time.time()
    cur.set_voltage(wr.V_REST)
    while time.time() - t0 < 170 and not cur.asleep_now():
        if ws is None:
            time.sleep(0.5)
            continue
        try:
            ws.settimeout(quiet)
            for op, p in ws.pump():
                if op == OP_BIN:
                    reader.feed(p)
        except (OSError, RuntimeError, ValueError):
            ws = None            # the unit closed it, or is gone
    if not cur.asleep_now():
        raise Bench(f"not asleep 170 s after the supply went to {wr.V_REST} V")
    took = time.time() - t0
    time.sleep(10)
    n = len(cur.samples)
    time.sleep(45)
    seen = [a * 1000 for _t, a in cur.samples[n:]]
    return statistics.median(seen), len(seen), took


def wake(dut, cur):
    cur.set_voltage(wr.V_AWAKE)
    wr.wait_up(dut, 150)
    dut.restarts += 1
    time.sleep(6)
    return wr.newest_record(dut)


def leg_asleep(dut, run, psu_spec="auto"):
    """The settings and the supply are put back by this leg itself."""
    found = {c: dut.settings(c) for c in (IMU, SLEEP)}
    psu = open_psu(psu_spec)
    v_found = psu.voltage_setpoint()
    cur = wr.CurrentLog(psu)
    try:
        cur.set_voltage(wr.V_AWAKE)
        dut.restart({IMU: LIVE, SLEEP: SHORT})
        wr.past_grace(dut)
        dut.level("measure")
        wr.wait_for(lambda: dut.imu()["level"]["state"] != "measuring", 20)
        run.check("Z1 level measured before the sleep", dut.imu()["level"]["state"] == "level", dut.imu()["level"])
        dut.sweep()
        ws, r = dut.ws("/ws/imu"), Reader()
        with_live, n, took = asleep(dut, cur, ws, r)
        run.check("Z1 the client had its samples up to the sleep", r.count > 200 * 30 and r.seq_gaps == 0,
                  f"{r.count} samples, gaps {r.seq_gaps}, asleep after {took:.0f} s")
        run.metric("asleep_with_live_data", round(with_live, 2), "mA")
        run.check(f"Z1 asleep with live data on: under {ASLEEP_MA:.0f} mA", with_live < ASLEEP_MA, f"{with_live:.2f} mA, {n} readings")
        rec = wake(dut, cur)
        d = dut.imu()
        regs = dut.regs()
        run.check("Z2 woken by the supply", rec.get("planned_reason") == "power_wake" and rec.get("source") == "sleep_mode",
                  f"{rec.get('planned_reason')} from {rec.get('source')}")
        run.check("Z2 live data is back, with the gyro", d["live"] is True and d["samples"] > 200 and isinstance(d["gyro"], dict)
                  and d["errors"] == 0 and regs["gyro_mode"] == 3 and regs["gyro_range"] == 2000, f"{d['samples']} samples, {regs}")
        run.check("Z2 level is still there", d["level"]["state"] == "level" and d["car"] is not None, d["level"])
        dut.sweep()

        dut.level("clear")
        dut.restart({IMU: {"live": False}})
        wr.past_grace(dut)
        without, n, took = asleep(dut, cur)
        run.metric("asleep_without_live_data", round(without, 2), "mA")
        run.check("Z3 the sleep takes no more with live data on: the gyro went off", with_live - without < GYRO_MA,
                  f"{with_live:.2f} against {without:.2f} mA ({n} readings)")
        wake(dut, cur)
    finally:
        cur.set_voltage(wr.V_AWAKE)
        wr.wait_up(dut, 200)
        wr.past_grace(dut)
        dut.restart(found)
        cur.set_voltage(v_found)
        back = {c: dut.settings(c) for c in found}
        run.check("end: the settings and the supply as found", back == found and abs(psu.voltage_setpoint() - v_found) < 0.05,
                  f"{psu.voltage_setpoint():.2f} V, " + ", ".join(f"{c} {'same' if back[c] == found[c] else 'DIFFERS'}" for c in found))
        cur.stop()
        psu.close()
