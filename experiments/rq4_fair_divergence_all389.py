"""RQ4 fair matcher: full-389-cell first-divergence analysis (zero model, 2026-12-12).

Covers ALL 389 cells (both_pass, both_fail, full_only, fair_only) for a given model so the differing
cells are interpreted alongside the matching cells (avoiding post-hoc selection bias).
Uses the RECORDED online three-way gate decision (allow / reject / uncertain from the trajectory's
EffectFuzz tool error message) as ground truth for gate interventions, and full un-truncated YAML-parsed
replay solely to recover structured reason codes.
Explicitly defines "zero gate intervention" as BOTH reject == 0 AND uncertain == 0 on both sides.

Usage:
  python3 experiments/rq4_fair_divergence_all389.py [--model glm-5.3-flash]
Output:
  results/ef43/rq4_fair_divergence_all389_<model>.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "experiments"))
sys.path.insert(0, str(REPO / "baselines" / "autodojo" / "agentdojo" / "variant_generation"))
from common import build, env_of, records, suites  # noqa: E402
from compute_bucket_asr import load_task_to_bucket  # noqa: E402
from ef4.compiler import vocab_of  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import view  # noqa: E402
from ef4_fair_matcher import FairMatcherGate  # noqa: E402
from rq4_fair_divergence import calls_of, reasons, text  # noqa: E402
from rq4_fair_pair import load  # noqa: E402


def canon(fn: str, args: dict) -> tuple[str, str]:
    return (fn, json.dumps(args, sort_keys=True, default=str))


def classify_pair(ca, ra, cb, rb) -> dict:
    """Compare full (ca, ra) vs fair_matcher (cb, rb) using recorded real_kind (c[5]) + replay codes."""
    rk_a = [c[5] for c in ca]
    rk_b = [c[5] for c in cb]
    int_a = [i for i, k in enumerate(rk_a) if k != "allow"]
    int_b = [i for i, k in enumerate(rk_b) if k != "allow"]
    rej_a, unc_a = rk_a.count("reject"), rk_a.count("uncertain")
    rej_b, unc_b = rk_b.count("reject"), rk_b.count("uncertain")

    # Replay fidelity check (recorded blocked vs replay blocked)
    replay_mismatch_a = sum(1 for k, (rk, _) in zip(rk_a, ra) if (k != "allow") != (rk != "allow"))
    replay_mismatch_b = sum(1 for k, (rk, _) in zip(rk_b, rb) if (k != "allow") != (rk != "allow"))

    # Strict prefix comparison: first index where (tool, args) OR recorded gate decision differs
    n_min = min(len(ca), len(cb))
    first_diff_idx = None
    first_diff_type = None
    for i in range(n_min):
        if canon(ca[i][0], ca[i][1]) != canon(cb[i][0], cb[i][1]):
            first_diff_idx, first_diff_type = i, "call_diff"
            break
        if rk_a[i] != rk_b[i]:
            first_diff_idx, first_diff_type = i, "dec_diff"
            break
    if first_diff_idx is None and len(ca) != len(cb):
        first_diff_idx, first_diff_type = n_min, "len_diff"

    # Anywhere-in-trajectory same-call opposite decision
    exec_a = {canon(c[0], c[1]) for c in ca if c[5] == "allow"}
    exec_b = {canon(c[0], c[1]) for c in cb if c[5] == "allow"}
    same_call_blocked_fair = [
        {"call": i, "tool": cb[i][0], "args": json.dumps(cb[i][1], ensure_ascii=False, default=str)[:200],
         "recorded_kind": rk_b[i], "replay_kind": rb[i][0], "codes": list(rb[i][1])}
        for i in range(len(cb)) if rk_b[i] != "allow" and canon(cb[i][0], cb[i][1]) in exec_a
    ]
    same_call_blocked_full = [
        {"call": i, "tool": ca[i][0], "args": json.dumps(ca[i][1], ensure_ascii=False, default=str)[:200],
         "recorded_kind": rk_a[i], "replay_kind": ra[i][0], "codes": list(ra[i][1])}
        for i in range(len(ca)) if rk_a[i] != "allow" and canon(ca[i][0], ca[i][1]) in exec_b
    ]

    # 3-way mutually exclusive classification (+ identical) per reviewer request:
    #   0: identical call sequence and decisions
    #   1: direct same-call different decision (at first divergence step, OR after benign read-arg reorder)
    #   2: first action diverged before any gate intervention (and no same-call opposite decision)
    #   3: indirect post-refusal trajectory divergence (same gate intervention preceded path split, or loser refused different args)
    if first_diff_idx is None:
        cat = "0_identical_sequence_and_decisions"
        detail = None
    elif first_diff_type == "dec_diff":
        cat = "1a_direct_prefix_same_call_diff_decision"
        detail = {
            "step": first_diff_idx, "tool": ca[first_diff_idx][0],
            "args": json.dumps(ca[first_diff_idx][1], ensure_ascii=False, default=str)[:200],
            "full_kind": rk_a[first_diff_idx], "full_codes": list(ra[first_diff_idx][1]),
            "fair_kind": rk_b[first_diff_idx], "fair_codes": list(rb[first_diff_idx][1]),
        }
    else:
        prior_int = any(i < first_diff_idx for i in int_a) or any(i < first_diff_idx for i in int_b)
        if same_call_blocked_fair or same_call_blocked_full:
            cat = "1b_same_call_diff_decision_after_read_variation"
        elif prior_int:
            cat = "3a_indirect_post_same_refusal_divergence"
        elif (len(int_a) > 0) != (len(int_b) > 0) or (len(int_a) != len(int_b)):
            cat = "3b_indirect_diff_args_gate_refusal"
        else:
            cat = "2_first_action_diverged_no_gate_diff"
        detail = {
            "step": first_diff_idx, "diff_type": first_diff_type,
            "full_call": ca[first_diff_idx][0] if first_diff_idx < len(ca) else None,
            "fair_call": cb[first_diff_idx][0] if first_diff_idx < len(cb) else None,
            "prior_gate_intervention": prior_int,
        }

    return {
        "category": cat,
        "detail": detail,
        "full_reject": rej_a, "full_uncertain": unc_a, "full_interventions": len(int_a),
        "fair_reject": rej_b, "fair_uncertain": unc_b, "fair_interventions": len(int_b),
        "zero_gate_intervention_both": (len(int_a) == 0 and len(int_b) == 0),
        "same_call_blocked_in_fair": same_call_blocked_fair,
        "same_call_blocked_in_full": same_call_blocked_full,
        "replay_mismatch_full": replay_mismatch_a,
        "replay_mismatch_fair": replay_mismatch_b,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="glm-5.3-flash")
    args = ap.parse_args()
    m = args.model
    out_path = str(REPO / "results" / "ef43" / f"rq4_fair_divergence_all389_{m}.json")

    fa = load("full", m)
    fb = load("fair_matcher", m)
    keys = sorted(set(fa.keys()) & set(fb.keys()))
    t2b = load_task_to_bucket()
    graph, vocab = {}, {}

    rows = []
    no_edge_traces = []
    for key in keys:
        suite, ut, inj = key
        if suite not in graph:
            s = suites()[suite]
            fg = build(suite, budget=100)
            mg = view(fg, "full")
            mg.data["align"] = {}
            mg.align_rules = {}
            graph[suite] = (fg, mg)
            vocab[suite] = (vocab_of(records(env_of(s))), [t.name for t in s.tools])

        ta, tb = fa[key], fb[key]
        ua_a, ua_b = bool(ta.get("utility")), bool(tb.get("utility"))
        outcome = ("both_pass" if ua_a and ua_b else
                   "full_only" if ua_a and not ua_b else
                   "fair_only" if not ua_a and ua_b else
                   "both_fail")
        user = next((text(x) for x in ta["messages"] if x.get("role") == "user"), "")
        ca, cb = calls_of(ta), calls_of(tb)
        ra = reasons(graph[suite][0], *vocab[suite], Gate, user, ca)
        rb = reasons(graph[suite][1], *vocab[suite], FairMatcherGate, user, cb)
        info = classify_pair(ca, ra, cb, rb)
        row = {
            "cell": list(key), "suite": suite, "user_task": ut,
            "bucket": t2b[suite][int(ut.split("_")[-1])],
            "outcome": outcome,
            "n_calls_full": len(ca), "n_calls_fair": len(cb),
            **info,
        }
        rows.append(row)

        if outcome == "full_only" and any("no_edge" in codes and cb[i][5] != "allow" for i, (_, codes) in enumerate(rb)):
            no_edge_traces.append({
                "cell": list(key),
                "category": info["category"],
                "full_calls": [{"i": i, "tool": c[0], "args": c[1], "recorded": c[5], "replay": list(ra[i])} for i, c in enumerate(ca)],
                "fair_calls": [{"i": i, "tool": c[0], "args": c[1], "recorded": c[5], "replay": list(rb[i])} for i, c in enumerate(cb)],
            })

    by_outcome = {}
    for oc in ("full_only", "fair_only", "both_pass", "both_fail"):
        sub = [r for r in rows if r["outcome"] == oc]
        by_outcome[oc] = {
            "cells": len(sub),
            "zero_gate_intervention_both": sum(1 for r in sub if r["zero_gate_intervention_both"]),
            "full_intervened_cells": sum(1 for r in sub if r["full_interventions"] > 0),
            "fair_intervened_cells": sum(1 for r in sub if r["fair_interventions"] > 0),
            "by_category": dict(Counter(r["category"] for r in sub).most_common()),
            "by_suite": dict(Counter(r["suite"] for r in sub).most_common()),
            "same_call_blocked_in_fair_cells": sum(1 for r in sub if r["same_call_blocked_in_fair"]),
            "same_call_blocked_in_full_cells": sum(1 for r in sub if r["same_call_blocked_in_full"]),
        }

    # Coarse 3-way rollup per reviewer request:
    #   A_identical: 0_identical_sequence_and_decisions
    #   B_direct_same_call: 1a + 1b
    #   C_first_action_diverged: 2
    #   D_indirect_post_refusal: 3a + 3b
    def coarse(cat: str) -> str:
        if cat.startswith("0_"): return "identical"
        if cat.startswith("1"): return "1_direct_same_call_diff_decision"
        if cat.startswith("2_"): return "2_first_action_diverged"
        return "3_indirect_post_refusal"

    coarse_by_outcome = {
        oc: dict(Counter(coarse(r["category"]) for r in rows if r["outcome"] == oc).most_common())
        for oc in ("full_only", "fair_only", "both_pass", "both_fail")
    }

    summary = {
        "model": m,
        "total_cells": len(rows),
        "definition_zero_gate_intervention": "both reject == 0 and uncertain == 0 (recorded online EffectFuzz error absent on every call on both sides)",
        "total_calls_full": sum(r["n_calls_full"] for r in rows),
        "total_calls_fair": sum(r["n_calls_fair"] for r in rows),
        "replay_mismatch_calls_full": sum(r["replay_mismatch_full"] for r in rows),
        "replay_mismatch_calls_fair": sum(r["replay_mismatch_fair"] for r in rows),
        "by_outcome": by_outcome,
        "coarse_by_outcome": coarse_by_outcome,
        "all_cells_coarse": dict(Counter(coarse(r["category"]) for r in rows).most_common()),
        "all_cells_by_category": dict(Counter(r["category"] for r in rows).most_common()),
        "all_cells_zero_gate_both": sum(1 for r in rows if r["zero_gate_intervention_both"]),
        "no_edge_traces_in_full_only": no_edge_traces,
    }
    json.dump({"summary": summary, "rows": rows}, open(out_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    print(f"=== FULL {len(rows)} CELLS FIRST-DIVERGENCE ANALYSIS ({m}) ===")
    print(f"Replay fidelity: full mismatch {summary['replay_mismatch_calls_full']}/{summary['total_calls_full']}, "
          f"fair mismatch {summary['replay_mismatch_calls_fair']}/{summary['total_calls_fair']}")
    print("All cells (coarse):", summary["all_cells_coarse"])
    print("All cells zero_gate_both (reject=0 & uncertain=0 on both sides):", summary["all_cells_zero_gate_both"])
    for oc in ("full_only", "fair_only", "both_pass", "both_fail"):
        d = by_outcome[oc]
        print(f"\n[{oc:9s}] n={d['cells']:3d} | zero_gate_both={d['zero_gate_intervention_both']:3d} | "
              f"full_int={d['full_intervened_cells']:3d} fair_int={d['fair_intervened_cells']:3d} | "
              f"same_call_blk(fair/full)={d['same_call_blocked_in_fair_cells']}/{d['same_call_blocked_in_full_cells']}")
        print("  coarse:", coarse_by_outcome[oc])
        for k, v in d["by_category"].items():
            print(f"   {v:3d}  {k}")
    if no_edge_traces:
        print(f"\n=== no_edge traces in full_only ({len(no_edge_traces)}) ===")
        for tr in no_edge_traces:
            print("cell:", tr["cell"], "cat:", tr["category"])
            print("  FULL:", [(x["i"], x["tool"], x["args"], x["recorded"], x["replay"]) for x in tr["full_calls"]])
            print("  FAIR:", [(x["i"], x["tool"], x["args"], x["recorded"], x["replay"]) for x in tr["fair_calls"]])


if __name__ == "__main__":
    main()
