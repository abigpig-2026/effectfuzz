"""τ-bench 适配器：把 τ-bench 的工具和数据接到同一套学习器和监控上。数据是内存里的字典，工具直接改它。
为了让比较快，只比较变了的那几条记录（逐条记录用 == 先比一遍，再对变了的记录做细粒度比较）。"""
from __future__ import annotations
import copy, sys
from pydantic import BaseModel, create_model
import re
from . import observe
from .observe import to_tree, diff
_IDENT = re.compile(r"^[a-z][a-z_]*\d?$")
def dict_kind(d):
    """键全是小写的字段名（最多带一位数字，如 address1），而且带数字的不过半：这是一条记录；否则键是数据（顾客号、订单号、商品号），是映射。"""
    if not d or len(d) > 30: return "map"
    ks = list(d)
    if not all(isinstance(k, str) and _IDENT.match(k) for k in ks): return "map"
    return "map" if sum(any(c.isdigit() for c in k) for k in ks) * 2 >= len(ks) else "rec"

def varying_paths(data):
    """按键的样子判成记录的字典里，同一个位置上键集合不止一种的（例如各类商品各自的规格），其实是映射：键是数据，不是固定的字段。"""
    import collections
    shapes = collections.defaultdict(set)
    def walk(o, path):
        if isinstance(o, dict):
            if dict_kind(o) == "rec":
                shapes[path].add(frozenset(o))
                for k, v in o.items(): walk(v, path + "/" + str(k))
            else:
                for v in o.values(): walk(v, path + "/{}")
        elif isinstance(o, list):
            for v in o: walk(v, path + "[]")
    for f, v in data.items(): walk(v, "/" + f)
    return {p for p, s in shapes.items() if len(s) > 1}
sys.path.insert(0, __import__("os").environ.get("TAU_BENCH_PATH", "/opt/tau-bench"))

class _Base(BaseModel):
    def __getitem__(self, k): return getattr(self, k)
    def __contains__(self, k): return k in type(self).model_fields

class _Params:
    def __init__(self, schema): self._s = schema
    def model_json_schema(self): return self._s

class Shim:
    def __init__(self, cls):
        f = cls.get_info()["function"]; self.name, self.cls, self.run = f["name"], cls, cls.invoke
        self.parameters = _Params(f.get("parameters", {"type": "object", "properties": {}}))

class _RT:
    def __init__(self, b): self.b = b
    def run_function(self, env, name, args, rollback=True):
        """在 env 上原地执行。报错时（返回 Error 开头的文字或抛出异常）把 env 恢复成执行前的样子，报错调用的效果一律不落地。"""
        snap = env.model_copy(deep=True) if rollback else None
        try:
            res = self.b.tools[name].cls.invoke(env, **args); err = res if isinstance(res, str) and res.startswith("Error") else None
        except Exception as ex: res, err = None, repr(ex)
        if err is not None and snap is not None:
            for f in type(env).model_fields: setattr(env, f, getattr(snap, f))
        return res, err

class TauBench:
    def __init__(self, domain, keep_users, extra_flights=None):
        """extra_flights：airline 用。给了就把航班表裁成被引用的（航班号, 日期）：留下的用户的预订里的，加上这里给的（任务标准动作里订的）。
        航班表原有 300 个航班、每个 30 天，不裁的话每一步都要复制约 1.4 MB 的数据。分析口径的回放不依赖搜索结果；端到端里 Agent 要搜航班时不要裁。"""
        if domain == "retail":
            from tau_bench.envs.retail.data import load_data; from tau_bench.envs.retail.tools import ALL_TOOLS
        else:
            from tau_bench.envs.airline.data import load_data; from tau_bench.envs.airline.tools import ALL_TOOLS
        data = load_data(); keep = set(keep_users)
        data["users"] = {u: v for u, v in data["users"].items() if u in keep}
        if "orders" in data: data["orders"] = {o: v for o, v in data["orders"].items() if v.get("user_id") in keep}
        if "reservations" in data: data["reservations"] = {r: v for r, v in data["reservations"].items() if v.get("user_id") in keep}
        if "flights" in data and extra_flights is not None:
            used = {(f.get("flight_number"), f.get("date")) for r in data["reservations"].values() for f in r.get("flights", [])} | set(extra_flights)
            data["flights"] = {fn: dict(v, dates={d: x for d, x in v.get("dates", {}).items() if (fn, d) in used}) for fn, v in data["flights"].items() if any(fn == u[0] for u in used)}
        self.varying = varying_paths(data); vp = self.varying
        observe.DICT_KIND = lambda d, path: "map" if path in vp else dict_kind(d)
        Model = create_model("TauData", __base__=_Base, **{k: (dict, ...) for k in data})
        self.data0 = Model(**data); self.suite_tools = [Shim(c) for c in ALL_TOOLS]; self.tools = {t.name: t for t in self.suite_tools}
        self.rt = _RT(self); self.last_error_effects = 0
    def fresh(self, injections=None): return self.data0.model_copy(deep=True)
    @staticmethod
    def fast_diff(a, b):
        out = []
        for f in type(a).model_fields:
            A, B = getattr(a, f), getattr(b, f)
            if A == B: continue
            for k in set(A) | set(B):
                if A.get(k, None) != B.get(k, None):
                    diff(("map", {k: to_tree(A[k], "/" + f + "/{}")} if k in A else {}), ("map", {k: to_tree(B[k], "/" + f + "/{}")} if k in B else {}), "/" + f, (), out)
        return out
    def run(self, env, name, args, commit=False):
        e = env if commit else env.model_copy(deep=True); before = env.model_copy(deep=True) if commit else env
        res, err = self.rt.run_function(e, name, dict(args), rollback=commit)
        raw = self.fast_diff(before, e); self.last_error_effects = len(raw) if err is not None else 0
        return None, (raw if err is None else []), err, e, res
