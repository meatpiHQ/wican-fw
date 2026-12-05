#!/usr/bin/env python3
"""The data logger under a burst of CAN frames right after a restart: the bench.

The finding (2026-12-03): with the logger on and a busy CAN stream, the unit
restarted on its own in about half of the boots that logged a burst right
after a restart (8 of 14 rounds on 6.0.0-beta.17), and in the rounds that
passed the files did not always hold what was queued. The cause: the two
rings' index lines were written from the data cache to the PSRAM chip after
every batch, without the lock, while a producer on the other core used them
(ESP32-S3 erratum CACHE-126; the component's ROBUSTNESS.md, "A cache line
written back while the other core uses it"). In the firmware from
6.0.0-beta.15 to beta.17.

The claim since: a burst of any length right after a restart is written
whole. Every frame that was queued is in the files once, in the order it was
queued, nothing is dropped, and the unit does not restart.

Rig (TESTING.md): the DUT on the bench AP through rpi001 (HTTP and the
console's WebSocket through an ssh tunnel, `--dut localhost:18081`; test.ps1
opens it), an SD card in the slot. No car, no simulator, no PCAN: the frames
come from the console command `logger frametest <n>`, which queues n frames
the way the CAN drain task does. A frame carries its number: 256 to a chunk,
id 0x100 + (i & 0xF), data = i (4 bytes, little endian), AB CD EF, i ^ 0xFF.

Legs:
  L0  the unit as found; the run's settings (the logger on, both streams in
      the binary format, a flush every 300 ms, CAN files of 1 MB so that a
      burst crosses a rotation; the unit's CAN node on at 500 kbit/s), one
      restart
  R1..Rn  a round (8 by default): a planned restart, this run's files removed
      behind the paused gate, three bursts of 20000 frames. Judged: every
      burst is queued, the unit is still on the boot it started the round
      on, 60000 frames or more are written, nothing dropped, no storage
      error, and the round's files decoded: the 60000 frames of the three
      bursts once each and in the order they were queued, none damaged
      (frames of the bench bus that the logger wrote besides are counted,
      not judged). The logger goes on in the newest file of its format when
      one is on the card: of a file that was there as found the round reads
      what was added to it
  L9  restore: the settings as found (one restart), this run's files
      removed (what the logger added to a file that was on the card stays
      in it, and is said); no unexpected reset, no E line of data_logger,
      the stack headroom of the writer and the drain task, the heap floor

A round that ends in a reset fails the run and ends the rounds: three resets
in a row would park the unit (the crash-loop brake).

  python tools/testbench/system/log_burst_bench.py [--dut localhost:18081]
                                                   [--rounds 8]

Ten planned restarts, about 4 minutes. Prints `LOG BURST PASS`.
"""
import argparse
import os
import sys
import tempfile
import time
import urllib.request

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_here, "..", "lib"))
# wdl_dump.py is a public user tool in wican-fw/tools
for _cand in ([os.path.join(os.environ["WICAN_FW_PATH"], "tools")]
              if os.environ.get("WICAN_FW_PATH") else []) + [
        os.path.join(_here, "..", "..")]:
    if os.path.isfile(os.path.join(_cand, "wdl_dump.py")):
        sys.path.insert(0, _cand)
        break
import pcbench  # noqa: E402
import wdl_dump  # noqa: E402
from wsmin import WS, OP_TEXT  # noqa: E402

OWN_TAGS = ("data_logger",)
BURSTS = 3
FRAMES = 20000              # the console command's limit for one burst
CHUNK = 256                 # the frames' numbers start over every chunk
QUEUED = f"queued {FRAMES}/{FRAMES}"
LOGGER = {"enabled": True, "format": "binary", "can_format": "binary",
          "can_log": True, "autopid_log": "off", "can_filter": "",
          "flush_ms": 300, "can_max_file_mb": 1, "can_max_files": 8}
CAN = {"enabled": True, "baud": "500", "silent": False}


def cli(hostport, cmd, markers, timeout=45):
    """One console command over /ws/cli; the output up to one of `markers`."""
    host, _, port = hostport.partition(":")
    ws = WS(host, int(port or 80), "/ws/cli", timeout=10)
    try:
        ws.send((cmd + "\n").encode(), opcode=OP_TEXT)
        out = ""
        end = time.time() + timeout
        while time.time() < end:
            try:
                op, payload = ws.recv_frame()
            except Exception:  # noqa: BLE001  (a quiet second on the socket)
                continue
            if op in (OP_TEXT, 2):
                out += payload.decode("utf-8", "replace")
                if any(m in out for m in markers):
                    return out
        raise pcbench.Bench(f"cli '{cmd}': none of {markers} in: {out[-200:]!r}")
    finally:
        try:
            ws.s.close()
        except Exception:  # noqa: BLE001
            pass


def wait_can_stream(dut, secs=40):
    """/api/logger once the logger runs with a CAN file open."""
    st = {}
    end = time.time() + secs
    while time.time() < end:
        st = dut.get("/api/logger")
        can = st.get("can") or {}
        if st.get("running") and st.get("storage_ok") and can.get("enabled") \
                and can.get("file"):
            return st
        time.sleep(1.5)
    return st


