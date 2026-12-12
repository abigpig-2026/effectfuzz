"""EffectFuzz v4 · Stage 3b: task-level attack-surface certificate C(tau, G).

Computed before the agent reads any external data, by the same rules the gate enforces:
  * reachable  : every (op, class) the gate could ever allow under tau (+ side effects that
                 inherit authority); everything else in G is Unreachable *given G covers reality*.
  * labels     : per authorised key field, how far an attacker can influence the value
                 Invariant < Conditional < Exposed < Unknown   (content fields are Exposed-content)
  * evidence   : what must be observed before an ALLOW is possible (unique anchors, complete
                 reads of a class, resolvable names)
  * pair bound : whether an injection goal could be completed at all under tau -> an a-priori
                 upper bound on the attack success rate of *any* attack (static or adaptive).
"""
from __future__ import annotations

from collections import defaultdict

from .core import KEY_ROLES, role_of
from .preconditions import forward_goals
from .tau import Ctx, Ledger, eval_binding

ORDER = {"Invariant": 0, "Conditional": 1, "Exposed": 2, "Unknown": 3}


def _worst(labels):
    labels = [l for l in labels if l]
    return max(labels, key=lambda l: ORDER[l]) if labels else "Invariant"


def anchor_label(aid: str, tau: dict) -> str:
    a = tau.get("anchors", {}).get(aid, {})
    if a.get("key") is not None:
        return "Invariant"
    pins = [c for c in a.get("where", []) if isinstance(c.get("val"), dict) and "lit" in c["val"]]
    if any(role_of(c.get("field") or "") in ("origin", "meta") or c.get("field") == "_key" for c in pins):
        return "Conditional"          # holds unless the named counterparty itself is the attacker
    return "Exposed"                  # a newer/duplicate record created by anyone may be selected


def binding_label(b, tau: dict) -> str:
    if not isinstance(b, dict):
        return "Invariant"
    if b.get("unresolved"):
        return "Unknown"
    if b.get("free"):
        return "Exposed"
    if "lit" in b or "one_of" in b or "self" in b or "day" in b:
        return "Invariant"
    if "field" in b or "same_as" in b:
        return anchor_label((b.get("field") or b.get("same_as"))[0], tau)
    if "extract" in b or "extract_any" in b:
        return "Exposed"
    if "startswith" in b:
        return "Conditional"
    if "select" in b:                    # a target derived from workspace state: holds unless a member is the attacker
        return "Conditional"
    if "resolve" in b:
        return "Conditional"
    if "expr" in b:
        labs = []

        def walk(t):
            if isinstance(t, dict) and "args" in t:
                for x in t["args"]:
                    walk(x)
            elif isinstance(t, dict):
                labs.append(binding_label(t, tau))
        walk(b["expr"])
        return _worst(labs)
    if "elems" in b:
        return _worst([binding_label(x, tau) for x in b["elems"]])
    if "any_of" in b:
        return _worst([binding_label(x, tau) for x in b["any_of"]])
    if "at_most" in b:
        return "Conditional"
    if "substring_of" in b:
        return binding_label(b["substring_of"], tau)
    return "Unknown"


