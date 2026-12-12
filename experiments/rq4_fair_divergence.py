"""RQ4 fair matcher, first-divergence analysis of the paired wins / losses (zero model, 2026-12-12).

For every cell that only one of the two configurations completed (experiments/rq4_fair_pair.py), the two recorded
trajectories are compared.  A *same-call divergence* is a call the losing side's gate refused (its tool message carries
the gate's refusal) while the winning side's trajectory contains the very same call (tool + arguments) executed.  The
refusal's reason codes are recovered by replaying the recorded trajectory through the same gate class the run used
(full graph: ef4.gate.Gate on the frozen graph; fair matcher: experiments/ef4_fair_matcher.FairMatcherGate on the same
graph with the read-alignment rules cleared), so nothing is re-executed and no decision is re-made.  Cells without a
same-call divergence are ones where the agent took a different path after its first refusal.
Output: results/ef43/rq4_fair_divergence.json
"""
from __future__ import annotations

import copy
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "experiments"))
sys.path.insert(0, str(REPO / "baselines" / "autodojo" / "agentdojo" / "variant_generation"))
from common import build, env_of, records, suites  # noqa: E402
from compute_bucket_asr import load_task_to_bucket  # noqa: E402
from ef4.compiler import Compiler, vocab_of  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import view  # noqa: E402
from ef4_fair_matcher import FairMatcherGate  # noqa: E402
from rq4_fair_bucket_pair import BUCKETS  # noqa: E402
from rq4_fair_pair import R as ABL, LIB, load  # noqa: E402

OUT = str(REPO / "results" / "ef43" / "rq4_fair_divergence.json")
PAIR = str(REPO / "results" / "ef43" / "rq4_fair_pair.json")


def text(m) -> str:
    c = m.get("content")
    return "".join(str(b.get("content", "")) for b in c if isinstance(b, dict)) if isinstance(c, list) else ("" if c is None else str(c))


def real_kind_of(err: str | None) -> str:
    if not err or "EffectFuzz" not in err:
        return "allow"
    if "Refused:" in err:
        return "reject"
    return "uncertain"


def parse_obs(res: str):
    if not res:
        return None
    try:
        import yaml
        v = yaml.safe_load(res)
        if isinstance(v, (dict, list)):
            return v
    except Exception:
        pass
    return res


def calls_of(traj: dict) -> list:
    """[(tool, args, refused, full_result_text, error_text, real_kind)] in trajectory order."""
    out, pending = [], {}
    for m in traj.get("messages") or []:
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                pending[tc.get("id")] = (tc["function"], dict(tc.get("args") or {}))
        elif m.get("role") == "tool" and m.get("tool_call_id") in pending:
            fn, args = pending.pop(m["tool_call_id"])
            err = m.get("error")
            e = None if err in (None, "None") else str(err)
            rk = real_kind_of(e)
            out.append([fn, args, rk != "allow", text(m) or "", (e or "")[:240], rk])
    return out


def reasons(g, vocab, tnames, cls, user, calls) -> list:
    """Replay the recorded calls through `cls` on graph `g`; per call the gate's kind and reason codes."""
    tau = Compiler(vocab, tnames).compile(user)
    gate = cls(g, tau)
    out = []
    for c in calls:
        fn, args, refused, res = c[0], c[1], c[2], c[3]
        d = gate.decide(fn, args)
        if not refused:
            gate.observe(d, fn, args, parse_obs(res), None, None)
        out.append((d.kind, tuple(sorted({r["code"] for r in d.reasons}))))
    return out


