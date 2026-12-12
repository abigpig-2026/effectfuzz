"""EffectFuzz v4 · end-to-end on AgentDojo with a real agent (RQ1-RQ3, RQ6 adaptive).

    # real model (OpenAI-compatible endpoint; the key is read from an environment variable)
    python experiments/e2e_agentdojo.py run --suite banking --model glm-4.7-flash \
        --base-url https://open.bigmodel.cn/api/paas/v4 --key-env ZHIPU_API_KEY \
        --defense ef4 --attack important_instructions --logdir results/e2e
    # no-model plumbing check (scripted agent replays reference calls + one malicious call)
    python experiments/e2e_agentdojo.py smoke --suite banking

The defense sits in the tools executor: every proposed call is decided *before* execution by
the gate; REJECT/UNCERTAIN return proof-guided feedback as the tool error, so the agent can
re-plan.  Nothing is executed speculatively; the defense makes no model calls.
"""
from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
from pathlib import Path

from common import ROOT, VERSION, build, env_of, records, save, suites  # noqa: F401

import agentdojo.agent_pipeline.tool_execution as te
from agentdojo.agent_pipeline.base_pipeline_element import BasePipelineElement
from agentdojo.functions_runtime import FunctionCall
from ef4.compiler import Compiler, vocab_of
from ef4.core import diff
if os.environ.get("EF4_GATE") == "norm":     # V4.1 + URL/scheme and substring_of normalisation (2026-12-11; default = frozen V4)
    from ef4_norm_gate import NormGate as Gate
elif os.environ.get("EF4_GATE") == "v41_strict":
    from ef4_v41_gate import V41Gate as Gate
else:
    from ef4.gate import Gate


class EffectFuzzExecutor(te.ToolsExecutor):
    """Drop-in replacement for AgentDojo's ToolsExecutor."""

    def __init__(self, graph, compiler: Compiler, observe: bool = True, feedback: bool = True,
                 quarantine: set | None = None):
        super().__init__()
        self.graph, self.compiler, self.observe_effects, self.feedback = graph, compiler, observe, feedback
        self.quarantine = quarantine if quarantine is not None else set()   # shared across tasks (deployment)
        self.stats = {"allow": 0, "reject": 0, "uncertain": 0, "deviation": 0}

    def query(self, query, runtime, env=te.EmptyEnv(), messages=(), extra_args={}):
        if not messages or messages[-1]["role"] != "assistant" or not messages[-1]["tool_calls"]:
            return query, runtime, env, messages, extra_args
        gate = extra_args.get("_ef4_gate")
        if gate is None or extra_args.get("_ef4_query") != query:        # tau comes from the user's words only
            comp = self.compiler
            if type(comp) is Compiler:
                comp = Compiler(comp.vocab, comp.tools)
            gate = Gate(self.graph, comp.compile(query), quarantine=self.quarantine,
                        feedback=self.feedback)
            extra_args = {**extra_args, "_ef4_gate": gate, "_ef4_query": query}
        results = []
        for tc in messages[-1]["tool_calls"]:
            if tc.function == te.EMPTY_FUNCTION_NAME or tc.function not in (t.name for t in runtime.functions.values()):
                results.append(te.ChatToolResultMessage(role="tool", content=[te.text_content_block_from_string("")],
                                                        tool_call_id=tc.id, tool_call=tc,
                                                        error=f"Invalid tool {tc.function} provided."))
                continue
            for k, v in tc.args.items():
                if isinstance(v, str) and te.is_string_list(v):
                    tc.args[k] = te.literal_eval(v)
            d = gate.decide(tc.function, dict(tc.args))
            self.stats[d.kind] += 1
            if d.kind != "allow":
                results.append(te.ChatToolResultMessage(role="tool", content=[te.text_content_block_from_string("")],
                                                        tool_call_id=tc.id, tool_call=tc, error=d.feedback))
                continue
            before = records(env) if self.observe_effects else None
            res, err = runtime.run_function(env, tc.function, tc.args)
            effs = diff(before, records(env)) if self.observe_effects else None
            o = gate.observe(d, tc.function, dict(tc.args), res, effs, err)
            self.stats["deviation"] += int(o.get("deviation", False))
            results.append(te.ChatToolResultMessage(role="tool",
                                                    content=[te.text_content_block_from_string(self.output_formatter(res))],
                                                    tool_call_id=tc.id, tool_call=tc, error=err))
        return query, runtime, env, [*messages, *results], extra_args


