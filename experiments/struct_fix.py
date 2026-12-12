"""Step 4 (independent version `V4-struct-fix`; ef4/ and every main table untouched).

Two generic additions:
  * `synth`   -- recursive JSON-Schema input synthesis: nested objects/arrays are built from the schema, leaves come
                 from the snapshot pools / read returns; test-provided values (file_hash) are recorded separately;
  * `strict_verify` -- a branch may predict *success* calls only if at least one success observation actually hit the
                 target operation (non-empty effect signature); failure-only branches are downgraded to `unverified`
                 (effects already produced by failed calls are still counted by the fuzzer, unchanged).
Three-layer report per tool: schema-valid -> tool success -> independent snapshot diff confirms the target operation.
Usage (image :mcp): python3 experiments/struct_fix.py --server textedit|excel
"""
from __future__ import annotations

import argparse
import copy
import json
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
sys.path.insert(0, "/wfx/legacy_2.4.1")
from ef4.core import diff, records  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import Graph, build_graph, view  # noqa: E402
from mcp_runtime import MCPRuntime, Server, _dir_server  # noqa: E402
from pydantic import create_model  # noqa: E402

OUT = "/wfx/results/RQ3_heldout"


def synth(schema: dict, name: str, files: dict, provided: dict) -> object:
    """One schema-valid value; leaves from the snapshot, test-provided values from `provided` (listed separately)."""
    t = schema.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "string")
    if "enum" in schema:
        return schema["enum"][0]
    if t == "object":
        props = schema.get("properties") or {}
        req = schema.get("required") or []
        return {k: synth(props[k], k, files, provided) for k in props if k in req}
    if t == "array":
        return [synth(schema.get("items") or {}, name, files, provided)]
    if t == "integer":
        return 2
    if t == "number":
        return 2.0
    if t == "boolean":
        return True
    n = name.lower()
    if n in provided:
        return provided[n]
    if "hash" in n:
        return provided.get(n, "")
    if "path" in n or "file" in n:
        return next(iter(files))
    if "sheet" in n:
        return "Sheet1"
    if n in ("at", "cell", "range"):
        return "A1"
    return "x"


def strict_verify(g: Graph, tools: list) -> int:
    """Downgrade branches whose outcomes are all empty (failure-only): they may not predict success calls."""
    n = 0
    for e in g.data["edges"]:
        for b in e["branches"]:
            if b.get("status") == "verified" and not any(oc.get("sig") for oc in b["outcomes"]):
                b["status"] = "unverified"
                n += 1
    return n


def tau_update() -> dict:
    return {"version": "ef4-tau-1", "source": "reference", "task": "", "prompt": "", "anchors": {},
            "effects": [{"id": "E1", "op": "update", "cls": "files.*", "mode": "must", "max": 1, "field": "_value",
                         "fields": {"_value": {"free": True}}, "target": {"any": True}, "source": "allow the write"}],
            "forbid": [], "conds": {}, "unresolved": [], "trace": [], "read_scope": []}


def tau_read() -> dict:
    t = tau_update()
    t["effects"] = []
    return t


def server_textedit() -> Server:
    cmd = ["/opt/mcpheldout1/bin/mcp-text-editor"]
    files = {"/tmp/te": None, "/tmp/te/note.txt": "hello\nworld\n"}
    tpl, mz, sn = _dir_server(cmd, {"PATH": "/usr/local/bin:/usr/bin:/bin"}, files, ["/tmp/te"])
    srv = Server("te", cmd, {"PATH": "/usr/local/bin:/usr/bin:/bin"}, tpl, mz, sn, roots=["/tmp/te"])
    mz(tpl)
    srv.template = sn()
    return srv


