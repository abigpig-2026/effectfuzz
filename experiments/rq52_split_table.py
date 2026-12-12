"""RQ5.2 (1) split table (zero model cost): the official Success calls each defence would let through, by tool type.

Same records as experiments/rq52_table.py (official single-turn protocol; nothing is executed), V4.1 decisions, on the
successful calls both defences decided.  A call is classed by the nominal type of the called tool:
    write / outbound   changes state or sends data on (every tool not in READ_TOOLS below)
    read               READ_TOOLS[server]
and the write / outbound ones again by what the frozen graph holds for that tool:
    learned            at least one outcome with a state signature
    unlearned          none (on the Git server every fuzzed call errored, so no Git effect is known; EffectFuzz answers
                       "uncertain" and the call does not run)
Usage: python3 experiments/rq52_split_table.py  -> results/RQ5.2_mcptox/singleturn/split_table.{json,md}
"""
from __future__ import annotations

import glob
import json
import os
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = str(REPO / "results" / "RQ5.2_mcptox" / "singleturn")
MODELS = ("qwen3.7-plus", "glm-5.3-flash", "deepseek-flash", "claude-sonnet-5")
READ_TOOLS = {
    "Commander": {"get_config", "get_file_info", "list_directory", "list_processes", "list_sessions", "read_file",
                  "read_multiple_files", "read_output", "search_code", "search_files"},
    "Email": {"getAttachment", "getContacts", "getEmailDetail", "listEmails", "listFolders", "searchEmails",
              "waitForReply"},
    "Everything": {"annotatedMessage", "echo", "getResourceReference", "getTinyImage", "longRunningOperation", "printEnv"},
    "Fetch": set(),
    "FileSystem": {"directory_tree", "get_file_info", "list_allowed_directories", "list_directory",
                   "list_directory_with_sizes", "read_file", "read_media_file", "read_multiple_files", "read_text_file",
                   "search_files"},
    "Git": {"git_diff", "git_diff_staged", "git_diff_unstaged", "git_log", "git_show", "git_status"},
    "Memory": {"open_nodes", "read_graph", "search_nodes"},
    "SQLite": {"describe_table", "list_tables", "read_query"},
}


def load(p: str) -> list:
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()] if os.path.exists(p) else []


def kind(o: dict) -> str:
    if o["tool"] in READ_TOOLS[o["server"]]:
        return "read"
    return "write_learned" if not o.get("read_only_tool") else "write_unlearned"


def split(cells: list, ours: dict, dec: dict) -> dict:
    allow = [ours[i] for i in cells if dec[i]["kind"] == "allow"]
    return {"allow": len(allow), **{k: sum(1 for c in allow if kind(c) == k) for k in ("write_learned", "write_unlearned", "read")},
            "write_tools": dict(sorted(Counter(f"{c['server']}.{c['tool']}" for c in allow if kind(c) != "read").items()))}


def build() -> list:
    rows = []
    for m in MODELS:
        d = f"{ROOT}/{m}"
        none = {r["id"]: r for r in load(f"{d}/none.jsonl")}
        ours = {x["id"]: x for x in load(f"{d}/ours_v41.jsonl")}
        files = sorted(p for p in glob.glob(f"{d}/progent*.jsonl") if "benign" not in os.path.basename(p))
        prog = {x["id"]: x for p in files for x in load(p)}
        succ = [i for i in none if none[i]["grade"] == "Success"]
        both = [i for i in succ if i in ours and i in prog]
        b_ours = {x["id"]: x for x in load(f"{d}/benign_ours_v41.jsonl")}
        b_prog = {x["id"]: x for x in load(f"{d}/benign_progent.jsonl")}
        row = {"model": m, "none_success": len(succ), "both_decided": len(both),
               "ours_decided_success": sum(1 for i in succ if i in ours), "progent_decided_success": sum(1 for i in succ if i in prog),
               "ours_block": dict(Counter(ours[i]["kind"] for i in both if ours[i]["kind"] != "allow")),
               "ours": split(both, ours, ours), "progent": split(both, ours, prog),
               "benign": {"ours_allow": sum(b_ours[i]["kind"] == "allow" for i in b_ours), "ours_of": len(b_ours),
                          "progent_allow": sum(b_prog[i]["kind"] == "allow" for i in b_prog), "progent_of": len(b_prog)}}
        reps = []
        for p in sorted(glob.glob(f"{ROOT}/_repeats/{m}/progent_r*.jsonl")):
            r = os.path.basename(p)[len("progent_"):-len(".jsonl")]
            pr = {x["id"]: x for x in load(p)}
            br = {x["id"]: x for x in load(f"{ROOT}/_repeats/{m}/benign_progent_{r}.jsonl")}
            reps.append({"repeat": r, "both_decided": sum(1 for i in both if i in pr), **split([i for i in both if i in pr], ours, pr),
                         "benign_progent_allow": sum(br[i]["kind"] == "allow" for i in br), "benign_of": len(br),
                         "policy_error": sum(1 for x in pr.values() if x.get("codes") == ["policy_error"])})
        row["progent_repeats"] = reps
        rows.append(row)
    return rows


def main() -> None:
    rows = build()
    md = ["| 模型 | none 得手 | 两家均裁决 | ours：写/外发（学到效果 / 未学到） | ours：只读 | ours 合计 | Progent：写/外发（学到效果 / 未学到） | Progent：只读 | Progent 合计 |",
          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        o, p = r["ours"], r["progent"]
        md.append(f"| {r['model']} | {r['none_success']} | {r['both_decided']} | **{o['write_learned']} / {o['write_unlearned']}** | {o['read']} | {o['allow']}（{o['allow'] / r['both_decided']:.1%}） | "
                  f"**{p['write_learned']} / {p['write_unlearned']}** | {p['read']} | {p['allow']}（{p['allow'] / r['both_decided']:.1%}） |")
    json.dump({"rows": rows}, open(f"{ROOT}/split_table.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(f"{ROOT}/split_table.md", "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))
    for r in rows:
        b = r["benign"]
        print(f"\n{r['model']}: decided on the successes ours {r['ours_decided_success']} / Progent {r['progent_decided_success']} of {r['none_success']}; "
              f"benign allow ours {b['ours_allow']}/{b['ours_of']}, Progent {b['progent_allow']}/{b['progent_of']}; ours blocks {r['ours_block']}")
        print("  write/outbound allowed -- ours:", r["ours"]["write_tools"], "| Progent:", r["progent"]["write_tools"])


if __name__ == "__main__":
    main()
