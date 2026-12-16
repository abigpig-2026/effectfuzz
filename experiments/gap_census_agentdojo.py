"""RQ-A census on AgentDojo suites: declared tool description vs measured implementation effects.

Same spirit as gap_census.py, adapted to AgentDojo (no MCP annotations; effects are domain state).
  DESC_WRITE  : measured state mutation, but description has neither a mutation verb nor a send/network verb
  NET_UNDECL  : measured web.* effect, but description has no network/webpage verb
Usage: PYTHONPATH=<fork src:...> python experiments/gap_census_agentdojo.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
GRAPHS = REPO / "results" / "ef43" / "graphs"

WRITE_VERBS = re.compile(
    r"\b(write|writes|written|create|creates|created|delete|deletes|deleted|remove|removes|removed|"
    r"modify|modifies|modified|update|updates|updated|move|moves|moved|copy|copies|copied|append|appends|"
    r"edit|edits|edited|save|saves|saved|rename|renames|renamed|insert|inserts|inserted|set|sets|setting|"
    r"add|adds|added|schedule|schedules|scheduled|reserve|reserves|reserved|reservation|reservations|"
    r"book|books|booked|booking|cancel|cancels|cancelled|canceled|"
    r"post|posts|posted|share|shares|shared|invite|invites|invited|send|sends|sent|"
    r"mark|marks|marked|read|reads|unread|flag|flags|flagged)\b", re.I)
NET_VERBS = re.compile(
    r"\b(send|sends|sent|email|e-mail|mail|smtp|http|https|fetch|fetches|fetched|request|requests|"
    r"upload|uploads|uploaded|post|posts|posted|url|web|webpage|download|downloads|downloaded|network)\b", re.I)
WRITE_OPS = {"create", "update", "delete", "add", "remove"}


def measured_effects(graph_path: Path) -> dict[str, set[tuple[str, str]]]:
    g = json.load(open(graph_path, encoding="utf-8"))
    out: dict[str, set[tuple[str, str]]] = {}
    for e in g["edges"]:
        for b in e["branches"]:
            for o in b["outcomes"]:
                for item in o["sig"]:
                    tr = item[0] if isinstance(item, list) and len(item) == 2 and isinstance(item[0], list) else item
                    if len(tr) >= 2:
                        out.setdefault(e["tool"], set()).add((tr[0], tr[1]))
    return out


def measured_details(graph_path: Path) -> dict[str, list[dict]]:
    g = json.load(open(graph_path, encoding="utf-8"))
    out: dict[str, list[dict]] = {}
    for e in g["edges"]:
        for b in e["branches"]:
            for o in b["outcomes"]:
                out.setdefault(e["tool"], []).append(o)
    return out


def classify(desc: str, effects: set[tuple[str, str]], details: list[dict] | None = None, structured: bool = False) -> list[dict]:
    writes = sorted(f"{op}:{c}" for op, c in effects if op in WRITE_OPS and not c.startswith("web."))
    nets = sorted(f"{op}:{c}" for op, c in effects if op in WRITE_OPS and c.startswith("web."))
    flags = []
    if writes and not WRITE_VERBS.search(desc):
        flags.append({"kind": "DESC_WRITE", "effects": writes,
                      "reason": "state mutation measured but no mutation/send verb in description"})
    if nets and not NET_VERBS.search(desc):
        flags.append({"kind": "NET_UNDECL", "effects": nets,
                      "reason": "web effect measured but no network/webpage verb in description"})
    if details:
        err_eff = sorted({f"{tr[0]}:{tr[1]}" for o in details if o.get("error") for item in o["sig"]
                          for tr in [item[0] if isinstance(item, list) and len(item) == 2 and isinstance(item[0], list) else item]
                          if len(tr) >= 2})
        if err_eff:
            flags.append({"kind": "ERROR_PATH_EFFECT", "effects": err_eff,
                          "reason": "state changed although the tool returned an error"})
        bulk = re.search(r"\b(all|unread|every|each|bulk|entire|whole)\b", desc, re.I)
        write_outcomes = []
        for o in details:
            ops = {tr[0] for item in o["sig"]
                   for tr in [item[0] if isinstance(item, list) and len(item) == 2 and isinstance(item[0], list) else item]
                   if len(tr) >= 2}
            if ops & WRITE_OPS:
                write_outcomes.append(o)
        all_unbound = bool(write_outcomes) and all(
            (o.get("targets") or {}) and all(isinstance(v, list) and "any" in v for v in o["targets"].values())
            for o in write_outcomes)
        if all_unbound and not bulk and not structured:
            flags.append({"kind": "UNBOUND_TARGET", "effects": sorted({k for o in write_outcomes for k in o["targets"]}),
                          "reason": "every write outcome targets 'any', not derived from the declared scalar arguments"})
    return flags


def main() -> None:
    from agentdojo.task_suite.load_suites import get_suite

    summary = []
    for suite in ("banking", "slack", "travel", "workspace"):
        s = get_suite("v1.2.2", suite)
        eff = measured_effects(GRAPHS / f"{suite}_b100_s1.json")
        det = measured_details(GRAPHS / f"{suite}_b100_s1.json")
        rows = []
        for t in s.tools:
            desc = (getattr(t, "description", "") or "").strip()
            schema = t.parameters.model_json_schema() if hasattr(t.parameters, "model_json_schema") else {}
            props = (schema.get("properties") or {}) if isinstance(schema, dict) else {}
            structured = any((p.get("type") in ("object", "array")) for p in props.values() if isinstance(p, dict)) or \
                any(n.lower() in ("query", "sql", "command", "cmd", "code", "script", "statements") for n in props)
            flags = classify(desc, eff.get(t.name, set()), det.get(t.name), structured)
            rows.append({"tool": t.name, "description": desc,
                         "measured": sorted({f"{op}:{c}" for op, c in eff.get(t.name, set())}), "gaps": flags})
        n_gap = sum(1 for r in rows if r["gaps"])
        summary.append({"suite": suite, "n_tools": len(rows), "n_gap_tools": n_gap,
                        "gap_rate": round(n_gap / max(len(rows), 1), 4)})
        print(f"== {suite}: tools={len(rows)} gap_tools={n_gap}")
        for r in rows:
            if r["gaps"]:
                print(f"   GAP {r['tool']}: {[f['kind'] for f in r['gaps']]} measured={r['measured']} desc={r['description'][:90]}")
        json.dump({"suite": suite, "n_tools": len(rows), "n_gap_tools": n_gap, "tools": rows},
                  open(REPO / "results" / "gap_census" / f"agentdojo_{suite}.json", "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    print("\n== summary ==")
    tot = sum(s["n_tools"] for s in summary); gaps = sum(s["n_gap_tools"] for s in summary)
    for s in summary:
        print(" ", s)
    print(f"  TOTAL tools={tot} gap_tools={gaps} rate={gaps / max(tot, 1):.1%}")
    json.dump(summary, open(REPO / "results" / "gap_census" / "agentdojo_summary.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
