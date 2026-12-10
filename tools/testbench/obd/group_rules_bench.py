#!/usr/bin/env python3
"""A group held by a rule, and the car's-bus filters read by the CAN interface  ->  GROUP RULES PASS / FAIL   (2026-12-11)

Two things that came out of components pull request 21 (overkillthemighty)
and were built on their own (the pull request itself was not merged):

  - a while rule may wait before its undo (`hold_s`) and ignore a value that
    got old (`fresh_s`), so a group of the tables polls only while the car
    says it is on (GitHub issue #1048). With every group switched off
    nothing is asked of the car, no periodic fault code scan either;
  - with `filters_via_can` on, the CAN filters of the car's own bus are read
    by WiCAN's CAN interface, which hears the bus all the time, so a frame a
    car sends once is not missed between two windows of the OBD chip (GitHub
    issue #1109).

The car's value is a frame the PC's PCAN sends on the unit's bus (0x4B0,
its first byte the "power mode"), read by a CAN filter. The same PCAN
channel listens for what the unit asks of the car (0x7DF and 0x7E0 to
0x7E7), which is how the silence is judged.

Legs:
  r0  preflight: the unit, the tables and the settings saved
  r1  the rule of issue 1048: the group `bq_drv` off at start, a while rule
      on the filter's value with `hold_s` 4 and `fresh_s` 6 (one restart).
      Power mode 1: the rule is active, the group on, its PID read
  r2  the bus goes quiet with 1 as the last value: the rule waits (the
      rules listing shows `undo_in_s`), then lets go between 8 and 16 s
      after the last frame; the group is off
  r3  the same value comes back: the group is on again within 12 s
  r4  the value says off (0): the group goes off after the hold; on (1): on
  r5  new tables while the rule is active (the same ones, applied again):
      the group is switched on again within 8 s
  r6  for comparison, no verdict: ten frames sent once each, read through
      the OBD chip's windows (how many reached the filter is a metric)
  h1  the feed (one restart: `filters_via_can` on, the CAN interface on in
      listen-only mode, the periodic fault code scan at 1 minute, the group
      off at start, a rule that switches it on with the frame): the CAN
      interface has taken the filter
  h2  silence: for 80 s after the restart, past the minute at which a
      periodic scan is due, the unit asks the car nothing
  h3  ONE frame: the filter has its value, the rule switches the group on,
      the unit asks the car, and the fault code scan that was due comes
  h4  ten frames sent once each while the chip polls: all ten reach the
      filter
  h5  the feed follows Automate (one restart, Automate off): the CAN
      interface feeds nothing while frames go by
  z   restore: the tables and the settings as found, no E line of the own
      tags, the poller's stack headroom, the heap floor, only the planned
      restarts

usage: group_rules_bench.py [--dut localhost:18081] [--pcan PCAN_USBBUS1]
                            [--only r,h] [--out DIR]
Needs: the main firmware on the unit on the bench AP, ECU sim v2 as the car,
the PCAN on the unit's bus at 500 kbit/s. About 4 min, four planned restarts.
"""
import argparse
import json
import os
import sys
import threading
import time

import can

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import bench_bus  # noqa: E402
import pcbench    # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
OWN_TAGS = ("autopid", "event_manager", "obd_chip")
BITRATE = 500000
PWR_ID = 0x4B0
HOLD_S, FRESH_S = 4, 6
SILENCE_S = 80
RULE = {"name": "bq_drive", "on": "autopid.param", "match": {"param": "BQ_PWR"},
        "when": [{"value": "${autopid.BQ_PWR}", "op": ">=", "val": 1}],
        "do": "autopid.group", "with": {"group": "bq_drv", "enabled": True},
        "undo": True, "hold_s": HOLD_S, "fresh_s": FRESH_S}
# issue 1109's own rule: the car announces its wake once, polling starts
WAKE_RULE = {"name": "bq_wake", "on": "autopid.param", "match": {"param": "BQ_PWR"},
             "do": "autopid.group", "with": {"group": "bq_drv", "enabled": True},
             "cooldown_ms": 10000}


def table():
    """One PID in a group that is off at start, and the filter of the car's
    "power mode" in a group that is always on."""
    return {"groups": [{"name": "default", "enabled_default": True, "period_ms": 1000},
                       {"name": "bq_drv", "enabled_default": False, "period_ms": 1000}],
            "pids": [{"name": "EngineRPM", "type": "std", "cmd": "010C", "group": "bq_drv",
                      "parameters": [{"name": "EngineRPM", "expression": "[B3:B4]/4",
                                      "unit": "rpm"}]}],
            "filters": [{"name": "Power mode", "frame_id": PWR_ID, "monitor_ms": 300,
                         "period_ms": 1000, "group": "default",
                         "parameters": [{"name": "BQ_PWR", "expression": "B0"}]}]}


