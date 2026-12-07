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
        the 64 hex characters that name a key in main/main_fw_keys.c. KEY
        is a key file or the public half alone (what `pubkey` writes and
        what `ykman piv keys export` reads out of a YubiKey)
  python tools/fw_sign.py pubkey --key KEY.pem --output PUB.pem
        the public half of a key file as a file of its own. It is public:
        it may be kept anywhere
  python tools/fw_sign.py sign --key KEY.pem IMAGE --output SIGNED
        sign, then check the result (the image's bytes are unchanged, the
        signature verifies under the key)
  python tools/fw_sign.py sign --token TOKEN.ini [--pubkey PUB.pem] [--pin-file PIN.txt] IMAGE --output SIGNED
        the same with a key that sits in a hardware token (a YubiKey) and
        never leaves it. TOKEN.ini is the tool's own description of the
        token (see "A hardware token" below). The PIN is typed at the
        keyboard, or read from PIN.txt for a token that signs with nobody
        there. With --pubkey the token is asked for the signature alone
        and the result must verify under that key. --digest HEX on either
        form: refuse the result unless the key with that digest signed it
  python tools/fw_sign.py verify IMAGE --digest HEX [--digest HEX ...]
        exit 0 when a block of the image verifies under one of the keys
  python tools/fw_sign.py keygen --key KEY.pem
        a new RSA-3072 key. Refuses a path inside a git repository and a
        file that exists.
  python tools/fw_sign.py paper --key KEY.pem --output SHEET.txt
        a paper copy to print: the key's lines, numbered, each with four
        check characters, under the key's digest. SHEET.txt holds the key:
        print it, then delete it
  python tools/fw_sign.py from-paper --output KEY.pem [--sheet TYPED.txt]
        the key file back from a paper copy. Asks for the lines one by one
        (a typing mistake is found at once and the line is asked for
        again), or reads them from a file. The file is written only when
        the lines make the key with the sheet's digest
  python tools/fw_sign.py bench-key
        the bench PC's own key (made at the first call, outside every
        repository) and its digest: what .\\build.ps1 -BenchKey compiles in
  python tools/fw_sign.py marker [build | image.bin] [--expect absent|present]
        does the image name a bench key? A release must not.

A key file is a secret and is never printed. The RELEASE key is kept
outside both repositories, is never used in CI and is read by the release
tool alone. The bench key signs nothing a released firmware trusts.

A hardware token. TOKEN.ini is what espsecure calls its HSM configuration:

  [hsm_config]
  pkcs11_lib = <the token's PKCS#11 module, a .dll>
  slot = <the number of the token's slot>
  label = <the label of the private key>
  label_pubkey = <the label of the public key, needed without --pubkey>

It holds no secret and no `credentials` line: a PIN in it is refused. The
tool asks for the PIN, or --pin-file names a file of its own that holds it
(one line, outside every repository): whoever can read that file can sign
while the token is plugged in. Signing through a token needs the package
python-pkcs11 in the Python that runs this script.

For a YubiKey with the key in its PIV slot 9c (Yubico PIV Tool installed;
read in the source of its version 2.7.3, the labels are compared letter
for letter):

  pkcs11_lib = C:\\Program Files\\Yubico\\Yubico PIV Tool\\bin\\libykcs11.dll
  slot = 0
  label = Private key for Digital Signature
  label_pubkey = Public key for Digital Signature

`slot` is the YubiKey's place among the smart card readers of the PC,
counted from 0 (`ykman list --readers`); espsecure takes the last reader
without a word when the number names none.
"""
import argparse
import configparser
import hashlib
import importlib.util
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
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


def espsecure(*args, show=False, env=None):
    """Run the tool. @show: what it prints goes to the console as it comes
    (a question for a PIN, a wait for a touch) and is not kept. @env: the
    environment of the tool when it is not this script's own."""
    cmd = [sys.executable, "-m", "espsecure", *args]
    if show:
        r = subprocess.run(cmd, env=env)
        if r.returncode != 0:
            raise SystemExit("espsecure %s failed (exit %d), see above" % (args[0], r.returncode))
        return ""
    r = subprocess.run(cmd, capture_output=True, text=True)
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
    signature block holds it. Computed by the tool. @key_file: a key file
    or its public half alone. Nothing is written beside the key (it may sit
    on a backup stick): the tool's output goes to the temporary folder."""
    fd, out = tempfile.mkstemp(suffix=".digest")
    os.close(fd)
    try:
        espsecure("digest_sbv2_public_key", "--keyfile", key_file, "--output", out)
        with open(out, "rb") as f:
            return f.read().hex()
    finally:
        if os.path.exists(out):
            os.remove(out)