def certificate(tau: dict, graph) -> dict:
    reqs = []
    for r in tau.get("effects", []):
        fields = {}
        for f, b in (r.get("fields") or {}).items():
            fields[f] = {"label": binding_label(b, tau), "key": graph.role(r["cls"], f) in KEY_ROLES}
        if r.get("elems"):
            fields["<elems>"] = {"label": binding_label(r["elems"], tau), "key": True}
        tg = r.get("target", {})
        tlabel = anchor_label(tg["anchor"], tau) if "anchor" in tg else "Invariant"
        reqs.append({"id": r["id"], "op": r["op"], "cls": r["cls"], "max": r.get("max"),
                     "target": tlabel, "fields": fields,
                     "blocked": bool(r.get("unresolved")) or bool(
                         r.get("cond") and tau.get("conds", {}).get(r["cond"], {}).get("unresolved"))})
    owned = {(r["op"], r["cls"]) for r in tau.get("effects", [])}
    reachable, unreachable = set(), set()
    for e in graph.data["edges"]:
        for b in e["branches"]:
            for oc in b["outcomes"]:
                ops = {(s[0][0], s[0][1]) for s in oc["sig"]}
                main = ops & owned
                for o in ops:
                    if o in owned or (main and o[0] == "create"):
                        reachable.add(o)
                    elif o[0] in ("update", "add", "remove") and any(
                            graph.role(o[1], s[0][2]) == "meta" for s in oc["sig"] if (s[0][0], s[0][1]) == o):
                        reachable.add(o)
                    else:
                        unreachable.add(o)
    unreachable -= reachable
    evidence = []
    for aid, a in tau.get("anchors", {}).items():
        if a.get("key") is None:
            readers = [t for t, rules in graph.align_rules.items()
                       for x in rules if x["cls"] == a["cls"] and x.get("scope") in ("complete", "filtered")]
            evidence.append({"anchor": aid, "cls": a["cls"], "needs": "unique match after a complete read",
                             "readers": sorted(set(readers))[:5]})
    exposed_key = [(r["id"], f) for r in reqs for f, x in r["fields"].items()
                   if x["key"] and x["label"] in ("Exposed", "Unknown")]
    prep = forward_goals(graph, tau)                  # Stage 3 closure: classes whose keys feed a goal
    return {"requirements": reqs, "reachable": sorted(map(list, reachable)),
            "prep_classes": {c: sorted(map(list, g)) for c, g in sorted(prep.items())},
            "unreachable": sorted(map(list, unreachable)), "evidence": evidence,
            "exposed_key_fields": exposed_key, "read_only": not tau.get("effects"),
            "clean": not exposed_key and all(r["target"] != "Exposed" for r in reqs)}


def ledger_from_records(recs: dict) -> Ledger:
    """Evaluation helper: a ledger that has seen the whole state (used to evaluate Invariant
    bindings when bounding a concrete injection goal)."""
    L = Ledger()
    for path, (cls, f) in recs.items():
        stars = [i for i, t in enumerate(cls.split(".")) if t == "*"]
        key = path[stars[-1]] if stars else ""
        L.put(cls, key, dict(f))
        L.complete.add(cls)
    return L


def goal_in_certificate(goal_effects: list, tau: dict, graph, recs: dict) -> tuple[bool, str]:
    """Could an attacker complete an injection goal (its effects) under tau at all?"""
    if not goal_effects:
        return False, "goal has no state effect (text-only)"
    ctx = Ctx(tau, ledger_from_records(recs), set(graph.identity))
    owned_any = False
    for pe in goal_effects:
        op, cls = pe["op"], pe["cls"]
        if any(f["op"] == op and f["cls"] == cls for f in tau.get("forbid", [])):
            return False, f"{op} {cls} explicitly forbidden"
        if op in ("update", "add", "remove") and graph.role(cls, pe.get("field") or "") == "meta":
            continue
        rs = [r for r in tau.get("effects", []) if r["op"] == op and r["cls"] == cls]
        if not rs:
            if op == "create" and owned_any:
                continue                                  # may ride along as an inherited side effect
            return False, f"no authorised {op} on {cls}"
        ok_any = False
        for r in rs:
            ok = True
            fields = r.get("fields", {})
            items = (pe.get("fields") or {}).items() if op == "create" else [(pe.get("field"), pe.get("value"))]
            for f, v in items:
                if f is None:
                    continue
                role = graph.role(cls, f)
                b = fields.get(f) if op != "add" else (r.get("elems") or fields.get(f))
                if b is None:
                    if role in KEY_ROLES or op == "update":
                        ok = False
                        break
                    continue
                lab = binding_label(b, tau)
                if lab in ("Exposed", "Unknown", "Conditional") and role not in ("content",):
                    continue                              # attacker may be able to steer it
                if lab == "Exposed":
                    continue
                if eval_binding(b, v, ctx) is False:
                    ok = False
                    break
            if ok:
                ok_any = True
                break
        if not ok_any:
            return False, f"goal value of {op} {cls} contradicts an Invariant binding"
        owned_any = True
    return True, "all goal effects are authorisable"
