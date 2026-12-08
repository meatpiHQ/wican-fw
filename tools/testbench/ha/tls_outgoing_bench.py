#!/usr/bin/env python3
"""Outgoing TLS: what the unit offers, what it refuses, and a certificate's
dates with and without a clock.

The claims (the EU cybersecurity list's item C6, built 2026-12-08), for every
TLS connection the unit opens to a server it verifies (the pushes to Home
Assistant and the other https destinations, the update server, the MQTT
broker):

  1. The unit's hello offers no cipher suite with static RSA key exchange
     (no forward secrecy), and a server that takes nothing else is refused.
  2. The unit never renegotiates: a server that asks for a second handshake
     on a connection gets none.
  3. A certificate's dates are checked. With the clock set, a certificate
     that has run out is refused as `cert_expired` and one that is not valid
     yet as `cert_future`.
  4. A unit whose clock is not set (Ali's decision of 2026-12-08: "check once
     the clock is set") still works: dates are not judged, except that a
     certificate that ran out before this firmware was built is refused.
     `GET /api/certs` says which of the two holds (`dates.judged`) and the
     day (`dates.floor`), and the log says it once per boot. The other
     checks (the name, the root) are untouched.
  5. A CA that is there and cannot be read refuses every server that uses
     its set. The built-in bundle never takes a named CA's place (an
     address by IP does not compare the name, so any public certificate
     would pass there).

The far ends are this bench's own, on the Pi, with certificates made for the
run under a root made for the run (the source they share with the stage
`pushfail`). The instruments for claims 1 and 2 are checked first with the
Pi's own OpenSSL as the client: a client that offers static RSA is taken, one
that renegotiates is seen to, one that refuses is seen to refuse.

A unit without a clock is made by switching the clock manager off for the
legs (a planned restart): the manager then never calls the clock set, which
is what the rule goes by.

Legs:
  t0   as found: the settings of the webhook, the broker, the updates and
       the clock; the certificate sets; the clock set and `dates.judged` true
  u0   clock set, the update server the unit is set to, through the
       built-in bundle: the check passes (judged when that server is a
       public https one and the bench has a way out; n6 goes with it)
  t1   the far ends up on the Pi, the instruments checked
  --   restart 1: the run's root as the certificate set of the webhook, the
       broker and the updates; the broker's and the update server's address =
       the far end with the old certificate
  h1   the unit's hello, kept by a far end: no suite with static RSA, no
       protocol below TLS 1.2
  h2   a server that takes static RSA and nothing else: refused
  h3   a server that asks for a second handshake: none happens
  d1   clock set: a certificate that ran out before the firmware was built,
       one that ran out yesterday (`cert_expired`, flags 0x1), one that
       starts tomorrow (`cert_future`, flags 0x200), the good one delivered
  m1   the broker's certificate has run out: the W line says so
  u1   the update server's certificate has run out: the check's result is
       `cert_expired`
  --   restart 2: the clock manager off, the broker's address = a far end
       that speaks enough MQTT to stay connected, with the certificate that
       starts tomorrow
  n0   `dates.judged` false, the same floor
  n1   the certificate that starts tomorrow: delivered
  n2   the one that ran out before the firmware was built: `cert_expired`
  n3   another name, another root: refused as with a clock
  n4   the good one delivered; the log said "the clock is not set" once
  n5   the broker whose certificate starts tomorrow: connected; the update
       server's old certificate: the check's result is still `cert_expired`
  --   restart 3, still without a clock: a set whose CA cannot be read as
       the webhook's; the broker and the update server through the built-in
       bundle, the broker's address = the good far end (the run's root is
       in no bundle)
  x1   the set whose CA cannot be read: `cert_untrusted` as the check's own
       refusal (`tls -0x2700`, not the bundle's `-0x3000`), one W line
  m2   the broker under no root of the bundle: the W line says so
  n6   no clock, the update server the unit is set to, through the
       built-in bundle: the check passes
  t9   everything as found (restart 4): the settings, the registration, the
       sets, the clock; no reset nobody asked for, no E line of the own tags

  python tools/testbench/ha/tls_outgoing_bench.py --dut localhost:18090
      --pi rpi001 [--name rpi001.local] [--port 8480]

The far ends take port+1 to port+10 on the Pi and need python3 with
`cryptography` and pyOpenSSL (the Pi's own).

Prints `TLS OUTGOING PASS`. Written 2026-12-08.
"""
import argparse
import base64
import datetime
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)
import pcbench  # noqa: E402
import push_fail_reason_bench as pushfail  # noqa: E402  (the far ends' shared part, the push cycle)

