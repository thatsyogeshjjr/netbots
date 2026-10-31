"""Turn measured cellular traces into a Netbots state-update trace (trace.csv format).

Channel model, following Mahimahi's mm-link semantics:
  * each trace line is a delivery opportunity for 1500 bytes; byte-level accounting, so several
    84-byte state packets can share one opportunity; unused opportunities are wasted;
  * the trace wraps around at its end; each link starts at a random point of the trace (seeded);
  * a packet path is  sender uplink (FIFO) -> core network (constant one-way delay) -> receiver
    downlink (FIFO), i.e. robots relay through a cellular base station / server;
  * every robot has its own uplink and downlink (independent start offsets in the same network);
  * the traces carry no loss, so PDR is 1; impairment comes from capacity variation and outages.
"""
import os

import numpy as np

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import EXTERNAL_DATA, OFFSET_NS, PERIOD_NS, STATE_IP, STATE_PAYLOAD  # noqa: E402

MTU = 1500
_cache = {}


def load_trace(network, direction):
    key = (network, direction)
    if key not in _cache:
        p = os.path.join(EXTERNAL_DATA, "mahimahi", f"{network}.{direction}")
        if not os.path.exists(p):
            raise FileNotFoundError(f"{p} missing: run validation/external/fetch_traces.py")
        t = np.loadtxt(p, dtype=np.int64, ndmin=1)
        t.sort()
        _cache[key] = t
    return _cache[key]


def opportunities(trace, start_ms, horizon_ms):
    """Opportunity times (ms, from 0) of a trace started at `start_ms`, wrapped to cover the horizon."""
    period = int(trace[-1]) if trace[-1] > 0 else 1
    reps = int((start_ms + horizon_ms) // period) + 2
    t = (trace[None, :] + period * np.arange(reps)[:, None]).ravel().astype(float) - start_ms
    return t[(t >= 0) & (t <= horizon_ms)], period


def serve_fifo(arrivals_ms, opp_ms, size=STATE_IP):
    """Byte-level FIFO service of equal-size packets; returns delivery time (ms) per packet (NaN = never)."""
    order = np.argsort(arrivals_ms, kind="stable")
    out = np.full(len(arrivals_ms), np.nan)
    k, budget_at = 0, {}
    queue = []                   # [index, bytes remaining]
    i = 0
    n = len(order)
    while (i < n or queue) and k < len(opp_ms):
        if not queue:            # fast-forward to the first opportunity at or after the next arrival
            k = max(k, int(np.searchsorted(opp_ms, arrivals_ms[order[i]], side="left")))
            if k >= len(opp_ms):
                break
        t = opp_ms[k]
        while i < n and arrivals_ms[order[i]] <= t:
            queue.append([order[i], size])
            i += 1
        budget = MTU
        while queue and budget > 0:
            take = min(budget, queue[0][1])
            queue[0][1] -= take
            budget -= take
            if queue[0][1] == 0:
                out[queue.pop(0)[0]] = t
        k += 1
    return out


def build_trace(network, n=3, duration_s=60.0, core_delay_ms=20.0, seed=1):
    """Return (rows, info): trace.csv rows in Netbots format and summary info for one run."""
    rng = np.random.default_rng(10_000 + seed)
    up, down = load_trace(network, "up"), load_trace(network, "down")
    horizon = duration_s * 1000 + 30_000
    sends = []                                  # (src, seq, t_gen_ns)
    for i in range(n):
        t, seq = i * OFFSET_NS, 0
        while t < duration_s * 1e9:
            sends.append((i, seq, t))
            t += PERIOD_NS
            seq += 1
    up_done = {}
    for i in range(n):
        opp, per = opportunities(up, rng.uniform(0, max(up[-1], 1)), horizon)
        mine = [s for s in sends if s[0] == i]
        d = serve_fifo(np.array([s[2] / 1e6 for s in mine]), opp)
        for s, t in zip(mine, d):
            up_done[(s[0], s[1])] = t
    rx = []
    for j in range(n):
        opp, per = opportunities(down, rng.uniform(0, max(down[-1], 1)), horizon)
        inc = [(s, up_done[(s[0], s[1])] + core_delay_ms) for s in sends if s[0] != j and not np.isnan(up_done[(s[0], s[1])])]
        d = serve_fifo(np.array([a for _, a in inc]), opp)
        for (s, _), t in zip(inc, d):
            if not np.isnan(t):
                rx.append((int(round(t * 1e6)), s[0], j, s[1], s[2]))
    rows = [dict(event="tx", t_ns=t, src=i, dst=-1, seq=q, t_gen_ns=t, bytes=STATE_PAYLOAD, kind="state", reason="")
            for i, q, t in sends]
    rows += [dict(event="rx", t_ns=max(t, g), src=s, dst=d, seq=q, t_gen_ns=g, bytes=STATE_PAYLOAD, kind="state", reason="")
             for t, s, d, q, g in rx]
    rows.sort(key=lambda r: (r["t_ns"], 0 if r["event"] == "tx" else 1))
    lat = np.array([(r["t_ns"] - r["t_gen_ns"]) / 1e6 for r in rows if r["event"] == "rx"])
    info = dict(network=network, seed=seed, core_delay_ms=core_delay_ms, tx=len(sends),
                rx=len(lat), expected_rx=len(sends) * (n - 1), lat_mean_ms=float(lat.mean()),
                lat_p95_ms=float(np.percentile(lat, 95)), lat_max_ms=float(lat.max()),
                up_opps_per_s=len(up) / (up[-1] / 1000), down_opps_per_s=len(down) / (down[-1] / 1000))
    return rows, info


TRACE_COLS = ["event", "t_ns", "src", "dst", "seq", "t_gen_ns", "bytes", "kind", "reason"]


def write_trace_csv(rows, path):
    import csv
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=TRACE_COLS)
        w.writeheader()
        w.writerows(rows)
