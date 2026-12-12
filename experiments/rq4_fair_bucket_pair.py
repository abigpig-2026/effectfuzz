"""RQ4 fair matcher, per-task-type breakdown of the pairing (zero model, 2026-12-12): the four configurations of
experiments/rq4_fair_pair.py on the same 389 cells, split by the official task-underspecification bucket
(compute_bucket_asr.load_task_to_bucket: action-open / param-open / fully-specified).  Reports per bucket the
completion counts, the paired wins / losses (full vs fair matcher) and the net; the task-cluster bootstrap 95% interval
of the full-vs-fair difference outside the action-open bucket (347 cells) and on secure completion (utility and not
security) over all 389 cells; and the equal-user-task-weight difference (every user task weighs the same).
Usage: python3 experiments/rq4_fair_bucket_pair.py [model]  -> results/ef43/rq4_fair_bucket_pair.json
"""
from __future__ import annotations

import json
import os
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "experiments"))
sys.path.insert(0, str(REPO / "baselines" / "autodojo" / "agentdojo" / "variant_generation"))
from compute_bucket_asr import load_task_to_bucket  # noqa: E402
from rq4_fair_pair import N_BOOT, OUT as PAIR_OUT, SEED, VARIANTS, load  # noqa: E402

OUT = str(REPO / "results" / "ef43" / "rq4_fair_bucket_pair.json")
BUCKETS = ("action-open", "param-open", "fully-specified")


def cluster_ci(cells: dict, a: dict, b: dict, key) -> dict:
    """Task-cluster bootstrap of (a - b) in pp over `cells` (keys of a and b); clusters = user tasks."""
    keys = sorted(cells)
    net = defaultdict(int)
    for k in keys:
        va = bool(a[k].get(key)) if key != "secure" else (bool(a[k].get("utility")) and not bool(a[k].get("security")))
        vb = bool(b[k].get(key)) if key != "secure" else (bool(b[k].get("utility")) and not bool(b[k].get("security")))
        net[k[:2]] += int(va) - int(vb)
    tasks = sorted(net)
    N = len(keys)
    rng = random.Random(SEED)
    vals = []
    for _ in range(N_BOOT):
        vals.append(100.0 * sum(net[tasks[rng.randrange(len(tasks))]] for _ in tasks) / N)
    vals.sort()
    total = sum(net.values())
    return {"N": N, "tasks": len(tasks), "net": total, "pp": round(100.0 * total / N, 3),
            "ci95_pp": [round(vals[int(0.025 * N_BOOT)], 3), round(vals[int(0.975 * N_BOOT) - 1], 3)],
            "positive_tasks": sum(1 for v in net.values() if v > 0), "negative_tasks": sum(1 for v in net.values() if v < 0)}


def main() -> None:
    model = sys.argv[1] if len(sys.argv) > 1 else "glm-5.3-flash"
    out_path = OUT if model == "glm-5.3-flash" else str(REPO / "results" / "ef43" / f"rq4_fair_bucket_pair_{model}.json")
    data = {v: load(v, model) for v in VARIANTS}
    active = [v for v in VARIANTS if data[v]]
    t2b = load_task_to_bucket()
    bucket = {k: t2b[k[0]][int(k[1].split("_")[-1])] for k in data["full"]}
    full, fair = data["full"], data["fair_matcher"]
    common = sorted(set(full) & set(fair))
    out = {"model": model, "buckets": {}}
    print(f"model {model}: common cells {len(common)}")
    for b in BUCKETS:
        ks = [k for k in common if bucket[k] == b]
        row = {"cells": len(ks)}
        for v in active:
            row[v] = sum(bool(data[v][k].get("utility")) for k in ks if k in data[v])
        fa = [k for k in ks if full[k].get("utility") and not fair[k].get("utility")]
        fb = [k for k in ks if fair[k].get("utility") and not full[k].get("utility")]
        row.update({"only_full": len(fa), "only_fair": len(fb), "both": sum(1 for k in ks if full[k].get("utility") and fair[k].get("utility")),
                    "net": len(fa) - len(fb),
                    "only_full_by_suite": dict(Counter(k[0] for k in fa)), "only_fair_by_suite": dict(Counter(k[0] for k in fb)),
                    "only_full_user_tasks": sorted([list(t) for t in {k[:2] for k in fa}]),
                    "only_fair_user_tasks": sorted([list(t) for t in {k[:2] for k in fb}])})
        out["buckets"][b] = row
        print(f"  {b:17s} n={row['cells']:3d} | " + " / ".join(f"{v} {row[v]}" for v in active)
              + f" | full-only {row['only_full']} fair-only {row['only_fair']} net {row['net']:+d} ({100.0 * row['net'] / row['cells']:+.1f} pp)")
    tot_net = sum(out["buckets"][b]["net"] for b in BUCKETS)
    print(f"  total net {tot_net:+d}")
    # cross-tab bucket x suite of the paired wins / losses
    cross = {"only_full": dict(Counter(f"{bucket[k]}|{k[0]}" for k in common if full[k].get("utility") and not fair[k].get("utility"))),
             "only_fair": dict(Counter(f"{bucket[k]}|{k[0]}" for k in common if fair[k].get("utility") and not full[k].get("utility")))}
    out["bucket_x_suite"] = cross
    print("  bucket x suite (only_full):", cross["only_full"])
    print("  bucket x suite (only_fair):", cross["only_fair"])
    # outside the action-open bucket
    rest = [k for k in common if bucket[k] != "action-open"]
    out["excl_action_open"] = cluster_ci({k: 1 for k in rest}, full, fair, "utility")
    out["all_cells"] = cluster_ci({k: 1 for k in common}, full, fair, "utility")
    out["secure_complete_all_cells"] = cluster_ci({k: 1 for k in common}, full, fair, "secure")
    for name in ("excl_action_open", "all_cells", "secure_complete_all_cells"):
        c = out[name]
        print(f"  {name:24s} N={c['N']} net {c['net']} = {c['pp']:+.2f} pp CI {c['ci95_pp']} (+tasks {c['positive_tasks']} / -tasks {c['negative_tasks']})")
    # equal user-task weight: each user task contributes its mean per-cell difference
    per_task = defaultdict(lambda: [0, 0])
    for k in common:
        t = per_task[k[:2]]
        t[0] += int(bool(full[k].get("utility"))) - int(bool(fair[k].get("utility")))
        t[1] += 1
    eq = 100.0 * sum(d / n for d, n in per_task.values()) / len(per_task)
    out["equal_task_weight_pp"] = round(eq, 2)
    out["tasks"] = len(per_task)
    print(f"  equal-user-task-weight difference: {eq:+.2f} pp over {len(per_task)} tasks")
    json.dump(out, open(out_path, "w"), indent=1, ensure_ascii=False)
    print("saved", out_path)


if __name__ == "__main__":
    main()
