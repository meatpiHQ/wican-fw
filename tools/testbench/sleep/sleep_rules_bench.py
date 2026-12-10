#!/usr/bin/env python3
"""Rules while the unit sleeps (2026-12-10): the bench.

Ali, 2026-12-10: a rule may run while WiCAN sleeps, and even wake the unit or
the car, when the user chooses so for that rule; without the choice nothing
runs asleep. Asleep every output a rule has is off (the network, the OBD
chip, the SD card), so a rule that sends needs a wake, and wakes cost
battery: one at once, then one per `wake_gap_min` at most, none under the
floor of 11.9 V, and the car only above `car_wake_mv`.

The claims:

  - a rule with `asleep` on an action that cannot run asleep is refused at
    the PUT; an action that reaches the car needs `wake_car` too; `wake_car`
    alone, or on an action that does not reach the car, is refused;
  - asleep only rules with `asleep` run, once a minute at most. A local
    action (`logger.write`) runs between the naps without a wake: its row is
    stamped inside the sleep and written at the next wake. The same rule
    without `asleep` writes no row while the unit sleeps;
  - an action that sends (`mqtt.publish`) is kept and the unit wakes at once
    for the first of a sleep, hands it to the broker and sleeps again within
    the limit; the next wake comes `wake_gap_min` later and delivers the
    newest firing only;
  - under the floor nothing wakes the unit for a rule; a rule on
    `battery.protect` gets the one wake at the protection's time, and what
    was kept meanwhile goes out with it. What is kept after that goes out at
    the next wake of any kind;
  - a rule that may wake the car (`obd.request`, `asleep` + `wake_car`) gets
    a wake in which the OBD chip is asked, and a second rule on its answer
    reports it; under `car_wake_mv` it gets no wake.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP through an ssh
tunnel, `--dut localhost:18081`; test.ps1 opens it), an SD card in the slot,
the unit on the simulator's supply, its MQTT on the Pi's broker. No car is
needed: the request to the chip is ATRV (the chip's own reading of the
battery). What the unit does asleep is read from the outside: the supply's
current and the broker.

Legs:
  S0  as found; the actions' classes on /api/events/actions; four PUTs that
      must be refused, and the settings unchanged behind them
  S1  the rules stored (one restart): awake everything runs as ever
  S2  asleep at 12.9 V: the first wake at once, the second after the gap,
      one message each; then S3 under the floor (11.7 V): no wake for the
      timer's rule, one wake for the rule on `battery.protect`, silence, the
      wake by voltage and what was kept; the rows of the two logger rules
  S4  the car: the rules stored (one restart); asleep at 12.9 V a wake in
      which the chip answers; at 12.0 V (under `car_wake_mv` 12.2 V) no wake
      for longer than the gap
  R   restore: the supply, the settings (one restart), this run's log files;
      no reset of its own, no E line, the sleep task's stack headroom

  python tools/testbench/sleep/sleep_rules_bench.py [--dut localhost:18081]
         [--pi rpi001] [--only S23,S4]

About 40 minutes. Prints `SLEEP RULES PASS`.
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "system"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbench  # noqa: E402
from bench_psu import open_psu  # noqa: E402
import log_sleep_gap_bench as lsg  # noqa: E402  (the logger's files, read as rows)
import wake_rig as wr  # noqa: E402

OWN_TAGS = ("sleep_manager", "event_manager", "data_logger", "mqtt_manager", "obd_chip")
V_REST = wr.V_REST          # asleep, above the car's voltage
V_CAR_LOW = 12.0            # under car_wake_mv (12.2 V), above the floor
V_FLOOR = 11.7
GAP_MIN = 5
FLOOR_S = 300
NET_S = 120                 # the period of the rule that sends
LOG_S = 10                  # the period of the two logger rules
CAR_S = 100                 # the period of the rule that asks the chip
SHORT_MAX_S, ENTRY_S = wr.SHORT_MAX_S, wr.ENTRY_S
PREFIX = "sr_"              # this bench's rules
TOPIC = "sleeprules"

CLASSES = {"log.note": "local", "logger.write": "local", "mqtt.publish": "net", "http.post": "net",
           "obd.request": "car", "can.send": "car", "script.run": "car", "autopid.group": "no",
           "led.indicate": "no"}


def rules_net():
    return [
        {"name": "sr_log", "on": "timer.tick", "match": {"timer": "srl"}, "do": "logger.write", "asleep": True,
         "with": {"source": "sr", "name": "asleep", "value": "${battery.voltage}"}},
        {"name": "sr_ctl", "on": "timer.tick", "match": {"timer": "srl"}, "do": "logger.write",
         "with": {"source": "sr", "name": "awake", "value": "${battery.voltage}"}},
        {"name": "sr_net", "on": "timer.tick", "match": {"timer": "srn"}, "do": "mqtt.publish", "asleep": True,
         "with": {"topic": f"~/{TOPIC}/net", "payload": '{"v":${battery.voltage},"t":${time.epoch}}'}},
        {"name": "sr_protect", "on": "battery.protect", "do": "mqtt.publish", "asleep": True,
         "with": {"topic": f"~/{TOPIC}/protect", "payload": '{"v":${volts},"t":${time.epoch}}'}},
    ]


def rules_car():
    return [
        {"name": "sr_car", "on": "timer.tick", "match": {"timer": "src"}, "do": "obd.request",
         "asleep": True, "wake_car": True, "with": {"cmd": "ATRV"}},
        {"name": "sr_car_say", "on": "obd.response", "do": "mqtt.publish", "asleep": True,
         "with": {"topic": f"~/{TOPIC}/car", "payload": "${response}"}},
    ]


def said(col, t0, leaf, t1=None):
    """this bench's messages on <prefix>/sleeprules/<leaf>: [(t, payload)]"""
    return [(t, p) for t, _tp, p in col.since(t0, f"/{TOPIC}/{leaf}", t1)]


