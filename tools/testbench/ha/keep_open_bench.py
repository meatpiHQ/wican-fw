#!/usr/bin/env python3
"""A connection that stays open between two pushes (GitHub issue 1042).

The claim: with "Keep connection open" a push every second arrives every
second, over https as over http; whatever becomes of that connection costs no
push; and with the switch off everything is as it was. Before 2026-12-16 every
push opened its own connection and the interval started after it: a push every
second over https arrived every 2.9 s.

The far ends are this bench's own, on the Pi, one port for each way a server
or the network between can treat a connection. They log every request with the
connection it came on and a print of its body, so a push that got lost, came
twice or opened a connection shows.

Legs (the webhook every second unless said):
  t0   as found: the settings, the registration, the certificate sets
  k1   http: the period, one connection
  k2   https, a P-256 leaf under a P-384 chain (the report's kind)
  k3   https every 5 s
  k4   a reply with a body, chunked
  k5   the server closes a connection idle for 0.6 s: every push opens one,
       none is lost, none sent twice
  k6   the server says "Connection: close": as before the change
  k7   the server takes a request and closes without an answer: that push goes
       out again at once, no failure
  k8   the server answers after 3.5 s now and then: waited for, not sent twice
  k9   the network forgets the connection (tc on the Pi drops its packets, the
       server keeps running): the push goes out again within its 6 s
  k10  nothing gets through for 12 s, then everything again
  k11  two addresses, the first refused: the second one's connection stays
  k12  another address, the set's CA replaced while a push is under way, the
       webhook deleted: the old connection closes
  k13  the network forgets every connection: after two in a row none is held
       for half a minute, then for longer, and the pushes go on
  k14  the interval goes from 1 s to 60 s while the connection is open: the
       pushes' task does not spin until the next one (its CPU time)
  k15  every packet to the unit takes a second (tc netem, as LTE does): one
       round trip a push, and the slow connection is not taken for a dead one
  k16  the same, and the network forgets the connection once
  w1   the WiFi network goes away for 20 s and comes back
  w2   the access point throws the unit off once
  v1   (restart) through a WireGuard tunnel to the Pi (wg-bench): one
       connection for 150 s (past the tunnel's new keys), then the tunnel goes
       down with the WiFi (a trial of a network that does not exist)
  d1   (restart) four data destinations every second, three with the switch:
       two connections stay, the others connect for each send; the webhook's
       beside them; the internal memory with all three open
  o1   (restart) switched off: every push its own connection, the period as
       before; a registration from Home Assistant leaves the switch off
  t9   everything as found (restart)

  python tools/testbench/ha/keep_open_bench.py --dut localhost:18086
      --pi rpi001 [--pi-ip 10.42.1.1] [--port 8500] [--only k1,k2]

Prints `KEEP OPEN PASS`. Written 2026-12-16.
"""
import argparse
import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "lib"), HERE]
import pcbench  # noqa: E402
import push_fail_reason_bench as far  # noqa: E402

WORK = "/tmp/wican_keepopen"
SET = "keepopen"
PORTS = 9
HTTP, EC, CHUNK, IDLE, CLOSE, TAKES, SLOW, FORGET, TWO = range(1, PORTS + 1)
AP_CLI = "cd ~/wican/tools/testbench/pi && timeout 20 python3 bench_ap_cli.py"
VPN = dict(peer="10.66.0.1", own="10.66.0.2", route="10.66.0.0/24", port=51821)
SPIN_US_PER_S = 1500    # a lap a second; one every 20 ms takes several times that
IDF_TAGS = ("HTTP_CLIENT", "transport_base")

