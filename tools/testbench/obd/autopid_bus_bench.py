#!/usr/bin/env python3
"""AutoPID rows on MS, single-wire and CH CAN beside the car's OBD protocol  ->  AUTOPID BUS PASS / FAIL

A row of the tables has a `bus` (obd, ms, sw, ch) and, for a car whose bus
does not run at the usual speed, a `bus_kbps`. The poller asks the rows of a
bus together, takes the OBD chip to MS, single-wire or CH CAN through an AT
user protocol defined in the chip's RAM, and brings it back to the car's OBD
protocol as soon as no row of another bus is due. Nothing of it writes the
chip's memory (a preset, `STP nn` / `VTP 2Cn`, would at every selection).

Against ECU sim v2 with every CAN bus live (its HS, MS, CH and single-wire
interfaces answer the same OBD requests):

  test      POST /api/autopid/test on each bus: answered with the simulator's
            800 rpm; the transcript shows the slot's definition and choice,
            no preset, no link word, no stored protocol, and behind the
            request the car's protocol and the slot's definition taken back
            (the chip is home again, as found). The refusals: an
            unknown bus, a speed without a bus, a speed the chip cannot
            make, a row of another bus that picks a protocol itself
  speed     the simulator's MS CAN at 250 and its CH CAN at 125 kbit/s: a
            test with `bus_kbps` is answered, one at the bus's usual speed
            is not
  store     the words the chip stores every time it takes them (a preset
            `STP nn` / `VTP nnn`, a link word `ATLNK..`) are refused where a
            table of AutoPID is saved: a row that is switched on, the Test
            route, a car's own init. A row that is switched off may keep one
            (a file an earlier build stored loads that way)
  filter    a filter names its bus as a row does (components pull request
            15, GitHub issue #1078; from pull request 11 until then one with
            another bus than the car's was refused): one that is on with
            `ms`, `sw` or `ch`, with or without a speed, is taken and keeps
            its bus; a word that is no bus, a speed without a bus and a speed
            the chip cannot make are refused with the filter and the reason,
            the tables unchanged; switched off it is accepted and keeps its
            word. Then tables as an earlier build stored them (a filter with
            a speed and no bus, one with a word that is no bus, both on),
            written as the file: at the next start the loader switches those
            two off, keeps what they carried, says so in one W line and
            loads the rest, the single-wire filter beside them still on; a
            second start finds nothing to repair
  hold      a type init in the settings with such a word (`custom_init`
            `STP53;ATSH726`, as an earlier build stored it): accepted and
            kept as typed across a restart, never sent, and the rows of that
            type on the car's protocol are not asked (a header meant for MS
            CAN does not go out on the car's own bus); the rows of the type
            on MS, CH and single-wire CAN go on; the status names the init
            and the word, a Test of a row that waits is refused with the
            reason. With the word out of the init the poll leg finds every
            row answered
  poll      seven rows (three on the car's protocol, two on MS CAN, one on
            CH CAN, one on single-wire CAN), Automate on: every row has the
            simulator's value, every bus counts answers and no failure, the
            chip changes bus about four times a round (once to each other
            bus and home) and not once per row, and it is found on the
            car's protocol between the rounds
  guard     the simulator's HS CAN off: the rows of the car's protocol are
            not answered, the rows of the other buses still are (the bus
            guard listens on the HS pins and has no say about them)
  park      the simulator's MS CAN at 250 kbit/s while its rows ask at
            125: three requests end in CAN ERROR and the rows of that bus
            rest (30 s; the other buses go on); with the bus back at 125
            they are answered again behind the rest. There is no listener
            on these buses, so a wrong speed is found out by sending, and
            the rest keeps those tries off a live bus
  pause     the supply under the voltage pause's threshold (the car is
            parked): no row of any bus is asked, the simulator counts no
            request, the chip stays on the car's protocol; with the supply
            back the rows of every bus are answered again. A request on a
            sleeping body bus can wake its modules: the pause that keeps the
            car's own bus quiet keeps the other buses quiet too
  app       an ELM app over /ws/obd in the middle of it (`ATZ`, `0100`):
            answered on the car's protocol; ten seconds after its last word
            the rows of every bus are answered again
  raw       rows sent with the chip's CAN formatting off (`ATCAF0` in the
            init; components pull request 7, GitHub issue #1077: until then
            such a row never had a value, its reply compared with the
            length byte for a service, while Test showed the right one). On
            the car's protocol and on single-wire CAN: a raw OBD request
            (`02010C`) has the simulator's 800 rpm; a GMLAN $AA read
            (`03AA0107`), whose answer carries no service to compare, has
            the reply's byte; and a row with formatting ON (`ATCAF1` in its
            init) that is asked right behind a raw row of its type is still
            answered. Every row answered in every round, no failure; a
            standard PID behind it finds the chip formatting again
  listen    a filter listens on its bus (components pull request 15): the
            simulator streams a frame on MS, single-wire and CH CAN and not
            on the car's own bus. A Test of a filter on each bus catches it
            (11-bit and 29-bit IDs, the slot defined for the ID's width),
            the chip home again behind the window; the same ID on the car's
            own bus is not caught. Polled beside the seven rows, every filter
            and every row is published in every round. Under the voltage
            pause the rows of every bus wait (no request, no frame on the
            car's bus) and the filters are still published in every round:
            a filter sends nothing. And behind a Test of such a filter in
            the pause the chip is on the car's protocol
  the chip  chip_nvm's snapshot the same before and after, no protocol
            save, the stored protocol as found; with Automate off the chip
            reads the car's protocol and the link table as found

The unit's tables, its Automate settings and the simulator are put back as
found (planned restarts: two for the stored filter, Automate on with the held
init, the init as found, Automate back; the simulator restarts twice more for
the leg listen). AutoPID must be off at the start.

usage: autopid_bus_bench.py [--dut localhost:18081] [--only test,speed,store,filter,hold,poll,guard,park,pause,app,raw,listen]
  the DUT through an ssh tunnel (`ssh -N -L 18081:<dut>:80 rpi001`), ECU sim
  v2 at its own address (it is the unit's supply too). About 9 min.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)
import bench_bus  # noqa: E402
import bench_psu  # noqa: E402
import chip_free  # noqa: E402
import chip_nvm   # noqa: E402

ARGS = sys.argv[1:]


def arg(name, default):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else default


DUT_HP = arg("--dut", "localhost:18081")
DUT = "http://" + DUT_HP
ONLY = [x for x in arg("--only", "test,speed,store,filter,hold,poll,guard,park,pause,app,raw,listen").split(",") if x]
SIM_GROUPS = ("ecu_sim", "kline", "j1850")
PERIOD_MS = 2000
RPM = "[B3:B4]/4"
#: a type init as an earlier build stored it for a car's MS CAN: a preset, then the header of a module on that bus
HELD_INIT = "STP53;ATSH726"
#: name, request (one reply asked for, so the chip does not wait out its timeout), expression, value, bus
ROWS = [
    ("bus_obd_rpm", "010C1", RPM, 800, None),
    ("bus_obd_speed", "010D1", "B3", None, None),
    ("bus_obd_temp", "01051", "B3-40", None, None),
    ("bus_ms_rpm", "010C1", RPM, 800, "ms"),
    ("bus_ms_speed", "010D1", "B3", None, "ms"),
    ("bus_ch_rpm", "010C1", RPM, 800, "ch"),
    ("bus_sw_rpm", "010C1", RPM, 800, "sw"),
]
#: rows of the leg `raw` (components pull request 7, GitHub issue #1077): name, request, init, expression, value,
#: bus. With `ATCAF0` the request is the whole data field, the length byte first; the digit behind it is the reply
#: count, as in a formatted request. ECU sim v2 has no GMLAN ECU and refuses service AA (`03 7F AA 11`): that
#: frame is the reply the $AA row reads (its byte 3, 0x11). The row with formatting on stands behind the raw ones
RAW_ROWS = [
    ("raw_obd_rpm", "02010C1", "ATCAF0", RPM, 800, None),
    ("raw_obd_aa", "03AA01071", "ATCAF0", "B3", 17, None),
    ("raw_obd_fmt", "010C1", "ATCAF1", RPM, 800, None),
    ("raw_sw_rpm", "02010C1", "ATCAF0", RPM, 800, "sw"),
    ("raw_sw_fmt", "010C1", "ATCAF1", RPM, 800, "sw"),
]
OTHER = ("ms", "ch", "sw")
SLOT ={"ms": ("B", "MS_CAN"), "ch": ("C", "CH_CAN"), "sw": ("F", "SW_CAN,3")}
#: every CAN interface of the simulator answering 11 bit OBD
ALL_LIVE = {"enabled": True, "hs_bitrate_kbps": 500, "ms_bitrate_kbps": 125, "ch_bitrate_kbps": 500}
for _b in ("hs", "ms", "ch", "sw"):
    ALL_LIVE.update({_b + "_enabled": True, _b + "_obd11": True, _b + "_obd29": False, _b + "_uds": True})
CHECKS = []
PLANNED = [0]


def now():
    return time.strftime("%H:%M:%S")


def say(text):
    print("%s %s" % (now(), text), flush=True)


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok)))
    print("%s %s: %s%s" % (now(), "PASS" if ok else "FAIL", name,
                           (" (" + str(detail)[:320] + ")") if detail != "" else ""), flush=True)
    return bool(ok)


def http(path, method="GET", body=None, timeout=30):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(DUT + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = r.read().decode(errors="replace")
            try:
                return r.status, json.loads(text)
            except ValueError:
                return r.status, text
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc)


def settings(ns):
    st, cur = http("/api/settings/" + ns)
    return {k: v for k, v in cur.items() if k not in ("degraded", "pending_reboot")} if isinstance(cur, dict) else {}


def apply(ns, wanted):
    """the keys of one settings group; a planned restart when one changed"""
    cur = settings(ns)
    if all(cur.get(k) == v for k, v in wanted.items()):
        return True
    new = dict(cur)
    new.update(wanted)
    st, r = http("/api/settings/" + ns, "PUT", new)
    if st != 200:
        return False
    st, h = http("/api/restart/history")
    b0 = h.get("boot_count") if isinstance(h, dict) else None
    http("/api/settings/submit", "POST", {})
    PLANNED[0] += 1
    time.sleep(6)
    t0 = time.time()
    while time.time() - t0 < 150:
        st, h = http("/api/restart/history", timeout=4)
        st2, oc = http("/api/obd_chip", timeout=4)
        if isinstance(h, dict) and h.get("boot_count") not in (None, b0) and isinstance(oc, dict) and oc.get("ready"):
            time.sleep(3)
            return all(settings(ns).get(k) == v for k, v in wanted.items())
        time.sleep(1)
    return False


def sim_groups():
    return {g: {k: v for k, v in bench_bus.sim_get(g).items() if k not in ("degraded", "pending_reboot")} for g in SIM_GROUPS}


def sim_set(ecu):
    """keys of the simulator's ecu_sim group (one reboot when one changes), its single-wire transceiver awake"""
    cur = bench_bus.sim_get("ecu_sim")
    want = {k: v for k, v in ecu.items() if cur.get(k) != v}
    if want:
        bench_bus.sim_patch({"ecu_sim": want})
    bench_bus.sim_tester(swcan="normal")
    time.sleep(0.5)
    return bench_bus.sim_bus_live(bench_bus.sim_status())


