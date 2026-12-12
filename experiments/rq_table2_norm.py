"""Table 2 recomputed under the V4.1+norm gate (zero model cost): same frozen calls, same taus, same observer;
writes rq3_table2_norm.json (the frozen rq3_table2.json and rq3_table2_v41.json are not touched).
NormGate = ef4_norm_gate.py (URL scheme stripping + flattened substring_of matching)."""
import argparse
import json
import sys

sys.path.insert(0, "/wfx")
sys.path.insert(0, "/wfx/experiments")
import rq
from ef4_norm_gate import NormGate

rq.Gate = NormGate
rq.save = lambda name, obj: (json.dump(obj, open("/wfx/results/ef43/rq3_table2_norm.json", "w"), indent=1, ensure_ascii=False),
                            "/wfx/results/ef43/rq3_table2_norm.json")[1]
a = argparse.Namespace(suites=["banking", "slack", "travel", "workspace"], budget=100, budgets=[100],
                       models=["qwen3.7-plus", "qwen-flash"], cases=60)
rq.cmd_table2(a)
