#!/usr/bin/env python3
"""What a power-cut run left: the counts of its cuts.jsonl (the records
log_powercut_bench.py writes since 2026-12-04) and, with --recover, what the
PC-side tool makes of every file a cut damaged (kept in the run's folder as
C<nnn>_<name>).

  python tools/testbench/system/log_powercut_analyse.py <run folder> [--recover]
"""
import collections
import json
import math
import os
import sqlite3
import statistics
import subprocess
import sys
import tempfile

CHUNK = 256


def wilson(k, n, z=1.96):
    """The 95 % range for a share of k in n."""
    if not n:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def share(k, n):
    lo, hi = wilson(k, n)
    return f"{k} of {n} ({100 * k / n:.0f} %, 95 % range {100 * lo:.0f} to {100 * hi:.0f} %)" if n else "0 of 0"


def med(xs):
    xs = list(xs)
    return "-" if not xs else f"median {statistics.median(xs):.0f}, {min(xs)} to {max(xs)}"


def walk_rows(path):
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            # row by row, as the bench reads it (a COUNT(*) gives up where a walk still reads)
            n = sum(1 for _ in con.execute("SELECT rowid FROM frames NOT INDEXED ORDER BY rowid"))
            try:
                ok = "; ".join(str(r[0]) for r in con.execute("PRAGMA integrity_check(5)"))
            except sqlite3.Error as e:
                ok = f"the check failed: {e}"
            return n, ok
        finally:
            con.close()
    except sqlite3.Error as e:
        return None, str(e)


