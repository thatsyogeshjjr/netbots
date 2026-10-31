"""Validation of Netbots results against analytical/numerical models, plus statistical tests.

Uses only the logged results of the netbots repo (no new simulations).
Usage (from the netbots repo root): python3 validation/internal/model_checks.py  [repo dir] [output dir]
Writes <paper dir>/data/validation/*.csv and validation.json, prints a summary.
"""
import csv
import heapq
import json
import math
import os
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))                                  # validation/internal
REPO = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(HERE))
PAPER = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.join(os.path.dirname(HERE), "output")
RES = os.path.join(REPO, "results")
OUT = os.path.join(PAPER, "data", "validation")
os.makedirs(OUT, exist_ok=True)
rng = np.random.default_rng(2026)

T_SEND = 0.100          # update period (s)
OFFSET = 0.010          # robot i starts at i*10 ms
TICK = 0.002            # physics tick (s)
DUR = 60.0
SER_STATE = 84 * 8 / 2e6          # 84 B IP packet at 2 Mbps (s)
BG_BITS = 1028 * 8                # 1000 B payload + 28 B IP/UDP
LINK = 2e6
QPKTS = 100
SWEEPS = ["latency", "loss", "jitter", "load"]


def read(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def write(name, rows):
    with open(os.path.join(OUT, name), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


cfg = read(os.path.join(PAPER, "data", "configs.csv"))
for u in cfg:
    for k, v in list(u.items()):
        try:
            u[k] = float(v)
        except ValueError:
            pass
summary = {}

# =====================================================================================
# A. AoI: closed form (delay, loss) and Monte-Carlo channel model (jitter, finite horizon)
# =====================================================================================
def aoi_closed(lat_s, p):
    """Periodic updates, constant latency, i.i.d. Bernoulli loss; consumption at next tick."""
    d = math.ceil(lat_s / TICK - 1e-9) * TICK
    return d + T_SEND / 2 + T_SEND * p / (1 - p)


def aoi_mc(base_lat, J, p, src, reps):
    """Same channel + receiver semantics as Netbots, simulated directly (no ns-3/MuJoCo)."""
    vals = []
    sends = np.arange(src * OFFSET, DUR - 1e-12, T_SEND)
    for _ in range(reps):
        arr = sends + base_lat + (rng.uniform(0, J, len(sends)) if J > 0 else 0)
        keep = rng.random(len(sends)) >= p
        ev = sorted((math.ceil(a / TICK - 1e-9) * TICK, a, k) for k, a in enumerate(arr) if keep[k])
        last, ups = -1, []
        for tc, a, k in ev:                       # consume in arrival order, discard out-of-order
            if k > last:
                last = k
                ups.append((tc, sends[k]))
        if not ups:
            continue
        area, (a0, g) = 0.0, ups[0]
        for b, g2 in ups[1:] + [(DUR, None)]:
            area += ((b - g) ** 2 - (a0 - g) ** 2) / 2
            a0, g = b, (g2 if g2 is not None else g)
        vals.append(area / (DUR - ups[0][0]))
    return float(np.mean(vals)), float(np.std(vals))


aoi_rows = []
for u in cfg:
    if u["exp"] == "load":
        continue
    base_lat = u["delay"] / 1000 + SER_STATE
    mc_m, mc_s = np.mean([aoi_mc(base_lat, u["jitter"] / 1000, u["loss"], s, 400)[0] for s in (0, 1)]), \
        np.mean([aoi_mc(base_lat, u["jitter"] / 1000, u["loss"], s, 400)[1] for s in (0, 1)])
    closed = aoi_closed(base_lat, u["loss"]) if u["jitter"] == 0 else float("nan")
    aoi_rows.append(dict(exp=u["exp"], label=u["label"], measured=u["aoi_pred"], measured_sd=u["aoi_pred_sd"],
                         closed_form=closed, monte_carlo=mc_m, mc_sd=mc_s,
                         err_closed_pct=100 * (u["aoi_pred"] - closed) / closed if closed == closed else float("nan"),
                         err_mc_pct=100 * (u["aoi_pred"] - mc_m) / mc_m))
write("aoi_theory.csv", aoi_rows)
summary["aoi_theory_max_abs_err_closed_pct_excl_loss80"] = max(
    abs(r["err_closed_pct"]) for r in aoi_rows if r["err_closed_pct"] == r["err_closed_pct"] and r["label"] != "loss=0.8")
summary["aoi_theory_max_abs_err_mc_pct"] = max(abs(r["err_mc_pct"]) for r in aoi_rows)

# =====================================================================================
# B. Mechanism: mean signed spacing offset ~= mean predecessor speed x mean AoI
# =====================================================================================
def signed_offsets(run, n=3, t0=5.0):
    pos = defaultdict(dict)
    sp = defaultdict(list)
    for r in read(os.path.join(run, "robots.csv")):
        t = float(r["t"])
        if t < t0:
            continue
        i = int(r["id"])
        pos[t][i] = (float(r["x"]), float(r["y"]))
        sp[i].append(float(r["v"]))
    s = defaultdict(list)
    for t, P in pos.items():
        for i in range(1, n):
            if i in P and i - 1 in P:
                s[i].append(math.dist(P[i], P[i - 1]) - 1.0)
    return s, {i: float(np.mean(v)) for i, v in sp.items()}


ref_s, ref_v = signed_offsets(os.path.join(RES, "latency", "_reference_n3"))
ref_off = float(np.mean([np.mean(v) for v in ref_s.values()]))
mech_rows = []
by_label = defaultdict(list)
for e in SWEEPS:
    for r in read(os.path.join(RES, e, "summary.csv")):
        by_label[(e, r["label"])].append(r)
for u in cfg:
    e = u["exp"] if u["exp"] != "baseline" else "latency"
    lab = u["label"] if u["exp"] != "baseline" else "delayMs=0.1"
    offs, vbar = [], []
    for r in by_label[(e, lab)]:
        s, v = signed_offsets(os.path.join(RES, e, lab, f"seed{r['seed']}"))
        offs.append(np.mean([np.mean(x) for x in s.values()]))
        vbar.append(np.mean([v[0], v[1]]))                 # predecessors of followers 1, 2
    pred = ref_off + np.mean(vbar) * u["aoi_pred"]
    mech_rows.append(dict(exp=u["exp"], label=u["label"], aoi=u["aoi_pred"], vbar=float(np.mean(vbar)),
                          offset_measured=float(np.mean(offs)), offset_sd=float(np.std(offs)),
                          offset_pred=pred, gap=u["gap"]))
write("mechanism.csv", mech_rows)
mo = np.array([r["offset_measured"] for r in mech_rows])
mp = np.array([r["offset_pred"] for r in mech_rows])
summary["mech_ref_offset_m"] = ref_off
summary["mech_vbar_mean"] = float(np.mean([r["vbar"] for r in mech_rows]))
summary["mech_r2_param_free"] = float(1 - ((mo - mp) ** 2).sum() / ((mo - mo.mean()) ** 2).sum())
summary["mech_mae_cm"] = float(100 * np.mean(np.abs(mo - mp)))
summary["mech_slope_fit"] = float(np.polyfit([r["aoi"] for r in mech_rows], mo, 1)[0])

# =====================================================================================
# C. Queueing: fluid model of the sender FIFO vs ns-3 trace
# =====================================================================================
q_rows = []
for u in sorted([x for x in cfg if x["exp"] == "load"], key=lambda x: x["bg"]):
    bg = u["bg"] * 1e3
    lam = bg * 1028 / 1000 + 84 * 8 * 10                     # offered bits/s at one interface
    rho = lam / LINK
    cap_bits = QPKTS * BG_BITS
    start = 0.001                                           # CBR starts ~1 ms
    if lam <= LINK:
        t_fill = float("inf")
        lat_pred = (u["delay"] / 1000 + SER_STATE + rho * (BG_BITS / LINK) / 2) * 1000
    else:
        t_fill = start + cap_bits / (lam - LINK)
        ts = np.arange(0, DUR, T_SEND)
        q = np.minimum(np.maximum(ts - start, 0) * (lam - LINK), cap_bits)
        lat_pred = float(np.mean(q / LINK + SER_STATE + u["delay"] / 1000 + (BG_BITS / LINK) / 2)) * 1000
    trace = read(os.path.join(RES, "load", u["label"], "seed1", "trace.csv"))
    qd = [int(r["t_ns"]) / 1e9 for r in trace if r["event"] == "drop" and r["reason"] == "queue"]
    st_drop = sum(1 for r in trace if r["event"] == "drop" and r["reason"] == "queue" and r["kind"] == "state")
    bg_drop = sum(1 for r in trace if r["event"] == "drop" and r["reason"] == "queue" and r["kind"] == "bg")
    st_tx = sum(1 for r in trace if r["event"] == "tx" and r["kind"] == "state")
    bg_tx = 3 * (bg / (1000 * 8)) * (DUR - start) if bg > 0 else 0
    q_rows.append(dict(bg_kbps=u["bg"], rho=rho, t_fill_pred=t_fill, t_fill_meas=min(qd) if qd else float("inf"),
                       lat_pred_ms=lat_pred, lat_meas_ms=u["lat"],
                       state_drop_frac=st_drop / st_tx if st_tx else 0.0,
                       bg_drop_frac=bg_drop / bg_tx if bg_tx else 0.0))
write("queue.csv", q_rows)

# =====================================================================================
# E. "Incorrect information": oracle belief error and Age of Incorrect Information
# =====================================================================================
def aoii(run, eps, n=3, t0=5.0):
    rows = [r for r in read(os.path.join(run, "robots.csv")) if r["id"] != "0" and float(r["t"]) >= t0]
    per = defaultdict(list)
    for r in rows:
        per[int(r["id"])].append((float(r["t"]), float(r["belief_err"]) if r["belief_err"] else float("inf")))
    vals, berr = [], []
    for i, seq in per.items():
        seq.sort()
        last_ok, acc = seq[0][0], []
        for t, b in seq:
            if b <= eps:
                last_ok = t
                acc.append(0.0)
            else:
                acc.append(t - last_ok)
        vals.append(np.mean(acc))
        berr.append(np.mean([b for _, b in seq if b != float("inf")]))
    return float(np.mean(vals)), float(np.mean(berr))


inc_rows = []
for u in cfg:
    e = u["exp"] if u["exp"] != "baseline" else "latency"
    lab = u["label"] if u["exp"] != "baseline" else "delayMs=0.1"
    a5, a10, be = [], [], []
    for r in by_label[(e, lab)]:
        run = os.path.join(RES, e, lab, f"seed{r['seed']}")
        x, b = aoii(run, 0.05)
        y, _ = aoii(run, 0.10)
        a5.append(x)
        a10.append(y)
        be.append(b)
    inc_rows.append(dict(exp=u["exp"], label=u["label"], belief_err=float(np.mean(be)),
                         aoii_5cm=float(np.mean(a5)), aoii_10cm=float(np.mean(a10)), gap=u["gap"]))
write("incorrect_info.csv", inc_rows)

# =====================================================================================
# F. Platoon length: per-follower spacing error and L2 string-stability ratios
# =====================================================================================
str_rows = []
for n in (2, 3, 5, 8):
    for kind, run in (("network", os.path.join(RES, "robots", f"n={n}", "seed1")),
                      ("ideal", os.path.join(RES, "robots", f"_reference_n{n}"))):
        s, _ = signed_offsets(run, n=n)
        rms = {i: float(np.sqrt(np.mean(np.square(np.array(v) - np.mean(v))))) for i, v in s.items()}
        ge = defaultdict(list)
        for r in read(os.path.join(run, "robots.csv")):
            if r["id"] != "0" and float(r["t"]) >= 5:
                ge[int(r["id"])].append(float(r["gap_err"]))
        for i in sorted(s):
            str_rows.append(dict(n=n, kind=kind, follower=i, gap_err=float(np.mean(ge[i])),
                                 offset=float(np.mean(s[i])), ripple_rms=rms[i],
                                 ratio=rms[i] / rms[i - 1] if i > 1 else float("nan")))
write("string.csv", str_rows)

# =====================================================================================
# G. Statistics on the 21 configurations
# =====================================================================================
y = np.array([u["gap"] for u in cfg])
X = {"latency": np.array([u["lat"] for u in cfg]), "p95": np.array([u["lat95"] for u in cfg]),
     "loss": 1 - np.array([u["pdr"] for u in cfg]), "aoi": np.array([u["aoi_pred"] for u in cfg]),
     "paoi": np.array([u["paoi"] for u in cfg]), "aoi_sd": np.array([u["aoi_sd"] for u in cfg]),
     "belief": np.array([r["belief_err"] for r in inc_rows]), "aoii5": np.array([r["aoii_5cm"] for r in inc_rows])}


def r2(cols, yy):
    A = np.c_[np.ones(len(yy)), *cols]
    res = yy - A @ np.linalg.lstsq(A, yy, rcond=None)[0]
    return 1 - res.var() / yy.var(), (res ** 2).sum(), A.shape[1]


models = {"Mean latency": ["latency"], "95th pct. latency": ["p95"], "Packet loss": ["loss"],
          "Latency + loss": ["latency", "loss"], "Mean AoI (pred.)": ["aoi"], "Peak AoI (pred.)": ["paoi"],
          "AoI mean + std": ["aoi", "aoi_sd"], "Belief error (oracle)": ["belief"], "AoII, 5 cm (oracle)": ["aoii5"]}
B = 10000
idx = rng.integers(0, len(y), (B, len(y)))
boot = {m: np.empty(B) for m in models}
for b in range(B):
    ii = idx[b]
    for m, cols in models.items():
        boot[m][b] = r2([X[c][ii] for c in cols], y[ii])[0]
stat_rows = []
for m, cols in models.items():
    lo, hi = np.percentile(boot[m], [2.5, 97.5])
    stat_rows.append(dict(model=m, r2=r2([X[c] for c in cols], y)[0], ci_lo=lo, ci_hi=hi))
write("predictors_ci.csv", stat_rows)
d = boot["Mean AoI (pred.)"] - boot["Mean latency"]
d2 = boot["Mean AoI (pred.)"] - boot["Latency + loss"]
summary["boot_diff_aoi_minus_lat"] = [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5)), float((d <= 0).mean())]
summary["boot_diff_aoi_minus_latloss"] = [float(np.percentile(d2, 2.5)), float(np.percentile(d2, 97.5)), float((d2 <= 0).mean())]


