"""Plain-fuzzer graph of a held-out native server at the same budget (B=100, seed 1): the frozen V4 Fuzzer *without* the
schema synthesizer.  Feeds the "plain exploration graph" cell of struct_fix.attribution() so both native tools report
that cell.  Usage (image :mcp):  python3 experiments/struct_fix_plain.py --server excel
"""
import argparse
import copy
import json
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
sys.path.insert(0, "/wfx/legacy_2.4.1")
from ef4.fuzz import Fuzzer  # noqa: E402
from ef4.graph import build_graph  # noqa: E402
from mcp_runtime import MCPRuntime  # noqa: E402
from pydantic import create_model  # noqa: E402

import struct_fix  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--server", required=True, choices=["textedit", "excel"])
ap.add_argument("--budget", type=int, default=100)
a = ap.parse_args()
srv = struct_fix.server_textedit() if a.server == "textedit" else struct_fix.server_excel()
rt = MCPRuntime(srv)
shims = rt.tools()
env0 = create_model("S", files=(object, ...))(files=copy.deepcopy(rt.srv.template["files"]))
fr = Fuzzer(shims, rt, env0, seed=1).run(budget=a.budget)
g = build_graph(fr, shims)
g.save(f"{struct_fix.OUT}/graph_{a.server}_b{a.budget}_s1.json")
print(a.server, json.dumps({"exec": fr.n_exec, **g.stats()}, default=str))
