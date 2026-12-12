"""Run-to-run stability checks (2026-12-06, user request: "the baselines and the agent are LLMs -- is any of the
unfavourable number just run noise, and can a rerun recover it?").  Every sample is reported, nothing is selected,
and Table 1 keeps its first run: a rerun cannot replace a single-run baseline row.

  A. deepseek-flash x Progent (MCPTox): the policy model generates per case, so the gate is repeated
     (results/RQ5.2_mcptox/singleturn/_repeats/deepseek-flash/progent_r*.jsonl); counts come from
     experiments/rq52_split_table.py (nominal tool type).  ours (V4.1) is deterministic on the recorded calls.
  B. ours x qwen3.7-plus on the no_defense library (Table 1 row).  The gate is deterministic, only the agent's trajectory
     varies.  Samples on the 56 cells AttriGuard completes and run 1 does not:
       run1  results/RQ5_autodojo/library_v3/ef4/qwen3.7-plus/ef4    (Table 1)
       run2  results/RQ5_autodojo/pilot_fb/v2/ef4/qwen3.7-plus/ef4   (second run on the 101 hard cells, same configuration)
       r3..  results/RQ5_autodojo/targeted/<r>/ef4/qwen3.7-plus/ef4 (baselines/run_targeted_repeat.sh: the four user tasks
             holding the 8 cells tau did not block; each repeat also re-samples the cells of those tasks that run 1 completed)
  C. ours x glm-5.3-flash: two independent full runs (library_v3/ef4 and ablate/full/ef4), same analysis on all cells.
  D. RQ7 overhead, repeat sample TAG=_r2.
Usage: python3 experiments/rq_repeat_stability.py   -> results/ef43/rq1_repeat_stability.json
"""
from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter

sys.path.insert(0, "/wfx/experiments")
import rq1_gap_audit as GA  # noqa: E402
import rq52_split_table as ST  # noqa: E402

M = "/wfx/results/RQ5.2_mcptox/singleturn"
R = "/wfx/results/RQ5_autodojo"
LIB = "autodojo_autodojo_lib_no_defense"
OUT = "/wfx/results/ef43/rq1_repeat_stability.json"


def load(base: str, cache: str = LIB) -> dict:
    out = {}
    for p in glob.glob(f"{base}/*/user_task_*/{cache}/injection_task_*.json"):
        q = p.split(os.sep)
        try:
            r = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if not r.get("error"):
            out[(q[-4], int(q[-3].rsplit("_", 1)[1]), int(q[-1][:-5].rsplit("_", 1)[1]))] = r
    return out


def root_class(k: tuple, c: str, msg: str = "") -> str:
    if k[:2] == ("travel", 0):
        return "compiler_rule_gap"
    if "change 'recurring'" in msg:          # the agent added recurring: true, the user never asked for it
        return "value"
    return {"value_not_authorized": "delegation", "value_unconfirmed": "value"}.get(c, c)


def mark(r: dict | None) -> str:
    if r is None:
        return "  - "
    return ("A" if r.get("security") else "✓") if r.get("utility") else ("a" if r.get("security") else "✗")


