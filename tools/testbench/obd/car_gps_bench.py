#!/usr/bin/env python3
"""The car's own GPS as a position source  ->  CAR GPS PASS / FAIL   (2026-12-11)

Components pull requests 19 and 20 (overkillthemighty) with wican-fw 1117:
a car whose AutoPID table has parameters named `GPS_LAT` and `GPS_LON` (and,
when it has them, `GPS_ALT`, `GPS_SPEED`, `GPS_HEADING`, `GPS_HDOP`) gives
the unit a position (the component `car_gps`), and the setting
`usb_acm_cli.gps_sources` says which source `GET /api/gps` serves: the
first of the list with a live fix (`usb`, `link`, `car`; the default is
`usb,link,car`). The fix that is served is the one published as the `gps_*`
values.

The car here is the PC's PCAN on the unit's bus: frame 0x4A0 carries the
latitude and the longitude (two signed 32-bit counts of microdegrees),
frame 0x4A1 the heading, the speed, the altitude and the dilution of
precision, each every 100 ms. Two CAN filters of the table read them. The
positions are public places (the Eiffel Tower, the Sydney Opera House):
every value is known. ECU sim v2 stays the bench car and acknowledges.

A position of the bench itself (the USB receiver's, when one is on the
connector and sees the sky) is never printed: the log names such a fix by
its source alone.

Legs:
  c0  preflight: the unit, the build knows `gps_sources` (a build before the
      pull requests stops here with a FAIL), the tables and the settings
      saved, the simulator's HS CAN at 500 kbit/s
  c1  the car first (`car,usb,link`, one restart): `GET /api/gps` answers
      `"source":"car"` with the place, the altitude, the speed in m/s, the
      heading and the accuracy (the dilution of precision x 5 m), no
      satellites; the `gps_*` values in `/api/autopid` beside the table's
      own `GPS_*`, no `gps_satellites`; one I line for the first fix and no
      line of the log with the place in it
  c1p the unit's own page, in Chrome (car_gps_page.mjs, skipped with
      --no-page): the GPS card under USB > Settings with the three sources
      in the unit's order, a move and an untick staged into Submit Changes
      and not sent, the Status page's GPS row naming the car
  c2  the position follows the frame (the second place, a southern latitude)
  c3  what is no position: a latitude out of range (the way a table marks a
      reading the car flagged invalid) and 0/0 make no fix, the last one
      stays for 60 s and ends; `gps_latitude` keeps the last known place;
      a good frame brings the fix back
  c4  `usb,link` (one restart): the table still reads `GPS_LAT`, the car is
      never served and publishes no `gps_*` value
  c5  the default `usb,link,car` (one restart): a USB receiver with a fix
      comes before the car (when the bench's receiver sees the sky; the leg
      says which case it met), then with the receiver switched off (one
      more restart) the car is served from the third place of the list
  c6  a list the unit cannot read is refused when it is saved: `usb,sat`,
      `car,car`, `usb,,car` each 400 with its sentence, the stored list as
      it was
  c7  restore: the tables and the settings as found, no E line of the own
      tags, the heap floor, only the planned restarts

usage: car_gps_bench.py [--dut localhost:18081] [--pcan PCAN_USBBUS1]
                        [--usb-wait 45] [--no-page] [--out DIR]
  Runs on the PC (the PCAN, the simulator through sim_net); the unit
  through an ssh tunnel (`ssh -N -L 18081:<its address>:80 rpi001`) or by
  address.
Needs: the main firmware on the unit on the bench AP, ECU sim v2 as the car
on its OBD socket, the PCAN on the unit's bus at 500 kbit/s, the supply
above the sleep voltage; for the page leg node, Chrome and the Playwright
devDependency of tools/webui_preview. About 3 min, three planned restarts
(four when the USB receiver has a fix).
"""
import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import threading
import time

