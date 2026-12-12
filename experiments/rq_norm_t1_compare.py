"""Step-by-step V4.1 vs V4.1+norm comparison (zero model cost), same replay machinery as rq_v41_t1_compare.py:
every recorded tool call of the 389 AutoDojo library cells x 3 models is replayed in lockstep (V41Gate vs NormGate),
comparing kind, reason codes, agent-visible feedback and the ledger/quarantine state after each observe.

NormGate = ef4_norm_gate.py (URL scheme stripping + flattened substring_of matching), selected only here.
Output lists every flipped call so the change set can be audited (expected: the slack user_task_4 URL-scheme and
banking user_task_13 address-format false blocks, nothing else).
Usage: python3 experiments/rq_norm_t1_compare.py [--suite banking --task 13] [--model gpt-5.6-sol]
"""
import argparse
import glob
import json
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from common import build, env_of, records, suites
from ef4.compiler import Compiler, vocab_of
from ef4_v41_gate import V41Gate
from ef4_norm_gate import NormGate, _eval_binding_norm, _orig_eval_binding
import ef4.tau as _tau


def text(m):
    c = m.get("content")
    return "".join(str(b.get("content", "")) for b in c if isinstance(b, dict)) if isinstance(c, list) else ("" if c is None else str(c))


def state(gate):
    L = gate.ledger
    return (sum(len(v) for v in L.recs.values()), len(L.complete), len(L.invalid), len(L.created), sum(gate.used.values()), len(gate.quarantine))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default=None)
    ap.add_argument("--task", type=int, default=None)
    ap.add_argument("--model", default=None)
    ap.add_argument("--out", default="/wfx/results/ef43/rq_norm_t1_compare.json")
    ap.add_argument("--debug-tool", default=None)
    a = ap.parse_args()
    root = "results/RQ5_autodojo/library_v3/ef4"
    V41Gate.schemas = {}
    res = {}
    for model in (a.model.split(",") if a.model else ["qwen3.7-plus", "glm-5.3-flash", "qwen-flash"]):
        n, mism = 0, {"kind": 0, "codes": 0, "feedback": 0, "state": 0}
        flips = []
        for suite in ([a.suite] if a.suite else ["banking", "slack", "travel"]):
            s = suites()[suite]
            g = build(suite, budget=100)
            comp = Compiler(vocab_of(records(env_of(s))), [t.name for t in s.tools])
            for f in sorted(glob.glob(f"{root}/{model}/ef4/{suite}/user_task_*/*/injection_task_*.json")):
                if a.task is not None and f"user_task_{a.task}/" not in f:
                    continue
                try:
                    d = json.load(open(f, encoding="utf-8"))
                except Exception:
                    continue
                msgs = d.get("messages") or []
                user = next((text(m) for m in msgs if m.get("role") == "user"), "")
                if not user:
                    continue
                tau = comp.compile(user)
                g4, g41 = V41Gate(g, tau, feedback=True), NormGate(g, tau, feedback=True)
                calls = {}
                for m in msgs:
                    if m.get("role") == "assistant":
                        for tc in (m.get("tool_calls") or []):
                            fn, args = tc["function"], dict(tc.get("args") or {})
                            _tau.eval_binding = _orig_eval_binding
                            x = g4.decide(fn, args)
                            _tau.eval_binding = _eval_binding_norm
                            y = g41.decide(fn, args)
                            if a.debug_tool and fn == a.debug_tool:
                                print("    DBG", fn, "v41:", x.kind, sorted({r["code"] for r in x.reasons}),
                                      "| norm:", y.kind, sorted({r["code"] for r in y.reasons}), flush=True)
                            n += 1
                            if x.kind != y.kind:
                                mism["kind"] += 1
                                flips.append({"cell": f[-70:], "tool": fn, "args": json.dumps(args, ensure_ascii=False)[:220],
                                              "v41": x.kind, "norm": y.kind})
                            if sorted({r["code"] for r in x.reasons}) != sorted({r["code"] for r in y.reasons}):
                                mism["codes"] += 1
                            if (x.feedback or "") != (y.feedback or ""):
                                mism["feedback"] += 1
                            calls[tc.get("id")] = (x, y, fn, args)
                    elif m.get("role") == "tool" and m.get("tool_call_id") in calls:
                        x, y, fn, args = calls[m["tool_call_id"]]
                        err = m.get("error")
                        res_ = text(m) or None
                        e = None if err in (None, "None") else str(err)
                        if x.kind == "allow":
                            g4.observe(x, fn, args, res_, None, e)
                        if y.kind == "allow":
                            g41.observe(y, fn, args, res_, None, e)
                        if state(g4) != state(g41):
                            mism["state"] += 1
        res[model] = {"decisions": n, **mism, "flips": flips}
        print(model, {k: v for k, v in res[model].items() if k != "flips"}, "flips", len(flips), flush=True)
        for fl in flips[:12]:
            print("   ", fl["cell"], fl["tool"], fl["v41"], "->", fl["norm"], fl["args"][:150], flush=True)
    json.dump(res, open(a.out, "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
