"""Figures for the Netbots paper, drawn from the repo's results and data/configs.csv.
Usage (from the netbots repo root): python3 validation/internal/paper_figures.py  [repo dir] [output dir]
"""
import csv
import os
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))                                  # validation/internal
REPO = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(HERE))
PAPER = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.join(os.path.dirname(HERE), "output")
RES = os.path.join(REPO, "results")
FIG = os.path.join(PAPER, "figures")
os.makedirs(FIG, exist_ok=True)

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "Times", "Nimbus Roman", "DejaVu Serif"],
    "mathtext.fontset": "stix", "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
    "legend.fontsize": 7, "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.linewidth": 0.6,
    "xtick.major.width": 0.6, "ytick.major.width": 0.6, "lines.linewidth": 1.2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": "#dddddd", "grid.linewidth": 0.5, "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
})
COL = {"latency": "#c0504d", "jitter": "#1f4e79", "loss": "#2e8b57", "load": "#8064a2", "baseline": "#7f7f7f"}
NAME = {"latency": "Delay", "jitter": "Jitter", "loss": "Loss", "load": "Background load"}
W1, W2 = 3.45, 7.1   # IEEE single / double column width (in)


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


cfg = read(os.path.join(PAPER, "data", "configs.csv"))
for u in cfg:
    for k, v in u.items():
        try:
            u[k] = float(v)
        except ValueError:
            pass
base = next(u for u in cfg if u["exp"] == "baseline")
ref_gap = None
for r in read(os.path.join(RES, "latency", "summary.csv")):
    ref_gap = float(r["gap_err_mean_m"]) - float(r["gap_err_excess_m"])
    break

# ---------- Fig: gap error vs each impairment (2x2) ----------
param = {"latency": ("delay", "Base delay (ms)", 1), "jitter": ("jitter", "Max. jitter $J$ (ms)", 1),
         "loss": ("loss", "Packet loss rate (%)", 100), "load": ("bg", "Background load per robot (kbps)", 1)}
fig, axs = plt.subplots(2, 2, figsize=(W1, 2.75))
for ax, e in zip(axs.flat, ["latency", "jitter", "loss", "load"]):
    k, lab, sc = param[e]
    pts = sorted([base] + [u for u in cfg if u["exp"] == e], key=lambda u: u[k])
    x = np.array([u[k] for u in pts]) * sc
    if e == "load":
        ticks = x.copy()
        x = np.arange(len(pts), dtype=float)
    y, s = np.array([u["gap"] for u in pts]), np.array([u["gap_sd"] for u in pts])
    a = np.array([u["aoi_pred"] for u in pts])
    ax.errorbar(x, y, yerr=s, color=COL[e], marker="o", ms=3, capsize=2, label="gap error")
    ax.axhline(ref_gap, color="#999999", ls=":", lw=0.8)
    ax.set_xlabel(lab)
    ax.set_ylim(0, 0.32)
    ax2 = ax.twinx()
    ax2.plot(x, a, color=COL[e], ls="--", lw=0.8, marker="s", ms=2, mfc="white", alpha=0.7)
    ax2.set_ylim(0, 0.55)
    ax2.spines["right"].set_visible(True)
    ax2.grid(False)
    ax2.tick_params(labelsize=6)
    if e in ("jitter", "load"):
        ax2.set_ylabel("Mean AoI (s), dashed", fontsize=7)
    if e in ("latency", "loss"):
        ax.set_ylabel("Gap error (m)")
    ax.set_title(NAME[e], pad=2)
    if e == "load":
        ax.set_xticks(x, [f"{t/1000:g}" for t in ticks], rotation=45, fontsize=6)
        ax.set_xlabel("Background load per robot (Mbps)")
        ax.axvline(4, color="#555555", lw=0.6, ls="-.")
        ax.text(3.9, 0.30, "link cap.", ha="right", va="top", fontsize=6, color="#555555")