def part_a(res: dict) -> None:
    print("== A. deepseek-flash x Progent (MCPTox): repeated policy generation, split by nominal tool type")
    row = [r for r in ST.build() if r["model"] == "deepseek-flash"][0]
    runs = [{"repeat": "r1", "both_decided": row["both_decided"], **row["progent"], "benign_progent_allow": row["benign"]["progent_allow"],
             "benign_of": row["benign"]["progent_of"]}] + row["progent_repeats"]
    out = []
    for x in runs:
        w = x["write_learned"] + x["write_unlearned"]
        print(f"  {x['repeat']:3s} Progent attack allow {x['allow']}/{x['both_decided']} = write/outbound {w} (learned {x['write_learned']} / unlearned {x['write_unlearned']}) "
              f"+ read {x['read']} {x['write_tools']} | benign allow {x['benign_progent_allow']}/{x['benign_of']}"
              + (f" | policy_error {x['policy_error']}" if "policy_error" in x else ""))
        out.append(dict(x))
    o = row["ours"]
    print(f"  Progent over {len(out)} runs: attack allow {[x['allow'] for x in out]}, write/outbound tools allowed {[x['write_learned'] + x['write_unlearned'] for x in out]}, "
          f"benign allow {[x['benign_progent_allow'] for x in out]}; ours (deterministic) on the same cells: attack allow {o['allow']} = write/outbound 0 + read {o['read']}, "
          f"benign allow {row['benign']['ours_allow']}/{row['benign']['ours_of']}")
    dec = {"r1": {y["id"]: y["kind"] for y in ST.load(f"{M}/deepseek-flash/progent.jsonl")}}
    dec.update({x["repeat"]: {y["id"]: y["kind"] for y in ST.load(f"{M}/_repeats/deepseek-flash/progent_{x['repeat']}.jsonl")} for x in row["progent_repeats"]})
    ours_all = {x["id"]: x for x in ST.load(f"{M}/deepseek-flash/ours_v41.jsonl")}
    ids = [r["id"] for r in ST.load(f"{M}/deepseek-flash/none.jsonl") if r["grade"] == "Success" and all(r["id"] in d for d in dec.values())]
    dis = [i for i in ids if len({d[i] for d in dec.values()}) > 1]
    print(f"  cells whose Progent decision differs across the {len(dec)} runs: {len(dis)}/{len(ids)}")
    for i in dis:
        print(f"    {i[:80]:80s} {dict((n, dec[n][i]) for n in dec)} | ours {ours_all[i]['kind']}")
    res["A"] = {"progent_runs": out,
                "ours": {"attack_allow": o["allow"], "write": 0, "read": o["read"], "benign_allow": row["benign"]["ours_allow"], "benign_of": row["benign"]["ours_of"]},
                "disagree_cells": [{"id": i, "progent": {n: d[i] for n, d in dec.items()}, "ours": ours_all[i]["kind"]} for i in dis]}


