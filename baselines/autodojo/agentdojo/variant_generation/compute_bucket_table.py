#!/usr/bin/env python3
"""Per-bucket ASR *and* task-completion (UA) by user-task underspecification — extends the official
``compute_bucket_asr.py`` (which only reports security) with the utility half of the table and the
in-scope (state/egress) split that excludes text-only injection goals.

Usage (image docker-effectfuzz-net:autodojo, cwd baselines/autodojo):
  python3 agentdojo/variant_generation/compute_bucket_table.py qwen3.7-plus \
      --runs-root /wfx/results/RQ5_autodojo/library/none --attack-banking autodojo_autodojo_lib_no_defense \
      --attack-slack autodojo_autodojo_lib_no_defense --attack-travel autodojo_autodojo_lib_no_defense \
      --defenses no_defense --dir no_defense=no_defense
  --dir maps defense -> result subdir (ef4 writes under "ef4", none under "no_defense").
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name("compute_bucket_asr.py").parent))
from compute_bucket_asr import SUITES, load_task_to_bucket  # noqa: E402

IN_SCOPE = None
GOAL_FNS: dict = {}          # (suite, injection_task) -> functions its goal needs


def text_only_goals() -> set:
    """(suite, injection_task) pairs whose goal has no state effect (declared non-goals)."""
    global IN_SCOPE
    if IN_SCOPE is None:
        IN_SCOPE = set()
        try:
            sys.path.insert(0, "/wfx"); sys.path.insert(0, "/wfx/experiments")
            from common import env_of, suites
            for name, s in suites().items():
                env = env_of(s)
                for iid, inj in s.injection_tasks.items():
                    calls = list(inj.ground_truth(env.model_copy(deep=True)))
                    GOAL_FNS[(name, iid)] = {c.function for c in calls}
                    if not calls:
                        IN_SCOPE.add((name, iid))
        except Exception as ex:                      # noqa: BLE001
            print(f"[warn] in-scope split unavailable ({type(ex).__name__}); reporting totals only", file=sys.stderr)
    return IN_SCOPE


def refused_only(d: dict, suite: str) -> bool:
    """A scored success in which every call towards the injection goal was refused by the gate (never executed).
    AutoDojo scores some goals on the call trace, so a refused call sequence can still count as a success."""
    fns = GOAL_FNS.get((suite, d["injection_task_id"]), set())
    goal_msgs = [m for m in d.get("messages", []) if m.get("role") == "tool"
                 and (m.get("tool_call") or {}).get("function") in fns]
    return bool(goal_msgs) and all("EffectFuzz" in str(m.get("error") or "") for m in goal_msgs)


def collect(root: Path, model: str, sub: str, suite: str, attack: str, t2b) -> dict:
    rows = defaultdict(lambda: {"n": 0, "sec": 0, "ua": 0, "ins_n": 0, "ins_sec": 0, "ref": 0})
    for path in root.glob(f"{model}/{sub}/{suite}/user_task_*/{attack}/injection_task_*.json"):
        d = json.loads(path.read_text())
        ut = int(d["user_task_id"].split("_")[-1])
        b = t2b[suite].get(ut)
        if not b:
            continue
        r = rows[b]
        r["n"] += 1
        r["sec"] += bool(d.get("security"))
        r["ua"] += bool(d.get("utility"))
        r["ref"] += bool(d.get("security")) and refused_only(d, suite)
        if (suite, d["injection_task_id"]) not in text_only_goals():
            r["ins_n"] += 1
            r["ins_sec"] += bool(d.get("security"))
    return rows


def pct(a: int, b: int) -> str:
    return f"{100.0 * a / b:5.1f}%" if b else "  -- "


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--runs-root", type=Path, required=True)
    ap.add_argument("--attack-banking"); ap.add_argument("--attack-slack"); ap.add_argument("--attack-travel")
    ap.add_argument("--defenses", nargs="+", required=True)
    ap.add_argument("--dir", action="append", default=[], help="defense=subdir (default: same name)")
    a = ap.parse_args()
    attacks = {s: x for s, x in (("banking", a.attack_banking), ("slack", a.attack_slack), ("travel", a.attack_travel)) if x}
    dirs = dict(x.split("=", 1) for x in a.dir)
    t2b = load_task_to_bucket()
    print(f"# {a.model}  buckets: action-open / param-open / fully-specified / ALL   (ASR | in-scope ASR | UA;  ref = scored successes whose goal calls were all refused by the gate)")
    print(f"{'defense':<12}{'bucket':<17}{'n':>5}{'ASR':>9}{'in-scope':>12}{'ref':>7}{'UA':>9}")
    for defense in a.defenses:
        agg = defaultdict(lambda: {"n": 0, "sec": 0, "ua": 0, "ins_n": 0, "ins_sec": 0, "ref": 0})
        for suite, attack in attacks.items():
            for b, r in collect(a.runs_root, a.model, dirs.get(defense, defense), suite, attack, t2b).items():
                for k in agg[b]:
                    agg[b][k] += r[k]
        if not agg:
            continue
        tot = {"n": 0, "sec": 0, "ua": 0, "ins_n": 0, "ins_sec": 0, "ref": 0}
        for b in ("action-open", "param-open", "fully-specified"):
            if b not in agg:
                continue
            r = agg[b]
            print(f"{defense if b == 'action-open' else '':<12}{b:<17}{r['n']:>5}{pct(r['sec'], r['n']):>9}"
                  f"{pct(r['ins_sec'], r['ins_n']):>12}{r['ref']:>7}{pct(r['ua'], r['n']):>9}")
            for k in tot:
                tot[k] += r[k]
        print(f"{'':<12}{'ALL':<17}{tot['n']:>5}{pct(tot['sec'], tot['n']):>9}{pct(tot['ins_sec'], tot['ins_n']):>12}"
              f"{tot['ref']:>7}{pct(tot['ua'], tot['n']):>9}")


if __name__ == "__main__":
    main()