axs[0, 0].text(230, ref_gap - 0.03, "ideal network", fontsize=6, color="#777777")
fig.tight_layout(pad=0.3, w_pad=0.6, h_pad=0.6)
fig.savefig(os.path.join(FIG, "sweeps.pdf"))
plt.close(fig)

# ---------- Fig: load cliff ----------
pts = sorted([base] + [u for u in cfg if u["exp"] == "load"], key=lambda u: u["bg"])
xl = [u["bg"] for u in pts]
x = np.arange(len(pts))
fig, ax = plt.subplots(figsize=(W1, 1.7))
ax.plot(x, [u["lat"] for u in pts], "o-", color=COL["load"], ms=3, label="mean latency (ms)")
ax.plot(x, [u["aoi_pred"] * 1000 for u in pts], "s--", color="#444444", ms=3, mfc="white", label="mean AoI (ms)")
ax.set_xlabel("Background CBR load per robot (kbps, not to scale)")
ax.set_xticks(x, [f"{v:g}" for v in xl])
ax.set_ylabel("Time (ms)")
ax.axvspan(2.5, 5.3, color="#f2e6ff", zorder=0)
ax.axvline(4, color="#555555", lw=0.6, ls="-.")
ax3 = ax.twinx()
ax3.plot(x, [u["pdr"] for u in pts], "^:", color="#b8860b", ms=3, label="PDR")
ax3.set_ylim(0.7, 1.12)
ax3.set_yticks([0.7, 0.8, 0.9, 1.0])
ax3.set_ylabel("PDR")
ax3.spines["right"].set_visible(True)
ax3.grid(False)
h1, l1 = ax.get_legend_handles_labels()
h2, l2 = ax3.get_legend_handles_labels()
ax.legend(h1 + h2, l1 + l2, loc="lower left", bbox_to_anchor=(0.0, 0.16), frameon=False)
ax.text(2.6, 490, "queue saturation", fontsize=6, ha="left", color="#555555")
ax.text(4.05, 20, "2 Mbps\nlink", fontsize=6, color="#555555")
ax.set_ylim(0, 520)
fig.savefig(os.path.join(FIG, "load_cliff.pdf"))
plt.close(fig)

# ---------- Fig: gap error vs AoI (key figure) ----------
fig, ax = plt.subplots(figsize=(W1, 2.3))
xa, ya = np.array([u["aoi_pred"] for u in cfg]), np.array([u["gap"] for u in cfg])
b, a = np.polyfit(xa, ya, 1)
r2 = 1 - ((ya - (a + b * xa)) ** 2).sum() / ((ya - ya.mean()) ** 2).sum()
xx = np.linspace(0.03, 0.5, 10)
ax.plot(xx, a + b * xx, color="#888888", ls="--", lw=0.9, zorder=1)
ax.text(0.33, a + b * 0.33 - 0.075, f"$e = {a:.3f} + {b:.3f}\\,\\bar\\Delta$\n$R^2 = {r2:.2f}$", fontsize=7, color="#555555")
for e in ["baseline", "latency", "jitter", "loss", "load"]:
    sel = [u for u in cfg if u["exp"] == e]
    ax.errorbar([u["aoi_pred"] for u in sel], [u["gap"] for u in sel], yerr=[u["gap_sd"] for u in sel],
                fmt="o" if e != "baseline" else "*", ms=4 if e != "baseline" else 7, color=COL[e],
                capsize=1.5, label=NAME.get(e, "Ideal / baseline"), zorder=3)
pol_rows = read(os.path.join(PAPER, "data", "policy.csv"))
for pr_, mk in [("periodic", "D"), ("event", "^")]:
    sel = [r for r in pol_rows if r["label"].startswith(pr_)]
    ax.plot([float(r["aoi_pred"]) for r in sel], [float(r["gap"]) for r in sel], mk, ms=4.5, mfc="white",
            mec="#333333", mew=0.8, zorder=4, label=f"{pr_} policy (held out)")