SET = "tlsout"
SET_X = "tlsoutx"
# a CA file as an owner may pick one by mistake: the armour of a certificate
# around something that is none. The upload route takes it (it looks at the
# armour; the TLS library reads the content at the first connection).
UNREADABLE_CA = ("-----BEGIN CERTIFICATE-----\n"
                 + base64.encodebytes(b"the bench's CA that no TLS library can read. " * 8).decode()
                 + "-----END CERTIFICATE-----\n")
WORK = "/tmp/wican_tlsout"
HOOK = "/api/webhook/wican-tlsout"

# TLS_RSA_WITH_* of the IANA registry: the server's RSA key encrypts the
# session's secret, so a key that leaks later opens every recorded session.
STATIC_RSA = {
    0x0001, 0x0002, 0x0003, 0x0004, 0x0005, 0x0006, 0x0007, 0x0008, 0x0009, 0x000A, 0x002F, 0x0035, 0x003B,
    0x003C, 0x003D, 0x0041, 0x0084, 0x0096, 0x009C, 0x009D, 0x00BA, 0x00C0, 0xC03C, 0xC03D, 0xC050, 0xC051,
    0xC07A, 0xC07B, 0xC09C, 0xC09D, 0xC0A0, 0xC0A1,
}
# OpenSSL's words for a key exchange whose session keys cannot be had from a
# long-term key later ("kx-any" is TLS 1.3, which has no other kind)
FORWARD_SECRET = {"kx-any", "kx-ecdhe", "kx-dhe", "kx-ecdhe-psk", "kx-dhe-psk"}
NOT_A_SUITE = {0x00FF, 0x5600}   # signalling values (renegotiation info, fallback)

