#!/usr/bin/env python3
"""A connection that stays open between two pushes, on the road (issue 1042).

The claim: with "Keep connection open" the Home Assistant webhook keeps its
period over the ESPNetLink's mobile network as at home, and a change between
the two networks costs a new connection and no more.

The far ends are keep_open_bench.py's, here on a server with a public address
(betty), because the car is away from the bench's network for most of it. The
unit is not asked anything while it is away: the far end logs every push with
the connection it came on and a print of the sender's address (never the
address), and the unit's own counters are read once it is home again.

Rig: the DUT on the bench AP with an ESPNetLink on its USB port (registered on
LTE), rpi001 with the access point's daemon (bench_ap_net.sh up), betty over
ssh (python3 with cryptography; ports --port + 1 to + 9 open).

Legs (the webhook every second over https unless said):
  e0  as found; the dongle is there
  e1  at home: the period, one connection, from the home address
  e2  the home network goes away: the pushes go on over LTE on a new
      connection; the gap; the period there
  e3  home again: back on the home address, on a new connection; the gap
  e4  away, a push every 60 s for --idle-min minutes: does the mobile network
      keep a connection that is idle for a minute? Whatever it does, no push
      is lost. A measurement: the number of connections
  e5  away, a push every second while the far end's network loses the
      connection once: sent again on a new one
  e9  everything as found (restart)

  python tools/testbench/wifi/espnetlink_keep_open_bench.py --dut localhost:18086
      [--pi rpi001] [--server betty] [--mode usb_rndis|wifi_modem]
      [--port 8500] [--idle-min 12] [--only e1,e2]

Prints `ESPNL KEEP OPEN PASS`. Written 2026-12-16.
"""
import argparse
import json
import os
import re
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "lib"), os.path.join(HERE, "..", "ha")]
import keep_open_bench as ko  # noqa: E402
import pcbench  # noqa: E402
import push_fail_reason_bench as far  # noqa: E402

LEGS = ("e1", "e2", "e3", "e4", "e5")


class Road:
    def __init__(self, a):
        self.a = a
        self.run = pcbench.Run("ESPNL KEEP OPEN")
        self.dut = pcbench.Dut(a.dut, own_tags=("ha_webhooks", "http_client_manager", "espnetlink"),
                               tasks=("ha_webhook",))
        self.pi = far.Pi(a.pi)
        self.srv = far.Pi(a.server, work=ko.WORK, src=ko.SERVER_SRC, ports=ko.PORTS)
        self.ip = ""            # the server's public address: never printed
        self.route = False
        self.iface = ""

    def ap(self, cmd):
        rc, out = self.pi.run(f"{ko.AP_CLI} '{cmd}' --wait 1.5 2>/dev/null")
        return out if rc == 0 else ""

    def log(self):
        _, txt = self.srv.run(f"cat {ko.WORK}/log")
        ev = [json.loads(x) for x in txt.splitlines() if x.startswith("{") and x.endswith("}")]
        return [e for e in ev if e["port"] == ko.EC]

    def register(self, interval):
        code, r = self.dut.api("/api/webhook", "POST", {
            "url": f"https://{self.ip}:{self.a.port + ko.EC}/api/webhook/keepopen", "enabled": True,
            "interval": interval})
        if code not in (200, 201):
            raise pcbench.Bench(f"registration: HTTP {code} {str(r)[:120]}")

    def wait_home(self, secs=240):
        t0 = time.time()
        while time.time() - t0 < secs:
            code, _ = self.dut.api("/api/status", timeout=4)
            if code == 200:
                return True
            time.sleep(3)
        raise pcbench.Bench(f"the DUT is not back home after {secs} s")

    def clock(self):
        """The server's clock, in which the log is written."""
        return float(self.srv.run("date +%s.%N")[1].strip())


def part(ev, t0, t1):
    """What the far end saw from t0 to t1: summary() and the senders."""
    inside = [e for e in ev if t0 <= e["t"] < t1]
    r = ko.summary(inside)
    r["from"] = sorted({e["who"] for e in ev if e["ev"] == "open" and
                        e["c"] in {x["c"] for x in inside if x["ev"] == "req"}})
    return r


def gap_at(ev, t):
    """The time between the last push before the change at `t` settled and the
    first one on the next connection."""
    req = sorted((e for e in ev if e["ev"] == "req"), key=lambda e: e["t"])
    for x, y in zip(req, req[1:]):
        if y["t"] > t and y["c"] != x["c"]:
            return y["t"] - x["t"]
    return None


