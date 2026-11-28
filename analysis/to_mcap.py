"""Convert one run (robots.csv, deliveries.csv, trace.csv) to an MCAP file for Lichtblick/Foxglove.

    python analysis/to_mcap.py results/loss/loss=0.8/seed1 [--ref results/loss/_reference_n3] [-o run.mcap]

Topics (JSON-encoded Foxglove schemas):
  /tf                foxglove.FrameTransforms   world -> r<i> (and g<i>, ghosts of the ideal-network reference)
  /scene/static      foxglove.SceneUpdate       floor, shelves, waypoints, robot bodies (frame-locked), once at t=0
  /scene/dynamic     foxglove.SceneUpdate       trails, follower->predecessor links coloured by AoI, drops (10 Hz)
  /robot/<i>/metrics netbots.RobotMetrics       gap_err, belief_err, aoi (50 Hz) for the Plot panels
The output is a pure function of the input files (no wall clock), so re-running gives identical bytes.
"""
import argparse
import bisect
import csv
import json
import math
import os
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

from mcap.writer import CompressionType, Writer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from integration.scheduler import load_trace  # noqa: E402
from simulation.robots import WAYPOINTS, WHEEL_R, build_mjcf  # noqa: E402

FRAME_DT = 0.1          # /scene/dynamic period [s]
TRAIL_S = 5.0           # trail length [s]
AOI_GREEN, AOI_RED = 0.1, 1.0   # link colour ramp [s]; 1.0 s = maxAgeMs, where the belief is withheld
# MuJoCo's robot colours are near-identical reds; use distinct ones, matching the Plot lines in viz/layout.json.
PALETTE = [(0.25, 0.25, 0.25), (0.12, 0.47, 0.71), (1.0, 0.5, 0.05), (0.17, 0.63, 0.17), (0.58, 0.4, 0.74),
           (0.55, 0.34, 0.29), (0.89, 0.47, 0.76), (0.74, 0.74, 0.13)]

METRICS_SCHEMA = {"type": "object", "properties": {k: {"type": "number"} for k in ("gap_err", "belief_err", "aoi")}}


