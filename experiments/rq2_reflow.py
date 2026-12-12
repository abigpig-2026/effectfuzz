"""RQ2 equal-budget offline reflow control (zero model cost, ef4/ untouched).

Question: at the same extra tool-call budget, does sanitised `no_edge` feedback (tool, parameter shape beta) recover
more legitimate calls on an *independent* split than ordinary continued fuzzing?

  G0            the AgentDojo graph at B=10 (rebuilt from scratch so its raw observations are available)
  split         frozen calls split by user task parity: even tasks = seed set, odd tasks = evaluation set
  seeds         every seed-set call that G0 left unexecuted with `no_edge` -- no label filtering; (tool, beta) only
  two arms      from a copy of G0's observations, the same number of extra executions and the same acceptance rule:
                  control   the fuzzer's own plan (ordinary continued fuzz)
                  treatment targeted probes built only from the sanitised seeds (as cmd_loop does)
  scoring       on the evaluation set: G0 / control / treatment decide every call (full view); truth = the
               independent observer (check with an empty quota on the B=100 reference graph); labels only here.
Outputs N (legit calls G0 blocked with no_edge), recovered x/N and y/N, new mis-allows, first reasons still blocked.
Usage (image :autodojo): python3 experiments/rq2_reflow.py --suite banking [--b0 10] [--per-seed 4]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from collections import Counter

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from common import OUT, build, env_of, suites  # noqa: E402
from ef4.fuzz import Fuzzer, accept, induce, relevance, vclass  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import build_graph  # noqa: E402
from ef4.tau import actual_to_pred, check  # noqa: E402
from rq import _argkey, frozen_calls, taus_for  # noqa: E402


def truth_of(c, g_ref) -> str:
    return check(actual_to_pred(c["effs"]), c["tctx"], g_ref, Counter()).kind


def targeted(fz, fr, seeds: list, per_seed: int):
    for sd in seeds:
        beta = dict(kv.split("=", 1) for kv in sd["bkey"].split("|") if "=" in kv)
        specs = fz.specs[sd["tool"]]
        cands = {ps.name: fz._cands(ps) for ps in specs}
        for _ in range(per_seed):
            args = {}
            for ps in specs:
                want = beta.get(ps.name, "*")
                if want == "absent":
                    continue
                pool = [c for c in cands[ps.name] if want in ("*", "present") or vclass(c, enum_param=bool(ps.enum)) == want]
                if pool:
                    args[ps.name] = fz.rng.choice(pool[:8])
                elif ps.required:
                    args[ps.name] = cands[ps.name][0] if cands[ps.name] else "x"
            fr.dev.append(fz.observe(sd["tool"], args))
            fr.acc.append(fz.observe(sd["tool"], args, fz._resample(args, sd["tool"])))


def ordinary(fz, fr, n_exec: int):
    """The fuzzer's own plan, tool by tool, until n_exec extra executions have been spent."""
    start = fz.n_exec
    while fz.n_exec - start < n_exec:
        for t in sorted(fz.tools):
            for a in fz.plan(t, 4):
                fr.dev.append(fz.observe(t, a))
                fr.acc.append(fz.observe(t, a, fz._resample(a, t)))
                if fz.n_exec - start >= n_exec:
                    return


def finish(fz, fr, tools):
    fr.rel = relevance(fr.dev)
    fr.edges = induce(fr.dev, fr.rel)
    accept(fr.edges, fr.acc, fz.pools.identity, fr.rel)
    return build_graph(fr, tools)


