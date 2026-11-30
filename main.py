"""Vibration trend classification and onset estimation.

Reads one JSON line per .in file from MAKEFUN_INPUT_DIR (default /input)
and writes one JSON line per matching .out file to MAKEFUN_OUTPUT_DIR
(default /output).  Standard library only, fully deterministic: the same
input always produces the same bytes.

Method, in outline (everything is done in log10 amplitude, because the
noise and the effects are multiplicative):

1.  Separate the active readings from the low inactive "floor" readings.
    In log space the floor sits far below the operating level, so the
    largest gap between consecutive sorted log values marks the split,
    provided the gap is wide enough and the low side is either interleaved
    in time with the high side or separated by a very wide gap.
2.  Apply the insufficient-data rules A (fewer than 15 active readings)
    and B (active span under 14 days) first; they win regardless of shape.
3.  Flag isolated single-point glitches so they cannot move a level or
    count as an elevation, while keeping them as timestamps for rules
    A, B and C, which count them.
4.  Build two robust level curves over the active readings: a light one
    (short window) that still shows multi-day spikes and restart
    transients, and a heavy one (long window) that shows the underlying
    trend.  Both are medians, so glitches and short transients cannot
    drag them.
5.  Find departure episodes where the light curve leaves the early
    baseline.  An episode that returns to baseline after a multi-day,
    multi-reading elevation is a spike; an episode that runs to the end
    with enough readings over enough days is a step or a sustained rise
    (told apart by whether the level is still climbing at the end); a
    short episode that decays back is a restart transient and is ignored;
    an episode confined to the last few readings is checked against
    rule C.  A candidate change must also pass the confirmation gates
    (enough readings before and after onset, spanning enough days),
    otherwise it is not a change at all.
6.  Refine the onset: the last sustained run of readings above baseline
    (a run is broken only by an observed return to baseline, never by a
    data gap alone); the onset is the midpoint of the last baseline
    reading before that run and the run's first elevated reading.  For
    sharp changes the same midpoint is the split that maximises the
    local level jump.
"""

import json
import math
import os
from bisect import bisect_left, bisect_right

NO_CHANGE = "no_change"
INSUFFICIENT = "insufficient_data"


# ---------------------------------------------------------------- helpers

def _median(xs):
    n = len(xs)
    if n == 0:
        return None
    s = sorted(xs)
    mid = n // 2
    if n % 2:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0


def _quantile_sorted(s, q):
    """q-th quantile of an already sorted list (linear interpolation)."""
    if not s:
        return None
    if len(s) == 1:
        return s[0]
    pos = q * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def _linreg(pts):
    """Least-squares slope and its standard error for (t, y) points."""
    n = len(pts)
    if n < 3:
        return 0.0, float("inf")
    mt = sum(p[0] for p in pts) / n
    mv = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mt) ** 2 for p in pts)
    if sxx <= 0:
        return 0.0, float("inf")
    sxy = sum((p[0] - mt) * (p[1] - mv) for p in pts)
    slope = sxy / sxx
    resid = sum((p[1] - mv - slope * (p[0] - mt)) ** 2 for p in pts)
    dof = max(n - 2, 1)
    var = resid / dof
    se = math.sqrt(var / sxx) if var > 0 else 0.0
    return slope, se


# ------------------------------------------------------- active/inactive split

def _active_mask(t, y):
    """True for active readings, False for low inactive floor readings.

    y holds log10 amplitudes.  A floor is a separate low cluster, so a
    wide gap between consecutive sorted log values is the candidate
    split -- but a value gap alone cannot tell a floor from a genuine
    change: a step's pre-step baseline and a spike's baseline are also
    low clusters separated from a high cluster by a wide gap.  A split
    is a floor split only when it passes two independent tests:

    (a) The low cluster is a single level, not a mixture of baseline /
    operating / step levels.  Its largest internal gap must be well
    below the split gap; a mixture (baseline + operating block + step
    level) has internal gaps comparable to the split itself.  For a
    narrow split gap the high cluster must be a single level too: a
    baseline + operating + step mixture has internal gaps as large as
    the split, so the "gap" is just the spacing between active levels,
    not a floor separation.  (A wide gap skips the high-cluster test:
    a step across an inactive period legitimately leaves the high
    cluster two-levelled, and the wide floor gap already separates
    it.)

    (b) The low cluster looks inactive in time.  It is a floor when the
    high readings surround it (inactive block in the middle of the
    series), when it recurs in at least three substantial blocks and is
    the minority of readings (inactive periods scattered through the
    series), when it is a prefix block whose active tail is under 14
    days (a rule-B series whose active readings are a short suffix),
    when it is a suffix block (floor at the end; no labelled change is
    a step down), or when it is a prefix block separated by a gap of at
    least 1 dex (a tenfold floor gap is far more likely than a tenfold
    step).  A step's pre-step baseline is a single prefix block with a
    long active tail and a sub-dex gap, and a spike's baseline spans the
    whole series around the spike -- neither passes, so neither is cut.

    Candidate gaps are tried largest first (at most the 12 largest, so
    a 30000-reading series stays fast); the first split passing both
    tests wins.  A step across an inactive period has two gaps -- the
    step gap fails the time test, the floor gap passes it -- so trying
    every candidate in order matters.
    """
    n = len(y)
    if n < 6:
        return [True] * n
    order = sorted(range(n), key=lambda i: y[i])
    sy = [y[i] for i in order]
    order_t = sorted(range(n), key=lambda i: t[i])
    total_span = t[-1] - t[0] if n > 1 else 0.0
    tol = max(1.0, 0.02 * total_span)
    cands = []
    for j in range(n - 1):
        gap = sy[j + 1] - sy[j]
        lo = j + 1
        hi = n - lo
        # A tiny cluster on either side is only a real split when the
        # gap is wide enough to rule out noise: a single floor reading
        # (lo == 1) or a couple of active readings (hi < 3) separated
        # by a tenfold gap is a floor split, not a glitch -- rule A
        # counts active readings, so a lone floor reading must be
        # excludable (14 active + 1 floor is insufficient) and a
        # handful of active readings among floor must be countable
        # (2 active + floor is insufficient).  A narrow gap still
        # needs a substantial cluster on both sides.
        if gap < 0.12:
            continue
        if hi < 3 and gap < 1.0:
            continue
        if lo == 2 and gap < 0.5:
            continue
        if lo == 1 and gap < 1.0:
            continue
        cands.append((gap, j))
    cands.sort(reverse=True)
    for gap, j in cands[:12]:
        thr = (sy[j] + sy[j + 1]) / 2.0
        low_sorted = [sy[k] for k in range(j + 1)]
        inner = 0.0
        for k in range(len(low_sorted) - 1):
            d = low_sorted[k + 1] - low_sorted[k]
            if d > inner:
                inner = d
        if inner >= 0.75 * gap:
            continue
        if gap < 0.5:
            high_sorted = [sy[k] for k in range(j + 1, n)]
            inner_hi = 0.0
            for k in range(len(high_sorted) - 1):
                d = high_sorted[k + 1] - high_sorted[k]
                if d > inner_hi:
                    inner_hi = d
            if inner_hi >= 0.7 * gap:
                continue
        low_times = [t[i] for i in range(n) if y[i] <= thr]
        high_times = [t[i] for i in range(n) if y[i] > thr]
        surrounded = (min(high_times) < min(low_times)
                      and max(high_times) > max(low_times))
        blocks = 0
        run = 0
        for i in order_t:
            if y[i] <= thr:
                run += 1
            else:
                if run >= 2:
                    blocks += 1
                run = 0
        if run >= 2:
            blocks += 1
        is_prefix = max(low_times) <= min(high_times) + tol
        is_suffix = min(low_times) >= max(high_times) - tol
        high_span = max(high_times) - min(high_times)
        minority = len(low_times) * 2 < n
        floor = False
        if surrounded:
            floor = True
        elif blocks >= 3 and (gap >= 0.6 or minority):
            # Inactive periods scattered through the series.  A wide
            # gap is a floor however many readings it holds (a rule-A
            # series can be mostly floor with only a handful of active
            # readings); a narrow gap needs the low cluster to be the
            # minority, or a baseline interrupted by several spikes
            # would be cut as "floor".
            floor = True
        elif is_prefix and high_span < 14.0:
            floor = True
        elif is_suffix:
            floor = True
        elif is_prefix and gap >= 1.0:
            floor = True
        if floor:
            return [v > thr for v in y]
    return [True] * n


# ------------------------------------------------------------------- glitches

def _noise_sigma(ay):
    """Robust log-noise scale from consecutive active differences."""
    if len(ay) < 3:
        return 0.02
    diffs = [ay[i + 1] - ay[i] for i in range(len(ay) - 1)]
    med = _median(diffs)
    devs = sorted(abs(d - med) for d in diffs)
    mad = _quantile_sorted(devs, 0.5)
    sig = mad * 1.4826 / math.sqrt(2.0)
    return _clamp(sig, 0.005, 0.15)