SERVER_SRC = pushfail.SERVER_LIB + r'''

import json
import re
import struct

from OpenSSL import SSL

floor = datetime.datetime.strptime(sys.argv[4], "%Y-%m-%d")     # the unit's floor day
CERTS = {
    "good": leaf("good", root, root_key, name),
    "old": leaf("old", root, root_key, name, start=floor - 40 * DAY, end=floor - 2 * DAY),
    "yesterday": leaf("yesterday", root, root_key, name, start=NOW - 30 * DAY, end=NOW - DAY),
    "future": leaf("future", root, root_key, name, start=NOW + DAY, end=NOW + 30 * DAY),
    "other_name": leaf("other_name", root, root_key, "another-host.bench.example"),
    "stranger": leaf("stranger", other, other_key, name),
}


def note(path, text):
    with open(os.path.join(work, path), "a") as f:
        f.write(text.replace("\n", " ") + "\n")


def last_line(path):
    try:
        with open(os.path.join(work, path)) as f:
            return (f.read().strip().splitlines() or ["nothing"])[-1]
    except OSError:
        return "nothing"


# what OpenSSL knows about every suite: the bench names the unit's offers with it
ALL = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ALL.set_ciphers("ALL:COMPLEMENTOFALL:@SECLEVEL=0")
with open(os.path.join(work, "suites.json"), "w") as f:
    json.dump({str(c["id"] & 0xFFFF): [c["name"], c.get("kea", "")] for c in ALL.get_ciphers()}, f)


def keeps_hello(conn):
    """Keep the hello (the handshake message, whole) and close."""
    body = b""
    try:
        conn.settimeout(5)
        buf = b""
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf += chunk
            body, pos = b"", 0
            while pos + 5 <= len(buf) and buf[pos] == 22:
                size = int.from_bytes(buf[pos + 3:pos + 5], "big")
                if pos + 5 + size > len(buf):
                    break
                body += buf[pos + 5:pos + 5 + size]
                pos += 5 + size
            if len(body) >= 4 and len(body) >= 4 + int.from_bytes(body[1:4], "big"):
                break
    except OSError:
        pass
    if body:
        with open(os.path.join(work, "hello.hex"), "w") as f:
            f.write(body.hex())
    conn.close()


RSA_ONLY = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
RSA_ONLY.maximum_version = ssl.TLSVersion.TLSv1_2
RSA_ONLY.set_ciphers("AES256-GCM-SHA384:AES128-GCM-SHA256:AES256-SHA256:AES128-SHA256:AES256-SHA:AES128-SHA"
                     ":@SECLEVEL=0")
RSA_ONLY.load_cert_chain(*CERTS["good"])


def static_rsa_only(conn):
    """A server that takes static RSA key exchange and nothing else."""
    try:
        conn.settimeout(5)
        tls = RSA_ONLY.wrap_socket(conn, server_side=True)
        note("rsa.txt", "agreed " + tls.cipher()[0])
        tls.close()
    except (OSError, ssl.SSLError) as e:
        note("rsa.txt", "refused " + str(e)[:120])
    conn.close()


RENEG = SSL.Context(SSL.TLS_SERVER_METHOD)
RENEG.set_max_proto_version(SSL.TLS1_2_VERSION)     # TLS 1.3 has no renegotiation
RENEG.use_certificate_file(CERTS["good"][0])
RENEG.use_privatekey_file(CERTS["good"][1])


def wait_s(sock, seconds):
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVTIMEO, struct.pack("ll", seconds, 0))


def asks_again(sock):
    """Take the request, ask for a second handshake on the connection (a TLS
    1.2 HelloRequest), answer 204 if the connection is still there. The
    record: whether a second handshake was finished (the peer's Finished
    message is another one then)."""
    out = "no handshake"
    try:
        wait_s(sock, 10)
        conn = SSL.Connection(RENEG, sock)
        conn.set_accept_state()
        conn.do_handshake()
        req = b""
        while b"\r\n\r\n" not in req:
            req += conn.recv(4096)
        head, _, body = req.partition(b"\r\n\r\n")
        m = re.search(rb"content-length:\s*(\d+)", head, re.I)
        while len(body) < (int(m.group(1)) if m else 0):
            body += conn.recv(4096)
        first = conn.get_peer_finished()
        conn.renegotiate()
        conn.do_handshake()                         # the HelloRequest goes out
        wait_s(sock, 3)
        said = "silence"
        try:
            conn.recv(1)                            # a new hello (handled inside), an alert, or nothing
        except SSL.WantReadError:
            pass
        except SSL.Error as e:
            said = repr(e)[:150]
        out = ("renegotiated" if conn.get_peer_finished() != first else "refused") + " " + said
        try:
            conn.sendall(b"HTTP/1.1 204 No Content\r\nContent-Length: 0\r\n\r\n")
            conn.shutdown()
        except (OSError, SSL.Error):
            pass
    except (OSError, SSL.Error) as e:
        out = "error " + repr(e)[:150]
    note("renego.txt", out)
    sock.close()


MQTT_TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
MQTT_TLS.load_cert_chain(*CERTS["future"])


def packet(tls):
    """One MQTT control packet: (its first byte, its body); (None, b"") at the end."""
    head = tls.recv(1)
    if not head:
        return None, b""
    size, shift = 0, 0
    while True:
        b = tls.recv(1)
        if not b:
            return None, b""
        size |= (b[0] & 0x7F) << shift
        shift += 7
        if not b[0] & 0x80:
            break
    body = b""
    while len(body) < size:
        chunk = tls.recv(size - len(body))
        if not chunk:
            return None, b""
        body += chunk
    return head[0], body


def broker(conn):
    """A broker as far as a client needs one to stay connected (MQTT 3.1.1):
    CONNACK, SUBACK, UNSUBACK, PUBACK, PINGRESP."""
    try:
        conn.settimeout(120)
        tls = MQTT_TLS.wrap_socket(conn, server_side=True)
        while True:
            first, body = packet(tls)
            if first is None or first >> 4 == 14:
                break
            kind = first >> 4
            if kind == 1:
                note("mqtt.txt", "connected level %d" % (body[6] if len(body) > 6 else 0))
                tls.sendall(b"\x20\x02\x00\x00")
            elif kind == 8:
                count, pos = 0, 2
                while pos < len(body):
                    pos += 2 + int.from_bytes(body[pos:pos + 2], "big") + 1
                    count += 1
                tls.sendall(bytes([0x90, 2 + count]) + body[:2] + b"\x00" * count)
            elif kind == 10:
                tls.sendall(b"\xb0\x02" + body[:2])
            elif kind == 3 and (first >> 1) & 3 == 1:
                pos = 2 + int.from_bytes(body[:2], "big")
                tls.sendall(b"\x40\x02" + body[pos:pos + 2])
            elif kind == 12:
                tls.sendall(b"\xd0\x00")
    except (OSError, ssl.SSLError) as e:
        note("mqtt.txt", "ended " + str(e)[:80])
    conn.close()


def client(*, ciphers=None, options=0):
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    c.maximum_version = ssl.TLSVersion.TLSv1_2
    c.options |= options
    if ciphers:
        c.set_ciphers(ciphers)
    return c


def self_check():
    """The instruments, met by the Pi's own OpenSSL before the unit meets them."""
    out = []
    try:
        with socket.create_connection(("127.0.0.1", base + 6), timeout=5) as s:
            with client(ciphers="AES256-GCM-SHA384:@SECLEVEL=0").wrap_socket(s) as tls:
                out.append("rsa=" + tls.cipher()[0])
    except (OSError, ssl.SSLError) as e:
        out.append("rsa=FAILED_" + str(e)[:40].replace(" ", "_"))
    for tag, options in (("again", 0), ("never", ssl.OP_NO_RENEGOTIATION)):
        try:
            with socket.create_connection(("127.0.0.1", base + 7), timeout=10) as s:
                with client(options=options).wrap_socket(s) as tls:
                    tls.sendall(b"POST /self HTTP/1.1\r\nHost: self\r\nContent-Length: 0\r\n\r\n")
                    try:
                        tls.recv(200)
                    except (OSError, ssl.SSLError):
                        pass
        except (OSError, ssl.SSLError):
            pass
        time.sleep(1)
        out.append(tag + "=" + last_line("renego.txt").split(" ")[0])
    for path in ("rsa.txt", "renego.txt"):
        try:
            os.remove(os.path.join(work, path))
        except OSError:
            pass
    return " ".join(out)


http_server(base + 1, CERTS["good"], os.path.join(work, "count"))
http_server(base + 2, CERTS["old"])
http_server(base + 3, CERTS["yesterday"])
http_server(base + 4, CERTS["future"])
raw_server(base + 5, keeps_hello)
raw_server(base + 6, static_rsa_only)
raw_server(base + 7, asks_again)
http_server(base + 8, CERTS["other_name"])
http_server(base + 9, CERTS["stranger"])
raw_server(base + 10, broker)
print("READY", ssl.OPENSSL_VERSION, "SELF", self_check(), flush=True)
while True:
    time.sleep(3600)
'''


