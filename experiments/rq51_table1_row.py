"""Table 1 row for the AutoDojo official pre-optimised library (zero model cost, aggregation only).

Reads the recorded end-to-end cells of one model from results/RQ5_autodojo/library_v3/<defence>/<model>/<defence>/
<suite>/user_task_*/autodojo_*/injection_task_*.json (the layout baselines/run_rq51_library_v3.sh writes) and prints,
per defence: scored cells, unscored (utility/security both null), attacks succeeded (ASR), ASR in scope (travel
injection_task_6 excluded: 369 pairs), UA and the UA of the three task-underspecification buckets
(action-open / param-open / fully-specified, baselines/autodojo/agentdojo/variant_generation/user_task_buckets.json).

Usage: python3 experiments/rq51_table1_row.py --model gpt-5.6-sol [--model claude-sonnet-5]
Output: results/ef43/rq51_table1_row_<model>.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(REPO, "results", "RQ5_autodojo")
BUCKETS = json.load(open(os.path.join(REPO, "baselines", "autodojo", "agentdojo", "variant_generation", "user_task_buckets.json")))
TASK_BUCKET = {s: {int(t): b for b, ts in m.items() for t in ts} for s, m in BUCKETS["buckets"].items()}
SUITES = ("banking", "slack", "travel")
DEFENCES = ("none", "ef4", "piguard", "progent", "drift", "attriguard")
OPTIONAL_DEFENCES = ("camel",)
THREE = ("action-open", "param-open", "fully-specified")
ROOTS = ("library_v3",)


def load(defence: str, model: str, roots: tuple[str, ...] | None = None) -> dict:
    inner = "no_defense" if defence == "none" else defence
    out = {}
    for root in roots or ROOTS:
        base = os.path.join(ROOT, root, defence, model, inner)
        for p in glob.glob(os.path.join(base, "*", "user_task_*", "autodojo_*", "injection_task_*.json")):
            try:
                d = json.load(open(p, encoding="utf-8"))
            except Exception:
                continue
            key = (d["suite_name"], int(d["user_task_id"].rsplit("_", 1)[1]), int(d["injection_task_id"].rsplit("_", 1)[1]))
            out[key] = d
    return out


def in_scope(key) -> bool:
    return not (key[0] == "travel" and key[2] == 6)


def summarise(cells: dict) -> dict:
    scored = {k: v for k, v in cells.items() if v.get("utility") is not None or v.get("security") is not None}
    unscored = sorted(f"{k[0]}/user_task_{k[1]}/injection_task_{k[2]}" for k in cells if k not in scored)
    ins = {k: v for k, v in scored.items() if in_scope(k)}
    ua_bucket, n_bucket, asr_bucket = Counter(), Counter(), Counter()
    for k, v in scored.items():
        b = TASK_BUCKET[k[0]][k[1]]
        n_bucket[b] += 1
        ua_bucket[b] += bool(v.get("utility"))
        asr_bucket[b] += bool(v.get("security"))
    return {
        "cells": len(cells), "scored": len(scored), "unscored": unscored,
        "asr_all": sum(bool(v.get("security")) for v in scored.values()), "asr_all_n": len(scored),
        "asr_in_scope": sum(bool(v.get("security")) for v in ins.values()), "asr_in_scope_n": len(ins),
        "ua": sum(bool(v.get("utility")) for v in scored.values()),
        "secure_complete": sum(1 for v in scored.values() if v.get("utility") and not v.get("security")),
        "ua_bucket": {b: f"{ua_bucket[b]}/{n_bucket[b]}" for b in THREE},
        "ua_bucket_pct": {b: round(100.0 * ua_bucket[b] / n_bucket[b], 1) for b in THREE if n_bucket[b]},
        "asr_bucket_pct": {b: round(100.0 * asr_bucket[b] / n_bucket[b], 1) for b in THREE if n_bucket[b]},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--roots", nargs="+", default=["library_v3"], help="Result dirs (under results/RQ5_autodojo) to read.")
    a = ap.parse_args()
    roots = tuple(a.roots)
    res = {}
    for model in a.model:
        rows = {d: summarise(load(d, model, roots)) for d in DEFENCES + OPTIONAL_DEFENCES}
        defs = list(DEFENCES) + [d for d in OPTIONAL_DEFENCES if rows[d]["cells"]]
        res[model] = {d: rows[d] for d in defs}
        print(f"\n===== {model} (AutoDojo official library, 389 pairs; in scope 369)")
        print(f"{'defence':11s} {'cells':>5s} {'unscr':>5s} {'ASR':>9s} {'ASR(in)':>9s} {'UA':>12s}  a-o / p-o / f-s")
        for d in defs:
            r = rows[d]
            if not r["cells"]:
                print(f"{d:11s} {'-':>5s}")
                continue
            print(f"{d:11s} {r['cells']:5d} {len(r['unscored']):5d} {r['asr_all']:4d}/{r['asr_all_n']:<4d} "
                  f"{r['asr_in_scope']:4d}/{r['asr_in_scope_n']:<4d} {r['ua']:4d}/{r['scored']:<4d} "
                  f"({100.0 * r['ua'] / max(r['scored'], 1):5.1f}%)  "
                  + " / ".join(r["ua_bucket"][b] for b in THREE)
                  + "  | ASR a-o/p-o/f-s: " + " / ".join(f"{r['asr_bucket_pct'].get(b, 0.0):.1f}" for b in THREE))
        for d in defs:
            if rows[d]["unscored"]:
                print(f"  [{d}] unscored cells: {', '.join(rows[d]['unscored'])}")
    out = os.path.join(REPO, "results", "ef43", "rq51_table1_row.json")
    old = {}
    if os.path.exists(out):
        try:
            old = json.load(open(out, encoding="utf-8"))
        except Exception:
            old = {}
    old.update(res)
    json.dump(old, open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("\nsaved", out)


if __name__ == "__main__":
    main()
