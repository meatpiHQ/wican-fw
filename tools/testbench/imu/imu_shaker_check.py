#!/usr/bin/env python3
"""The IMU shaker checked on its own: no WiCAN, no Pi, no bench lock.

The shaker (a Seeed XIAO ESP32-S3 + a TM6605 haptic driver + an LRA motor;
components/imu_manager/shaker in the MeatPi components repo) is the
instrument the motion sensor's benches rely on, so before a bench holds the
WiCAN's events against "what was played", this check holds the shaker
against its own command reference:

  identity     `id` names the firmware and the motor driver, its MAC is the
               port's USB serial number; `scan` finds the driver on its I2C
  lists        the 44 effects of the TM6605 and the scenarios, `help` names
               every command
  refusals     ten wrong lines, each answered with its error word, nothing
               played, the record untouched
  clock        the map of the shaker's clock on the PC's holds over 10 s
  schedule     knocks, repeated buzzes, a stored list played three times, the
               scenarios `burst` and `levels`: every vibration is in the
               record, in order, at the planned millisecond; a buzz lasts
               what was asked
  busy, stop   a second play, `sleep` and `prog run` are refused while one
               runs; `stop` ends it at once and the record has the cut length
  armed        `after 1500 knock` answers at once and plays 1.5 s later
  chip sleep   `sleep`, then a knock wakes the driver by itself
  record       the segments are numbered without a gap, `log <first>` reads
               on, 300 full reads of the record in a row all come whole (the
               fault of 2026-12-15: a reply cut in its middle)
  restart      `reboot`: the client notices a restarted shaker (its run
               numbers and its record begin again)
  its log      no E and no W line from the shaker in the whole check

WHAT THIS DOES NOT SHOW: that the motor moved. The TM6605 cannot be read
(a write-only chip), so the record is what the shaker SENT, stamped with its
own clock. Whether the mass moves, how hard and for how long is measured by
the WiCAN's own accelerometer (imu_shake_bench.py, the coupling leg).

The motor runs for about 8 s in all. The stored list and the echo setting
go back as found. Verdict line: IMU SHAKER CHECK PASS / FAIL.

python tools/testbench/imu/imu_shaker_check.py [--port COMx] [--serial MAC] [--skip-restart]
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import imu_shaker  # noqa: E402
from imu_shaker import ShakerError  # noqa: E402

FAILS = []
TOL_MS = 2          # a planned start against the record
COMMANDS = ("id", "status", "time", "scan", "effects", "scenarios", "effect", "buzz", "knock",
            "play", "prog", "after", "stop", "log", "sleep", "wake", "raw", "echo", "reboot")
SCENARIOS = ("knock", "tick", "levels", "burst", "drive", "rumble", "rampup", "rampdown")
REFUSALS = (
    ("bogus", "unknown_command"),
    ("effect 2", "bad_effect"),
    ("effect", "bad_args"),
    ("buzz 5", "out_of_range"),
    ("buzz 300 2 5", "out_of_range"),
    ("knock three", "bad_args"),
    ("play earthquake", "bad_scenario"),
    ("play burst 500", "out_of_range"),
    ("prog add wait 1", "out_of_range"),
    ("knock " + "1 " * 70, "too_long"),
)


def check(name, ok, detail=""):
    print(("PASS" if ok else "FAIL") + ": " + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        FAILS.append(name)
    return ok


def note(msg):
    print("  .. " + msg, flush=True)


def refused(sh, line):
    try:
        sh.cmd(line)
        return "ok"
    except ShakerError as e:
        return e.word


def played(sh, line, wait=True):
    """Play, wait for the end, return (reply, its segments)."""
    info = sh.play(line)
    if wait:
        sh.wait_idle()
    return info, sh.log(run=info["run"])


def starts(info, segs):
    return [s["t_ms"] - info["start_ms"] for s in segs]


def near(got, want, tol=TOL_MS):
    return len(got) == len(want) and all(abs(g - w) <= tol for g, w in zip(got, want))


# ---- the legs ---------------------------------------------------------------
def leg_identity(sh, port):
    info = sh.info
    check("identity: `id` names the firmware and the motor driver",
          info.get("chip") == "tm6605" and bool(info.get("fw")), f"fw {info.get('fw')}, {info.get('addr')}")
    usb = next((c["serial"] for c in imu_shaker.candidates() if c["port"] == port), "")
    check("identity: its MAC is the port's USB serial number",
          imu_shaker.norm_serial(usb) == str(info.get("mac", "")).upper(), f"{usb} on {port}")
    scan = sh.one("scan", timeout=10)
    check("identity: the motor driver answers on the I2C bus, alone",
          info.get("present") == 1 and scan.get("chip") == 1 and scan.get("found") == info.get("addr")
          and scan.get("count") == 1, f"found {scan.get('found')}")


def leg_lists(sh):
    eff = sh.effects()
    ids = [e["effect"] for e in eff]
    check("lists: the 44 effects of the TM6605, each once, with a length and a name",
          len(eff) == 44 and len(set(ids)) == 44 and all(e["ms"] > 0 and e["name"] for e in eff)
          and {1, 24, 118} <= set(ids), f"{len(eff)} effects")
    names = [s["scenario"] for s in sh.scenarios()]
    check("lists: the scenarios", tuple(names) == SCENARIOS, " ".join(names))
    text = " ".join(sh.raw("help")).lower()
    missing = [c for c in COMMANDS if c not in text]
    check("lists: `help` names every command", not missing, "missing: " + " ".join(missing) if missing else "")
    return {e["effect"]: e["ms"] for e in eff}


def leg_refusals(sh):
    before = sh.status()
    got = [(line, want, refused(sh, line)) for line, want in REFUSALS]
    got.append(("prog run (an empty list)", "prog_empty", refused(sh, "prog run")))
    bad = [f"{line[:24]!r}: {have}, not {want}" for line, want, have in got if have != want]
    check(f"refusals: {len(got)} wrong lines, each with its error word", not bad, "; ".join(bad))
    after = sh.status()
    check("refusals: nothing was played", after["run"] == before["run"]
          and after["segments"] == before["segments"] and after["state"] == "idle")


def leg_clock(sh, seconds=10):
    rtt = sh.sync()
    off0 = sh.offset
    check("clock: a `time` round trip under 20 ms", rtt < 0.020, f"{rtt * 1000:.2f} ms")
    note(f"watching the two clocks for {seconds} s")
    time.sleep(seconds)
    sh.sync()
    drift_ms = (sh.offset - off0) * 1000.0
    check(f"clock: the map moved less than 3 ms in {seconds} s", abs(drift_ms) < 3.0, f"{drift_ms:+.2f} ms")


def leg_schedule(sh, ms_of):
    click = ms_of[1]
    info, segs = played(sh, "knock 5 300")
    want = [i * (click + 300) for i in range(5)]
    check("schedule: five knocks 300 ms apart, each at its millisecond",
          near(starts(info, segs), want) and all(s["kind"] == "effect" and s["effect"] == 1 and s["ok"] == 1
                                                 for s in segs),
          f"starts {starts(info, segs)} ms, planned {want}")
    check("schedule: the reply's total is the last knock's end",
          info["total_ms"] == want[-1] + click and info["active"] == 5, f"total_ms {info['total_ms']}")

    info, segs = played(sh, "buzz 300")
    check("schedule: a 300 ms buzz lasts 300 ms from start to stop",
          len(segs) == 1 and segs[0]["kind"] == "buzz" and segs[0]["measured"] == 1
          and abs(segs[0]["ms"] - 300) <= TOL_MS, f"{segs[0]['ms'] if segs else '-'} ms")

    info, segs = played(sh, "buzz 200 3 150")
    check("schedule: three 200 ms buzzes 150 ms apart",
          near(starts(info, segs), [0, 350, 700]) and all(abs(s["ms"] - 200) <= TOL_MS for s in segs),
          f"starts {starts(info, segs)} ms, lengths {[s['ms'] for s in segs]}")

    for line in ("prog clear", "prog add effect 1", "prog add wait 200", "prog add buzz 150"):
        shown = sh.cmd(line)
    check("schedule: a stored list of three steps", shown[-1].get("steps") == 3 and shown[-1].get("active") == 2)
    info, segs = played(sh, "prog run 3")
    lap = click + 200 + 150 + 20        # the guard: the buzz is followed by the next pass's click
    want = [x for i in range(3) for x in (i * lap, i * lap + click + 200)]
    check("schedule: the list played three times, 20 ms kept between a buzz and the next click",
          near(starts(info, segs), want) and [s["kind"] for s in segs] == ["effect", "buzz"] * 3,
          f"starts {starts(info, segs)} ms, planned {want}")
    check("schedule: its total leaves out the wait behind the last vibration",
          info["total_ms"] == 2 * lap + click + 200 + 150, f"total_ms {info['total_ms']}")

    info, segs = played(sh, "play burst 5")
    check("schedule: `burst 5` is five clicks 100 ms apart",
          near(starts(info, segs), [0, 100, 200, 300, 400]), f"starts {starts(info, segs)} ms")

    info, segs = played(sh, "play levels")
    order = [24, 7, 21, 1, 14]
    want, at = [], 0
    for e in order:
        want.append(at)
        at += ms_of[e] + 1500
    check("schedule: `levels` plays its five effects in order, 1.5 s of rest between",
          [s["effect"] for s in segs] == order and near(starts(info, segs), want),
          f"effects {[s['effect'] for s in segs]}, starts {starts(info, segs)} ms")


def leg_busy_stop(sh):
    info = sh.play("buzz 3000")
    time.sleep(0.4)
    st = sh.status()
    words = [refused(sh, "knock"), refused(sh, "sleep"), refused(sh, "prog run")]
    check("busy: while a buzz runs, `status` says playing and counts down",
          st["state"] == "playing" and 0 < st["left_ms"] < 3000 and st["run"] == info["run"],
          f"{st['state']}, {st['left_ms']} ms left")
    check("busy: a second play, `sleep` and `prog run` are refused with `busy`",
          words == ["busy"] * 3, " ".join(words))
    t0 = sh.now_ms()
    stop = sh.stop()
    st = sh.status()
    segs = sh.log(run=info["run"])
    cut = segs[0]["ms"] if segs else -1
    check("stop: ends the run at once", stop.get("stopped") == 1 and st["state"] == "idle",
          f"{st['state']}")
    check("stop: the record has the length that was played, not the one asked",
          len(segs) == 1 and segs[0]["measured"] == 1 and 300 < cut < 3000
          and abs((segs[0]["t_ms"] + cut) - t0) <= 60, f"{cut} ms of 3000")
    check("stop: with nothing running it says so", sh.stop().get("stopped") == 0)


def leg_armed(sh):
    t0 = sh.now_ms()
    info = sh.play("after 1500 knock")
    st = sh.status()
    check("armed: `after 1500 knock` answers at once, the run is armed",
          st["state"] == "armed" and info["delay_ms"] == 1500, st["state"])
    sh.wait_idle()
    segs = sh.log(run=info["run"])
    late = segs[0]["t_ms"] - t0 if segs else -1
    check("armed: the knock comes 1.5 s after the command", len(segs) == 1 and 1500 <= late <= 1540
          and abs(segs[0]["t_ms"] - info["start_ms"]) <= TOL_MS, f"{late} ms after it")
    info = sh.play("after 5000 knock")
    stop = sh.stop()
    check("armed: `stop` before the start plays nothing",
          stop.get("stopped") == 1 and not sh.log(run=info["run"]) and sh.status()["state"] == "idle")


def leg_chip_sleep(sh, i2c_err0):
    sh.cmd("sleep")
    asleep = sh.status()["asleep"]
    info, segs = played(sh, "knock")
    st = sh.status()
    check("chip sleep: `sleep`, then a knock wakes the driver by itself",
          asleep == 1 and st["asleep"] == 0 and len(segs) == 1 and segs[0]["ok"] == 1)
    sh.cmd("sleep")
    sh.cmd("wake")
    check("chip sleep: `wake`", sh.status()["asleep"] == 0)
    check("no I2C write failed in the whole check", st["i2c_err"] == i2c_err0 and st["chip"] == 1,
          f"i2c_err {st['i2c_err']}")
    check("no line of a reply was dropped on the way to the PC", st.get("out_dropped") == 0,
          f"out_dropped {st.get('out_dropped')}")


def leg_log(sh):
    segs = sh.log()
    seqs = [s["seg"] for s in segs]
    last = sh.cmd("log")[-1]
    check("record: segments numbered without a gap, `next` is the one after the last",
          seqs == list(range(seqs[0], seqs[0] + len(seqs))) and last.get("next") == seqs[-1] + 1,
          f"{len(segs)} segments, next {last.get('next')}")
    tail = sh.log(first=seqs[-3])
    check("record: `log <first>` reads on from there", [s["seg"] for s in tail] == seqs[-3:])
    stats = [s for s in segs if s["ok"] != 1]
    check("record: every vibration was accepted by the driver's bus", not stats, f"{len(stats)} refused")
    info = sh.play("effect 24 100 20")      # the record filled up: the longest reply there is
    sh.wait_idle()
    whole, size, why = 0, 0, ""
    try:
        for _ in range(300):
            size = len(sh.log())            # log() refuses a record with a gap in it
            whole += 1
    except ShakerError as e:
        why = str(e)
    check("record: 300 reads of the full record in a row, every one whole",
          whole == 300 and size >= 100 and sh.status()["out_dropped"] == 0, why or f"{size} segments each")


def leg_restart(sh):
    sh.raw("reboot")
    note("the shaker restarts")
    time.sleep(3.5)
    word = "nothing"
    try:
        sh.status()
    except ShakerError as e:
        word = e.word
    check("restart: the client notices a restarted shaker", word == "reset", word)
    st = sh.status()
    check("restart: it is back within 4 s, idle, its record and run numbers begun again",
          st["uptime_ms"] < 6000 and st["run"] == 0 and st["segments"] == 0 and st["state"] == "idle"
          and st["chip"] == 1, f"up {st['uptime_ms']} ms")
    sh.sync()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="auto", help="the shaker's COM port (auto = by its USB serial number)")
    ap.add_argument("--serial", default=None, help="its USB serial number (default: WICAN_SHAKER_SERIAL, "
                    "else the bench's board)")
    ap.add_argument("--skip-restart", action="store_true", help="leave out the restart leg")
    args = ap.parse_args()
    try:
        sh = imu_shaker.Shaker(args.port, args.serial)
    except ShakerError as e:
        print(f"IMU SHAKER CHECK FAIL: {e}")
        return 2
    with sh:
        st0 = sh.status()
        print(f"shaker: {sh.port} fw {sh.info.get('fw')} mac {sh.info.get('mac')} "
              f"up {st0['uptime_ms'] / 1000:.0f} s", flush=True)
        if st0["state"] != "idle":
            print(f"IMU SHAKER CHECK FAIL: the shaker is {st0['state']} (run {st0['run']}): "
                  f"another program plays on it, or `stop` it first")
            return 2
        stored = [r for r in sh.cmd("prog show") if "step" in r and "kind" in r]
        try:
            leg_identity(sh, sh.port)
            ms_of = leg_lists(sh)
            sh.cmd("prog clear")
            leg_refusals(sh)
            leg_clock(sh)
            leg_schedule(sh, ms_of)
            leg_busy_stop(sh)
            leg_armed(sh)
            leg_chip_sleep(sh, st0["i2c_err"])
            leg_log(sh)
            if not args.skip_restart:
                leg_restart(sh)
            loud = [x for x in sh.log_lines if x[:3] in ("E (", "W (")]
            check("the shaker's own log has no E and no W line, its restart included", not loud,
                  " | ".join(x[:90] for x in loud[:3]))
        except ShakerError as e:
            check("the check ran to its end", False, str(e))
        finally:
            try:
                sh.stop()
                sh.cmd("prog clear")
                for r in stored:
                    value = r["effect"] if r["kind"] == "effect" else r["ms"]
                    sh.cmd(f"prog add {r['kind']} {value}")
                sh.cmd("echo on" if st0["echo"] else "echo off")
                check("as found: the stored list and the echo setting are back, the shaker idle",
                      sh.cmd("prog show")[-1].get("steps") == len(stored) and sh.status()["state"] == "idle",
                      f"{len(stored)} stored steps")
            except ShakerError as e:
                check("as found", False, str(e))
    print("IMU SHAKER CHECK " + ("PASS" if not FAILS else "FAIL: " + "; ".join(FAILS)), flush=True)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