class Car(threading.Thread):
    """The PC's side of the unit's bus: the power mode frame every 200 ms
    while `mode` is not None, one frame on demand, and a record of what the
    unit asked of the car (the services of its 0x7DF frames, and frames to
    0x7E0..0x7E7), each with the time it was seen."""

    def __init__(self, channel):
        super().__init__(daemon=True)
        self.bus = can.Bus(interface="pcan", channel=channel, bitrate=BITRATE)
        self.mode = None
        self.sent = 0
        self.errors = 0
        self.asked = []            # (time, id, service byte)
        self.lock = threading.Lock()
        self.halt = threading.Event()

    def _send(self, value):
        try:
            self.bus.send(can.Message(arbitration_id=PWR_ID, data=bytes([value, 0, 0, 0]),
                                      is_extended_id=False), timeout=0.05)
            self.sent += 1
        except can.CanError:
            self.errors += 1

    def once(self, value):
        with self.lock:
            self._send(value)

    def run(self):
        while not self.halt.is_set():
            if self.mode is not None:
                with self.lock:
                    self._send(self.mode)
            t_end = time.time() + 0.2
            while time.time() < t_end:
                m = self.bus.recv(0.02)
                if m is None or m.is_error_frame or m.is_extended_id:
                    continue
                if m.arbitration_id == 0x7DF or 0x7E0 <= m.arbitration_id <= 0x7E7:
                    svc = m.data[1] if len(m.data) > 1 else -1
                    self.asked.append((time.time(), m.arbitration_id, svc))

    def asked_since(self, t0, service=None):
        return [x for x in list(self.asked)
                if x[0] >= t0 and (service is None or x[2] == service)]

    def stop(self):
        self.halt.set()
        self.join(2)
        self.bus.shutdown()


def channel_on_dut_bus(channel, dut):
    try:
        bus = can.Bus(interface="pcan", channel=channel, bitrate=BITRATE,
                      state=can.BusState.PASSIVE)
    except Exception as e:  # noqa: BLE001
        return False, "cannot open: %s" % e
    seen = set()
    try:
        threading.Thread(target=lambda: dut.api("/api/autopid/test", "POST",
                                                {"cmd": "0100", "type": "std"},
                                                timeout=25), daemon=True).start()
        t_end = time.time() + 8
        while time.time() < t_end:
            m = bus.recv(0.2)
            if m is not None and not m.is_error_frame:
                seen.add(m.arbitration_id)
            if 0x7DF in seen and any(0x7E8 <= i <= 0x7EF for i in seen):
                break
    finally:
        bus.shutdown()
    return 0x7DF in seen and any(0x7E8 <= i <= 0x7EF for i in seen), \
        "ids " + " ".join("%X" % i for i in sorted(seen)[:10])


def the_car(run, dut, a, state, leg):
    """The PCAN channel that is on the unit's bus (the two plugs get
    swapped), opened once for the whole run."""
    if state["car"] is not None:
        return state["car"]
    other = "PCAN_USBBUS2" if a.pcan.endswith("1") else "PCAN_USBBUS1"
    pcan = a.pcan
    ok, heard = channel_on_dut_bus(pcan, dut)
    if not ok:
        time.sleep(2)
        ok2, heard2 = channel_on_dut_bus(other, dut)
        if ok2:
            pcan, ok, heard = other, True, heard2 + " (the plugs are swapped)"
    if not run.check(leg + "_pcan_channel_on_the_units_bus", ok, "%s: %s" % (pcan, heard)):
        raise pcbench.Bench("no PCAN channel hears the unit ask the car")
    state["car"] = Car(pcan)
    state["car"].start()
    return state["car"]


def ap(dut):
    code, a = dut.api("/api/autopid", timeout=8)
    return a if code == 200 and isinstance(a, dict) else {}


def group_on(dut, name="bq_drv"):
    for g in ap(dut).get("groups", []):
        if g.get("name") == name:
            return g.get("enabled")
    return None


def param(dut, name):
    for p in ap(dut).get("params", []):
        if p.get("name") == name:
            return p
    return {}


