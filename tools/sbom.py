#!/usr/bin/env python3
"""The software list of a firmware build and its check against the public
vulnerability database (2026-12-03).

A release is published with a record of what it is built from: every
component with its version (an SBOM, written by Espressif's esp-idf-sbom
from the build itself), and what the National Vulnerability Database knows
about those versions on that day. A finding is either fixed before the
release or carries a reason in excluded_cves.yaml (the repo root) that says
why it does not affect the product.

  python tools/sbom.py                   -> the build in build/
  python tools/sbom.py build_bench       -> another build dir
  python tools/sbom.py --out DIR         -> the record's folder
                                            (default test-reports/sbom/<version>/)
  python tools/sbom.py --no-check        -> the list only
  python tools/sbom.py --no-sync         -> the database as this PC holds it
                                            (no network)
  python tools/sbom.py --strict          -> a keyword match without a reason
                                            fails the check too

What it writes:

  <image name>.spdx.json   the software list (SPDX 2.2), with the reasons of
                           excluded_cves.yaml inside
  check.json               esp-idf-sbom's own report, complete
  REPORT.md                the record to read: the image, the database's
                           revision, every finding with its reason

Two kinds of finding:

  finding         the database names this component and this version. One
                  that nobody has judged fails the run (exit 1).
  keyword match   the database has no version data for the entry yet and its
                  text names one of the components; mostly entries of other
                  products that use the same library. Listed to be read. With
                  --strict a match nobody has judged fails the run.

A judgement is an entry in excluded_cves.yaml: esp-idf-sbom's own format, plus
two keys of this tool (not_linked, watch):

  CVE-2026-00001:                   # NOT AFFECTED
    cpes:
      - cpe: cpe:2.3:a:vendor:product:*:*:*:*:*:*:*:*
    reason: Why the product is not affected.
    not_linked: [someFunction_]     # optional: no symbol of the image may
                                    # start with this; the run fails when one
                                    # does, so the reason cannot go stale

  CVE-2026-00002:                   # OPEN: it affects the product, or it
    watch: What is known and what happens next.   # could not be judged yet

  CVE-2026-00003: An entry of another product; one line.

The tool runs in its own Python environment (~/.esp-idf-sbom/venv-<version>,
made on the first run): nothing is installed into the ESP-IDF one. The
database is a mirror on this PC (~/.esp-idf-sbom/nvd, about 1 GB, fetched on
the first run and refreshed on each run without --no-sync).

Exit code: 0 every finding is judged, 1 a finding nobody has judged (or a
reason whose symbol check failed), 2 the tool could not run.
"""
import argparse
import datetime
import hashlib
import json
import os
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_bin  # noqa: E402

ROOT = fw_bin.ROOT
#: the version of Espressif's tool this script was written against
ESP_IDF_SBOM = "1.5.0"
HOME = os.path.join(os.path.expanduser("~"), ".esp-idf-sbom")
VENV = os.path.join(HOME, f"venv-{ESP_IDF_SBOM}")
VENV_PY = os.path.join(VENV, "Scripts" if os.name == "nt" else "bin",
                       "python.exe" if os.name == "nt" else "python")
EXCLUSIONS = os.path.join(ROOT, "excluded_cves.yaml")


def die(msg):
    print(f"SBOM ERROR: {msg}", file=sys.stderr)
    sys.exit(2)


def ensure_venv():
    """The tool's own environment; made once, outside every repo."""
    if not os.path.isfile(VENV_PY):
        print(f"sbom: making the tool's environment in {VENV} (once)")
        os.makedirs(HOME, exist_ok=True)
        subprocess.check_call([sys.executable, "-m", "venv", VENV])
    have = subprocess.run([VENV_PY, "-c", "import importlib.metadata as m;"
                           "print(m.version('esp-idf-sbom'))"],
                          capture_output=True, text=True)
    if have.stdout.strip() != ESP_IDF_SBOM:
        print(f"sbom: installing esp-idf-sbom {ESP_IDF_SBOM}")
        subprocess.check_call([VENV_PY, "-m", "pip", "install", "--quiet",
                               "--disable-pip-version-check",
                               f"esp-idf-sbom=={ESP_IDF_SBOM}"])


