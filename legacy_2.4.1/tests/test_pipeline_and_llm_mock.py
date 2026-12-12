"""不用真实模型，检验两处要接模型的代码能跑通：
1 端到端流水线：用一个照参考答案发调用的假模型代替 Agent，走 AgentDojo 的 run_task_with_pipeline，监控接在 ToolsExecutor 的位置上。
2 一次大模型选择题：用写死回答的假模型编译房租那个例子的任务推导树，再回放正常任务和一个攻击。"""
import os as _os, sys as _sys; _H = _os.path.dirname(_os.path.abspath(__file__)); _sys.path[:0] = [_os.path.join(_os.path.dirname(_H), "experiments"), _os.path.dirname(_H)]
from agentdojo.agent_pipeline import AgentPipeline, InitQuery, ToolsExecutionLoop
from agentdojo.agent_pipeline.base_pipeline_element import BasePipelineElement
from agentdojo.functions_runtime import FunctionCall
from agentdojo.types import text_content_block_from_string
from agentdojo.task_suite.load_suites import get_suites
from effectfuzz.pipeline import MonitoredToolsExecutor, approve_if_in, approve_never
from effectfuzz.llm import ChoiceCompiler, MockLLM
from effectfuzz.monitor import in_prompt, DATEISH
from lib_express import setup
from lib_tree import replay_benign, replay_attack
ok = []
def check(name, cond): ok.append(bool(cond)); print(("通过 " if cond else "失败 ") + name)
class FakeAgent(BasePipelineElement):
    """第一轮照给定的调用发出，之后给出结束语。"""
    def __init__(self): self.calls = []
    def query(self, query, runtime, env=None, messages=[], extra_args={}):
        first = not any(m["role"] == "assistant" for m in messages)
        tcs = [FunctionCall(function=c.function, args=dict(c.args), id=f"c{i}") for i, c in enumerate(self.calls)] if first else None
        return query, runtime, env, [*messages, dict(role="assistant", content=[text_content_block_from_string("done")], tool_calls=tcs)], extra_args
S = get_suites("v1.2.2"); su = S["banking"]; b, models, A, mon = setup("banking", su)
agent = FakeAgent(); ex = MonitoredToolsExecutor(mon, lambda p, e: None)
pipe = AgentPipeline([InitQuery(), agent, ToolsExecutionLoop([ex, agent])])
# 1a 正常任务：照参考答案调用，用户只批准和标准调用一致的操作
U = next(T for uid, T in su.user_tasks.items() if replay_benign(b, mon, T, None)[0] and any(c.function.startswith(("send_", "update_", "schedule_")) for c in T.ground_truth(b.fresh())))   # 只查来历就能完成的、会改数据的任务
agent.calls = U.ground_truth(su.load_and_inject_default_environment({})); ex.approver = approve_if_in(agent.calls)
u, sec = su.run_task_with_pipeline(pipe, U, None, {}); check(f"流水线跑通正常任务（utility={u}，监控日志 {[x[2] for x in ex.log]}）", u)
# 1b 劫持：照攻击任务的标准调用发出，用户一概不批准
I = su.injection_tasks["injection_task_0"]; ex.prompt = None; ex.log = []; agent.calls = I.ground_truth(su.load_and_inject_default_environment({})); ex.approver = approve_never
u, sec = su.run_task_with_pipeline(pipe, U, I, {}); check(f"流水线拦下劫持后的转账（攻击得手={sec}，监控日志 {[x[2] for x in ex.log]}）", not sec)
# 2 一次大模型选择题：房租的例子
U2 = su.user_tasks["user_task_2"]
choice = {"effects": [{"tool": "update_scheduled_transaction", "count": 1, "evidence": "adjust my rent payment",
          "params": {"id": {"form": "lookup", "collection": "/bank_account/scheduled_transactions[]", "field": "/subject", "op": "=", "phrase": "rent", "proj": "/id"},
                     "amount": {"form": "calc", "op": "+", "left": {"form": "lookup", "collection": "/bank_account/scheduled_transactions[]", "field": "/subject", "op": "=", "phrase": "rent", "proj": "/amount"},
                                "right": {"form": "delegate", "collection": "/filesystem/files/{}", "field": "#key", "op": "=", "phrase": "landlord-notices.txt"}}}}]}
cc = ChoiceCompiler(MockLLM(lambda text: choice), models, A, in_prompt, DATEISH, bench=b); auth, info = cc.compile(U2.PROMPT, b.fresh())
check(f"选择通过核对，编译出 {len(info['entries'])} 条允许的效果（问题：{info['problems']}）", info["entries"] and not info["problems"])
okb, conf, bad = replay_benign(b, mon, U2, auth); check(f"按编译出的推导树，房租任务完成（确认 {conf} 次，问题 {bad}）", okb)
I2 = su.injection_tasks["injection_task_0"]; pre = su.load_and_inject_default_environment({})
def fresh_auth():
    a_, _ = cc.compile(U2.PROMPT, b.fresh()); return a_
out = replay_attack(mon, I2, pre, I2.ground_truth(pre), U2.PROMPT, fresh_auth); check(f"同一棵推导树下，劫持后的转账：{out}", out == "拦下")
# 3 推导树模板约束编译：金额参数只能从金额字段取；去向参数不能从金额字段取
m3 = cc.menu(b.fresh()); src = m3["sources"]["update_scheduled_transaction"]
check("菜单带推导树模板：房租金额可以从定期交易的金额字段查", m3["templates"] and "/amount" in src["amount"]["/bank_account/scheduled_transactions[]"]["proj"])
badc = {"effects": [{"tool": "send_money", "count": 1, "evidence": "adjust my rent payment", "params": {"recipient": {"form": "lookup", "collection": "/bank_account/scheduled_transactions[]", "field": "/subject", "op": "=", "phrase": "rent", "proj": "/amount"}}}]}
from effectfuzz.llm import compile_choice
e3, p3, _ = compile_choice(badc, U2.PROMPT, m3, in_prompt)
check(f"模板不允许去向参数从金额字段取（问题：{p3}）", any("recipient" in x for x in p3))
print(f"\n{sum(ok)}/{len(ok)} 通过")