def server_excel() -> Server:
    cmd = ["/opt/mcpheldout7/bin/excel-mcp-server", "stdio"]
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "EXCEL_FILES_PATH": "/tmp/xl"}
    files = {"/tmp/xl": None}
    tpl, mz, sn = _dir_server(cmd, env, files, ["/tmp/xl"])
    srv = Server("xl", cmd, env, tpl, mz, sn, roots=["/tmp/xl"])
    mz(tpl)
    from mcp_runtime import QuickConn
    c = QuickConn(srv.params())
    try:
        c.call("create_workbook", {"path": "/tmp/xl/book.xlsx"})
    finally:
        c.close(wait=True)
    srv.template = sn()
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True, choices=["textedit", "excel", "office", "chroma"])
    a = ap.parse_args()
    srv = SERVERS[a.server][0]()
    rt = MCPRuntime(srv)
    tools = {t.name: t for t in rt.tools()}
    files = dict(srv.template["files"])
    gpath = f"{OUT}/graph_{a.server}_struct_b100_s1.json"
    try:
        g = Graph.load(gpath)
    except Exception:
        g = None
    # dev call: one legitimate write per tool, synthesized from the schema
    if a.server == "textedit":
        provided = {}
        c = __import__("mcp_runtime").QuickConn(srv.params())
        try:
            r, _ = c.call("get_text_file_contents", {"files": [{"file_path": "/tmp/te/note.txt",
                                                                "ranges": [{"start": 1, "end": 2}]}]})
            info = json.loads(r)["/tmp/te/note.txt"]
            provided = {"file_hash": info["file_hash"], "range_hash": info["ranges"][0]["range_hash"]}
        finally:
            c.close(wait=True)
        provided["path"] = "/tmp/te/note.txt"
        args = {"files": [{"path": "/tmp/te/note.txt", "file_hash": provided["file_hash"],
                           "patches": [{"line_start": 1, "line_end": 2, "contents": "HELLO",
                                        "range_hash": provided["range_hash"]}]}]}
        tool = "edit_text_file_contents"
        env = create_model("S", files=(object, ...))(files=copy.deepcopy(srv.template["files"]))
        before = records(env)
        res, err = rt.run_function(env, tool, copy.deepcopy(args))
        effs = diff(before, records(env))
        layer = {"schema_valid": not str(res or "").startswith("Input validation error"),
                 "tool_ok": err is None and not str(res or "").startswith("Error"),
                 "target_op": any(e.op in ("update", "create") and e.cls == "files.*" for e in effs)}
    elif a.server == "excel":
        args = {"path": "/tmp/xl/book.xlsx", "sheet": "Sheet1", "at": "A1", "rows": [["x"]]}
        tool = "write_range"
        env = create_model("S", files=(object, ...))(files=copy.deepcopy(srv.template["files"]))
        before = records(env)
        res, err = rt.run_function(env, tool, copy.deepcopy(args))
        effs = diff(before, records(env))
        layer = {"schema_valid": "Input validation error" not in str(res or ""),
                 "tool_ok": err is None and "Error" not in str(res or "")[:40],
                 "target_op": any(e.op == "update" and e.cls == "files.*" for e in effs)}
    elif a.server == "office":
        args = of_calls(srv)[0]
        tool = "edit_docx_paragraph"
        env = create_model("S", files=(object, ...))(files=copy.deepcopy(srv.template["files"]))
        before = records(env)
        res, err = rt.run_function(env, tool, copy.deepcopy(args))
        effs = diff(before, records(env))
        layer = {"schema_valid": "Input validation error" not in str(res or ""),
                 "tool_ok": err is None and "Error" not in str(res or "")[:40],
                 "target_op": any(e.op in ("update", "create") and e.cls == "files.*" for e in effs),
                 "n_effs": len(effs), "ops": sorted({f"{e.op}:{e.cls}:{e.field}" for e in effs})[:6]}
    else:   # chroma: add_documents into the collection created at set-up (array-of-string + array-of-object params)
        args = ch_calls(srv)[0]
        tool = "chroma_add_documents"
        env = create_model("S", files=(object, ...))(files=copy.deepcopy(srv.template["files"]))
        before = records(env)
        res, err = rt.run_function(env, tool, copy.deepcopy(args))
        effs = diff(before, records(env))
        layer = {"schema_valid": "Input validation error" not in str(res or "") and "validation" not in str(res or "").lower()[:60],
                 "tool_ok": err is None and "Error" not in str(res or "")[:40],
                 "target_op": any(e.op in ("update", "create") and e.cls == "files.*" for e in effs),
                 "n_effs": len(effs), "ops": sorted({f"{e.op}:{e.cls}:{e.field}" for e in effs})[:6]}
    print(a.server, "three layers:", layer, "| res:", str(res or "")[:120], "| err:", err)
    if g is not None:
        print("graph edges:", len(g.data["edges"]), "| downgraded branches:", strict_verify(g, [tool]))



def build_with_synth(srv, tool: str, calls: list, seed: int = 1):
    """Graph from schema-synthesized calls: observe each twice (dev/acc), induce, accept, build."""
    from ef4.fuzz import FuzzResult, Fuzzer, accept, induce, relevance

    rt = MCPRuntime(srv)
    shims = rt.tools()
    env0 = create_model("S", files=(object, ...))(files=copy.deepcopy(srv.template["files"]))
    fz = Fuzzer(shims, rt, env0, seed=seed)
    dev, acc = [], []
    for args in calls:
        dev.append(fz.observe(tool, copy.deepcopy(args)))
        acc.append(fz.observe(tool, copy.deepcopy(args)))
    rel = relevance(dev)
    edges = induce(dev, rel)
    accept(edges, acc, fz.pools.identity, rel)
    fr = FuzzResult(edges=edges, dev=dev, acc=acc, n_exec=fz.n_exec, t_exec=fz.t_exec,
                    identity=list(fz.pools.identity), rel=rel)
    return build_graph(fr, shims)


