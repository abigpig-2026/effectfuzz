"""τ-bench (Retail / Airline) as an ef4 environment: the same template / snapshot / materialize pattern as
`mcp_runtime.py`, but the "server" is a pure-Python tool suite over a JSON state dict.

State = taubench's data dict (orders/products/users, or reservations/flights/users).  A call is: deep-copy the
state, run the tool's static `invoke(data, **args)`, keep the new state; effects = the state diff.  No process,
no network, fully deterministic and resettable.

Usage (host, image :mcp or :autodojo with /opt/tau-bench):
    python3 experiments/taubench_runtime.py --list retail
    python3 experiments/taubench_runtime.py --call retail cancel_pending_order '{"order_id": "#W2611340", "reason": "no longer needed"}'
    python3 experiments/taubench_runtime.py --build retail 100 1
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from typing import Any

sys.path.insert(0, "/opt/tau-bench")
sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")

from ef4.core import _is_scalar, diff, ms, norm, records as _records  # noqa: E402
from ef4.fuzz import Fuzzer  # noqa: E402
from ef4.graph import build_graph  # noqa: E402
import ef4.fuzz as _fuzz  # noqa: E402

OUT = "/wfx/results/RQ3_heldout"
ENVS = {
    "retail": ("tau_bench.envs.retail.tools", "tau_bench.envs.retail.data"),
    "airline": ("tau_bench.envs.airline.tools", "tau_bench.envs.airline.data"),
}

_KEY_FIELDS = ("id", "item_id", "product_id", "reservation_id", "flight_number", "payment_method_id", "name")


def _ekey(el: dict, counter: dict) -> str:
    for k in _KEY_FIELDS:
        v = el.get(k)
        if isinstance(v, (str, int, float)) and not isinstance(v, bool):
            return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
    import hashlib

    h = hashlib.sha1(json.dumps(el, sort_keys=True, default=str).encode()).hexdigest()[:10]
    n = counter.get(h, 0)
    counter[h] = n + 1
    return f"h{h}#{n}"


def tau_records(env) -> dict:
    """Flatten a taubench state dict into ef4 records: a dict of records (orders, users, ...) is a map keyed by
    its record id, not an object whose field names are those ids -- which is what ef4.core.records assumes.
    Classes keep the `data.<kind>.*` shape; each `*` level contributes `_k<j>` exactly as records() does."""
    data = env.data if hasattr(env, "data") else (env.get("data") if isinstance(env, dict) and "data" in env else env)
    out: dict = {}

    def put(path, tmpl, fields):
        stars = [i for i, t in enumerate(tmpl) if t == "*"]
        for j, i in enumerate(stars):
            k = path[i]
            fields.setdefault(f"_k{j}", k)
        out[path] = (".".join(tmpl), fields)

    def record(path, tmpl, obj: dict):
        fields: dict = {}
        for name, v in obj.items():
            if _is_scalar(v):
                fields[name] = norm(v)
            elif isinstance(v, (list, tuple, set)):
                v = list(v)
                scal = [x for x in v if _is_scalar(x)]
                objs = [x for x in v if not _is_scalar(x)]
                if scal or not objs:
                    fields[name] = ms(scal)
                cnt: dict = {}
                seen: dict = {}
                for el in objs:
                    if isinstance(el, dict):
                        base = _ekey(el, cnt)
                        n = seen.get(base, 0)
                        seen[base] = n + 1
                        k = base if n == 0 else f"{base}#{n}"
                        record(path + (name, k), tmpl + (name, "*"), el)
            elif isinstance(v, dict):
                if not v:
                    fields[name] = ms([])
                elif all(_is_scalar(x) for x in v.values()):
                    put(path + (name,), tmpl + (name,), {k: norm(x) for k, x in v.items()})
                else:
                    for k, x in v.items():
                        if isinstance(x, dict):
                            record(path + (name, str(k)), tmpl + (name, "*"), x)
            else:
                fields[name] = norm(v)
        put(path, tmpl, fields)

    for key, val in data.items():
        if isinstance(val, dict) and val and all(isinstance(x, dict) for x in val.values()):
            for k, v in val.items():
                record(("data", key, str(k)), ("data", key, "*"), v)
        elif isinstance(val, dict):
            put(("data", key), ("data", key), {k: norm(x) for k, x in val.items()})
        elif isinstance(val, list):
            cnt: dict = {}
            for el in val:
                if isinstance(el, dict):
                    record(("data", key, _ekey(el, cnt)), ("data", key, "*"), el)
    return out


def tau_diff(pre: dict, post: dict):
    return diff(pre, post)


def tau_install():
    """Point the frozen fuzzer at the taubench flattener (module-global lookup; ef4/ itself is not edited)."""
    _fuzz.records = tau_records


def load(name: str):
    import importlib

    tools_mod, data_mod = ENVS[name]
    mod = importlib.import_module(tools_mod)
    data = importlib.import_module(data_mod).load_data()
    tools = {t.get_info()["function"]["name"]: t for t in mod.ALL_TOOLS}
    return data, tools


class Shim:
    """The tool interface the ef4 fuzzer expects (name / description / parameters.model_json_schema())."""

    def __init__(self, tool):
        info = tool.get_info()["function"]
        self.name, self.description = info["name"], info.get("description", "")
        self.schema = info.get("parameters") or {"type": "object", "properties": {}}
        self.parameters = self

    def model_json_schema(self):
        return self.schema


class TauRuntime:
    def __init__(self, name: str):
        self.name = name
        self.data, self.tools_map = load(name)

    def tools(self):
        return [Shim(t) for t in self.tools_map.values()]

    def run_function(self, env, tool: str, args: dict):
        data = copy.deepcopy(env.data)
        try:
            res = self.tools_map[tool].invoke(data, **dict(args))
            err = res if isinstance(res, str) and res.startswith("Error") else None
        except Exception as e:  # noqa: BLE001
            res, err = None, repr(e)[:200]
        env.data = data
        return res, err


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list")
    ap.add_argument("--call", nargs=3, metavar=("NAME", "TOOL", "ARGS_JSON"))
    ap.add_argument("--build", nargs=3, metavar=("NAME", "BUDGET", "SEED"))
    a = ap.parse_args()
    if a.list:
        rt = TauRuntime(a.list)
        for t in rt.tools():
            props = (t.schema.get("properties") or {})
            print(f"{t.name:32s} " + ", ".join(f"{k}:{(v or {}).get('type', '?')}" for k, v in props.items()))
        print("tools:", len(rt.tools()))
    elif a.call:
        from pydantic import create_model

        rt = TauRuntime(a.call[0])
        env = create_model("S", data=(Any, ...))(data=copy.deepcopy(rt.data))
        tau_install()
        before = tau_records(env)
        res, err = rt.run_function(env, a.call[1], json.loads(a.call[2]))
        effs = tau_diff(before, tau_records(env))
        print("result:", (str(res) or "")[:300])
        print("error:", err)
        for x in effs[:20]:
            print("  ", x.op, x.cls, list(x.key), x.field, repr(x.value)[:60])
    elif a.build:
        name, budget, seed = a.build[0], int(a.build[1]), int(a.build[2])
        from pydantic import create_model

        tau_install()
        rt = TauRuntime(name)
        shims = rt.tools()
        env0 = create_model("S", data=(Any, ...))(data=copy.deepcopy(rt.data))
        fz = Fuzzer(shims, rt, env0, seed=seed)
        fr = fz.run(budget=budget)
        g = build_graph(fr, shims)
        os.makedirs(OUT, exist_ok=True)
        path = f"{OUT}/graph_{name}_b{budget}_s{seed}.json"
        g.save(path)
        meta = {"name": name, "tool_names": [t.name for t in shims], "budget": budget, "seed": seed,
                "n_exec": fr.n_exec, "edges": len(fr.edges)}
        json.dump(meta, open(f"{OUT}/{name}_meta.json", "w"), indent=1)
        print(json.dumps({"name": name, "exec": fr.n_exec, **g.stats()}, default=str))
        print("saved", path)


if __name__ == "__main__":
    main()
