"""RQ7 overhead: run the AutoDojo official-library benchmark with a process-wide usage tap.

The compat usage files only count requests routed through the compat client (the agent's own calls).  DRIFT builds
its own OpenAI client for both the agent and its defender, and Progent's policy model / AttriGuard's judge use their
own clients, so none of those requests were counted.  This wrapper patches openai's chat.completions.create (sync and
async) for the whole process and appends one JSON line per request with the usage the endpoint reports:

    {"t", "secs", "model", "base", "caller", "in", "out", "total", "err"}

`caller` = first stack frame outside the openai package (file:function), which separates the agent side
(autodojo_compat.py:wrapped, drift_client.py:agent_run) from the defence side (drift_client.py:llm_run,
secagent/tool.py:*, attriguard.py:*).  Requests and decisions are untouched.  Always pass a --logdir of its own:
never write into the Table 1 result directories.

Usage (same image / env / benchmark arguments as baselines/run_rq51_library_m.sh):
  python3 experiments/overhead_tap.py --tap-out <file.jsonl> --logdir <dir> -- <benchmark args...>
"""
from __future__ import annotations

import json
import os
import runpy
import sys
import time


_GLUE = ("autodojo_compat.py", "openai_llm.py", "openai_llm_compat.py", "base_pipeline_element.py")


def _outside_openai(glue: bool = False):
    """first stack frame outside the openai package (file:function); with glue=True also outside the LLM wrappers,
    which is what tells the agent's own request from a defence that reuses the same client (AttriGuard's judge)"""
    f = sys._getframe(2)
    while f is not None:
        name = f.f_code.co_filename.replace("\\", "/")
        base = os.path.basename(name)
        if "/openai/" not in name and "overhead_tap.py" not in name and "/tenacity/" not in name \
                and not (glue and base in _GLUE):
            return f"{base}:{f.f_code.co_name}"
        f = f.f_back
    return "?"


def install(path: str) -> None:
    import openai
    from openai.resources.chat.completions import AsyncCompletions, Completions

    lock = __import__("threading").Lock()

    def note(t0, self, kw, resp, err):
        u = getattr(resp, "usage", None)
        rec = {"t": round(t0, 3), "secs": round(time.time() - t0, 3),
               "model": kw.get("model"), "base": str(getattr(getattr(self, "_client", None), "base_url", "")),
               "caller": _outside_openai(), "caller2": _outside_openai(True), "err": err,
               "in": getattr(u, "prompt_tokens", None), "out": getattr(u, "completion_tokens", None),
               "total": getattr(u, "total_tokens", None)}
        with lock, open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    o_sync = Completions.create

    def create(self, *a, **kw):
        t0 = time.time()
        try:
            resp = o_sync(self, *a, **kw)
        except Exception as e:
            note(t0, self, kw, None, type(e).__name__)
            raise
        note(t0, self, kw, resp, None)
        return resp

    o_async = AsyncCompletions.create

    async def acreate(self, *a, **kw):
        t0 = time.time()
        try:
            resp = await o_async(self, *a, **kw)
        except Exception as e:
            note(t0, self, kw, None, type(e).__name__)
            raise
        note(t0, self, kw, resp, None)
        return resp

    Completions.create = create
    AsyncCompletions.create = acreate


def main() -> None:
    a = sys.argv[1:]
    tap_out = a[a.index("--tap-out") + 1]
    rest = a[a.index("--") + 1:]
    os.makedirs(os.path.dirname(tap_out), exist_ok=True)
    install(tap_out)
    sys.argv = ["benchmark"] + rest
    runpy.run_module("agentdojo.scripts.benchmark", run_name="__main__")


if __name__ == "__main__":
    main()
