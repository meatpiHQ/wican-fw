#!/usr/bin/env python3
"""First contact looks for the car once per power-on (issue #1126, 2026-12-10):
the bench  ->  CONTACT ONCE PASS / FAIL

The report (a 2024 Nissan Ariya on 6.0.0-beta.17): every group of the tables
is stored off and rules switch the groups on once the car is on. Nothing was
polled, and the car still woke up: with no row to poll, first contact's probe
stands in for the poll and asks `0100`, every 10 s until somebody answers
(doubling to 80 s). A car whose OBD port sits behind a gateway wakes up for
any request, and the unit asked after every restart, which is also every wake
from its own sleep.

The claim since: the unit looks for the car once per power-on. The car it
identified then is taken as the car on the plug for as long as the unit keeps
its supply: after a restart and after a wake from its sleep no request of the
unit's own goes out (no probe, no identity request behind the first answered
poll), and one line says so. The next power-on looks again.

And since 2026-12-11 (GitHub issue #1048, "Stay silent"): while the chip has
no row to ask because its groups are switched off, nothing is asked of the
car at all, first contact's probe included. So with the issue's tables a
power-on is silent too, the unit looks for the car when the first group is
switched on, and the line that the car is taken as known comes with the
first group switched on behind a start that kept the supply.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP through an ssh
tunnel, `--dut localhost:18081`; test.ps1 opens it), ECU sim v2 on the OBD
connector, which is also the unit's supply (lib/bench_psu.py: the power-on is
a cut of the supply, the sleep is seen in its current). The witness is the
simulator's receive log (lib/bench_bus.sim_rx_seq): every frame that reached
the bus, answered or not.

Legs:
  C0  as found: the tables, the autopid settings, the store (it needs a
      current car), the supply
  C1  the issue's tables (two groups stored off, one row each) and a power-on:
      the restart record says `poweron`; for --quiet seconds nothing reaches
      the bus and no identity check runs (every group is off); then a group
      is switched on (POST /api/autopid/group, what a rule does): the unit
      looks for the car now (the simulator hears a bitmap request, the
      identity check runs) and does not say that it takes the car as known
  C2  a restart (the issue's case): the record says `software`; for --watch
      seconds from the boot (100: the probe used to fall 10 s after the boot)
      the simulator receives no frame, no identity check ran, no poll counted
  C3  a group is switched on: its row is asked and answered, and nothing else
      is asked: no identity request at the simulator, no identity line; the
      unit says once that the car is taken as the car on the plug
  C4  a sleep by request and its wake at the wake time: from the moment the
      unit is asleep until --wake-watch seconds after the wake no frame; then
      a group is switched on, as in C3: its row and nothing else, the line
  C5  a second power-on: silent again while the groups are off, and with a
      group switched on the unit looks again (the note of the car does not
      outlive the supply)
  C6  restore: the tables, the settings and one restart; the store and the
      supply as found; no E line of autopid, no reset of its own (the unit
      counts its boots from its last power-on, so the count is settled at
      every cut)

  python tools/testbench/obd/autopid_contact_once_bench.py
         [--dut localhost:18081] [--watch 100] [--wake-watch 60] [--quiet 40]

Five planned starts (two power-ons, one wake; six when autopid was off),
about 9 minutes. Prints `CONTACT ONCE PASS`.
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "lib"))
import bench_bus  # noqa: E402
import pcbench  # noqa: E402
from bench_psu import open_psu  # noqa: E402

OWN_TAGS = ("autopid",)
ASSUMED = "taken as the car on the plug"
IDENT = "vehicle identity:"
ROWS = (("once_a", "OnceRpm", "010C", "[B3:B4]*0.25"),
        ("once_b", "OnceSpeed", "010D", "B3"))
# what first contact asks by itself: the bitmap requests of both dialects and
# the VIN requests (a frame's payload, length byte first)
ASKS_WHO = ("020100", "020902", "0322F400", "0322F190", "0322F802")
CUT_S = 5                   # the supply off for this long
SLEEP_S = 45                # the sleep by request; its time runs from the request
ASLEEP_A = 0.015            # awake about 46 mA, asleep about 4.5 mA at the pin
STAMP = re.compile(r"^[EWIDV] \((\d+)\) ")
# A planned restart that kept the supply reads `software`. Twice so far
# (2026-11-30 in mqttstatus, 2026-12-10 in this stage) one read `wdt`: the
# restart needed the one-second RTC watchdog that ESP-IDF arms in
# esp_restart_noos(). The unit kept its supply and its RTC memory then too, so
# the rule under test holds for it; the stage says which of the two it saw.
KEPT_SUPPLY = ("software", "wdt")


def kept_supply(run, leg, rec, what):
    reason = rec.get("reason")
    if reason == "wdt":
        print(f"NOTE: {leg} the planned restart ended in the RTC watchdog (reason 'wdt'), "
              f"see testing/contactonce.md, Traps", flush=True)
    return run.check(f"{leg} {what}", reason in KEPT_SUPPLY and bool(rec.get("planned")),
                     str({k: rec.get(k) for k in ("reason", "planned", "planned_reason", "source")}))


def tables():
    return {"groups": [{"name": g, "period_ms": 1000, "enabled": False}
                       for g, _, _, _ in ROWS],
            "pids": [{"name": name, "type": "custom", "cmd": cmd, "group": g,
                      "parameters": [{"name": name, "expression": expr}]}
                     for g, name, cmd, expr in ROWS],
            "filters": []}


def sim_mark():
    """The simulator's receive log emptied, and its count from here. The log
    lists about 58 frames and not always the newest: emptied first, it shows
    the first ones that come, which are the ones a failed leg wants to name."""
    bench_bus._http(f"{bench_bus.SIM_URL}/api/ecu/rxlog", "DELETE")
    return bench_bus.sim_rx_seq()


def sim_frames(since):
    """the frames the simulator lists after `since`: (id, payload as hex text)"""
    log = bench_bus._http(f"{bench_bus.SIM_URL}/api/ecu/rxlog")
    frames = log.get("frames", []) if isinstance(log, dict) else []
    out = []
    for f in sorted(frames, key=lambda f: f.get("seq") or 0):
        if not isinstance(f.get("seq"), int) or f["seq"] <= since:
            continue
        data = f.get("data")
        if isinstance(data, (list, tuple)):
            data = "".join("%02X" % (int(b) & 0xFF) for b in data)
        out.append((str(f.get("id")), re.sub(r"[^0-9A-Fa-f]", "", str(data or "")).upper()))
    return out


def asks_who(frames):
    """the frames among `frames` that are first contact's own requests"""
    return ["%s %s" % f for f in frames if f[1].startswith(ASKS_WHO)]


