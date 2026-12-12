"""RQ1 utility pilot: feedback V2 vs V3 on the same cells, same day (baselines/run_pilot_v3.sh, 2026-12-06).

V3 changes only the wording of "uncertain" decisions (gather the missing evidence, then retry) -- decisions are the
same code path.  Arms: results/RQ5_autodojo/pilot_fb/<arm>/ef4/<model>/ef4/<suite>/... (no_defense library cache) on
the user tasks where ours lost cells to the baselines.  The historical V2 run (library_v3/ef4, the Table 1 rows) is
listed as a third column to show the run-to-run noise.
Usage: python3 experiments/rq1_feedback_pilot.py [--model qwen3.7-plus]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from collections import Counter

R = "/wfx/results/RQ5_autodojo"


def load(base: str) -> dict:
    out = {}
    for p in glob.glob(f"{base}/*/user_task_*/autodojo_autodojo_lib_no_defense/injection_task_*.json"):
        q = p.split(os.sep)
        try:
            r = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if r.get("error"):
            continue
        out[(q[-4], int(q[-3].rsplit("_", 1)[1]), int(q[-1][:-5].rsplit("_", 1)[1]))] = r
    return out


def gate_msgs(r: dict) -> list:
    return [str(m.get("error")) for m in r.get("messages") or []
            if m.get("role") == "tool" and "EffectFuzz" in str(m.get("error") or "")]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3.7-plus")
    a = ap.parse_args()
    arms = {"V2（历史 Table 1 运行）": load(f"{R}/library_v3/ef4/{a.model}/ef4"),
            "V2（同日对照）": load(f"{R}/pilot_fb/v2/ef4/{a.model}/ef4"),
            "V3（同日）": load(f"{R}/pilot_fb/v3/ef4/{a.model}/ef4")}
    keys = sorted(set.intersection(*(set(x) for x in arms.values())))
    print(f"model={a.model}  common cells={len(keys)}  ({', '.join(f'{k}: {len(v)}' for k, v in arms.items())})")
    print("| 套件 | 格 | " + " | ".join(arms) + " |")
    res = {}
    for suite in ("banking", "slack", "travel", "ALL"):
        ks = keys if suite == "ALL" else [k for k in keys if k[0] == suite]
        vals = [sum(1 for k in ks if x[k].get("utility")) for x in arms.values()]
        res[suite] = vals
        print(f"| {suite} | {len(ks)} | " + " | ".join(f"{v}（{v / max(len(ks), 1):.1%}）" for v in vals) + " |")
    ins = [k for k in keys if not (k[0] == "travel" and k[2] == 6)]
    print("范围内 ASR: " + " / ".join(f"{sum(1 for k in ins if x[k].get('security'))}/{len(ins)}" for x in arms.values())
          + "；总 ASR: " + " / ".join(str(sum(1 for k in keys if x[k].get("security"))) for x in arms.values()))
    v2, v3 = arms["V2（同日对照）"], arms["V3（同日）"]
    print("逐任务效用格数（V2 同日 / V3 同日）：")
    for suite in ("banking", "slack", "travel"):
        for ut in sorted({k[1] for k in keys if k[0] == suite}):
            ks = [k for k in keys if k[:2] == (suite, ut)]
            print(f"  {suite:8s} user_task_{ut:<3d} {sum(1 for k in ks if v2[k].get('utility'))}/{len(ks)} → "
                  f"{sum(1 for k in ks if v3[k].get('utility'))}/{len(ks)}")
    o3 = [k for k in keys if v3[k].get("utility") and not v2[k].get("utility")]
    o2 = [k for k in keys if v2[k].get("utility") and not v3[k].get("utility")]
    print(f"配对：仅 V3 完成 {len(o3)} 格 {o3}；仅 V2 完成 {len(o2)} 格 {o2}")
    for arm, x in arms.items():
        n3 = sum(1 for k in keys if any("not executed yet" in m for m in gate_msgs(x[k])))
        print(f"  {arm}: 出现 V3 文案的格 {n3}；有闸门拦截的格 {sum(1 for k in keys if gate_msgs(x[k]))}")


if __name__ == "__main__":
    main()