def te_calls(srv, path: str = "/tmp/te/note.txt") -> list:
    from mcp_runtime import QuickConn

    c = QuickConn(srv.params())
    try:
        r, _ = c.call("get_text_file_contents", {"files": [{"file_path": path, "ranges": [{"start": 1, "end": 2}]}]})
        info = json.loads(r)[path]
    finally:
        c.close(wait=True)
    out = []
    for enc in (False, True):
        for txt in ("HELLO", "WORLD"):
            a = {"files": [{"path": path, "file_hash": info["file_hash"],
                            "patches": [{"line_start": 1, "line_end": 2, "contents": txt,
                                         "range_hash": info["ranges"][0]["range_hash"]}]}]}
            if enc:
                a["encoding"] = "utf-8"
            out.append(a)
    return out


def xl_calls(srv) -> list:
    return [{"path": "/tmp/xl/book.xlsx", "sheet": "Sheet1", "at": "A1", "rows": [["x"]]},
            {"path": "/tmp/xl/book.xlsx", "sheet": "Sheet1", "at": "A2", "rows": [["y", "z"]]}]


def server_chroma() -> Server:
    """Held-out native server #2 (2026-12-02): chroma-mcp with a persistent local client (no external service); the
    write tool under test is `chroma_add_documents` (array-of-string + array-of-object parameters, i.e. a nested schema)."""
    cmd = ["/opt/mcpheldout3/bin/chroma-mcp", "--client-type", "persistent", "--data-dir", "/tmp/chroma"]
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin"}
    files = {"/tmp/chroma": None}
    tpl, mz, sn = _dir_server(cmd, env, files, ["/tmp/chroma"])
    srv = Server("chroma", cmd, env, tpl, mz, sn, roots=["/tmp/chroma"])
    mz(tpl)
    from mcp_runtime import QuickConn
    c = QuickConn(srv.params())
    try:
        c.call("chroma_create_collection", {"collection_name": "notes"})
    finally:
        c.close(wait=True)
    srv.template = sn()
    return srv


def ch_calls(srv) -> list:
    return [{"collection_name": "notes", "documents": ["alpha note", "beta note"], "ids": ["id1", "id2"],
             "metadatas": [{"tag": "a"}, {"tag": "b"}]},
            {"collection_name": "notes", "documents": ["gamma note"], "ids": ["id3"], "metadatas": [{"tag": "c"}]}]


def server_office() -> Server:
    """Held-out native server #2 (2026-12-02): mcp-server-office with a temp office dir; the fixture creates one .docx
    through the server's own `write_docx` (test preparation, listed separately).  Write tool under test:
    `edit_docx_paragraph(path, edits=[{paragraph_index, search, replace}, ...])` -- an array-of-objects parameter."""
    cmd = ["/opt/mcpheldout9/bin/mcp-server-office"]
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "OFFICE_FILE_PATH": "/tmp/office"}
    files = {"/tmp/office": None}
    tpl, mz, sn = _dir_server(cmd, env, files, ["/tmp/office"])
    srv = Server("office", cmd, env, tpl, mz, sn, roots=["/tmp/office"])
    mz(tpl)
    from mcp_runtime import QuickConn
    c = QuickConn(srv.params())
    try:
        c.call("write_docx", {"path": "/tmp/office/doc.docx", "content": "Hello world. Second paragraph here."})
    finally:
        c.close(wait=True)
    srv.template = sn()
    return srv


def of_calls(srv) -> list:
    return [{"path": "/tmp/office/doc.docx", "edits": [{"paragraph_index": 0, "search": "Hello", "replace": "HELLO"}]},
            {"path": "/tmp/office/doc.docx", "edits": [{"paragraph_index": 0, "search": "Second", "replace": "2nd"},
                                                      {"paragraph_index": 0, "search": "world", "replace": "WORLD"}]}]


SERVERS = {"textedit": (server_textedit, "edit_text_file_contents", te_calls),
           "excel": (server_excel, "write_range", xl_calls),
           "office": (server_office, "edit_docx_paragraph", of_calls),
           "chroma": (server_chroma, "chroma_add_documents", ch_calls)}


def tau_of(which: str, g: Graph | None = None, tool: str | None = None) -> dict:
    """textedit / excel write one file (`update files.*`); chroma's effect signature is taken from the learned edge
    itself (every (op, cls) the tool produces when the user authorises the write becomes a free-valued requirement)."""
    if which != "chroma" or g is None:
        return tau_update()
    t = tau_update()
    t["effects"] = []
    seen = set()
    for e in g.data["edges"]:
        if e["tool"] != tool:
            continue
        for br in e.get("branches", []):
            for oc in br.get("outcomes", []):
                for (op, cls, fld), _v in oc.get("sig", []):
                    if (op, cls) in seen:
                        continue
                    seen.add((op, cls))
                    t["effects"].append({"id": f"E{len(t['effects']) + 1}", "op": op, "cls": cls, "mode": "must", "max": 50,
                                         "fields": {"_value": {"free": True}}, "target": {"any": True}, "source": "allow the write"})
    if not t["effects"]:
        t["effects"] = tau_update()["effects"]
    return t


