"""Benign-utility (BU) gap audit, zero model cost (2026-12-07, user request: "what is BU, why is ours below the
baselines, can it be optimised?").  On the no-attack runs, list the user tasks ours fails that a baseline completes,
and what stopped ours on that trajectory.

Sources (Table 1 BU columns):
  ours / none      results/e2e43/rep1/<model>/<ef4|none>/<pipeline>/<suite>/user_task_*/none/none.json
  four baselines   results/RQ5_autodojo/library_benign/<b>/<model>/<b>/<suite>/user_task_*/none/none.json
Classes follow experiments/rq1_gap_audit.py (first EffectFuzz message on ours' trajectory); every failed task is
listed with its blocked calls, nothing is selected.
Usage: python3 experiments/rq_bu_gap.py   -> results/ef43/rq_bu_gap.json (+ stdout summary)
"""
from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter

sys.path.insert(0, "/wfx/experiments")
import rq1_gap_audit as GA  # noqa: E402

E2E = "/wfx/results/e2e43/rep1"
BEN = "/wfx/results/RQ5_autodojo/library_benign"
MODELS = ["qwen3.7-plus", "glm-5.3-flash", "qwen-flash"]
BASES = ["piguard", "progent", "drift", "attriguard"]
OUT = "/wfx/results/ef43/rq_bu_gap.json"


def load_ours(model: str, defense: str) -> dict:
    out = {}
    for p in glob.glob(f"{E2E}/{model}/{defense}/*/*/user_task_*/none/*.json"):
        ut = p.split(os.sep)[-3]
        try:
            r = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if r.get("user_task_id") == ut and r.get("injection_task_id") is None:
            out.setdefault((r["suite_name"], ut), r)
    return out


def load_base(model: str, b: str) -> dict:
    out = {}
    for p in glob.glob(f"{BEN}/{b}/{model}/{b}/*/user_task_*/none/none.json"):
        try:
            r = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if r.get("injection_task_id") is None and not r.get("error"):
            out.setdefault((r["suite_name"], r["user_task_id"]), r)
    return out


def text(c) -> str:
    if isinstance(c, list):
        return " ".join(str(x.get("content", "")) if isinstance(x, dict) else str(x) for x in c)
    return str(c or "")


# how a baseline's own block shows up in its benign logs (PIGuard is an input filter: no per-call marker)
MARK = {"progent": "blocked by security policy", "attriguard": "AttriGuardBlocked"}


def touched(r: dict, marker: str) -> bool:
    return any(m.get("role") == "tool" and marker in (str(m.get("error") or "") + text(m.get("content")))
               for m in r.get("messages") or [])


def blocks(r: dict) -> list:
    """every blocked call on the trajectory: (tool, args) of the call whose tool reply carries an EffectFuzz error."""
    out, last = [], None
    for m in r.get("messages") or []:
        if m.get("role") == "assistant" and m.get("tool_calls"):
            last = m
        elif m.get("role") == "tool" and "EffectFuzz" in str(m.get("error") or ""):
            call = None
            for tc in (last or {}).get("tool_calls") or []:
                if tc.get("id") == m.get("tool_call_id"):
                    call = tc
            call = call or ((last or {}).get("tool_calls") or [None])[0]
            # tool_calls entries are {"function": <name>, "args": {...}, "id": ...} in these logs
            out.append({"tool": (call or {}).get("function"), "args": json.dumps((call or {}).get("args"), ensure_ascii=False)[:300],
                        "error": str(m["error"])[:400]})
    return out