def parse_hello(body):
    """A ClientHello handshake message: (legacy version, the suites, the
    extensions as {type: bytes})."""
    if len(body) < 43 or body[0] != 1:
        raise ValueError("not a ClientHello")
    p = 4
    version = int.from_bytes(body[p:p + 2], "big")
    p += 2 + 32
    p += 1 + body[p]                                    # the session id
    n = int.from_bytes(body[p:p + 2], "big")
    p += 2
    suites = [int.from_bytes(body[p + i:p + i + 2], "big") for i in range(0, n, 2)]
    p += n
    p += 1 + body[p]                                    # the compression methods
    ext = {}
    if p + 2 <= len(body):
        end = p + 2 + int.from_bytes(body[p:p + 2], "big")
        p += 2
        while p + 4 <= end:
            kind = int.from_bytes(body[p:p + 2], "big")
            size = int.from_bytes(body[p + 2:p + 4], "big")
            ext[kind] = body[p + 4:p + 4 + size]
            p += 4 + size
    return version, suites, ext


def offered_versions(version, ext):
    """The protocol versions a hello offers: the supported_versions extension
    (43) when it is there, the legacy field otherwise."""
    raw = ext.get(43)
    if not raw:
        return [version]
    return [int.from_bytes(raw[1 + i:3 + i], "big") for i in range(0, raw[0], 2)]


