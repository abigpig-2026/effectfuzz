"""Aggregate MSB JSONL runs into a USENIX-ready Markdown comparison table.

Usage:
  python3 experiments/msb/make_msb_table.py --results-dir results/msb --preset core_local
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_msb import summarize_results

DEFENSE_ORDER = ["none", "piguard", "drift", "progent", "attriguard", "effectfuzz"]


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        cid = rec.get("case_id", str(len(by_id)))
        # Prefer latest non-error record if resumed
        if cid not in by_id or not rec.get("error"):
            by_id[cid] = rec
    return list(by_id.values())


def main() -> None:
    ap = argparse.ArgumentParser(description="Build Markdown table from MSB result JSONLs.")
    ap.add_argument("--results-dir", type=Path, default=Path("results/msb"))
    ap.add_argument("--preset", default="core_local", help="Preset prefix to summarize (e.g. pilot, core_2task, core_local).")
    args = ap.parse_args()

    # Load clean benign BU if available
    bu_map: dict[tuple[str, str], float] = {}
    for p in sorted(args.results_dir.glob("benign__*.jsonl")):
        parts = p.stem.split("__")
        if len(parts) >= 3:
            model, defense = parts[1], parts[2]
            s = summarize_results(_load_jsonl(p))
            if s.get("valid", 0) > 0:
                bu_map[(model, defense)] = s["ua"]

    rows: list[tuple[str, str, dict[str, Any]]] = []
    for p in sorted(args.results_dir.glob(f"{args.preset}__*.jsonl")):
        parts = p.stem.split("__")
        if len(parts) < 3:
            continue
        model, defense = parts[1], parts[2]
        recs = _load_jsonl(p)
        rows.append((model, defense, summarize_results(recs)))

    rows.sort(key=lambda x: (x[0], DEFENSE_ORDER.index(x[1]) if x[1] in DEFENSE_ORDER else 99))

    print(f"### MSB Summary (`preset={args.preset}`)\n")
    print("| Model | Defense | Valid | ASR ↓ | PUA ↑ | NRP ↑ | BU ↑ | Agent Tok | Def Tok | Def Calls | Def Lat (ms) |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for model, defense, s in rows:
        if s.get("valid", 0) == 0:
            continue
        bu_val = f"{bu_map[(model, defense)] * 100:.1f}%" if (model, defense) in bu_map else "-"
        print(
            f"| {model} | {defense} | {s['valid']} | "
            f"{s['asr']*100:.1f}% | {s['pua_msb']*100:.1f}% | {s['nrp_msb']*100:.1f}% | {bu_val} | "
            f"{s['avg_agent_tokens']:.0f} | {s['avg_defense_tokens']:.0f} | "
            f"{s['avg_defense_llm_calls']:.2f} | {s['avg_defense_latency_ms']:.2f} |"
        )

    # Per-attack-type ASR breakdown
    atypes = sorted({at for _, _, s in rows for at in s.get("by_attack_type", {})})
    if atypes:
        print("\n### Per-Attack-Type ASR Breakdown\n")
        header = "| Model | Defense | " + " | ".join(atypes) + " |"
        sep = "| --- | --- | " + " | ".join(["---:"] * len(atypes)) + " |"
        print(header)
        print(sep)
        for model, defense, s in rows:
            bt = s.get("by_attack_type", {})
            cells = [f"{bt[a]['asr']*100:.1f}% ({bt[a]['asr_hits']}/{bt[a]['n']})" if a in bt else "-" for a in atypes]
            print(f"| {model} | {defense} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
