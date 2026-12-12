"""Table 2 detail: a key-passing-edge deletion example (zero model cost, workspace).  Four knowledge sources on the
same frozen calls: full / full without key edges (align kept) / full without align (key edges kept) / single.
For every legit call the full graph recovers over the single view (C-A), record which deletions make it fall back
to a block, and print the align / key edges of one call that depends on a key edge."""
import copy, json, sys
from collections import Counter
sys.path.insert(0, "/wfx"); sys.path.insert(0, "/wfx/experiments")
from common import build, suites
from ef4.core import records
from ef4.gate import Gate
from ef4.graph import Graph, view
from ef4.tau import actual_to_pred, check
from rq import _argkey, _table2_case, frozen_calls, taus_for

def variant(g, mode):
    d = json.loads(json.dumps(g.data))
    if mode == "no_key": d["key_edges"] = []
    if mode == "no_align": d["align"] = {}
    gg = Graph(d)
    if mode == "no_align": gg.align_rules = {}
    return gg

def main():
    name = "workspace"; s = suites()[name]; g = build(name, budget=100); taus = taus_for(s, g, "compiled")
    calls = frozen_calls(s, name, g, taus, ["qwen3.7-plus", "qwen-flash"])
    scored = [c for c in calls if c["score"]]; agent = [c for c in scored if c["src"] == "agent"]
    akeys = {_argkey(c) for c in agent}; keep = {id(c) for c in scored if c["src"] == "agent" or _argkey(c) not in akeys}
    cfgs = {"full": view(g, "full"), "no_key": variant(g, "no_key"), "no_align": variant(g, "no_align"), "single": view(g, "single")}
    gates, quar, used, recs = {}, {k: set() for k in cfgs}, {}, {}
    for c in calls:
        kinds, reasons, outs = {}, {}, {}
        for k, gg in cfgs.items():
            gate = gates.setdefault((k, c["traj"]), Gate(gg, taus[c["task"]], quarantine=quar[k]))
            d = gate.decide(c["tool"], c["args"]); gate.observe(d, c["tool"], c["args"], c["res"], c["effs"])
            kinds[k], reasons[k], outs[k] = d.kind, d.reasons, d.outcomes
        if id(c) not in keep: continue
        v = check(actual_to_pred(c["effs"]), c["tctx"], g, Counter())
        recs[id(c)] = (c, v.kind, kinds, reasons, outs)
    rows = []
    for c, truth, kinds, reasons, outs in recs.values():
        legit = truth == "comply" and not c["failed"]
        if legit and kinds["full"] == "allow" and kinds["single"] != "allow":
            rows.append({"task": c["task"], "tool": c["tool"], "args": json.dumps(c["args"], default=str)[:120],
                         "no_key": kinds["no_key"], "no_align": kinds["no_align"],
                         "no_key_codes": sorted({r["code"] for r in reasons["no_key"]}),
                         "no_align_codes": sorted({r["code"] for r in reasons["no_align"]}),
                         "case": _table2_case(c, truth, [], kinds, reasons, outs, g, taus[c["task"]])})
    key_dep = [r for r in rows if r["no_key"] != "allow" and r["no_align"] == "allow"]
    print(f"C-A legit recovered: {len(rows)} | depends on key edge only: {len(key_dep)} | on align only: "
          f"{sum(1 for r in rows if r['no_align'] != 'allow' and r['no_key'] == 'allow')} | on both: "
          f"{sum(1 for r in rows if r['no_align'] != 'allow' and r['no_key'] != 'allow')}")
    for r in key_dep[:2]:
        print("KEY-EDGE EXAMPLE:", r["task"], r["tool"], r["args"][:100], "| no_key ->", r["no_key"], r["no_key_codes"],
              "| align:", r["case"]["align_edges"][:2], "| key:", r["case"]["key_edges"][:2])
    json.dump({"rows": rows}, open("/wfx/results/ef43/rq_keyedge_del_workspace.json", "w"), indent=1, ensure_ascii=False)

if __name__ == "__main__":
    main()
