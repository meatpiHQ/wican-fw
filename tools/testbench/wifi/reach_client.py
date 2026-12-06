#!/usr/bin/env python3
"""The client of reach_bench.py; runs on the Pi (python3, no packages).

  reach_client.py tcp <ip> <port> <hold_s> [src_ip]
      connects (5 s limit), says `EVENT connect`, sends 12 bytes, then reads
      for hold_s seconds. RESULT: connected, error, closed_ms (the unit
      closed the connection that many ms after the connect; null: it was
      still open at the end), bytes (received), marks (lines of the unit's
      `logsinks emit` among them).
  reach_client.py udp <ip> <port> <len> [src_ip]
      one datagram of len bytes. RESULT: sent.

src_ip: the local address the socket is bound to, which also picks the
interface (the Pi's radio on the unit's own access point).
The last line is `RESULT <json>`.
"""
import json
import socket
import sys
import time

PROBE = b"reach-probe\r"


def tcp(ip, port, hold_s, src):
    res = {"connected": False, "error": "", "closed_ms": None, "bytes": 0, "marks": 0, "sent": 0}
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(5)
    try:
        if src:
            s.bind((src, 0))
        s.connect((ip, port))
    except Exception as e:
        res["error"] = "%s: %s" % (type(e).__name__, e)
        s.close()
        return res
    t0 = time.time()
    res["connected"] = True
    print("EVENT connect t=%.3f" % t0, flush=True)
    try:
        res["sent"] = s.send(PROBE)
    except OSError as e:
        res["error"] = "send: %s" % e
    s.settimeout(0.25)
    buf = b""
    while time.time() - t0 < hold_s:
        try:
            d = s.recv(65536)
        except socket.timeout:
            continue
        except OSError as e:
            # a reset counts as closed by the unit as well
            res["closed_ms"] = int((time.time() - t0) * 1000)
            res["error"] = "recv: %s" % e
            break
        if not d:
            res["closed_ms"] = int((time.time() - t0) * 1000)
            break
        buf += d
    res["bytes"] = len(buf)
    res["marks"] = buf.count(b"LSBENCH ")
    s.close()
    return res


def udp(ip, port, n, src):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    res = {"sent": 0, "error": ""}
    try:
        if src:
            s.bind((src, 0))
        res["sent"] = s.sendto(b"u" * n, (ip, port))
    except Exception as e:
        res["error"] = "%s: %s" % (type(e).__name__, e)
    s.close()
    return res


def main():
    kind, ip, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
    src = sys.argv[5] if len(sys.argv) > 5 else ""
    if kind == "tcp":
        res = tcp(ip, port, float(sys.argv[4]), src)
    else:
        res = udp(ip, port, int(sys.argv[4]), src)
    print("RESULT " + json.dumps(res), flush=True)


if __name__ == "__main__":
    main()
