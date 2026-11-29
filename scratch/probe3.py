"""Scan the two-segment changepoint ratio profile for one case.

For each window fraction W in {0.15, 0.20, 0.25} of span, and each
candidate tau from the episode start to 60% of span, fit lines on
[tau-W, tau] and [tau, tau+W] (good readings, >=12 each side) and print
the ratio (slope_post - slope_pre) / SE.  Also prints the ratio at the
true onset and the earliest tau passing ratio > 3.
Usage: python3 probe3.py <in_path> <true_onset|None>
"""
import json, math, sys
sys.path.insert(0, "/home/hatch/workspace/makefun/vibration")
import main as M

in_path = sys.argv[1]
true_onset = float(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] != "None" else None
data = json.load(open(in_path))
t, v = data["timestamps"], data["values"]
y = [math.log10(max(float(x), 1e-12)) for x in v]
active = M._active_mask(t, y)
at = [t[i] for i in range(len(t)) if active[i]]
ay = [y[i] for i in range(len(t)) if active[i]]
na = len(at)
sigma = M._noise_sigma(ay)
good = M._good_flags(ay, sigma)
dep = max(0.04, min(3.0 * sigma, 0.12))
span = at[-1] - at[0]
gaps = sorted(at[i + 1] - at[i] for i in range(na - 1))
med_gap = M._quantile_sorted(gaps, 0.5) if gaps else 1.0
w_light = M._clamp(2.5 * med_gap, 1.0, 4.0)
w_heavy = M._clamp(span / 25.0, 3.5, 14.0)
target_spacing = min(w_light, 2.0)
ngrid = max(300, min(3000, int(span / target_spacing) + 1))
grid = [at[0] + span * i / (ngrid - 1) for i in range(ngrid)]
gt = [at[i] for i in range(na) if good[i]]
gv = [ay[i] for i in range(na) if good[i]]
light = M._smooth_grid(gt, gv, grid, w_light)
heavy = M._smooth_grid(gt, gv, grid, w_heavy)
early_h = [heavy[j] for j in range(ngrid)
           if heavy[j] is not None and grid[j] <= at[0] + 0.2 * span]
late_h = [heavy[j] for j in range(ngrid)
          if heavy[j] is not None and grid[j] >= at[-1] - 0.2 * span]
b0 = M._median(early_h)
b1 = M._median(late_h)
onset_run = M._last_run_onset(at, ay, good, b0, dep, med_gap)
print(f"sigma={sigma:.4f} b0={b0:.3f} b1={b1:.3f} onset_run={onset_run} "
      f"true={true_onset} span={span:.1f}")

# episode start: first light crossing of b0+dep
ep_start = None
for j in range(ngrid):
    if light[j] is not None and light[j] > b0 + dep:
        ep_start = grid[j]
        break
print("ep_start:", None if ep_start is None else round(ep_start, 2))

for wfrac in (0.15, 0.20, 0.25):
    W = wfrac * span
    taus = []
    tau = ep_start
    while tau <= at[0] + 0.6 * span:
        pre = [(at[i], ay[i]) for i in range(na)
               if good[i] and tau - W <= at[i] < tau]
        post = [(at[i], ay[i]) for i in range(na)
                if good[i] and tau <= at[i] < tau + W]
        if len(pre) >= 12 and len(post) >= 12:
            s_pre, se_pre = M._linreg(pre)
            s_post, se_post = M._linreg(post)
            d = s_post - s_pre
            se_d = math.sqrt(se_pre ** 2 + se_post ** 2)
            ratio = d / se_d if se_d > 0 else 0.0
            taus.append((tau, ratio, s_pre, s_post))
        tau += max(1.0, span / 120.0)
    if not taus:
        print(f"W={wfrac}: no candidates")
        continue
    best = max(taus, key=lambda r: r[1])
    first3 = next((r for r in taus if r[1] > 3.0), None)
    at_true = None
    if true_onset is not None:
        at_true = min(taus, key=lambda r: abs(r[0] - true_onset))
    print(f"W={wfrac} (W={W:.1f}d): max ratio {best[1]:.1f} at tau={best[0]:.1f} "
          f"(spre={best[2]:.4f} spost={best[3]:.4f}); "
          f"first>3: {None if first3 is None else (round(first3[0], 1), round(first3[1], 1))}; "
          f"at true: {None if at_true is None else (round(at_true[0], 1), round(at_true[1], 1), round(at_true[2], 4), round(at_true[3], 4))}")
    # print the profile coarsely (every ~5th tau) for shape inspection
    prof = " ".join(f"{r[0]:.0f}:{r[1]:.0f}" for r in taus[::4])
    print(f"   profile(tau:ratio): {prof}")
