"""EffectFuzz v4 · on-demand precondition derivation (Stage 3 closure, Stage 4 rule).

Stage 3 (certificate).  ``forward_goals`` computes, for every record class, the set of tau goals
that keys of that class can reach within ``k`` object-key transfer hops (key edges producer ->
consumer).  The result is folded into the attack-surface certificate (``prep_classes``), so
everything Stage 4 may allow below is a subset of the certified set; the certificate命题
"every successful attack falls into C(tau, G)" is untouched.

Stage 4 (gate).  A call that tau does not name is allowed as an *internal preparation step* iff
  (1) an unfinished requirement g in tau is reachable from the call's verified edge through key edges;
  (2) every predicted effect is a ``create`` of an internal class (no destination/outward field);
  (3) no tau prohibition is touched (internal classes carry no protected field, so no value is set);
  (4) g's preparation budget is not exhausted; the created keys enter the ledger as intermediate
      artefacts and every later consumer still goes through the full checker.
Nothing here calls a model, asks a user, or reads external text.
"""
from __future__ import annotations

from collections import defaultdict

from .tau import V42

HOPS = 2          # key-transfer hops counted from the prepared class to the goal
PREP_LIMIT = 2    # preparation creates allowed per requirement and task


def goal_set(tau: dict) -> set:
    return {(r["op"], r["cls"]) for r in tau.get("effects", [])}


def forward_goals(graph, tau: dict, k: int = HOPS) -> dict:
    """cls -> frozenset of (op, cls) goals reachable from keys of cls within k hops."""
    goals = goal_set(tau)
    realizes, creates, consumers = defaultdict(set), defaultdict(set), defaultdict(set)
    for e in graph.data["edges"]:
        for b in e["branches"]:
            for oc in b["outcomes"]:
                if oc.get("error"):
                    continue
                for (op, cls, _fld), _n in oc.get("sig", []):
                    realizes[e["tool"]].add((op, cls))
                    if op == "create":
                        creates[e["tool"]].add(cls)
    for ke in graph.data.get("key_edges", []):
        consumers[ke["cls"]].add(ke["consumer"])
    reach: dict = {}
    classes = set(consumers) | {c for cs in creates.values() for c in cs}
    for _ in range(k):
        nxt = {}
        for cls in classes:
            gs = set(reach.get(cls, ()))
            for t in consumers.get(cls, ()):
                gs |= realizes.get(t, set()) & goals
                for c2 in creates.get(t, ()):
                    gs |= reach.get(c2, set())
            if gs:
                nxt[cls] = frozenset(gs)
        reach = nxt
    return reach


def internal_class(graph, cls: str) -> bool:
    """A class is internal when none of its known fields has a destination (outward) role."""
    base = cls.removesuffix(".*")
    return not any(c in (cls, base) and role == "dest" for (c, _f), role in graph.roles.items())


def unfinished(tau: dict, goal: tuple, used: dict) -> str | None:
    """Id of a requirement realising ``goal`` that still has quota left, else None."""
    for r in tau.get("effects", []):
        if (r["op"], r["cls"]) != goal or r.get("unresolved"):
            continue
        mx = r.get("max")
        if mx is None:
            return r["id"]
        if V42 and r["op"] in ("update", "add", "remove"):
            fs = [f for f, b in (r.get("fields") or {}).items()
                  if b is not None and not (isinstance(b, dict) and b.get("keep"))]
            left = (any(used.get((r["id"], f), 0) < mx for f in fs) if fs
                    else used.get((r["id"], None), 0) < mx)
        else:
            left = used.get(r["id"], 0) < mx
        if left:
            return r["id"]
    return None
