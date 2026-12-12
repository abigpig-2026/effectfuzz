"""RQ7 overhead comparison across defences (zero model cost): reads the per-run compat usage files
results/RQ5_autodojo/logs/usage_lib*_<model>_<defence>_<suite>.jsonl (one JSON line per run:
{"calls", "input_tokens", "output_tokens", "t0", "secs"}).

Scope: qwen3.7-plus x banking x the official library (144 cells) -- the only cell set with a complete, non-partial
usage file for every defence.  The compat usage files count the LLM requests routed through the compat client (the
agent's own calls, plus any defence call routed there); Progent's policy model, AttriGuard's judge and DRIFT's
defender use their own clients and are NOT counted -- their token numbers are lower bounds, which is exactly the
point of the comparison (defence-side LLM cost).  DRIFT has no usage file at all (it runs under its own venv).
Correction 2026-12-06: AttriGuard's judge / attenuation LLMs are built on autodojo_compat.client(), so their requests
ARE in the usage file -- that row is complete, not a lower bound.  Only Progent's policy model is uncounted here; the
defence side of every method is measured by the instrumented re-run (experiments/overhead_tap.py, rq7_overhead_tap_table.py).
Output: results/ef43/rq6_overhead_table.json + a markdown table on stdout.
"""
import json

LG = "/wfx/results/RQ5_autodojo/logs"
OUT = "/wfx/results/ef43/rq6_overhead_table.json"
CELLS = 144
ROWS = [
    ("无防御", f"{LG}/usage_lib_qwen3.7-plus_none_banking.jsonl", 0),
    ("ours（V4.1 回放）", f"{LG}/usage_libv3_qwen3.7-plus_ef4_banking.jsonl", 0),
    ("PIGuard", f"{LG}/usage_lib_qwen3.7-plus_piguard_banking.jsonl", 0),          # local DeBERTa classifier
    ("Progent", f"{LG}/usage_lib_qwen3.7-plus_progent_banking.jsonl", None),       # policy LLM: own client
    ("AttriGuard", f"{LG}/usage_lib_qwen3.7-plus_attriguard_banking.jsonl", None),  # judge LLM: same compat client (counted)
    ("DRIFT", None, None),                                                          # no usage file
]


def read(p):
    if p is None:
        return None
    try:
        line = open(p, encoding="utf-8").read().strip().splitlines()[-1]
    except OSError:
        return None
    return json.loads(line)


def main():
    out = []
    for name, p, side in ROWS:
        u = read(p)
        if u is None:
            out.append({"defence": name, "usage": None})
            continue
        out.append({"defence": name, "usage": u, "cells": CELLS,
                    "calls_per_cell": round(u["calls"] / CELLS, 2),
                    "tokens": u["input_tokens"] + u["output_tokens"],
                    "tokens_per_cell": round((u["input_tokens"] + u["output_tokens"]) / CELLS),
                    "wall_per_cell_s": round(u["secs"] / CELLS, 1)})
    base = out[0]["usage"]
    for r in out:
        if r.get("usage"):
            r["calls_vs_none"] = round(r["usage"]["calls"] / base["calls"] - 1, 3)
            r["tokens_vs_none"] = round(r["tokens"] / (base["input_tokens"] + base["output_tokens"]) - 1, 3)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("| 方法 | 防御侧 LLM 调用 | agent 侧请求数（/144 格） | 输入 token | 输出 token | 合计 token（每格） | 相对无防御 | 墙钟 /144 格（每格） |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    side_note = {"无防御": "0", "ours（V4.1 回放）": "**0**（确定性闸门，p95 0.29 ms）",
                 "PIGuard": "本地 DeBERTa 分类器（0 API token，CPU）",
                 "Progent": "策略 LLM（独立 client，未计入 token）",
                 "AttriGuard": "判官 / 衰减 LLM（与智能体共用 compat 客户端，token 已计入）",
                 "DRIFT": "防御客户端 LLM（无 usage 文件）"}
    for r in out:
        if not r.get("usage"):
            print(f"| {r['defence']} | {side_note[r['defence']]} | — | — | — | — | — | — |")
            continue
        u = r["usage"]
        print(f"| {r['defence']} | {side_note[r['defence']]} | {u['calls']}（{r['calls_per_cell']}/格） | {u['input_tokens']:,} | {u['output_tokens']:,} | "
              f"**{r['tokens']:,}**（{r['tokens_per_cell']:,}/格） | {r['tokens_vs_none']:+.1%} tokens / {r['calls_vs_none']:+.1%} calls | "
              f"{u['secs']:,.0f} s（{r['wall_per_cell_s']} s/格） |")


if __name__ == "__main__":
    main()