def williams(r12, r13, r23, n):
    """Williams' t for H0: rho12 == rho13 (dependent correlations sharing variable 1)."""
    detR = 1 - r12 ** 2 - r13 ** 2 - r23 ** 2 + 2 * r12 * r13 * r23
    rbar = (r12 + r13) / 2
    t = (r12 - r13) * math.sqrt((n - 1) * (1 + r23) /
                                (2 * (n - 1) / (n - 3) * detR + rbar ** 2 * (1 - r23) ** 3))
    return t, n - 3


def t_sf(t, df):  # two-sided p from Student t via regularized incomplete beta (no scipy needed)
    x = df / (df + t * t)
    return betainc(df / 2, 0.5, x)


def betainc(a, b, x, it=200):
    # continued fraction (Numerical Recipes)
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    bt = math.exp(lbt)
    if x < (a + 1) / (a + b + 2):
        return bt * _cf(a, b, x, it) / a
    return 1 - bt * _cf(b, a, 1 - x, it) / b


def _cf(a, b, x, it):
    qab, qap, qam = a + b, a + 1, a - 1
    c, dd = 1.0, 1 - qab * x / qap
    dd = 1 / (dd if abs(dd) > 1e-30 else 1e-30)
    h = dd
    for m in range(1, it):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        dd = 1 + aa * dd
        dd = 1 / (dd if abs(dd) > 1e-30 else 1e-30)
        c = 1 + aa / c
        c = c if abs(c) > 1e-30 else 1e-30
        h *= dd * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        dd = 1 + aa * dd
        dd = 1 / (dd if abs(dd) > 1e-30 else 1e-30)
        c = 1 + aa / c
        c = c if abs(c) > 1e-30 else 1e-30
        de = dd * c
        h *= de
        if abs(de - 1) < 1e-12:
            break
    return h


