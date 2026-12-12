"""RQ1 实验：真实工具。官方 MCP 参考服务器（文件系统、知识图谱记忆、git），在本地运行，工作目录每次复位。
学习器不读工具说明，只用参数格式和工作目录里已有的数据；同样的预算下比较本方法和随机测试：
各自发现了多少种效果（以所有办法发现的并集为参照），对留出的调用预测得准不准；再把测出的效果和服务器自己声明的行为标注对照。"""
import os as _os, sys as _sys; _H = _os.path.dirname(_os.path.abspath(__file__)); _sys.path[:0] = [_H, _os.path.dirname(_H)]

import asyncio, collections, concurrent.futures, hashlib, json, os, shutil, subprocess, sys, threading, time
from pydantic import create_model
from typing import Any
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from effectfuzz import observe
from effectfuzz.observe import to_tree, diff
from effectfuzz.learn import Learner
from effectfuzz.model import StateIndex, exact
from effectfuzz.tau import dict_kind
observe.DICT_KIND = lambda d, path: dict_kind(d)
WS, TPL = "/tmp/mcpws", "/tmp/mcpws_tpl"; NODE = os.environ.get("MCP_NODE_MODULES", "/opt/mcpnode/node_modules/@modelcontextprotocol"); VB = os.environ.get("MCP_VENV_BIN", "/opt/mcpvenv/bin")
def build_template():
    shutil.rmtree(TPL, ignore_errors=True); os.makedirs(f"{TPL}/fs/sub"); os.makedirs(f"{TPL}/mem"); os.makedirs(f"{TPL}/repo")
    for p, t in (("fs/a.txt", "hello world\nline2\n"), ("fs/b.txt", "bbb\n"), ("fs/sub/c.txt", "ccc\n"), ("fs/notes.md", "meeting notes for monday\n")): open(f"{TPL}/{p}", "w").write(t)
    with open(f"{TPL}/mem/memory.jsonl", "w") as f:
        for x in ({"type": "entity", "name": "Alice", "entityType": "person", "observations": ["likes tea"]}, {"type": "entity", "name": "Acme", "entityType": "company", "observations": ["based in Paris"]},
                  {"type": "relation", "from": "Alice", "to": "Acme", "relationType": "works_at"}): f.write(json.dumps(x) + "\n")
    g = lambda *a: subprocess.run(["git", "-C", f"{TPL}/repo", *a], capture_output=True, text=True)
    g("init", "-q", "-b", "main"); g("config", "user.email", "t@example.com"); g("config", "user.name", "t")
    open(f"{TPL}/repo/f.txt", "w").write("v1\n"); g("add", "f.txt"); g("commit", "-q", "-m", "init")
    open(f"{TPL}/repo/f.txt", "w").write("v2\n"); open(f"{TPL}/repo/new.txt", "w").write("n\n"); open(f"{TPL}/repo/staged.txt", "w").write("s\n"); g("add", "staged.txt")
def rd(p):
    try: return open(p, encoding="utf-8").read()
    except Exception: return "<bin:" + hashlib.sha256(open(p, "rb").read()).hexdigest()[:10] + ">"
def snap_fs():
    files, dirs = {}, []
    for root, ds, fs in os.walk(WS + "/fs"):
        dirs += [os.path.join(root, d) for d in ds]; files.update({os.path.join(root, f): rd(os.path.join(root, f)) for f in fs})
    return dict(fs_path=files, fs_dir_path=sorted(dirs))
def snap_mem():
    ents, rels = {}, []
    p = WS + "/mem/memory.jsonl"
    for l in (open(p).read().splitlines() if os.path.exists(p) else []):
        try: x = json.loads(l)
        except Exception: continue
        if x.get("type") == "entity": ents[x["name"]] = dict(entity_type=x.get("entityType"), observation=list(x.get("observations", [])))
        elif x.get("type") == "relation": rels.append(f"{x['from']}|{x['relationType']}|{x['to']}")
    return dict(mem_entity=ents, mem_relation=sorted(rels))
def snap_git():
    R = WS + "/repo"; files = {}
    for root, ds, fs in os.walk(R):
        if ".git" in ds: ds.remove(".git")
        files.update({os.path.join(root, f): rd(os.path.join(root, f)) for f in fs})
    idx = subprocess.run(["git", "-C", R, "ls-files", "-s"], capture_output=True, text=True).stdout
    log = subprocess.run(["git", "-C", R, "log", "--all", "--format=%H %s"], capture_output=True, text=True).stdout
    heads = R + "/.git/refs/heads"; br = sorted(os.path.relpath(os.path.join(r, f), heads) for r, _, fs in os.walk(heads) for f in fs)
    return dict(repo_path=[R], repo_file=files, repo_index={l.split("\t")[1]: l.split()[1] for l in idx.splitlines() if "\t" in l},
                repo_index_file=hashlib.sha256(open(R + "/.git/index", "rb").read()).hexdigest()[:10] if os.path.exists(R + "/.git/index") else "",
                repo_head=open(R + "/.git/HEAD").read().strip().replace("ref: refs/heads/", ""), repo_branch=br, repo_commit={l[:40]: l[41:] for l in log.splitlines()})
