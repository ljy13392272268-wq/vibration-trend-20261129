"""Reproduce Doubao round-4 counterexamples against v4 (and later v5).

Sections (rng seed 4040; sigma=0.02 dex log noise, base=10.0 unless noted):
  A. restart early step (reviewer P0): 365d/500pts, onset 15/20/30/45/60
     x amp 0.65/0.70/0.80/1.00 x 3 draws = 60; plus 180d boundary
     onsets 20/27/34 x amp 0.70 x 3 draws = 9.
  B. pure linear rise (reviewer P1): 0.35 dex over 95d from onset 25,
     span 120d, 30 draws. v3 0/30 fail, v4 3/30 (lag hits 20d cap).
  C. accelerating rise (P1 control): 0.35u+0.15u^2, same geometry,
     30 draws. v3 22/30 fail, v4 6/30.
  D. 3-reading bump on no_change (reviewer P2): single 3-reading
     2-day 0.22 dex platform at days 45/46/47, 30 draws sigma=0.02
     + 30 draws sigma=0.05. v4 calls it spike 17/30 and 12/30.
  E. multi-change order (reviewer gap 10): spike 0.7 dex days 30-37
     + step 0.4 dex from day 70, 5 draws; reviewer says spike.
Run: python3 repro-r4.py
"""
import json, math, os, random, subprocess, sys

ROOT = "/home/hatch/workspace/makefun/vibration"
SCR = ROOT + "/scratch/repro-r4"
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
    rng = random.Random(4040)
    truths = {}
    sections = {}

    # ---- A. restart early step
    a_ids = []
    for span, onsets in ((365, (15, 20, 30, 45, 60)), (180, (20, 27, 34))):
        for onset in onsets:
            for amp in (0.65, 0.70, 0.80, 1.00):
                for d in range(3):
                    cid = f"a{span}-{onset}-{str(amp).replace('.', '')}-{d}"
                    t = make_times(rng, span, 500)
                    v = build(t, 10.0, 0.02, rng,
                              lambda x, o=onset, a=amp: a if x >= o else 0.0)
                    truths[cid] = case(cid, t, v, "step_stable", float(onset))
                    a_ids.append(cid)
    sections["A restart-step"] = a_ids

    # ---- B. pure linear rise, 30 draws
    b_ids = []
    for d in range(30):
        cid = f"blin-{d:02d}"
        t = make_times(rng, 120, 250)

        def lin(x):
            if x < 25:
                return 0.0
            return 0.35 * min((x - 25) / 95.0, 1.0)
        v = build(t, 10.0, 0.02, rng, lin)
        truths[cid] = case(cid, t, v, "sustained_rise", 25.0)
        b_ids.append(cid)
    sections["B linear-rise"] = b_ids

    # ---- C. accelerating rise, 30 draws
    c_ids = []
    for d in range(30):
        cid = f"cacc-{d:02d}"
        t = make_times(rng, 120, 250)

        def acc(x):
            if x < 25:
                return 0.0
            u = min((x - 25) / 95.0, 1.0)
            return 0.35 * u + 0.15 * u * u
        v = build(t, 10.0, 0.02, rng, acc)
        truths[cid] = case(cid, t, v, "sustained_rise", 25.0)
        c_ids.append(cid)
    sections["C accel-rise"] = c_ids

    # ---- D. 3-reading bump on no_change
    d_ids = []
    for sigma, tag in ((0.02, "02"), (0.05, "05")):
        for dd in range(30):
            cid = f"dbump-{tag}-{dd:02d}"
            t = make_times(rng, 90, 110)
            t = sorted(set(t + [45.0, 46.0, 47.0]))
            v = build(t, 10.0, sigma, rng,
                      lambda x: 0.22 if x in (45.0, 46.0, 47.0) else 0.0)
            truths[cid] = case(cid, t, v, "no_change", None)
            d_ids.append(cid)
    sections["D bump-nc"] = d_ids

    # ---- E. spike then step
    e_ids = []
    for dd in range(5):
        cid = f"emulti-{dd}"
        t = make_times(rng, 120, 150)

        def multi(x):
            if 30 <= x <= 37:
                return 0.7
            if x >= 70:
                return 0.4
            return 0.0
        v = build(t, 10.0, 0.02, rng, multi)
        truths[cid] = case(cid, t, v, "spike_recovery", 30.0)
        e_ids.append(cid)
    sections["E multi-change"] = e_ids

    env = dict(os.environ, MAKEFUN_INPUT_DIR=f"{SCR}/in",
               MAKEFUN_OUTPUT_DIR=f"{SCR}/out")
    subprocess.run([sys.executable, f"{ROOT}/main.py"], env=env, check=True)

    total_p = total_n = 0
    for name, ids in sections.items():
        p = 0
        fails = []
        for cid in ids:
            ref = truths[cid]
            got = json.load(open(f"{SCR}/out/{cid}.out"))
            ok = got["label"] == ref["label"]
            if ref["label"] in ("sustained_rise", "step_stable",
                                "spike_recovery"):
                if got["onset_time"] is None:
                    ok = False
                else:
                    r = subprocess.run(
                        ["node", f"{K}/examples/reference/checker/main.ts",
                         f"{SCR}/in/{cid}.in", f"{SCR}/ref/{cid}.out",
                         f"{SCR}/out/{cid}.out"],
                        capture_output=True, text=True)
                    ok = ok and r.returncode == 0
            else:
                ok = ok and got["onset_time"] is None
            if ok:
                p += 1
            else:
                fails.append((cid, ref, got))
        total_p += p
        total_n += len(ids)
        print(f"{name}: {p}/{len(ids)}")
        for cid, ref, got in fails:
            print(f"  FAIL {cid}: want {ref} got {got}")
    print(f"TOTAL {total_p}/{total_n}")


if __name__ == "__main__":
    main()
