"""Paper statistics from the netbots results directory.

Adds predecessor-only AoI, peak AoI and AoI standard deviation (computed from each run's
deliveries.csv) to the per-run summary, aggregates over seeds per unique configuration and
compares how well each network metric explains formation (gap) error.
Usage (from the netbots repo root): python3 validation/internal/predictors.py  [repo dir] [output dir]
"""
import csv
import json
import os
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))                                  # validation/internal
REPO = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(HERE))
PAPER = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.join(os.path.dirname(HERE), "output")
OUT = os.path.join(PAPER, "data")
os.makedirs(OUT, exist_ok=True)
SWEEPS = ["latency", "loss", "jitter", "load"]


def pred_aoi(run_dir, n, t_end_ns):
    """Time-average, peak and std of AoI for the follower<-predecessor pairs (i, i-1)."""
    ups = defaultdict(list)
    with open(os.path.join(run_dir, "deliveries.csv")) as f:
        for r in csv.DictReader(f):
            if r["outcome"] in ("applied", "stale"):
                d, s = int(r["dst"]), int(r["src"])
                if s == d - 1:
                    ups[d].append((int(r["t_consume_ns"]), int(r["t_gen_ns"])))
    means, peaks, sds = [], [], []
    for d in range(1, n):
        u = sorted(ups[d])
        if not u:
            continue
        area = area2 = 0.0
        pk = []
        (a, g) = u[0]
        for b, g2 in u[1:] + [(t_end_ns, None)]:
            x0, x1 = (a - g) / 1e9, (b - g) / 1e9          # age at start / end of segment
            area += (x1 ** 2 - x0 ** 2) / 2
            area2 += (x1 ** 3 - x0 ** 3) / 3
            if g2 is not None:
                pk.append(x1)
            a, g = b, (g2 if g2 is not None else g)
        T = (t_end_ns - u[0][0]) / 1e9
        m = area / T
        means.append(m)
        sds.append(np.sqrt(max(area2 / T - m * m, 0)))
        peaks.append(np.mean(pk))
    return float(np.mean(means)), float(np.mean(peaks)), float(np.mean(sds))


rows = []
for exp in SWEEPS:
    with open(os.path.join(REPO, "results", exp, "summary.csv")) as f:
        for r in csv.DictReader(f):
            run = os.path.join(REPO, "results", exp, r["label"], f"seed{r['seed']}")
            n, dur = int(r["n"]), float(r["duration"])
            m, p, s = pred_aoi(run, n, int(dur * 1e9))
            rows.append(dict(exp=exp, label=r["label"], seed=int(r["seed"]),
                             delay=float(r["delayMs"]), jitter=float(r["jitterMs"]),
                             loss=float(r["loss"]), bg=float(r["bgKbps"]),
                             pdr=float(r["pdr"]), lat=float(r["lat_mean_ms"]), lat95=float(r["lat_p95_ms"]),
                             aoi_all=float(r["aoi_mean_s"]), aoi_pred=m, paoi=p, aoi_sd=s,
                             ooo=float(r["msg_out_of_order"]), gap=float(r["gap_err_mean_m"]),
                             gap_rms=float(r["gap_err_rms_m"]), dev=float(r["dev_from_ref_mean_m"])))

# one row per unique configuration (the zero point of every sweep is the same baseline)
agg = defaultdict(list)
for r in rows:
    key = (r["delay"], r["jitter"], r["loss"], r["bg"])
    agg[key].append(r)
uniq = []
for key, rs in agg.items():
    exp = next((r["exp"] for r in rs if not (r["label"].endswith("=0") or r["label"] in ("delayMs=0.1",))), "baseline")
    u = {"exp": exp, "label": rs[0]["label"] if exp != "baseline" else "baseline", "n_runs": len(rs)}
    for k in ["delay", "jitter", "loss", "bg"]:
        u[k] = key[["delay", "jitter", "loss", "bg"].index(k)]
    for k in ["pdr", "lat", "lat95", "aoi_all", "aoi_pred", "paoi", "aoi_sd", "ooo", "gap", "gap_rms", "dev"]:
        v = np.array([r[k] for r in rs])
        u[k], u[k + "_sd"] = float(v.mean()), float(v.std())
    uniq.append(u)
uniq.sort(key=lambda u: (u["exp"], u["delay"], u["jitter"], u["loss"], u["bg"]))

os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "configs.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(uniq[0].keys()))
    w.writeheader()
    w.writerows(uniq)


