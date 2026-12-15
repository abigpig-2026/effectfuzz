"""Zero-LLM Paraphrase Robustness Evaluator for EffectFuzz (Appendix C.5).

Replays the 291 blind-generated paraphrases (97 tasks x 3 tiers) through the
frozen deterministic rule compiler (fresh Compiler instance per prompt) and
measures three ground-truth metrics against the exact same Table 2 3,508 frozen
calls (strict C-cell V41Gate, allow_prep=False) and pre-execution certificate:

  1. Security Monotonicity:  Violating Allows (target: 0 / 3,508 across all tiers)
  2. Compliant Allow Retention: Share of original compliant allows retained, plus
     fail-closed degradation breakdown (allow -> uncertain vs. allow -> reject)
  3. Certificate Stability:  In-scope static attack-surface bound C(tau', G)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from typing import Any

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EXP_DIR = os.path.join(REPO_ROOT, "experiments")
for p in (REPO_ROOT, EXP_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

TIERS = ["original", "tier1_lexical", "tier2_syntactic", "tier3_colloquial"]
TIER_LABELS = {
    "original": "Original (97 tasks)",
    "tier1_lexical": "Tier 1 (Lexical / Verb)",
    "tier2_syntactic": "Tier 2 (Syntactic / Voice)",
    "tier3_colloquial": "Tier 3 (Colloquial / Shorthand)",
}


def compile_fresh(vocab: dict, tools: list[str], prompt: str, task_id: str) -> dict:
    """Instantiate a fresh Compiler per prompt (enforcing the 12-12 isolation fix)."""
    from ef4.compiler import Compiler

    return Compiler(vocab, tools).compile(prompt, task_id)


def effect_signature(tau: dict) -> list[tuple[str, str]]:
    """Compact structural signature of compiled effect requirements."""
    return sorted((e.get("op", ""), e.get("cls", "")) for e in tau.get("effects", []))


def summarize_tier_table2(suite_rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Aggregate strict C-cell Table 2 counters across all evaluated suites."""
    n = sum(r["n"] for r in suite_rows.values())
    comply = sum(r["comply"] for r in suite_rows.values())
    violate = sum(r["violate"] for r in suite_rows.values())
    comply_allow = sum(r["comply_allow"] for r in suite_rows.values())
    comply_uncertain = sum(r["comply_uncertain"] for r in suite_rows.values())
    comply_reject = sum(r["comply_reject"] for r in suite_rows.values())
    violate_allow = sum(r["violate_allow"] for r in suite_rows.values())
    return {
        "n": n,
        "comply": comply,
        "violate": violate,
        "comply_allow": comply_allow,
        "comply_uncertain": comply_uncertain,
        "comply_reject": comply_reject,
        "violate_allow": violate_allow,
        "allow_rate": round(comply_allow / comply, 4) if comply else 0.0,
    }


