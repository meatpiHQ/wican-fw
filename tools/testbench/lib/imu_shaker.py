#!/usr/bin/env python3
"""The IMU shaker from the PC: a Seeed XIAO ESP32-S3 that drives an LRA motor
(DFRobot DRI0056, a TM6605 haptic driver) fixed to the WiCAN, so a bench can
shake the unit on command and hold what its motion sensor reports against
what was played. Firmware, wiring and the command reference:
components/imu_manager/shaker/README.md in the MeatPi components repo.

    import imu_shaker
    with imu_shaker.Shaker() as sh:          # found by its USB serial number
        run = sh.play("knock 5 700")         # five single knocks, 700 ms apart
        sh.wait_idle()
        for seg in sh.log(run=run["run"]):   # what was played, the shaker's clock
            print(seg["kind"], sh.pc_time(seg["t_ms"]), seg["ms"])

    python tools/testbench/lib/imu_shaker.py find         # which port, no port opened
    python tools/testbench/lib/imu_shaker.py id           # one command, its reply
    python tools/testbench/lib/imu_shaker.py knock 3 700  # any command line of the shaker

THE PORT. The shaker's console is the ESP32-S3's own USB Serial/JTAG port:
USB ids 303A:1001, the serial number is the board's MAC. ECU sim v2's debug
port has the SAME ids, and a careless open of that one resets the simulator
(which powers the DUT). So this module never opens a port to find out what
it is: the shaker is the 303A:1001 port whose USB serial number is the one
named by `serial=`, by the environment (WICAN_SHAKER_SERIAL) or by
DEFAULT_SERIAL below (this bench's board). WICAN_SHAKER_PORT or `port=`
names a COM port outright. The port is opened with DTR and RTS released (the
pattern that resets an ESP32 over this port needs them driven), and the
first thing asked is `id`: an answer that is not the shaker's closes it.

THE PROTOCOL. One command line in, then data lines of `key=value` words and
a line `OK`, or one line `ERR <word> <text>` (ShakerError, `.word`). Lines
of the ESP-IDF log (`I (1234) tag: ...`) can arrive in between and are kept
in `Shaker.log_lines`, never taken as a reply. The shaker sends a line whole
or not at all and waits up to 2 s for this PC to take it; `status` counts
the lines it had to drop (`out_dropped`), and `log()` refuses a record with
a gap in its numbering.

THE CLOCK. The shaker stamps what it played with its own clock (ms since
its start). `sync()` maps that clock on this PC's (`Shaker.clock()`: the
wall time of `time.time()` carried on by the performance counter, because
`time.time()` alone moves in steps of up to 16 ms on Windows); `pc_time()`
converts. A shaker that restarted in between is noticed, by `sync()` and by
every `status()`: `ShakerError("reset")`. Its port survives such a restart;
the text its boot prints is kept in `log_lines` with the log lines.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time

VID, PID = 0x303A, 0x1001
ENV_PORT = "WICAN_SHAKER_PORT"
ENV_SERIAL = "WICAN_SHAKER_SERIAL"
DEFAULT_SERIAL = "44:B1:76:AD:34:74"    # the board on this bench; another bench sets the variable
ID_WORD = "imu_shaker"
LOG_LINE = re.compile(r"^(\x1b\[[0-9;]*m)?[EWIDV] \(\d+\) ")
INT_KEYS = {"run", "steps", "passes", "active", "delay_ms", "total_ms", "start_ms", "t_ms", "seg",
            "effect", "ms", "measured", "ok", "next", "stopped", "left_ms", "chip", "asleep",
            "i2c_err", "segments", "prog_steps", "echo", "uptime_ms", "present", "sda", "scl",
            "count", "default", "min", "max", "step", "out_dropped"}


class ShakerError(Exception):
    """A refused command (`word` = the shaker's error word), a silent or a
    wrong device (`word` = timeout / not_found / not_a_shaker / reset)."""

    def __init__(self, word: str, text: str = ""):
        super().__init__(f"{word}: {text}" if text else word)
        self.word = word
        self.text = text


def norm_serial(text: str | None) -> str:
    return re.sub(r"[^0-9A-Fa-f]", "", text or "").upper()


def wanted_serial(serial: str | None = None) -> str:
    return norm_serial(serial or os.environ.get(ENV_SERIAL) or DEFAULT_SERIAL)


def candidates() -> list[dict]:
    """Every 303A:1001 port with its USB serial number. Enumeration only."""
    from serial.tools import list_ports  # type: ignore
    out = []
    for p in list_ports.comports():
        if p.vid == VID and p.pid == PID:
            out.append({"port": p.device, "serial": p.serial_number or ""})
    return sorted(out, key=lambda c: (len(c["port"]), c["port"]))


def find_port(port: str | None = "auto", serial: str | None = None) -> str:
    """The shaker's COM port, by its USB serial number. Opens nothing."""
    if port not in ("", "auto", None):
        return port
    if os.environ.get(ENV_PORT):
        return os.environ[ENV_PORT]
    want = wanted_serial(serial)
    cands = candidates()
    for c in cands:
        if norm_serial(c["serial"]) == want:
            return c["port"]
    seen = ", ".join(f"{c['port']} (serial {c['serial'] or '?'})" for c in cands) or "none"
    raise ShakerError("not_found", f"no 303A:1001 port with the serial {want}; there: {seen}. "
                      f"Another board: set {ENV_SERIAL} to its serial, or {ENV_PORT} to its port")


def parse_line(line: str) -> dict:
    """`a=1 b=two words c=0x2D` -> {"a": 1, "b": "two words", "c": "0x2D"}. A
    word without `=` belongs to the value before it; before any key it is
    kept under "_" (the `id` reply starts with the bare word imu_shaker)."""
    out: dict = {}
    key = None
    for word in line.split():
        if "=" in word and re.match(r"^[a-z_][a-z0-9_]*=", word):
            key, value = word.split("=", 1)
            out[key] = value
        elif key is None:
            out["_"] = (out.get("_", "") + " " + word).strip()
        else:
            out[key] = f"{out[key]} {word}"
    for k, v in out.items():
        if k in INT_KEYS and isinstance(v, str) and re.fullmatch(r"-?\d+", v):
            out[k] = int(v)
    return out


class Shaker:
    def __init__(self, port: str | None = "auto", serial: str | None = None, timeout: float = 3.0):
        import serial as pyserial  # type: ignore
        self.port = find_port(port, serial)
        self.timeout = timeout
        self.log_lines: list[str] = []
        self.offset: float | None = None   # clock() at the shaker's t_ms = 0
        self.rtt: float | None = None
        self._boot: float | None = None    # clock() of the shaker's start, from its uptime
        self._wall0, self._perf0 = time.time(), time.perf_counter()
        self._buf = b""
        self._lock = threading.RLock()     # one command and its reply at a time
        self.ser = pyserial.Serial()
        self.ser.port = self.port
        self.ser.baudrate = 115200
        self.ser.timeout = 0.05
        self.ser.dtr = False               # released before the open: no reset pattern
        self.ser.rts = False
        self.ser.open()
        try:
            time.sleep(0.15)
            self.ser.reset_input_buffer()
            self.info = self.identify()
        except Exception:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:
            pass

    def clock(self) -> float:
        """This PC's time in seconds, `time.time()`'s scale, fine grained."""
        return self._wall0 + (time.perf_counter() - self._perf0)

    # ---- the line protocol ------------------------------------------------
    def _read_line(self, deadline: float) -> str | None:
        while True:
            nl = self._buf.find(b"\n")
            if nl >= 0:
                line, self._buf = self._buf[:nl], self._buf[nl + 1:]
                return line.decode("utf-8", errors="replace").strip("\r ")
            if time.time() >= deadline:
                return None
            self._buf += self.ser.read(self.ser.in_waiting or 1)   # returns with the first byte

    def raw(self, line: str, timeout: float | None = None) -> list[str]:
        """One command, its data lines as text (without the closing OK)."""
        with self._lock:
            return self._raw(line, timeout)

    def _raw(self, line: str, timeout: float | None) -> list[str]:
        self.ser.write((line.strip() + "\n").encode())
        self.ser.flush()
        deadline = time.time() + (timeout or self.timeout)
        data: list[str] = []
        while True:
            got = self._read_line(deadline)
            if got is None:
                raise ShakerError("timeout", f"no reply to {line!r} on {self.port} "
                                  f"within {timeout or self.timeout:.1f} s")
            if not got or got.startswith("shaker>"):
                continue
            if LOG_LINE.match(got):
                self.log_lines.append(got)
                continue
            if got == "OK":
                return data
            if got.startswith("ERR "):
                parts = got.split(" ", 2)
                raise ShakerError(parts[1] if len(parts) > 1 else "error",
                                  parts[2] if len(parts) > 2 else "")
            data.append(got)

    def cmd(self, line: str, timeout: float | None = None) -> list[dict]:
        """One command, its data lines as dicts. A line that does not start
        with a `key=value` word is no data (what the chip's boot prints
        after a restart): it goes to `log_lines`."""
        rows = []
        for text in self.raw(line, timeout):
            row = parse_line(text)
            first = text.split()[0]
            if row.get("_") == ID_WORD or (first.split("=")[0] in row and "_" not in row):
                rows.append(row)
            else:
                self.log_lines.append(text)
        return rows

    def one(self, line: str, timeout: float | None = None) -> dict:
        rows = self.cmd(line, timeout)
        if len(rows) != 1:
            raise ShakerError("bad_reply", f"{line!r} gave {len(rows)} data lines, one expected")
        return rows[0]

    def identify(self) -> dict:
        """`id`, tried twice: a line typed by something else may sit half
        sent in the shaker's line buffer and spoil the first answer."""
        last: Exception | None = None
        for _ in range(2):
            try:
                self.ser.write(b"\n")       # ends a half line, an empty line answers nothing
                time.sleep(0.05)
                self.ser.reset_input_buffer()
                self._buf = b""
                info = self.one("id", timeout=1.5)
                if info.get("_") != ID_WORD:
                    raise ShakerError("not_a_shaker", f"{self.port} answered {info!r}")
                return info
            except ShakerError as e:
                last = e
        raise ShakerError("not_a_shaker", f"{self.port}: {last}")

    # ---- the clock --------------------------------------------------------
    def sync(self, tries: int = 7) -> float:
        """Map the shaker's clock on this PC's: the try with the shortest
        round trip wins. Returns the round trip in seconds (the map is good
        to half of it)."""
        best = None
        for _ in range(tries):
            t0 = self.clock()
            t_ms = self.one("time")["t_ms"]
            t1 = self.clock()
            if best is None or (t1 - t0) < best[0]:
                best = (t1 - t0, (t0 + t1) / 2 - t_ms / 1000.0)
        if self.offset is not None and abs(best[1] - self.offset) > 1.0:
            old = self.offset
            self.offset, self.rtt = best[1], best[0]
            self._boot = None
            raise ShakerError("reset", f"the shaker's clock moved by {best[1] - old:+.1f} s against "
                              f"the PC's: it restarted (a program that opened {self.port}?)")
        self.rtt, self.offset = best
        return best[0]

    def pc_time(self, t_ms: int) -> float:
        if self.offset is None:
            self.sync()
        return self.offset + t_ms / 1000.0

    def now_ms(self) -> int:
        return self.one("time")["t_ms"]

    # ---- playing ----------------------------------------------------------
    def status(self) -> dict:
        """`status`; a shaker that restarted since the last one (its uptime
        no longer fits) raises ShakerError("reset") once."""
        st = self.one("status")
        boot = self.clock() - st["uptime_ms"] / 1000.0
        if self._boot is not None and abs(boot - self._boot) > 1.0:
            self._boot = boot
            self.offset = None
            raise ShakerError("reset", f"the shaker restarted {st['uptime_ms'] / 1000.0:.1f} s ago "
                              f"(a program that opened {self.port}?): its run numbers and its "
                              f"record began again")
        self._boot = boot
        return st

    def play(self, line: str) -> dict:
        """A play command (`knock 3 700`, `buzz 1500`, `play drive 20`,
        `prog run 4`, `after 5000 knock`): what the shaker scheduled."""
        info = self.one(line)
        if "run" not in info:
            raise ShakerError("bad_reply", f"{line!r} is not a play command: {info!r}")
        return info

    def wait_idle(self, timeout: float | None = None, poll: float = 0.2) -> dict:
        """Until the running program ended. `timeout` None = what the
        shaker says is left, plus 5 s."""
        st = self.status()
        deadline = self.clock() + (timeout if timeout is not None
                                   else st["left_ms"] / 1000.0 + 5.0)
        while st["state"] != "idle":
            if self.clock() > deadline:
                raise ShakerError("timeout", f"still {st['state']} (run {st['run']}, "
                                  f"{st['left_ms']} ms left)")
            time.sleep(poll)
            st = self.status()
        return st

    def stop(self) -> dict:
        return self.one("stop")

    def log(self, first: int | None = None, run: int | None = None) -> list[dict]:
        """The record of what was played: one dict per vibration (seg, run,
        kind effect|buzz, effect, t_ms = its start on the shaker's clock,
        ms = its length, measured 1 = start to stop measured / 0 = the
        datasheet's length, ok 0 = the chip refused a write). `run` keeps
        one program's segments."""
        rows = self.cmd("log" if first is None else f"log {first}", timeout=10)
        segs = [r for r in rows if "seg" in r]
        nxt = [r["next"] for r in rows if "next" in r]
        nums = [s["seg"] for s in segs]
        # the segments are numbered: a reply with a hole in it is no record
        if len(nxt) != 1 or nums != list(range(nxt[0] - len(nums), nxt[0])):
            raise ShakerError("bad_reply", f"the record came with a gap: segments {nums[:3]}..{nums[-3:]}, "
                              f"next {nxt}")
        return [s for s in segs if run is None or s["run"] == run]

    def log_clear(self) -> None:
        self.cmd("log clear")

    def effects(self) -> list[dict]:
        return self.cmd("effects")

    def scenarios(self) -> list[dict]:
        return self.cmd("scenarios")


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "find":
        try:
            print(find_port())
            return 0
        except ShakerError as e:
            print(f"imu_shaker: {e}", file=sys.stderr)
            return 1
    try:
        with Shaker() as sh:
            for line in sh.raw(" ".join(argv), timeout=15):
                print(line)
            print("OK")
        return 0
    except ShakerError as e:
        print(f"ERR {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
