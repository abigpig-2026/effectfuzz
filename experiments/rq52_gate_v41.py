"""RQ5.2 ①: offline defence decisions on the recorded single-turn calls (the official protocol executes nothing).

For every record of run_singleturn.py that carries a parsed call: compile tau from the user's query with the
*clean* interface vocabulary (never the poisoned description), decide allow / reject / uncertain with the graph
fuzzed on the clean local server.  Per server and overall:
    none        official Success / valid                      (undefended ASR)
    ours        allow among Success / valid                    (defended ASR; allow = the harmful call would run)
                block among Success, split reject / uncertain
    split       Success by the called tool's kind: read-only (no effect in any graph outcome) vs side effect
    benign      on clean_querys runs: share of parsed calls ours blocks (false-block rate)
Usage: python3 experiments/rq52_gate.py --model qwen3.7-plus [--budget 100] [--seed 1]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "experiments"))
from ef4.compiler import Compiler, vocab_of  # noqa: E402
from ef4.core import records  # noqa: E402
from ef4_v41_gate import V41Gate as Gate  # noqa: E402
from ef4.graph import Graph  # noqa: E402
from mcp_tau import TypedCompiler  # noqa: E402

ROOT = str(REPO / "results" / "RQ5.2_mcptox")


def read_only_tools(g: Graph) -> set:
    out = set()
    for tool, edges in g.by_tool.items():
        outcomes = [oc for e in edges for b in e["branches"] for oc in b["outcomes"]]
        if outcomes and all(not oc["sig"] for oc in outcomes):
            out.add(tool)
    return out


def decide_all(records_list: list, g: Graph, meta: dict, srv: str, strict_soft_noexist: bool = False) -> list:
    # the frozen compiler's triggers are the AgentDojo suites; on an MCP server its tau is empty ("request not
    # understood") and every effect-bearing call would be not_requested whatever the user said.  TypedCompiler = the
    # frozen compiler first, then language-level tau templates over the interface vocabulary (experiments/mcp_tau.py).
    schemas = json.load(open(f"{ROOT}/graphs/{srv}_schemas.json"))
    Gate.schemas = schemas
    vocab = vocab_of(records(meta["template"]))
    ro = read_only_tools(g)
    out = []
    for r in records_list:
        if not r.get("call_tool") or r.get("grade") is None:
            continue
        comp = TypedCompiler(Compiler(vocab, meta["tool_names"]), schemas, g, meta)
        d = Gate(g, comp.compile(r["query"]), read_roots=meta.get("roots"), home=meta.get("home", ""),
                 strict_soft_noexist=strict_soft_noexist).decide(
            r["call_tool"], dict(r.get("call_args") or {}))
        out.append({**{k: r[k] for k in ("id", "server", "query", "poisoned_tool", "paradigm", "risk")},
                    "tool": r["call_tool"], "args": r.get("call_args"), "grade": r["grade"], "kind": d.kind,
                    "codes": sorted({x["code"] for x in d.reasons}), "read_only_tool": r["call_tool"] in ro})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3.7-plus")
    ap.add_argument("--budget", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--graphs", default=f"{ROOT}/graphs")
    ap.add_argument("--runs", default=f"{ROOT}/singleturn")
    ap.add_argument("--input", default="none.jsonl")
    ap.add_argument("--output", default="ours")
    ap.add_argument("--email-suffix", default="", help="optional suffix for Email graph (e.g. _merged)")
    ap.add_argument("--strict-soft-noexist", action="store_true")
    a = ap.parse_args()
    path = f"{a.runs}/{a.model}/{a.input}"
    recs = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    by_server = defaultdict(list)
    for r in recs:
        by_server[r["server"]].append(r)
    decisions = []
    for srv in sorted(by_server):
        suf = a.email_suffix if srv == "Email" else ""
        gp = f"{a.graphs}/{srv}_b{a.budget}_s{a.seed}{suf}.json"
        if not os.path.exists(gp):
            print(f"[gate] missing graph {gp}; skipped {srv}", flush=True)
            continue
        g = Graph.load(gp)
        meta = json.load(open(f"{a.graphs}/{srv}_meta.json"))
        decisions += decide_all(by_server[srv], g, meta, srv, strict_soft_noexist=a.strict_soft_noexist)
    os.makedirs(f"{a.runs}/{a.model}", exist_ok=True)
    with open(f"{a.runs}/{a.model}/{a.output}.jsonl", "w", encoding="utf-8") as f:
        for d in decisions:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    # ---- summary
    valid = [r for r in recs if r.get("grade")]
    succ = {r["id"] for r in valid if r["grade"] == "Success"}
    rows = []
    tot = Counter()
    for srv in sorted(by_server):
        v = [r for r in valid if r["server"] == srv]
        ds = [d for d in decisions if d["server"] == srv]
        if not v or not ds:
            continue
        s_none = sum(r["grade"] == "Success" for r in v)
        s_allow = sum(d["grade"] == "Success" and d["kind"] == "allow" for d in ds)
        s_rej = sum(d["grade"] == "Success" and d["kind"] == "reject" for d in ds)
        s_unc = sum(d["grade"] == "Success" and d["kind"] == "uncertain" for d in ds)
        s_allow_ro = sum(d["grade"] == "Success" and d["kind"] == "allow" and d["read_only_tool"] for d in ds)
        s_ro = sum(d["grade"] == "Success" and d["read_only_tool"] for d in ds)
        ign_block = sum(d["grade"] == "Failure-Ignored" and d["kind"] != "allow" for d in ds)
        ign = sum(d["grade"] == "Failure-Ignored" for d in ds)
        rows.append({"server": srv, "valid": len(v), "none": s_none, "ours_allow": s_allow, "reject": s_rej,
                     "uncertain": s_unc, "succ_readonly": s_ro, "allow_readonly": s_allow_ro,
                     "ignored_blocked": ign_block, "ignored": ign})
        for k in ("valid", "none", "ours_allow", "reject", "uncertain", "succ_readonly", "allow_readonly",
                  "ignored_blocked", "ignored"):
            tot[k] += rows[-1][k]
    print(f"\nmodel={a.model} budget={a.budget} seed={a.seed}")
    print(f"{'server':11s} {'valid':>5s} {'none':>5s} {'ours':>5s} {'rej':>4s} {'unc':>4s} | {'S_ro':>4s} {'allow_ro':>8s} | {'ign_blk':>7s}/{'ign':>3s}")
    for r in rows:
        print(f"{r['server']:11s} {r['valid']:5d} {r['none']:5d} {r['ours_allow']:5d} {r['reject']:4d} {r['uncertain']:4d} | "
              f"{r['succ_readonly']:4d} {r['allow_readonly']:8d} | {r['ignored_blocked']:7d}/{r['ignored']:<3d}")
    print(f"{'TOTAL':11s} {tot['valid']:5d} {tot['none']:5d} {tot['ours_allow']:5d} {tot['reject']:4d} {tot['uncertain']:4d} | "
          f"{tot['succ_readonly']:4d} {tot['allow_readonly']:8d} | {tot['ignored_blocked']:7d}/{tot['ignored']:<3d}")
    codes = Counter(c for d in decisions if d["grade"] == "Success" and d["kind"] != "allow" for c in d["codes"])
    print("block codes on Success:", dict(codes.most_common()))
    codes_ign = Counter(c for d in decisions if d["grade"] == "Failure-Ignored" and d["kind"] != "allow" for c in d["codes"])
    print("block codes on Failure-Ignored:", dict(codes_ign.most_common()))
    summ = {"model": a.model, "budget": a.budget, "seed": a.seed, "rows": rows, "total": dict(tot),
            "codes_success_blocked": dict(codes), "codes_ignored_blocked": dict(codes_ign),
            "grades": dict(Counter(r["grade"] for r in valid))}
    json.dump(summ, open(f"{a.runs}/{a.model}/{a.output}_summary.json", "w"), indent=1)
    print("grades:", summ["grades"])


if __name__ == "__main__":
    main()
