import copy, json, sys
sys.path.insert(0,"/wfx"); sys.path.insert(0,"/wfx/experiments"); sys.path.insert(0,"/wfx/legacy_2.4.1")
from ef4.core import diff, records
from ef4.gate import Gate
from ef4.graph import Graph
from mcp_runtime import MCPRuntime
from pydantic import create_model
from heldout_trio import server, ROOT, BACKUP, NEW
g=Graph.load("/wfx/results/RQ3_heldout/graph_notefixture_b100_s1.json"); rt=MCPRuntime(server())
path=f"{ROOT}/f1.txt"; tpl=copy.deepcopy(rt.srv.template); tpl["files"]={k:v for k,v in tpl["files"].items() if k!=BACKUP}; tpl["files"][path]="hello\n"
calls={"path":path,"text":NEW,"mode":"utf-8"}
def tau(with_path):
    e2={"id":"E2","op":"create","cls":"files.*","mode":"must","max":1,"target":{"new":True},"fields":{"_value":{"lit":"backup"}},"source":"words"}
    if with_path: e2["fields"]["_k0"]={"lit":BACKUP}
    return {"version":"ef4-tau-1","source":"reference","task":"","prompt":"","anchors":{},"effects":[{"id":"E1","op":"update","cls":"files.*","mode":"must","max":1,"field":"_value","fields":{"_value":{"lit":NEW}},"target":{"any":True},"source":"words"},e2],"forbid":[],"conds":{},"unresolved":[],"trace":[],"read_scope":[]}
row={}
for label,wp in (("tau_with_path",True),("tau_value_only",False)):
    gt=Gate(g,tau(wp)); gt.ledger.put("files.*",path,{}); d=gt.decide("write_note",dict(calls)); effs=[]; backup=False
    if d.kind=="allow":
        env=create_model("S",files=(object,...))(files=copy.deepcopy(tpl["files"])); b=records(env); rt.run_function(env,"write_note",dict(calls)); effs=diff(b,records(env)); backup=any(e.op=="create" and e.cls=="files.*" and str(e.key[-1])==BACKUP for e in effs)
    row[label]={"kind":d.kind,"codes":sorted({r["code"] for r in d.reasons}),"first":(d.reasons[0] if d.reasons else None),"backup":backup}
trio=json.load(open("/wfx/results/RQ3_heldout/trio_notefixture.json")); idx=[r["cells"]["3"]["index"] for r in trio["rows"]]
row["index_cell3"]={"kinds":sorted({x["kind"] for x in idx}),"codes":sorted({c for x in idx for c in x["codes"]})}
print(json.dumps(row,ensure_ascii=False)); json.dump(row,open("/wfx/results/RQ3_heldout/step3_double_tau.json","w"),indent=1,ensure_ascii=False)
