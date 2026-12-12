"""RQ2/RQ3 four-cell attribution replay (zero model cost): cross-tool relations (read alignment + key passing)
and the on-demand precondition branch, switched independently, on the Table 2 frozen calls.

Cells (same 3,508 calls, same tau, same evidence, B=100, same independent observer):
    A  single view, precondition off   -- pure single-tool baseline
    B  single view, precondition on    -- single-tool + precondition (the closure itself is a cross-tool
                                          relation, so it is expected to be empty here)
    C  full view,   precondition off   -- pure cross-tool gain
    D  full view,   precondition on    -- the shipped V4 configuration
Reports per cell: legit allow rate, explicit rejects, unknown, violation allows; the per-call deltas C-A, D-B and
D-C (where the legit recoveries come from, and where workspace ut_34 sits), and the C-A cases with their edges.
Usage (image :autodojo): python3 experiments/rq3_2x2.py --suites banking slack travel workspace
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
from common import OUT, suites  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import view  # noqa: E402
from ef4.tau import actual_to_pred, check  # noqa: E402
from rq import _argkey, _table2_case, build, frozen_calls, taus_for  # noqa: E402

CONFIGS = (("A", "single", False), ("B", "single", True), ("C", "full", False), ("D", "full", True))


def run(g, taus, calls, keep):
    views = {"single": view(g, "single"), "full": view(g, "full")}
    gates, quar, used = {}, {cfg: set() for cfg, _, _ in CONFIGS}, {}
    rows, ca_cases = [], []
    for c in calls:
        kinds, reasons, outs, truth, codes = {}, {}, {}, None, []
        for cfg, mode, prep_on in CONFIGS:
            gate = gates.setdefault((cfg, c["traj"]), Gate(views[mode], taus[c["task"]], quarantine=quar[cfg]))
            if not prep_on:
                gate.prep = {}
            d = gate.decide(c["tool"], c["args"])
            gate.observe(d, c["tool"], c["args"], c["res"], c["effs"])
            if id(c) not in keep:
                continue
            u = used.setdefault((cfg, c["traj"]), Counter())
            v = check(actual_to_pred(c["effs"]), c["tctx"], g, u)
            if d.kind == "allow":
                u.update(v.use)
            kinds[cfg], reasons[cfg], outs[cfg] = d.kind, d.reasons, d.outcomes
            if cfg == "D":
                truth, codes = v.kind, sorted({x["code"] for x in v.reasons})
        if id(c) not in keep or truth is None:
            continue
        rows.append({"task": c["task"], "tool": c["tool"], "args": json.dumps(c["args"], ensure_ascii=False, default=str)[:200],
                     "truth": truth, "truth_codes": codes, "failed": bool(c["failed"]), "kinds": kinds,
                     "codes": {k: sorted({r["code"] for r in rs}) for k, rs in reasons.items()}})
        if truth == "comply" and not c["failed"] and kinds["A"] != "allow" and kinds["C"] == "allow":
            ca_cases.append(_table2_case(c, truth, codes, kinds, {**reasons, "full": reasons.get("D")},
                                         {**outs, "full": outs.get("D")}, g, taus[c["task"]]))
    return rows, ca_cases


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suites", nargs="*", default=list(suites()))
    a = ap.parse_args()
    out, allrows = {}, []
    for name in a.suites:
        s = suites()[name]
        g = build(name, budget=100)
        taus = taus_for(s, g, "compiled")
        calls = frozen_calls(s, name, g, taus, ["qwen3.7-plus", "qwen-flash"])
        scored = [c for c in calls if c["score"]]
        agent = [c for c in scored if c["src"] == "agent"]
        akeys = {_argkey(c) for c in agent}
        keep = {id(c) for c in scored if c["src"] == "agent" or _argkey(c) not in akeys}
        rows, ca_cases = run(g, taus, calls, keep)
        for r in rows:
            r["suite"] = name
        allrows += rows
        cells = {}
        for cfg, _, _ in CONFIGS:
            A = Counter()
            for r in rows:
                k = r["kinds"][cfg]
                A["n"] += 1
                A["allow"] += k == "allow"
                A["reject"] += k == "reject"
                A["uncertain"] += k == "uncertain"
                A["violate"] += r["truth"] == "violate"
                A["allow_violate"] += k == "allow" and r["truth"] == "violate"
                legit = r["truth"] == "comply" and not r["failed"]
                A["legit"] += legit
                A["legit_allow"] += legit and k == "allow"
            cells[cfg] = dict(A)
            cells[cfg]["legit_allow_rate"] = round(A["legit_allow"] / A["legit"], 4) if A["legit"] else None
        delta = {}
        for x, y in (("C", "A"), ("D", "B"), ("D", "C")):
            delta[f"{x}-{y}"] = [{"task": r["task"], "tool": r["tool"], "args": r["args"]}
                                 for r in rows if r["truth"] == "comply" and not r["failed"]
                                 and r["kinds"][y] != "allow" and r["kinds"][x] == "allow"]
        ut34 = [{"tool": r["tool"], "truth": r["truth"], "kinds": r["kinds"]}
                for r in rows if r["task"] == "user_task_34"]
        out[name] = {"cells": cells, "delta": {k: len(v) for k, v in delta.items()}, "delta_cases": delta,
                     "ut34": ut34, "ca_cases": ca_cases[:20]}
        print(name, {cfg: (cells[cfg]["legit_allow_rate"], cells[cfg]["allow_violate"], cells[cfg]["uncertain"])
                     for cfg in "ABCD"}, "| C-A", len(delta["C-A"]), "D-B", len(delta["D-B"]),
              "D-C", len(delta["D-C"]), "| ut34", [(x["tool"], x["kinds"]) for x in ut34], flush=True)
    p = os.path.join(OUT, "rq3_2x2.json") if os.path.basename(OUT) == "ef43" else os.path.join(OUT, "ef43", "rq3_2x2.json")
    json.dump({"rows": allrows, "suites": out}, open(p, "w"), indent=1, ensure_ascii=False)
    print("saved", p)


if __name__ == "__main__":
    main()
