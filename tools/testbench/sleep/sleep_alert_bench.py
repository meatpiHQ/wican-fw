#!/usr/bin/env python3
"""The battery alerts (2026-12-10): the bench.

Ali, 2026-12-10: a user wants to hear that the car's battery is low, through
Home Assistant or MQTT, and wants to be told when the battery protection
acts (the unit goes to sleep under 11.9 V whatever the settings say). Asleep
the unit has no network: an alert needs a wake, and a wake costs battery. So
the switch "Warn me when the battery is low" is off by default, a wake to
send lasts seconds, and under the floor there is one wake and then silence.

The claims:

  - awake, a minute under the level (`batt_alert_mv`): one message
    `battery_low` on `<prefix>/events`, and Home Assistant's push says
    `battery_low` within seconds (not at the next interval). Once per fall:
    nothing more while the battery stays there, again after it was 0.3 V
    above the level;
  - asleep the same fall wakes the unit for a short wake: it joins the
    network, hands the warning to the broker and to Home Assistant, and
    sleeps again within the limit (45 s), without a countdown;
  - under the floor (11.9 V for 5 minutes) asleep: the protection's note is
    written, ONE short wake hands out `battery_protect`, then nothing wakes
    the unit until the battery is back;
  - a wake that cannot deliver (no broker answer, no Home Assistant) lasts
    the limit; the warning is kept and goes out at the next wake allowed
    (`wake_gap_min` later), with the reading and the time of when it
    happened;
  - with the switch off nothing wakes the unit; the protection's note is
    written all the same and its notice goes out late, at the next wake,
    marked `recovered`.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP through an ssh
tunnel, `--dut localhost:18081`; test.ps1 opens it), the unit on the
simulator's supply, its MQTT on the Pi's broker. Home Assistant is this
bench's stand-in on the Pi (wake_rig.py). No car, no PCAN. What the unit does
asleep is read from the outside: the supply's current, the broker, the
stand-in.

Legs:
  P   as found; the settings staged (one restart): the switch on, the level
      at 12.5 V, a 1 min sleep delay, 5 min between two wakes, the pushes to
      the stand-in with the default interval of 60 s
  A   awake under the level (a keep-awake holds the sleep delay)
  B   asleep under the level, then C under the floor, then the wake by
      voltage and what the unit says about it (the note, the history)
  D   a delivery that fails: the stand-in down and the broker frozen for the
      first wake, both back for the second
  E   the switch off: no wake under the level, none under the floor; the
      note and the late notice
  R   restore: the supply, the settings (one restart); no reset of its own,
      no E line of the sleep manager, the rules, the pushes or MQTT

  python tools/testbench/sleep/sleep_alert_bench.py [--dut localhost:18081]
         [--pi rpi001] [--only A,BC]

About 45 minutes. Prints `SLEEP ALERT PASS`.
"""
import argparse
import calendar
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbench  # noqa: E402
from bench_psu import open_psu  # noqa: E402
import wake_rig as wr  # noqa: E402

OWN_TAGS = ("sleep_manager", "event_manager", "ha_webhooks", "mqtt_manager")
V_REST = wr.V_REST          # under the sleep voltage (13.1 V), above the level and its re-arm
V_LOW = 12.2                # under the level
V_FLOOR = 11.7              # under the protection's 11.9 V
LEVEL_MV = 12500
GAP_MIN = 5                 # wake_gap_min, its lowest
HOLD_S = 60                 # SM_ALERT_HOLD_MS
FLOOR_S = 300               # SM_CRITICAL_DELAY_MS
SHORT_MAX_S, ENTRY_S = wr.SHORT_MAX_S, wr.ENTRY_S
V_TOL = 0.25                # the unit's reading against the supply's setpoint (the harness)


def alerts(col, t0, name, t1=None):
    """the alert messages `name` on <prefix>/events since t0: [(t, dict)]"""
    out = []
    for t, _tp, p in col.since(t0, "/events", t1):
        try:
            d = json.loads(p)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("event") == name:
            out.append((t, d))
    return out


def status_words(col, t0, t1=None):
    out = []
    for _t, _tp, p in col.since(t0, "/status", t1):
        try:
            out.append(str(json.loads(p).get("status")))
        except (ValueError, AttributeError):
            out.append("?")
    return out


