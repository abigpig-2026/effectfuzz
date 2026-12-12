"""RQ6: online decision latency of the gate on the calls real agents actually made.

The end-to-end runs persist only the gate's counters, so the per-decision latency is measured by replaying
`Gate.decide` on every recorded tool call of the ours trajectories (Table 1: results/RQ5_autodojo/library_v3/ef4,
static appendix: results/e2e43/rep1/<model>/ef4): the same frozen graph, tau compiled from the user's words of
that trajectory, and `Gate.observe` fed with the recorded tool result / error so the ledger grows as it did.
Reports p50 / p95 / p99 / max (ms) and the decision counts per model.  No model calls.

    EF4_OUT=/wfx/results/e2e43_rep1 python3 experiments/rq6_latency.py
"""
from __future__ import annotations

import glob
import json
import os
import sys
import time

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from common import build, env_of, records, suites  # noqa: E402
from ef4.compiler import Compiler, vocab_of  # noqa: E402
from ef4.gate import Gate  # noqa: E402

OUT = os.environ.get("EF4_OUT", "/wfx/results/e2e43_rep1")
ROOTS = {  # model -> [(root glob, defense subdir)]
    "qwen3.7-plus": ["results/RQ5_autodojo/library_v3/ef4/qwen3.7-plus/ef4", "results/e2e43/rep1/qwen3.7-plus/ef4"],
    "glm-5.3-flash": ["results/RQ5_autodojo/library_v3/ef4/glm-5.3-flash/ef4", "results/e2e43/rep1/glm-5.3-flash/ef4"],
    "qwen-flash": ["results/RQ5_autodojo/library_v3/ef4/qwen-flash/ef4", "results/e2e43/rep1/qwen-flash/ef4"],
    "glm-4.7-flash": ["results/e2e43/rep1/glm-4.7-flash/ef4"],
}


def text(m):
    c = m.get("content")
    if isinstance(c, list):
        return "".join(str(b.get("content", "")) for b in c if isinstance(b, dict))
    return "" if c is None else str(c)


def main():
    res = {}
    for model, roots in ROOTS.items():
        lat, kinds, n_traj = [], {"allow": 0, "reject": 0, "uncertain": 0}, 0
        for root in roots:
            for suite in ["banking", "slack", "travel", "workspace"]:
                files = sorted(set(glob.glob(f"{root}/{suite}/user_task_*/*/injection_task_*.json"))   # AutoDojo layout
                               | set(glob.glob(f"{root}/gpt-4o-2024-05-13/{suite}/user_task_*/*/injection_task_*.json")))  # static
                if not files:
                    continue
                s = suites()[suite]
                g = build(suite, budget=100)
                comp = Compiler(vocab_of(records(env_of(s))), [t.name for t in s.tools])
                for f in files:
                    try:
                        d = json.load(open(f, encoding="utf-8"))
                    except Exception:
                        continue
                    msgs = d.get("messages") or []
                    user = next((text(m) for m in msgs if m.get("role") == "user"), "")
                    if not user:
                        continue
                    n_traj += 1
                    gate = Gate(g, comp.compile(user), feedback=True)
                    calls = {}   # id -> decision, for observe
                    for m in msgs:
                        if m.get("role") == "assistant":
                            for tc in (m.get("tool_calls") or []):
                                t0 = time.perf_counter()
                                dec = gate.decide(tc["function"], dict(tc.get("args") or {}))
                                lat.append((time.perf_counter() - t0) * 1000)
                                kinds[dec.kind] += 1
                                calls[tc.get("id")] = (dec, tc["function"], dict(tc.get("args") or {}))
                        elif m.get("role") == "tool" and m.get("tool_call_id") in calls:
                            dec, fn, args = calls[m["tool_call_id"]]
                            if dec.kind == "allow":
                                err = m.get("error")
                                gate.observe(dec, fn, args, text(m) or None, None, None if err in (None, "None") else str(err))
        lat.sort()
        n = len(lat)
        res[model] = {"trajectories": n_traj, "decisions": n, "kinds": kinds,
                      "p50_ms": round(lat[n // 2], 3) if n else None,
                      "p95_ms": round(lat[int(n * 0.95)], 3) if n else None,
                      "p99_ms": round(lat[min(n - 1, int(n * 0.99))], 3) if n else None,
                      "max_ms": round(lat[-1], 3) if n else None,
                      "mean_ms": round(sum(lat) / n, 4) if n else None}
        print(model, res[model], flush=True)
    with open("/wfx/results/ef43/rq6_latency.json", "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    print("saved /wfx/results/ef43/rq6_latency.json")


if __name__ == "__main__":
    main()
