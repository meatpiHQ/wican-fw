#!/usr/bin/env python3
"""ws_bench.py's echo scenarios with the settings they need (2026-12-03).

The echo scenarios of ws_bench.py (latency, ws_to_tcp, tcp_to_ws, bidir) need
a WebSocket channel bridged raw to the TCP server on port 35000: the channel
`ws_can` (/ws/can) switched on and a bridge `ws_can <-> obd0`. The bench unit
keeps that channel off and port 35000 on the OBD chip (`br_tcp_obd`), so the
handshake on /ws/can is answered 404 and `test.ps1 perf` was red on its
latency scenario on every firmware (seen 2026-11-16 and 2026-12-03).

This sets the fixture, restarts the unit, runs the scenario, puts both
settings documents back and restarts again: the change, the run and the
restore as one unit. A unit that already has the fixture is left alone and
only measured. Runs where ws_bench.py runs (on rpi001: it reaches the unit's
port 80 and port 35000 directly).

    python3 ws_echo_fixture.py --dut 10.42.1.41 [--scenario latency] [--secs 20]

Prints the scenario's own summary line (`latency n=... p50=...`) between its
`FIXTURE:` lines, then `WS ECHO FIXTURE PASS` when a summary came and the
unit is as found (exit 0). The two documents as found are printed first, so
a run that died in between can be put right by hand.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import pcbench  # noqa: E402

CHANNEL = "ws_can"
PATH = "/ws/can"
TCP_END = "obd0"
BRIDGE = "br_echo"


def has_fixture(ws, br):
    """The channel is on and an enabled bridge joins it to the TCP server."""
    on = any(c.get("name") == CHANNEL and c.get("enabled") for c in ws.get("channels", []))
    joined = any(b.get("enabled") and {b.get("a"), b.get("b")} == {CHANNEL, TCP_END}
                 for b in br.get("bridges", []))
    return on and joined


def with_fixture(ws, br):
    """The two tables with the fixture: the channel on, every other enabled
    bridge on either end switched off for the run, the echo bridge added."""
    channels = [dict(c, enabled=True) if c.get("name") == CHANNEL else dict(c)
                for c in ws["channels"]]
    bridges = []
    for b in br["bridges"]:
        if b.get("name") == BRIDGE:
            continue
        uses = {b.get("a"), b.get("b")} & {CHANNEL, TCP_END}
        bridges.append(dict(b, enabled=False) if uses and b.get("enabled") else dict(b))
    bridges.append({"name": BRIDGE, "a": CHANNEL, "b": TCP_END,
                    "translator": "raw", "enabled": True})
    return channels, bridges


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", required=True, help="the unit's address as this host reaches it")
    ap.add_argument("--scenario", default="latency",
                    choices=("latency", "ws_to_tcp", "tcp_to_ws", "bidir"))
    ap.add_argument("--secs", type=int, default=20)
    a = ap.parse_args()

    dut = pcbench.Dut(a.dut)
    found_ws = dut.settings("websocket_manager")
    found_br = dut.settings("bridge_manager")
    print("FIXTURE: found websocket_manager " + json.dumps(found_ws))
    print("FIXTURE: found bridge_manager " + json.dumps(found_br))
    there = has_fixture(found_ws, found_br)
    summary = ""
    as_found = True
    try:
        if there:
            print("FIXTURE: already on this unit, nothing changed")
        else:
            channels, bridges = with_fixture(found_ws, found_br)
            dut.restart({"websocket_manager": {"channels": channels},
                         "bridge_manager": {"bridges": bridges}})
            print("FIXTURE: on (%s enabled, %s = %s <-> %s), one restart"
                  % (CHANNEL, BRIDGE, CHANNEL, TCP_END))
        p = subprocess.run(
            [sys.executable, "-u", os.path.join(HERE, "ws_bench.py"), "--host", a.dut,
             "--scenario", a.scenario, "--secs", str(a.secs), "--ws-path", PATH],
            capture_output=True, text=True, timeout=a.secs + 120)
        out = (p.stdout or "").strip()
        if out:
            print(out)
        if p.returncode != 0:
            print("FIXTURE: ws_bench.py ended %d: %s" % (p.returncode, (p.stderr or "").strip()[-400:]))
        # every scenario prints one line that starts with its own name
        # (`latency n=...`; `latency FAILED: ...` is no summary)
        summary = next((ln for ln in out.splitlines()
                        if ln.startswith(a.scenario + " ") and "FAILED" not in ln), "")
    finally:
        if not there:
            c1, _ = dut.api("/api/settings/websocket_manager", "PUT", found_ws)
            c2, _ = dut.api("/api/settings/bridge_manager", "PUT", found_br)
            dut.restart()
            as_found = (c1 == 200 and c2 == 200
                        and dut.settings("websocket_manager") == found_ws
                        and dut.settings("bridge_manager") == found_br)
            print("FIXTURE: off, the two documents %s, one restart"
                  % ("as found" if as_found else "NOT as found (see the first two lines)"))
    ok = bool(summary) and as_found
    print("WS ECHO FIXTURE " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
