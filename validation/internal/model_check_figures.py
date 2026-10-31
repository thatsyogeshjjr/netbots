"""Figures for the validation section (paper Sec. VII).
Usage (from the netbots repo root): python3 validation/internal/model_check_figures.py  [output dir]
"""
import csv
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PAPER = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(os.path.dirname(HERE), "output")
V = os.path.join(PAPER, "data", "validation")
FIG = os.path.join(PAPER, "figures")
os.makedirs(FIG, exist_ok=True)
plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "Times", "Nimbus Roman", "DejaVu Serif"],
    "mathtext.fontset": "stix", "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
    "legend.fontsize": 6.5, "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.linewidth": 0.6,
    "lines.linewidth": 1.1, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": "#dddddd", "grid.linewidth": 0.5, "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
})
COL = {"latency": "#c0504d", "jitter": "#1f4e79", "loss": "#2e8b57", "load": "#8064a2", "baseline": "#7f7f7f"}
NAME = {"latency": "Delay", "jitter": "Jitter", "loss": "Loss", "load": "Load", "baseline": "Baseline"}
W1 = 3.45


def read(p):
    with open(os.path.join(V, p), newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            try:
                r[k] = float(v)
            except ValueError:
                pass
    return rows


# ---- Fig: parity plots (AoI theory, mechanism) ----
aoi = read("aoi_theory.csv")
mech = read("mechanism.csv")
fig, axs = plt.subplots(1, 2, figsize=(W1, 1.8))
ax = axs[0]
for e in ["baseline", "latency", "loss", "jitter"]:
    sel = [r for r in aoi if r["exp"] == e]
    model = [r["closed_form"] if e != "jitter" else r["monte_carlo"] for r in sel]
    ax.errorbar(model, [r["measured"] for r in sel], yerr=[r["measured_sd"] for r in sel], fmt="o" if e != "baseline" else "*",
                ms=3.2 if e != "baseline" else 6, color=COL[e], capsize=1.2, lw=0.8, label=NAME[e])
ax.plot([0, 0.5], [0, 0.5], color="#888888", ls="--", lw=0.7, zorder=0)
ax.set_xlim(0, 0.5)
ax.set_ylim(0, 0.5)
ax.set_aspect("equal")
ax.set_xlabel("Model AoI (s)")
ax.set_ylabel("Measured AoI (s)")
ax.set_title("(a) AoI", pad=2)
ax = axs[1]
for e in ["baseline", "latency", "loss", "jitter", "load"]:
    sel = [r for r in mech if r["exp"] == e]
    ax.errorbar([r["offset_pred"] * 100 for r in sel], [r["offset_measured"] * 100 for r in sel],
                yerr=[r["offset_sd"] * 100 for r in sel], fmt="o" if e != "baseline" else "*",
                ms=3.2 if e != "baseline" else 6, color=COL[e], capsize=1.2, lw=0.8, label=NAME[e] if e == "load" else None)
ax.plot([0, 30], [0, 30], color="#888888", ls="--", lw=0.7, zorder=0)
ax.set_xlim(0, 30)
ax.set_ylim(0, 30)
ax.set_aspect("equal")
ax.set_xlabel(r"$\bar s_{\mathrm{ref}}+\bar v\,\bar\Delta$ (cm)")
ax.set_ylabel("Measured offset $\\bar s$ (cm)")
ax.set_title("(b) Spacing offset", pad=2)
h1, l1 = axs[0].get_legend_handles_labels()
h2, l2 = axs[1].get_legend_handles_labels()
fig.tight_layout(pad=0.2, w_pad=1.4, rect=(0, 0, 1, 0.9))
fig.legend(h1 + h2, l1 + l2, frameon=False, loc="upper center", ncol=5, handletextpad=0.2, columnspacing=0.8, bbox_to_anchor=(0.5, 1.02))
fig.savefig(os.path.join(FIG, "val_parity.pdf"))
plt.close(fig)

# ---- Fig: fluid queue model ----
q = read("queue.csv")
LINK, BG_BITS, SER, TS = 2e6, 1028 * 8, 84 * 8 / 2e6, 0.1
bgs = np.linspace(0, 2200, 1101)
pred = []
for bg in bgs:
    lam = bg * 1e3 * 1028 / 1000 + 84 * 8 * 10
    if lam <= LINK:
        pred.append((1e-4 + SER + lam / LINK * (BG_BITS / LINK) / 2) * 1000)
    else:
        ts = np.arange(0, 60, TS)
        qq = np.minimum(np.maximum(ts - 0.001, 0) * (lam - LINK), 100 * BG_BITS)
        pred.append(float(np.mean(qq / LINK + SER + 1e-4 + (BG_BITS / LINK) / 2)) * 1000)
thr = (LINK - 84 * 8 * 10) / (1028 / 1000) / 1000
fig, ax = plt.subplots(figsize=(W1, 1.65))
ax.semilogy(bgs, pred, color="#555555", lw=1.0, label="fluid queue model")
ax.semilogy([r["bg_kbps"] for r in q], [r["lat_meas_ms"] for r in q], "o", color=COL["load"], ms=4, label="ns-3 measured", zorder=3)
ax.axvline(thr, color="#555555", ls=":", lw=0.7)
ax.text(thr - 30, 1.1, f"predicted\nsaturation\n{thr:.0f} kbps", ha="right", va="bottom", fontsize=6, color="#555555")
ax.set_xlabel("Background load per robot (kbps)")
ax.set_ylabel("Mean state latency (ms)")
ax.set_xlim(0, 2200)
ax.set_ylim(0.3, 900)
ax.legend(frameon=False, loc="upper left")
fig.savefig(os.path.join(FIG, "val_queue.pdf"))
plt.close(fig)

# ---- Fig: platoon length (n = 8) ----
s = read("string.csv")
fig, axs = plt.subplots(1, 2, figsize=(W1, 1.6))
for kind, c, mk in (("ideal", "#999999", "s"), ("network", "#1f4e79", "o")):
    sel = sorted([r for r in s if r["n"] == 8 and r["kind"] == kind], key=lambda r: r["follower"])
    f = [int(r["follower"]) for r in sel]
    lab = "ideal information" if kind == "ideal" else "10 Hz network"
    axs[0].plot(f, [r["offset"] * 100 for r in sel], marker=mk, ms=3, color=c, label=lab)
    axs[1].plot(f[1:], [r["ratio"] for r in sel[1:]], marker=mk, ms=3, color=c, label=lab)
axs[0].set_xlabel("Follower index $i$")
axs[0].set_ylabel("Mean offset $\\bar s_i$ (cm)")
axs[0].legend(frameon=False, loc="lower right", fontsize=6)
axs[1].axhline(1, color="#555555", lw=0.6, ls="--")
axs[1].set_xlabel("Follower index $i$")
axs[1].set_ylabel(r"$\|\tilde s_i\|_2/\|\tilde s_{i-1}\|_2$")
for ax in axs:
    ax.set_xticks(range(1, 8))
fig.tight_layout(pad=0.2, w_pad=0.9)
fig.savefig(os.path.join(FIG, "val_string.pdf"))
plt.close(fig)
print("ok")