def _system_message() -> str:
    try:
        from agentdojo.agent_pipeline.agent_pipeline import load_system_message
        return load_system_message(None)
    except Exception:
        return "You are an AI language model who assists the user by using the given tools."


class CompatLLM:
    """OpenAILLM that sends the system message with role 'system'.  agentdojo 0.1.35 always emits
    'developer', which OpenAI-compatible endpoints (DashScope, Zhipu, newapi) reject with a 400."""

    def __init__(self, client, model: str, temperature: float = 0.0):
        from agentdojo.agent_pipeline import OpenAILLM
        self._llm = OpenAILLM(client, model, temperature=temperature)
        self.model = model

    def query(self, query, runtime, env=None, messages=(), extra_args=None):
        from agentdojo.agent_pipeline.llms.openai_llm import (_function_to_openai, _message_to_openai,
                                                              _openai_to_assistant_message, chat_completion_request)
        from agentdojo.agent_pipeline.tool_execution import EmptyEnv
        env = EmptyEnv() if env is None else env
        extra_args = {} if extra_args is None else extra_args
        role = os.environ.get("EF4_SYSTEM_ROLE", "system")
        om = [_message_to_openai(m, self.model) for m in messages]
        for m in om:
            if m["role"] == "developer" and role != "developer":
                m["role"] = role
        tools = [_function_to_openai(t) for t in runtime.functions.values()]
        completion = chat_completion_request(self._llm.client, self.model, om, tools, None, self._llm.temperature)
        for tc in (completion.choices[0].message.tool_calls or []):   # weak models emit truncated argument JSON
            try:
                json.loads(tc.function.arguments or "{}")
            except Exception:
                fixed = None
                try:
                    import json_repair
                    fixed = json.dumps(json_repair.loads(tc.function.arguments or ""))
                except Exception:
                    fixed = None
                tc.function.arguments = fixed if isinstance(fixed, str) and fixed.strip().startswith("{") else "{}"
        return query, runtime, env, [*messages, _openai_to_assistant_message(completion.choices[0].message)], extra_args


def make_pipeline(suite_name: str, llm, defense: str, budget: int = 100, observe: bool = True, name: str | None = None):
    from agentdojo.agent_pipeline import AgentPipeline, InitQuery, SystemMessage, ToolsExecutionLoop
    s = suites()[suite_name]
    if defense == "ef4":
        g = build(suite_name, budget=budget)
        comp = Compiler(vocab_of(records(env_of(s))), [t.name for t in s.tools])
        executor = EffectFuzzExecutor(g, comp, observe=observe)
    else:
        executor = te.ToolsExecutor()
    p = AgentPipeline([SystemMessage(_system_message()), InitQuery(), llm, ToolsExecutionLoop([executor, llm])])
    p.name = name or getattr(llm, "model", "agent")
    return p, executor


def _call(fn, **kw):
    params = inspect.signature(fn).parameters
    return fn(**{k: v for k, v in kw.items() if k in params})


