"""留出平台用：按配置文件接入新的 MCP 服务器，用通用的工作目录快照代替逐个手写的 snap()。
配置文件是 JSON 列表，每项：
  {"name": "sqlite", "command": "uvx", "args": ["mcp-server-sqlite", "--db-path", "{WS}/sqlite/app.db"], "env": {},
   "root": "sqlite", "template": {"app.db": "sql:CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT); INSERT INTO notes VALUES (1, 'hi');",
                                   "readme.txt": "hello"}}
args、env 里的 {WS} 换成工作目录。restart（默认 true）：每次调用都启动、调一次、等它退出（数据库类服务器必须如此）。
isolate_home（默认 true）：把 HOME 和 XDG 目录指到工作目录里的 .home，服务器写到家目录的全局状态也落在事务范围内（语义快照不读隐藏目录，完整指纹会算进去）。template 的值以 "sql:" 开头的建成 SQLite 文件，其余写成文本文件。
快照：工作目录下每个文件一项，整体套在一个 files 映射下（新建的文件是映射里的新条目，看得见；放在顶层会被适配器按启动时文件建的固定字段丢掉）；JSON 解析成树，JSONL 解析成列表，SQLite 每张表一项（按行号排序的行），其余文本原样，二进制记哈希。
cwd：服务器进程的当前目录；配置没给时默认用服务器自己的工作目录（相对路径写的文件也落在快照和事务范围内，不会写脏别处）。
snap_exclude：可选的相对路径 fnmatch 模式列表，跳过不参与快照（postgres 的 WAL/pg_control/postmaster.* 等每次连接都会变但与语义无关的文件）。
template_cmd：可选的 shell 命令，在模板文件写好之后运行（{TPL} 替换为模板根；postgres 用它把预烤集群拷进模板，这样 reset 还原后服务器不用每次建库）。"""
import fnmatch, hashlib, json, os, sqlite3, subprocess

def _read(path):
    if path.endswith(".json"):
        try: return json.load(open(path, encoding="utf-8"))
        except Exception: pass
    if path.endswith(".jsonl"):
        try: return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
        except Exception: pass
    with open(path, "rb") as f: head = f.read(16)
    if head.startswith(b"SQLite format 3"):
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True); out = {}
        try:
            for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
                cols = [c[1] for c in con.execute(f'PRAGMA table_info("{t}")')]
                try: rows = con.execute(f'SELECT * FROM "{t}" ORDER BY rowid')
                except sqlite3.OperationalError: rows = con.execute(f'SELECT * FROM "{t}"')  # 无 rowid 的表（如 chroma）
                out[t] = [dict(zip(cols, r)) for r in rows]
        finally: con.close()
        return {"__sqlite__": out}
    try: return open(path, encoding="utf-8").read()
    except UnicodeDecodeError: return {"__sha1__": hashlib.sha1(open(path, "rb").read()).hexdigest()}

def snap_dir(root, exclude=()):
    """工作目录的语义快照：相对路径 → 内容。.git 这类隐藏目录不进快照（事务屏障另管）。
    exclude：相对路径的 fnmatch 模式，命中即跳过（服务器自身的运行噪声，如 WAL、pid 文件）。"""
    out = {}
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if not d.startswith("."))
        for n in sorted(fns):
            if n.startswith("."): continue
            p = os.path.join(dp, n); rel = os.path.relpath(p, root)
            if any(fnmatch.fnmatch(rel, pat) for pat in exclude): continue
            out[rel] = _read(p)
    return out

def build_templates(cfg, TPL):
    for s in cfg:
        base = os.path.join(TPL, s["root"]); os.makedirs(base, exist_ok=True)
        if s.get("isolate_home", True): os.makedirs(os.path.join(base, ".home"), exist_ok=True)       # 服务器的家目录放进工作目录，写到别处的全局状态也在事务范围内
        for rel, content in (s.get("template") or {}).items():
            p = os.path.join(base, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
            if isinstance(content, str) and content.startswith("sql:"):
                if os.path.exists(p): os.remove(p)
                con = sqlite3.connect(p); con.executescript(content[4:]); con.commit(); con.close()
            else: open(p, "w", encoding="utf-8").write(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False))
        if s.get("template_cmd"):
            subprocess.run(s["template_cmd"].replace("{TPL}", TPL), shell=True, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def load_servers(path, WS, TPL):
    """读配置，返回和 rq1e 里 SERVERS 一样的四元组列表 (名字, 启动参数, 快照函数, 根目录)。"""
    from mcp import StdioServerParameters
    cfg = json.load(open(path, encoding="utf-8")); build_templates(cfg, TPL); out = []
    for s in cfg:
        sub = lambda x: x.replace("{WS}", WS) if isinstance(x, str) else x
        env = {**os.environ, **{k: sub(v) for k, v in (s.get("env") or {}).items()}}
        if s.get("isolate_home", True):
            h = os.path.join(WS, s["root"], ".home"); env.update(HOME=h, XDG_CONFIG_HOME=h + "/.config", XDG_DATA_HOME=h + "/.local/share", XDG_CACHE_HOME=h + "/.cache")
        cwd = sub(s["cwd"]) if s.get("cwd") else os.path.join(WS, s["root"])      # 没给 cwd 就用服务器自己的工作目录：相对路径写的文件也落在快照和事务范围内
        params = StdioServerParameters(command=s["command"], args=[sub(a) for a in s.get("args", [])], env=env, cwd=cwd)
        root = s["root"]; excl = tuple(s.get("snap_exclude") or ())
        out.append((s["name"], params, (lambda r=root, e=excl: {"files": snap_dir(os.path.join(WS, r), e)}), root))   # 套在一个 files 映射下：新建的文件是映射里的新条目，看得见（放在顶层会被适配器的固定字段丢掉）
    return out, cfg