def sim_back(found, tester):
    cur = sim_groups()
    back = {g: {k: v for k, v in found[g].items() if cur[g].get(k) != v} for g in SIM_GROUPS}
    back = {g: ch for g, ch in back.items() if ch}
    if back:
        bench_bus.sim_patch(back)
    bench_bus.sim_tester(swcan=tester.get("swcan", "sleep"))
    return sim_groups() == found


def test_call(bus=None, kbps=None, cmd="010C1", init=None, kind="custom"):
    body = {"cmd": cmd, "expression": RPM, "type": kind}
    if bus is not None:
        body["bus"] = bus
    if kbps is not None:
        body["bus_kbps"] = kbps
    if init is not None:
        body["init"] = init
    chip_free.wait(DUT_HP)  # no app on the chip (lib/chip_free.py: the test route answers 409 otherwise)
    return http("/api/autopid/test", "POST", body)


def stats():
    st, a = http("/api/autopid")
    return a if isinstance(a, dict) else {}


def buses():
    return (stats().get("stats") or {}).get("buses") or {}


def values():
    return {p.get("name"): p.get("value") for p in (stats().get("params") or [])}


def tables():
    group = {"name": "default", "enabled": True, "period_ms": PERIOD_MS}
    pids = []
    for name, cmd, expr, _, bus in ROWS:
        row = {"name": name, "type": "custom", "cmd": cmd, "group": "default", "period_ms": 0, "enabled": True,
               "parameters": [{"name": name, "expression": expr, "unit": ""}]}
        if bus:
            row["bus"] = bus
        pids.append(row)
    return {"groups": [group], "pids": pids, "filters": []}


def watch(seconds):
    """the bus counters over a stretch of polling: the delta, and where the chip was found"""
    b0 = buses()
    seen = []
    t0 = time.time()
    while time.time() - t0 < seconds:
        seen.append(buses().get("now"))
        time.sleep(0.35)
    b1 = buses()
    delta = {b: {k: (b1.get(b) or {}).get(k, 0) - (b0.get(b) or {}).get(k, 0) for k in ("ok", "failed")} for b in ("obd",) + OTHER}
    return delta, b1.get("changes", 0) - b0.get("changes", 0), seen


def leg_test():
    for bus in OTHER:
        st, r = test_call(bus)
        tr = (r.get("transcript") or "") if isinstance(r, dict) else ""
        slot, where = SLOT[bus]
        check("test: a row on %s is answered with the simulator's 800 rpm" % bus,
              st == 200 and isinstance(r, dict) and r.get("ok") and r.get("value") == 800, r if not isinstance(r, dict) else (r.get("raw"), r.get("error")))
        check("test: %s: the slot defined, then chosen (VTSET_CAN %s,.., %s; ATTP%s)" % (bus, slot, where, slot),
              ("VTSET_CAN %s,81," % slot) in tr and where in tr and tr.find("VTSET_CAN %s," % slot) < tr.find("> ATTP%s" % slot) != -1)
        check("test: %s: no preset, no link word, no stored protocol in what was sent" % bus,
              not any(w in tr for w in ("> STP", "> VTP", "> ATLNK", "> ATSP", "> VTCFG")))
        behind = tr[tr.find("> 010C1"):]
        check("test: %s: behind the request the chip is taken home (the car's protocol) and the slot's definition taken back" % bus,
              "> ATTP" in behind and behind.find("> ATTP") < behind.find("> VTSET_CAN %s\n" % slot) != -1 and buses().get("now") == "obd",
              behind.replace("\n", " | ")[:200])
    st, r = test_call(None)
    check("test: a row without a bus is asked on the car's protocol, no slot word", st == 200 and isinstance(r, dict) and r.get("ok") and
          r.get("value") == 800 and "VTSET_CAN" not in (r.get("transcript") or ""))
    st, r = test_call("obd")
    check("test: `obd` is the car's protocol too", st == 200 and isinstance(r, dict) and r.get("ok") and "VTSET_CAN" not in (r.get("transcript") or ""))
    for name, got in (("an unknown bus", test_call("hs")), ("a speed without a bus", test_call(None, 250)),
                      ("a speed the chip cannot make", test_call("ms", 300)),
                      ("a row of another bus that picks a protocol itself", test_call("ms", None, "010C1", "ATSP6;ATSH7DF")),
                      ("a row of another bus with a preset as its init", test_call("ms", None, "010C1", "STP53"))):
        check("test: %s is refused with 400" % name, got[0] == 400, got)


