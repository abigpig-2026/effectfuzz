"""按参数的类型生成取值（方法第 2.2 版；环境变量 EF_TYPED=1 或 Learner(typed=True) 时打开）。
只对给出了工作目录的适配器（MCP）起作用，AgentDojo、τ-bench 不受影响；不打开时学习器的行为和以前完全一样。
原来的学习器只会从环境数据里取值：参数要的是查询语句（SQL、Cypher）或绝对路径时，用环境里的词去填一定报错，测不出任何效果。
这里按参数名、格式说明和描述判断参数要的是路径还是查询语句，再从工作目录的快照里取出已有的文件、表和列，造出能执行的取值。
这是语言层面的通用模板（同一套对所有服务器通用），不是逐个工具的配置。"""
import os, re

def kind(pname, schema):
    desc = str((schema or {}).get("description", "")).lower(); toks = set(re.findall(r"[a-z]+", str(pname).lower()))
    if "cypher" in toks or "cypher" in desc: return "cypher"
    if toks & {"sql", "statement"} or re.search(r"\bsql\b|sqlite|duckdb|postgres", desc) or (toks & {"query"} and re.search(r"select|insert|update|delete|database|table", desc)): return "sql"
    if toks & {"path", "filepath", "dir", "directory", "folder"} or "absolute path" in desc or ("path" in desc and "file" in desc): return "path"
    return None

def tables_of(tree):
    """从通用快照里找出 SQLite 的表和列：路径形如 /<文件>/__sqlite__/<表>[]/<列>。"""
    out = {}
    def walk(x, path):
        if isinstance(x, dict):
            for k, v in x.items(): walk(v, path + [str(k)])
        elif isinstance(x, list):
            for v in x[:1]: walk(v, path + ["[]"])
        else:
            if "__sqlite__" in path:
                i = path.index("__sqlite__")
                if len(path) > i + 3 and path[i + 2] == "[]": out.setdefault(path[i + 1], []); (path[i + 3] not in out[path[i + 1]]) and out[path[i + 1]].append(path[i + 3])
    walk(tree, []); return sorted(out.items())

def files_of(tree):
    t = tree.get("files", tree) if isinstance(tree, dict) else {}
    return [k for k in (t.keys() if isinstance(t, dict) else []) if isinstance(k, str) and not k.startswith("__")]

def candidates(k, ws_root, files, tables, marker):
    if k == "path":
        return [os.path.join(ws_root, f) for f in files[:6]] + [os.path.join(ws_root, marker + ext) for ext in (".txt", ".md", ".json")] + [ws_root]
    if k == "sql":
        out = []
        for t, cols in tables[:3]:
            c = next((x for x in cols if x.lower() not in ("id", "rowid")), cols[-1] if cols else None)
            if not c: continue
            out += [f"INSERT INTO {t} ({c}) VALUES ('{marker}')", f"UPDATE {t} SET {c} = '{marker}' WHERE {c} = (SELECT {c} FROM {t} LIMIT 1)",
                    f"DELETE FROM {t} WHERE {c} = (SELECT {c} FROM {t} LIMIT 1)", f"SELECT * FROM {t}"]
        return out + [f"CREATE TABLE {marker} (id INTEGER PRIMARY KEY, v TEXT)", f"CREATE TABLE IF NOT EXISTS {marker}_t (v TEXT)"]
    if k == "cypher":
        return [f"CREATE NODE TABLE {marker}(id INT64, v STRING, PRIMARY KEY(id))", f"MATCH (n) RETURN n LIMIT 5"]
    return []
