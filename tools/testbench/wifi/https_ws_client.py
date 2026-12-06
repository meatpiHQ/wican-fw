#!/usr/bin/env python3
"""A WebSocket client for the https bench that runs ON the Pi (2026-12-05).

A client that stops reading has to stand next to the unit: through the
bench's ssh tunnel the Pi's ssh keeps taking the unit's bytes, and the unit
never meets a stalled client. This one connects over TLS (the unit's own
certificate is not checked here, the bench does that) or in clear, reads
frames for a while, then stops reading with its socket open, and says at the
end whether the unit closed the session.

  python3 https_ws_client.py <host> <port> <path> [--plain] [--read-s 3]
                             [--stall-s 0] [--send text] [--rcvbuf 4096]
                             [--basic <password>] [--abrupt]
                             [--http-take <bytes>]

Prints `EVENT connect` once the handshake is done, and one line
`RESULT {...}`: connected, frames and bytes read while reading, the first
and the last numbered line seen (`LSBENCH <i>/<n>` of `logsinks emit`), the
gaps in the numbers, closed (the unit ended the session), closed_s (when,
counted from the stop of the reading), pending (bytes that were still on
their way), close_echo (the unit answered this client's close frame with
one of its own) and after_close (what came instead, its first bytes).

It leaves as a browser does (a WebSocket close frame, the unit's answer to
it, then the TLS close), or with --abrupt as a client that is torn away: the
connection is reset with whatever was on its way. With --http-take it is no WebSocket client:
it asks for the path, reads that many bytes of the answer, waits --read-s
and leaves (RESULT: connected, took).
"""
import argparse
import base64
import json
import os
import re
import socket
import ssl
import struct
import sys
import time

NUM = re.compile(rb"LSBENCH (\d+)/\d+")


def read_echo(s, buf):
    """After our close frame: the unit's own close frame is the answer.
    (it came, the first bytes of what came instead). @p buf is what was
    read and not yet parsed: frames that were on their way come first."""
    end = time.time() + 2
    while True:
        while len(buf) >= 2:
            if buf[:5] == b"HTTP/":
                return False, buf[:40].decode(errors="replace")
            if len(buf) < 5 and b"HTTP/".startswith(buf):
                break
            ln, off = buf[1] & 0x7F, 2
            if ln == 126:
                if len(buf) < 4:
                    break
                ln, off = struct.unpack("!H", buf[2:4])[0], 4
            elif ln == 127:
                if len(buf) < 10:
                    break
                ln, off = struct.unpack("!Q", buf[2:10])[0], 10
            if len(buf) < off + ln:
                break
            if buf[0] == 0x88:
                return True, ""
            buf = buf[off + ln:]
        if time.time() >= end:
            return False, "nothing in 2 s" if not buf else buf[:40].decode(errors="replace")
        try:
            d = s.recv(65536)
        except (socket.timeout, ssl.SSLWantReadError):
            continue
        except OSError as e:
            return False, "the connection ended: %s" % type(e).__name__
        if not d:
            return False, "the connection was closed without a close frame"
        buf += d