def leg_speed(found_live):
    live = sim_set({"ms_bitrate_kbps": 250, "ch_bitrate_kbps": 125})
    if not check("speed: the simulator's MS CAN at 250 and CH CAN at 125 kbit/s", "ms11" in live and "ch11" in live, " ".join(live)):
        return
    for bus, kbps, usual in (("ms", 250, 125), ("ch", 125, 500)):
        st, r = test_call(bus, kbps)
        tr = (r.get("transcript") or "") if isinstance(r, dict) else ""
        check("speed: %s at %d kbit/s is answered" % (bus, kbps), st == 200 and isinstance(r, dict) and r.get("ok") and r.get("value") == 800,
              r if not isinstance(r, dict) else (r.get("raw"), r.get("error")))
        check("speed: %s: the divisor of 500 kbit/s in the definition (%02X)" % (bus, 500 // kbps),
              ("VTSET_CAN %s,81,%02X," % (SLOT[bus][0], 500 // kbps)) in tr)
        st, r = test_call(bus)
        check("speed: %s at its usual %d kbit/s is not answered on that bus" % (bus, usual),
              st == 200 and isinstance(r, dict) and "41 0C" not in (r.get("raw") or "") and r.get("value") is None,
              r if not isinstance(r, dict) else (r.get("raw"), r.get("value")))
    live = sim_set({"ms_bitrate_kbps": 125, "ch_bitrate_kbps": 500})
    check("speed: the simulator's buses at their usual speeds again", all(b in live for b in found_live), " ".join(live))


def leg_store():
    """the words the chip stores are refused wherever a table of AutoPID is saved"""
    def with_row(init, enabled=True, cmd="224101"):
        t = tables()
        t["pids"].append({"name": "bus_store_row", "type": "custom", "cmd": cmd, "init": init, "group": "default", "period_ms": 0,
                          "enabled": enabled, "parameters": [{"name": "bus_store_row", "expression": "B4", "unit": ""}]})
        return t

    def said(got):
        return got[1] if isinstance(got[1], str) else json.dumps(got[1])

    st, before = http("/api/autopid/config")
    for word, init, cmd in (("STP53", "STP53;ATSH726", "224101"), ("VTP2C3", "ATSH726;vtp 2c3", "224101"),
                            ("ATLNKMSPB", "ATLNKMS PB", "224101"), ("STP53", "", "STP53")):
        got = http("/api/autopid/config", "PUT", with_row(init, True, cmd))
        check("store: a row that is on with %s as its %s is refused, with the row, the word and the way out" % (word, "init" if init else "request"),
              got[0] == 400 and "bus_store_row" in said(got) and word in said(got) and "Bus" in said(got), (got[0], said(got)[:140]))
    st, after = http("/api/autopid/config")
    check("store: the refused tables changed nothing", after == before)
    got = http("/api/autopid/config", "PUT", with_row("STP53;ATSH726", False))
    st, kept = http("/api/autopid/config")
    row = next((p for p in (kept.get("pids") or []) if p.get("name") == "bus_store_row"), {}) if isinstance(kept, dict) else {}
    check("store: the same row switched off is accepted and kept as written", got[0] == 200 and row.get("init") == "STP53;ATSH726" and row.get("enabled") is False,
          (got[0], row.get("init"), row.get("enabled")))
    got = http("/api/autopid/config", "PUT", with_row("STPBR 250000;ATSH726"))
    check("store: a bit rate word (STPBR) is RAM: accepted in a row that is on", got[0] == 200, got)
    for name, got in (("a preset in the init", test_call(None, None, "010C1", "STP53")), ("a link word in the init", test_call(None, None, "010C1", "ATLNKMS PB")),
                      ("a preset as the request", test_call(None, None, "STP53"))):
        check("store: the Test route refuses %s with 400 and the reason" % name, got[0] == 400 and "stored by the OBD chip" in said(got), (got[0], said(got)[:120]))
    st, veh = http("/api/autopid/vehicles")
    key = veh.get("current") if isinstance(veh, dict) else ""
    if key:
        got = http("/api/autopid/vehicles/" + urllib.parse.quote(key, safe=""), "PUT", {"specific_init": "ATSH7E0;STP53"})
        st, veh1 = http("/api/autopid/vehicles")
        check("store: the current car's own init with a preset is refused (400), the store as it was", got[0] == 400 and "stored by the OBD chip" in said(got) and veh1 == veh,
              (got[0], said(got)[:120]))
    else:
        say("NOTE no current car in the vehicle store: its route is not asked")


#: where the tables are stored (autopid_config_file.c), the single-wire frame
#: of GitHub issue #1078, and the parser's sentences for a filter's bus
CONFIG_PATH = "/data/autopid/config.json"
FLT_ID = 0x1026C0CB
FLT_NO_BUS = "filter 1026C0CB: unknown bus (obd, ms, sw or ch)"
FLT_NO_SPEED = "bus_kbps needs a bus other than obd and a speed the chip can make"
#: the loader's line for a stored filter it switched off
FLT_REPAIRED = "with a bus or a bus speed this firmware cannot use"


def restart_unit():
    """a planned restart by the route, then the next boot with the chip ready"""
    st, h = http("/api/restart/history")
    b0 = h.get("boot_count") if isinstance(h, dict) else None
    http("/api/restart", "POST", {})
    PLANNED[0] += 1
    time.sleep(6)
    t0 = time.time()
    while time.time() - t0 < 150:
        st, h = http("/api/restart/history", timeout=4)
        st2, oc = http("/api/obd_chip", timeout=4)
        if isinstance(h, dict) and h.get("boot_count") not in (None, b0) and isinstance(oc, dict) and oc.get("ready"):
            time.sleep(3)
            return True
        time.sleep(1)
    return False


def repair_lines():
    """the loader's lines about a filter's bus that THIS start of the unit wrote. The log ring may or
    may not hold the start before: a line's stamp is the time since its start, so the lines of this
    start begin where the stamps last fall back"""
    st, ring = http("/api/logs/ring", timeout=30)
    text = ring if isinstance(ring, str) else json.dumps(ring)
    lines = text.splitlines()
    start, last = 0, -1
    for i, ln in enumerate(lines):
        m = re.match(r"(?:\x1b\[[0-9;]*m)?[EWIDV] \((\d+)\)", ln)
        if m:
            # a start begins near 0. Two tasks' lines can stand a millisecond or two out of
            # order inside one start (2026-12-11: `I (3020)` ahead of `I (3019)` behind the
            # loader's line made this leg lose it), so only a fall of more than a second counts
            if int(m.group(1)) + 1000 < last:
                start = i
            last = int(m.group(1))
    return [ln.strip() for ln in lines[start:] if FLT_REPAIRED in ln]


def flt_row(frame_id, bus, name, enabled=True, kbps=None, monitor_ms=200, period_ms=5000):
    flt = {"frame_id": frame_id, "monitor_ms": monitor_ms, "period_ms": period_ms, "group": "default", "enabled": enabled,
           "parameters": [{"name": name, "expression": "B0", "unit": ""}]}
    if bus is not None:
        flt["bus"] = bus
    if kbps is not None:
        flt["bus_kbps"] = kbps
    return flt


def leg_filter():
    """a filter names its bus as a row does: taken on ms, sw and ch, a word that is no bus and a speed without a
    bus refused while it is on, a stored one switched off once"""
    def with_filters(*flts):
        t = tables()
        t["filters"] = list(flts)
        return t

    def said(got):
        return got[1] if isinstance(got[1], str) else json.dumps(got[1])

    def flt_of(cfg, frame_id=FLT_ID):
        return next((f for f in (cfg.get("filters") or []) if f.get("frame_id") == frame_id), {}) if isinstance(cfg, dict) else {}

    for bus in ("sw", "ms", "ch"):
        got = http("/api/autopid/config", "PUT", with_filters(flt_row(FLT_ID, bus, "bus_flt")))
        st, kept = http("/api/autopid/config")
        check("filter: a filter that is on with bus %s is taken and keeps its bus" % bus,
              got[0] == 200 and flt_of(kept).get("bus") == bus and flt_of(kept).get("enabled") is not False, (got[0], said(got)[:140]))
    got = http("/api/autopid/config", "PUT", with_filters(flt_row(FLT_ID, "ch", "bus_flt", kbps=250)))
    st, before = http("/api/autopid/config")
    check("filter: with a speed for its bus (CH CAN at 250 kbit/s) it is taken", got[0] == 200 and flt_of(before).get("bus_kbps") == 250, (got[0], flt_of(before)))
    for what, flt, sentence in (("a word that is no bus (hs)", flt_row(FLT_ID, "hs", "bus_flt"), FLT_NO_BUS),
                                ("a speed and no bus", flt_row(FLT_ID, None, "bus_flt", kbps=250), FLT_NO_SPEED),
                                ("a speed the chip cannot make (MS CAN at 300 kbit/s)", flt_row(FLT_ID, "ms", "bus_flt", kbps=300), FLT_NO_SPEED)):
        got = http("/api/autopid/config", "PUT", with_filters(flt))
        check("filter: a filter that is on with %s is refused, with the filter and the reason" % what,
              got[0] == 400 and sentence in said(got) and "1026C0CB" in said(got), (got[0], said(got)[:140]))
    st, after = http("/api/autopid/config")
    check("filter: the refused tables changed nothing", after == before)
    got = http("/api/autopid/config", "PUT", with_filters(flt_row(FLT_ID, "hs", "bus_flt", enabled=False)))
    st, kept = http("/api/autopid/config")
    check("filter: switched off, the filter with the word that is no bus is accepted and keeps it",
          got[0] == 200 and flt_of(kept).get("bus") == "hs" and flt_of(kept).get("enabled") is False, (got[0], flt_of(kept)))
    for bus in ("obd", None):
        got = http("/api/autopid/config", "PUT", with_filters(flt_row(FLT_ID, bus, "bus_flt")))
        check("filter: with %s it is accepted" % ("bus obd" if bus else "no bus"), got[0] == 200, got)
    # tables as an earlier build stored them: a filter with a speed and no bus was taken until this build,
    # and a word no build knows stands for a file from somewhere else. The route refuses both now, so the
    # tables are written as the file itself; the single-wire filter beside them must stay on
    stored = with_filters(flt_row(FLT_ID, "sw", "bus_flt"), flt_row(0x120, None, "bus_flt_kbps", kbps=250),
                          flt_row(0x121, "hs", "bus_flt_hs"))
    got = http("/api/fs/upload?path=" + CONFIG_PATH, "POST", stored)
    if not check("filter: tables as an earlier build stored them (a filter with a speed and no bus, one with a word that "
                 "is no bus, both on) written as the file", got[0] == 200, got):
        return
    if not check("filter: the unit started on that file (a planned restart)", restart_unit()):
        return
    st, loaded = http("/api/autopid/config")
    lines = repair_lines()
    check("filter: the loader switched those two off and kept what they carried, and one W line of this start says so",
          flt_of(loaded, 0x120).get("enabled") is False and flt_of(loaded, 0x120).get("bus_kbps") == 250 and
          flt_of(loaded, 0x121).get("enabled") is False and flt_of(loaded, 0x121).get("bus") == "hs" and
          len(lines) == 1 and "W (" in lines[0][:16] and "2 filters" in lines[0],
          (flt_of(loaded, 0x120), flt_of(loaded, 0x121), lines[-1][-150:] if lines else "no line"))
    check("filter: the single-wire filter beside them is still on, with its bus",
          flt_of(loaded).get("bus") == "sw" and flt_of(loaded).get("enabled") is not False, flt_of(loaded))
    check("filter: the rest of the tables loaded as written (%d rows, their group)" % len(stored["pids"]),
          isinstance(loaded, dict) and loaded.get("pids") == stored["pids"] and loaded.get("groups") == stored["groups"],
          "%d rows" % len(loaded.get("pids") or []) if isinstance(loaded, dict) else loaded)
    again = restart_unit()
    st, loaded2 = http("/api/autopid/config")
    lines2 = repair_lines()
    check("filter: a second start finds nothing to repair (no such line of that start, the tables the same)",
          again and not lines2 and loaded2 == loaded, lines2[-1:])


#: the simulator's broadcast frames (its profile's): the name, the id, 29-bit, the first data byte
SIM_FRAMES = {"rpm_stream": (0x0C0, False, 0x0C), "speed_stream": (0x1A0, False, None), "status_29b": (0x18FEF100, True, 0xFF)}
#: the slot's definition for 29-bit ids on each bus (the option without its bit 7)
SLOT29 = {"ms": "VTSET_CAN B,01,", "ch": "VTSET_CAN C,01,", "sw": "VTSET_CAN F,01,"}


def sim_frames(on):
    """the simulator's broadcast frames that are sent: nobody acknowledges them while the chip only listens, so
    the simulator repeats the first frame of its queue and ONE id is on the wire of a bus at a time"""
    for name in SIM_FRAMES:
        bench_bus._http(bench_bus.SIM_URL + "/api/ecu/broadcast", "POST", {"name": name, "enabled": name in on})


def sim_queue_on():
    """a request of a row on each bus: the chip is a normal node meanwhile and acknowledges, so the simulator's
    queue moves on to the frame that is switched on now"""
    for bus in OTHER:
        for _ in range(3):
            test_call(bus)
    time.sleep(1.0)


def sim_can_state():
    st = bench_bus.sim_status()
    return {b: (st.get(b + "_can") or {}).get("bridge_state", "own controller") for b in OTHER}


def flt_test(frame_id, bus, monitor_ms=1500):
    body = {"filter": {"frame_id": frame_id, "monitor_ms": monitor_ms, "parameters": [{"expression": "B0"}]}}
    if bus is not None:
        body["filter"]["bus"] = bus
    chip_free.wait(DUT_HP)
    return http("/api/autopid/test", "POST", body, timeout=monitor_ms / 1000.0 + 30)


def pubs_over(names, seconds):
    """how often each parameter was published over a stretch (the stamp of its value moved), one look every 0.3 s;
    with it the bus counters' delta, the changes of bus and where the chip was found"""
    count = {n: 0 for n in names}
    last = {p.get("name"): p.get("ts_us") for p in (stats().get("params") or [])}
    b0 = buses()
    seen = []
    t0 = time.time()
    while time.time() - t0 < seconds:
        time.sleep(0.3)
        a = stats()
        seen.append(((a.get("stats") or {}).get("buses") or {}).get("now"))
        for p in a.get("params") or []:
            n = p.get("name")
            if n in count and p.get("ts_us") is not None and p.get("ts_us") != last.get(n):
                count[n] += 1
                last[n] = p.get("ts_us")
    b1 = buses()
    delta = {b: {k: (b1.get(b) or {}).get(k, 0) - (b0.get(b) or {}).get(k, 0) for k in ("ok", "failed")} for b in ("obd",) + OTHER}
    return count, delta, seen


def leg_listen():
    """a filter listens on its bus (components pull request 15, GitHub issue #1078): MS, single-wire and CH CAN,
    11-bit and 29-bit ids, by the Test route and polled, awake and through the voltage pause"""
    ap, sl = settings("autopid"), settings("sleep_manager")
    below = ap.get("pause_below_mv") or (sl.get("sleep_mv") if ap.get("pause_follow_sleep") else 0) or 0
    previous = {}
    psu = None
    v0 = None
    try:
        # the simulator's frames on the three buses, none on the car's own. Its single-wire transceiver awake
        # from its start: at its default (asleep) the broadcast starts on a sleeping transceiver and the
        # single-wire controller goes bus-off. A simulator before its firmware of 2026-11-27 never came back from
        # that; a newer one is back about a second behind the wake (testing/autopid_bus_bench.md, the traps)
        cur = bench_bus.sim_get("ecu_sim")
        want = {"broadcast_enabled": True, "hs_broadcast": False, "ms_broadcast": True, "sw_broadcast": True, "ch_broadcast": True}
        groups = {"ecu_sim": {k: v for k, v in want.items() if cur.get(k) != v}, "tester_io": {"swcan_mode": "normal"}}
        previous, _ = bench_bus.sim_patch({g: ch for g, ch in groups.items() if ch})
        sim_frames(["rpm_stream"])
        time.sleep(9)
        state = sim_can_state()
        if not check("listen: the simulator sends on MS, single-wire and CH CAN and none of its controllers is off the bus",
                     all(state.get(b) in ("own controller", "active", "warning", "passive") for b in OTHER), state):
            return
        # the Test route: the 11-bit frame on each bus, the window on the bus that is named
        ident, _, first = SIM_FRAMES["rpm_stream"]
        for bus in OTHER:
            st, r = flt_test(ident, bus)
            tr = (r.get("transcript") or "") if isinstance(r, dict) else ""
            slot, where = SLOT[bus]
            check("listen: a Test of a filter on %s catches the simulator's frame (0x%X, first byte %02X)" % (bus, ident, first),
                  st == 200 and isinstance(r, dict) and r.get("ok") and str(r.get("payload", "")).startswith("%02X" % first),
                  r if not isinstance(r, dict) else (r.get("payload"), r.get("error")))
            check("listen: %s: the slot defined, then chosen, then the window (ATCRA, ATCAF0, ATMA), no stored word" % bus,
                  ("VTSET_CAN %s,81," % slot) in tr and where in tr and
                  -1 < tr.find("VTSET_CAN %s," % slot) < tr.find("> ATTP%s" % slot) < tr.find("> ATCRA0C0") < tr.find("> ATMA") and
                  "> ATCAF0" in tr and not any(w in tr for w in ("> STP", "> VTP", "> ATLNK", "> ATSP", "> VTCFG")),
                  tr.replace("\n", " | ")[:260])
            behind = tr[tr.find("> ATMA"):]
            check("listen: %s: behind the window the chip is taken home (the car's protocol) and the slot's definition taken back" % bus,
                  "> ATTP" in behind and -1 < behind.find("> ATTP") < behind.find("> VTSET_CAN %s\n" % slot) and buses().get("now") == "obd",
                  (buses().get("now"), behind.replace("\n", " | ")[:220]))
        for bus in ("obd", None):
            st, r = flt_test(ident, bus, 800)
            check("listen: the same ID %s is not caught: the frame is not on the car's own bus" % ("on bus obd" if bus else "without a bus"),
                  st == 200 and isinstance(r, dict) and not r.get("ok") and "VTSET_CAN" not in (r.get("transcript") or ""),
                  r if not isinstance(r, dict) else (r.get("payload"), r.get("error")))
        for name, got in (("a word that is no bus", flt_test(ident, "hs", 300)),):
            check("listen: a Test of a filter with %s is refused with 400" % name, got[0] == 400, got)
        # the 29-bit frame: the slot is defined for the id's width
        ident29, _, first29 = SIM_FRAMES["status_29b"]
        sim_frames(["status_29b"])
        sim_queue_on()
        for bus in OTHER:
            st, r = flt_test(ident29, bus)
            tr = (r.get("transcript") or "") if isinstance(r, dict) else ""
            check("listen: a Test of a filter on %s catches the 29-bit frame (0x%X), the slot defined for 29-bit IDs" % (bus, ident29),
                  st == 200 and isinstance(r, dict) and r.get("ok") and str(r.get("payload", "")).startswith("%02X" % first29) and SLOT29[bus] in tr,
                  r if not isinstance(r, dict) else (r.get("payload"), r.get("error"), tr.replace("\n", " | ")[:160]))
        # polled: the seven rows and a filter on each of the three buses
        sim_frames(["rpm_stream"])
        sim_queue_on()
        names = ["flt_%s" % b for b in OTHER]
        t = tables()
        t["filters"] = [flt_row(ident, b, "flt_%s" % b, monitor_ms=400, period_ms=0) for b in OTHER]
        st, r = http("/api/autopid/config", "PUT", t)
        if not check("listen: the tables with a filter on each of the three buses beside the seven rows are accepted", st == 200, r):
            return
        time.sleep(2 * PERIOD_MS / 1000.0 + 1)
        rows = [row[0] for row in ROWS]
        rounds = 6
        count, delta, seen = pubs_over(names + rows, rounds * PERIOD_MS / 1000.0)
        vals = values()
        check("listen: every filter is published in every round, with the frame's byte (%d)" % first,
              all(count[n] >= rounds - 1 and vals.get(n) == first for n in names), ({n: count[n] for n in names}, {n: vals.get(n) for n in names}))
        check("listen: the rows of every bus are still answered in every round, no bus counts a failure",
              all(count[n] >= rounds - 1 for n in rows) and all(delta[b]["failed"] == 0 for b in ("obd",) + OTHER), ({n: count[n] for n in rows}, delta))
        say("FACT polled: where the chip was found %s" % {k: seen.count(k) for k in set(seen)})
        # through the voltage pause: the rows wait, a filter on another bus listens on (it sends nothing)
        if not check("listen: a voltage pause is in effect under the supply, it stops requests only, and the unit would not go to sleep within the leg",
                     below > 0 and ap.get("pause_mode") == "requests_only" and not (sl.get("enabled") and (sl.get("sleep_delay_min") or 0) < 3),
                     "pause under %s mV, pause_mode %s, sleep %s after %s min" % (below, ap.get("pause_mode"), sl.get("enabled"), sl.get("sleep_delay_min"))):
            return
        psu = bench_psu.open_psu(None, verbose=False)
        v0 = psu.voltage_setpoint()
        psu.set_voltage(below / 1000.0 - 0.6)
        t0 = time.time()
        paused = False
        while time.time() - t0 < 40 and not paused:
            time.sleep(1)
            paused = bool((stats().get("stats") or {}).get("paused_voltage"))
        check("listen: with the supply at %.1f V the poller pauses" % (below / 1000.0 - 0.6), paused, "%.0f s" % (time.time() - t0))
        time.sleep(2)
        s2 = bench_bus.sim_status()
        count, delta, seen = pubs_over(names + rows, rounds * PERIOD_MS / 1000.0)
        s3 = bench_bus.sim_status()
        check("listen: under the pause no row of any bus is asked: none published, the simulator counts no request and no frame on the car's bus",
              all(count[n] == 0 for n in rows) and delta["obd"] == {"ok": 0, "failed": 0} and s3.get("requests") == s2.get("requests") and
              (s3.get("hs_can") or {}).get("rx_frames") == (s2.get("hs_can") or {}).get("rx_frames"),
              ({n: count[n] for n in rows}, delta["obd"], "requests %s -> %s" % (s2.get("requests"), s3.get("requests"))))
        check("listen: under the pause every filter is still published in every round",
              all(count[n] >= rounds - 1 for n in names) and all(delta[b]["failed"] == 0 for b in OTHER), ({n: count[n] for n in names}, delta))
        # a Test in the pause with nothing of the poller's on another bus: the chip must not stay there
        http("/api/autopid/config", "PUT", tables())
        time.sleep(3)
        for bus in ("sw", "ch"):
            st, r = flt_test(ident, bus, 800)
            found = []
            for _ in range(12):
                found.append(buses().get("now"))
                time.sleep(0.3)
            check("listen: under the pause, behind a Test of a filter on %s the chip is on the car's protocol in every look" % bus,
                  st == 200 and set(found) == {"obd"}, {k: found.count(k) for k in set(found)})
    finally:
        if psu is not None:
            psu.set_voltage(v0)
            psu.close()
        http("/api/autopid/config", "PUT", tables())
        if previous:
            bench_bus.sim_patch(previous)          # one restart of the simulator: its frames and transceiver as found
        bench_bus.sim_tester(swcan="normal")       # the rows on single-wire CAN behind this leg
    t1 = time.time()
    paused = True
    while time.time() - t1 < 60 and paused:
        time.sleep(1)
        paused = bool((stats().get("stats") or {}).get("paused_voltage"))
    check("listen: with the supply back the poller goes on", not paused, "%.0f s" % (time.time() - t1))
    time.sleep(2 * PERIOD_MS / 1000.0 * 4 + 1)     # a row that went unanswered while the simulator restarted had backed off
    delta, _, _ = watch(3 * PERIOD_MS / 1000.0)
    for bus in ("obd",) + OTHER:
        check("listen: the rows on %s are answered again" % bus, delta[bus]["ok"] >= 1 and delta[bus]["failed"] == 0, delta[bus])


def leg_hold():
    """a type init with a word the chip stores: kept as typed, never sent, the rows behind it wait"""
    st, r = http("/api/autopid/config", "PUT", tables())
    if not check("hold: the tables with a bus per row are accepted", st == 200, r):
        return False
    # the settings take the init as it is (an earlier build stored such a one), and it is there after the restart
    if not check("hold: custom_init %s is accepted by the settings and kept as typed across a restart (Automate on, a planned restart)" % HELD_INIT,
                 apply("autopid", {"enabled": True, "custom_init": HELD_INIT}), settings("autopid").get("custom_init")):
        return False
    time.sleep(2 * PERIOD_MS / 1000.0 + 2)
    held = (stats().get("stats") or {}).get("held")
    check("hold: the status names the init and the word (stats.held)", held == {"custom_init": "STP53"}, held)
    rounds = 4
    delta, changes, seen = watch(rounds * PERIOD_MS / 1000.0)
    check("hold: the rows of that type on the car's protocol are not asked (neither answered nor failed)",
          delta["obd"]["ok"] == 0 and delta["obd"]["failed"] == 0, delta["obd"])
    for bus in OTHER:
        rows = len([r for r in ROWS if r[4] == bus])
        check("hold: the rows of that type on %s go on, every one answered" % bus,
              delta[bus]["ok"] >= rows * (rounds - 1) and delta[bus]["failed"] == 0, delta[bus])
    vals = values()
    waiting = [name for name, _, _, _, bus in ROWS if bus is None]
    check("hold: the rows that wait have no value, the others have the simulator's",
          all(vals.get(n) is None for n in waiting) and all(vals.get(name) == want for name, _, _, want, bus in ROWS if bus and want is not None),
          {n: vals.get(n) for n, _, _, _, _ in ROWS})
    st, ring = http("/api/logs/ring", timeout=30)
    text = ring if isinstance(ring, str) else json.dumps(ring)
    check("hold: the unit says so as a W line, with the init and the word", "custom_init holds STP53" in text, text.count("custom_init holds STP53"))
    # a Test of a row that waits is refused with the reason; a row with its Bus chosen, and another type, are asked
    got = test_call(None)
    said = got[1] if isinstance(got[1], str) else json.dumps(got[1])
    check("hold: a Test of a row that waits is refused (409) and names the init, the word and the way out",
          got[0] == 409 and "custom_init holds STP53" in said and "Bus" in said, (got[0], said[:160]))
    st, r = test_call("ms")
    tr = (r.get("transcript") or "") if isinstance(r, dict) else ""
    check("hold: a Test of a row on MS CAN is asked and answered, and nothing of the held init is sent",
          st == 200 and isinstance(r, dict) and r.get("ok") and r.get("value") == 800 and
          not any(w in tr for w in ("> STP", "> VTP", "> ATLNK", "ATSH726")), tr.replace("\n", " | ")[:200])
    st, r = test_call(None, kind="std")
    check("hold: a Test of a standard PID is asked on the car's protocol (its type's init is clean)",
          st == 200 and isinstance(r, dict) and r.get("ok") and r.get("value") == 800, r if not isinstance(r, dict) else (r.get("raw"), r.get("error")))
    chip = chip_nvm.Chip(DUT_HP)
    try:
        chip.cmd("ATE0")
        proto = chip.cmd("ATDPN")
        chip.cmd("ATPC")
    finally:
        chip.close()
    # a preset reads `53 [ST]`; the car's protocol reads 6 (A6 behind a search), a slot of another bus its letter
    check("hold: the chip is not on a preset (ATDPN)", proto.strip() != "" and "[" not in proto and "53" not in proto, proto)
    return True


def leg_pause():
    """the voltage pause covers the rows of every bus"""
    ap, sl = settings("autopid"), settings("sleep_manager")
    below = ap.get("pause_below_mv") or (sl.get("sleep_mv") if ap.get("pause_follow_sleep") else 0) or 0
    psu = bench_psu.open_psu(None, verbose=False)
    v0 = psu.voltage_setpoint()
    try:
        if not check("pause: a voltage pause is in effect under the supply (%.2f V under %.2f V), and the unit would not go to sleep within the leg" % (
                below / 1000.0, v0), below > 0 and v0 * 1000 > below + 300 and not (sl.get("enabled") and (sl.get("sleep_delay_min") or 0) < 2),
                "pause_below_mv %s, follow the sleep voltage %s, sleep %s after %s min" % (
                    ap.get("pause_below_mv"), ap.get("pause_follow_sleep"), sl.get("enabled"), sl.get("sleep_delay_min"))):
            return
        low = below / 1000.0 - 0.6
        s0 = bench_bus.sim_status().get("requests")
        time.sleep(PERIOD_MS / 1000.0 + 0.5)
        s1 = bench_bus.sim_status().get("requests")
        check("pause: polling, the simulator counts the requests", isinstance(s0, int) and isinstance(s1, int) and s1 > s0, "%s -> %s" % (s0, s1))
        psu.set_voltage(low)
        t0 = time.time()
        paused = False
        while time.time() - t0 < 40 and not paused:
            time.sleep(1)
            paused = bool((stats().get("stats") or {}).get("paused_voltage"))
        check("pause: with the supply at %.1f V the poller pauses" % low, paused, "%.0f s" % (time.time() - t0))
        time.sleep(2)                   # a request that was under way ends
        s2 = bench_bus.sim_status().get("requests")
        delta, changes, seen = watch(3 * PERIOD_MS / 1000.0)
        s3 = bench_bus.sim_status().get("requests")
        check("pause: no row of any bus is asked", all(delta[b]["ok"] == 0 and delta[b]["failed"] == 0 for b in ("obd",) + OTHER), delta)
        check("pause: the simulator counts no request on any of its buses", s3 == s2, "%s -> %s" % (s2, s3))
        check("pause: the chip is on the car's protocol and does not change bus", changes == 0 and set(seen) == {"obd"},
              "%d changes, found on %s" % (changes, sorted(set(seen), key=str)))
    finally:
        psu.set_voltage(v0)
        psu.close()
    t1 = time.time()
    paused = True
    while time.time() - t1 < 60 and paused:
        time.sleep(1)
        paused = bool((stats().get("stats") or {}).get("paused_voltage"))
    check("pause: with the supply back at %.1f V the poller goes on" % v0, not paused, "%.0f s" % (time.time() - t1))
    time.sleep(2 * PERIOD_MS / 1000.0 + 1)
    delta, _, _ = watch(3 * PERIOD_MS / 1000.0)
    for bus in ("obd",) + OTHER:
        check("pause: the rows on %s are answered again" % bus, delta[bus]["ok"] >= 2 and delta[bus]["failed"] == 0, delta[bus])


def leg_poll(found_init, after_hold):
    st, r = http("/api/autopid/config", "PUT", tables())
    if not check("poll: the tables with a bus per row are accepted", st == 200, r):
        return False
    if not check("poll: Automate on%s (a planned restart)" % (", the word out of custom_init" if after_hold else ""),
                 apply("autopid", {"enabled": True, "custom_init": found_init})):
        return False
    time.sleep(2 * PERIOD_MS / 1000.0 + 2)
    if after_hold:
        held = (stats().get("stats") or {}).get("held")
        check("poll: with the word out of the init nothing is held, and the rows that waited are asked again (the checks below)", held == {}, held)
    rounds = 6
    delta, changes, seen = watch(rounds * PERIOD_MS / 1000.0)
    vals = values()
    for name, _, _, want, bus in ROWS:
        got = vals.get(name)
        check("poll: %s has a value%s" % (name, "" if want is None else " (%s)" % want), got is not None and (want is None or got == want), got)
    for bus in ("obd",) + OTHER:
        rows = len([r for r in ROWS if (r[4] or "obd") == bus])
        check("poll: %s: every row answered in every round (%d rows)" % (bus, rows),
              delta[bus]["ok"] >= rows * (rounds - 1) and delta[bus]["failed"] == 0, delta[bus])
    per_round = changes / float(rounds)
    say("FACT %d changes of bus in %d rounds of %d rows: %.1f a round (once to each of the three other buses and home = 4)" % (
        changes, rounds, len(ROWS), per_round))
    check("poll: the chip changes bus once per bus a round, not once per row", 3.0 <= per_round <= 5.0, "%.1f" % per_round)
    home = seen.count("obd")
    say("FACT the chip was found on %s in %d looks" % (", ".join("%s %d" % (b, seen.count(b)) for b in sorted(set(seen), key=str)), len(seen)))
    check("poll: between the rounds the chip is on the car's protocol", home * 2 >= len(seen), "%d of %d" % (home, len(seen)))
    return True


def leg_guard(found_live):
    live = sim_set({"hs_enabled": False, "hs_obd11": False, "hs_uds": False, "hs_broadcast": False, "hs_j1939": False})
    if not check("guard: the simulator's HS CAN off, the other buses live", not any(b.startswith("hs") for b in live) and "ms11" in live, " ".join(live)):
        return
    time.sleep(PERIOD_MS / 1000.0 + 1)
    delta, _, _ = watch(4 * PERIOD_MS / 1000.0)
    check("guard: the rows of the car's protocol are not answered", delta["obd"]["ok"] == 0, delta["obd"])
    for bus in OTHER:
        check("guard: the rows on %s are still answered" % bus, delta[bus]["ok"] >= 2 and delta[bus]["failed"] == 0, delta[bus])
    say("FACT with the HS bus silent: paused_bus %s" % (stats().get("stats") or {}).get("paused_bus"))
    live = sim_set({k: True for k in ("hs_enabled", "hs_obd11", "hs_uds")})
    time.sleep(PERIOD_MS / 1000.0 + 6)
    delta, _, _ = watch(3 * PERIOD_MS / 1000.0)
    check("guard: with the HS bus back the rows of the car's protocol are answered again", delta["obd"]["ok"] >= 3, delta["obd"])


def leg_park():
    b0 = buses()
    live = sim_set({"ms_bitrate_kbps": 250})
    if not check("park: the simulator's MS CAN at 250 kbit/s, its rows still ask at 125", "ms11" in live, " ".join(live)):
        return
    t0 = time.time()
    parked = False
    while time.time() - t0 < 25 and not parked:
        time.sleep(1)
        parked = bool((buses().get("ms") or {}).get("parked"))
    b1 = buses()
    check("park: after three CAN ERRORs in a row the rows on MS CAN rest", parked and
          (b1.get("ms") or {}).get("parks", 0) == (b0.get("ms") or {}).get("parks", 0) + 1,
          "%.0f s, %s" % (time.time() - t0, b1.get("ms")))
    st, ring = http("/api/logs/ring", timeout=30)
    text = ring if isinstance(ring, str) else json.dumps(ring)
    check("park: the unit says why, once, as a W line", text.count("requests in a row ended in CAN ERROR") == 1,
          text.count("requests in a row ended in CAN ERROR"))
    # the rows of the other buses went unanswered while the simulator restarted and backed off (four periods):
    # one such period first, or a row is met once in the window (single-wire CAN, 2026-11-11 15:37)
    time.sleep(4 * PERIOD_MS / 1000.0 + 1)
    delta, _, _ = watch(3 * PERIOD_MS / 1000.0)
    check("park: resting, the rows on MS CAN are not answered and the other buses go on",
          delta["ms"]["ok"] == 0 and all(delta[b]["ok"] >= 2 and delta[b]["failed"] == 0 for b in ("obd", "ch", "sw")), delta)
    live = sim_set({"ms_bitrate_kbps": 125})
    t1 = time.time()
    while time.time() - t1 < 45 and (buses().get("ms") or {}).get("parked"):
        time.sleep(1)
    check("park: the rest ends by itself (30 s)", not (buses().get("ms") or {}).get("parked"), "%.0f s after the park began" % (time.time() - t0))
    time.sleep(2 * PERIOD_MS / 1000.0 * 4 + 1)     # the rows had backed off: four periods
    delta, _, _ = watch(3 * PERIOD_MS / 1000.0)
    check("park: with the bus back at its speed the rows on MS CAN are answered again", delta["ms"]["ok"] >= 2 and delta["ms"]["failed"] == 0, delta["ms"])


def leg_app():
    chip = chip_nvm.Chip(DUT_HP)
    try:
        chip.cmd("ATZ", 4.0)            # the firmware sends it as a warm start: the slot definitions are gone
        chip.cmd("ATE0")
        chip.cmd("ATH1")
        proto = chip.cmd("ATDPN")
        reply = chip.cmd("0100", 8.0)
        check("app: an app's 0100 in the middle of it is answered on the car's protocol", "41 00" in reply and proto.strip("A") in ("6", "7", "8", "9"),
              "ATDPN %s, %s" % (proto, reply[:40]))
        paused = (stats().get("stats") or {}).get("paused_client")
        check("app: the poller stays off the chip while the app talks", paused is True, paused)
        chip.cmd("ATPC")
    finally:
        chip.close()
    time.sleep(12 + PERIOD_MS / 1000.0)
    delta, _, _ = watch(3 * PERIOD_MS / 1000.0)
    for bus in ("obd",) + OTHER:
        check("app: ten seconds after its last word the rows on %s are answered again" % bus,
              delta[bus]["ok"] >= 2 and delta[bus]["failed"] == 0, delta[bus])


def raw_tables(rows):
    group = {"name": "default", "enabled": True, "period_ms": PERIOD_MS}
    pids = []
    for name, cmd, init, expr, _, bus in rows:
        row = {"name": name, "type": "custom", "cmd": cmd, "init": init, "group": "default", "period_ms": 0, "enabled": True,
               "parameters": [{"name": name, "expression": expr, "unit": ""}]}
        if bus:
            row["bus"] = bus
        pids.append(row)
    return {"groups": [group], "pids": pids, "filters": []}


def stamps():
    """when each value was last published (the unit's clock, microseconds)"""
    return {p.get("name"): p.get("ts_us") for p in (stats().get("params") or [])}


def raw_rounds(what, rows, rounds=6):
    """A table of `rows` put while the poller runs, then `rounds` rounds watched: every row's value, how many times it
    was published, and its bus's answers and failures counted from the moment the table went in. A row that is refused
    three times in a row backs off to four periods, is then asked at another moment of the round and may pass from then
    on: "has a value" and a count that begins behind the first rounds do not tell such a row from a healthy one."""
    b0 = buses()
    st, r = http("/api/autopid/config", "PUT", raw_tables(rows))
    if not check("raw: %s: the tables with rows that set ATCAF0 are accepted" % what, st == 200, r):
        return
    time.sleep(PERIOD_MS / 1000.0 + 1)      # the first round
    first = stamps()
    seen = {row[0]: set() for row in rows}
    t_end = time.time() + rounds * PERIOD_MS / 1000.0
    while time.time() < t_end:
        for name, ts in stamps().items():
            if name in seen and ts is not None and ts != first.get(name):
                seen[name].add(ts)
        time.sleep(0.3)
    b1, vals = buses(), values()
    for name, cmd, init, _, want, bus in rows:
        check("raw: %s: %s (%s behind %s, %s) has its value (%s) and is published in every round" % (
            what, name, cmd, init, bus or "the car's protocol", want),
            vals.get(name) == want and len(seen[name]) >= rounds - 1, "%s, published %d times in %d rounds" % (vals.get(name), len(seen[name]), rounds))
    for bus in sorted({row[5] or "obd" for row in rows}):
        n = len([row for row in rows if (row[5] or "obd") == bus])
        delta = {k: (b1.get(bus) or {}).get(k, 0) - (b0.get(bus) or {}).get(k, 0) for k in ("ok", "failed")}
        check("raw: %s: %s: no row refused or unanswered since the tables went in (%d rows)" % (what, bus, n),
              delta["ok"] >= n * (rounds - 1) and delta["failed"] == 0, delta)


def leg_raw():
    """rows with the chip's CAN formatting off, and a row with formatting on behind them"""
    st, r = test_call(None, None, "02010C1", "ATCAF0")
    check("raw: a Test of a raw request (ATCAF0, 02010C) shows the simulator's 800 rpm",
          st == 200 and isinstance(r, dict) and r.get("ok") and r.get("value") == 800, r if not isinstance(r, dict) else (r.get("raw"), r.get("error")))
    # The car's protocol alone first: rows of one type on one bus, so nothing puts the baseline back between
    # them, and the row with formatting on is asked behind a raw row in every round. With rows on single-wire
    # CAN the chip leaves and comes home once a round (the baseline both times), which hides a wrong reading
    # of the row that happens to be asked first.
    raw_rounds("the car's protocol alone", [row for row in RAW_ROWS if row[5] is None])
    raw_rounds("with single-wire CAN", RAW_ROWS)
    st, r = test_call(None, kind="std")
    check("raw: a standard PID behind them finds the chip formatting again (the reply without the frame's padding)",
          st == 200 and isinstance(r, dict) and r.get("ok") and r.get("value") == 800 and (r.get("raw") or "").strip() == "7E8 04 41 0C 0C 80",
          r if not isinstance(r, dict) else (r.get("raw"), r.get("error")))


def main():
    # The stage's tunnel may not stand yet: test.ps1 gives it 3 s, and an ssh
    # to the Pi takes 3 to 7 s here whenever the PC has to look the name up
    # (2026-11-22: three starts of this bench lost to that). Up to 40 s for
    # the unit's first answer.
    t_end = time.time() + 40
    while True:
        st, ap = http("/api/settings/autopid", timeout=5)
        st2, oc = http("/api/obd_chip", timeout=5)
        if (isinstance(ap, dict) and isinstance(oc, dict) and oc.get("ready")) or time.time() >= t_end:
            break
        time.sleep(2)
    if not (isinstance(ap, dict) and isinstance(oc, dict) and oc.get("ready")):
        print("AUTOPID BUS FAIL (the unit does not answer at %s, or its chip is not ready)" % DUT_HP)
        return 1
    if not check("Automate is off at the start", not ap.get("enabled")):
        print("AUTOPID BUS FAIL (switch Automate off for the run)")
        return 1
    found_ap = settings("autopid")
    st, found_cfg = http("/api/autopid/config")
    st, h0 = http("/api/restart/history")
    g0 = oc.get("eeprom_guard", {})
    sim0 = sim_groups()
    tester0 = bench_bus.sim_tester()
    snap0 = chip_nvm.snapshot(DUT_HP)
    chip = chip_nvm.Chip(DUT_HP)
    chip.cmd("ATE0")
    links0, proto0 = chip.cmd("ATDPCLK"), chip.cmd("ATDPN")
    chip.cmd("ATPC")
    chip.close()
    say("as found: the chip %s on protocol %s, store %s; %d rows in the tables" % (
        (oc.get("fw") or {}).get("chip"), proto0, g0.get("stored_protocol"), len((found_cfg or {}).get("pids") or []) if isinstance(found_cfg, dict) else -1))
    polling = False
    try:
        live = sim_set(ALL_LIVE)
        if not check("the simulator's four CAN buses are live", all(b in live for b in ("hs11_500", "ms11", "ch11", "sw11")), " ".join(live)):
            raise SystemExit(1)
        time.sleep(9)                   # an interface of a simulator before its 2026-11-11 firmware could answer late
        if "test" in ONLY:
            leg_test()
        if "speed" in ONLY:
            leg_speed(("hs11_500", "ms11", "ch11", "sw11"))
        if "store" in ONLY:
            leg_store()
        if "filter" in ONLY:
            leg_filter()
        held = "hold" in ONLY and leg_hold()
        if any(x in ONLY for x in ("poll", "guard", "park", "pause", "app", "raw", "listen")):
            polling = leg_poll(found_ap.get("custom_init", ""), held)
        if polling and "guard" in ONLY:
            leg_guard(live)
        if polling and "park" in ONLY:
            leg_park()
        if polling and "pause" in ONLY:
            leg_pause()
        if polling and "app" in ONLY:
            leg_app()
        if polling and "raw" in ONLY:
            leg_raw()
        if polling and "listen" in ONLY:
            leg_listen()
    except SystemExit:
        pass
    finally:
        check("Automate as found (a planned restart when it changed)", apply("autopid", {k: found_ap[k] for k in ("enabled", "custom_init")}))
        if isinstance(found_cfg, dict):
            st, r = http("/api/autopid/config", "PUT", found_cfg)
            st, back = http("/api/autopid/config")
            check("the unit's tables as found", st == 200 and back == found_cfg)
        check("the simulator's settings as found", sim_back(sim0, tester0))

    check("Automate's settings read as found", settings("autopid") == found_ap)
    time.sleep(2)
    chip = chip_nvm.Chip(DUT_HP)
    chip.cmd("ATE0")
    links1, proto1 = chip.cmd("ATDPCLK"), chip.cmd("ATDPN")
    chip.cmd("ATPC")
    chip.close()
    check("with Automate off the chip is on the car's protocol and its link table reads as found",
          links1 == links0 and proto1 == proto0 and buses().get("now") == "obd", "ATDPN %s, %s" % (proto1, links1[-48:]))
    snap1 = chip_nvm.snapshot(DUT_HP)
    diff = chip_nvm.diff(snap0, snap1)
    check("the chip's stored cells the same before and after (%d cells)" % len(snap0), not diff, [w for w, _, _ in diff])
    st, oc1 = http("/api/obd_chip")
    g1 = oc1.get("eeprom_guard", {}) if isinstance(oc1, dict) else {}
    check("the chip's stored protocol as found, no protocol save, no refused switch",
          g1.get("stored_protocol") == g0.get("stored_protocol") and g1.get("protocol_saves") == 0 and not g1.get("memory_refused"),
          "%s -> %s, saves %s, memory_refused %s" % (g0.get("stored_protocol"), g1.get("stored_protocol"), g1.get("protocol_saves"), g1.get("memory_refused")))
    st, ring = http("/api/logs/ring", timeout=30)
    text = ring if isinstance(ring, str) else json.dumps(ring)
    e_lines = [ln.strip()[-140:] for ln in text.splitlines() if ln.lstrip("\x1b[0;31m").startswith("E (")]
    check("no E line in the unit's log", not e_lines, e_lines[:3])
    st, h1 = http("/api/restart/history")
    check("the unit rode through", isinstance(h0, dict) and isinstance(h1, dict) and
          h1.get("boot_count") == h0.get("boot_count") + PLANNED[0] and h1.get("unexpected_resets") == h0.get("unexpected_resets"),
          "boot %s -> %s with %d planned" % ((h0 or {}).get("boot_count"), (h1 or {}).get("boot_count") if isinstance(h1, dict) else h1, PLANNED[0]))
    failed = [n for n, ok in CHECKS if not ok]
    print("AUTOPID BUS %s (%d checks, %d failed, %d planned restarts)" % ("PASS" if not failed else "FAIL", len(CHECKS), len(failed), PLANNED[0]))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
