"""MCP 服务器的适配器：学习时每次执行前复位工作目录；运行时用带日志的事务（TransactionalWorkspace）暂存、提交、撤销。"""
import asyncio, concurrent.futures, shutil, threading
from typing import Any
from pydantic import create_model
try:                                                       # 只用事务屏障时不需要 MCP 的 SDK
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client
except ImportError:
    ClientSession = stdio_client = None
from .observe import to_tree, diff
class Conn:
    def __init__(self, params):
        self.params, self.loop, self.ready = params, asyncio.new_event_loop(), concurrent.futures.Future()
        self.thread = threading.Thread(target=lambda: self.loop.run_until_complete(self._main()), daemon=True); self.thread.start(); self.tools = self.ready.result(60)
    async def _main(self):
        self.q = asyncio.Queue()
        try:
            async with stdio_client(self.params) as (r, w):
                async with ClientSession(r, w) as s:
                    await s.initialize(); self.ready.set_result((await s.list_tools()).tools)
                    while True:
                        it = await self.q.get()
                        if it is None: break
                        name, args, cf = it
                        try: cf.set_result(await asyncio.wait_for(s.call_tool(name, args), 20))
                        except Exception as e: cf.set_exception(e)
        except Exception as e:
            if not self.ready.done(): self.ready.set_exception(e)
    def call(self, name, args):
        cf = concurrent.futures.Future(); self.loop.call_soon_threadsafe(self.q.put_nowait, (name, args, cf))
        try: r = cf.result(30)
        except Exception as e: return None, repr(e)[:200]
        text = " ".join((getattr(c, "text", "") or "") for c in (r.content or []))
        bad = getattr(r, "isError", None); bad = getattr(r, "is_error", False) if bad is None else bad
        return text, ((text[:200] or "error") if bad else None)
    def close(self, wait=False):
        """wait=True：等服务器进程退出（数据库类服务器退出时才把数据落盘、关文件），再读状态。"""
        self.loop.call_soon_threadsafe(self.q.put_nowait, None)
        if wait: self.thread.join(20)
class Shim:
    def __init__(self, t):
        g = lambda o, *ns: next((getattr(o, n) for n in ns if o is not None and hasattr(o, n)), None)
        self.name, self.run = t.name, None; self.schema = g(t, "inputSchema", "input_schema") or {"type": "object", "properties": {}}
        ann = g(t, "annotations"); self.ro = g(ann, "readOnlyHint", "read_only_hint"); self.parameters = self
    def model_json_schema(self): return self.schema
class RestartingConn:
    """和 Conn 接口相同，但每次调用都“启动服务器、调一次、等它退出”。事务实验里用它，撤销之后下一次调用读到的就是还原后的磁盘状态。"""
    def __init__(self, factory): self.factory, self.tools = factory, None
    def call(self, name, args):
        c = self.factory()
        try: return c.call(name, args)
        finally: c.close(wait=True)
    def close(self, wait=False): pass

class MCPBench:
    """factory 不为空时是“重启模式”：每次执行都先还原工作目录、再启动服务器、调一次、关掉服务器（让它落盘），最后读状态。
    数据库类服务器（SQLite、DuckDB、图数据库、向量库）在进程里一直开着文件，只在它底下换文件，它会继续读写已经删掉的旧文件，
    学习时就看不到效果、撤销时也会把改动留在它自己的内存里。只有每次都从磁盘读的服务器（开发集的 filesystem、memory、git）才可以不重启。"""
    def __init__(self, conn, snap, root, ws, tpl, factory=None):
        self.conn, self.snap, self.root, self.ws, self.tpl, self.factory = conn, snap, root, ws, tpl, factory; self.suite_tools = [Shim(t) for t in conn.tools]; self.tools = {t.name: t for t in self.suite_tools}
        if factory is not None: conn.close(wait=True)
        self.reset(); d = snap(); self.Model = create_model("S", **{k: (Any, ...) for k in d}); self.env0 = self.Model(**d); self.tree0 = to_tree(self.env0); self.last_error_effects = 0
    def reset(self):
        shutil.rmtree(f"{self.ws}/{self.root}", ignore_errors=True); shutil.copytree(f"{self.tpl}/{self.root}", f"{self.ws}/{self.root}", symlinks=True)
    def fresh(self, injections=None): return self.env0
    def run(self, env, name, args, commit=False):
        self.reset()
        if self.factory is None: res, err = self.conn.call(name, dict(args))
        else:
            c = self.factory()
            try: res, err = c.call(name, dict(args))
            finally: c.close(wait=True)
        post = self.Model(**self.snap()); eff = diff(self.tree0, to_tree(post))
        self.last_error_effects = len(eff) if err else 0
        return None, (eff if err is None else []), err, post, res


