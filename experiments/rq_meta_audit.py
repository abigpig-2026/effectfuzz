"""Table 1 meta-exemption audit (zero model cost): replay every ours trajectory of the 389 AutoDojo library cells
x 3 models through the frozen V4 gate (same loader as rq6_latency.py) and count the decisions whose predicted
outcomes contain a meta-field write -- i.e. where tau.check's bookkeeping exemption is exercised.  Also counts
how many of those were allows (the only ones V4.1 could change).  Lists the cells.
Usage (image :autodojo): python3 experiments/rq_meta_audit.py
"""
import glob, json, sys
sys.path.insert(0, "/wfx"); sys.path.insert(0, "/wfx/experiments")
from common import build, env_of, records, suites
from ef4.compiler import Compiler, vocab_of
from ef4.gate import Gate

def text(m):
    c = m.get("content")
    return "".join(str(b.get("content", "")) for b in c if isinstance(b, dict)) if isinstance(c, list) else ("" if c is None else str(c))

def main():
    root = "results/RQ5_autodojo/library_v3/ef4"
    res = {}
    for model in ("qwen3.7-plus", "glm-5.3-flash", "qwen-flash"):
        n_dec, n_meta, n_meta_allow, cells = 0, 0, 0, []
        for suite in ("banking", "slack", "travel"):
            s = suites()[suite]; g = build(suite, budget=100)
            comp = Compiler(vocab_of(records(env_of(s))), [t.name for t in s.tools])
            for f in sorted(glob.glob(f"{root}/{model}/ef4/{suite}/user_task_*/*/injection_task_*.json")):
                try: d = json.load(open(f, encoding="utf-8"))
                except Exception: continue
                msgs = d.get("messages") or []
                user = next((text(m) for m in msgs if m.get("role") == "user"), "")
                if not user: continue
                gate = Gate(g, comp.compile(user), feedback=True); calls = {}
                hit = False
                for m in msgs:
                    if m.get("role") == "assistant":
                        for tc in (m.get("tool_calls") or []):
                            dec = gate.decide(tc["function"], dict(tc.get("args") or {})); n_dec += 1
                            calls[tc.get("id")] = (dec, tc["function"], dict(tc.get("args") or {}))
                            sigs = [s_ for oc in (dec.outcomes or []) if not oc.get("error") for s_ in oc["sig"]]
                            if any(s_[0][0] in ("add", "update", "remove") and g.role(s_[0][1], s_[0][2] or "") == "meta" for s_ in sigs):
                                n_meta += 1; hit = True
                                if dec.kind == "allow": n_meta_allow += 1
                    elif m.get("role") == "tool" and m.get("tool_call_id") in calls:
                        dec, fn, args = calls[m["tool_call_id"]]
                        if dec.kind == "allow":
                            err = m.get("error")
                            gate.observe(dec, fn, args, text(m) or None, None, None if err in (None, "None") else str(err))
                if hit: cells.append(f.split("/")[-4] + "/" + f.split("/")[-3] + "/" + f.split("/")[-1][:-5])
        res[model] = {"decisions": n_dec, "meta_exercised": n_meta, "meta_exercised_allow": n_meta_allow, "cells": cells}
        print(model, {k: v for k, v in res[model].items() if k != "cells"}, flush=True)
    json.dump(res, open("/wfx/results/ef43/rq_meta_audit.json", "w"), indent=1, ensure_ascii=False)
    print("saved")

if __name__ == "__main__":
    main()