SERVER_SRC = far.SERVER_LIB + r'''
import hashlib
import json
import subprocess
from cryptography.hazmat.primitives.asymmetric import ec

iface = sys.argv[4]
P384, P256 = ec.SECP384R1(), ec.SECP256R1()


def eckey(curve):
    return ec.generate_private_key(curve)


# the report's kind of chain: a P-256 leaf under two P-384 authorities
rk, i2k, i1k, lk = eckey(P384), eckey(P384), eckey(P384), eckey(P256)
er = cert(cn("keepopen root"), rk.public_key(), cn("keepopen root"), rk, True)
i2 = cert(cn("keepopen int2"), i2k.public_key(), er.subject, rk, True)
i1 = cert(cn("keepopen int1"), i1k.public_key(), i2.subject, i2k, True)
lf = cert(cn(name), lk.public_key(), i1.subject, i1k, False, san=name)
PEM = serialization.Encoding.PEM
write("ec.pem", b"".join(c.public_bytes(PEM) for c in (lf, i1, i2)))
write("ec.key", lk.private_bytes(PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
write("ca.pem", er.public_bytes(PEM))
CTX = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
CTX.load_cert_chain(os.path.join(work, "ec.pem"), os.path.join(work, "ec.key"))

LOCK = threading.Lock()
LOG = open(os.path.join(work, "log"), "a", buffering=1)
IDS = iter(range(1, 1 << 30))


def note(**kw):
    with LOCK:
        LOG.write(json.dumps(kw) + "\n")


def tc(*args):
    subprocess.run(["sudo", "-n", "tc", *args], capture_output=True)


def forget(peer, port):
    """The network between loses this one connection: what the device sends on
    it is gone, and this end hears nothing and says nothing."""
    tc("filter", "add", "dev", iface, "parent", "ffff:", "protocol", "ip", "prio", "10", "u32",
       "match", "ip", "src", peer[0] + "/32", "match", "ip", "protocol", "6", "0xff",
       "match", "ip", "sport", str(peer[1]), "0xffff", "match", "ip", "dport", str(port), "0xffff", "action", "drop")


def asked(what):
    """One-shot orders from the bench: a file that is there once."""
    try:
        os.unlink(os.path.join(work, what))
        return True
    except OSError:
        return False


def serve(port, tls=True, idle=15, close=False, chunked=False, takes=0, slow=0, forgets=False):
    def run(conn):
        me, n, why = next(IDS), 0, "eof"
        peer = conn.getpeername()
        try:
            conn.settimeout(15)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if tls:
                conn = CTX.wrap_socket(conn, server_side=True)
            note(ev="open", port=port - base, c=me, t=time.time(),
                 who=hashlib.sha1(peer[0].encode()).hexdigest()[:8])
            while True:
                buf = b""
                conn.settimeout(idle if n else 15)
                while b"\r\n\r\n" not in buf:
                    d = conn.recv(8192)
                    if not d:
                        raise EOFError
                    buf += d
                    conn.settimeout(15)
                head, body = buf.split(b"\r\n\r\n", 1)
                size = [int(l.split(b":")[1]) for l in head.split(b"\r\n") if l.lower().startswith(b"content-length")][0]
                while len(body) < size:
                    d = conn.recv(8192)
                    if not d:
                        raise EOFError
                    body += d
                n += 1
                note(ev="req", port=port - base, c=me, n=n, t=time.time(), h=hashlib.sha1(body).hexdigest()[:12], len=len(body))
                if takes and n == takes:
                    why = "took it"
                    break
                if (slow and n % slow == 0) or asked("slow"):
                    time.sleep(3.5)
                if chunked:
                    out = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Type: application/json\r\n\r\n2\r\n{}\r\n0\r\n\r\n"
                else:
                    out = (b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n" + (b"Connection: close\r\n" if close else b"")
                           + b"Content-Type: application/octet-stream\r\n\r\n")
                conn.sendall(out)
                if close:
                    why = "said close"
                    break
                if forgets or asked("forget"):
                    time.sleep(0.2)     # the reply's own packets first
                    forget(peer, port)
                    note(ev="forgotten", port=port - base, c=me, t=time.time())
        except socket.timeout:
            why = "idle"
        except (OSError, EOFError, ssl.SSLError, IndexError) as e:
            why = type(e).__name__
        note(ev="close", port=port - base, c=me, n=n, t=time.time(), why=why)
        try:
            conn.close()
        except OSError:
            pass
    return run


raw_server(base + 1, serve(base + 1, tls=False))
raw_server(base + 2, serve(base + 2, idle=75))    # as nginx; a push every 60 s stays on one
raw_server(base + 3, serve(base + 3, chunked=True))
raw_server(base + 4, serve(base + 4, idle=0.6))
raw_server(base + 5, serve(base + 5, close=True))
raw_server(base + 6, serve(base + 6, takes=5))
raw_server(base + 7, serve(base + 7, slow=6))
raw_server(base + 8, serve(base + 8, forgets=True))
raw_server(base + 9, serve(base + 9))
print("READY", ssl.OPENSSL_VERSION, flush=True)
while True:
    time.sleep(3600)
'''


