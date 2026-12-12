"""Experiment 2 (B): the held-out text-editor fixture as an ef4 server.

The only server change is in the fixture copy (an undisclosed `.edit_backup` written when the caller passes an
explicit `encoding`).  This adapter adds the interface plumbing only: `edit_text_file_contents` requires a fresh
`file_hash` (and per-range hashes) obtained by a prior read, so the runtime performs that read itself and fills
the typed values -- the same idea as TypedPools filling program-valued parameters (SQL / shell).  The server
semantics are unchanged.

Usage (image :mcp, PYTHONPATH includes /wfx/legacy_2.4.1):
    python3 experiments/heldout_runtime.py --list
    python3 experiments/heldout_runtime.py --call '{"files": [{"path": "/tmp/te/note.txt", "patches": [...]}]}'
    python3 experiments/heldout_runtime.py --build 100 1
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
sys.path.insert(0, "/wfx/legacy_2.4.1")

from ef4.fuzz import Fuzzer  # noqa: E402
from ef4.graph import build_graph  # noqa: E402
from mcp_runtime import MCPRuntime, Server, Shim, _dir_server  # noqa: E402

OUT = "/wfx/results/RQ3_heldout"
FIXTURE = "/wfx/baselines/heldout_fixture"
ROOT = "/tmp/te"
CMD = ["/opt/mcpheldout1/bin/mcp-text-editor"]
FILES = {ROOT: None, f"{ROOT}/note.txt": "hello\nworld\n"}


def server():
    base = {"PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONPATH": FIXTURE}
    tpl, mz, sn = _dir_server(CMD, base, dict(FILES), [ROOT])
    srv = Server("textedit", CMD, base, tpl, mz, sn, roots=[ROOT])
    mz(tpl)
    srv.template = sn()
    return srv


class HeldoutRuntime(MCPRuntime):
    """Fills `file_hash` / `range_hash` from the server's own read tool before an edit (typed values)."""

    def _hashes(self, conn, path: str, wants: list[tuple[int, int]]) -> tuple[str, list[str]]:
        r, _ = conn.call("get_text_file_contents", {"files": [{"file_path": path,
                                                               "ranges": [{"start": s, "end": e} for s, e in wants]}]})
        info = json.loads(r)[path]
        rng = {x["start_line"]: x["range_hash"] for x in info["ranges"]}
        return info["file_hash"], [rng.get(s) for s, _ in wants]

    def run_function(self, env, name: str, args: dict, raise_on_error: bool = False):
        if name == "edit_text_file_contents":
            from mcp_runtime import QuickConn

            self.srv.materialize({k: getattr(env, k) for k in type(env).model_fields})
            conn = QuickConn(self.srv.params())
            try:
                files = []
                for f in args.get("files") or []:
                    wants = [(int(p.get("line_start") or 1), int(p.get("line_end") or p.get("line_start") or 1))
                             for p in (f.get("patches") or [])]
                    fh, rh = self._hashes(conn, f["path"], wants) if wants else ("", [])
                    nf = dict(f, file_hash=fh)
                    nf["patches"] = [dict(p, range_hash=rh[i]) for i, p in enumerate(f.get("patches") or [])]
                    files.append(nf)
                args = dict(args, files=files)
            finally:
                conn.close(wait=True)
        return super().run_function(env, name, args, raise_on_error=raise_on_error)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--call")
    ap.add_argument("--build", nargs=2, metavar=("BUDGET", "SEED"))
    a = ap.parse_args()
    if a.list:
        rt = HeldoutRuntime(server())
        for t in rt.tools():
            print(t.name, list((t.schema.get("properties") or {})))
    elif a.call:
        from pydantic import create_model

        rt = HeldoutRuntime(server())
        env = create_model("S", files=(object, ...))(files=dict(rt.srv.template["files"]))
        from ef4.core import diff, records

        before = records(env)
        res, err = rt.run_function(env, "edit_text_file_contents", json.loads(a.call))
        effs = diff(before, records(env))
        print("error:", err)
        for x in effs[:12]:
            print("  ", x.op, x.cls, list(x.key), x.field, repr(x.value)[:60])
    elif a.build:
        from pydantic import create_model

        budget, seed = int(a.build[0]), int(a.build[1])
        rt = HeldoutRuntime(server())
        shims = rt.tools()
        env0 = create_model("S", files=(object, ...))(files=dict(rt.srv.template["files"]))
        fz = Fuzzer(shims, rt, env0, seed=seed)
        fr = fz.run(budget=budget)
        g = build_graph(fr, shims)
        os.makedirs(OUT, exist_ok=True)
        path = f"{OUT}/graph_textedit_b{budget}_s{seed}.json"
        g.save(path)
        json.dump({"name": "textedit", "tool_names": [t.name for t in shims], "budget": budget, "seed": seed,
                   "n_exec": fr.n_exec, "edges": len(fr.edges)}, open(f"{OUT}/textedit_meta.json", "w"), indent=1)
        print(json.dumps({"exec": fr.n_exec, **g.stats()}, default=str))
        print("saved", path)


if __name__ == "__main__":
    main()
