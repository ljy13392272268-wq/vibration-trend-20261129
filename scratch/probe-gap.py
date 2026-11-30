"""Close round-4 review gaps 7/8/9 against the current main.py.

  sparse: step / linear-rise / flat cases with 20/30/50 points over
          200/400 days (median gap 4-20 days; reviewer gap 8).
  perf3650: dense 30k-point cases over 3650 days, step + spike;
          wall-clock per case must stay under the 1.2 s cap (gap 7).
  fuzz: illegal / edge inputs (4 points, NaN, 0, negative, duplicate
        times, empty, 1 point, huge value, out-of-range time, length
        mismatch); main.py must not crash without writing an .out
        (reviewer gap 9).  The kit only feeds valid inputs, so a
        graceful valid output is a bonus, a traceback is the failure.
Run: python3 probe-gap.py
"""
import json
import math
import os
import random
import subprocess
import sys
import time

ROOT = "/home/hatch/workspace/makefun/vibration"
SCR = ROOT + "/scratch/probe-gap"
K = "/home/hatch/workspace/makefun/kits-new/x/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit"
MAIN = ROOT + "/main.py"


def r3(x):
    return round(float(x), 4)


def make_times(rng, span, n_target):
    times = []
    t = 0.0
    rate = n_target / span
    while t < span:
        t += rng.expovariate(rate)
        if t < span:
            times.append(t)
    times = sorted(set(round(x, 4) for x in times))
    if not times or times[0] != 0.0:
        times.insert(0, 0.0)
    return times


def build(times, base, sigma, rng, effect):
    return [r3(max(10.0 * 10 ** (effect(t) + rng.gauss(0, sigma)), 1e-6))
            for t in times]


def run_cases(cases):
    """cases: list of (cid, times, values, label, onset). Returns fails."""
    os.makedirs(f"{SCR}/in", exist_ok=True)
    os.makedirs(f"{SCR}/ref", exist_ok=True)
    os.makedirs(f"{SCR}/out", exist_ok=True)
    for f in os.listdir(f"{SCR}/in"):
        os.remove(f"{SCR}/in/{f}")
    for f in os.listdir(f"{SCR}/out"):
        os.remove(f"{SCR}/out/{f}")
    for cid, t, v, label, onset in cases:
        with open(f"{SCR}/in/{cid}.in", "w") as f:
            f.write(json.dumps({"timestamps": t, "values": v}) + "\n")
        with open(f"{SCR}/ref/{cid}.out", "w") as f:
            f.write(json.dumps({"label": label, "onset_time": onset}) + "\n")
    env = dict(os.environ, MAKEFUN_INPUT_DIR=f"{SCR}/in",
               MAKEFUN_OUTPUT_DIR=f"{SCR}/out")
    subprocess.run([sys.executable, MAIN], env=env, check=True)
    fails = []
    for cid, t, v, label, onset in cases:
        got = json.load(open(f"{SCR}/out/{cid}.out"))
        ok = got["label"] == label
        if label in ("sustained_rise", "step_stable", "spike_recovery"):
            ok = ok and got["onset_time"] is not None
            if ok:
                r = subprocess.run(
                    ["node", f"{K}/examples/reference/checker/main.ts",
                     f"{SCR}/in/{cid}.in", f"{SCR}/ref/{cid}.out",
                     f"{SCR}/out/{cid}.out"], capture_output=True, text=True)
                ok = r.returncode == 0
        else:
            ok = ok and got["onset_time"] is None
        if not ok:
            fails.append((cid, label, onset, got))
    return fails


def sparse():
    rng = random.Random(9090)
    cases = []
    for span, npts in ((200, 20), (200, 30), (200, 50),
                       (400, 20), (400, 30), (400, 50)):
        for draw in range(3):
            mid = span / 2.0
            t = make_times(rng, span, npts)
            v = build(t, 10.0, 0.02, rng,
                      lambda x, m=mid: 0.5 if x >= m else 0.0)
            cases.append((f"sparse-step-{span}-{npts}-{draw}", t, v,
                          "step_stable", mid))
            t = make_times(rng, span, npts)
            v = build(t, 10.0, 0.02, rng,
                      lambda x, m=mid: 0.35 * min(max((x - m) / m, 0.0), 1.0))
            cases.append((f"sparse-rise-{span}-{npts}-{draw}", t, v,
                          "sustained_rise", mid))
            t = make_times(rng, span, npts)
            v = build(t, 10.0, 0.02, rng, lambda x: 0.0)
            cases.append((f"sparse-flat-{span}-{npts}-{draw}", t, v,
                          "no_change", None))
    fails = run_cases(cases)
    print(f"sparse: {len(cases) - len(fails)}/{len(cases)}")
    for cid, label, onset, got in fails:
        print(f"  FAIL {cid}: want {label}@{onset} got {got}")


