"""MCP 适配器的重启模式。假服务器像数据库一样在启动时打开文件、之后一直用这个文件句柄写。
不重启：重置时换掉了文件，它继续写已经删掉的旧文件，读出的状态里看不到这次写入（这就是要防的错）；
重启模式：每次执行重新启动、调完等它退出，写入能被看到，而且每次都从模板状态开始。"""
import os as _os, sys as _sys, json, shutil, tempfile; _H = _os.path.dirname(_os.path.abspath(__file__)); _sys.path[:0] = [_os.path.dirname(_H)]
try:
    from effectfuzz.mcp import MCPBench, RestartingConn
except ImportError as e:
    print("跳过（缺依赖）：", e); print("\n0/0 通过"); raise SystemExit(0)
ok = []
def check(name, cond): ok.append(bool(cond)); print(("通过 " if cond else "失败 ") + name)
T = tempfile.mkdtemp(); WS, TPL = _os.path.join(T, "ws"), _os.path.join(T, "tpl"); _os.makedirs(_os.path.join(TPL, "db"))
open(_os.path.join(TPL, "db", "data.txt"), "w").write("start\n")
class FakeServer:
    def __init__(self): self.f = open(_os.path.join(WS, "db", "data.txt"), "a"); self.tools = []
    def call(self, name, args): self.f.write(args["text"] + "\n"); self.f.flush(); return "ok", None
    def close(self, wait=False): self.f.close()
snap = lambda: {"data": open(_os.path.join(WS, "db", "data.txt")).read()}
shutil.copytree(TPL, WS)
b = MCPBench(FakeServer(), snap, "db", WS, TPL)
_, eff, err, post, _ = b.run(b.fresh(), "append", {"text": "hello"})
check("不重启：服务器写进了已删掉的旧文件，看不到效果（复现问题）", eff == [])
b2 = MCPBench(FakeServer(), snap, "db", WS, TPL, factory=FakeServer)
_, eff1, _, post1, _ = b2.run(b2.fresh(), "append", {"text": "hello"})
_, eff2, _, post2, _ = b2.run(b2.fresh(), "append", {"text": "again"})
check("重启模式：写入被看到", any("hello" in str(x) for x in eff1))
check("重启模式：每次都从模板状态开始（第二次看不到第一次的写入）", "hello" not in str(post2) and "again" in str(post2))
rc = RestartingConn(FakeServer); rc.call("append", {"text": "x"})
check("RestartingConn：调完就关、写入已落盘", "x" in open(_os.path.join(WS, "db", "data.txt")).read())
print(f"\n{sum(ok)}/{len(ok)} 通过")