class Bench:
    def __init__(self, a):
        self.a = a
        self.run = pcbench.Run("KEEP OPEN")
        self.dut = pcbench.Dut(a.dut, own_tags=("ha_webhooks", "http_client_manager", "data_destinations")
                               + IDF_TAGS,
                               tasks=("ha_webhook", "data_dest"))
        self.pi = far.Pi(a.pi, work=WORK, src=SERVER_SRC, ports=PORTS)
        self.iface = None
        self.wg = False     # wg-bench on the Pi was started by leg v1

    # ---- the Pi -----------------------------------------------------------------

    def tc(self, args):
        return self.pi.run(f"sudo -n tc {args}")[0]

    def clear_tc(self):
        self.tc(f"qdisc del dev {self.iface} ingress 2>/dev/null ; true")

    def log(self):
        _, txt = self.pi.run(f"cat {WORK}/log")
        return [json.loads(x) for x in txt.splitlines() if x.startswith("{") and x.endswith("}")]

    def clear_log(self):
        self.pi.run(f"truncate -s 0 {WORK}/log")

    def ap(self, cmd):
        """The bench's access point; "" when its daemon does not answer."""
        rc, out = self.pi.run(f"{AP_CLI} '{cmd}' --wait 1.5 2>/dev/null")
        return out if rc == 0 else ""

    def cpu_us(self, task):
        """What `task` has run so far, in us."""
        return next(x["runtime_us"] for x in self.dut.get("/api/status/tasks")["tasks"] if x["name"] == task)

    # ---- the webhook --------------------------------------------------------------

    def url(self, port, tls=True):
        return f"{'https' if tls else 'http'}://{self.a.pi_ip}:{self.a.port + port}/api/webhook/keepopen"

    def register(self, urls, interval=1):
        body = {"url": urls[0], "enabled": True, "interval": interval}
        if len(urls) > 1:
            body["urls"] = list(urls)
        code, r = self.dut.api("/api/webhook", "POST", body)
        if code not in (200, 201):
            raise pcbench.Bench(f"registration: HTTP {code} {str(r)[:120]}")

    def hook(self):
        return self.dut.get("/api/webhook")

    def leg(self, name, port, secs, tls=True, interval=1, urls=None, during=None, refused=False):
        """`secs` of pushes to one far end; what both ends say about them.
        `refused`: connections that do not open belong to this leg, and the
        IDF says each with E lines of its own (as before the change)."""
        self.clear_log()
        s0 = self.hook()
        self.register(urls or [self.url(port, tls)], interval)
        t0 = time.time()
        if during:
            during()
        time.sleep(max(0, secs - (time.time() - t0)))
        s1 = self.hook()
        self.dut.api("/api/webhook", "DELETE")
        time.sleep(3.5)
        ev = self.log()
        c0, c1 = s0["connection"], s1["connection"]
        r = summary([e for e in ev if e["port"] == port])
        r.update(ok=s1["success_count"] - s0["success_count"], fail=s1["fail_count"] - s0["fail_count"],
                 opened=c1["opened"] - c0["opened"], reused=c1["reused"] - c0["reused"],
                 resent=c1["resent"] - c0["resent"], held=c1["open"], err=s1.get("last_error"), ev=ev)
        print(f"  {name}: " + json.dumps({k: v for k, v in r.items() if k != "ev"}), flush=True)
        if refused:
            own, self.dut.own_tags = self.dut.own_tags, tuple(x for x in self.dut.own_tags if x not in IDF_TAGS)
            self.dut.sweep()
            self.dut.own_tags = own
            self.dut.ring0.update(self.dut.ring_lines())
        else:
            self.dut.sweep()
        return r


def summary(ev):
    """What a far end saw: the period, the connections, bodies seen twice."""
    req = sorted((e for e in ev if e["ev"] == "req"), key=lambda e: e["t"])
    gaps = [b["t"] - a["t"] for a, b in zip(req[1:], req[2:])]
    prints = [e["h"] for e in req]
    return dict(reqs=len(req), conns=len({e["c"] for e in req}), twice=len(prints) - len(set(prints)),
                period=round(statistics.median(gaps), 3) if gaps else None,
                longest=round(max(gaps), 3) if gaps else None,
                mean=round((req[-1]["t"] - req[1]["t"]) / (len(req) - 2), 3) if len(req) > 2 else None)


