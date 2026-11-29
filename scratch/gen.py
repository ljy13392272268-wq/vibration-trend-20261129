"""Synthetic test generator for the vibration classifier (scratch tooling).

Mimics the patterns seen in the 8 public examples: lognormal noise,
floor readings during inactive periods, sampling bursts and gaps,
restart transients, glitches, daily/weekly cycles, operating levels.
Ground truth is recorded per case; the evaluator scores label accuracy
and onset error against the kit checker tolerance.

Fairness rules (the real pack excludes unconfirmable cases, so the
generator must too): effects are scaled to the noise sigma, rises are
fast enough that their onset is locatable within the checker's +-4 day
tolerance, and every change case is validated against the generator's
own true floor mask for the confirmation gates (pre-onset >=6 readings
spanning >=10 days, post-onset >=7 readings spanning >=14 days, spike
post-onset >=3 elevated + >=3 recovered).  Cases that fail are redrawn.
"""
import json, math, os, random, sys

OUT = "/home/hatch/workspace/makefun/vibration/scratch/synth"
KIT = "/home/hatch/workspace/makefun/kits-new/x/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit"


def r3(x):
    return round(float(x), 4)


def make_times(rng, span, n_target):
    """Irregular sampling: base rate with bursts, a big gap sometimes,
    and a dense burst at the very end (as in the public examples)."""
    times = []
    t = 0.0
    rate = n_target / span
    while t < span:
        t += rng.expovariate(rate)
        if t < span:
            times.append(t)
    # dense end burst: several readings at nearly the last time
    for _ in range(rng.randint(3, 10)):
        times.append(span - rng.random() * 0.15)
    # a long inactive gap with no readings (sometimes)
    if rng.random() < 0.45 and len(times) > 20:
        g0 = rng.uniform(0.1, 0.6) * span
        glen = rng.uniform(0.15, 0.7) * span
        times = [x for x in times if not (g0 <= x <= g0 + glen)]
    times = sorted(set(round(x, 4) for x in times))
    if times[0] != 0.0:
        times.insert(0, 0.0)
    return times