def rule(dut, name="bq_drive"):
    code, r = dut.api("/api/events/rules", timeout=8)
    for x in (r if code == 200 and isinstance(r, list) else []):
        if x.get("name") == name:
            return x
    return {}


def wait_for(fn, secs, gap=0.5):
    t0 = time.time()
    while True:
        v = fn()
        if v or time.time() - t0 >= secs:
            return bool(v), time.time() - t0
        time.sleep(gap)


def feed(dut):
    return (ap(dut).get("stats") or {}).get("filters_via_can") or {}


def chip_ready(dut):
    code, oc = dut.api("/api/obd_chip", timeout=4)
    return code == 200 and isinstance(oc, dict) and oc.get("ready") is True


def sent_once(car, dut, first):
    """Ten frames sent once each, 1.5 s apart, each with a value of its
    own: how many reached the filter."""
    caught = 0
    for v in range(first, first + 10):
        car.once(v)
        ok, _ = wait_for(lambda: param(dut, "BQ_PWR").get("value") == v, 1.3, gap=0.15)
        caught += 1 if ok else 0
        time.sleep(0.2)
    return caught


def rules_legs(run, dut, a, state):
    print("r1 the rule of the issue: a group that polls only while the car is on", flush=True)
    code, body = dut.api("/api/autopid/config", "PUT", table())
    run.check("r1_table_accepted", code == 200, "%s %s" % (code, str(body)[:100]))
    dut.restart({"autopid": {"enabled": True, "std_enabled": True, "custom_enabled": True,
                             "specific_enabled": True, "filters_via_can": False,
                             "dtc_scan_period_min": 0},
                 "event_manager": {"rules": [RULE]}})
    wait_for(lambda: chip_ready(dut), 60)
    car = the_car(run, dut, a, state, "r1")
    run.check("r1_group_off_at_start", group_on(dut) is False, str(group_on(dut)))
    run.check("r1_rule_listed_not_active", rule(dut).get("active") is False
              and rule(dut).get("undo_in_s") == -1, json.dumps(rule(dut)))

    car.mode = 1
    ok, secs = wait_for(lambda: group_on(dut) is True, 20)
    run.check("r1_car_on_the_group_is_switched_on", ok and rule(dut).get("active") is True,
              "after %.1f s, rule %s" % (secs, json.dumps(rule(dut))))
    ok, secs = wait_for(lambda: param(dut, "EngineRPM").get("value") is not None, 15)
    run.check("r1_its_pid_is_read", ok, "EngineRPM %s after %.1f s" % (
        param(dut, "EngineRPM").get("value"), secs))

    print("r2 the bus goes quiet with 1 as the last value", flush=True)
    car.mode = None
    t_quiet = time.time()
    seen_hold = None
    t_off = None
    while time.time() - t_quiet < FRESH_S + HOLD_S + 12:
        r = rule(dut)
        if isinstance(r.get("undo_in_s"), (int, float)) and r["undo_in_s"] >= 0 and r.get("active"):
            seen_hold = r["undo_in_s"] if seen_hold is None else seen_hold
        if group_on(dut) is False:
            t_off = time.time() - t_quiet
            break
        time.sleep(0.5)
    run.check("r2_the_hold_shows_in_the_rules_listing", seen_hold is not None,
              "undo_in_s %s" % seen_hold)
    run.check("r2_let_go_after_fresh_s_and_hold_s",
              t_off is not None and FRESH_S + HOLD_S - 2 <= t_off <= FRESH_S + HOLD_S + 6,
              "the group off %s s after the last frame (fresh_s %d + hold_s %d)" % (
                  None if t_off is None else round(t_off, 1), FRESH_S, HOLD_S))
    run.check("r2_rule_not_active", rule(dut).get("active") is False, json.dumps(rule(dut)))

    print("r3 the same value comes back", flush=True)
    time.sleep(3)
    car.mode = 1
    ok, secs = wait_for(lambda: group_on(dut) is True, 12)
    run.check("r3_same_value_back_the_group_is_on_again", ok,
              "after %.1f s, rule %s" % (secs, json.dumps(rule(dut))))
    run.metric("r3_group_back_on_after_s", round(secs, 1), "s")

    print("r4 the value says off, then on", flush=True)
    car.mode = 0
    ok, secs = wait_for(lambda: group_on(dut) is False, HOLD_S + 10)
    run.check("r4_off_after_the_hold", ok and HOLD_S - 1.5 <= secs <= HOLD_S + 6,
              "off after %.1f s (hold_s %d)" % (secs, HOLD_S))
    time.sleep(2)
    car.mode = 1
    ok, secs = wait_for(lambda: group_on(dut) is True, 10)
    run.check("r4_on_with_the_value", ok, "after %.1f s" % secs)

    print("r5 new tables while the rule is active", flush=True)
    code, body = dut.api("/api/autopid/config", "PUT", table())
    time.sleep(0.3)
    first = group_on(dut)
    ok, secs = wait_for(lambda: group_on(dut) is True, 8)
    run.check("r5_group_switched_on_again_after_new_tables", code == 200 and ok,
              "PUT %s, the group read %s right after it, on after %.1f s" % (code, first, secs))
    car.mode = None

    print("r6 for comparison: ten frames sent once each, through the chip's windows", flush=True)
    time.sleep(1.5)
    caught = sent_once(car, dut, 20)
    run.metric("r6_sent_once_caught_through_the_chips_windows", caught, "of 10")
    print("   %d of 10 reached the filter" % caught, flush=True)


