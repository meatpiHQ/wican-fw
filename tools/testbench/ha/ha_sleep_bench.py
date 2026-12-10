#!/usr/bin/env python3
"""Home Assistant keeps the device awake, puts it to sleep, and hears that it
sleeps -> HA SLEEP PASS.

Ali, 2026-12-01: "Home Assistant or an app might want to prevent WiCAN from
sleeping, put it to sleep, put it to sleep and wake it after a time, and know
that the device is going to sleep". The firmware side is `.\\test.ps1 sleepapi`
(the bench as the client). This bench is the integration's side on a real
Home Assistant on rpi001 with the bench WiCAN PRO: the entities the
integration makes, its lease on the device, and what Home Assistant shows at
the moment the device goes to sleep.

  p0  the rig: the device has the sleep requests, the supply answers, the
      Home Assistant is up (started here when it is not, with `--integration`
      on a copy of the integration under test), no entry for this device
  p1  the device: a 1 min sleep delay (one planned restart), added to Home
      Assistant; the Keep awake switch (off), the Sleep now button and, with
      the first push, the Sleep state sensor (`awake`); Connected on
  p2  keep awake: the switch on; the device holds a lease of Home
      Assistant's (15 min, by "Home Assistant"); the battery drops under the
      sleep voltage, the delay runs out, the device is awake, the car is
      still polled, and Home Assistant says `countdown` with the time it is
      kept awake until
  p3  the switch off: the device sleeps within seconds; Home Assistant says
      `asleep` and not connected within seconds of that, not after minutes
      of silence, and logs one info line and nothing at warning or error
  p4  the wake by voltage: `awake` and connected again
  p5  the action with a wake time, asked for at 14 V: asleep, Home Assistant
      knows when it wakes; back by itself (`timer_wake`), `awake` again
  p6  the button at 14 V: refused, and Home Assistant says why in plain
      words (a wake time is needed)
  p7  keep awake asked for while the device sleeps: no error, the switch
      stays on, and the device holds the lease after its first push
  p8  restore: the entry removed, the device's settings and webhook as
      found, the supply as found, no unexpected reset, no E line; the Home
      Assistant stopped when this run started it and its installed
      integration back in place

  python tools/testbench/ha/ha_sleep_bench.py --dut localhost:18088 \\
      --dut-ip 10.42.1.41 [--integration <folder with manifest.json>]

Needs: the DUT on the bench AP through rpi001 (the tunnel) and on the
simulator's supply, a Home Assistant on rpi001 (`--ha-install fresh`, the
2026.11 one, or `bench`). Two planned restarts of the unit and three wakes,
about 6 minutes. Without `--integration` the Home Assistant runs the
integration it has installed: red until that release has the sleep requests.
Verdict line: HA SLEEP PASS / FAIL.
"""
import argparse
import datetime
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import ha_admin_password_bench as hap  # noqa: E402  (the Home Assistant installs, the integration swap)
import ha_history_backfill_bench as hb  # noqa: E402
from bench_psu import open_psu  # noqa: E402

check, log = hb.check, hb.log
wait_for = hap.wait_for

V_AWAKE = 14.0      # above the wake voltage (13.2 V) with room for the harness
V_SLEEPY = 12.5     # under the sleep voltage (13.1 V) by the same room
ASLEEP_A = 0.015    # awake about 46 mA, asleep about 4.5 mA at the pin
SETTINGS = ("sleep_manager", "ha_webhooks")
SUFFIXES = {"switch": "_keep_awake", "button": "_sleep_now", "sensor": "_sleep_state",
            "connected": "_connected"}
# the battery alerts (firmware 6.0.0-beta.18 and an integration that reads them)
ALERT_SUFFIXES = {"low": "_battery_low", "protect": "_battery_protect",
                  "protect_time": "_battery_protect_time", "low_time": "_battery_low_time"}


