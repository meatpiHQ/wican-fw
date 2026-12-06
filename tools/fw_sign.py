#!/usr/bin/env python3
"""Sign a firmware image, and say who signed one. (2026-12-04, item D1)

The firmware takes an update only when it carries a signature of a key it
knows (main/main_fw_keys.c), unless the owner switched developer mode on.
The format is ESP-IDF's Secure Boot v2 signature sector and the standard
tool makes it (espsecure, RSA-3072, RSA-PSS over the image's SHA-256): the
image is padded with 0xFF to a 4 KB boundary and one 4 KB sector follows.
This script is the one place that calls the tool, and it reads a signed
file back with its own code, so a file is never called signed on the tool's
word alone.

  python tools/fw_sign.py info [build | image.bin]
        signed or not, by which key (its digest), the file's SHA-256
  python tools/fw_sign.py digest --key KEY.pem
        the 64 hex characters that name a key in main/main_fw_keys.c
  python tools/fw_sign.py sign --key KEY.pem IMAGE --output SIGNED
        sign, then check the result (the image's bytes are unchanged, the
        signature verifies under the key)
  python tools/fw_sign.py verify IMAGE --digest HEX [--digest HEX ...]
        exit 0 when a block of the image verifies under one of the keys
  python tools/fw_sign.py keygen --key KEY.pem
        a new RSA-3072 key. Refuses a path inside a git repository and a
        file that exists.
  python tools/fw_sign.py bench-key
        the bench PC's own key (made at the first call, outside every
        repository) and its digest: what .\\build.ps1 -BenchKey compiles in
  python tools/fw_sign.py marker [build | image.bin] [--expect absent|present]
        does the image name a bench key? A release must not.

A key file is a secret and is never printed. The RELEASE key is kept
outside both repositories, is never used in CI and is read by the release
tool alone. The bench key signs nothing a released firmware trusts.
"""
import argparse
import hashlib
import os
import re
import struct
import subprocess
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_bin  # noqa: E402

SECTOR = 4096
BLOCK = 1216
BLOCKS = 3
#: what main_fw_keys.c puts in front of a bench key's digest
MARK = re.compile(rb"WICAN-BENCH-FW-KEY:([0-9a-fA-F]{64})")


def bench_key_path():
    """The bench PC's key: per user, outside every repository.

    In the home folder, NOT under %LOCALAPPDATA%: a Python from the
    Microsoft Store writes there into its own package folder
    (...\\Packages\\PythonSoftwareFoundation.Python...\\LocalCache\\Local)
    and reads it back from there, so the tool and the build, run by two
    Pythons, each had a key of its own under one path name (2026-12-04:
    the build trusted a key the tool did not sign with)."""
    return os.path.join(os.path.expanduser("~"), ".meatpi", "wican_bench_fw_signing_key.pem")


