#!/usr/bin/env python3
"""IMU shaker health probe: the port by its USB serial number (enumeration,
nothing opened), then `id` and `status` on that port alone. Nothing vibrates.
A port held by a running bench counts as present. BenchBoard health
contract: exit 0 = healthy, last stdout line = the chip status."""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
import imu_shaker  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="auto")
    ap.add_argument("--serial", default="auto")
    args = ap.parse_args()
    serial = None if args.serial in ("", "auto") else args.serial
    try:
        port = imu_shaker.find_port(args.port, serial)
    except imu_shaker.ShakerError as e:
        print(f"IMU SHAKER absent ({e.text})")
        return 1
    try:
        with imu_shaker.Shaker(port) as sh:
            st = sh.status()
            chip = "motor driver answers" if st["chip"] else "NO MOTOR DRIVER on its I2C"
            print(f"IMU SHAKER {'OK' if st['chip'] else 'FAULT'} {port} fw {sh.info.get('fw', '?')} "
                  f"{chip}, {st['state']}, {st['i2c_err']} I2C errors")
            return 0 if st["chip"] else 1
    except imu_shaker.ShakerError as e:
        print(f"IMU SHAKER FAULT {port}: {e}")
        return 1
    except Exception as e:  # noqa: BLE001  (pyserial: the port is held)
        if "denied" in str(e).lower() or "PermissionError" in type(e).__name__:
            print(f"IMU SHAKER present {port}, held by a running bench")
            return 0
        print(f"IMU SHAKER FAULT {port}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