class Rig:
    def __init__(self, dut, psu, ha):
        self.dut, self.psu, self.ha = dut, psu, ha
        self.gate_a = ASLEEP_A
        self.asleep = False
        self.entities = {}

    def sleep_status(self):
        code, r = self.dut.api("/api/sleep", tries=1, timeout=6)
        return r if code == 200 and isinstance(r, dict) else {}

    def wait_asleep(self, secs):
        """seconds until the supply current says asleep; None when it never did"""
        t0 = time.time()
        while time.time() - t0 < secs:
            if self.psu.meas_current() < self.gate_a:
                time.sleep(1.0)
                if self.psu.meas_current() < self.gate_a:
                    self.asleep = True
                    return time.time() - t0 - 1.0
            time.sleep(0.4)
        return None

    def wait_up(self, secs=150):
        t0 = time.time()
        while time.time() - t0 < secs:
            code, _ = self.dut.api("/api/status", tries=1, timeout=4)
            if code == 200:
                self.asleep = False
                return time.time() - t0
            time.sleep(2)
        return None

    def settled(self, uptime_s=25):
        """the unit past its boot grace (a request in the first 15 s of a boot waits)"""
        end = time.time() + uptime_s + 30
        while time.time() < end:
            code, st = self.dut.api("/api/status", tries=1, timeout=5)
            parts = str((st if isinstance(st, dict) else {}).get("uptime", "")).split(":")
            if len(parts) == 3 and all(p.isdigit() for p in parts) and (
                    int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2]) >= uptime_s):
                return
            time.sleep(1)

    def last_restart(self):
        recs = (self.dut.get("/api/restart/history") or {}).get("records") or []
        return max(recs, key=lambda r: r.get("seq") or 0) if recs else {}

    def state(self, what):
        st = self.ha.state(self.entities.get(what) or "") or {}
        return st.get("state"), st.get("attributes") or {}

    def ha_says(self, what, value, secs):
        """Home Assistant's state of an entity is @p value within @p secs; the seconds it took"""
        t0 = time.time()
        while time.time() - t0 < secs:
            if self.state(what)[0] == value:
                return time.time() - t0
            time.sleep(1)
        return None


def e_lines(dut):
    """Every E line in the device's log ring (it survives a warm restart)."""
    code, ring = dut.api("/api/logs/ring", timeout=10)
    if code != 200:
        return None
    lines = ring.get("lines") if isinstance(ring, dict) else ring
    if not isinstance(lines, list):
        lines = str(ring).splitlines()
    out = []
    for ln in lines:
        text = ln if isinstance(ln, str) else (ln.get("text") or ln.get("line") or str(ln))
        text = re.sub(r"\x1b\[[0-9;]*m", "", text).strip()      # the ring keeps the colour codes
        if re.match(r"E \(\d+\)", text) or " E (" in text:
            out.append(text[-150:])
    return out


def stamp(state):
    """A timestamp sensor's state as epoch seconds; 0 for `unknown`."""
    try:
        return int(datetime.datetime.fromisoformat(str(state)).timestamp())
    except ValueError:
        return 0


def entities_of(ha, entry_id, suffixes=None):
    """The entry's entities by what they are (the registry's unique ids)."""
    found = {}
    for ent in ha.ws_call({"type": "config/entity_registry/list"}):
        if ent.get("config_entry_id") != entry_id:
            continue
        for what, suffix in (suffixes or SUFFIXES).items():
            if str(ent.get("unique_id", "")).endswith(suffix):
                found[what] = ent.get("entity_id")
    return found


def ha_log(pi_host, inst, since_line):
    """The integration's lines in the Home Assistant log from @p since_line on."""
    rc, out = hb.pi(pi_host, f"tail -n +{since_line + 1} {inst['config']}/home-assistant.log | "
                             "grep -F custom_components.wican | tail -n 400")
    return out.splitlines() if rc in (0, 1) else []


def ha_log_lines(pi_host, inst):
    rc, out = hb.pi(pi_host, f"wc -l < {inst['config']}/home-assistant.log")
    return int(out.strip()) if out.strip().isdigit() else 0


def polls_in(dut, secs):
    """AutoPID's own word over @p secs: the requests the car answered, and
    whether the voltage pause is on at their end"""
    def read():
        code, a = dut.api("/api/autopid", tries=1, timeout=6)
        a = a if code == 200 and isinstance(a, dict) else {}
        st = a.get("stats") if isinstance(a.get("stats"), dict) else a
        return int(st.get("polls_ok") or 0), bool(st.get("paused_voltage"))
    n0, _ = read()
    time.sleep(secs)
    n1, paused = read()
    return n1 - n0, paused