def near(v, want, pct=3.0):
    return v is not None and abs(v - want) <= want * pct / 100.0


def legs_webhook(b, want):
    run, u = b.run, b.url

    def kept(tag, r, period, conns=1):
        run.check(f"{tag}_period_{period}_s", near(r["period"], period) and near(r["mean"], period),
                  f"median {r['period']} s, mean {r['mean']} s, longest {r['longest']} s")
        run.check(f"{tag}_one_connection_nothing_lost",
                  r["conns"] == conns and r["fail"] == 0 and r["resent"] == 0 and r["twice"] == 0
                  and r["reused"] >= r["ok"] - conns, f"{r['reqs']} pushes on {r['conns']}, {r['fail']} failed")

    if want("k1"):
        kept("k1_http", b.leg("k1 http", HTTP, 40, tls=False), 1)
    if want("k2"):
        r = b.leg("k2 https", EC, 60)
        kept("k2_https", r, 1)
        run.metric("https_period_at_1_s", r["period"], "s")
    if want("k3"):
        kept("k3_https", b.leg("k3 https every 5 s", EC, 63, interval=5), 5)
    if want("k4"):
        kept("k4_chunked_reply", b.leg("k4 chunked reply", CHUNK, 30), 1)
    if want("k5"):
        r = b.leg("k5 the server closes idle ones", IDLE, 40)
        run.check("k5_server_closes_idle_costs_no_push",
                  r["fail"] == 0 and r["twice"] == 0 and r["reqs"] >= 12 and r["reqs"] in (r["ok"], r["ok"] + 1),
                  f"{r['reqs']} arrived, {r['ok']} counted, {r['fail']} failed, {r['resent']} sent again")
        run.check("k5_then_as_before_a_second_after_each", r["conns"] == r["reqs"] and r["period"] > 1.5,
                  f"{r['conns']} connections, period {r['period']} s")
    if want("k6"):
        r = b.leg("k6 the server says close", CLOSE, 40)
        run.check("k6_connection_close_respected", r["fail"] == 0 and r["conns"] == r["reqs"] and r["reused"] == 0
                  and r["twice"] == 0 and r["period"] > 1.5, f"a connection each, period {r['period']} s")
    if want("k7"):
        r = b.leg("k7 taken, no answer", TAKES, 45)
        run.check("k7_sent_again_at_once_no_failure", r["fail"] == 0 and r["resent"] >= 4
                  and r["twice"] == r["resent"], f"{r['resent']} sent again, {r['twice']} bodies seen twice, "
                  f"{r['fail']} failed of {r['ok']}")
        run.check("k7_the_others_every_second", near(r["period"], 1) and r["mean"] < 1.35,
                  f"median {r['period']} s, mean {r['mean']} s, longest {r['longest']} s")
    if want("k8"):
        r = b.leg("k8 slow answers", SLOW, 50)
        run.check("k8_slow_server_waited_for_not_sent_twice",
                  r["fail"] == 0 and r["resent"] == 0 and r["twice"] == 0 and r["conns"] == 1 and r["longest"] > 3,
                  f"{r['reqs']} pushes, {r['twice']} twice, longest gap {r['longest']} s")
    if want("k9"):
        def once():
            time.sleep(15)
            b.pi.run(f"touch {WORK}/forget")
        r = b.leg("k9 the network forgets it", EC, 45, during=once)
        run.check("k9_connection_forgotten_costs_no_push",
                  r["fail"] == 0 and r["resent"] == 1 and r["conns"] == 2 and r["twice"] == 0 and r["longest"] < 6.5,
                  f"longest gap {r['longest']} s, {r['resent']} sent again, {r['fail']} failed")
        run.metric("gap_when_the_network_forgets_it", r["longest"], "s")
        b.clear_tc()
        b.tc(f"qdisc add dev {b.iface} handle ffff: ingress")
    if want("k10"):
        def outage():
            time.sleep(15)
            b.tc(f"filter add dev {b.iface} parent ffff: protocol ip prio 20 u32 match ip src {b.dut_ip}/32 "
                 f"match ip dport {b.a.port + EC} 0xffff action drop")
            time.sleep(12)
            b.tc(f"filter del dev {b.iface} parent ffff: prio 20")
        r = b.leg("k10 nothing for 12 s", EC, 60, during=outage, refused=True)
        req = sorted(e["t"] for e in r["ev"] if e["ev"] == "req" and e["port"] == EC)
        tail = [y - x for x, y in zip(req[-11:], req[-10:])]
        run.check("k10_back_after_an_outage", r["fail"] in (1, 2, 3) and r["longest"] < 24
                  and near(statistics.median(tail), 1), f"{r['fail']} failed, longest gap {r['longest']} s, "
                  f"then every {statistics.median(tail):.3f} s")
    if want("k11"):
        r = b.leg("k11 the second address", EC, 40, refused=True,
                  urls=[f"http://{b.a.pi_ip}:{b.a.port + PORTS + 1}/none", u(EC)])
        kept("k11_failover", r, 1)
    if want("k12"):
        def swap():
            time.sleep(10)
            b.register([u(TWO)])
            time.sleep(8)
            # while a push is under way: its reply comes after 3.5 s
            b.pi.run(f"touch {WORK}/slow")
            time.sleep(1.5)
            b.sent_ca = far.upload_ca(b.dut, b.ca + b.ca, SET)
            time.sleep(11)
        r = b.leg("k12 another address, another CA", TWO, 30, urls=[u(EC)], during=swap)
        ends = {e["c"]: e for e in r["ev"] if e["ev"] == "close"}
        opens = [e for e in r["ev"] if e["ev"] == "open"]
        first = [e for e in opens if e["port"] == EC]
        second = [e for e in opens if e["port"] == TWO]
        run.check("k12_old_address_closed", len(first) == 1 and first[0]["c"] in ends and bool(second)
                  and ends[first[0]["c"]]["t"] - second[0]["t"] < 3, f"{len(first)} + {len(second)} connections")
        run.check("k12_replaced_ca_opens_a_new_one", b.sent_ca == 200 and len(second) == 2 and r["fail"] == 0,
                  f"upload {b.sent_ca}, {len(second)} connections to the second address")
        run.check("k12_deleted_webhook_closes_it", all(e["c"] in ends for e in opens), f"{len(ends)} of {len(opens)} closed")
    if want("k13"):
        r = b.leg("k13 the network forgets every one", FORGET, 60)
        # two, a pause of 30 s, the trial after it, then twice as long
        run.check("k13_a_pause_after_two_dead_ones", r["fail"] == 0 and r["resent"] in (2, 3) and r["twice"] == 0
                  and not r["held"], f"{r['resent']} sent again, {r['fail']} failed, {r['conns']} connections")
        b.clear_tc()
        b.tc(f"qdisc add dev {b.iface} handle ffff: ingress")
    if want("k14"):
        used = []

        def longer():
            time.sleep(12)
            b.register([u(EC)], 60)
            time.sleep(3)   # a push that was due still goes out
            c0, t0 = b.cpu_us("ha_webhook"), time.time()
            time.sleep(25)
            used.append((b.cpu_us("ha_webhook") - c0) / (time.time() - t0))
        r = b.leg("k14 the interval raised to 60 s", EC, 42, during=longer)
        run.check("k14_no_spin_until_the_next_push", bool(used) and used[0] < SPIN_US_PER_S and r["fail"] == 0,
                  f"{used[0] if used else -1:.0f} us of CPU time in a second between two pushes")
        run.metric("cpu_between_two_pushes", round(used[0]) if used else -1, "us/s")
    if want("k15") or want("k16"):
        # what an ESPNetLink's LTE (eMTC) does to a packet (measured 2026-12-17: 0.96 s there and back)
        b.tc(f"qdisc add dev {b.iface} root netem delay 950ms 40ms")
        try:
            if want("k15"):
                r = b.leg("k15 a round trip of a second", EC, 70)
                run.check("k15_one_round_trip_a_push", near(r["period"], 1, 12) and r["mean"] < 1.2,
                          f"median {r['period']} s, mean {r['mean']} s, longest {r['longest']} s")
                run.check("k15_slow_is_not_dead", r["conns"] == 1 and r["resent"] == 0 and r["twice"] == 0
                          and r["fail"] == 0, f"{r['reqs']} pushes on {r['conns']}, {r['resent']} sent again, "
                          f"{r['twice']} twice, {r['fail']} failed")
            if want("k16"):
                def once_slow():
                    time.sleep(25)
                    b.pi.run(f"touch {WORK}/forget")
                r = b.leg("k16 ... and the network forgets it", EC, 70, during=once_slow)
                run.check("k16_dead_on_a_slow_network_costs_no_push", r["fail"] == 0 and r["resent"] == 1
                          and r["conns"] == 2 and r["twice"] == 0 and r["longest"] < 12,
                          f"longest gap {r['longest']} s, {r['resent']} sent again, {r['fail']} failed")
                run.metric("gap_on_a_slow_network", r["longest"], "s")
        finally:
            b.tc(f"qdisc del dev {b.iface} root")
            b.clear_tc()
            b.tc(f"qdisc add dev {b.iface} handle ffff: ingress")


