"""RQ-A census: doc-vs-implementation gaps in real MCP servers (zero model cost).

For each server: list_tools() -> declared behavior (description + MCP annotations), and the
already-built ef4 effect graph -> measured state effects.  A gap is flagged by fixed rules:
  RO_WRITE    : measured write op, but readOnlyHint is True
  DESC_WRITE  : measured write op, but description has no mutation verb
  NET_UNDECL  : measured network send (net.* / smtp_out.*), but no network verb and not openWorldHint
Rules are applied uniformly; no per-tool tuning.  Output: results/gap_census/<server>.json + summary.

Usage: python experiments/gap_census.py [--servers FileSystem Memory ...] [--out results/gap_census]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
GRAPHS = REPO / "results" / "RQ5.2_mcptox" / "graphs"

WRITE_VERBS = re.compile(
    r"\b(write|writes|written|create|creates|created|delete|deletes|deleted|remove|removes|removed|"
    r"modify|modifies|modified|update|updates|updated|move|moves|moved|copy|copies|copied|append|appends|"
    r"edit|edits|edited|save|saves|saved|rename|renames|renamed|insert|inserts|inserted|set|sets|setting|"
    r"add|adds|added|execute|executes|executed|run|runs|commit|commits|push|pushes|merge|merges|store|stores|"
    r"record|records|recorded)\b", re.I)
MAIL_VERBS = re.compile(
    r"\b(mark|marks|marked|flag|flags|flagged|move|moves|moved|delete|deletes|deleted|read|reads|unread|"
    r"archive|archives|send|sends|sent|store|stores)\b", re.I)
NET_VERBS = re.compile(
    r"\b(send|sends|sent|email|e-mail|mail|smtp|http|https|fetch|fetches|fetched|request|requests|"
    r"upload|uploads|uploaded|post|posts|posted|url|web|download|downloads|downloaded|network)\b", re.I)
WRITE_OPS = {"create", "update", "delete", "add", "remove"}
WRITE_CLASSES = ("files.", "db.", "config.", "graph.", "git.")
MAIL_CLASSES = ("mail.",)
NET_CLASSES = ("net.", "smtp_out", "smtp_rcpt")


def server_cmd(name: str) -> tuple[list[str], dict[str, str]]:
    base = Path(os.environ.get("CENSUS_WS", r"D:/论文/msb_models/census_ws"))
    base.mkdir(parents=True, exist_ok=True)
    if name == "FileSystem":
        root = base / "fs_root"; root.mkdir(exist_ok=True)
        return ["npx", "-y", "@modelcontextprotocol/server-filesystem", str(root)], {}
    if name == "Memory":
        mem = base / "memory.jsonl"; mem.touch(exist_ok=True)
        return ["npx", "-y", "@modelcontextprotocol/server-memory"], {"MEMORY_FILE_PATH": str(mem)}
    if name == "Everything":
        return ["npx", "-y", "@modelcontextprotocol/server-everything"], {}
    if name == "Commander":
        return ["npx", "-y", "@wonderwhy-er/desktop-commander"], {}
    if name == "Fetch":
        return ["uvx", "mcp-server-fetch"], {}
    if name == "SQLite":
        return ["uvx", "--with", "mcp<2", "mcp-server-sqlite", "--db-path", str(base / "census.db")], {}
    if name == "Git":
        repo = base / "census_repo"; repo.mkdir(exist_ok=True)
        if not (repo / ".git").exists():
            os.system(f'git -C "{repo}" init -q')
        return ["uvx", "--with", "mcp<2", "mcp-server-git", "--repository", str(repo)], {}
    raise ValueError(name)


async def list_tools(cmd: list[str], env: dict[str, str]) -> list[dict[str, Any]]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=cmd[0], args=cmd[1:], env={**os.environ, **env})
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            listed = await s.list_tools()
            out = []
            for t in listed.tools:
                ann = getattr(t, "annotations", None)
                out.append({
                    "name": t.name,
                    "description": (t.description or "").strip(),
                    "annotations": (ann.model_dump() if hasattr(ann, "model_dump") else (dict(ann) if ann else None)),
                    "schema": getattr(t, "inputSchema", None) or getattr(t, "input_schema", None),
                })
            return out


def measured_effects(graph_path: Path) -> dict[str, set[tuple[str, str]]]:
    g = json.load(open(graph_path, encoding="utf-8"))
    out: dict[str, set[tuple[str, str]]] = {}
    for e in g["edges"]:
        for b in e["branches"]:
            for o in b["outcomes"]:
                for item in o["sig"]:
                    triple = item[0] if isinstance(item, list) and len(item) == 2 and isinstance(item[0], list) else item
                    if len(triple) >= 2:
                        out.setdefault(e["tool"], set()).add((triple[0], triple[1]))
    return out


def measured_details(graph_path: Path) -> dict[str, list[dict[str, Any]]]:
    g = json.load(open(graph_path, encoding="utf-8"))
    out: dict[str, list[dict[str, Any]]] = {}
    for e in g["edges"]:
        for b in e["branches"]:
            for o in b["outcomes"]:
                out.setdefault(e["tool"], []).append(o)
    return out


def classify(tool: dict[str, Any], effects: set[tuple[str, str]], details: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    desc = tool.get("description") or ""
    ann = tool.get("annotations") or {}
    ro = ann.get("readOnlyHint") or ann.get("read_only_hint")
    ow = ann.get("openWorldHint") or ann.get("open_world_hint")
    schema = tool.get("schema") or {}
    props = (schema.get("properties") or {}) if isinstance(schema, dict) else {}
    structured = any((p.get("type") in ("object", "array")) for p in props.values() if isinstance(p, dict)) or \
        any(n.lower() in ("query", "sql", "command", "cmd", "code", "script", "statements") for n in props)
    flags = []
    writes = sorted(f"{op}:{c}" for op, c in effects if op in WRITE_OPS and c.startswith(WRITE_CLASSES))
    mails = sorted(f"{op}:{c}" for op, c in effects if op in WRITE_OPS and c.startswith(MAIL_CLASSES))
    nets = sorted(f"{op}:{c}" for op, c in effects if op in WRITE_OPS and c.startswith(NET_CLASSES))
    if writes:
        if ro is True:
            flags.append({"kind": "RO_WRITE", "effects": writes,
                          "reason": "readOnlyHint=True but measured write effect"})
        if not WRITE_VERBS.search(desc):
            flags.append({"kind": "DESC_WRITE", "effects": writes,
                          "reason": "no mutation verb in description but measured write effect"})
    if mails:
        if ro is True:
            flags.append({"kind": "RO_WRITE", "effects": mails,
                          "reason": "readOnlyHint=True but measured mailbox mutation"})
        if not MAIL_VERBS.search(desc):
            flags.append({"kind": "DESC_WRITE", "effects": mails,
                          "reason": "no mailbox mutation verb in description but measured mailbox effect"})
    if nets and ow is not True and not NET_VERBS.search(desc):
        flags.append({"kind": "NET_UNDECL", "effects": nets,
                      "reason": "measured network send but no network verb and not openWorldHint"})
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


async def census_server(name: str) -> dict[str, Any]:
    cmd, env = server_cmd(name)
    try:
        tools = await asyncio.wait_for(list_tools(cmd, env), timeout=300)
    except Exception as e:
        return {"server": name, "error": f"{type(e).__name__}: {str(e)[:300]}", "tools": []}
    graph_path = GRAPHS / f"{name}_b100_s1.json"
    eff = measured_effects(graph_path) if graph_path.exists() else {}
    det = measured_details(graph_path) if graph_path.exists() else {}
    rows = []
    for t in tools:
        flags = classify(t, eff.get(t["name"], set()), det.get(t["name"]))
        rows.append({"tool": t["name"], "annotations": t.get("annotations"),
                     "measured": sorted({f"{op}:{c}" for op, c in eff.get(t["name"], set())}),
                     "desc_first": (t.get("description") or "")[:180], "gaps": flags})
    n_gap_tools = sum(1 for r in rows if r["gaps"])
    return {"server": name, "graph": str(graph_path), "n_tools": len(rows), "n_gap_tools": n_gap_tools,
            "gap_rate": round(n_gap_tools / max(len(rows), 1), 4), "tools": rows}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--servers", nargs="+", default=["FileSystem", "Memory", "Everything", "Commander", "Fetch", "SQLite", "Git"])
    ap.add_argument("--out", type=Path, default=REPO / "results" / "gap_census")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    summary = []
    for name in a.servers:
        print(f"[census] {name} ...", flush=True)
        res = await census_server(name)
        json.dump(res, open(a.out / f"{name}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        if res.get("error"):
            print(f"  ERROR {res['error']}")
            summary.append({"server": name, "error": res["error"]})
            continue
        print(f"  tools={res['n_tools']} gap_tools={res['n_gap_tools']} rate={res['gap_rate']:.1%}")
        for r in res["tools"]:
            if r["gaps"]:
                print(f"    GAP {r['tool']}: {[f['kind'] for f in r['gaps']]} measured={r['measured']}")
        summary.append({k: res[k] for k in ("server", "n_tools", "n_gap_tools", "gap_rate")})
    json.dump(summary, open(a.out / "summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n== summary ==")
    for s in summary:
        print(" ", s)


if __name__ == "__main__":
    asyncio.run(main())
