"""P1-3 depth-guard matrix: floor variants x early-step variants, 3 draws each.
Compares main.py (v4, no guard) vs probe_main_guard.py (0.65 dex guard).
Floor truth: no_change. Step truth: step_stable with onset (kit checker)."""
import json, math, os, random, subprocess, sys, importlib.util

ROOT = "/home/hatch/workspace/makefun/vibration"
K = "/home/hatch/workspace/makefun/kits-new/x/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit"

def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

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
        vals.append(round(float(max(v, 1e-6)), 4))
    return vals

def check_onset(t, v, label, onset):
    """Kit checker verdict for a step case: write .in/.out/.ref, run checker."""
    d = "/tmp/pf3m"
    os.makedirs(d, exist_ok=True)
    with open(f"{d}/c.in", "w") as f:
        json.dump({"timestamps": t, "values": v}, f)
    with open(f"{d}/c.ref", "w") as f:
        json.dump({"label": label, "onset_time": onset}, f)
    return d

cases = []  # (cid, t, v, label, onset)
rng = random.Random(777)
# floor: depth x length x span
for span, npts in ((90, 110), (365, 500)):
    for depth in (0.6, 0.8, 1.0, 1.2):
        for length in ((10, 12, 15) if span == 90 else (10, 12, 15, 20, 30, 45)):
            for draw in range(3):
                t = make_times(rng, span, npts)
                v = build(t, 10.0, 0.02, rng, lambda x, g=depth, d=length: -g if x < d else 0.0)
                cases.append((f"floor-{span}d-{depth}-{length}-s{draw}", t, v, "no_change", None))
# early step: size x onset x span (sharp step + 1d ramp like the gen)
for span, npts in ((90, 110), (365, 500)):
    for size in (0.3, 0.5, 0.65, 0.8):
        for onset in ((12, 15) if span == 90 else (12, 15, 20, 30, 45)):
            for draw in range(3):
                t = make_times(rng, span, npts)
                def eff(x, s=size, o=onset):
                    if x < o: return 0.0
                    if x < o + 1.0: return s * (x - o)
                    return s
                v = build(t, 10.0, 0.02, rng, eff)
                cases.append((f"step-{span}d-{size}-{onset}-s{draw}", t, v, "step_stable", float(onset)))

print(f"{len(cases)} cases")
mods = {"v4": load_mod("m_v4", f"{ROOT}/main.py"),
        "guard": load_mod("m_guard", f"{ROOT}/scratch/probe_main_guard.py")}
results = {}
for name, M in mods.items():
    npass = 0
    fails = []
    for (cid, t, v, label, onset) in cases:
        lab, on = M.classify(t, v)
        ok = (lab == label and on is None) if label == "no_change" else False
        if label != "no_change":
            if lab == label and on is not None:
                d = check_onset(t, v, label, onset)
                with open(f"{d}/c.out", "w") as f:
                    json.dump({"label": lab, "onset_time": on}, f)
                r = subprocess.run(["node", f"{K}/examples/reference/checker/main.ts",
                                    f"{d}/c.in", f"{d}/c.ref", f"{d}/c.out"],
                                   capture_output=True, text=True)
                ok = (r.returncode == 0)
        if ok:
            npass += 1
        else:
            fails.append((cid, lab, on))
    results[name] = (npass, fails)
    print(f"== {name}: {npass}/{len(cases)}")
    # aggregate by cell
    from collections import defaultdict
    agg = defaultdict(lambda: [0, 0])
    failset = {f[0] for f in fails}
    for (cid, t, v, label, onset) in cases:
        key = "-".join(cid.split("-")[:3]) if cid.startswith("floor") else "-".join(cid.split("-")[:3])
        # cell key: kind-span-param
        parts = cid.split("-")
        key = f"{parts[0]}-{parts[1]}-{parts[2]}"
        agg[key][1] += 1
        if cid not in failset:
            agg[key][0] += 1
    for key in sorted(agg):
        p, tot = agg[key]
        print(f"   {key}: {p}/{tot}")

# cross-diff: cases fixed / broken by the guard
f_v4 = {f[0] for f in results["v4"][1]}
f_g = {f[0] for f in results["guard"][1]}
print("fixed by guard:", sorted(f_v4 - f_g))
print("broken by guard:", sorted(f_g - f_v4))