def main():
    folder = sys.argv[1]
    recover = "--recover" in sys.argv
    cuts = [json.loads(ln) for ln in open(os.path.join(folder, "cuts.jsonl"), encoding="utf-8") if ln.strip()]
    done = [c for c in cuts if c.get("verdict")]
    n = len(done)
    clean = [c for c in done if c["verdict"] == "clean"]
    noticed = [c for c in done if c["verdict"] == "noticed"]
    silent = [c for c in done if c["verdict"] == "silent"]
    hurt = noticed + silent
    print(f"{n} cuts judged, load {sorted({c.get('load') for c in done})}")
    print(f"  clean:   {share(len(clean), n)}")
    print(f"  damaged: {share(len(hurt), n)}")
    print(f"    noticed by the unit (set aside, copied): {share(len(noticed), n)}")
    print(f"    silent:                                  {share(len(silent), n)}")
    committed = [c for c in done if c.get("counted")]
    print(f"  cuts behind at least one commit of this file's opening: {len(committed)}; "
          f"damaged among them: {share(len([c for c in committed if c['verdict'] != 'clean']), len(committed))}")
    idle = [c for c in done if not c.get("counted")]
    if idle:
        print(f"  cuts before any commit: {len(idle)}; damaged among them: "
              f"{share(len([c for c in idle if c['verdict'] != 'clean']), len(idle))}")

    lost = [c for c in hurt if c.get("lost")]
    print(f"\nrows the unit had counted as written and that are not in the file it left:")
    print(f"  cuts with such a loss: {share(len(lost), n)}; rows lost per such cut: {med(c['lost'] for c in lost)}; "
          f"in all {sum(c['lost'] for c in lost)} rows")
    print(f"    of them silent {len([c for c in lost if c['verdict'] == 'silent'])}, "
          f"noticed {len([c for c in lost if c['verdict'] == 'noticed'])}")
    unknown = [c["cut"] for c in hurt if c.get("lost") is None]
    if unknown:
        print(f"  cuts where the loss cannot be told (no rows readable): {unknown}")

    bad_check = [c for c in silent if c.get("integrity") != "ok"]
    idx_only = [c for c in bad_check if c.get("reindex") == "ok"]
    deeper = [c for c in bad_check if c.get("reindex") != "ok"]
    no_time = [c for c in silent if str(c.get("by_time", "")).startswith("error")]
    wrong_time = [c for c in silent if c.get("by_time") not in ("ok", "") and c not in no_time]
    print(f"\nthe {len(silent)} silent ones:")
    print(f"  fail the integrity check: {len(bad_check)}; whole again after REINDEX (the time index only): "
          f"{len(idx_only)}; more than the index: {len(deeper)}")
    print(f"  a read by time fails with an error: {len(no_time)}; gives another row count than the table: {len(wrong_time)}")
    print(f"  pass the integrity check and still fail a check of the bench: {len(silent) - len(bad_check)}")
    kinds = collections.Counter()
    for c in hurt:
        for p in c.get("problems") or []:
            head = p.split(":")[0] if p.startswith("integrity") else " ".join(w for w in p.split() if not w.isdigit())[:60]
            if p.startswith("integrity"):
                head = "integrity: " + ("index" if "index" in p and "tree page" not in p and "Rowid" not in p
                                          else "table or tree")
            kinds[(c["verdict"], head)] += 1
    for (v, k), m in sorted(kinds.items(), key=lambda kv: -kv[1]):
        print(f"    {m:3d}  {v}: {k}")

    print(f"\nthe {len(noticed)} the unit noticed:")
    for c in noticed:
        a = c.get("aside_pc") or {}
        print(f"  C{c['cut']:03d}: counted {c.get('counted')}, the copy holds {c.get('rows')} rows "
              f"({c.get('at_cut')} of this opening at the cut, lost {c.get('lost')}), its check {c.get('integrity')!r}; "
              f"set aside: {[(f, d.get('rows'), d.get('integrity', '')[:40]) for f, d in a.items()]}; "
              f"problems {c.get('problems')}")

    inflight = [c["at_cut"] - c["counted"] for c in clean if c.get("counted") is not None and c.get("at_cut") is not None]
    if inflight:
        some = [x for x in inflight if x > 0]
        print(f"\nclean cuts: rows of the batch in flight that are in the file: in {len(some)} of {len(inflight)} files "
              f"({med(some)} rows): a batch is not all or nothing")
    first = [c["first_commit_s"] for c in done if c.get("first_commit_s") is not None]
    if first:
        print(f"the unit's first commit of a burst came after {statistics.median(first):.1f} s (median; "
              f"{min(first):.1f} to {max(first):.1f})")
    backs = [c["back_s"] for c in done if c.get("back_s") is not None]
    if backs:
        print(f"back after a cut: median {statistics.median(backs):.1f} s, longest {max(backs):.1f} s; "
              f"reset reasons {dict(collections.Counter(str(c.get('reset')) for c in done))}")
    both = [c for c in done if c.get("at_cut_by_frames") is not None and c.get("at_cut_by_clock") is not None]
    if both:
        apart = [c["cut"] for c in both if c["at_cut_by_frames"] != c["at_cut_by_clock"]]
        print(f"rows from before the cut, by the frames and by the clock: the same in {len(both) - len(apart)} of {len(both)}"
              + (f"; apart in {apart}" if apart else ""))
    went = [c for c in silent if c.get("went_on")]
    print(f"the unit went on writing in the damaged file: {len(went)} of {len(silent)} silent cuts")
    lines = collections.Counter()
    for c in hurt:
        for ln in c.get("lines") or []:
            words = ln.split(": ", 1)[-1]
            lines[(c["verdict"], " ".join(w for w in words.split() if not any(ch.isdigit() for ch in w))[:90])] += 1
    print("what the unit logged (W and E lines of the logger) behind a damaged file:")
    for (v, k), m in sorted(lines.items(), key=lambda kv: -kv[1])[:12]:
        print(f"    {m:3d}  {v}: {k}")

    if recover:
        tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "db_recover.py")
        print("\ntools/db_recover.py on every kept file:")
        tally = collections.Counter()
        for f in sorted(os.listdir(folder)):
            if not f.startswith("C") or f.endswith(".jsonl"):
                continue
            src = os.path.join(folder, f)
            have, _ = walk_rows(src)
            tmp = tempfile.mkdtemp(prefix="pc_rec_")
            out = os.path.join(tmp, "out.db")
            work = os.path.join(tmp, f)
            with open(src, "rb") as a, open(work, "wb") as b:
                b.write(a.read())
            r = subprocess.run([sys.executable, tool, work, out], capture_output=True, text=True, timeout=900)
            got, check = walk_rows(out) if os.path.exists(out) else (None, "no output")
            verdict = ("every row a walk reads, the check ok" if got is not None and have is not None and got >= have
                       and check == "ok" else
                       f"fewer rows ({got} of {have})" if got is not None and have is not None and got < have else
                       f"rows {got}, walk {have}, check {check[:50]}")
            tally[("set aside" if f.endswith(".corrupt") else "file", verdict.split(" (")[0])] += 1
            print(f"  {f}: walk {have} rows, recovered {got}, check {check[:40]!r}"
                  + ("" if r.returncode == 0 else f"; exit {r.returncode}: {(r.stderr or r.stdout).strip()[-120:]}"))
        for (k, v), m in sorted(tally.items(), key=lambda kv: -kv[1]):
            print(f"    {m:3d}  {k}: {v}")


if __name__ == "__main__":
    main()
