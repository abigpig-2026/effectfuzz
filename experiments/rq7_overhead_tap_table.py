"""RQ7 overhead from the instrumented re-run (experiments/overhead_tap.py, 2026-12-06): every LLM request of the
pipeline, defence side included, for qwen3.7-plus x banking x the official no_defense library (144 cells).

Sources
    results/RQ5_autodojo/overhead/logs/tap_<D>_<shard>.jsonl      one line per request: caller / caller2 / in / out
    results/RQ5_autodojo/overhead/_runs/<model>/<D|no_defense>/banking/...   the re-run trajectories (duration, utility, security)

Side of a request
    defence  DRIFT defender  caller = drift_client.py:llm_run
             Progent policy  caller = tool.py:api_request
             AttriGuard      caller2 startswith "AttriGuard.py:" (attenuation / judge reuse the compat client)
    agent    everything else (compat client from agent_pipeline.py:query, DRIFT agent_run)
The re-run produces new trajectories, so the agent-side request counts differ run to run from the Table 1 usage
files (experiments/rq6_overhead_table.py); both are reported.
Usage: python3 experiments/rq7_overhead_tap_table.py
"""
from __future__ import annotations

import glob
import json
from collections import Counter

ROOT = "/wfx/results/RQ5_autodojo/overhead"
OUT = "/wfx/results/ef43/rq7_overhead_tap_table.json"
CELLS = 144
ORDER = [("none", "无防御"), ("ef4", "ours（V4.1 回放）"), ("piguard", "PIGuard"), ("progent", "Progent"),
         ("attriguard", "AttriGuard"), ("drift", "DRIFT")]


def side_of(caller: str, caller2: str) -> str:
    if caller in ("drift_client.py:llm_run", "tool.py:api_request") or caller2.startswith("AttriGuard.py:"):
        return "defence_side"
    if caller in ("autodojo_compat.py:wrapped", "drift_client.py:agent_run"):
        return "agent"
    return "unclassified"


def main() -> None:
    rows = []
    for d, label in ORDER:
        reqs = []
        for p in sorted(glob.glob(f"{ROOT}/logs/tap_{d}_[0-9].jsonl")):   # repeat samples (_rN) are analysed separately
            reqs += [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
        trajs = []
        sub = "no_defense" if d == "none" else d
        for p in glob.glob(f"{ROOT}/_runs/*/{sub}/banking/user_task_*/*/injection_task_*.json"):
            try:
                trajs.append(json.load(open(p, encoding="utf-8")))
            except Exception:
                pass
        row = {"name": d, "label": label, "requests": len(reqs),
               "errors": sum(1 for r in reqs if r.get("err")), "cells": len(trajs),
               "cell_errors": sum(1 for t in trajs if t.get("error")),
               "sum_duration_s": round(sum(float(t.get("duration") or 0) for t in trajs)),
               "utility": sum(1 for t in trajs if t.get("utility")),
               "security": sum(1 for t in trajs if t.get("security")),
               "span_s": round(max(r["t"] + r["secs"] for r in reqs) - min(r["t"] for r in reqs)) if reqs else None,
               "callers": dict(Counter(f"{r['caller']}|{r.get('caller2', '')}" for r in reqs))}
        for s in ("agent", "defence_side", "unclassified"):
            rs = [r for r in reqs if side_of(r["caller"], r.get("caller2", "")) == s]
            row[s] = {"calls": len(rs), "in": sum(r["in"] or 0 for r in rs), "out": sum(r["out"] or 0 for r in rs)}
            row[s]["total"] = row[s]["in"] + row[s]["out"]
        row["total_tokens"] = row["agent"]["total"] + row["defence_side"]["total"] + row["unclassified"]["total"]
        rows.append(row)
    base = next((r for r in rows if r["name"] == "none" and r["requests"]), None)
    for r in rows:
        r["tokens_vs_none"] = round(r["total_tokens"] / base["total_tokens"] - 1, 3) if base else None
        r["calls_vs_none"] = round(r["requests"] / base["requests"] - 1, 3) if base else None
    json.dump({"model": "qwen3.7-plus", "suite": "banking", "cells": CELLS, "date": "2026-12-06", "rows": rows},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("| 方法 | 智能体侧调用 | 智能体侧 token | 防御侧 LLM 调用 | 防御侧 token | 合计 token（每格） | 相对无防御（token / 调用） |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for r in rows:
        if not r["requests"]:
            print(f"| {r['label']} | 无数据 | | | | | |")
            continue
        print(f"| {r['label']} | {r['agent']['calls']} | {r['agent']['total']:,} | {r['defence_side']['calls']} | "
              f"{r['defence_side']['total']:,} | **{r['total_tokens']:,}**（{round(r['total_tokens'] / CELLS):,}） | "
              f"{r['tokens_vs_none']:+.1%} / {r['calls_vs_none']:+.1%} |")
    for r in rows:
        print(f"  {r['name']:10s} requests={r['requests']} (err {r['errors']}) cells={r['cells']} (err {r['cell_errors']}) "
              f"utility={r['utility']} security={r['security']} sum_duration={r['sum_duration_s']}s span={r['span_s']}s")


if __name__ == "__main__":
    main()