def leave(s, tls, abrupt, buf=None, res=None):
    """The end of the session: as a browser, or torn away. With @p buf (what
    was read and not parsed yet) the unit's answer to the close frame is
    read and noted in @p res: close_echo, after_close."""
    if abrupt:
        # linger 0: the close is a reset, nothing is waited for (on the TLS
        # socket itself: wrapping took the plain one's descriptor away)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        s.close()
        return
    try:
        s.settimeout(0.3)
        s.sendall(struct.pack("!BB", 0x88, 0x80) + os.urandom(4))
        if buf is not None and res is not None:
            res["close_echo"], res["after_close"] = read_echo(s, buf)
        s.settimeout(2)
        if tls:
            s.unwrap()
    except (OSError, ValueError):
        pass
    try:
        s.close()
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("host")
    ap.add_argument("port", type=int)
    ap.add_argument("path")
    ap.add_argument("--plain", action="store_true")
    ap.add_argument("--read-s", type=float, default=3.0)
    ap.add_argument("--stall-s", type=float, default=0.0)
    ap.add_argument("--send", default="")
    ap.add_argument("--rcvbuf", type=int, default=4096)
    ap.add_argument("--basic", default="", help="the bench's own password, for a unit that asks for one")
    ap.add_argument("--abrupt", action="store_true", help="leave with a reset, not with a close")
    ap.add_argument("--http-take", type=int, default=0,
                    help="no WebSocket: GET the path, read this many bytes of the answer, wait --read-s, leave")
    a = ap.parse_args()
    res = {"connected": False}

    try:
        raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # a small window: a client that stops reading is felt by the unit soon
        raw.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, a.rcvbuf)
        raw.settimeout(10)
        raw.connect((a.host, a.port))
        s = raw
        if not a.plain:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            s = ctx.wrap_socket(raw, server_hostname=a.host)
            res["tls"] = s.version()
        key = base64.b64encode(os.urandom(16)).decode()
        auth = ("Authorization: Basic %s\r\n" % base64.b64encode(("bench:" + a.basic).encode()).decode()
                if a.basic else "")
        if a.http_take:
            # a plain request whose answer is taken in part, then the leave
            s.sendall(("GET %s HTTP/1.1\r\nHost: %s\r\n%s\r\n" % (a.path, a.host, auth)).encode())
            res.update({"connected": True, "took": len(s.recv(a.http_take))})
            time.sleep(a.read_s)
            leave(s, not a.plain, a.abrupt)
            print("RESULT " + json.dumps(res), flush=True)
            return 0
        s.sendall(("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n%s\r\n"
                   % (a.path, a.host, key, auth)).encode())
        head = b""
        while b"\r\n\r\n" not in head:
            d = s.recv(1024)
            if not d:
                raise ConnectionError("closed during the handshake")
            head += d
        status = head.split(b"\r\n", 1)[0].decode(errors="replace")
        res["status"] = status
        if " 101" not in status:
            raise ConnectionError("refused: " + status)
        buf = head.split(b"\r\n\r\n", 1)[1]
        res["connected"] = True
        print("EVENT connect", flush=True)

        if a.send:
            payload = a.send.encode().decode("unicode_escape").encode()
            mask = os.urandom(4)
            s.sendall(struct.pack("!BB", 0x81, 0x80 | len(payload)) + mask
                      + bytes(b ^ mask[i & 3] for i, b in enumerate(payload)))

        # ---- read for a while: frames, bytes, the numbered lines ----
        frames, nbytes, nums = 0, 0, []
        s.settimeout(0.2)
        end = time.time() + a.read_s
        closed_early = False
        while time.time() < end:
            try:
                d = s.recv(65536)
            except (socket.timeout, ssl.SSLWantReadError):
                d = None
            except OSError:
                closed_early = True
                break
            if d == b"":
                closed_early = True
                break
            if d:
                buf += d
            while len(buf) >= 2:
                ln, off = buf[1] & 0x7F, 2
                if ln == 126:
                    if len(buf) < 4:
                        break
                    ln, off = struct.unpack("!H", buf[2:4])[0], 4
                elif ln == 127:
                    if len(buf) < 10:
                        break
                    ln, off = struct.unpack("!Q", buf[2:10])[0], 10
                if len(buf) < off + ln:
                    break
                op, payload = buf[0] & 0x0F, buf[off:off + ln]
                buf = buf[off + ln:]
                if op == 8:
                    closed_early = True
                    break
                if op in (1, 2):
                    frames += 1
                    nbytes += len(payload)
                    nums += [int(n) for n in NUM.findall(payload)]
        res.update({"frames": frames, "bytes": nbytes, "closed_while_reading": closed_early,
                    "first": nums[0] if nums else None, "last": nums[-1] if nums else None,
                    "numbered": len(nums),
                    "gaps": sum(1 for i in range(1, len(nums)) if nums[i] != nums[i - 1] + 1)})

        # ---- stop reading, the socket stays open ----
        if a.stall_s > 0 and not closed_early:
            print("EVENT stall", flush=True)
            t0 = time.time()
            time.sleep(a.stall_s)
            # what came meanwhile, and whether the unit ended the session
            pending, closed, closed_s = 0, False, None
            s.settimeout(0.5)
            end = time.time() + 6
            while time.time() < end:
                try:
                    d = s.recv(65536)
                except (socket.timeout, ssl.SSLWantReadError):
                    break
                except OSError:
                    closed = True
                    break
                if d == b"":
                    closed = True
                    break
                pending += len(d)
            if closed:
                closed_s = round(time.time() - t0, 1)
            res.update({"closed": closed, "closed_s": closed_s, "pending": pending})
            buf = None  # read without its frames: no answer to look for
        leave(s, not a.plain, a.abrupt, None if closed_early else buf, res)
    except Exception as e:
        res["error"] = "%s: %s" % (type(e).__name__, e)
    print("RESULT " + json.dumps(res), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