def espsecure(*args):
    r = subprocess.run([sys.executable, "-m", "espsecure", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("espsecure %s failed:\n%s\n%s" % (args[0], r.stdout.strip(), r.stderr.strip()))
    return r.stdout


def inside_a_repo(path):
    d = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def key_digest(key_file):
    """The digest that names the key: SHA-256 over the public half as a
    signature block holds it. Computed by the tool."""
    out = key_file + ".digest.tmp"
    try:
        espsecure("digest_sbv2_public_key", "--keyfile", key_file, "--output", out)
        with open(out, "rb") as f:
            return f.read().hex()
    finally:
        if os.path.exists(out):
            os.remove(out)


def blocks_of(data):
    """The signature blocks of a file: a list of dicts (index, crc_ok,
    digest_ok, key, n, e, sig). Empty: the file ends in no sector."""
    if len(data) < 2 * SECTOR or len(data) % SECTOR:
        return []
    body, sector = data[:-SECTOR], data[-SECTOR:]
    want = hashlib.sha256(body).digest()
    found = []
    for i in range(BLOCKS):
        blk = sector[i * BLOCK:(i + 1) * BLOCK]
        if blk[0] != 0xE7 or blk[1] != 0x02:
            continue
        found.append({
            "index": i,
            "crc_ok": struct.unpack("<I", blk[1196:1200])[0] == (zlib.crc32(blk[:1196]) & 0xFFFFFFFF),
            "digest_ok": blk[4:36] == want,
            "key": hashlib.sha256(blk[36:812]).hexdigest(),
            "n": int.from_bytes(blk[36:420], "little"),
            "e": struct.unpack("<I", blk[420:424])[0],
            "sig": blk[812:1196][::-1],
            "image_digest": want,
        })
    return found


def block_verifies(b):
    """RSA-PSS (SHA-256, MGF1 SHA-256, salt 32) of the image's digest under
    the block's own public key."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa, utils

    if not (b["crc_ok"] and b["digest_ok"]):
        return False
    try:
        rsa.RSAPublicNumbers(b["e"], b["n"]).public_key().verify(
            b["sig"], b["image_digest"],
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32),
            utils.Prehashed(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError):
        return False


def signed_by(data, digests):
    """The digest (lower case hex) of the first key in @digests under which
    a block of the file verifies, or None."""
    want = {d.lower() for d in digests}
    for b in blocks_of(data):
        if b["key"] in want and block_verifies(b):
            return b["key"]
    return None


def read_image(where):
    image = fw_bin.resolve(where)
    with open(image, "rb") as f:
        return image, f.read()


def cmd_info(a):
    image, data = read_image(a.where)
    print("image: %s, %d bytes, sha256 %s" % (os.path.basename(image), len(data), hashlib.sha256(data).hexdigest()))
    found = blocks_of(data)
    if not found:
        print("signature: none")
        return 0
    for b in found:
        state = "valid" if block_verifies(b) else (
            "NOT valid (%s)" % ("the block's CRC" if not b["crc_ok"] else
                                "another content's digest" if not b["digest_ok"] else "the signature"))
        print("signature: block %d, key %s, %s" % (b["index"], b["key"], state))
    return 0


def cmd_digest(a):
    print(key_digest(a.key))
    return 0


def cmd_keygen(a):
    repo = inside_a_repo(a.key)
    if repo:
        raise SystemExit("refused: %s is inside the repository %s. A signing key is kept outside every repository."
                         % (a.key, repo))
    if os.path.exists(a.key):
        raise SystemExit("refused: %s exists. A key is never overwritten." % a.key)
    os.makedirs(os.path.dirname(os.path.abspath(a.key)), exist_ok=True)
    espsecure("generate_signing_key", "--version", "2", "--scheme", "rsa3072", a.key)
    print("made %s\nits digest (the public name of the key): %s" % (a.key, key_digest(a.key)))
    return 0


def sign(key_file, image, output):
    """Sign @image into @output and check the result. Returns the key's
    digest. Raises SystemExit when anything is not as it must be."""
    if os.path.abspath(image) == os.path.abspath(output):
        raise SystemExit("refused: the signed file must not replace the image it is made from")
    with open(image, "rb") as f:
        plain = f.read()
    if blocks_of(plain):
        raise SystemExit("refused: %s already carries a signature sector" % image)
    if os.path.exists(output):
        os.remove(output)
    espsecure("sign_data", "--version", "2", "--keyfile", key_file, "--output", output, image)
    digest = key_digest(key_file)
    with open(output, "rb") as f:
        signed = f.read()
    pad = (-len(plain)) % SECTOR
    if signed[:len(plain)] != plain or signed[len(plain):len(plain) + pad] != b"\xff" * pad \
            or len(signed) != len(plain) + pad + SECTOR:
        raise SystemExit("the tool changed the image's bytes or its layout: %s is not to be used" % output)
    if signed_by(signed, [digest]) != digest:
        raise SystemExit("the signature of %s does not verify under the key: not to be used" % output)
    return digest


def cmd_sign(a):
    digest = sign(a.key, a.image, a.output)
    with open(a.output, "rb") as f:
        data = f.read()
    print("signed: %s, %d bytes, sha256 %s\nkey: %s" % (a.output, len(data), hashlib.sha256(data).hexdigest(), digest))
    return 0


def cmd_verify(a):
    image, data = read_image(a.where)
    key = signed_by(data, a.digest)
    if key:
        print("verified: %s is signed with the key %s" % (os.path.basename(image), key))
        return 0
    found = blocks_of(data)
    print("NOT verified: %s %s" % (os.path.basename(image),
                                   "carries no signature" if not found else
                                   "is signed with " + ", ".join(b["key"] for b in found)
                                   + " (none of the keys asked for, or the signature does not hold)"),
          file=sys.stderr)
    return 1


def cmd_bench_key(a):
    key = bench_key_path()
    if not os.path.exists(key):
        os.makedirs(os.path.dirname(key), exist_ok=True)
        espsecure("generate_signing_key", "--version", "2", "--scheme", "rsa3072", key)
        print("made the bench key %s" % key, file=sys.stderr)
    # the digest alone on stdout: build.ps1 reads it
    print(key_digest(key))
    return 0


def cmd_marker(a):
    image, data = read_image(a.where)
    hits = sorted({m.group(1).decode().lower() for m in MARK.finditer(data)})
    state = "present" if hits else "absent"
    print("bench signing key: %s (%s%s)" % (state, os.path.basename(image),
                                            ": " + ", ".join(hits) if hits else ""))
    if a.expect and a.expect != state:
        print("bench signing key: expected %s" % a.expect, file=sys.stderr)
        return 1
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info")
    p.add_argument("where", nargs="?", default="build")
    p.set_defaults(fn=cmd_info)
    p = sub.add_parser("digest")
    p.add_argument("--key", required=True)
    p.set_defaults(fn=cmd_digest)
    p = sub.add_parser("keygen")
    p.add_argument("--key", required=True)
    p.set_defaults(fn=cmd_keygen)
    p = sub.add_parser("sign")
    p.add_argument("--key", required=True)
    p.add_argument("image")
    p.add_argument("--output", required=True)
    p.set_defaults(fn=cmd_sign)
    p = sub.add_parser("verify")
    p.add_argument("where")
    p.add_argument("--digest", action="append", required=True)
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("bench-key")
    p.set_defaults(fn=cmd_bench_key)
    p = sub.add_parser("marker")
    p.add_argument("where", nargs="?", default="build")
    p.add_argument("--expect", choices=("absent", "present"), default="")
    p.set_defaults(fn=cmd_marker)
    a = ap.parse_args()
    try:
        return a.fn(a)
    except FileNotFoundError as e:
        print("fw_sign: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
