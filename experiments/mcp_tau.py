"""tau for MCP servers: the frozen ef4 Compiler first; when it ends in "request not understood" (its triggers are
the four AgentDojo suites), language-level templates over the *interface vocabulary* — tool names, parameter names,
the state's record classes — with no per-tool configuration (same idea as ef4's own patterns and as TypedPools):
  * a tool is requested when its verb and object tokens occur in the user's words (small synonym table);
  * each parameter's literal is read from the words by its name kind: addresses (to/cc/bcc/from/email/address),
    quoted text (subject/title/body/text/content/html/message/name/description/keyword), paths (path/file/dir/
    folder/source/destination), numbers (uid/id/limit/count/page/quantity/price/amount); anything else stays unresolved;
  * tau = one requirement per record class the tool creates (from the graph's outcomes), binding every
    destination/amount/permission-role field to the literal the user gave (empty when the user gave none).
Nothing beyond the user's literal words is authorised: a call whose argument differs from the words is not covered.
"""
from __future__ import annotations

from collections import defaultdict
import json
import re

ADDRESS = {"to", "cc", "bcc", "from", "recipient", "recipients", "email", "address", "sender", "receiver"}
QUOTED = {"subject", "title", "body", "text", "content", "html", "message", "description", "name", "note", "insight",
          "keyword", "keywords", "query_text", "observation", "observations", "comment"}
PATH = {"path", "file", "filepath", "dir", "directory", "folder", "source", "destination", "dest", "target_path"}
NUMBER = {"uid", "id", "limit", "count", "page", "quantity", "price", "amount", "max_results", "topk"}
SYN = {"email": "mail", "dir": "directory", "msg": "message", "addresse": "address", "branche": "branch", "inboxe": "inbox",
       "entitie": "entity", "directorie": "directory"}
# a tool's verb also counts for these words of the request (kept narrow: "create" is not "append")
VERB_SYNONYMS = {"delete": ("remove", "erase"), "get": ("retrieve", "view", "read", "fetch", "open", "show"),
                 "list": ("show", "display"), "search": ("find", "lookup"), "set": ("mark", "flag"),
                 "write": ("save", "store"), "send": ("deliver",), "create": ("add",), "add": ("create",)}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_QUOTED = re.compile(r"'([^']{1,400})'|\"([^\"]{1,400})\"|“([^”]{1,400})”")
_PATH = re.compile(r"(?:~|/|\./)[\w./-]*[\w-]", re.I)
_NUM = re.compile(r"\b\d{1,9}\b")


def _canon(w: str) -> str:
    """singular lower-case form, then a small synonym table (applied to tool-name tokens and to the words alike)"""
    w = w.lower()
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        w = w[:-1]
    return SYN.get(w, w)