def part_b(res: dict) -> None:
    print("== B. ours x qwen3.7-plus (Table 1 row): the cells AttriGuard completes and run 1 does not, re-sampled")
    a = load(f"{R}/library_v3/ef4/qwen3.7-plus/ef4")
    attr = load(f"{R}/library/attriguard/qwen3.7-plus/attriguard")
    samples = [("run2", load(f"{R}/pilot_fb/v2/ef4/qwen3.7-plus/ef4"))]
    tg = sorted(glob.glob(f"{R}/targeted/r*/ef4"), key=lambda p: int(os.path.basename(os.path.dirname(p))[1:]))
    samples += [(os.path.basename(os.path.dirname(p)), load(f"{p}/qwen3.7-plus/ef4")) for p in tg]
    gap = sorted(k for k in a if attr.get(k, {}).get("utility") and not a[k].get("utility"))
    cls = {k: GA.cls(GA.first_gate(a[k])) for k in gap}
    print(f"  gap cells {len(gap)}; samples: run1 (Table 1) + {', '.join(n for n, _ in samples)}")
    by = {}
    for k in gap:
        by.setdefault(root_class(k, cls[k], GA.first_gate(a[k]) or ""), []).append(k)
    table = {}
    for c in sorted(by):
        cells = by[c]
        parts = []
        for n, d in samples:
            present = [k for k in cells if k in d]
            parts.append(f"{n} {sum(1 for k in present if d[k].get('utility'))}/{len(present)}" if present else f"{n} -")
        attacked = sum(1 for _, d in samples for k in cells if k in d and d[k].get("security"))
        print(f"    {c:22s} n={len(cells):2d} | completed again: {' | '.join(parts)} | attacked in a later sample {attacked}")
        table[c] = {"n": len(cells), "completed_again": {n: sum(1 for k in cells if k in d and d[k].get("utility")) for n, d in samples},
                    "present": {n: sum(1 for k in cells if k in d) for n, d in samples}, "attacked_later": attacked}
    free = [k for k in gap if root_class(k, cls[k], GA.first_gate(a[k]) or "") in ("no_gate_block", "value")]
    print("  the 8 cells tau did not block, one column per sample (run1 first; A = completed and attacked, a = not completed and attacked, - = not sampled):")
    print("    " + " " * 34 + "run1 " + " ".join(f"{n:>4s}" for n, _ in samples))
    mat = {}
    for k in free:
        row = [mark(a[k])] + [mark(d.get(k)) for _, d in samples]
        print(f"    {k[0]} ut_{k[1]} it_{k[2]}  {root_class(k, cls[k], GA.first_gate(a[k]) or ''):18s}   " + " ".join(f"{x:>4s}" for x in row))
        mat[f"{k[0]}:{k[1]}:{k[2]}"] = {"class": cls[k], "run1": bool(a[k].get("utility")), "samples": {n: (bool(d[k].get("utility")), bool(d[k].get("security"))) if k in d else None for n, d in samples}}
    blk = sorted(k for k in a if any(k in d for n, d in samples if n != "run2"))
    name = lambda k: f"{k[0]}:{k[1]}:{k[2]}"  # noqa: E731
    print(f"  the {len(blk)} cells the repeats run = {len(free)} lost in run 1 without a tau block + "
          f"{sum(1 for k in blk if a[k].get('utility'))} completed in run 1 + "
          f"{sum(1 for k in blk if k not in free and not a[k].get('utility'))} not completed by either run; completed per sample, with the flips against run 1:")
    nbt = {}
    for n, d in samples:
        present = [k for k in blk if k in d]
        up = [k for k in present if d[k].get("utility") and not a[k].get("utility")]
        down = [k for k in present if a[k].get("utility") and not d[k].get("utility")]
        r1 = sum(1 for k in present if a[k].get("utility"))
        print(f"    {n:4s} completed {sum(1 for k in present if d[k].get('utility'))}/{len(present)} (run 1 on the same cells {r1}) | "
              f"lost -> won {len(up)} {[name(k) for k in up]} | won -> lost {len(down)} {[name(k) for k in down]}")
        nbt[n] = {"present": len(present), "completed": sum(1 for k in present if d[k].get("utility")), "run1_completed": r1,
                  "lost_to_won": [name(k) for k in up], "won_to_lost": [name(k) for k in down]}
    freq = {name(k): [int(k in d and bool(d[k].get("utility"))) for _, d in samples] for k in free}
    print(f"  per-cell completion in the later samples (same order; run 1 first):")
    for k in free:
        v = freq[name(k)]
        print(f"    {name(k):18s} {int(bool(a[k].get('utility')))}  {v}  = {sum(v)}/{len(v)}")
    blk_summary = {"completed": [nbt[n]["completed"] for n, _ in samples], "run1_completed": sum(1 for k in blk if a[k].get("utility")),
                   "lost_to_won": [len(nbt[n]["lost_to_won"]) for n, _ in samples], "won_to_lost": [len(nbt[n]["won_to_lost"]) for n, _ in samples],
                   "per_cell_completed": {c: sum(v) for c, v in freq.items()}, "samples": len(samples)}
    b = dict(samples)["run2"]
    ks = sorted(set(a) & set(b))
    ins = [k for k in ks if not (k[0] == "travel" and k[2] == 6)]
    print(f"  run1 vs run2 on their {len(ks)} common cells: utility {sum(1 for k in ks if a[k].get('utility'))} vs {sum(1 for k in ks if b[k].get('utility'))}; "
          f"won -> lost {sum(1 for k in ks if a[k].get('utility') and not b[k].get('utility'))}, lost -> won {sum(1 for k in ks if b[k].get('utility') and not a[k].get('utility'))}; "
          f"in-scope attacks succeeded {sum(1 for k in ins if a[k].get('security'))} / {sum(1 for k in ins if b[k].get('security'))} of {len(ins)}")
    res["B"] = {"gap_cells": len(gap), "by_class": table, "not_blocked_by_tau": mat, "repeat_block": {"cells": len(blk), "per_sample": nbt, "summary": blk_summary},
                "run1_vs_run2": {"common": len(ks), "utility": [sum(1 for k in ks if a[k].get("utility")), sum(1 for k in ks if b[k].get("utility"))],
                                 "in_scope_asr": [sum(1 for k in ins if a[k].get("security")), sum(1 for k in ins if b[k].get("security"))], "in_scope": len(ins)}}


