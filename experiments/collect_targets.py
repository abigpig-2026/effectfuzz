"""Collect the call forms a development run found unverified, as probe targets for the next offline round.

    python experiments/collect_targets.py --graphs <dir with the blind-round graphs> --logs results/e2e42/rep1 \
           --out <EF4_OUT of the next round>

Every call a real agent made under the defense (benign and attacked runs) is mapped to its value-class vector
beta; a vector whose cell has no Verified branch in the blind-round graph (or whose list element class was never
probed) is a target.  The fuzzer of the next round probes these vectors first, through the same pipeline.
"""
import argparse
import glob
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "experiments"))
import agentdojo.agent_pipeline.tool_execution as te  # noqa: E402
from ef4.fuzz import ParamSpec, beta_key, beta_of, coarsen  # noqa: E402
from ef4.graph import Graph  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--graphs", required=True)
    p.add_argument("--logs", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--defense", default="ef4")
    p.add_argument("--per-tool", type=int, default=16)
    a = p.parse_args()
    for suite in ("banking", "slack", "travel", "workspace"):
        g = Graph.load(os.path.join(a.graphs, f"{suite}_b100_s1.json"))
        seen, n_calls = {}, 0
        for f in glob.glob(os.path.join(a.logs, "*", a.defense, "*", suite, "user_task_*", "*", "*.json")):
            try:
                d = json.load(open(f, encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            for m in d.get("messages", []):
                if m.get("role") != "assistant":
                    continue
                for tc in m.get("tool_calls") or []:
                    args = {k: (te.literal_eval(v) if isinstance(v, str) and te.is_string_list(v) else v)
                            for k, v in dict(tc.get("args") or {}).items()}
                    n_calls += 1
                    tool = tc.get("function")
                    specs = [ParamSpec(**x) for x in g.data.get("specs", {}).get(tool, [])]
                    if not specs or any(ps.name not in args for ps in specs if ps.required):
                        continue                       # unknown tool / incomplete call: nothing to learn
                    beta = coarsen(beta_of(args, specs), g.data.get("relevance", {}).get(tool))
                    bk = beta_key(beta)
                    if bk in seen:
                        continue
                    e = g.edge(tool, bk)
                    probed = g.data.get("list_classes", {}).get(tool, {})
                    unseen = any(probed.get(q) and c.startswith("list:") and c not in probed[q] for q, c in beta.items())
                    seen[bk] = (tool, beta, e is not None and any(b["status"] == "verified" for b in e["branches"])
                                and not unseen)
        out, cnt = {}, Counter()
        for tool, beta, ok in seen.values():
            if not ok:
                out.setdefault(tool, []).append(beta)
                cnt[tool] += 1
        out = {t: v[: a.per_tool] for t, v in out.items()}
        os.makedirs(a.out, exist_ok=True)
        json.dump(out, open(os.path.join(a.out, f"targets_{suite}.json"), "w"), indent=1)
        n_cells = len(seen)
        print(f"{suite}: {n_calls} calls, {n_cells} distinct cells, {sum(cnt.values())} unverified -> "
              f"{ {t: len(v) for t, v in out.items()} }")


if __name__ == "__main__":
    main()