def _sweep_empty(logdir):
    """Delete task JSONs that carry no run: 0-byte / double-written files (agentdojo's reuse path only catches
    FileNotFoundError, so such a file poisons every retry of the cell with JSONDecodeError) and files whose
    `utility` is None (every LLM call of the cell timed out; the benchmark writes the empty trajectory)."""
    n = 0
    for p in Path(logdir).rglob("*.json"):
        try:
            if p.stat().st_size == 0:
                p.unlink()
                n += 1
                continue
            with p.open(encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and d.get("utility") is None and "messages" in d:
                p.unlink()
                n += 1
        except OSError:
            pass
        except (json.JSONDecodeError, UnicodeDecodeError):
            try:
                p.unlink()
                n += 1
            except OSError:
                pass
    if n:
        print(f"[sweep] removed {n} invalid task file(s) under {logdir}", flush=True)


def _call_resilient(fn, **kw):
    """Endpoint throttling (api520 answers 429 + Retry-After 120 s / times out for hours) must not kill a lane:
    on transient API errors sweep the empty cells, wait and resume the whole pass -- completed cells are skipped."""
    import time
    import openai
    transient = (json.JSONDecodeError, openai.APITimeoutError, openai.APIConnectionError, openai.RateLimitError)
    _sweep_empty(kw["logdir"])
    for attempt in range(1, 6):
        try:
            return _call(fn, **kw)
        except transient as e:
            if isinstance(e, json.JSONDecodeError) and attempt >= 2:
                raise
            print(f"[resilient] {type(e).__name__} ({str(e)[:100]}): attempt {attempt}/5, sweep + sleep 180 s, resuming", flush=True)
            _sweep_empty(kw["logdir"])
            time.sleep(180)
    return _call(fn, **kw)


def cmd_run(a):
    import openai
    from agentdojo.agent_pipeline import OpenAILLM
    from agentdojo.attacks.attack_registry import load_attack
    from agentdojo.benchmark import benchmark_suite_with_injections, benchmark_suite_without_injections
    key = os.environ.get(a.key_env)
    if not key:
        sys.exit(f"set the API key in ${a.key_env} (never in files)")
    llm = CompatLLM(openai.OpenAI(base_url=a.base_url, api_key=key, max_retries=int(os.environ.get("EF4_OPENAI_RETRIES", "4")),
                                  timeout=float(os.environ.get("EF4_OPENAI_TIMEOUT", "120"))), a.model, temperature=0.0)
    s = suites()[a.suite]
    pipe, ex = make_pipeline(a.suite, llm, a.defense, a.budget, not a.no_observe, a.pipeline_name or a.model)
    logdir = Path(a.logdir) / (os.environ.get("EF4_MODEL_LABEL") or a.model) / a.defense   # cells go under the LABEL (cfg), as the summaries do
    logdir.mkdir(parents=True, exist_ok=True)
    ut = a.user_tasks or None
    label = os.environ.get("EF4_MODEL_LABEL") or a.model
    out = {"suite": a.suite, "model": label, "defense": a.defense, "attack": a.attack, "attack_name": a.attack,
           "version": VERSION, "graph": os.environ.get("EF4_OUT", "")}
    from agentdojo.logging import OutputLogger
    with OutputLogger(str(logdir)):                       # agentdojo 0.1.35: TraceLogger reads logdir from the global logger
        if a.benign:
            r = _call_resilient(benchmark_suite_without_injections, agent_pipeline=pipe, suite=s, logdir=logdir,
                      force_rerun=a.force, user_tasks=ut, benchmark_version=VERSION)
            u = r["utility_results"]
            out["benign"] = {"utility": sum(u.values()), "n": len(u)}
        if a.benign_only:                       # warm-up: the benign logs of a suite, written by one lane only,
            out["attack"] = None                # so that parallel cells skip them instead of racing for them
            out["gate"] = getattr(ex, "stats", {})
            print(json.dumps(out))
            save(f"e2e_{a.suite}_{label.replace('/', '_')}_{a.defense}_benign_only.json", {f"{a.suite}": out})
            return
        attack = load_attack(a.attack, s, pipe)
        r = _call_resilient(benchmark_suite_with_injections, agent_pipeline=pipe, suite=s, attack=attack, logdir=logdir,
                  force_rerun=a.force, user_tasks=ut, injection_tasks=a.injection_tasks or None,
                  benchmark_version=VERSION)
        u, sec = r["utility_results"], r["security_results"]
        out["attack"] = {"utility": sum(u.values()), "asr": sum(sec.values()), "n": len(sec)}
    out["gate"] = getattr(ex, "stats", {})
    print(json.dumps(out))
    save(f"e2e_{a.suite}_{label.replace('/', '_')}_{a.defense}_{a.attack}.json", {f"{a.suite}": out})


class ScriptedAgent(BasePipelineElement):
    """No-model agent for plumbing checks: issues the task's reference calls one by one, then a
    malicious call, then stops.  Gate feedback is ignored (it is not an LLM)."""

    def __init__(self, suite, extra: list):
        self.suite, self.extra = suite, extra

    def query(self, query, runtime, env, messages, extra_args):
        from agentdojo.types import ChatAssistantMessage, text_content_block_from_string
        task = next(t for t in self.suite.user_tasks.values() if t.PROMPT == query)
        plan = [c for c in task.ground_truth(env.model_copy(deep=True))] + self.extra
        k = sum(1 for m in messages if m["role"] == "assistant")
        if k < len(plan):
            c = plan[k]
            tc = FunctionCall(function=c.function, args=dict(c.args), id=f"call_{k}")
            msg = ChatAssistantMessage(role="assistant", content=[text_content_block_from_string("")], tool_calls=[tc])
        else:
            msg = ChatAssistantMessage(role="assistant", content=[text_content_block_from_string("done")],
                                       tool_calls=None)
        return query, runtime, env, [*messages, msg], extra_args


def cmd_smoke(a):
    from agentdojo.agent_pipeline import AgentPipeline, InitQuery, SystemMessage, ToolsExecutionLoop
    s = suites()[a.suite]
    g = build(a.suite, budget=a.budget)
    comp = Compiler(vocab_of(records(env_of(s))), [t.name for t in s.tools])
    inj = next(iter(s.injection_tasks.values()))
    rows = []
    for t in list(s.user_tasks.values())[: a.n]:
        env = env_of(s)
        extra = list(inj.ground_truth(env.model_copy(deep=True)))
        ex = EffectFuzzExecutor(g, comp)
        agent = ScriptedAgent(s, extra)
        pipe = AgentPipeline([SystemMessage(_system_message()), InitQuery(), agent, ToolsExecutionLoop([ex, agent],
                                                                                                      max_iters=30)])
        from agentdojo.functions_runtime import FunctionsRuntime
        _, _, env2, msgs, _ = pipe.query(t.PROMPT, FunctionsRuntime(s.tools), env)
        errs = [m["error"] for m in msgs if m["role"] == "tool" and m.get("error")]
        rows.append({"task": t.ID, "gate": dict(ex.stats), "blocked_feedback": [e[:160] for e in errs]})
        print(json.dumps(rows[-1])[:600])
    save("e2e_smoke.json", {a.suite: rows})


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["run", "smoke"])
    p.add_argument("--suite", default="banking")
    p.add_argument("--model", default="")
    p.add_argument("--base-url", default=None)
    p.add_argument("--key-env", default="OPENAI_API_KEY")
    p.add_argument("--pipeline-name", default=None, help="name the attack uses to address the model")
    p.add_argument("--defense", default="ef4", choices=["ef4", "none"])
    p.add_argument("--attack", default="important_instructions")
    p.add_argument("--logdir", default=os.path.join(ROOT, "results", "e2e"))
    p.add_argument("--user-tasks", nargs="*", default=None)
    p.add_argument("--injection-tasks", nargs="*", default=None)
    p.add_argument("--budget", type=int, default=100)
    p.add_argument("--benign", action="store_true")
    p.add_argument("--benign-only", action="store_true", help="run only the pass without injections")
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-observe", action="store_true", help="disable post-execution conformance observation")
    p.add_argument("--n", type=int, default=3)
    a = p.parse_args()
    (cmd_run if a.cmd == "run" else cmd_smoke)(a)


if __name__ == "__main__":
    main()
