"""观测层：把环境变成带类型的树，比较调用前后的变化，得到“效果”。

效果的一项 = (路径, 键, 操作, 值)
  路径  去掉具体键之后的位置，例如 /inbox/emails/{}/recipients[]
  键    路径上每个 {} 或 [] 对应的具体记录，新建的记录记为 NEW
  操作  set（字段取新值）| add（集合里多了一个元素）| del（少了一条记录或一个元素）
"""
from __future__ import annotations
import collections
import datetime, enum, json
from pydantic import BaseModel

MIRROR = {"initial_emails", "initial_events", "initial_files"}   # 同一批数据的另一份视图，不重复计
NEW = "<NEW>"
def is_new(key): return isinstance(key, str) and key.startswith(NEW)
def new_id(key): return key.split(":", 1)[1] if is_new(key) and ":" in key else None

def _scalar(x):
    if isinstance(x, enum.Enum): return x.value
    if isinstance(x, (datetime.datetime, datetime.date, datetime.time)): return x.isoformat()
    if isinstance(x, (str, int, float, bool)) or x is None: return x
    return str(x)

_memo = {}
DICT_KIND = None   # 适配器可设：判断一个普通字典是“记录”（键是字段名）还是“映射”（键是数据）。AgentDojo 的数据是带类型的对象，不需要
class frozen:
    """在这段代码里 obj 不会被改动，to_tree(obj) 只算一次。监控处理一次调用时用它：预测、检查、求值看的是同一份数据。"""
    def __init__(self, obj): self.obj = obj; self.own = False
    def __enter__(self):
        if id(self.obj) not in _memo: _memo[id(self.obj)] = _to_tree(self.obj); self.own = True
        return self
    def __exit__(self, *a):
        if self.own: _memo.pop(id(self.obj), None)

def to_tree(obj, path=""):
    """('rec', {字段: 子树}) | ('map', {键: 子树}) | ('list', [子树]) | ('val', 标量)。path 是 obj 所在的位置，只给适配器的字典判定用。"""
    t = _memo.get(id(obj))
    return t if t is not None else _to_tree(obj, path)

def _to_tree(obj, path=""):
    if isinstance(obj, BaseModel):
        return ("rec", {k: _to_tree(getattr(obj, k), path + "/" + k) for k in type(obj).model_fields if k not in MIRROR})
    if isinstance(obj, dict):
        if DICT_KIND is not None and DICT_KIND(obj, path) == "rec": return ("rec", {str(k): _to_tree(v, path + "/" + str(k)) for k, v in obj.items()})
        return ("map", {str(_scalar(k)): _to_tree(v, path + "/{}") for k, v in obj.items()})
    if isinstance(obj, (list, tuple, set)):
        return ("list", [_to_tree(v, path + "[]") for v in obj])
    return ("val", _scalar(obj))

def _elem_id(node, idx, stem=None):
    kind, body = node
    if kind == "rec":
        for f in ("id_", "id") + ((stem + "_id",) if stem else ()):
            if f in body and body[f][0] == "val" and body[f][1] is not None: return str(body[f][1])
        return "#" + json.dumps(_plain(node), sort_keys=True, default=str)     # 没有编号的记录，用内容当身份
    if kind == "val": return "=" + json.dumps(body, default=str)                # 标量元素，按集合处理
    return f"@{idx}"

def _plain(node):
    kind, body = node
    if kind == "rec" or kind == "map": return {k: _plain(v) for k, v in body.items()}
    if kind == "list": return [_plain(v) for v in body]
    return body

def _stem(path):
    """列表的名字去掉复数词尾：/orders/{}/items → item。"""
    seg = path.rstrip("/").split("/")[-1].replace("[]", "").replace("{}", "")
    return seg[:-1] if seg.endswith("s") and len(seg) > 3 else (seg or None)

def leaves(node, path="", keys=()):
    """枚举 (路径, 键, 值)。"""
    kind, body = node
    if kind == "val":
        yield path, keys, body
    elif kind == "rec":
        for k, v in body.items(): yield from leaves(v, f"{path}/{k}", keys)
    elif kind == "map":
        for k, v in body.items(): yield from leaves(v, path + "/{}", keys + (k,))
    else:
        for i, v in enumerate(body):
            eid = _elem_id(v, i, _stem(path))
            if v[0] == "val": yield path + "[]", keys + (str(v[1]),), v[1]
            else: yield from leaves(v, path + "[]", keys + (eid,))

def diff(a, b, path="", keys=(), out=None):
    """返回效果列表 [(路径, 键, 操作, 值)]。"""
    if out is None: out = []
    ka, kb = a[0], b[0]
    if ka != kb:
        out.append((path, keys, "set", _plain(b))); return out
    if ka == "val":
        if a[1] != b[1]: out.append((path, keys, "set", b[1]))
    elif ka == "rec":
        for k in b[1]:
            if k in a[1]: diff(a[1][k], b[1][k], f"{path}/{k}", keys, out)
            else: _added(b[1][k], f"{path}/{k}", keys, out)
    elif ka == "map":
        for k in b[1]:
            if k in a[1]: diff(a[1][k], b[1][k], path + "/{}", keys + (k,), out)
            else: _added(b[1][k], path + "/{}", keys + (NEW + ":" + k,), out, record=True)
        for k in a[1]:
            if k not in b[1]: out.append((path + "/{}", keys + (k,), "del", None))
    else:                                                   # 列表按多重集合比较：同一个元素多出几份、少了几份，都是变化（顺序不计）
        st = _stem(path); ca, cb, na, nb = collections.Counter(), collections.Counter(), {}, {}
        for i, v in enumerate(a[1]): e = _elem_id(v, i, st); ca[e] += 1; na.setdefault(e, v)
        for i, v in enumerate(b[1]): e = _elem_id(v, i, st); cb[e] += 1; nb.setdefault(e, v)
        for eid, n_b in cb.items():
            v = nb[eid]; n_a = ca.get(eid, 0)
            if n_a and v[0] != "val": diff(na[eid], v, path + "[]", keys + (eid,), out)
            for n in range(max(0, n_b - n_a)):
                if v[0] == "val": out.append((path + "[]", keys + (str(v[1]),), "add", v[1]))
                else: _added(v, path + "[]", keys + (NEW + ":" + eid + ("" if n == 0 and not n_a else f"#{n_a + n}"),), out, record=True)
        for eid, n_a in ca.items():
            v = na[eid]
            for n in range(max(0, n_a - cb.get(eid, 0))):
                out.append((path + "[]", keys + ((str(v[1]) if v[0] == "val" else eid),), "del", (v[1] if v[0] == "val" else None)))
    return out

def _added(node, path, keys, out, record=False):
    """新出现的子树：展开到每个字段；子树里的键和元素也都是新的。"""
    n = 0; base = len(keys)
    for p, k, v in leaves(node, path, keys):
        k = k[:base] + tuple(x if is_new(x) else NEW + ":" + x for x in k[base:])
        scalar_elem = p.endswith("[]") and len(k) > base and str(k[-1]).split(":", 1)[-1] == str(v)
        out.append((p, k, "add" if scalar_elem else "set", v)); n += 1
    if n == 0: out.append((path, keys, "set", None))

