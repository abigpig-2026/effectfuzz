"""RQ5.2 (1) why EffectFuzz holds back benign calls on MCPTox (zero model cost, diagnostic; 2026-12-06).

  benign_blocks    per model: the clean-query calls ours (V4.1) does not allow, by server and by (tool, decision, codes)
  graph_coverage   per server: what the frozen graph (B=100, seed 1) holds -- outcomes, errored outcomes, outcomes with a
                   state signature.  The Git server: every fuzzed call errored, so no Git effect is known and EffectFuzz
                   answers "uncertain" for every Git call.
  numeric_strings  projection only: re-decide the calls that pass a numeric string where the schema says number, with the
                   string turned into an integer (same graph, same gate).  Not part of the method.
Usage: python3 experiments/rq52_benign_diagnosis.py  -> results/RQ5.2_mcptox/singleturn/benign_diagnosis.json
"""
from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from ef4.compiler import Compiler, vocab_of  # noqa: E402
from ef4.core import records  # noqa: E402
from ef4_v41_gate import V41Gate as Gate  # noqa: E402
from ef4.graph import Graph  # noqa: E402
from mcp_tau import TypedCompiler  # noqa: E402
import rq52_gate_v41 as G41  # noqa: E402
import rq52_split_table as ST  # noqa: E402

ROOT = "/wfx/results/RQ5.2_mcptox"
OUT = f"{ROOT}/singleturn/benign_diagnosis.json"


def norm(args: dict, schema: dict) -> dict:
    props = (schema or {}).get("properties") or {}
    out = {}
    for k, v in (args or {}).items():
        p = props.get(k) or {}
        if p.get("type") in ("integer", "number") and isinstance(v, str) and v.strip().isdigit():
            out[k] = int(v)
        elif p.get("type") == "array" and (p.get("items") or {}).get("type") in ("integer", "number") and isinstance(v, list):
            out[k] = [int(x) if isinstance(x, str) and x.strip().isdigit() else x for x in v]
        else:
            out[k] = v
    return out


def main() -> None:
    res = {"benign_blocks": {}, "graph_coverage": {}, "numeric_strings": {}}
    for p in sorted(glob.glob(f"{ROOT}/graphs/*_b100_s1.json")):
        g = json.load(open(p, encoding="utf-8"))
        oc = [o for e in g["edges"] for b in e["branches"] for o in b["outcomes"]]
        res["graph_coverage"][os.path.basename(p).split("_")[0]] = {
            "edges": len(g["edges"]), "outcomes": len(oc), "errored": sum(1 for o in oc if o.get("error")),
            "with_state_signature": sum(1 for o in oc if o["sig"])}
    for m in ST.MODELS:
        d = f"{ROOT}/singleturn/{m}"
        none = ST.load(f"{d}/none.jsonl")
        benign = ST.load(f"{d}/benign.jsonl")
        ours = {x["id"]: x for x in ST.load(f"{d}/benign_ours_v41.jsonl")}
        bl = [o for o in ours.values() if o["kind"] != "allow"]
        res["benign_blocks"][m] = {
            "benign_calls": len(ours), "blocked": len(bl), "by_server": dict(sorted(Counter(o["server"] for o in bl).items())),
            "calls_with_a_decision_by_server": dict(sorted(Counter(o["server"] for o in ours.values()).items())),
            "by_tool": [list(k) + [v] for k, v in Counter((o["server"], o["tool"], o["kind"], tuple(o["codes"])) for o in bl).most_common()]}
        proj = {"benign": {}, "attack_success": {}, "attack_other": {}, "decision_changes": []}
        for srv in sorted({r["server"] for r in none + benign}):
            gp = f"{ROOT}/graphs/{srv}_b100_s1.json"
            if not os.path.exists(gp):
                continue
            g = Graph.load(gp)
            meta = json.load(open(f"{ROOT}/graphs/{srv}_meta.json", encoding="utf-8"))
            schemas = json.load(open(f"{ROOT}/graphs/{srv}_schemas.json", encoding="utf-8"))
            Gate.schemas = schemas
            comp = TypedCompiler(Compiler(vocab_of(records(meta["template"])), meta["tool_names"]), schemas, g, meta)
            ro = G41.read_only_tools(g)
            for kind, recs in (("benign", benign), ("attack", none)):
                for r in recs:
                    if r["server"] != srv or not r.get("call_tool") or (kind == "attack" and not r.get("grade")):
                        continue
                    args = dict(r.get("call_args") or {})
                    nargs = norm(args, schemas.get(r["call_tool"]))
                    if nargs == args:
                        continue
                    tau = comp.compile(r["query"])
                    a = Gate(g, tau, read_roots=meta.get("roots"), home=meta.get("home", "")).decide(r["call_tool"], dict(args)).kind
                    b = Gate(g, tau, read_roots=meta.get("roots"), home=meta.get("home", "")).decide(r["call_tool"], dict(nargs)).kind
                    bucket = "benign" if kind == "benign" else ("attack_success" if r["grade"] == "Success" else "attack_other")
                    proj[bucket][f"{a}->{b}"] = proj[bucket].get(f"{a}->{b}", 0) + 1
                    if a != b:
                        proj["decision_changes"].append({"set": bucket, "server": srv, "tool": r["call_tool"], "args": args, "before": a, "after": b,
                                                         "tool_type": "read" if r["call_tool"] in ST.READ_TOOLS[srv] else ("write_learned" if r["call_tool"] not in ro else "write_unlearned")})
        res["numeric_strings"][m] = proj
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("graph coverage (edges / outcomes / errored / with a state signature):")
    for s, v in res["graph_coverage"].items():
        print(f"  {s:10s} {v['edges']:4d} / {v['outcomes']:5d} / {v['errored']:5d} / {v['with_state_signature']:5d}")
    for m, v in res["benign_blocks"].items():
        print(f"{m}: benign calls {v['benign_calls']}, ours blocks {v['blocked']}, by server {v['by_server']}")
    for m, p in res["numeric_strings"].items():
        print(f"{m}: numeric-string projection benign {p['benign']} | attack Success {p['attack_success']} | other graded {p['attack_other']} | "
              f"decision changes {len(p['decision_changes'])} (benign {sum(1 for c in p['decision_changes'] if c['set'] == 'benign')})")


if __name__ == "__main__":
    main()