def feed_legs(run, dut, a, state):
    print("h1 the car's-bus filter read by the CAN interface", flush=True)
    code, body = dut.api("/api/autopid/config", "PUT", table())
    run.check("h1_table_accepted", code == 200, "%s %s" % (code, str(body)[:100]))
    dut.restart({"autopid": {"enabled": True, "std_enabled": True, "custom_enabled": True,
                             "specific_enabled": True, "filters_via_can": True,
                             "dtc_enabled": True, "dtc_scan_period_min": 1},
                 "can_manager": {"enabled": True, "baud": "500", "silent": True},
                 "event_manager": {"rules": [WAKE_RULE]}})
    t_up = time.time()
    wait_for(lambda: chip_ready(dut), 60)
    ok, secs = wait_for(lambda: feed(dut).get("active") is True, 20)
    run.check("h1_the_can_interface_has_taken_the_filter", ok,
              "after %.1f s: %s" % (secs, json.dumps(feed(dut))))
    car = the_car(run, dut, a, state, "h1")
    run.check("h1_group_off_at_start", group_on(dut) is False, str(group_on(dut)))

    print("h2 silence: nothing is asked of the car while every group is off (%d s)"
          % SILENCE_S, flush=True)
    time.sleep(1.0)                 # the channel search's own request is over
    t_quiet = time.time()
    while time.time() - t_up < SILENCE_S:
        time.sleep(1)
    asked = car.asked_since(t_quiet)
    run.check("h2_nothing_asked_of_the_car_with_every_group_off", len(asked) == 0,
              "%d frames from the unit in %.0f s, the first %s" % (
                  len(asked), time.time() - t_quiet,
                  ["%.1f s: %X svc %02X" % (x[0] - t_quiet, x[1], x[2] & 0xFF)
                   for x in asked[:4]]))
    run.check("h2_no_value_and_the_group_still_off",
              param(dut, "BQ_PWR").get("value") is None and group_on(dut) is False,
              "BQ_PWR %s, group %s" % (param(dut, "BQ_PWR").get("value"), group_on(dut)))

    print("h3 ONE frame", flush=True)
    before = feed(dut)
    t_one = time.time()
    car.once(1)
    ok, secs = wait_for(lambda: param(dut, "BQ_PWR").get("value") == 1, 3, gap=0.15)
    run.check("h3_one_frame_reaches_the_filter", ok, "after %.2f s: %s" % (
        secs, param(dut, "BQ_PWR").get("value")))
    ok, secs = wait_for(lambda: group_on(dut) is True, 4, gap=0.2)
    run.check("h3_the_rule_switches_the_group_on", ok, "%.1f s after the frame" % (
        time.time() - t_one))
    run.metric("h3_group_on_after_the_frame_s", round(time.time() - t_one, 1), "s")
    now = feed(dut)
    run.check("h3_counted", now.get("frames", 0) > before.get("frames", 0)
              and now.get("fed", 0) > before.get("fed", 0)
              and now.get("published", 0) > before.get("published", 0),
              "before %s, now %s" % (json.dumps(before), json.dumps(now)))
    ok, secs = wait_for(lambda: len(car.asked_since(t_one, 0x01)) > 0, 10)
    run.check("h3_the_unit_asks_the_car_now", ok, "its first request %.1f s after the frame" % secs)
    ok, secs = wait_for(lambda: len(car.asked_since(t_one, 0x03)) > 0, 30)
    run.check("h3_the_fault_code_scan_that_was_due_comes", ok,
              "service 03 on the bus %.1f s after the frame" % secs)

    print("h4 ten frames sent once each, while the chip polls", flush=True)
    wait_for(lambda: param(dut, "EngineRPM").get("value") is not None, 15)
    caught = sent_once(car, dut, 40)
    run.check("h4_all_ten_reach_the_filter", caught == 10, "%d of 10" % caught)
    run.metric("h4_sent_once_caught_by_the_can_interface", caught, "of 10")
    drops = {k: v for k, v in feed(dut).items() if k.startswith("drops")}
    run.check("h4_no_frame_dropped", all(v == 0 for v in drops.values()), json.dumps(drops))

    print("h5 the feed follows Automate", flush=True)
    dut.restart({"autopid": {"enabled": False}})
    time.sleep(6)
    car.mode = 5
    time.sleep(5)
    car.mode = None
    f = feed(dut)
    run.check("h5_automate_off_nothing_is_fed", f.get("active") is False
              and f.get("frames", 0) == 0 and f.get("published", 0) == 0, json.dumps(f))


