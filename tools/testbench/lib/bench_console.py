#!/usr/bin/env python3
"""The unit's serial console for a bench that judges what the firmware says.

The log ring over HTTP holds 16 KB and a boot writes more than that, so a
line from before a restart (the verdict on an update, the reason of a
refusal, a task's stack headroom) is gone by the time the unit answers
again. The console has every line. A bench that needs them opens the port
itself for the length of its run (no console tail beside it: a COM port has
one reader) and keeps the lines with their arrival time in a file.

    con = Console("COM7", "console.log", who="my_bench")
    m = con.mark()
    ... do something ...
    line = con.wait(r"image signature valid", 5, m)   # None after 5 s
    lines = con.since(m)
    said = con.cmd("version")                         # type a command
    con.close()

`CRASH` and `ELINE` are what a closing check looks for over a whole run.
(2026-12-04: moved here from wifi/factory_setup_bench.py, its first user.)
"""
import re
import threading
import time

ANSI = re.compile(chr(27) + r"\[[0-9;?]*[A-Za-z]")
CRASH = re.compile(r"Guru Meditation|wdt timeout|Task watchdog|Backtrace:|abort\(\) was called|assert failed|"
                   r"stack overflow|CORRUPT HEAP|previous run crashed|crash-loop brake|WICAN PARK", re.I)
ELINE = re.compile(r"(^|\s)E \(\d+\) ")


class Console:
    """The unit's console: every line kept with its time, commands typed. Opened as
    console_tail.py opens it (DTR and RTS off: the adapter's reset circuit stays quiet)."""

    def __init__(self, port, logpath, who="bench"):
        import serial   # pyserial: late, so --help works without it
        self.who = who
        self.s = serial.Serial()
        self.s.port = port
        self.s.baudrate = 2000000
        self.s.timeout = 0.2
        self.s.dtr = False
        self.s.rts = False
        self.s.open()
        self.lines = []
        self.lock = threading.Lock()
        self.stop = False
        self.log = open(logpath, "w", encoding="utf-8") if logpath else None
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _run(self):
        buf = b""
        while not self.stop:
            try:
                buf += self.s.read(4096)
            except Exception:
                time.sleep(0.2)
                continue
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = ANSI.sub("", raw.decode("utf-8", "replace")).replace("\r", "").rstrip()
                if not line:
                    continue
                with self.lock:
                    self.lines.append(line)
                if self.log:
                    self.log.write("%s %s\n" % (time.strftime("%H:%M:%S"), line))
                    self.log.flush()

    def mark(self):
        with self.lock:
            return len(self.lines)

    def since(self, mark):
        with self.lock:
            return self.lines[mark:]

    def wait(self, pattern, secs, mark=0):
        """the first line from @p mark on that matches, or None after @p secs"""
        rx = re.compile(pattern)
        end = time.time() + secs
        seen = mark
        while True:
            for ln in self.since(seen):
                seen += 1
                if rx.search(ln):
                    return ln
            if time.time() >= end:
                return None
            time.sleep(0.2)

    def cmd(self, text, secs=3.0):
        """type a command: the lines it printed"""
        m = self.mark()
        self.s.write(b"\r\n")
        time.sleep(0.2)
        m = self.mark()
        self.s.write((text + "\r\n").encode())
        if self.log:
            self.log.write("%s %s: typed '%s'\n" % (time.strftime("%H:%M:%S"), self.who, text))
        time.sleep(secs)
        return [ln for ln in self.since(m) if ln.strip() not in ("wican>", "wican> " + text)]

    def close(self):
        self.stop = True
        self.t.join(2)
        try:
            self.s.close()
        except Exception:
            pass
        if self.log:
            self.log.close()
