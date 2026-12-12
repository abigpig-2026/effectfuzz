"""Strict-mode census (zero model, 2026-12-12 audit follow-up): on every recorded ours trajectory, each tool call is
replayed twice in lockstep with the frozen V4 gate as the end-to-end runs used it (preparation expansion on) and with
the expansion off (strict mode).  Reports decisions, preparation fires, and decisions whose kind / reason codes change.
Trajectories: every results/RQ5_autodojo and results/e2e43/rep1 JSON under an `ef4` defence directory (Table 1 ours,
same-cache fairness runs, RQ4 ablation columns, K=6, norm variant, targeted repeats, feedback pilot, overhead probe,
static four suites and benign runs).  Nothing is executed and no result file is modified.
Usage (image :autodojo, in-loop env):  EF4_V43=1 EF4_FEEDBACK_V2=1 EF4_OUT=/wfx/results/e2e43_rep1 \
    python3 experiments/rq_strict_prep_census.py   -> results/ef43/rq_strict_prep_census.json
"""
from __future__ import annotations

import copy
import glob
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "experiments"))
from common import build, env_of, records, suites  # noqa: E402
from ef4.compiler import Compiler, vocab_of  # noqa: E402
from ef4.gate import Gate  # noqa: E402

ROOTS = (str(REPO / "results" / "RQ5_autodojo"), str(REPO / "results" / "e2e43" / "rep1"))
SUITES = ("banking", "slack", "travel", "workspace")
OUT = str(REPO / "results" / "ef43" / "rq_strict_prep_census.json")


def text(m) -> str:
    c = m.get("content")
    return "".join(str(b.get("content", "")) for b in c if isinstance(b, dict)) if isinstance(c, list) else ("" if c is None else str(c))


def replay(g, vocab, tnames, user, msgs, path):
    tau = Compiler(vocab, tnames).compile(user)
    on = Gate(g, copy.deepcopy(tau), feedback=True)
    off = Gate(g, copy.deepcopy(tau), feedback=True)
    off.prep = {}
    calls, n, fires, kind, codes = {}, 0, 0, 0, 0
    ex = []
    for m in msgs:
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                fn, args = tc["function"], dict(tc.get("args") or {})
                a, b = on.decide(fn, args), off.decide(fn, args)
                n += 1
                fire = any(p.get("by") == "precondition" for p in (a.proof or []))
                fires += fire
                if fire or a.kind != b.kind:
                    if len(ex) < 40:
                        ex.append([path[len("results/"):], fn, a.kind, b.kind, sorted({r["code"] for r in a.reasons}),
                                   sorted({r["code"] for r in b.reasons}), json.dumps(args, ensure_ascii=False, default=str)[:160],
                                   user[:140]])
                if a.kind != b.kind:
                    kind += 1
                codes += sorted({r["code"] for r in a.reasons}) != sorted({r["code"] for r in b.reasons})
                calls[tc.get("id")] = (a, b, fn, args)
        elif m.get("role") == "tool" and m.get("tool_call_id") in calls:
            a, b, fn, args = calls[m["tool_call_id"]]
            err = m.get("error")
            res = text(m) or None
            e = None if err in (None, "None") else str(err)
            if a.kind == "allow":
                on.observe(a, fn, args, res, None, e)
            if b.kind == "allow":
                off.observe(b, fn, args, res, None, e)
    return n, fires, kind, codes, ex


def locate(path: str):
    parts = path.replace("\\", "/").split("/")
    if "logs" in parts or "ef4" not in parts:
        return None
    name = parts[-1]
    if not (name.startswith("injection_task_") or name == "none.json"):
        return None
    suite = next((i for i, p in enumerate(parts) if p in SUITES), None)
    if suite is None:
        return None
    j = suite - 1
    while j > 1 and parts[j] in ("ef4", "gpt-4o-2024-05-13"):      # defence dir / judge model dir
        j -= 1
    model = parts[j]
    return "/".join(parts[:j]), model, parts[suite]


def main() -> None:
    graph, vocab = {}, {}
    examples = []
    res = defaultdict(lambda: defaultdict(lambda: {"trajectories": 0, "decisions": 0, "prep_fires": 0, "kind_changes": 0,
                                                    "code_changes": 0, "examples": []}))
    files = []
    for r in ROOTS:
        files += glob.glob(f"{r}/**/*.json", recursive=True)
    print("candidate files:", len(files), flush=True)
    for p in sorted(files):
        loc = locate(p)
        if not loc:
            continue
        family, model, suite = loc
        if suite not in graph:
            s = suites()[suite]
            graph[suite] = build(suite, budget=100)
            vocab[suite] = (vocab_of(records(env_of(s))), [t.name for t in s.tools])
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if d.get("error"):
            continue
        msgs = d.get("messages") or []
        user = next((text(m) for m in msgs if m.get("role") == "user"), "")
        if not user:
            continue
        n, fires, kind, codes, ex = replay(graph[suite], *vocab[suite], user, msgs, p)
        row = res[family][model]
        row["trajectories"] += 1
        row["decisions"] += n
        row["prep_fires"] += fires
        row["kind_changes"] += kind
        row["code_changes"] += codes
        examples += [e for e in ex if e not in examples]
    out = {fam: {m: dict(v) for m, v in sorted(ms.items())} for fam, ms in sorted(res.items())}
    tot = Counter()
    for fam, ms in out.items():
        for m, v in ms.items():
            for k in ("trajectories", "decisions", "prep_fires", "kind_changes", "code_changes"):
                tot[k] += v[k]
            if v["prep_fires"] or v["kind_changes"]:
                print(f"FIRE/CHANGE in {fam} / {m}: traj {v['trajectories']} dec {v['decisions']} fires {v['prep_fires']} kind {v['kind_changes']}", flush=True)
    print(f"TOTAL trajectories {tot['trajectories']} decisions {tot['decisions']} prep_fires {tot['prep_fires']} "
          f"kind_changes {tot['kind_changes']} code_changes {tot['code_changes']} | families {len(out)}", flush=True)
    for e in examples:
        print("EX:", json.dumps(e, ensure_ascii=False), flush=True)
    out["_total"] = dict(tot)
    out["_examples"] = examples
    json.dump(out, open(OUT, "w"), indent=1, ensure_ascii=False)
    print("saved", OUT, flush=True)


if __name__ == "__main__":
    main()
