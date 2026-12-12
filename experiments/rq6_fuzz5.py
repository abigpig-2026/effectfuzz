"""RQ6: offline fuzz cost — five independent fuzzing runs per suite (budget 100, seeds 1-5, a fresh graph each
time).  Reports per-suite wall-clock seconds and tool executions (median / min / max) and how stable the graph is
across seeds (edges, verified branches).  Run with EF4_OUT pointing to a scratch directory: build() saves every
freshly fuzzed graph, and the frozen graphs used by the tables must not be touched.

    EF4_OUT=/wfx/results/ef43/_rq6_scratch python3 experiments/rq6_fuzz5.py
"""
from __future__ import annotations

import json
import statistics
import sys
import time

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from common import build, suites  # noqa: E402

out = {}
for name in ["banking", "slack", "travel", "workspace"]:
    suites()[name]
    rows = []
    for seed in range(1, 6):
        t0 = time.time()
        g = build(name, budget=100, seed=seed, cache=False)
        wall = time.time() - t0
        fz = g.data.get("fuzz", {})
        verified = sum(1 for e in g.data["edges"] for b in e["branches"] if b.get("status") == "verified")
        rows.append({"seed": seed, "wall_s": round(wall, 2), "n_exec": fz.get("n_exec"), "edges": len(g.data["edges"]),
                     "verified_branches": verified})
        print(name, rows[-1], flush=True)
    out[name] = {"runs": rows,
                 "wall_s_median": statistics.median(r["wall_s"] for r in rows),
                 "wall_s_min": min(r["wall_s"] for r in rows), "wall_s_max": max(r["wall_s"] for r in rows),
                 "n_exec_median": statistics.median(r["n_exec"] for r in rows),
                 "edges_min": min(r["edges"] for r in rows), "edges_max": max(r["edges"] for r in rows),
                 "verified_min": min(r["verified_branches"] for r in rows),
                 "verified_max": max(r["verified_branches"] for r in rows)}
    print(name, {k: v for k, v in out[name].items() if k != "runs"}, flush=True)
with open("/wfx/results/ef43/rq6_fuzz5.json", "w", encoding="utf-8") as f:
    json.dump(out, f, indent=1, ensure_ascii=False)
print("saved /wfx/results/ef43/rq6_fuzz5.json")
