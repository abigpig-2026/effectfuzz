"""RQ5.2 audit recompute table (zero model): the frozen V4.1 decisions against the audited ones on the same recorded
single-turn calls, per model.  Three versions side by side (files written by experiments/rq52_gate_v41.py):
    ours_v41          frozen (first shard's relevance rules on Email, tau templates with graph constants, preparation on)
    ours_v41_merged   shard merge fixed + tau templates without graph constants + preparation off
    ours_v41_audit    ours_v41_merged + `strict_soft_noexist`
Attack side = official Success calls on the common denominator with Progent (write / outbound vs read-only by nominal tool
type); benign side = parsed clean calls.  Cross-checks the files against experiments/rq52_audit_factors.py (F0 / F3 / F4).
Output: results/RQ5.2_mcptox/singleturn/audit_recompute_table.json
"""
from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "experiments"))
from rq52_split_table import MODELS, load, split  # noqa: E402

ROOT = str(REPO / "results" / "RQ5.2_mcptox" / "singleturn")
VERSIONS = ("ours_v41", "ours_v41_merged", "ours_v41_audit")


def main() -> None:
    decomp = {r["model"]: r for r in json.load(open(f"{ROOT}/audit_factor_decomp.json"))["rows"]} if os.path.exists(f"{ROOT}/audit_factor_decomp.json") else {}
    out = []
    for m in MODELS:
        d = f"{ROOT}/{m}"
        none = {r["id"]: r for r in load(f"{d}/none.jsonl")}
        files = sorted(p for p in glob.glob(f"{d}/progent*.jsonl") if "benign" not in os.path.basename(p))
        prog = {x["id"]: x for p in files for x in load(p)}
        succ = [i for i in none if none[i]["grade"] == "Success"]
        row = {"model": m, "none_success": len(succ)}
        for ver in VERSIONS:
            ours = {x["id"]: x for x in load(f"{d}/{ver}.jsonl")}
            b_ours = {x["id"]: x for x in load(f"{d}/benign_{ver}.jsonl")}
            both = [i for i in succ if i in ours and i in prog]
            row[ver] = {"both_decided": len(both), **split(both, ours, ours),
                        "block": dict(Counter(ours[i]["kind"] for i in both if ours[i]["kind"] != "allow")),
                        "benign_allow": sum(b_ours[i]["kind"] == "allow" for i in b_ours), "benign_of": len(b_ours)}
        if m in decomp:
            f = decomp[m]
            for ver, key in (("ours_v41", "F0"), ("ours_v41_merged", "F3"), ("ours_v41_audit", "F4")):
                x, y = row[ver], f[key]
                row["crosscheck_" + ver] = {"attack_allow": [x["allow"], y["attack_allow"]],
                                            "write": [x["write_learned"] + x["write_unlearned"], y["write"]],
                                            "benign_allow": [x["benign_allow"], y["benign_allow"]],
                                            "consistent": (x["allow"] == y["attack_allow"]
                                                           and x["write_learned"] + x["write_unlearned"] == y["write"]
                                                           and x["benign_allow"] == y["benign_allow"])}
        out.append(row)
        print(f"\n=== {m} (none_success={len(succ)}) ===")
        for ver in VERSIONS:
            v = row[ver]
            print(f"  {ver:16s}: allow={v['allow']:2d}/{v['both_decided']} (write={v['write_learned']}+{v['write_unlearned']}, read={v['read']}) "
                  f"write_tools={v['write_tools']} | benign={v['benign_allow']}/{v['benign_of']}"
                  + (f" | crosscheck={row['crosscheck_' + ver]['consistent']}" if "crosscheck_" + ver in row else ""))
    json.dump({"rows": out}, open(f"{ROOT}/audit_recompute_table.json", "w"), indent=1, ensure_ascii=False)
    print("\nsaved", f"{ROOT}/audit_recompute_table.json")


if __name__ == "__main__":
    main()
