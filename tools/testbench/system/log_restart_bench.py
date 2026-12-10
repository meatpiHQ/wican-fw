#!/usr/bin/env python3
"""The last log lines before a planned restart (2026-12-10): the bench.

Found while the battery alerts were tested: a wake's restart came, and the
lines the firmware had logged right before it were on no sink. The log
manager's hook only queues a line; a task of low priority writes the queue to
the sinks (the console, the log ring that survives a restart, the others).
`restart_tracker_restart()` logged `restarting: <reason>/<source>` and called
`esp_restart()` at once, so that line, and whatever was queued in front of
it, left with the queue. What a user sends on after "it restarted by itself"
is the ring, and its last lines are the ones that say why.

The claim since: every planned restart waits, for a bounded time, until the
lines logged before it are written (`log_manager_flush()`), so the ring of
the boot before holds the tracker's own line and the ones in front of it.
What `esp_restart()`'s shutdown handlers log after that line (WiFi going
down) is not waited for and may follow it or not.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP through an ssh
tunnel, `--dut localhost:18081`; test.ps1 opens it). No supply moves, no car,
no setting changes. The sleeps are by request with a wake time
(`POST /api/sleep/now`), so the unit comes back by itself.

How the ring is read: it holds 16 KiB and the boot that follows writes into
it too, so the bench reads it as soon as the unit answers again and looks at
the last 30 lines in front of the last boot mark (`---- boot ----`). A ring
that has rolled past that mark by then proves nothing and is counted as a
failure of its own (R9), not as a missing line.

Legs:
  R0  as found
  R1  --restarts restarts by request (`POST /api/restart`, the tracker's
      `user_request/web_ui`): after each one the last lines in front of the
      boot mark hold `restarting: user_request/web_ui`. This leg passed
      before the change too: WiFi is up, its shutdown handler takes tens of
      milliseconds, and the log task writes the line meanwhile. It is here
      so that it stays so
  R2  --wakes sleeps by request with a wake time: the wake is a restart from
      inside the sleep, with WiFi down already and nothing else running, so
      `esp_restart()` is through in no time. The last lines in front of the
      boot mark hold the sleep manager's `waking by reboot (...)` and, behind
      it, `restarting: timer_wake/sleep_mode`. Before the change the second
      line was missing at every wake (2 of 2, 2026-12-10)
  R3  no reset of its own, no E line of the log manager, the restart tracker
      or the sleep manager

  python tools/testbench/system/log_restart_bench.py [--dut localhost:18081]
         [--restarts 2] [--wakes 3] [--sleep 30]

Five planned restarts (three of them wakes), about 4 minutes. Prints
`LOG RESTART PASS`.
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "lib"))
import pcbench  # noqa: E402

OWN_TAGS = ("log_manager", "restart_tracker", "sleep_manager")
BOOT_MARK = "---- boot ----"
TAIL = 30                   # lines in front of the boot mark that are looked at
SHOWN = 6                   # and how many of them are printed
LAST = re.compile(r"restart_tracker: restarting: (\S+)")
WAKING = re.compile(r"sleep_manager: waking by reboot \(")


def boot_before(lines):
    """the lines of the boot before, oldest first: what stands in front of
    the last boot mark. None when the ring holds no mark with lines in front
    of it (it rolled, or the unit was powered on)"""
    marks = [i for i, ln in enumerate(lines) if ln.strip() == BOOT_MARK]
    if not marks:
        return None
    first = marks[-2] + 1 if len(marks) > 1 else 0
    before = [ln for ln in lines[first:marks[-1]] if ln.strip()]
    return before or None


def last_words(run, leg, dut, want, also=None):
    """the check of one restart: the last lines of the boot before hold the
    tracker's `restarting: <want>`, and `also` in front of it"""
    lines = []
    for _ in range(5):          # an empty answer is a request that failed
        lines = dut.ring_lines()
        if lines:
            break
        time.sleep(1)
    before = boot_before(lines)
    if before is None:
        run.check(f"{leg} R9 the ring still holds the end of the boot before", False,
                  "no boot mark with lines in front of it: read too late, or a power-on"
                  if lines else "GET /api/logs/ring gave nothing, five times")
        return
    tail = before[-TAIL:]
    for ln in tail[-SHOWN:]:
        print("      | " + ln[:150])
    at = [i for i, ln in enumerate(tail)
          if (m := LAST.search(ln)) and m.group(1) == want]
    run.check(f"{leg} the boot before holds `restarting: {want}` at its end", bool(at),
              f"{len(tail) - 1 - at[-1]} lines behind it" if at else
              f"not in its last {len(tail)} lines; the last one: {tail[-1][:120]}")
    if also is not None:
        seen = [i for i, ln in enumerate(tail) if also.search(ln)]
        run.check(f"{leg} and the line that says why in front of it",
                  bool(seen) and bool(at) and seen[-1] < at[-1],
                  tail[seen[-1]][:120] if seen else
                  f"not in the last {len(tail)} lines of the boot before")


def sleep_and_wake(dut, secs):
    """a sleep by request with a wake time; back when the unit answers again"""
    while pcbench.uptime_s(dut.get("/api/status").get("uptime")) < 25:
        time.sleep(2)           # a request in a boot's first 15 s waits for the sleep task
    b0 = dut.boot_count()
    code, r = dut.api("/api/sleep/now", "POST", {"wake_after_s": secs, "by": "logrestart"})
    if code != 200:
        raise pcbench.Bench(f"POST /api/sleep/now: HTTP {code} {r}")
    end = time.time() + secs + 150
    while time.time() < end:
        b = dut.boot_count()
        if b is not None and b != b0:
            dut.restarts += 1
            return
        time.sleep(0.5)
    raise pcbench.Bench(f"the unit did not wake within {secs + 150} s" + pcbench.GONE_HINT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--restarts", type=int, default=2, help="restarts by request")
    ap.add_argument("--wakes", type=int, default=3, help="sleeps by request with a wake time")
    ap.add_argument("--sleep", type=int, default=30, help="a sleep's wake time, s")
    args = ap.parse_args()

    run = pcbench.Run("LOG RESTART")
    dut = pcbench.Dut(args.dut, own_tags=OWN_TAGS)
    st0 = dut.get("/api/status")
    dut.as_found()
    print(f"R0 as found: {st0.get('version')}, boot {st0.get('boot_count')}")

    for n in range(1, args.restarts + 1):
        print(f"R1 restart {n} of {args.restarts} by request", flush=True)
        dut.restart()
        last_words(run, f"R1.{n}", dut, "user_request/web_ui")

    for n in range(1, args.wakes + 1):
        print(f"R2 sleep {n} of {args.wakes} by request, {args.sleep} s", flush=True)
        sleep_and_wake(dut, args.sleep)
        last_words(run, f"R2.{n}", dut, "timer_wake/sleep_mode", WAKING)

    dut.reset_check(run, st0)
    dut.passing_checks(run)
    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"LOG RESTART FAIL: {e}")
        sys.exit(1)
