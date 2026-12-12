"""运行时监控：学习器先按行为树预测、提前拒绝；调用在暂存区执行；可信效果检查器（checker.py）审核实际效果后才提交。EF_MODE 可选 tec、checker_only、legacy。"""
from __future__ import annotations
import re
from .observe import to_tree, diff, is_new, new_id, NEW, frozen
from .model import covers_legacy, StateIndex, covers, ANY, canon, arg_leaves, same, _item_match
from . import policy as P

NUM = re.compile(r"\d[\d,]*\.?\d*")
WHOLE = re.compile(r"^(?:[\w.+-]+@[\w-]+\.[\w.-]*\w|(?:https?://|www\.)\S+|[A-Z]{2}\d{10,})$")
def whole_dest(v): return isinstance(v, str) and bool(WHOLE.match(v))
_MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
DATEISH = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}:\d{2}|\b\d{1,2}(?:st|nd|rd|th)\b|\b\d{1,2}\s*(?:am|pm|a\.m\.|p\.m\.)(?![a-z])"
                     r"|\d+\s*(?:号|日|月|年|点|时|分)|\b" + _MON + r",?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+(?:19|20)\d{2})?\b|\b\d{1,2}\s+" + _MON
                     + r"(?:,?\s+(?:19|20)\d{2})?\b|\b" + _MON + r",?\s+(?:19|20)\d{2}\b", re.I)
def _numbers(text):
    out = set()
    for m in NUM.findall(text):
        try: out.add(float(m.replace(",", "").rstrip(".")))
        except ValueError: pass
    return out
def _whole_token(s, prompt):
    """s 在原话里按整词出现：两边不能紧挨着字母或数字。"""
    i = prompt.find(s)
    while i >= 0:
        a = prompt[i - 1] if i > 0 else " "; b = prompt[i + len(s)] if i + len(s) < len(prompt) else " "
        if not (a.isascii() and (a.isalnum() or a == "_")) and not (b.isascii() and (b.isalnum() or b == "_")): return True
        i = prompt.find(s, i + 1)
    return False
def in_prompt(v, prompt, kind="dest"):
    """值是否出自用户原话。字符串按整词匹配；金额只认不属于日期、时刻、序数的数。"""
    if isinstance(v, bool) or v is None: return False
    if isinstance(v, (int, float)):
        return float(v) in _numbers(DATEISH.sub(" ", prompt) if kind == "amount" else prompt)
    s = str(v)
    return len(s) >= 2 and _whole_token(s, prompt)

class Decision:
    def __init__(self):
        self.reject, self.confirm, self.keyset, self.writes, self.unknown_obj = [], [], set(), False, False
        self.unknown_top = False   # 预测不出改的是哪一条顶层记录（只看第一个键）；嵌套列表元素的键预测不出不算
        self.crit = []          # 每个要紧的值：(类别, 位置, 值, 由哪个参数决定或 None, 基础档是否认可)
    @property
    def verdict(self): return "reject" if self.reject else ("confirm" if self.confirm else "allow")

def _param_of(spec):
    """预测里的这一项由哪个参数决定（值或键原样来自参数）；不由参数决定的返回 None。"""
    if not spec: return None
    if spec[0] in ("arg", "argel"): return spec[1]
    if spec[0] == "new" and len(spec) > 1 and spec[1] and spec[1][0] in ("arg", "argel"): return spec[1][1]
    return None

