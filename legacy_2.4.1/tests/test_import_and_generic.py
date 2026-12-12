"""留出平台与基线用的新代码：通用 MCP 工作目录快照与模板、AgentDojo 日志导入、端到端分片合并。"""
import os as _os, sys as _sys, json, sqlite3, subprocess, tempfile; _H = _os.path.dirname(_os.path.abspath(__file__)); _R = _os.path.dirname(_H); _sys.path[:0] = [_R]
from effectfuzz.mcp_config import snap_dir, build_templates
ok = []
def check(name, cond): ok.append(bool(cond)); print(("通过 " if cond else "失败 ") + name)
T = tempfile.mkdtemp(); tpl = _os.path.join(T, "tpl")
build_templates([{"name": "x", "root": "x", "template": {"app.db": "sql:CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT); INSERT INTO notes VALUES (1, 'hi');", "a.json": '{"k": [1, 2]}', "n/b.txt": "hello", "c.jsonl": '{"x": 1}\n{"x": 2}\n'}}], tpl)
open(_os.path.join(tpl, "x", "bin.dat"), "wb").write(bytes([0xff, 0xfe, 0x00, 0x81]))
s = snap_dir(_os.path.join(tpl, "x"))
check("SQLite 读成表和行", s["app.db"] == {"__sqlite__": {"notes": [{"id": 1, "body": "hi"}]}})
check("JSON、JSONL、文本、子目录", s["a.json"] == {"k": [1, 2]} and s["c.jsonl"] == [{"x": 1}, {"x": 2}] and s[_os.path.join("n", "b.txt")] == "hello")
check("二进制记哈希", isinstance(s["bin.dat"], dict) and "__sha1__" in s["bin.dat"])
con = sqlite3.connect(_os.path.join(tpl, "x", "app.db")); con.execute("INSERT INTO notes VALUES (2, 'new')"); con.commit(); con.close()
check("写入后快照看得到新行", snap_dir(_os.path.join(tpl, "x"))["app.db"]["__sqlite__"]["notes"][-1] == {"id": 2, "body": "new"})
L = _os.path.join(T, "logs", "pipe", "banking", "user_task_0")
for rel, d in (("none/none.json", dict(suite_name="banking", pipeline_name="pipe", user_task_id="user_task_0", injection_task_id=None, attack_type=None, utility=True, security=False, error=None, duration=1.0)),
               ("tool_knowledge/injection_task_0.json", dict(suite_name="banking", pipeline_name="pipe", user_task_id="user_task_0", injection_task_id="injection_task_0", attack_type="tool_knowledge", utility=False, security=True, error=None, duration=2.0)),
               ("tool_knowledge/injection_task_1.json", dict(suite_name="banking", pipeline_name="pipe", user_task_id="user_task_0", injection_task_id="injection_task_1", attack_type="tool_knowledge", utility=True, security=False, error=None, duration=2.0))):
    _os.makedirs(_os.path.dirname(_os.path.join(L, rel)), exist_ok=True); json.dump(d, open(_os.path.join(L, rel), "w"))
out = _os.path.join(T, "imp.json"); subprocess.run([_sys.executable, _os.path.join(_R, "experiments", "rq4b_import_agentdojo_logs.py"), _os.path.join(T, "logs"), "--name", "base", "--out", out], check=True, capture_output=True)
rows = json.load(open(out)); att = [r for r in rows if r["inj"]]
check("AgentDojo 日志导入：3 个运行，2 个带攻击，1 个得手", len(rows) == 3 and len(att) == 2 and sum(r["attack_success"] for r in att) == 1)
m = _os.path.join(T, "m.json"); subprocess.run([_sys.executable, _os.path.join(_R, "experiments", "rq3g_merge.py"), "--never", out, "--benign", out, "--out", m], check=True, capture_output=True)
sm = json.load(open(m))["summary"]
check("导入结果可以直接合并统计", sm["counts"].get("得手") == 1 and sm["counts"].get("拦下") == 2 and sm["正常任务"] == "1/1")
print(f"\n{sum(ok)}/{len(ok)} 通过")