def road(b, want):
    run, dut, a = b.run, b.dut, b.a
    s0 = dut.get("/api/webhook")
    b.srv.run(f"truncate -s 0 {ko.WORK}/log")
    home = None

    if want("e1") or want("e2") or want("e3"):
        b.register(1)
        time.sleep(8)
        t0 = b.clock()
        time.sleep(60)
        t1 = b.clock()
        r = part(b.log(), t0, t1)
        home = r["from"]
        print("  e1 at home: " + json.dumps({k: v for k, v in r.items() if k != "from"}), flush=True)
        run.check("e1_home_every_second_on_one_connection", r["conns"] == 1 and r["twice"] == 0
                  and ko.near(r["mean"], 1), f"mean {r['mean']} s, longest {r['longest']} s")

    if want("e2") or want("e3"):
        b.ap("ap off")
        try:
            t_off = b.clock()
            time.sleep(180)
            t_on = b.clock()
        finally:
            b.ap("ap on")
        ev = b.log()
        gap = gap_at(ev, t_off)
        r = part(ev, t_on - 60, t_on)
        print("  e2 away: " + json.dumps({k: v for k, v in r.items() if k != "from"}), flush=True)
        run.check("e2_goes_on_over_the_mobile_network", r["reqs"] >= 30 and r["from"] and r["from"] != home,
                  f"{r['reqs']} pushes in the last minute away, another sender: {r['from'] != home}")
        run.check("e2_every_second_there", ko.near(r["period"], 1, 5) and r["twice"] <= 1,
                  f"median {r['period']} s, mean {r['mean']} s, longest {r['longest']} s on {r['conns']}")
        run.metric("gap_home_to_mobile", round(gap, 1) if gap else -1, "s")
        b.wait_home()
        time.sleep(90)
        t_end = b.clock()
        ev = b.log()
        gap = gap_at(ev, t_on)
        r = part(ev, t_end - 30, t_end)
        print("  e3 home again: " + json.dumps({k: v for k, v in r.items() if k != "from"}), flush=True)
        run.check("e3_back_on_the_home_network", r["from"] == home and r["conns"] == 1
                  and ko.near(r["mean"], 1), f"mean {r['mean']} s, longest {r['longest']} s")
        run.metric("gap_mobile_to_home", round(gap, 1) if gap else -1, "s")

    if want("e4"):
        b.register(60)
        b.ap("ap off")
        try:
            time.sleep(90)
            t0 = b.clock()
            time.sleep(a.idle_min * 60)
            t1 = b.clock()
        finally:
            b.ap("ap on")
        r = part(b.log(), t0, t1)
        print("  e4 every 60 s away: " + json.dumps({k: v for k, v in r.items() if k != "from"}), flush=True)
        run.check("e4_no_push_lost_at_60_s", r["reqs"] >= a.idle_min - 1 and r["longest"] < 70 and r["twice"] <= 1,
                  f"{r['reqs']} in {a.idle_min} min, longest gap {r['longest']} s")
        run.metric("connections_for_the_60_s_pushes", f"{r['conns']} for {r['reqs']}")
        b.wait_home()

    if want("e5"):
        b.register(1)
        b.ap("ap off")
        try:
            time.sleep(90)
            t0 = b.clock()
            time.sleep(8)   # the gap lies between two pushes that count
            b.srv.run(f"touch {ko.WORK}/forget")
            time.sleep(40)
            t1 = b.clock()
        finally:
            b.ap("ap on")
        r = part(b.log(), t0, t1)
        print("  e5 forgotten away: " + json.dumps({k: v for k, v in r.items() if k != "from"}), flush=True)
        run.check("e5_sent_again_on_a_new_connection", r["conns"] == 2 and r["twice"] <= 1 and 2 < r["longest"] < 12
                  and ko.near(r["period"], 1, 5), f"longest gap {r['longest']} s, median {r['period']} s")
        run.metric("gap_when_lte_forgets_it", r["longest"], "s")
        b.wait_home()

    time.sleep(10)
    s1 = dut.get("/api/webhook")
    c0, c1 = s0["connection"], s1["connection"]
    print("  the unit's count: " + json.dumps({
        "ok": s1["success_count"] - s0["success_count"], "fail": s1["fail_count"] - s0["fail_count"],
        **{k: c1[k] - c0[k] for k in ("opened", "reused", "resent")}}), flush=True)
    dut.api("/api/webhook", "DELETE")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", default="localhost:18086")
    ap.add_argument("--pi", default="rpi001")
    ap.add_argument("--server", default="betty")
    ap.add_argument("--mode", choices=("usb_rndis", "wifi_modem"), default="")
    ap.add_argument("--port", type=int, default=8500)
    ap.add_argument("--idle-min", type=int, default=12)
    ap.add_argument("--only", default="", help="legs, separated by commas (" + ", ".join(LEGS) + ")")
    a = ap.parse_args()
    b = Road(a)
    run, dut = b.run, b.dut
    only = [x.strip() for x in a.only.split(",") if x.strip()]

    def want(leg):
        return not only or leg in only

    st0 = dut.get("/api/status")
    dut.as_found()
    docs = {n: dut.settings(n) for n in ("ha_webhooks", "espnetlink", "wifi_manager")}
    sets = far.set_names(dut)
    away = any(want(x) for x in ("e2", "e3", "e4", "e5"))
    try:
        link = dut.get("/api/espnetlink")
        usb = link.get("usb", {})
        print(f"as found: {st0.get('version')}, dongle attached {usb.get('attached')}, paired {link.get('paired')}, "
              f"mode {link.get('mode')}", flush=True)
        if away and not run.check("e0_dongle_there", bool(usb.get("attached") or link.get("paired"))):
            raise pcbench.Bench("no ESPNetLink on the unit: plug it in (its USB port), wait for LTE")
        if away and "ap: on" not in b.ap("ap"):
            raise pcbench.Bench("the access point's daemon does not answer (bench_ap_net.sh up on the Pi)")
        _, out = b.srv.run("curl -s -m 8 https://api.ipify.org")
        b.ip = out.strip()
        if not re.match(r"^\d+\.\d+\.\d+\.\d+$", b.ip):
            raise pcbench.Bench("the server's public address is not known")
        _, out = b.srv.run("ip -o route get 1.1.1.1")
        b.iface = out.split(" dev ")[1].split()[0]
        _, was = b.srv.run(f"tc qdisc show dev {b.iface} ingress")
        if was.strip():
            raise pcbench.Bench("the server's interface has an ingress qdisc already")
        b.srv.run(f"tc qdisc add dev {b.iface} handle ffff: ingress")
        print(b.srv.start("keepopen.invalid", a.port, b.iface), flush=True)
        _, ca = b.srv.run(f"cat {ko.WORK}/ca.pem")
        far.upload_ca(dut, ca, ko.SET)
        b.pi.run(f"sudo -n ip route replace {b.ip}/32 via 192.168.8.1 dev eth0")
        b.route = True
        change = {"ha_webhooks": {"cert_set": ko.SET, "keep_open": True}}
        if a.mode:
            change["espnetlink"] = {"mode": a.mode}
        dut.restart(change)
        time.sleep(40)
        if away and a.mode == "wifi_modem":     # the dongle's key is read over USB first
            t0 = time.time()
            while not dut.get("/api/espnetlink").get("paired"):
                if time.time() - t0 > 150:
                    raise pcbench.Bench("the dongle is not paired after 150 s")
                time.sleep(5)
            link = dut.get("/api/espnetlink")
            print(f"wifi_modem: paired after {time.time() - t0:.0f} s, uplink {link.get('uplink')}", flush=True)
        road(b, want)
    except (pcbench.Bench, KeyError, IndexError, TypeError, ValueError, statistics.StatisticsError) as e:
        run.check("bench", False, f"{type(e).__name__}: {e}".replace(b.ip or "\0", "<server>"))
    finally:
        try:
            b.ap("ap on") if away else None
            b.wait_home()
            dut.api("/api/webhook", "DELETE")
            if any(dut.settings(n) != d for n, d in docs.items()):
                dut.restart(docs)
                time.sleep(15)
            dut.api(f"/api/certs?set={ko.SET}", "DELETE")
            run.check("e9_everything_as_found", all(dut.settings(n) == d for n, d in docs.items())
                      and far.set_names(dut) == sets, "")
            # the pairing (wifi_modem) stores the dongle's network and restarts the unit by itself
            dut.restarts += sum(r["source"] == "pairing" and r["planned"] and r["seq"] > st0["boot_count"]
                                for r in dut.get("/api/restart/history")["records"])
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("e9_everything_as_found", False, str(e))
        finally:
            if b.iface:
                b.srv.run(f"tc qdisc del dev {b.iface} ingress 2>/dev/null ; true")
            b.srv.stop()
            if b.route:
                b.pi.run(f"sudo -n ip route del {b.ip}/32 2>/dev/null ; true")
    sys.exit(run.verdict(partial=f"legs: {', '.join(only)}" if only else ""))


if __name__ == "__main__":
    main()
