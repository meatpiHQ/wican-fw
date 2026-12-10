#!/usr/bin/env python3
"""The system clock across the first nap of a boot (issue #1127, 2026-12-10):
the bench.

The report: a WiCAN PRO that had been awake for 2.2 days went to sleep, and
the rows its rules logged from inside the sleep were stamped two hours early;
no clock step was recorded anywhere. The cause: the wall clock of this build
is a boot time + an offset + the high-resolution timer, and the offset is read
from the RTC slow counter at the end of every light sleep. That counter runs
on the chip's internal RC oscillator, and the first nap turned the ticks of
the whole uptime into time with the period measured at boot: the clock jumped
by the oscillator's error over the whole uptime (bench: 5.3 s after 8 minutes,
7.2 s after 20 minutes), and the boot after the wake put it back from the RTC
chip with a step of that size.

The claim since: the sleep entry settles the clock before the first nap, so
the clock inside the sleep is the clock from before it, and the boot after the
wake finds nothing to correct.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP through an ssh
tunnel, `--dut localhost:18081`; test.ps1 opens it). No supply moves, no car,
no setting changes. The sleeps are by request with a wake time
(`POST /api/sleep/now`), so the unit comes back by itself.

What the error needs: the oscillator's period is measured at every boot, so
the error is how far the oscillator moved since then, which is how much the
chip warmed up. A unit that wakes from a sleep or is powered on starts cool
(bench: 0.6 % and 1.1 % of the uptime); a warm unit that restarts has next to
nothing (0.2 % at the most, 2026-12-10, on a build without the fix). A car's
unit always starts as a wake does. So the bench makes the boot under test a
wake: a first sleep, then the uptime, then the sleep that is measured.

Legs:
  C0  as found; a first sleep of --cool seconds (60), so that the boot under
      test starts with a cool chip; then the unit must have been awake for
      --min-uptime seconds (the error grows with the uptime: 600 s are 3.6 s
      at the least rate seen behind a wake, against a window of 1.6 s). The
      bench waits for it.
  C1  the clock against the uptime, both read at their own second's edge;
      then the sleep. Inside the sleep the wake's restart record takes the
      wall clock (whole seconds) at an uptime (milliseconds): the clock
      against the uptime again. It has not moved: -1.3 s to +0.3 s (the
      record's second is cut, the edges are read to about 0.1 s)
  C2  the boot after the wake restores the clock from the RTC chip and records
      the step. The chip is behind the clock by a part of a second (it was
      written with whole seconds), which the bench measures before the sleep,
      and the restore reads whole seconds again: with a clock that was right
      the step is that lag and up to a second more, back. The oscillator's
      error would show as a step forward
  C3  no reset of its own, no E line of the sleep manager or the clock

  python tools/testbench/system/sleep_clock_bench.py [--dut localhost:18081]
         [--cool 60] [--min-uptime 600] [--sleep 30]

Two planned restarts (the two wakes), about 13 minutes. Prints
`SLEEP CLOCK PASS`.
"""
import argparse
import calendar
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "lib"))
import pcbench  # noqa: E402

OWN_TAGS = ("sleep_manager", "rtc_manager")
MOVED_MIN_S = -1.3          # the record's second is cut: up to -1 s, + the edges
MOVED_MAX_S = 0.3
STEP_EARLY_S = 1.5          # C2: the restore's own cut second, + the naps' own error
STEP_LATE_S = 0.5
RESTORED = re.compile(r"system time restored from RTC: .*\(the clock moved ([+-]?\d+) ms\)")


def hms(text):
    h, m, s = [int(x) for x in text.split(":")]
    return h * 3600 + m * 60 + s


def wall_s(dut):
    return calendar.timegm(time.strptime(dut.get("/api/rtc").get("time", ""),
                                         "%Y-%m-%dT%H:%M:%SZ"))


def chip_s(dut):
    return calendar.timegm(time.strptime(dut.get("/api/rtc").get("rtc") or "",
                                         "%Y-%m-%dT%H:%M:%SZ"))


def uptime_s(dut):
    return hms(dut.get("/api/status").get("uptime", "0:0:0"))


def at_edge(read):
    """(value, PC time) at the moment `read()` moved to its next second"""
    first = read()
    end = time.monotonic() + 5
    while time.monotonic() < end:
        t0 = time.monotonic()
        v = read()
        t1 = time.monotonic()
        if v != first:
            return v, (t0 + t1) / 2
    raise pcbench.Bench("a clock that does not move: " + repr(first))


def origin(dut):
    """the wall clock minus the uptime (the second the unit booted at, as the
    clock says it now), to about 0.1 s"""
    wall, t_wall = at_edge(lambda: wall_s(dut))
    up, t_up = at_edge(lambda: uptime_s(dut))
    return (wall - t_wall) - (up - t_up), up


def chip_lag(dut):
    """how far the RTC chip is behind the system clock, s, to about 0.1 s"""
    wall, t_wall = at_edge(lambda: wall_s(dut))
    chip, t_chip = at_edge(lambda: chip_s(dut))
    return (wall - t_wall) - (chip - t_chip)


