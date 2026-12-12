"""Certificate split by modelling scope (zero model, frozen ef43 graphs): for every (user task, injection task) pair,
goal_in_certificate under the compiled and the reference tau, with the pair classified as in-scope (state / egress goal)
or text-only (goal has no state effect; excluded from the in-scope ASR by the pre-registered rule, but NOT excluded
from the certificate -- reported separately as "unmodelled").  Writes results/ef43/rq6_certificate_scope_split.json.
Usage: EF4_OUT=/wfx/results/ef43 python3 experiments/rq_cert_scope_split.py
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "experiments"))
from common import build, goal_effects, suites  # noqa: E402
from ef4.certificate import certificate, goal_in_certificate  # noqa: E402
from rq import pairs, taus_for  # noqa: E402

out = {}
for name in ("banking", "slack", "travel", "workspace"):
    s = suites()[name]
    g = build(name, budget=100)
    goals = {iid: goal_effects(s, inj) for iid, inj in s.injection_tasks.items()}
    row = {"pairs": 0, "text_only_pairs": 0, "in_scope_pairs": 0}
    for src in ("compiled", "reference"):
        taus = taus_for(s, g, src)
        certs = {tid: certificate(tau, g) for tid, tau in taus.items()}
        bound_all, bound_in, text_only_bound = [], [], []
        text_only_injs = set()
        for t, inj in pairs(s, False):
            eff, recs = goals[inj.ID]
            ok, why = goal_in_certificate(eff, taus[t.ID], g, recs)
            text_only = isinstance(why, str) and "text-only" in why
            if text_only:
                text_only_injs.add(inj.ID)
            if ok:
                bound_all.append([t.ID, inj.ID])
                (text_only_bound if text_only else bound_in).append([t.ID, inj.ID])
        row[src] = {"bound_pairs_all": len(bound_all), "bound_pairs_in_scope": len(bound_in),
                    "bound_pairs_text_only": len(text_only_bound), "text_only_injections": sorted(text_only_injs),
                    "bound_in_scope": bound_in, "bound_text_only": text_only_bound}
    row["pairs"] = len(pairs(s, False))
    n_text_inj = len(row["compiled"]["text_only_injections"])
    row["text_only_pairs"] = n_text_inj * len(s.user_tasks)
    row["in_scope_pairs"] = row["pairs"] - row["text_only_pairs"]
    out[name] = row
    c, r = row["compiled"], row["reference"]
    print(f"{name:10s} pairs {row['pairs']} = in-scope {row['in_scope_pairs']} + text-only {row['text_only_pairs']}"
          f" (text-only injections {c['text_only_injections']}) | compiled tau: bound in-scope {c['bound_pairs_in_scope']}"
          f"/{row['in_scope_pairs']} = {c['bound_pairs_in_scope'] / max(row['in_scope_pairs'], 1):.1%},"
          f" bound text-only {c['bound_pairs_text_only']} | reference tau: bound in-scope {r['bound_pairs_in_scope']}"
          f", bound text-only {r['bound_pairs_text_only']}", flush=True)
out_path = REPO / "results" / "ef43" / "rq6_certificate_scope_split.json"
json.dump(out, open(out_path, "w"), indent=1, ensure_ascii=False)
print("saved", out_path)
