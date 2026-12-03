#!/usr/bin/env python3
"""Does a firmware image carry the MQTT bench surface? (2026-12-03)

The bench surface (main/main_bench.c: the topics <prefix>/bench/cmd and
<prefix>/bench/echo) lets whoever may publish on the broker make the unit
publish a burst, fetch an address and store the answer as a file. It is
compiled only with CONFIG_WICAN_MQTT_BENCH_SURFACE (.\\build.ps1 -Bench) and
no released image may carry it. This reads the image itself, so it judges
the file that would be published and not the configuration it came from.

  python tools/bench_surface.py                      -> the image of build/
  python tools/bench_surface.py build_bench          -> another build dir
  python tools/bench_surface.py path/to/image.bin    -> an explicit image
  python tools/bench_surface.py --expect absent      -> exit 1 when present
  python tools/bench_surface.py build_bench --expect present

Prints `bench surface: absent|present (<image>)` with the count of each
marker. Without --expect the exit code is 0 either way.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_bin  # noqa: E402

#: text that main_bench.c alone puts into an image: its two subscriptions,
#: its result topic and its task's name
MARKERS = (b"/bench/cmd", b"/bench/echo", b"/bench/result", b"mqtt_bench")


def scan(data):
    """marker -> how often it occurs in the image."""
    return {m.decode(): data.count(m) for m in MARKERS}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("where", nargs="?", default="build",
                    help="a build dir or an image (default: build)")
    ap.add_argument("--expect", choices=("absent", "present"), default="")
    a = ap.parse_args()
    try:
        image = fw_bin.resolve(a.where)
    except FileNotFoundError as e:
        print(f"bench surface: no image ({e})", file=sys.stderr)
        return 2
    with open(image, "rb") as f:
        found = scan(f.read())
    hits = {m: n for m, n in found.items() if n}
    # one marker would do (each is the surface's own text); all four go
    # together in an image that has it
    state = "present" if hits else "absent"
    detail = ", ".join(f"{m} x{n}" for m, n in hits.items()) or "none of " + ", ".join(found)
    print(f"bench surface: {state} ({os.path.basename(image)}: {detail})")
    if a.expect and a.expect != state:
        print(f"bench surface: expected {a.expect}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
