#!/usr/bin/env python3
"""tools/fw_sign.py checked on the PC alone: no unit, no hardware token.

What the unit does with a signed file is the stage `fwsign`
(fw_sign_bench.py). This is the tool's own side: the commands, what each
refuses, the reading back of a file that was signed, and the paper copy of
a key (the sheet, and the key file back from its lines as typed).

Every key is a throwaway made for the run in a temporary folder and
deleted at the end. The part of a hardware token is stood in for: a
signature is made with the throwaway key the way a token makes it (RSA-PSS
over the SHA-256 of the padded image, salt 32) and handed to espsecure as
a pre-calculated signature beside the public half. That is the path on
which espsecure builds the signature block in its --hsm mode too, so the
reading back of such a file is covered. A PIN from a file (--pin-file) is
followed to the description espsecure is handed, with espsecure's call
into the token replaced by a signature of the throwaway key; the signed
file of a release (tools/release_sign.py) is made the same way. NOT covered:
the PKCS#11 call itself (the module, the PIN, the touch), which needs the
token.

  python tools/testbench/system/fw_sign_tool_check.py [image.bin | build]

Run it with the Python of the ESP-IDF environment (it has espsecure).
Prints FW SIGN TOOL PASS, about 10 s.
"""
import configparser
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools"))
import fw_bin  # noqa: E402
import fw_sign  # noqa: E402
import release_sign  # noqa: E402

TOOL =os.path.join(REPO, "tools", "fw_sign.py")
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print("  [%s] %s%s" % ("ok" if ok else "FAIL", name, (": " + detail) if detail and not ok else ""))


def run(*args):
    r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def refused(fn, *args):
    """The message of the SystemExit @fn ends with, or None."""
    try:
        fn(*args)
    except SystemExit as e:
        return str(e)
    return None