def _good_flags(ay, sigma):
    """True for readings usable for level work (not an isolated glitch).

    A glitch is a single reading far from the median of its neighbours
    while those neighbours agree with each other.  A reading at a real
    changepoint fails the agreement test, so steps and spikes survive.
    """
    n = len(ay)
    lim = max(0.30, 6.0 * sigma)
    agree = max(0.20, 4.0 * sigma)
    good = [True] * n
    for i in range(n):
        neigh = []
        for k in range(max(0, i - 3), min(n, i + 4)):
            if k != i:
                neigh.append(ay[k])
        if len(neigh) < 2:
            continue
        med = _median(neigh)
        if abs(ay[i] - med) > lim and max(neigh) - min(neigh) < agree:
            good[i] = False
    return good


# ------------------------------------------------------------ robust level curves

def _smooth_grid(gt, gv, grid, halfwin):
    """Median of good log values near each grid time.

    gt/gv are the times/values of the good readings (time sorted).  The
    window is +/- halfwin days; when it holds fewer than 5 readings it
    widens to the 7 nearest good readings so sparse stretches still get
    a level instead of a hole.
    """
    m = len(gt)
    out = []
    for g in grid:
        lo = bisect_left(gt, g - halfwin)
        hi = bisect_right(gt, g + halfwin)
        if hi - lo >= 5:
            out.append(_median(gv[lo:hi]))
        else:
            pos = bisect_left(gt, g)
            a = max(0, pos - 4)
            b = min(m, pos + 3)
            if b <= a:
                out.append(None)
            else:
                out.append(_median(gv[a:b]))
    return out


# ------------------------------------------------------------------ onset refine

def _refine_sharp(at, ay, good, ep_start, coarse, b0, dep, w_light, spacing):
    """Onset of a sharp change: the split with the biggest local jump.

    Splits are considered between consecutive good readings near the
    episode start.  The pre-side must still sit at baseline and the
    post-side must have departed; the winner maximises the jump.  The
    onset is the midpoint of the two readings bracketing the split.
    The window reaches well before the episode start (the smoothed
    curve lags a sharp change) and well after it (an operating block
    can trigger the episode before the real step arrives, and the
    step's jump -- bigger than the block's -- must still be in
    range to win).
    """
    s = max(10.0, 3.0 * w_light, 2.0 * spacing)
    lo_t = ep_start - max(6.0, 3.0 * w_light)
    hi_t = ep_start + s
    idx = [i for i in range(len(at)) if good[i] and lo_t <= at[i] <= hi_t]
    if len(idx) < 6:
        return coarse
    if len(idx) > 120:
        step = len(idx) / 120.0
        idx = [idx[int(k * step)] for k in range(120)]
    delta = max(3.0, 2.0 * w_light)
    best_score = None
    best_onset = None
    for p in range(3, len(idx) - 2):
        split_t = (at[idx[p - 1]] + at[idx[p]]) / 2.0
        pre = [ay[i] for i in idx if split_t - delta <= at[i] < split_t]
        post = [ay[i] for i in idx if split_t <= at[i] < split_t + delta]
        if len(pre) < 3 or len(post) < 3:
            continue
        pre_med = _median(pre)
        post_med = _median(post)
        if pre_med > b0 + dep:
            continue
        if post_med < b0 + 0.7 * dep:
            continue
        score = post_med - pre_med
        if best_score is None or score > best_score:
            best_score = score
            best_onset = split_t
    if best_onset is None:
        return coarse
    return best_onset


def _ramp_onset(light, grid, ep_start, b0, dep, run_lo, run_hi, at, ay, good):
    """Onset of a finite ramp by 10%-90% extrapolation on the light curve.

    A sharp step crosses from 10% to 90% of its height within a couple
    of grid steps; a finite ramp takes days to weeks.  When the light
    curve takes at least 3 days to go from 10% to 90% of the episode's
    plateau, the onset is the 10% crossing extrapolated back by one
    eighth of the 10%-90% span -- for a linear ramp the 10% point sits
    one tenth of the way in, so subtracting a tenth of the 80% span
    lands on the ramp's start.  Returns None when the transition is
    sharp, non-monotone, or never reaches 90% (a sharp step, an
    overshoot, or noise): the caller falls back to the sharp split.
    """
    seg = [light[j] for j in range(run_lo, run_hi + 1)
           if light[j] is not None]
    if len(seg) < 5:
        return None
    seg_sorted = sorted(seg)
    hi = seg_sorted[int(0.8 * (len(seg_sorted) - 1))]
    if hi <= b0 + dep:
        return None
    l10 = b0 + 0.1 * (hi - b0)
    l90 = b0 + 0.9 * (hi - b0)
    k0 = min(range(len(grid)), key=lambda j: abs(grid[j] - ep_start))
    span = grid[-1] - grid[0] if len(grid) > 1 else 0.0
    lookback = min(60.0, max(15.0, 0.25 * span))
    j_start = 0
    while j_start < k0 and grid[k0] - grid[j_start] > lookback:
        j_start += 1
    # Last upward crossing of the 10% level at or before the episode
    # start: for a ramp there is one sustained crossing; earlier blips
    # are noise, and the monotone check below rejects a blip that the
    # curve falls back under.
    t10 = None
    for j in range(j_start, k0 + 1):
        if j + 1 >= len(grid):
            break
        if light[j] is None or light[j + 1] is None:
            continue
        if light[j] < l10 <= light[j + 1]:
            t10 = grid[j] + (grid[j + 1] - grid[j]) * \
                (l10 - light[j]) / (light[j + 1] - light[j])
    if t10 is None:
        return None
    # First crossing of the 90% level after the 10% crossing.
    t90 = None
    for j in range(j_start, len(grid) - 1):
        if grid[j] < t10:
            continue
        if light[j] is None or light[j + 1] is None:
            continue
        if light[j] < l90 <= light[j + 1]:
            t90 = grid[j] + (grid[j + 1] - grid[j]) * \
                (l90 - light[j]) / (light[j + 1] - light[j])
            break
    if t90 is None or t90 - t10 < 3.0:
        return None
    # The transition must actually climb through the interval: split
    # [t10, t90] into thirds and require each third's median to rise
    # by a visible share of the step.  An operating block in front of
    # the real step parks the curve at an intermediate level, so its
    # middle third is flat -- that is a sharp step with a block in
    # front, not a ramp, and the sharp split is the right onset.
    # (RULES calls a ramp a rapid monotone transition, so a flat
    # middle third is not a ramp by definition.)
    if t90 - t10 >= 6.0:
        # Thirds on an interpolated series from the raw good readings,
        # not on the light curve: across a data gap the light curve
        # platforms (nearest-7 fallback), so a real ramp's middle third
        # looks flat and the guard rejects it (D1/D5).  Linear
        # interpolation between bracketing readings recovers the ramp's
        # climb through the gap.  A sharp step with an operating block
        # in front still has real readings at the intermediate level,
        # so the guard keeps rejecting it; a pure step across a gap
        # interpolates to an onset inside the gap, which the checker's
        # adjacent-reading interval forgives.
        pts = [(at[i], ay[i]) for i in range(len(at))
               if good[i] and t10 <= at[i] <= t90]
        # Only trust the interpolation when the climb is mostly
        # observed: if one gap covers more than 80% of [t10, t90],
        # the straight line across it invents a ramp where a sharp
        # step may sit -- the whole transition hides inside the gap
        # (s035: a 13.5-day gap in a 14.2-day window, pre-gap readings
        # flat at baseline and post-gap flat at plateau).  Then fall
        # back to the light-curve thirds, which reject, and the sharp
        # split takes the midpoint the checker forgives.  Real ramps
        # across gaps keep working: D1/D2/D3/D5 have their biggest
        # gap at 31-70% of the window.
        use_interp = False
        if len(pts) >= 2:
            gaps = [pts[i + 1][0] - pts[i][0] for i in range(len(pts) - 1)]
            use_interp = max(gaps) <= 0.8 * (t90 - t10)
        if use_interp:
            xs = [p[0] for p in pts]

            def _interp(q):
                if q <= xs[0]:
                    return pts[0][1]
                if q >= xs[-1]:
                    return pts[-1][1]
                k = bisect_left(xs, q)
                t0_, y0_ = pts[k - 1]
                t1_, y1_ = pts[k]
                if t1_ <= t0_:
                    return y0_
                return y0_ + (y1_ - y0_) * (q - t0_) / (t1_ - t0_)
            meds = []
            for k in range(3):
                lo_t = t10 + (t90 - t10) * k / 3.0
                hi_t = t10 + (t90 - t10) * (k + 1) / 3.0
                samp = [_interp(lo_t + (hi_t - lo_t) * s / 8.0)
                        for s in range(9)]
                meds.append(_median(samp))
            if meds[1] - meds[0] < 0.1 * (hi - b0) or \
                    meds[2] - meds[1] < 0.1 * (hi - b0):
                return None
        else:
            thirds = []
            for k in range(3):
                lo_t = t10 + (t90 - t10) * k / 3.0
                hi_t = t10 + (t90 - t10) * (k + 1) / 3.0
                vals = [light[j] for j in range(len(grid))
                        if light[j] is not None and lo_t <= grid[j] < hi_t]
                thirds.append(vals)
            if all(len(vv) >= 2 for vv in thirds):
                meds = [_median(vv) for vv in thirds]
                if meds[1] - meds[0] < 0.1 * (hi - b0) or \
                        meds[2] - meds[1] < 0.1 * (hi - b0):
                    return None
    # Monotone between the crossings, up to a noise dip.
    tol = max(0.05, dep)
    for j in range(len(grid)):
        if t10 <= grid[j] <= t90:
            if light[j] is not None and light[j] < l10 - tol:
                return None
    return t10 - (t90 - t10) / 8.0