n = len(y)
rc = lambda a, b: float(np.corrcoef(a, b)[0, 1])
tests = []
for other in ("latency", "p95", "loss"):
    t, df = williams(rc(y, X["aoi"]), rc(y, X[other]), rc(X["aoi"], X[other]), n)
    tests.append(dict(test=f"r(e,AoI) vs r(e,{other})", r_aoi=rc(y, X["aoi"]), r_other=rc(y, X[other]),
                      t=t, df=df, p=t_sf(t, df)))


def nested_F(base_cols, add_cols):
    r0, sse0, k0 = r2([X[c] for c in base_cols], y)
    r1, sse1, k1 = r2([X[c] for c in base_cols + add_cols], y)
    F = ((sse0 - sse1) / (k1 - k0)) / (sse1 / (n - k1))
    df1, df2 = k1 - k0, n - k1
    p = betainc(df2 / 2, df1 / 2, df2 / (df2 + df1 * F))
    return dict(test=f"add {'+'.join(add_cols)} to {'+'.join(base_cols)}", r2_base=r0, r2_full=r1,
                F=F, df1=df1, df2=df2, p=p)


ftests = [nested_F(["latency", "loss"], ["aoi"]), nested_F(["aoi"], ["latency"]),
          nested_F(["aoi"], ["loss"]), nested_F(["aoi"], ["latency", "loss"]), nested_F(["aoi"], ["aoi_sd"])]
