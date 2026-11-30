"""Reproduce Doubao round-3 counterexamples against v3, then verify v4 fixes.

Builds the exact shapes the round-3 reviewer described (base=10.0,
lognormal sigma=0.02 dex unless noted, expovariate interval sampling,
kit checker for onset). Run: python3 repro-r3.py

Cases follow review-r3.md section 2:
- P1-1 E5/E6/F: slight-acceleration rise, 120d/150pts/onset 25
- P1-1 accel matrix: q=0.15, 6 independent draws (bias direction)
- P1-2 C1/C2/C5/C3: 2-3 reading spike, day 40; C4 control (4 readings)
- P1-3 prefix floor: 0.6-1.2 dex x 10-15d (90d), 0.8/1.04 x 20-45d (365d),
  1.5 dex control, composite floor+true step
- P1-4 D1/D2/D3/D5: finite ramp across a data gap; D4 control (no gap)
- P1-5 A1/A3/A4: early rise on long span (hinge 10% lower bound)
- P2-1 ruleC-018/020/022/025: tail 4 readings / 3 days, amplitudes
- P2-2 op-spike: periodic operating level + 0.6 dex spike @38-41
"""
import json, math, os, random, subprocess, sys

ROOT = "/home/hatch/workspace/makefun/vibration"
SCR = ROOT + "/scratch/repro-r3"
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
    evenly spaced inside it."""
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
    rng = random.Random(3030)
    truths = {}

    # ---- P1-1 slight-acceleration rise, 120d/150pts/onset 25
    def accel(x, q, a=0.35):
        if x < 25:
            return 0.0
        u = (x - 25) / 95.0
        return a * u + q * u * u
    for cid, q, sig in (("E5", 0.15, 0.02), ("E6", 0.25, 0.02),
                        ("F-q020-s003", 0.20, 0.03)):
        t = make_times(rng, 120, 150)
        v = build(t, 10.0, sig, rng, lambda x, q=q: accel(x, q))
        truths[cid] = case(cid, t, v, "sustained_rise", 25.0)
    # accel matrix q=0.15, 6 independent draws
    for i in range(6):
        cid = f"acc-q015-s{i}"
        r2 = random.Random(3100 + i)
        t = make_times(r2, 120, 150)
        v = build(t, 10.0, 0.02, r2, lambda x: accel(x, 0.15))
        truths[cid] = case(cid, t, v, "sustained_rise", 25.0)

    # ---- P1-2 2-3 reading spike, 90d/110pts, spike day 40
    for cid, win, n_in, amp in (("C1", (40.0, 43.0), 3, 0.5),
                                ("C2", (40.0, 45.0), 3, 0.5),
                                ("C5", (40.0, 43.0), 3, 0.8),
                                ("C3", (40.0, 42.0), 2, 0.5),
                                ("C4", (40.0, 43.0), 4, 0.5)):
        t = spike_times(rng, 90, 110, win, n_in)
        v = build(t, 10.0, 0.02, rng,
                  lambda x, w=win, a=amp: a if w[0] <= x <= w[1] else 0.0)
        truths[cid] = case(cid, t, v, "spike_recovery", 40.0)

    # ---- P1-3 prefix floor, 90d/110pts, no_change
    for cid, gap, days in (("pf3-06-12", 0.6, 12), ("pf3-08-12", 0.8, 12),
                           ("pf3-08-15", 0.8, 15), ("pf3-10-12", 1.0, 12),
                           ("pf3-11-12", 1.1, 12), ("pf3-104-15", 1.04, 15),
                           ("pf3-12-12", 1.2, 12), ("pf3-08-10", 0.8, 10)):
        t = make_times(rng, 90, 110)
        v = build(t, 10.0, 0.02, rng,
                  lambda x, g=gap, d=days: -g if x < d else 0.0)
        truths[cid] = case(cid, t, v, "no_change", None)
    # 365d/500pts prefix floor
    for cid, gap, days in (("pf3-365-08-20", 0.8, 20),
                           ("pf3-365-08-30", 0.8, 30),
                           ("pf3-365-104-30", 1.04, 30),
                           ("pf3-365-104-45", 1.04, 45),
                           ("pf3-365-15-20", 1.5, 20)):
        t = make_times(rng, 365, 500)
        v = build(t, 10.0, 0.02, rng,
                  lambda x, g=gap, d=days: -g if x < d else 0.0)
        truths[cid] = case(cid, t, v, "no_change", None)
    # composite: prefix floor + true step
    t = make_times(rng, 90, 110)

    def comp60(x):
        if x < 12:
            return -0.8
        if x < 60:
            return 0.0
        return 0.5
    v = build(t, 10.0, 0.02, rng, comp60)
    truths["pf3-comp-step60"] = case("pf3-comp-step60", t, v,
                                     "step_stable", 60.0)
    t = make_times(rng, 90, 110)

    def comp74(x):
        if x < 12:
            return -0.95
        if x < 74:
            return 0.0
        return 0.09
    v = build(t, 10.0, 0.02, rng, comp74)
    truths["pf3-comp-step74"] = case("pf3-comp-step74", t, v,
                                     "step_stable", 74.0)

    # ---- P1-4 finite ramp across a gap, 90d/120pts, ramp from 30, 0.30 dex
    def ramp_case(cid, dur, gap):
        t = make_times(rng, 90, 120)
        if gap is not None:
            t = [x for x in t if not (gap[0] <= x <= gap[1])]

        def ramp(x, d=dur):
            if x < 30:
                return 0.0
            if x <= 30 + d:
                return 0.30 * (x - 30) / d
            return 0.30
        v = build(t, 10.0, 0.02, rng, ramp)
        return case(cid, t, v, "step_stable", 30.0)
    truths["D4"] = ramp_case("D4", 40, None)
    truths["D2"] = ramp_case("D2", 25, (40.0, 50.0))
    truths["D3"] = ramp_case("D3", 40, (31.0, 41.0))
    truths["D5"] = ramp_case("D5", 20, (35.0, 45.0))
    truths["D1"] = ramp_case("D1", 40, (45.0, 60.0))

    # ---- P1-5 early rise on long span (hinge 10% lower bound)
    for cid, span, n, onset, amp in (("A1", 365, 500, 20.0, 1.0),
                                     ("A3", 365, 500, 15.0, 1.0),
                                     ("A4", 200, 300, 15.0, 0.8)):
        t = make_times(rng, span, n)
        rate = amp / (span - onset)
        v = build(t, 10.0, 0.02, rng,
                  lambda x, o=onset, r=rate: r * (x - o) if x >= o else 0.0)
        truths[cid] = case(cid, t, v, "sustained_rise", onset)

    # ---- P2-1 rule C tail: 4 readings / 3 days, amplitudes 0.18-0.25
    for cid, amp in (("ruleC-018", 0.18), ("ruleC-020", 0.20),
                     ("ruleC-022", 0.22), ("ruleC-025", 0.25)):
        t = spike_times(rng, 90, 110, (87.0, 90.0), 4)
        v = build(t, 10.0, 0.02, rng, lambda x, a=amp: a if x >= 87 else 0.0)
        truths[cid] = case(cid, t, v, "insufficient_data", None)

    # ---- P2-2 spike + periodic operating level, 90d/110pts, spike @38-41
    for cid, amp, period, width in (("op-025-7-2", 0.25, 7.0, 2.0),
                                    ("op-020-7-2", 0.20, 7.0, 2.0),
                                    ("op-030-7-1", 0.30, 7.0, 1.0),
                                    ("op-025-10-3", 0.25, 10.0, 3.0)):
        t = make_times(rng, 90, 110)

        def opfx(x, a=amp, p=period, w=width):
            v = a if (x % p) < w else 0.0
            if 38.0 <= x <= 41.0:
                v += 0.6
            return v
        v = build(t, 10.0, 0.02, rng, opfx)
        truths[cid] = case(cid, t, v, "spike_recovery", 38.0)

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
    print(f"repro-r3: {n_pass}/{len(truths)}")
    for cid, ref, got in fails:
        print(f"FAIL {cid}: want {ref} got {got}")


if __name__ == "__main__":
    main()
