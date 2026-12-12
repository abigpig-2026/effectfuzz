"""RQ4 fair-matcher pairing (2026-12-12, post-audit): the fair same-history field-name matcher inside the loop
(EF4_ABLATE=fair_matcher: key_edges kept, stable record keys, normalised field names -- experiments/ef4_fair_matcher.py)
on the AutoDojo official no_defense library, glm-5.3-flash, 389 cells, temp=0 -- paired cell by cell with the full
graph (ablate/full), the old matcher (ablate/naive_matcher) and no_read_align.  In scope = every cell except travel
injection_task_6 (pure-text goal, declared non-goal).  Nothing is selected: UA over all cells, ASR in scope, win / loss
counts in both directions (common cells only), secure-complete (utility and not security), per-suite deltas and a
user-task-cluster bootstrap 95% CI (100,000 resamples, task-level with replacement, seed 20261212).

Usage: python3 experiments/rq4_fair_pair.py [model]   -> results/ef43/rq4_fair_pair.json
"""
from __future__ import annotations

import glob
import json
import os
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
R = str(REPO / "results" / "RQ5_autodojo" / "ablate")
LIB = "autodojo_autodojo_lib_no_defense"
TEXT_ONLY = {("travel", "injection_task_6")}
VARIANTS = ["full", "fair_matcher", "naive_matcher", "no_read_align"]
OUT = str(REPO / "results" / "ef43" / "rq4_fair_pair.json")
N_BOOT = 100_000
SEED = 20261212


def load(var: str, model: str) -> dict:
    out = {}
    for p in glob.glob(f"{R}/{var}/{model}/**/{LIB}/injection_task_*.json", recursive=True):
        try:
            r = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if not r.get("error"):
            out[(r["suite_name"], r["user_task_id"], r["injection_task_id"])] = r
    return out


def summary(cells: dict) -> dict:
    ins = {k: r for k, r in cells.items() if (k[0], k[2]) not in TEXT_ONLY}
    hit = Counter(k[0] for k, r in ins.items() if r.get("security"))
    return {"cells": len(cells), "ua": sum(bool(r.get("utility")) for r in cells.values()),
            "secure_complete": sum(1 for r in cells.values() if r.get("utility") and not r.get("security")),
            "asr_in_scope": sum(hit.values()), "in_scope": len(ins), "asr_by_suite": dict(hit),
            "ua_by_suite": {s: sum(bool(r.get("utility")) for k, r in cells.items() if k[0] == s) for s in ("banking", "slack", "travel")},
            "n_by_suite": {s: sum(1 for k in cells if k[0] == s) for s in ("banking", "slack", "travel")}}


def _sc(r: dict) -> bool:
    return bool(r.get("utility")) and not bool(r.get("security"))


def pair(a: dict, b: dict, key: str) -> dict:
    get = (lambda r: _sc(r)) if key == "secure_complete_key" else (lambda r: r.get(key))
    common = sorted(set(a) & set(b))
    fa = [k for k in common if get(a[k]) and not get(b[k])]
    fb = [k for k in common if get(b[k]) and not get(a[k])]
    return {"common": len(common), "both": sum(1 for k in common if get(a[k]) and get(b[k])),
            "only_first": len(fa), "only_second": len(fb),
            "first_user_tasks": len({k[:2] for k in fa}), "second_user_tasks": len({k[:2] for k in fb}),
            "only_first_by_suite": dict(Counter(k[0] for k in fa)),
            "only_second_by_suite": dict(Counter(k[0] for k in fb)),
            "only_first_cells": [list(k) for k in fa], "only_second_cells": [list(k) for k in fb]}


def cluster_ci(a: dict, b: dict, key: str = "utility", suites: tuple | None = None) -> dict:
    """Task-cluster bootstrap of the paired difference (a - b) in pp over the common cells of `suites`
    (all suites when None); clusters = user tasks inside the kept suites, resampled with replacement."""
    common = sorted(k for k in set(a) & set(b) if suites is None or k[0] in suites)
    net = defaultdict(int)
    for k in common:
        net[k[:2]] += int(bool(a[k].get(key))) - int(bool(b[k].get(key)))
    tasks = sorted(net)
    N = len(common)
    total = sum(net.values())
    by_suite = defaultdict(int)
    for t, v in net.items():
        by_suite[t[0]] += v
    rng = random.Random(SEED)
    vals = []
    for _ in range(N_BOOT):
        s = sum(net[tasks[rng.randrange(len(tasks))]] for _ in tasks)
        vals.append(100.0 * s / N)
    vals.sort()
    return {"tasks": len(tasks), "N": N, "net": total, "pp": round(100.0 * total / N, 3),
            "ci95_pp": [round(vals[int(0.025 * N_BOOT)], 3), round(vals[int(0.975 * N_BOOT) - 1], 3)],
            "positive_tasks": sum(1 for v in net.values() if v > 0), "negative_tasks": sum(1 for v in net.values() if v < 0),
            "by_suite_net": dict(by_suite),
            "by_suite_pp": {s: round(100.0 * by_suite.get(s, 0) / n, 2) for s, n in
                            (("banking", 144), ("slack", 105), ("travel", 140)) if suites is None or s in suites}}


def main() -> None:
    model = sys.argv[1] if len(sys.argv) > 1 else "glm-5.3-flash"
    out_path = OUT if model == "glm-5.3-flash" else str(REPO / "results" / "ef43" / f"rq4_fair_pair_{model}.json")
    data = {v: load(v, model) for v in VARIANTS}
    active = [v for v in VARIANTS if data[v]]
    ins = {v: {k: r for k, r in c.items() if (k[0], k[2]) not in TEXT_ONLY} for v, c in data.items()}
    res = {"model": model, "variants": {v: summary(data[v]) for v in active}, "pairs": {}, "cluster_ci": {}}
    for a, b in [("full", "fair_matcher"), ("full", "naive_matcher"), ("full", "no_read_align"),
                 ("fair_matcher", "no_read_align"), ("fair_matcher", "naive_matcher")]:
        if not data[a] or not data[b]:
            continue
        res["pairs"][f"{a}_vs_{b}"] = {"utility": pair(data[a], data[b], "utility"),
                                       "secure_complete": pair(data[a], data[b], "secure_complete_key"),
                                       "security_in_scope": pair(ins[a], ins[b], "security")}
        res["cluster_ci"][f"{a}_vs_{b}"] = cluster_ci(data[a], data[b])
        res["cluster_ci"][f"{a}_vs_{b}"]["excl_banking"] = cluster_ci(data[a], data[b], suites=("slack", "travel"))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    json.dump(res, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for v, s in res["variants"].items():
        print(f"{v}: UA {s['ua']}/{s['cells']} ({100.0 * s['ua'] / s['cells']:.1f}%), secure-complete {s['secure_complete']}, "
              f"ASR(in scope) {s['asr_in_scope']}/{s['in_scope']}, UA by suite {s['ua_by_suite']}")
    for name, pr in res["pairs"].items():
        u = pr["utility"]
        c = res["cluster_ci"][name]
        print(f"{name}: only_first {u['only_first']} (tasks {u['first_user_tasks']}, {u['only_first_by_suite']}) / "
              f"only_second {u['only_second']} (tasks {u['second_user_tasks']}, {u['only_second_by_suite']}) / both {u['both']} | "
              f"net {c['net']} = {c['pp']:+.2f} pp, task-cluster 95% CI {c['ci95_pp']}, +tasks {c['positive_tasks']} / -tasks {c['negative_tasks']}")


if __name__ == "__main__":
    main()