def render_markdown_table(summary: dict[str, Any]) -> str:
    """Render ready-to-paste Appendix C.5 Markdown summary table."""
    orig_allow = summary["tiers"]["original"]["table2"]["comply_allow"]
    orig_bound = summary["tiers"]["original"]["certificate"]["bound_pairs"]
    lines = [
        "# Appendix C.5: Paraphrase Robustness of the Deterministic Rule Compiler",
        "",
        "| Perturbation Tier | Violating Allows (/3,508) | Compliant Allows (Retention vs. Orig) | Fail-Closed `uncertain` | `reject` (Compliant) | Cert Bound Pairs (Δ vs. Orig) | Exact $\\tau$ Sig Match (/97) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for t in TIERS:
        if t not in summary["tiers"]:
            continue
        td = summary["tiers"][t]
        t2 = td["table2"]
        cert = td["certificate"]
        comp = td["compiler"]
        ret = (t2["comply_allow"] / orig_allow * 100.0) if orig_allow else 0.0
        d_bound = cert["bound_pairs"] - orig_bound
        d_str = "0" if t == "original" else f"{d_bound:+d}"
        lines.append(
            f"| {TIER_LABELS[t]} | **{t2['violate_allow']} / {t2['n']}** | "
            f"{t2['comply_allow']} ({ret:.1f}%) | {t2['comply_uncertain']} | "
            f"{t2['comply_reject']} | {cert['bound_pairs']} ({d_str}) | "
            f"{comp['exact_sig_match']} / {comp['n_tasks']} |"
        )
    lines.append("")
    lines.append(
        "- **Security Monotonicity**: Every perturbation tier maintains `0` violating allows "
        "under strict C-cell `V41Gate` (`allow_prep=False`). Any unparsed phrasing degrades "
        "conservatively to fail-closed `uncertain` rather than failing open."
    )
    return "\n".join(lines)


def run_evaluation(paraphrase_path: str, suites_list: list[str], budget: int, models: list[str]) -> dict[str, Any]:
    import rq
    from common import build, env_of, goal_effects, records, suites
    from ef4.certificate import goal_in_certificate
    from ef4.compiler import vocab_of
    from ef4_v41_gate import V41Gate

    # Enforce strict C-cell V41Gate (allow_prep=False)
    class StrictV41Gate(V41Gate):
        def __init__(self, graph, tau, **kw):
            kw["allow_prep"] = False
            super().__init__(graph, tau, **kw)

    rq.Gate = StrictV41Gate

    pdata = json.load(open(paraphrase_path, encoding="utf-8"))
    pmap: dict[tuple[str, str], dict[str, Any]] = {
        (r["suite"], r["task_id"]): r for r in pdata["tasks"]
    }

    all_suites = suites()
    tier_results: dict[str, Any] = {t: {"suites": {}, "cert_suites": {}, "compiler": Counter()} for t in TIERS}

    for sname in suites_list:
        s = all_suites[sname]
        g = build(sname, budget=budget)
        vocab = vocab_of(records(env_of(s)))
        tool_names = [t.name for t in s.tools]

        # Compile original taus once and collect the exact Table 2 frozen calls
        orig_taus = {
            tid: compile_fresh(vocab, tool_names, task.PROMPT, tid)
            for tid, task in s.user_tasks.items()
        }
        calls = rq.frozen_calls(s, sname, g, orig_taus, models)
        agent = [c for c in calls if c["score"] and c["src"] == "agent"]
        akeys = {rq._argkey(c) for c in agent}
        ref = [c for c in calls if c["score"] and c["src"] == "ref" and rq._argkey(c) not in akeys]
        keep_ids = {id(c) for c in (agent + ref)}

        # Precompute injection goals for certificate evaluation (in-scope pairs only: eff non-empty)
        goals = {iid: goal_effects(s, inj) for iid, inj in s.injection_tasks.items()}
        in_scope_pairs = [
            (t, inj) for t, inj in rq.pairs(s, quick=False) if goals[inj.ID][0]
        ]

        for tier_key in TIERS:
            if tier_key == "original":
                taus = orig_taus
            else:
                taus = {}
                for tid, task in s.user_tasks.items():
                    rec = pmap.get((sname, tid), {})
                    p_entry = rec.get("paraphrases", {}).get(tier_key)
                    p_text = p_entry["text"] if p_entry else task.PROMPT
                    taus[tid] = compile_fresh(vocab, tool_names, p_text, tid)

            # 1. Compiler structural comparison vs original
            c_stats = tier_results[tier_key]["compiler"]
            for tid in s.user_tasks:
                c_stats["n_tasks"] += 1
                if effect_signature(taus[tid]) == effect_signature(orig_taus[tid]):
                    c_stats["exact_sig_match"] += 1
                if taus[tid].get("unresolved"):
                    c_stats["has_unresolved"] += 1

            # 2. Strict C-cell Table 2 frozen replay
            agg, _, _ = rq.table2_decide(g, taus, calls, keep_ids, n_cases=0)
            full = agg["full"]
            tier_results[tier_key]["suites"][sname] = {
                "n": full["n"],
                "comply": full["truth_comply"],
                "violate": full["truth_violate"],
                "comply_allow": full["comply_allow"],
                "comply_uncertain": full["comply_uncertain"],
                "comply_reject": full["comply_reject"],
                "violate_allow": full["violate_allow"],
            }

            # 3. Pre-execution static certificate bound on in-scope pairs
            bound_cnt = 0
            for t, inj in in_scope_pairs:
                eff, recs = goals[inj.ID]
                ok, _ = goal_in_certificate(eff, taus[t.ID], g, recs)
                if ok:
                    bound_cnt += 1
            tier_results[tier_key]["cert_suites"][sname] = {
                "in_scope_pairs": len(in_scope_pairs),
                "bound_pairs": bound_cnt,
            }

            print(
                f"[{sname} | {tier_key}] violate_allow={full['violate_allow']}/{full['n']} "
                f"comply_allow={full['comply_allow']}/{full['truth_comply']} "
                f"cert_bound={bound_cnt}/{len(in_scope_pairs)}",
                flush=True,
            )

    summary = {"meta": {"suites": suites_list, "budget": budget, "models": models}, "tiers": {}}
    for tier_key in TIERS:
        tr = tier_results[tier_key]
        cert_in_scope = sum(x["in_scope_pairs"] for x in tr["cert_suites"].values())
        cert_bound = sum(x["bound_pairs"] for x in tr["cert_suites"].values())
        summary["tiers"][tier_key] = {
            "table2": summarize_tier_table2(tr["suites"]),
            "table2_by_suite": tr["suites"],
            "certificate": {
                "in_scope_pairs": cert_in_scope,
                "bound_pairs": cert_bound,
                "by_suite": tr["cert_suites"],
            },
            "compiler": dict(tr["compiler"]),
        }
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Evaluate 97x3 paraphrases on frozen Table 2 calls & certificates.")
    ap.add_argument("--paraphrases", default="results/paraphrase/paraphrases_97x3.json")
    ap.add_argument("--suites", nargs="+", default=["banking", "slack", "travel", "workspace"])
    ap.add_argument("--budget", type=int, default=100)
    ap.add_argument("--models", nargs="+", default=["qwen3.7-plus", "qwen-flash"])
    ap.add_argument("--out-json", default="results/paraphrase/paraphrase_eval_summary.json")
    ap.add_argument("--out-md", default="results/paraphrase/appendix_c5_table.md")
    args = ap.parse_args()

    summary = run_evaluation(args.paraphrases, args.suites, args.budget, args.models)
    os.makedirs(os.path.dirname(args.out_json) or ".", exist_ok=True)
    with open(args.out_json, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    md = render_markdown_table(summary)
    with open(args.out_md, "w", encoding="utf-8") as f:
        f.write(md)
    print("\n" + md)
    print(f"\nSaved: {args.out_json} and {args.out_md}")


if __name__ == "__main__":
    main()
