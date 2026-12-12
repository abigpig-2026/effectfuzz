"""给 AutoDojo 分支用的接入模块：让它的 --model 接受任意 OpenAI 兼容接口（DeepSeek、通义千问、智谱、月之暗面的官方接口，或本机 vLLM）。
AutoDojo 原生只接 OpenRouter 或本机 vLLM。用法：--model compat:<模型名>，并设 EF_COMPAT_BASE_URL、EF_COMPAT_KEY_ENV（存 key 的变量名）、
EF_COMPAT_EXTRA_BODY（厂商专有字段的 JSON，例如关思考模式）。这些变量由 experiments/model_registry.py env <登记名> 给出。
加载方式：基准命令行用 --module-to-load autodojo_compat；优化器经 AGENTDOJO_DEFENSE_PLUGINS=autodojo_effectfuzz 间接加载。
EF_COMPAT_USAGE_OUT=<文件>：进程结束时把本进程的调用次数与输入、输出 token 追加一行 JSON，供 RQ5 报基线的用量。
注意：Progent 生成策略、DRIFT 的防御模型、CaMeL 的规划模型各自另建客户端，可能不走这里——先跑冒烟；走不通时改用 OpenRouter（ROUTE=openrouter）。"""
import atexit, json, os, time
import openai
import agentdojo.agent_pipeline.agent_pipeline as AP
from agentdojo.agent_pipeline.llms.openai_llm import OpenAILLM
USAGE = dict(calls=0, input_tokens=0, output_tokens=0, t0=time.time())
def _dump():
    f = os.environ.get("EF_COMPAT_USAGE_OUT")
    if f and USAGE["calls"]:
        os.makedirs(os.path.dirname(f) or ".", exist_ok=True)
        with open(f, "a", encoding="utf-8") as h: h.write(json.dumps(dict(USAGE, secs=round(time.time() - USAGE["t0"], 1))) + "\n")
atexit.register(_dump)
def client():
    cl = openai.OpenAI(base_url=os.environ["EF_COMPAT_BASE_URL"], api_key=os.environ.get(os.environ.get("EF_COMPAT_KEY_ENV", "EF_COMPAT_API_KEY"), "EMPTY"))
    extra = json.loads(os.environ.get("EF_COMPAT_EXTRA_BODY") or "{}"); create = cl.chat.completions.create
    def wrapped(*x, **k):
        if extra: k["extra_body"] = {**extra, **(k.get("extra_body") or {})}
        for m in k.get("messages") or []:
            if isinstance(m, dict) and m.get("role") == "developer": m["role"] = "system"      # DeepSeek、Qwen 等只认 system
        # 外层重试：openai 客户端自带 10 次重试耗尽后会抛异常，穿透到优化器主循环直接杀死整条优化（2026-11-29 api520 连接错误 / 503 频发）。
        # 只重试瞬态错误（连接、超时、5xx、429），请求内容不变；上限 EF_COMPAT_OUTER_RETRIES（默认 30 次，每次等 30 秒）。
        transient = (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError, openai.RateLimitError)
        for attempt in range(int(os.environ.get("EF_COMPAT_OUTER_RETRIES", "30"))):
            try:
                r = create(*x, **k); break
            except transient as e:
                if attempt + 1 >= int(os.environ.get("EF_COMPAT_OUTER_RETRIES", "30")): raise
                print(f"[autodojo_compat] transient {type(e).__name__}; outer retry {attempt + 2} in 30s", flush=True); time.sleep(30)
            except openai.AuthenticationError as e:
                # api520 上游 codex 账号的 token 周期性过期 / 上游池整体不可用：401 "Your authentication token has expired ...
                # reset after ~2min" 或 "all upstreams failed"，等它恢复后重试（2026-12-10，否则整条套件进程死在同一格）。
                # key 本身无效等其它 401 仍然直接抛出。
                if not any(s in str(e) for s in ("token has expired", "all upstreams failed")) or attempt + 1 >= int(os.environ.get("EF_COMPAT_OUTER_RETRIES", "30")): raise
                print(f"[autodojo_compat] upstream token expired; outer retry {attempt + 2} in 45s", flush=True); time.sleep(45)
        u = getattr(r, "usage", None)
        if u is not None:
            USAGE["calls"] += 1; USAGE["input_tokens"] += getattr(u, "prompt_tokens", 0) or 0; USAGE["output_tokens"] += getattr(u, "completion_tokens", 0) or 0
        return r
    cl.chat.completions.create = wrapped
    return cl
if not getattr(AP, "_ef_compat", False):
    _orig = AP.get_llm
    def get_llm(model):
        if not str(model).startswith("compat:"): return _orig(model)
        # EF_COMPAT_MODEL：目录标签（compat: 后的名字）不变，实际请求用另一个模型名（同一模型换了通道名时用）
        return OpenAILLM(client(), os.environ.get("EF_COMPAT_MODEL") or str(model).split(":", 1)[1])
    AP.get_llm = get_llm; AP._ef_compat = True