def as_json(p):
    try:
        return json.loads(p)
    except ValueError:
        return {}


def stats(dut):
    return dut.get("/api/events/log").get("stats", {})


def leg_s0(run, dut, found_em):
    print("== S0: the classes, and what a PUT refuses", flush=True)
    acts = {a.get("name"): a.get("asleep") for a in dut.get("/api/events/actions")}
    wrong = {n: acts.get(n) for n, c in CLASSES.items() if n in acts and acts.get(n) != c}
    run.check("S0 every action says what it may do asleep (no, local, net, car)",
              not wrong and all(v in ("no", "local", "net", "car") for v in acts.values())
              and acts.get("mqtt.publish") == "net" and acts.get("obd.request") == "car",
              f"wrong: {wrong}" if wrong else f"{len(acts)} actions")
    base = [r for r in found_em.get("rules", []) if not r.get("name", "").startswith(PREFIX)]
    refused = {
        "`asleep` on an action that cannot run asleep":
            {"name": "sr_bad1", "on": "battery.low", "do": "autopid.group", "asleep": True,
             "with": {"group": "default", "enabled": True}},
        "an action for the car without `wake_car`":
            {"name": "sr_bad2", "on": "battery.low", "do": "obd.request", "asleep": True, "with": {"cmd": "ATRV"}},
        "`wake_car` without `asleep`":
            {"name": "sr_bad3", "on": "battery.low", "do": "obd.request", "wake_car": True, "with": {"cmd": "ATRV"}},
        "`wake_car` on an action that does not reach the car":
            {"name": "sr_bad4", "on": "battery.low", "do": "mqtt.publish", "asleep": True, "wake_car": True,
             "with": {"topic": "~/x", "payload": "x"}},
    }
    for what, rule in refused.items():
        doc = dict(found_em)
        doc["rules"] = base + [rule]
        code, r = dut.api("/api/settings/event_manager", "PUT", doc)
        run.check(f"S0 refused: {what}", code == 400, f"HTTP {code} {str(r)[:120]}")
    run.check("S0 the stored rules are as they were", dut.settings("event_manager") == found_em)


