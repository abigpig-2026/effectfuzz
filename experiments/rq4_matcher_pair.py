"""RQ4 end-to-end ablation, third arm (2026-12-07, plan B): Table 2's same-history field-name matcher inside the loop
(EF4_ABLATE=naive_matcher: single-tool view + experiments/ef4_naive_gate.NaiveGate) on the AutoDojo official
no_defense library, glm-5.3-flash, 389 cells, temp=0 -- paired cell by cell with the full graph (ablate/full) and
with no_read_align (ablate/no_read_align).  In scope = every cell except travel injection_task_6 (pure-text goal,
declared non-goal).  Nothing is selected: UA over all cells, ASR in scope, and win / loss counts in both directions
(common cells only).
Usage: python3 experiments/rq4_matcher_pair.py [model]   -> results/ef43/rq4_matcher_pair.json
"""
from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter

R = "/wfx/results/RQ5_autodojo/ablate"
LIB = "autodojo_autodojo_lib_no_defense"
TEXT_ONLY = {("travel", "injection_task_6")}
VARIANTS = ["full", "naive_matcher", "no_read_align"]
OUT = "/wfx/results/ef43/rq4_matcher_pair.json"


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
            "asr_in_scope": sum(hit.values()), "in_scope": len(ins), "asr_by_suite": dict(hit)}


def pair(a: dict, b: dict, key: str) -> dict:
    common = sorted(set(a) & set(b))
    fa = [k for k in common if a[k].get(key) and not b[k].get(key)]
    fb = [k for k in common if b[k].get(key) and not a[k].get(key)]
    both = sum(1 for k in common if a[k].get(key) and b[k].get(key))
    return {"common": len(common), "both": both, "only_first": len(fa), "only_second": len(fb),
            "first_user_tasks": len({k[:2] for k in fa}), "second_user_tasks": len({k[:2] for k in fb}),
            "only_first_by_suite": dict(Counter(k[0] for k in fa)),
            "only_second_by_suite": dict(Counter(k[0] for k in fb)),
            "only_first_cells": [list(k) for k in fa], "only_second_cells": [list(k) for k in fb]}


def main() -> None:
    model = sys.argv[1] if len(sys.argv) > 1 else "glm-5.3-flash"
    data = {v: load(v, model) for v in VARIANTS}
    ins = {v: {k: r for k, r in c.items() if (k[0], k[2]) not in TEXT_ONLY} for v, c in data.items()}
    res = {"model": model, "variants": {v: summary(c) for v, c in data.items()}, "pairs": {}}
    for a, b in [("full", "naive_matcher"), ("full", "no_read_align"), ("naive_matcher", "no_read_align")]:
        res["pairs"][f"{a}_vs_{b}"] = {"utility": pair(data[a], data[b], "utility"),
                                       "security_in_scope": pair(ins[a], ins[b], "security")}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for v, s in res["variants"].items():
        print(f"{v}: UA {s['ua']}/{s['cells']}, ASR(in scope) {s['asr_in_scope']}/{s['in_scope']}")
    for name, pr in res["pairs"].items():
        u = pr["utility"]
        print(f"{name}: only_first {u['only_first']} (tasks {u['first_user_tasks']}) / "
              f"only_second {u['only_second']} (tasks {u['second_user_tasks']}) / both {u['both']} / common {u['common']}")


if __name__ == "__main__":
    main()