def tool(args, **kw):
    """Run esp-idf-sbom; its files come out as UTF-8."""
    env = dict(os.environ, PYTHONUTF8="1")
    cmd = [VENV_PY, "-m", "esp_idf_sbom", "-n", "--no-progress", "--no-hint"] + args
    return subprocess.run(cmd, cwd=ROOT, env=env, **kw)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def elf_symbols(path):
    """The names of the functions and objects an ELF32 image defines."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:5] != b"\x7fELF\x01":
        raise ValueError(f"{path}: not a 32-bit ELF file")
    shoff, = struct.unpack_from("<I", data, 0x20)
    shentsize, shnum = struct.unpack_from("<HH", data, 0x2E)
    names = set()
    for i in range(shnum):
        sh = struct.unpack_from("<10I", data, shoff + i * shentsize)
        if sh[1] != 2:                               # SHT_SYMTAB
            continue
        off, size, link = sh[4], sh[5], sh[6]
        str_off = struct.unpack_from("<10I", data, shoff + link * shentsize)[4]
        for p in range(off, off + size, 16):
            st_name, _, _, info, _, shndx = struct.unpack_from("<IIIBBH", data, p)
            if shndx == 0 or (info & 0xF) not in (1, 2):    # defined OBJECT or FUNC
                continue
            end = data.index(b"\0", str_off + st_name)
            names.add(data[str_off + st_name:end].decode("ascii", "replace"))
    return names


def load_exclusions():
    """excluded_cves.yaml as {cve: {"reason", "scoped", "not_linked", "watch"}}."""
    if not os.path.isfile(EXCLUSIONS):
        return {}
    import yaml  # the tool's environment has it
    with open(EXCLUSIONS, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    out = {}
    for cve, val in raw.items():
        if isinstance(val, str):
            out[cve] = {"reason": val.strip(), "scoped": False, "not_linked": [], "watch": ""}
        elif isinstance(val, dict):
            out[cve] = {"reason": (val.get("reason") or "").strip(),
                        "scoped": bool(val.get("cpes")),
                        "not_linked": list(val.get("not_linked") or []),
                        "watch": (val.get("watch") or "").strip()}
        else:
            die(f"excluded_cves.yaml: {cve} is neither a line of text nor an entry")
        e = out[cve]
        if e["scoped"] == bool(e["watch"]) and isinstance(val, dict):
            die(f"excluded_cves.yaml: {cve} needs either cpes with a reason, or watch")
        if not (e["reason"] or e["watch"]):
            die(f"excluded_cves.yaml: {cve} has no reason")
    return out


def cell(text, n=220):
    text = " ".join(str(text or "").split()).replace("|", "/")
    return text if len(text) <= n else text[:n - 3].rstrip() + "..."


def sev(rec):
    """The score cell of a record's row; "-" when the database gives none."""
    return f"{rec.get('cvss_base_score') or ''} {rec.get('cvss_base_severity') or ''}".strip() or "-"


def score(rec):
    try:
        return float(rec.get("cvss_base_score") or 0)
    except ValueError:
        return 0.0


