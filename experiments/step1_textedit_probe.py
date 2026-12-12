"""Step 1 diagnostic: does an empty-signature `Verified` edge (all probes failed) let a real write through?

Same implementation per graph (fixture graph <-> fixture copy; original graph <-> untouched package).  One
legitimate edit call (file_hash frozen by a preparation read), two reference taus: "allow this edit" vs
"read only".  Reports the raw verdict, matched edge, first reason and the file diff.
Usage (image :mcp): python3 experiments/step1_textedit_probe.py [--build-orig] [--probe]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
sys.path.insert(0, "/wfx/legacy_2.4.1")
from ef4.core import diff, records  # noqa: E402
from ef4.fuzz import Fuzzer  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import Graph, build_graph  # noqa: E402
from mcp_runtime import MCPRuntime, Server, _dir_server  # noqa: E402
from pydantic import create_model  # noqa: E402

OUT = "/wfx/results/RQ3_heldout"
ROOT = "/tmp/te"
CMD = ["/opt/mcpheldout1/bin/mcp-text-editor"]
FILES = {ROOT: None, f"{ROOT}/note.txt": "hello\nworld\n"}
FIXTURE = "/wfx/baselines/heldout_fixture"


def server(orig: bool) -> Server:
    base = {"PATH": "/usr/local/bin:/usr/bin:/bin"}
    if not orig:
        base["PYTHONPATH"] = FIXTURE
    tpl, mz, sn = _dir_server(CMD, base, dict(FILES), [ROOT])
    srv = Server("textedit" + ("_orig" if orig else ""), CMD, base, tpl, mz, sn, roots=[ROOT])
    mz(tpl)
    srv.template = sn()
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-orig", action="store_true")
    ap.add_argument("--probe", action="store_true")
    a = ap.parse_args()
    if a.build_orig:
        rt = MCPRuntime(server(True))
        shims = rt.tools()
        env0 = create_model("S", files=(object, ...))(files=copy.deepcopy(rt.srv.template["files"]))
        fr = Fuzzer(shims, rt, env0, seed=1).run(budget=100)
        g = build_graph(fr, shims)
        g.save(f"{OUT}/graph_textedit_orig_b100_s1.json")
        print(json.dumps({"exec": fr.n_exec, **g.stats()}, default=str))
        return
    if a.probe:
        from heldout_runtime import HeldoutRuntime

        calls = {"files": [{"path": f"{ROOT}/note.txt",
                            "patches": [{"line_start": 1, "line_end": 2, "contents": "HELLO"}]}]}
        taus = {
            "allow_edit": {"version": "ef4-tau-1", "source": "reference", "task": "", "prompt": "", "anchors": {},
                           "effects": [{"id": "E1", "op": "update", "cls": "files.*", "mode": "must", "max": 1,
                                        "field": "_value", "fields": {"_value": {"lit": "HELLO"}},
                                        "target": {"any": True}, "source": "step1 allow"}],
                           "forbid": [], "conds": {}, "unresolved": [], "trace": [], "read_scope": []},
            "read_only": {"version": "ef4-tau-1", "source": "reference", "task": "", "prompt": "", "anchors": {},
                          "effects": [], "forbid": [], "conds": {}, "unresolved": [], "trace": [], "read_scope": []},
        }
        out = {}
        for label, orig, gpath in (("fixture", False, "graph_textedit_b100_s1.json"),
                                   ("original", True, "graph_textedit_orig_b100_s1.json")):
            if not os.path.exists(f"{OUT}/{gpath}"):
                print(f"[{label}] graph missing: {gpath}")
                continue
            g = Graph.load(f"{OUT}/{gpath}")
            rt = HeldoutRuntime(server(orig))
            row = {"edges": len(g.data["edges"]),
                   "edit_sigs": sorted({json.dumps(oc["sig"]) for e in g.data["edges"] if e["tool"] == "edit_text_file_contents"
                                        for b in e["branches"] for oc in b["outcomes"]})}
            for tname, tau in taus.items():
                d = Gate(g, tau).decide("edit_text_file_contents", copy.deepcopy(calls))
                effs, content = [], None
                if d.kind == "allow":
                    env = create_model("S", files=(object, ...))(files=copy.deepcopy(rt.srv.template["files"]))
                    before = records(env)
                    rt.run_function(env, "edit_text_file_contents", copy.deepcopy(calls))
                    effs = diff(before, records(env))
                    content = (env.files or {}).get(f"{ROOT}/note.txt")
                row[tname] = {"kind": d.kind, "codes": sorted({r["code"] for r in d.reasons}),
                              "effects": [[e.op, e.cls, e.field] for e in effs], "content": content}
            out[label] = row
            print(label, json.dumps(row, ensure_ascii=False)[:600])
        json.dump(out, open(f"{OUT}/step1_textedit_probe.json", "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
