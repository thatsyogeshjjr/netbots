"""External check 2: does the AoI model, fitted on the synthetic ns-3 sweeps, predict formation
error on REAL measured cellular networks it has never seen?

Steps
  0. Harness check: replay two committed ns-3 traces through the unmodified Netbots simulator and
     confirm the committed gap error is reproduced (validates this replay path and the MuJoCo build).
  1. For each Mahimahi cellular network (8 US networks, LTE / UMTS / EVDO) and seed, build a
     Netbots trace.csv from the measured delivery opportunities (see cellular_channel.py).
  2. Network-only: latency and predecessor AoI of the 10 Hz state stream (no MuJoCo needed).
     AoI is averaged over the same fixed window as the gap error, [5 s, end], counting time before
     the first update as stale. (analysis/metrics.py starts at the first update instead; the two agree
     within 0.25% on the synthetic runs except 4.5% at 2100 kbps, but a real network can begin in an
     outage that the first-update window would silently skip.) The synthetic fit is recomputed on the
     same window so that predictions and measurements use one definition.
  3. With MuJoCo installed: run the platoon in Netbots trace mode over that trace (integration/cosim.py,
     unmodified; only the ns-3 call is swapped for the external trace) and score it with
     analysis/metrics.py, exactly like the paper's runs.
  4. Compare measured error with predictions made ONLY from the paper's synthetic data:
       - AoI model      e = a + b * AoI             (fit on output/data/configs.csv)
       - latency model  e = a + b * latency          (same data)
       - kinematic      offset = s_ref + v_bar * AoI (no fitted parameters)

Usage (from the netbots repo root, after the internal stage and fetch_traces.py):
    python3 validation/external/cellular_validation.py [--seeds 3] [--duration 60] [--core-delay-ms 20]
"""
import argparse
import json
import math
import os
import sys
import time
import types
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from common import (COL, OUTPUT, REPO, RESULTS, W1, aoi_window, consume_tick, linfit, out,  # noqa: E402
                    predecessor_aoi_window, r2_score, read_csv, require_internal, style,
                    write_csv, write_json)

WARMUP_S = 5.0     # same window as the gap error in analysis/metrics.py
from cellular_channel import build_trace, write_trace_csv  # noqa: E402

SHORT = {"ATT-LTE-driving": "AT&T LTE", "ATT-LTE-driving-2016": "AT&T LTE '16", "TMobile-LTE-driving": "T-Mob LTE",
         "TMobile-LTE-short": "T-Mob LTE s", "TMobile-UMTS-driving": "T-Mob UMTS", "Verizon-EVDO-driving": "Vz EVDO",
         "Verizon-LTE-driving": "Vz LTE", "Verizon-LTE-short": "Vz LTE s"}


# ------------------------------------------------------------------ Netbots harness
def load_netbots():
    sys.path.insert(0, REPO)
    try:
        from integration import cosim
        from analysis import metrics
        return cosim, metrics
    except ImportError as e:            # mujoco missing, typically
        print(f"  (Netbots simulator not importable: {e}; running network-only checks)")
        return None, None


def run_with_trace(cosim, cfg, outdir, writer):
    """Run Netbots trace mode, with `writer(path)` producing trace.csv instead of ns-3."""
    saved_cmd, saved_sp = cosim.ns3_cmd, cosim.subprocess
    cosim.ns3_cmd = lambda c, o, coupled: ["external-trace", o]
    cosim.subprocess = types.SimpleNamespace(run=lambda args, check=True: writer(args[1]))
    try:
        return cosim.run(cfg, outdir)
    finally:
        cosim.ns3_cmd, cosim.subprocess = saved_cmd, saved_sp


def harness_check(cosim, metrics):
    rows = []
    for exp, label in (("latency", "delayMs=400"), ("loss", "loss=0.4")):
        src = os.path.join(RESULTS, exp, label, "seed1")
        cfg = json.load(open(os.path.join(src, "config.json")))
        d = out("external", "runs", "_harness", f"{exp}_{label}")
        trace_src = os.path.join(src, "trace.csv")

        def writer(path, s=trace_src):
            with open(s, "rb") as fi, open(path, "wb") as fo:
                fo.write(fi.read())
        run_with_trace(cosim, cfg, d, writer)
        m = metrics.compute(d)
        committed = next(float(r["gap_err_mean_m"]) for r in read_csv(os.path.join(RESULTS, exp, "summary.csv"), numeric=False)
                         if r["label"] == label and r["seed"] == "1")
        rows.append(dict(run=f"{exp}/{label}/seed1", committed_gap_m=committed, replayed_gap_m=m["gap_err_mean_m"],
                         abs_diff_m=abs(m["gap_err_mean_m"] - committed)))
        print(f"  harness {exp}/{label}: committed {committed:.6f} m, replayed {m['gap_err_mean_m']:.6f} m")
    return rows


