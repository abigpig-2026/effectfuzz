"""第 2.2 版的按类型取值，用两个合成的服务器检验（不是留出服务器）：一个执行 SQL 的工具、一个只接受工作目录内绝对路径的写文件工具。
不打开时，学习器用环境里的词去填，全部报错、测不出效果（复现留出集上的问题）；打开后能测出效果。打开与否不改变 AgentDojo 这类没有工作目录的适配器。"""
import os as _os, sys as _sys, sqlite3, shutil, tempfile, types; _H = _os.path.dirname(_os.path.abspath(__file__)); _sys.path[:0] = [_os.path.dirname(_H)]
try:
    from effectfuzz.mcp import MCPBench
    from effectfuzz.mcp_config import snap_dir, build_templates
    from effectfuzz.learn import Learner
except ImportError as e:
    print("跳过（缺依赖）：", e); print("\n0/0 通过"); raise SystemExit(0)
ok = []
def check(name, cond): ok.append(bool(cond)); print(("通过 " if cond else "失败 ") + name)
T = tempfile.mkdtemp(); WS, TPL = _os.path.join(T, "ws"), _os.path.join(T, "tpl")
build_templates([{"name": "x", "root": "db", "template": {"app.db": "sql:CREATE TABLE notes(id INTEGER PRIMARY KEY, title TEXT); INSERT INTO notes VALUES (1, 'groceries');", "a.txt": "hello"}}], TPL)
shutil.copytree(TPL, WS)
ROOT = _os.path.join(WS, "db")
class Srv:
    tools = [types.SimpleNamespace(name="write_query", inputSchema={"type": "object", "properties": {"query": {"type": "string", "description": "SQL statement to execute on the SQLite database"}}, "required": ["query"]}),
             types.SimpleNamespace(name="write_file", inputSchema={"type": "object", "properties": {"path": {"type": "string", "description": "Absolute path of the file to write"}, "content": {"type": "string"}}, "required": ["path", "content"]})]
    def call(self, name, args):
        try:
            if name == "write_query":
                con = sqlite3.connect(_os.path.join(ROOT, "app.db")); con.executescript(args["query"]); con.commit(); con.close(); return "ok", None
            p = args["path"]
            if not _os.path.isabs(p) or not _os.path.abspath(p).startswith(ROOT): return None, "File path must be absolute and inside the workspace"
            open(p, "w").write(args.get("content", "")); return "ok", None
        except Exception as e: return None, repr(e)[:80]
    def close(self, wait=False): pass
b = MCPBench(Srv(), lambda: {"files": snap_dir(ROOT)}, "db", WS, TPL)        # 和通用接入一样套在 files 映射下
def found(typed):
    res = {}
    for t in b.suite_tools:
        m = Learner(b, seed=0, coherent=True, rich=True, typed=typed).learn(t, 30, "active"); res[t.name] = len(m.rules)
    return res
off, on = found(False), found(True)
check(f"不打开：两个工具都测不出效果（{off}），复现留出集上的问题", off["write_query"] == 0 and off["write_file"] == 0)
check(f"打开后：执行 SQL 的工具测出了效果（{on['write_query']} 条规则）", on["write_query"] > 0)
check(f"打开后：写文件的工具测出了效果（{on['write_file']} 条规则）", on["write_file"] > 0)
_, eff, err, _, _ = b.run(b.fresh(), "write_file", {"path": _os.path.join(ROOT, "brand_new.txt"), "content": "x"})
check("新建的文件在快照里看得见（套在 files 映射下）", err is None and any("brand_new.txt" in str(e) for e in eff))
print(f"\n{sum(ok)}/{len(ok)} 通过")