def service_error(ha, domain, service, data):
    """One action over the websocket API; "" when it was taken, else the error's text."""
    try:
        ha.ws_call({"type": "call_service", "domain": domain, "service": service, "service_data": data})
    except RuntimeError as e:
        return str(e)
    return ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", default="localhost:18088", help="the DUT as reached from here (an ssh tunnel through the Pi)")
    ap.add_argument("--dut-ip", default="10.42.1.41", help="the DUT's address on the bench AP (what Home Assistant uses)")
    ap.add_argument("--pi", default="rpi001")
    ap.add_argument("--ha", default=None, help="the Home Assistant's base URL from here (default: http://<pi LAN ip>:8123)")
    ap.add_argument("--ha-install", choices=sorted(hap.HA_INSTALLS), default="fresh")
    ap.add_argument("--ha-user")
    ap.add_argument("--ha-pass")
    ap.add_argument("--psu", default="auto", help="auto (ECU sim v2's supply), http://host, or an OWON's COM port")
    ap.add_argument("--integration", default=None,
                    help="a folder with the integration under test (manifest.json in it): copied to the Pi for the run, "
                         "the installed one put back afterwards; this run must then be the one that starts the Home Assistant")
    ap.add_argument("--keep-ha", action="store_true", help="leave the Home Assistant running and the run's integration in place")
    args = ap.parse_args()
    inst = hap.HA_INSTALLS[args.ha_install]
    cc = f"{inst['config']}/custom_components"

    dut = hb.Dut(args.dut)
    t_start = time.time()
    found, reg_before = {}, None
    unexpected0, ring0 = None, []
    ha, entry_id, psu, v_found, rig = None, None, None, None, None
    started_ha = swapped = False

    try:
        # ---- p0 the rig -------------------------------------------------------------------
        print("== p0 the rig")
        info = dut.get("/api/info")
        device_id = info.get("device_id")
        s0 = dut.get("/api/sleep")
        check("[p0] the device has the sleep requests (`keep_awake_s` on GET /api/sleep)", "keep_awake_s" in s0,
              f"{info.get('fw_version') or info.get('version')}")
        if "keep_awake_s" not in s0:
            raise RuntimeError("a firmware without the sleep requests (6.0.0-beta.17 has them)")
        unexpected0 = dut.get("/api/restart/history").get("unexpected_resets", 0)
        ring0 = e_lines(dut) or []
        psu = open_psu(args.psu)
        v_found = psu.voltage_setpoint()
        psu.set_voltage(V_AWAKE)

        rc, pi_lan = hb.pi(args.pi, "hostname -I | awk '{print $1}'")
        ha = hb.Ha(args.ha or f"http://{pi_lan.strip().splitlines()[-1]}:8123")
        user, pw = args.ha_user, args.ha_pass
        if not (user and pw):
            if inst["login"]:
                rc, out = hb.pi(args.pi, f"cat {inst['login']}")
                cred = json.loads(out)
                user, pw = cred.get("username") or cred.get("user"), cred.get("password")
            elif os.path.exists(hb.CRED_FILE):
                with open(hb.CRED_FILE) as f:
                    cred = json.load(f)
                user, pw = cred.get("user"), cred.get("password")
        if not (user and pw):
            raise RuntimeError("no Home Assistant login: --ha-user / --ha-pass")
        rc, active = hb.pi(args.pi, f"systemctl is-active {inst['unit']}")
        running = active.strip() == "active"
        rc, left = hb.pi(args.pi, f"test -d {cc}/wican.installed && echo left")
        if "left" in left and not running:
            hb.pi(args.pi, f"rm -rf {cc}/wican && mv {cc}/wican.installed {cc}/wican")
            log("an earlier run left its copy of the integration in place: the installed one is back")
        if args.integration:
            src = os.path.abspath(args.integration)
            if not os.path.isfile(os.path.join(src, "manifest.json")):
                raise RuntimeError(f"--integration: no manifest.json in {src}")
            if running:
                raise RuntimeError(f"--integration: {inst['unit']} is running; this run must be the one that starts it")
            hap.swap_integration(args, inst, src)
            swapped = True
        rc, has = hb.pi(args.pi, f"test -f {cc}/wican/sleep.py && grep -c async_request_sleep {cc}/wican/sleep.py")
        check("[p0] the integration on the Pi has the sleep requests", has.strip().isdigit() and int(has.strip()) > 0,
              f"{cc}/wican" + ("" if swapped else " (the installed one: --integration puts another in for the run)"))
        if not running:
            log(f"{inst['unit']} is not running: starting it for this run")
            hb.pi(args.pi, f"sudo -n systemd-run --unit={inst['unit']} --collect -p User=meatpi "
                           f"-p WorkingDirectory=/home/meatpi {inst['bin']} -c {inst['config']}")
            started_ha = True
        wait_for(ha.up, 240, 5)
        check("[p0] Home Assistant answers", ha.up(), f"{ha.base} ({args.ha_install}: {inst['unit']})")
        if not ha.up():
            raise RuntimeError("no Home Assistant")
        if started_ha:
            time.sleep(20)              # the integrations finish loading behind the first answer
        ha.login(user, pw)
        code, cfg = ha.call("/api/config")
        log(f"Home Assistant {cfg.get('version') if isinstance(cfg, dict) else '?'}")
        titles = (args.dut_ip, f"wican_{device_id}.local")
        for e in [e for e in ha.entries() if e.get("title") in titles]:
            code, _ = ha.call(f"/api/config/config_entries/entry/{e['entry_id']}", method="DELETE")
            log(f"an entry for this device was there ({e.get('title')}): removed for the run ({code})")
            time.sleep(5)
        rig = Rig(dut, psu, ha)

        # ---- p1 the device and its entities ---------------------------------------------
        print("== p1 the device in Home Assistant")
        for name in SETTINGS:
            found[name] = dut.settings(name)
        code, reg_before = dut.api("/api/webhook")
        reg_before = reg_before if code == 200 and isinstance(reg_before, dict) else {}
        log("as found: sleep_manager " + json.dumps(found["sleep_manager"]))
        sm = dict(found["sleep_manager"])
        sm.update({"enabled": True, "sleep_mv": 13100, "wake_mv": 13200, "sleep_delay_min": 1,
                   "periodic_wakeup": False})
        if sm != found["sleep_manager"]:
            dut.put_settings("sleep_manager", sm)
            check("[p1] a 1 min sleep delay staged (one planned restart)", dut.submit_and_wait())
        rig.settled()
        awake_a = psu.meas_current()
        rig.gate_a = min(ASLEEP_A, awake_a / 2)
        log_from = ha_log_lines(args.pi, inst)
        entry_id = ha.add_entry(args.dut_ip)
        check("[p1] the device is added to Home Assistant", bool(entry_id), str(entry_id))

        def all_there():
            rig.entities = entities_of(ha, entry_id)
            return len(rig.entities) == len(SUFFIXES)

        wait_for(all_there, 90, 3)
        check("[p1] the Keep awake switch, the Sleep now button and the Sleep state sensor are there",
              len(rig.entities) == len(SUFFIXES), json.dumps(rig.entities))
        if len(rig.entities) != len(SUFFIXES):
            raise RuntimeError("the entities of the sleep requests are missing: nothing more to run")
        took = rig.ha_says("sensor", "awake", 60)
        check("[p1] Sleep state `awake`, the switch off, Connected on",
              took is not None and rig.state("switch")[0] == "off" and rig.state("connected")[0] == "on",
              f"sensor {rig.state('sensor')[0]}, switch {rig.state('switch')[0]}, connected {rig.state('connected')[0]}")

        # the battery alerts: their entities come with the device's first push that carries the
        # keys. An integration without them (an older one installed on the Pi) is not asked.
        rc, has = hb.pi(args.pi, f"grep -c BATTERY_LOW_KEY {cc}/wican/const.py")
        if "battery_low_last" in s0 and has.strip().isdigit() and int(has.strip()) > 0:
            alerts = {}

            def alerts_there():
                alerts.update(entities_of(ha, entry_id, ALERT_SUFFIXES))
                return len(alerts) == len(ALERT_SUFFIXES)

            wait_for(alerts_there, 90, 3)
            sl = rig.sleep_status()
            pr, last = sl.get("protect") or {}, sl.get("battery_low_last") or {}
            said = {k: (ha.state(e) or {}).get("state") for k, e in alerts.items()}
            want = {"low": "on" if sl.get("battery_low") else "off", "protect": "on" if pr.get("active") else "off"}
            check("[p1] the battery alerts: Battery low and Battery protection are there and say what the device says",
                  all(said.get(k) == v for k, v in want.items()), f"{json.dumps(said)}, the device: {json.dumps(want)}")
            check("[p1] and the two records carry the device's times (`unknown` for a time of 0)",
                  len(alerts) == len(ALERT_SUFFIXES) and stamp(said.get("protect_time")) == (pr.get("time") or 0)
                  and stamp(said.get("low_time")) == (last.get("time") or 0),
                  f"protection {said.get('protect_time')} (the device {pr.get('time')}), "
                  f"low {said.get('low_time')} (the device {last.get('time')})")
        else:
            log("the battery alerts are not checked: the device or the integration under test has none")

        # ---- p2 keep awake ---------------------------------------------------------------
        print("== p2 keep awake")
        polls_at_14v, _ = polls_in(dut, 5)
        code, _ = ha.call("/api/services/switch/turn_on", {"entity_id": rig.entities["switch"]})
        st = rig.sleep_status()
        check("[p2] the switch on: the device holds Home Assistant's lease of 15 min",
              code == 200 and rig.state("switch")[0] == "on" and 840 <= st.get("keep_awake_s", 0) <= 900
              and st.get("keep_awake_by") == "Home Assistant",
              f"{code}, lease {st.get('keep_awake_s')} s by {st.get('keep_awake_by')!r}")
        psu.set_voltage(V_SLEEPY)
        time.sleep(75)
        st = rig.sleep_status()
        check("[p2] 75 s under the sleep voltage, the 1 min delay over: the device is awake under the lease",
              psu.meas_current() >= rig.gate_a and st.get("pending") == "delay" and st.get("keep_awake_s", 0) > 0,
              f"{psu.meas_current() * 1000:.0f} mA, " + json.dumps({k: st.get(k) for k in ("pending", "sleep_in_s", "keep_awake_s")}))
        # the lease Home Assistant asks for keeps the car polled (2026-12-01); a unit whose AutoPID
        # asks nothing (off, no car on the bench) has nothing to show here
        if polls_at_14v >= 3:
            n, paused = polls_in(dut, 5)
            check("[p2] and the car is still polled under the sleep voltage (the switch asks for it)",
                  n >= 3 and not paused and st.get("keep_awake_poll") is True
                  and rig.state("switch")[1].get("polling") is True,
                  f"{n} answers in 5 s, paused_voltage {paused}, keep_awake_poll {st.get('keep_awake_poll')}, "
                  f"the switch's polling {rig.state('switch')[1].get('polling')}")
        else:
            log(f"AutoPID asks nothing on this unit ({polls_at_14v} answers in 5 s at 14 V): polling under the lease not checked")
        state, attrs = rig.state("sensor")
        check("[p2] Home Assistant says `countdown`, with the cause and until when it is kept awake",
              state == "countdown" and attrs.get("cause") == "delay" and bool(attrs.get("kept_awake_until")),
              f"{state} {json.dumps({k: attrs.get(k) for k in ('cause', 'sleeps_at', 'kept_awake_until')})}")

        # ---- p3 the switch off: asleep, and Home Assistant knows at once ---------------------
        print("== p3 the switch off")
        code, _ = ha.call("/api/services/switch/turn_off", {"entity_id": rig.entities["switch"]})
        t_off = time.time()
        took = rig.wait_asleep(40)
        check("[p3] the switch off: the device sleeps within seconds (its delay ran out under the lease)",
              code == 200 and took is not None and took <= 30,
              f"asleep {took:.0f} s after it" if took is not None else "still awake after 40 s")
        said = rig.ha_says("sensor", "asleep", 20)
        since_off = time.time() - t_off
        check("[p3] Home Assistant says `asleep` and not connected within seconds, not after minutes of silence",
              said is not None and rig.state("connected")[0] == "off" and since_off < 60,
              f"sensor {rig.state('sensor')[0]}, connected {rig.state('connected')[0]}, {since_off:.0f} s after the switch")
        lines = ha_log(args.pi, inst, log_from)
        slept = [ln for ln in lines if "went to sleep" in ln]
        # (the firmware releases on GitHub are not the device's business)
        loud = [ln for ln in lines if (" WARNING " in ln or " ERROR " in ln) and "github_releases" not in ln]
        check("[p3] one info line in Home Assistant's log, with the cause", len(slept) == 1 and "(delay)" in slept[0],
              (slept[-1][-110:] if slept else "no such line"))
        check("[p3] nothing at warning or error from the integration since the device was added", not loud,
              "; ".join(ln[-140:] for ln in loud[:3]))

        # ---- p4 the wake by voltage --------------------------------------------------------
        print("== p4 the wake by voltage")
        psu.set_voltage(V_AWAKE)
        back = rig.wait_up()
        took = rig.ha_says("sensor", "awake", 90)
        check("[p4] the device is back and Home Assistant says `awake` and connected",
              back is not None and took is not None and rig.state("connected")[0] == "on",
              (f"back after {back:.0f} s, " if back is not None else "the device did not come back, ")
              + f"sensor {rig.state('sensor')[0]}, connected {rig.state('connected')[0]}")

        # ---- p5 the action with a wake time ------------------------------------------------
        print("== p5 sleep with a wake time, from Home Assistant")
        rig.settled()
        ha_device = ha.device_id_for(entry_id)
        wake_s = 45
        t_req = time.time()
        err = service_error(ha, "wican", "sleep", {"device_id": ha_device, "wake_after": {"seconds": wake_s}})
        took = rig.wait_asleep(45)
        check("[p5] `wican.sleep` with a wake time of 45 s at 14 V: taken, the device asleep",
              err == "" and took is not None, err or (f"asleep {took:.0f} s after it" if took is not None else "still awake"))
        said = rig.ha_says("sensor", "asleep", 20)
        state, attrs = rig.state("sensor")
        check("[p5] Home Assistant says `asleep`, asked for, and when it wakes",
              said is not None and attrs.get("cause") == "request" and bool(attrs.get("wakes_at")),
              f"{state} {json.dumps({k: attrs.get(k) for k in ('cause', 'wakes_at')})}")
        back = rig.wait_up(wake_s + 90)
        total = time.time() - t_req
        rec = rig.last_restart() if back is not None else {}
        check("[p5] back by itself at its time: a planned `timer_wake` restart",
              back is not None and wake_s <= total <= wake_s + 70 and rec.get("planned_reason") == "timer_wake",
              f"answering again {total:.0f} s after the action, {rec.get('planned_reason')}")
        took = rig.ha_says("sensor", "awake", 90)
        check("[p5] Home Assistant says `awake` again", took is not None and rig.state("connected")[0] == "on",
              f"sensor {rig.state('sensor')[0]}, connected {rig.state('connected')[0]}")

        # ---- p6 the button, refused in plain words -------------------------------------------
        print("== p6 the button at 14 V")
        rig.settled()
        err = service_error(ha, "button", "press", {"entity_id": rig.entities["button"]})
        time.sleep(6)
        # the error's text is cut after 200 characters: its beginning, or the key, tells it
        check("[p6] Sleep now at 14 V is refused and Home Assistant says why (the battery is not under the wake-up voltage)",
              ("not under the wake-up voltage" in err or "sleep_needs_wake_time" in err) and psu.meas_current() >= rig.gate_a,
              err[-170:] or "the press was taken")

        # ---- p7 keep awake asked for while the device sleeps ---------------------------------
        print("== p7 keep awake asked for while the device sleeps")
        err = service_error(ha, "wican", "sleep", {"device_id": ha_device, "wake_after": {"seconds": 40}})
        took = rig.wait_asleep(45)
        check("[p7] the device is asleep again (a wake time of 40 s)", err == "" and took is not None, err)
        err = service_error(ha, "switch", "turn_on", {"entity_id": rig.entities["switch"]})
        check("[p7] the switch on while it sleeps: no error, it stays on", err == "" and rig.state("switch")[0] == "on",
              err or rig.state("switch")[0])
        back = rig.wait_up(140)

        def leased():
            return rig.sleep_status().get("keep_awake_by") == "Home Assistant"

        got = wait_for(leased, 90, 3)
        st = rig.sleep_status()
        check("[p7] awake again, the device holds the lease after its first pushes",
              back is not None and bool(got) and st.get("keep_awake_s", 0) > 0,
              f"lease {st.get('keep_awake_s')} s by {st.get('keep_awake_by')!r}")
        err = service_error(ha, "switch", "turn_off", {"entity_id": rig.entities["switch"]})
        time.sleep(3)
        check("[p7] the switch off: the lease ended on the device", err == "" and rig.sleep_status().get("keep_awake_s") == 0,
              err or str(rig.sleep_status().get("keep_awake_s")))
    except Exception as e:  # noqa: BLE001
        check("the run went through", False, f"{type(e).__name__}: {e}")
    finally:
        # ---- p8 restore -----------------------------------------------------------------
        print("== p8 restore")
        try:
            if psu is not None:
                psu.set_voltage(V_AWAKE)
                if rig is not None and rig.asleep:
                    rig.wait_up(150)
            if ha is not None and ha.token and entry_id:
                code, _ = ha.call(f"/api/config/config_entries/entry/{entry_id}", method="DELETE")
                log(f"the entry this run added is removed: {code}")
                time.sleep(8)
            if reg_before is not None:
                if reg_before.get("url"):
                    dut.api("/api/webhook", "POST", {"url": reg_before["url"], "enabled": bool(reg_before.get("enabled", True)),
                                                    "interval": reg_before.get("interval", hb.PUSH_INTERVAL),
                                                    "manual_override": False})
                elif dut.get("/api/webhook").get("url"):
                    code, _ = dut.api("/api/webhook", "DELETE")
                    log(f"the webhook registration deleted (none was there before): {code}")
            changed = False
            for name in SETTINGS:
                if name in found and found[name] != dut.settings(name):
                    dut.put_settings(name, found[name])
                    changed = True
            if changed:
                check("[p8] the settings as found and the planned restart", dut.submit_and_wait())
            if found:
                check("[p8] nothing is kept awake and nothing was asked for on the device",
                      dut.get("/api/sleep").get("keep_awake_s") == 0 and dut.get("/api/sleep").get("pending") == "none",
                      json.dumps({k: dut.get("/api/sleep").get(k) for k in ("keep_awake_s", "pending")}))
            ring_end = e_lines(dut)
            new_e = [ln for ln in (ring_end or []) if ln not in ring0]
            check("[p8] no E line on the device during the run", ring_end is not None and not new_e, "; ".join(new_e[:4]))
            if unexpected0 is not None:
                hist1 = dut.get("/api/restart/history")
                check("[p8] no unexpected reset", hist1.get("unexpected_resets", 0) == unexpected0,
                      f"{unexpected0} -> {hist1.get('unexpected_resets')}")
            if psu is not None and v_found is not None:
                psu.set_voltage(v_found)
                log(f"supply: {v_found:.2f} V as found")
                psu.close()
            if started_ha and not args.keep_ha:
                hb.pi(args.pi, f"sudo -n systemctl stop {inst['unit']}")
                log(f"{inst['unit']} stopped (this run started it)")
            if swapped and not args.keep_ha:
                time.sleep(3)
                rc, out = hb.pi(args.pi, f"test -d {cc}/wican.installed && rm -rf {cc}/wican && mv {cc}/wican.installed {cc}/wican "
                                         f"&& grep -c version {cc}/wican/manifest.json")
                check("[p8] the installed integration is back in place", rc == 0, out.strip()[:80])
            elif swapped:
                log(f"the run's copy of the integration stays in place (--keep-ha): the installed one is {cc}/wican.installed")
        except Exception as e:  # noqa: BLE001
            check("[p8] restore", False, f"{type(e).__name__}: {e}")
        print(f"{round(time.time() - t_start)} s")
        if hb.fails:
            print(f"HA SLEEP FAIL: {len(hb.fails)} failed: " + "; ".join(hb.fails[:6]))
        else:
            print("HA SLEEP PASS")
    return 1 if hb.fails else 0


if __name__ == "__main__":
    sys.exit(main())