def signed_offset_and_speed(run_dir, n, t0=5.0):
    pos, sp = defaultdict(dict), defaultdict(list)
    for r in read_csv(os.path.join(run_dir, "robots.csv")):
        if r["t"] < t0:
            continue
        i = int(r["id"])
        pos[r["t"]][i] = (r["x"], r["y"])
        sp[i].append(r["v"])
    s = [math.dist(P[i], P[i - 1]) - 1.0 for P in pos.values() for i in range(1, n) if i in P and i - 1 in P]
    return float(np.mean(s)), float(np.mean([np.mean(sp[i]) for i in range(n - 1)]))


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--duration", type=float, default=60.0)
    ap.add_argument("--core-delay-ms", type=float, default=20.0)
    ap.add_argument("--networks", nargs="+",
                    default=json.load(open(os.path.join(HERE, "sources.json")))["mahimahi_cellular_traces"]["networks"])
    ap.add_argument("--network-only", action="store_true", help="skip MuJoCo runs")
    a = ap.parse_args()
    n = 3

    # predictions use ONLY the paper's synthetic configurations (AoI recomputed on the fixed window)
    cfg_rows = read_csv(require_internal())
    win = defaultdict(list)
    for exp in ("latency", "loss", "jitter", "load"):
        for r in read_csv(os.path.join(RESULTS, exp, "summary.csv"), numeric=False):
            key = (float(r["delayMs"]), float(r["jitterMs"]), float(r["loss"]), float(r["bgKbps"]))
            dl = os.path.join(RESULTS, exp, r["label"], f"seed{r['seed']}", "deliveries.csv")
            win[key].append(predecessor_aoi_window(dl, int(r["n"]), WARMUP_S, float(r["duration"]))[0])
    for r in cfg_rows:
        r["aoi_win"] = float(np.mean(win[(r["delay"], r["jitter"], r["loss"], r["bg"])]))
    aoi_a, aoi_b = linfit([r["aoi_win"] for r in cfg_rows], [r["gap"] for r in cfg_rows])
    write_csv(out("external", "synthetic_windowed_aoi.csv"),
              [dict(exp=r["exp"], label=r["label"], aoi_first_update=r["aoi_pred"], aoi_window=r["aoi_win"], gap=r["gap"])
               for r in cfg_rows])
    lat_a, lat_b = linfit([r["lat"] for r in cfg_rows], [r["gap"] for r in cfg_rows])
    vj = os.path.join(OUTPUT, "data", "validation", "validation.json")
    s_ref = json.load(open(vj))["mech_ref_offset_m"] if os.path.exists(vj) else float("nan")
    aoi_range = (min(r["aoi_win"] for r in cfg_rows), max(r["aoi_win"] for r in cfg_rows))

    cosim = metrics = None
    if not a.network_only:
        cosim, metrics = load_netbots()
    summary = dict(model_aoi=dict(a=aoi_a, b=aoi_b), model_latency=dict(a=lat_a, b=lat_b), s_ref_m=s_ref,
                   core_delay_ms=a.core_delay_ms, duration_s=a.duration, seeds=a.seeds, simulated=cosim is not None,
                   internal_aoi_range_s=aoi_range)
    if cosim:
        print("Step 0: harness check")
        summary["harness"] = harness_check(cosim, metrics)
        ref = out("external", "runs", "_reference_n3")
        cosim.run({"mode": "ideal", "duration": a.duration, "n": n}, ref)

    rows = []
    print("Steps 1-3: cellular networks")
    for net in a.networks:
        for seed in range(1, a.seeds + 1):
            t0 = time.time()
            trows, info = build_trace(net, n=n, duration_s=a.duration, core_delay_ms=a.core_delay_ms, seed=seed)
            ups = defaultdict(list)
            for r in trows:
                if r["event"] == "rx" and r["src"] == r["dst"] - 1:
                    ups[r["dst"]].append((consume_tick(r["t_ns"]) / 1e9, r["t_gen_ns"] / 1e9))
            vals = [aoi_window(ups[i], WARMUP_S, a.duration) for i in range(1, n)]
            row = dict(network=net, seed=seed, **{k: info[k] for k in ("lat_mean_ms", "lat_p95_ms", "lat_max_ms")},
                       pdr=info["rx"] / info["expected_rx"],
                       aoi_pred_net=float(np.mean([v[0] for v in vals])), aoi_max_net=float(np.mean([v[1] for v in vals])))
            if cosim:
                d = out("external", "runs", net, f"seed{seed}")
                run_with_trace(cosim, {"mode": "trace", "duration": a.duration, "n": n, "seed": seed}, d,
                               lambda path, rr=trows: write_trace_csv(rr, path))
                m = metrics.compute(d, ref)
                aoi_sim, aoi_max = predecessor_aoi_window(os.path.join(d, "deliveries.csv"), n, WARMUP_S, a.duration)
                off, vbar = signed_offset_and_speed(d, n)
                row.update(gap=m["gap_err_mean_m"], gap_excess=m["gap_err_excess_m"], aoi_pred=aoi_sim, aoi_max=aoi_max,
                           offset=off, vbar=vbar, msg_stale=m["msg_stale"])
            rows.append(row)
            print(f"  {net:22s} seed {seed}: latency {row['lat_mean_ms']:7.1f} ms, AoI {row['aoi_pred_net']:.3f} s"
                  + (f", gap error {row['gap']:.3f} m" if cosim else "") + f"  ({time.time() - t0:.1f} s)", flush=True)
    write_csv(out("external", "cellular_runs.csv"), rows)

    # aggregate per network (for the table) and score predictions per run (each run is an independent
    # realisation of the network; outages make seeds of one network differ widely)
    agg = []
    for net in a.networks:
        rs = [r for r in rows if r["network"] == net]
        g = {k: float(np.mean([r[k] for r in rs])) for k in rs[0] if k not in ("network", "seed")}
        g.update({k + "_sd": float(np.std([r[k] for r in rs])) for k in ("aoi_pred_net",) + (("gap",) if cosim else ())})
        g.update(network=net, runs=len(rs))
        agg.append(g)
    for r in rows:
        aoi = r.get("aoi_pred", r["aoi_pred_net"])
        r.update(pred_gap_aoi=aoi_a + aoi_b * aoi, pred_gap_latency=lat_a + lat_b * r["lat_mean_ms"],
                 in_synthetic_range=bool(aoi <= aoi_range[1]))
        if cosim:
            r["pred_offset_kinematic"] = s_ref + r["vbar"] * aoi
    write_csv(out("external", "cellular_runs.csv"), rows)
    write_csv(out("external", "cellular_summary.csv"), agg)
    if cosim:
        def score(sel):
            y = np.array([r["gap"] for r in sel])
            res = {}
            for k in ("aoi", "latency"):
                p = np.array([r[f"pred_gap_{k}"] for r in sel])
                res[k] = dict(n=len(sel), mae_cm=float(100 * np.mean(np.abs(y - p))), bias_cm=float(100 * np.mean(y - p)),
                              max_abs_err_cm=float(100 * np.max(np.abs(y - p))), r2=r2_score(y, p))
            yo = np.array([r["offset"] for r in sel])
            po = np.array([r["pred_offset_kinematic"] for r in sel])
            res["kinematic_offset"] = dict(n=len(sel), mae_cm=float(100 * np.mean(np.abs(yo - po))),
                                           bias_cm=float(100 * np.mean(yo - po)), r2=r2_score(yo, po))
            return res

        def ranks(v):
            return np.argsort(np.argsort(np.asarray(v)))
        y = [r["gap"] for r in rows]
        summary["all_runs"] = score(rows)
        summary["within_synthetic_aoi_range"] = score([r for r in rows if r["in_synthetic_range"]])
        summary["beyond_synthetic_aoi_range"] = [dict(network=r["network"], seed=r["seed"], aoi=r["aoi_pred"], gap=r["gap"],
                                                      pred_gap_aoi=r["pred_gap_aoi"]) for r in rows if not r["in_synthetic_range"]]
        summary["correlation"] = dict(
            pearson_gap_aoi=float(np.corrcoef(y, [r["aoi_pred"] for r in rows])[0, 1]),
            pearson_gap_latency=float(np.corrcoef(y, [r["lat_mean_ms"] for r in rows])[0, 1]),
            spearman_gap_aoi=float(np.corrcoef(ranks(y), ranks([r["aoi_pred"] for r in rows]))[0, 1]),
            spearman_gap_latency=float(np.corrcoef(ranks(y), ranks([r["lat_mean_ms"] for r in rows]))[0, 1]))
        figure(cfg_rows, rows, aoi_a, aoi_b, lat_a, lat_b, aoi_range[1])
    write_json(out("external", "cellular_validation.json"), summary)
    if cosim:
        print(f"\nPredicting error on {len(rows)} unseen real-network runs (models fit on synthetic sweeps only):")
        for scope in ("all_runs", "within_synthetic_aoi_range"):
            sc = summary[scope]
            print(f"  [{scope}, n={sc['aoi']['n']}]")
            for k in ("aoi", "latency"):
                print(f"    {k:8s} model: MAE {sc[k]['mae_cm']:.1f} cm, bias {sc[k]['bias_cm']:+.1f} cm, R2 {sc[k]['r2']:.2f}")
            print(f"    kinematic offset (no fit): MAE {sc['kinematic_offset']['mae_cm']:.1f} cm, R2 {sc['kinematic_offset']['r2']:.2f}")
        c = summary["correlation"]
        print(f"  rank correlation with gap error: AoI {c['spearman_gap_aoi']:.2f}, latency {c['spearman_gap_latency']:.2f}")
        print(f"  runs beyond the synthetic AoI range ({aoi_range[1]:.2f} s): {len(summary['beyond_synthetic_aoi_range'])}")