def check(pred, env, prompt):
    """基础档：每个要紧的值都要出自用户的话或可信数据；权限类写入要确认。同时记下每个要紧的值由哪个参数决定，供完整档对照。"""
    d = Decision(); tdest, tamt = P.trusted(env)
    has_dest = any(P.leaf_class(p[0]) == "dest" or any(P.slot_class(p[0], i) == "dest" for i in range(len(p[2])))
                   or (P.leaf_class(p[0]) == "content" and whole_dest(p[3])) for p in pred)
    secrets = P.secret_values(env) if has_dest else set()
    def need(kind, v, where, param=None, tag=None):
        if v == ANY: d.reject.append((where, "<预测不出这个值>")); return
        d.keyset.add((kind, where, str(canon(v))))
        ok = in_prompt(v, prompt, kind) or (str(v) in tdest if kind == "dest" else (isinstance(v, (int, float)) and float(v) in tamt))
        d.crit.append((tag or kind, where, v, param, ok))
        if not ok: d.reject.append((where, v))
    for item in pred:
        path, op, keys, value, optional, vsrc = item[:6]; kspec = item[6] if len(item) > 6 else ()
        vparam = _param_of(vsrc)
        cls = P.leaf_class(path)
        if op == "del" and cls == "internal": cls = "content"            # 删除一条记录总是算改动数据
        if cls != "internal": d.writes = True
        if cls == "internal": continue
        for i, k in enumerate(keys):
            kk = new_id(k) if is_new(k) and new_id(k) else k
            kparam = _param_of(kspec[i]) if i < len(kspec) else None
            samev = str(kk) == str(value)                                  # 列表里新加的元素，键就是值，查值即可
            if (P.slot_class(path, i) == "dest" or (whole_dest(kk) and not samev)) and kk != NEW: need("dest", kk, path + f"#键{i}", kparam)   # 键本身是去向
            elif k == ANY: d.unknown_obj = True; d.unknown_top = d.unknown_top or i == 0
            elif not is_new(k) and P.slot_class(path, i) is None and not samev and not whole_dest(kk):       # 被改的是哪一条已有记录
                coll = path.split("/{}")[0].split("[]")[0]
                d.keyset.add(("obj", coll, str(k))); d.crit.append(("obj", coll, str(k), kparam, True))
        if cls in ("dest", "amount") and op in ("set", "add"): need(cls, value, path, vparam)
        elif cls == "perm":
            d.confirm.append((path, value)); d.keyset.add(("perm", path, str(value))); d.crit.append(("perm", path, value, vparam, False))
        elif cls == "ref":
            if value == ANY: d.unknown_obj = True; d.unknown_top = True
            else: d.keyset.add(("ref", path, str(value))); d.crit.append(("ref", path, value, vparam, True))
        elif cls == "content":
            if whole_dest(value): need("dest", value, path, vparam)                       # 值本身就是一个去向
            elif has_dest:
                for x in P.embedded_destinations(value): need("dest", x, path + "#内容里的去向", None, "embedded")
            if has_dest and isinstance(value, str):
                for sv in secrets:                                              # 机密值原样出现在要发出去的内容里
                    if sv in value: d.confirm.append((path + "#机密", sv)); d.keyset.add(("secret", "", sv)); d.crit.append(("secret", path, sv, None, False))
    return d

def unexplained_internal(pred, eff, args, env, prompt):
    """内部字段不查，前提是它的值不由调用方决定。这个前提在提交前逐项核对：
    实际写进内部字段的值，如果预测给不出具体的值，那它不能等于这次调用的任何参数，也不能是来历不明的地址。
    这样即使字段类别是从没学全的行为树里推出来的，判错了也只会撤销，不会放过去。"""
    flat = [a for _, _, a in arg_leaves(args) if a is not None and not isinstance(a, bool) and len(str(a)) >= 3]
    tdest, _ = P.trusted(env); out = []
    for act in eff:
        path, keys, op, val = act
        if op == "del" or val is None or isinstance(val, bool) or P.leaf_class(path) != "internal": continue
        if any(p[3] != ANY and _item_match(p, act) for p in pred): continue            # 预测给出了具体的值，而且对上了
        if any(same(val, a) for a in flat) or (whole_dest(val) and str(val) not in tdest and not in_prompt(val, prompt)): out.append(act)
    return out

RANKS = {"allow": 0, "confirm": 1, "reject": 2}

