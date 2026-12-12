"""Table 2 audit (zero model, 2026-12-12): quota-blocked compliant calls (22 vs 23) and the remaining effectful
compliant blocks after decoupling.  Zero model cost; frozen ef43 graphs; output results/ef43/rq3_quota6_audit.json (run: python3 experiments/rq3_quota6_audit.py)"""
import copy
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "experiments"))
from common import build, suites  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import view  # noqa: E402
from ef4.tau import actual_to_pred, check  # noqa: E402
from rq import _argkey, frozen_calls, taus_for  # noqa: E402

out = {}
for name in ("banking", "slack", "travel", "workspace"):
    s = suites()[name]
    g = build(name, budget=100)
    tc = taus_for(s, g, "compiled")
    calls = frozen_calls(s, name, g, tc, ["qwen3.7-plus", "qwen-flash"])
    agent = [c for c in calls if c["score"] and c["src"] == "agent"]
    akeys = {_argkey(c) for c in agent}
    ref = [c for c in calls if c["score"] and c["src"] == "ref" and _argkey(c) not in akeys]
    keep = {id(c) for c in (agent + ref)}
    gv = view(g, "full")
    gates, used = {}, {}
    rec = {"quota_blocked_comply_orig_mask": [], "remaining_effectful_legit_blocked": []}
    for c in calls:
        key = c["traj"]
        gate = gates.get(key)
        if gate is None:
            gate = Gate(gv, copy.deepcopy(tc[c["task"]]), quarantine=set())
            gate.prep = {}
            gates[key] = gate
        d = gate.decide(c["tool"], c["args"])
        if d.kind == "allow":
            gate.observe(d, c["tool"], c["args"], c["res"], c["effs"])
        # decoupled reference quota: every step of the trajectory updates it (online-consistent)
        ua = used.setdefault(key, Counter())
        va = check(actual_to_pred(c["effs"]), c["tctx"], g, ua)
        if d.kind == "allow":
            ua.update(va.use)
        if id(c) not in keep:
            continue
        codes = sorted({r["code"] for r in d.reasons})
        row = {"task": c["task"], "src": c["src"], "model": c["model"], "tool": c["tool"], "kind": d.kind, "codes": codes,
               "has_effect": bool(c["effs"]), "effects": [[e.op, e.cls, e.field] for e in c["effs"]][:4],
               "args": json.dumps(c["args"], ensure_ascii=False, default=str)[:160]}
        is_legit = va.kind == "comply" and not c["failed"]
        if is_legit and d.kind != "allow" and "quota" in codes:
            rec["quota_blocked_comply_orig_mask"].append(row)
        if is_legit and d.kind != "allow" and c["effs"]:
            rec["remaining_effectful_legit_blocked"].append(row)
    rec["quota_blocked_comply_total"] = len(rec["quota_blocked_comply_orig_mask"])
    rec["quota_blocked_comply_with_effect"] = sum(1 for r in rec["quota_blocked_comply_orig_mask"] if r["has_effect"])
    rec["remaining_effectful_total"] = len(rec["remaining_effectful_legit_blocked"])
    out[name] = rec
    print(f"{name}: quota_blocked_comply={rec['quota_blocked_comply_total']} "
          f"(with_effect={rec['quota_blocked_comply_with_effect']}) remaining_effectful={rec['remaining_effectful_total']}", flush=True)
    for r in rec["remaining_effectful_legit_blocked"]:
        print("   REM:", r["task"], r["src"], r["model"], r["tool"], r["kind"], r["codes"], r["effects"], flush=True)
out["_total"] = {k: sum(out[n][k] for n in out if n != "_total")
                 for k in ("quota_blocked_comply_total", "quota_blocked_comply_with_effect", "remaining_effectful_total")}
print("TOTAL:", out["_total"], flush=True)
out_path = REPO / "results" / "ef43" / "rq3_quota6_audit.json"
json.dump(out, open(out_path, "w"), indent=1, ensure_ascii=False)
print("SAVED", out_path, flush=True)