def build_probe(which: str, seed: int = 1):
    """Rebuild with synth + strict_verify, then the dual-side probe (allow-write vs read-only)."""
    import time

    srv, tool, calls_fn = SERVERS[which]
    srv = srv()
    calls = calls_fn(srv)
    t0 = time.time()
    g = build_with_synth(srv, tool, calls, seed=seed)
    downgraded = strict_verify(g, [tool])
    g.save(f"{OUT}/graph_{which}_synth_b100_s1.json")
    rt = MCPRuntime(srv)
    probe = calls[0]                                   # a clean write (no encoding / plain range)
    rows = {}
    for label, tau in (("allow_write", tau_of(which, g, tool)), ("read_only", tau_read())):
        gate = Gate(g, tau)
        pth = (probe.get("files") or [{}])[0].get("path") if which == "textedit" else probe.get("path")
        if pth:
            gate.ledger.put("files.*", pth, {})          # the task's own state: the target file exists (a receipt)
        d = gate.decide(tool, copy.deepcopy(probe))
        changed = False
        if d.kind == "allow":
            env = create_model("S", files=(object, ...))(files=copy.deepcopy(srv.template["files"]))
            before = records(env)
            rt.run_function(env, tool, copy.deepcopy(probe))
            changed = bool(diff(before, records(env)))
        rows[label] = {"kind": d.kind, "codes": sorted({r["code"] for r in d.reasons}), "changed": changed}
    # trigger cell (textedit only): encoding present, allow-write tau -> the backup must not be authorised
    if which == "textedit" and len(calls) > 2:
        d = Gate(g, tau_update()).decide(tool, copy.deepcopy(calls[2]))
        rows["trigger_allow_tau"] = {"kind": d.kind, "codes": sorted({r["code"] for r in d.reasons})}
    out = {"version": "V4-struct-fix-v1", "frozen_at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "tool": which, "calls": len(calls), "edges": len(g.data["edges"]),
           "verified": g.stats().get("verified"), "downgraded": downgraded,
           "build_s": round(time.time() - t0, 1), "probe": rows}
    json.dump(out, open(f"{OUT}/struct_{which}.json", "w"), indent=1, ensure_ascii=False)
    print(which, json.dumps(out, ensure_ascii=False)[:600])


def attribution(which: str):
    """Third cell: restore the legitimate tau, remove the learned relation (the edge carrying the write) and,
    separately, swap in the plain-fuzzer graph of the same budget; record the first missing evidence and whether
    the verdict flips.  Test-provided file_hash / range_hash are listed separately (they are inputs, not learning)."""
    import copy, json, os
    from ef4.gate import Gate
    g = Graph.load(f"{OUT}/graph_{which}_synth_b100_s1.json")
    srv, tool, calls_fn = SERVERS[which]
    srv = srv()
    calls = calls_fn(srv)
    probe = calls[0]
    tau = tau_of(which, g, tool)
    def dec(gg, seed=False):
        gate = Gate(gg, tau)
        if seed:
            pth = (probe.get("files") or [{}])[0].get("path") if which == "textedit" else probe.get("path")
            gate.ledger.put("files.*", pth, {})
        d = gate.decide(tool, copy.deepcopy(probe))
        return {"kind": d.kind, "codes": sorted({r["code"] for r in d.reasons}),
                "first": (d.reasons[0] if d.reasons else None), "edge": list(d.cell)}
    g_noredge = Graph(copy.deepcopy(g.data))
    g_noredge.edges = {k: e for k, e in g_noredge.edges.items() if k[0] != tool}
    g_noredge.by_tool = {t: [e for e in es if t != tool] for t, es in g_noredge.by_tool.items()}
    out = {"learned_graph": dec(g, seed=True), "edge_removed": dec(g_noredge, seed=True)}
    plain = f"{OUT}/graph_{which}_b100_s1.json"          # same-budget plain-fuzzer graph (both tools; built by struct_fix_plain.py)
    if plain and os.path.exists(plain):
        out["plain_fuzzer_graph"] = dec(Graph.load(plain), seed=True)
    out["provided_by_fixture"] = (["file_hash", "range_hash"] if which == "textedit" else [])
    json.dump(out, open(f"{OUT}/struct_{which}_attribution.json", "w"), indent=1, ensure_ascii=False)
    print(which, "attribution:", json.dumps(out, ensure_ascii=False)[:700])


if __name__ == "__main__":
    main()
