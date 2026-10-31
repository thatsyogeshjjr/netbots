"""Shared helpers for the validation folder: paths, CSV I/O, exact AoI, statistics, plot style.

Nothing here imports MuJoCo or ns-3; only numpy (and matplotlib in `style()`).
"""
import csv
import json
import math
import os
import sys

import numpy as np

VAL_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(VAL_DIR)                              # netbots repo root
RESULTS = os.path.join(REPO, "results")
OUTPUT = os.path.join(VAL_DIR, "output")
EXTERNAL_DATA = os.path.join(VAL_DIR, "external_data")       # downloaded datasets (cache)

TICK_NS = 2_000_000          # physics tick: a message is consumed at the first tick >= its arrival
PERIOD_NS = 100_000_000      # 10 Hz state updates
OFFSET_NS = 10_000_000       # robot i starts sending at i * 10 ms
STATE_PAYLOAD = 56           # bytes (Netbots state message)
STATE_IP = STATE_PAYLOAD + 28


def out(*parts):
    p = os.path.join(OUTPUT, *parts)
    os.makedirs(os.path.dirname(p) if os.path.splitext(p)[1] else p, exist_ok=True)
    return p


def read_csv(path, numeric=True):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if numeric:
        for r in rows:
            for k, v in r.items():
                try:
                    r[k] = float(v)
                except (TypeError, ValueError):
                    pass
    return rows


def write_csv(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    keys = list(rows[0].keys())
    for r in rows[1:]:
        keys += [k for k in r if k not in keys]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, default=float)


def require_internal():
    """External checks reuse the fit from the internal stage; make sure it has run."""
    p = os.path.join(OUTPUT, "data", "configs.csv")
    if not os.path.exists(p):
        sys.exit("run the internal stage first:  python3 validation/run_all.py --internal-only")
    return p


# ------------------------------------------------------------------ AoI
def aoi_exact(updates, t_end):
    """Exact time-average, peak and std of AoI for one receiver-source pair.

    updates: iterable of (t_consume, t_generated) in any time unit, for every applied update.
    The age grows at unit slope between consumptions; integrated piecewise (no sampling).
    Returns (mean, peak_mean, std) over [first consumption, t_end]; NaNs if no update.
    """
    u = sorted(updates)
    if not u:
        return float("nan"), float("nan"), float("nan")
    area = area2 = 0.0
    peaks = []
    (a, g) = u[0]
    for b, g2 in u[1:] + [(t_end, None)]:
        x0, x1 = a - g, b - g
        area += (x1 ** 2 - x0 ** 2) / 2
        area2 += (x1 ** 3 - x0 ** 3) / 3
        if g2 is not None:
            peaks.append(x1)
            if g2 > g:                 # a fresher update resets the age; an older one is ignored
                g = g2
        a = b
    T = t_end - u[0][0]
    m = area / T
    return m, (float(np.mean(peaks)) if peaks else float("nan")), math.sqrt(max(area2 / T - m * m, 0.0))


def aoi_window(updates, t0, t_end, g0=0.0):
    """Exact time-average AoI over the fixed window [t0, t_end].

    Unlike `aoi_exact` (which, like analysis/metrics.py, starts at the first update), time before
    any update counts too, with the initial information generated at `g0` (robots start from known
    poses at t = 0). This matters when a real network starts in an outage. Returns (mean, max).
    """
    u = sorted(updates)
    g, a, area, peak = g0, t0, 0.0, 0.0
    for b, g2 in u + [(t_end, None)]:
        b = min(max(b, t0), t_end)
        if b > a:
            area += ((b - g) ** 2 - (a - g) ** 2) / 2
            peak = max(peak, b - g)
            a = b
        if g2 is not None and g2 > g:
            g = g2
    return area / (t_end - t0), peak


def consume_tick(t_rx_ns):
    return -(-int(t_rx_ns) // TICK_NS) * TICK_NS


def predecessor_aoi_from_deliveries(deliveries_csv, n, t_end_ns):
    """Mean predecessor AoI (s), averaged over followers, from a Netbots deliveries.csv."""
    ups = {i: [] for i in range(1, n)}
    for r in read_csv(deliveries_csv, numeric=False):
        if r["outcome"] in ("applied", "stale"):
            d, s = int(r["dst"]), int(r["src"])
            if s == d - 1:
                ups[d].append((int(r["t_consume_ns"]) / 1e9, int(r["t_gen_ns"]) / 1e9))
    vals = [aoi_exact(u, t_end_ns / 1e9) for u in ups.values() if u]
    return tuple(float(np.mean([v[k] for v in vals])) for k in range(3))


def predecessor_aoi_window(deliveries_csv, n, t0_s, t_end_s):
    """Mean and peak predecessor AoI (s) over the fixed window [t0, t_end], averaged over followers."""
    ups = {i: [] for i in range(1, n)}
    for r in read_csv(deliveries_csv, numeric=False):
        if r["outcome"] in ("applied", "stale"):
            d, s = int(r["dst"]), int(r["src"])
            if s == d - 1:
                ups[d].append((int(r["t_consume_ns"]) / 1e9, int(r["t_gen_ns"]) / 1e9))
    vals = [aoi_window(u, t0_s, t_end_s) for u in ups.values()]
    return float(np.mean([v[0] for v in vals])), float(np.mean([v[1] for v in vals]))


# ------------------------------------------------------------------ statistics
def linfit(x, y):
    b, a = np.polyfit(np.asarray(x, float), np.asarray(y, float), 1)
    return float(a), float(b)


def r2_score(y, yhat):
    y, yhat = np.asarray(y, float), np.asarray(yhat, float)
    return float(1 - ((y - yhat) ** 2).sum() / ((y - y.mean()) ** 2).sum())


# ------------------------------------------------------------------ plotting
COL = {"latency": "#c0504d", "jitter": "#1f4e79", "loss": "#2e8b57", "load": "#8064a2",
       "baseline": "#7f7f7f", "external": "#e08a00"}
W1 = 3.45   # IEEE single-column width (in)


def style():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "serif", "font.serif": ["Times New Roman", "Times", "Nimbus Roman", "DejaVu Serif"],
        "mathtext.fontset": "stix", "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
        "legend.fontsize": 6.5, "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.linewidth": 0.6,
        "lines.linewidth": 1.1, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
        "grid.color": "#dddddd", "grid.linewidth": 0.5, "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
    })
    return plt