def ts_epoch(msg):
    try:
        return calendar.timegm(time.strptime(msg.get("ts", ""), "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return 0


def freeze_broker(host, secs):
    """mosquitto on the Pi stopped for @p secs: its sockets stay open, it
    answers nothing. The shell that freezes it thaws it, so a bench that dies
    here leaves no frozen broker. None when it could not be frozen."""
    p = subprocess.Popen(
        wr.SSH + [host, "pid=$(pidof mosquitto) && sudo -n kill -STOP $pid && echo FROZEN && sleep %d; "
                        "sudo -n kill -CONT $pid; echo THAWED" % secs],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace")
    if p.stdout.readline().strip() == "FROZEN":
        return p
    p.wait()
    return None



def leg_a(rig):
    run, dut, cur, col, recv = rig.run, rig.dut, rig.cur, rig.col, rig.recv
    print(f"== A: awake, {V_LOW} V (the level is {LEVEL_MV / 1000} V)", flush=True)
    rig.awake()
    code, r = dut.api("/api/sleep/keep_awake", "POST", {"seconds": 600, "by": "sleepalert"})
    run.check("A0 a keep-awake holds the sleep delay for the leg", code == 200, f"HTTP {code} {r}")
    t0 = time.time()
    cur.set_voltage(V_LOW)
    got = wr.wait_for(lambda: alerts(col, t0, "battery_low"), HOLD_S + 30)
    dt = got[0][0] - t0 if got else -1
    m = got[0][1] if got else {}
    run.check("A1 a minute under the level: `battery_low` on <prefix>/events",
              len(got) == 1 and HOLD_S - 8 <= dt <= HOLD_S + 20, f"{len(got)} message(s), {dt:.0f} s after the step")
    run.check("A2 it carries the reading, the level and the time",
              abs(m.get("voltage", 0) - V_LOW) <= V_TOL and abs(m.get("level", 0) - LEVEL_MV / 1000) < 0.01
              and abs(ts_epoch(m) - time.time()) < 180 and "recovered" not in m, json.dumps(m))
    t_msg = got[0][0] if got else t0
    push = wr.wait_for(lambda: [p for p in recv.pushes(t_msg - 10) if p["status"].get("battery_low") is True], 25, 2)
    run.check("A3 Home Assistant's push says `battery_low` within seconds, not at the next interval of 60 s",
              bool(push) and push[0]["t"] - t_msg <= 20,
              f"{push[0]['t'] - t_msg:.0f} s after the message" if push else "no such push in 25 s")
    ps = push[0]["status"] if push else {}
    run.check("A3b the same push carries the record of that warning (its reading and its time)",
              abs(ps.get("battery_low_last_v", 0) - V_LOW) <= V_TOL
              and abs(ps.get("battery_low_last_time", 0) - time.time()) < 180,
              str({k: ps.get(k) for k in ("battery_low_last_v", "battery_low_last_time")}))
    sl = dut.get("/api/sleep")
    last = sl.get("battery_low_last") or {}
    run.check("A4 /api/sleep says the warning stands, at its level, with the record of it",
              sl.get("battery_low") is True and abs(sl.get("battery_low_v", 0) - LEVEL_MV / 1000) < 0.01
              and sl.get("short_wake") is False and abs(last.get("volts", 0) - V_LOW) <= V_TOL
              and abs(last.get("time", 0) - time.time()) < 180,
              str({k: sl.get(k) for k in ("battery_low", "battery_low_v", "battery_low_last", "short_wake",
                                           "state")}))
    time.sleep(HOLD_S + 15)
    run.check("A5 once per fall: nothing more while the battery stays there",
              len(alerts(col, t0, "battery_low")) == 1, f"{len(alerts(col, t0, 'battery_low'))} message(s)")
    cur.set_voltage(V_REST)
    back = wr.wait_for(lambda: dut.get("/api/sleep").get("battery_low") is False, 15)
    run.check("A6 0.3 V above the level the warning is over", bool(back), str(dut.get("/api/sleep").get("battery_low")))
    kept = dut.get("/api/sleep").get("battery_low_last") or {}
    run.check("A6b and its record stays (the reading and the time of the warning)",
              abs(kept.get("volts", 0) - V_LOW) <= V_TOL and kept.get("time") == last.get("time"), str(kept))
    t1 = time.time()
    cur.set_voltage(V_LOW)
    again = wr.wait_for(lambda: alerts(col, t1, "battery_low"), HOLD_S + 30)
    run.check("A7 the next fall is told again", len(again) == 1, f"{len(again)} message(s)")
    # The sleep delay ran out long ago under the lease: ending the lease while the unit still reads the
    # low battery is a sleep at once (and a wake by voltage a moment later). The battery first.
    cur.set_voltage(wr.V_AWAKE)
    normal = wr.wait_for(lambda: dut.get("/api/sleep").get("state") == "normal", 20)
    code, r = dut.api("/api/sleep/keep_awake", "DELETE")
    run.check("A8 the keep-awake ends on a battery that is back, and the unit stays up",
              code == 200 and bool(normal), f"HTTP {code}, state normal: {bool(normal)}")
    time.sleep(5)


def leg_bc(rig, c0, seq0):
    run, dut, cur, col, recv = rig.run, rig.dut, rig.cur, rig.col, rig.recv
    print(f"== B: asleep, then {V_LOW} V", flush=True)
    rig.awake()
    rig.to_sleep()
    t0 = time.time()
    cur.set_voltage(V_LOW)
    rings = {}
    sp = rig.short_wake(t0, HOLD_S + 45, "the wake for the warning", ring=True)
    rings["B"] = rig.wake_ring
    run.check("B1 asleep, a minute under the level: the unit wakes by itself",
              sp is not None and HOLD_S - 10 <= sp[0] - t0 <= HOLD_S + 35,
              f"{sp[0] - t0:.0f} s after the step" if sp else "no wake")
    if sp is None:
        raise pcbench.Bench("no wake for the low-battery warning: the legs behind it cannot run")
    run.check(f"B2 and sleeps again within the limit ({SHORT_MAX_S} s and the entry)",
              sp[1] is not None and sp[1] - sp[0] <= SHORT_MAX_S + ENTRY_S,
              f"awake {sp[1] - sp[0]:.0f} s" if sp[1] else "still awake")
    t_end = (sp[1] or time.time()) + 8
    got = alerts(col, t0, "battery_low")
    m = got[0][1] if got else {}
    run.check("B3 the broker has the warning, once, with the reading of the fall",
              len(got) == 1 and abs(m.get("voltage", 0) - V_LOW) <= V_TOL and ts_epoch(m) > 0, json.dumps(m))
    words = status_words(col, sp[0], t_end)
    run.check("B4 the status topic: `online` for the wake, `offline` again behind it",
              words[:1] == ["online"] and words[-1:] == ["offline"], str(words))
    pushes = recv.pushes(sp[0], t_end)
    told = [p for p in pushes if p["status"].get("battery_low") is True and p["status"].get("short_wake") is True]
    run.check("B5 Home Assistant's push says `battery_low` and `short_wake`", bool(told),
              str([p["status"] for p in pushes])[:300])
    run.check("B6 its last push says the unit sleeps again",
              bool(pushes) and pushes[-1]["status"].get("sleep_state") == "sleeping",
              str(pushes[-1]["status"]) if pushes else "no push")
    spans = rig.quiet(t0, 90)
    run.check("B7 no second wake for the same fall", len(spans) == 1, f"{len(spans)} wake(s)")

    print(f"== C: asleep, then {V_FLOOR} V (the floor is 11.9 V, for {FLOOR_S} s)", flush=True)
    t1 = time.time()
    cur.set_voltage(V_FLOOR)
    sp = rig.short_wake(t1, FLOOR_S + 60, "the wake for the protection's notice", ring=True)
    rings["C"] = rig.wake_ring
    run.check("C1 nothing wakes the unit under the floor until the protection's time, then one wake",
              sp is not None and FLOOR_S - 15 <= sp[0] - t1 <= FLOOR_S + 45,
              f"{sp[0] - t1:.0f} s after the step" if sp else "no wake")
    if sp is not None:
        run.check("C2 and sleeps again within the limit",
                  sp[1] is not None and sp[1] - sp[0] <= SHORT_MAX_S + ENTRY_S,
                  f"awake {sp[1] - sp[0]:.0f} s" if sp[1] else "still awake")
        t_end = (sp[1] or time.time()) + 8
        got = alerts(col, t1, "battery_protect")
        m = got[0][1] if got else {}
        run.check("C3 the broker has `battery_protect`, once, with the reading and the floor",
                  len(got) == 1 and abs(m.get("voltage", 0) - V_FLOOR) <= V_TOL
                  and abs(m.get("level", 0) - 11.9) < 0.01 and ts_epoch(m) > 0, json.dumps(m))
        run.check("C4 and no second `battery_low` (told for this fall already)",
                  not alerts(col, t1, "battery_low"), str(alerts(col, t1, "battery_low")))
        pushes = recv.pushes(sp[0], t_end)
        told = [p for p in pushes if p["status"].get("battery_protect") is True]
        run.check("C5 Home Assistant's push says `battery_protect` with the reading",
                  bool(told) and abs(told[0]["status"].get("battery_protect_v", 0) - V_FLOOR) <= V_TOL,
                  str([p["status"] for p in pushes])[:300])
    spans = rig.quiet(t1, 150)
    run.check("C6 then silence: no further wake under the floor", len(spans) == (1 if sp else 0),
              f"{len(spans)} wake(s) in {time.time() - t1:.0f} s")

    t2 = time.time()
    rec = rig.back_by_voltage()
    run.check("C7 the battery back above the wake voltage wakes it for good",
              rec.get("planned_reason") == "power_wake",
              str({k: rec.get(k) for k in ("planned", "planned_reason", "source")}))
    sl = dut.get("/api/sleep")
    pr = sl.get("protect") or {}
    run.check("C8 the protection's note: closed now, counted once, with the reading and the time",
              pr.get("active") is False and pr.get("count") == c0 + 1 and abs(pr.get("volts", 0) - V_FLOOR) <= V_TOL
              and abs(pr.get("time", 0) - (t1 + FLOOR_S)) < 240 and sl.get("battery_low") is False, str(pr))
    aw = wr.alert_wakes(dut, seq0)
    run.check("C9 the restart history names both short wakes `alert_wake`", len(aw) == 2,
              str([(r.get("seq"), r.get("planned_reason")) for r in dut.get("/api/restart/history").get("records", [])]))
    # the lines the unit wrote asleep were read from its ring during each wake (rings["B"], rings["C"]):
    # by now they are two boots old and the ring of 16 KB has rolled past them
    ring = "\n".join(dut.ring_lines())
    said = {"B: battery low ... while asleep": "while asleep" in rings["B"] and "battery low:" in rings["B"],
            "B: a short wake to send, asked by battery": "a short wake to send, asked by battery" in rings["B"],
            "C: battery protection ... while asleep": "battery protection:" in rings["C"],
            "C: the one wake under the floor": "the one wake under the floor" in rings["C"],
            "C: short wake 2 of this sleep": "short wake 2 of this sleep" in rings["C"],
            "after: short wake over ... (all sent)": "short wake over after" in ring and "all sent" in ring}
    run.check("C10 the log says what happened: the fall, the protection, the wakes, their end",
              all(said.values()), str([k for k, v in said.items() if not v] or "every line"))
    push = wr.wait_for(lambda: [p for p in recv.pushes(t2) if p["status"].get("battery_protect") is False], 90, 3)
    run.check("C11 Home Assistant hears that the protection is over", bool(push),
              str([p["status"] for p in recv.pushes(t2)])[:200])


def leg_d(rig):
    run, dut, cur, recv = rig.run, rig.dut, rig.cur, rig.recv
    print("== D: a delivery that fails (the stand-in down, the broker frozen)", flush=True)
    rig.awake()
    rig.to_sleep()
    recv.down()
    fr = freeze_broker(rig.pi, 175)
    if fr is None:
        recv.start(fresh=False)
        rig.back_by_voltage()
        run.check("D the broker could be frozen (sudo -n on the Pi)", False, "leg not run")
        return
    t0 = time.time()
    cur.set_voltage(V_LOW)
    sp1 = rig.short_wake(t0, HOLD_S + 45, "the wake that cannot deliver")
    run.check("D1 a wake that cannot deliver lasts the limit, then the unit sleeps again",
              sp1 is not None and sp1[1] is not None and SHORT_MAX_S - 8 <= sp1[1] - sp1[0] <= SHORT_MAX_S + ENTRY_S,
              f"awake {sp1[1] - sp1[0]:.0f} s" if sp1 and sp1[1] else str(sp1))
    fr.wait()                       # thawed
    recv.start(fresh=False)
    rig.new_collector()
    col = rig.col
    run.check("D2 nothing reached the stand-in in that wake", not recv.pushes(t0), str(recv.pushes(t0))[:200])
    if sp1 is None:
        rig.back_by_voltage()
        return
    sp2 = rig.short_wake(sp1[0] + 60, GAP_MIN * 60 + 45, "the next try")
    run.check(f"D3 the next try comes {GAP_MIN} min after the first wake, not before",
              sp2 is not None and GAP_MIN * 60 - 15 <= sp2[0] - sp1[0] <= GAP_MIN * 60 + 60,
              f"{sp2[0] - sp1[0]:.0f} s after the first" if sp2 else "no second wake")
    if sp2 is not None:
        t_end = (sp2[1] or time.time()) + 8
        got = alerts(col, sp2[0] - 5, "battery_low")
        m = got[0][1] if got else {}
        run.check("D4 it delivers the warning with the reading and the time of when it happened",
                  len(got) == 1 and abs(m.get("voltage", 0) - V_LOW) <= V_TOL
                  and 0 < ts_epoch(m) <= sp1[0] + 30, json.dumps(m) + f", first wake at {sp1[0]:.0f}")
        told = [p for p in recv.pushes(sp2[0], t_end) if p["status"].get("battery_low") is True]
        run.check("D5 and Home Assistant's push says `battery_low`", bool(told),
                  str([p["status"] for p in recv.pushes(sp2[0], t_end)])[:300])
        run.check("D6 that wake was a short one again",
                  sp2[1] is not None and sp2[1] - sp2[0] <= SHORT_MAX_S + ENTRY_S,
                  f"awake {sp2[1] - sp2[0]:.0f} s" if sp2[1] else "still awake")
    rec = rig.back_by_voltage()
    run.check("D7 back by voltage", rec.get("planned_reason") == "power_wake", str(rec.get("planned_reason")))


def leg_e(rig):
    run, dut, cur, recv = rig.run, rig.dut, rig.cur, rig.recv
    print("== E: the switch off", flush=True)
    rig.awake()
    c1 = (dut.get("/api/sleep").get("protect") or {}).get("count", 0)
    dut.restart({"sleep_manager": {"batt_alert": False}})
    rig.awake()
    rig.to_sleep()
    t0 = time.time()
    cur.set_voltage(V_LOW)
    spans = rig.quiet(t0, HOLD_S + 45)
    run.check("E1 under the level: no wake", not spans, f"{len(spans)} wake(s)")
    cur.set_voltage(V_FLOOR)
    spans = rig.quiet(t0, FLOOR_S + 50)
    run.check("E2 under the floor, past the protection's time: no wake", not spans, f"{len(spans)} wake(s)")
    rig.new_collector()             # a subscriber of an hour ago may be gone
    t1 = time.time()
    rec = rig.back_by_voltage()
    run.check("E3 back by voltage", rec.get("planned_reason") == "power_wake", str(rec.get("planned_reason")))
    pr = dut.get("/api/sleep").get("protect") or {}
    run.check("E4 the protection's note was written without a wake",
              pr.get("count") == c1 + 1 and abs(pr.get("volts", 0) - V_FLOOR) <= V_TOL and pr.get("active") is False,
              str(pr))
    got = wr.wait_for(lambda: alerts(rig.col, t1, "battery_protect"), 60, 2)
    m = got[0][1] if got else {}
    run.check("E5 its notice goes out late, at this wake, marked `recovered`, with the time it happened",
              len(got) == 1 and m.get("recovered") is True and abs(m.get("voltage", 0) - V_FLOOR) <= V_TOL
              and 0 < ts_epoch(m) < t1, json.dumps(m))
    run.check("E6 and no `battery_low` at all with the switch off", not alerts(rig.col, t0, "battery_low"),
              str(alerts(rig.col, t0, "battery_low")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--pi", default="rpi001", help="ssh name of the Pi with the broker")
    ap.add_argument("--psu", default="auto")
    ap.add_argument("--only", default="", help="legs to run: A, BC, D, E")
    args = ap.parse_args()
    only = {x.strip().upper() for x in args.only.split(",") if x.strip()}

    def on(leg):
        return not only or leg in only

    run = pcbench.Run("SLEEP ALERT")
    dut = pcbench.Dut(args.dut, own_tags=OWN_TAGS, tasks=("sleep_state",))
    psu = open_psu(args.psu)
    v_found = psu.voltage_setpoint()
    cur = wr.CurrentLog(psu)

    st0 = dut.get("/api/status")
    comps = ("sleep_manager", "ha_webhooks")
    found = {c: dut.settings(c) for c in comps}
    mm = dut.settings("mqtt_manager")
    info = dut.get("/api/info")
    prefix = mm.get("topic_prefix") or "wican/%s" % info.get("device_id")
    pi_ip = wr.broker_host(mm)
    sl0 = dut.get("/api/sleep")
    c0 = (sl0.get("protect") or {}).get("count", 0)
    seq0 = wr.newest_record(dut).get("seq") or 0
    dut.as_found()
    print(f"P as found: {st0.get('version')}, batt_alert {found['sleep_manager'].get('batt_alert')} at "
          f"{found['sleep_manager'].get('batt_alert_mv')} mV, sleep delay {found['sleep_manager'].get('sleep_delay_min')} "
          f"min, pushes enabled {found['ha_webhooks'].get('enabled')}, broker {mm.get('url')}, prefix {prefix}, "
          f"supply {v_found:.2f} V, protection count {c0}", flush=True)
    run.check("P1 the unit's MQTT is on the Pi's broker and connected",
              mm.get("enabled") is True and bool(pi_ip) and (st0.get("bits") or {}).get("mqtt_connected") is True,
              f"enabled {mm.get('enabled')}, {mm.get('url')}, connected {(st0.get('bits') or {}).get('mqtt_connected')}")
    run.check("P2 the switch ships off, and /api/sleep has the new fields",
              found["sleep_manager"].get("batt_alert") is False and sl0.get("battery_low") is False
              and isinstance(sl0.get("protect"), dict) and sl0.get("short_wake") is False
              and isinstance(sl0.get("battery_low_last"), dict),
              str({k: sl0.get(k) for k in ("short_wake", "battery_low", "battery_low_v", "battery_low_last",
                                            "protect")}))
    src = [s.get("event") for s in dut.get("/api/events/sources")]
    run.check("P3 rules can use `battery.low` and `battery.protect`",
              "battery.low" in src and "battery.protect" in src, str([s for s in src if s.startswith("battery")]))
    if run.fails:
        cur.stop()
        psu.close()
        return run.verdict()

    recv = wr.Receiver(args.pi, pi_ip)
    rig = None
    try:
        recv.start()
        cur.set_voltage(wr.V_AWAKE)
        dut.restart({
            "sleep_manager": {"enabled": True, "sleep_mv": 13100, "wake_mv": 13200, "sleep_delay_min": 1,
                              "periodic_wakeup": False, "batt_alert": True, "batt_alert_mv": LEVEL_MV,
                              "wake_gap_min": GAP_MIN},
            "ha_webhooks": {"enabled": True, "url": recv.url(), "url2": "", "interval_s": 60,
                            "data_mode": "changed", "gzip": False, "manual_override": True, "networks": "",
                            "cert_set": ""},
        })
        rig = wr.Rig(run, dut, cur, recv, args.pi, prefix)
        rig.awake()
        first = wr.wait_for(lambda: recv.pushes(0), 90, 3)
        run.check("P4 the stand-in on the Pi takes the unit's pushes, with the new keys",
                  bool(first) and first[-1]["status"].get("battery_low") is False
                  and first[-1]["status"].get("battery_protect") is False
                  and first[-1]["status"].get("short_wake") is False
                  and "battery_low_last_time" in first[-1]["status"]
                  and "battery_low_last_v" in first[-1]["status"],
                  str(first[-1]["status"]) if first else f"no push at {recv.url()}")
        if on("A"):
            leg_a(rig)
        if on("BC"):
            leg_bc(rig, c0, wr.newest_record(dut).get("seq") or seq0)
        if on("D"):
            leg_d(rig)
        if on("E"):
            leg_e(rig)
    except pcbench.Bench as e:
        run.check("the run went through", False, str(e))
    finally:
        # ---- R: restore ---------------------------------------------------------------
        try:
            cur.set_voltage(wr.V_AWAKE)
            wr.wait_up(dut, 200)
            wr.past_grace(dut)
            dut.api("/api/sleep/keep_awake", "DELETE")
            dut.restart(found)
            back = {c: dut.settings(c) for c in comps}
            run.check("R1 the settings are as found", back == found,
                      str({c: "same" if back[c] == found[c] else "DIFFERS" for c in comps}))
            cur.set_voltage(v_found)
            run.check("R2 the supply is as found", abs(psu.voltage_setpoint() - v_found) < 0.05,
                      f"{psu.voltage_setpoint():.2f} V, found {v_found:.2f} V")
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("R restore", False, str(e))
        finally:
            recv.stop()
            if rig is not None and rig.col is not None:
                rig.col.stop()
            cur.stop()
            time.sleep(0.8)
            psu.close()

    return run.verdict("legs: " + ",".join(sorted(only)) if only else "")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"SLEEP ALERT FAIL: {e}")
        sys.exit(1)