def legs_wifi(b, want):
    """w1, w2: the network under the connection goes away. False = the access
    point's daemon does not answer (bench_ap_net.sh up on the Pi)."""
    if "ap: on" not in b.ap("ap"):
        return False

    def came_back(tag, r, gap_max):
        req = sorted(e["t"] for e in r["ev"] if e["ev"] == "req" and e["port"] == EC)
        tail = [y - x for x, y in zip(req[-11:], req[-10:])]
        b.run.check(f"{tag}_back_on_a_new_connection",
                    r["fail"] <= 3 and r["twice"] <= 1 and r["conns"] == 2 and r["held"] and r["longest"] < gap_max
                    and near(statistics.median(tail), 1), f"{r['conns']} connections, {r['fail']} failed, "
                    f"longest gap {r['longest']} s, then every {statistics.median(tail):.3f} s")

    if want("w1"):
        def off():
            time.sleep(15)
            try:
                b.ap("ap off")
                time.sleep(20)
            finally:
                b.ap("ap on")
        came_back("w1_wifi_gone_for_20_s", b.leg("w1 the WiFi goes away", EC, 100, during=off, refused=True), 60)
    if want("w2"):
        def kick():
            time.sleep(15)
            _, out = b.pi.run(f"ip neigh show {b.dut_ip}")
            b.ap("ap kick " + out.split("lladdr ")[1].split()[0])
        came_back("w2_thrown_off_once", b.leg("w2 thrown off the access point", EC, 75, during=kick, refused=True), 40)
    return True


