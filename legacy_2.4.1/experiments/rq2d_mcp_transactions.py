"""RQ2：真实 MCP 服务器上的提交屏障。三个官方本地状态型服务器（文件系统、知识图谱记忆、git），每个工具取学习时跑通过的调用：
  1 拒绝之后零残留：强制撤销，比较整个工作目录（含 .git、权限位、符号链接）的指纹，要和调用之前完全相同；
  2 放行之后效果都在：强制提交，调用之后的状态和执行时观察到的实际效果一致；
  3 崩溃恢复：执行之后、作出决定之前模拟崩溃（直接丢掉事务对象），重新打开时自动撤销；撤销做到一半（只改了一次名）崩溃，也能恢复；
  4 开销：每次调用多出来的时间。
运行：用装了 mcp 的虚拟环境，$MCP_PYTHON rq2d_mcp_transactions.py"""
import os as _os, sys as _sys; _H = _os.path.dirname(_os.path.abspath(__file__)); _sys.path[:0] = [_H, _os.path.dirname(_H)]
import collections, json, os, shutil, time
from mcp import StdioServerParameters
from effectfuzz.mcp import Conn, Shim, TransactionalWorkspace, tree_digest, guarded_call, RestartingConn, MCPBench
from effectfuzz.observe import to_tree
from effectfuzz.learn import Learner
from effectfuzz.mcp import MCPBench
import importlib.util
spec = importlib.util.spec_from_file_location("rq2d", _os.path.join(_H, "rq1e_learn_mcp.py"))
src = open(spec.origin, encoding="utf-8").read(); cut = src.index("B = int(sys.argv[1])")
ns = {"__file__": spec.origin}; exec(compile(src[:cut], spec.origin, "exec"), ns)          # 只取 rq2d 里的模板、状态读法和服务器参数，不跑它的实验
WS, TPL, SERVERS = ns["WS"], ns["TPL"], ns["SERVERS"]
OUT = collections.defaultdict(collections.Counter); per = []; TOOLS = {}
for sname, params, snap, root in SERVERS:
    ns["build_template"](); shutil.rmtree(WS, ignore_errors=True); shutil.copytree(TPL, WS, symlinks=True)
    rs = sname in ns.get("RESTART", set())                   # 数据库类服务器：每次调用都启动、调一次、等它退出，撤销后下一次读到的才是还原后的磁盘状态
    conn = Conn(params); b = MCPBench(conn, snap, root, WS, TPL, factory=(lambda p=params: Conn(p)) if rs else None); TOOLS[sname] = sorted(t.name for t in b.suite_tools)
    if rs: conn = RestartingConn(lambda p=params: Conn(p))
    calls = []
    for t in b.suite_tools:                                  # 每个工具取学习时跑通过的调用（至多 3 个，去重）
        m = Learner(b, seed=0, coherent=True, rich=True).learn(t, 30, "active"); seen = set()
        for a in m.ok_args:
            k = json.dumps(a, sort_keys=True, default=str)
            if k not in seen and len(seen) < 3: seen.add(k); calls.append((t.name, a))
    b.reset(); live = f"{WS}/{root}"; ws = TransactionalWorkspace(live)
    for name, a in calls:
        d0 = tree_digest(live); t0 = time.perf_counter(); v, eff = guarded_call(ws, conn, name, a, snap, lambda n, x, e: "reject"); t1 = time.perf_counter()
        changed = bool(eff); OUT[sname]["拒绝的调用"] += 1; OUT[sname]["其中有实际效果的"] += changed
        OUT[sname]["拒绝后零残留"] += tree_digest(live) == d0; OUT[sname]["撤销耗时毫秒合计"] += (t1 - t0) * 1000
        t2 = time.perf_counter(); conn.call(name, dict(a)); t3 = time.perf_counter(); b.reset(); OUT[sname]["不设屏障耗时毫秒合计"] += (t3 - t2) * 1000
        d1 = tree_digest(live); v2, eff2 = guarded_call(ws, conn, name, a, snap, lambda n, x, e: "allow"); post = snap()
        OUT[sname]["放行的调用"] += 1; OUT[sname]["放行后状态和观察到的效果一致"] += (not eff2) == (tree_digest(live) == d1)
        b.reset()
        if changed:                                           # 崩溃恢复：执行之后、作出决定之前崩溃
            d0 = tree_digest(live); ws.begin(); conn.call(name, dict(a)); del ws; ws = TransactionalWorkspace(live)
            OUT[sname]["执行后崩溃、重开后恢复"] += tree_digest(live) == d0; OUT[sname]["崩溃实验"] += 1
            d0 = tree_digest(live); ws.begin(); conn.call(name, dict(a)); ws._log("abort"); os.rename(ws.live, ws.bad)     # 撤销做到一半：live 已经改名
            ws = TransactionalWorkspace(live); OUT[sname]["撤销中途崩溃、重开后恢复"] += tree_digest(live) == d0
            b.reset()
        per.append(dict(server=sname, tool=name, args=a, effects=len(eff)))
    conn.close()
for s, c in OUT.items():
    n = c["拒绝的调用"]; print(f"{s}：调用 {n}（有实际效果的 {c['其中有实际效果的']}），拒绝后零残留 {c['拒绝后零残留']}/{n}，放行后一致 {c['放行后状态和观察到的效果一致']}/{c['放行的调用']}，"
                          f"执行后崩溃恢复 {c['执行后崩溃、重开后恢复']}/{c['崩溃实验']}，撤销中途崩溃恢复 {c['撤销中途崩溃、重开后恢复']}/{c['崩溃实验']}，"
                          f"平均每次调用：带屏障 {c['撤销耗时毫秒合计'] / max(1, n):.1f} 毫秒，不带 {c['不设屏障耗时毫秒合计'] / max(1, n):.1f} 毫秒")
import importlib.metadata as _md
def _ver(pkg):
    try: return _md.version(pkg)
    except Exception: return None
def _npm(name):
    try: return json.load(open(os.path.join(ns["NODE"], name, "package.json")))["version"]
    except Exception: return None
PROV = dict(tools=TOOLS, versions={"mcp": _ver("mcp"), "mcp-server-git": _ver("mcp-server-git"), "server-filesystem": _npm("server-filesystem"), "server-memory": _npm("server-memory")})   # 调用个数随工具数变化，记下来源
json.dump(dict(summary={k: dict(v) for k, v in OUT.items()}, calls=per, provenance=PROV), open("results_mcp_transactions.json", "w"), ensure_ascii=False, indent=1, default=str)
print("服务器版本与工具数：", PROV["versions"], {k: len(v) for k, v in TOOLS.items()})