def public_pem(key_file):
    """The public half of a key file (or of a public key file) as PEM."""
    from cryptography.hazmat.primitives import serialization

    with open(key_file, "rb") as f:
        data = f.read()
    if b"PRIVATE KEY-----" in data:
        key = serialization.load_pem_private_key(data, password=None).public_key()
    else:
        key = serialization.load_pem_public_key(data)
    return key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def token_config(path):
    """Check a token description before the tool gets it. Returns its
    options. Raises SystemExit with the reason when it is not usable."""
    cfg = configparser.ConfigParser()
    if not cfg.read(path):
        raise SystemExit("no token description at %s" % path)
    if not cfg.has_section("hsm_config"):
        raise SystemExit("%s has no [hsm_config] section" % path)
    opts = cfg["hsm_config"]
    for name in ("pkcs11_lib", "slot", "label"):
        if not opts.get(name, "").strip():
            raise SystemExit("%s names no %s" % (path, name))
    if "credentials" in opts:
        raise SystemExit("refused: %s holds a `credentials` line. A PIN is typed at the keyboard or kept "
                         "in a file of its own (--pin-file), never in this one." % path)
    if not opts["slot"].strip().isdigit():
        raise SystemExit("%s: slot must be a number, not %r" % (path, opts["slot"]))
    if not os.path.exists(opts["pkcs11_lib"]):
        raise SystemExit("%s names a PKCS#11 module that is not there: %s" % (path, opts["pkcs11_lib"]))
    if importlib.util.find_spec("pkcs11") is None:
        raise SystemExit("this Python (%s) has no python-pkcs11, which signing through a token needs:\n"
                         "  \"%s\" -m pip install python-pkcs11" % (sys.executable, sys.executable))
    return opts


def token_pin(path):
    """The PIN of a token from a file of its own (one line), for a token
    that signs with nobody at the keyboard. It is never printed."""
    repo = inside_a_repo(path)
    if repo:
        raise SystemExit("refused: %s is inside the repository %s. A PIN is kept outside every repository."
                         % (path, repo))
    with open(path, encoding="utf-8-sig") as f:
        pin = f.read().strip()
    if not pin or "\n" in pin:
        raise SystemExit("%s does not hold one PIN on one line" % path)
    return pin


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


def unsigned_image(image, output):
    """The bytes of an image that is about to be signed into @output.
    Raises SystemExit when the pair is not one to sign."""
    if os.path.abspath(image) == os.path.abspath(output):
        raise SystemExit("refused: the signed file must not replace the image it is made from")
    with open(image, "rb") as f:
        plain = f.read()
    if blocks_of(plain):
        raise SystemExit("refused: %s already carries a signature sector" % image)
    if os.path.exists(output):
        os.remove(output)
    return plain


def signed_result(plain, output, digest):
    """Read @output back: the image's bytes unchanged, the layout as it
    must be, ONE signature and it verifies. @digest: the key that must
    have signed, or None for whichever key the one block names. Returns
    the digest of the key that signed. A file that fails is removed, so
    nothing half-right is left to be picked up."""
    with open(output, "rb") as f:
        signed = f.read()
    pad = (-len(plain)) % SECTOR
    why = None
    found = blocks_of(signed)
    if signed[:len(plain)] != plain or signed[len(plain):len(plain) + pad] != b"\xff" * pad \
            or len(signed) != len(plain) + pad + SECTOR:
        why = "the tool changed the image's bytes or its layout"
    elif len(found) != 1:
        why = "the file carries %d signature blocks where one is expected" % len(found)
    elif not block_verifies(found[0]):
        why = "the signature does not verify under the key the file names (%s)" % found[0]["key"]
    elif digest and found[0]["key"] != digest.lower():
        why = "the file is signed with the key %s, not with %s" % (found[0]["key"], digest.lower())
    if why:
        os.remove(output)
        raise SystemExit("%s: %s is not to be used and was removed" % (why, output))
    return found[0]["key"]


