"""Probe candidate veto statistics for two repro-r2 cases.

Replicates classify()'s preamble (adaptive grid, exactly as in main.py),
then prints, for the late-change branch: onset_run, t90, and several
post-90% flatness statistics:
  TS-all   Theil-Sen slope over post-t90 good readings (current veto)
  TS-dt2   same, pairs with dt >= 2 days only
  LS-light LS slope of the light curve over [t90+0.25*stretch, end]
  MEAN-light light-curve mean of last third minus first third of the
           same window, with a rough SE from the light noise
Usage: python3 probe2.py <case-id>   (reads scratch/repro-r2/in/)
"""
import json, math, sys
sys.path.insert(0, "/home/hatch/workspace/makefun/vibration")
import main as M

cid = sys.argv[1]
S = "/home/hatch/workspace/makefun/vibration/scratch/repro-r2"
data = json.load(open(f"{S}/in/{cid}.in"))
truth = json.load(open(f"{S}/ref/{cid}.out"))
t, v = data["timestamps"], data["values"]
print("truth:", truth, " n:", len(t), " span:", round(t[-1] - t[0], 2))
y = [math.log10(max(float(x), 1e-12)) for x in v]
active = M._active_mask(t, y)
at = [t[i] for i in range(len(t)) if active[i]]
ay = [y[i] for i in range(len(t)) if active[i]]
na = len(at)
sigma = M._noise_sigma(ay)
good = M._good_flags(ay, sigma)
dep = max(0.04, min(3.0 * sigma, 0.12))
chg = max(0.06, min(4.0 * sigma, 0.15))
span = at[-1] - at[0]
gaps = sorted(at[i + 1] - at[i] for i in range(na - 1))
med_gap = M._quantile_sorted(gaps, 0.5) if gaps else 1.0
w_light = M._clamp(2.5 * med_gap, 1.0, 4.0)
w_heavy = M._clamp(span / 25.0, 3.5, 14.0)
target_spacing = min(w_light, 2.0)
ngrid = max(300, min(3000, int(span / target_spacing) + 1))
grid = [at[0] + span * i / (ngrid - 1) for i in range(ngrid)]
spacing = span / (ngrid - 1)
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
print(f"sigma={sigma:.4f} dep={dep:.3f} b0={b0:.3f} b1={b1:.3f} "
      f"med_gap={med_gap:.2f} w_light={w_light:.2f} ngrid={ngrid}")
onset_run = M._last_run_onset(at, ay, good, b0, dep, med_gap)
print("onset_run:", None if onset_run is None else round(onset_run, 2))
a = onset_run
b = at[-1]
span_post = b - a
t1 = a + span_post / 3.0
t2 = a + 2.0 * span_post / 3.0
mid = [ay[i] for i in range(na) if good[i] and t1 <= at[i] < t2]
late = [ay[i] for i in range(na) if good[i] and at[i] >= t2]
gain = M._median(late) - M._median(mid)
bar = max(0.008, 3.0 * sigma / math.sqrt(min(len(mid), len(late))))
print(f"mid/late gain={gain:.4f} bar={bar:.4f} total={b1-b0:.3f} "
      f"0.08*total={0.08*(b1-b0):.4f}")
l90 = b0 + 0.9 * (b1 - b0)
t90 = None
for j in range(ngrid - 1):
    if grid[j] < a:
        continue
    if light[j] is None or light[j + 1] is None:
        continue
    if light[j] < l90 <= light[j + 1]:
        t90 = grid[j] + (grid[j + 1] - grid[j]) * \
            (l90 - light[j]) / (light[j + 1] - light[j])
        break
print("t90:", None if t90 is None else round(t90, 2),
      "stretch:", None if t90 is None else round(at[-1] - t90, 2))
pts = [(at[i], ay[i]) for i in range(na) if good[i] and at[i] >= t90]
print("post-t90 good readings:", len(pts))


def theil_sen(pts, min_dt):
    slopes = []
    for p in range(len(pts)):
        for q in range(p + 1, len(pts)):
            dt = pts[q][0] - pts[p][0]
            if dt >= min_dt:
                slopes.append((pts[q][1] - pts[p][1]) / dt)
    if not slopes:
        return None, 0
    slopes.sort()
    return slopes[len(slopes) // 2], len(slopes)


mt = sum(p[0] for p in pts) / len(pts)
sd_x = math.sqrt(sum((p[0] - mt) ** 2 for p in pts) / len(pts))
se_ts = 1.4 * sigma / (math.sqrt(len(pts)) * sd_x)
for min_dt in (0.0, 2.0, 5.0):
    ts, npairs = theil_sen(pts, min_dt)
    print(f"TS dt>={min_dt}: slope={ts:.5f} se={se_ts:.5f} "
          f"ratio={ts / se_ts:.2f} pairs={npairs}")

# LS slope on light curve over [t90 + 0.25*stretch, end]
stretch = at[-1] - t90
t_start = t90 + 0.25 * stretch
lpts = [(grid[j], light[j]) for j in range(ngrid)
        if light[j] is not None and grid[j] >= t_start]
slope, se = M._linreg(lpts)
print(f"LS-light [{t_start:.1f}, {at[-1]:.1f}] n={len(lpts)}: "
      f"slope={slope:.5f} se={se:.5f} ratio={slope / se:.2f}")

# Light-curve mean comparison: first vs last third of the same window
third = (at[-1] - t_start) / 3.0
first = [lv for (tt, lv) in lpts if tt < t_start + third]
last = [lv for (tt, lv) in lpts if tt >= t_start + 2 * third]
m1 = sum(first) / len(first)
m2 = sum(last) / len(last)
# light noise per point ~ 1.25*sigma/sqrt(7); adjacent points correlate,
# so effective n per third is ~ len/3
noise_pt = 1.25 * sigma / math.sqrt(7)
se_mean = noise_pt * math.sqrt(1.0 / max(1, len(first) // 3) +
                               1.0 / max(1, len(last) // 3))
print(f"MEAN-light: first={m1:.4f} last={m2:.4f} diff={m2-m1:.4f} "
      f"se~{se_mean:.4f} ratio={(m2-m1)/se_mean:.2f} "
      f"n_first={len(first)} n_last={len(last)}")