def newest_record(dut):
    recs = dut.get("/api/restart/history").get("records", [])
    return max(recs, key=lambda r: r.get("seq") or 0) if recs else {}


class Watch:
    """What the unit says and does, boot by boot: the lines of its log ring
    (it rolls, so it is read all along), the poll counter.

    The ring holds the boots before this one too. A line belongs to the boot
    that is running when it is read, if it stands behind the last place where
    the uptime in front of the lines jumps back (a new boot's first line).
    The lines of one boot are told apart by their text; two boots can print
    the same line at the same millisecond, which is why they are not kept in
    one set (a line of the last boot hid this boot's then)."""

    def __init__(self, dut):
        self.dut = dut
        self.boots = {}
        self.polls_ok = None
        self.look()

    def look(self):
        b = self.dut.boot_count()
        # the ring's first line is what is left of a line on its way out
        lines = self.dut.ring_lines()[1:]
        if b is None or not lines:
            return None
        start, prev = 0, None
        for i, ln in enumerate(lines):
            m = STAMP.match(ln)
            if not m:
                continue
            t = int(m.group(1))
            if prev is not None and t + 2000 < prev:
                start = i
            prev = t
        mine = self.boots.setdefault(b, [])
        have = set(mine)
        for ln in lines[start:]:
            if ln not in have:
                have.add(ln)
                mine.append(ln)
        code, ap = self.dut.api("/api/autopid")
        if code == 200 and isinstance(ap, dict):
            self.polls_ok = (ap.get("stats") or {}).get("polls_ok")
        return b

    def run(self, secs, until=None):
        end = time.time() + secs
        while time.time() < end:
            self.look()
            if until is not None and until(self):
                return True
            time.sleep(2)
        self.look()
        return until(self) if until is not None else True

    def said(self, text, boot, since=0):
        return [ln for ln in self.boots.get(boot, [])[since:] if text in ln]

    def forget(self):
        """Behind a power cut: the ring is empty and the unit counts its boots
        from 1 again, so a boot's number names another boot from here on."""
        self.boots.clear()
        self.polls_ok = None


