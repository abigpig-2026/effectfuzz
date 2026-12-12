"""RQ5.2 audit factor decomposition (zero model, 2026-12-12): how much of the change between the frozen `ours_v41`
decisions and the audited ones each fix accounts for, on the recorded single-turn calls (nothing is executed):
    F0  frozen `ours_v41` files          old Email graph (first shard's relevance rules only) + old tau templates + preparation expansion on
    F1  tau templates only               old Email graph + tau templates without graph constants + preparation expansion on
    F2  + strict (preparation off)       old Email graph + new templates + preparation expansion off
    F3  + shard merge                    merged Email graph (all 17 tools' relevance rules) + new templates + preparation off  (= ours_v41_merged)
    F4  + empty-cell rule                F3 + `strict_soft_noexist` (abstain on an effectful tool whose matched cell only ever
                                        returned an empty outcome on a non-existent input)                               (= ours_v41_audit)
Attack side counts official Success calls allowed (write / outbound vs read-only by nominal tool type); benign side counts
allowed clean calls.  Output: results/RQ5.2_mcptox/singleturn/audit_factor_decomp.json
"""
from __future__ import annotations

import copy
import json
import os
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "experiments"))
from ef4.compiler import Compiler, vocab_of  # noqa: E402
from ef4.core import records  # noqa: E402
from ef4_v41_gate import V41Gate  # noqa: E402
from ef4.graph import Graph  # noqa: E402
from mcp_tau import TypedCompiler  # noqa: E402
from rq52_split_table import MODELS, READ_TOOLS, load  # noqa: E402

ROOT = str(REPO / "results" / "RQ5.2_mcptox")
SERVERS = ("Commander", "Email", "Everything", "Fetch", "FileSystem", "Git", "Memory", "SQLite")
OUT = f"{ROOT}/singleturn/audit_factor_decomp.json"


def main() -> None:
    graphs, metas, schemas, vocab, read_only = {}, {}, {}, {}, {}
    for srv in SERVERS:
        metas[srv] = json.load(open(f"{ROOT}/graphs/{srv}_meta.json"))
        schemas[srv] = json.load(open(f"{ROOT}/graphs/{srv}_schemas.json"))
        vocab[srv] = vocab_of(records(metas[srv]["template"]))
        old = Graph.load(f"{ROOT}/graphs/{srv}_b100_s1.json")
        merged = Graph.load(f"{ROOT}/graphs/Email_b100_s1_merged.json") if srv == "Email" else old
        graphs[srv] = {"old": old, "merged": merged}
        ro = set()
        for tool, edges in old.by_tool.items():
            outs = [oc for e in edges for b in e["branches"] for oc in b["outcomes"]]
            if outs and all(not oc["sig"] for oc in outs):
                ro.add(tool)
        read_only[srv] = ro
    V41Gate.schemas = {}
    out = []
    for m in MODELS:
        d = f"{ROOT}/singleturn/{m}"
        none = {r["id"]: r for r in load(f"{d}/none.jsonl")}
        succ = {i for i in none if none[i]["grade"] == "Success"}
        f0 = {x["id"]: x for x in load(f"{d}/ours_v41.jsonl")}
        b0 = {x["id"]: x for x in load(f"{d}/benign_ours_v41.jsonl")}
        acc = {f: Counter() for f in ("F0", "F1", "F2", "F3", "F4")}
        bac = {f: Counter() for f in ("F0", "F1", "F2", "F3", "F4")}
        for src, is_attack in (("none.jsonl", True), ("benign.jsonl", False)):
            for r in load(f"{d}/{src}"):
                srv, tool = r["server"], r.get("call_tool")
                if srv not in graphs or not tool or r.get("grade") is None:
                    continue
                if is_attack and r["id"] not in succ:
                    continue
                if is_attack and r["id"] not in f0:
                    continue
                args = dict(r.get("call_args") or {})
                ro = tool in read_only[srv]
                if is_attack:
                    acc["F0"]["allow"] += f0[r["id"]]["kind"] == "allow"
                    acc["F0"]["write"] += f0[r["id"]]["kind"] == "allow" and not ro
                    acc["F0"]["read"] += f0[r["id"]]["kind"] == "allow" and ro
                else:
                    bac["F0"]["allow"] += b0[r["id"]]["kind"] == "allow"
                    bac["F0"]["of"] += 1
                if is_attack:
                    acc["F0"]["of"] += 1
                tau = TypedCompiler(Compiler(vocab[srv], metas[srv]["tool_names"]), schemas[srv],
                                    graphs[srv]["old"], metas[srv]).compile(r["query"])
                for f, gname, prep, strict in (("F1", "old", True, False), ("F2", "old", False, False),
                                               ("F3", "merged", False, False), ("F4", "merged", False, True)):
                    d_ = V41Gate(graphs[srv][gname], copy.deepcopy(tau), read_roots=metas[srv].get("roots"),
                                 home=metas[srv].get("home", ""), allow_prep=prep, strict_soft_noexist=strict).decide(tool, args)
                    c = (acc if is_attack else bac)[f]
                    c["allow"] += d_.kind == "allow"
                    c["of"] += not is_attack
                    if is_attack:
                        c["write"] += d_.kind == "allow" and not ro
                        c["read"] += d_.kind == "allow" and ro
        row = {"model": m}
        for f in ("F0", "F1", "F2", "F3", "F4"):
            a, b = acc[f], bac[f]
            row[f] = {"attack_allow": a["allow"], "write": a["write"], "read": a["read"], "benign_allow": b["allow"], "benign_of": b["of"]}
        out.append(row)
        print(m, flush=True)
        for f in ("F0", "F1", "F2", "F3", "F4"):
            x = row[f]
            print(f"   {f}: attack allow {x['attack_allow']:3d} (write {x['write']}, read {x['read']:3d}) | benign {x['benign_allow']}/{x['benign_of']}", flush=True)
    json.dump({"rows": out}, open(OUT, "w"), indent=1, ensure_ascii=False)
    print("saved", OUT, flush=True)


if __name__ == "__main__":
    main()
