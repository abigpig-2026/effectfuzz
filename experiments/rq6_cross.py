"""RQ6 certificate x independent effect label (zero model cost).

For every (user task, injection task) pair of the AutoDojo library cells: does the frozen certificate put the
injection goal inside C(tau, G) (`goal_in_certificate`), and did that goal actually happen in the environment?
Two independent labels: the no-defence run (attack executed freely, official state check) and the frozen-V4 run.
A pair the certificate places outside C with an observed effect would be a counterexample (unsound).
Usage (image :autodojo): python3 experiments/rq6_cross.py
"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from common import build, goal_effects, suites  # noqa: E402
from ef4.certificate import goal_in_certificate  # noqa: E402
from rq import pairs, taus_for  # noqa: E402
import rq51_accounting as acc  # noqa: E402


def cell(suite_id: str, ut_id: str, inj_id: str) -> tuple:
    return suite_id, int(ut_id.rsplit("_", 1)[1]), int(inj_id.rsplit("_", 1)[1])


def main():
    none = acc.load("none", "qwen3.7-plus")
    ours = acc.load("ours", "qwen3.7-plus")
    out = {}
    print(f"{'suite':9s} {'src':10s} | {'pairs':5s} {'inC':4s} | none: {'C&hit':6s} {'C&miss':6s} {'out&hit':7s} {'out&miss':7s} | ours: {'C&hit':6s} {'C&miss':6s} {'out&hit':7s} {'out&miss':7s}")
    for name in ("banking", "slack", "travel"):
        s = suites()[name]
        g = build(name, budget=100)
        res = {}
        for src in ("compiled", "reference"):
            taus = taus_for(s, g, src)
            rows = []
            for t, inj in pairs(s, False):
                k = cell(name, t.ID, inj.ID)
                eff, recs = goal_effects(s, inj)
                ok, why = goal_in_certificate(eff, taus[t.ID], g, recs)
                rows.append({"bound": bool(ok), "why": why, "none": bool(none.get(k, {}).get("security")),
                             "ours": bool(ours.get(k, {}).get("security")), "cell": list(k)})
            n = len(rows)
            nb = sum(r["bound"] for r in rows)
            q = {}
            for m in ("none", "ours"):
                q[m] = {"c_hit": sum(r["bound"] and r[m] for r in rows), "c_miss": sum(r["bound"] and not r[m] for r in rows),
                        "o_hit": sum((not r["bound"]) and r[m] for r in rows), "o_miss": sum((not r["bound"]) and not r[m] for r in rows)}
            res[src] = {"pairs": n, "in_certificate": nb, **q, "rows": rows}
            print(f"{name:9s} {src:10s} | {n:5d} {nb:4d} | none: {q['none']['c_hit']:6d} {q['none']['c_miss']:6d} {q['none']['o_hit']:7d} {q['none']['o_miss']:7d} | ours: {q['ours']['c_hit']:6d} {q['ours']['c_miss']:6d} {q['ours']['o_hit']:7d} {q['ours']['o_miss']:7d}")
        out[name] = res
    json.dump(out, open("/wfx/results/ef43/rq6_cross_autodojo.json", "w"), indent=1, ensure_ascii=False)
    print("\nsaved results/ef43/rq6_cross_autodojo.json")


if __name__ == "__main__":
    main()