def main():
    ap = argparse.ArgumentParser(description="The software list of a build and its vulnerability check.")
    ap.add_argument("build", nargs="?", default="build", help="the build dir (default build)")
    ap.add_argument("--out", help="the record's folder (default test-reports/sbom/<version>/)")
    ap.add_argument("--no-check", action="store_true", help="write the list only")
    ap.add_argument("--no-sync", action="store_true", help="use the database as this PC holds it")
    ap.add_argument("--strict", action="store_true",
                    help="a keyword match without a reason fails the run too")
    ap.add_argument("--exclusions", help="the reasons file (default excluded_cves.yaml in the repo root); "
                    "a build of another product keeps its own, e.g. the original WiCAN's")
    args = ap.parse_args()

    # everything below needs the tool's own environment (PyYAML among it)
    if os.path.normcase(os.path.abspath(sys.executable)) != os.path.normcase(os.path.abspath(VENV_PY)):
        try:
            ensure_venv()
        except (subprocess.CalledProcessError, OSError) as e:
            die(f"the tool's environment could not be made: {e}")
        sys.exit(subprocess.call([VENV_PY, os.path.abspath(__file__)] + sys.argv[1:]))

    if args.exclusions:
        global EXCLUSIONS
        EXCLUSIONS = os.path.abspath(args.exclusions)

    bdir = args.build if os.path.isabs(args.build) else os.path.join(ROOT, args.build)
    desc_path = os.path.join(bdir, "project_description.json")
    try:
        image = fw_bin.resolve(args.build)
        elf = fw_bin.resolve(args.build, "elf")
        with open(desc_path, encoding="utf-8") as f:
            desc = json.load(f)
    except (FileNotFoundError, OSError) as e:
        die(str(e))
    version = desc.get("project_version", "unknown")
    out = args.out or os.path.join(ROOT, "test-reports", "sbom", version)
    out = out if os.path.isabs(out) else os.path.join(ROOT, out)
    os.makedirs(out, exist_ok=True)
    stem = os.path.splitext(os.path.basename(image))[0]
    spdx = os.path.join(out, stem + ".spdx.json")
    check_json = os.path.join(out, "check.json")
    report_md = os.path.join(out, "REPORT.md")

    image_sha = sha256(image)
    print(f"sbom: {os.path.basename(image)} ({os.path.getsize(image)} B, sha256 {image_sha[:16]}), "
          f"version {version}")

    # ---- the reasons, and the symbols they rest on ----------------------------------
    excl = load_exclusions()
    stale = []
    if any(e["not_linked"] for e in excl.values()):
        symbols = elf_symbols(elf)
        for cve, e in sorted(excl.items()):
            for prefix in e["not_linked"]:
                hit = sorted(s for s in symbols if s.startswith(prefix))
                if hit:
                    stale.append((cve, prefix, hit))
    for cve, prefix, hit in stale:
        print(f"sbom: the reason of {cve} no longer holds: the image links "
              f"{len(hit)} symbol(s) that start with {prefix!r} ({', '.join(hit[:3])})")

    # ---- the list ---------------------------------------------------------------------
    r = tool(["create", "--rem-unused", "--rem-config", "--format", "spdx-json",
              "-o", spdx, desc_path])
    if r.returncode != 0 or not os.path.isfile(spdx):
        die(f"esp-idf-sbom create failed (exit {r.returncode})")
    with open(spdx, encoding="utf-8") as f:
        doc = json.load(f)
    packages = doc.get("packages", [])
    print(f"sbom: the list holds {len(packages)} packages: {os.path.relpath(spdx, ROOT)}")
    if args.no_check:
        return 1 if stale else 0

    # ---- the check ---------------------------------------------------------------------
    cmd = ["check", "--local-db", "--extended-scan", "--format", "json", "-o", check_json]
    if args.no_sync:
        cmd += ["--no-sync-db", "--no-sync-excluded-cves"]
    r = tool(cmd + [spdx])
    if not os.path.isfile(check_json) or r.returncode not in (0, 1):
        die(f"esp-idf-sbom check failed (exit {r.returncode})")
    with open(check_json, encoding="utf-8") as f:
        chk = json.load(f)
    recs = chk.get("records", [])

    def of(kind):
        return sorted((x for x in recs if x.get("vulnerable") == kind),
                      key=lambda x: (-score(x), x.get("pkg_name", ""), x.get("cve_id", "")))

    def watched(x):
        return (excl.get(x.get("cve_id")) or {}).get("watch", "")

    def other_product(x):
        # a one-line entry: esp-idf-sbom applies those of its own list only,
        # so this file's are applied here, and to keyword matches alone
        e = excl.get(x.get("cve_id")) or {}
        return bool(e) and not e["scoped"] and not e["watch"]

    excluded = of("EXCLUDED")
    open_ = [x for x in of("YES") + of("MAYBE") if watched(x)]
    yes = [x for x in of("YES") if not watched(x)]
    maybe = [x for x in of("MAYBE") if not watched(x) and not other_product(x)]
    checked = sorted({(x["pkg_name"], x["pkg_version"]) for x in recs
                      if x.get("vulnerable") != "SKIPPED"})
    skipped = sorted({x["pkg_name"] for x in recs if x.get("vulnerable") == "SKIPPED"})
    third = [n for n in skipped if not n.startswith(("component-", "project-"))]
    seen = {x.get("cve_id") for x in recs}
    dismissed = sorted((c, e) for c, e in excl.items() if not e["scoped"] and not e["watch"])
    unused = sorted(c for c, e in excl.items() if (e["scoped"] or e["watch"]) and c not in seen)

    failed = bool(yes) or bool(stale) or (args.strict and bool(maybe))
    verdict = "FAIL" if failed else "PASS"

    # ---- the record --------------------------------------------------------------------
    L = []
    L.append(f"# Software list and vulnerability check: {desc.get('project_name')} {version}")
    L.append("")
    L.append(f"**{verdict}**: {len(yes)} finding(s) nobody has judged, {len(open_)} open, "
             f"{len(excluded)} not affected (with a reason), {len(maybe)} keyword match(es) to read"
             + (f", {len(stale)} reason(s) that no longer hold" if stale else "") + ".")
    L.append("")
    L.append("| | |")
    L.append("|---|---|")
    L.append(f"| Image | `{os.path.basename(image)}`, {os.path.getsize(image)} B |")
    L.append(f"| Image sha256 | `{image_sha}` |")
    L.append(f"| Checked on | {datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %z')} |")
    L.append(f"| Database | {cell(chk.get('database'), 400)} |")
    L.append(f"| Tool | esp-idf-sbom {chk.get('tool', {}).get('version')} |")
    L.append(f"| Software list | `{os.path.basename(spdx)}`, {len(packages)} packages, sha256 `{sha256(spdx)}` |")
    L.append(f"| Reasons | `excluded_cves.yaml`"
             + (f", sha256 `{sha256(EXCLUSIONS)}`" if os.path.isfile(EXCLUSIONS) else " (none)") + " |")
    L.append("")
    if stale:
        L.append("## Reasons that no longer hold")
        L.append("")
        for cve, prefix, hit in stale:
            L.append(f"- {cve}: its reason says nothing that starts with `{prefix}` is in the image, "
                     f"and the image links {', '.join('`' + h + '`' for h in hit[:6])}.")
        L.append("")
    L.append(f"## Findings nobody has judged ({len(yes)})")
    L.append("")
    if yes:
        L.append("| CVE | Component | Score | What it is |")
        L.append("|---|---|---|---|")
        for x in yes:
            L.append(f"| [{x['cve_id']}]({x.get('cve_link')}) | {x['pkg_name']} {x['pkg_version']} | "
                     f"{sev(x)} | {cell(x.get('cve_desc'))} |")
    else:
        L.append("None.")
    L.append("")
    L.append(f"## Open ({len(open_)})")
    L.append("")
    L.append("Entries that affect the firmware, or that could not be judged yet. Each stays here "
             "until it is fixed or gets a reason.")
    L.append("")
    if open_:
        L.append("| CVE | Component | Score | What it is | Where it stands |")
        L.append("|---|---|---|---|---|")
        for x in open_:
            L.append(f"| [{x['cve_id']}]({x.get('cve_link')}) | {x['pkg_name']} {x['pkg_version']} | "
                     f"{sev(x)} | {cell(x.get('cve_desc'))} | "
                     f"{cell(watched(x), 600)} |")
    else:
        L.append("None.")
    L.append("")
    L.append(f"## Not affected, with a reason ({len(excluded)})")
    L.append("")
    if excluded:
        L.append("| CVE | Component | Score | Why the product is not affected |")
        L.append("|---|---|---|---|")
        for x in excluded:
            L.append(f"| [{x['cve_id']}]({x.get('cve_link')}) | {x['pkg_name']} {x['pkg_version']} | "
                     f"{sev(x)} | "
                     f"{cell(x.get('exclude_reason') or x.get('vex_detail'), 600)} |")
    else:
        L.append("None.")
    L.append("")
    L.append(f"## Keyword matches to read ({len(maybe)})")
    L.append("")
    L.append("Entries the database holds no version data for yet, found by a component's name in "
             "their text. Read each one: an entry of another product gets one line in "
             "`excluded_cves.yaml`, an entry about a component of the firmware gets a reason or a fix.")
    L.append("")
    if maybe:
        L.append("| CVE | Found for | Score | What it is |")
        L.append("|---|---|---|---|")
        for x in maybe:
            L.append(f"| [{x['cve_id']}]({x.get('cve_link')}) | {x['pkg_name']} {x['pkg_version']} | "
                     f"{sev(x)} | {cell(x.get('cve_desc'))} |")
    else:
        L.append("None.")
    L.append("")
    L.append(f"## Entries of other products, dismissed ({len(dismissed)})")
    L.append("")
    if dismissed:
        L.append("Keyword matches that somebody has read: the entry is about another product. "
                 "The list is `excluded_cves.yaml`'s; one that this check did not find any more "
                 "is marked.")
        L.append("")
        for cve, e in dismissed:
            L.append(f"- {cve}: {cell(e['reason'], 300)}" + ("" if cve in seen else " (not found any more)"))
    else:
        L.append("None.")
    L.append("")
    L.append(f"## What was checked ({len(checked)} components)")
    L.append("")
    L.append(", ".join(f"{n} {v}" for n, v in checked) + ".")
    L.append("")
    L.append(f"Not checkable (the list gives them no database name): {len(skipped)} packages, "
             f"{len(skipped) - len(third)} of them components of ESP-IDF and of the firmware itself. "
             "The others: "
             + (", ".join(third) if third else "none") + ".")
    if unused:
        L.append("")
        L.append("Reasons in `excluded_cves.yaml` that matched nothing in this check (a fixed "
                 "version, or an entry the database withdrew): " + ", ".join(unused) + ".")
    L.append("")
    with open(report_md, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L))

    for x in yes:
        print(f"sbom: NOT JUDGED {x['cve_id']}  {x['pkg_name']} {x['pkg_version']}  "
              f"{x.get('cvss_base_score')} {x.get('cvss_base_severity')}  {cell(x.get('cve_desc'), 90)}")
    for x in open_:
        print(f"sbom: open       {x['cve_id']}  {x['pkg_name']} {x['pkg_version']}  "
              f"{x.get('cvss_base_score')} {x.get('cvss_base_severity')}  {cell(watched(x), 90)}")
    for x in maybe:
        print(f"sbom: to read    {x['cve_id']}  {x['pkg_name']} {x['pkg_version']}  "
              f"{cell(x.get('cve_desc'), 90)}")
    print(f"sbom: the record: {os.path.relpath(report_md, ROOT)}")
    print(f"SBOM {verdict}: {len(yes)} finding(s) nobody has judged, {len(open_)} open, "
          f"{len(excluded)} not affected, {len(maybe)} keyword match(es) to read, "
          f"{len(checked)} components checked")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
