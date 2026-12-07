#!/usr/bin/env python3
"""Signed firmware and developer mode -> FW SIGN PASS.

Item D1 of the EU cybersecurity list (2026-12-04). A firmware that names a
signing key (main/main_fw_keys.c) takes an update only when the file carries
a signature of that key: the ESP-IDF Secure Boot v2 signature sector behind
the image, judged by ota_manager after the whole file is in the inactive
slot and before anything is activated. The owner's developer mode (the
fw_update setting `developer_mode`) lets an UPLOADED file through without
one; an update from the release list needs the signature whatever that
switch says. A firmware that names no key checks nothing, as before.

Since 2026-12-08 every build names the release key (main/main_fw_keys.c),
so the plain build checks too. The release key signs releases and nothing
of a bench: the unit under test is a build that trusts the bench PC's own
key as well (`.\\build.ps1 -BenchKey` into build_signed\\, tools/fw_sign.py
bench-key). The bench puts that build on the unit as the owner would put a
build MeatPi did not sign (developer mode on), runs the legs and puts the
plain build back, signed with the bench key. Every file it sends is made
here from the two builds: signed with the bench key, signed with a key made
for this run and deleted with it, with a byte changed, with the sector cut
off. The one file of the release key is the one tools/release_sign.py made
beside the plain build (leg r3; without it the leg is not run).

Rig (TESTING.md): the DUT on the bench AP reached over HTTP through an ssh
tunnel (--dut localhost:18081, test.ps1 opens it), its serial console
(--console COMn: what the firmware says about an update is said before the
restart, and the log ring over HTTP does not keep it across one), rpi001
serving a release list and the images over HTTPS with the bench CA
(actors/fw_server.py as a transient unit on --port 8446; https only, the
firmware asks nothing over plain http).
No PSU, no PCAN.

Legs:
  p   as found: a plain build, which names the release key (`signing` true
      in GET /api/ota/status); the files made and read back
  u   the build with the bench key arrives with developer mode on (switched
      on when it was off) and its console names the key as a bench key (W);
      with developer mode off again it says `unsigned_ok` false and the
      console says the rule
  s   developer mode off, every one of these is 403 with its own sentence
      and `signature` member, the status keeps what the session found, a W
      line says so:
      s1 a file without a signature, s2 the same through the page's form
      (multipart), s3 a file signed with another key, s4 a signed file with
      a byte of the image changed, s5 a signed file with a byte of the
      signature changed (the block's CRC made right again), s6 a signed
      file with its sector cut off, s7 a file without a signature on the
      legacy route /upload/ota.bin; s8 none of them restarted the unit, and
      after a restart it runs from the slot it ran from; s9 the signed file
      is taken (200), the unit restarts into the other slot, and the
      console says which key and how long the check took
  m   developer mode ON, the release list: d1 the state and the console say
      that it is on; m1 the list offers an image without a signature: the
      job fails `bad_signature`, m2 one signed with another key: the same,
      with its own sentence; m3 after a restart the unit still runs what it
      ran; m4 the list offers the signed image: installed, the unit comes
      back on it; the writer task's stack headroom with the RSA check on it
  d   developer mode ON, an upload: d3 a file whose image bytes are damaged
      is still refused (the image's own check, 400): developer mode waives
      the signature, not the image. ESP-IDF writes two E lines of its own
      for such an image (esp_image, esp_ota_ops): the leg expects exactly
      those two; d2 a file without a signature is taken and a W line names it
  close: the cert set deleted, the server stopped, the plain build back as
      a SIGNED upload with developer mode off (the build with the bench key
      checks it), then:
  r   the plain build with developer mode off, what a released firmware
      takes: r1 a file without a signature and r2 the plain build signed
      with the BENCH key are 403 (`none`, `unknown_key`); r3 the file
      signed with the release key is taken
      then the settings as found (developer mode as it was); no reset of
      its own beyond the planned restarts, no crash line and no E line on
      the console over the whole run (d3's two aside), the internal heap's
      floor

If the bench dies with the bench-key build on the unit: `--restore-only`
with the same --logdir signs the plain build and puts it back, then the
settings. No released firmware trusts the bench key.

  python tools/testbench/system/fw_sign_bench.py --dut localhost:18081
      --dut-ip 10.42.1.41 --pi rpi001 --console COM7
      --image-plain build\\...bin --image-signed build_signed\\...bin
      [--pi-ip 10.42.1.1] [--port 8446] [--logdir DIR]
      [--restore-only]

Prints `FW SIGN PASS`.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import fw_image  # noqa: E402
import fw_sign  # noqa: E402
import pcbench  # noqa: E402
import release_sign  # noqa: E402
from bench_console import CRASH, ELINE, Console  # noqa: E402
from ssh_channel import SshChannel  # noqa: E402

OWN_TAGS = ("fw_update", "ota_manager", "http_client_manager", "api_http", "main_fw_keys")
VER_B = "6.1.0-alfa.90"
PI_ROOT = "/home/meatpi/wican-http/fw"
SHIPPED_BASE = "https://raw.githubusercontent.com/meatpiHQ/meatpi-devices/main/"
SETTINGS_KEYS = ("enabled", "channel", "check_interval_h", "base_url", "cert_set", "developer_mode")
SECTOR = fw_sign.SECTOR
WHY = {"none": "this firmware is not signed", "unknown_key": "this firmware is not signed by MeatPi",
       "damaged": "this firmware's signature is not valid"}
MS = re.compile(r"(\d+) ms\)")


def raw(base, path, method="GET", data=None, ctype="application/octet-stream", timeout=300):
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError) as e:
        return 0, str(e)


def multipart(field, filename, data):
    boundary = "----wicanbench" + uuid.uuid4().hex
    body = (("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
             "Content-Type: application/octet-stream\r\n\r\n") % (boundary, field, filename)).encode()
    body += data + ("\r\n--%s--\r\n" % boundary).encode()
    return body, "multipart/form-data; boundary=" + boundary


def jdoc(text):
    try:
        d = json.loads(text)
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def read(path):
    with open(path, "rb") as f:
        return f.read()


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return path


def sign(key, src, dst):
    """tools/fw_sign.py's own signing, which reads the result back."""
    try:
        return fw_sign.sign(key, src, dst)
    except SystemExit as e:
        raise pcbench.Bench("signing %s: %s" % (os.path.basename(src), e))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dut", default="localhost:18081", help="host:port of the DUT's API (a tunnel)")
    ap.add_argument("--dut-ip", required=True, help="the unit's address as the Pi reaches it")
    ap.add_argument("--pi", default="rpi001")
    ap.add_argument("--pi-ip", default="10.42.1.1", help="the Pi as the DUT reaches it")
    ap.add_argument("--port", type=int, default=8446)
    ap.add_argument("--tls-dir", default="/home/meatpi/wican-tls-fwbench")
    ap.add_argument("--console", default="", help="the unit's serial console (COMn); not needed for --restore-only")
    ap.add_argument("--image-plain", required=True, help="the plain build (build\\...)")
    ap.add_argument("--image-signed", required=True, help="the build that trusts the bench key (build_signed\\...)")
    ap.add_argument("--logdir", default="")
    ap.add_argument("--restore-only", action="store_true")
    a = ap.parse_args()
    if not a.restore_only and not a.console:
        ap.error("--console COMn is needed: the bench reads what the firmware says about each update there")

    logdir = a.logdir or os.path.join(HERE, "..", "..", "..", "test-reports", "logs", time.strftime("fw_sign_%Y%m%d_%H%M"))
    os.makedirs(logdir, exist_ok=True)
    found_file = os.path.join(logdir, "as_found_fw_update.json")
    run = pcbench.Run("FW SIGN")
    dut = pcbench.Dut(a.dut, own_tags=OWN_TAGS, tasks=("fw_update",))
    base = dut.base
    pi = SshChannel(a.pi)
    scheme = "https"
    base_url = "%s://%s:%d/" % (scheme, a.pi_ip, a.port)
    tmp = tempfile.mkdtemp(prefix="fwsign_")
    con = None

    def pi_run(cmd, timeout=60):
        return pi.run(cmd, timeout=timeout)

    def scp(local, remote):
        subprocess.run(["scp", "-q", "-o", "BatchMode=yes", local, "%s:%s" % (a.pi, remote)], check=True, timeout=600)

    def save(name, text):
        with open(os.path.join(logdir, name), "w", encoding="utf-8") as f:
            f.write(text)

    def ota():
        code, o = dut.api("/api/ota/status")
        return o if code == 200 and isinstance(o, dict) else {}

    def brief(o):
        return json.dumps({k: o.get(k) for k in ("state", "error", "signing", "unsigned_ok", "signature")})

    def info():
        return dut.get("/api/info")

    def said(m, needle, level=""):
        """the console's lines since mark @m that hold @needle (and are of @level, 'W' or 'I')"""
        time.sleep(0.5)                      # a line can be a moment behind the answer
        return [ln for ln in con.since(m) if needle in ln and (not level or re.search(r"(^|\s)%s \(\d+\) " % level, ln))]

    def wait_boot(b0, limit=180):
        t0 = time.time()
        time.sleep(3)
        while time.time() - t0 < limit:
            b = dut.boot_count()
            if b is not None and b != b0:
                dut.restarts += 1
                time.sleep(6)
                return
            time.sleep(1)
        raise pcbench.Bench("the DUT did not come back within %d s" % limit + pcbench.GONE_HINT)

    def upload(data, query=""):
        return raw(base, "/api/ota/upload" + query, "POST", data)

    def taken(data, what):
        """an upload that must be taken: the answer, then the restart"""
        dut.sweep()
        b0 = dut.boot_count()
        code, txt = upload(data)
        if code != 200 or jdoc(txt).get("ok") is not True:
            raise pcbench.Bench("%s was not taken: HTTP %s %s" % (what, code, txt[:200]))
        wait_boot(b0)
        return jdoc(txt)

    # ---- the files ------------------------------------------------------------------------
    files = {}

    def make_files():
        """Everything the legs send, from the two builds. The key made here
        signs two files and is deleted with the folder."""
        bench_key = fw_sign.bench_key_path()
        if not os.path.isfile(bench_key):
            raise pcbench.Bench("no bench key on this PC (python tools\\fw_sign.py bench-key, then .\\build.ps1 -BenchKey)")
        for kind, path in (("plain", a.image_plain), ("signed build", a.image_signed)):
            if not path or not os.path.isfile(path):
                raise pcbench.Bench("no %s image at %r" % (kind, path))
        p_data, k_data = read(a.image_plain), read(a.image_signed)
        digest = fw_sign.key_digest(bench_key)
        marks = sorted({m.group(1).decode().lower() for m in fw_sign.MARK.finditer(k_data)})
        if marks != [digest]:
            raise pcbench.Bench("the build in %s does not trust this PC's bench key (it names %s): .\\build.ps1 -BenchKey"
                                % (os.path.dirname(a.image_signed), marks or "no bench key"))
        if fw_sign.MARK.search(p_data):
            raise pcbench.Bench("the plain build names a bench key: it is no plain build")
        other_key = os.path.join(tmp, "other_key.pem")
        fw_sign.espsecure("generate_signing_key", "--version", "2", "--scheme", "rsa3072", other_key)
        k = write(os.path.join(tmp, "k.bin"), k_data)
        p = write(os.path.join(tmp, "p.bin"), p_data)
        sign(bench_key, k, os.path.join(tmp, "k_signed.bin"))
        sign(bench_key, p, os.path.join(tmp, "p_signed.bin"))
        other = sign(other_key, k, os.path.join(tmp, "k_other.bin"))
        b = write(os.path.join(tmp, "b.bin"), fw_image.patch(k_data, version=VER_B))
        if not fw_image.verify(read(b)):
            raise pcbench.Bench("the patched image does not verify")
        sign(bench_key, b, os.path.join(tmp, "b_signed.bin"))
        sign(other_key, b, os.path.join(tmp, "b_other.bin"))
        os.remove(other_key)                 # it signs nothing after this
        ks = read(os.path.join(tmp, "k_signed.bin"))
        # a byte of the image changed, far behind the head: the digest in the block is another's
        changed = bytearray(ks)
        changed[len(k_data) // 2] ^= 0x01
        # a byte of the signature changed and the block's CRC made right again: only the RSA check can tell
        sigbyte = bytearray(ks)
        blk = len(ks) - SECTOR
        sigbyte[blk + 812 + 100] ^= 0x01
        struct.pack_into("<I", sigbyte, blk + 1196, zlib.crc32(bytes(sigbyte[blk:blk + 1196])) & 0xFFFFFFFF)
        files.update({
            "p": p_data,
            "k": k_data, "k_signed": ks, "k_other": read(os.path.join(tmp, "k_other.bin")),
            "k_changed": bytes(changed), "k_sigbyte": bytes(sigbyte), "k_cut": ks[:-SECTOR],
            "p_signed": read(os.path.join(tmp, "p_signed.bin")),
            "b": read(b), "b_signed": read(os.path.join(tmp, "b_signed.bin")),
            "b_other": read(os.path.join(tmp, "b_other.bin")),
        })
        # the tool's own reading of each file is what the unit must agree with
        reads = {n: ("trusted" if fw_sign.signed_by(d, [digest]) else
                     "unknown_key" if fw_sign.signed_by(d, [other]) else
                     "damaged" if fw_sign.blocks_of(d) else "none") for n, d in files.items()}
        return digest, reads

    # ---- the release list -----------------------------------------------------------------
    layout_md5 = [""]
    version0 = [""]

    def release(name, version, fw_version, channel="alfa"):
        data = files[name]
        fn = "wican-fw_obd_pro_sign_%s.bin" % name
        return {"version": version, "fw_version": fw_version, "tag": "v%sp" % version, "channel": channel,
                "date": "2026-12-04", "summary": "Bench release %s (%s)." % (version, name),
                "notes": "wican_pro/firmware/notes/%s.md" % version,
                "image": {"url": "%s://%s:%d/dl/%s" % (scheme, a.pi_ip, a.port, fn), "size": len(data),
                          "sha256": hashlib.sha256(data).hexdigest(), "project_name": "wican-fw_obd_pro"},
                "layout": {"md5": layout_md5[0], "table": "wican_pro/firmware/layouts/x.csv"}, "yanked": False}

    def publish(releases):
        doc = {"schema": 1, "device_type": "wican_pro", "model": "WiCAN PRO", "project_name": "wican-fw_obd_pro",
               "source_repo": "meatpiHQ/wican-fw", "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "channels": {"stable": {"latest": None}, "beta": {"latest": None}, "alfa": {"latest": None}},
               "releases": releases}
        mpath = os.path.join(tmp, "manifest.json")
        with open(mpath, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1)
        for r in releases:
            npath = os.path.join(tmp, "%s.md" % r["version"])
            with open(npath, "w", encoding="utf-8") as f:
                f.write("# WiCAN PRO %s\n\n## New features\n- The bench release %s.\n" % (r["version"], r["version"]))
            scp(npath, "%s/wican_pro/firmware/notes/%s.md" % (PI_ROOT, r["version"]))
        scp(mpath, "%s/wican_pro/firmware/manifest.json" % PI_ROOT)
        save("manifest_%s.json" % time.strftime("%H%M%S"), json.dumps(doc, indent=1))
        pi_run("curl -sk -m 5 -X POST '%s://127.0.0.1:%d/__reset'" % (scheme, a.port))

    def fwu():
        return dut.get("/api/fw_update")

    def check(wait=60):
        n0 = (fwu().get("last_check") or {}).get("count", 0)
        code, r = dut.api("/api/fw_update/check", "POST", {})
        if code not in (200, 202):
            raise pcbench.Bench("POST check: %s %s" % (code, r))
        end = time.time() + wait
        while time.time() < end:
            st = fwu()
            if (st.get("last_check") or {}).get("count", 0) > n0 and not (st.get("job") or {}).get("active"):
                return st
            time.sleep(1)
        raise pcbench.Bench("the check did not finish within %d s" % wait)

    def offered(name, what):
        """the list with one newer release: the unit must offer it"""
        publish([release(name, VER_B, VER_B), release("k", version0[0], version0[0], "stable")])
        st = check()
        self = st["targets"]["self"]
        if self.get("installable") is not True or (self.get("target") or {}).get("version") != VER_B:
            raise pcbench.Bench("%s: the unit does not offer %s: %s" % (what, VER_B, json.dumps(self)[:300]))

    def install(limit=420):
        """POST install and the job to its end: (accepted, the last job seen, the session's
        status, the states seen, restarted). The end is a job that failed, or the restart."""
        b0 = dut.boot_count()
        code, r = dut.api("/api/fw_update/install", "POST", {"target": "self"}, timeout=30)
        if code != 202:
            return False, {"http": code, "said": str(r)[:200]}, {}, [], False
        saw, job, restarted = [], {}, False
        end = time.time() + limit
        while time.time() < end:
            c, st = dut.api("/api/fw_update", timeout=6)
            j = (st.get("job") or {}) if c == 200 and isinstance(st, dict) else {}
            s = j.get("state")
            if s and (not saw or saw[-1] != s):
                saw.append(s)
            if s:
                job = j
            if s == "failed" and j.get("error"):
                break
            b = dut.boot_count()
            if b is not None and b != b0:
                restarted = True
                dut.restarts += 1
                time.sleep(6)
                break
            time.sleep(2)
        o = {}
        if not restarted:
            for _ in range(10):              # the session's own status a moment behind the job
                o = ota()
                if o.get("state") == "failed":
                    break
                time.sleep(0.5)
        return True, job, o, saw, restarted

    # ---- the way back ---------------------------------------------------------------------
    def shipped(found):
        """the settings to put back: as found, or the shipped ones when what was found is a
        dead run's (the bench's server). Developer mode goes back as found: a bench unit
        runs with it on, since every build names the release key (2026-12-08)"""
        if not isinstance(found, dict):
            found = {}
        if str(found.get("base_url", "")).startswith(base_url) or found.get("cert_set") == "fwsign":
            print("WARN: the unit carries a previous run's settings: the shipped values go back", flush=True)
            found = dict(found, channel="stable", cert_set="", base_url=SHIPPED_BASE)
        return {k: found[k] for k in SETTINGS_KEYS if k in found}

    def runs(data):
        """the unit runs this image (the ELF id of its descriptor)"""
        return dut.get("/api/restart/history").get("elf_sha") == fw_image.elf_id(data)

    rel = []                                 # the release key's own leg ran

    def release_legs():
        """the plain build with developer mode off: what a released firmware takes"""
        print("== r the plain build, developer mode off: the release key alone", flush=True)
        o = ota()
        run.check("r0_the_plain_build_takes_signed_firmware_only", runs(files["p"]) and o.get("signing") is True
                  and o.get("unsigned_ok") is False, brief(o))
        refused("r1", "no_signature", files["p"], "none")
        refused("r2", "the_bench_keys_signature", files["p_signed"], "unknown_key")
        path, state = release_sign.signed_copy(a.image_plain, release_sign.pinned_digest())
        if state != "signed":
            print("NOTE: no file of this build signed with the release key (python tools\\release_sign.py, "
                  "the YubiKey plugged in): r3 is not run", flush=True)
            return
        m = con.mark()
        taken(read(path), "the plain build signed with the release key")
        valid = said(m, "image signature valid")
        run.check("r3_the_file_signed_with_the_release_key_is_taken", runs(files["p"]) and len(valid) == 1, str(valid[:1]))
        rel.append(True)

    def way_back(found, legs=None):
        """the plain build back as a signed upload (developer mode off: the build with the
        bench key takes it for the bench key's signature), then the settings as found"""
        now = dut.settings("fw_update")
        want = shipped(found)
        first = dict(want, developer_mode=False) if "developer_mode" in want else want
        if any(now.get(k) != v for k, v in first.items()):
            dut.restart({"fw_update": first})
        dut.api("/api/certs?set=fwsign", "DELETE")
        if not runs(files["p"]):
            taken(files["p_signed"], "the plain build, signed")
        if legs:
            legs()
        if want.get("developer_mode") is True:
            dut.restart({"fw_update": {"developer_mode": True}})
        return ota()

    found = None
    st0 = None
    exit_code = 1
    server_up = False
    left = False                             # the unit has left its as-found state
    try:
        # ---- p: as found ---------------------------------------------------------------------
        print("== p as found, the files", flush=True)
        state = None
        for _ in range(20):                  # the caller's tunnel may not stand yet
            state = ota()
            if state:
                break
            time.sleep(2)
        if not state:
            raise pcbench.Bench("no unit at %s" % a.dut)
        digest, reads = make_files()
        print("bench key %s...; the files: %s" % (digest[:16], json.dumps({n: [len(d), reads[n]] for n, d in files.items()})),
              flush=True)

        if a.restore_only:
            kept = None
            if os.path.isfile(found_file):
                with open(found_file, encoding="utf-8") as f:
                    kept = json.load(f)
            kept = kept if kept is not None else dut.settings("fw_update")
            way_back(kept)
            pi_run("sudo -n systemctl stop fw_bench 2>/dev/null; true")
            ok = runs(files["p"]) and dut.settings("fw_update").get("developer_mode") == shipped(kept).get("developer_mode")
            print("FW SIGN RESTORE " + ("DONE" if ok else "FAILED"))
            sys.exit(0 if ok else 1)         # through the finally: the server, the folder with the files

        if not run.check("p_as_found_a_plain_build_that_names_the_release_key",
                         state.get("signing") is True and runs(files["p"]), brief(state)):
            raise pcbench.Bench("the unit is not as this bench needs it: the plain build of this tree "
                                "(a firmware that names no key says `signing` false; a run that died: --restore-only)")
        want = {"p": "none",
                "k": "none", "k_signed": "trusted", "k_other": "unknown_key", "k_changed": "damaged", "k_sigbyte": "damaged",
                "p_signed": "trusted", "b": "none", "b_signed": "trusted", "b_other": "unknown_key"}
        run.check("p_the_tool_reads_each_file_as_made", all(reads[n] == w for n, w in want.items())
                  and reads["k_cut"] in ("none", "damaged"), json.dumps(reads))
        con = Console(a.console, os.path.join(logdir, "console_fw_sign.log"), who="fw_sign_bench")
        m_run = con.mark()
        dut.as_found()
        st0 = dut.get("/api/status")
        inf0 = info()
        version0[0] = inf0.get("fw_version")
        layout_md5[0] = inf0.get("layout_md5", "")
        found = dut.settings("fw_update")
        if not os.path.isfile(found_file):
            save("as_found_fw_update.json", json.dumps(found))
        run.metric("developer_mode_as_found", found.get("developer_mode"))
        k_info = fw_image.info(files["k"])
        run.metric("image_b", len(files["k"]))
        run.metric("image_signed_file_b", len(files["k_signed"]))
        print("dut: %s, partition %s, boot_count %s" % (version0[0], inf0.get("partition"), st0.get("boot_count")), flush=True)
        code, sl = dut.api("/api/security/log?limit=1", timeout=15)
        sl0 = sl.get("next_seq", 0) if code == 200 and isinstance(sl, dict) else None   # None: no such log

        # ---- u: the build with the bench key arrives -------------------------------------------
        # the plain build knows the release key alone, so the owner's way in is developer mode
        print("== u the build with the bench key arrives (developer mode on: MeatPi did not sign it)", flush=True)
        left = True
        if found.get("developer_mode") is not True:
            dut.restart({"fw_update": {"developer_mode": True}})
            time.sleep(4)
        m = con.mark()
        taken(files["k"], "the build with the bench key, with developer mode on")
        o = ota()
        named = said(m, "BENCH signing key", "W")
        run.check("u_the_plain_build_takes_it_with_developer_mode_on", runs(files["k"]) and o.get("signing") is True
                  and o.get("unsigned_ok") is True, brief(o))
        run.check("u_the_console_names_the_bench_key", len(named) == 1 and digest[:16] in named[0], " | ".join(named)[:300])
        m = con.mark()
        dut.restart({"fw_update": {"developer_mode": False}})
        time.sleep(6)
        o = ota()
        req = said(m, "image signature: required")
        run.check("u_it_needs_a_signature_now_and_the_console_says_the_rule", o.get("signing") is True
                  and o.get("unsigned_ok") is False and o.get("signature") == "unchecked" and len(req) == 1,
                  "%s; %s" % (brief(o), req[:1]))
        run.check("u_same_version_another_slot", info().get("fw_version") == k_info["version"]
                  and info().get("partition") != inf0.get("partition"),
                  "%s on %s" % (info().get("fw_version"), info().get("partition")))

        # ---- s: developer mode off ------------------------------------------------------------
        print("== s developer mode off: what is refused", flush=True)
        part_s = info().get("partition")
        b_s = dut.boot_count()

        def refused(tag, what, data, sig, path="/api/ota/upload", ctype="application/octet-stream"):
            t0 = time.time()
            m = con.mark()
            code, txt = raw(base, path, "POST", data, ctype)
            d = jdoc(txt)
            o = ota()
            w = said(m, "update refused:", "W")
            # the route aborts the session after its answer (the state is idle again, as after
            # every refused upload); what the session found stays in `signature`
            ok = (code == 403 and d.get("error") == WHY[sig] and d.get("signature") == sig
                  and o.get("state") in ("idle", "failed") and o.get("signature") == sig and len(w) == 1
                  and "(signature %s)" % sig in w[0])
            run.check("%s_%s_403_%s" % (tag, what, sig), ok,
                      "HTTP %s %s; status %s; console %s; %.0f s" % (code, txt[:120], brief(o), w[:2], time.time() - t0))

        refused("s1", "no_signature", files["k"], "none")
        body, ctype = multipart("firmware", "wican-fw_obd_pro.bin", files["k"])
        refused("s2", "no_signature_through_the_form", body, "none", ctype=ctype)
        refused("s3", "another_key", files["k_other"], "unknown_key")
        refused("s4", "a_byte_of_the_image_changed", files["k_changed"], "damaged")
        refused("s5", "a_byte_of_the_signature_changed", files["k_sigbyte"], "damaged")
        refused("s6", "the_sector_cut_off", files["k_cut"], reads["k_cut"])
        body, ctype = multipart("ota_file", "wican-fw_obd_pro.bin", files["k"])
        refused("s7", "no_signature_on_the_legacy_route", body, "none", path="/upload/ota.bin", ctype=ctype)
        run.check("s8_no_restart_by_any_of_them", dut.boot_count() == b_s, "%s -> %s" % (b_s, dut.boot_count()))
        dut.restart()
        time.sleep(4)
        run.check("s8_after_a_restart_the_unit_runs_from_the_slot_it_ran_from", info().get("partition") == part_s,
                  "%s, before %s" % (info().get("partition"), part_s))

        m = con.mark()
        taken(files["k_signed"], "the signed file")
        valid = said(m, "image signature valid")
        run.check("s9_the_signed_file_is_taken_into_the_other_slot", info().get("partition") != part_s and len(valid) == 1,
                  "%s; %s" % (info().get("partition"), valid[:1]))
        if valid and MS.search(valid[0]):
            run.metric("s9_signature_check_ms", int(MS.search(valid[0]).group(1)), "ms")

        # ---- m: developer mode on, the release list -------------------------------------------
        print("== m developer mode ON: the release list still needs the signature", flush=True)
        pi_run("mkdir -p %s/wican_pro/firmware/notes" % PI_ROOT)
        tls_dir = a.tls_dir
        rc, _ = pi_run("test -d %s" % a.tls_dir)
        if rc != 0:
            tls_dir = "/home/meatpi/wican-tls"
        scp(os.path.join(HERE, "..", "actors", "fw_server.py"), "/tmp/fw_server.py")
        for name in ("b", "b_other", "b_signed"):
            scp(write(os.path.join(tmp, "up_%s.bin" % name), files[name]),
                "%s/wican-fw_obd_pro_sign_%s.bin" % (PI_ROOT, name))
        pi_run("sudo -n systemctl stop fw_bench 2>/dev/null; sudo -n systemd-run --unit=fw_bench --collect -p User=meatpi "
               "-p WorkingDirectory=/home/meatpi python3 -u /tmp/fw_server.py --root %s --port %d --tls-dir %s"
               % (PI_ROOT, a.port, tls_dir))
        time.sleep(2)
        rc, out = pi_run("curl -sk -m 5 '%s://127.0.0.1:%d/__dump' | head -c 80" % (scheme, a.port))
        server_up = rc == 0 and "requests" in out
        if not server_up:
            raise pcbench.Bench("the release server did not come up on the Pi (journalctl -u fw_bench)")
        rc, ca = pi_run("cat /home/meatpi/wican-tls/ca.pem")
        code, r = raw(base, "/api/certs/upload?set=fwsign&type=ca", "POST", ca.encode(), "application/x-pem-file", 30)
        if code != 200:
            raise pcbench.Bench("the bench CA was not taken: %s %s" % (code, r[:120]))
        m = con.mark()
        dut.restart({"fw_update": {"enabled": True, "channel": "alfa", "check_interval_h": 24, "base_url": base_url,
                                   "cert_set": "fwsign", "developer_mode": True}})
        time.sleep(6)
        o = ota()
        on = said(m, "developer mode is ON", "W")
        run.check("d1_developer_mode_on_the_state_and_the_console_say_so", o.get("signing") is True
                  and o.get("unsigned_ok") is True and len(on) >= 1, "%s; %s" % (brief(o), on[:2]))
        part_m, b_m = info().get("partition"), dut.boot_count()

        for tag, name, sig in (("m1", "b", "none"), ("m2", "b_other", "unknown_key")):
            offered(name, tag)
            m = con.mark()
            okd, job, o, saw, restarted = install()
            w = said(m, "update refused:", "W")
            run.check("%s_from_the_list_%s_fails_bad_signature" % (tag, sig),
                      okd and not restarted and job.get("state") == "failed" and job.get("error") == "bad_signature"
                      and job.get("detail") == WHY[sig] and o.get("state") == "failed" and o.get("signature") == sig
                      and len(w) == 1, "job %s; states %s; status %s; console %s"
                      % (json.dumps(job)[:200], saw, brief(o), w[:1]))
        run.check("m3_no_restart_by_either", dut.boot_count() == b_m, "%s -> %s" % (b_m, dut.boot_count()))
        dut.restart()
        time.sleep(4)
        run.check("m3_after_a_restart_the_unit_runs_what_it_ran", info().get("partition") == part_m
                  and info().get("fw_version") == k_info["version"], "%s on %s" % (info().get("fw_version"), info().get("partition")))

        offered("b_signed", "m4")
        dut.sweep()
        m = con.mark()
        okd, job, o, saw, restarted = install()
        valid = said(m, "image signature valid")
        head = said(m, "ota_writer done: stack headroom")
        run.check("m4_the_signed_release_is_installed", okd and restarted and info().get("fw_version") == VER_B
                  and len(valid) == 1, "job %s; states %s; %s; %s" % (json.dumps(job)[:160], saw, info().get("fw_version"), valid[:1]))
        if valid and MS.search(valid[0]):
            run.metric("m4_signature_check_ms", int(MS.search(valid[0]).group(1)), "ms")
        hb = int(re.search(r"stack headroom (\d+) B", head[-1]).group(1)) if head else None
        if hb is not None:
            run.metric("m4_ota_writer_stack_headroom_b", hb)
        run.check("m4_the_writer_task_keeps_%d_b_of_stack_with_the_check_on_it" % pcbench.STACK_FAIL_B,
                  hb is not None and hb >= pcbench.STACK_FAIL_B, "%s (%s)" % (hb, head[-1:] or "no headroom line on the console"))

        # ---- d: developer mode on, an upload ---------------------------------------------------
        print("== d developer mode ON: an upload", flush=True)
        m = con.mark()
        code, txt = upload(files["k_changed"])
        o = ota()
        time.sleep(1)
        # ESP-IDF's own two E lines for an image whose checksum is wrong (esp_ota_end(), in every
        # firmware and for every damaged upload): the one place where this run expects E lines,
        # these two and no other; the closing console check leaves exactly them out
        idf_e = [ln for ln in con.since(m) if ELINE.search(ln)]
        idf_ok = len(idf_e) == 2 and "esp_image:" in idf_e[0] and "esp_ota_ops:" in idf_e[1]
        run.check("d3_a_damaged_image_is_still_refused_by_the_image_check", code == 400 and "signature" not in jdoc(txt)
                  and o.get("state") in ("idle", "failed") and info().get("fw_version") == VER_B and idf_ok,
                  "HTTP %s %s; status %s; ESP-IDF's lines %s" % (code, txt[:120], brief(o), idf_e[:3]))
        m = con.mark()
        taken(files["k"], "the file without a signature (developer mode on)")
        named = said(m, "MeatPi did not sign", "W")
        run.check("d2_a_file_without_a_signature_is_taken_and_named", info().get("fw_version") == k_info["version"]
                  and len(named) == 1 and "(signature none)" in named[0], "%s; %s" % (info().get("fw_version"), named[:1]))

        # ---- l: what the security log has of all this (2026-12-04, item F1) -------------------
        if sl0 is not None:
            code, sl = dut.api("/api/security/log?class=change", timeout=15)
            told = {(e.get("event"), e.get("via"), e.get("detail")) for e in (sl.get("events") or [])
                    if e.get("seq", 0) >= sl0} if code == 200 and isinstance(sl, dict) else set()
            need = {("firmware_refused", "http", "signature none"), ("firmware_refused", "http", "signature unknown_key"),
                    ("firmware_refused", "http", "signature damaged"), ("firmware_refused", "device", "signature none"),
                    ("firmware_refused", "device", "signature unknown_key"), ("firmware_installed", "device", VER_B),
                    ("developer_mode", "device", "on at this start"),
                    ("firmware_installed", "http", "%.20s unsigned" % k_info["version"])}
            run.check("l1_the_security_log_has_every_refusal_with_its_verdict_developer_mode_and_the_unsigned_install",
                      need <= told, "missing %s" % sorted(need - told))

        # ---- close -----------------------------------------------------------------------------
        print("== close", flush=True)
        m = con.mark()
        o = way_back(found, release_legs)
        left = False
        now = dut.settings("fw_update")
        run.check("close_settings_as_found", now == found, "" if now == found else json.dumps(now)[:300])
        valid = said(m, "image signature valid")
        run.check("close_the_plain_build_went_back_as_a_signed_upload", len(valid) == 1 + len(rel) and runs(files["p"])
                  and o.get("signing") is True and o.get("unsigned_ok") is (found.get("developer_mode") is True)
                  and info().get("fw_version") == version0[0],
                  "%s; %s; %s" % (valid[:2], brief(o), info().get("fw_version")))
        st1 = dut.get("/api/status")
        if st1.get("boot_count", 0) < st0.get("boot_count", 0):
            # an update between two images whose external-RAM data differ in size starts the
            # restart history anew (testing/httpauth.md, 2026-12-04): the count is the restarts since
            run.check("no_unexpected_reset", st1.get("unexpected_resets") == 0 and st1.get("boot_count") <= dut.restarts,
                      "the restart history started anew at an update: boot_count %s for %d restarts, unexpected_resets %s"
                      % (st1.get("boot_count"), dut.restarts, st1.get("unexpected_resets")))
        else:
            dut.reset_check(run, st0)
        dut.passing_checks(run)
        run.check("close_no_latched_faults", dut.get("/api/status").get("health", {}).get("faults", 0) == 0)
        time.sleep(2)
        lines = con.since(m_run)
        crash = [ln for ln in lines if CRASH.search(ln)]
        elines = [ln for ln in lines if ELINE.search(ln) and ln not in idf_e]
        boots = len([ln for ln in lines if "WICAN BOOT id=" in ln])
        run.check("close_console_no_crash_line_no_E_line_but_d3s_two", not crash and not elines,
                  "%d lines, %d boots; %s" % (len(lines), boots, (crash[:2] + elines[:3]) or "none"))
        exit_code = run.verdict()
    except pcbench.Bench as e:
        print("BENCH:", e, flush=True)
        exit_code = 2
    finally:
        if left and files:
            try:
                print("== the way back after a run that stopped", flush=True)
                o = way_back(found)
                print("the unit: signing=%s, developer_mode=%s" % (o.get("signing"), dut.settings("fw_update").get("developer_mode")),
                      flush=True)
            except Exception as e:  # noqa: BLE001
                print("the way back failed: %s: %s (run again with --restore-only and the same --logdir)"
                      % (type(e).__name__, e), flush=True)
        try:
            if server_up:
                pi_run("sudo -n systemctl stop fw_bench 2>/dev/null; rm -f %s/wican-fw_obd_pro_sign_*.bin; true" % PI_ROOT)
            pi.close()
        except Exception:  # noqa: BLE001
            pass
        if con is not None:
            con.close()
        shutil.rmtree(tmp, ignore_errors=True)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