def main():
    ap_ = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap_.add_argument("--dut", default="localhost:18081")
    ap_.add_argument("--pcan", default=bench_bus.PCAN_DUT_BUS)
    ap_.add_argument("--only", default="", help="r, h or both (comma list)")
    ap_.add_argument("--out", default="")
    a = ap_.parse_args()
    only = [x.strip() for x in a.only.split(",") if x.strip()]
    out = a.out or os.path.join(REPO, "test-reports", "logs",
                                "group_rules_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out, exist_ok=True)
    print("GROUP RULES bench: dut=%s pcan=%s out=%s" % (a.dut, a.pcan, out), flush=True)

    run = pcbench.Run("GROUP RULES")
    dut = pcbench.Dut(a.dut, own_tags=OWN_TAGS, tasks=("autopid",))
    found = {}
    saved_cfg = None
    st0 = None
    state = {"car": None}
    exit_code = 1
    try:
        print("r0 preflight", flush=True)
        info = dut.get("/api/info")
        st0 = dut.get("/api/status")
        dut.as_found()
        print("DUT %s %s" % (info.get("device_id"), info.get("fw_version")), flush=True)
        for name in ("autopid", "event_manager", "can_manager"):
            found[name] = dut.settings(name)
        saved_cfg = dut.get("/api/autopid/config")
        for name, obj in (("saved_config.json", saved_cfg), ("saved_settings.json", found)):
            with open(os.path.join(out, name), "w") as f:
                json.dump(obj, f)
        if not run.check("r0_the_build_knows_the_feed",
                         "filters_via_can" in found["autopid"],
                         "autopid has filters_via_can: %s" % (
                             "filters_via_can" in found["autopid"])):
            raise pcbench.Bench("a build from before 2026-12-11")
        if not only or "r" in only:
            rules_legs(run, dut, a, state)
        if not only or "h" in only:
            feed_legs(run, dut, a, state)
        exit_code = 0
    except pcbench.Bench as e:
        print("BENCH: %s" % e, flush=True)
        exit_code = 2
    finally:
        print("z restore", flush=True)
        try:
            if state["car"] is not None:
                state["car"].stop()
                run.check("z_frames_sent_without_error", state["car"].errors == 0,
                          "sent %d, errors %d" % (state["car"].sent, state["car"].errors))
            if saved_cfg is not None:
                code, body = dut.api("/api/autopid/config", "PUT", saved_cfg)
                run.check("z_tables_as_found", code == 200 and
                          dut.get("/api/autopid/config") == saved_cfg, "%s" % code)
            if found:
                if any(dut.settings(n) != v for n, v in found.items()):
                    dut.restart(found)
                    time.sleep(8)
                now = {n: dut.settings(n) for n in found}
                run.check("z_settings_as_found", now == found,
                          "" if now == found else json.dumps(now)[:300])
            if st0 is not None:
                dut.reset_check(run, st0)
                dut.passing_checks(run)
        except pcbench.Bench as e:
            print("BENCH: %s" % e, flush=True)
            exit_code = 2
    if exit_code == 2:
        run.verdict()
        print("GROUP RULES FAIL: bench", flush=True)
        return 2
    return run.verdict(partial=("legs: " + " ".join(only)) if only else "")


if __name__ == "__main__":
    sys.exit(main())