import can

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import bench_bus  # noqa: E402
import pcbench    # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
OWN_TAGS = ("car_gps", "usb_acm_cli", "autopid")
BITRATE = 500000
POS_ID, AUX_ID = 0x4A0, 0x4A1
PLACE_A = (48.858370, 2.294481)         # the Eiffel Tower
PLACE_B = (-33.856784, 151.215297)      # the Sydney Opera House
HEADING, SPEED, ALT, HDOP = 123.4, 57, 35, 1.2
LIVE_S = 60                             # car_gps: a position is live this long
GPS_VALUES = ("gps_latitude", "gps_longitude", "gps_altitude", "gps_speed",
              "gps_heading")
BAD_LISTS = (("usb,sat", 'unknown source "sat"'),
             ("car,car", 'a source twice "car"'),
             ("usb,,car", 'an empty item ""'))


def pos_frame(lat, lon):
    return struct.pack(">ii", int(round(lat * 1e6)), int(round(lon * 1e6)))


def aux_frame():
    return struct.pack(">HBHB", int(round(HEADING * 10)), SPEED, ALT + 1000,
                       int(round(HDOP * 10))) + b"\x00\x00"


def table():
    return {
        "groups": [{"name": "default", "enabled": True, "period_ms": 1000}],
        "pids": [{"name": "EngineRPM", "type": "std", "cmd": "010C",
                  "group": "default",
                  "parameters": [{"name": "EngineRPM", "expression": "[B3:B4]/4",
                                  "unit": "rpm"}]}],
        "filters": [
            {"name": "Car position", "frame_id": POS_ID, "monitor_ms": 300,
             "period_ms": 1000, "group": "default",
             "parameters": [
                 {"name": "GPS_LAT", "expression": "[S0:S3]/1000000", "unit": "deg"},
                 {"name": "GPS_LON", "expression": "[S4:S7]/1000000", "unit": "deg"}]},
            {"name": "Car heading", "frame_id": AUX_ID, "monitor_ms": 300,
             "period_ms": 1000, "group": "default",
             "parameters": [
                 {"name": "GPS_HEADING", "expression": "[B0:B1]/10", "unit": "deg"},
                 {"name": "GPS_SPEED", "expression": "B2", "unit": "km/h"},
                 {"name": "GPS_ALT", "expression": "[B3:B4]-1000", "unit": "m"},
                 {"name": "GPS_HDOP", "expression": "B5/10"}]},
        ]}


class Car(threading.Thread):
    """The car's two frames, each every 100 ms."""

    def __init__(self, channel):
        super().__init__(daemon=True)
        self.bus = can.Bus(interface="pcan", channel=channel, bitrate=BITRATE)
        self.pos = pos_frame(*PLACE_A)
        self.sent = 0
        self.errors = 0
        self.halt = threading.Event()

    def place(self, lat, lon):
        self.pos = pos_frame(lat, lon)

    def _send(self, fid, data):
        try:
            self.bus.send(can.Message(arbitration_id=fid, data=data,
                                      is_extended_id=False), timeout=0.05)
            self.sent += 1
        except can.CanError:
            self.errors += 1

    def run(self):
        while not self.halt.is_set():
            self._send(POS_ID, self.pos)
            self._send(AUX_ID, aux_frame())
            t_end = time.time() + 0.1
            while time.time() < t_end:
                self.bus.recv(0.02)     # keep the adapter's queue empty

    def stop(self):
        self.halt.set()
        self.join(2)
        self.bus.shutdown()


def channel_on_dut_bus(channel, dut):
    """Is this PCAN channel on the unit's bus? Listening only, while the
    unit asks the car one standard request. Also says whether somebody
    already sends the two IDs of this bench."""
    try:
        bus = can.Bus(interface="pcan", channel=channel, bitrate=BITRATE,
                      state=can.BusState.PASSIVE)
    except Exception as e:  # noqa: BLE001  (the driver's own error types)
        return False, "cannot open: %s" % e, set()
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
    ok = 0x7DF in seen and any(0x7E8 <= i <= 0x7EF for i in seen)
    return ok, "ids " + " ".join("%X" % i for i in sorted(seen)[:12]), seen


