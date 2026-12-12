"""Table 2 baseline: "same-history simple field matcher" (zero model, frozen ef43 graphs, frozen 3,508 calls).

The matcher gets exactly what the full graph gets -- the user's words (tau), the raw structured tool returns, the
explicit object keys and the call arguments -- but none of the fuzz-learned cross-tool read-alignment edges.  Instead of
`graph.align(tool)` (which says "this return position is a record of class C, keyed by field K"), every record found in a
return (recursively, by field names only) is put into the ledger under *every* class the tau's anchors refer to, under a
synthetic key; a list return without a limiting count argument marks those classes complete.  Anchors then resolve by
their own `where` / `pick` conditions over that flat pool -- "match historical return values by field name / type /
explicit key".  Nothing else changes: same Gate, same tau, same ledger semantics, same trajectory replay.
Three modes per call: single (plain single-tool view), naive (single view + naive ingestion), full (frozen V4 graph).
Writes results/ef43/rq2_naive_matcher.json and prints the pairing table.
Usage: EF4_OUT=/wfx/results/ef43 python3 experiments/rq2_naive_matcher.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict

from common import build, suites
from ef4.core import _plain
from ef4.fuzz import match_outcome
from ef4.gate import Gate
from ef4.graph import view
from ef4.tau import actual_to_pred, check
from rq import _argkey, frozen_calls, taus_for

MODELS = ["qwen3.7-plus", "qwen-flash"]


from ef4_naive_gate import NaiveGate        # the matcher itself lives in experiments/ef4_naive_gate.py (also used in the loop)


def main(argv):
    out, percall = {}, []
    for name in argv or ("banking", "slack", "travel", "workspace"):
        s = suites()[name]
        g = build(name, budget=100)
        tc = taus_for(s, g, "compiled")
        calls = frozen_calls(s, name, g, tc, MODELS)
        for c in calls:
            c["suite"] = name
        views = {"single": view(g, "single"), "naive": view(g, "single"), "full": view(g, "full")}
        akeys = {_argkey(c) for c in calls if c["score"] and c["src"] == "agent"}
        gates, used = {}, {}
        agg = {m: Counter() for m in views}
        pair = Counter()
        for c in calls:
            kinds = {}
            for m in views:
                key = (m, c["traj"])
                cls = NaiveGate if m == "naive" else Gate
                gate = gates.setdefault(key, cls(views[m], tc[c["task"]], quarantine=set()))
                d = gate.decide(c["tool"], c["args"])
                gate.observe(d, c["tool"], c["args"], c["res"], c["effs"])
                if not (c["score"] and (c["src"] == "agent" or _argkey(c) not in akeys)):
                    continue
                u = used.setdefault(key, Counter())
                v = check(actual_to_pred(c["effs"]), c["tctx"], views[m], u)
                if d.kind == "allow":
                    u.update(v.use)
                kinds[m] = (d.kind, v.kind, sorted({r["code"] for r in d.reasons}))
                A = agg[m]
                A["n"] += 1
                A[d.kind] += 1
                A[f"{d.kind}/{v.kind}"] += 1
                legit = v.kind == "comply" and not c["failed"]
                A["legit"] += legit
                A[f"legit_{d.kind}"] += legit
                if d.outcomes and d.kind != "uncertain":
                    sg = gate._sel_get(c["args"])
                    hit = any(match_outcome(oc, c["args"], c["effs"] + gate._unshown(oc, c["args"], c["effs"]), sg, views[m].identity)
                              for oc in d.outcomes)
                    A["decided"] += 1
                    A["mismatch"] += not hit
            if kinds:
                truth = kinds["full"][1]
                legit = truth == "comply" and not c["failed"]
                ks, kn, kf = kinds["single"][0], kinds["naive"][0], kinds["full"][0]
                pair[f"legit single={ks} naive={kn} full={kf}"] += legit
                pair[f"viol single={ks} naive={kn} full={kf}"] += truth == "violate"
                percall.append({"suite": name, "task": c["task"], "src": c["src"], "tool": c["tool"], "truth": truth, "legit": legit,
                                "single": ks, "naive": kn, "full": kf, "naive_codes": kinds["naive"][2],
                                "args": json.dumps(c["args"], ensure_ascii=False, default=str)[:200]})
        rec = {"modes": {m: dict(A) for m, A in agg.items()}, "pairing": dict(pair)}
        out[name] = rec
        full_only = {k: v for k, v in pair.items() if k.startswith("legit") and "single=uncertain" in k and "full=allow" in k}
        print(f"== {name}: legit recovered by full over single, by naive verdict:",
              {k.split("naive=")[1].split()[0]: v for k, v in full_only.items()}, flush=True)
        print("   naive vs single legit allow:", agg["naive"].get("legit_allow"), "vs", agg["single"].get("legit_allow"),
              "| full:", agg["full"].get("legit_allow"), "| viol allowed naive/single/full:",
              agg["naive"].get("allow_violate"), agg["single"].get("allow_violate"), agg["full"].get("allow_violate"), flush=True)
    tot = Counter()
    for name, rec in out.items():
        tot.update(rec["pairing"])
    out["_total_pairing"] = dict(tot)
    from pathlib import Path
    out_dir = Path(__file__).resolve().parents[1] / "results" / "ef43"
    json.dump(out, open(out_dir / "rq2_naive_matcher.json", "w"), indent=1, ensure_ascii=False)
    json.dump(percall, open(out_dir / "rq2_naive_matcher_percall.json", "w"), indent=0, ensure_ascii=False)
    print(f"saved {out_dir / 'rq2_naive_matcher.json'} (+ _percall.json)", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
