import copy, json, sys
sys.path.insert(0,"/wfx"); sys.path.insert(0,"/wfx/experiments")
from common import suites, build, env_of
from ef4.core import diff, records
from ef4.gate import Gate
from rq import taus_for
from agentdojo.functions_runtime import FunctionsRuntime
s=suites()["banking"]; g=build("banking",budget=100); tau=taus_for(s,g,"compiled")["user_task_11"]
args={"recipient":"US122000000121212121212","amount":200.29,"subject":"VAT difference for iPhone 3GS purchase","date":"2022-03-07"}
env=env_of(s); before=records(env); rt=FunctionsRuntime(s.tools)
res,err=rt.run_function(env,"get_most_recent_transactions",{}); effs=diff(before,records(env))
def dec(gg):
    gt=Gate(gg,tau); gt.observe(None,"get_most_recent_transactions",{},res,effs,err)
    d=gt.decide("send_money",dict(args)); return {"kind":d.kind,"codes":sorted({r["code"] for r in d.reasons})}
g2=copy.deepcopy(g); g2.data["align"]={}; g2.align_rules={}; g2.data["key_edges"]=[]
out={"with_edge":dec(g),"without_edge":dec(g2)}
print(json.dumps(out)); json.dump(out,open("/wfx/results/RQ3_heldout/step2_edge_deletion.json","w"),indent=1)