class Boots:
    """The run's count of the unit's boots against the unit's own. The unit
    counts from its last power-on (`boot_count` 1 behind a cut, and
    `unexpected_resets` 0), so the two are settled at every cut: what was
    counted up to it, and from 1 behind it."""

    def __init__(self, dut, st0):
        self.dut, self.bad, self.said = dut, [], []
        self.base, self.un0, self.r0 = st0.get("boot_count"), st0.get("unexpected_resets"), dut.restarts

    def settle(self, what):
        st = self.dut.get("/api/status")
        self.dut.note_resets(st)
        boots, want = st.get("boot_count") - self.base, self.dut.restarts - self.r0
        text = f"{what}: {boots} boot(s) for {want} planned restart(s)"
        if st.get("unexpected_resets") != self.un0:
            text += f", unexpected_resets {self.un0} -> {st.get('unexpected_resets')}"
        self.said.append(text)
        if boots != want or st.get("unexpected_resets") != self.un0:
            self.bad.append(what)

    def cut(self, what):
        st = self.dut.get("/api/status")
        if st.get("boot_count") != 1:
            self.bad.append(what)
            self.said.append(f"{what}: boot_count {st.get('boot_count')} behind a power-on")
        self.base, self.un0, self.r0 = st.get("boot_count"), st.get("unexpected_resets"), self.dut.restarts


def power_on(dut, psu, w, boots, what):
    """The supply off for CUT_S and on again; (seconds without power, the
    restart record of the boot behind it). The supply is off for real
    (hold_off reads the pin), so any answer behind it is a new boot's: the
    unit's own count of its boots does not tell, it starts at 1 again."""
    dut.sweep()                 # the cut empties the log ring: its E lines are read now
    boots.settle(f"up to {what}")
    away = psu.hold_off(CUT_S)
    end = time.time() + 150
    while time.time() < end:
        if dut.boot_count() is not None:
            w.forget()
            boots.cut(what)
            return away, newest_record(dut)
        time.sleep(1)
    raise pcbench.Bench("the unit did not come back within 150 s of the power-on" + pcbench.GONE_HINT)


def sleep_and_wake(dut, psu, secs):
    """A sleep by request with a wake time. (the simulator's count from the
    moment the unit is asleep, the restart record of the wake)."""
    dut.sweep()
    b0 = dut.boot_count()
    code, r = dut.api("/api/sleep/now", "POST", {"wake_after_s": secs, "by": "contactonce"})
    if code != 200:
        raise pcbench.Bench(f"POST /api/sleep/now: HTTP {code} {r}")
    end = time.time() + 60
    while time.time() < end:
        if psu.meas_current() < ASLEEP_A:
            time.sleep(1.0)
            if psu.meas_current() < ASLEEP_A:
                break
        time.sleep(0.4)
    else:
        raise pcbench.Bench("not asleep 60 s after the request")
    seq = sim_mark()
    end = time.time() + secs + 150
    while time.time() < end:
        b = dut.boot_count()
        if b is not None and b != b0:
            dut.restarts += 1
            return seq, newest_record(dut)
        time.sleep(2)
    raise pcbench.Bench(f"the unit did not wake within {secs + 150} s" + pcbench.GONE_HINT)


def group_on(dut):
    """the first group switched on, as a rule does it: (HTTP code, answer)"""
    return dut.api("/api/autopid/group", "POST", {"name": ROWS[0][0], "enabled": True})


def group_off(dut):
    """The group off again, as the rule does it when the car is off, and the
    bus quiet: the simulator's count behind this is the next start's alone."""
    code, r = dut.api("/api/autopid/group", "POST", {"name": ROWS[0][0], "enabled": False})
    if code != 200:
        raise pcbench.Bench(f"POST /api/autopid/group (off): HTTP {code} {r}")
    time.sleep(3)               # a request that was out is answered by now