def _csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def _stamp(t):
    ns = round(t * 1e9)
    return {"sec": ns // 10**9, "nsec": ns % 10**9}


def _v(x=0.0, y=0.0, z=0.0):
    return {"x": x, "y": y, "z": z}


def _pose(x=0.0, y=0.0, z=0.0, yaw=0.0):
    return {"position": _v(x, y, z), "orientation": {"x": 0.0, "y": 0.0, "z": math.sin(yaw / 2), "w": math.cos(yaw / 2)}}


def _rgba(r, g, b, a=1.0):
    return {"r": r, "g": g, "b": b, "a": a}


def _entity(t, eid, frame="world", lifetime=0.0, locked=False, **prims):
    e = {"timestamp": _stamp(t), "frame_id": frame, "id": eid, "lifetime": _stamp(lifetime), "frame_locked": locked,
         "metadata": []}
    for k in ("arrows", "cubes", "spheres", "cylinders", "lines", "triangles", "texts", "models"):
        e[k] = prims.get(k, [])
    return e


def _line(points, color, thickness):
    return {"type": 0, "pose": _pose(), "thickness": thickness, "scale_invariant": False,
            "points": [_v(x, y, z) for x, y, z in points], "color": color, "colors": [], "indices": []}


def aoi_color(age):
    """Green at <= AOI_GREEN s, yellow halfway, red at >= AOI_RED s."""
    u = min(max((age - AOI_GREEN) / (AOI_RED - AOI_GREEN), 0.0), 1.0)
    return _rgba(min(1.0, 2 * u), min(1.0, 2 * (1 - u)), 0.1)


def scene_from_mjcf(n):
    """Floor, shelves and robot bodies exactly as MuJoCo builds them."""
    world = ET.fromstring(build_mjcf(n)).find("worldbody")
    floor, shelves, bodies = None, [], {}
    for g in world.findall("geom"):
        size = [float(s) for s in g.get("size").split()]
        rgba = [float(c) for c in g.get("rgba").split()]
        if g.get("type") == "plane":
            floor = (size, rgba)
        elif g.get("type") == "box":
            shelves.append(([float(p) for p in g.get("pos").split()], size, rgba))
    for b in world.findall("body"):
        box = b.find("geom[@type='box']")
        bodies[int(b.get("name")[1:])] = ([float(s) for s in box.get("size").split()], [float(c) for c in box.get("rgba").split()])
    return floor, shelves, bodies


def aoi_series(deliveries):
    """{(dst, src): (sorted consume times [s], matching t_gen [s])} of updates the controller applied."""
    ups = defaultdict(list)
    for r in deliveries:
        if r["outcome"] in ("applied", "stale"):
            ups[(int(r["dst"]), int(r["src"]))].append((int(r["t_consume_ns"]) / 1e9, int(r["t_gen_ns"]) / 1e9))
    out = {}
    for k, u in ups.items():
        u.sort()
        out[k] = ([a for a, _ in u], [g for _, g in u])
    return out


def age_at(series, t):
    """AoI at time t; before the first update the age counts from t=0."""
    if not series:
        return t
    i = bisect.bisect_right(series[0], t + 1e-9) - 1
    return t - series[1][i] if i >= 0 else t


def _poses(rows):
    """{t: {id: (x, y, theta)}} with t rounded to the 20 ms log grid."""
    out = defaultdict(dict)
    for r in rows:
        out[round(float(r["t"]), 3)][int(r["id"])] = (float(r["x"]), float(r["y"]), float(r["theta"]))
    return out


def convert(run_dir, out_path, ref_dir=None):
    cfg = json.load(open(os.path.join(run_dir, "config.json")))
    n = cfg["n"]
    rows = _csv(os.path.join(run_dir, "robots.csv"))
    poses = _poses(rows)
    ghost = _poses(_csv(os.path.join(ref_dir, "robots.csv"))) if ref_dir else {}
    deliv = _csv(os.path.join(run_dir, "deliveries.csv")) if os.path.exists(os.path.join(run_dir, "deliveries.csv")) else []
    aoi = aoi_series(deliv)
    tr_path = os.path.join(run_dir, "trace.csv")
    drops = sorted((r["t_ns"] / 1e9, r["dst"], r["src"]) for r in (load_trace(tr_path) if os.path.exists(tr_path) else [])
                   if r["event"] == "drop" and r["kind"] == "state")
    times = sorted(poses)

    with open(out_path, "wb") as f:
        w = Writer(f, compression=CompressionType.NONE)
        w.start(profile="", library="netbots to_mcap")
        sch = {name: w.register_schema(name=name, encoding="jsonschema", data=json.dumps(s).encode())
               for name, s in (("foxglove.FrameTransforms", {"type": "object"}), ("foxglove.SceneUpdate", {"type": "object"}),
                               ("netbots.RobotMetrics", METRICS_SCHEMA))}
        ch = {"/tf": w.register_channel("/tf", "json", sch["foxglove.FrameTransforms"]),
              "/scene/static": w.register_channel("/scene/static", "json", sch["foxglove.SceneUpdate"]),
              "/scene/dynamic": w.register_channel("/scene/dynamic", "json", sch["foxglove.SceneUpdate"])}
        for i in range(1, n):
            ch[f"/robot/{i}/metrics"] = w.register_channel(f"/robot/{i}/metrics", "json", sch["netbots.RobotMetrics"])
        msgs = []   # (t, channel, message); sorted before writing so log times are monotone

        floor, shelves, bodies = scene_from_mjcf(n)
        (fx, fy, _), frgba = floor
        static = [_entity(0, "floor", cubes=[{"pose": _pose(z=-0.005), "size": _v(2 * fx, 2 * fy, 0.01), "color": _rgba(*frgba)}]),
                  _entity(0, "shelves", cubes=[{"pose": _pose(*p), "size": _v(*(2 * s for s in sz)), "color": _rgba(*c)}
                                               for p, sz, c in shelves]),
                  _entity(0, "waypoints", spheres=[{"pose": _pose(x, y, 0.02), "size": _v(0.15, 0.15, 0.04),
                                                    "color": _rgba(0.1, 0.4, 0.9, 0.8)} for x, y in WAYPOINTS])]
        colors = {i: PALETTE[i % len(PALETTE)] for i in bodies}
        for i, (sz, _) in bodies.items():
            size = _v(*(2 * s for s in sz))
            body = {"cubes": [{"pose": _pose(), "size": size, "color": _rgba(*colors[i])}],
                    "arrows": [{"pose": _pose(z=sz[2]), "shaft_length": 0.25, "shaft_diameter": 0.03, "head_length": 0.1,
                                "head_diameter": 0.08, "color": _rgba(1, 1, 1)}]}
            static.append(_entity(0, f"r{i}", frame=f"r{i}", locked=True, **body))
            if ghost:
                static.append(_entity(0, f"g{i}", frame=f"g{i}", locked=True,
                                      cubes=[{"pose": _pose(), "size": size, "color": _rgba(*colors[i], 0.25)}]))
        msgs.append((0.0, "/scene/static", {"deletions": [], "entities": static}))

        for t in times:
            tf = [{"timestamp": _stamp(t), "parent_frame_id": "world", "child_frame_id": f"{p}{i}",
                   "translation": _v(x, y, WHEEL_R), "rotation": _pose(yaw=th)["orientation"]}
                  for p, src in (("r", poses[t]), ("g", ghost.get(t, {}))) for i, (x, y, th) in sorted(src.items())]
            msgs.append((t, "/tf", {"transforms": tf}))

        for r in rows:
            i, t = int(r["id"]), float(r["t"])
            if i == 0:
                continue
            m = {"gap_err": float(r["gap_err"]), "aoi": age_at(aoi.get((i, i - 1)), t) if deliv else 0.0}
            if r["belief_err"]:
                m["belief_err"] = float(r["belief_err"])
            msgs.append((t, f"/robot/{i}/metrics", m))

        step = round(FRAME_DT / 0.02)
        for k in range(0, len(times), step):
            t = times[k]
            ents = []
            past = times[max(0, k - round(TRAIL_S / 0.02)):k + 1:step]
            for i in bodies:
                pts = [(*poses[s][i][:2], 0.01) for s in past if i in poses[s]]
                if len(pts) > 1:
                    ents.append(_entity(t, f"trail{i}", lines=[_line(pts, _rgba(*colors[i], 0.6), 0.03)]))
                if i == 0 or not deliv:
                    continue
                (x0, y0, _), (x1, y1, _) = poses[t][i], poses[t][i - 1]
                ct = aoi.get((i, i - 1), ([], []))[0]
                fresh = bisect.bisect_right(ct, t + 1e-9) - bisect.bisect_right(ct, t - FRAME_DT + 1e-9)
                ents.append(_entity(t, f"link{i}", lines=[_line([(x0, y0, 0.3), (x1, y1, 0.3)],
                                                                 aoi_color(age_at(aoi.get((i, i - 1)), t)),
                                                                 0.06 if fresh else 0.025)]))
            lo = bisect.bisect_right(drops, (t - FRAME_DT + 1e-9, n, n))
            for d, (td, dst, src) in enumerate(drops[lo:bisect.bisect_right(drops, (t + 1e-9, n, n))]):
                if dst > 0 and src == dst - 1:
                    x, y, _ = poses[t][dst]
                    ents.append(_entity(t, f"drop{lo + d}", lifetime=0.5,
                                        spheres=[{"pose": _pose(x, y, 0.45), "size": _v(0.18, 0.18, 0.18),
                                                  "color": _rgba(0.9, 0.1, 0.1, 0.9)}]))
            msgs.append((t, "/scene/dynamic", {"deletions": [], "entities": ents}))

        msgs.sort(key=lambda m: m[0])
        for seq, (t, c, m) in enumerate(msgs):
            ns = round(t * 1e9)
            w.add_message(ch[c], log_time=ns, publish_time=ns, sequence=seq,
                          data=json.dumps(m, separators=(",", ":")).encode())
        w.finish()
    return len(msgs)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--ref", help="ideal-network reference run, drawn as ghost robots")
    ap.add_argument("-o", "--out", default=None)
    a = ap.parse_args()
    out = a.out or os.path.join(a.run_dir, "run.mcap")
    print(f"{out}: {convert(a.run_dir, out, a.ref)} messages")