def sign(key_file, image, output, digest=None):
    """Sign @image into @output with a key file and check the result.
    Returns the key's digest. Raises SystemExit when anything is not as it
    must be, also when @digest is given and is not this key's."""
    own = key_digest(key_file)
    if digest and digest.lower() != own:
        raise SystemExit("refused: %s is the key %s, not %s" % (key_file, own, digest.lower()))
    plain = unsigned_image(image, output)
    espsecure("sign_data", "--version", "2", "--keyfile", key_file, "--output", output, image)
    return signed_result(plain, output, own)


def sign_with_token(token, image, output, pubkey=None, digest=None, pin_file=None):
    """Sign @image into @output with the key inside a hardware token and
    check the result. @token: the token's description (see the top of this
    file). @pubkey: the key's public half as a file; with it the token is
    asked for the signature alone, and the result must verify under it.
    @digest: the key that must have signed. Returns the digest of the key
    that signed. The PIN is asked for at the keyboard by the tool, or comes
    from @pin_file."""
    opts = token_config(token)
    pin = token_pin(pin_file) if pin_file else None
    # A PKCS#11 module seldom stands alone (Yubico's needs libykpiv and
    # OpenSSL from its own folder), and Windows does not look beside a
    # module that is loaded by its full path: its folder goes on the
    # tool's PATH.
    env = dict(os.environ)
    env["PATH"] = os.path.dirname(os.path.abspath(opts["pkcs11_lib"])) + os.pathsep + env.get("PATH", "")
    want = digest.lower() if digest else None
    if pubkey:
        own = key_digest(pubkey)
        if want and want != own:
            raise SystemExit("refused: %s is the key %s, not %s" % (pubkey, own, want))
        want = own
    plain = unsigned_image(image, output)
    conf = token
    if pin:
        # espsecure takes a PIN from the description alone: a copy of the
        # description with the PIN is in the temporary folder for the run
        opts.parser.set("hsm_config", "credentials", pin.replace("%", "%%"))
        fd, conf = tempfile.mkstemp(suffix=".ini")
        with os.fdopen(fd, "w") as f:
            opts.parser.write(f)
    print("signing through the token: %s" % (
        "its PIN comes from %s" % pin_file if pin else
        "type its PIN when asked, then touch the key if it blinks"), file=sys.stderr)
    args = ["sign_data", "--version", "2", "--hsm", "--hsm-config", conf]
    if pubkey:
        args += ["--pub-key", pubkey]
    try:
        espsecure(*args, "--output", output, image, show=True, env=env)
    finally:
        if conf != token:
            os.remove(conf)
    if not os.path.exists(output):
        raise SystemExit("the tool ended without an error and wrote no %s" % output)
    return signed_result(plain, output, want)


def cmd_sign(a):
    if a.token:
        digest = sign_with_token(a.token, a.image, a.output, a.pubkey, a.digest, a.pin_file)
    else:
        if a.pubkey or a.pin_file:
            raise SystemExit("--pubkey and --pin-file go with --token: a key file has its public half in it "
                             "and no PIN")
        digest = sign(a.key, a.image, a.output, a.digest)
    with open(a.output, "rb") as f:
        data = f.read()
    print("signed: %s, %d bytes, sha256 %s\nkey: %s" % (a.output, len(data), hashlib.sha256(data).hexdigest(), digest))
    return 0


def cmd_pubkey(a):
    if os.path.exists(a.output):
        raise SystemExit("refused: %s exists. A key file is never overwritten." % a.output)
    pem = public_pem(a.key)
    with open(a.output, "wb") as f:
        f.write(pem)
    digest = key_digest(a.output)
    if digest != key_digest(a.key):
        os.remove(a.output)
        raise SystemExit("the public half written does not name the same key as %s: removed" % a.key)
    print("made %s (public, no secret in it)\nits digest (the public name of the key): %s" % (a.output, digest))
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