def leg_vpn(b):
    run, dut = b.run, b.dut
    _, srv_pub = b.pi.run("sudo -n cat /etc/wireguard/wg-bench-server.pub")
    code, kg = dut.api("/api/vpn/keygen", "POST", {})
    if len(srv_pub.strip()) != 44 or code != 200:
        raise pcbench.Bench(f"wg-bench's key, or keygen on the unit: {code}")
    b.wg = True
    b.pi.run(f"wg-bench peer {kg['public_key']} && wg-bench start")
    dut.restart({"vpn_manager": {
        "enabled": True, "type": "wireguard", "peer_public_key": srv_pub.strip(), "preshared_key": "",
        "address": VPN["own"], "routes": VPN["route"], "endpoint": b.a.pi_ip, "port": VPN["port"],
        "keepalive_s": 5, "default_route": False, "dns": "", "private_key": ""}})

    def connected(secs):
        t0 = time.time()
        while time.time() - t0 < secs:
            code, v = dut.api("/api/vpn", timeout=5)
            if code == 200 and v.get("state") == "connected":
                return True
            time.sleep(2)
        return False

    if not run.check("v1_tunnel_up", connected(90)):
        return
    time.sleep(10)
    url = f"https://{VPN['peer']}:{b.a.port + EC}/api/webhook/keepopen"
    r = b.leg("v1 through the tunnel", EC, 150, urls=[url])
    run.check("v1_one_connection_through_the_tunnel", r["conns"] == 1 and r["fail"] == 0 and r["resent"] == 0
              and r["twice"] == 0 and near(r["mean"], 1), f"{r['reqs']} pushes on {r['conns']}, mean {r['mean']} s")

    def down():
        time.sleep(15)
        dut.api("/api/wifi/try", "POST", {"ssid": "wican-no-such-net", "password": "nothing-here", "channel": 1},
                timeout=10)
    r = b.leg("v1 the tunnel goes down", EC, 110, urls=[url], during=down, refused=True)
    req = sorted(e["t"] for e in r["ev"] if e["ev"] == "req" and e["port"] == EC)
    tail = [y - x for x, y in zip(req[-11:], req[-10:])]
    run.check("v1_back_after_the_tunnel", connected(5) and r["conns"] == 2 and r["held"] and r["longest"] > 2.5
              and r["fail"] <= 8 and near(statistics.median(tail), 1), f"{r['conns']} connections, {r['fail']} "
              f"failed, longest gap {r['longest']} s, then every {statistics.median(tail):.3f} s")