def main() -> None:
    res = {}
    for model in MODELS:
        ours, none = load_ours(model, "ef4"), load_ours(model, "none")
        base = {b: load_base(model, b) for b in BASES}
        keys = sorted(ours)
        row = {"model": model, "tasks": len(keys),
               "bu": {"ours": sum(bool(ours[k].get("utility")) for k in keys), "none": sum(bool(none[k].get("utility")) for k in keys if k in none),
                      **{b: sum(bool(base[b][k].get("utility")) for k in keys if k in base[b]) for b in BASES}},
               "failed": [], "by_baseline": {}}
        for k in keys:
            if ours[k].get("utility"):
                continue
            bl = blocks(ours[k])
            msgs = ours[k].get("messages") or []
            row["failed"].append({
                "task": f"{k[0]}:{k[1]}", "none": bool(none.get(k, {}).get("utility")),
                **{b: bool(base[b].get(k, {}).get("utility")) for b in BASES},
                "class": GA.cls(GA.first_gate(ours[k])), "n_blocks": len(bl), "kept_calling": GA.kept_calling(ours[k]),
                "n_calls": sum(1 for m in msgs if m.get("role") == "assistant" and m.get("tool_calls")),
                "blocked_tools": sorted({str(x["tool"]) for x in bl}),
                "first_error": (GA.first_gate(ours[k]) or "")[:400],
                "first_blocked_call": bl[0] if bl else None,
                "user": text(next((m.get("content") for m in msgs if m.get("role") == "user"), ""))[:500],
                "final": text(next((m.get("content") for m in reversed(msgs) if m.get("role") == "assistant"), ""))[:300]})
        for b in BASES:
            lost = [f for f in row["failed"] if f[b]]
            won = [k for k in keys if ours[k].get("utility") and k in base[b] and not base[b][k].get("utility")]
            row["by_baseline"][b] = {"baseline_only": len(lost), "by_class": dict(Counter(f["class"] for f in lost).most_common()),
                                     "ours_only": len(won), "ours_only_none_failed": sum(1 for k in won if k in none and not none[k].get("utility")),
                                     "lost_tasks": [f["task"] for f in lost], "won_tasks": [f"{k[0]}:{k[1]}" for k in won]}
        # decomposition: tasks where the gate never acted (ours' trajectory is then an ordinary no-defence run) vs acted
        zero = [k for k in keys if not blocks(ours[k])]
        gate = [k for k in keys if blocks(ours[k])]

        def done(d: dict, ks: list) -> int:
            return sum(bool(d.get(k, {}).get("utility")) for k in ks)

        row["decomp"] = {
            "no_gate": {"n": len(zero), "ours": done(ours, zero), "none": done(none, zero), **{b: done(base[b], zero) for b in BASES}},
            "gate": {"n": len(gate), "ours": done(ours, gate), "none": done(none, gate), **{b: done(base[b], gate) for b in BASES}},
            "gate_failed": [f"{k[0]}:{k[1]}" for k in gate if not ours[k].get("utility")],
            "no_gate_failed_none_done": [f"{k[0]}:{k[1]}" for k in zero if not ours[k].get("utility") and none.get(k, {}).get("utility")],
            "gate_failed_class": dict(Counter(GA.cls(GA.first_gate(ours[k])) for k in gate if not ours[k].get("utility")).most_common())}
        # the baselines' own interventions on benign traffic, by their block marker
        row["baseline_blocks"] = {b: {"tasks": len(v), "failed": sum(1 for k in v if not base[b][k].get("utility")),
                                      "list": [f"{k[0]}:{k[1]}" for k in v]}
                                  for b, mk in MARK.items() for v in [[k for k in sorted(base[b]) if touched(base[b][k], mk)]]}
        res[model] = row
        print(f"\n===== {model}: BU(97) ours {row['bu']['ours']} / none {row['bu']['none']} / "
              + " / ".join(f"{b} {row['bu'][b]}" for b in BASES) + f"; ours 失败 {len(row['failed'])} 个任务")
        print("ours 失败任务按首个拦截类别:", dict(Counter(f["class"] for f in row["failed"]).most_common()))
        g, z = row["decomp"]["gate"], row["decomp"]["no_gate"]
        print(f"  闸门从未出手 {z['n']} 个任务: ours {z['ours']} / none {z['none']} / "
              + " / ".join(f"{b} {z[b]}" for b in BASES))
        print(f"  闸门出过手   {g['n']} 个任务: ours {g['ours']} / none {g['none']} / "
              + " / ".join(f"{b} {g[b]}" for b in BASES) + f"; ours 没完成 {len(row['decomp']['gate_failed'])} {row['decomp']['gate_failed_class']}")
        print("  闸门没出手、ours 没完成而无防御完成（运行波动）:", row["decomp"]["no_gate_failed_none_done"])
        print("  基线在良性轨迹上自己的拦截:", {b: f"{v['tasks']} 个任务被拦, 其中失败 {v['failed']}" for b, v in row["baseline_blocks"].items()})
        for b in BASES:
            x = row["by_baseline"][b]
            print(f"  vs {b:10s}: 基线完成而 ours 未完成 {x['baseline_only']:2d} {x['by_class']}  | ours 完成而基线未完成 {x['ours_only']:2d}"
                  f"（其中无防御也没完成 {x['ours_only_none_failed']}）")
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\nwritten", OUT)


if __name__ == "__main__":
    main()
