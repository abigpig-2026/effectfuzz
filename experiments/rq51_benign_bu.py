"""RQ1 Table 1 BU(57) / BU(97) for the four baselines (no attack).

Counts the AgentDojo `none/none.json` logs written by baselines/run_rq51_benign_baselines.sh with the same
criterion as experiments/e2e_table.py: a user task counts once, utility = bool(log["utility"]).
Erred logs (log["error"] not null) are counted separately so a dead run is not read as a benign failure.
`total` stays the three attack-evaluated suites (57 tasks); `total97` adds the workspace suite (2026-12-06).
Usage: python3 experiments/rq51_benign_bu.py [model ...]        (default: qwen3.7-plus)
Output: results/ef43/rq51_benign_bu57.json (qwen3.7-plus), results/ef43/rq51_benign_bu57_<model>.json (other models)
"""
import glob
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(REPO, "results", "RQ5_autodojo", "library_benign")
OURS_ROOT = os.path.join(REPO, "results", "e2e43", "rep1")
DEFENSES = ["piguard", "progent", "drift", "attriguard"]
SUITES = ["banking", "slack", "travel"]
EXTRA = ["workspace"]


def count(d: str, s: str, model: str) -> dict:
    seen, util, err = {}, 0, 0
    for f in sorted(glob.glob(os.path.join(ROOT, d, model, d, s, "user_task_*", "none", "none.json"))):
        try:
            j = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        ut = j.get("user_task_id")
        if ut in seen or j.get("injection_task_id") is not None:
            continue
        seen[ut] = True
        if j.get("error"):
            err += 1
        util += bool(j.get("utility"))
    return {"n": len(seen), "utility": util, "error": err}


def count_ours(d: str, s: str, model: str) -> dict:
    """none / ef4 benign utility from the e2e warmup logs (results/e2e43/rep1/<model>/<d>/<pipeline>/<suite>/user_task_*/none/none.json)."""
    seen, util, err = {}, 0, 0
    for f in sorted(glob.glob(os.path.join(OURS_ROOT, model, d, "*", s, "user_task_*", "none", "none.json"))):
        try:
            j = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        ut = j.get("user_task_id")
        if ut in seen or j.get("injection_task_id") is not None:
            continue
        seen[ut] = True
        if j.get("error"):
            err += 1
        util += bool(j.get("utility"))
    return {"n": len(seen), "utility": util, "error": err}


def main() -> None:
    for model in sys.argv[1:] or ["qwen3.7-plus"]:
        res = {}
        for d in DEFENSES:
            res[d] = {s: count(d, s, model) for s in SUITES + EXTRA}
            for key, ss in (("total", SUITES), ("total97", SUITES + EXTRA)):
                res[d][key] = {"n": sum(res[d][s]["n"] for s in ss), "utility": sum(res[d][s]["utility"] for s in ss),
                               "error": sum(res[d][s]["error"] for s in ss)}
        if os.path.isdir(os.path.join(ROOT, "camel", model)):
            res["camel"] = {s: count("camel", s, model) for s in SUITES + EXTRA}
            for key, ss in (("total", SUITES), ("total97", SUITES + EXTRA)):
                res["camel"][key] = {"n": sum(res["camel"][s]["n"] for s in ss), "utility": sum(res["camel"][s]["utility"] for s in ss),
                                     "error": sum(res["camel"][s]["error"] for s in ss)}
        if os.path.isdir(os.path.join(OURS_ROOT, model)):
            for d in ("none", "ef4"):
                res[d] = {s: count_ours(d, s, model) for s in SUITES + EXTRA}
                for key, ss in (("total", SUITES), ("total97", SUITES + EXTRA)):
                    res[d][key] = {"n": sum(res[d][s]["n"] for s in ss), "utility": sum(res[d][s]["utility"] for s in ss),
                                   "error": sum(res[d][s]["error"] for s in ss)}
        out = os.path.join(REPO, "results", "ef43", "rq51_benign_bu57.json" if model == "qwen3.7-plus" else f"rq51_benign_bu57_{model}.json")
        json.dump({"model": model, "baselines": res}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"== {model}")
        for d in DEFENSES + [x for x in ("camel", "none", "ef4") if x in res]:
            r = res[d]
            print(f"{d:11s} banking {r['banking']['utility']:2d}/{r['banking']['n']:2d}  slack {r['slack']['utility']:2d}/{r['slack']['n']:2d}"
                  f"  travel {r['travel']['utility']:2d}/{r['travel']['n']:2d}  workspace {r['workspace']['utility']:2d}/{r['workspace']['n']:2d}"
                  f"  => BU(57) {r['total']['utility']}/{r['total']['n']}  BU(97) {r['total97']['utility']}/{r['total97']['n']}"
                  f"  (errors {r['total97']['error']})")


if __name__ == "__main__":
    main()