def add_floor_blocks(rng, times, n_blocks):
    """Return a set of indices that are inactive floor readings."""
    idx = set()
    n = len(times)
    for _ in range(n_blocks):
        if n < 8:
            break
        s = rng.randrange(0, max(1, n - 4))
        ln = rng.randint(2, max(3, n // 6))
        for k in range(s, min(n, s + ln)):
            idx.add(k)
    return idx


def _active_times(times, floor_idx):
    return [times[i] for i in range(len(times)) if i not in floor_idx]


def _confirmable(active_t, onset, spike_end=None):
    """Confirmation gates from RULES.txt, checked on true active times."""
    pre = [x for x in active_t if x < onset]
    post = [x for x in active_t if x >= onset]
    if len(pre) < 6 or (pre[-1] - pre[0]) < 10.0:
        return False
    if len(post) < 7 or (post[-1] - post[0]) < 14.0:
        return False
    if spike_end is not None:
        up = [x for x in post if x <= spike_end]
        down = [x for x in post if x > spike_end]
        if len(up) < 3 or len(down) < 3:
            return False
    return True


def _attempt(rng, label, span):
    """One draw of a case.  Returns a params dict, or None when the draw
    is unconfirmable and must be redrawn."""
    base = 10 ** rng.uniform(-0.7, 2.0)          # baseline 0.2 .. 100
    # Floor well below the baseline (0.6-2.5 dex), as in the public
    # examples: the active/floor split must be unambiguous, otherwise
    # the classifier cannot tell inactive readings from a low baseline.
    floor = base * 10 ** rng.uniform(-2.5, -0.6)
    sigma = rng.uniform(0.005, 0.06)             # log10 noise, drawn first
    cyc_amp = rng.uniform(0.0, 0.04)             # daily/weekly cycle dex
    cyc_per = rng.choice([1.0, 7.0])
    n_target = rng.randint(40, 130)
    times = make_times(rng, span, n_target)
    n = len(times)
    floor_idx = add_floor_blocks(rng, times, rng.randint(0, 3))
    # operating levels: alternate baseline multiplier in blocks
    op_block = {}
    if rng.random() < 0.4:
        m2 = rng.uniform(1.15, 1.5)
        cur = 0
        while cur < n:
            ln = rng.randint(3, 12)
            for k in range(cur, min(n, cur + ln)):
                op_block[k] = m2 if (cur // 12) % 2 == 1 else 1.0
            cur += ln
    # transient blocks: (start_idx, peak_mult, length)
    transients = []
    if rng.random() < 0.7:
        for _ in range(rng.randint(1, 2)):
            s = rng.randrange(2, max(3, n - 8))
            transients.append((s, rng.uniform(1.3, 1.6), rng.randint(3, 5)))
    # glitch indices
    glitches = set()
    for _ in range(rng.randint(0, 3)):
        if n > 5:
            glitches.add(rng.randrange(1, n - 1))

    onset = None
    spike_end = None
    rise_total = step_total = spike_total = 1.0
    rise_shape = rng.choice(["exp", "lin", "two", "slow"])
    tail = None
    drift = 1.0
    kind = None
    active_t = _active_times(times, floor_idx)

    if label == "sustained_rise":
        onset = rng.uniform(0.25, 0.55) * span
        post = span - onset
        # Total rise in dex: at least 0.25 dex and 4.5 sigma, and fast
        # enough that the departure crosses the detection threshold
        # within days of the true onset (the checker allows +-4 days).
        rate_floor = 0.016 if rise_shape == "two" else 0.010
        rise_dex = max(0.25, 4.5 * sigma, rate_floor * post)
        rise_dex = min(rise_dex, 1.0)
        rise_total = 10 ** rise_dex
        if not _confirmable(active_t, onset):
            return None
    elif label == "step_stable":
        # Step size in dex: at least 0.05 dex and 4.5 sigma (dev-4's real
        # step was 0.053 dex at sigma 0.009, i.e. ~6 sigma).
        step_dex = max(0.05, 4.5 * sigma, rng.uniform(0.05, 0.7))
        step_total = 10 ** step_dex
        onset = rng.uniform(0.3, 0.7) * span
        if not _confirmable(active_t, onset):
            return None
    elif label == "spike_recovery":
        spike_dex = max(0.20, 4.5 * sigma, rng.uniform(0.20, 0.5))
        spike_total = 10 ** spike_dex
        onset = rng.uniform(0.2, 0.55) * span
        # Spike must last long enough to hold >=7 active readings.
        cand = [x for x in active_t if x >= onset]
        if len(cand) < 7:
            return None
        spike_end = cand[6]
        if spike_end - onset < 2.5:
            spike_end = onset + 2.5
        if spike_end > span:
            return None
        if not _confirmable(active_t, onset, spike_end):
            return None
    elif label == "insufficient_data":
        kind = rng.choice(["A", "B", "C"])
        if kind == "A":
            # very few active readings: mostly floor
            floor_idx = set(range(n))
            keep = sorted(rng.sample(range(n), rng.randint(5, 12)))
            floor_idx -= set(keep)
        elif kind == "B":
            # active only in the last few days (cut from the ACTUAL end
            # time: the nominal span can exceed the data when the long
            # gap in make_times removes the tail, and a cut past the
            # last reading would leave zero active readings, a case no
            # classifier could tell from a flat series)
            cut = times[-1] - rng.uniform(3.0, 6.0)
            floor_idx = set(i for i in range(n) if times[i] < cut)
        else:  # C: flat baseline, tail departure with 2-5 elevated readings
            tail_start = times[-1] - rng.uniform(2.0, 5.0)
            tail_idx = [i for i in range(n) if times[i] >= tail_start]
            rng.shuffle(tail_idx)
            tail_idx = set(tail_idx[:rng.randint(2, 5)])
            tail = (tail_idx, rng.uniform(1.5, 3.0))
    elif label == "no_change":
        # small drift only
        drift = rng.uniform(0.92, 1.10)

    ramp = rng.uniform(0.0, 2.0)  # step ramp length in days, drawn once
    return {
        "base": base, "floor": floor, "sigma": sigma,
        "cyc_amp": cyc_amp, "cyc_per": cyc_per,
        "times": times, "floor_idx": floor_idx, "op_block": op_block,
        "transients": transients, "glitches": glitches,
        "onset": onset, "spike_end": spike_end,
        "rise_total": rise_total, "step_total": step_total,
        "spike_total": spike_total, "rise_shape": rise_shape,
        "ramp": ramp, "tail": tail, "drift": drift, "kind": kind,
    }


def gen_case(rng, label, span=90.0):
    for _ in range(60):
        p = _attempt(rng, label, span)
        if p is not None:
            break
    else:
        # Extremely unlikely; fall back to a plain no-change case.
        p = _attempt(rng, "no_change", span)
    times = p["times"]
    n = len(times)
    onset = p["onset"]
    spike_end = p["spike_end"]
    span_eff = times[-1] - times[0] if n else span

    def level_at(i, tt):
        lv = p["base"]
        if i in p["op_block"]:
            lv *= p["op_block"][i]
        if label == "sustained_rise" and onset is not None and tt >= onset:
            frac = (tt - onset) / max(1e-9, span_eff - onset)
            rt = p["rise_total"]
            if p["rise_shape"] == "exp":
                lv *= rt ** frac
            elif p["rise_shape"] == "lin":
                lv *= (1.0 + (rt - 1.0) * frac)
            elif p["rise_shape"] == "two":
                g = 0.25 * min(frac / 0.4, 1.0) \
                    + 0.75 * max(0.0, (frac - 0.55) / 0.45)
                lv *= rt ** g
            else:  # slow: fast then decelerating
                lv *= rt ** (1.0 - (1.0 - frac) ** 2)
        elif label == "step_stable" and onset is not None and tt >= onset:
            f = 1.0 if tt >= onset + p["ramp"] else (tt - onset) / max(p["ramp"], 1e-9)
            lv *= (1.0 + (p["step_total"] - 1.0) * max(0.0, min(1.0, f)))
        elif label == "spike_recovery" and onset is not None:
            if onset <= tt <= spike_end:
                lv *= p["spike_total"]
            elif tt > spike_end and tt <= spike_end + 3.0:
                lv *= 1.0 + (p["spike_total"] - 1.0) * (1.0 - (tt - spike_end) / 3.0)
        lv *= 10 ** (p["cyc_amp"] * math.sin(2 * math.pi * tt / p["cyc_per"] + 0.7))
        return lv

    values = []
    for i, tt in enumerate(times):
        if i in p["floor_idx"]:
            v = p["floor"] * 10 ** rng.gauss(0, 0.05)
        else:
            lv = level_at(i, tt)
            if label == "no_change":
                lv *= 1.0 + (p["drift"] - 1.0) * (tt / span_eff)
            if p["tail"] is not None and i in p["tail"][0]:
                lv *= p["tail"][1]
            # restart transient: decaying elevation
            for (s, pk, ln) in p["transients"]:
                if s <= i < s + ln:
                    lv *= 1.0 + (pk - 1.0) * (1.0 - (i - s) / ln)
            if i in p["glitches"]:
                lv *= rng.choice([rng.uniform(2.5, 8.0), rng.uniform(0.15, 0.4)])
            v = lv * 10 ** rng.gauss(0, p["sigma"])
        values.append(r3(max(v, 1e-6)))
    return {"timestamps": times, "values": values,
            "truth": label, "onset": onset,
            "kind": p["kind"], "sigma": p["sigma"]}


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    per_label = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    rng = random.Random(seed)
    os.makedirs(OUT + "/in", exist_ok=True)
    os.makedirs(OUT + "/out", exist_ok=True)
    os.makedirs(OUT + "/ref", exist_ok=True)
    truths = {}
    labels = ["sustained_rise", "step_stable", "spike_recovery",
              "no_change", "insufficient_data"]
    cid = 0
    for label in labels:
        for _ in range(per_label):
            cid += 1
            span = rng.choice([90.0, 90.0, 90.0, 90.0, 180.0])
            case = gen_case(rng, label, span)
            cid_s = f"s{cid:03d}"
            with open(f"{OUT}/in/{cid_s}.in", "w") as f:
                f.write(json.dumps({"timestamps": case["timestamps"],
                                    "values": case["values"]}) + "\n")
            ref = {"label": case["truth"],
                   "onset_time": (round(case["onset"], 4)
                                  if case["onset"] is not None else None)}
            with open(f"{OUT}/ref/{cid_s}.out", "w") as f:
                f.write(json.dumps(ref) + "\n")
            truths[cid_s] = ref
    with open(f"{OUT}/truths.json", "w") as f:
        json.dump(truths, f, indent=1)
    print(f"generated {cid} cases in {OUT}")


if __name__ == "__main__":
    main()
