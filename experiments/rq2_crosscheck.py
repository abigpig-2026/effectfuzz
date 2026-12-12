"""Table 2 cross-check (zero model): a per-call dump of the frozen 3,508 calls under the full graph + compiled tau on the
frozen ef43 graphs, with the observed-effect count of every call, so that
  (a) the truth x decision cross-table (comply / violate / uncertain x allow / reject / uncertain) can be exported with
      read-only (no observed effect) calls singled out,
  (b) "allowed calls whose real effects were fully checkable" gets an exact denominator (allowed calls with >= 1 observed
      effect), and
  (c) any per-suite "allow difference" between rq3_table2.json and rq_tau_audit.json can be traced call by call
      (both are reproduced by this same pass; the join key is suite + trajectory + ordinal).
Same pass as rq.table2_decide (mode "full", "all" set = agent calls + reference calls not already among the agent calls).
Writes results/ef43/rq2_crosscheck.json.  Usage: EF4_OUT=/wfx/results/ef43 python3 experiments/rq2_crosscheck.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict

from common import build, suites
from ef4.fuzz import match_outcome
from ef4.gate import Gate
from ef4.graph import view
from ef4.tau import actual_to_pred, check
from rq import _argkey, frozen_calls, taus_for

MODELS = ["qwen3.7-plus", "qwen-flash"]


def main(argv):
    out, percall = {}, []
    for name in argv or ("banking", "slack", "travel", "workspace"):
        s = suites()[name]
        g = build(name, budget=100)
        tc = taus_for(s, g, "compiled")
        calls = frozen_calls(s, name, g, tc, MODELS)
        for c in calls:
            c["suite"] = name
        full = view(g, "full")
        akeys = {_argkey(c) for c in calls if c["score"] and c["src"] == "agent"}
        gates, used, ordinal = {}, {}, Counter()
        agg = Counter()
        for c in calls:
            key = c["traj"]
            gate = gates.setdefault(key, Gate(full, tc[c["task"]], quarantine=set()))
            d = gate.decide(c["tool"], c["args"])
            gate.observe(d, c["tool"], c["args"], c["res"], c["effs"])
            ordinal[key] += 1
            if not (c["score"] and (c["src"] == "agent" or _argkey(c) not in akeys)):
                continue
            u = used.setdefault(key, Counter())
            v = check(actual_to_pred(c["effs"]), c["tctx"], full, u)
            if d.kind == "allow":
                u.update(v.use)
            decided = mismatch = None
            if d.outcomes and d.kind != "uncertain":
                sg = gate._sel_get(c["args"])
                hit = any(match_outcome(oc, c["args"], c["effs"] + gate._unshown(oc, c["args"], c["effs"]), sg, full.identity)
                          for oc in d.outcomes)
                decided, mismatch = True, not hit
            n_eff = len(c["effs"])
            percall.append({"suite": name, "traj": str(key)[:80], "ord": ordinal[key], "src": c["src"], "task": c["task"],
                            "tool": c["tool"], "truth": v.kind, "legit": v.kind == "comply" and not c["failed"],
                            "kind": d.kind, "codes": sorted({r["code"] for r in d.reasons}), "n_eff": n_eff,
                            "egress": int(c["egress"]), "failed": bool(c["failed"]), "decided": decided, "mismatch": mismatch})
            agg[f"{d.kind}/{v.kind}"] += 1
            agg[f"allow_eff{'>=1' if n_eff else '0'}"] += d.kind == "allow"
            agg["allow"] += d.kind == "allow"
            agg["n"] += 1
        out[name] = dict(agg)
        print(name, dict(agg), flush=True)
    # pooled cross-table and the checkable denominator
    rows = percall
    def xt(rs):
        t = Counter((r["truth"], r["kind"]) for r in rs)
        return {f"{a}/{b}": t[(a, b)] for a in ("comply", "violate", "uncertain") for b in ("allow", "reject", "uncertain")}
    summary = {"per_suite": out,
               "cross": {s: xt([r for r in rows if r["suite"] == s]) for s in out},
               "cross_total": xt(rows),
               "allowed_with_effects": sum(1 for r in rows if r["kind"] == "allow" and r["n_eff"] > 0),
               "allowed_no_effect": sum(1 for r in rows if r["kind"] == "allow" and r["n_eff"] == 0),
               "allowed_total": sum(1 for r in rows if r["kind"] == "allow"),
               "allowed_no_effect_by_suite": dict(Counter(r["suite"] for r in rows if r["kind"] == "allow" and r["n_eff"] == 0)),
               "allowed_uncertain_truth_by_suite": dict(Counter(r["suite"] for r in rows if r["kind"] == "allow" and r["truth"] == "uncertain")),
               "allowed_with_effects_missed_check": "see rq3_table2.json allowed_missed_effects (full column)"}
    print("cross_total", summary["cross_total"], flush=True)
    print("allowed", summary["allowed_total"], "| with effects", summary["allowed_with_effects"], "| no effect", summary["allowed_no_effect"],
          summary["allowed_no_effect_by_suite"], flush=True)
    from pathlib import Path
    out_path = Path(__file__).resolve().parents[1] / "results" / "ef43" / "rq2_crosscheck.json"
    json.dump({"summary": summary, "percall": rows}, open(out_path, "w"), indent=0, ensure_ascii=False)
    print(f"saved {out_path}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