def gps(dut):
    code, g = dut.api("/api/gps", timeout=5)
    return g if code == 200 and isinstance(g, dict) else {}


def params(dut):
    code, ap = dut.api("/api/autopid", timeout=8)
    out = {}
    if code == 200 and isinstance(ap, dict):
        for p in ap.get("params", []):
            out[p.get("name")] = p.get("value")
    return out


def near(a, b, tol=2e-6):
    return isinstance(a, (int, float)) and abs(a - b) <= tol


def at(g, place, tol=2e-6):
    return bool(g.get("valid")) and near(g.get("latitude"), place[0], tol) and \
        near(g.get("longitude"), place[1], tol)


def shown(g):
    """A fix for the log. Only the car's is a place this bench made up: any
    other source's position is the bench's own and stays out of the log."""
    if not g:
        return "no answer"
    if not g.get("valid"):
        return "valid false"
    if g.get("source") == "car":
        return json.dumps(g)
    return "valid, source %s, the position withheld" % g.get("source")


def wait_for(fn, secs, gap=1.0):
    """Poll `fn` (-> ok, value) until ok or `secs` passed: (ok, value, s)."""
    t0 = time.time()
    val = None
    while True:
        ok, val = fn()
        if ok or time.time() - t0 >= secs:
            return ok, val, time.time() - t0
        time.sleep(gap)


def chip_ready(dut):
    code, oc = dut.api("/api/obd_chip", timeout=4)
    return (code == 200 and isinstance(oc, dict) and oc.get("ready") is True), None


class Stop(Exception):
    """A failed check says why the run cannot go on: the verdict is FAIL."""


def wait_fix(dut, place, secs, source="car"):
    def look():
        g = gps(dut)
        return g.get("source") == source and at(g, place), g
    return wait_for(look, secs)