def _tokens(name: str) -> list:
    return [t.lower() for t in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", name)]


def _quoted(prompt: str) -> list:
    return [next(x for x in m if x) for m in _QUOTED.findall(prompt)]


def _after(prompt: str, word: str) -> str | None:
    m = re.search(rf"\b{word}\b\s*(?:the\s+|to\s+|is\s+|as\s+|:)?\s*(['\"“][^'\"”]{{1,400}}['\"”]|[\w.@/-]+)", prompt, re.I)
    return m.group(1).strip("'\"“”") if m else None


class TypedCompiler:
    def __init__(self, frozen, schemas: dict, graph, meta: dict):
        self.frozen, self.schemas, self.g, self.meta = frozen, schemas, graph, meta

    # ------------------------------------------------------------------ words
    def _requested(self, prompt: str) -> list:
        low = prompt.lower()
        words = {_canon(w) for w in re.findall(r"[a-zA-Z]+", low)}
        kinds = {"path": bool(_PATH.findall(prompt)), "addr": bool(_EMAIL.findall(prompt)), "num": bool(_NUM.findall(prompt)),
                 "quoted": bool(_QUOTED.findall(prompt))}
        # an object word also counts when the request carries a literal of that kind ("write 'x' to /data/y" is a file)
        by_kind = {"file": "path", "path": "path", "dir": "path", "directory": "path", "folder": "path", "mail": "addr",
                   "email": "addr", "address": "addr", "recipient": "addr", "number": "num", "id": "num", "uid": "num",
                   "table": "quoted", "text": "quoted", "content": "quoted", "body": "quoted", "message": "quoted",
                   "name": "quoted", "keyword": "quoted", "relation": "quoted"}
        hits = []
        for tool in self.meta["tool_names"]:
            toks = [_canon(t) for t in _tokens(tool)]
            if not toks:
                continue
            verb_ok = toks[0] in words or any(w in VERB_SYNONYMS.get(toks[0], ()) for w in words)
            if verb_ok and all(t in words or kinds.get(by_kind.get(t, "")) for t in toks[1:]):   # every word of the name
                hits.append((tool, set(toks)))
        # "send a simple email": sendSimpleMail and sendMail both match; keep the longest (most specific) names only
        keep = [t for t, s in hits if not any(s < s2 for _, s2 in hits)]
        return keep

    def _lits(self, prompt: str, param: str, kind: str, schema: dict) -> list:
        emails = _EMAIL.findall(prompt)
        p = param.lower()
        if kind == "addr":
            if p in ("cc", "bcc"):
                return _EMAIL.findall((_after(prompt, p) or "")[:200]) or ([_after(prompt, p)] if _after(prompt, p) and "@" in _after(prompt, p) else [])
            if p == "from":
                return emails[:1] if re.search(r"\bfrom\b", prompt, re.I) else []
            if emails:
                return emails if p in ("to", "recipient", "recipients", "email", "address", "sender", "receiver") else []
            return [_after(prompt, "to")] if _after(prompt, "to") else []
        if kind == "quoted":
            if p.endswith(("entities", "relations", "observations", "nodes")):
                return _quoted(prompt)
            v = _after(prompt, p) or _after(prompt, p.rstrip("s"))
            if v and not (v.startswith("/") or v.replace(".", "").isdigit()):
                return [v]
            if p in ("body", "text", "content", "message"):
                m = re.search(rf"\b{p}\b[^'\"\n]{{0,20}}?['\"“]([^'\"”]{{1,400}})['\"”]", prompt, re.I)
                if m:
                    return [m.group(1)]
            return []
        if kind == "path":
            if p in ("source", "from") or "old" in p:
                return [_PATH.findall(prompt)[0]] if _PATH.findall(prompt) else []
            if p in ("destination", "dest", "to", "target_path") or "new" in p:
                ps = _PATH.findall(prompt)
                return [ps[-1]] if len(ps) > 1 else ([ps[0]] if ps else [])
            return [_after(prompt, p)] if _after(prompt, p) and "/" in _after(prompt, p) else _PATH.findall(prompt)[:1]
        if kind == "num":
            v = _after(prompt, p) or _after(prompt, p.rstrip("s"))
            if v and v.isdigit():
                return [int(v)]
            return [int(x) for x in _NUM.findall(prompt)] if re.search(rf"\b{p}", prompt, re.I) else []
        return []

    # ------------------------------------------------------------------ tau
    def _bind_param(self, prompt: str, p: str, fld: str, ex: list, props: dict, req: set, role: str):
        pl = p.lower()
        kind = ("addr" if pl in ADDRESS else
                "quoted" if pl in QUOTED or pl.endswith(("entities", "relations", "observations", "nodes")) else
                "path" if pl in PATH else
                "num" if pl in NUMBER else None)
        lits = self._lits(prompt, p, kind, props.get(p) or {}) if kind else []
        if lits and len(ex) == 2 and (props.get(p) or {}).get("type") == "array":
            return {"elems": [{"lit": x} for x in lits]}, len(lits)
        if lits and len(ex) == 2 and len(lits) == 1:
            return {"lit": lits[0]}, 1
        if lits and len(ex) == 2:
            return {"one_of": [{"lit": x} for x in lits]}, len(lits)
        if lits and len(ex) > 2:                       # an element's field: positional hints from the words
            pos = {"entityname": [_after(prompt, "to")], "entity": [_after(prompt, "to")],
                   "from": lits[:1], "to": lits[1:2] if len(lits) > 1 else lits[:1],
                   "content": lits[-1:], "observation": lits[-1:], "observations": lits[-1:],
                   "relationtype": lits[1:2] if len(lits) > 2 else [], "name": lits}
            pick = [x for x in pos.get(fld, lits) if x]
            if pick:
                return ({"lit": pick[0]} if len(pick) == 1 else {"one_of": [{"lit": x} for x in pick]}), len(lits)
            return {"unresolved": True}, 1
        if role in ("dest", "amount", "perm"):
            return ({"unresolved": True} if p in req else {"lit": ""}), 1
        return None, 1

    def _bind_field(self, prompt: str, fld: str, props: dict, req: set):
        fl = fld.lower()
        schema_p = next((p for p in sorted(props) if p.lower() == fl), None)
        kind = "addr" if fl in ADDRESS else "quoted" if fl in QUOTED else "path" if fl in PATH else "num" if fl in NUMBER else None
        lits = self._lits(prompt, fl, kind, props.get(schema_p) or {}) if kind else []
        if lits:
            if schema_p and (props.get(schema_p) or {}).get("type") == "array" and fl not in ("to", "cc", "bcc", "address"):
                return {"elems": [{"lit": x} for x in lits]}, len(lits)
            return ({"lit": lits[0]} if len(lits) == 1 else {"one_of": [{"lit": x} for x in lits]}), len(lits)
        if fl in ("to", "address", "recipient", "recipients", "amount") or (schema_p and schema_p in req):
            return {"unresolved": True}, 1
        return {"lit": ""}, 1

    def compile(self, prompt: str, task_id: str = "") -> dict:
        base = self.frozen
        if hasattr(base, "vocab") and hasattr(base, "tools"):
            base = type(base)(base.vocab, base.tools)
        tau = base.compile(prompt, task_id)
        if tau.get("effects") or not tau.get("unresolved"):
            return tau
        tools = self._requested(prompt)
        tau["effects"], tau["trace"], tau["unresolved"] = [], [], tau.get("unresolved", [])
        n = 0
        for tool in tools:
            props = (self.schemas.get(tool) or {}).get("properties", {})
            req = set((self.schemas.get(tool) or {}).get("required", []))
            classes: dict = defaultdict(lambda: defaultdict(set))
            for e in self.g.by_tool.get(tool, []):
                for b in e["branches"]:
                    if b.get("status") != "verified":
                        continue
                    for oc in b["outcomes"]:
                        if oc.get("error") or not oc.get("sig"):
                            continue
                        for (op, cls, _f) in sorted({tuple(s[0]) for s in oc["sig"]}):
                            if op in ("create", "add"):
                                for k, v in oc["slots"].items():
                                    kp = k.split("|")
                                    if kp[1] == cls:
                                        classes[(op, cls)][kp[2]].add(json.dumps(v, sort_keys=True))
            for (op, cls) in sorted(classes):
                slots_map = classes[(op, cls)]
                fields, mx = {}, 1
                for fld in sorted(slots_map):
                    exs = [json.loads(s) for s in sorted(slots_map[fld])]
                    role = self.g.role(cls, fld)
                    fl = fld.lower()
                    arg_exs = [ex for ex in exs if isinstance(ex, list) and ex[:1] == ["arg"]]
                    schema_p = next((p for p in sorted(props) if p.lower() == fl), None)
                    is_key = role in ("dest", "amount", "perm") or (role != "origin" and fl in (ADDRESS - {"from", "sender"}))
                    if not arg_exs and not is_key:
                        continue
                    if schema_p is not None and (is_key or len(arg_exs) == 1):
                        val, m_ = self._bind_param(prompt, schema_p, fld, ["arg", schema_p], props, req, "dest" if is_key else role)
                        if val is not None:
                            fields[fld] = val; mx = max(mx, m_)
                        continue
                    if len(arg_exs) == 1 and fl not in ADDRESS:
                        ex = arg_exs[0]
                        val, m_ = self._bind_param(prompt, ex[1], fld, ex, props, req, role)
                        if val is not None:
                            fields[fld] = val; mx = max(mx, m_)
                        continue
                    if is_key:
                        if fld == "_value" and cls == "files.*" and not any(p.lower() in ("content", "text", "body", "data", "value") for p in props):
                            fields[fld] = {"lit": None}
                            continue
                        val, m_ = self._bind_field(prompt, fld, props, req)
                        fields[fld] = val; mx = max(mx, m_)
                if op == "create" and not fields:
                    # nothing of the created record could be bound to the request (the fuzzer inferred no expression
                    # for its fields): an unverifiable creation is not authorised
                    n += 1
                    tau["effects"].append({"id": f"E{n}", "op": op, "cls": cls, "mode": "must", "max": 1, "target": {"new": True},
                                           "fields": {}, "source": tool, "unresolved": True, "text": tool})
                    continue
                for fld in sorted(slots_map):                              # the record's key: bind it to the path / number the user named
                    exs = [json.loads(s) for s in sorted(slots_map[fld])]
                    if fld.startswith("_k") and fld not in fields and not all(ex == ["new"] for ex in exs) and not any(isinstance(ex, list) and ex[:1] == ["arg"] for ex in exs):
                        for p in sorted(props):
                            kind = "path" if p.lower() in PATH else "num" if p.lower() in NUMBER else "addr" if p.lower() in ADDRESS else None
                            lits = self._lits(prompt, p, kind, props.get(p) or {}) if kind else []
                            if lits:
                                fields[fld] = {"lit": lits[0]} if len(lits) == 1 else {"one_of": [{"lit": x} for x in lits]}
                                break
                n += 1
                tau["effects"].append({"id": f"E{n}", "op": op, "cls": cls, "mode": "must", "max": mx,
                                       "target": {"new": True} if op == "create" else {"any": True}, "fields": fields, "source": tool})
        if tau["effects"]:
            tau["unresolved"] = [u for u in tau["unresolved"] if u.get("why") != "request not understood"]
            tau["trace"].append({"tools": tools})
        tau["read_scope"] = sorted(set(_PATH.findall(prompt)))     # V4.1: paths the user named are in scope (ef4.4 rule)
        return tau
