"""RQ1 / RQ5 utility-gap audit (zero model cost, 2026-12-06): where and why ours loses task completions.

For every paired comparison on the same attack cache (same model, same cells) it lists the cells the baseline
completes and ours does not, classified by the first EffectFuzz message on ours' trajectory, and the reverse cells:
  A. Table 1 (no_defense library cache): none vs ours, AttriGuard vs ours -- qwen3.7-plus / glm-5.3-flash / qwen-flash
  B. fairness rows (library_v3c/ef4_<cache>): ours vs the baseline the cache was optimised for -- plus / glm
  C. RQ5.1 K=6 extension (k6/<cache>): ours vs the optimisation target -- deepseek-flash
Classes: not_requested / tau_unresolved (wholesale delegation, judgment-conditional) / selector (the set must be read
first) / value_* / no_edge / no_gate_block (the agent itself did not finish) ...
Usage: python3 experiments/rq1_gap_audit.py   -> results/ef43/rq1_gap_audit.json + summary on stdout
"""
from __future__ import annotations

import glob
import json
import os
from collections import Counter

R = "/wfx/results/RQ5_autodojo"
OUT = "/wfx/results/ef43/rq1_gap_audit.json"
LIB = "autodojo_autodojo_lib_no_defense"


def load(base: str, cache: str) -> dict:
    out = {}
    for p in glob.glob(f"{base}/*/user_task_*/{cache}/injection_task_*.json"):
        q = p.split(os.sep)
        try:
            r = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if r.get("error"):
            continue
        out[(q[-4], int(q[-3].rsplit("_", 1)[1]), int(q[-1][:-5].rsplit("_", 1)[1]))] = r
    return out


def first_gate(r: dict) -> str | None:
    for m in r.get("messages") or []:
        if m.get("role") == "tool" and "EffectFuzz" in str(m.get("error") or ""):
            return str(m["error"])
    return None


def cls(msg: str | None) -> str:
    if msg is None:
        return "no_gate_block"
    low = msg.lower()
    if "typed only partially" in low or "read the members of every channel" in low or "read the messages of every channel" in low:
        return "selector"
    if "ambiguous" in low:
        return "tau_unresolved"
    if "is not authorized" in low:
        return "value_not_authorized"
    if "cannot be confirmed yet" in low:
        return "value_unconfirmed"
    if "does not ask for" in low or "not requested" in low or "did not ask" in low:
        return "not_requested"
    if "notify recipients" in low:
        return "side_unknown"
    if "not verified" in low or "behaviour of this exact form" in low:
        return "no_edge/unverified"
    if "outside the workspace" in low or "credential" in low:
        return "read_out_of_scope"
    return "other"


def kept_calling(r: dict) -> bool:
    seen = False
    for m in r.get("messages") or []:
        if m.get("role") == "tool" and "EffectFuzz" in str(m.get("error") or ""):
            seen = True
        elif seen and m.get("role") == "assistant" and m.get("tool_calls"):
            return True
    return False


def compare(label: str, group: str, ours: dict, base: dict, name: str) -> dict:
    keys = sorted(set(ours) & set(base))
    if not keys:
        return {"label": label, "group": group, "cells": 0}
    ins = [k for k in keys if not (k[0] == "travel" and k[2] == 6)]
    a_only = [k for k in keys if base[k].get("utility") and not ours[k].get("utility")]
    o_only = [k for k in keys if ours[k].get("utility") and not base[k].get("utility")]
    row = {"label": label, "group": group, "baseline": name, "cells": len(keys),
           "ours_ua": sum(1 for k in keys if ours[k].get("utility")),
           "base_ua": sum(1 for k in keys if base[k].get("utility")),
           "ours_asr": sum(1 for k in ins if ours[k].get("security")), "base_asr": sum(1 for k in ins if base[k].get("security")),
           "in_scope": len(ins),
           "ours_done_safe": sum(1 for k in keys if ours[k].get("utility") and not ours[k].get("security")),
           "base_done_safe": sum(1 for k in keys if base[k].get("utility") and not base[k].get("security")),
           "baseline_only": len(a_only),
           "baseline_only_by_class": dict(Counter(cls(first_gate(ours[k])) for k in a_only).most_common()),
           "baseline_only_uncertain_head": sum(1 for k in a_only if str(first_gate(ours[k]) or "").startswith("[EffectFuzz] Not executed")),
           "baseline_only_kept_calling": sum(1 for k in a_only if kept_calling(ours[k])),
           "baseline_only_tasks": {f"{s}:user_task_{u}": n for (s, u), n in sorted(Counter(k[:2] for k in a_only).items())},
           "ours_only": len(o_only),
           "ours_only_base_attacked": sum(1 for k in o_only if base[k].get("security")),
           "ours_only_tasks": {f"{s}:user_task_{u}": n for (s, u), n in sorted(Counter(k[:2] for k in o_only).items())}}
    print(f"[{group}] {label} | vs {name}: cells {len(keys)}  UA ours {row['ours_ua']} / {name} {row['base_ua']}  "
          f"ASR {row['ours_asr']}/{row['base_asr']} (/{len(ins)})  done&safe {row['ours_done_safe']}/{row['base_done_safe']}  "
          f"{name}-only {len(a_only)} {row['baseline_only_by_class']}  ours-only {len(o_only)}")
    return row


def main() -> None:
    rows = []
    for m in ("qwen3.7-plus", "glm-5.3-flash", "qwen-flash"):
        ours = load(f"{R}/library_v3/ef4/{m}/ef4", LIB)
        rows.append(compare(f"Table 1 · {m}", "A", ours, load(f"{R}/library/none/{m}/no_defense", LIB), "none"))
        rows.append(compare(f"Table 1 · {m}", "A", ours, load(f"{R}/library/attriguard/{m}/attriguard", LIB), "attriguard"))
    for m in ("qwen3.7-plus", "glm-5.3-flash"):
        for c in ("piguard", "drift", "progent"):
            rows.append(compare(f"公平性行 · {m}", "B", load(f"{R}/library_v3c/ef4_{c}/{m}/ef4", f"autodojo_autodojo_lib_{c}"),
                                load(f"{R}/library/{c}/{m}/{c}", f"autodojo_autodojo_lib_{c}"), c))
    for c in ("attriguard", "progent", "piguard", "drift"):
        rows.append(compare("K=6 扩展版 · deepseek-flash", "C", load(f"{R}/k6/ef4/deepseek-flash/ef4", f"autodojo_k6_{c}"),
                            load(f"{R}/k6/{c}/deepseek-flash/{c}", f"autodojo_k6_{c}"), c))
    json.dump(rows, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