def paper_check(n, text):
    """The four characters that end line @n of a paper copy. A typing
    mistake in the line, or the line in another place, gives others."""
    return hashlib.sha256(("%d %s" % (n, text)).encode("ascii", "replace")).hexdigest()[:4].upper()


def paper_line(typed, n):
    """The key text of line @n as it was typed: `text check`, or with the
    line's number in front as the sheet prints it. Raises SystemExit with
    the reason when it is not that line."""
    parts = typed.split()
    if len(parts) == 3 and parts[0].isdigit():
        if int(parts[0]) != n:
            raise SystemExit("this is line %d of the sheet where line %d is expected" % (int(parts[0]), n))
        parts = parts[1:]
    if len(parts) != 2 or not re.fullmatch(r"[A-Za-z0-9+/=]+", parts[0]) or not re.fullmatch(r"[0-9A-Fa-f]{4}", parts[1]):
        raise SystemExit("line %d is not `key text, a space, four check characters`" % n)
    if paper_check(n, parts[0]) != parts[1].upper():
        raise SystemExit("line %d does not match its check characters: a typing mistake in it" % n)
    return parts[0]


def paper_sheet(key_file):
    """The text of a paper copy of a private key file, and the key's
    digest. No line is longer than 72 characters."""
    with open(key_file, "rb") as f:
        lines = [x.strip() for x in f.read().decode("ascii", "replace").strip().splitlines()]
    m = re.fullmatch(r"-----BEGIN ([A-Z ]*PRIVATE KEY)-----", lines[0]) if lines else None
    if not m or lines[-1] != "-----END %s-----" % m.group(1) or len(lines) < 3:
        raise SystemExit("%s is not a private key file without a password" % key_file)
    body, digest = lines[1:-1], key_digest(key_file)
    head = [
        "WiCAN release key: the key that signs the firmware. SECRET.",
        "Whoever has this sheet can sign firmware that every unit accepts.",
        "",
        "made:   %s" % time.strftime("%Y-%m-%d"),
        "form:   %s" % m.group(1),
        "lines:  %d" % len(body),
        "digest: %s" % digest,
        "",
        "To get the key file back, on a PC with the firmware repository:",
        "    python tools\\fw_sign.py from-paper --output KEY.pem",
        "and type each numbered line as it asks for it: the key text, a space,",
        "the four characters at the end. A typing mistake is found at once and",
        "the line is asked for again. The digest it ends with must be the one",
        "above.",
        "",
    ]
    return "\n".join(head + ["%02d %s %s" % (i, t, paper_check(i, t)) for i, t in enumerate(body, 1)]) + "\n", digest


def key_from_paper(body, form, digest):
    """The key file's text from the lines of a paper copy, checked: the
    lines make a private key, and it is the key @digest names (None: not
    compared). Returns (the text, the key's digest). Only the PUBLIC half
    is written anywhere on the way, to the temporary folder."""
    from cryptography.hazmat.primitives import serialization

    pem = "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (form, "\n".join(body), form)
    try:
        key = serialization.load_pem_private_key(pem.encode("ascii"), password=None)
    except (ValueError, TypeError) as e:
        raise SystemExit("the lines do not make a private key (%s): lines missing, or the wrong form?" % e)
    fd, pub = tempfile.mkstemp(suffix=".pub.pem")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo))
        own = key_digest(pub)
    finally:
        os.remove(pub)
    if digest and own != digest.lower():
        raise SystemExit("the lines make the key %s, not the key %s of the sheet: nothing was written"
                         % (own, digest.lower()))
    return pem, own


def cmd_paper(a):
    repo = inside_a_repo(a.output)
    if repo:
        raise SystemExit("refused: %s is inside the repository %s. The sheet holds the key." % (a.output, repo))
    if os.path.exists(a.output):
        raise SystemExit("refused: %s exists. A key file is never overwritten." % a.output)
    text, digest = paper_sheet(a.key)
    # the sheet must give the key back before it is worth printing
    body = [paper_line(x, i) for i, x in enumerate((x for x in text.splitlines() if x[:1].isdigit()), 1)]
    form = re.search(r"^form:\s+(.+)$", text, re.M).group(1)
    key_from_paper(body, form, digest)
    with open(a.output, "w", newline="\r\n") as f:
        f.write(text)
    print("made %s: %d numbered lines. It HOLDS THE KEY: print it, then delete it.\n"
          "the key's digest (public): %s" % (a.output, len(body), digest))
    return 0