def leg_s23(rig, files0, hp, c0):
    run, dut, cur = rig.run, rig.dut, rig.cur
    print(f"== S2: asleep at {V_REST} V, a rule that sends every {NET_S} s", flush=True)
    rig.awake()
    lsg.wait_logger(dut)
    st = stats(dut)
    run.check("S1 awake: the engine's mode, and the rules that may run asleep are counted",
              st.get("mode") == "awake" and st.get("asleep_rules") == 3 and st.get("kept_now") == 0,
              str({k: st.get(k) for k in ("mode", "asleep_rules", "kept_now")}))
    seq0 = wr.newest_record(dut).get("seq") or 0
    off = lsg.unit_epoch(dut) - time.time()         # the unit's clock minus this PC's
    t_low = time.time()
    t_asleep = rig.to_sleep()
    sp1 = rig.short_wake(t_asleep, NET_S + 30, "the first wake of the sleep")
    run.check("S2 the first firing asleep wakes the unit at once",
              sp1 is not None, f"{sp1[0] - t_asleep:.0f} s after the unit fell asleep" if sp1 else "no wake")
    if sp1 is None:
        raise pcbench.Bench("no wake for the rule that sends: the legs behind it cannot run")
    run.check(f"S2 the wake is a short one ({SHORT_MAX_S} s and the entry at most)",
              sp1[1] is not None and sp1[1] - sp1[0] <= SHORT_MAX_S + ENTRY_S,
              f"awake {sp1[1] - sp1[0]:.0f} s" if sp1[1] else "still awake")
    got = said(rig.col, sp1[0], "net", (sp1[1] or time.time()) + 8)
    m = as_json(got[0][1]) if got else {}
    run.check("S2 the broker has the rule's message, once, rendered when the rule fired (asleep)",
              len(got) == 1 and abs(m.get("v", 0) - V_REST) <= 0.3 and 0 < m.get("t", 0) - off <= sp1[0] + 3,
              f"{[p for _t, p in got]}, the wake began at {sp1[0] + off:.0f} on the unit's clock")
    sp2 = rig.short_wake(sp1[0] + 60, GAP_MIN * 60 + 45, "the second wake")
    run.check(f"S2 the next wake comes {GAP_MIN} min after the first, not at the rule's next firing",
              sp2 is not None and GAP_MIN * 60 - 15 <= sp2[0] - sp1[0] <= GAP_MIN * 60 + 60,
              f"{sp2[0] - sp1[0]:.0f} s after the first" if sp2 else "no second wake")
    if sp2 is not None:
        got = said(rig.col, sp2[0], "net", (sp2[1] or time.time()) + 8)
        m = as_json(got[0][1]) if got else {}
        run.check("S2 it delivers one message, the newest firing (two fired in between)",
                  len(got) == 1 and sp2[0] - NET_S - 10 <= m.get("t", 0) - off <= sp2[0] + 3,
                  f"{[p for _t, p in got]}, the wake began at {sp2[0] + off:.0f}")

    print(f"== S3: asleep, then {V_FLOOR} V (under the floor)", flush=True)
    time.sleep(10)
    t1 = time.time()
    cur.set_voltage(V_FLOOR)
    sp3 = rig.short_wake(t1, FLOOR_S + 60, "the wake at the protection's time")
    run.check("S3 under the floor the rule that sends gets no wake; the rule on `battery.protect` gets the one",
              sp3 is not None and FLOOR_S - 15 <= sp3[0] - t1 <= FLOOR_S + 45,
              f"{sp3[0] - t1:.0f} s after the step" if sp3 else "no wake")
    if sp3 is not None:
        t_end = (sp3[1] or time.time()) + 8
        prot = said(rig.col, sp3[0], "protect", t_end)
        kept = said(rig.col, sp3[0], "net", t_end)
        run.check("S3 that wake hands out the protection rule's message with the reading",
                  len(prot) == 1 and abs(as_json(prot[0][1]).get("v", 0) - V_FLOOR) <= 0.3,
                  str([p for _t, p in prot]))
        run.check("S3 and what the other rule had kept meanwhile",
                  len(kept) == 1 and as_json(kept[0][1]).get("t", 0) - off <= sp3[0] + 3, str([p for _t, p in kept]))
    spans = rig.quiet(t1, NET_S + 30)
    run.check("S3 then silence under the floor, whatever fires",
              len(spans) == (1 if sp3 else 0), f"{len(spans)} wake(s) in {time.time() - t1:.0f} s")

    rig.new_collector()             # the subscriber of a quarter of an hour ago may be gone
    t2 = time.time()
    rec = rig.back_by_voltage()
    run.check("S3 the battery back above the wake voltage wakes it for good",
              rec.get("planned_reason") == "power_wake", str(rec.get("planned_reason")))
    late = wr.wait_for(lambda: [x for x in said(rig.col, t2, "net") if as_json(x[1]).get("t", 0) - off < t2], 60, 2)
    run.check("S3 the firing kept under the floor goes out at this wake", len(late) == 1,
              str([p for _t, p in said(rig.col, t2, "net")]))
    aw = wr.alert_wakes(dut, seq0)
    run.check("S3 the restart history names the three short wakes `alert_wake`", len(aw) == 3,
              str([(r.get("seq"), r.get("planned_reason")) for r in dut.get("/api/restart/history").get("records", [])]))
    pr = dut.get("/api/sleep").get("protect") or {}
    run.check("S3 the protection's note counted it", pr.get("count") == c0 + 1, str(pr))

    # the logger's rows: everything queued is on the card one flush after the boot
    lsg.wait_logger(dut)
    time.sleep(20)
    mine = [f for f in lsg.log_files(dut) if f not in files0 and f.endswith(".db")]
    rows = lsg.read_rows(dut, hp, mine)
    lo, hi = (t_asleep + off + 5) * 1000, (t2 + off - 5) * 1000
    in_sleep = sorted(r[0] for r in rows if (r[1], r[2]) == ("sr", "asleep") and lo <= r[0] <= hi)
    ctl = [r[0] for r in rows if (r[1], r[2]) == ("sr", "awake") and lo <= r[0] <= hi]
    before = [r for r in rows if (r[1], r[2]) == ("sr", "awake") and (t_low + off - 60) * 1000 <= r[0] < lo]
    # A rule's "once a minute" is counted per boot (its state is RAM) and a
    # short wake is a restart: the first row after one may follow the last
    # row before it sooner. One such pair per short wake, no other.
    free = [(s[0] + off) * 1000 for s in (sp1, sp2, sp3) if s]     # when each short wake was seen
    n_wakes = len(free)
    pairs = list(zip(in_sleep, in_sleep[1:]))
    over, bad = [], []
    for a, b in pairs:
        if b - a >= 50000:
            continue
        w = next((w for w in free if a - 5000 <= w <= b + 20000), None)
        if w is None:
            bad.append((a, b))
        else:
            free.remove(w)          # a wake excuses one pair
            over.append((a, b))
    gaps = [(b - a) / 1000 for a, b in pairs if (a, b) not in over]
    mins = (hi - lo) / 60000
    run.check("S3 the logger rule with `asleep` wrote rows stamped inside the sleep, once a minute at most per boot",
              mins / 3 <= len(in_sleep) <= mins + 2 + n_wakes and not bad,
              f"{len(in_sleep)} rows in {mins:.0f} min asleep, closest {min(gaps) if gaps else 0:.0f} s apart "
              f"within a boot, {len(over)} pair(s) across a short wake's restart "
              f"({', '.join(f'{(b - a) / 1000:.0f} s' for a, b in over) or '-'})")
    run.check("S3 the same rule without `asleep` wrote none there, and its rows before the sleep are on the card",
              not ctl and len(before) >= 3, f"{len(ctl)} inside the sleep, {len(before)} in the minute before")