def main():
    image = fw_bin.resolve(sys.argv[1] if len(sys.argv) > 1 else "build")
    work = tempfile.mkdtemp(prefix="fw_sign_check_")
    key, other = os.path.join(work, "throwaway.pem"), os.path.join(work, "other.pem")
    pub, signed = os.path.join(work, "throwaway.pub.pem"), os.path.join(work, "signed.bin")
    ini = os.path.join(work, "token.ini")
    print("image: %s\nwork folder: %s" % (image, work))
    try:
        print("keys")
        rc, out = run("keygen", "--key", key)
        check("keygen makes a key", rc == 0 and os.path.exists(key), out)
        rc, out = run("keygen", "--key", key)
        check("keygen refuses a file that exists", rc != 0 and "refused" in out, out)
        rc, out = run("keygen", "--key", os.path.join(REPO, "tools", "never.pem"))
        check("keygen refuses a path inside the repository", rc != 0 and "refused" in out, out)
        rc, out = run("keygen", "--key", other)
        check("a second key", rc == 0, out)
        rc, d_key = run("digest", "--key", key)
        check("digest of a key file", rc == 0 and len(d_key) == 64, d_key)
        rc, d_other = run("digest", "--key", other)
        before = sorted(os.listdir(work))
        run("digest", "--key", key)
        check("digest writes nothing beside the key", sorted(os.listdir(work)) == before)
        rc, out = run("pubkey", "--key", key, "--output", pub)
        check("pubkey writes the public half", rc == 0 and os.path.exists(pub), out)
        with open(pub, "rb") as f:
            pem = f.read()
        check("the public file holds no private key", b"PRIVATE" not in pem and b"BEGIN PUBLIC KEY" in pem)
        rc, d_pub = run("digest", "--key", pub)
        check("digest of the public half is the key's", rc == 0 and d_pub == d_key, d_pub)
        rc, out = run("pubkey", "--key", key, "--output", pub)
        check("pubkey refuses to overwrite", rc != 0 and "refused" in out, out)

        print("signing with a key file")
        rc, out = run("sign", "--key", key, image, "--output", signed)
        check("sign", rc == 0 and ("key: " + d_key) in out, out)
        rc, out = run("verify", signed, "--digest", d_key)
        check("verify under the key", rc == 0, out)
        rc, out = run("verify", signed, "--digest", d_other)
        check("verify under another key fails", rc == 1, out)
        rc, out = run("sign", "--key", key, signed, "--output", signed + ".twice")
        check("a signed file is not signed again", rc != 0 and "already carries" in out, out)
        rc, out = run("sign", "--key", key, image, "--output", signed, "--digest", d_key)
        check("sign with the expected digest", rc == 0, out)
        os.remove(signed)
        rc, out = run("sign", "--key", key, image, "--output", signed, "--digest", d_other)
        check("a key that is not the expected one is refused before signing",
              rc != 0 and "refused" in out and not os.path.exists(signed), out)
        rc, out = run("sign", "--key", key, "--pubkey", pub, image, "--output", signed)
        check("--pubkey without --token is refused", rc != 0 and not os.path.exists(signed), out)
        rc, out = run("sign", image, "--output", signed)
        check("sign needs --key or --token", rc != 0, out)
        rc, out = run("sign", "--key", key, "--token", ini, image, "--output", signed)
        check("--key and --token together are refused", rc != 0, out)

        print("the description of a token")

        def token(text, *more):
            with open(ini, "w") as f:
                f.write(text)
            return run("sign", "--token", ini, *more, image, "--output", signed)

        rc, out = run("sign", "--token", os.path.join(work, "none.ini"), image, "--output", signed)
        check("a missing description", rc != 0 and "no token description" in out, out)
        rc, out = token("[other]\nslot = 0\n")
        check("no [hsm_config] section", rc != 0 and "hsm_config" in out, out)
        rc, out = token("[hsm_config]\npkcs11_lib = %s\nslot = 0\n" % key)
        check("no label", rc != 0 and "names no label" in out, out)
        rc, out = token("[hsm_config]\npkcs11_lib = %s\nslot = 0\nlabel = x\ncredentials = 246810\n" % key)
        check("a PIN in the file is refused and not repeated",
              rc != 0 and "credentials" in out and "246810" not in out, out)
        rc, out = token("[hsm_config]\npkcs11_lib = %s\nslot = first\nlabel = x\n" % key)
        check("a slot that is no number", rc != 0 and "slot must be a number" in out, out)
        rc, out = token("[hsm_config]\npkcs11_lib = %s\nslot = 0\nlabel = x\n" % os.path.join(work, "none.dll"))
        check("a module that is not there", rc != 0 and "not there" in out, out)
        usable = "[hsm_config]\npkcs11_lib = %s\nslot = 0\nlabel = x\n" % key
        if importlib.util.find_spec("pkcs11") is None:
            rc, out = token(usable, "--pubkey", pub)
            check("this Python has no python-pkcs11: said, with the command",
                  rc != 0 and "pip install python-pkcs11" in out, out)
        else:
            rc, out = token(usable, "--pubkey", pub, "--digest", d_other)
            check("a public half that is not the expected key is refused before the token is asked",
                  rc != 0 and "refused" in out, out)
        check("the refusals left no signed file", not os.path.exists(signed))

        print("a file as a token leaves it")
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding, utils

        with open(image, "rb") as f:
            plain = f.read()
        padded = plain + b"\xff" * ((-len(plain)) % fw_sign.SECTOR)
        padded_file = os.path.join(work, "padded.bin")
        with open(padded_file, "wb") as f:
            f.write(padded)

        def like_a_token(key_file, name):
            """espsecure's block from the public half and a signature made
            outside it. Returns the file, or None when espsecure refused."""
            with open(key_file, "rb") as f:
                sk = serialization.load_pem_private_key(f.read(), password=None)
            sig = sk.sign(hashlib.sha256(padded).digest(),
                          padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32),
                          utils.Prehashed(hashes.SHA256()))
            sig_file, out_file = os.path.join(work, name + ".sig"), os.path.join(work, name + ".bin")
            with open(sig_file, "wb") as f:
                f.write(sig)
            try:
                fw_sign.espsecure("sign_data", "--version", "2", "--pub-key", pub, "--signature", sig_file,
                                  "--output", out_file, padded_file)
            except SystemExit:
                return None
            return out_file

        good = like_a_token(key, "good")
        check("espsecure builds the block from the public half and the signature", good is not None)
        if good:
            why = refused(fw_sign.signed_result, plain, good, d_key)
            check("it reads back under the expected key", why is None, why or "")
            check("it names its key when none is expected", fw_sign.signed_result(plain, good, None) == d_key)
            why = refused(fw_sign.signed_result, plain, good, d_other)
            check("it is refused and removed when another key is expected",
                  why is not None and "not with" in why and not os.path.exists(good), why or "")
        wrong = like_a_token(other, "wrong_key")
        if wrong is None:
            check("a signature of another key under this public half: espsecure refuses it", True)
        else:
            why = refused(fw_sign.signed_result, plain, wrong, None)
            check("a signature of another key under this public half is refused and removed",
                  why is not None and "does not verify" in why and not os.path.exists(wrong), why or "")

        print("the PIN of a token from a file")
        pin = os.path.join(work, "token_pin.txt")
        with open(pin, "w", encoding="utf-8-sig") as f:
            f.write("24%6810\n")
        check("the PIN is read without its line end and without a byte order mark",
              fw_sign.token_pin(pin) == "24%6810")
        rc, out = run("sign", "--key", key, "--pin-file", pin, image, "--output", signed)
        check("--pin-file without --token is refused", rc != 0 and not os.path.exists(signed), out)
        why = refused(fw_sign.token_pin, os.path.join(REPO, "tools", "never_pin.txt"))
        check("a PIN file inside the repository is refused", why is not None and "refused" in why, why or "")
        for name, text in (("an empty PIN file", "\n"), ("a PIN file of two lines", "246810\n135790\n")):
            with open(pin + ".bad", "w") as f:
                f.write(text)
            why = refused(fw_sign.token_pin, pin + ".bad")
            check(name + " is refused", why is not None and "one PIN" in why and "246810" not in why, why or "")
        if importlib.util.find_spec("pkcs11") is None:
            print("  (this Python has no python-pkcs11: the run with a PIN file is not followed)")
        else:
            with open(ini, "w") as f:
                f.write(usable)
            real, seen = fw_sign.espsecure, {}

            def in_place_of_the_token(*args, show=False, env=None):
                """espsecure, except for its call into a token: what it was
                handed is noted and the throwaway key signs."""
                if "--hsm" not in args:
                    return real(*args, show=show, env=env)
                conf = args[args.index("--hsm-config") + 1]
                cp = configparser.ConfigParser()
                cp.read(conf)
                seen.update(conf=conf, opts=dict(cp["hsm_config"]), path=(env or {}).get("PATH", ""))
                if seen.get("fail"):
                    raise SystemExit("the token said no")
                return real("sign_data", "--version", "2", "--keyfile", key,
                            "--output", args[args.index("--output") + 1], args[-1])

            fw_sign.espsecure = in_place_of_the_token
            try:
                said = io.StringIO()
                with contextlib.redirect_stderr(said):
                    got = fw_sign.sign_with_token(ini, image, signed, pubkey=pub, digest=d_key, pin_file=pin)
                check("with a PIN file the image is signed and read back", got == d_key and os.path.exists(signed))
                check("the tool was handed a copy of the description that holds the PIN as it is",
                      seen["conf"] != ini and seen["opts"].get("credentials") == "24%6810"
                      and seen["opts"].get("pkcs11_lib") == key and seen["opts"].get("label") == "x",
                      str(seen["opts"].keys()))
                check("the module's folder is first on the tool's PATH",
                      seen["path"].startswith(os.path.dirname(key) + os.pathsep))
                check("the copy is gone after the run", not os.path.exists(seen["conf"]))
                with open(ini) as f:
                    check("the description itself is as it was, without a PIN", f.read() == usable)
                check("the PIN is not printed, the name of its file is",
                      "24%6810" not in said.getvalue() and pin in said.getvalue(), said.getvalue())
                with contextlib.redirect_stderr(io.StringIO()):
                    fw_sign.sign_with_token(ini, image, signed, pubkey=pub)
                check("without a PIN file the tool gets the description itself and asks for the PIN",
                      seen["conf"] == ini and "credentials" not in seen["opts"])
                seen["fail"] = True
                with contextlib.redirect_stderr(io.StringIO()):
                    why = refused(fw_sign.sign_with_token, ini, image, signed, pub, None, pin)
                check("a run the token ends with an error leaves no copy and no signed file",
                      why is not None and seen["conf"] != ini and not os.path.exists(seen["conf"])
                      and not os.path.exists(signed), why or "")

                print("the signed file of a release (tools/release_sign.py)")
                seen["fail"] = False
                rel_cfg, rel_img = os.path.join(work, "release.json"), os.path.join(work, "rel.bin")
                rel_out, other_pub = release_sign.signed_path(rel_img), os.path.join(work, "other.pub.pem")
                run("pubkey", "--key", other, "--output", other_pub)
                with open(image, "rb") as f:
                    body = f.read()
                named = body + b"\0" * 16 + d_key.encode("ascii")     # an image that names the throwaway key

                def release(data, *more, pinned=d_key):
                    """release_sign on an image of these bytes with the
                    throwaway key pinned: (its exit code, or the words it
                    refused with; what it printed)."""
                    with open(rel_img, "wb") as f:
                        f.write(data)
                    with open(rel_cfg, "w") as f:
                        json.dump({"signing": {"key_digest": pinned}} if pinned else {}, f)
                    argv, said = sys.argv, io.StringIO()
                    sys.argv = ["release_sign.py", rel_img, "--config", rel_cfg, "--token", ini, "--pubkey", pub,
                                "--pin-file", pin, *more]
                    try:
                        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                            return release_sign.main(), said.getvalue()
                    except SystemExit as e:
                        return str(e), said.getvalue()
                    finally:
                        sys.argv = argv

                rc, out = release(named, "--status")
                check("--status of a build without a signed file: none, exit 1", rc == 1 and "none" in out, out)
                rc, out = release(body)
                check("an image that does not name the pinned key is refused",
                      "does not name the release key" in str(rc) and not os.path.exists(rel_out), str(rc))
                rc, out = release(named + b"WICAN-BENCH-FW-KEY:" + d_other.encode("ascii"))
                check("an image that trusts a bench key is refused",
                      "bench key" in str(rc) and not os.path.exists(rel_out), str(rc))
                rc, out = release(named, pinned="")
                check("a release description that pins no key is refused", "pins no release key" in str(rc), str(rc))
                rc, out = release(named, "--pubkey", other_pub)
                check("a public half that is not the pinned key is refused before the token is asked",
                      "refused" in str(rc) and not os.path.exists(rel_out), str(rc))
                seen["conf"] = None
                rc, out = release(named)
                check("the image is signed into <image>.signed.bin, with the PIN file",
                      rc == 0 and release_sign.signed_copy(rel_img, d_key)[1] == "signed"
                      and seen["opts"].get("credentials") == "24%6810", "%s %s" % (rc, out))
                seen["conf"] = None
                rc, out = release(named)
                check("asked again, nothing is signed a second time", rc == 0 and seen["conf"] is None, "%s %s" % (rc, out))
                rc, out = release(named, "--status")
                check("--status says signed, exit 0", rc == 0 and "signed" in out, out)
                rc, out = release(named + b"\0", "--status")
                check("the signed file of another build is removed: none, exit 1",
                      rc == 1 and not os.path.exists(rel_out), "%s %s" % (rc, out))
            finally:
                fw_sign.espsecure = real
            if os.path.exists(signed):
                os.remove(signed)

        print("the paper copy")
        sheet, back = os.path.join(work, "sheet.txt"), os.path.join(work, "back.pem")

        def gone():
            if os.path.exists(back):
                os.remove(back)

        rc, out = run("paper", "--key", key, "--output", sheet)
        check("paper writes a sheet", rc == 0 and os.path.exists(sheet), out)
        with open(sheet) as f:
            text = f.read()
        rows = [x for x in text.splitlines() if x[:1].isdigit()]
        check("no line of it is longer than 72 characters, and it names the key's digest",
              max(len(x) for x in text.splitlines()) <= 72 and ("digest: " + d_key) in text)
        rc, out = run("paper", "--key", key, "--output", sheet)
        check("paper refuses to overwrite", rc != 0 and "refused" in out, out)
        rc, out = run("paper", "--key", key, "--output", os.path.join(REPO, "tools", "never_sheet.txt"))
        check("paper refuses a path inside the repository", rc != 0 and "refused" in out, out)
        rc, out = run("paper", "--key", pub, "--output", sheet + ".pub")
        check("paper refuses a public key file", rc != 0 and not os.path.exists(sheet + ".pub"), out)

        rc, out = run("from-paper", "--sheet", sheet, "--output", back)
        check("from-paper gives the key back from the sheet as a file", rc == 0 and os.path.exists(back), out)
        with open(key) as f1, open(back) as f2:
            check("the file is the key file, line for line", f1.read().split() == f2.read().split())
        rc, d_back = run("digest", "--key", back)
        check("and it names the same key", d_back == d_key, d_back)
        rc, out = run("from-paper", "--sheet", sheet, "--output", back)
        check("from-paper refuses to overwrite", rc != 0 and "refused" in out, out)
        rc, out = run("from-paper", "--sheet", sheet, "--output", os.path.join(REPO, "tools", "never.pem"))
        check("from-paper refuses a path inside the repository", rc != 0 and "refused" in out, out)
        gone()

        def typed(lines, *more):
            """The lines as they come from a keyboard, one after the other."""
            r = subprocess.run([sys.executable, TOOL, "from-paper", "--output", back, *more],
                               input="\n".join(lines) + "\n", capture_output=True, text=True)
            return r.returncode, (r.stdout + r.stderr).strip()

        # as a person types them: the key text and the check, the check in small letters
        as_typed = ["%s %s" % (x.split()[1], x.split()[2].lower()) for x in rows]
        rc, out = typed([d_key] + as_typed + [""])
        check("typed line by line, the digest first: the key is back", rc == 0 and os.path.exists(back), out)
        gone()
        rc, out = typed([""] + as_typed)
        check("typed without the digest: the key is back and the tool says to compare",
              rc == 0 and os.path.exists(back) and "COMPARE" in out, out)
        gone()
        rc, out = typed(rows, "--digest", d_key)
        check("typed with the numbers in front, the digest as an option", rc == 0 and os.path.exists(back), out)
        gone()
        wrong = list(as_typed)
        wrong[16] = wrong[16][:10] + ("B" if wrong[16][10] != "B" else "C") + wrong[16][11:]
        rc, out = typed([d_key] + wrong)
        check("one character typed wrong: its line is named, nothing is written",
              rc != 0 and "line 17" in out and not os.path.exists(back), out)
        swapped = list(rows)
        swapped[4], swapped[5] = swapped[5], swapped[4]
        rc, out = typed([d_key] + swapped)
        check("a line in another's place is named", rc != 0 and "line 5" in out and not os.path.exists(back), out)
        swapped = list(as_typed)
        swapped[4], swapped[5] = swapped[5], swapped[4]
        rc, out = typed([d_key] + swapped)
        check("... also when it is typed without its number",
              rc != 0 and "line 5" in out and not os.path.exists(back), out)
        rc, out = typed([d_key] + as_typed[:-1])
        check("the last line missing: no key, nothing is written", rc != 0 and not os.path.exists(back), out)
        short = os.path.join(work, "short.txt")
        with open(short, "w") as f:
            f.write("\n".join(x for x in text.splitlines() if x != rows[-1]) + "\n")
        rc, out = run("from-paper", "--sheet", short, "--output", back)
        check("a sheet file with a line missing is refused by its count",
              rc != 0 and "numbered lines" in out and not os.path.exists(back), out)
        rc, out = typed([d_other] + as_typed)
        check("the lines of one key under the digest of another: nothing is written",
              rc != 0 and "not the key" in out and not os.path.exists(back), out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    check("the throwaway keys and the work folder are gone", not os.path.exists(work))
    bad = results.count(False)
    print("FW SIGN TOOL %s (%d checks, %d failed)" % ("FAIL" if bad else "PASS", len(results), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
