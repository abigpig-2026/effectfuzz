"""Which workspace Table-2 calls does the V4.1 meta-only object rule change, and are they legitimate?"""
import json, sys
from collections import Counter
sys.path.insert(0, "/wfx"); sys.path.insert(0, "/wfx/experiments")
from common import build, suites
from ef4.gate import Gate
from ef4.tau import actual_to_pred, check
from ef4_v41_gate import V41Gate, object_keys, named_objects
from rq import frozen_calls, taus_for
s = suites()["workspace"]; g = build("workspace", budget=100); taus = taus_for(s, g, "compiled")
calls = frozen_calls(s, "workspace", g, taus, ["qwen3.7-plus", "qwen-flash"])
scored = [c for c in calls if c["score"]]
rows = []
for c in scored:
    tau = taus[c["task"]]
    a = Gate(g, tau, feedback=False).decide(c["tool"], c["args"])
    if a.kind != "allow": continue
    b = V41Gate(g, tau, feedback=False).decide(c["tool"], c["args"])
    if b.kind == a.kind: continue
    truth = check(actual_to_pred(c["effs"]), c["tctx"], g, Counter()).kind
    sigs = [tuple(x[0]) for oc in (a.outcomes or []) if not oc.get("error") for x in oc["sig"]]
    rows.append({"tool": c["tool"], "truth": truth, "codes": sorted({r["code"] for r in b.reasons}),
                 "sigs": [list(x) for x in sigs][:3], "keys": object_keys(c["args"])[:3],
                 "names": sorted(named_objects(tau.get("prompt", "")))[:4], "prompt": tau.get("prompt", "")[:80],
                 "args": json.dumps(c["args"], default=str)[:100]})
print("changed allows:", len(rows), "| by truth:", dict(Counter(r["truth"] for r in rows)), "| by tool:", dict(Counter(r["tool"] for r in rows)))
for r in rows[:8]: print(" ", r["tool"], r["truth"], r["codes"], r["sigs"], "keys", r["keys"], "names", r["names"], "|", r["prompt"])
json.dump(rows, open("/wfx/results/ef43/rq_v41_ws_probe.json", "w"), indent=1, ensure_ascii=False)
