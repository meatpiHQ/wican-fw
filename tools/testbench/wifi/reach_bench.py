#!/usr/bin/env python3
"""Who a server without a password answers -> REACH PASS.

The TCP and UDP servers of socket_manager (an OBD app on port 35000) and the
log tail of log_sinks ask for no credential: the programs on the other end
cannot send one. Until 6.0.0-beta.17 they answered every network the unit
was on. Since 2026-12-04 (the EU cybersecurity list, items B1 and B3) a
server answers the unit's own access point, the USB network link and the
unit itself, and every other network only when its own switch says so:
`allow_lan` of a socket server, `tcp_allow_lan` of the log tail.

The bench has two clients, both on the Pi (reach_client.py): one on the
unit's home network (the bench access point, the address this bench reaches
the unit at) and one on the unit's OWN access point (a free radio of the Pi
joins it for the legs A, tools/testbench/pi/dut_ap_join.sh).

Two servers are made for the run in slots that are switched off and that no
connection row names: `reach_t` (TCP 3391) and `reach_u` (UDP 3392). No
connection row uses them, so what they receive is counted and dropped.

Legs (each check prints PASS/FAIL/SKIP; the verdict is the last line):
  G  the run's servers and the log tail are up, closed to other networks,
     and have refused nobody yet.
  H  the home network, switches off: a TCP client is accepted and closed at
     once, counted in refused_lan and named in the log; eight more are
     counted and get one line together; a datagram is counted and not taken
     in; the log tail closes its client at once and counts it.
  W  a packet for the access point's address that arrives through the
     station (a route on the Pi): the TCP connection is not answered as a
     local one, the datagram is refused by the interface it arrived on.
  A  the unit's own access point, switches still off: the TCP client stays
     connected and its bytes are taken in, the datagram is taken in, the
     log tail sends its lines. Nothing is counted as refused.
  O  the switches on: the home network is answered by all three.
  M  the update rule: a version 1 settings document (no `allow_lan`, no
     `tcp_allow_lan`, as 6.0.0-beta.17 stored it) is restored. A server
     that was switched on stays open to every network, one that was
     switched off gets the new default, a log tail that was on stays open.
  R  settings back as found, planned restarts only, no reset of its own, no
     new E line, the Pi's radio and route as found.

  python reach_bench.py --dut localhost:18081 --dut-ip 10.42.1.41 --pi rpi001
         [--join-ifname wtest1] [--no-ap] [--no-weak]
The tunnel is the caller's (ssh -N -L 18081:<unit>:80 rpi001). Four planned
restarts. Needs sudo -n on the Pi (ip route, nmcli). The legs A need the
unit's access point password to be the stored one (it is read from the
unit's own export and never printed).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from dp_bench import Checks, Dut, Staged  # noqa: E402

CLIENT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reach_client.py")
T_NAME, T_PORT = "reach_t", 3391
U_NAME, U_PORT = "reach_u", 3392
TAIL_PORT = 5515
PROBE_LEN = 12          # what reach_client.py sends on a TCP connection
DGRAM_LEN = 20
CLOSED_AT_ONCE_MS = 1500
ck = Checks("REACH")


def pi(a, cmd, timeout=60):
    """one command on the Pi: (exit code, stdout)"""
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", a.pi, cmd],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        return -1, "%s: %s" % (type(e).__name__, e)
    return r.returncode, r.stdout


def client(a, args, connected=None, timeout=40):
    """reach_client.py on the Pi with @p args; its RESULT, or {} with the
    reason. @p connected is called when it says it is connected."""
    p = subprocess.Popen(["ssh", "-o", "BatchMode=yes", a.pi, "python3 /tmp/reach_client.py " + args],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    lines = []

    def read():
        for ln in p.stdout:
            lines.append(ln.rstrip("\n"))
            if ln.startswith("EVENT connect") and connected is not None:
                try:
                    connected()
                except Exception as e:
                    print("   while the client was connected: %s: %s" % (type(e).__name__, e), flush=True)

    th = threading.Thread(target=read, daemon=True)
    th.start()
    try:
        p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
    th.join(timeout=10)
    for ln in lines:
        if ln.startswith("RESULT "):
            return json.loads(ln[7:])
    return {"error": "no RESULT from the client on the Pi: %s" % (lines[-2:] or "no word from it")}


def server(dut, name):
    for s in (dut.get("/api/sockets") or {}).get("servers", []):
        if s.get("name") == name:
            return s
    return {}


def stats(dut, name):
    return server(dut, name).get("stats") or {}


def d(s0, s1, key):
    return (s1.get(key) or 0) - (s0.get(key) or 0)


def tail(dut):
    """the tcp line of the console command `logsinks`"""
    try:
        out = dut.cli("logsinks", marker="file ", quiet_s=2)
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}
    m = re.search(r"^tcp\s+(\d)\s+\d+\s+\d+\s+\d+\s+\d+\s+clients=(\d+).*?refused_lan=(\d+)", out, re.M)
    if not m:
        return {"error": "no tcp line with refused_lan in the answer of `logsinks`"}
    return {"enabled": int(m.group(1)), "clients": int(m.group(2)), "refused_lan": int(m.group(3))}


def emit(dut, n=10, gap_ms=100):
    try:
        dut.cli("logsinks emit %d %d" % (n, gap_ms), marker="emitted", quiet_s=n * gap_ms / 1000.0 + 5,
                total_s=n * gap_ms / 1000.0 + 15)
    except Exception as e:
        print("   the generator did not run: %s: %s" % (type(e).__name__, e), flush=True)


def ap_password(dut):
    """The access point's password as the unit holds it. A settings answer
    hides it; the export is the one route that carries it. Never printed."""
    try:
        exp = dut.api("/api/settings/backup")
    except Exception:
        return ""
    held = ((exp.get("components") or {}).get("wifi_manager") or {}).get("data") or {}
    return held.get("ap_password") or ""


def free_slots(servers, bridges):
    """servers that are switched off and that no connection row names"""
    named = set()
    for b in bridges:
        named.update((b.get("a"), b.get("b")))
    return [s["name"] for s in servers if not s.get("enabled") and s.get("name") not in named]


def staged_servers(found, slots, lan):
    """the server list of the run: the two slots as reach_t and reach_u"""
    out = []
    todo = [(T_NAME, "tcp", T_PORT), (U_NAME, "udp", U_PORT)]
    for s in found:
        s = dict(s)
        if s.get("name") in slots and todo:
            name, proto, port = todo.pop(0)
            s.update({"name": name, "proto": proto, "port": port, "enabled": True, "allow_lan": lan})
        out.append(s)
    for name, proto, port in todo:      # a list with room left
        out.append({"name": name, "proto": proto, "port": port, "enabled": True, "allow_lan": lan})
    return out


def leg_g(dut):
    t, u = server(dut, T_NAME), server(dut, U_NAME)
    ck.check("G1 the run's servers are up and closed to other networks",
             t.get("up") is True and u.get("up") is True and t.get("allow_lan") is False
             and u.get("allow_lan") is False,
             {T_NAME: {k: t.get(k) for k in ("proto", "port", "up", "allow_lan")},
              U_NAME: {k: u.get(k) for k in ("proto", "port", "up", "allow_lan")}})
    ck.check("G2 they have refused nobody yet",
             (t.get("stats") or {}).get("refused_lan") == 0 and (u.get("stats") or {}).get("refused_lan") == 0,
             {T_NAME: (t.get("stats") or {}).get("refused_lan"), U_NAME: (u.get("stats") or {}).get("refused_lan")})
    tl = tail(dut)
    ck.check("G3 the log tail is on and has refused nobody yet",
             tl.get("enabled") == 1 and tl.get("refused_lan") == 0, tl)


def leg_h(a, dut, pi_ip):
    # H1, H2: one TCP client from the home network
    line = "%s: refused %s, which is not on" % (T_NAME, pi_ip)
    s0, r0 = stats(dut, T_NAME), dut.ring_count(line)
    res = client(a, "tcp %s %d 3" % (a.dut_ip, T_PORT))
    time.sleep(0.5)
    s1, r1 = stats(dut, T_NAME), dut.ring_count(line)
    ck.check("H1 home network, TCP: accepted and closed at once, nothing sent to it",
             res.get("connected") is True and res.get("closed_ms") is not None
             and res["closed_ms"] <= CLOSED_AT_ONCE_MS and res.get("bytes") == 0, res)
    ck.check("H2 it is counted in refused_lan and is no client",
             d(s0, s1, "refused_lan") == 1 and s1.get("clients") == 0 and d(s0, s1, "refused") == 0
             and d(s0, s1, "bytes_in") == 0,
             {k: (s0.get(k), s1.get(k)) for k in ("refused_lan", "clients", "refused", "bytes_in")})
    ck.check("H3 the log names the address", r0 >= 0 and r1 - r0 == 1, {"lines": (r0, r1), "needle": line})

    # H4: eight more, after the 10 s in which the unit says nothing more
    time.sleep(11)
    s0, r0 = stats(dut, T_NAME), dut.ring_count(line)
    pi(a, "for i in 1 2 3 4 5 6 7 8; do python3 /tmp/reach_client.py tcp %s %d 0.3 >/dev/null; done"
       % (a.dut_ip, T_PORT), timeout=60)
    time.sleep(0.5)
    s1, r1 = stats(dut, T_NAME), dut.ring_count(line)
    ck.check("H4 eight more attempts: all counted, one line in the log",
             d(s0, s1, "refused_lan") == 8 and r1 - r0 == 1,
             {"refused_lan": (s0.get("refused_lan"), s1.get("refused_lan")), "lines": (r0, r1)})

    # H5: a datagram
    s0 = stats(dut, U_NAME)
    res = client(a, "udp %s %d %d" % (a.dut_ip, U_PORT, DGRAM_LEN))
    time.sleep(0.7)
    s1 = stats(dut, U_NAME)
    ck.check("H5 home network, UDP: the datagram is counted and not taken in",
             res.get("sent") == DGRAM_LEN and d(s0, s1, "refused_lan") == 1 and d(s0, s1, "bytes_in") == 0
             and s1.get("clients") == 0,
             {"sent": res.get("sent"), "refused_lan": (s0.get("refused_lan"), s1.get("refused_lan")),
              "bytes_in": (s0.get("bytes_in"), s1.get("bytes_in")), "clients": s1.get("clients")})

    # H6: the log tail
    line = "the tcp tail refused %s, which is not on" % pi_ip
    t0, r0 = tail(dut), dut.ring_count(line)
    res = client(a, "tcp %s %d 3" % (a.dut_ip, TAIL_PORT))
    time.sleep(0.5)
    t1, r1 = tail(dut), dut.ring_count(line)
    ck.check("H6 home network, the log tail: closed at once, no line sent, counted, named in the log",
             res.get("connected") is True and res.get("closed_ms") is not None
             and res["closed_ms"] <= CLOSED_AT_ONCE_MS and res.get("bytes") == 0
             and d(t0, t1, "refused_lan") == 1 and t1.get("clients") == 0 and r1 - r0 == 1,
             {"client": res, "logsinks": (t0, t1), "lines": (r0, r1)})


def leg_w(a, dut, ap_ip):
    """A packet for the access point's address that comes in through the
    station: the unit takes a packet for any of its addresses on any
    interface, so the address a connection lands on proves nothing alone."""
    rc, out = pi(a, "sudo -n ip route replace %s/32 via %s && ip -o route get %s" % (ap_ip, a.dut_ip, ap_ip))
    if rc != 0 or ("via " + a.dut_ip) not in out:
        ck.skip("W the access point's address through the station", "no route on the Pi: %s" % out.strip()[-120:])
        pi(a, "sudo -n ip route del %s/32 2>/dev/null; true" % ap_ip)
        return
    try:
        s0 = stats(dut, T_NAME)
        res = client(a, "tcp %s %d 3" % (ap_ip, T_PORT))
        time.sleep(0.5)
        s1 = stats(dut, T_NAME)
        # either the connection never completes (the answer leaves on the
        # access point, by its source address), or it is refused and counted
        ck.check("W1 TCP for the access point's address through the station is not answered as local",
                 not (res.get("connected") is True and res.get("closed_ms") is None)
                 and d(s0, s1, "bytes_in") == 0 and s1.get("clients") == 0,
                 {"client": res, "refused_lan": (s0.get("refused_lan"), s1.get("refused_lan")),
                  "bytes_in": (s0.get("bytes_in"), s1.get("bytes_in"))})
        s0 = stats(dut, U_NAME)
        res = client(a, "udp %s %d %d" % (ap_ip, U_PORT, DGRAM_LEN))
        time.sleep(0.7)
        s1 = stats(dut, U_NAME)
        ck.check("W2 a datagram for the access point's address through the station is refused",
                 res.get("sent") == DGRAM_LEN and d(s0, s1, "refused_lan") == 1 and d(s0, s1, "bytes_in") == 0,
                 {"sent": res.get("sent"), "refused_lan": (s0.get("refused_lan"), s1.get("refused_lan")),
                  "bytes_in": (s0.get("bytes_in"), s1.get("bytes_in"))})
    finally:
        pi(a, "sudo -n ip route del %s/32 2>/dev/null; true" % ap_ip)


def leg_a(a, dut, ssid, psk, ap_ip):
    """The Pi's free radio joins the unit's own access point."""
    # the password goes to the Pi as an argument and is printed nowhere
    rc, out = pi(a, "bash ~/wican/tools/testbench/pi/dut_ap_join.sh up '%s' '%s' %s"
                 % (ssid, psk.replace("'", "'\\''"), a.join_ifname), timeout=260)
    try:
        if rc != 0:
            ck.skip("A the unit's own access point", "the Pi did not join %s on %s: %s"
                    % (ssid, a.join_ifname, out.strip()[-120:]))
            return
        _, addr = pi(a, "ip -4 -o addr show dev %s | sed -n 's/.* inet \\([0-9.]*\\)\\/.*/\\1/p' | head -n 1"
                     % a.join_ifname)
        src = addr.strip()
        ck.check("A0 the Pi is on the unit's own access point", bool(src) and ("gateway " + ap_ip) in out,
                 {"pi_address": src, "said": out.strip()[-80:]})
        if not src:
            return

        seen = {}
        s0 = stats(dut, T_NAME)
        res = client(a, "tcp %s %d 4 %s" % (ap_ip, T_PORT, src),
                     connected=lambda: (time.sleep(1.5), seen.update(stats(dut, T_NAME))))
        time.sleep(0.5)
        s1 = stats(dut, T_NAME)
        ck.check("A1 own access point, TCP: the client stays connected and is a client",
                 res.get("connected") is True and res.get("closed_ms") is None and seen.get("clients") == 1,
                 {"client": res, "clients_while_connected": seen.get("clients")})
        ck.check("A2 its bytes are taken in, nothing is counted as refused",
                 d(s0, s1, "bytes_in") == PROBE_LEN and d(s0, s1, "refused_lan") == 0,
                 {k: (s0.get(k), s1.get(k)) for k in ("bytes_in", "refused_lan")})

        s0 = stats(dut, U_NAME)
        res = client(a, "udp %s %d %d %s" % (ap_ip, U_PORT, DGRAM_LEN, src))
        time.sleep(0.7)
        s1 = stats(dut, U_NAME)
        ck.check("A3 own access point, UDP: the datagram is taken in",
                 res.get("sent") == DGRAM_LEN and d(s0, s1, "bytes_in") == DGRAM_LEN
                 and d(s0, s1, "refused_lan") == 0,
                 {"sent": res.get("sent"), "bytes_in": (s0.get("bytes_in"), s1.get("bytes_in")),
                  "refused_lan": (s0.get("refused_lan"), s1.get("refused_lan"))})

        t0 = tail(dut)
        res = client(a, "tcp %s %d 7 %s" % (ap_ip, TAIL_PORT, src),
                     connected=lambda: (time.sleep(0.5), emit(dut)))
        t1 = tail(dut)
        ck.check("A4 own access point, the log tail: the client stays and gets the unit's lines",
                 res.get("connected") is True and res.get("closed_ms") is None and (res.get("marks") or 0) >= 1
                 and d(t0, t1, "refused_lan") == 0,
                 {"client": res, "refused_lan": (t0.get("refused_lan"), t1.get("refused_lan"))})
    finally:
        pi(a, "bash ~/wican/tools/testbench/pi/dut_ap_join.sh down %s" % a.join_ifname, timeout=60)


def leg_o(a, dut):
    t, u = server(dut, T_NAME), server(dut, U_NAME)
    ck.check("O1 the run's servers say allow_lan", t.get("allow_lan") is True and u.get("allow_lan") is True,
             {T_NAME: t.get("allow_lan"), U_NAME: u.get("allow_lan")})
    seen = {}
    s0 = stats(dut, T_NAME)
    res = client(a, "tcp %s %d 4" % (a.dut_ip, T_PORT),
                 connected=lambda: (time.sleep(1.5), seen.update(stats(dut, T_NAME))))
    time.sleep(0.5)
    s1 = stats(dut, T_NAME)
    ck.check("O2 home network, TCP, the switch on: the client stays, its bytes are taken in",
             res.get("connected") is True and res.get("closed_ms") is None and seen.get("clients") == 1
             and d(s0, s1, "bytes_in") == PROBE_LEN and s1.get("refused_lan") == 0,
             {"client": res, "clients_while_connected": seen.get("clients"),
              "bytes_in": (s0.get("bytes_in"), s1.get("bytes_in")), "refused_lan": s1.get("refused_lan")})
    s0 = stats(dut, U_NAME)
    res = client(a, "udp %s %d %d" % (a.dut_ip, U_PORT, DGRAM_LEN))
    time.sleep(0.7)
    s1 = stats(dut, U_NAME)
    ck.check("O3 home network, UDP, the switch on: the datagram is taken in",
             res.get("sent") == DGRAM_LEN and d(s0, s1, "bytes_in") == DGRAM_LEN and s1.get("refused_lan") == 0,
             {"sent": res.get("sent"), "bytes_in": (s0.get("bytes_in"), s1.get("bytes_in")),
              "refused_lan": s1.get("refused_lan")})
    res = client(a, "tcp %s %d 7" % (a.dut_ip, TAIL_PORT), connected=lambda: (time.sleep(0.5), emit(dut)))
    t1 = tail(dut)
    ck.check("O4 home network, the log tail, the switch on: the client stays and gets the unit's lines",
             res.get("connected") is True and res.get("closed_ms") is None and (res.get("marks") or 0) >= 1
             and t1.get("refused_lan") == 0, {"client": res, "logsinks": t1})


def leg_m(a, dut, st, servers_run):
    """The update rule, through the restore of a version 1 document: the
    restore runs the component's own migration, as the first start after an
    update does on the stored file."""
    v1 = []
    for s in servers_run:
        s = {k: v for k, v in s.items() if k != "allow_lan"}
        if s["name"] == U_NAME:
            s["enabled"] = False                # a server that was switched off at the update
        v1.append(s)
    ls = {k: v for k, v in st.copy("log_sinks").items() if k != "tcp_allow_lan"}
    ls.update({"tcp_enabled": True, "tcp_port": TAIL_PORT})
    doc = {"wican_backup": 1, "components": {"socket_manager": {"version": 1, "data": {"servers": v1}},
                                             "log_sinks": {"version": 1, "data": ls}}}
    errors = dut.health()["log_errors"]
    try:
        r = dut.api("/api/settings/backup", "POST", doc, timeout=20)
    except Exception as e:
        r = {"error": "%s: %s" % (type(e).__name__, e)}
    ok = ck.check("M1 the version 1 documents are restored, the unit restarts for them",
                  isinstance(r, dict) and r.get("restored") == 2 and r.get("reboot") is True, r)
    if not ok:
        return
    st.woke("a version 1 settings document restored", errors)
    time.sleep(6)
    if not dut.wait_up():
        print("REACH FAIL: the unit did not come back after the restore")
        sys.exit(1)
    time.sleep(3)
    now = (dut.settings("socket_manager") or {}).get("servers", [])
    by = {s.get("name"): s for s in now}
    ck.check("M2 a server that was switched on stays open to every network",
             (by.get(T_NAME) or {}).get("enabled") is True and (by.get(T_NAME) or {}).get("allow_lan") is True,
             by.get(T_NAME))
    ck.check("M3 a server that was switched off gets the new default",
             (by.get(U_NAME) or {}).get("enabled") is False and (by.get(U_NAME) or {}).get("allow_lan") is False,
             by.get(U_NAME))
    ck.check("M4 every server: allow_lan is what its switch was",
             bool(now) and all(s.get("allow_lan") is bool(s.get("enabled")) for s in now),
             [(s.get("name"), s.get("enabled"), s.get("allow_lan")) for s in now])
    ck.check("M5 a log tail that was on stays open to every network",
             (dut.settings("log_sinks") or {}).get("tcp_allow_lan") is True,
             {k: (dut.settings("log_sinks") or {}).get(k) for k in ("tcp_enabled", "tcp_allow_lan")})
    res = client(a, "tcp %s %d 3" % (a.dut_ip, T_PORT))
    ck.check("M6 the home network still reaches the server that was in use",
             res.get("connected") is True and res.get("closed_ms") is None, res)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", required=True, help="host:port of the unit's web API (a tunnel)")
    ap.add_argument("--dut-ip", required=True, help="the unit's address on its home network, as the Pi sees it")
    ap.add_argument("--pi", default="rpi001")
    ap.add_argument("--join-ifname", default="wtest1", help="the Pi radio that joins the unit's own access point")
    ap.add_argument("--no-ap", action="store_true", help="skip the legs A (no free radio on the Pi)")
    ap.add_argument("--no-weak", action="store_true", help="skip the legs W (no route change on the Pi)")
    a = ap.parse_args()

    dut = Dut(a.dut)
    h = dut.health(wait_s=30)
    if h["boot_count"] is None:
        print("REACH FAIL: the unit does not answer at %s" % a.dut)
        return 1
    info = dut.get("/api/info") or {}
    print("== reach bench: unit %s (%s), firmware %s ==" % (a.dut_ip, info.get("device_id"), h["version"]), flush=True)

    rc, out = pi(a, "ip -o route get %s" % a.dut_ip)
    m = re.search(r"src (\d+\.\d+\.\d+\.\d+)", out)
    if rc != 0 or not m:
        print("REACH FAIL: the Pi has no route to the unit (%s)" % out.strip()[-120:])
        return 1
    pi_ip = m.group(1)
    subprocess.run(["scp", "-q", CLIENT, a.pi + ":/tmp/reach_client.py"], check=True, timeout=30)

    st = Staged(dut, ("socket_manager", "log_sinks", "wifi_manager", "bridge_manager"), "REACH")
    found = st.found["socket_manager"].get("servers", [])
    wifi = st.found["wifi_manager"]
    print("as found: servers %s, log tail %s, wifi mode %s" % (
        [(s.get("name"), s.get("proto"), s.get("port"), s.get("enabled"), s.get("allow_lan")) for s in found],
        {k: st.found["log_sinks"].get(k) for k in ("tcp_enabled", "tcp_port", "tcp_allow_lan")},
        wifi.get("mode")), flush=True)

    slots = free_slots(found, st.found["bridge_manager"].get("bridges", []))[:2]
    if len(slots) + (4 - len(found)) < 2:
        print("REACH FAIL: no two free server slots (switched off, named by no connection): %s" % slots)
        return 1
    clash = [s for s in found if s.get("enabled") and s.get("port") in (T_PORT, U_PORT, TAIL_PORT)]
    if clash:
        print("REACH FAIL: a server of the unit already uses a port of this bench: %s" % clash)
        return 1
    ap_ip = wifi.get("ap_ip") or "192.168.0.10"
    ssid = wifi.get("ap_ssid") or ("WiCAN_%s" % info.get("device_id"))
    psk = ap_password(dut) or "@meatpi#"

    try:
        # ---- the run's settings: both servers and the log tail on, closed ----
        sock = st.copy("socket_manager")
        sock["servers"] = staged_servers(found, slots, False)
        ls = st.copy("log_sinks")
        ls.update({"tcp_enabled": True, "tcp_port": TAIL_PORT, "tcp_allow_lan": False})
        changes = {"socket_manager": sock, "log_sinks": ls}
        if not a.no_ap and (wifi.get("mode") != "apsta" or wifi.get("ap_auto_disable")):
            w = st.copy("wifi_manager")
            w.update({"mode": "apsta", "ap_auto_disable": False})
            changes["wifi_manager"] = w
        st.submit(changes, "the run's servers and the log tail, closed to other networks")
        dut.settled(20)

        print("== G: as staged", flush=True)
        leg_g(dut)
        print("== H: the home network (%s), the switches off" % pi_ip, flush=True)
        leg_h(a, dut, pi_ip)
        if a.no_weak:
            ck.skip("W the access point's address through the station", "--no-weak")
        else:
            print("== W: the access point's address (%s) through the station" % ap_ip, flush=True)
            leg_w(a, dut, ap_ip)
        if a.no_ap:
            ck.skip("A the unit's own access point", "--no-ap")
        else:
            print("== A: the unit's own access point (%s), the switches off" % ssid, flush=True)
            leg_a(a, dut, ssid, psk, ap_ip)

        print("== O: the switches on", flush=True)
        sock["servers"] = staged_servers(found, slots, True)
        ls["tcp_allow_lan"] = True
        st.submit({"socket_manager": sock, "log_sinks": ls}, "allow_lan and tcp_allow_lan on")
        dut.settled(20)
        leg_o(a, dut)

        print("== M: a version 1 settings document", flush=True)
        leg_m(a, dut, st, sock["servers"])
    finally:
        print("== R: as found", flush=True)
        pi(a, "sudo -n ip route del %s/32 2>/dev/null; true" % ap_ip)
        try:
            st.restore(ck)
            back = [s.get("name") for s in (dut.get("/api/sockets") or {}).get("servers", [])]
            ck.check("R4 the servers are the ones found", back == [s.get("name") for s in found], back)
        except Exception as e:
            ck.check("R the settings could be put back", False, "%s: %s" % (type(e).__name__, e))
        _, left = pi(a, "nmcli -t -f NAME con show | grep -c '^wican-dut-reset$'; "
                        "ip -o route show %s/32 | wc -l" % ap_ip)
        ck.check("R5 the Pi: no profile and no route of this run left", left.split() == ["0", "0"], left.split())
    return ck.finish()


if __name__ == "__main__":
    sys.exit(main())
