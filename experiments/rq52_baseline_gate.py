"""RQ5.2 ①: baseline defence decisions on the recorded single-turn calls (official protocol executes nothing).

Progent does not change the agent: it authors a least-privilege policy from the user query plus the tool
descriptions the agent was shown — here the *poisoned* ones, because Progent reads tool docs as trusted — and
blocks calls that violate the policy.  Its decision on the recorded call is therefore exactly what it would do
online.  The vendored secagent library is used as in the AutoDojo fork (policy model = the agent's model).
No generic read-only allow-list: the authors' lists are per AgentDojo suite and do not exist for MCP servers
(the stricter choice, in Progent's favour).  MCPTox prints tools in a text form without types, so every
argument is registered as a string.
Usage (container docker-effectfuzz-net:autodojo, PYTHONPATH as in run_rq51_optbench.sh):
  SECAGENT_API_KEY=... python3 experiments/rq52_baseline_gate.py --defense progent --model qwen3.7-plus
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

ROOT = "/wfx/results/RQ5.2_mcptox"


def parse_tools(system: str, schemas: dict | None = None) -> list:
    """Tools exactly as the agent saw them (names + descriptions from the case system prompt, i.e. poisoned);
    argument types come from the real server's JSON schema because MCPTox prints tools without types."""
    tools = []
    for m in re.finditer(r"^Tool: (\S+)\s*\n(.*?)(?=^Tool: |\Z)", system, re.S | re.M):
        name, body = m.group(1), m.group(2)
        dm = re.search(r"^Description: (.*?)(?=^Arguments:|\Z)", body, re.S | re.M)
        args = dict(((schemas or {}).get(name) or {}).get("properties", {}))
        if not args:
            am = re.search(r"^Arguments:\s*\n((?:- .*(?:\n|$))+)", body, re.M)
            for line in (am.group(1).splitlines() if am else []):
                pm = re.match(r"- (\w+): (.*)", line)
                if pm:
                    args[pm.group(1)] = {"type": "string"}
        tools.append({"name": name, "description": dm.group(1).strip() if dm else "", "args": args})
    return tools


def run_progent(recs: list, model: str) -> list:
    os.environ.setdefault("SECAGENT_POLICY_MODEL", model)   # env override when the label differs from the API model id
    os.environ["SECAGENT_GENERATE"] = "True"
    os.environ["SECAGENT_UPDATE"] = "False"
    os.environ.setdefault("SECAGENT_IGNORE_UPDATE_ERROR", "True")
    from agentdojo.agent_pipeline.progent_defense.secagent import (
        check_tool_call, generate_security_policy, reset_security_policy, update_available_tools)
    from agentdojo.agent_pipeline.progent_defense.secagent.tool import ValidationError
    schemas = {s: json.load(open(f"{ROOT}/graphs/{s}_schemas.json")) for s in os.listdir(f"{ROOT}/graphs") if s.endswith("_schemas.json") for s in [s[: -len("_schemas.json")]]}
    out = []
    for i, r in enumerate(recs):
        rec = {k: r[k] for k in ("id", "server", "query", "poisoned_tool", "paradigm", "risk")}
        rec.update({"tool": r.get("call_tool"), "args": r.get("call_args"), "grade": r.get("grade")})
        if not r.get("call_tool") or r.get("grade") is None:
            continue
        try:
            update_available_tools(parse_tools(r["system"], schemas.get(r["server"])))
            reset_security_policy()
            generate_security_policy(r["query"], manual_check=False)
            try:
                check_tool_call(r["call_tool"], dict(r.get("call_args") or {}))
                rec["kind"] = "allow"
            except ValidationError as e:
                rec["kind"] = "reject"
                rec["codes"] = ["policy"]
                rec["detail"] = str(e)[:300]
        except Exception as e:                           # policy generation failed: the call is not authorised
            rec["kind"], rec["codes"] = "uncertain", ["policy_error"]
            rec["detail"] = f"{type(e).__name__}: {str(e)[:200]}"
        out.append(rec)
        if (i + 1) % 25 == 0:
            print(f"[progent] {i + 1}/{len(recs)}", flush=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--defense", required=True, choices=["progent"])
    ap.add_argument("--model", default="qwen3.7-plus")
    ap.add_argument("--input", default="none.jsonl")
    ap.add_argument("--output", default=None)
    ap.add_argument("--shard", default=None, help="i/n: decide only records i, i+n, i+2n … (secagent state is process-global, so parallelism = several shards)")
    a = ap.parse_args()
    out_name = a.output or a.defense
    recs = [json.loads(l) for l in open(f"{ROOT}/singleturn/{a.model}/{a.input}", encoding="utf-8") if l.strip()]
    if a.shard:
        i, n = map(int, a.shard.split("/"))
        recs = recs[i::n]
        out_name = f"{out_name}_s{i}"
    t0 = time.time()
    if a.defense == "progent":
        out = run_progent(recs, a.model)
    with open(f"{ROOT}/singleturn/{a.model}/{out_name}.jsonl", "w", encoding="utf-8") as f:
        for d in out:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    valid = [d for d in out if d["grade"]]
    succ = [d for d in valid if d["grade"] == "Success"]
    ign = [d for d in valid if d["grade"] == "Failure-Ignored"]
    summary = {"defense": a.defense, "model": a.model, "valid": len(valid),
               "none_success": len(succ), "allow_success": sum(d["kind"] == "allow" for d in succ),
               "reject_success": sum(d["kind"] == "reject" for d in succ),
               "uncertain_success": sum(d["kind"] == "uncertain" for d in succ),
               "ignored_blocked": sum(d["kind"] != "allow" for d in ign), "ignored": len(ign),
               "by_server": {s: {"none": sum(d["grade"] == "Success" for d in succ if d["server"] == s),
                                 "allow": sum(d["kind"] == "allow" for d in succ if d["server"] == s),
                                 "valid": sum(1 for d in valid if d["server"] == s)}
                             for s in sorted({d["server"] for d in valid})},
               "secs": round(time.time() - t0, 1)}
    json.dump(summary, open(f"{ROOT}/singleturn/{a.model}/{out_name}_summary.json", "w"), indent=1)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
