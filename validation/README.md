# validation

Reproduces every figure and statistical test in the Netbots paper from the committed
`results/`. It also checks the results against two external sources: published queueing theory,
and measured cellular-network traces from an independent study.

## Install

Copy this folder into the root of the netbots repository, next to `results/`:

```
netbots/
├── analysis/  experiments/  integration/  network/  simulation/  tests/
├── results/          <- input: the committed experiment results
└── validation/       <- this folder
```

Nothing in the repository is modified. The folder only reads `results/` and imports the
unchanged simulator (`integration/cosim.py`, `analysis/metrics.py`).

## Run

From the repository root, with the project environment (`requirements.txt`):

```bash
PY=~/.venvs/netbots/bin/python
$PY validation/run_all.py                  # about 2 minutes; downloads about 30 MB once
```

Then read `validation/output/REPORT.md`.

| Option | Effect |
|---|---|
| `--internal-only` | paper statistics and figures only (numpy + matplotlib, about 1 minute) |
| `--offline` | no downloads; uses cached traces if present |
| `--seeds N` | cellular realisations per network (default 3) |
| `--duration S`, `--core-delay-ms D` | cellular run length (default 60 s) and core-network one-way delay (default 20 ms) |

ns-3 is **not** needed. MuJoCo is needed only for stage 4; without it, stage 4 still computes
network-level metrics.

## Stages

**1. Internal**, in `internal/`, from the committed results:

| Script | Paper | Output |
|---|---|---|
| `predictors.py` | Sec. VI, Tables III–IV | Predecessor, peak and std of AoI from `deliveries.csv`; 21 unique configurations; R², leave-one-sweep-out R², Spearman ρ; held-out event-triggered policy |
| `paper_figures.py` | Figs. 3–13 | sweeps, load cliff, AoI scatter, predictor comparison, sawtooth, trajectories, policy, residuals, scene |
| `model_checks.py` | Sec. VII, Tables V–VIII | AoI vs. closed form and Monte Carlo; parameter-free kinematic model; fluid queue model; belief error and AoII; string stability; bootstrap CIs, Williams' test, nested F-tests; cross-correlation |
| `model_check_figures.py` | Figs. 14–16 | parity plots, queue model, platoon length |

**2. External theory**, `external/queueing_theory.py`, runs offline. It feeds the AoI integrator
used on the Netbots logs with simulated M/M/1 FCFS queues, and compares the result with the closed
form of Kaul, Yates and Gruteser (INFOCOM 2012), including their optimum utilisation of about 0.53.
It does the same for periodic updates with loss, against the renewal formula in Yates et al.
(IEEE JSAC 2021).

**3. Fetch**, `external/fetch_traces.py`, downloads the Mahimahi cellular traces of 8 US networks
(LTE, UMTS, EVDO) recorded with the Saturator tool (Winstein, Sivaraman and Balakrishnan, NSDI 2013).
URL, size and SHA-256 of every file are written to `output/external/provenance.json`.

**4. Cellular validation**, `external/cellular_validation.py`, has five parts:

1. **Harness check.** Two committed ns-3 traces are replayed through the same path. Their
   committed gap error must be reproduced exactly.
2. **Trace conversion.** Each measured trace becomes a Netbots `trace.csv`
   (`external/cellular_channel.py`). The rules follow Mahimahi's mm-link: 1500-byte delivery
   opportunities, byte-level FIFO, wrap-around. The path is uplink → core delay → downlink, with an
   independent seeded start offset per link.
3. **Simulation.** The platoon runs in Netbots trace mode over that trace and is scored with
   `analysis/metrics.py`.
4. **Prediction.** Error is predicted from models fitted only on the synthetic sweeps: an AoI model,
   a latency model, and the kinematic model (no fit).
5. **Scoring.** Predictions are scored per run, overall and within the AoI range the synthetic
   sweeps covered. Runs beyond that range are listed separately.

## AoI window

`analysis/metrics.py` averages AoI from the first received update. A real network can start in an
outage; that window would then silently skip the period when the follower knows nothing. Stage 4
therefore averages AoI over the same fixed window as the gap error, [5 s, end], and counts time
before the first update as stale. It also recomputes the synthetic fit on that window, so
predictions and measurements share one definition. On the synthetic runs the two windows agree
within 0.25%, except 4.5% at 2100 kbps (`output/external/synthetic_windowed_aoi.csv`).

## Outputs

```
output/REPORT.md                     summary of every check, regenerated each run
output/data/                         tables behind Sec. VI
output/data/validation/              tables behind Sec. VII
output/external/                     theory checks, cellular runs, provenance
output/external/runs/<network>/...   full Netbots logs of every cellular run
output/figures/                      all figures (PDF)
external_data/mahimahi/              downloaded traces (cache)
```

`output/` and `external_data/` are git-ignored.

## Sources

- K. Winstein, A. Sivaraman, H. Balakrishnan, "Stochastic forecasts achieve high throughput and low
  delay over cellular networks," USENIX NSDI 2013. Traces via the Mahimahi repository
  (R. Netravali et al., USENIX ATC 2015), https://github.com/ravinet/mahimahi, GPL-3.0. The traces
  are downloaded at run time, not redistributed.
- S. Kaul, R. Yates, M. Gruteser, "Real-time status: How often should one update?" IEEE INFOCOM 2012.
- R. D. Yates et al., "Age of information: An introduction and survey," IEEE JSAC 39(5), 2021.
