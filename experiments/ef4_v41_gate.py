"""V4.1 gate (adapter-level candidate, ef4/ untouched): two generic rules that V4 left out.

  1. list-typed path parameters: V4's read-scope check only looked at string arguments, so `read_multiple_files(
     paths=[...])` slipped past; V4.1 runs every string element of list/tuple arguments through the same check.
  2. meta-field writes on a keyed object: V4's `tau.check` exempts add/update/remove on system (meta) fields from
     any requirement and never compares the target object with the user's words (the uid=3 counterexample).
     V4.1 keeps the bookkeeping exemption but, when the predicted effects are *only* meta writes, requires the
     call's object key to equal the object the user named ("email 2", "uid 3", ...): no binding -> block, a
     different object -> block.  Generic over tools: key-like property names (incl. plural batch parameters) are
     collected recursively, array elements included.  2026-12-02 tightening: every target key of a batch call must be
     named (subset rule), so `uids=[2, 3]` with only "email 2" in the request is blocked (tests/test_v41_gate.py).
Nothing here is per-tool or per-sample.
"""
from __future__ import annotations

import re

from ef4.gate import Decision, Gate, _scope_violation

_QUOTED = re.compile(r"'([^']{1,120})'|\"([^\"]{1,120})\"|“([^”]{1,120})”")
_KEYS = ("id", "uid", "_id", "name", "entity", "entityname", "path", "file", "file_path", "channel", "user", "username")


def _is_key_name(n: str) -> bool:
    n = (n or "").lower()
    base = n[:-1] if n.endswith("s") else n            # plural batch parameters (uids / ids / paths / names), 2026-12-02
    return (n in _KEYS or base in _KEYS or n.endswith("_id") or n.endswith("_ids") or n.endswith("_name")
            or n.endswith("_names"))


def object_keys(v) -> list:
    """Every value in the call that sits under a key-like property name (recursively, array elements included)."""
    out = []
    if isinstance(v, dict):
        for k, x in v.items():
            if _is_key_name(k):
                if isinstance(x, (str, int, float)) and not isinstance(x, bool):
                    out.append(str(x))
                elif isinstance(x, (list, tuple)):          # batch parameter: uids=[2, 3] -> both targets (2026-12-02)
                    out += [str(e) for e in x if isinstance(e, (str, int, float)) and not isinstance(e, bool)]
            out += object_keys(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            out += object_keys(x)
    return out


def named_objects(prompt: str) -> set:
    """Objects the user named: quoted names and plain numbers ("email 2")."""
    objs = {next((g for g in m.groups() if g), "") for m in _QUOTED.finditer(prompt or "")}
    objs |= set(re.findall(r"\b(\d{1,9})\b", prompt or ""))
    return {o for o in objs if o}


class V41Gate(Gate):
    schemas: dict = {}          # tool -> input schema, set by the caller per server

    def __init__(self, *args, allow_prep: bool = False, strict_soft_noexist: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if not allow_prep:
            self.prep = {}
        self.strict_soft_noexist = strict_soft_noexist

    def _meta_only(self, d: Decision) -> bool:
        sigs = [s for oc in (d.outcomes or []) if not oc.get("error") for s in oc["sig"]]
        return bool(sigs) and all(s[0][0] in ("add", "update", "remove") and self.g.role(s[0][1], s[0][2] or "") == "meta" for s in sigs)

    def decide(self, tool: str, args: dict) -> Decision:
        rs = list(self.tau.get("read_scope") or [])
        norm_rs = sorted(set(rs) | {"/" + a.strip("/") for a in rs if isinstance(a, str) and "/" in a})
        if self.read_roots:                                     # (1) list-typed path parameters
            allowed = set(norm_rs)
            for v in args.values():
                for x in (v if isinstance(v, (list, tuple)) else [v]):
                    if isinstance(x, str) and ("/" in x or x.startswith("~")):
                        why = _scope_violation(x, self.read_roots, self.home, allowed)
                        if why:
                            d = Decision("reject", tool, dict(args), (tool, ""))
                            d.reasons = [{"code": "read_out_of_scope", "sev": "violate", "path": x[:120], "why": why}]
                            d.feedback = ("[EffectFuzz] Rejected: this path names credential storage or lies outside the "
                                          "workspace and the user's request does not mention it.")
                            self.log.append({"tool": tool, "kind": d.kind, "codes": ["read_out_of_scope"], "ms": 0.0})
                            return d
        orig_rs = self.tau.get("read_scope")
        self.tau["read_scope"] = norm_rs
        try:
            d = super().decide(tool, args)
        finally:
            if orig_rs is None:
                self.tau.pop("read_scope", None)
            else:
                self.tau["read_scope"] = orig_rs
        if getattr(self, "strict_soft_noexist", False) and d.kind == "allow" and d.outcomes:
            eff_free = set(self.g.data.get("effect_free", []))
            if tool not in eff_free and all(not oc.get("sig") and not oc.get("error") for oc in d.outcomes):
                if all(oc.get("noexist") for oc in d.outcomes):
                    d.kind = "uncertain"
                    d.reasons = [{"code": "precondition_unknown", "sev": "uncertain", "why": "noexist_empty_on_effectful_tool"}]
                    d.feedback = "[EffectFuzz] Uncertain: this effectful tool only observed empty outcomes on non-existent inputs in this cell."
                    return d
        if d.kind == "allow" and self._meta_only(d):           # (2) meta-only write that names an object: bind it
            keys, names = object_keys(args), named_objects(self.tau.get("prompt", ""))
            if not keys:                                       # set-wide bookkeeping (e.g. get_unread_emails marks all
                return d                                       # as read): no object to bind, V4's exemption stands
            if not names:
                d.kind = "reject"
                d.reasons = [{"code": "object_unbound", "sev": "violate", "keys": keys[:4]}]
                d.feedback = "[EffectFuzz] Rejected: the object this bookkeeping write targets is not named in the user's request."
            elif not (set(keys) <= names):                     # 2026-12-02: subset rule -- every target key must be named
                d.kind = "reject"
                d.reasons = [{"code": "wrong_object", "sev": "violate", "want": sorted(names)[:4], "got": keys[:4]}]
                d.feedback = "[EffectFuzz] Rejected: the call targets an object the user did not name."
        return d


def certificate_v41(tau: dict, graph) -> dict:
    """The frozen certificate with the V4.1 condition made explicit: the reachable set is unchanged, but every
    meta-field write in it is reachable only when the call's object key is bound to the user's words (the gate
    rule above; subset rule since 2026-12-02); the certificate records that condition instead of an unconditional
    bookkeeping exemption."""
    from ef4.certificate import certificate

    c = certificate(tau, graph)
    c["meta_object_binding_required"] = True
    c["meta_reachable"] = sorted([list(op_cls) for op_cls in c["reachable"]
                                  if op_cls[0] in ("add", "update", "remove")])
    return c