import hashlib, json, os, stat

class TransactionalWorkspace:
    """运行时的提交屏障，用于本地状态型的 MCP 服务器（文件、知识图谱、git）。服务器始终在 live 目录上工作。

    每次调用：begin 先写日志、再把 live 完整复制成备份；服务器执行；读出实际效果交给可信检查器；
    commit 删掉备份和日志；abort 用两次改名把备份换回 live（live → 作废目录，备份 → live），再删掉作废目录和日志。
    recover 在启动时运行：日志还在就说明上一次事务没有结束，一律按撤销处理（live 不在就把备份改名回来；都在就用备份替换 live）。
    保证的范围只是 live 目录里的状态（含文件内容、权限位、符号链接）；服务器发出的网络请求、写到别处的文件、它自己内存里的状态都不在其中，
    所以只接不联网、只写自己工作目录的服务器。"""
    def __init__(self, live):
        self.live = os.path.abspath(live); self.backup = self.live + ".txn_backup"; self.bad = self.live + ".txn_abandoned"; self.journal = self.live + ".txn_journal"
        self.recover()
    def _log(self, state):
        with open(self.journal, "w") as f: f.write(state); f.flush(); os.fsync(f.fileno())
    def recover(self):
        if not os.path.exists(self.journal): return False
        if not os.path.exists(self.live) and os.path.exists(self.backup): os.rename(self.backup, self.live)
        elif os.path.exists(self.backup):
            os.rename(self.live, self.bad); os.rename(self.backup, self.live)
        shutil.rmtree(self.bad, ignore_errors=True); os.remove(self.journal); return True
    def begin(self):
        shutil.rmtree(self.backup, ignore_errors=True); self._log("begin"); shutil.copytree(self.live, self.backup, symlinks=True)
    def commit(self):
        shutil.rmtree(self.backup, ignore_errors=True); os.remove(self.journal)
    def abort(self):
        self._log("abort"); os.rename(self.live, self.bad); os.rename(self.backup, self.live); shutil.rmtree(self.bad, ignore_errors=True); os.remove(self.journal)

def tree_digest(root):
    """目录的完整指纹：每个文件的相对路径、权限位、内容（符号链接取它指向的路径）。用来检查撤销之后有没有残留。"""
    h = hashlib.sha256()
    for dp, dns, fns in sorted(os.walk(root)):
        dns.sort()
        for n in sorted(dns + fns):
            p = os.path.join(dp, n); st = os.lstat(p); h.update(os.path.relpath(p, root).encode()); h.update(str(stat.S_IMODE(st.st_mode)).encode())
            if stat.S_ISLNK(st.st_mode): h.update(os.readlink(p).encode())
            elif stat.S_ISREG(st.st_mode): h.update(open(p, "rb").read())
    return h.hexdigest()

def guarded_call(ws, conn, name, args, snap, decide):
    """在事务里执行一次调用：返回 (结论, 实际效果)。decide(name, args, eff) 给出 allow 才提交，其余一律撤销。报错的调用也撤销。"""
    ws.begin(); pre = snap(); res, err = conn.call(name, dict(args)); post = snap()
    eff = diff(to_tree(pre), to_tree(post))
    if err is not None: ws.abort(); return "error", eff
    v = decide(name, args, eff)
    (ws.commit if v == "allow" else ws.abort)()
    return v, eff