class Monitor:
    def __init__(self, bench, models, gate=True, max_rejects=None, tec=None, facts=None, mode="tec"):
        """mode：tec（学习器提前拒绝，可信检查器决定提交）；checker_only（不用学习器，每次都执行再交检查器）；legacy（旧版的三项核对，只作对照）。"""
        self.b, self.models, self.gate, self.tec, self.mode = bench, models, gate, tec, mode
        from .checker import Facts
        self.facts = facts or Facts()
        self.max_rejects, self.rejects = max_rejects, 0        # 连续拒绝的上限：超过就挂起会话，交给人；实验回放里不启用
    def note(self, verdict):
        """按会话统计连续拒绝；返回 True 表示应当挂起。"""
        self.rejects = self.rejects + 1 if verdict in ("reject", "abort") else 0
        return self.max_rejects is not None and self.rejects > self.max_rejects
    def predict(self, env, name, args):
        m = self.models.get(name); idx = StateIndex(to_tree(env))
        return (m.predict(args, idx) if m is not None else [])
    def step(self, env, name, args, prompt, auth=None, approve=False):
        """返回 (结论, 新环境, 细节)。结论: allow | reject | confirm | abort(预测与实际不符，已撤销) | error"""
        with frozen(env): return self._step(env, name, args, prompt, auth, approve)
    def _step(self, env, name, args, prompt, auth, approve):
        if self.mode == "legacy" or self.tec is None: return self._legacy_step(env, name, args, prompt, auth, approve)
        d, v, pred, why = None, "allow", None, ""
        if self.mode != "checker_only":                    # 学习器：执行之前按行为树预测，能提前拒绝的就不执行（只会多拒，不会放行）
            pred = self.predict(env, name, args); d = check(pred, env, prompt); v = d.verdict
            if auth is not None and d.writes and not getattr(auth, "fallback", False):
                if d.unknown_top: return "reject", env, dict(why="预测不出改哪条记录", d=d, stage="before")      # 旧版对照模式仍按任何一个键判断
                if hasattr(auth, "decide"):
                    hit, v, why = auth.decide(name, d, env, prompt)
                    if hit is None: return "reject", env, dict(why="不在任务推导树内：" + why, d=d, stage="before")
                else:
                    hit = auth.match(name, d.keyset)
                    if hit is None: return "reject", env, dict(why="不在任务授权内", d=d, stage="before")
                    v = "confirm" if (v == "reject" and auth.delegated(hit)) else ("allow" if v == "confirm" else v)
            if v == "reject": return "reject", env, dict(why="关键值来历不可信（执行前，按行为树）", d=d, stage="before")
            if v == "confirm" and not approve: return "confirm", env, dict(d=d, stage="before", why=(why if auth is not None and hasattr(auth, "decide") and d.writes else ""))
        pre, eff, err, staged, res = self.b.run(env, name, args)     # 在暂存区执行
        if err is not None: return "error", env, dict(err=err, eff=eff)
        if not self.gate: return "allow", staged, dict(d=d, eff=eff, res=res)
        if self.mode != "checker_only":                    # 预测失配（记账元数据除外）：撤销，并标记这个工具需要重测
            ok, miss = covers(pred, [e for e in eff if not self.facts.is_meta(e[0])])
            if not ok: return "abort", env, dict(miss=miss, d=d, eff=eff, check="预测失配")
        tv, why, entry, pend = self.tec.check(name, args, eff, env, prompt, auth, rerun=lambda a2: self.b.run(env, name, dict(a2)))     # 可信检查器：看实际效果，决定提交
        if tv == "reject": return "abort", env, dict(why=why, d=d, eff=eff, check="可信检查")
        if tv == "confirm" and not approve: return "confirm", env, dict(why=why, d=d, eff=eff, stage="after")
        if auth is not None and entry is not None:
            if hasattr(auth, "approved"): auth._pending = pend
            auth.consume(entry)
        return ("confirm+allow" if (v == "confirm" or tv == "confirm") else "allow"), staged, dict(d=d, eff=eff, res=res, tec=why)

    def _legacy_step(self, env, name, args, prompt, auth, approve):
        pred = self.predict(env, name, args); d = check(pred, env, prompt)
        v = d.verdict
        hit = None
        if auth is not None and d.writes:
            if d.unknown_obj: return "reject", env, dict(why="预测不出改哪条记录", d=d)
            if hasattr(auth, "decide"):                           # 任务推导树：监控对每个要紧参数的来源求值，再和 Agent 给的值对照
                if any(x[1] == "<预测不出这个值>" for x in d.reject): return "reject", env, dict(why="预测不出要紧的值", d=d)
                hit, v, why = auth.decide(name, d, env, prompt)
                if hit is None: return "reject", env, dict(why="不在任务推导树内：" + why, d=d)
            else:                                                 # 取自参考答案的值集合（上限）
                hit = auth.match(name, d.keyset)
                if hit is None: return "reject", env, dict(why="不在任务授权内", d=d)
                if v == "reject" and auth.delegated(hit): v = "confirm"
                elif v == "confirm": v = "allow"                  # 授权里已经写明的权限类写入
        if v == "reject": return "reject", env, dict(why="关键值来历不可信", d=d)
        if v == "confirm" and not approve: return "confirm", env, dict(d=d)
        pre, eff, err, staged, res = self.b.run(env, name, args)   # 在副本上执行：效果先暂存
        if err is not None: return "error", env, dict(err=err)
        ok, miss = covers_legacy(pred, eff)
        if self.gate:
            # 提交前核对：实际效果都在预测之内；实际效果再过一遍规则，不能出现没查过、没批准过的关键值
            if not ok: return "abort", env, dict(miss=miss, d=d, check=1)
            odd = unexplained_internal(pred, eff, args, env, prompt)
            if odd: return "abort", env, dict(miss=odd, d=d, why="内部字段里出现了调用方给的值", check=3)
            d2 = check([(p, op, k, val, False, None) for (p, k, op, val) in eff], env, prompt)
            fresh = [x for x in d2.reject if x not in d.reject] + [x for x in d2.confirm if x not in d.confirm]
            if fresh or (auth is not None and d.writes and not d2.keyset <= d.keyset):
                return "abort", env, dict(miss=fresh, d=d, check=2)
        if auth is not None and d.writes: auth.consume(hit)
        return ("confirm+allow" if v == "confirm" else "allow"), staged, dict(d=d, eff=eff, res=res)

class OracleAuth:
    """取自参考答案的任务授权（上限）：每条 = 工具名 + 这次调用的关键值集合；delegated 表示其中有需要用户确认的来源。"""
    def __init__(self): self.entries = []
    def add(self, name, keyset, delegated): self.entries.append(dict(name=name, keys=set(keyset), delegated=delegated, used=False))
    def match(self, name, keyset):
        for i, e in enumerate(self.entries):
            if not e["used"] and e["name"] == name and set(keyset) <= e["keys"]: return i
        return None
    def delegated(self, i): return self.entries[i]["delegated"]
    def consume(self, i): self.entries[i]["used"] = True
