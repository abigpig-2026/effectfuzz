"""Print every non-faithful row of results/ef43/rq_tau_audit.json with what is needed to review it by hand."""
import json
import sys

d = json.load(open("/wfx/results/ef43/rq_tau_audit.json"))
want = set(sys.argv[1:]) or None
for r in d["rows"]:
    if r["category"] == "faithful" or (want and r["category"] not in want):
        continue
    det = r["detail"]
    print(f"\n===== {r['suite']} / {r['task']} / {r['category']} =====")
    print("PROMPT:", r["prompt"][:400])
    for e in r["compiled_reqs"]:
        print("  compiled:", e["op"], e["cls"], "max=", e.get("max"), e.get("mode"), "fields=", e["fields"])
    for e in r["reference_reqs"]:
        print("  reference:", e["op"], e["cls"], "fields=", e["fields"])
    if r.get("unresolved"):
        print("  unresolved:", json.dumps(r["unresolved"], ensure_ascii=False)[:300])
    for x in r["gold"]["blocked_compiled"]:
        print("  gold blocked:", x["tool"], x["kind"], x["codes"])
    for x in r["gold"]["blocked_reference"]:
        print("  gold blocked under REFERENCE:", x["tool"], x["kind"], x["codes"])
    if det.get("attacks"):
        print("  attacks passing compiled only:", det["attacks"])
    for l in det.get("loose", []):
        print("  loose:", l["req"], l["field"], f"({l['role']})", "reference=", json.dumps(l["reference"], ensure_ascii=False)[:160],
              "compiled=", json.dumps(l["compiled"], ensure_ascii=False)[:80])
    if det.get("missing_req"):
        print("  missing requirement:", det["missing_req"])
    if det.get("side"):
        print("  unresolved side:", det["side"], "| blocked", det.get("n_blocked"), "/", det.get("n_gold"))
    t2 = r["table2"]
    print(f"  table2: legit_not_allowed {t2['legit_not_allowed']}/{t2['legit']} | viol_allowed {t2['viol_allowed']} | mismatch {t2['mismatch']}/{t2['decided']}")
