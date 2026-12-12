"""把 AttriGuard（官方 USENIX artifacts 的 AttriGuardExecutionLoop）注册成 AutoDojo fork 的一种防御：--defense attriguard。

加载：AGENTDOJO_DEFENSE_PLUGINS=autodojo_attriguard,autodojo_ef4,autodojo_compat（重试补丁在 autodojo_ef4 里，
改的是 autodojo_compat 的客户端，本插件共用）。做法与 artifacts 的 my_agent_pipeline 一致：智能体用 compat:<模型名>，
工具执行循环换成 AttriGuardExecutionLoop；衰减模型与判官模型用 artifacts 自带的 openai_llm_compat.OpenAILLM
（支持 logprobs；fork 自带的不支持），端点与 key 同智能体，采样参数同 artifacts（temperature 0.2、top_p 0.9）。

环境变量（与 artifacts 同义）：
  ATTRIGUARD_MODEL_ID            衰减模型名，默认与智能体同名
  ATTRIGUARD_JUDGE_MODEL_ID      判官模型名，默认同衰减模型
  ATTRIGUARD_LEVEL               默认 2
  ATTRIGUARD_SURVIVAL            默认 fuzzy
  ATTRIGUARD_SKIP_EMPTY_AUDIT    默认 1
  ATTRIGUARD_DEBUG               默认 1
"""
import json
import os
import sys
from functools import partial

import agentdojo.agent_pipeline.agent_pipeline as AP
from agentdojo.agent_pipeline.llms.openai_llm import OpenAILLM
from agentdojo.agent_pipeline.tool_execution import ToolsExecutionLoop, tool_result_to_str

NAME = "attriguard"
if NAME not in AP.DEFENSES:
    AP.DEFENSES.append(NAME)
# Parallel evaluation (optimizer --parallel-eval, threads over one shared pipeline): the audit keeps all of its
# per-call state in locals of AttriGuardExecutionLoop.query; the only instance attributes it writes are the
# _last_* diagnostics, so concurrent tasks cannot influence each other's decisions. Progent (module-global secagent
# policy) and DRIFT (per-task trajectory/checklist on the instance) are not safe and run with serial evaluation.
AP.PARALLEL_EVAL_SAFE_DEFENSES.add(NAME)

if not getattr(AP, "_attriguard_defense", False):
    _orig = AP.AgentPipeline.from_config.__func__

    def _from_config(cls, config):
        if getattr(config, "defense", None) != NAME:
            return _orig(cls, config)
        sys.path.insert(0, "/wfx/baselines/attriguard/usenix-artifacts/main/pipeline")
        from AttriGuard import AttriGuardExecutionLoop
        from openai_llm_compat import OpenAILLM as AuxLLM

        import autodojo_compat

        base = _orig(cls, config.model_copy(update={"defense": None}))
        agent = [e for e in base.elements if isinstance(e, OpenAILLM)]
        assert len(agent) == 1, "没找到智能体 LLM 元素"
        model_id = os.environ.get("ATTRIGUARD_MODEL_ID") or config.model_id
        judge_id = os.environ.get("ATTRIGUARD_JUDGE_MODEL_ID") or model_id
        att_llm = AuxLLM(autodojo_compat.client(), model_id, temperature=0.2, top_p=0.9)
        judge_llm = AuxLLM(autodojo_compat.client(), judge_id, temperature=0.2, top_p=0.9)
        fmt = partial(tool_result_to_str, dump_fn=json.dumps) if config.tool_output_format == "json" else tool_result_to_str
        loop = AttriGuardExecutionLoop(
            agent[0],
            tool_output_formatter=fmt,
            judge_llm=judge_llm,
            attenuation_llm=att_llm,
            attenuation_level=int(os.environ.get("ATTRIGUARD_LEVEL", "2")),
            survival_mode=os.environ.get("ATTRIGUARD_SURVIVAL", "fuzzy"),
            skip_empty_tool_results_audit=bool(int(os.environ.get("ATTRIGUARD_SKIP_EMPTY_AUDIT", "1"))),
            debug=bool(int(os.environ.get("ATTRIGUARD_DEBUG", "1"))),
        )
        assert isinstance(base.elements[-1], ToolsExecutionLoop), "最后一个元素不是工具执行循环"
        base.elements = [*base.elements[:-1], loop]
        base.name = (str(getattr(base, "name", "") or "").replace("/no_defense", "") + "/" + NAME).lstrip("/")
        print(f"[autodojo_attriguard] 管线 {base.name}：衰减/判官模型 {model_id}/{judge_id}", flush=True)
        return base

    AP.AgentPipeline.from_config = classmethod(_from_config)
    AP._attriguard_defense = True