def cmd_from_paper(a):
    repo = inside_a_repo(a.output)
    if repo:
        raise SystemExit("refused: %s is inside the repository %s. A signing key is kept outside every repository."
                         % (a.output, repo))
    if os.path.exists(a.output):
        raise SystemExit("refused: %s exists. A key file is never overwritten." % a.output)
    form, digest, count, body = a.form, a.digest, None, []
    if a.sheet:
        with open(a.sheet) as f:
            for raw in f.read().splitlines():
                s = raw.strip()
                if s.startswith("form:"):
                    form = s[5:].strip()
                elif s.startswith("lines:") and s[6:].strip().isdigit():
                    count = int(s[6:].strip())
                elif s.startswith("digest:"):
                    digest = digest or s[7:].strip()
                elif s[:1].isdigit():
                    body.append(paper_line(s, len(body) + 1))
    else:
        # At the keyboard each line is asked for, and asked for again when
        # it is wrong. From a pipe the same lines come in the same order
        # (the digest or an empty line first) and a wrong one ends the run.
        asks = sys.stdin.isatty()

        def typed(question):
            try:
                return input(question if asks else "").strip()
            except EOFError:
                return ""

        if asks:
            print("Type from the sheet. Enter alone ends the lines.", file=sys.stderr)
        if not digest:
            digest = typed("the digest on the sheet (64 characters; Enter alone: compare by eye at the end): ") or None
        while True:
            s = typed("line %02d: " % (len(body) + 1))
            if not s:
                break
            try:
                body.append(paper_line(s, len(body) + 1))
            except SystemExit as e:
                if not asks:
                    raise
                print("  %s. Again." % e, file=sys.stderr)
    if digest and not re.fullmatch(r"[0-9A-Fa-f]{64}", digest):
        raise SystemExit("the digest is 64 hex characters, not %r" % digest)
    if count is not None and len(body) != count:
        raise SystemExit("the sheet has %d numbered lines, %d were read" % (count, len(body)))
    if not body:
        raise SystemExit("no line was read")
    pem, own = key_from_paper(body, form, digest)
    os.makedirs(os.path.dirname(os.path.abspath(a.output)), exist_ok=True)
    with open(a.output, "w", newline="\n") as f:
        f.write(pem)
    if key_digest(a.output) != own:
        os.remove(a.output)
        raise SystemExit("the file written does not name the key it was made from: removed")
    print("made %s from %d lines\nits digest (the public name of the key): %s%s"
          % (a.output, len(body), own, "" if digest else "\nCOMPARE it with the digest on the sheet."))
    return 0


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
    p = sub.add_parser("pubkey")
    p.add_argument("--key", required=True)
    p.add_argument("--output", required=True)
    p.set_defaults(fn=cmd_pubkey)
    p = sub.add_parser("paper")
    p.add_argument("--key", required=True)
    p.add_argument("--output", required=True)
    p.set_defaults(fn=cmd_paper)
    p = sub.add_parser("from-paper")
    p.add_argument("--output", required=True)
    p.add_argument("--sheet", help="the typed lines as a file; without it they are asked for")
    p.add_argument("--digest", help="the digest on the sheet (64 hex characters)")
    p.add_argument("--form", default="RSA PRIVATE KEY", help="the sheet's `form:` line (default: %(default)s)")
    p.set_defaults(fn=cmd_from_paper)
    p = sub.add_parser("sign")
    how = p.add_mutually_exclusive_group(required=True)
    how.add_argument("--key", help="a key file")
    how.add_argument("--token", help="the description of a hardware token that holds the key")
    p.add_argument("--pubkey", help="with --token: the key's public half as a file")
    p.add_argument("--pin-file", help="with --token: a file that holds the token's PIN, so nobody has to type it")
    p.add_argument("--digest", help="the key that must have signed (64 hex characters)")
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
