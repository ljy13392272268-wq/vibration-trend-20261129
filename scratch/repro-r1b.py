"""Borderline follow-ups for round-1 P0-1a / P0-5 / P1-5 / P1-6.

P0-1a (step at 45/90) is a coin flip on the mask cliff: low_span vs
0.5*total_span depends on the last pre-step reading. Test step at 40
(unambiguous) and step at 45 across seeds. P0-5: denser op blocks.
P1-5: linear-decay transient variant.
"""
import json, math, os, random, subprocess, sys

ROOT = "/home/hatch/workspace/makefun/vibration"
SCR = ROOT + "/scratch/repro-r1b"
K = "/home/hatch/workspace/makefun/kits-new/x/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit"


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
    return [r3(max(base * 10 ** (effect(t) + rng.gauss(0, sigma)), 1e-6))
            for t in times]


def run_case(cid, times, values, label, onset):
    os.makedirs(f"{SCR}/in", exist_ok=True)
    os.makedirs(f"{SCR}/ref", exist_ok=True)
    with open(f"{SCR}/in/{cid}.in", "w") as f:
        f.write(json.dumps({"timestamps": times, "values": values}) + "\n")
    ref = {"label": label,
           "onset_time": (round(onset, 4) if onset is not None else None)}
    with open(f"{SCR}/ref/{cid}.out", "w") as f:
        f.write(json.dumps(ref) + "\n")
    return ref


def main():
    truths = {}
    # step at 40/90 (clearly early) and step at 45/90 across 5 seeds
    for i, seed in enumerate([11, 22, 33, 44, 55]):
        rng = random.Random(seed)
        t = make_times(rng, 90, 110)
        v = build(t, 10.0, 0.02, rng, lambda x: 0.8 if x >= 40 else 0.0)
        truths[f"s40-{i}"] = run_case(f"s40-{i}", t, v, "step_stable", 40.0)
    for i, seed in enumerate([11, 22, 33, 44, 55]):
        rng = random.Random(seed)
        t = make_times(rng, 90, 110)
        v = build(t, 10.0, 0.02, rng, lambda x: 0.8 if x >= 45 else 0.0)
        truths[f"s45-{i}"] = run_case(f"s45-{i}", t, v, "step_stable", 45.0)
    # P0-5 denser: 200 pts, step +0.3 at 45, op +0.25 2d/10d
    rng = random.Random(77)
    t = make_times(rng, 90, 200)

    def step_op(x):
        e = 0.3 if x >= 45 else 0.0
        if (x % 10.0) < 2.0:
            e += 0.25
        return e
    v = build(t, 10.0, 0.02, rng, step_op)
    truths["op-dense"] = run_case("op-dense", t, v, "step_stable", 45.0)
    # P1-5 linear decay transient 15d to +0.4 step, onset 30
    rng = random.Random(88)
    t = make_times(rng, 90, 110)

    def lin_tr(x):
        if x < 30:
            return 0.0
        if x < 45:
            return 0.6 - 0.2 * (x - 30) / 15.0
        return 0.4
    v = build(t, 10.0, 0.02, rng, lin_tr)
    truths["tr-lin15"] = run_case("tr-lin15", t, v, "step_stable", 30.0)

    env = dict(os.environ, MAKEFUN_INPUT_DIR=f"{SCR}/in",
               MAKEFUN_OUTPUT_DIR=f"{SCR}/out")
    os.makedirs(f"{SCR}/out", exist_ok=True)
    subprocess.run([sys.executable, f"{ROOT}/main.py"], env=env, check=True)
    for cid, ref in sorted(truths.items()):
        got = json.load(open(f"{SCR}/out/{cid}.out"))
        ok = got["label"] == ref["label"]
        detail = ""
        if ref["label"] in ("sustained_rise", "step_stable", "spike_recovery"):
            if got["onset_time"] is None:
                ok = False
                detail = "onset None"
            else:
                r = subprocess.run(
                    ["node", f"{K}/examples/reference/checker/main.ts",
                     f"{SCR}/in/{cid}.in", f"{SCR}/ref/{cid}.out",
                     f"{SCR}/out/{cid}.out"],
                    capture_output=True, text=True)
                ok = ok and r.returncode == 0
                detail = "checker " + ("PASS" if r.returncode == 0 else "FAIL")
        print(f"{'PASS' if ok else 'FAIL'} {cid}: want {ref['label']} "
              f"{ref['onset_time']} got {got['label']} {got['onset_time']} "
              f"[{detail}]")


if __name__ == "__main__":
    main()
