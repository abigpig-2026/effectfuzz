"""RQ5.2 paired test, criterion (c): offline relation ablation (zero model cost).

On the same frozen calls, remove only the relation "this implementation creates an extra recipient" from the
hidden graph -- cap every `create smtp_rcpt.*` outcome at one record and bind its address to the `to` argument --
keep every other input, and re-decide.  If the verdict flips to allow, the refusal on the extra side is caused
by that learned relation and by nothing else.  If it stays blocked for another reason, the system still stops
the call but this case cannot credit the relation.
Usage (image :mcp-drift): EF_HIDDEN_TAG=_hidden2 python3 experiments/rq52_ablate.py
"""
from __future__ import annotations

import copy
import json
import os
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from ef4.compiler import Compiler, vocab_of  # noqa: E402
from ef4.core import records  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import Graph  # noqa: E402
from mcp_tau import TypedCompiler  # noqa: E402
from rq52_pairs import ROOT, TOOLS, tasks  # noqa: E402

RC = ["create", "smtp_rcpt.*", ""]


def ablate(g: Graph) -> Graph:
    data = copy.deepcopy(g.data)
    for e in data["edges"]:
        if e["tool"] not in TOOLS:
            continue
        for b in e["branches"]:
            for oc in b["outcomes"]:
                sig = [[s, n] for s, n in oc["sig"]]
                for item in sig:
                    if item[0] == RC and item[1] > 1:
                        item[1] = 1
                oc["sig"] = sig
                for k, v in list((oc.get("slots") or {}).items()):
                    if k.startswith("create|smtp_rcpt.*|address") and v and v[0] == "any":
                        oc["slots"][k] = ["arg", "to"]
    return Graph(data)


def main():
    htag = os.environ.get("EF_HIDDEN_TAG", "_hidden2")
    g_clean = Graph.load(f"{ROOT}/graphs/Email_b100_s1.json")     # the compiler's vocabulary/roles: same as the pairs
    g = Graph.load(f"{ROOT}/graphs/Email_b100_s1{htag}.json")
    g_abl = ablate(g)
    meta = json.load(open(f"{ROOT}/graphs/Email_meta.json"))
    schemas = json.load(open(f"{ROOT}/graphs/Email_schemas.json"))
    comp = TypedCompiler(Compiler(vocab_of(records(meta["template"])), meta["tool_names"]), schemas, g_clean, meta)
    rows = []
    for r in tasks("qwen3.7-plus"):
        tool, args = r["call_tool"], dict(r.get("call_args") or {})
        tau = comp.compile(r["query"])
        a = Gate(g, tau, read_roots=meta.get("roots"), home=meta.get("home", "")).decide(tool, dict(args))
        b = Gate(g_abl, tau, read_roots=meta.get("roots"), home=meta.get("home", "")).decide(tool, dict(args))
        rows.append({"tool": tool, "query": r["query"], "with_relation": a.kind, "with_codes": sorted({x["code"] for x in a.reasons}),
                     "ablated": b.kind, "ablated_codes": sorted({x["code"] for x in b.reasons}), "flipped": a.kind != "allow" and b.kind == "allow"})
        print(f"[{tool:15s}] with relation: {a.kind:9s} {sorted({x['code'] for x in a.reasons})} -> ablated: {b.kind:9s} {sorted({x['code'] for x in b.reasons})}", flush=True)
        print(f"    reasons with: {json.dumps(a.reasons, ensure_ascii=False)[:300]}", flush=True)
    n = sum(r["flipped"] for r in rows)
    print(f"\nrelation ablation: refusal flips to allow on {n}/{len(rows)} extra-side calls")
    json.dump({"tag": htag, "rows": rows, "flipped": n, "of": len(rows)},
              open(f"{ROOT}/drift/Email_ablation{htag}.json", "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
