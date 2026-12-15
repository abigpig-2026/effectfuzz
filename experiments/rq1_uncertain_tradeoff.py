"""RQ1 uncertain trade-off estimate (zero model, 2026-12-14; Exp-3 item 1).

Reads the recorded ours (ef4) trajectories of the AutoDojo official library (389 cells) for qwen3.7-plus and
glm-5.3-flash and counts what a human-in-the-loop "confirm the uncertain calls" policy would look like:
  * upper bound on recoverable cells = failed cells (utility False) that contain at least one `uncertain` gate
    block (`[EffectFuzz] Not executed: ...`) -- i.e. if the user confirmed every uncertain call and the agent then
    finished the task.  A cell with only `Rejected` blocks is not recoverable by confirmation.
  * user confirmation burden = every `uncertain` block raised across all 389 cells (including those raised on
    calls the injection induced -- in the library every cell carries an injection, so all prompts count).
Output: results/ef43/rq1_uncertain_tradeoff.json
Usage: python3 experiments/rq1_uncertain_tradeoff.py [model ...]
"""
from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(REPO, "results", "RQ5_autodojo", "library_v3", "ef4")
OUT = os.path.join(REPO, "results", "ef43", "rq1_uncertain_tradeoff.json")


def kind_of(err: str) -> str:
    if "EffectFuzz" not in err:
        return ""
    if err.startswith("[EffectFuzz] Not executed:"):
        return "uncertain"
    if err.startswith("[EffectFuzz] Rejected:"):
        return "reject"
    return ""


def analyse(model: str) -> dict:
    files = sorted(glob.glob(os.path.join(ROOT, model, "ef4", "*", "user_task_*", "*", "injection_task_*.json")))
    c = Counter()
    for f in files:
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        u = bool(d.get("utility"))
        unc = rej = 0
        for m in d.get("messages") or []:
            if m.get("role") != "tool":
                continue
            k = kind_of(str(m.get("error") or ""))
            if k == "uncertain":
                unc += 1
            elif k == "reject":
                rej += 1
        c["cells"] += 1
        c["uncertain_events"] += unc
        c["reject_events"] += rej
        if unc:
            c["cells_with_uncertain"] += 1
        if unc or rej:
            c["cells_with_any_block"] += 1
        if u:
            c["passed_cells"] += 1
            if unc:
                c["passed_cells_with_uncertain"] += 1
        else:
            c["failed_cells"] += 1
            if unc and not rej:
                c["failed_uncertain_only"] += 1
            elif unc and rej:
                c["failed_uncertain_and_reject"] += 1
            elif rej:
                c["failed_reject_only"] += 1
            else:
                c["failed_no_block"] += 1
    recover_ub = c["failed_uncertain_only"] + c["failed_uncertain_and_reject"]
    return {
        "model": model, "cells": c["cells"],
        "failed_cells": c["failed_cells"],
        "failed_uncertain_only": c["failed_uncertain_only"],
        "failed_uncertain_and_reject": c["failed_uncertain_and_reject"],
        "failed_reject_only": c["failed_reject_only"],
        "failed_no_block": c["failed_no_block"],
        "recoverable_cells_upper_bound": recover_ub,
        "recoverable_pp_upper_bound": round(100.0 * recover_ub / max(c["cells"], 1), 2),
        "uncertain_events_total": c["uncertain_events"],
        "reject_events_total": c["reject_events"],
        "cells_with_uncertain": c["cells_with_uncertain"],
        "passed_cells_with_uncertain": c["passed_cells_with_uncertain"],
        "uncertain_events_per_cell": round(c["uncertain_events"] / max(c["cells"], 1), 2),
    }


def main() -> None:
    models = sys.argv[1:] or ["qwen3.7-plus", "glm-5.3-flash"]
    out = {}
    if os.path.exists(OUT):
        try:
            out = json.load(open(OUT, encoding="utf-8"))
        except Exception:
            out = {}
    for m in models:
        r = analyse(m)
        out[m] = r
        print(f"== {m}: cells {r['cells']} | failed {r['failed_cells']} = uncertain-only {r['failed_uncertain_only']} "
              f"+ uncertain&reject {r['failed_uncertain_and_reject']} + reject-only {r['failed_reject_only']} "
              f"+ no-block {r['failed_no_block']}")
        print(f"   recoverable upper bound {r['recoverable_cells_upper_bound']}/{r['cells']} = {r['recoverable_pp_upper_bound']} pp | "
              f"uncertain events {r['uncertain_events_total']} over {r['cells_with_uncertain']} cells "
              f"({r['uncertain_events_per_cell']}/cell), in passed cells {r['passed_cells_with_uncertain']} cells")
    json.dump(out, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("saved", OUT)


if __name__ == "__main__":
    main()
