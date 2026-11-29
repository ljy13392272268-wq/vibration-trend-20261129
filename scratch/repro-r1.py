"""Reproduce Doubao round-1 P0 counterexamples + P1 spot checks against v1.

Builds the exact shapes the reviewer described (all sigma=0.02 dex log
noise, base=10.0 unless noted), runs main.py through the real file
interface, and scores label+onset with the kit checker where a change
label is expected. Run: python3 repro-r1.py
"""
import json, math, os, random, subprocess, sys

ROOT = "/home/hatch/workspace/makefun/vibration"
SCR = ROOT + "/scratch/repro-r1"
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
    vals = []
    for t in times:
        v = base * 10 ** (effect(t) + rng.gauss(0, sigma))
        vals.append(r3(max(v, 1e-6)))
    return vals


def case(cid, times, values, label, onset):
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
    rng = random.Random(1234)
    truths = {}

    # ---- P0-1a: step +0.8 dex at day 45, 110 pts, no floor
    t = make_times(rng, 90, 110)
    v = build(t, 10.0, 0.02, rng, lambda x: 0.8 if x >= 45 else 0.0)
    truths["r01"] = case("r01", t, v, "step_stable", 45.0)

    # ---- P0-1b: spike +0.8 dex days 45-53, 120 pts, no floor
    t = make_times(rng, 90, 120)
    v = build(t, 10.0, 0.02, rng, lambda x: 0.8 if 45 <= x <= 53 else 0.0)
    truths["r02"] = case("r02", t, v, "spike_recovery", 45.0)

    # ---- P0-2a: finite ramp 0.30 dex over 20 days from day 30, then plateau
    def ramp(x):
        if x < 30:
            return 0.0
        if x <= 50:
            return 0.30 * (x - 30) / 20.0
        return 0.30
    t = make_times(rng, 90, 110)
    v = build(t, 10.0, 0.02, rng, ramp)
    truths["r03"] = case("r03", t, v, "step_stable", 30.0)

    # ---- P0-2b: step +0.5 at day 55, no readings 40-55
    t = [x for x in make_times(rng, 90, 110) if not (40 <= x <= 55)]
    v = build(t, 10.0, 0.02, rng, lambda x: 0.5 if x >= 55 else 0.0)
    truths["r04"] = case("r04", t, v, "step_stable", 55.0)

    # ---- P0-3a: op block +0.25 days 20-45, spike +0.8 days 45-53
    def op_spike(x):
        if 20 <= x < 45:
            return 0.25
        if 45 <= x <= 53:
            return 0.8
        return 0.0
    t = make_times(rng, 90, 120)
    v = build(t, 10.0, 0.02, rng, op_spike)
    truths["r05"] = case("r05", t, v, "spike_recovery", 45.0)

    # ---- P0-3b: 0.6 dex tau=2.5d exponential-decay restart transient, 10 days
    def transient(x):
        if 30 <= x <= 40:
            return 0.6 * math.exp(-(x - 30) / 2.5)
        return 0.0
    t = make_times(rng, 90, 110)
    v = build(t, 10.0, 0.02, rng, transient)
    truths["r06"] = case("r06", t, v, "no_change", None)

    # ---- P0-4: sparse rule C, only 2 elevated readings at 85/90, +0.25 dex
    t = make_times(rng, 90, 100)
    t = sorted(set(t + [85.0, 90.0]))
    v = build(t, 10.0, 0.02, rng, lambda x: 0.25 if x in (85.0, 90.0) else 0.0)
    truths["r07"] = case("r07", t, v, "insufficient_data", None)

    # ---- P0-5: step +0.3 at 45, op block +0.25 for 2 days every 10 days
    def step_op(x):
        e = 0.3 if x >= 45 else 0.0
        if (x % 10.0) < 2.0:
            e += 0.25
        return e
    t = make_times(rng, 90, 110)
    v = build(t, 10.0, 0.02, rng, step_op)
    truths["r08"] = case("r08", t, v, "step_stable", 45.0)

    # ---- P1-1: long span 3650d, 7-day 0.5 dex spike.  Dense sampling
    # on purpose: the spike must hold enough readings to be a spike
    # at all, so this isolates the grid (a sparse 400-reading version
    # only puts ~1 reading in the spike and tests sampling, not the
    # grid).  3000 readings over 3650d gives ~6 readings in 7 days.
    t = make_times(rng, 3650, 3000)
    v = build(t, 10.0, 0.02, rng, lambda x: 0.5 if 1800 <= x <= 1807 else 0.0)
    truths["p11"] = case("p11", t, v, "spike_recovery", 1800.0)

    # ---- P1-2: early step, 365d span, +0.5 at day 15
    t = make_times(rng, 365, 120)
    v = build(t, 10.0, 0.02, rng, lambda x: 0.5 if x >= 15 else 0.0)
    truths["p12"] = case("p12", t, v, "step_stable", 15.0)

    # ---- P1-3: slow rise 0.12 dex / 90d from 0
    t = make_times(rng, 90, 110)
    v = build(t, 10.0, 0.02, rng, lambda x: 0.12 * x / 90.0)
    truths["p13"] = case("p13", t, v, "sustained_rise", 0.0)

    # ---- P1-4a: 50 readings, all floor.  Explicit times: the case is
    # about the all-floor shape, not the sampling, so it must not
    # depend on the shared rng state.
    t = [i * 1.8 for i in range(50)]
    v = [r3(0.1 * 10 ** rng.gauss(0, 0.05)) for _ in t]
    truths["p14a"] = case("p14a", t, v, "insufficient_data", None)

    # ---- P1-4b: 14 active + 1 floor.  Exactly 15 readings, so the
    # single floor reading takes the active count to 14 < 15 (rule A).
    t = [i * 6.0 for i in range(15)]
    v = [r3(10.0 * 10 ** rng.gauss(0, 0.02)) for _ in t]
    v[7] = r3(0.1 * 10 ** rng.gauss(0, 0.05))
    truths["p14b"] = case("p14b", t, v, "insufficient_data", None)

    # ---- P1-5a: 6d transient decaying to a +0.4 step, onset 30
    def tr_step6(x):
        if x < 30:
            return 0.0
        return 0.4 + 0.2 * math.exp(-(x - 30) / 2.0)
    t = make_times(rng, 90, 110)
    v = build(t, 10.0, 0.02, rng, tr_step6)
    truths["p15a"] = case("p15a", t, v, "step_stable", 30.0)

    # ---- P1-5b: 15d transient decaying to a +0.4 step, onset 30
    def tr_step15(x):
        if x < 30:
            return 0.0
        return 0.4 + 0.2 * math.exp(-(x - 30) / 5.0)
    t = make_times(rng, 90, 110)
    v = build(t, 10.0, 0.02, rng, tr_step15)
    truths["p15b"] = case("p15b", t, v, "step_stable", 30.0)

    # ---- P1-6: step +0.4 at 45, op +0.2 every 10 days
    def step_op2(x):
        e = 0.4 if x >= 45 else 0.0
        if (x % 10.0) < 2.0:
            e += 0.2
        return e
    t = make_times(rng, 90, 110)
    v = build(t, 10.0, 0.02, rng, step_op2)
    truths["p16"] = case("p16", t, v, "step_stable", 45.0)

    with open(f"{SCR}/truths.json", "w") as f:
        json.dump(truths, f, indent=1)

    env = dict(os.environ, MAKEFUN_INPUT_DIR=f"{SCR}/in",
               MAKEFUN_OUTPUT_DIR=f"{SCR}/out")
    os.makedirs(f"{SCR}/out", exist_ok=True)
    subprocess.run([sys.executable, f"{ROOT}/main.py"], env=env, check=True)

    n_pass = 0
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
                if r.returncode != 0:
                    detail += " | " + (r.stdout + r.stderr).strip().split("\n")[-1]
        else:
            ok = ok and got["onset_time"] is None
            detail = "onset None" if got["onset_time"] is None else "onset set!"
        n_pass += 1 if ok else 0
        print(f"{'PASS' if ok else 'FAIL'} {cid}: want {ref['label']} "
              f"{ref['onset_time']} got {got['label']} {got['onset_time']} "
              f"[{detail}]")
    print(f"TOTAL {n_pass}/{len(truths)}")


if __name__ == "__main__":
    main()