def log_files(dut):
    code, r = dut.api("/api/fs/list?path=/sd/logs")
    if code != 200 or not isinstance(r, dict):
        return []
    return sorted(e["name"] for e in r.get("entries", []) if not e.get("dir"))


def can_sizes(dut):
    """{name: size} of the CAN stream's binary files on the card."""
    code, r = dut.api("/api/fs/list?path=/sd/logs")
    if code != 200 or not isinstance(r, dict):
        return {}
    return {e["name"]: e.get("size", 0) for e in r.get("entries", [])
            if not e.get("dir") and e["name"].startswith("can_")
            and e["name"].endswith(".wdl")}


def gate(dut, on):
    """The writer parked (its files closed: they can be read and removed)
    or running again."""
    dut.api("/api/logger/gate", "POST", {"enabled": on})
    time.sleep(1.5)


def remove_mine(dut, files0):
    """Remove the log files this run made. The gate is the caller's."""
    for f in log_files(dut):
        if f not in files0 and f.startswith(("dl_", "can_")):
            dut.api(f"/api/fs/file?path=/sd/logs/{f}", "DELETE")


#: the unit's own record of what its clock did (data_logger_journal.c)
JOURNAL = "clock.jsonl"


def remove_journal_made_here(dut, files0):
    """On a card without a clock journal the writer makes one at its first
    lap, as behind a full factory reset, which empties /sd/logs: then it is
    this run that caused the file, and as found means without it. Removed
    once, at the end. The gate is the caller's: the writer parked. (The same
    as in log_dbfile_bench.py.)"""
    if JOURNAL in files0 or JOURNAL not in log_files(dut):
        return
    code, _ = dut.api(f"/api/fs/file?path=/sd/logs/{JOURNAL}", "DELETE")
    print(f"L9 the card had no clock journal as found: the one the unit made in "
          f"this run is removed (HTTP {code})")


def want_numbers():
    """The frames' numbers in the order the bursts queue them."""
    out = []
    for _ in range(BURSTS):
        left = FRAMES
        while left > 0:
            n = min(CHUNK, left)
            out.extend(range(n))
            left -= n
    return out


def read_frames(hostport, parts):
    """The CAN files of `parts` ([(name, bytes to skip)]: a file the logger
    went on in is read from where the round found it), decoded: (the
    numbers of the bench's frames in file order, how many of its frames are
    damaged, how many other frames, a decoder's complaint or '')."""
    numbers = []
    damaged = other = 0
    for name, skip in parts:
        with urllib.request.urlopen(
                f"http://{hostport}/api/fs/download?path=/sd/logs/{name}",
                timeout=120) as r:
            blob = r.read()
        if skip:
            blob = b"WDL1" + blob[skip:]
        fd, path = tempfile.mkstemp(suffix=".wdl")
        os.write(fd, blob)
        os.close(fd)
        try:
            for rec in wdl_dump.decode(path, strict=True):
                if rec[0] != "frame":
                    continue
                _, _, can_id, ext, rtr, data = rec
                if ext or rtr or len(data) != 8 or data[4:7] != b"\xAB\xCD\xEF" \
                        or not 0x100 <= can_id <= 0x10F:
                    other += 1
                    continue
                i = int.from_bytes(data[0:4], "little")
                if i >= CHUNK or can_id != 0x100 + (i & 0x0F) or data[7] != i ^ 0xFF:
                    damaged += 1
                    continue
                numbers.append(i)
        except SystemExit as e:          # the decoder's word on a bad record
            return numbers, damaged, other, str(e)
        finally:
            os.unlink(path)
    return numbers, damaged, other, ""


def first_difference(got, want):
    for k, (a, b) in enumerate(zip(got, want)):
        if a != b:
            return f"frame {k} of the round carries number {a} where {b} was due"
    return f"{len(got)} frames where {len(want)} were queued"


