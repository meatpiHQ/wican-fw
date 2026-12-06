#!/usr/bin/env python3
"""The configuration backup that carries everything (issue #979, 2026-10-11):
the bench.

The claim: one file carries every part of the device that may leave it and
puts it back; the device keeps a sealed copy of everything, certificates
included, on its internal flash (and the SD card when one is in) and restores
from it; key material never comes back through the API, not through the file
browser either; a backup is checked whole before anything changes.

Rig (TESTING.md): the DUT on the bench AP, reached over HTTP through an ssh
tunnel (--dut localhost:18081, test.ps1 opens it) or directly (--dut <ip:port>).
Nothing else: no PCAN, no PSU, no console. The bench mutates the device
(one harmless setting, the scripts, the dashboard) and relies on the feature
to put it back; the as-found plain backup is saved under the log dir in case
it does not.

Legs:
  b0  as found: status (six parts, the key, the copies), the as-found settings
  b1  the file: plain everything (envelope, five parts, counts as the status);
      redacted (every secret blank); encrypted refused until the key file was
      downloaded, the key file (64 hex), then the encrypted download
  b2  the deny list: /api/fs refuses /data/certs, /data/backups, /sd/backups
      and lists neither under /data; since 2026-12-03 also the two routes
      that WRITE: an upload into a certificate set (the route skipped the
      check: a certificate part could be planted or replaced through the
      file browser) and into the backup copies, and a delete there. The
      upload is judged by the certificate list, not by the status code
      alone: a set of the bench's own gets its CA through /api/certs, the
      file route is asked to add a client certificate to it, and the set
      must not have one afterwards. The set is removed again
  b3  the round trip from a file: auto_copy off (a planned restart), a harmless
      setting changed and submitted (a restart), a script deleted, the plain
      file inspected (no warning) and restored (a restart), then every part
      equals b1's
  b4  the round trip from the internal copy: refreshed by hand, the same
      mutation, GET copies/internal (six parts, certificates included),
      restored (a restart), every part equals b1's; the SD copy when a card
      is in, else SKIPPED
  b5  refusals: a tampered encrypted file (bad_key, refused), a document with
      wican_backup 3 (newer, refused), today's settings-only document (the
      settings part, restored, a restart)
  b6  the sweep: auto_copy on (a restart), a script uploaded through /api/fs:
      the copy's refresh time moves within 20 s; 150 s idle: no flash write,
      the time stays
  b7  (issue #986, 2026-10-16) encrypted AND redacted: the wrapper says
      redacted, the inspect reads it after the unseal (no part refused, the
      VPN key check included), the settings part restored (a restart) with
      every secret as stored: before the fix the blanks were restored
  b8  (issue #989, 2026-10-16) what the backup leaves out is said, not
      dropped: a file whose name starts with a dot (refused silently before)
      is counted, carried and restored (a restart); a 600 KB file is listed
      under left_out in the status and the file (which still downloads, 200)
      and the copies keep refreshing around it. Needs a valid clock on the
      DUT (the refresh is judged by its time stamp): without NTP through the
      Pi set it (POST /api/rtc {"epoch"}) before the leg
  b10 (2026-12-03) the secrets a settings answer and a redacted file never
      carry, beyond the passwords: the Bluetooth passkey (a number, served
      as null), the dongle's SIM PIN and the two webhook addresses (served
      as ""). Each gets a value of the bench's own through the settings
      route (stored, never submitted: nothing restarts, the unit runs on
      what it booted with). The plain file is the witness of what is
      stored: it carries the four values; the settings answers and the
      redacted file do not; the documents as served, sent back, change
      nothing; a key left out of a save takes its default (how a stored
      SIM PIN is removed). The four are put back as found
  b9  (issue #987, 2026-10-16, OPT-IN: --factory --reset-dut host:port) the
      factory reset and its undo. Since 2026-10-26 the reset is the device's
      full wipe (main_factory_reset: the settings partition, /data and NVS
      erased, the crash report and the backup key written back, the SD card
      kept), so the leg proves that: the copies refreshed, a marker file on
      /data and one on /sd, the reset (a restart onto the defaults, reached
      at --reset-dut: the device's own AP through the Pi; the bench DUT's
      USB link to the Pi answers for the first half minute only, then the
      factory default hands the USB port to the ESPNetLink dongle), the
      /data marker gone and the /sd marker kept, the
      vehicles list empty, the internal copy fresh and not held, the SD copy
      held, the key's created stamp unchanged, the crash report still there,
      no fault latched; then every part restored from the SD copy (a restart
      back onto the bench network) equal to the as-found ones, the hold
      released. Without a card the undo restores the settings from the
      as-found document instead. The rig must reach the DUT after the reset
      (TESTING.md: a Pi radio joined to WiCAN_<id> with a forward to
      192.168.0.10: tools/testbench/pi/dut_ap_join.sh, started beside the
      run; it waits for the AP to appear).
  close: no unexpected reset, no E line of the component tags, the worker's
      stack headroom, the heap floor

  python tools/testbench/system/config_backup_bench.py [--dut localhost:18081]
      [--dut-ip 10.42.0.194] [--pi rpi001] [--only b1,b2] [--logdir DIR]
      [--factory --reset-dut 192.168.80.1:80]

Prints `CONFIG BACKUP PASS` (or `CONFIG BACKUP PARTIAL PASS (legs: ...)`).
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "lib"))
import pcbench  # noqa: E402

OWN_TAGS = ("config_backup", "api_http", "filesystem")
LEGS = ["b0", "b1", "b2", "b3", "b4", "b5", "b6", "b7", "b8", "b10"]
OPT_IN_LEGS = ["b9"]   # need a rig lever: run with --factory
FILE_PARTS = ["settings", "vehicles", "databases", "scripts", "dashboard"]
SECRET_SUFFIXES = ("_password", "private_key", "preshared_key", "auth_key",
                   "_token", "api_key")
SECRET_EXTRA = {("mqtt_manager", "username"), ("espnetlink", "apn_user"),
                ("espnetlink", "sim_pin"), ("ble_manager", "passkey"),
                ("ha_webhooks", "url"), ("ha_webhooks", "url2"),
                ("data_destinations", "url"),
                ("data_destinations", "basic_username")}
# leg b10: the keys the settings answers hide besides the passwords, each with
# a value of the bench's own that is easy to find in a body
B10_VALUES = {("ble_manager", "passkey"): 739518,
              ("espnetlink", "sim_pin"): "73951846",
              ("ha_webhooks", "url"): "http://bench-b10.invalid/api/webhook/b10secretone",
              ("ha_webhooks", "url2"): "http://bench-b10.invalid/api/webhook/b10secrettwo"}
B10_MARKS = ("739518", "73951846", "b10secretone", "b10secrettwo")
MUTATED = ("rtc_manager", "ntp_server2")   # the harmless setting the legs change
MUTATED_VALUE = "bench-backup.invalid"
BENCH_SCRIPT = "/data/scripts/bench_backup_probe.be"
B2_SET = "bench-b2-probe"           # a certificate set of the bench's own (leg b2)
# what the certificate store takes for a PEM certificate: the frame and printable text. Never a real one
B2_PEM = (b"-----BEGIN CERTIFICATE-----\nYmVuY2ggYjIgcHJvYmUsIG5vdCBhIGNlcnRpZmljYXRl\n"
          b"-----END CERTIFICATE-----\n")


def raw(base, path, method="GET", data=None, ctype="application/json",
        timeout=60):
    """(status, text) of one request with a raw body."""
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError) as e:
        return 0, str(e)


def secret_keys(component, obj, path=""):
    """Every (path, value) of a secret-bearing key in a settings object."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                out += secret_keys(component, v, path + "/" + k)
            elif isinstance(v, str) and (k.endswith(SECRET_SUFFIXES)
                                         or (component, k) in SECRET_EXTRA):
                out.append((path + "/" + k, v))
            elif (component, k) in SECRET_EXTRA and not isinstance(v, bool) \
                    and (v is None or isinstance(v, (int, float))):
                # a secret that is a number (the Bluetooth passkey): a number
                # in a plain file, null in a redacted one
                out.append((path + "/" + k, v))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += secret_keys(component, v, f"{path}[{i}]")
    return out


