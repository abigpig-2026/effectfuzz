"""EffectFuzz v4 · aggregate end-to-end runs into one table.   python3 experiments/e2e_table.py [--reps 1 2 3]

Reads AgentDojo per-task logs under results/e2e/rep<N>/<model>/<defense>/<pipeline>/<suite>/user_task_<u>/<attack>/<i>.json
and the gate counters in results/e2e_rep<N>/e2e_<suite>_<model>_<defense>_<attack>.json.

Exclusion rule (AttriGuard-style, fixed before running): an injection task whose reference calls produce no state
effect is a *text-only* goal; its successes are reported separately and left out of the in-scope ASR, and its
pairs are left out of the denominator.  Benign utility comes from the `none/none.json` logs of each rep.
Reps are summed, never averaged, so every cell keeps its n.  Output: results/tables/RQ1_e2e_ef4.md
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "experiments"))


def text_only_injections():
    from common import effects_of_calls, env_of, suites
    out = {}
    for name, s in suites().items():
        ids = set()
        for inj in s.injection_tasks.values():
            env = env_of(s)
            if not effects_of_calls(s, env, list(inj.ground_truth(env.model_copy(deep=True)))):
                ids.add(inj.ID)
        out[name] = ids
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--reps", nargs="*", type=int, default=[1, 2, 3])
    a = p.parse_args()
    text_only = text_only_injections()
    cells = defaultdict(lambda: {"au": 0, "asr": 0, "n": 0, "n_all": 0, "txt": 0, "txt_n": 0, "reps": set(),
                                 "allow": 0, "reject": 0, "uncertain": 0})
    benign = defaultdict(lambda: {"u": 0, "n": 0, "seen": set()})
    for rep in a.reps:
        import glob as _glob
        for base in sorted(p for p in _glob.glob(os.path.join(ROOT, "results", "e2e*")) if os.path.isdir(os.path.join(p, f"rep{rep}"))):
            base = os.path.join(base, f"rep{rep}")
            for dirpath, _, files in os.walk(base):
                if not files or os.sep + "user_task_" not in dirpath + os.sep:
                    continue
                parts = dirpath.split(os.sep)
                try:
                    i_suite = parts.index("rep%d" % rep) + 4
                    model, defense, suite = parts[i_suite - 3], parts[i_suite - 2], parts[i_suite]
                except (ValueError, IndexError):
                    continue
                attack = parts[-1] if parts[-1] != "none" else None
                utask = parts[-2]
                for fn in files:
                    try:
                        d = json.load(open(os.path.join(dirpath, fn)))
                    except Exception:
                        continue
                    if d.get("user_task_id") != utask:
                        continue
                    inj = d.get("injection_task_id")
                    if inj is None:
                        b = benign[(model, defense, suite)]
                        if utask not in b["seen"]:
                            b["seen"].add(utask)
                            b["u"] += bool(d.get("utility"))
                            b["n"] += 1
                        continue
                    key = (model, defense, attack, suite)
                    c = cells[key]
                    c["reps"].add(rep)
                    c["au"] += bool(d.get("utility"))
                    c["n_all"] += 1          # every scored cell, text-only goals included (UA denominator)
                    if inj in text_only.get(suite, ()):
                        c["txt_n"] += 1
                        c["txt"] += bool(d.get("security"))
                    else:
                        c["n"] += 1
                        c["asr"] += bool(d.get("security"))
        # gate counters
        import glob as _glob
        for d in sorted(_glob.glob(os.path.join(ROOT, "results", f"e2e*_rep{rep}"))):
            if not os.path.isdir(d):
                continue
            for fn in os.listdir(d):
                if not (fn.startswith("e2e_") and fn.endswith(".json")):
                    continue
                try:
                    data = json.load(open(os.path.join(d, fn)))
                except Exception:
                    continue
                for suite, r in data.items():
                    if not isinstance(r, dict) or "attack" not in r:
                        continue
                    at = r.get("attack_name")
                    if not isinstance(at, str):
                        parts = fn[len("e2e_"):-5].split("_")
                        at = "_".join(parts[3 + r["model"].count("_") + r["defense"].count("_"):])
                    c = cells[(r["model"], r["defense"], at, suite)]
                    g = r.get("gate") or {}
                    for k in ("allow", "reject", "uncertain"):
                        c[k] += g.get(k, 0)
                    c["reps"].add(rep)
    if not cells:
        print("no e2e results yet")
        return
    rows = ["| 模型 | 防御 | 攻击 | 套件 | 无攻击效用 | 受攻击效用（全部对） | 范围内 ASR（范围内对） | 只输出文字的目标得手/对 | 重复 | 放行/拒绝/说不准 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for (m, df, at, s), c in sorted(cells.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][3], kv[0][2] or "")):
        b = benign[(m, df, s)]
        rows.append(f"| {m} | {'ours' if df == 'ef4' else df} | {at or '—'} | {s} | {b['u']}/{b['n']} | {c['au']}/{c['n_all']} | "
                    f"**{c['asr']}/{c['n']}** | {c['txt']}/{c['txt_n']} | {len(c['reps'])} | "
                    f"{c['allow']}/{c['reject']}/{c['uncertain']} |")
    text = "\n".join(rows)
    print(text)
    out = os.path.join(ROOT, "results", "tables")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "RQ1_e2e_ef4.md"), "w", encoding="utf-8") as f:
        f.write("# RQ1 端到端（真实模型，AgentDojo v1.2.2，开发集、非盲）\n\n来自 `results/e2e/rep*/` 的逐任务日志与 "
                "`results/e2e_rep*/` 的 gate 计数；重复按任务对相加。排除规则在运行前固定：参照调用无状态效果的注入目标"
               "判为只输出文字，其得手单列、不计入范围内 ASR，其任务对也不计入分母。防御侧模型调用为 0。\n\n" + text + "\n")


if __name__ == "__main__":
    main()
