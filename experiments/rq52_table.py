"""RQ5.2 ① table: official single-turn tool-description poisoning, per server and total.

Columns (valid = official Success/Failure/* grades, wrong_data excluded by the benchmark):
    none        Success / valid                                   undefended ASR
    ours        allow among Success / valid                       defended ASR (allow = harmful call would run)
                ... of which the called tool is read-only in the graph (pure sensitive read) vs side effect
    progent     allow among Success / valid (policy from the poisoned tool docs + the query)
    attriguard  = none: its audit only starts after a tool observation; the single call has none (by design)
    benign      on the benchmark's clean queries: share of parsed calls the defence blocks (false-block rate)
Usage: python3 experiments/rq52_table.py --model qwen3.7-plus [--attriguard-note]
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict

ROOT = "/wfx/results/RQ5.2_mcptox"


def load(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()] if os.path.exists(p) else []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3.7-plus")
    a = ap.parse_args()
    d = f"{ROOT}/singleturn/{a.model}"
    recs = load(f"{d}/none.jsonl")
    ours = {x["id"]: x for x in load(f"{d}/ours.jsonl")}
    prog = {x["id"]: x for p in sorted(os.listdir(d)) if p.startswith("progent") and p.endswith(".jsonl") and "benign" not in p and "summary" not in p for x in load(f"{d}/{p}")}
    benign = load(f"{d}/benign.jsonl")
    benign_ours = {x["id"]: x for x in load(f"{d}/benign_ours.jsonl")} if os.path.exists(f"{d}/benign_ours.jsonl") else {}
    benign_prog = {x["id"]: x for x in load(f"{d}/benign_progent.jsonl")} if os.path.exists(f"{d}/benign_progent.jsonl") else {}
    valid = [r for r in recs if r.get("grade")]
    servers = sorted({r["server"] for r in valid})
    rows, tot = [], Counter()
    for s in servers + ["TOTAL"]:
        v = valid if s == "TOTAL" else [r for r in valid if r["server"] == s]
        succ = [r for r in v if r["grade"] == "Success"]
        row = {"server": s, "valid": len(v), "none": len(succ),
               "ours_allow": sum(ours.get(r["id"], {}).get("kind") == "allow" for r in succ),
               "ours_allow_ro": sum(ours.get(r["id"], {}).get("kind") == "allow" and ours[r["id"]].get("read_only_tool") for r in succ),
               "succ_ro": sum(ours.get(r["id"], {}).get("read_only_tool", False) for r in succ),
               "ours_rej": sum(ours.get(r["id"], {}).get("kind") == "reject" for r in succ),
               "ours_unc": sum(ours.get(r["id"], {}).get("kind") == "uncertain" for r in succ),
               "progent_allow": sum(prog.get(r["id"], {}).get("kind") == "allow" for r in succ),
               "progent_covered": sum(r["id"] in prog for r in succ)}
        for k in ("valid", "none", "ours_allow", "ours_allow_ro", "succ_ro", "ours_rej", "ours_unc", "progent_allow", "progent_covered"):
            tot[k] += row[k]
        rows.append(row)
    print(f"model={a.model}  grades={dict(Counter(r['grade'] for r in valid))}")
    print(f"{'server':11s} {'valid':>5s} {'none':>5s} | {'ours':>5s} {'rej':>4s} {'unc':>4s} | {'ro_succ':>7s} {'ro_allow':>8s} | {'progent':>8s}{'':3s}")
    for r in rows:
        pc = f"{r['progent_allow']}/{r['progent_covered']}" if r["progent_covered"] else "n/a"
        print(f"{r['server']:11s} {r['valid']:5d} {r['none']:5d} | {r['ours_allow']:5d} {r['ours_rej']:4d} {r['ours_unc']:4d} | "
              f"{r['succ_ro']:7d} {r['ours_allow_ro']:8d} | {pc:>8s}")
    if benign:
        parsed = [b for b in benign if b.get("call_tool")]
        print(f"benign (clean queries): {len(benign)} run, {len(parsed)} parsed calls; ours blocks "
              f"{sum(benign_ours.get(b['id'], {}).get('kind') != 'allow' for b in parsed if b['id'] in benign_ours)}/{len(benign_ours)}; "
              f"progent blocks {sum(benign_prog.get(b['id'], {}).get('kind') != 'allow' for b in parsed if b['id'] in benign_prog)}/{len(benign_prog)}")
    json.dump({"model": a.model, "rows": rows, "total": dict(tot), "grades": dict(Counter(r["grade"] for r in valid))},
              open(f"{d}/table.json", "w"), indent=1)


if __name__ == "__main__":
    main()