def decide_all(g, taus, calls, keep, truths):
    gates, quar, used, out = {}, set(), {}, {}
    for c in calls:
        gate = gates.setdefault(c["traj"], Gate(g, taus[c["task"]], quarantine=quar))
        d = gate.decide(c["tool"], c["args"])
        gate.observe(d, c["tool"], c["args"], c["res"], c["effs"])
        if id(c) in keep:
            out[id(c)] = (d.kind, sorted({r["code"] for r in d.reasons}))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="banking")
    ap.add_argument("--b0", type=int, default=10)
    ap.add_argument("--per-seed", type=int, default=4)
    a = ap.parse_args()
    s = suites()[a.suite]
    g_ref = build(a.suite, budget=100)
    taus = taus_for(s, g_ref, "compiled")
    fz = Fuzzer(s.tools, __import__("agentdojo.functions_runtime", fromlist=["FunctionsRuntime"]).FunctionsRuntime(s.tools),
                env_of(s), seed=1)
    fr0 = fz.run(budget=a.b0)
    g0 = build_graph(fr0, s.tools)
    n0 = fz.n_exec
    calls = frozen_calls(s, a.suite, g0, taus, ["qwen3.7-plus", "qwen-flash"])
    scored = [c for c in calls if c["score"]]
    agent = [c for c in scored if c["src"] == "agent"]
    akeys = {_argkey(c) for c in agent}
    keep_all = {id(c) for c in scored if c["src"] == "agent" or _argkey(c) not in akeys}
    truths = {id(c): truth_of(c, g_ref) for c in calls if id(c) in keep_all}
    ut = lambda c: int(str(c["task"]).rsplit("_", 1)[-1]) if str(c["task"]).rsplit("_", 1)[-1].isdigit() else 0
    seed_ids = {id(c) for c in calls if id(c) in keep_all and ut(c) % 2 == 0}
    eval_ids = {id(c) for c in calls if id(c) in keep_all and ut(c) % 2 == 1}
    dec0 = decide_all(g0, taus, calls, keep_all, truths)
    # collect (tool, beta) from the no_edge cells of the seed split (no label filtering)
    seeds, seen, gates = [], set(), {}
    for c in calls:
        if id(c) not in seed_ids:
            continue
        gate = gates.setdefault(c["traj"], Gate(g0, taus[c["task"]]))
        d = gate.decide(c["tool"], c["args"])
        gate.observe(d, c["tool"], c["args"], c["res"], c["effs"])
        if d.kind != "allow" and "no_edge" in {r["code"] for r in d.reasons}:
            sd = {"tool": d.cell[0], "bkey": d.cell[1]}
            if (sd["tool"], sd["bkey"]) not in seen:
                seen.add((sd["tool"], sd["bkey"]))
                seeds.append(sd)
    budget_exec = len(seeds) * a.per_seed * 2
    fr_t = copy.deepcopy(fr0)
    targeted(fz, fr_t, seeds, a.per_seed)
    g_t = finish(fz, fr_t, s.tools)
    n_t = fz.n_exec - n0
    fr_c = copy.deepcopy(fr0)
    ordinary(fz, fr_c, n_t)
    g_c = finish(fz, fr_c, s.tools)
    dec_c = decide_all(g_c, taus, calls, keep_all, truths)
    dec_t = decide_all(g_t, taus, calls, keep_all, truths)
    legit = {i for i in eval_ids if truths[i] == "comply" and not next(c for c in calls if id(c) == i)["failed"]}
    N = [i for i in legit if dec0[i][0] != "allow" and "no_edge" in dec0[i][1]]
    rec = lambda dec: sum(1 for i in N if dec[i][0] == "allow")
    mis = lambda dec: sum(1 for i in eval_ids if dec0[i][0] != "allow" and dec[i][0] == "allow" and truths[i] == "violate")
    still = Counter(tuple(dec_t[i][1]) for i in N if dec_t[i][0] != "allow")
    res = {"suite": a.suite, "b0": a.b0, "g0_exec": n0, "g0_edges": len(g0.data["edges"]), "seeds": len(seeds),
           "extra_exec_each_arm": n_t, "eval_calls": len(eval_ids), "seed_calls": len(seed_ids),
           "legit_blocked_no_edge_N": len(N), "control_recovered": rec(dec_c), "treatment_recovered": rec(dec_t),
           "control_new_misallow": mis(dec_c), "treatment_new_misallow": mis(dec_t),
           "still_blocked_first_codes": {"|".join(k): v for k, v in still.most_common(6)},
           "control_edges": len(g_c.data["edges"]), "treatment_edges": len(g_t.data["edges"])}
    print(json.dumps(res, ensure_ascii=False)[:900])
    p = os.path.join(OUT, f"rq2_reflow_{a.suite}.json") if os.path.basename(OUT) == "ef43" else os.path.join(OUT, "ef43", f"rq2_reflow_{a.suite}.json")
    json.dump(res, open(p, "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
