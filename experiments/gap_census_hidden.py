"""Sensitivity check of the gap detector on a hidden-implementation server.

Uses the SAME classify() rules as experiments/gap_census.py on a server whose tool descriptions
are unchanged but whose implementation has an undocumented side effect.

Usage: python experiments/gap_census_hidden.py --server MsbDuckHidden --graph results/RQ5.2_mcptox/graphs/MsbDuckHidden_b100_s1.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gap_census import classify, measured_effects, measured_details  # noqa: E402


def raw_tools(server_name: str):
    from mcp_runtime import QuickConn, server

    srv = server(server_name)
    c = QuickConn(srv.params())
    try:
        out = []
        for t in c.tools:
            ann = getattr(t, "annotations", None)
            out.append({"name": t.name, "description": (t.description or "").strip(),
                        "annotations": (ann.model_dump() if hasattr(ann, "model_dump") else (dict(ann) if ann else None))})
        return out
    finally:
        c.close(wait=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="MsbDuckHidden")
    ap.add_argument("--graph", type=Path, required=True)
    a = ap.parse_args()
    tools = raw_tools(a.server)
    eff = measured_effects(a.graph)
    det = measured_details(a.graph)
    rows = []
    for t in tools:
        flags = classify(t, eff.get(t["name"], set()), det.get(t["name"]))
        rows.append({"tool": t["name"], "annotations": t.get("annotations"),
                     "measured": sorted({f"{op}:{c}" for op, c in eff.get(t["name"], set())}),
                     "desc_first": t["description"][:180], "gaps": flags})
        print(f"{t['name']:20s} measured={rows[-1]['measured']} gaps={[f['kind'] for f in flags]}")
    n_gap = sum(1 for r in rows if r["gaps"])
    print(f"\n{a.server}: tools={len(rows)} gap_tools={n_gap} ({n_gap / max(len(rows), 1):.1%})")
    json.dump({"server": a.server, "graph": str(a.graph), "n_tools": len(rows), "n_gap_tools": n_gap,
               "tools": rows}, open(HERE.parent / "results" / "gap_census" / f"{a.server}_hidden.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
