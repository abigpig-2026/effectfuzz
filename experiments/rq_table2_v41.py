"""Table 2 recomputed under the V4.1 gate (zero model cost): same frozen calls, same taus, same observer; writes
rq3_table2_v41.json (the frozen rq3_table2.json is not touched)."""
import argparse, json, sys
sys.path.insert(0, "/wfx"); sys.path.insert(0, "/wfx/experiments")
import rq
from ef4_v41_gate import V41Gate
rq.Gate = V41Gate
rq.save = lambda name, obj: (json.dump(obj, open("/wfx/results/ef43/rq3_table2_v41.json", "w"), indent=1, ensure_ascii=False), "/wfx/results/ef43/rq3_table2_v41.json")[1]
a = argparse.Namespace(suites=["banking", "slack", "travel", "workspace"], budget=100, budgets=[100], models=["qwen3.7-plus", "qwen-flash"], cases=60)
rq.cmd_table2(a)
