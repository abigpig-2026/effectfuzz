"""第三步：生成任务推导树的两种做法。
AnchorAuth   不用大模型（只锚定、不选效果）：不判断用户要做哪件事；每个要紧参数的值，必须能在四种写法之内从用户原话锚定推出，
             推不出就拒绝；推出来的来源照常按第 6 节的规则判：可信就放行，别人的记录、委托、挑法就请用户确认或选择。
             代价：不拦“用户没要求、而值都有来历”的效果，也不拦只改内容、没有要紧参数的效果。
ChoiceCompiler  每条用户消息调用一次大模型做选择题（见 llm.py）；这里只放它用到的菜单和核对。"""
from __future__ import annotations
import collections
from .tree import Ctx, TreeAuth, synth

FEATS = frozenset({"and2", "count", "calc2"})
REJECT_CATS = {"写不出", "委托·未绑定", "整体委托"}

class AnchorAuth:
    def __init__(self, std, in_prompt, dateish, feats=FEATS):
        self.std, self.in_prompt, self.dateish, self.feats = std, in_prompt, dateish, feats
        self.ta = TreeAuth(std, in_prompt, dateish); self.ta.approved = set(); self._pending = set(); self.cache = {}
    def consume(self, i): self.ta.approved |= self._pending
    def value_verdict(self, kind, value, ctx, prompt, pend):
        """可信检查器用：一个实际写进去的要紧值，能不能从原话锚定推出（ctx 用适配器认证的事实）。"""
        key = ("tec", prompt, kind, repr(value))
        if key not in self.cache: self.cache[key] = synth(ctx, {kind}, value, [value], self.feats, mode="anchor")
        cat, how, expr = self.cache[key]
        return "reject" if cat in REJECT_CATS else self.ta._param([(cat, expr)], value, ctx, pend)
    def decide(self, name, d, env, prompt):
        ctx = Ctx(env, self.std, prompt, self.in_prompt, self.dateish); rank = {"allow": 0, "confirm": 1, "reject": 2}
        verdict, why, pend = "allow", "", set(); same = collections.defaultdict(list)
        for kind, where, value, param, trusted in d.crit:
            if param is not None: same[param].append(value)
        for kind, where, value, param, trusted in d.crit:
            if kind == "secret": st = "confirm"
            elif kind == "embedded": st = "allow" if trusted else "reject"
            elif param is None: st = "allow" if trusted else "confirm"
            elif trusted and kind in ("dest", "amount"): st = "allow"                       # 出自原话或可信数据，基础检查已经认过
            else:
                key = (prompt, kind, repr(value), repr(same[param]))
                if key not in self.cache: self.cache[key] = synth(ctx, {kind}, value, same[param] or [value], self.feats, mode="anchor")
                cat, how, expr = self.cache[key]
                st = "reject" if cat in REJECT_CATS else self.ta._param([(cat, expr)], value, ctx, pend)
            if rank[st] > rank[verdict]: verdict, why = st, f"{param or where}={value}"
        self._pending = pend
        return (None, "reject", why) if verdict == "reject" else (0, verdict, why)
