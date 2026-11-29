"""Debug helper: recompute the classifier's internals for one synth case."""
import json, math, sys
sys.path.insert(0, "/home/hatch/workspace/makefun/vibration")
import main as M
from bisect import bisect_left, bisect_right

cid = sys.argv[1]
S = "/home/hatch/workspace/makefun/vibration/scratch/synth"
data = json.load(open(f"{S}/in/{cid}.in"))
truth = json.load(open(f"{S}/truths.json"))[cid]
t, v = data["timestamps"], data["values"]
print("truth:", truth, " n:", len(t), " span:", round(t[-1] - t[0], 2))
y = [math.log10(max(float(x), 1e-12)) for x in v]
active = M._active_mask(t, y)
at = [t[i] for i in range(len(t)) if active[i]]
ay = [y[i] for i in range(len(t)) if active[i]]
print("active:", len(at), "active span:", round(at[-1] - at[0], 2))
sigma = M._noise_sigma(ay)
good = M._good_flags(ay, sigma)
print("sigma:", round(sigma, 4), "glitches:", sum(1 for g in good if not g))
dep = max(0.04, min(3.0 * sigma, 0.12))
chg = max(0.06, min(4.0 * sigma, 0.15))
spk = max(0.12, min(4.0 * sigma, 0.20))
print("dep/chg/spk:", round(dep, 3), round(chg, 3), round(spk, 3))
span = at[-1] - at[0]
grid = [at[0] + span * i / 299 for i in range(300)]
spacing = span / 299
gaps = sorted(at[i + 1] - at[i] for i in range(len(at) - 1))
med_gap = M._quantile_sorted(gaps, 0.5)
w_light = M._clamp(2.5 * med_gap, 1.0, 4.0)
w_heavy = M._clamp(span / 25.0, 3.5, 14.0)
print("med_gap:", round(med_gap, 2), "w_light:", round(w_light, 2),
      "w_heavy:", round(w_heavy, 2))
gt = [at[i] for i in range(len(at)) if good[i]]
gv = [ay[i] for i in range(len(at)) if good[i]]
light = M._smooth_grid(gt, gv, grid, w_light)
heavy = M._smooth_grid(gt, gv, grid, w_heavy)
early = [heavy[j] for j in range(300) if heavy[j] is not None and grid[j] <= at[0] + 0.2 * span]
late = [heavy[j] for j in range(300) if heavy[j] is not None and grid[j] >= at[-1] - 0.2 * span]
b0 = M._median(early)
b1 = M._median(late)
print("b0:", round(b0, 3), "b1:", round(b1, 3), "b1-b0:", round(b1 - b0, 3))
above = [light[j] is not None and light[j] > b0 + dep for j in range(300)]
runs = []
j = 0
while j < 300:
    if not above[j]:
        j += 1
        continue
    k = j
    while k + 1 < 300 and above[k + 1]:
        k += 1
    runs.append([j, k])
    j = k + 1
episodes = []
for run in runs:
    if episodes and grid[run[0]] - grid[episodes[-1][1]] < 2.0:
        episodes[-1][1] = run[1]
    else:
        episodes.append(run)
na = len(at)
for run in episodes:
    st = grid[run[0]] - spacing / 2
    en = grid[run[1]] + spacing / 2
    peak = max(light[k] for k in range(run[0], run[1] + 1) if light[k] is not None)
    lo = bisect_left(at, st - w_light)
    hi = bisect_right(at, en)
    elev = [at[i] for i in range(lo, hi) if good[i] and ay[i] > b0 + dep]
    n_elev = len(elev)
    span_elev = (elev[-1] - elev[0]) if n_elev >= 2 else 0.0
    reaches = (at[-1] - en) <= max(2.0, 0.03 * span)
    if reaches:
        post = None
    elif at[-1] - en >= 14.0:
        post = b1
    else:
        after = [heavy[k] for k in range(300) if heavy[k] is not None and en < grid[k] <= en + max(7.0, w_heavy)]
        post = M._median(after) if after else b1
    ret = post is not None and post <= b0 + 0.5 * (peak - b0)
    print(f"ep {st:7.2f}-{en:7.2f} peak {peak:6.3f} n_elev {n_elev:3d} "
          f"span_elev {span_elev:6.2f} reaches_end {reaches} returns {ret} "
          f"post {post if post is None else round(post, 3)}")
print("op_levels_flat:", M._operating_levels_flat(at, ay, good, chg))
print("got:", M.classify(t, v))
# print active readings around the truth onset and around the got onset
got = M.classify(t, v)[1]
for mark in [truth["onset_time"], got]:
    if mark is None:
        continue
    print(f"--- readings near {mark}:")
    for i in range(len(at)):
        if abs(at[i] - mark) <= 6.0:
            print(f"  t={at[i]:7.2f} y={ay[i]:6.3f} {'G' if good[i] else 'x'}")
