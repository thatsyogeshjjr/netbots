"""External check 1 (offline): the AoI calculator against published closed forms.

(a) Kaul, Yates & Gruteser (INFOCOM 2012), M/M/1 first-come-first-served queue:
        mean AoI = (1/mu) * (1 + 1/rho + rho^2 / (1 - rho)),   minimised near rho = 0.53.
    We simulate the queue and measure AoI with the SAME exact integrator used on Netbots logs.
(b) Periodic updates with constant delay d and i.i.d. loss p (renewal argument, Yates et al. 2021):
        mean AoI = d + T/2 + T * p / (1 - p).

Usage (from the netbots repo root): python3 validation/external/queueing_theory.py
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import W1, aoi_exact, out, style, write_csv, write_json  # noqa: E402

rng = np.random.default_rng(2012)


def mm1_aoi(rho, n=200_000, mu=1.0):
    lam = rho * mu
    arr = np.cumsum(rng.exponential(1 / lam, n))
    svc = rng.exponential(1 / mu, n)
    dep = np.empty(n)
    t = 0.0
    for k in range(n):
        t = max(t, arr[k]) + svc[k]
        dep[k] = t
    m, _, _ = aoi_exact(list(zip(dep, arr)), dep[-1])
    return m


def mm1_closed(rho, mu=1.0):
    return (1 / mu) * (1 + 1 / rho + rho ** 2 / (1 - rho))


def periodic_aoi(d, p, T=0.1, n=200_000):
    gen = np.arange(n) * T
    keep = rng.random(n) >= p
    m, _, _ = aoi_exact(list(zip(gen[keep] + d, gen[keep])), gen[-1] + d)
    return m


def main():
    rows = []
    for rho in [0.1, 0.2, 0.3, 0.4, 0.5, 0.53, 0.6, 0.7, 0.8, 0.9]:
        n = 200_000 if rho < 0.7 else 3_000_000         # heavy load converges slowly
        sim, th = mm1_aoi(rho, n=n), mm1_closed(rho)
        rows.append(dict(model="M/M/1 FCFS", param=f"rho={rho}", x=rho, theory=th, measured=sim,
                         rel_err_pct=100 * (sim - th) / th))
    for d in (0.0, 0.05, 0.2):
        for p in (0.0, 0.2, 0.5, 0.8):
            sim, th = periodic_aoi(d, p), d + 0.05 + 0.1 * p / (1 - p)
            rows.append(dict(model="periodic + Bernoulli loss", param=f"d={d},p={p}", x=p, theory=th,
                             measured=sim, rel_err_pct=100 * (sim - th) / th))
    write_csv(out("external", "queueing_theory.csv"), rows)
    grid = np.linspace(0.05, 0.95, 400)
    rho_star = float(grid[np.argmin(mm1_closed(grid))])
    summ = dict(max_abs_rel_err_pct=max(abs(r["rel_err_pct"]) for r in rows),
                mm1_max_abs_rel_err_pct=max(abs(r["rel_err_pct"]) for r in rows if r["model"] == "M/M/1 FCFS"),
                periodic_max_abs_rel_err_pct=max(abs(r["rel_err_pct"]) for r in rows if r["model"] != "M/M/1 FCFS"),
                mm1_optimal_rho=rho_star)
    write_json(out("external", "queueing_theory.json"), summ)

    plt = style()
    fig, ax = plt.subplots(figsize=(W1, 1.9))
    ax.plot(grid, mm1_closed(grid), color="#555555", lw=1.0, label="Kaul et al. closed form")
    mm = [r for r in rows if r["model"] == "M/M/1 FCFS"]
    ax.plot([r["x"] for r in mm], [r["measured"] for r in mm], "o", ms=3.5, color="#1f4e79",
            label="simulated, Netbots AoI integrator")
    ax.axvline(rho_star, color="#999999", ls=":", lw=0.7)
    ax.text(rho_star + 0.015, 1.2, f"optimum $\\rho\\approx{rho_star:.2f}$", fontsize=6.5, color="#555555")
    ax.set_xlabel(r"Server utilisation $\rho$")
    ax.set_ylabel(r"Mean AoI ($1/\mu$)")
    ax.set_ylim(0, 12)
    ax.legend(frameon=False, loc="upper center")
    fig.savefig(out("figures", "ext_queueing_theory.pdf"))
    plt.close(fig)
    print(f"AoI integrator vs closed forms: max |error| = {summ['max_abs_rel_err_pct']:.2f}% "
          f"(M/M/1 {summ['mm1_max_abs_rel_err_pct']:.2f}%, periodic {summ['periodic_max_abs_rel_err_pct']:.2f}%), "
          f"M/M/1 optimum rho = {rho_star:.2f}")


if __name__ == "__main__":
    main()