def part_equal(name, a, b):
    """Two parts of two plain documents, compared the way a user cares."""
    if name == "settings":
        return {k: v.get("data") for k, v in a.items()} == \
               {k: v.get("data") for k, v in b.items()}
    return a == b


def part_diff(name, a, b):
    """What differs, for the check's detail: the settings part names the
    component and its keys (a FAIL without that cost a re-run on
    2026-10-13), the file parts the entries."""
    if name == "settings":
        da = {k: v.get("data") or {} for k, v in (a or {}).items()}
        db = {k: v.get("data") or {} for k, v in (b or {}).items()}
        out = []
        for comp in sorted(set(da) | set(db)):
            x, y = da.get(comp), db.get(comp)
            if x is None or y is None:
                out.append(f"{comp}: {'missing' if x is None else 'extra'} after the restore")
                continue
            keys = sorted(k for k in set(x) | set(y) if x.get(k) != y.get(k))
            for k in keys:
                out.append(f"{comp}.{k}: {json.dumps(y.get(k))[:60]} -> {json.dumps(x.get(k))[:60]}")
        return "; ".join(out)[:600]
    if isinstance(a, dict) and isinstance(b, dict):
        keys = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        return "differs in " + ", ".join(keys)[:400]
    return "differs"


def wait_boot(dut, b0, limit=150):
    t0 = time.time()
    time.sleep(3)
    while time.time() - t0 < limit:
        b = dut.boot_count()
        if b is not None and b != b0:
            dut.restarts += 1
            return
        time.sleep(0.5)
    raise pcbench.Bench("the DUT did not come back within 150 s" + pcbench.GONE_HINT)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="", help="host:port of the DUT's API "
                    "(a tunnel); default: open one to --dut-ip through --pi")
    ap.add_argument("--dut-ip", default="10.42.0.194")
    ap.add_argument("--pi", default="rpi001")
    ap.add_argument("--only", default="", help="comma list of legs")
    ap.add_argument("--logdir", default="")
    ap.add_argument("--factory", action="store_true",
                    help="run b9: a factory reset and the undo from the held copy")
    ap.add_argument("--reset-dut", default="", help="host:port where the DUT "
                    "answers after the factory reset (its own AP), for b9")
    ap.add_argument("--join-ap", action="store_true",
                    help="b9: right after the reset, join the DUT's own AP from the Pi "
                    "(tools/testbench/pi/dut_ap_join.sh on --pi, radio --join-ifname) so "
                    "--reset-dut can be a forward to 192.168.0.10; left at the end")
    ap.add_argument("--join-ifname", default="wtest1",
                    help="the Pi radio dut_ap_join.sh uses (default wtest1)")
    a = ap.parse_args()

    only = [x.strip() for x in a.only.split(",") if x.strip()]
    legs = [l for l in LEGS + (OPT_IN_LEGS if a.factory else [])
            if not only or l in only or l == "b0"]
    if "b9" in legs and not a.reset_dut:
        print("b9 needs --reset-dut host:port (the DUT on its own AP after the reset)")
        sys.exit(2)
    logdir = a.logdir or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
        "test-reports", "logs", time.strftime("config_backup_%Y%m%d_%H%M"))
    os.makedirs(logdir, exist_ok=True)
    run = pcbench.Run("CONFIG BACKUP")

    tunnel = None
    hostport = a.dut
    if not hostport:
        hostport = "localhost:18081"
        tunnel = subprocess.Popen(["ssh", "-o", "BatchMode=yes", "-N", "-L",
                                   f"18081:{a.dut_ip}:80", a.pi])
        time.sleep(2)
    dut = pcbench.Dut(hostport, own_tags=OWN_TAGS, tasks=("cb_copies",))
    base = dut.base

    def save(name, text):
        with open(os.path.join(logdir, name), "w", encoding="utf-8") as f:
            f.write(text)

    def status():
        return dut.get("/api/backup/status")

    def plain_doc():
        code, text = raw(base, "/api/backup")
        if code != 200:
            raise pcbench.Bench(f"GET /api/backup: {code} {text[:200]}")
        return json.loads(text), text

    def mutate(tag):
        """A harmless setting changed and submitted (a restart), a script
        gone, the dashboard gone: what a restore must undo."""
        dut.restart({MUTATED[0]: {MUTATED[1]: MUTATED_VALUE}})
        raw(base, "/api/fs/file?path=" + BENCH_SCRIPT, "DELETE")
        for p in ("/data/dashboard.json",):
            raw(base, "/api/fs/file?path=" + p, "DELETE")
        time.sleep(1)
        now = dut.settings(MUTATED[0]).get(MUTATED[1])
        run.check(f"{tag}_mutation_took", now == MUTATED_VALUE, str(now))

    def stage_and_restore(tag, manifest, include=None):
        """Restore the staged backup and wait for the boot."""
        b0 = dut.boot_count()
        dut.sweep()
        code, r = dut.api("/api/backup/restore", "POST",
                          {"include": include or list(manifest.get("parts", {})),
                           "keep_identity": True, "keep_vpn_keys": False},
                          timeout=120)
        ok = code == 200 and isinstance(r, dict) and r.get("reboot") is True
        run.check(f"{tag}_restore_accepted", ok, f"{code} {str(r)[:200]}")
        if not ok:
            raise pcbench.Bench(f"restore refused: {code} {r}")
        wait_boot(dut, b0)
        time.sleep(4)

    def compare(tag, ref):
        doc, _ = plain_doc()
        for name in FILE_PARTS:
            a = doc.get("parts", {}).get(name)
            b = ref.get("parts", {}).get(name)
            ok = part_equal(name, a, b)
            run.check(f"{tag}_{name}_equal", ok,
                      "" if ok else part_diff(name, a, b))
        run.check(f"{tag}_mutation_undone",
                  dut.settings(MUTATED[0]).get(MUTATED[1]) != MUTATED_VALUE)

    found = {}
    ref = None
    exit_code = 1
    ap_join = None   # the Pi's join of the DUT's AP (b9 --join-ap), undone in finally

    def ap_leave():
        nonlocal ap_join
        if ap_join is None:
            return
        try:
            ap_join.wait(timeout=5)
        except subprocess.TimeoutExpired:
            ap_join.kill()
        subprocess.run(["ssh", "-o", "BatchMode=yes", a.pi,
                        f"bash ~/wican/tools/testbench/pi/dut_ap_join.sh down {a.join_ifname}"],
                       timeout=60, capture_output=True)
        ap_join = None
    try:
        # ---- b0: as found ---------------------------------------------------------
        info = dut.get("/api/info")
        st0 = dut.get("/api/status")
        dut.as_found()
        print(f"DUT {info.get('device_id')} {info.get('fw_version')}", flush=True)
        found["settings"] = dut.settings(MUTATED[0])
        found["auto_copy"] = dut.settings("config_backup").get("auto_copy")
        s = status()
        save("b0_status.json", json.dumps(s, indent=1))
        run.check("b0_six_parts", sorted(s.get("parts", {})) ==
                  sorted(FILE_PARTS + ["certs"]), str(sorted(s.get("parts", {}))))
        run.check("b0_key_present", isinstance(s.get("key"), dict)
                  and "downloaded" in s["key"], str(s.get("key")))
        run.check("b0_copies_reported", "internal" in s.get("copies", {})
                  and "sd" in s.get("copies", {}))
        run.metric("sd_card", 1 if s["copies"]["sd"].get("card") else 0)
        run.metric("key_downloaded_as_found", 1 if s["key"]["downloaded"] else 0)
        ref, text = plain_doc()
        save("b0_as_found_plain.json", text)

        # ---- b1: the file ------------------------------------------------------------
        if "b1" in legs:
            run.check("b1_envelope", ref.get("wican_backup") == 2
                      and ref.get("device_id") == info.get("device_id")
                      and ref.get("redacted") is False, str({k: ref.get(k) for k in ("wican_backup", "device_id", "redacted")}))
            run.check("b1_five_parts_no_certs", sorted(ref.get("parts", {})) == sorted(FILE_PARTS),
                      str(sorted(ref.get("parts", {}))))
            run.check("b1_settings_groups_match_status",
                      len(ref["parts"]["settings"]) == s["parts"]["settings"]["groups"],
                      f"{len(ref['parts']['settings'])} vs {s['parts']['settings']['groups']}")
            run.check("b1_scripts_count_match_status",
                      len(ref["parts"]["scripts"]) == s["parts"]["scripts"]["count"])
            run.metric("plain_bytes", len(text))
            secrets = []
            for comp, entry in ref["parts"]["settings"].items():
                secrets += [(comp + p, v) for p, v in secret_keys(comp, entry.get("data"))]
            run.metric("secret_keys_in_plain", len(secrets))
            run.check("b1_plain_carries_secrets_verbatim",
                      any(v not in ("", None) for _, v in secrets), "no secret has a value on this unit")
            code, rtext = raw(base, "/api/backup?redact=1")
            red = json.loads(rtext) if code == 200 else {}
            save("b1_redacted.json", rtext)
            blank = []
            for comp, entry in red.get("parts", {}).get("settings", {}).items():
                blank += secret_keys(comp, entry.get("data"))
            # a string reads "", the one secret number (the passkey) reads null
            run.check("b1_redacted_blanks_every_secret", code == 200 and red.get("redacted") is True
                      and blank and all(v in ("", None) for _, v in blank),
                      str([p for p, v in blank if v not in ("", None)][:5]))
            run.check("b1_redacted_keeps_the_rest",
                      red.get("parts", {}).get("vehicles") == ref["parts"]["vehicles"])
            code, etext = raw(base, "/api/backup?encrypt=1")
            if s["key"]["downloaded"]:
                print("b1: the key was downloaded before this run: the 409 cannot be shown", flush=True)
            else:
                run.check("b1_encrypted_refused_before_the_key", code == 409, f"{code} {etext[:120]}")
            code, ktext = raw(base, "/api/backup/key")
            hexline = [ln for ln in ktext.splitlines() if ln and not ln.startswith("#")]
            run.check("b1_key_file", code == 200 and len(hexline) == 1
                      and len(hexline[0]) == 64 and all(c in "0123456789abcdef" for c in hexline[0]),
                      ktext[:80].replace("\n", " "))
            save("b1_key.txt", ktext)
            s2 = status()
            run.check("b1_key_marked_downloaded", s2["key"]["downloaded"] is True)
            code, etext = raw(base, "/api/backup?encrypt=1")
            enc = json.loads(etext) if code == 200 else {}
            save("b1_encrypted.json", etext)
            run.check("b1_encrypted_envelope", code == 200 and enc.get("encrypted") is True
                      and enc.get("cipher") == "aes-256-gcm" and len(base64.b64decode(enc.get("nonce", ""))) == 12
                      and len(enc.get("data", "")) > 100 and "parts" not in enc, str({k: enc.get(k) for k in ("encrypted", "cipher")}))
            run.metric("encrypted_bytes", len(etext))
            found["enc"] = etext

        # ---- b2: the deny list ---------------------------------------------------------
        if "b2" in legs:
            for path in ("/api/fs/list?path=/data/certs",
                         "/api/fs/info?path=/data/backups",
                         "/api/fs/download?path=/data/backups/latest/manifest.json",
                         "/api/fs/list?path=/sd/backups"):
                code, t = raw(base, path)
                run.check("b2_refused_" + path.split("path=")[1].replace("/", "_"), code == 404, f"{code} {t[:80]}")
            code, t = raw(base, "/api/fs/list?path=/data")
            names = [e.get("name") for e in json.loads(t).get("entries", [])] if code == 200 else []
            run.check("b2_data_listing_hides_the_folders", code == 200 and "certs" not in names and "backups" not in names, str(names))
            code, t = raw(base, "/api/fs/mkdir?path=/data/backups/x", "POST", b"")
            run.check("b2_mkdir_under_backups_refused", code == 404, str(code))

            # the routes that write (2026-12-03). A set of the bench's own, made the
            # proper way; the file route must not be able to add a part to it
            def cert_sets():
                code, t = raw(base, "/api/certs")
                try:
                    return {x.get("name"): x for x in json.loads(t).get("sets", [])} if code == 200 else None
                except ValueError:
                    return None

            sets0 = cert_sets()
            run.check("b2_cert_list_readable", sets0 is not None and B2_SET not in sets0, str(sets0)[:120])
            code, t = raw(base, f"/api/certs/upload?set={B2_SET}&type=ca", "POST", B2_PEM, "application/x-pem-file")
            made = code == 200
            run.check("b2_bench_cert_set_made", made, f"{code} {t[:80]}")
            try:
                code, t = raw(base, f"/api/fs/upload?path=/data/certs/{B2_SET}/client.crt", "POST", B2_PEM,
                              "application/octet-stream")
                run.check("b2_upload_into_a_cert_set_refused", code == 404, f"{code} {t[:80]}")
                # the certificate list is read from the folder again at every store: the CA once more
                raw(base, f"/api/certs/upload?set={B2_SET}&type=ca", "POST", B2_PEM, "application/x-pem-file")
                mine = (cert_sets() or {}).get(B2_SET) or {}
                planted = mine.get("cert") is not False
                run.check("b2_no_part_planted_through_the_file_route", made and not planted, str(mine))
                code, t = raw(base, f"/api/fs/file?path=/data/certs/{B2_SET}/ca.pem", "DELETE")
                run.check("b2_delete_in_a_cert_set_refused", code == 404, f"{code} {t[:80]}")
                still = (cert_sets() or {}).get(B2_SET) or {}
                run.check("b2_the_set_keeps_its_ca", still.get("ca") is True, str(still))
                if planted:
                    # a firmware that lets the upload through: nothing more is written where
                    # the API cannot take it away again
                    run.check("b2_upload_under_backups_refused", False, "not asked: the upload route does not check")
                else:
                    code, t = raw(base, "/api/fs/upload?path=/data/backups/b2_probe.txt", "POST", b"bench",
                                  "application/octet-stream")
                    run.check("b2_upload_under_backups_refused", code == 404, f"{code} {t[:80]}")
            finally:
                code, t = raw(base, f"/api/certs?set={B2_SET}", "DELETE")
                run.check("b2_bench_cert_set_removed", (not made) or (code == 200 and cert_sets() == sets0),
                          f"{code} {t[:80]}")

        # ---- b3: the round trip from a file ----------------------------------------------
        if "b3" in legs:
            dut.restart({"config_backup": {"auto_copy": False}})
            mutate("b3")
            code, t = raw(base, "/api/backup/inspect?name=b0_as_found_plain.json", "POST",
                          found and open(os.path.join(logdir, "b0_as_found_plain.json"), "rb").read())
            man = json.loads(t) if code == 200 else {}
            save("b3_inspect.json", t)
            run.check("b3_inspect_clean", code == 200 and not man.get("locked") and not man.get("refused")
                      and sorted(man.get("parts", {})) == sorted(FILE_PARTS) and man.get("warnings") == [],
                      str({k: man.get(k) for k in ("locked", "refused", "warnings", "errors")}))
            run.check("b3_inspect_facts", man.get("device_id") == info.get("device_id")
                      and man.get("other_device") is False and man.get("source") == "file")
            stage_and_restore("b3", man)
            compare("b3", ref)

        # ---- b4: the round trip from the internal copy ------------------------------------
        if "b4" in legs:
            code, r = dut.api("/api/backup/copies/refresh", "POST", {}, timeout=60)
            run.check("b4_refresh_now", code == 200 and "internal" in (r.get("written") or []), f"{code} {r}")
            t_ref = status()["copies"]["internal"].get("refreshed")
            mutate("b4")
            code, r = dut.api("/api/backup/copies/internal", timeout=60)
            save("b4_internal_manifest.json", json.dumps(r, indent=1))
            run.check("b4_internal_copy_staged", code == 200 and isinstance(r, dict) and not r.get("locked")
                      and not r.get("refused") and r.get("source") == "internal", f"{code} {str(r)[:200]}")
            run.check("b4_internal_copy_has_six_parts_with_certs",
                      isinstance(r, dict) and sorted(r.get("parts", {})) == sorted(FILE_PARTS + ["certs"]),
                      str(sorted(r.get("parts", {})) if isinstance(r, dict) else r))
            run.check("b4_copy_taken_before_the_mutation", isinstance(r, dict) and r.get("created") == t_ref,
                      f"{r.get('created') if isinstance(r, dict) else r} vs {t_ref}")
            stage_and_restore("b4", r)
            compare("b4", ref)
            if status()["copies"]["sd"].get("card"):
                code, r = dut.api("/api/backup/copies/sd", timeout=60)
                run.check("b4_sd_copy_staged", code == 200 and isinstance(r, dict) and not r.get("locked")
                          and sorted(r.get("parts", {})) == sorted(FILE_PARTS + ["certs"]), f"{code} {str(r)[:200]}")
                dut.api("/api/backup/staged", "DELETE")
            else:
                print("b4: no SD card in the DUT: the SD copy is SKIPPED", flush=True)

        # ---- b5: refusals -------------------------------------------------------------------
        if "b5" in legs:
            enc_text = found.get("enc") or raw(base, "/api/backup?encrypt=1")[1]
            enc = json.loads(enc_text)
            data = enc["data"]
            mid = len(data) // 2
            enc["data"] = data[:mid] + ("A" if data[mid] != "A" else "B") + data[mid + 1:]
            code, t = raw(base, "/api/backup/inspect?name=tampered.json", "POST", json.dumps(enc).encode())
            man = json.loads(t) if code == 200 else {}
            run.check("b5_tampered_refused", code == 200 and man.get("refused") is True and "bad_key" in man.get("warnings", []),
                      f"{code} {str(man)[:200]}")
            newer = dict(ref)
            newer["wican_backup"] = 3
            code, t = raw(base, "/api/backup/inspect?name=newer.json", "POST", json.dumps(newer).encode())
            man = json.loads(t) if code == 200 else {}
            run.check("b5_newer_refused", code == 200 and man.get("refused") is True and "newer" in man.get("warnings", []),
                      f"{code} {str(man)[:200]}")
            code, r = dut.api("/api/backup/restore", "POST", {"include": FILE_PARTS})
            run.check("b5_restore_of_a_refused_backup_is_409", code == 409, f"{code} {r}")
            dut.api("/api/backup/staged", "DELETE")
            code, v1 = raw(base, "/api/settings/backup")
            run.check("b5_legacy_settings_backup_still_served", code == 200 and json.loads(v1).get("wican_backup") == 1)
            dut.restart({MUTATED[0]: {MUTATED[1]: MUTATED_VALUE}})
            code, t = raw(base, "/api/backup/inspect?name=v1.json", "POST", v1.encode())
            man = json.loads(t) if code == 200 else {}
            run.check("b5_v1_reads_as_the_settings_part", code == 200 and man.get("version") == 1
                      and list(man.get("parts", {})) == ["settings"] and not man.get("refused"), f"{code} {str(man)[:200]}")
            stage_and_restore("b5", man, ["settings"])
            run.check("b5_v1_restored_the_setting", dut.settings(MUTATED[0]).get(MUTATED[1]) != MUTATED_VALUE)

        # ---- b6: the sweep ----------------------------------------------------------------
        if "b6" in legs:
            dut.restart({"config_backup": {"auto_copy": True}})
            time.sleep(35)                        # the boot sweep runs 20 s after start
            s6 = status()
            t0 = s6["copies"]["internal"].get("refreshed")
            w0 = dut.get("/api/status").get("health", {}).get("flash", {}).get("writes")
            code, t = raw(base, "/api/fs/upload?path=" + BENCH_SCRIPT, "POST",
                          b"# bench_backup_probe.be\nlog('backup bench')\n", "application/octet-stream")
            run.check("b6_script_uploaded", code == 200, f"{code} {t[:80]}")
            moved = None
            for _ in range(25):
                time.sleep(1)
                t1 = status()["copies"]["internal"].get("refreshed")
                if t1 and t1 != t0:
                    moved = t1
                    break
            run.check("b6_copy_refreshed_after_the_upload_within_25s", moved is not None, f"{t0} -> {moved}")
            run.metric("copy_refreshed_after_upload_s", _ + 1 if moved else -1)
            raw(base, "/api/fs/file?path=" + BENCH_SCRIPT, "DELETE")
            time.sleep(12)
            t2 = status()["copies"]["internal"].get("refreshed")
            w1 = dut.get("/api/status").get("health", {}).get("flash", {}).get("writes")
            print(f"b6: idle 150 s from refreshed {t2}, flash writes {w1}", flush=True)
            time.sleep(150)
            t3 = status()["copies"]["internal"].get("refreshed")
            w2 = dut.get("/api/status").get("health", {}).get("flash", {}).get("writes")
            run.check("b6_idle_sweep_writes_nothing", t3 == t2 and (w2 is None or w1 is None or w2 == w1),
                      f"refreshed {t2} -> {t3}, flash writes {w1} -> {w2}")
            run.metric("idle_flash_writes", (w2 - w1) if isinstance(w1, int) and isinstance(w2, int) else -1)

        # ---- b7: encrypted AND redacted (issue #986) ------------------------------------------
        if "b7" in legs:
            code, etext = raw(base, "/api/backup?redact=1&encrypt=1")
            enc = json.loads(etext) if code == 200 else {}
            save("b7_encrypted_redacted.json", etext)
            run.check("b7_wrapper_says_redacted", code == 200 and enc.get("encrypted") is True
                      and enc.get("redacted") is True,
                      f"{code} {str({k: enc.get(k) for k in ('encrypted', 'redacted')})}")
            dut.restart({MUTATED[0]: {MUTATED[1]: MUTATED_VALUE}})
            code, t = raw(base, "/api/backup/inspect?name=b7_encrypted_redacted.json", "POST", etext.encode())
            man = json.loads(t) if code == 200 else {}
            save("b7_inspect.json", t)
            # before the fix the wrapper carried no `redacted` and the inner header was never
            # re-read after the unseal: the settings part was refused on the VPN key check
            # (VPN enabled) or restored with blank passwords (VPN off)
            run.check("b7_inspect_reads_redacted_after_the_unseal", code == 200 and man.get("redacted") is True
                      and "redacted" in man.get("warnings", []) and not man.get("locked"), f"{code} {str(man)[:200]}")
            run.check("b7_no_part_refused", not man.get("refused") and man.get("errors") == {}
                      and sorted(man.get("parts", {})) == sorted(FILE_PARTS),
                      str({k: man.get(k) for k in ("refused", "errors")}))
            stage_and_restore("b7", man, ["settings"])
            doc7, _ = plain_doc()
            run.check("b7_secrets_kept_after_the_redacted_restore",
                      part_equal("settings", doc7["parts"]["settings"], ref["parts"]["settings"]),
                      part_diff("settings", doc7["parts"]["settings"], ref["parts"]["settings"]))
            run.check("b7_mutation_undone", dut.settings(MUTATED[0]).get(MUTATED[1]) != MUTATED_VALUE)

        # ---- b8: what the backup leaves out is said, not dropped (issue #989) -----------------
        if "b8" in legs:
            q = urllib.parse.quote
            # a leading dot: the old name rule refused it with nothing said. (A space
            # cannot be made through HTTP: the fs routes keep the query text verbatim,
            # so an uploaded "a b.txt" lands as "a%20b.txt"; found 2026-10-16.)
            dot_path = "/data/scripts/.bench_dot_test.txt"       # .txt: the script engine ignores it
            big_path = "/data/autopid/dbc/bench_big.bin"         # .bin: the DBC loader ignores it
            if not dut.settings("config_backup").get("auto_copy"):
                dut.restart({"config_backup": {"auto_copy": True}})
                time.sleep(25)
            s8 = status()
            scripts_before = s8["parts"]["scripts"]["count"]
            t_ref = s8["copies"]["internal"].get("refreshed")
            code, t = raw(base, "/api/fs/upload?path=" + q(dot_path), "POST",
                          b"a name with a leading dot\n", "application/octet-stream")
            run.check("b8_dot_name_uploaded", code == 200, f"{code} {t[:80]}")
            big = bytes(range(256)) * (600 * 1024 // 256)   # 600 KB: over the 512 KB file limit
            code, t = raw(base, "/api/fs/upload?path=" + q(big_path), "POST", big,
                          "application/octet-stream", timeout=240)
            run.check("b8_big_file_uploaded", code == 200, f"{code} {t[:80]}")
            s8 = status()
            save("b8_status.json", json.dumps(s8, indent=1))
            run.check("b8_status_counts_the_dot_name", s8["parts"]["scripts"]["count"] == scripts_before + 1,
                      f"{scripts_before} -> {s8['parts']['scripts']['count']}")
            lo = s8["parts"]["databases"].get("left_out") or []
            run.check("b8_status_lists_the_big_file",
                      any(e.get("name") == "bench_big.bin" and "512 KB" in e.get("why", "") for e in lo), str(lo))
            code, text = raw(base, "/api/backup", timeout=120)
            doc8 = json.loads(text) if code == 200 else {}
            save("b8_plain.json", text if code == 200 else "")
            run.check("b8_download_still_200_with_a_big_file", code == 200, f"{code} {text[:80]}")
            names = [e.get("name") for e in doc8.get("parts", {}).get("scripts", [])]
            run.check("b8_file_carries_the_dot_name", ".bench_dot_test.txt" in names, str(names))
            lo = (doc8.get("left_out") or {}).get("databases", [])
            run.check("b8_file_lists_the_big_file", any(e.get("name") == "bench_big.bin" for e in lo),
                      str(doc8.get("left_out")))
            dbc_names = [e.get("name") for e in doc8.get("parts", {}).get("databases", {}).get("dbc", [])]
            run.check("b8_big_file_not_in_the_part", "bench_big.bin" not in dbc_names, str(dbc_names))
            # the copies keep refreshing around it (before: that part stalled with "could not be built")
            moved = None
            for i in range(30):
                time.sleep(1)
                t1 = status()["copies"]["internal"].get("refreshed")
                if t1 and t1 != t_ref:
                    moved = t1
                    break
            run.check("b8_copies_refresh_despite_the_big_file", moved is not None, f"{t_ref} -> {moved}")
            # the round trip of the dot name: deleted, inspected, restored, back
            raw(base, "/api/fs/file?path=" + q(dot_path), "DELETE")
            code, t = raw(base, "/api/backup/inspect?name=b8.json", "POST", text.encode())
            man = json.loads(t) if code == 200 else {}
            run.check("b8_inspect_names_the_left_out_file", code == 200 and not man.get("refused")
                      and any(e.get("name") == "bench_big.bin"
                              for e in (man.get("left_out") or {}).get("databases", [])), f"{code} {str(man)[:200]}")
            stage_and_restore("b8", man, ["scripts"])
            code, t = raw(base, "/api/fs/info?path=" + q(dot_path))
            run.check("b8_dot_name_restored", code == 200, f"{code} {t[:80]}")
            raw(base, "/api/fs/file?path=" + q(dot_path), "DELETE")
            raw(base, "/api/fs/file?path=" + q(big_path), "DELETE")
            time.sleep(8)   # the sweep after the deletes

        # ---- b10: what a settings answer and a redacted file never carry (2026-12-03) ---------
        if "b10" in legs:
            b10_comps = sorted({c for c, _ in B10_VALUES})

            def b10_stored():
                """The four values as the device holds them: the plain file is the witness."""
                sett = plain_doc()[0]["parts"]["settings"]
                return {(c, k): (sett.get(c) or {}).get("data", {}).get(k, "<absent>")
                        for c, k in B10_VALUES}

            def b10_put(comp, doc):
                return dut.api(f"/api/settings/{comp}", "PUT", doc, timeout=15)

            def b10_served(comp):
                """The settings answer as served (dut.settings() fills the hidden keys in)."""
                return {k: v for k, v in dut.get(f"/api/settings/{comp}").items()
                        if k not in ("degraded", "pending_reboot")}

            was = b10_stored()
            pend0 = {c: dut.get(f"/api/settings/{c}").get("pending_reboot") for c in b10_comps}
            run.check("b10_the_four_keys_are_stored", "<absent>" not in was.values(),
                      str([f"{c}.{k}" for (c, k), v in was.items() if v == "<absent>"]))
            try:
                bad = []
                for comp in b10_comps:
                    doc = b10_served(comp)
                    doc.update({k: v for (c, k), v in B10_VALUES.items() if c == comp})
                    code, r = b10_put(comp, doc)
                    if code != 200:
                        bad.append(f"{comp}: http {code} {str(r)[:80]}")
                now = b10_stored()
                run.check("b10_bench_values_stored", not bad and now == B10_VALUES,
                          " | ".join(bad) or str({f"{c}.{k}": v for (c, k), v in now.items()
                                                  if v != B10_VALUES[(c, k)]}))
                # the settings answers: every key still there, none with its value
                shown, leaked = [], []
                for comp in b10_comps:
                    code, body = raw(base, f"/api/settings/{comp}")
                    doc = json.loads(body) if code == 200 else {}
                    for (c, k), v in B10_VALUES.items():
                        if c != comp:
                            continue
                        hidden = None if isinstance(v, int) else ""
                        if k not in doc or doc[k] != hidden or type(doc[k]) is not type(hidden):
                            shown.append(f"{c}.{k} = {json.dumps(doc.get(k, '<absent>'))[:40]}")
                    leaked += [f"{comp}: {m}" for m in B10_MARKS if m in body]
                run.check("b10_settings_answers_hide_the_four", not shown, ", ".join(shown))
                run.check("b10_no_bench_value_in_a_settings_answer", not leaked, ", ".join(leaked))
                # a page that reads and saves without typing them again keeps them
                moved = []
                for comp in b10_comps:
                    code, r = b10_put(comp, b10_served(comp))
                    if code != 200 or not isinstance(r, dict) or r.get("changed") is not False:
                        moved.append(f"{comp}: http {code} {str(r)[:60]}")
                now = b10_stored()
                run.check("b10_served_document_sent_back_changes_nothing", not moved and now == B10_VALUES,
                          " | ".join(moved) or str({f"{c}.{k}": v for (c, k), v in now.items()
                                                    if v != B10_VALUES[(c, k)]}))
                # the redacted file: the keys are there, the values are not
                code, rtext = raw(base, "/api/backup?redact=1")
                red = (json.loads(rtext) if code == 200 else {}).get("parts", {}).get("settings", {})
                save("b10_redacted.json", rtext)
                rshown = []
                for (c, k), v in B10_VALUES.items():
                    data = (red.get(c) or {}).get("data", {})
                    hidden = None if isinstance(v, int) else ""
                    if k not in data or data[k] != hidden or type(data[k]) is not type(hidden):
                        rshown.append(f"{c}.{k} = {json.dumps(data.get(k, '<absent>'))[:40]}")
                run.check("b10_redacted_file_hides_the_four", code == 200 and not rshown, f"{code} " + ", ".join(rshown))
                run.check("b10_no_bench_value_in_the_redacted_file",
                          not [m for m in B10_MARKS if m in rtext], str([m for m in B10_MARKS if m in rtext]))
                # a key left out of a save takes its default: how a stored SIM PIN is removed
                doc = b10_served("espnetlink")
                doc.pop("sim_pin", None)
                code, r = b10_put("espnetlink", doc)
                now = b10_stored()
                run.check("b10_a_key_left_out_takes_its_default", code == 200
                          and now[("espnetlink", "sim_pin")] == ""
                          and now[("ble_manager", "passkey")] == B10_VALUES[("ble_manager", "passkey")],
                          f"{code} sim_pin={now[('espnetlink', 'sim_pin')]!r}")
            finally:
                # as found: a value goes back as itself, an empty one by leaving its key out
                # (a blank keeps what is stored, which would be the bench's value here)
                for comp in b10_comps:
                    doc = b10_served(comp)
                    for (c, k), v in was.items():
                        if c != comp:
                            continue
                        if v in ("", "<absent>"):
                            doc.pop(k, None)
                        else:
                            doc[k] = v
                    b10_put(comp, doc)
                now = b10_stored()
                run.check("b10_the_four_as_found", now == was,
                          str([f"{c}.{k}" for (c, k), v in now.items() if v != was[(c, k)]]))
                pend1 = {c: dut.get(f"/api/settings/{c}").get("pending_reboot") for c in b10_comps}
                run.check("b10_nothing_left_pending", pend1 == pend0, f"{pend0} -> {pend1}")

        # ---- b9: the factory reset (the full wipe since 2026-10-26) and its undo (#987) ------
        if "b9" in legs:
            q9 = urllib.parse.quote
            code, r = dut.api("/api/backup/copies/refresh", "POST", {}, timeout=60)
            run.check("b9_copy_fresh_before_the_reset", code == 200 and "internal" in (r.get("written") or []),
                      f"{code} {r}")
            s_pre = status()
            run.check("b9_not_held_before", s_pre["copies"]["internal"].get("held") is False)
            card = bool(s_pre["copies"]["sd"].get("card")) and bool(s_pre["copies"]["sd"].get("present"))
            key_created = (s_pre.get("key") or {}).get("created")
            run.metric("b9_card_in", 1 if card else 0)
            # markers: the one on /data must go with the reset, the one on /sd must stay
            marker_data = "/data/bench_factory_marker.txt"
            marker_sd = "/sd/bench_factory_marker.txt"
            code, t = raw(base, "/api/fs/upload?path=" + q9(marker_data), "POST",
                          b"gone after the factory reset\n", "application/octet-stream")
            run.check("b9_marker_written_on_data", code == 200, f"{code} {t[:80]}")
            if card:
                code, t = raw(base, "/api/fs/upload?path=" + q9(marker_sd), "POST",
                              b"kept across the factory reset\n", "application/octet-stream")
                run.check("b9_marker_written_on_sd", code == 200, f"{code} {t[:80]}")
            vehicles_pre = (dut.get("/api/autopid/vehicles") or {}).get("vehicles") or []
            run.metric("b9_vehicles_before_the_reset", len(vehicles_pre))
            code, _ = raw(base, "/api/restart/report")
            report_pre = code == 200
            time.sleep(8)   # the sweep the uploads trigger (the markers belong to no part)
            code, r = dut.api("/api/settings/factory_reset", "POST", {"confirm": "factory-reset"}, timeout=60)
            run.check("b9_factory_reset_accepted", code == 200, f"{code} {r}")
            dut.restarts += 1
            if a.join_ap:
                # the Pi joins WiCAN_<id> once it appears (the script waits up to 150 s), the
                # factory AP password; --reset-dut is the forward to 192.168.0.10 through the Pi
                ap_join = subprocess.Popen(
                    ["ssh", "-o", "BatchMode=yes", a.pi,
                     f"bash ~/wican/tools/testbench/pi/dut_ap_join.sh up WiCAN_{info.get('device_id')} "
                     f"'@meatpi#' {a.join_ifname}"])
            # the DUT comes back with the defaults on its own AP (the bench DUT's USB link to the
            # Pi answers for the first half minute only: the default hands the port to the
            # ESPNetLink dongle); the hold is decided 20 s in
            dut2 = pcbench.Dut(a.reset_dut, own_tags=OWN_TAGS, tasks=("cb_copies",))
            deadline = time.time() + 180
            up = False
            while time.time() < deadline:
                try:
                    if dut2.get("/api/info").get("device_id") == info.get("device_id"):
                        up = True
                        break
                except Exception:
                    pass
                time.sleep(3)
            run.check("b9_dut_back_after_the_reset", up)
            if not up:
                raise pcbench.Bench(f"the DUT did not answer at {a.reset_dut} after the factory reset")
            time.sleep(30)
            s9 = dut2.get("/api/backup/status")
            save("b9_status_after_reset.json", json.dumps(s9, indent=1))
            run.check("b9_settings_are_defaults", dut2.settings("wifi_manager").get("sta_ssid", "") == "")
            code, t = raw(dut2.base, "/api/fs/download?path=" + q9(marker_data))
            run.check("b9_data_marker_gone", code == 404, f"{code} {t[:80]}")
            vehicles9 = (dut2.get("/api/autopid/vehicles") or {}).get("vehicles")
            run.check("b9_vehicles_gone", vehicles9 == [], str(vehicles9)[:120])
            run.check("b9_internal_copy_fresh_not_held", s9["copies"]["internal"].get("held") is False,
                      str(s9["copies"]["internal"]))
            if card:
                code, t = raw(dut2.base, "/api/fs/download?path=" + q9(marker_sd))
                run.check("b9_sd_marker_kept", code == 200 and "kept" in t, f"{code} {t[:80]}")
                run.check("b9_sd_copy_held_after_the_reset", s9["copies"]["sd"].get("held") is True,
                          str(s9["copies"]["sd"]))
            key9 = (s9.get("key") or {}).get("created")
            run.check("b9_backup_key_kept", key9 == key_created, f"{key_created} -> {key9}")
            code, _ = raw(dut2.base, "/api/restart/report")
            run.check("b9_crash_report_as_before", (code == 200) == report_pre, f"before {report_pre}, after {code}")
            f9 = dut2.get("/api/faults")
            run.check("b9_no_fault_latched", (f9 or {}).get("faults") == [], str(f9)[:160])
            # the undo: every part from the SD copy (the flash copy is a fresh one now);
            # without a card the as-found document's five parts
            if card:
                code, man = dut2.api("/api/backup/copies/sd", timeout=60)
                run.check("b9_sd_copy_staged_with_its_settings", code == 200 and isinstance(man, dict)
                          and "settings" in man.get("parts", {}) and not man.get("refused"), f"{code} {str(man)[:200]}")
            else:
                code, t = raw(dut2.base, "/api/backup/inspect?name=b0_as_found_plain.json", "POST",
                              open(os.path.join(logdir, "b0_as_found_plain.json"), "rb").read())
                man = json.loads(t) if code == 200 else {}
                run.check("b9_as_found_document_staged", code == 200 and "settings" in man.get("parts", {})
                          and not man.get("refused"), f"{code} {t[:200]}")
            include = list(man.get("parts", {})) if isinstance(man, dict) and man.get("parts") else ["settings"]
            b1 = dut2.boot_count()
            code, r = dut2.api("/api/backup/restore", "POST",
                               {"include": include, "keep_identity": True, "keep_vpn_keys": False}, timeout=120)
            run.check("b9_restore_accepted", code == 200 and isinstance(r, dict)
                      and r.get("reboot") is True, f"{code} {str(r)[:200]}")
            # the restored settings bring the station network back: the bench network, the tunnel
            wait_boot(dut, b1)
            ap_leave()   # the DUT's AP is gone with the restore; the Pi's profile goes too
            time.sleep(4)
            doc9, _ = plain_doc()
            for name in (FILE_PARTS if card else ["settings"]):
                ok = part_equal(name, doc9["parts"].get(name), ref["parts"].get(name))
                run.check(f"b9_{name}_back_as_before_the_reset", ok,
                          "" if ok else part_diff(name, doc9["parts"].get(name), ref["parts"].get(name)))
            time.sleep(25)
            run.check("b9_hold_released_after_the_restore",
                      status()["copies"]["sd" if card else "internal"].get("held") is False)
            if card:
                raw(base, "/api/fs/file?path=" + q9(marker_sd), "DELETE")

        # ---- close ----------------------------------------------------------------------------
        if found.get("auto_copy") is not None and \
                dut.settings("config_backup").get("auto_copy") != found["auto_copy"]:
            dut.restart({"config_backup": {"auto_copy": found["auto_copy"]}})
        if dut.settings(MUTATED[0]).get(MUTATED[1]) == MUTATED_VALUE:
            dut.restart({MUTATED[0]: {MUTATED[1]: found["settings"].get(MUTATED[1], "")}})
        dut.reset_check(run, st0)
        dut.passing_checks(run)
        exit_code = run.verdict("legs: " + " ".join(legs) if only else "")
    except pcbench.Bench as e:
        print("BENCH:", e, flush=True)
        exit_code = 2
    finally:
        try:
            ap_leave()
        except (OSError, subprocess.SubprocessError):
            pass
        if tunnel is not None:
            tunnel.terminate()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