def r2(X, y):
    A = np.c_[np.ones(len(y)), X]
    res = y - A @ np.linalg.lstsq(A, y, rcond=None)[0]
    return 1 - res.var() / y.var()


def spearman(x, y):
    rx, ry = np.argsort(np.argsort(x)), np.argsort(np.argsort(y))
    return float(np.corrcoef(rx, ry)[0, 1])


y = np.array([u["gap"] for u in uniq])
col = lambda k: np.array([u[k] for u in uniq])
loss = 1 - col("pdr")
preds = {
    "Mean latency": col("lat")[:, None],
    "95th pct. latency": col("lat95")[:, None],
    "Packet loss (1-PDR)": loss[:, None],
    "Latency + loss": np.c_[col("lat"), loss],
    "Mean AoI (all pairs)": col("aoi_all")[:, None],
    "Mean AoI (predecessor)": col("aoi_pred")[:, None],
    "Peak AoI (predecessor)": col("paoi")[:, None],
    "AoI mean + std (pred.)": np.c_[col("aoi_pred"), col("aoi_sd")],
}
# leave-one-sweep-out R^2: fit on three sweeps (+baseline), predict the held-out sweep
def loso(X):
    pred = np.empty_like(y)
    exps = col("exp")
    for e in SWEEPS:
        tr, te = exps != e, exps == e
        A = np.c_[np.ones(tr.sum()), X[tr]]
        b = np.linalg.lstsq(A, y[tr], rcond=None)[0]
        pred[te] = np.c_[np.ones(te.sum()), X[te]] @ b
    base = exps == "baseline"
    A = np.c_[np.ones((~base).sum()), X[~base]]
    pred[base] = np.c_[np.ones(base.sum()), X[base]] @ np.linalg.lstsq(A, y[~base], rcond=None)[0]
    return 1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()


stats = []
for name, X in preds.items():
    s = {"predictor": name, "r2": r2(X, y), "loso_r2": loso(X)}
    s["spearman"] = spearman(X[:, 0], y) if X.shape[1] == 1 else float("nan")
    stats.append(s)
with open(os.path.join(OUT, "predictors.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["predictor", "r2", "loso_r2", "spearman"])
    w.writeheader()
    w.writerows(stats)

# per-sweep sensitivity: slope of gap error vs AoI (pred.)
slopes = {}
for e in SWEEPS:
    sel = [u for u in uniq if u["exp"] in (e, "baseline")]
    x, yy = np.array([u["aoi_pred"] for u in sel]), np.array([u["gap"] for u in sel])
    slopes[e] = float(np.polyfit(x, yy, 1)[0])
json.dump({"n_configs": len(uniq), "n_runs": len(rows), "slopes": slopes}, open(os.path.join(OUT, "meta.json"), "w"), indent=1)

print(f"{len(uniq)} unique configs from {len(rows)} runs")
for s in stats:
    print(f"{s['predictor']:26s} R2={s['r2']:.3f}  LOSO={s['loso_r2']:.3f}  rho={s['spearman']:.3f}")
print("slopes", {k: round(v, 3) for k, v in slopes.items()})
for u in uniq:
    print(f"{u['exp']:8s} {u['label']:14s} aoiA={u['aoi_all']:.3f} aoiP={u['aoi_pred']:.3f} pk={u['paoi']:.3f} sd={u['aoi_sd']:.3f} gap={u['gap']:.3f}±{u['gap_sd']:.3f}")

# event-triggered vs periodic (coupled mode): held-out check of the AoI fit
xa = np.array([u["aoi_pred"] for u in uniq])
fb, fa = np.polyfit(xa, y, 1)
pol = defaultdict(list)
with open(os.path.join(REPO, "results", "policy", "summary.csv")) as f:
    for r in csv.DictReader(f):
        run = os.path.join(REPO, "results", "policy", r["label"], f"seed{r['seed']}")
        m, p, s = pred_aoi(run, int(r["n"]), int(float(r["duration"]) * 1e9))
        pol[r["label"]].append((m, float(r["gap_err_mean_m"]), float(r["overhead_ip_Bps"]), float(r["pdr"])))
with open(os.path.join(OUT, "policy.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["label", "aoi_pred", "gap", "gap_pred_from_fit", "ip_Bps", "pdr"])
    for lab, v in pol.items():
        v = np.array(v).mean(axis=0)
        w.writerow([lab, v[0], v[1], fa + fb * v[0], v[2], v[3]])
        print(f"{lab:18s} aoiP={v[0]:.3f} gap={v[1]:.3f} fit={fa + fb * v[0]:.3f} B/s={v[2]:.0f}")