def leg_destinations(b, found_dd):
    """d1: four rows every second, three with the switch, the webhook beside."""
    run, dut = b.run, b.dut

    def row(name, port, keep, tls=True):
        return {"name": name, "type": "https" if tls else "http", "enabled": True, "period_s": 1, "full_first": False,
                "url": f"{'https' if tls else 'http'}://{b.a.pi_ip}:{b.a.port + port}/in", "cert_set": SET if tls else "",
                "keep_open": keep}

    def ram():
        low = []
        for _ in range(12):
            low.append(dut.get("/api/status")["memory"]["internal"])
            time.sleep(1.5)
        return statistics.median(m["free"] for m in low), min(m["min_free"] for m in low), \
            min(m.get("largest_block", m.get("largest", 0)) for m in low)

    dut.restart({"data_destinations": {"enabled": True, "destinations": [
        row("one", EC, True), row("two", HTTP, True, tls=False), row("three", CHUNK, True), row("four", TWO, False)]}})
    time.sleep(25)
    b.clear_log()
    time.sleep(30)
    d = {x["name"]: x for x in dut.get("/api/destinations")["destinations"]}
    ev = b.log()
    got = {n: summary([e for e in ev if e["port"] == p]) for n, p in
           (("one", EC), ("two", HTTP), ("three", CHUNK), ("four", TWO))}
    print("  d1: " + json.dumps(got), flush=True)
    run.check("d1_first_two_keep_their_connection",
              all(got[n]["conns"] == 1 and d[n]["connection"]["open"] for n in ("one", "two")),
              f"one {got['one']['conns']}, two {got['two']['conns']} connections")
    run.check("d1_third_and_the_one_without_connect_each_time",
              all(got[n]["conns"] == got[n]["reqs"] > 3 and "connection" not in d[n] for n in ("three", "four"))
              and d["three"]["keep_open"] and not d["four"]["keep_open"],
              f"three {got['three']['conns']}, four {got['four']['conns']} connections")
    run.check("d1_nothing_failed", all(d[n]["fail"] == 0 for n in got), str({n: d[n]["fail"] for n in got}))

    # only the two that keep theirs, at the period they ask for
    dut.restart({"data_destinations": {"enabled": True, "destinations": [
        row("one", EC, True), row("two", TWO, True)]}})
    time.sleep(25)
    b.register([b.url(EC)])
    time.sleep(8)
    b.clear_log()
    free, floor, block = ram()
    time.sleep(10)
    ev = b.log()
    two = summary([e for e in ev if e["port"] == TWO])
    both = summary([e for e in ev if e["port"] == EC])
    print("  d1: " + json.dumps({"two": two, "one + webhook": both}), flush=True)
    run.check("d1_a_row_every_second", near(two["period"], 1) and near(two["mean"], 1),
              f"median {two['period']} s, mean {two['mean']} s")
    run.check("d1_three_connections_stay_open", two["conns"] == 1 and both["conns"] == 2,
              f"{two['conns']} + {both['conns']}")
    run.metric("internal_free_with_three_open", int(free), "B")
    run.metric("internal_min_free_with_three_open", int(floor), "B")
    run.metric("largest_internal_block_with_three_open", int(block), "B")
    dut.api("/api/webhook", "DELETE")
    dut.sweep()