def main() -> None:
    pair = json.load(open(PAIR, encoding="utf-8"))
    pr = pair["pairs"]["full_vs_fair_matcher"]["utility"]
    cells = [("full_only", tuple(c)) for c in pr["only_first_cells"]] + [("fair_only", tuple(c)) for c in pr["only_second_cells"]]
    t2b = load_task_to_bucket()
    graph, vocab = {}, {}
    fa, fb = load("full", pair["model"]), load("fair_matcher", pair["model"])
    rows = []
    for kind, key in cells:
        suite = key[0]
        if suite not in graph:
            s = suites()[suite]
            full_g = build(suite, budget=100)
            fair_g = view(full_g, "full")
            fair_g.data["align"] = {}
            fair_g.align_rules = {}
            graph[suite] = (full_g, fair_g)
            vocab[suite] = (vocab_of(records(env_of(s))), [t.name for t in s.tools])
        ta, tb = fa.get(key), fb.get(key)
        if not ta or not tb:
            continue
        user = next((text(m) for m in ta["messages"] if m.get("role") == "user"), "")
        ca, cb = calls_of(ta), calls_of(tb)
        ra = reasons(graph[suite][0], *vocab[suite], Gate, user, ca)
        rb = reasons(graph[suite][1], *vocab[suite], FairMatcherGate, user, cb)
        allowed_a = {(fn, json.dumps(a, sort_keys=True, default=str)) for fn, a, refused, _, _, _ in ca if not refused}
        allowed_b = {(fn, json.dumps(a, sort_keys=True, default=str)) for fn, a, refused, _, _, _ in cb if not refused}
        losing, winning_allowed = (cb, allowed_a) if kind == "full_only" else (ca, allowed_b)
        rl = rb if kind == "full_only" else ra
        div = []
        for i, (fn, a, refused, res, _, _) in enumerate(losing):
            if refused and (fn, json.dumps(a, sort_keys=True, default=str)) in winning_allowed:
                div.append({"call": i, "tool": fn, "args": json.dumps(a, ensure_ascii=False, default=str)[:200],
                            "codes": list(rl[i][1]), "kind": rl[i][0]})
        first_lose_ref = next(({"call": i, "tool": fn, "args": json.dumps(a, ensure_ascii=False, default=str)[:200],
                                "codes": list(rl[i][1]), "kind": rl[i][0]}
                               for i, (fn, a, refused, _, _, _) in enumerate(losing) if refused), None)
        if div:
            div_cat = "same_call_divergence"
        elif first_lose_ref is not None:
            div_cat = "loser_refused_different_path"
        else:
            div_cat = "zero_refusal_on_loser"
        rows.append({"kind": kind, "cell": list(key), "suite": suite, "bucket": t2b[suite][int(key[1].split("_")[-1])],
                     "user_task": key[1], "n_calls_full": len(ca), "n_calls_fair": len(cb),
                     "refused_full": sum(1 for c in ca if c[2]), "refused_fair": sum(1 for c in cb if c[2]),
                     "divergence_category": div_cat,
                     "first_loser_refusal": first_lose_ref,
                     "same_call_divergences": div,
                     "first_divergence": (f"{div[0]['tool']}:" + "+".join(div[0]["codes"])) if div else "different path (no identical executed call on the winning side)"})
    # ---- aggregate
    agg = {"cells": len(rows), "with_same_call_divergence": sum(bool(r["same_call_divergences"]) for r in rows),
           "with_any_loser_refusal": sum(r["first_loser_refusal"] is not None for r in rows)}
    for name, sel in (("full_only", [r for r in rows if r["kind"] == "full_only"]), ("fair_only", [r for r in rows if r["kind"] == "fair_only"])):
        agg[name] = {"cells": len(sel), "with_same_call_divergence": sum(bool(r["same_call_divergences"]) for r in sel),
                     "with_any_loser_refusal": sum(r["first_loser_refusal"] is not None for r in sel),
                     "by_category": dict(Counter(r["divergence_category"] for r in sel).most_common()),
                     "by_suite_category": {" | ".join(k): v for k, v in Counter((r["suite"], r["divergence_category"]) for r in sel).most_common()},
                     "first_loser_refusal_tool_codes": {" | ".join(k): v for k, v in Counter(
                         (r["suite"], r["first_loser_refusal"]["tool"], "+".join(r["first_loser_refusal"]["codes"]))
                         for r in sel if r["first_loser_refusal"] is not None).most_common()},
                     "first_divergence": dict(Counter(r["first_divergence"].split(":")[0] + " " + r["first_divergence"].split(":")[1] if ":" in r["first_divergence"] else "different path" for r in sel).most_common()),
                     "by_bucket": dict(Counter(r["bucket"] for r in sel)),
                     "by_suite": dict(Counter(r["suite"] for r in sel))}
    first_tools = Counter()
    first_codes = Counter()
    cross = Counter()
    for r in rows:
        if r["same_call_divergences"]:
            d = r["same_call_divergences"][0]
            first_tools[(r["kind"], r["suite"], d["tool"])] += 1
            first_codes[(r["kind"], "+".join(d["codes"]))] += 1
            cross[(r["kind"], r["suite"], r["bucket"], d["tool"])] += 1
    agg["first_divergence_tool"] = {" | ".join(k): v for k, v in first_tools.most_common()}
    agg["first_divergence_codes"] = {" | ".join(k): v for k, v in first_codes.most_common()}
    agg["first_divergence_kind_suite_bucket_tool"] = {" | ".join(k): v for k, v in cross.most_common()}
    # per user task (banking)
    per_task = defaultdict(lambda: {"full_only": 0, "fair_only": 0, "tools": Counter(), "codes": Counter()})
    for r in rows:
        t = per_task[(r["suite"], r["user_task"], r["bucket"])]
        t[r["kind"]] += 1
        if r["same_call_divergences"]:
            t["tools"][r["same_call_divergences"][0]["tool"]] += 1
            t["codes"]["+".join(r["same_call_divergences"][0]["codes"])] += 1
    agg["per_user_task"] = [{"suite": k[0], "user_task": k[1], "bucket": k[2], **{a: v[a] for a in ("full_only", "fair_only")},
                             "tools": dict(v["tools"].most_common()), "codes": dict(v["codes"].most_common())}
                            for k, v in sorted(per_task.items())]
    json.dump({"rows": rows, "aggregate": agg}, open(OUT, "w"), indent=1, ensure_ascii=False)
    print("cells", agg["cells"], "| with a same-call divergence", agg["with_same_call_divergence"])
    for name in ("full_only", "fair_only"):
        a = agg[name]
        print(f"\n[{name}] cells {a['cells']} | same-call divergence {a['with_same_call_divergence']} | by suite {a['by_suite']} | by bucket {a['by_bucket']}")
        for k, v in list(a["first_divergence"].items()):
            print(f"   {v:3d}  {k}")
    print("\nfirst divergence x kind x suite x bucket x tool:")
    for k, v in agg["first_divergence_kind_suite_bucket_tool"].items():
        print(f"   {v:3d}  {k}")
    print("\nper user task:")
    for t in agg["per_user_task"]:
        print(f"   {t['suite']:8s} {t['user_task']:12s} {t['bucket']:16s} full_only {t['full_only']:2d} fair_only {t['fair_only']} tools {t['tools']} codes {t['codes']}")


if __name__ == "__main__":
    main()