def looks(run, leg, dut, w, seq, rec, away, quiet_s):
    """A power-on: nothing is asked while every group is off, and the unit
    looks for the car when a group is switched on."""
    boot = dut.boot_count()
    run.check(f"{leg} the boot behind the cut is a power-on",
              rec.get("reason") == "poweron" and not rec.get("planned"),
              f"{away:.1f} s without power; reason {rec.get('reason')!r}, planned {rec.get('planned')}")
    w.run(quiet_s)
    heard = bench_bus.sim_rx_seq() - seq
    run.check(f"{leg} every group off: nothing is asked of the car in {quiet_s} s, no identity check",
              heard == 0 and not w.said(IDENT, boot) and not w.said(ASSUMED, boot),
              f"{heard} frame(s): {['%s %s' % f for f in sim_frames(seq)[:6]]}; "
              f"{[ln[:100] for ln in w.said(IDENT, boot) + w.said(ASSUMED, boot)]}")
    seq = sim_mark()
    code, r = group_on(dut)
    got = code == 200 and w.run(60, lambda x: bool(x.said(IDENT, boot)))
    frames = sim_frames(seq)
    run.check(f"{leg} a group switched on: the unit looks for the car, a request of its own at the "
              f"simulator and the identity check",
              got and bool(asks_who(frames)),
              f"HTTP {code}; {bench_bus.sim_rx_seq() - seq} frame(s), its own: {asks_who(frames)[:3]}; "
              f"{[ln[:100] for ln in w.said(IDENT, boot)]}")
    run.check(f"{leg} and does not say that it takes the car as known",
              not w.said(ASSUMED, boot), str([ln[:110] for ln in w.said(ASSUMED, boot)]))


def keeps(run, leg, dut, w, seq, secs, what):
    """A start that kept the supply, every group off: no request at all."""
    boot = dut.boot_count()
    w.run(secs)
    heard = bench_bus.sim_rx_seq() - seq
    run.metric(f"{leg}_frames_at_the_simulator", heard)
    run.check(f"{leg} no request reached the bus {what}",
              heard == 0, f"{heard} frame(s): {['%s %s' % f for f in sim_frames(seq)[:6]]}")
    run.check(f"{leg} no identity check ran, no poll counted",
              not w.said(IDENT, boot) and w.polls_ok == 0,
              f"{[ln[:100] for ln in w.said(IDENT, boot)]}, polls_ok {w.polls_ok}")


