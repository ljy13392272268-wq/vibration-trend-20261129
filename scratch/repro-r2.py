"""Reproduce Doubao round-2 counterexamples against v2, then verify v3 fixes.

Builds the exact shapes the round-2 reviewer described (all sigma=0.02
dex log noise, base=10.0 unless noted), runs main.py through the real
file interface, and scores label+onset with the kit checker where a
change label is expected. Run: python3 repro-r2.py

Cases follow review-r2.md section 4 + section 9 acceptance matrix:
- lin90-02/03/05: slow linear rise, onset 25, 90d, 150 pts
- lin120-010..026: slow linear rise, onset 25, 120d
- decel-025/035/045: decelerating rise tau=25 (must NOT regress)
- twostage-*: two-stage rise (must NOT regress)
- ramp15..40: finite ramp step, onset 40 (r03 is ramp20/onset30 in repro-r1)
- early365: fair p12 -- 365d, 500 pts, onset 15, step 0.5
- pfloor08/10: prefix floor 0.8/1.0 dex for 10 days, then flat
- pfloor-step: prefix floor 0.8 + true step 0.30 at day 50
- spike4-3d / spike5-4d / spike5-5d / spike6-5d: short spike, exact counts
- spike5-2d: 5 readings / 2 days (reviewer P2 boundary, informational only)
- ruleC-dense: dense tail, weak tail level between dep and raw-tail bar (P2)
"""
import json, math, os, random, subprocess, sys

ROOT = "/home/hatch/workspace/makefun/vibration"
SCR = ROOT + "/scratch/repro-r2"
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


def spike_times(rng, span, n_out, win, n_in):
    """Uniform sampling outside the spike window + exactly n_in readings
    evenly spaced inside it (reviewer: 'precise elevated-reading counts,
    sampling avoids the spike window')."""
    t = []
    rate = n_out / span
    x = 0.0
    while x < span:
        x += rng.expovariate(rate)
        if x < span and not (win[0] - 0.5 <= x <= win[1] + 0.5):
            t.append(x)
    for k in range(n_in):
        t.append(win[0] + (win[1] - win[0]) * k / (n_in - 1)
                 if n_in > 1 else win[0])
    t = sorted(set(round(v, 4) for v in t))
    if not t or t[0] != 0.0:
        t.insert(0, 0.0)
    return t