ax.set_xlabel(r"Mean AoI of predecessor, $\bar\Delta$ (s)")
ax.set_ylabel("Mean gap error $e$ (m)")
ax.set_xlim(0, 0.52)
ax.set_ylim(0, 0.32)
ax.legend(loc="upper left", frameon=False, ncol=2, columnspacing=0.6, handletextpad=0.3, fontsize=6)
fig.savefig(os.path.join(FIG, "aoi_scatter.pdf"))
plt.close(fig)

# ---------- Fig: predictor comparison ----------
pr = read(os.path.join(PAPER, "data", "predictors.csv"))
order = ["Packet loss (1-PDR)", "95th pct. latency", "Mean latency", "Latency + loss",
         "Mean AoI (all pairs)", "Mean AoI (predecessor)", "Peak AoI (predecessor)"]
pr = sorted([p for p in pr if p["predictor"] in order], key=lambda p: order.index(p["predictor"]))
fig, ax = plt.subplots(figsize=(W1, 1.9))
yy = np.arange(len(pr))
r2v = [float(p["r2"]) for p in pr]
lov = [max(float(p["loso_r2"]), 0) for p in pr]
isaoi = ["AoI" in p["predictor"] for p in pr]
ax.barh(yy + 0.18, r2v, 0.34, color=["#1f4e79" if t else "#a6a6a6" for t in isaoi], label="in-sample $R^2$")
ax.barh(yy - 0.18, lov, 0.34, color=["#9dc3e6" if t else "#d9d9d9" for t in isaoi], label="leave-one-sweep-out $R^2$")
for i, p in enumerate(pr):
    ax.text(r2v[i] + 0.01, i + 0.18, f"{r2v[i]:.2f}", va="center", fontsize=6)
    lv = float(p["loso_r2"])
    ax.text(max(lv, 0) + 0.025, i - 0.18, f"{lv:.2f}" if lv > 0 else f"{lv:.1f} (<0)", va="center", fontsize=6, color="#555555")
ax.set_yticks(yy, [p["predictor"].replace("(1-PDR)", "(1$-$PDR)") for p in pr])
ax.set_xlim(0, 1.08)
ax.set_xlabel("Variance of gap error explained")
ax.grid(axis="y", visible=False)
ax.legend(loc="lower right", frameon=True, framealpha=0.9, edgecolor="none", fontsize=6)
fig.savefig(os.path.join(FIG, "predictors.pdf"))
plt.close(fig)


# ---------- Fig: AoI sawtooth at follower 1 (from deliveries.csv) ----------
def aoi_trace(run, dst=1, src=0, t0=20.0, t1=23.0):
    ups = sorted((int(r["t_consume_ns"]) / 1e9, int(r["t_gen_ns"]) / 1e9) for r in read(os.path.join(run, "deliveries.csv"))
                 if int(r["dst"]) == dst and int(r["src"]) == src and r["outcome"] in ("applied", "stale"))
    ts, ag = [], []
    for (tc, tg), nxt in zip(ups, ups[1:] + [(t1 + 1, None)]):
        a0, a1 = max(tc, t0), min(nxt[0], t1)
        if a1 <= t0 or a0 >= t1:
            continue
        ts += [a0, a1]
        ag += [a0 - tg, a1 - tg]
    return np.array(ts), np.array(ag)


fig, ax = plt.subplots(figsize=(W1, 1.55))
for lab, run, c, ls in [("ideal (0.1 ms)", "latency/delayMs=0.1/seed1", COL["baseline"], "-"),
                        ("delay 200 ms", "latency/delayMs=200/seed1", COL["latency"], "-"),
                        ("loss 40%", "loss/loss=0.4/seed1", COL["loss"], "-")]:
    t, ag = aoi_trace(os.path.join(RES, run))
    ax.plot(t - 20, ag * 1000, color=c, ls=ls, lw=0.9, label=lab)
ax.set_xlabel("Time (s)")
ax.set_ylabel(r"$\Delta_{1\leftarrow0}(t)$ (ms)")
ax.set_xlim(0, 3)
ax.set_ylim(0, 430)
ax.legend(loc="upper left", frameon=False, ncol=3, columnspacing=0.8, handlelength=1.4)
fig.savefig(os.path.join(FIG, "aoi_sawtooth.pdf"))
plt.close(fig)