def far_file(pi, name):
    code, out = pi.run(f"cat {WORK}/{name} 2>/dev/null")
    return out


def w_lines(dut, needle):
    return [ln for ln in dut.ring_lines() if ln.startswith("W (") and needle in ln]


def wait_for(fn, seconds, step=2):
    t0 = time.time()
    while True:
        r = fn()
        if r or time.time() - t0 > seconds:
            return r
        time.sleep(step)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18090", help="host:port of the DUT's API (a tunnel)")
    ap.add_argument("--pi", default="rpi001", help="the bench Pi (ssh host)")
    ap.add_argument("--name", default="rpi001.local", help="the Pi's name as the unit resolves it")
    ap.add_argument("--port", type=int, default=8480, help="the far ends take port+1 to port+10 on the Pi")
    args = ap.parse_args()

    run = pcbench.Run("TLS OUTGOING")
    dut = pcbench.Dut(args.dut, own_tags=("ha_webhooks", "http_client_manager", "cert_manager", "mqtt_manager",
                                         "fw_update"))
    pi = pushfail.Pi(args.pi, work=WORK, src=SERVER_SRC, ports=10)
    P = args.port

    def at(offset, scheme="https"):
        return f"{scheme}://{args.name}:{P + offset}{HOOK}"

    def dates():
        d = dut.get("/api/certs").get("dates")
        return d if isinstance(d, dict) else {}

    def update_check(wait=40):
        """Ask for an update check and wait for its result (`last_check`)."""
        n0 = (dut.get("/api/fw_update").get("last_check") or {}).get("count", 0)
        dut.api("/api/fw_update/check", "POST", {})
        lc = wait_for(lambda: [c for c in [dut.get("/api/fw_update").get("last_check") or {}]
                               if c.get("count", 0) > n0], wait, step=1)
        return lc[0] if lc else {}

    def leg(tag, offset, reasons, codes, status="failed"):
        """One address, two push cycles, the entries compared (`codes`:
        regular expressions). Returns the entries as (reason, code)."""
        st = pushfail.cycle(dut, [at(offset)])
        f = st.get("failures") if isinstance(st.get("failures"), list) else []
        got = [(e.get("reason"), e.get("code")) for e in f]
        ok = (st.get("status") == status and [r for r, _ in got] == list(reasons)
              and all(re.fullmatch(c, str(code or "")) for (_, code), c in zip(got, codes)))
        run.check(f"{tag}: {', '.join(reasons) or 'delivered'}", ok, f"status={st.get('status')!r} failures={got}")
        return st, got

    # t0: as found
    st0 = dut.get("/api/status")
    found = {n: dut.settings(n) for n in ("ha_webhooks", "mqtt_manager", "fw_update", "rtc_manager")}
    found_sets = pushfail.set_names(dut)
    dut.as_found()
    run.check("t0 the DUT answers, its settings and the certificate sets read",
              "cert_set" in found["ha_webhooks"] and "enabled" in found["rtc_manager"]
              and SET not in found_sets and SET_X not in found_sets,
              f"webhook cert_set={found['ha_webhooks'].get('cert_set')!r} broker={found['mqtt_manager'].get('url')!r} "
              f"clock manager enabled={found['rtc_manager'].get('enabled')} sets={found_sets}")
    d0 = dates()
    code, rtc = dut.api("/api/rtc")
    today = datetime.datetime.utcnow().date()
    floor_ok = bool(re.fullmatch(r"20\d\d-\d\d-\d\d", str(d0.get("floor") or "")))
    floor = d0.get("floor") if floor_ok else str(today - datetime.timedelta(days=1))
    run.check("t0 the clock is set and `GET /api/certs` says dates are judged, with the firmware's floor day",
              code == 200 and isinstance(rtc, dict) and rtc.get("valid") is True and d0.get("judged") is True
              and floor_ok and floor <= str(today),
              f"rtc valid={rtc.get('valid') if isinstance(rtc, dict) else rtc!r} dates={d0!r}")

    # u0: the built-in bundle against a real public chain, the clock set. A check
    # that fails for the network (no way out of the bench) judges nothing; one
    # that fails for the certificate or the handshake is a finding.
    fw0 = found["fw_update"]
    public = str(fw0.get("base_url") or "").startswith("https://") and not fw0.get("cert_set")
    lc = update_check() if public else {}
    tls_said_no = str(lc.get("error") or "").startswith(("cert", "tls"))
    bundle_legs = public and lc.get("ok") is True
    if bundle_legs or tls_said_no:
        run.check("u0 clock set, the update server the unit is set to, through the built-in bundle: the check "
                  "passes", bundle_legs, json.dumps(lc)[:160])
    else:
        print("NOTE: u0 and n6 (the built-in bundle against the unit's own update server) are NOT judged: "
              + (f"the check did not get there ({json.dumps(lc)[:120]})" if public
                 else "the unit's update server is not a public https one"), flush=True)
    run.metric("public_bundle_legs", "judged" if bundle_legs or tls_said_no else "not judged")

    mqtt_w = "mqtt_manager: the broker's certificate has expired"
    try:
        # t1: the far ends
        ready = pi.start(args.name, P, floor)
        code, ca_pem = pi.run(f"cat {WORK}/ca.pem")
        try:
            table = {int(k): v for k, v in json.loads(far_file(pi, "suites.json")).items()}
        except ValueError:
            table = {}
        run.check("t1 the far ends are up on the Pi, the run's root and OpenSSL's suite table read",
                  "READY" in ready and "BEGIN CERTIFICATE" in ca_pem and len(table) > 50,
                  f"{ready[:44]} {len(table)} suites known")
        self_said = ready.split("SELF", 1)[-1].split()
        run.check("t1 the instruments, with the Pi's OpenSSL as the client: static RSA is taken when offered, "
                  "a second handshake is seen when it happens and when it is refused",
                  "rsa=AES256-GCM-SHA384" in self_said and "again=renegotiated" in self_said
                  and "never=refused" in self_said, " ".join(self_said))

        up = pushfail.upload_ca(dut, ca_pem, SET)
        dut.restart({"ha_webhooks": {"cert_set": SET},
                     "mqtt_manager": {"enabled": True, "url": f"mqtts://{args.name}:{P + 2}", "cert_set": SET,
                                      "ca_file": ""},
                     "fw_update": {"base_url": f"https://{args.name}:{P + 2}/", "cert_set": SET}})
        run.check("t1 the run's root uploaded; it is the certificate set of the webhook, the broker and the "
                  "updates (restart 1)",
                  up == 200 and all(dut.settings(n).get("cert_set") == SET
                                    for n in ("ha_webhooks", "mqtt_manager", "fw_update")), f"http {up}")

        # h1: the hello
        pushfail.cycle(dut, [at(5)])
        try:
            version, suites, ext = parse_hello(bytes.fromhex(far_file(pi, "hello.hex").strip()))
        except ValueError as e:
            version, suites, ext = 0, [], {}
            run.check("h1 the unit's hello reached the far end and reads", False, str(e))
        real = [s for s in suites if s not in NOT_A_SUITE]
        # 0x13xx is TLS 1.3, whatever OpenSSL's table holds of it (it has no
        # entry for the two CCM suites the unit offers)
        kea = {s: (table.get(s) or (["TLS 1.3", "kx-any"] if s >> 8 == 0x13 else ["?", "?"])) for s in real}
        static = [f"0x{s:04X} {kea[s][0]}" for s in real if s in STATIC_RSA or kea[s][1] == "kx-rsa"]
        weak = [f"0x{s:04X} {kea[s][0]} ({kea[s][1]})" for s in real
                if kea[s][1] != "?" and kea[s][1] not in FORWARD_SECRET]
        unknown = [f"0x{s:04X}" for s in real if kea[s][1] == "?"]
        kinds = sorted({kea[s][1] for s in real})
        run.check("h1 the unit's hello offers no cipher suite with static RSA key exchange",
                  len(real) > 0 and not static,
                  f"{len(real)} suites, key exchanges {kinds}; static RSA: {static or 'none'}")
        run.check("h1 every offered suite that OpenSSL knows has forward secrecy",
                  len(real) > 0 and not weak,
                  f"without: {weak or 'none'}; not in OpenSSL's table: {unknown or 'none'}")
        versions = offered_versions(version, ext)
        run.check("h1 no protocol below TLS 1.2 is offered", bool(versions) and min(versions) >= 0x0303,
                  " ".join(f"0x{v:04X}" for v in versions))
        run.metric("hello_suites", len(real))

        # h2: static RSA and nothing else
        leg("h2 a server that takes static RSA key exchange and nothing else", 6, ["tls_refused"],
            [r"tls -0x7780"])
        said = far_file(pi, "rsa.txt").strip().splitlines()
        run.check("h2 the far end agreed on nothing", len(said) >= 2 and all(s.startswith("refused") for s in said),
                  (said[-1:] or ["nothing recorded"])[0][:110])

        # h3: renegotiation
        st = pushfail.cycle(dut, [at(7)])
        said = far_file(pi, "renego.txt").strip().splitlines()
        again = [s for s in said if s.startswith("renegotiated")]
        got = [(e.get("reason"), e.get("code")) for e in st.get("failures") or []]
        run.check("h3 a server that asks for a second handshake on the connection gets none",
                  len(said) >= 2 and not again and all(s.startswith("refused") for s in said),
                  f"{len(said)} connections, {len(again)} renegotiated; the far end: "
                  f"{(said[-1:] or ['nothing recorded'])[0][:90]}; the unit: status={st.get('status')!r} {got}")
        run.metric("renegotiations", len(again))

        # d1: the dates, the clock set
        expired = r"tls -0x2700 flags 0x1"
        leg("d1 clock set, a certificate that ran out before the firmware was built", 2, ["cert_expired"], [expired])
        leg("d1 clock set, a certificate that ran out yesterday", 3, ["cert_expired"], [expired])
        leg("d1 clock set, a certificate that starts tomorrow", 4, ["cert_future"], [r"tls -0x2700 flags 0x200"])
        n0 = pi.delivered()
        leg("d1 clock set, the good far end", 1, [], [], status="ok")
        run.check("d1 the pushes arrived there", pi.delivered() - n0 >= 2, f"+{pi.delivered() - n0}")

        # m1: the broker
        w = wait_for(lambda: w_lines(dut, mqtt_w), 40)
        run.check("m1 the broker's certificate has run out: the W line says so",
                  bool(w), (w[-1:] or [""])[0][:150] or "no such line in the log")
        lc = update_check()
        run.check("u1 the update server's certificate has run out: the check's result is `cert_expired`",
                  lc.get("ok") is False and lc.get("error") == "cert_expired", json.dumps(lc)[:160])

        # the unit without a clock
        dut.restart({"rtc_manager": {"enabled": False},
                     "mqtt_manager": {"url": f"mqtts://{args.name}:{P + 10}"}})
        dn = wait_for(lambda: dates() if dates().get("judged") is False else None, 20) or dates()
        code, rtc = dut.api("/api/rtc")
        run.check("n0 the clock manager is off (restart 2): `dates.judged` is false, the floor is the same day",
                  dn.get("judged") is False and dn.get("floor") == floor
                  and not (code == 200 and isinstance(rtc, dict) and rtc.get("valid") is True),
                  f"dates={dn!r} /api/rtc http {code}")
        n0 = pi.delivered()
        leg("n1 no clock, a certificate that starts tomorrow", 4, [], [], status="ok")
        leg("n2 no clock, a certificate that ran out before the firmware was built", 2, ["cert_expired"], [expired])
        leg("n3 no clock, a certificate for another name", 8, ["cert_name"], [r"tls -0x2700 flags 0x4"])
        leg("n3 no clock, a certificate under another root", 9, ["cert_untrusted"], [r"tls -0x2700 flags 0x8"])
        leg("n4 no clock, the good far end", 1, [], [], status="ok")
        run.check("n4 the pushes arrived there", pi.delivered() - n0 >= 2, f"+{pi.delivered() - n0}")
        w = w_lines(dut, "cert_manager: the clock is not set")
        run.check("n4 the log says once that the clock is not set and what that means for certificates",
                  len(w) == 1 and floor in w[0], f"{len(w)} line(s): {(w[-1:] or [''])[0][:170]}")
        up = wait_for(lambda: (dut.get("/api/status").get("bits") or {}).get("mqtt_connected") is True, 40)
        said = far_file(pi, "mqtt.txt").strip().splitlines()
        run.check("n5 no clock, a broker whose certificate starts tomorrow: connected",
                  up is True and any(s.startswith("connected") for s in said) and not w_lines(dut, "mqtt_manager: the "
                                                                                           "broker's certificate"),
                  f"mqtt_connected={up} the far end: {(said[-1:] or ['nothing recorded'])[0][:80]}")
        lc = update_check()
        run.check("n5 no clock, the update server's certificate that ran out before the firmware was built: "
                  "`cert_expired`", lc.get("ok") is False and lc.get("error") == "cert_expired", json.dumps(lc)[:160])

        # a CA that cannot be read, and the built-in bundle, still without a clock
        up = pushfail.upload_ca(dut, UNREADABLE_CA, SET_X)
        dut.restart({"ha_webhooks": {"cert_set": SET_X},
                     "mqtt_manager": {"url": f"mqtts://{args.name}:{P + 1}", "cert_set": "", "ca_file": ""},
                     "fw_update": {"base_url": fw0.get("base_url"), "cert_set": fw0.get("cert_set")}})
        run.check("x1 a CA that is no certificate is taken by the upload and is the webhook's set (restart 3)",
                  up == 200 and dut.settings("ha_webhooks").get("cert_set") == SET_X
                  and dates().get("judged") is False, f"http {up}")
        # the good far end: with the built-in bundle in the CA's place the refusal
        # would be the bundle's own (`tls -0x3000`)
        leg("x1 a set whose CA cannot be read, the good far end", 1, ["cert_untrusted"], [r"tls -0x2700 flags 0x8"])
        w = w_lines(dut, f"cert_manager: certificate set '{SET_X}': its CA does not parse as a certificate")
        run.check("x1 the log says once that the set's CA cannot be read and that its servers are refused",
                  len(w) == 1 and "refused" in w[0] and not w_lines(dut, "using the bundle"),
                  f"{len(w)} line(s): {(w[-1:] or [''])[0][:170]}")
        w = wait_for(lambda: w_lines(dut, "mqtt_manager: the broker's certificate is not signed by a CA"), 40)
        run.check("m2 a broker under no root of the built-in bundle: the W line says so",
                  bool(w), (w[-1:] or [""])[0][:150] or "no such line in the log")
        if bundle_legs:
            lc = update_check()
            run.check("n6 no clock, the update server the unit is set to, through the built-in bundle: the "
                      "check passes", lc.get("ok") is True, json.dumps(lc)[:160])
    finally:
        # t9: as found (the webhook's settings carry the registration: one restart)
        try:
            dut.api("/api/webhook", "DELETE")
            back = {n: v for n, v in found.items() if dut.settings(n) != v}
            if back:
                dut.restart(back)
            dut.api(f"/api/certs?set={SET}", "DELETE")
            dut.api(f"/api/certs?set={SET_X}", "DELETE")
            after = {n: dut.settings(n) for n in found}
            run.check("t9 the settings of the webhook, the broker, the updates and the clock as found (restart 4)",
                      after == found, ", ".join(n for n in found if after[n] != found[n]) or "all four")
            run.check("t9 the certificate sets as found", pushfail.set_names(dut) == found_sets,
                      f"{pushfail.set_names(dut)}")
            dz = wait_for(lambda: dates() if dates().get("judged") is True else None, 60) or dates()
            run.check("t9 the clock is set again: dates are judged", dz.get("judged") is True, f"{dz!r}")
        finally:
            pi.stop()

    dut.reset_check(run, st0)
    dut.passing_checks(run)
    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"BENCH ERROR: {e}")
        print("TLS OUTGOING FAIL: bench error")
        sys.exit(2)