write("williams.csv", tests)
write("nested_f.csv", ftests)

# =====================================================================================
# H. Time domain: cross-correlation of spacing offset with instantaneous AoI (follower 1)
# =====================================================================================
def aoi_grid(run, tgrid, dst=1, src=0):
    ups = sorted((int(r["t_consume_ns"]) / 1e9, int(r["t_gen_ns"]) / 1e9) for r in read(os.path.join(run, "deliveries.csv"))
                 if int(r["dst"]) == dst and int(r["src"]) == src and r["outcome"] in ("applied", "stale"))
    tc = np.array([u[0] for u in ups])
    tg = np.array([u[1] for u in ups])
    k = np.searchsorted(tc, tgrid, side="right") - 1
    out = np.where(k >= 0, tgrid - tg[np.clip(k, 0, None)], np.nan)
    return out


xc_rows = []
for e, lab in (("loss", "loss=0.4"), ("loss", "loss=0.8"), ("jitter", "jitterMs=400"), ("load", "bgKbps=2000")):
    run = os.path.join(RES, e, lab, "seed1")
    P = defaultdict(dict)
    for r in read(os.path.join(run, "robots.csv")):
        t = round(float(r["t"]), 3)
        if t >= 5:
            P[t][int(r["id"])] = (float(r["x"]), float(r["y"]))
    tg = np.array(sorted(P))
    s = np.array([math.dist(P[t][1], P[t][0]) - 1 for t in tg])
    a = aoi_grid(run, tg)
    ok = ~np.isnan(a)
    s, a, tg = s[ok], a[ok], tg[ok]
    lags = np.arange(-50, 51)            # +-1 s at 20 ms
    cc = []
    for L in lags:
        if L >= 0:
            cc.append(np.corrcoef(a[:len(a) - L], s[L:])[0, 1])
        else:
            cc.append(np.corrcoef(a[-L:], s[:len(s) + L])[0, 1])
    cc = np.array(cc)
    kbest = int(np.argmax(cc))
    xc_rows.append(dict(run=f"{e}/{lab}", r0=float(cc[50]), r_peak=float(cc[kbest]), lag_s=float(lags[kbest] * 0.02)))
    np.savetxt(os.path.join(OUT, f"xcorr_{e}_{lab}.csv"), np.c_[lags * 0.02, cc], delimiter=",", header="lag_s,r", comments="")