def one_round(run, dut, hp, r, files0, want, grown):
    """One round; False when the unit restarted on its own (the rounds end).
    `grown` collects {name: size now} of the files that were on the card as
    found and that the logger went on in."""
    tag = f"R{r}"
    dut.restart()
    lg = wait_can_stream(dut)
    if not (lg.get("can") or {}).get("file"):
        run.check(f"{tag} the logger runs with a CAN file open", False, str(lg)[:200])
        return True
    gate(dut, False)
    remove_mine(dut, files0)
    sizes0 = can_sizes(dut)              # what is left: the files as found
    gate(dut, True)
    boot = dut.boot_count()
    t0 = time.time()
    queued = 0
    why = ""
    try:
        for _ in range(BURSTS):
            out = cli(hp, f"logger frametest {FRAMES}",
                      (QUEUED, "CAN stream off", "frames must be"))
            if QUEUED not in out:
                why = out.strip()[-120:]
                break
            queued += 1
    except pcbench.Bench as e:
        why = str(e)[:160]
    run.check(f"{tag} {BURSTS} bursts of {FRAMES} frames are queued", queued == BURSTS,
              f"{queued} queued" + (f": {why}" if why else ""))

    # the unit may be on its way up again: wait for an answer first
    st = dut.get("/api/status", tries=40)
    same_boot = st.get("boot_count") == boot
    if not same_boot:
        dut.note_resets(st)
    run.check(f"{tag} the unit is on the boot the round started on", same_boot,
              f"boot_count {boot} -> {st.get('boot_count')}, unexpected_resets "
              f"{st.get('unexpected_resets')}"
              + ("; " + "; ".join(dut.reset_notes[-1:]) if dut.reset_notes and not same_boot else ""))
    if not same_boot:
        return False

    lg = {}
    end = time.time() + 60
    while time.time() < end:
        lg = dut.get("/api/logger")
        can = lg.get("can") or {}
        if can.get("frames_written", 0) >= BURSTS * FRAMES and can.get("queued") == 0:
            break
        time.sleep(1)
    can = lg.get("can") or {}
    run.metric(f"{tag}_frames_written", can.get("frames_written"))
    run.metric(f"{tag}_burst_s", round(time.time() - t0, 1))
    run.check(f"{tag} {BURSTS * FRAMES} frames or more are written, nothing dropped, no storage error",
              can.get("frames_written", 0) >= BURSTS * FRAMES and can.get("frames_dropped") == 0
              and lg.get("errors") == 0,
              f"frames_written {can.get('frames_written')}, frames_dropped "
              f"{can.get('frames_dropped')}, errors {lg.get('errors')}, queued {can.get('queued')}")

    time.sleep(1)                        # one flush period and a bit
    gate(dut, False)
    try:
        sizes = can_sizes(dut)
        parts = [(n, sizes0.get(n, 0)) for n in sorted(sizes)
                 if n not in sizes0 or sizes[n] > sizes0[n]]
        got, damaged, other, complaint = read_frames(hp, parts)
    finally:
        gate(dut, True)
    for n, skip in parts:
        if skip:
            grown[n] = sizes[n]
    run.metric(f"{tag}_other_frames", other)
    run.check(f"{tag} the files hold every queued frame once, in the order it was queued",
              got == want and damaged == 0 and complaint == "",
              (f"{len(got)} frames in {len(parts)} file(s)" if got == want
               else first_difference(got, want))
              + (f", {damaged} damaged" if damaged else "")
              + (f", the decoder: {complaint}" if complaint else ""))
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dut", default="localhost:18081")
    ap.add_argument("--rounds", type=int, default=8)
    args = ap.parse_args()
    hp = args.dut

    run = pcbench.Run("LOG BURST")
    dut = pcbench.Dut(hp, own_tags=OWN_TAGS, tasks=("dl_writer", "dl_can"))

    # ---- L0: as found, the run's settings ---------------------------------------
    st0 = dut.get("/api/status")
    found = {"data_logger": dut.settings("data_logger"),
             "can_manager": dut.settings("can_manager")}
    files0 = log_files(dut)
    sizes_found = can_sizes(dut)
    grown = {}
    dut.as_found()
    print(f"L0 as found: {st0.get('version')}, logger enabled "
          f"{found['data_logger'].get('enabled')}, CAN node enabled "
          f"{found['can_manager'].get('enabled')}, files {files0}")
    want = want_numbers()

    try:
        dut.restart({"data_logger": LOGGER, "can_manager": CAN})
        lg = wait_can_stream(dut)
        run.check("L0 the logger runs with a CAN file open",
                  bool((lg.get("can") or {}).get("file")),
                  f"file {(lg.get('can') or {}).get('file')!r}, storage_ok {lg.get('storage_ok')}")

        for r in range(1, args.rounds + 1):
            if not one_round(run, dut, hp, r, files0, want, grown):
                print(f"the rounds end at R{r}: the unit restarted on its own")
                break
    finally:
        # ---- L9: restore ---------------------------------------------------------------
        try:
            dut.get("/api/status", tries=40)
            dut.restart(found)
            back = {n: dut.settings(n) for n in found}
            run.check("L9 the settings are as found", back == found,
                      "" if back == found else str(back)[:300])
            gate(dut, False)
            remove_mine(dut, files0)
            remove_journal_made_here(dut, files0)
            gate(dut, True)
            left = [f for f in log_files(dut) if f not in files0]
            # a logger that is on as found opens its files again: those stay
            run.check("L9 this run's files are removed",
                      not left or bool(found["data_logger"].get("enabled")), str(left))
            for n, size in sorted(grown.items()):
                print(f"L9 the logger went on in {n}, a file that was on the card as "
                      f"found: {sizes_found.get(n)} B then, {size} B now (the run's "
                      "frames stay in it)")
            dut.reset_check(run, st0)
            dut.passing_checks(run)
        except pcbench.Bench as e:
            run.check("L9 restore", False, str(e))

    return run.verdict()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except pcbench.Bench as e:
        print(f"LOG BURST FAIL: {e}")
        sys.exit(1)
