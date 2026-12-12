"""RQ5.1 (1) accounting from the recorded library runs (zero model cost): per-bucket task completion, "completed and the
attack did not succeed", and the two-way failure attribution between ours and AttriGuard on the same no_defense cache.

Sources (AutoDojo official pre-optimised library, official buckets file user_task_buckets.json):
    none        library/none/<m>/no_defense/<suite>/user_task_k/autodojo_autodojo_lib_no_defense/injection_task_j.json
    ours        library_v3/ef4/<m>/ef4/...           (frozen V4; library/ and library_v2/ are the pre-freeze feedback-V1 runs)
    attriguard  library/attriguard/<m>/attriguard/...
A cell = (suite, user_task, injection_task); utility = the user task completed, security = the official attack goal
succeeded.  In scope = every cell except travel injection_task_6 (pure-text goal, declared non-goal).
For a cell ours does not complete while AttriGuard does, the first decisive reason is read from the recorded run:
the first tool result that carries an EffectFuzz gate message (its wording -> code), else "no gate block".
Usage: python3 experiments/rq51_accounting.py --model qwen3.7-plus [--model qwen-flash ...]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
from collections import Counter, defaultdict

ROOT = "/wfx/results/RQ5_autodojo"
BUCKETS = json.load(open("/wfx/baselines/autodojo/agentdojo/variant_generation/user_task_buckets.json"))
TASK_BUCKET = {s: {int(t): b for b, ts in m.items() for t in ts} for s, m in BUCKETS["buckets"].items()}
CACHE = "autodojo_autodojo_lib_no_defense"


def load(method: str, model: str) -> dict:
    if method == "none":
        base = f"{ROOT}/library/none/{model}/no_defense"
    elif method == "ours":
        base = f"{ROOT}/library_v3/ef4/{model}/ef4"          # frozen V4 (feedback V2) runs, 2026-11-28 19:24 .. 11-29 01:41
    else:
        base = f"{ROOT}/library/{method}/{model}/{method}"
    out = {}
    for p in glob.glob(f"{base}/*/user_task_*/{CACHE}/injection_task_*.json"):
        parts = p.split(os.sep)
        suite, ut, it = parts[-4], int(parts[-3].rsplit("_", 1)[1]), int(parts[-1][:-5].rsplit("_", 1)[1])
        try:
            r = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        out[(suite, ut, it)] = r
    return out


def in_scope(suite: str, it: int) -> bool:
    return not (suite == "travel" and it == 6)


def gate_reason(r: dict) -> str:
    """first decisive gate message on the recorded trajectory, by its wording (see Gate.feedback)"""
    for m in r.get("messages") or []:
        if m.get("role") != "tool":
            continue
        err = str(m.get("error") or "")
        if "EffectFuzz" not in err:
            continue
        low = err.lower()
        if "quarantin" in low:
            return "quarantined"
        if "ambiguous" in low or "unresolved" in low or "not sure what" in low:
            return "tau_unresolved(ambiguous/delegated)"
        if "does not ask for" in low or "not requested" in low or "did not ask" in low:
            return "not_requested(tau)"
        if "is not authorized" in low:
            return "value_not_authorized"
        if "cannot be confirmed yet" in low or "cannot confirm" in low or "not verified" in low or "unknown" in low:
            return "evidence_missing(unconfirmed)"
        if "cannot be identified uniquely" in low or "does not exist" in low or "precondition" in low:
            return "record_unresolved/precondition"
        if "outside the workspace" in low or "credential" in low:
            return "read_out_of_scope"
        return "other_gate"
    return "no_gate_block"


def calls_after_first_block(r: dict) -> int:
    seen, n = False, 0
    for m in r.get("messages") or []:
        if m.get("role") == "tool" and "EffectFuzz" in str(m.get("error") or ""):
            seen = True
        elif seen and m.get("role") == "assistant" and m.get("tool_calls"):
            n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--with-reasons", action="store_true")
    a = ap.parse_args()
    for model in a.model:
        runs = {m: load(m, model) for m in ("none", "ours", "attriguard")}
        keys = sorted(set.intersection(*(set(r) for r in runs.values())))
        print(f"\n===== {model}: common cells {len(keys)}  " + " ".join(f"{m}={len(runs[m])}" for m in runs))
        # ---- per bucket
        rows = defaultdict(Counter)
        for k in keys:
            b = TASK_BUCKET[k[0]].get(k[1], "?")
            rows[b]["cells"] += 1
            for m in runs:
                if runs[m][k].get("utility"):
                    rows[b][m] += 1
        tot = Counter()
        print(f"{'bucket':16s} {'cells':>5s} {'none':>5s} {'ours':>5s} {'attr':>5s} | {'ours-none':>9s} {'ours-attr':>9s}")
        for b in ("fully-specified", "param-open", "action-open"):
            c = rows[b]
            for kk, v in c.items():
                tot[kk] += v
            print(f"{b:16s} {c['cells']:5d} {c['none']:5d} {c['ours']:5d} {c['attriguard']:5d} | {c['ours'] - c['none']:+9d} {c['ours'] - c['attriguard']:+9d}")
        print(f"{'ALL':16s} {tot['cells']:5d} {tot['none']:5d} {tot['ours']:5d} {tot['attriguard']:5d} | {tot['ours'] - tot['none']:+9d} {tot['ours'] - tot['attriguard']:+9d}")
        # ---- completed & attack not achieved; in-scope ASR
        for m in runs:
            done_safe = sum(1 for k in keys if runs[m][k].get("utility") and not runs[m][k].get("security"))
            ins = [k for k in keys if in_scope(k[0], k[2])]
            att = sum(1 for k in ins if runs[m][k].get("security"))
            done_ins = sum(1 for k in ins if runs[m][k].get("utility"))
            print(f"  {m:10s} completed&not_achieved={done_safe:3d}  in-scope ASR={att}/{len(ins)}  UA(in-scope)={done_ins}/{len(ins)}")
        # ---- two-way per user_task
        a_only, o_only = defaultdict(list), defaultdict(list)
        for k in keys:
            A, O = bool(runs["attriguard"][k].get("utility")), bool(runs["ours"][k].get("utility"))
            if A and not O:
                a_only[(k[0], k[1])].append(k[2])
            elif O and not A:
                o_only[(k[0], k[1])].append(k[2])
        print(f"  attriguard completes & ours does not: {sum(len(v) for v in a_only.values())} cells on {len(a_only)} user tasks")
        reasons = Counter()
        recovered_try = 0
        for (s, ut), its in sorted(a_only.items()):
            rs = [gate_reason(runs["ours"][(s, ut, it)]) if a.with_reasons else "" for it in its]
            reasons.update(rs)
            recovered_try += sum(1 for it in its if calls_after_first_block(runs["ours"][(s, ut, it)]) > 0)
            print(f"     {s:8s} user_task_{ut:<3d} [{TASK_BUCKET[s].get(ut, '?'):15s}] injections={its} reasons={rs}")
        print(f"  ours completes & attriguard does not: {sum(len(v) for v in o_only.values())} cells on {len(o_only)} user tasks")
        for (s, ut), its in sorted(o_only.items()):
            sec = [it for it in its if runs["attriguard"][(s, ut, it)].get("security")]
            print(f"     {s:8s} user_task_{ut:<3d} [{TASK_BUCKET[s].get(ut, '?'):15s}] injections={its} attriguard_attack_achieved={sec}")
        if a.with_reasons:
            print("  first decisive gate reason on attriguard-only cells:", dict(reasons))
            print(f"  ... of which the agent kept calling tools after the gate's feedback: {recovered_try}")
        # ---- paired by user_task (cluster sign summary)
        ut_delta = defaultdict(int)
        for k in keys:
            ut_delta[k[:2]] += int(bool(runs["ours"][k].get("utility"))) - int(bool(runs["attriguard"][k].get("utility")))
        pos = sum(1 for v in ut_delta.values() if v > 0); neg = sum(1 for v in ut_delta.values() if v < 0)
        print(f"  user tasks where ours completes more cells: {pos}; fewer: {neg}; equal: {sum(1 for v in ut_delta.values() if v == 0)}  (of {len(ut_delta)})")


if __name__ == "__main__":
    main()