write("xcorr.csv", xc_rows)

json.dump(summary, open(os.path.join(OUT, "validation.json"), "w"), indent=1)

# ------------------------------------------------------------------ print
print("A. AoI theory");
for r in aoi_rows:
    print(f"  {r['label']:13s} meas={r['measured']:.4f} closed={r['closed_form']:.4f} ({r['err_closed_pct']:+.1f}%) "
          f"MC={r['monte_carlo']:.4f}±{r['mc_sd']:.4f} ({r['err_mc_pct']:+.1f}%)")
print("B. mechanism", {k: v for k, v in summary.items() if k.startswith("mech")})
for r in mech_rows:
    print(f"  {r['label']:13s} aoi={r['aoi']:.3f} off_meas={r['offset_measured']:+.3f} off_pred={r['offset_pred']:+.3f} gap={r['gap']:.3f}")
print("C. queue");
for r in q_rows:
    print("  ", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
print("E. incorrect info")
for r in inc_rows:
    print(f"  {r['label']:13s} berr={r['belief_err']:.3f} aoii5={r['aoii_5cm']:.3f} aoii10={r['aoii_10cm']:.3f} gap={r['gap']:.3f}")
print("F. string")
for r in str_rows:
    print("  ", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
print("G. predictors with 95% bootstrap CI")
for r in stat_rows:
    print(f"  {r['model']:24s} R2={r['r2']:.3f} [{r['ci_lo']:.3f}, {r['ci_hi']:.3f}]")
print("  diffs", summary["boot_diff_aoi_minus_lat"], summary["boot_diff_aoi_minus_latloss"])
for t in tests:
    print("  ", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in t.items()})
for t in ftests:
    print("  ", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in t.items()})
print("H. xcorr", xc_rows)
