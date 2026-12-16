#!/usr/bin/env python3
"""The motion sensor's live data as an app reads it: the frames of /ws/imu and
of the Bluetooth characteristic FFF9 (the contract is
`imu_manager/IMU_STREAM_PROTOCOL.md` of the components repo). Pure, no
dependency: used on the PC (imu/imu_live_bench.py) and on the Pi
(ble/ble_imu_pi.py), and it is the reference client of that document.

    r = Reader()
    r.feed(message_or_notification)      # any cut of the byte stream
    for s in r.samples: s["t_ms"], s["accel"], s["gyro"], s.get("yaw_rate")
    r.frames, r.seq_gaps, r.resyncs, r.unknown

    python tools/testbench/lib/imu_stream.py      # its own check: the document's example, the pacing rule
"""
import struct

MAGIC, VERSION, T_SAMPLES = 0x4C, 0x01, 0x20
HDR, SAMPLES_HDR = 8, 16
ST_MOVING, ST_YAW, ST_CAR = 1, 2, 4


class Reader:
    """Takes the bytes of one link in any pieces and keeps what was in them."""

    def __init__(self, keep=True):
        self.buf = bytearray()
        self.keep = keep
        self.samples = []
        self.count = 0          # samples seen, kept or not
        self.frames = 0
        self.bytes = 0
        self.seq = None         # of the last frame
        self.seq_gaps = 0       # frames that did not arrive
        self.resyncs = 0        # times bytes were dropped to find a frame
        self.unknown = 0        # frames of another type
        self.last = None        # the last frame's head: ranges, rate, status
        self.wraps = 0
        self._ts = None

    def feed(self, data):
        self.bytes += len(data)
        self.buf += data
        while True:
            if len(self.buf) >= 2 and (self.buf[0] != MAGIC or self.buf[1] != VERSION):
                at = self.buf.find(bytes((MAGIC, VERSION, T_SAMPLES)), 1)
                self.resyncs += 1
                del self.buf[:at if at > 0 else max(1, len(self.buf) - 2)]
                if at <= 0:
                    return
                continue
            if len(self.buf) < HDR:
                return
            kind, _flags, seq, length = struct.unpack_from("<BBHH", self.buf, 2)
            if len(self.buf) < HDR + length:
                return
            payload = bytes(self.buf[HDR:HDR + length])
            del self.buf[:HDR + length]
            if self.seq is not None:
                self.seq_gaps += (seq - self.seq - 1) & 0xFFFF
            self.seq = seq
            self.frames += 1
            if kind == T_SAMPLES:
                self._samples(payload)
            else:
                self.unknown += 1

    def _samples(self, p):
        n, size, status, a_fs, g_fs, rate, temp, _res, ts = struct.unpack_from("<BBBBHHhHI", p, 0)
        if self._ts is not None and ts < self._ts - 0x7FFFFFFF:
            self.wraps += 1
        self._ts = ts
        self.last = {"count": n, "size": size, "status": status, "accel_range": a_fs,
                     "gyro_range": g_fs, "rate": rate, "temp": temp / 100.0, "length": len(p)}
        if len(p) != SAMPLES_HDR + n * size:
            self.resyncs += 1
            return
        self.count += n
        if not self.keep:
            return
        for i in range(n):
            at = SAMPLES_HDR + i * size
            v = struct.unpack_from("<H6h", p, at)
            s = {"t_ms": self.wraps * 4294967296.0 + ts + v[0] / 10.0, "status": status,
                 "accel": tuple(x * a_fs / 32768.0 for x in v[1:4]),
                 "gyro": tuple(x * g_fs / 32768.0 for x in v[4:7])}
            if status & ST_YAW:
                c = struct.unpack_from("<5h", p, at + 14)
                s["yaw_rate"] = c[0] / 100.0
                if status & ST_CAR:
                    s.update(braking=c[1] / 1000.0, cornering=c[2] / 1000.0,
                             pitch=c[3] / 100.0, roll=c[4] / 100.0)
            self.samples.append(s)


def spacing(samples):
    """(samples a second, the shortest and the longest step in ms)."""
    t = [s["t_ms"] for s in samples]
    if len(t) < 2:
        return 0.0, 0.0, 0.0
    d = [b - a for a, b in zip(t, t[1:])]
    return 1000.0 * (len(t) - 1) / (t[-1] - t[0]), min(d), max(d)


ERASE_MS = 60.0     # the longest one erased sector may hold the sampler (25 ms seen)


