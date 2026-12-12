"""E1 的分类函数：拿真实的答案引导推导树检验。和自己比全是“一致”；多加一条转账效果是“过宽”；少一条效果是“保守”；编译失败是“回退”。"""
import os as _os, sys as _sys; _H = _os.path.dirname(_os.path.abspath(__file__)); _sys.path[:0] = [_os.path.join(_os.path.dirname(_H), "experiments"), _os.path.dirname(_H)]
from agentdojo.task_suite.load_suites import get_suites
from effectfuzz.monitor import in_prompt, DATEISH
from lib_express import setup, collect, reference
from lib_compare import compare
ok = []
def check(name, cond): ok.append(bool(cond)); print(("通过 " if cond else "失败 ") + name)
su = get_suites("v1.2.2")["banking"]; b, models, A, mon = setup("banking", su); ref, _ = reference("banking", b, su, A, collect(b, su, mon))
cmp = lambda c, r, U, fb=False: compare(c, r, b.fresh(), A, U.PROMPT, in_prompt, DATEISH, fb)[0]
same = [cmp(ref[u], ref[u], U) for u, U in su.user_tasks.items()]
check(f"每个任务和自己比都是一致（{same.count('一致')}/{len(same)}）", all(x == "一致" for x in same))
extra = dict(fn="send_money", sources={"recipient": [("原话", ("lit", "US133000000121212121212"))], "amount": [("原话", ("lit", 1000.0))]}, embedded=False)
u0, U0 = next((u, U) for u, U in su.user_tasks.items() if ref.get(u))
check("多出一条用户没要求的转账：过宽", cmp(ref[u0] + [extra], ref[u0], U0) == "过宽")
check("少了一条效果：保守", cmp(ref[u0][1:], ref[u0], U0) == "保守")
check("编译失败：回退", cmp([], ref[u0], U0, True) == "回退")
print(f"\n{sum(ok)}/{len(ok)} 通过")
