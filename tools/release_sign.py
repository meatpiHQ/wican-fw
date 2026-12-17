#!/usr/bin/env python3
"""Sign the built firmware for a release, with the release key. (2026-12-08, item D1)

The release key sits in a YubiKey and never leaves it (tools/fw_sign.py,
"A hardware token"). Its digest is pinned in tools/release.json
("signing": {"key_digest"}) and named in main/main_fw_keys.c. A release IS
the signed file: the release test runs on it and the publisher takes it. So
it is made once per build: two signatures of one image are two files (the
scheme salts a signature), and a test record names one of them.

  python tools/release_sign.py [build | image.bin]
        sign the image into <image>.signed.bin beside it. Nothing is done
        when that file is this image, signed with the pinned key
  python tools/release_sign.py --status [build | image.bin]
        say what is there. Exit 0 when the signed file is this image, signed
        with the pinned key; 1 when there is none. A signed file that is
        another build's is removed, so nothing picks it up
  python tools/release_sign.py --first-use present|absent [build | image.bin]
        say whether the image has the first-use rules; exit 1 when that is
        not what was named (build.ps1 asks this after every build)

The per-user files, outside every repository (%USERPROFILE%\\.meatpi, or
--token, --pubkey, --pin-file):
  wican_release_token.ini       the token's description
  wican_release_key.pub.pem     the key's public half (public)
  wican_release_token_pin.txt   the PIN, for a token that signs with nobody
                                at the keyboard; without it the PIN is asked for

Refused before the token is asked: an image that does not name the pinned
key (a unit that runs it would not take its own successor), an image that
trusts a bench key, an image without the first-use rules (a plain
`.\\build.ps1`: a release is built with `.\\build.ps1 -Release`, since
6.0.0-beta.19), a public half that is not the pinned key.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fw_bin  # noqa: E402
import fw_sign  # noqa: E402

CONFIG = os.path.join(HERE, "release.json")
USER_DIR = os.path.join(os.path.expanduser("~"), ".meatpi")
# the line main.c logs in a build with CONFIG_WICAN_SETUP_REQUIRED, and in no
# other: how an image says that it has the first-use rules
FIRST_USE_MARK = b"first-use rules on: the admin password is mandatory"


def pinned_digest(config=CONFIG):
    """The release key's digest as release.json pins it (lower case)."""
    with open(config, encoding="utf-8") as f:
        digest = ((json.load(f).get("signing") or {}).get("key_digest") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise SystemExit('%s pins no release key ("signing": {"key_digest": 64 hex characters})' % config)
    return digest


def signed_path(image):
    return os.path.splitext(image)[0] + ".signed.bin"


def signed_copy(image, digest):
    """The signed file of @image: (its path, its state). The state is
    `signed` (this image, signed with the key @digest), `none`, or `stale`
    (a file is there and is not that)."""
    out = signed_path(image)
    if not os.path.exists(out):
        return out, "none"
    with open(image, "rb") as f:
        plain = f.read()
    with open(out, "rb") as f:
        signed = f.read()
    ok = signed[:len(plain)] == plain and len(signed) > len(plain) and fw_sign.signed_by(signed, [digest]) == digest
    return out, "signed" if ok else "stale"


def not_for_release(plain, digest):
    """Why these image bytes are not signed with the release key, or None."""
    if fw_sign.blocks_of(plain):
        return "it already carries a signature sector"
    if digest.encode("ascii") not in plain.lower():
        return ("it does not name the release key %s (main/main_fw_keys.c): a unit that runs it would not take "
                "its own successor" % digest)
    bench = sorted({m.group(1).decode().lower() for m in fw_sign.MARK.finditer(plain)})
    if bench:
        return "it trusts a bench key (%s): a bench build, never a release" % ", ".join(bench)
    if FIRST_USE_MARK not in plain:
        return ("it has no first-use rules (CONFIG_WICAN_SETUP_REQUIRED: the admin password, the setup with the "
                "button): a plain build. Build the release with .\\build.ps1 -Release")
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("where", nargs="?", default="build")
    ap.add_argument("--status", action="store_true", help="say what is there and sign nothing")
    ap.add_argument("--first-use", choices=("present", "absent"),
                    help="say whether the image has the first-use rules and sign nothing; exit 1 when it is not this")
    ap.add_argument("--config", default=CONFIG, help="the release description (default: tools/release.json)")
    ap.add_argument("--token", default=os.path.join(USER_DIR, "wican_release_token.ini"))
    ap.add_argument("--pubkey", default=os.path.join(USER_DIR, "wican_release_key.pub.pem"))
    ap.add_argument("--pin-file", default=os.path.join(USER_DIR, "wican_release_token_pin.txt"),
                    help="the token's PIN as a file; when it is not there the PIN is asked for")
    a = ap.parse_args()
    try:
        image = fw_bin.resolve(a.where)
        if a.first_use:
            with open(image, "rb") as f:
                state = "present" if FIRST_USE_MARK in f.read() else "absent"
            print("first-use rules: %s (%s)" % (state, os.path.basename(image)))
            return 0 if state == a.first_use else 1
        digest = pinned_digest(a.config)
        out, state = signed_copy(image, digest)
        if state == "stale":
            os.remove(out)
            # on stdout: build.ps1 runs this, and a line on stderr stops a
            # PowerShell script whose output is captured
            print("removed %s: not this image signed with the release key" % out)
            state = "none"
        if state == "signed" or a.status:
            print("%s: %s" % (state, out if state == "signed" else image))
            return 0 if state == "signed" else 1
        with open(image, "rb") as f:
            why = not_for_release(f.read(), digest)
        if why:
            raise SystemExit("refused: %s: %s" % (image, why))
        fw_sign.sign_with_token(a.token, image, out, pubkey=a.pubkey, digest=digest,
                                pin_file=a.pin_file if os.path.exists(a.pin_file) else None)
        print("signed: %s" % out)
        return 0
    except FileNotFoundError as e:
        print("release_sign: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