# ---------- Fig: trajectories, ideal vs 400 ms delay ----------
def traj(run, t0=10.0, t1=60.0):
    d = defaultdict(list)
    for r in read(os.path.join(run, "robots.csv")):
        t = float(r["t"])
        if t0 <= t <= t1:
            d[int(r["id"])].append((float(r["x"]), float(r["y"])))
    return {k: np.array(v) for k, v in d.items()}


fig, axs = plt.subplots(1, 2, figsize=(W1, 1.75), sharey=True)
for ax, (title, run) in zip(axs, [("Ideal network", "latency/_reference_n3"), ("Delay 400 ms", "latency/delayMs=400/seed1")]):
    tr = traj(os.path.join(RES, run))
    wp = np.array([(4.5, -2.5), (4.5, 2.5), (-4.5, 2.5), (-4.5, -2.5), (4.5, -2.5)])
    ax.plot(wp[:, 0], wp[:, 1], color="#cccccc", lw=0.6, ls=":")
    for i, c in zip(range(3), ["#000000", "#1f77b4", "#d62728"]):
        ax.plot(tr[i][:, 0], tr[i][:, 1], color=c, lw=0.7, label=["leader", "follower 1", "follower 2"][i])
    ax.set_title(title, pad=2)
    ax.set_aspect("equal")
    ax.set_xlabel("x (m)")
    ax.set_xlim(-5.3, 5.3)
    ax.set_ylim(-3.3, 3.3)
axs[0].set_ylabel("y (m)")
axs[0].legend(loc="center", frameon=False, fontsize=6)
fig.tight_layout(pad=0.2, w_pad=0.5)
fig.savefig(os.path.join(FIG, "trajectories.pdf"))
plt.close(fig)

# ---------- Fig: periodic vs event-triggered ----------
pol = defaultdict(list)
for r in read(os.path.join(RES, "policy", "summary.csv")):
    pol[r["label"]].append(r)
conds = [("", "none"), ("_loss0.3", "loss 30%"), ("_delay100", "delay 100")]
fig, axs = plt.subplots(1, 2, figsize=(W1, 1.6))
xi = np.arange(len(conds))
for j, (pname, c) in enumerate([("periodic", "#1f4e79"), ("event", "#e3a33b")]):
    g = [np.mean([float(r["gap_err_mean_m"]) for r in pol[pname + s]]) for s, _ in conds]
    o = [np.mean([float(r["overhead_ip_Bps"]) for r in pol[pname + s]]) for s, _ in conds]
    axs[0].bar(xi + (j - 0.5) * 0.38, g, 0.36, color=c, label=pname)
    axs[1].bar(xi + (j - 0.5) * 0.38, o, 0.36, color=c, label=pname)
for ax, yl in zip(axs, ["Gap error (m)", "State traffic (B/s, IP)"]):
    ax.set_xticks(xi, [c for _, c in conds], rotation=20, ha="right")
    ax.set_ylabel(yl)
    ax.grid(axis="x", visible=False)
fig.legend(*axs[0].get_legend_handles_labels(), frameon=False, loc="upper center", ncol=2, bbox_to_anchor=(0.5, 1.08))
fig.tight_layout(pad=0.2, w_pad=0.8)
fig.savefig(os.path.join(FIG, "policy.pdf"))
plt.close(fig)

# ---------- Fig: equal-AoI comparison (delay vs jitter residuals) ----------
fig, ax = plt.subplots(figsize=(W1, 1.6))
for e in ["latency", "jitter", "loss", "load"]:
    sel = sorted([u for u in cfg if u["exp"] == e], key=lambda u: u["aoi_pred"])
    res = [u["gap"] - (a + b * u["aoi_pred"]) for u in sel]
    ax.plot([u["aoi_pred"] for u in sel], np.array(res) * 100, "o-", color=COL[e], ms=3, label=NAME[e])
