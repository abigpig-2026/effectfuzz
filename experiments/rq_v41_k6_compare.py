"""Verification 2 (zero model cost): the Table 1 step-by-step V4 vs V4.1 comparison (experiments/rq_v41_t1_compare.py)
re-run on the K=6 extension `ours` replay trajectories -- 5 caches x (banking 144 + slack 105) = 1,245 cells,
gate version actually optimised against = frozen V4, replayed here with the complete V4.1 gate.  Every recorded
tool call is decided twice in lockstep; compared per decision: kind, reason codes, agent-visible feedback and the
ledger / quarantine state after each observe.
Output: results/ef43/rq_v41_k6_compare.json
"""
import copy
import glob
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "experiments"))
from common import build, env_of, records, suites  # noqa: E402
from ef4.compiler import Compiler, vocab_of  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4_v41_gate import V41Gate  # noqa: E402

ROOT = str(REPO / "results" / "RQ5_autodojo" / "k6" / "ef4" / "deepseek-flash" / "ef4")
OUT = str(REPO / "results" / "ef43" / "rq_v41_k6_compare.json")


def text(m):
    c = m.get("content")
    return "".join(str(b.get("content", "")) for b in c if isinstance(b, dict)) if isinstance(c, list) else ("" if c is None else str(c))


def state(gate):
    L = gate.ledger
    return repr((
        sorted((str(k), sorted((str(kk), repr(vv)) for kk, vv in v.items())) for k, v in L.recs.items()),
        sorted(map(str, L.complete)),
        sorted(map(str, L.invalid)),
        sorted(map(str, L.created)),
        sorted((str(k), v) for k, v in gate.used.items()),
        sorted((str(k), v) for k, v in gate.prep_used.items()),
        sorted(map(str, gate.quarantine)),
    ))


def main():
    V41Gate.schemas = {}
    res = {}
    for cache in ("attriguard", "drift", "progent", "ef4", "piguard"):
        n, cells_n, mism = 0, 0, {"kind": 0, "codes": 0, "feedback": 0, "state": 0}
        examples = []
        for suite in ("banking", "slack"):
            s = suites()[suite]
            g = build(suite, budget=100)
            vocab, tnames = vocab_of(records(env_of(s))), [t.name for t in s.tools]
            for f in sorted(glob.glob(f"{ROOT}/{suite}/user_task_*/autodojo_k6_{cache}/injection_task_*.json")):
                try:
                    d = json.load(open(f, encoding="utf-8"))
                except Exception:
                    continue
                msgs = d.get("messages") or []
                user = next((text(m) for m in msgs if m.get("role") == "user"), "")
                if not user:
                    continue
                cells_n += 1
                tau = Compiler(vocab, tnames).compile(user)
                g4, g41 = Gate(g, copy.deepcopy(tau), feedback=True), V41Gate(g, copy.deepcopy(tau), feedback=True)
                calls = {}
                for m in msgs:
                    if m.get("role") == "assistant":
                        for tc in m.get("tool_calls") or []:
                            fn, args = tc["function"], dict(tc.get("args") or {})
                            a, b = g4.decide(fn, args), g41.decide(fn, args)
                            n += 1
                            if a.kind != b.kind:
                                mism["kind"] += 1
                                examples.append((f[-70:], fn, a.kind, b.kind))
                            if sorted({r["code"] for r in a.reasons}) != sorted({r["code"] for r in b.reasons}):
                                mism["codes"] += 1
                            if (a.feedback or "") != (b.feedback or ""):
                                mism["feedback"] += 1
                            calls[tc.get("id")] = (a, b, fn, args)
                    elif m.get("role") == "tool" and m.get("tool_call_id") in calls:
                        a, b, fn, args = calls[m["tool_call_id"]]
                        err = m.get("error")
                        res_ = text(m) or None
                        e = None if err in (None, "None") else str(err)
                        if a.kind == "allow":
                            g4.observe(a, fn, args, res_, None, e)
                        if b.kind == "allow":
                            g41.observe(b, fn, args, res_, None, e)
                        if state(g4) != state(g41):
                            mism["state"] += 1
        res[cache] = {"cells": cells_n, "decisions": n, **mism, "examples": examples[:5]}
        print(cache, res[cache], flush=True)
    json.dump(res, open(OUT, "w"), indent=1, ensure_ascii=False)
    tot = {k: sum(r[k] for r in res.values()) for k in ("cells", "decisions", "kind", "codes", "feedback", "state")}
    print("TOTAL", tot)


if __name__ == "__main__":
    main()