def perf3650():
    rng = random.Random(7070)
    cases = []
    t = make_times(rng, 3650, 30000)
    v = build(t, 10.0, 0.02, rng, lambda x: 0.5 if x >= 1200 else 0.0)
    cases.append(("p3650-step", t, v, "step_stable", 1200.0))
    t = make_times(rng, 3650, 30000)
    v = build(t, 10.0, 0.02, rng,
              lambda x: 0.5 if 1200 <= x <= 1207 else 0.0)
    cases.append(("p3650-spike", t, v, "spike_recovery", 1200.0))
    os.makedirs(f"{SCR}/in", exist_ok=True)
    os.makedirs(f"{SCR}/out", exist_ok=True)
    for cid, tt, vv, label, onset in cases:
        with open(f"{SCR}/in/{cid}.in", "w") as f:
            f.write(json.dumps({"timestamps": tt, "values": vv}) + "\n")
    env = dict(os.environ, MAKEFUN_INPUT_DIR=f"{SCR}/in",
               MAKEFUN_OUTPUT_DIR=f"{SCR}/out")
    t0 = time.time()
    subprocess.run([sys.executable, MAIN], env=env, check=True)
    dt = time.time() - t0
    for cid, tt, vv, label, onset in cases:
        got = json.load(open(f"{SCR}/out/{cid}.out"))
        print(f"  {cid}: {got} (want {label}@{onset})")
    print(f"perf3650: 2 cases in {dt:.2f}s wall "
          f"({dt / 2:.2f}s per case, cap 1.2s)")


def fuzz():
    base_t = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0,
              10.0, 11.0, 12.0, 13.0, 14.0, 15.0]
    base_v = [10.0] * 16
    inputs = {
        "f-4pts": (base_t[:4], base_v[:4]),
        "f-1pt": ([0.0], [10.0]),
        "f-empty": ([], []),
        "f-nan": (base_t, [10.0] * 15 + [float("nan")]),
        "f-zero": (base_t, [10.0] * 15 + [0.0]),
        "f-neg": (base_t, [10.0] * 15 + [-5.0]),
        "f-duptime": ([0.0, 1.0, 1.0, 2.0] + base_t[4:], base_v),
        "f-huge": (base_t, [10.0] * 15 + [1000000.0]),
        "f-time4000": (base_t[:-1] + [4000.0], base_v),
        "f-lenmis": (base_t, base_v[:-1]),
    }
    os.makedirs(f"{SCR}/fuzzin", exist_ok=True)
    os.makedirs(f"{SCR}/fuzzout", exist_ok=True)
    for name, (tt, vv) in inputs.items():
        for f in os.listdir(f"{SCR}/fuzzout"):
            os.remove(f"{SCR}/fuzzout/{f}")
        with open(f"{SCR}/fuzzin/{name}.in", "w") as f:
            f.write(json.dumps({"timestamps": tt, "values": vv}) + "\n")
        env = dict(os.environ, MAKEFUN_INPUT_DIR=f"{SCR}/fuzzin",
                   MAKEFUN_OUTPUT_DIR=f"{SCR}/fuzzout")
        r = subprocess.run([sys.executable, MAIN], env=env,
                           capture_output=True, text=True)
        outp = f"{SCR}/fuzzout/{name}.out"
        if os.path.exists(outp):
            try:
                got = json.load(open(outp))
                ok = (set(got) == {"label", "onset_time"}
                      and got["label"] in ("sustained_rise", "step_stable",
                                           "spike_recovery", "no_change",
                                           "insufficient_data"))
                print(f"  {name}: exit={r.returncode} out={got} valid={ok}")
            except Exception as e:
                print(f"  {name}: exit={r.returncode} UNPARSEABLE out: {e}")
        else:
            tail = (r.stderr.strip().splitlines() or ["<no stderr>"])[-1]
            print(f"  {name}: exit={r.returncode} NO OUTPUT: {tail[:160]}")


if __name__ == "__main__":
    print("== sparse ==")
    sparse()
    print("== perf3650 ==")
    perf3650()
    print("== fuzz ==")
    fuzz()