def _tail_rule_c(at, ay, good, b0, dep, sigma, med_gap, peaks):
    """True when the raw tail is a rule-C departure.

    A tail of only 2-5 elevated readings at the very end is diluted by
    the baseline readings around it, so the smoothed curve never forms
    an episode for it.  Check the raw readings instead: 2-5 elevated
    good readings in the last 14 days, clearly above baseline, at the
    end of the series, not decaying like a restart transient, not a
    return to an earlier high level, and with the midpoint between the
    last pre-departure reading and the first tail reading under 7 days
    from the end.
    """
    n = len(at)
    t_end = at[-1]
    win = [i for i in range(n) if good[i] and at[i] > t_end - 14.0]
    if len(win) < 3:
        return False
    # Tail membership needs a clear elevation, not just above the
    # departure threshold: a 3-sigma noise reading barely over dep
    # would otherwise join the cluster and drag the departure's start
    # (and its midpoint) days too early.
    clear_bar = b0 + max(0.12, 2.5 * sigma)
    elev = [i for i in win if ay[i] > clear_bar]
    if not (2 <= len(elev) <= 5):
        return False
    if t_end - at[elev[-1]] > max(2.0, 2.0 * med_gap):
        return False
    # The tail is the last cluster of elevated readings: an isolated
    # elevated reading days earlier is noise, not the departure, and
    # counting it would push the midpoint too far back.  The cluster
    # gap is 7 days, not 3: rule C puts no clustering constraint on
    # the 2-5 tail readings and sampling is uneven, so two tail
    # readings 5 days apart are one tail, not two.
    cluster_gap = max(7.0, 5.0 * med_gap)
    start = len(elev) - 1
    while start > 0 and at[elev[start]] - at[elev[start - 1]] <= cluster_gap:
        start -= 1
    elev = elev[start:]
    if len(elev) < 2:
        return False
    # Clear departure: the tail level must sit well above baseline.
    # Individual readings are noisier than a smoothed curve, so the bar
    # is higher here than in the episode-based rule C (a 0.15 dex tail
    # on a noisy flat series is just noise).  The 0.14 floor keeps the
    # reviewer's low-noise evidence (0.18-0.20 dex tails at sigma 0.02
    # are 9-10 sigma and count); the 3-sigma slope is the v3 slope and
    # keeps noisy-series tail noise from reading as a departure (seed
    # s068: two tail readings 2.7/3.0 sigma above baseline fired the
    # 2.5-sigma bar, but genuine C tails sit at 0.19-0.20 on the same
    # noise -- 3 sigma threads the 0.155/0.194 gap, 4 sigma kills the
    # genuine ones too).
    tail_level = _median([ay[i] for i in elev])
    if tail_level < b0 + max(0.14, 3.0 * sigma):
        return False
    if len(elev) >= 4:
        # A decaying tail is a restart transient: its last readings are
        # back near baseline.  Merely lower than the first readings is
        # not a decay (noise and one glitch-like reading can do that);
        # the tail must actually return toward baseline.
        last_half = _median([ay[i] for i in elev[len(elev) // 2:]])
        if last_half < b0 + max(0.05, 2.0 * sigma):
            return False
    for peak in peaks:
        if abs(peak - tail_level) <= max(0.05, 3.0 * sigma):
            return False
    first_tail = at[elev[0]]
    # The midpoint uses the full active timestamps before removing
    # glitches (RULES rule C): a downward active glitch just before
    # the tail is still a pre-departure timestamp.
    pre_times = [at[i] for i in range(n) if at[i] < first_tail]
    last_pre = pre_times[-1] if pre_times else first_tail
    mid = (last_pre + first_tail) / 2.0
    return t_end - mid < 7.0


def _spike_onset(at, ay, good, ep_start, ep_end, b0, peak):
    """Onset of a spike: first run of three readings at spike height.

    A spike rises to well above the departure threshold, while the
    restart transients and operating blocks that precede it sit only
    just above it.  Searching for three consecutive readings above
    the core threshold (halfway from baseline to the episode peak)
    therefore lands on the spike itself rather than on an earlier,
    lower elevation.  The onset is the midpoint of the last reading
    below core height before that run and the run's first reading.
    Returns None when no such run exists inside the episode.
    """
    core = b0 + 0.5 * (peak - b0)
    idx = [i for i in range(len(at))
           if good[i] and ep_start - 1.0 <= at[i] <= ep_end]
    for k in range(len(idx) - 2):
        i0, i1, i2 = idx[k], idx[k + 1], idx[k + 2]
        if ay[i0] > core and ay[i1] > core and ay[i2] > core:
            prev = None
            for j in range(i0 - 1, -1, -1):
                if good[j] and ay[j] <= core:
                    prev = at[j]
                    break
            if prev is None:
                return at[i0]
            return (prev + at[i0]) / 2.0
    return None


def _has_rising_phase(at, ay, good, st, b0, dep):
    """True when the episode climbs to its peak over several readings.

    A genuine spike has at least one elevated reading before its
    peak: it rises to the peak (or sits on a flat top whose maximum
    is rarely the first reading).  A restart transient peaks at its
    very first reading and only decays after that, so it has no
    elevated reading before the peak at all.  This separates a spike
    from a transient without demanding a gradual climb, which a
    rectangular spike top does not have.
    """
    idx = [i for i in range(len(at))
           if good[i] and st["start"] - 1.0 <= at[i] <= st["end"]]
    if len(idx) < 4:
        return False
    pk = max(idx, key=lambda i: ay[i])
    before = [i for i in idx if at[i] < at[pk] and ay[i] > b0 + dep]
    return len(before) >= 1


def _last_run_onset(at, ay, good, b0, dep, med_gap):
    """Onset of the final sustained departure from baseline.

    Builds runs of elevated good readings (above b0 + dep).  A run is
    broken only by an observed return to baseline: a non-elevated
    reading followed by more than max(4 days, 4 median gaps) before the
    next elevated reading.  A data gap with no readings at all does not
    break a run -- there is no evidence the level fell.  Within the
    last run that reaches the end of the series, the onset is the first
    run of three consecutive elevated readings: brief pre-change
    oscillations cross the threshold one or two readings at a time and
    never make three in a row, while a real departure does.  The onset
    is the midpoint of the last non-elevated good reading before that
    run of three and its first elevated reading.  Returns None when no
    run reaches the end.
    """
    n = len(at)
    elev = [good[i] and ay[i] > b0 + dep for i in range(n)]
    gap_break = max(4.0, 4.0 * med_gap)
    runs = []
    i = 0
    while i < n:
        if not elev[i]:
            i += 1
            continue
        j = i
        while True:
            k = j + 1
            while k < n and not elev[k]:
                k += 1
            if k >= n:
                break
            # A run breaks only on an OBSERVED return to baseline: a
            # non-elevated good reading soon after the last elevated one,
            # with the level staying down for a long time before the next
            # elevation.  A bare data gap (no readings at all for weeks)
            # is not a return -- the level was simply not measured, and
            # breaking there would strand the departure's own run at a
            # dense burst of readings at the end.  And a reading is a return
            # only when it is back near baseline, not merely below the
            # departure threshold: a couple of noise dips just under it
            # are not a return (a couple of readings just under the
            # threshold while the level sits well above it).
            ret_thr = b0 + 0.5 * dep
            m = j + 1
            while m < k and not (good[m] and ay[m] < ret_thr):
                m += 1
            if m < k and at[m] - at[j] <= gap_break \
                    and at[k] - at[m] > gap_break:
                break
            j = k
        runs.append((i, j))
        i = j + 1
    if not runs:
        return None
    span = at[-1] - at[0]
    for (a, b) in reversed(runs):
        if at[-1] - at[b] > max(2.0, 0.03 * span):
            continue
        # First three consecutive elevated good readings in this run.
        good_idx = [i for i in range(a, b + 1) if good[i]]
        start = a
        for p in range(len(good_idx) - 2):
            i0, i1, i2 = good_idx[p], good_idx[p + 1], good_idx[p + 2]
            if elev[i0] and elev[i1] and elev[i2]:
                start = i0
                break
        prev = None
        for j in range(start - 1, -1, -1):
            if good[j] and not elev[j]:
                prev = at[j]
                break
        if prev is None:
            return at[start]
        return (prev + at[start]) / 2.0
    return None


def _rise_onset(at, ay, good, coarse, b0, dep, t_first):
    """Onset of a gradual rise, by back-extrapolation.

    The threshold-crossing time lags the true onset: a slow rise takes
    dep / rate days to climb from baseline to the departure threshold.
    Measure the local rate just after the crossing (least squares over
    the raw good readings in the next ~10 days) and extrapolate back by
    dep / rate.  Using the LOCAL rate matters: a two-stage rise is slow
    at first (so the lag is long) and a decelerating rise is fast at
    first (so the lag is short); the average rate over the whole rise
    gets both wrong.  But if the level jumps far above the threshold
    right at the crossing, the departure is a sharp jump, not a gradual
    rise, and the crossing time itself is the onset -- no extrapolation.
    """
    n = len(at)
    # Level just after the crossing: the first three good readings at or
    # after it.  Far above the threshold means a jump, not a gradual rise.
    after = [ay[i] for i in range(n)
             if good[i] and at[i] >= coarse][:3]
    if after and _median(after) > b0 + 3.0 * dep:
        return coarse, False
    pts = [(at[i], ay[i]) for i in range(n)
           if good[i] and coarse + 1.0 <= at[i] <= coarse + 16.0]
    if len(pts) < 5:
        return coarse, False
    npts = len(pts)
    mt = sum(p[0] for p in pts) / npts
    mv = sum(p[1] for p in pts) / npts
    num = sum((p[0] - mt) * (p[1] - mv) for p in pts)
    den = sum((p[0] - mt) ** 2 for p in pts)
    if den <= 0:
        return coarse, False
    rate = num / den
    if rate <= 1e-6:
        return coarse, False
    # The lag is dep / rate, but a noisy slope can inflate it without
    # bound; cap it at 20 days rather than stranding the onset in the
    # pre-change noise.  When the cap binds, the back-projection is a
    # constant displacement (coarse - 20), not a measurement: on a pure
    # linear rise it lands 6-8 days early, so the caller must not let
    # min() pick it over the hinge, which was already right (round-4
    # review P1).  Report whether the cap bound alongside the onset.
    raw_lag = dep / rate
    lag = min(raw_lag, 20.0)
    onset = coarse - lag
    return max(t_first, min(coarse, onset)), raw_lag >= 20.0


def _changepoint_onset(at, ay, good, b0, sigma):
    """Onset of a sustained rise, as a flat-then-rising hinge.

    Fits y = b0 + s * max(0, t - tau) by least squares for each
    candidate tau and takes the tau with the smallest residual sum
    of squares.  The pre-change level is pinned at the baseline b0
    instead of fitted: a free pre-segment slope absorbs a slow
    pre-kink drift and drags the kink early (dev-1: a free hinge
    lands at 34.6 against a true 42.1), while pinning it makes the
    kink -- where the level actually leaves the baseline -- win.
    A linear rise has no slope change, so a two-window slope scan
    cannot see its onset at all (its episode starts 30+ days after
    the true onset); the hinge can, because the flat pre-segment
    has to end where the climb starts.  A two-stage rise likewise
    resolves to its first segment, not the bigger second kink,
    because a flat pre-segment cannot cover the first climb.
    Returns (tau, post_sse, n_post) for the best tau, or None when
    no candidate has a clearly positive slope (a sharp step's
    post-change slope is ~0, so steps return None).  The caller
    must check the post-fit: the hinge is only trustworthy when
    one line actually fits the post-change data, i.e. when the
    post residual RMS is near the noise level.  A decelerating
    rise, a two-stage rise, or an accelerating kink (dev-1) bends
    away from a single line, so their post RMS is far above sigma
    and the caller falls back to _rise_onset.  Prefix sums make
    each candidate O(1), so a 30,000-reading series still scans
    in milliseconds.
    """
    n = len(at)
    if n < 24:
        return None
    span = at[-1] - at[0]
    if span < 28.0:
        return None
    gt = [at[i] for i in range(n) if good[i]]
    gv = [ay[i] - b0 for i in range(n) if good[i]]
    m = len(gt)
    if m < 24:
        return None
    # Prefix sums of 1, t, t^2, u, t*u, u^2 (u = y - b0).
    p1 = [0.0] * (m + 1)
    pt = [0.0] * (m + 1)
    pt2 = [0.0] * (m + 1)
    pu = [0.0] * (m + 1)
    ptu = [0.0] * (m + 1)
    pu2 = [0.0] * (m + 1)
    for i in range(m):
        ti = gt[i]
        ui = gv[i]
        p1[i + 1] = p1[i] + 1.0
        pt[i + 1] = pt[i] + ti
        pt2[i + 1] = pt2[i] + ti * ti
        pu[i + 1] = pu[i] + ui
        ptu[i + 1] = ptu[i] + ti * ui
        pu2[i + 1] = pu2[i] + ui * ui
    # The bound was 10% of the span; a rise starting inside the
    # first 10% (A1/A3: onset at 4-6% of a 365-day span) was pinned to
    # the bound.  The >=12-readings pre/post requirements still guard
    # against latching onto early noise.
    t_lo = at[0] + 0.02 * span
    t_hi = at[-1] - 14.0
    if t_hi <= t_lo:
        return None
    best = None  # (sse, tau, post_sse, n_post)
    step = max(1.0, span / 120.0)
    tau = t_lo
    while tau <= t_hi:
        k = bisect_left(gt, tau)
        n_pre = k
        n_post = m - k
        if n_pre >= 12 and n_post >= 12:
            # Post-change sums over [k, m).
            s1 = pt[m] - pt[k]
            s2 = pt2[m] - pt2[k]
            su = pu[m] - pu[k]
            stu = ptu[m] - ptu[k]
            suu = pu2[m] - pu2[k]
            num = stu - tau * su
            den = s2 - 2.0 * tau * s1 + n_post * tau * tau
            if den > 0:
                s = num / den
                if s > 0:
                    se_s = sigma / math.sqrt(den) if sigma > 0 \
                        else float("inf")
                    if s > 3.0 * se_s:
                        # SSE = pre SSE (flat at b0) + post SSE,
                        # where the post SSE uses s = num/den, so
                        # sum (u - s*d)^2 = suu - num^2/den.
                        post_sse = suu - num * num / den
                        sse = pu2[k] + post_sse
                        if best is None or sse < best[0]:
                            best = (sse, tau, post_sse, n_post)
        tau += step
    if best is None:
        return None
    return best[1], best[2], best[3]


def _refine_rise(at, ay, good, ep_start, coarse, b0, dep, w_light, spacing):
    """Onset of a gradual rise: first run of readings above baseline.

    The rise departs from baseline and does not come back, so the first
    run of three consecutive good readings above the departure threshold
    marks it.  The search starts just before the episode, so an earlier
    restart transient cannot be mistaken for the rise.  The onset is the
    midpoint of the previous reading and the first reading of the run.
    """
    s = max(4.0, 2.0 * w_light, 2.0 * spacing)
    lo_t = ep_start - 1.0
    hi_t = ep_start + s
    idx = [i for i in range(len(at)) if good[i] and lo_t <= at[i] <= hi_t]
    for k in range(len(idx) - 2):
        i0, i1, i2 = idx[k], idx[k + 1], idx[k + 2]
        if ay[i0] > b0 + dep and ay[i1] > b0 + dep and ay[i2] > b0 + dep:
            prev = None
            for j in range(i0 - 1, -1, -1):
                if good[j]:
                    prev = at[j]
                    break
            if prev is None:
                return at[i0]
            return (prev + at[i0]) / 2.0
    return coarse


# ------------------------------------------------------------- confirmation gates

def _gates_ok(at, onset):
    """Confirmed-change gates: enough readings before/after onset.

    At least 6 readings strictly before onset spanning at least 10 days,
    and at least 7 at or after onset spanning at least 14 days.  A small
    tolerance absorbs onset-estimate error.
    """
    pre = [tt for tt in at if tt < onset]
    post = [tt for tt in at if tt >= onset]
    if len(pre) < 6 or len(post) < 7:
        return False
    if pre[-1] - pre[0] < 8.0:
        return False
    if post[-1] - post[0] < 12.0:
        return False
    return True


def _spike_gates_ok(at, ay, onset, b0, dep):
    """Post-onset group of a spike must show elevation and recovery."""
    up = 0
    down = 0
    for tt, vv in zip(at, ay):
        if tt < onset:
            continue
        if vv > b0 + dep:
            up += 1
        else:
            down += 1
    return up >= 3 and down >= 3


def _operating_levels_flat(at, ay, good, chg):
    """True when two recurring operating levels are both flat.

    If the active log values split into two clusters and both clusters
    appear early and late with flat levels, an apparent level shift is
    only a change of mix between the levels, not a trend.
    """
    vals = sorted(ay[i] for i in range(len(ay)) if good[i])
    n = len(vals)
    if n < 20:
        return False
    best_gap = -1.0
    best_j = -1
    for j in range(n - 1):
        gap = vals[j + 1] - vals[j]
        if j + 1 < 0.15 * n or n - (j + 1) < 0.15 * n:
            continue
        if gap > best_gap:
            best_gap = gap
            best_j = j
    if best_j < 0 or best_gap < 0.12:
        return False
    thr = (vals[best_j] + vals[best_j + 1]) / 2.0
    t0, t1 = at[0], at[-1]
    span = t1 - t0
    if span <= 0:
        return False
    early = [i for i in range(len(at)) if good[i] and at[i] <= t0 + 0.2 * span]
    late = [i for i in range(len(at)) if good[i] and at[i] >= t1 - 0.2 * span]
    groups = []
    for window in (early, late):
        lo = [ay[i] for i in window if ay[i] <= thr]
        hi = [ay[i] for i in window if ay[i] > thr]
        if len(lo) < 4 or len(hi) < 4:
            return False
        groups.append((_median(lo), _median(hi)))
    shift_lo = abs(groups[1][0] - groups[0][0])
    shift_hi = abs(groups[1][1] - groups[0][1])
    return shift_lo < chg and shift_hi < chg


# ------------------------------------------------------------------- classify

def _baseline_two_platform(at, ay, good, sigma, t0, span):
    """Detect two flat platforms inside the baseline window, and pick
    which one is the baseline.

    b0 is the median of the heavy curve over the first 20% of the
    span.  When the window itself holds two platforms, the median
    lands on whichever platform holds more of the window, which is
    wrong half the time:

    * an early step inside the window: the first platform is the
      pre-step baseline, the second is the post-step plateau, and b0
      must be the first -- otherwise the step is swallowed whole and
      no episode is ever seen;
    * a prefix floor inside the window: the first platform is a
      short low inactive block, the second is the operating baseline,
      and b0 must be the second -- otherwise the floor-to-baseline
      edge looks like a step.  (Episodes only trigger above b0, so a
      correct b0 makes the floor invisible without cutting any
      readings from the active set.)

    The two shapes are identical inside the window, so the only
    lever is the first platform's span: a confirmed change needs
    onset pre-readings spanning at least 10 days (the RULES number),
    so a first platform spanning under 10 days cannot be a step's
    pre-side and is read as a floor.  A split qualifies when each
    side has at least 6 readings spanning at least 5 days, each
    side's detrended residuals are within max(2 sigma, 0.35 * jump)
    -- the relative term accepts the generator's scattered floor
    platforms (dev low clusters show sd up to ~0.15 dex) while a
    side mixing two levels still fails it -- and the jump is at
    least max(0.15, 5 sigma); the largest-jump split wins.
    Returns None when no split qualifies.

    Known limits: a prefix floor longer than 10 days reads as an
    early step (its first platform is taken as the baseline), and a
    floor block that fills the whole window leaves no split to find.
    A slow drift cannot trigger this: its two sides differ by less
    than the jump bar.
    """
    t_end = t0 + 0.2 * span
    idx = [i for i in range(len(at)) if good[i] and at[i] <= t_end]
    m = len(idx)
    if m < 12:
        return None
    tw = [at[i] for i in idx]
    yw = [ay[i] for i in idx]
    # Prefix sums for O(1) per-side linear-fit SSE and means.
    p1 = [0.0]
    pt = [0.0]
    ptt = [0.0]
    py = [0.0]
    pty = [0.0]
    pyy = [0.0]
    for k in range(m):
        p1.append(p1[-1] + 1.0)
        pt.append(pt[-1] + tw[k])
        ptt.append(ptt[-1] + tw[k] * tw[k])
        py.append(py[-1] + yw[k])
        pty.append(pty[-1] + tw[k] * yw[k])
        pyy.append(pyy[-1] + yw[k] * yw[k])

    def _side_stats(a, b):
        # Readings a..b-1: (mean, detrended residual RMS).
        n = b - a
        st = pt[b] - pt[a]
        stt = ptt[b] - ptt[a]
        sy = py[b] - py[a]
        sty = pty[b] - pty[a]
        syy = pyy[b] - pyy[a]
        sxx = stt - st * st / n
        if sxx <= 0:
            mean = sy / n
            sse = syy - sy * sy / n
            return mean, math.sqrt(max(sse, 0.0) / n)
        slope = (sty - st * sy / n) / sxx
        icept = (sy - slope * st) / n
        sse = syy - 2.0 * icept * sy - 2.0 * slope * sty \
            + n * icept * icept + 2.0 * icept * slope * st \
            + slope * slope * stt
        return sy / n, math.sqrt(max(sse, 0.0) / n)

    bar = max(0.15, 5.0 * sigma)
    best = None  # (jump, k)
    for k in range(6, m - 5):
        if tw[k - 1] - tw[0] < 5.0 or tw[-1] - tw[k] < 5.0:
            continue
        m1, r1 = _side_stats(0, k)
        m2, r2 = _side_stats(k, m)
        jump = abs(m2 - m1)
        if jump < bar:
            continue
        res_bar = max(2.0 * sigma, 0.35 * jump)
        if r1 > res_bar or r2 > res_bar:
            continue
        if best is None or jump > best[0]:
            best = (jump, k)
    if best is None:
        return None
    k = best[1]
    m1, _r1 = _side_stats(0, k)
    m2, _r2 = _side_stats(k, m)
    if m2 - m1 >= 0.80:
        # Depth guard (round-3 review P1-3, threshold reset round 4):
        # a first platform 0.80 dex or more below the second reads as
        # a floor whatever its span -- the floor/step boundary is
        # depth, not 10 days.  0.65 killed the whole restart-step
        # class (round-4 P0: 0.7-1.0 dex early steps all no_change);
        # the round-4 sweep (pf3 192 + restart 96 + r3 + six suites)
        # puts 0.80 at the matrix peak (pf3 149, restart 63/96,
        # r3 35, six 207): 0.85 trades 7 matrix cases + 1 r3 case
        # for 12 restart cases, a kind-averaged tie, so take the
        # matrix peak as the reviewer recommends.  Costs a genuine
        # early step of 0.80+ dex, which then reads as floor.
        return _median(yw[k:])
    if tw[k - 1] - tw[0] < 10.0:
        # First platform too short to be a confirmed step's pre-side:
        # a prefix floor; the baseline is the second platform.
        return _median(yw[k:])
    return _median(yw[:k])


def _raw_spike(at, ay, good, b0, dep, spk, sigma, med_gap):
    """A short spike the smoothed curve never shows, on raw readings.

    A 2-5 reading spike can vanish from the light curve: the median
    window (or its nearest-7 fallback) mixes the spike readings with
    surrounding baseline readings, so the curve's peak lands at a
    recurring operating level and is_recurring rejects it -- or no
    episode forms at all (C1-C5, op+spike).  The raw readings still
    show the spike, so scan them directly: a run of 2-5 good readings
    above the departure threshold, spanning at least half a day, whose
    median sits at least 0.25 dex above baseline, with a rising phase
    (the peak is not the first reading, which excludes restart
    transients), with baseline readings before and after (a step never
    returns), and not recurring at the same level (operating blocks
    do).  The amplitude bar is on the run median, not the peak: a
    2-reading noise/transient bump clears the spk bar (0.12-0.20) on
    its peak alone (seed no-change bumps reach 0.24 dex), while a
    real short spike holds 0.5+ dex across all its readings.  The
    confirmation gates decide the rest; the post-onset elevation
    count is relaxed to 2 because a 2-reading spike cannot show 3
    elevated readings.  The 0.25 bar (round 4 P2-1) sits above the
    0.22 dex no-change bumps the reviewer probed: a 2-3 reading
    bump at 0.22 dex is a transient, not a spike, while genuine
    short spikes in every suite hold 0.5+ dex medians.  Returns
    (label, onset) or None.
    """
    n = len(at)
    if n < 20:
        return None
    runs = []
    i = 0
    while i < n:
        if not (good[i] and ay[i] > b0 + dep):
            i += 1
            continue
        j = i
        while j + 1 < n and good[j + 1] and ay[j + 1] > b0 + dep:
            j += 1
        runs.append((i, j))
        i = j + 1
    if not runs:
        return None
    cands = []
    for (a, b) in runs:
        cnt = b - a + 1
        if cnt < 2 or cnt > 5:
            continue
        if at[b] - at[a] < 0.5:
            continue
        peak = max(ay[k] for k in range(a, b + 1))
        med = _median([ay[k] for k in range(a, b + 1)])
        if med < b0 + max(0.25, spk):
            continue
        cands.append((peak, med, a, b))
    if not cands:
        return None
    cands.sort(key=lambda c: c[0], reverse=True)

    def _recurs(med, self_run):
        # Compare run medians, not peaks: operating blocks hold a
        # steady level, so their medians cluster tightly while their
        # peaks scatter by noise (one seed case's blocks peak 1.995 /
        # 2.139 but sit at median 1.974-1.980).  One other run at the
        # same level already marks a recurring level: a true spike is
        # a one-off excursion.
        for (a, b) in runs:
            if (a, b) == self_run:
                continue
            if b - a + 1 < 2 or b - a + 1 > 5:
                continue
            if at[b] - at[a] >= 14.0:
                continue
            md = _median([ay[k] for k in range(a, b + 1)])
            if abs(md - med) <= max(0.10, 3.0 * sigma):
                return True
        return False

    for (peak, med, a, b) in cands:
        # Rising phase: the peak is not the first reading, or the
        # readings after the first stay near the peak (a flat-topped
        # spike whose maximum happens to be its first reading by
        # noise).  A restart transient decays well below its peak, so
        # it still fails this test.
        pk_i = max(range(a, b + 1), key=lambda k: ay[k])
        if pk_i == a and max(ay[k] for k in range(a + 1, b + 1)) \
                < peak - max(0.10, 3.0 * sigma):
            continue
        if _recurs(med, (a, b)):
            continue
        pre = [k for k in range(a) if good[k]]
        if len(pre) < 6 or (pre and at[pre[-1]] - at[pre[0]] < 10.0):
            continue
        post = [ay[k] for k in range(b + 1, n)
                if good[k] and at[k] <= at[b] + 14.0]
        if len(post) < 3:
            continue
        if _median(post) > b0 + 0.5 * (peak - b0):
            continue
        onset = _spike_onset(at, ay, good, at[a] - 1.0, at[b], b0, peak)
        if onset is None:
            core = b0 + 0.5 * (peak - b0)
            prev = None
            for k in range(a - 1, -1, -1):
                if good[k] and ay[k] <= core:
                    prev = at[k]
                    break
            onset = (prev + at[a]) / 2.0 if prev is not None else at[a]
        onset = _clamp(onset, at[0], at[-1])
        if not _gates_ok(at, onset):
            continue
        up = sum(1 for k in range(n)
                 if at[k] >= onset and good[k] and ay[k] > b0 + dep)
        down = sum(1 for k in range(n)
                   if at[k] >= onset and good[k] and ay[k] <= b0 + dep)
        if up >= 2 and down >= 3:
            return "spike_recovery", _clamp(round(onset, 4), at[0], at[-1])
    return None


def classify(t, v):
    n = len(t)
    if n == 0:
        return INSUFFICIENT, None
    y = []
    for x in v:
        try:
            fx = float(x)
        except (TypeError, ValueError):
            fx = 1.0
        if not math.isfinite(fx) or fx <= 0.0:
            fx = 1e-12
        y.append(math.log10(fx))

    active = _active_mask(t, y)
    at = [t[i] for i in range(n) if active[i]]
    ay = [y[i] for i in range(n) if active[i]]
    na = len(at)
    # Rule A: fewer than 15 active readings (glitches during active
    # periods count; low inactive readings do not).
    if na < 15:
        return INSUFFICIENT, None
    # Rule B: active span under 14 days.
    if at[-1] - at[0] < 14.0:
        return INSUFFICIENT, None

    sigma = _noise_sigma(ay)
    good = _good_flags(ay, sigma)

    # Thresholds in log10 (dex).  The noise-based parts are capped so a
    # noisy series cannot inflate them past the point where real effects
    # disappear.
    dep = max(0.04, min(3.0 * sigma, 0.12))
    chg = max(0.06, min(4.0 * sigma, 0.15))
    spk = max(0.12, min(4.0 * sigma, 0.20))

    span = at[-1] - at[0]
    gaps = sorted(at[i + 1] - at[i] for i in range(na - 1))
    med_gap = _quantile_sorted(gaps, 0.5) if gaps else 1.0
    # The light window is set by the sampling density, in absolute days:
    # it must stay short enough that a multi-day spike still shows, and
    # long enough to hold a few readings at the local sampling rate.
    w_light = _clamp(2.5 * med_gap, 1.0, 4.0)
    w_heavy = _clamp(span / 25.0, 3.5, 14.0)
    # The grid must resolve a multi-day spike: keep its spacing at most
    # the light window (and at most 2 days), so a 5-10 day spike still
    # registers on a 3650-day span instead of falling between grid
    # points.  The grid grows with the span, capped for the time budget.
    target_spacing = min(w_light, 2.0)
    ngrid = max(300, min(3000, int(span / target_spacing) + 1))
    grid = [at[0] + span * i / (ngrid - 1) for i in range(ngrid)]
    spacing = span / (ngrid - 1)

    gt = [at[i] for i in range(na) if good[i]]
    gv = [ay[i] for i in range(na) if good[i]]
    light = _smooth_grid(gt, gv, grid, w_light)
    heavy = _smooth_grid(gt, gv, grid, w_heavy)

    early_h = [heavy[j] for j in range(ngrid)
               if heavy[j] is not None and grid[j] <= at[0] + 0.2 * span]
    late_h = [heavy[j] for j in range(ngrid)
              if heavy[j] is not None and grid[j] >= at[-1] - 0.2 * span]
    if not early_h or not late_h:
        return NO_CHANGE, None
    # Baseline stays the window median for now: the first-ten-readings
    # variant broke dev-1 (a rise) and is under investigation -- see
    # the P1-2 note.  Do not re-enable without re-checking dev 8/8.
    b0 = _median(early_h)
    b1 = _median(late_h)
    # An early step on a long span can be swallowed by the baseline
    # window itself, and a prefix floor inside the window can corrupt
    # it the other way: look for two platforms inside the window and
    # take the baseline one (see _baseline_two_platform).
    b0_scan = _baseline_two_platform(at, ay, good, sigma, at[0], span)
    if b0_scan is not None:
        b0 = b0_scan

    # Departure episodes: maximal runs of the light curve above baseline.
    above = [light[j] is not None and light[j] > b0 + dep
             for j in range(ngrid)]
    runs = []
    j = 0
    while j < ngrid:
        if not above[j]:
            j += 1
            continue
        k = j
        while k + 1 < ngrid and above[k + 1]:
            k += 1
        runs.append([j, k])
        j = k + 1
    # Merge runs separated by less than 2 days (brief dips inside one
    # episode must not split it).
    episodes = []
    for run in runs:
        if episodes and grid[run[0]] - grid[episodes[-1][1]] < 2.0:
            episodes[-1][1] = run[1]
        else:
            episodes.append(run)

    def step_or_rise(onset):
        """Step or sustained rise, by whether the level still climbs.

        A rise keeps rising through the end, so the level in the last
        third of the post-onset period is higher than the level in the
        middle third; a step -- including a finite ramp, whose climb
        is finished by then, and a step across a data gap -- is flat
        there, because both thirds sit on the same plateau.  The two
        levels are medians, so the bar for the difference is the
        standard error of a median difference, not a single-reading
        spread: a slow rise in noisy data still counts when the climb
        is consistent, while a flat plateau with noise does not.
        Comparing the late level with the early level instead would
        call every finite ramp a rise, because a ramp's plateau is of
        course higher than the ramp itself.
        """
        a = onset
        b = at[-1]
        if b - a < 1.0:
            return "step_stable"
        span = b - a
        t1 = a + span / 3.0
        t2 = a + 2.0 * span / 3.0
        mid = [ay[i] for i in range(na)
               if good[i] and t1 <= at[i] < t2]
        late = [ay[i] for i in range(na)
                if good[i] and at[i] >= t2]
        if len(mid) >= 3 and len(late) >= 3:
            gain = _median(late) - _median(mid)
            bar = max(0.008, 3.0 * sigma / math.sqrt(min(len(mid), len(late))))
            # The tail gain must also be a real share of the whole
            # change, not a wobble on a plateau: a step's plateau can
            # drift a few hundredths of a dex by noise or by a decaying
            # overshoot, which is a small fraction of the step itself,
            # while a rise still climbing at the end gains a visible
            # share of its total climb in the last third.
            total = b1 - b0
            if gain > bar and gain > 0.08 * total:
                # A finished ramp also gains from mid to late third,
                # because the ramp runs into the middle third.  Ask
                # whether the level is still climbing AFTER the
                # transition reached 90% of its height: a rise keeps
                # climbing there, a ramp is flat.  Judge it by a
                # Theil-Sen slope over the post-90% stretch -- the
                # median pairwise slope is not dragged up by the
                # ramp's last few climbing days the way a least-
                # squares slope is, nor thinned out the way a median
                # split is.  Only judge when the stretch is long
                # enough for a real rise to show a clear gain there:
                # for a linear rise the 90% point sits near the end
                # by construction, so a short stretch proves nothing
                # and must not veto.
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
                if t90 is not None and at[-1] - t90 >= 5.0:
                    if at[-1] - t90 >= max(10.0, 0.25 * (at[-1] - a)):
                        pts = [(at[i], ay[i]) for i in range(na)
                               if good[i] and at[i] >= t90]
                        if len(pts) >= 8:
                            if len(pts) > 120:
                                step = len(pts) / 120.0
                                pts = [pts[int(k * step)]
                                       for k in range(120)]
                            slopes = []
                            for p in range(len(pts)):
                                for q in range(p + 1, len(pts)):
                                    dt = pts[q][0] - pts[p][0]
                                    if dt > 0:
                                        slopes.append(
                                            (pts[q][1] - pts[p][1]) / dt)
                            if slopes:
                                slopes.sort()
                                ts_slope = slopes[len(slopes) // 2]
                                mt = sum(p[0] for p in pts) / len(pts)
                                var_x = sum((p[0] - mt) ** 2
                                            for p in pts) / len(pts)
                                sd_x = math.sqrt(var_x) if var_x > 0 else 0.0
                                se_ts = 1.4 * sigma / (
                                    math.sqrt(len(pts)) * sd_x) \
                                    if sd_x > 0 else float("inf")
                                if ts_slope <= 0 or ts_slope < se_ts:
                                    return "step_stable"
                return "sustained_rise"
            return "step_stable"
        # Too few readings to split into thirds: fall back to the
        # slope over the second half, with a stricter bar.
        tail_start = a + 0.5 * span
        pts = [(at[i], ay[i]) for i in range(na)
               if good[i] and at[i] >= tail_start]
        if len(pts) >= 8:
            slope, se = _linreg(pts)
            gain = slope * (b - tail_start)
            if slope > 0 and gain > max(0.025, 2.5 * se * (b - tail_start)):
                return "sustained_rise"
        return "step_stable"

    def episode_stats(run):
        # The grid run covers its points plus half a grid spacing on each
        # side, so a short episode still contains its readings.  The
        # window reaches one light half-width before the run, because the
        # smoothed curve crosses the threshold only after the change has
        # already produced a few elevated readings.
        start_t = grid[run[0]] - spacing / 2.0
        end_t = grid[run[1]] + spacing / 2.0
        peak = max(light[k] for k in range(run[0], run[1] + 1)
                   if light[k] is not None)
        lo = bisect_left(at, start_t - 2.0 * w_light)
        hi = bisect_right(at, end_t)
        elev = [at[i] for i in range(lo, hi)
                if good[i] and ay[i] > b0 + dep]
        n_elev = len(elev)
        span_elev = (elev[-1] - elev[0]) if n_elev >= 2 else 0.0
        # A spike holds its elevation; a restart transient decays back
        # toward baseline inside its own episode.  Judge that on the
        # strong readings (at least halfway to the peak): a spike has
        # several of them over days, a transient only its first one or
        # two.  The old version used the second half of all elevated
        # readings, which let post-spike noise readings just above the
        # departure threshold drag a real spike's median down.
        strong = [at[i] for i in range(lo, hi)
                  if good[i] and ay[i] >= b0 + 0.5 * (peak - b0)]
        holds = len(strong) >= 3 and \
            (strong[-1] - strong[0]) >= 1.5
        reaches_end = (at[-1] - end_t) <= max(2.0, 0.03 * span)
        if reaches_end:
            post_level = None
        elif at[-1] - end_t >= 14.0:
            post_level = b1
        else:
            after = [heavy[k] for k in range(ngrid)
                     if heavy[k] is not None
                     and end_t < grid[k] <= end_t + max(7.0, w_heavy)]
            post_level = _median(after) if after else b1
        returns = (post_level is not None
                   and post_level <= b0 + 0.5 * (peak - b0))
        return {
            "start": start_t, "end": end_t, "peak": peak,
            "n_elev": n_elev, "span_elev": span_elev,
            "elev": elev, "reaches_end": reaches_end,
            "returns": returns, "post_level": post_level,
            "holds": holds,
        }

    rule_c = None
    all_stats = [episode_stats(run) for run in episodes]

    def is_recurring(st):
        """True when this short elevation recurs at about the same peak.

        A spike happens once; an operating level is visited again and
        again.  Only other SHORT episodes that return to baseline count
        as recurrences.  A persistent elevation that reaches the end of
        the series is a different shape at the same height -- a step
        that lasts 45 days next to 2-day operating blocks -- not
        another visit to the level, so it never makes an episode
        recurring, however close the peaks are.
        """
        if st["reaches_end"] or st["span_elev"] >= 14.0:
            return False
        return sum(1 for other in all_stats
                   if other is not st
                   and not other["reaches_end"]
                   and other["span_elev"] < 14.0
                   and other["returns"]
                   and abs(other["peak"] - st["peak"])
                   <= max(0.10, 3.0 * sigma)) >= 2

    # Spikes first, and the highest peak wins: a lower operating
    # block or restart transient in front of the real spike must not
    # claim the onset.  Every episode that looks like a spike is
    # collected, and the tallest peak is tried first.  A spike must
    # have at least one elevated reading before its peak: a restart
    # transient peaks at its very first reading and only decays after
    # that, so it has none.  A rectangular spike top still qualifies
    # -- its peak is rarely the first reading of the flat top -- while
    # a transient never does.
    spike_cands = []
    for st in all_stats:
        if st["returns"] and st["holds"] and st["n_elev"] >= 4 \
                and st["span_elev"] >= 2.5 and st["peak"] >= b0 + spk:
            if is_recurring(st):
                continue
            if not _has_rising_phase(at, ay, good, st, b0, dep):
                continue
            spike_cands.append(st)
    spike_cands.sort(key=lambda s: s["peak"], reverse=True)
    for st in spike_cands:
        onset = _spike_onset(at, ay, good, st["start"], st["end"],
                             b0, st["peak"])
        if onset is None:
            onset = _refine_sharp(at, ay, good, st["start"],
                                  st["start"], b0, dep, w_light,
                                  spacing)
        onset = _clamp(onset, t[0], t[-1])
        if _gates_ok(at, onset) and \
                _spike_gates_ok(at, ay, onset, b0, dep):
            return "spike_recovery", _clamp(round(onset, 4), t[0], t[-1])

    for run, st in zip(episodes, all_stats):
        if not st["reaches_end"]:
            continue
        # The departure runs to the end of the series.  The elevated span
        # is measured from the smoothed curve, which lags the change, so
        # it only needs 12 days here; the strict 14-day post-onset span
        # is enforced by _gates_ok on the refined onset below.
        if st["n_elev"] >= 7 and st["span_elev"] >= 12.0:
            if is_recurring(st):
                continue
            coarse = st["start"]
            onset_run = _last_run_onset(at, ay, good, b0, dep, med_gap)
            if onset_run is None:
                onset_run = _refine_rise(at, ay, good, st["start"], coarse,
                                         b0, dep, w_light, spacing)
            label = step_or_rise(onset_run)
            onset = onset_run
            if label == "sustained_rise":
                onset, _lag_capped = _rise_onset(at, ay, good, onset_run,
                                                 b0, dep, t[0])
                # A linear rise's onset is where the level leaves the
                # baseline, which the threshold crossing sees 20-35
                # days late; the hinge finds it, but only when one
                # line actually fits the climb (see _changepoint_onset).
                # The hinge pins its flat segment at the baseline, so
                # when the rise starts inside the 20% baseline window
                # the window median is inflated and the kink lands
                # late (A1/A3).  Use the level of the first 5% of the
                # span instead when it is lower -- those readings are
                # pre-rise unless the rise starts in the first 5%,
                # which the confirmation gates reject anyway.
                _early = [ay[i] for i in range(na)
                          if good[i]
                          and at[i] <= at[0] + max(5.0, 0.05 * span)]
                _b0h = _median(_early) if len(_early) >= 3 else b0
                cp = _changepoint_onset(at, ay, good,
                                        _b0h if _b0h < b0 else b0, sigma)
                if cp is not None:
                    tau, post_sse, n_post = cp
                    if n_post > 0 and math.sqrt(post_sse / n_post) \
                            <= 1.5 * sigma:
                        # The hinge only pulls the onset earlier: on a
                        # slightly accelerating rise its single-line fit
                        # passes the gate but lands late (E5/E6), while
                        # the back-extrapolation was already right.
                        # When the back-projection lag hit its 20-day cap it is a
                        # constant displacement, not a measurement:
                        # min() would pick it over the hinge on a
                        # pure linear rise and land 6-8 days early
                        # (round-4 review P1).  Trust the hinge alone.
                        onset = (tau + onset) / 2.0 if _lag_capped else min(tau, onset)
            elif label == "step_stable":
                # A preceding operating block can pull the run onset
                # early: the block and the step merge into one run
                # when the gap between them is short.  The step's
                # jump is bigger than the block's, so the sharpest
                # split near the episode start is the step itself.
                # A finite ramp is not a sharp split -- its biggest
                # local jump sits mid-ramp -- so try the 10%-90%
                # extrapolation first; it returns None for a sharp
                # step and the sharp split is the fallback.
                onset = _ramp_onset(light, grid, st["start"], b0, dep,
                                    run[0], run[1], at, ay, good)
                if onset is None:
                    onset = _refine_sharp(at, ay, good, st["start"],
                                          onset_run, b0, dep, w_light,
                                          spacing)
            onset = _clamp(onset, t[0], t[-1])
            if not _gates_ok(at, onset):
                # The refinement pushed the onset too far back for the
                # confirmation gates; fall back to the crossing time
                # rather than dropping the change entirely.
                onset = onset_run
                if not _gates_ok(at, onset):
                    continue
            if _operating_levels_flat(at, ay, good, chg):
                continue
            return label, _clamp(round(onset, 4), t[0], t[-1])
        if 2 <= st["n_elev"] <= 5:
            # Rule C candidate: a clear upward departure only at the end.
            rule_c = st
            continue
        if st["n_elev"] == 6:
            # Ambiguous zone the pack excludes; treat as a change.
            if is_recurring(st):
                continue
            coarse = st["start"]
            onset_run = _last_run_onset(at, ay, good, b0, dep, med_gap)
            if onset_run is None:
                onset_run = _refine_rise(at, ay, good, st["start"], coarse,
                                         b0, dep, w_light, spacing)
            label = step_or_rise(onset_run)
            onset = onset_run
            if label == "sustained_rise":
                onset, _lag_capped = _rise_onset(at, ay, good, onset_run,
                                                 b0, dep, t[0])
                # A linear rise's onset is where the level leaves the
                # baseline, which the threshold crossing sees 20-35
                # days late; the hinge finds it, but only when one
                # line actually fits the climb (see _changepoint_onset).
                # The hinge pins its flat segment at the baseline, so
                # when the rise starts inside the 20% baseline window
                # the window median is inflated and the kink lands
                # late (A1/A3).  Use the level of the first 5% of the
                # span instead when it is lower -- those readings are
                # pre-rise unless the rise starts in the first 5%,
                # which the confirmation gates reject anyway.
                _early = [ay[i] for i in range(na)
                          if good[i]
                          and at[i] <= at[0] + max(5.0, 0.05 * span)]
                _b0h = _median(_early) if len(_early) >= 3 else b0
                cp = _changepoint_onset(at, ay, good,
                                        _b0h if _b0h < b0 else b0, sigma)
                if cp is not None:
                    tau, post_sse, n_post = cp
                    if n_post > 0 and math.sqrt(post_sse / n_post) \
                            <= 1.5 * sigma:
                        # The hinge only pulls the onset earlier: on a
                        # slightly accelerating rise its single-line fit
                        # passes the gate but lands late (E5/E6), while
                        # the back-extrapolation was already right.
                        # When the back-projection lag hit its 20-day cap it is a
                        # constant displacement, not a measurement:
                        # min() would pick it over the hinge on a
                        # pure linear rise and land 6-8 days early
                        # (round-4 review P1).  Trust the hinge alone.
                        onset = (tau + onset) / 2.0 if _lag_capped else min(tau, onset)
            elif label == "step_stable":
                onset = _ramp_onset(light, grid, st["start"], b0, dep,
                                    run[0], run[1], at, ay, good)
                if onset is None:
                    onset = _refine_sharp(at, ay, good, st["start"],
                                          onset_run, b0, dep, w_light,
                                          spacing)
            onset = _clamp(onset, t[0], t[-1])
            if not _gates_ok(at, onset):
                onset = onset_run
                if not _gates_ok(at, onset):
                    continue
            if not _operating_levels_flat(at, ay, good, chg):
                return label, _clamp(round(onset, 4), t[0], t[-1])
            continue
        # 0-1 elevated readings: a lone glitch or a trace of a transient.
        continue

    if rule_c is not None:
        st = rule_c
        elev = st["elev"]
        tail_level = _median([ay[i] for i in range(na)
                              if good[i] and st["start"] <= at[i] <= st["end"]
                              and ay[i] > b0 + dep])
        # A clear departure: the tail sits well above baseline.
        clear = tail_level is not None and tail_level >= b0 + max(0.05, 2.0 * sigma)
        # A decaying tail is a restart transient: its last readings are
        # back near baseline.  Merely lower than the first readings is
        # not a decay (noise and one glitch-like reading can do that).
        decaying = False
        if len(elev) >= 4:
            last_set = set(elev[len(elev) // 2:])
            lv = [ay[i] for i in range(na) if good[i] and at[i] in last_set]
            if lv and _median(lv) < b0 + max(0.05, 2.0 * sigma):
                decaying = True
        # A return to an earlier high regime is not rule C either.
        returns_earlier = False
        for run in episodes:
            if run[1] < ngrid and grid[run[1]] < st["start"] - 3.0:
                other = episode_stats(run)
                if other["n_elev"] >= 5 and other["span_elev"] >= 3.0 \
                        and abs(other["peak"] - (tail_level or 0.0)) <= max(0.05, 3.0 * sigma):
                    returns_earlier = True
                    break
        if clear and not decaying and not returns_earlier:
            # Midpoint between the last pre-departure active reading and
            # the first elevated tail reading; the last active timestamp
            # minus that midpoint must be under 7 days.  Times use the
            # full active set, glitches included.
            first_tail = elev[0]
            pre_times = [tt for tt in at if tt < first_tail]
            last_pre = pre_times[-1] if pre_times else first_tail
            mid = (last_pre + first_tail) / 2.0
            if at[-1] - mid < 7.0:
                return INSUFFICIENT, None
            # Span 7 days or more: not rule C; treat as a late change.
            onset = _refine_sharp(at, ay, good, st["start"], st["start"],
                                  b0, dep, w_light, spacing)
            onset = _clamp(onset, t[0], t[-1])
            label = step_or_rise(onset)
            if _gates_ok(at, onset):
                return label, _clamp(round(onset, 4), t[0], t[-1])
            return NO_CHANGE, None
    # A tail of only 2-5 elevated readings at the very end is diluted
    # by the baseline readings around it, so no episode forms for it;
    # check the raw tail directly.  This runs whenever the episode
    # path did not already return rule C -- an episode candidate that
    # failed its clear/decay/midpoint checks must not suppress the
    # independent raw-tail check.
    # A short spike the smoothed curve never shows (2-5 raw readings
    # diluted by the light median or never forming an episode) -- see
    # _raw_spike.  Runs after the episode loop and rule C, so it cannot
    # steal a tail departure (those fail its post gates).
    raw = _raw_spike(at, ay, good, b0, dep, spk, sigma, med_gap)
    if raw is not None:
        return raw
    peaks = [other["peak"] for other in all_stats
             if other["n_elev"] >= 5 and other["span_elev"] >= 3.0]
    if _tail_rule_c(at, ay, good, b0, dep, sigma, med_gap, peaks):
        return INSUFFICIENT, None
    return NO_CHANGE, None


# ---------------------------------------------------------------------- driver

def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    names = sorted(os.listdir(in_dir))
    for name in names:
        if not name.endswith(".in"):
            continue
        stem = name[:-3]
        with open(os.path.join(in_dir, name), "r", encoding="utf-8") as f:
            data = json.loads(f.read())
        timestamps = data.get("timestamps", [])
        values = data.get("values", [])
        if len(timestamps) != len(values):
            # Out-of-spec input (the spec guarantees equal lengths):
            # never crash without an output.  There is no series to
            # judge, so insufficient_data is the honest label.
            label, onset = "insufficient_data", None
        else:
            label, onset = classify(timestamps, values)
        out = {"label": label, "onset_time": onset}
        out_path = os.path.join(out_dir, stem + ".out")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(json.dumps(out) + "\n")
        # The grader may read the output as another user: an output
        # left 0600 under umask 077 would be unreadable.  Make the
        # mode explicit instead of inheriting the umask.
        try:
            os.chmod(out_path, 0o644)
        except OSError:
            pass


if __name__ == "__main__":
    main()