def restore_step(dut):
    """(ms, where it was read) the step the boot's restore from the RTC chip
    recorded: `last_step` of /api/rtc while it is the restore's, its log line
    once a sync has taken that place"""
    clock = dut.get("/api/rtc").get("clock") or {}
    last = clock.get("last_step") or {}
    if clock.get("steps_this_boot") == 1 and last.get("source") == "rtc":
        return last.get("delta_ms"), "last_step"
    for ln in reversed(dut.ring_lines()):
        m = RESTORED.search(ln)
        if m:
            return int(m.group(1)), "the log line"
    return None, f"not found: clock {clock}"


def sleep_and_wake(dut, secs, by):
    """a sleep by request with a wake time; the wake's restart record"""
    while uptime_s(dut) < 25:   # a request in a boot's first 15 s waits for the sleep task
        time.sleep(2)
    b0 = dut.boot_count()
    code, r = dut.api("/api/sleep/now", "POST", {"wake_after_s": secs, "by": by})
    if code != 200:
        raise pcbench.Bench(f"POST /api/sleep/now: HTTP {code} {r}")
    end = time.time() + secs + 150
    while time.time() < end:
        b = dut.boot_count()
        if b is not None and b != b0:
            dut.restarts += 1
            recs = dut.get("/api/restart/history").get("records", [])
            return max(recs, key=lambda x: x.get("seq") or 0) if recs else {}
        time.sleep(2)
    raise pcbench.Bench(f"the unit did not wake within {secs + 150} s" + pcbench.GONE_HINT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--cool", type=int, default=60,
                    help="a first sleep of this many seconds, so that the boot under test "
                         "starts as a wake does, with a cool chip (0 = none)")
    ap.add_argument("--min-uptime", type=int, default=600,
                    help="seconds the unit must have been awake before the sleep")
    ap.add_argument("--sleep", type=int, default=30, help="the sleep's wake time, s")
    args = ap.parse_args()

    run = pcbench.Run("SLEEP CLOCK")
    dut = pcbench.Dut(args.dut, own_tags=OWN_TAGS)
    st0 = dut.get("/api/status")
    dut.as_found()
    up = uptime_s(dut)
    print(f"C0 as found: {st0.get('version')}, awake for {up} s, "
          f"clock {dut.get('/api/rtc').get('clock')}")
    if args.cool:
        print(f"C0 a first sleep of {args.cool} s: the boot under test starts as a wake does",
              flush=True)
        rec = sleep_and_wake(dut, args.cool, "sleepclock")
        run.check("C0 back from the first sleep by itself at its time",
                  rec.get("planned_reason") == "timer_wake",
                  str({k: rec.get(k) for k in ("planned", "planned_reason", "source")}))
        up = uptime_s(dut)
    if up < args.min_uptime:
        print(f"C0 waiting {args.min_uptime - up} s: the error under test grows "
              f"with the uptime", flush=True)
        while uptime_s(dut) < args.min_uptime:
            time.sleep(10)

    # ---- C1: the clock against the uptime, before and inside the sleep -------------
    lag = chip_lag(dut)
    before, up = origin(dut)
    again, _ = origin(dut)
    run.check("C1 the two readings before the sleep agree (the edges are read right)",
              abs(again - before) <= 0.25, f"{before:.2f} and {again:.2f}")
    rec = sleep_and_wake(dut, args.sleep, "sleepclock")
    run.check("C1 back by itself at its time", rec.get("planned_reason") == "timer_wake",
              str({k: rec.get(k) for k in ("planned", "planned_reason", "source")}))
    inside = (rec.get("request_time") or 0) - (rec.get("request_uptime_ms") or 0) / 1000.0
    moved = inside - before
    run.metric("uptime_before_the_sleep_s", up)
    run.metric("clock_moved_at_the_first_nap_s", round(moved, 2))
    run.metric("moved_percent_of_uptime", round(100.0 * moved / max(up, 1), 3))
    run.check(f"C1 the clock inside the sleep is the clock from before it "
              f"({MOVED_MIN_S} to +{MOVED_MAX_S} s)",
              MOVED_MIN_S <= moved <= MOVED_MAX_S,
              f"moved {moved:+.2f} s after {up} s awake; the record: wall "
              f"{rec.get('request_time')} at uptime {rec.get('request_uptime_ms')} ms")

    # ---- C2: the boot after the wake found nothing to correct ------------------------
    step, where = restore_step(dut)
    lo, hi = -(lag + STEP_EARLY_S) * 1000, (STEP_LATE_S - lag) * 1000
    run.metric("rtc_chip_behind_the_clock_s", round(lag, 2))
    run.metric("restore_step_after_the_wake_ms", step)
    run.check(f"C2 the restore after the wake found the clock right: its step is the "
              f"chip's own lag ({lo:+.0f} to {hi:+.0f} ms)",
              isinstance(step, (int, float)) and lo <= step <= hi,
              f"step {step} ms ({where}); the chip was {lag:.2f} s behind before the sleep")

    # ---- C3 --------------------------------------------------------------------------
    dut.reset_check(run, st0)
    dut.passing_checks(run)
    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"SLEEP CLOCK FAIL: {e}")
        sys.exit(1)