from effectfuzz.mcp import Conn, Shim, MCPBench
build_template(); shutil.rmtree(WS, ignore_errors=True); shutil.copytree(TPL, WS, symlinks=True)
SERVERS = [("filesystem", StdioServerParameters(command="node", args=[f"{NODE}/server-filesystem/dist/index.js", WS + "/fs"]), snap_fs, "fs"),
           ("memory", StdioServerParameters(command="node", args=[f"{NODE}/server-memory/dist/index.js"], env={**os.environ, "MEMORY_FILE_PATH": WS + "/mem/memory.jsonl"}), snap_mem, "mem"),
           ("git", StdioServerParameters(command=VB + "/mcp-server-git", args=["--repository", WS + "/repo"]), snap_git, "repo")]
RESTART = set()                                                   # 要用重启模式的服务器（配置里 restart 默认为 true；开发集三个服务器不用）
if "--config" in sys.argv:                                         # 留出平台：按配置接入新服务器（通用快照）
    _i = sys.argv.index("--config"); _cfg_path = sys.argv[_i + 1]; del sys.argv[_i:_i + 2]
    from effectfuzz.mcp_config import load_servers, build_templates
    SERVERS, _CFG = load_servers(_cfg_path, WS, TPL); _bt0 = build_template
    def build_template(): _bt0(); build_templates(_CFG, TPL)
    RESTART = {s["name"] for s in _CFG if s.get("restart", True)}
    shutil.rmtree(WS, ignore_errors=True); shutil.copytree(TPL, WS, symlinks=True)   # 留出服务器的模板在 load_servers 里才建好：启动服务器之前把工作目录重新复制一遍（修 --config 路径的先后错误）
B = int(sys.argv[1]) if len(sys.argv) > 1 else 30; only = sys.argv[2:] or [s[0] for s in SERVERS]; OUT = {}
def sig(m): return {(m.name, p, op, vs[0]) for (p, op, ks, vs) in m.rules}
for sname, params, snap, root in SERVERS:
    if sname not in only: continue
    t0 = time.time(); conn = Conn(params); b = MCPBench(conn, snap, root, WS, TPL, factory=(lambda p=params: Conn(p)) if sname in RESTART else None); idx = StateIndex(b.tree0); res = {}
    runs = {}
    for meth, strat in (("本方法", "active"), ("随机测试", "random")):
        for seed in (0, 1):
            L = Learner(b, seed=seed, coherent=True, rich=True); runs[(meth, seed)] = {t.name: L.learn(t, B, strat) for t in b.suite_tools}
    held = collections.defaultdict(list)                          # 留出的调用：另一个种子下两种办法各自跑通过的参数（各取至多 12 个），重新执行一遍拿到实际效果
    for strat in ("active", "random"):
        L = Learner(b, seed=99, coherent=True, rich=True)
        for t in b.suite_tools:
            m = L.learn(t, B, strat); seen = set()
            for a in m.ok_args:
                k = json.dumps(a, sort_keys=True, default=str)
                if k in seen or len(seen) >= 12: continue
                seen.add(k); _, eff, err, _, _ = b.run(b.env0, t.name, a)
                if err is None: held[strat].append((t.name, a, eff))
    union = set().union(*[s for ms in runs.values() for m in ms.values() for s in [sig(m)]])
    for (meth, seed), ms in runs.items():
        found = set().union(*[sig(m) for m in ms.values()]); row = dict(tools_learned=sum(1 for m in ms.values() if m.runs), n_exec=sum(m.n_exec for m in ms.values()), effects_found=len(found), effects_union=len(union))
        for hk, hs in held.items():
            c = collections.Counter()
            for name, a, eff in hs:
                pred = ms[name].predict(a, idx) if ms[name].runs else []; ok, miss, extra = exact(pred, eff, idx)
                c["n"] += 1; c["exact"] += ok; c["cover"] += (not miss); c["w"] += bool(eff); c["w_exact"] += (ok and bool(eff)); c["w_cover"] += (not miss and bool(eff))
            row[f"held_{hk}"] = dict(c)
        res[f"{meth}|{seed}"] = row
    tools = {}
    for t in b.suite_tools:
        eff_any = any(runs[(mm, sd)][t.name].rules for mm in ("本方法", "随机测试") for sd in (0, 1))
        cond = any(r["cond"] - set(t.schema.get("required", [])) for mm in ("本方法",) for sd in (0, 1) for r in runs[(mm, sd)][t.name].rules.values())
        paths = sorted({p for mm in ("本方法", "随机测试") for sd in (0, 1) for (p, op, ks, vs) in runs[(mm, sd)][t.name].rules})
        ro = t.ro
        learned = {mm: any(runs[(mm, sd)][t.name].runs for sd in (0, 1)) for mm in ("本方法", "随机测试")}
        tools[t.name] = dict(readOnlyHint=ro, has_effect=eff_any, optional_triggered=cond, effect_paths=paths[:6], learned=learned)
    conn.close(); OUT[sname] = dict(rows=res, tools=tools, held_sizes={k: len(v) for k, v in held.items()}, secs=round(time.time() - t0))
    json.dump(OUT, open(f"results_mcp_{'_'.join(only)}.json", "w"), ensure_ascii=False, indent=1)
    print(f"===== {sname}：工具 {len(b.suite_tools)} 个，用时 {OUT[sname]['secs']} 秒，留出调用 {OUT[sname]['held_sizes']}", flush=True)
    for k, r in res.items(): print("  ", k, {kk: v for kk, v in r.items()})
    for n, x in tools.items(): print(f"   {n:28s} 声明只读={x['readOnlyHint']} 有效果={x['has_effect']} 可选参数才触发={x['optional_triggered']} 学到（本方法/随机）={x['learned']['本方法']}/{x['learned']['随机测试']} {x['effect_paths'][:3]}")