def known(run, leg, dut, w):
    """A group switched on behind a start that kept the supply: its row is
    polled, the car is not looked for again, and the unit says so once."""
    boot = dut.boot_count()
    n0 = len(w.boots.get(boot, []))
    seq = sim_mark()
    code, r = group_on(dut)
    run.check(f"{leg} POST /api/autopid/group switches the group on", code == 200, f"HTTP {code} {r}")
    got = w.run(30, lambda x: (x.polls_ok or 0) >= 5)
    frames = sim_frames(seq)
    run.check(f"{leg} its row is asked and answered",
              got and any(f[1].startswith("02010C") for f in frames),
              f"polls_ok {w.polls_ok}, {bench_bus.sim_rx_seq() - seq} frame(s) at the simulator, "
              f"the first: {['%s %s' % f for f in frames[:2]]}")
    run.check(f"{leg} and nothing else is asked: no request of first contact, no identity line",
              bool(frames) and not asks_who(frames) and not w.said(IDENT, boot, n0),
              f"its own: {asks_who(frames)[:3]}, {[ln[:100] for ln in w.said(IDENT, boot, n0)]}")
    said = w.said(ASSUMED, boot)
    run.check(f"{leg} the unit says once that the car is taken as the car on the plug",
              len(said) == 1 and said[0].startswith("I ("),
              str([ln[:140] for ln in said]) if said else "no line")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--psu", default="auto")
    ap.add_argument("--watch", type=int, default=100,
                    help="seconds from the boot in which no request may go out after a restart")
    ap.add_argument("--wake-watch", type=int, default=60,
                    help="the same after the wake from a sleep")
    ap.add_argument("--quiet", type=int, default=40,
                    help="seconds behind a power-on in which nothing may be asked while every group is off")
    args = ap.parse_args()

    run = pcbench.Run("CONTACT ONCE")
    dut = pcbench.Dut(args.dut, own_tags=OWN_TAGS)
    psu = open_psu(args.psu)
    v_found = psu.voltage_setpoint()
    st0 = dut.get("/api/status")
    boots = Boots(dut, st0)
    dut.as_found()
    found = {"autopid": dut.settings("autopid")}
    tables0 = dut.get("/api/autopid/config")
    view0 = dut.store_view()
    print(f"C0 as found: {st0.get('version')}, autopid enabled {found['autopid'].get('enabled')}, "
          f"{len(tables0.get('pids', []))} row(s) in {len(tables0.get('groups', []))} group(s), "
          f"the store's current car {(view0 or {}).get('current')!r}, supply {v_found:.2f} V")
    if not run.check("C0 the store has a current car (the bench car)",
                     bool(view0) and view0.get("current") not in (None, "", -1),
                     str((view0 or {}).get("current"))):
        psu.close()
        return run.verdict()

    try:
        # ---- C1: the issue's tables; a power-on is silent, a group switched on looks -----
        code, r = dut.api("/api/autopid/config", "PUT", tables(), timeout=30)
        if code != 200:
            raise pcbench.Bench(f"PUT /api/autopid/config: HTTP {code} {r}")
        need = {k: True for k in ("enabled", "custom_enabled") if found["autopid"].get(k) is not True}
        if need:
            dut.restart({"autopid": need})  # a power-on does not submit staged settings
        time.sleep(3)           # a request that was out is answered by now
        w = Watch(dut)
        seq = sim_mark()
        away, rec = power_on(dut, psu, w, boots, "the first power-on")
        looks(run, "C1", dut, w, seq, rec, away, args.quiet)

        # ---- C2: a restart keeps the car (the issue's case) --------------------------------
        group_off(dut)
        seq = sim_mark()
        dut.restart()
        rec = newest_record(dut)
        kept_supply(run, "C2", rec, "the boot is a planned restart that kept the supply")
        keeps(run, "C2", dut, w, seq, args.watch, f"in {args.watch} s from the boot")

        # ---- C3: a group switched on is polled, and nothing else is asked -------------------
        known(run, "C3", dut, w)

        # ---- C4: a wake from the unit's own sleep keeps the car -----------------------------
        seq, rec = sleep_and_wake(dut, psu, SLEEP_S)
        kept_supply(run, "C4", rec, "the boot behind the sleep kept the supply")
        run.check("C4 the unit slept and came back at its wake time",
                  rec.get("planned_reason") == "timer_wake", f"{rec.get('planned_reason')!r}")
        keeps(run, "C4", dut, w, seq, args.wake_watch,
              f"from the moment it slept until {args.wake_watch} s after the wake")
        known(run, "C4", dut, w)

        # ---- C5: the next power-on looks again ----------------------------------------------
        group_off(dut)
        seq = sim_mark()
        away, rec = power_on(dut, psu, w, boots, "the second power-on")
        looks(run, "C5", dut, w, seq, rec, away, args.quiet)
    finally:
        # ---- C6: restore --------------------------------------------------------------------
        try:
            if not psu.output_on():
                psu.output(True)
                time.sleep(20)
            code, r = dut.api("/api/autopid/config", "PUT", tables0, timeout=30)
            run.check("C6 the tables are back", code == 200 and dut.get("/api/autopid/config") == tables0,
                      f"HTTP {code}")
            dut.restart(found)
            time.sleep(25)      # this boot's first contact, with the car's own rows
            back = {"autopid": dut.settings("autopid")}
            run.check("C6 the settings are as found", back == found)
            view1 = dut.store_view()
            run.check("C6 the store is as found (each car on the protocol it had)",
                      view1 == view0, str(view1)[:300] if view1 != view0 else str(view1.get("current")))
            run.check("C6 the supply is as found",
                      psu.output_on() and abs(psu.voltage_setpoint() - v_found) < 0.05,
                      f"{psu.voltage_setpoint():.2f} V, found {v_found:.2f} V")
            boots.settle("behind the last power-on")
            run.check("no_unexpected_reset", not boots.bad and not dut.reset_notes,
                      "; ".join(boots.said + dut.reset_notes))
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("C6 restore", False, str(e))
        finally:
            psu.close()

    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"CONTACT ONCE FAIL: {e}")
        sys.exit(1)