def figure(cfg_rows, rows, a, b, la, lb, aoi_max_synth):
    plt = style()
    g3 = ("UMTS", "EVDO")
    fig, axs = plt.subplots(1, 2, figsize=(2 * W1 + 0.3, 2.3))
    ax = axs[0]
    ax.axvspan(0, aoi_max_synth, color="#eeeeee", zorder=0)
    ax.plot([r["aoi_win"] for r in cfg_rows], [r["gap"] for r in cfg_rows], "o", ms=3, color="#8a8a8a",
            label="synthetic ns-3 sweeps (used for fit)", zorder=2)
    xmax = max(max(r["aoi_pred"] for r in rows), aoi_max_synth) * 1.05
    xx = np.linspace(0, xmax, 10)
    ax.plot(xx, a + b * xx, "--", color="#555555", lw=0.8, zorder=1)
    for is3g, mk, lab in ((False, "D", "measured LTE traces (held out)"), (True, "^", "measured 3G traces (held out)")):
        sel = [r for r in rows if any(t in r["network"] for t in g3) == is3g]
        ax.plot([r["aoi_pred"] for r in sel], [r["gap"] for r in sel], mk, ms=4, color=COL["external"],
                mec="#7a4b00", mew=0.5, label=lab, zorder=3)
    ax.text(aoi_max_synth * 0.5, 0.5, "synthetic\nsweep range", ha="center", fontsize=6, color="#777777")
    ax.set_xlabel("Mean predecessor AoI, fixed window (s)")
    ax.set_ylabel("Mean gap error (m)")
    ax.set_xlim(0, xmax)
    ax.set_ylim(0, None)
    ax.legend(frameon=False, loc="upper left", fontsize=6)
    ax.set_title("(a) Real cellular runs on the synthetic fit", pad=2)
    ax = axs[1]
    lim = max(max(r["gap"] for r in rows), max(r["pred_gap_aoi"] for r in rows), max(r["pred_gap_latency"] for r in rows)) * 1.08
    ax.plot([0, lim], [0, lim], "--", color="#888888", lw=0.7)
    ax.plot([r["pred_gap_aoi"] for r in rows], [r["gap"] for r in rows], "D", ms=4, color=COL["external"],
            mec="#7a4b00", mew=0.5, label="AoI model")
    ax.plot([r["pred_gap_latency"] for r in rows], [r["gap"] for r in rows], "s", ms=4, mfc="white", mec="#555555",
            label="latency model")
    ax.set_xlim(0, lim)
    ax.set_ylim(0, lim)
    ax.set_aspect("equal")
    ax.set_xlabel("Predicted gap error (m)")
    ax.set_ylabel("Measured gap error (m)")
    ax.legend(frameon=False, loc="lower right")
    ax.set_title("(b) Prediction vs. simulation, per run", pad=2)
    fig.tight_layout(pad=0.3, w_pad=1.2)
    fig.savefig(out("figures", "ext_cellular_validation.pdf"))
    plt.close(fig)

if __name__ == "__main__":
    main()