def leg_s4(rig, found_em):
    run, dut, cur = rig.run, rig.dut, rig.cur
    print(f"== S4: a rule that may wake the car (ATRV every {CAR_S} s)", flush=True)
    rig.awake()
    base = [r for r in found_em.get("rules", []) if not r.get("name", "").startswith(PREFIX)]
    dut.restart({"event_manager": {"enabled": True, "timers": [{"name": "src", "period_s": CAR_S}],
                                   "rules": base + rules_car()}})
    rig.awake()
    t_asleep = rig.to_sleep()
    sp = rig.short_wake(t_asleep, CAR_S + 30, "the wake for the car", ring=True)
    ring = rig.wake_ring            # read during the wake: two boots later the ring has rolled past it
    run.check("S4 asleep above the car's voltage: the rule gets its wake",
              sp is not None, f"{sp[0] - t_asleep:.0f} s after the unit fell asleep" if sp else "no wake")
    if sp is not None:
        run.check("S4 a short wake",
                  sp[1] is not None and sp[1] - sp[0] <= SHORT_MAX_S + ENTRY_S,
                  f"awake {sp[1] - sp[0]:.0f} s" if sp[1] else "still awake")
        got = said(rig.col, sp[0], "car", (sp[1] or time.time()) + 8)
        run.check("S4 the chip was asked in that wake and the rule on its answer reported it",
                  len(got) == 1 and re.search(r"\d+\.\d+ ?V", got[0][1]) is not None, str([p for _t, p in got]))
    t1 = time.time()
    cur.set_voltage(V_CAR_LOW)
    spans = rig.quiet(t1, GAP_MIN * 60 + CAR_S + 30)
    run.check(f"S4 at {V_CAR_LOW} V (under car_wake_mv) the rule gets no wake, for longer than the gap",
              not spans, f"{len(spans)} wake(s) in {time.time() - t1:.0f} s")
    rig.new_collector()
    rec = rig.back_by_voltage()
    run.check("S4 back by voltage", rec.get("planned_reason") == "power_wake", str(rec.get("planned_reason")))
    run.check("S4 the log names the wake as one in which the car may be asked",
              "the car may be asked" in ring, f"x{ring.count('the car may be asked')} in the ring read during the wake")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--pi", default="rpi001", help="ssh name of the Pi with the broker")
    ap.add_argument("--psu", default="auto")
    ap.add_argument("--only", default="", help="legs to run: S23, S4")
    args = ap.parse_args()
    only = {x.strip().upper() for x in args.only.split(",") if x.strip()}

    def on(leg):
        return not only or leg in only

    run = pcbench.Run("SLEEP RULES")
    dut = pcbench.Dut(args.dut, own_tags=OWN_TAGS, tasks=("sleep_state", "em_dispatch"))
    psu = open_psu(args.psu)
    v_found = psu.voltage_setpoint()
    cur = wr.CurrentLog(psu)

    st0 = dut.get("/api/status")
    comps = ("sleep_manager", "event_manager", "data_logger")
    found = {c: dut.settings(c) for c in comps}
    mm = dut.settings("mqtt_manager")
    prefix = mm.get("topic_prefix") or "wican/%s" % dut.get("/api/info").get("device_id")
    files0 = lsg.log_files(dut)
    c0 = (dut.get("/api/sleep").get("protect") or {}).get("count", 0)
    dut.as_found()
    print(f"S0 as found: {st0.get('version')}, {len(found['event_manager'].get('rules', []))} rule(s), "
          f"sleep delay {found['sleep_manager'].get('sleep_delay_min')} min, broker {mm.get('url')}, "
          f"prefix {prefix}, supply {v_found:.2f} V", flush=True)
    run.check("S0 the unit's MQTT is connected and an SD card is in",
              mm.get("enabled") is True and (st0.get("bits") or {}).get("mqtt_connected") is True
              and (st0.get("bits") or {}).get("sdcard_mounted") is True,
              str({k: (st0.get("bits") or {}).get(k) for k in ("mqtt_connected", "sdcard_mounted")}))
    if run.fails:
        cur.stop()
        psu.close()
        return run.verdict()

    rig = None
    try:
        leg_s0(run, dut, found["event_manager"])
        cur.set_voltage(wr.V_AWAKE)
        base = [r for r in found["event_manager"].get("rules", []) if not r.get("name", "").startswith(PREFIX)]
        dut.restart({
            "sleep_manager": {"enabled": True, "sleep_mv": 13100, "wake_mv": 13200, "sleep_delay_min": 1,
                              "periodic_wakeup": False, "batt_alert": False, "wake_gap_min": GAP_MIN,
                              "car_wake_mv": 12200},
            "event_manager": {"enabled": True,
                              "timers": [{"name": "srl", "period_s": LOG_S}, {"name": "srn", "period_s": NET_S}],
                              "rules": base + rules_net()},
            "data_logger": {"enabled": True, "format": "sqlite", "autopid_log": "off", "can_log": False},
        })
        rig = wr.Rig(run, dut, cur, None, args.pi, prefix)
        if on("S23"):
            leg_s23(rig, files0, args.dut, c0)
        if on("S4"):
            leg_s4(rig, found["event_manager"])
    except pcbench.Bench as e:
        run.check("the run went through", False, str(e))
    finally:
        # ---- R: restore ---------------------------------------------------------------
        try:
            cur.set_voltage(wr.V_AWAKE)
            wr.wait_up(dut, 200)
            wr.past_grace(dut)
            dut.restart(found)
            back = {c: dut.settings(c) for c in comps}
            run.check("R1 the settings are as found", back == found,
                      str({c: "same" if back[c] == found[c] else "DIFFERS" for c in comps}))
            for f in [x for x in lsg.log_files(dut) if x not in files0]:
                code, _ = dut.api(f"/api/fs/file?path=/sd/logs/{f}", "DELETE")
                print(f"R removed /sd/logs/{f}: HTTP {code}")
            cur.set_voltage(v_found)
            run.check("R2 the supply is as found", abs(psu.voltage_setpoint() - v_found) < 0.05,
                      f"{psu.voltage_setpoint():.2f} V, found {v_found:.2f} V")
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("R restore", False, str(e))
        finally:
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
        print(f"SLEEP RULES FAIL: {e}")
        sys.exit(1)