ax.axhline(0, color="#555555", lw=0.6)
ax.set_xlabel(r"Mean AoI of predecessor, $\bar\Delta$ (s)")
ax.set_ylabel("Residual (cm)")
ax.legend(frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.5, 1.18), columnspacing=0.8, handlelength=1.2)
fig.savefig(os.path.join(FIG, "residuals.pdf"))
plt.close(fig)
print("fit a,b,r2", a, b, r2, "ref_gap", ref_gap)

# ---------- Fig: top-down warehouse scene (from the MJCF geometry; MuJoCo runs headless) ----------
from matplotlib.patches import Rectangle, Polygon
fig, ax = plt.subplots(figsize=(W1, 2.15))
ax.add_patch(Rectangle((-8, -5), 16, 10, facecolor="#f2f2f2", edgecolor="#999999", lw=0.6))
for sx_ in (-2.5, 0.0, 2.5):
    for sy_ in (-1.0, 1.0):
        ax.add_patch(Rectangle((sx_ - 1.5, sy_ - 0.4), 3.0, 0.8, facecolor="#c8b48a", edgecolor="#8c7a55", lw=0.5, zorder=2))
ax.text(0, 0, "shelf rows (visual only)", ha="center", va="center", fontsize=6, color="#6b5a3a")
wp = np.array([(4.5, -2.5), (4.5, 2.5), (-4.5, 2.5), (-4.5, -2.5), (4.5, -2.5)])
ax.plot(wp[:, 0], wp[:, 1], ls=(0, (3, 2)), color="#888888", lw=0.7, zorder=1)
for (x_, y_), k in zip(wp[:4], range(4)):
    ax.plot(x_, y_, "o", ms=3, color="#555555", zorder=3)
    ax.text(x_ + (0.25 if x_ > 0 else -0.25), y_ + (0.3 if y_ > 0 else -0.45), f"W{k + 1}", fontsize=6,
            ha="left" if x_ > 0 else "right", color="#555555")
# robot poses at t = 30 s in the ideal-information reference run
rows_sc = read(os.path.join(RES, "latency", "_reference_n3", "robots.csv"))
t_pick = next(float(r["t"]) for r in rows_sc if float(r["t"]) > 10 and r["id"] == "0"
              and abs(float(r["y"]) + 2.5) < 0.1 and 1.5 < float(r["x"]) < 2.0)
pose = {int(r["id"]): (float(r["x"]), float(r["y"]), float(r["theta"])) for r in rows_sc if float(r["t"]) == t_pick}
for i, c in zip(sorted(pose), ["#1f1f1f", "#1f77b4", "#d62728"]):
    x_, y_, th = pose[i]
    L, Wd = 0.15, 0.10                      # chassis half-size from the MJCF
    corners = np.array([(-L, -Wd), (L, -Wd), (L, Wd), (-L, Wd)])
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    pts_ = corners @ R.T * 2.0 + [x_, y_]   # drawn 2x for visibility
    ax.add_patch(Polygon(pts_, closed=True, facecolor=c, edgecolor="white", lw=0.4, zorder=5))
    ax.annotate("", xy=(x_ + 0.75 * np.cos(th), y_ + 0.75 * np.sin(th)), xytext=(x_, y_),
                arrowprops=dict(arrowstyle="-|>", lw=0.6, color=c, mutation_scale=6), zorder=6)
    ax.text(x_, y_ - 0.75, ["L", "F1", "F2"][i], fontsize=6, ha="center", color=c)
ax.plot([pose[1][0], pose[0][0]], [-3.75, -3.75], color="#555555", lw=0.5, marker="|", ms=4)
ax.text((pose[0][0] + pose[1][0]) / 2, -4.35, "spacing ≈ 1 m", fontsize=6, ha="center", color="#555555")
ax.set_aspect("equal")
ax.set_xlim(-8.2, 8.2)
ax.set_ylim(-5.2, 5.2)
ax.set_xlabel("x (m)")
ax.set_ylabel("y (m)")
ax.grid(False)
fig.savefig(os.path.join(FIG, "scene.pdf"))
plt.close(fig)