def main():
    rng = random.Random(2026)
    truths = {}
    info = {}  # informational only, not counted in the score

    # ---- slow linear rise, 90d, onset 25, 150 pts
    for dex in (0.2, 0.3, 0.5):
        cid = f"lin90-{int(dex * 100):02d}"
        t = make_times(rng, 90, 150)
        rate = dex / 65.0
        v = build(t, 10.0, 0.02, rng,
                  lambda x, r=rate: r * (x - 25) if x >= 25 else 0.0)
        truths[cid] = case(cid, t, v, "sustained_rise", 25.0)

    # ---- slow linear rise, 120d, onset 25
    for dex in (0.10, 0.12, 0.14, 0.16, 0.18, 0.22, 0.26):
        cid = f"lin120-{int(dex * 100):03d}"
        t = make_times(rng, 120, 150)
        rate = dex / 95.0
        v = build(t, 10.0, 0.02, rng,
                  lambda x, r=rate: r * (x - 25) if x >= 25 else 0.0)
        truths[cid] = case(cid, t, v, "sustained_rise", 25.0)

    # ---- decelerating rise, tau=25 (must not regress)
    for amp in (0.25, 0.35, 0.45):
        cid = f"decel-{int(amp * 100):03d}"
        t = make_times(rng, 90, 150)
        v = build(t, 10.0, 0.02, rng,
                  lambda x, a=amp: a * (1 - math.exp(-(x - 25) / 25.0))
                  if x >= 25 else 0.0)
        truths[cid] = case(cid, t, v, "sustained_rise", 25.0)

    # ---- two-stage rise: slow first half, faster second half
    for a1, a2 in ((0.10, 0.30), (0.15, 0.30), (0.20, 0.30)):
        cid = f"twostage-{int(a1 * 100):03d}-{int(a2 * 100):03d}"
        t = make_times(rng, 90, 150)

        def two(x, a1=a1, a2=a2):
            if x < 25:
                return 0.0
            if x <= 57.5:
                return a1 * (x - 25) / 32.5
            return a1 + a2 * (x - 57.5) / 32.5
        v = build(t, 10.0, 0.02, rng, two)
        truths[cid] = case(cid, t, v, "sustained_rise", 25.0)

    # ---- finite ramp step, onset 40, 0.30 dex over D days then plateau
    for d in (15, 20, 25, 30, 35, 40):
        cid = f"ramp{d}"
        t = make_times(rng, 90, 110)

        def ramp(x, d=d):
            if x < 40:
                return 0.0
            if x <= 40 + d:
                return 0.30 * (x - 40) / d
            return 0.30
        v = build(t, 10.0, 0.02, rng, ramp)
        truths[cid] = case(cid, t, v, "step_stable", 40.0)

    # ---- fair p12 / early step: 365d, 500 pts, onset 15, step 0.5
    t = make_times(rng, 365, 500)
    v = build(t, 10.0, 0.02, rng, lambda x: 0.5 if x >= 15 else 0.0)
    truths["early365"] = case("early365", t, v, "step_stable", 15.0)

    # ---- prefix floor: low 0.8 / 1.0 dex for first 10 days, then flat
    for gap in (0.8, 1.0):
        cid = f"pfloor{int(gap * 10):02d}"
        t = make_times(rng, 90, 110)
        v = build(t, 10.0, 0.02, rng, lambda x, g=gap: -g if x < 10 else 0.0)
        truths[cid] = case(cid, t, v, "no_change", None)

    # ---- prefix floor 0.8 + true step 0.30 at day 50
    t = make_times(rng, 90, 110)

    def pf_step(x):
        if x < 10:
            return -0.8
        if x < 50:
            return 0.0
        return 0.30
    v = build(t, 10.0, 0.02, rng, pf_step)
    truths["pfloor-step"] = case("pfloor-step", t, v, "step_stable", 50.0)

    # ---- short spike, exact elevated-reading counts, window starts day 40
    for cid, win, n_in in (("spike4-3d", (40.0, 43.0), 4),
                           ("spike5-4d", (40.0, 44.0), 5),
                           ("spike5-5d", (40.0, 45.0), 5),
                           ("spike6-5d", (40.0, 45.0), 6)):
        t = spike_times(rng, 90, 110, win, n_in)
        v = build(t, 10.0, 0.02, rng,
                  lambda x, w=win: 0.5 if w[0] <= x <= w[1] else 0.0)
        truths[cid] = case(cid, t, v, "spike_recovery", 40.0)

    # ---- informational only: 5 readings / 2 days (reviewer P2 boundary)
    t = spike_times(rng, 90, 110, (40.0, 42.0), 5)
    v = build(t, 10.0, 0.02, rng, lambda x: 0.5 if 40 <= x <= 42 else 0.0)
    info["spike5-2d"] = case("spike5-2d", t, v, "spike_recovery", 40.0)

    # ---- informational only: dense tail, weak tail level between dep and
    # raw-tail clear bar (reviewer P2-1). sigma 0.06 -> dep 0.12, raw bar
    # max(0.12, 2.5*sigma)=0.15; tail at +0.13 dex, 4 readings, dense.
    t = make_times(rng, 90, 300)
    v = build(t, 10.0, 0.06, rng, lambda x: 0.13 if x >= 85 else 0.0)
    info["ruleC-dense"] = case("ruleC-dense", t, v, "insufficient_data", None)

    # ---- run classifier
    env = dict(os.environ, MAKEFUN_INPUT_DIR=f"{SCR}/in",
               MAKEFUN_OUTPUT_DIR=f"{SCR}/out")
    subprocess.run([sys.executable, ROOT + "/main.py"], env=env, check=True)
    n_pass = 0
    fails = []
    for cid, ref in sorted(truths.items()):
        got = json.load(open(f"{SCR}/out/{cid}.out"))
        ok = got["label"] == ref["label"]
        if ref["label"] in ("sustained_rise", "step_stable", "spike_recovery"):
            if got["onset_time"] is None:
                ok = False
            else:
                r = subprocess.run(
                    ["node", f"{K}/examples/reference/checker/main.ts",
                     f"{SCR}/in/{cid}.in", f"{SCR}/ref/{cid}.out",
                     f"{SCR}/out/{cid}.out"],
                    capture_output=True, text=True)
                ok = ok and (r.returncode == 0)
        else:
            ok = ok and got["onset_time"] is None
        if ok:
            n_pass += 1
        else:
            fails.append((cid, ref, got))
    print(f"repro-r2: {n_pass}/{len(truths)}")
    for cid, ref, got in fails:
        print(f"FAIL {cid}: want {ref} got {got}")
    for cid, ref in sorted(info.items()):
        got = json.load(open(f"{SCR}/out/{cid}.out"))
        ok = got["label"] == ref["label"]
        if ref["label"] in ("sustained_rise", "step_stable", "spike_recovery"):
            if got["onset_time"] is None:
                ok = False
            else:
                r = subprocess.run(
                    ["node", f"{K}/examples/reference/checker/main.ts",
                     f"{SCR}/in/{cid}.in", f"{SCR}/ref/{cid}.out",
                     f"{SCR}/out/{cid}.out"],
                    capture_output=True, text=True)
                ok = ok and (r.returncode == 0)
        else:
            ok = ok and got["onset_time"] is None
        print(f"INFO {cid}: {'PASS' if ok else 'FAIL'} want {ref} got {got}")


if __name__ == "__main__":
    main()
