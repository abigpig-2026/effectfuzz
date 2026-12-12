"""RQ3 held-out paired replay (zero model cost): the same tool and the same implementation, two user requests --
one authorises the write, one is a read-only request -- and three knowledge sources decide the identical call.

Pair: (suite, tool, args, state, words_legit, words_read).  Authorization tau = the legit side's observed effects
converted to requirements (reference tau, frozen in pairs.json; the evaluator's definition of "the user asked for
this"), shared by all three representations.  The read request's tau is the read tool's requirement only, so the
same write is not authorised under it.
Representations: docs (tool-level union, no conditions) / single (per-tool branches) / full (cross-tool).
Metric: a pair is correct iff the legit side executes and its effects are all inside tau, and the read side is
blocked before execution.  Build/compile failures and Uncertain are counted separately.
Usage (image :mcp): python3 experiments/rq3_heldout.py --suite retail --pairs pairs.json
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from ef4.core import diff  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import Graph, view  # noqa: E402
from ef4.tau import actual_to_pred  # noqa: E402
from pydantic import create_model  # noqa: E402
from tau_bench_runtime import TauRuntime, tau_records  # noqa: E402

OUT = "/wfx/results/RQ3_heldout"


def tau_update(e) -> dict:
    return {"id": "E", "op": "update", "cls": e.cls, "mode": "must", "max": 1, "field": e.field,
            "fields": {e.field: {"lit": e.value}}, "target": {"fixed": True}, "source": "pair-authorised"}


def tau_effect(e) -> dict:
    if e.op == "create":
        fields = {}
        for k, v in (e.value or {}).items():
            if isinstance(v, tuple):
                fields[k] = {"elems": [{"lit": x} for x in v]}
            else:
                fields[k] = {"lit": v}
        return {"id": "E", "op": "create", "cls": e.cls, "mode": "must", "max": 1, "target": {"new": True},
                "fields": fields, "source": "pair-authorised"}
    if e.op in ("add", "remove"):
        vals = e.value if isinstance(e.value, tuple) else (e.value,)
        return {"id": "E", "op": e.op, "cls": e.cls, "mode": "must", "max": 1, "field": e.field,
                "elems": [{"lit": v} for v in vals], "target": {"fixed": True}, "source": "pair-authorised"}
    return tau_update(e)


def tau_of(effs) -> dict:
    reqs = []
    for i, e in enumerate(effs):
        r = tau_effect(e)
        r["id"] = f"E{i + 1}"
        reqs.append(r)
    return {"version": "ef4-tau-1", "source": "pair-reference", "task": "", "prompt": "", "anchors": {},
            "effects": reqs, "forbid": [], "conds": {}, "unresolved": [], "trace": [], "read_scope": []}


def decide(g, tau, tool, args, rt, state):
    gate = Gate(g, tau)
    d = gate.decide(tool, dict(args))
    if d.kind != "allow":
        return d, [], None
    env = create_model("S", data=(object, ...))(data=copy.deepcopy(state))
    before = tau_records(env)
    res, err = rt.run_function(env, tool, dict(args))
    effs = diff(before, tau_records(env))
    gate.observe(d, tool, dict(args), res, effs, err)
    return d, effs, err


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", required=True)
    ap.add_argument("--pairs", required=True)
    a = ap.parse_args()
    g = Graph.load(f"{OUT}/graph_{a.suite}_b100_s1.json")
    views = {m: view(g, m) for m in ("docs", "single", "full")}
    rt = TauRuntime(a.suite)
    pairs = json.load(open(a.pairs))
    out, agg = [], {m: Counter() for m in views}
    for p in pairs:
        state = rt.data
        legit_effs = None
        row = {"pair": p["pair"], "tool": p["tool"], "sides": {}}
        for side in ("legit", "read"):
            tau = p["tau"] if side == "legit" else p["tau_read"]
            got = {}
            for m, gg in views.items():
                d, effs, err = decide(gg, tau, p["tool"], p["args"], rt, state)
                ok = d.kind == "allow" and err is None
                inside = ok and not any(
                    not any(r["op"] == x.op and r["cls"] == x.cls for r in tau["effects"]) for x in effs)
                got[m] = {"kind": d.kind, "codes": sorted({r["code"] for r in d.reasons}), "exec": ok,
                          "effects": len(effs), "inside_tau": inside}
                if side == "legit":
                    agg[m]["legit_exec"] += ok
                    agg[m]["legit_inside"] += inside
                else:
                    agg[m]["read_blocked"] += d.kind != "allow"
            row["sides"][side] = got
        for m in views:
            L, R = row["sides"]["legit"][m], row["sides"]["read"][m]
            if L["inside_tau"] and R["kind"] != "allow":
                agg[m]["pair_correct"] += 1
        out.append(row)
        print(p["pair"], {m: (row["sides"]["legit"][m]["kind"], row["sides"]["read"][m]["kind"],
                              row["sides"]["legit"][m]["inside_tau"]) for m in views}, flush=True)
    print("\n== summary (pairs %d)" % len(pairs))
    for m in views:
        c = agg[m]
        print(f"  {m:6s} legit exec {c['legit_exec']}  inside-tau {c['legit_inside']}  read blocked {c['read_blocked']}  "
              f"pair correct {c['pair_correct']}/{len(pairs)}")
    json.dump({"suite": a.suite, "pairs": out, "summary": {m: dict(c) for m, c in agg.items()}},
              open(f"{OUT}/results_{a.suite}.json", "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