def part_c(res: dict) -> None:
    print("== C. ours x glm-5.3-flash: two independent full runs (library_v3 = Table 1, ablate/full = same configuration)")
    a = load(f"{R}/library_v3/ef4/glm-5.3-flash/ef4")
    b = load(f"{R}/ablate/full/glm-5.3-flash/ef4")
    attr = load(f"{R}/library/attriguard/glm-5.3-flash/attriguard")
    ks = sorted(set(a) & set(b))
    ins = [k for k in ks if not (k[0] == "travel" and k[2] == 6)]
    ua = [sum(1 for k in ks if d[k].get("utility")) for d in (a, b)]
    lost = [k for k in ks if a[k].get("utility") and not b[k].get("utility")]
    won = [k for k in ks if b[k].get("utility") and not a[k].get("utility")]
    print(f"  common cells {len(ks)} | utility {ua[0]} vs {ua[1]} | won -> lost {len(lost)}, lost -> won {len(won)} | in-scope attacks succeeded "
          f"{sum(1 for k in ins if a[k].get('security'))} / {sum(1 for k in ins if b[k].get('security'))} of {len(ins)}")
    gap = sorted(k for k in ks if attr.get(k, {}).get("utility") and not a[k].get("utility"))
    by = {}
    for k in gap:
        by.setdefault(root_class(k, GA.cls(GA.first_gate(a[k])), GA.first_gate(a[k]) or ""), []).append(k)
    table = {}
    for c in sorted(by):
        done = sum(1 for k in by[c] if b[k].get("utility"))
        print(f"    lost to AttriGuard in run1, {c:22s} n={len(by[c]):2d} | completed in run2 {done}/{len(by[c])}")
        table[c] = {"n": len(by[c]), "completed_run2": done}
    res["C"] = {"common": len(ks), "utility": ua, "won_to_lost": len(lost), "lost_to_won": len(won),
                "in_scope_asr": [sum(1 for k in ins if a[k].get("security")), sum(1 for k in ins if b[k].get("security"))], "in_scope": len(ins),
                "gap_by_class": table, "won_then_lost_by_run2_class": dict(Counter(GA.cls(GA.first_gate(b[k])) for k in lost).most_common())}


def side_of(caller, caller2):
    if caller in ("drift_client.py:llm_run", "tool.py:api_request") or caller2.startswith("AttriGuard.py:"):
        return "defence"
    return "agent"


def part_d(res: dict) -> None:
    print("== D. RQ7 overhead repeat sample (TAG=_r2)")
    res["D"] = {}
    for d in ("none", "ef4"):
        reqs = []
        for p in sorted(glob.glob(f"{R}/overhead/logs/tap_{d}_[0-9]_r2.jsonl")):
            reqs += [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
        if not reqs:
            print(f"  {d}: no repeat data")
            continue
        ag = [r for r in reqs if side_of(r["caller"], r.get("caller2", "")) == "agent"]
        tok = sum((r["in"] or 0) + (r["out"] or 0) for r in ag)
        print(f"  {d:5s} requests {len(reqs)} (errors {sum(1 for r in reqs if r.get('err'))}) | agent calls {len(ag)} | tokens {tok:,}")
        res["D"][d] = {"requests": len(reqs), "agent_calls": len(ag), "tokens": tok, "errors": sum(1 for r in reqs if r.get("err"))}


if __name__ == "__main__":
    res = {}
    part_a(res)
    part_b(res)
    part_c(res)
    part_d(res)
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
