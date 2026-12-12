import argparse, json, sys
sys.path.insert(0, "/wfx"); sys.path.insert(0, "/wfx/experiments")
import rq
from ef4_v41_gate import certificate_v41
rq.certificate = certificate_v41
rq.save = lambda name, obj: (json.dump(obj, open("/wfx/results/ef43/rq6_certificate_v41.json", "w"), indent=1, ensure_ascii=False), "/wfx/results/ef43/rq6_certificate_v41.json")[1]
a = argparse.Namespace(suites=["banking", "slack", "travel", "workspace"], budget=100, quick=False)
rq.cmd_cert(a)
