"""Guard-threshold sweep (round-4 P0): vary the _baseline_two_platform
depth guard over {0.65, 0.70, 0.75, 0.80, 0.85, 0.90, none} on top of
the current main.py (AVG-cap P1 fix).  Per threshold: pf3 192-case
matrix (reads the '== v4:' line), repro-r4 section A (restart steps),
repro-r3 total; six suites for 0.65/0.80/0.85 only.  Restores main.py
in a finally and verifies its md5.  Run: python3 sweep-guard.py
Results append to sweep-guard.log.  Takes ~15 min.
"""
import hashlib
import os
import re
import subprocess
import sys

ROOT = "/home/hatch/workspace/makefun/vibration"
SCR = ROOT + "/scratch"
MAIN = ROOT + "/main.py"
LOG = SCR + "/sweep-guard.log"

GUARD_OLD = "if m2 - m1 >= 0.65:"
GUARD_BLOCK = """    if m2 - m1 >= 0.65:
        # Depth guard (round-3 review P1-3): a first platform 0.65 dex
        # or more below the second reads as a floor whatever its span
        # -- the floor/step boundary is depth, not 10 days.  Costs a
        # genuine early step of 0.65+ dex, which then reads as floor
        # and is swallowed; the matrix below measures that trade.
        return _median(yw[k:])
"""


def md5(path):
    return hashlib.md5(open(path, "rb").read()).hexdigest()


def run(cmd, cwd=SCR):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return r.stdout + r.stderr


def grab(pat, text, default="?"):
    m = re.search(pat, text)
    return m.group(1) if m else default


def six_suites():
    out = {}
    for s, pat in (("check-dev.py", r"dev (\d+/\d+)"),
                   ("repro-r1.py", r"TOTAL (\d+/\d+)"),
                   ("repro-r1b.py", None),
                   ("repro-r2.py", r"repro-r2: (\d+/\d+)"),
                   ("evaluate.py", r"TOTAL (\d+/\d+)"),
                   ("evaluate2.py", r"TOTAL (\d+/\d+)")):
        t = run(["python3", s])
        if pat:
            out[s] = grab(pat, t)
        else:
            out[s] = f"{len(re.findall(r'^PASS', t, re.M))}/12"
    return out


def main():
    base = open(MAIN).read()
    assert GUARD_OLD in base, "guard literal not found in main.py"
    assert "(tau + onset) / 2.0 if _lag_capped" in base, "not the AVG-cap base"
    base_md5 = md5(MAIN)
    thresholds = ["0.65", "0.70", "0.75", "0.80", "0.85", "0.90", "none"]
    log = open(LOG, "a")
    try:
        for th in thresholds:
            if th == "none":
                assert GUARD_BLOCK in base, "guard block text mismatch"
                variant = base.replace(GUARD_BLOCK, "")
            else:
                variant = base.replace(GUARD_OLD, f"if m2 - m1 >= {th}:")
            open(MAIN, "w").write(variant)
            pf3 = run(["python3", "pf3-matrix.py"])
            r4 = run(["python3", "repro-r4.py"])
            r3 = run(["python3", "repro-r3.py"])
            line = (f"th={th} pf3={grab(r'== v4: (\d+/192)', pf3)} "
                    f"r4A={grab(r'A restart-step: (\d+/96)', r4)} "
                    f"r4B={grab(r'B linear-rise: (\d+/30)', r4)} "
                    f"r4C={grab(r'C accel-rise: (\d+/30)', r4)} "
                    f"r3={grab(r'repro-r3: (\d+/45)', r3)}")
            if th in ("0.65", "0.80", "0.85"):
                six = six_suites()
                tot = sum(int(v.split('/')[0]) for v in six.values())
                line += f" six={tot} {six}"
            print(line, flush=True)
            log.write(line + "\n")
            log.flush()
            # keep the per-cell pf3 breakdown for the finalists
            if th in ("0.80", "0.85"):
                log.write(f"--- pf3 cells th={th} ---\n")
                for ln in pf3.splitlines():
                    if ln.strip().startswith(("floor-", "step-")):
                        log.write(ln + "\n")
                log.write(f"--- broken vs 0.65-guard th={th} ---\n")
                tail = pf3.split("broken by guard:")[-1]
                log.write(tail.strip() + "\n")
                log.flush()
    finally:
        open(MAIN, "w").write(base)
        assert md5(MAIN) == base_md5, "main.py NOT restored!"
        print(f"main.py restored, md5 {base_md5}", flush=True)
        log.write(f"main.py restored, md5 {base_md5}\n")
        log.close()


if __name__ == "__main__":
    main()