def paced(samples, rate, erases):
    """(held the rate, what was seen) for a stretch of samples in which the
    unit erased `erases` sectors of its flash.

    An erase stops both cores for about 25 ms (four erases, four pauses, and
    none in the other 58 s of that minute: 2026-12-16), so a reading comes
    late or, at a fast rate, is missing; its time is true all the same. That
    is the only excuse: without an erase no step is longer than two and a
    half periods, and one in a hundred at most longer than one and a half
    (two of 4100 came 3 ms late); with any number of them none is longer
    than one erase takes (the sampler gets its turn between two), and apart
    from the pauses the rate holds to 1 %. Nor is a step ever short: a reading
    taken right after a late one is the same reading of the chip again."""
    per = 1000.0 / rate
    t = [s["t_ms"] for s in samples]
    d = [b - a for a, b in zip(t, t[1:])]
    if not d:
        return False, "no samples"
    late = [x - per for x in d if x > 1.5 * per]
    long = [x for x in late if x > 1.5 * per]
    lost = sum(long)
    # after a pause the sampler goes on from that moment, not in its old beat:
    # take off what each was late, not whole periods (twelve in 4 s: 1.4 % off)
    hz = 1000.0 * len(d) / (t[-1] - t[0] - lost)
    ok = (abs(hz - rate) <= rate * 0.01 and min(d) > 0.4 * per and max(d) <= 2.5 * per + ERASE_MS
          and len(long) <= 2 * erases and lost <= erases * ERASE_MS
          and len(late) <= 2 * erases + len(d) // 100)
    return ok, (f"{hz:.2f} a second, {len(late)} late (steps {min(d):.1f} to {max(d):.1f} ms), {lost:.0f} ms paused, "
                f"{erases} flash sectors erased meanwhile")


def mean(samples, key):
    n = float(len(samples)) or 1.0
    return tuple(sum(s[key][i] for s in samples) / n for i in range(3))


EXAMPLE = bytes.fromhex("4C0120000700 1E00 010E0002F4013200 7A0D0000 40E20100"
                        "0500 6400 38FF 0040 0A00 71FD E201".replace(" ", ""))


def _self_check():
    for cut in (1, 3, 20, 200):              # any cut of the stream reads the same
        r = Reader()
        data = b"\x00\x99" + EXAMPLE + EXAMPLE[:4] + b"\x09\x00" + EXAMPLE[6:]
        for i in range(0, len(data), cut):
            r.feed(data[i:i + cut])
        s = r.samples[0]
        assert (r.frames, r.count, r.seq_gaps) == (2, 2, 1), (cut, r.frames, r.count, r.seq_gaps)
        assert r.resyncs >= 1 and abs(s["t_ms"] - 123456.5) < 1e-6
        assert abs(s["accel"][2] - 1.0) < 1e-6 and abs(s["gyro"][1] + 9.99) < 0.01
        assert r.last["temp"] == 34.5 and r.last["gyro_range"] == 500 and r.last["rate"] == 50
    print("imu_stream: the document's example reads as documented")


def _pacing_check():
    """paced() against streams as the bench unit sent them on 2026-12-16 (the
    faults of that day and the good ones) and a few made up beside them."""
    def stream(rate, n, longer):             # {sample: ms its step is longer}
        t, out = 0.0, []
        for i in range(n):
            out.append({"t_ms": t})
            t += 1000.0 / rate + longer.get(i, 0.0)
        return out

    erase = {i * 60 + 30: 22.0 for i in range(12)}
    for name, good, longer, n, rate, really, erases in (
            ("two samples 3 ms late", True, {100: 3.4, 900: 3.2}, 4100, 200, 200, 0),
            ("twelve erases in 4 s", True, erase, 776, 200, 200, 12),
            ("50 a second, one erase", True, {100: 18.0}, 1000, 50, 50, 1),
            ("60 samples 3 ms late", False, {i * 60 + 9: 3.4 for i in range(60)}, 4100, 200, 200, 0),
            ("a pause and no erase", False, {100: 38.0}, 4100, 200, 200, 0),
            ("held 81 ms by one erase", False, {100: 81.2}, 4100, 200, 200, 1),
            ("the same reading twice", False, {100: 22.0, 101: -4.0}, 4100, 200, 200, 2),
            ("a sampler at 196", False, {}, 4000, 200, 196, 3)):
        ok, seen = paced(stream(really, n, longer), rate, erases)
        assert ok == good, (name, seen)
    print("imu_stream: the pacing rule tells the good streams from the faults")


if __name__ == "__main__":
    _self_check()
    _pacing_check()