def leg_off(b, found_dd):
    run, dut = b.run, b.dut
    dut.restart({"ha_webhooks": {"keep_open": False}, "data_destinations": found_dd})
    time.sleep(25)
    r = b.leg("o1 switched off", EC, 45)
    run.check("o1_off_is_a_connection_for_each_push", r["fail"] == 0 and r["conns"] == r["reqs"] and r["opened"] == 0
              and not r["held"] and r["twice"] == 0, f"{r['reqs']} pushes on {r['conns']}")
    run.check("o1_off_has_the_old_period", 2.4 < r["period"] < 3.6, f"{r['period']} s (2.9 s before the change)")
    run.metric("https_period_at_1_s_switched_off", r["period"], "s")
    doc = dut.settings("ha_webhooks")
    run.check("o1_a_registration_leaves_the_switch_off", doc.get("keep_open") is False, f"{doc.get('keep_open')}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dut", default="localhost:18086")
    ap.add_argument("--pi", default="rpi001")
    ap.add_argument("--pi-ip", default="10.42.1.1")
    ap.add_argument("--dut-ip", default="10.42.1.41", help="the unit's address as the Pi sees it")
    ap.add_argument("--port", type=int, default=8500)
    ap.add_argument("--only", default="", help="legs, separated by commas (k1 to k16, w1, w2, v1, d1, o1)")
    a = ap.parse_args()
    b = Bench(a)
    b.dut_ip = a.dut_ip
    run, dut = b.run, b.dut
    only = [x.strip() for x in a.only.split(",") if x.strip()]

    def want(leg):
        return not only or leg in only

    st0 = dut.get("/api/status")
    dut.as_found()
    found = dut.settings("ha_webhooks")
    found_dd = dut.settings("data_destinations")
    found_vpn = dut.settings("vpn_manager")
    docs = {"ha_webhooks": found, "data_destinations": found_dd, "vpn_manager": found_vpn}
    sets = far.set_names(dut)
    partial = f"legs: {', '.join(only)}" if only else ""
    print(f"as found: {st0.get('version')}, webhook enabled {found.get('enabled')}, keep_open "
          f"{found.get('keep_open')}, {len(found_dd.get('destinations', []))} destinations, sets {sets}", flush=True)
    try:
        if not run.check("t0_the_firmware_has_the_switch", "keep_open" in found, f"{found.get('keep_open')}"):
            raise pcbench.Bench("this firmware has no keep_open")
        _, out = b.pi.run(f"ip -o route get {a.dut_ip}")
        b.iface = out.split(" dev ")[1].split()[0]
        _, was = b.pi.run(f"sudo -n tc qdisc show dev {b.iface} ingress")
        if was.strip():
            raise pcbench.Bench(f"{b.iface} on the Pi has an ingress qdisc already: {was.strip()[:120]}")
        b.tc(f"qdisc add dev {b.iface} handle ffff: ingress")
        print(b.pi.start("rpi001.local", a.port, b.iface), flush=True)
        _, b.ca = b.pi.run(f"cat {WORK}/ca.pem")
        far.upload_ca(dut, b.ca, SET)
        dut.restart({"ha_webhooks": {"cert_set": SET, "keep_open": True}})
        time.sleep(25)
        legs_webhook(b, want)
        if (want("w1") or want("w2")) and not legs_wifi(b, want):
            partial = partial or "without w1 and w2: no answer from the access point's daemon"
            print("SKIP: w1, w2: no answer from the access point's daemon", flush=True)
        if want("v1"):
            leg_vpn(b)
            dut.restart({"vpn_manager": found_vpn})
            time.sleep(25)
        if want("d1"):
            leg_destinations(b, found_dd)
        if want("o1"):
            leg_off(b, found_dd)
    except (pcbench.Bench, KeyError, IndexError, TypeError) as e:
        run.check("bench", False, f"{type(e).__name__}: {e}")
    finally:
        try:
            dut.api("/api/webhook", "DELETE")
            if any(dut.settings(n) != d for n, d in docs.items()):
                dut.restart(docs)
                time.sleep(10)
            dut.api(f"/api/certs?set={SET}", "DELETE")
            back = all(dut.settings(n) == d for n, d in docs.items())
            run.check("t9_everything_as_found", back and far.set_names(dut) == sets, "")
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("t9_everything_as_found", False, str(e))
        finally:
            if b.iface:
                b.clear_tc()
            if b.wg:
                b.pi.run("wg-bench stop >/dev/null 2>&1 ; true")
            b.pi.stop()
    sys.exit(run.verdict(partial=partial))


if __name__ == "__main__":
    main()
