#!/usr/bin/env python3
"""On the Pi: https clients that ask the unit for its page and read nothing.

One after the other, each on a small receive buffer and all of them kept
open: the unit's HTTPS task is then in a write that cannot go on (5 s, the
server's send timeout, for each), its four sessions fill up and the next
clients wait to be taken in. A client that does this has to stand next to
the unit: an ssh tunnel reads on the client's behalf and would hide it.
https_bench.py (leg X) restarts the unit while this runs.

    python3 https_stalled_reader.py <unit address> <seconds> [<gap s>]

Last line: "asked N time(s) and read nothing".
"""
import socket
import ssl
import sys
import time

dut, secs = sys.argv[1], float(sys.argv[2])
gap = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE
t0 = time.time()
held = []
asked = 0
while time.time() - t0 < secs:
    try:
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        s.settimeout(8)
        s.connect((dut, 443))
        t = ctx.wrap_socket(s, server_hostname="wican.test")
        t.sendall(b"GET / HTTP/1.1\r\nHost: wican.test\r\n\r\n")
        held.append(t)
        asked += 1
        print("%.1f s: asked" % (time.time() - t0), flush=True)
    except Exception as e:  # noqa: BLE001
        print("%.1f s: %s: %s" % (time.time() - t0, type(e).__name__, e), flush=True)
    time.sleep(gap)
print("asked %d time(s) and read nothing" % asked, flush=True)