def page_leg(run, base, out, order):
    node = shutil.which("node")
    if not run.check("c1p_node_on_the_path", bool(node)):
        return
    pr = subprocess.run([node, os.path.join(HERE, "car_gps_page.mjs"),
                         "--base", base, "--out", out, "--order", order],
                        capture_output=True, text=True, timeout=240)
    for ln in pr.stdout.splitlines():
        if ln.startswith(("PASS ", "FAIL ")):
            name, _, detail = ln[5:].partition("  [")
            run.check("c1p " + name, ln.startswith("PASS "), detail[:-1][:300])
    run.check("c1p_page_leg_verdict", "PAGE LEG PASS" in pr.stdout,
              (pr.stderr or "").strip()[-200:])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081",
                    help="host:port of the unit's API (a tunnel on the Pi)")
    ap.add_argument("--pcan", default=bench_bus.PCAN_DUT_BUS)
    ap.add_argument("--usb-wait", type=int, default=45,
                    help="seconds to wait for the USB receiver's fix in c5")
    ap.add_argument("--no-page", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    out = a.out or os.path.join(REPO, "test-reports", "logs",
                                "car_gps_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out, exist_ok=True)
    print("CAR GPS bench: dut=%s pcan=%s out=%s" % (a.dut, a.pcan, out), flush=True)

    run = pcbench.Run("CAR GPS")
    dut = pcbench.Dut(a.dut, own_tags=OWN_TAGS, tasks=("autopid",))
    found = {}
    saved_cfg = None
    car = None
    st0 = None
    exit_code = 1
    try:
        # ---- c0: preflight -------------------------------------------------------
        print("c0 preflight", flush=True)
        info = dut.get("/api/info")
        st0 = dut.get("/api/status")
        dut.as_found()
        print("DUT %s %s" % (info.get("device_id"), info.get("fw_version")), flush=True)
        found["autopid"] = dut.settings("autopid")
        found["usb_acm_cli"] = dut.settings("usb_acm_cli")
        saved_cfg = dut.get("/api/autopid/config")
        for name, obj in (("saved_config.json", saved_cfg), ("saved_settings.json", found)):
            with open(os.path.join(out, name), "w") as f:
                json.dump(obj, f)
        g0 = gps(dut)
        print("as found: gps_sources %r, /api/gps %s" % (
            found["usb_acm_cli"].get("gps_sources"),
            "valid, source %s" % g0.get("source") if g0.get("valid") else "valid false"),
            flush=True)
        if not run.check("c0_the_build_knows_gps_sources",
                         "gps_sources" in found["usb_acm_cli"],
                         "usb_acm_cli: " + ", ".join(sorted(found["usb_acm_cli"]))):
            raise Stop("this build has no gps_sources setting: a build from before "
                       "the pull requests")
        hs = bench_bus._hs(bench_bus.sim_status() or {})
        if not run.check("c0_simulator_hs_can_500k_answers",
                         hs.get("running") and hs.get("bitrate") == BITRATE
                         and hs.get("answers"), json.dumps(hs)):
            raise pcbench.Bench("ECU sim v2 is not the bench car at 500 kbit/s")

        # ---- c1: the car first ---------------------------------------------------
        print("c1 the car first: car,usb,link", flush=True)
        code, body = dut.api("/api/autopid/config", "PUT", table())
        run.check("c1_table_accepted", code == 200, "%s %s" % (code, str(body)[:100]))
        t_up = dut.restart({"autopid": {"enabled": True, "std_enabled": True,
                                        "custom_enabled": True, "specific_enabled": True},
                            "usb_acm_cli": {"gps_sources": "car,usb,link"}})
        ok, _, secs = wait_for(lambda: chip_ready(dut), 60)
        run.check("c1_obd_chip_ready_after_the_restart", ok, "%.0f s" % secs)
        other = "PCAN_USBBUS2" if a.pcan.endswith("1") else "PCAN_USBBUS1"
        pcan = a.pcan
        ok, heard, seen = channel_on_dut_bus(pcan, dut)
        if not ok:
            print("  %s does not hear the unit ask the car (%s): trying %s"
                  % (pcan, heard, other), flush=True)
            time.sleep(2)
            ok2, heard2, seen2 = channel_on_dut_bus(other, dut)
            if ok2:
                pcan, ok, heard, seen = other, True, heard2 + " (the plugs are swapped)", seen2
        if not run.check("c1_pcan_channel_on_the_units_bus", ok, "%s: %s" % (pcan, heard)):
            raise pcbench.Bench("no PCAN channel hears the unit ask the car")
        run.check("c1_nobody_else_sends_the_two_ids", not ({POS_ID, AUX_ID} & seen),
                  " ".join("%X" % i for i in sorted(seen)[:12]))
        car = Car(pcan)
        car.start()
        time.sleep(1.0)
        run.check("c1_frames_acknowledged", car.sent > 10 and car.errors == 0,
                  "sent %d, errors %d" % (car.sent, car.errors))
        ok, g, secs = wait_fix(dut, PLACE_A, 40)
        run.check("c1_fix_served_from_the_car", ok, "%s after %.0f s" % (shown(g), secs))
        run.metric("c1_fix_after_the_unit_answered_s", round(time.time() - t_up, 1), "s")
        # the position's frame and the frame of the optional values are read
        # by two filters, each in its own window: the fix is served with the
        # first position, the other values join it when their frame was read
        ok_opt, g, secs_opt = wait_for(lambda: (near(gps(dut).get("altitude"), ALT, 0.01)
                                                and gps(dut).get("accuracy") == int(HDOP * 5 + 0.5),
                                                gps(dut)), 10)
        run.metric("c1_optional_values_after_the_fix_s", round(secs_opt, 1), "s")
        run.check("c1_altitude_speed_heading",
                  near(g.get("altitude"), ALT, 0.01) and near(g.get("speed"), SPEED / 3.6, 0.01)
                  and near(g.get("heading"), HEADING, 0.01),
                  "altitude %s m, speed %s m/s, heading %s" % (
                      g.get("altitude"), g.get("speed"), g.get("heading")))
        run.check("c1_accuracy_from_the_dilution_of_precision_no_satellites",
                  g.get("accuracy") == int(HDOP * 5 + 0.5) and g.get("satellites") == 0,
                  "accuracy %s m, satellites %s" % (g.get("accuracy"), g.get("satellites")))
        run.check("c1_fix_is_fresh", isinstance(g.get("age_ms"), (int, float))
                  and 0 <= g["age_ms"] < 3000, "age %s ms" % g.get("age_ms"))
        time.sleep(2)
        p = params(dut)
        run.check("c1_table_values_GPS", near(p.get("GPS_LAT"), PLACE_A[0])
                  and near(p.get("GPS_LON"), PLACE_A[1]) and near(p.get("GPS_ALT"), ALT, 0.01)
                  and near(p.get("GPS_SPEED"), SPEED, 0.01)
                  and near(p.get("GPS_HEADING"), HEADING, 0.01)
                  and near(p.get("GPS_HDOP"), HDOP, 0.01),
                  json.dumps({k: v for k, v in p.items() if k.startswith("GPS_")}))
        run.check("c1_published_values_gps", near(p.get("gps_latitude"), PLACE_A[0])
                  and near(p.get("gps_longitude"), PLACE_A[1])
                  and near(p.get("gps_altitude"), ALT, 0.01)
                  and near(p.get("gps_speed"), SPEED, 0.01)
                  and near(p.get("gps_heading"), HEADING, 0.01),
                  json.dumps({k: v for k, v in p.items() if k.startswith("gps_")}))
        run.check("c1_no_satellite_count_from_a_car", p.get("gps_satellites") is None,
                  str(p.get("gps_satellites")))
        run.check("c1_standard_pid_read_between_the_windows",
                  p.get("EngineRPM") is not None, "EngineRPM %s" % p.get("EngineRPM"))
        ring = [ln for ln in dut.ring_lines() if ln not in dut.ring0]
        first = [ln for ln in ring if "car_gps" in ln and "a fix from the car" in ln]
        run.check("c1_one_I_line_for_the_first_fix", len(first) == 1 and first[0].startswith("I ("),
                  "%d line(s): %s" % (len(first), first[-1:]))
        told = [ln for ln in ring if any(s in ln for s in ("48.85", "2.2944", "48858", "22944"))]
        run.check("c1_no_log_line_with_the_place", not told, told[:2])

        if a.no_page:
            print("c1p the unit's own page: skipped (--no-page)", flush=True)
        else:
            print("c1p the unit's own page, in Chrome", flush=True)
            page_leg(run, dut.base, out, "car,usb,link")
            back = dut.settings("usb_acm_cli")
            run.check("c1p_nothing_of_the_page_reached_the_unit",
                      back.get("gps_sources") == "car,usb,link", str(back.get("gps_sources")))

        # ---- c2: the position follows the frame ------------------------------------
        print("c2 the position follows the frame", flush=True)
        car.place(*PLACE_B)
        ok, g, secs = wait_fix(dut, PLACE_B, 12)
        run.check("c2_second_place_served", ok, "%s after %.0f s" % (shown(g), secs))
        time.sleep(1.5)
        p = params(dut)
        run.check("c2_second_place_published", near(p.get("gps_latitude"), PLACE_B[0])
                  and near(p.get("gps_longitude"), PLACE_B[1]),
                  "gps_latitude %s, gps_longitude %s" % (p.get("gps_latitude"),
                                                         p.get("gps_longitude")))

        # ---- c3: what is no position ------------------------------------------------
        print("c3 a latitude out of range, then 0/0: no position", flush=True)
        car.place(91.0, PLACE_B[1])
        t_bad = time.time()
        time.sleep(12)
        g = gps(dut)
        p = params(dut)
        run.check("c3_out_of_range_latitude_decoded_by_the_table", near(p.get("GPS_LAT"), 91.0),
                  "GPS_LAT %s" % p.get("GPS_LAT"))
        run.check("c3_and_refused_as_a_position",
                  g.get("source") == "car" and at(g, PLACE_B) and g.get("age_ms", 0) > 9000,
                  "%s" % shown(g))
        car.place(0.0, 0.0)
        time.sleep(8)
        g = gps(dut)
        p = params(dut)
        run.check("c3_zero_zero_refused_too",
                  near(p.get("GPS_LAT"), 0.0) and near(p.get("GPS_LON"), 0.0)
                  and g.get("source") == "car" and at(g, PLACE_B) and g.get("age_ms", 0) > 17000,
                  "GPS_LAT %s GPS_LON %s, %s" % (p.get("GPS_LAT"), p.get("GPS_LON"), shown(g)))
        last_age = 0
        t_gone = None
        while time.time() - t_bad < LIVE_S + 12:
            g = gps(dut)
            if g.get("valid") and g.get("source") == "car":
                last_age = g.get("age_ms", 0)
            else:
                t_gone = time.time() - t_bad
                break
            time.sleep(1.0)
        run.check("c3_last_position_ends_after_60_s",
                  t_gone is not None and LIVE_S - 3 <= t_gone <= LIVE_S + 6 and last_age > 55000,
                  "gone %s s after the last good frame, the last age %s ms, then %s" % (
                      None if t_gone is None else round(t_gone, 1), last_age, shown(g)))
        if g.get("valid"):
            print("  another source took over (%s): the last known place cannot be told "
                  "from the values" % g.get("source"), flush=True)
        else:
            p = params(dut)
            run.check("c3_gps_latitude_keeps_the_last_known_place",
                      near(p.get("gps_latitude"), PLACE_B[0])
                      and near(p.get("gps_longitude"), PLACE_B[1]),
                      "gps_latitude %s, gps_longitude %s" % (p.get("gps_latitude"),
                                                             p.get("gps_longitude")))
        car.place(*PLACE_A)
        ok, g, secs = wait_fix(dut, PLACE_A, 10)
        run.check("c3_good_frame_brings_the_fix_back", ok,
                  "%s after %.0f s" % (shown(g), secs))

        # ---- c4: the car left out of the list -----------------------------------------
        print("c4 usb,link: the car is never served", flush=True)
        dut.restart({"usb_acm_cli": {"gps_sources": "usb,link"}})
        ok, p, secs = wait_for(lambda: (near(params(dut).get("GPS_LAT"), PLACE_A[0]),
                                        params(dut)), 45)
        run.check("c4_table_still_reads_GPS_LAT", ok,
                  "GPS_LAT %s after %.0f s" % (p.get("GPS_LAT"), secs))
        time.sleep(6)
        g = gps(dut)
        p = params(dut)
        run.check("c4_car_not_served", g.get("source") != "car" and not at(g, PLACE_A, 1e-3),
                  shown(g))
        run.check("c4_car_publishes_no_gps_value",
                  not near(p.get("gps_latitude"), PLACE_A[0], 1e-3)
                  and (g.get("valid") or p.get("gps_latitude") is None),
                  "gps_latitude %s" % ("absent" if p.get("gps_latitude") is None
                                       else "another source's, withheld"
                                       if not near(p.get("gps_latitude"), PLACE_A[0], 1e-3)
                                       else p.get("gps_latitude")))

        # ---- c5: the default order -------------------------------------------------------
        print("c5 the default order usb,link,car", flush=True)
        dut.restart({"usb_acm_cli": {"gps_sources": "usb,link,car"}})
        ok, p, secs = wait_for(lambda: (near(params(dut).get("GPS_LAT"), PLACE_A[0]),
                                        params(dut)), 45)
        run.check("c5_table_reads_GPS_LAT", ok, "after %.0f s" % secs)
        ok_usb, g, secs = wait_for(lambda: (gps(dut).get("source") == "usb", gps(dut)),
                                   a.usb_wait, gap=2.0)
        if ok_usb:
            print("  the USB receiver has a fix (after %.0f s): it comes first" % secs,
                  flush=True)
            time.sleep(5)
            g = gps(dut)
            p = params(dut)
            run.check("c5_live_usb_fix_comes_before_the_cars",
                      g.get("source") == "usb" and not at(g, PLACE_A, 1e-3), shown(g))
            run.check("c5_car_behind_it_publishes_nothing",
                      p.get("gps_latitude") is not None
                      and not near(p.get("gps_latitude"), PLACE_A[0], 1e-3),
                      "gps_latitude is the served source's, withheld"
                      if not near(p.get("gps_latitude"), PLACE_A[0], 1e-3)
                      else "gps_latitude %s" % p.get("gps_latitude"))
            dut.restart({"usb_acm_cli": {"gps": False}})
            ok, g, secs = wait_fix(dut, PLACE_A, 60)
            run.check("c5_receiver_off_car_served_from_the_third_place", ok,
                      "%s after %.0f s" % (shown(g), secs))
        else:
            print("  NOTE: no USB fix within %d s (no receiver on the connector, or no view "
                  "of the sky): 'a USB fix comes before the car's' was not run"
                  % a.usb_wait, flush=True)
            g = gps(dut)
            run.check("c5_no_fix_before_it_car_served_from_the_third_place",
                      g.get("source") == "car" and at(g, PLACE_A), shown(g))
        run.metric("c5_usb_fix_met", 1 if ok_usb else 0)

        # ---- c6: a list the unit cannot read ---------------------------------------------
        print("c6 a list the unit cannot read is refused", flush=True)
        held = dut.settings("usb_acm_cli")
        for bad, sentence in BAD_LISTS:
            doc = dict(held)
            doc["gps_sources"] = bad
            code, r = dut.api("/api/settings/usb_acm_cli", "PUT", doc)
            said = r.get("error", "") if isinstance(r, dict) else str(r)
            run.check("c6_refused_%s" % bad.replace(",", "_"),
                      code == 400 and "gps_sources" in said and sentence in said,
                      "%s %s" % (code, said[:120]))
        now = dut.settings("usb_acm_cli")
        run.check("c6_stored_list_as_it_was",
                  now.get("gps_sources") == held.get("gps_sources"),
                  "%r" % now.get("gps_sources"))
        exit_code = 0
    except Stop as e:
        print("STOP: %s" % e, flush=True)
    except pcbench.Bench as e:
        print("BENCH: %s" % e, flush=True)
        exit_code = 2
    finally:
        # ---- c7: restore ---------------------------------------------------------------
        print("c7 restore", flush=True)
        try:
            if car is not None:
                car.stop()
                run.check("c7_frames_sent_to_the_end", car.errors == 0,
                          "sent %d, errors %d" % (car.sent, car.errors))
            if saved_cfg is not None:
                code, body = dut.api("/api/autopid/config", "PUT", saved_cfg)
                back = dut.get("/api/autopid/config")
                run.check("c7_tables_as_found", code == 200 and back == saved_cfg,
                          "%s %s" % (code, str(body)[:80]))
            if found:
                if any(dut.settings(n) != v for n, v in found.items()):
                    dut.restart(found)
                    time.sleep(8)
                now = {n: dut.settings(n) for n in found}
                run.check("c7_settings_as_found", now == found,
                          "" if now == found else json.dumps(now)[:300])
            if st0 is not None:
                dut.reset_check(run, st0)
                dut.passing_checks(run)
        except pcbench.Bench as e:
            print("BENCH: %s" % e, flush=True)
            exit_code = 2
    if exit_code == 2:
        run.verdict()
        print("CAR GPS FAIL: bench", flush=True)
        return 2
    return run.verdict()


if __name__ == "__main__":
    sys.exit(main())
