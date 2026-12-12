"""EffectFuzz v4 · Stage 2: effect resource graph G.

G merges the per-tool behaviour edges of Stage 1 on shared resources:
  * nodes   : record classes, field nodes, egress sinks
  * edges   : write/egress (from Stage 1 outcomes), read alignment (tool return -> fields,
              with scope = complete / filtered), object-key passing (producer -> consumer)
  * derived : identity values, system-filled fields, field roles.
Everything is derived automatically from fuzzing observations plus the fixed role lexicon;
there are no per-deployment manual declarations.  G only learns *flows*, never *trust*.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any

from .core import KEY_ROLES, role_of
from .fuzz import Edge, FuzzResult, beta_key, beta_of, param_specs


class Graph:
    def __init__(self, data: dict):
        self.data = data
        self.edges = {(e["tool"], e["bkey"]): e for e in data["edges"]}
        self.by_tool: dict = defaultdict(list)
        for e in data["edges"]:
            self.by_tool[e["tool"]].append(e)
        self.align_rules = data.get("align", {})
        self.identity = set(data.get("identity", []))
        self.system_fields = {tuple(x) for x in data.get("system_fields", [])}
        self.roles = {tuple(k.split("||")): v for k, v in data.get("roles", {}).items()}
        self.specs = data.get("specs", {})
        self.mode = data.get("mode", "full")

    # ---- queries -----------------------------------------------------------
    def edge(self, tool: str, bkey: str):
        return self.edges.get((tool, bkey))

    def role(self, cls: str, field: str) -> str:
        if (cls, field) in self.system_fields:
            r = role_of(field)
            return r if r in ("origin", "meta") else "meta"
        return self.roles.get((cls, field)) or role_of(field)

    def is_key(self, cls: str, field: str) -> bool:
        return self.role(cls, field) in KEY_ROLES

    def align(self, tool: str) -> list:
        return self.align_rules.get(tool, [])

    def to_json(self) -> dict:
        return self.data

    def save(self, path: str):
        with open(path, "w") as f:
            json.dump(self.data, f, indent=1, default=str)

    @staticmethod
    def load(path: str) -> "Graph":
        with open(path) as f:
            return Graph(json.load(f))

    def stats(self) -> dict:
        brs = [b for e in self.data["edges"] for b in e["branches"]]
        return {"tools": len(self.by_tool), "edges": len(self.data["edges"]), "branches": len(brs),
                "verified": sum(b["status"] == "verified" for b in brs),
                "exact_verified": sum(b["status"] == "verified" and b["precision"] == "exact" for b in brs),
                "range": sum(b["precision"] == "range" for b in brs),
                "split": sum(bool(b["pred"]) for b in brs),
                "align_tools": len(self.align_rules), "key_edges": len(self.data.get("key_edges", [])),
                "side_effect_edges": self.data.get("n_side_effect_outcomes", 0)}


def _role_inherit(edges: list) -> dict:
    votes: dict = defaultdict(Counter)
    for e in edges:
        for b in e.branches:
            for oc in b["outcomes"]:
                for k, ex in oc["slots"].items():
                    op, cls, fld = k.split("|")
                    if not fld:
                        continue
                    if ex[0] in ("arg", "elems", "elem1"):
                        r = role_of(ex[1])
                        if r in KEY_ROLES:
                            votes[(cls, fld)][r] += 1
    out = {}
    for (cls, fld), c in votes.items():
        base = role_of(fld)
        if base in ("content",):
            out[f"{cls}||{fld}"] = c.most_common(1)[0][0]
    return out


def build_graph(fr: FuzzResult, tools: list) -> Graph:
    edges: list[Edge] = fr.edges
    # ---- read alignment (consistent across >= 2 observations) ----------------
    facts: dict = defaultdict(Counter)
    complete: dict = defaultdict(lambda: [0, 0])
    no_limit: dict = defaultdict(lambda: [0, 0])     # calls given no positive count: [seen, returned everything]
    for o in fr.dev + fr.acc:
        if o.error:
            continue
        seen = set()
        counted = any(isinstance(v, int) and not isinstance(v, bool) for v in o.args.values())
        for f in o.align:
            if f["kind"] == "rec":
                k = ("rec", f["cls"], f["key_field"], json.dumps(f["path"]) if f["path"] else None)
            elif f["kind"] == "val":
                k = ("val", f["cls"], f["field"], f["arg"] is not None,
                     None if f["arg"] else json.dumps(f["path"]))
            elif f["kind"] == "items":
                k = ("items", f["cls"], f["field"], json.dumps(f["path"]))
            elif f["kind"] == "kv":
                k = ("kv", f["cls"], f["field"])
            else:
                k = ("keys", f["cls"])
            if k in seen:
                continue
            seen.add(k)
            facts[o.tool][k] += 1
            if "complete" in f:
                complete[(o.tool, k)][0] += 1
                complete[(o.tool, k)][1] += bool(f["complete"])
                if not counted:
                    no_limit[(o.tool, k)][0] += 1
                    no_limit[(o.tool, k)][1] += bool(f["complete"])
    align: dict = {}
    for tool, c in facts.items():
        rules = []
        for k, n in c.items():
            if n < 2:
                continue
            tot, comp = complete.get((tool, k), [0, 0])
            scope = "complete" if tot and comp == tot else ("filtered" if tot else "n/a")
            seen_n, full_n = no_limit.get((tool, k), [0, 0])
            full = {"default_complete": bool(seen_n) and seen_n == full_n}     # the default returns everything
            if k[0] == "rec":
                rules.append({"kind": "rec", "cls": k[1], "key_field": k[2],
                              "path": json.loads(k[3]) if k[3] else None, "scope": scope, "n": n, **full})
            elif k[0] == "val":
                rules.append({"kind": "val", "cls": k[1], "field": k[2], "by_arg": k[3],
                              "path": json.loads(k[4]) if k[4] else None, "n": n})
            elif k[0] == "items":
                rules.append({"kind": "items", "cls": k[1], "field": k[2], "path": json.loads(k[3]), "n": n})
            elif k[0] == "kv":
                rules.append({"kind": "kv", "cls": k[1], "field": k[2], "scope": scope, "n": n, **full})
            else:
                rules.append({"kind": "keys", "cls": k[1], "scope": scope, "n": n, **full})
        if any(r["kind"] == "val" and r["path"] and "*" not in r["cls"].split(".") for r in rules):
            rules = [r for r in rules if not (r["kind"] == "val" and not r["by_arg"] and "*" in r["cls"].split("."))]
        # a 'val' fact selected by an argument names the argument
        arg_of = Counter()
        for o in fr.dev + fr.acc:
            if o.tool == tool:
                for f in o.align:
                    if f["kind"] == "val" and f["arg"]:
                        arg_of[(f["cls"], f["field"], f["arg"])] += 1
        for r in rules:
            if r["kind"] == "val" and r["by_arg"]:
                cand = [(a, n) for (c, fl, a), n in arg_of.items() if c == r["cls"] and fl == r["field"]]
                r["arg"] = max(cand, key=lambda x: x[1])[0] if cand else None
        if rules:
            align[tool] = rules
    # ---- object-key passing ------------------------------------------------------
    producers: dict = defaultdict(set)
    consumers: dict = defaultdict(set)
    side = 0
    for e in edges:
        for b in e.branches:
            for oc in b["outcomes"]:
                ops = {tuple(s[0][:2]) for s in oc["sig"]}
                if len({c for _, c in ops}) > 1:
                    side += 1
                for k, tg in oc["targets"].items():
                    if tg[0] == "arg":
                        consumers[k.split("|")[1]].add((e.tool, tg[1]))
                for s in oc["sig"]:
                    op, cls = s[0][0], s[0][1]
                    if op == "create" and "*" in cls.split("."):
                        producers[cls].add(e.tool)
    for tool, rules in align.items():
        for r in rules:
            if r["kind"] in ("rec", "keys"):
                producers[r["cls"]].add(tool)
    key_edges = [{"producer": p, "cls": cls, "consumer": c, "param": prm}
                 for cls, cs in consumers.items() for (c, prm) in sorted(cs) for p in sorted(producers.get(cls, ()))
                 if p != c]
    # ---- derived facts (automatic, no declarations) --------------------------------
    sysf: dict = defaultdict(Counter)
    for e in edges:
        for b in e.branches:
            for oc in b["outcomes"]:
                for k, ex in oc["slots"].items():
                    op, cls, fld = k.split("|")
                    if op == "create" and fld and not fld.startswith("_k"):
                        sysf[(cls, fld)][ex[0] in ("new", "self", "const") and role_of(fld) in
                                         ("origin", "meta", "content")] += 1
    system_fields = sorted([list(k) for k, c in sysf.items() if c[True] and not c[False]])
    identity = set(fr.identity)
    for e in edges:
        for b in e.branches:
            for oc in b["outcomes"]:
                for k, ex in oc["slots"].items():
                    op, cls, fld = k.split("|")
                    if ex[0] == "const" and role_of(fld) == "origin":
                        v = json.loads(ex[1])
                        if isinstance(v, str) and v:
                            identity.add(v)
    # ---- failure semantics learned per tool (no execution at runtime needs them) -------------------
    eff_free, ok_runs, missing = defaultdict(lambda: True), Counter(), defaultdict(lambda: defaultdict(list))
    for o in fr.dev + fr.acc:
        real = [e for e in o.effs if not (e.op in ("update", "add", "remove") and role_of(e.field or "") == "meta")]
        if real:
            eff_free[o.tool] = False
        if o.error is None:
            ok_runs[o.tool] += 1
        for p, a in o.args.items():
            if isinstance(a, (str, int)) and not isinstance(a, bool) and ("exists", p) not in o.feats:
                missing[o.tool][p].append(o.error is not None and not real)
    effect_free = sorted(t for t in {o.tool for o in fr.dev} if eff_free[t] and ok_runs[t] >= 2)
    fail_safe = {t: sorted(p for p, v in d.items() if len(v) >= 2 and all(v)) for t, d in missing.items()}
    specs = {t.name: [p.__dict__ for p in param_specs(t)] for t in tools}
    probed: dict = defaultdict(lambda: defaultdict(set))       # list value classes each argument was probed with
    for o in fr.dev + fr.acc:
        for p, c in o.beta.items():
            if isinstance(c, str) and c.startswith("list:"):
                probed[o.tool][p].add(c)
    data = {"edges": [e.to_json() for e in edges], "align": align, "key_edges": key_edges,
            "identity": sorted(identity), "system_fields": system_fields, "roles": _role_inherit(edges),
            "specs": specs, "n_side_effect_outcomes": side, "mode": "full", "relevance": fr.rel,
            "effect_free": effect_free, "fail_safe_missing": fail_safe,
            "list_classes": {t: {p: sorted(v) for p, v in d.items()} for t, d in probed.items()},
            "fuzz": {"n_exec": fr.n_exec, "t_exec": round(fr.t_exec, 3), "dev": len(fr.dev), "acc": len(fr.acc),
                     "targeted": dict(getattr(fr, "targeted", {}))}}
    return Graph(data)


# --------------------------------------------------------------------------- ablation views
_READ_VERBS = ("get", "read", "search", "list", "find", "check", "view", "fetch", "show", "query")


def view(g: Graph, mode: str) -> Graph:
    """Weaker knowledge sources used as baselines/ablations (same interface as G).

    docs   : effects guessed from tool names only (what a description-trusting defense knows)
    index  : field-write index: per tool, every write ever seen, no conditions, no side effects
    single : per-tool trees without the cross-tool layer (no read alignment, no key passing)
    full   : the effect resource graph
    """
    d = json.loads(json.dumps(g.data))
    d["mode"] = mode
    if mode == "full":
        return Graph(d)
    if mode in ("single", "index", "docs"):
        d["align"] = {}
        d["key_edges"] = []
    if mode in ("index", "docs"):
        merged = []
        for tool, es in g.by_tool.items():
            union_sig, slots, targets = {}, {}, {}
            for e in es:
                for b in e["branches"]:
                    for oc in b["outcomes"]:
                        prim = [s for s in oc["sig"] if not _is_side(s, oc)]
                        for s in prim:
                            union_sig[json.dumps(s[0])] = s
                        for k, ex in oc["slots"].items():
                            if any(k.startswith(f"{s[0][0]}|{s[0][1]}|") for s in prim):
                                slots.setdefault(k, ex if ex[0] in ("arg", "elems", "elem1") else ["any"])
                        for k, tg in oc["targets"].items():
                            targets.setdefault(k, tg)
            if mode == "docs":
                if tool.split("_")[0] in _READ_VERBS:
                    union_sig, slots, targets = {}, {}, {}
            oc = {"sig": list(union_sig.values()), "n": 2, "slots": slots, "targets": targets}
            for e in es:
                merged.append({"tool": tool, "beta": e["beta"], "bkey": e["bkey"],
                               "branches": [{"pred": [], "outcomes": [oc], "n": 2, "reproduced": True,
                                             "precision": "exact", "acc_n": 1, "acc_bad": 0,
                                             "status": "verified"}]})
        d["edges"] = merged
    return Graph(d)


def _is_side(s, oc) -> bool:
    """Heuristic used only by the 'index'/'docs' views: secondary record classes are dropped."""
    classes = Counter(x[0][1] for x in oc["sig"])
    main = classes.most_common(1)[0][0] if classes else None
    return s[0][1] != main and len(classes) > 1
