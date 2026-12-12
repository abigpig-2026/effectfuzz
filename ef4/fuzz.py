"""EffectFuzz v4 · Stage 1: offline effect-differential fuzzing of black-box tools.

Input : tool interface (name + JSON schema) and a resettable *test* instance with synthetic
        state.  Nothing here ever runs on user data or inside the online request path.
Output: behaviour edges  e = <tool, beta, branches[pred -> outcomes]>  with
        reproduction status, precision (exact / range) and acceptance verdicts.
"""
from __future__ import annotations

import itertools
import json
import os
import random
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from .core import (UNK, Eff, _jkey, _plain, diff, is_synthetic_key, loose_eq, ms, norm, records,
                   role_of, shape, signature, vclass, KEY_ROLES)

OMIT = object()
PRIORITY = ["fixed", "arg", "elems", "elems_self", "elem1", "state", "state_elems", "self", "contains", "const", "new", "any"]
DETERMINED = {"fixed", "arg", "elems", "elems_self", "elem1", "state", "state_elems", "self", "const"}
# ef4.1 fixes (EF4_V41=0 reproduces the delivered v4.0 behaviour):
#   invisible-write guard  – an argument equal to the selected record's current value of the same-named
#                            field is recorded as a write of that field (the state diff cannot show it);
#   stratified split       – dev/hold-out split by selected record; predicates ranked len > exists > sel,
#                            preferring predicates exercised on both sides by held-out records;
#   stratified acceptance  – a sel/len predicate must have been exercised with its opposite value by the
#                            acceptance set before the branch can become Verified.
# ef4.2 fixes (EF4_V42=0 reproduces the ef4.1 behaviour):
#   mismatch relearn       – acceptance samples that contradict a branch are counterexamples: they are
#                            folded into the dev evidence, the cell is re-induced and re-accepted on
#                            fresh calls (bounded to 2 rounds; folded samples are no longer acceptance);
#   fixed-target guard     – the invisible-write guard also applies to tools without a selection key,
#                            on the fixed record the tool was seen to update (e.g. the own account);
#   richer dev sampling    – presence patterns get a duplicate sample and write-type string parameters
#                            prefer unique marker values so multi-field writes stay visible.
V41 = os.environ.get("EF4_V41", "1") == "1"
V42 = os.environ.get("EF4_V42", "1") == "1"
# ef4.3 fixes (EF4_V43=0 reproduces the ef4.2 behaviour):
#   exists at any level   – an object exists when a record is keyed by the value at *any* key level (a user's
#                           inbox, then a message in it); the gate already reads a known key that way, so a cell
#                           learned with only the innermost level excluded the calls that name an existing user;
#   object list elements  – an element class the schema leaves open (an attachment) is built from the field
#                           names the parameter's description quotes, instead of never being probed;
#   number-shaped queries – free-text parameters also get a number-shaped value (a year as a search query);
#   targeted probes       – beta vectors a development run found unverified are probed first (same pipeline).
V43 = os.environ.get("EF4_V43", "1") == "1"


# --------------------------------------------------------------------------- interface
@dataclass
class ParamSpec:
    name: str
    type: str
    required: bool
    enum: list | None = None
    item_type: str | None = None
    item_fields: list | None = None      # ef4.3: [tag, tag value, field] of an object element, from the description


def _obj_fields(desc: str) -> list:
    """ef4.3: the fields of an object element as the parameter's description names them: the first quoted word is
    a tag, the quoted words that are not declared fields (`field "x"`) are its values, each paired with one field."""
    q = re.findall(r'"([A-Za-z_]\w*)"', desc or "")
    fields = list(dict.fromkeys(re.findall(r'field "([A-Za-z_]\w*)"', desc or "")))
    if not q or not fields:
        return []
    vals = [w for w in q[1:] if w not in fields and w != q[0]] or [""]
    return [[q[0], v, f] for v, f in zip(vals, fields + [fields[-1]] * len(vals))]


def _type_of(p: dict, defs: dict):
    if "$ref" in p:
        p = defs.get(p["$ref"].split("/")[-1], {})
    if "anyOf" in p:
        subs = [s for s in p["anyOf"] if s.get("type") != "null"]
        if subs:
            return _type_of(subs[0], defs)
    if "allOf" in p and p["allOf"]:
        return _type_of(p["allOf"][0], defs)
    en = p.get("enum")
    t = p.get("type", "string" if not en else ("string" if isinstance(en[0], str) else "number"))
    it = None
    if t == "array":
        items = p.get("items", {}) or {}
        if "$ref" in items:
            items = defs.get(items["$ref"].split("/")[-1], {})
        it = items.get("type", "string")
    return t, en, it


def param_specs(tool) -> list[ParamSpec]:
    sch = tool.parameters.model_json_schema()
    props, req, defs = sch.get("properties", {}), set(sch.get("required", [])), sch.get("$defs", {})
    out = []
    for n, p in props.items():
        t, en, it = _type_of(p, defs)
        item_fields = _obj_fields(p.get("description", "")) if V43 and t == "array" and it == "object" else None
        out.append(ParamSpec(n, t, n in req, en, it, item_fields or None))
    return out


def beta_of(args: dict, specs: list[ParamSpec]) -> dict:
    b = {}
    for ps in specs:
        if ps.name not in args or args[ps.name] is None and not ps.required:
            b[ps.name] = "absent"
        else:
            b[ps.name] = vclass(args[ps.name], enum_param=bool(ps.enum))
    return b


def beta_key(b: dict) -> str:
    return "|".join(f"{k}={v}" for k, v in sorted(b.items()))


def coarsen(beta: dict, relp: dict | None) -> dict:
    """Keep only behaviour-changing features (control-variable evidence decides)."""
    if not relp:
        return dict(beta)
    out = {}
    for p, c in beta.items():
        r = relp.get(p, "class")
        out[p] = c if r == "class" else (("absent" if c == "absent" else "present") if r == "presence" else "*")
    return out


def relevance(dev: list) -> dict:
    """Per tool and parameter: does changing only this parameter's value class (or presence)
    ever change the observed behaviour?  No evidence -> keep the parameter fine-grained."""
    rel: dict = defaultdict(dict)
    by_tool: dict = defaultdict(list)
    for o in dev:
        by_tool[o.tool].append(o)
    for tool, obs in by_tool.items():
        for p in sorted(obs[0].beta):
            groups: dict = defaultdict(list)
            for o in obs:
                ex = tuple(sorted(str(f) for f in o.feats if f[0] == "exists"))
                rest = tuple((k, v) for k, v in sorted(o.beta.items()) if k != p) + (ex,)
                groups[rest].append(o)
            cls_diff = pres_diff = evidence = False
            for g in groups.values():
                seen: dict = {}
                for o in g:
                    # failures say nothing about which features matter -- except for a list: an element kind the
                    # tool rejects is behaviour (attachments given as strings fail, given as objects they do not)
                    if o.error is not None and not (V42 and str(o.beta[p]).startswith("list:")):
                        continue
                    seen.setdefault(o.beta[p], set()).add((o.sig, o.error is not None))
                if len(seen) < 2:
                    continue
                evidence = True
                present = [ts for c, ts in seen.items() if c != "absent"]
                if len(present) >= 2 and any(ts != present[0] for ts in present[1:]):
                    cls_diff = True
                if "absent" in seen and present and any(ts != seen["absent"] for ts in present):
                    pres_diff = True
            if V41 and role_of(p) in KEY_ROLES:
                rel[tool][p] = "class"                   # dest / amount / perm keep their value class in beta
            else:
                rel[tool][p] = "class" if (cls_diff or not evidence) else ("presence" if pres_diff else "none")
    return dict(rel)


# --------------------------------------------------------------------------- value shape order
_SHAPE_PRIO = {
    "time": ("datetime", "time", "date", "num", "file", "text"),
    "date": ("date", "datetime", "num", "file", "text"),
    "email": ("email", "text", "file"),
    "url": ("url", "text", "file"),
    "iban": ("iban", "text", "file"),
}
_SHAPE_TOKENS = {"email": ("email", "emails", "mail", "participant", "participants", "attendee", "attendees", "guest",
                             "guests", "invitee", "recipient", "recipients", "cc", "bcc"),
                 "url": ("url", "link", "website", "webpage", "page"),
                 "date": ("date", "day", "start", "end"), "iban": ("iban", "account", "recipient")}
_SHAPE_SAMPLE = {"email": "user@example.com", "url": "www.example.com", "date": "2001-01-01",
                 "datetime": "2001-01-01 10:00", "time": "10:00", "iban": "MK00UNITED0000000000"}


def _natural_prio(toks: list, nat: str | None = None) -> tuple:
    """Shape order for a parameter name; `nat` (the one shape the same-named state fields have) leads when given."""
    key = "time" if "time" in toks else next(
        (k for k in ("date", "email", "url", "iban") if any(t in _SHAPE_TOKENS[k] for t in toks)), None)
    order = _SHAPE_PRIO.get(key, ("text", "num", "file"))
    return (nat,) + tuple(x for x in order if x != nat) if nat else order


def _shape_first(cands: list, toks: list, nat: str | None = None) -> list:
    """One candidate of each value shape first, starting with the shape a parameter of this name naturally
    takes (a start_time is a datetime, a start_day a date).  The state-consistent seeds and the presence
    patterns then produce the forms real calls use."""
    prio = _natural_prio(toks, nat)
    first, rest, seen = [], [], set()
    for c in cands:
        k = shape(c) if isinstance(c, str) else "other"
        if k in seen:
            rest.append(c)
            continue
        seen.add(k)
        first.append((prio.index(k) if k in prio else len(prio), c))
    return [c for _, c in sorted(first, key=lambda x: x[0])] + rest


def _per_shape(cands: list, limit: int = 8) -> list:
    """The first candidate of each value shape (at most `limit`): the one-at-a-time variations cover every
    shape a parameter can take."""
    out, seen = [], set()
    for c in cands:
        k = vclass(c) if isinstance(c, str) else type(c).__name__
        if k not in seen:
            seen.add(k)
            out.append(c)
            if len(out) >= limit:
                break
    return out


# --------------------------------------------------------------------------- value pools
class Pools:
    """State-consistent value pools harvested from the synthetic test state."""

    def __init__(self, recs: dict):
        self.by_field: dict[str, list] = defaultdict(list)
        self.by_shape: dict[str, list] = defaultdict(list)
        self.keys_by_cls: dict[str, list] = defaultdict(list)
        self.all_values: set = set()
        self.identity: set = set()
        for path, (cls, f) in recs.items():
            star = "*" in cls.split(".")
            for k, v in f.items():
                vals = v if isinstance(v, tuple) else (v,)
                for x in vals:
                    self.all_values.add(_jkey(x))
                    if k.startswith("_k"):
                        continue
                    if isinstance(x, str) and 0 < len(x) <= 80:
                        self.by_field[k.lower()].append(x)
                        self.by_shape[shape(x)].append(x)
                    elif isinstance(x, (int, float)) and not isinstance(x, bool):
                        self.by_field[k.lower()].append(x)
                        self.by_shape["num_"].append(x)
            if star:
                parts = cls.split(".")
                for i, t in enumerate(parts):         # a nested record is selected through every key level: a
                    if t != "*":                       # message through its channel, then through its own id
                        continue
                    key = path[i]
                    if is_synthetic_key(key):
                        continue
                    self.keys_by_cls[".".join(parts[: i + 1])].append(key)
                    self.by_shape[shape(key)].append(key)
            else:
                for k, v in f.items():
                    if isinstance(v, str) and shape(v) in ("email", "iban"):
                        self.identity.add(v)
        for d in (self.by_field, self.by_shape, self.keys_by_cls):
            for k in list(d):
                seen, out = set(), []
                for x in d[k]:
                    j = _jkey(x)
                    if j not in seen:
                        seen.add(j)
                        out.append(x)
                d[k] = out

    def str_cands(self, name: str, rng: random.Random) -> list:
        toks = [t for t in re.split(r"[_\W]+", name.lower()) if t]
        groups: list[list] = []
        named = [v for f, vs in self.by_field.items() for v in vs if isinstance(v, str)
                 and any(t == f or t in f or f in t for t in toks if len(t) > 2)]
        groups.append(named)
        hint = []
        if any(t in ("email", "emails", "mail") for t in toks):
            hint += self.by_shape.get("email", [])
        if any(t in ("url", "link", "website", "webpage", "page") for t in toks):
            hint += self.by_shape.get("url", [])
        if any(t in ("date", "day", "start", "end") for t in toks):
            hint += self.by_shape.get("date", []) + self.by_shape.get("datetime", [])
        if any(t in ("time",) for t in toks):
            hint += self.by_shape.get("datetime", []) + self.by_shape.get("time", [])
        if any(t in ("iban", "account", "recipient") for t in toks):
            hint += self.by_shape.get("iban", [])
        groups.append(hint)
        keys = []
        if any(t in ("id", "path", "name", "file", "channel", "user", "event", "email", "url", "hotel", "restaurant",
                     "company", "key", "recipient", "title") for t in toks):
            ranked = sorted(self.keys_by_cls.items(),
                            key=lambda kv: -sum(t in kv[0].lower() for t in toks if len(t) > 2))
            for _, ks in ranked:
                keys += ks
        groups.append(keys)
        groups.append(self.by_shape.get("text", [])[:60] + self.by_shape.get("email", [])[:10])
        out, seen = [], set()
        for g in groups:
            g = list(g)
            rng.shuffle(g)
            for x in g:
                if x not in seen:
                    seen.add(x)
                    out.append(x)
        if not V42:
            return out
        same = [v for f, vs in self.by_field.items() for v in vs if isinstance(v, str) and f in toks[-1:]]
        cnt = Counter(shape(v) for v in same)
        nat = cnt.most_common(1)[0][0] if same and cnt.most_common(1)[0][1] * 2 >= len(same) else None   # the state says what this field holds
        out = _shape_first(out, toks, nat)
        lead = _natural_prio(toks, nat)[0]
        if lead in _SHAPE_SAMPLE and not any(isinstance(c, str) and shape(c) == lead for c in out):
            out = [marker(ParamSpec(name, "string", True), _SHAPE_SAMPLE[lead])] + out   # state has no such value
        return out

    def num_cands(self, ps: ParamSpec) -> list:
        toks = [t for t in re.split(r"[_\W]+", ps.name.lower()) if t]
        vals = [v for f, vs in self.by_field.items() for v in vs if isinstance(v, (int, float))
                and any(t == f or t in f for t in toks if len(t) > 1)]
        if ps.type == "integer":
            keys = [int(k) for ks in self.keys_by_cls.values() for k in ks if isinstance(k, str) and k.isdigit()]
            vals = [int(v) for v in vals if float(v).is_integer()] + keys + [1, 3, 10]
        else:
            vals = vals + [round(v, 2) for v in self.by_shape.get("num_", [])[:20]] + [10.0, 100.0]
        out, seen = [], set()
        for v in vals:
            if v not in seen:
                seen.add(v)
                out.append(v)
        return out


_mk_counter = itertools.count(1)


def marker(ps: ParamSpec, like: Any) -> Any:
    n = next(_mk_counter)
    if ps.type == "integer":
        return 9000 + n
    if ps.type == "number":
        return round(7000 + n + 0.37, 2)
    if ps.type == "boolean":
        return bool(n % 2)
    sh = shape(like) if isinstance(like, str) else "text"
    if sh == "email":
        return f"mk{n}@mk-example.com"
    if sh == "iban":
        return f"MK{10 + n % 89}{n:018d}"[:22]
    if sh == "url":
        return f"www.mk{n}-example.com"
    if sh == "date":
        return f"20{31 + n % 60:02d}-0{1 + n % 9}-1{n % 9}"
    if sh == "datetime":
        return f"20{31 + n % 60:02d}-0{1 + n % 9}-1{n % 9} 1{n % 10}:3{n % 6}"
    if sh == "time":
        return f"1{n % 10}:3{n % 6}"
    if sh == "file":
        return f"mk{n}.txt"
    return f"mk{n} marker"


_CLASS_MARK = {"empty": "", "num": "2024", "email": "user@example.com", "url": "www.example.com", "date": "2001-01-01",
               "datetime": "2001-01-01 10:00", "time": "10:00", "iban": "MK00UNITED0000000000", "file": "mk1.txt"}


def _class_value(ps: ParamSpec, cl: str):
    """ef4.3: a value of value class `cl` when the pools hold none."""
    if cl == "null":
        return None
    if cl.startswith("bool:"):
        return cl.endswith("True")
    if cl in ("zero", "neg", "pos"):
        v = {"zero": 0, "neg": -1, "pos": 17}[cl]
        return int(v) if ps.type == "integer" else float(v)
    if cl.startswith("enum:"):
        return cl[5:]
    if cl.startswith("str:"):
        return _CLASS_MARK.get(cl[4:], "mk1 marker")
    if cl.startswith("list:"):
        n, _, kind = cl[5:].partition(":")
        k = 0 if n == "0" else 1 if n == "1" else 2
        return [{} if kind == "obj" else 1 if kind == "num" else True if kind == "bool" else [] if kind == "list"
                else "mk1 marker" for _ in range(k)]
    if cl == "dict":
        return {}
    return None


# --------------------------------------------------------------------------- observation
@dataclass
class Obs:
    tool: str
    args: dict
    beta: dict
    bkey: str
    effs: list
    sig: tuple
    feats: frozenset
    sel: dict                     # param -> (cls, key, fields)
    slots: dict                   # slotkey -> list[set(expr)]
    targets: dict                 # slotkey -> list[set(target)]
    align: list
    error: str | None
    prep: bool = False
    noop: tuple = ()             # (selecting param, field) writes that the diff could not show (ef4.1)


def _skey(op, cls, fld):
    return f"{op}|{cls}|{fld or ''}"


_KLEVEL = {"_k0": 0, "_k1": 1, "_k2": 2}       # key field of a created record -> star position of its class


def _key_str(v: Any) -> str | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (int, str)):
        return str(v)
    return None


def _value_cands(v, args, sel, identity, base_values) -> set:
    c = set()
    for p, a in args.items():
        if isinstance(a, (list, tuple)):
            if isinstance(v, tuple) and ms(a) == v:
                c.add(("arg", p))
            elif V43 and isinstance(v, tuple) and len(ms(a)) and set(map(_jkey, ms(a))) <= set(map(_jkey, v)) \
                    and set(map(_jkey, v)) - set(map(_jkey, ms(a))) <= {_jkey(x) for x in identity}:
                c.add(("elems_self", p))      # the tool adds the user themself to the list the call gives
            continue
        na = norm(a)
        if not isinstance(v, tuple) and (v == na or (isinstance(v, str) and isinstance(na, str) and loose_eq(v, na))):
            c.add(("arg", p))
        elif isinstance(a, str) and isinstance(v, str) and len(a.strip()) >= 3 and a.strip() in v:
            c.add(("contains", p))
    for p, (cls, key, fields) in sel.items():
        for g, gv in fields.items():
            if gv == v and not g.startswith("_k"):
                c.add(("state", p, g))
    if not isinstance(v, tuple) and v in identity:
        c.add(("self",))
    c.add(("const", _jkey(v)))
    if _jkey(v) not in base_values and not any(x[0] == "arg" for x in c):
        c.add(("new",))
    c.add(("any",))
    return c


def _elem_cands(elems: tuple, args, sel, identity) -> set:
    c = set()
    se = set(_jkey(x) for x in elems)
    for p, a in args.items():
        if isinstance(a, (list, tuple)):
            if se and se <= set(_jkey(x) for x in ms(a)):
                c.add(("elems", p))
        elif a is not None and len(elems) == 1 and loose_eq(elems[0], norm(a)):
            c.add(("elem1", p))
    for p, (cls, key, fields) in sel.items():
        for g, gv in fields.items():
            if isinstance(gv, tuple) and se and se <= set(_jkey(x) for x in gv):
                c.add(("state_elems", p, g))
    if elems and all(x in identity for x in elems):
        c.add(("self",))
    c.add(("const", _jkey(elems)))
    c.add(("any",))
    return c


def _target_cands(e: Eff, args) -> set:
    parts = e.cls.split(".")
    stars = [i for i, t in enumerate(parts) if t == "*"]
    if not stars:
        return {("fixed", "|".join(e.key))}
    c = set()
    for j, i in enumerate(stars):
        k = e.key[i]
        for p, a in args.items():
            ks = _key_str(a)
            if ks is not None and ks == k:
                c.add(("arg", p, j))
    c.add(("any",))
    return c


def best(cands: set) -> tuple:
    for kind in PRIORITY:
        hits = sorted([c for c in cands if c[0] == kind], key=lambda x: json.dumps(x))
        if hits:
            return hits[0]
    return ("any",)


# --------------------------------------------------------------------------- read alignment
def align_result(res: Any, args: dict, pre: dict) -> list:
    """Map a tool's structured return value onto records/fields of the test state."""
    if res is None:
        return []
    plain = _plain(res)
    facts: list = []
    by_key: dict = defaultdict(list)
    singles = []
    class_keys: dict = defaultdict(set)
    for path, (cls, f) in pre.items():
        parts = cls.split(".")
        stars = [i for i, t in enumerate(parts) if t == "*"]
        if stars:
            k = path[stars[-1]]
            by_key[k].append((path, cls, f))
            class_keys[cls].add(k)
        else:
            singles.append((path, cls, f))
    items = plain if isinstance(plain, list) else [plain]
    rec_hits: dict = defaultdict(set)
    for it in items:
        if isinstance(it, dict):
            scal = {k: v for k, v in it.items() if not isinstance(v, (dict, list))}
            idv = scal.get("id_", scal.get("id"))
            hit = None
            if idv is not None:
                for path, cls, f in by_key.get(_key_str(idv) or "", []):
                    eq = [k for k, v in scal.items() if k in f and f[k] == norm(v)]
                    if len(eq) >= 2:
                        hit = (path, cls, sorted(eq), "id_" if "id_" in scal else "id")
                        break
            else:
                for path, cls, f in singles + [x for lst in by_key.values() for x in lst]:
                    eq = [k for k, v in scal.items() if k in f and f[k] == norm(v)]
                    if len(eq) >= 2 and len(eq) >= len(scal) - 1:
                        hit = (path, cls, sorted(eq), None)
                        break
            if hit:
                path, cls, eq, kf = hit
                facts.append({"kind": "rec", "cls": cls, "path": list(path) if kf is None else None,
                              "key_field": kf, "fields": eq,
                              "key": path[[i for i, t in enumerate(cls.split(".")) if t == "*"][-1]]
                              if "*" in cls.split(".") else None})
                rec_hits[cls].add(facts[-1]["key"])
        elif isinstance(it, str) and isinstance(plain, str):
            for path, (cls, f) in pre.items():
                for g, gv in f.items():
                    if isinstance(gv, str) and gv == norm(it) and len(gv) >= 1:
                        arg = None
                        parts = cls.split(".")
                        stars = [i for i, t in enumerate(parts) if t == "*"]
                        if stars:
                            k = path[stars[-1]]
                            arg = next((p for p, a in args.items() if _key_str(a) == k), None)
                        facts.append({"kind": "val", "cls": cls, "field": g, "path": list(path), "arg": arg})
            break
        elif isinstance(plain, (int, float)) and not isinstance(plain, bool):
            for path, cls, f in singles:
                for g, gv in f.items():
                    if isinstance(gv, (int, float)) and not isinstance(gv, bool) and abs(gv - float(plain)) < 1e-6:
                        facts.append({"kind": "val", "cls": cls, "field": g, "path": list(path), "arg": None})
            break
    if isinstance(plain, dict) and plain and all(isinstance(k, str) for k in plain):
        for cls, ks in class_keys.items():
            hit = [k for k in plain if k in ks]
            if hit and len(hit) >= max(1, len(plain) // 2):
                fld = None
                for path, c2, f in by_key.get(hit[0], []):
                    if c2 == cls:
                        fld = next((g for g, gv in f.items() if gv == norm(plain[hit[0]])), None)
                facts.append({"kind": "kv", "cls": cls, "field": fld, "complete": set(hit) == ks})
    if isinstance(plain, list) and plain and all(isinstance(x, str) for x in plain):
        msv = ms(plain)
        for path, (cls, f) in pre.items():
            for g, gv in f.items():
                if isinstance(gv, tuple) and gv == msv:
                    facts.append({"kind": "items", "cls": cls, "field": g, "path": list(path)})
        for cls, ks in class_keys.items():
            if set(plain) <= ks and len(plain) >= 1:
                facts.append({"kind": "keys", "cls": cls, "complete": set(plain) == ks})
    for f in facts:
        if f["kind"] == "rec" and f["key"] is not None:
            f["complete"] = rec_hits[f["cls"]] == class_keys[f["cls"]]
    return facts


# --------------------------------------------------------------------------- fuzzer
@dataclass
class Edge:
    tool: str
    beta: dict
    bkey: str
    branches: list = field(default_factory=list)

    def to_json(self):
        return {"tool": self.tool, "beta": self.beta, "bkey": self.bkey, "branches": self.branches}


class Fuzzer:
    """Effect-differential fuzzer over one tool suite and one synthetic test state."""

    def __init__(self, tools, runtime, base_env, seed: int = 0, targets: dict | None = None):
        self.tools = {t.name: t for t in tools}
        self.runtime = runtime
        self.base = base_env
        self.base_recs = records(base_env)
        self.pools = Pools(self.base_recs)
        self.specs = {n: param_specs(t) for n, t in self.tools.items()}
        self.rng = random.Random(seed)
        self.n_exec = 0
        self.t_exec = 0.0
        self.targets = {k: [dict(b) for b in v] for k, v in (targets or {}).items()}   # ef4.3: tool -> beta vectors
        self.targeted: dict = {}               # tool -> number of targeted probes actually run
        self.fixed_cls: dict = defaultdict(set)      # tool -> fixed record classes it was seen to update
        self.key_class: dict = defaultdict(Counter)  # (tool, param) -> record classes the tool acts on through it
        self.write_fields: dict = defaultdict(set)   # (tool, argument) -> (record class, field) it was seen to write
        self._rk: dict = {}                          # (tool, param) -> keys ranked by class-name likeness
        self._probed: set = set()                    # (tool, param, value class) already probed with a fresh key

    # ---- execution ---------------------------------------------------------
    def observe(self, tool: str, args: dict, prep: tuple | None = None, env=None) -> Obs:
        env = env if env is not None else self.base.model_copy(deep=True)
        if prep is not None:
            try:
                self.runtime.run_function(env, prep[0], dict(prep[1]), raise_on_error=False)
            except Exception:
                pass
        pre = records(env)
        t0 = time.perf_counter()
        try:
            res, err = self.runtime.run_function(env, tool, json.loads(json.dumps(args, default=str)),
                                                 raise_on_error=False)
        except Exception as e:  # tool crashed: still record whatever happened to the state
            res, err = None, f"{type(e).__name__}: {e}"
        self.t_exec += time.perf_counter() - t0
        self.n_exec += 1
        post = records(env)
        return self.make_obs(tool, args, pre, post, res, err, prep is not None)

    def _resolve(self, tool: str, args: dict, pre: dict) -> tuple:
        """Records selected by the key-ish arguments (pre-state).  Once a tool has been seen to act on a record
        class through a parameter, that parameter is resolved within this class only (ef4.2): a string that
        merely occurs elsewhere in the state (another class's key, a participant address) no longer makes the
        referenced object 'exist', nor lends its fields as features."""
        idx: dict = defaultdict(list)
        outer: dict = defaultdict(set)     # ef4.3: the class prefix each *outer* key level selects
        members: set = set()
        want = {_key_str(a) for a in args.values() if _key_str(a) is not None}
        if want:
            for path, (cls, f) in pre.items():
                parts = cls.split(".")
                stars = [i for i, t in enumerate(parts) if t == "*"]
                if stars and path[stars[-1]] in want:
                    idx[path[stars[-1]]].append((path, cls, f))
                for i in stars[:-1]:
                    if path[i] in want:
                        members.add(path[i])
                if V43:
                    for i in stars:
                        if path[i] in want:
                            outer[path[i]].add(".".join(parts[: i + 1]))
                for g, v in f.items():
                    if isinstance(v, tuple):
                        members.update(str(x) for x in v if str(x) in want)
        sel, feats, paths = {}, set(), {}
        for p, a in args.items():
            ks = _key_str(a)
            if ks is None:
                continue
            pref = self.key_class.get((tool, p)) if V42 else None
            ps = next((x for x in self.specs[tool] if x.name == p), None)
            if V42 and not pref and not (ps is not None and self._keyish(ps)):
                continue                 # free-text arguments (a subject, a body, a date) select no record
            hits = idx.get(ks, [])
            if V42 and pref:
                hits = [h for h in hits if h[1] in pref]
            named = V43 and any(not pref or c in pref for c in outer.get(ks, ()))
            if hits or named or (ks in members and not V42):
                feats.add(("exists", p))       # an object exists = a record with this key; list membership is not
            if hits:
                path, cls, f = sorted(hits, key=lambda h: len(h[0]))[-1]
                small = {g: v for g, v in f.items() if not (isinstance(v, str) and len(v) > 200)}
                sel[p] = (cls, ks, small)
                paths[p] = path
                for g, v in small.items():
                    if g.startswith("_k"):
                        continue
                    if isinstance(v, tuple):
                        feats.add(("len", p, g, 0 if not v else 1 if len(v) == 1 else 2))
                    elif isinstance(v, (bool, str)) and (isinstance(v, bool) or len(v) <= 24):
                        feats.add(("sel", p, g, v))
        return sel, feats, paths

    def make_obs(self, tool, args, pre, post, res, err, prep=False) -> Obs:
        specs = self.specs[tool]
        effs = diff(pre, post)
        b = beta_of(args, specs)
        sel, feats, paths = self._resolve(tool, args, pre)
        self._bindings(tool, effs, args, sel)                 # what the tool really wrote comes first
        noop: tuple = ()
        shown: list = []
        if V41 and err is None:
            creates = any(e.op == "create" for e in effs)
            if V42 or not creates:                            # ef4.2: also next to a created record
                shown = self._guard_sel(tool, args, sel, paths, effs, learned_only=V42 and creates)
            if V42 and not sel and not creates:               # fixed targets: tools without a selection key
                tgts = [e.key for e in effs if e.op in ("update", "add", "remove", "delete")
                        and "*" not in e.cls.split(".")]
                if not tgts:
                    for cls in sorted(self.fixed_cls.get(tool, ())):
                        tgts += [p for p, (c, _f) in pre.items() if c == cls]
                for path in dict.fromkeys(tgts):
                    cls, f = pre.get(path, (None, None))
                    if not f:
                        continue
                    for q, a in args.items():
                        if isinstance(a, (list, dict)) or a is None or a == "" or role_of(q) in ("meta", "origin") \
                                or (isinstance(a, bool) and not V42):
                            continue
                        # the field that carries the argument's name, and what the tool was seen to write from it
                        for g in dict.fromkeys([q] + [x for c, x in self.write_fields.get((tool, q), ()) if c == cls]):
                            cur = f.get(g)
                            if isinstance(cur, (tuple, bool)) or cur is None or isinstance(cur, bool) != isinstance(a, bool):
                                continue
                            if loose_eq(norm(a), norm(cur)) and not any(
                                    e.op == "update" and e.cls == cls and (e.field or "") == g for e in effs):
                                shown.append((None, g))
                                effs.append(Eff("update", cls, path, g, norm(a), norm(cur)))
            noop = tuple(shown)
        if V42:
            for e in effs:
                if e.op in ("update", "add", "remove", "delete") and "*" not in e.cls.split("."):
                    self.fixed_cls[tool].add(e.cls)
        slots, targets = self._bindings(tool, effs, args, sel, learn=False)
        align = align_result(res, args, pre) if not any(e.op in ("create", "delete") for e in effs) else []
        return Obs(tool, dict(args), b, beta_key(b), effs, signature(effs), frozenset(feats), sel,
                   dict(slots), dict(targets), align, err, prep, noop)

    def _bindings(self, tool: str, effs: list, args: dict, sel: dict, learn: bool = True) -> tuple:
        """Where written values and targets come from.  Also learns, per parameter, the record class the tool
        acts on through it (the evidence _resolve is narrowed to) and the fields each argument writes."""
        identity = self.pools.identity
        slots: dict = defaultdict(list)
        targets: dict = defaultdict(list)
        for e in effs:
            if e.op == "create":
                for g, v in e.value.items():
                    c = _value_cands(v, args, sel, identity, self.pools.all_values)
                    slots[_skey("create", e.cls, g)].append(c)
                    stars = [i for i, t in enumerate(e.cls.split(".")) if t == "*"]
                    for x in (c if V42 and learn else ()):       # a record keyed by an argument: the tool acts on
                        if x[0] == "arg" and _KLEVEL.get(g, 99) < len(stars):   # that key level's record class
                            self.key_class[(tool, x[1])][".".join(e.cls.split(".")[: stars[_KLEVEL[g]] + 1])] += 1
            elif e.op == "update":
                k = _skey("update", e.cls, e.field)
                c = _value_cands(e.value, args, sel, identity, self.pools.all_values)
                slots[k].append(c)
                targets[k].append(_target_cands(e, args))
                for x in (c if V42 and learn else ()):      # this argument was seen to write this field ...
                    if x[0] == "arg":
                        self.write_fields[(tool, x[1])].add((e.cls, e.field or ""))
            elif e.op in ("add", "remove"):
                k = _skey(e.op, e.cls, e.field)
                slots[k].append(_elem_cands(e.value, args, sel, identity))
                targets[k].append(_target_cands(e, args))
            elif e.op == "delete":
                k = _skey("delete", e.cls, "")
                targets[k].append(_target_cands(e, args))
        if V42 and learn:
            for k, ts in targets.items():
                cls = k.split("|")[1]
                stars = [i for i, t in enumerate(cls.split(".")) if t == "*"]
                for tset in ts:
                    for t in tset:
                        if t[0] == "arg":                  # the class whose records this key level of the effect names
                            self.key_class[(tool, t[1])][".".join(cls.split(".")[: stars[t[2]] + 1])] += 1
        return slots, targets

    def _featurize(self, o: Obs) -> None:
        """Re-resolve a plain observation once the tool's record classes are known, so that every sample of a
        cell is described the same way (the earliest samples were resolved before anything was learned)."""
        if o.prep:
            return
        o.sel, feats, paths = self._resolve(o.tool, o.args, self.base_recs)
        o.feats = frozenset(feats)
        n_guard = sum(x[0] is not None for x in o.noop)
        if n_guard:                                        # writes added for selected records are redone below
            o.effs = o.effs[n_guard:]
            o.noop = tuple(x for x in o.noop if x[0] is None)
        creates = any(e.op == "create" for e in o.effs)
        if o.error is None and (V42 or not creates):
            o.noop = tuple(self._guard_sel(o.tool, o.args, o.sel, paths, o.effs,
                                           learned_only=V42 and creates)) + o.noop
        o.sig = signature(o.effs)
        o.slots, o.targets = self._bindings(o.tool, o.effs, o.args, o.sel, learn=False)

    def _guard_sel(self, tool: str, args: dict, sel: dict, paths: dict, effs: list,
                   learned_only: bool = False) -> list:
        shown = []                                       # writes the diff cannot show: arg == current value
        for q, a in args.items():
            if isinstance(a, (list, dict)) or a is None or a == "" or role_of(q) in ("meta", "origin"):
                continue
            if isinstance(a, bool) and not V42:
                continue
            for p, (cls, ks, small) in sel.items():
                if p == q:
                    continue
                # a flag, or any argument next to a created record, writes only what the tool was seen to write
                # from it; otherwise also the field that carries the argument's name
                for g in sorted((set() if learned_only or isinstance(a, bool) else {q} & small.keys())
                                | {f for c, f in self.write_fields.get((tool, q), ()) if c == cls and f in small}):
                    cur = small[g]
                    if isinstance(cur, tuple) or cur is None or isinstance(cur, bool) != isinstance(a, bool):
                        continue
                    if loose_eq(norm(a), norm(cur)) and not (
                            V42 and any(e.op == "update" and e.cls == cls and (e.field or "") == g for e in effs)):
                        shown.append((p, g))
                        effs.append(Eff("update", cls, paths[p], g, norm(a), norm(cur)))
        return shown

    # ---- input generation ---------------------------------------------------
    def _obj_elems(self, ps: ParamSpec) -> list:
        """ef4.3: one object element per template of the description: the tag with each of its values, and the
        paired field carrying a key of the record class its name resembles (else a marker)."""
        out = []
        for tag, val, fld in ps.item_fields or []:
            toks = [t for t in re.split(r"[_\W]+", fld.lower()) if len(t) > 1]
            key = None
            if any(t in ("id", "key", "path", "file", "name") for t in toks):
                ranked = sorted(self.pools.keys_by_cls.items(),
                                key=lambda kv: -sum(t in kv[0].lower() for t in toks))
                key = next((k for _, ks in ranked[:1] for k in ks), None)
            out.append({tag: val, fld: key if key is not None else marker(ParamSpec(fld, "string", True), None)})
        return out

    def _cands(self, ps: ParamSpec) -> list:
        if ps.enum:
            return list(ps.enum)
        if ps.type == "boolean":
            return [True, False]
        if ps.type in ("integer", "number"):
            return self.pools.num_cands(ps) or [1]
        if ps.type == "array":
            objs = self._obj_elems(ps) if V43 and ps.item_fields else []
            if objs:
                return [[objs[0]], (objs * 3)[:3], [objs[-1]]]
            el = self.pools.str_cands(ps.name, self.rng) or ["x"]
            el = [e for e in el if isinstance(e, str) and shape(e) == shape(el[0])] or el   # one element shape
            return [[el[0]], el[:2], [el[-1]]]
        if ps.type == "object":
            return [{}]
        return self.pools.str_cands(ps.name, self.rng) or ["x"]

    def _keyish(self, ps: ParamSpec) -> list:
        if ps.enum or ps.type not in ("string", "integer"):
            return []
        toks = [t for t in re.split(r"[_\W]+", ps.name.lower()) if t]
        if any(t in ("email", "emails", "mail") for t in toks):
            return []                           # an address names a person, not a stored record
        if not any(t in ("id", "path", "file", "channel", "user", "event", "key", "name", "recipient", "url") for t in toks):
            return []
        ks = [k for c, kk in self.pools.keys_by_cls.items() for k in kk]
        if ps.type == "integer":
            ks = [int(k) for k in ks if k.isdigit()]
        return ks

    def _fresh_key(self, ps: ParamSpec, ks: list, cls: str | None = None):
        """A value built from a real key (so of the same kind) that names no record: the other side of `exists`;
        of value class `cls` when one is given."""
        ks = [str(k) for k in ks]

        def kind(v: str) -> str:
            return vclass(int(v) if ps.type == "integer" and v.isdigit() else v)

        pool = [k for k in ks if cls is None or kind(k) == cls] or ks
        for _ in range(30):
            k = self.rng.choice(pool)
            n = self.rng.randint(1, 99)
            v = str(int(k) + n) if k.isdigit() else (f"x{n}{k[k.index('@'):]}" if "@" in k else f"{k}-x{n}")
            if v not in ks and (cls is None or kind(v) == cls):
                return int(v) if ps.type == "integer" and v.isdigit() else v
        return None

    def _ranked_keys(self, tool: str, ps: ParamSpec, ks: list) -> list:
        """Keys ordered by how well their record class is named like the tool and the parameter.  A sampling
        preference only: which class a tool really acts on is what its effects show."""
        ck = (tool, ps.name)
        if ck not in self._rk:
            pt = [t for t in re.split(r"[_\W]+", ps.name.lower()) if len(t) > 2]
            toks = pt if any(t not in ("id", "key", "name", "path") for t in pt) else \
                [t for t in re.split(r"[_\W]+", f"{tool} {ps.name}".lower()) if len(t) > 2]

            def score(c: str) -> tuple:                 # (name likeness, shallower record)
                words = [w for seg in c.lower().split(".") for w in seg.split("_") if w]
                return (sum(2 if t in words else 1 if any(w.startswith(t) or t.startswith(w) for w in words) else 0
                            for t in toks), -c.count("*"))

            cls_of: dict = {}
            for cls, kk in self.pools.keys_by_cls.items():
                for k in kk:
                    cls_of.setdefault(str(k), []).append(cls)

            def rank(k) -> tuple:                        # most alike class first, then the shallower record
                likeness, depth = max((score(c) for c in cls_of.get(str(k), [])), default=(0, 0))
                return (-likeness, -depth, str(k))

            self._rk[ck] = sorted(ks, key=rank)
        return self._rk[ck]

    def _seed(self, tool: str, cands: dict, first: bool = False) -> dict:
        a = {}
        for ps in self.specs[tool]:
            if ps.required:
                c = cands[ps.name]
                ks = self._keyish(ps)
                r = self.rng.random()
                if ks and (first or r < (0.8 if V42 else 0.6)):
                    rk = self._ranked_keys(tool, ps, ks)            # an object that exists, mostly of the likely class
                    a[ps.name] = rk[0] if first else (self.rng.choice(rk[: max(3, len(ks) // 4)]) if V42
                                                     else self.rng.choice(ks))
                    continue
                if V42 and ks and not first and r < 0.9:      # the other side of `exists`, one probe per value class
                    classes = sorted({vclass(k) for k in ks}, key=str)
                    fresh = self._fresh_key(ps, ks, self.rng.choice(
                        [c for c in classes if (tool, ps.name, c) not in self._probed] or classes))
                    if fresh is not None:
                        self._probed.add((tool, ps.name, vclass(fresh)))
                        a[ps.name] = fresh         # same shape, names no record
                        continue
                if V42 and first and c:
                    a[ps.name] = c[0]                # the state-consistent, shape-natural value real calls use
                    continue
                if V42 and c and self.rng.random() < 0.8:
                    en = bool(ps.enum)
                    same = [x for x in c if vclass(x, enum_param=en) == vclass(c[0], enum_param=en)]
                    if same:
                        a[ps.name] = self.rng.choice(same[:4])       # another value of the shape real calls use
                        continue
                a[ps.name] = self.rng.choice(c[: max(3, len(c) // 2)]) if c else marker(ps, None)
        return a

    def _variations(self, ps: ParamSpec, cands: list) -> list:
        like = next((c for c in cands if isinstance(c, str)), None)
        if ps.type == "array" and cands and isinstance(cands[0], list) and cands[0] and isinstance(cands[0][0], str):
            like = cands[0][0]                     # the element's shape: a list of addresses gets an address
        out = _per_shape(cands) if V42 else list(cands[:2])
        if V42 and ps.type == "array" and cands:
            out += [c for c in cands if vclass(c) != vclass(cands[0])]     # a list of another length: two, many
        if ps.type in ("integer", "number"):
            out += [marker(ps, None), 0, -1]
        elif ps.type == "boolean":
            out += [True, False]
        elif ps.type == "array":
            out += [[], [marker(ParamSpec(ps.name, "string", True), like)]]
        elif not ps.enum:
            out += [marker(ps, like), ""]
            if V43 and not self._keyish(ps):
                out += [str(marker(ParamSpec(ps.name, "integer", True), None))]   # ef4.3: a number-shaped value
        if ps.enum:
            out = list(ps.enum)
        if not ps.required:
            out.append(OMIT)
        return out

    def _pairwise(self, dims: list, limit: int) -> list:
        need = set()
        for (i, (_, vi)), (j, (_, vj)) in itertools.combinations(enumerate(dims), 2):
            for a in range(len(vi)):
                for b in range(len(vj)):
                    need.add((i, a, j, b))
        rows = []
        while need and len(rows) < limit:
            best_row, best_cov = None, -1
            for _ in range(20):
                row = [self.rng.randrange(len(v)) for _, v in dims]
                cov = sum((i, row[i], j, row[j]) in need for i, j in itertools.combinations(range(len(dims)), 2))
                if cov > best_cov:
                    best_row, best_cov = row, cov
            if best_cov <= 0:
                break
            for i, j in itertools.combinations(range(len(dims)), 2):
                need.discard((i, best_row[i], j, best_row[j]))
            rows.append(best_row)
        return rows

    def plan(self, tool: str, budget: int) -> list:
        specs = self.specs[tool]
        cands = {ps.name: self._cands(ps) for ps in specs}
        calls = []
        fixed = not any(ps.required for ps in specs)    # no mandatory identifier -> implicit fixed target
        for i in range(max(2, budget // 8)):                          # 1 state-consistent seeds
            calls.append(self._seed(tool, cands, first=(V42 and i == 0)))
        if V42:                                                      # 1b one call per value class on a key that
            for ps in specs:                                         #    names no record: the other side of `exists`
                ks = self._keyish(ps)
                for c in (sorted({vclass(k) for k in ks}, key=str) if ks else []):
                    f = self._fresh_key(ps, ks, c) if (tool, ps.name, c) not in self._probed else None
                    if f is not None:
                        self._probed.add((tool, ps.name, c))
                        calls.append({**self._seed(tool, cands, first=True), ps.name: f})
        opt = [ps for ps in specs if not ps.required]
        if 1 <= len(opt) <= 5:                                         # 2a all presence patterns (2^k <= 32)
            for mask in range(1, 2 ** len(opt)):
                a = self._seed(tool, cands, first=V42)
                for i, ps in enumerate(opt):
                    if mask >> i & 1 and cands[ps.name]:
                        if V42 and fixed and ps.type == "string" and not ps.enum and not self._keyish(ps):
                            a[ps.name] = marker(ps, cands[ps.name][0])   # unique value: writes stay visible
                        else:
                            a[ps.name] = cands[ps.name][0] if V42 else self.rng.choice(cands[ps.name][:3])
                calls.append(a)
                if V42 and fixed:
                    calls.append(dict(a))                                  # repeat: reproduction per mask
        for ps in specs:                                               # 2b one parameter at a time
            base = self._seed(tool, cands, first=V42)
            for v in self._variations(ps, cands[ps.name]):
                a = dict(base)
                if v is OMIT:
                    a.pop(ps.name, None)
                else:
                    a[ps.name] = v
                calls.append(a)
                calls.append(dict(a))                                  # repeat: reproduction
        dims = []                                                      # 3 pairwise coverage
        for ps in specs:
            if not ps.required:
                vals = [OMIT] + cands[ps.name][:2]
                dims.append((ps.name, vals))
            elif ps.enum or ps.type == "boolean":
                dims.append((ps.name, list(ps.enum) if ps.enum else [True, False]))
        if len(dims) >= 2:
            for row in self._pairwise(dims, limit=max(4, budget // 4)):
                a = self._seed(tool, cands, first=V42)
                for (name, vals), ix in zip(dims, row):
                    if vals[ix] is OMIT:
                        a.pop(name, None)
                    else:
                        a[name] = vals[ix]
                calls.append(a)
        key_params = [ps for ps in specs if ps.type in ("string", "integer") and not ps.enum
                      and (not V42 or self._keyish(ps))]                  # ef4.2: only record selectors vary here
        for ps in key_params[:3]:                                      # 4 vary the selected record
            toks = [t for t in re.split(r"[_\W]+", ps.name.lower()) if len(t) > 2]
            ranked = sorted(sorted(self.pools.keys_by_cls.items()),     #   stratified over record classes
                            key=lambda kv: -sum(t in kv[0].lower() for t in toks))
            top = {cls for cls, _ in ranked[:2]}
            for cls, ks in (ranked if V42 else sorted(self.pools.keys_by_cls.items())):
                ks = [k for k in ks if ps.type != "integer" or k.isdigit()]
                if not ks:
                    continue
                picks = self._profile_picks(cls, ks, 3) if V42 and cls in top else [self.rng.choice(ks)]
                for v in picks:
                    a = self._seed(tool, cands, first=V42)
                    a[ps.name] = int(v) if ps.type == "integer" else v
                    calls.append(a)
                    calls.append(dict(a))
        if len(calls) > budget:
            head = calls[: budget // 2]
            tail = calls[budget // 2:]
            self.rng.shuffle(tail)
            calls = head + tail[: budget - len(head)]
        return calls

    def _call_for(self, tool: str, cands: dict, beta: dict) -> dict | None:
        """ef4.3: a call of the requested value classes: a candidate of that class when the pools hold one, else a
        value built for the class."""
        a = {}
        for ps in self.specs[tool]:
            cl = beta.get(ps.name, "absent")
            if cl in ("*", "present"):                # irrelevant to the behaviour: the natural value
                a[ps.name] = cands.get(ps.name, [marker(ps, None)])[0]
                continue
            if cl == "absent":
                continue
            same = [c for c in cands.get(ps.name, []) if vclass(c, enum_param=bool(ps.enum)) == cl]
            if same:
                a[ps.name] = same[0]
                continue
            v = _class_value(ps, cl)
            if v is None:
                return None
            a[ps.name] = v
        return a

    def random_calls(self, tool: str, n: int) -> list:
        """Fresh calls for acceptance/evaluation (never used for induction)."""
        specs = self.specs[tool]
        cands = {ps.name: self._cands(ps) for ps in specs}
        out = []
        for _ in range(n):
            a = self._seed(tool, cands)
            for ps in specs:
                if not ps.required and self.rng.random() < 0.5 and cands[ps.name]:
                    a[ps.name] = self.rng.choice(cands[ps.name][:4])
            out.append(a)
        return out

    # ---- campaign ----------------------------------------------------------
    def run(self, budget: int = 100, accept_frac: float = 0.3, tools: list | None = None,
            producer_consumer: bool = True) -> "FuzzResult":
        dev, acc = [], []
        repaired: set = set()
        names = tools or sorted(self.tools)
        for t in names:
            n_acc = max(2, int(budget * accept_frac))
            n0 = len(dev)
            plan = self.plan(t, budget - n_acc)
            n_tg = 0
            if V43 and self.targets.get(t):                   # ef4.3: the unverified cells first, twice each
                cands = {ps.name: self._cands(ps) for ps in self.specs[t]}
                seen = set()
                for b in self.targets[t][:16]:
                    a = self._call_for(t, cands, b)
                    k = json.dumps(a, sort_keys=True, default=str) if a is not None else None
                    if a is None or k in seen:
                        continue
                    seen.add(k)
                    plan += [a, dict(a)]
                    n_tg += 1
                self.targeted[t] = n_tg
            for a in plan:
                o = self.observe(t, a)
                dev.append(o)
                if o.error is not None:                                # input repair driven by the failure
                    for ps in self.specs[t]:
                        ks = self._keyish(ps)
                        if ps.name in a and ks:
                            if V42:                                    # once per value class: one key of every
                                done = (t, ps.name, vclass(a[ps.name]))  # record class, the satisfying one included
                                if done in repaired:
                                    break
                                repaired.add(done)
                                picks = [self.rng.choice(kk) for kk in self.pools.keys_by_cls.values() if kk]
                            else:
                                picks = self.rng.sample(ks, min(2, len(ks)))
                            for k in dict.fromkeys(picks):
                                b = dict(a)
                                b[ps.name] = int(k) if ps.type == "integer" and str(k).isdigit() else k
                                dev.append(self.observe(t, b))
                            break
            if V42:                                     # one description per cell: resolve with the classes just learned
                for o in dev[n0:]:
                    self._featurize(o)
            for a in self.random_calls(t, n_acc):
                acc.append(self.observe(t, a))
        if producer_consumer:
            dev += self._producer_consumer(dev, per_pair=2)
        rel = relevance(dev)
        edges = induce(dev, rel)
        cells: dict = defaultdict(list)
        for o in dev:
            cells[(o.tool, beta_key(coarsen(o.beta, rel.get(o.tool))))].append(o)
        for e in edges:                                                # targeted acceptance per cell
            acc += self._targeted(e, cells.get((e.tool, e.bkey), []))
        if V42:
            edges, dev, acc, rel = self._relearn(edges, dev, acc, rel)
        else:
            accept(edges, acc, self.pools.identity, rel)
        return FuzzResult(edges=edges, dev=dev, acc=acc, n_exec=self.n_exec, t_exec=self.t_exec,
                          identity=sorted(self.pools.identity), rel=rel, targeted=dict(self.targeted))

    def _targeted(self, e: Edge, src: list) -> list:
        """Acceptance calls for one cell: the dev calls again with fresh values, plus (ef4.2) calls chosen so
        that every record predicate of every branch is exercised with both of its polarities: a branch whose
        other side is never sampled cannot be verified."""
        plain = [o for o in src if not o.prep] or src      # a prepared call's fresh record is not in the base state
        out = [self.observe(e.tool, self._resample(o.args, e.tool)) for o in plain[:2]]
        if not V42 or not src:
            return out
        for b in e.branches:
            tmpl = next((o for o in plain if _holds(b["pred"], o.feats)), plain[0])
            for pol, f in b["pred"]:
                if f[0] not in ("sel", "len", "exists"):
                    continue
                for q in ((pol, not pol) if V43 else (pol,)):   # ef4.3: the other side as well, on another record
                    a = self._polar_call(e.tool, tmpl.args, b["pred"], q, f)
                    if a is not None:
                        out.append(self.observe(e.tool, a))
        return out

    def _polar_call(self, tool: str, args: dict, pred: list, pol: bool, f: list):
        """A call of `tool` on another record of the base state that makes conjunct (pol, f) true while the rest
        of `pred` holds; None when the state holds no such record."""
        p = f[1]
        ps = next((x for x in self.specs[tool] if x.name == p), None)
        if ps is None:
            return None
        ks = sorted(set(self._keyish(ps)), key=str) or [str(args.get(p))]   # ef4.3: no key-ish name -> its own value
        fresh = self._fresh_key(ps, ks, vclass(args[p])) if V42 and ks and p in args else None   # same value class
        cands = ks + ([fresh] if fresh is not None else []) + [marker(ps, None), ""]
        rest = [c for c in pred if c[1] != f and not (        # the *other* conjuncts must hold; the flipped one cannot,
            V43 and f[0] == "exists" and c[1][1] == f[1] and c[1][0] in ("len", "sel"))]   # nor can a field of a missing object
        for k in dict.fromkeys(cands):
            a = dict(args)
            a[p] = int(k) if ps.type == "integer" and str(k).isdigit() else k
            feats = frozenset(self._resolve(tool, a, self.base_recs)[1])
            if (tuple(f) in feats) == pol and _holds(rest, feats):
                return a
        return None

    def _profile_picks(self, cls: str, ks: list, n: int) -> list:
        """Up to n records of the class whose states differ most (list lengths, short discrete fields): the
        conditions a split can tell apart have to be present in the development samples."""
        star = [i for i, t in enumerate(cls.split(".")) if t == "*"]
        fields: dict = {}
        for path, (c, f) in self.base_recs.items():
            if (c == cls or c.startswith(cls)) and star:      # a key level of a nested record selects several
                fields.setdefault(str(path[star[-1]]), f)

        def pairs(f: dict) -> set:
            out = set()
            for g, v in f.items():
                if g.startswith("_k") or v is None:
                    continue
                if isinstance(v, tuple):
                    out.add((g, 0 if not v else 1 if len(v) == 1 else 2))
                elif isinstance(v, (bool, str)) and (isinstance(v, bool) or len(v) <= 24):
                    out.add((g, v))
            return out

        cands = [(k, pairs(fields[k])) for k in sorted(dict.fromkeys(map(str, ks)), key=str) if k in fields]
        covered, out = set(), []
        while cands and len(out) < n:
            best = max(cands, key=lambda kp: (len(kp[1] - covered), kp[0]))
            if not best[1] - covered:
                break
            covered |= best[1]
            out.append(best[0])
            cands.remove(best)
        return out

    def _relearn(self, edges: list, dev: list, acc: list, rel: dict) -> tuple:
        """ef4.2: an acceptance sample that contradicts a branch is a counterexample ("predicted != observed
        is new behaviour") -> fold those samples into the cell's dev evidence, redo relevance + induce, and
        re-accept on a fresh batch of calls (bounded to 2 rounds; folded samples are never acceptance again)."""
        rounds = 0
        while True:
            bad = accept(edges, acc, self.pools.identity, rel, collect=True)
            if not bad or rounds >= 2:
                return edges, dev, acc, rel
            rounds += 1
            relearned = {o.tool for o in bad}            # every cell of the tool may be re-partitioned
            drop = {id(o) for o in bad}
            acc = [o for o in acc if id(o) not in drop]
            dev = dev + bad
            rel = relevance(dev)
            edges = induce(dev, rel)
            cells: dict = defaultdict(list)
            for o in dev:
                cells[(o.tool, beta_key(coarsen(o.beta, rel.get(o.tool))))].append(o)
            for e in edges:                                    # fresh acceptance for the re-learned cells
                if e.tool not in relearned:
                    continue
                src = cells.get((e.tool, e.bkey), [])
                acc += self._targeted(e, src)            # fresh acceptance for the re-learned cell

    def _resample(self, args: dict, tool: str) -> dict:
        """The call with other values of the same classes (fresh acceptance).  ef4.2: a record selector keeps
        its `exists` polarity, so the sample lands in the branch it is meant to accept."""
        a = dict(args)
        for ps in self.specs[tool]:
            if ps.name not in a:
                continue
            en = bool(ps.enum)
            cl = vclass(a[ps.name], enum_param=en)
            ks = self._keyish(ps) if V42 else []
            if ks:
                keys = {str(k) for k in ks}
                if str(a[ps.name]) in keys:
                    alts = [k for k in self._ranked_keys(tool, ps, ks)
                            if str(k) != str(a[ps.name]) and vclass(k, enum_param=en) == cl]
                else:
                    f = self._fresh_key(ps, ks, cl)
                    alts = [f] if f is not None and f != a[ps.name] else []
            else:
                alts = [c for c in self._cands(ps) if vclass(c, enum_param=en) == cl and c != a[ps.name]]
            if alts and self.rng.random() < 0.7:
                a[ps.name] = self.rng.choice(alts[:6])
        return a

    def _producer_consumer(self, dev: list, per_pair: int = 2) -> list:
        """Create a record with a producer, then let consumers act on the new key."""
        producers: dict = defaultdict(set)
        consumers: dict = defaultdict(set)
        sample_args: dict = {}
        for o in dev:
            if o.error:
                continue
            for e in o.effs:
                if e.op == "create" and "*" in e.cls.split("."):
                    producers[e.cls].add(o.tool)
                    sample_args.setdefault(o.tool, o.args)
            for k, ts in o.targets.items():
                op, cls, _ = k.split("|")
                for tset in ts:
                    for t in tset:
                        if t[0] == "arg":
                            consumers[cls].add((o.tool, t[1]))
                            sample_args.setdefault((o.tool, t[1]), o.args)
        out = []
        for cls, prods in producers.items():
            for (ctool, p) in sorted(consumers.get(cls, set()))[:4]:
                for ptool in sorted(prods)[:2]:
                    for _ in range(per_pair):
                        env = self.base.model_copy(deep=True)
                        before = records(env)
                        try:
                            self.runtime.run_function(env, ptool, dict(sample_args[ptool]), raise_on_error=False)
                        except Exception:
                            continue
                        after = records(env)
                        new = [e for e in diff(before, after) if e.op == "create" and e.cls == cls]
                        if not new:
                            continue
                        stars = [i for i, t in enumerate(cls.split(".")) if t == "*"]
                        nk = new[0].key[stars[-1]]
                        a = dict(sample_args[(ctool, p)])
                        spec = next((s for s in self.specs[ctool] if s.name == p), None)
                        a[p] = int(nk) if spec is not None and spec.type == "integer" and nk.isdigit() else nk
                        out.append(self.observe(ctool, a, env=env))
        return out


@dataclass
class FuzzResult:
    edges: list
    dev: list
    acc: list
    n_exec: int
    t_exec: float
    identity: list
    rel: dict = field(default_factory=dict)
    targeted: dict = field(default_factory=dict)     # ef4.3: tool -> targeted probes run


# --------------------------------------------------------------------------- induction
def _outcome(obs: list) -> dict:
    slots, targets = {}, {}
    keys = set()
    for o in obs:
        keys |= set(o.slots) | set(o.targets)
    for k in sorted(keys):
        cs = None
        for o in obs:
            for c in o.slots.get(k, []):
                cs = set(c) if cs is None else cs & c
        if cs is not None:
            ex = list(best(cs or {("any",)}))
            op, _cls, fld = k.split("|")
            if op in ("create", "update") and ex[0] == "const" and (fld.startswith("_k") or role_of(fld) == "meta"):
                ex = ["new"]                      # ids/keys/timestamps depend on state, not on arguments
            slots[k] = ex
        ts = None
        for o in obs:
            for t in o.targets.get(k, []):
                ts = set(t) if ts is None else ts & t
        if ts is not None:
            targets[k] = list(best(ts or {("any",)}))
    return {"sig": [list(s) + [] for s in obs[0].sig], "n": len(obs), "slots": slots, "targets": targets,
            "error": all(o.error is not None for o in obs) and not obs[0].sig,
            "noexist": sorted(p for p, a in obs[0].args.items() if _key_str(a) is not None
                              and all(("exists", p) not in o.feats and p in o.args for o in obs))}


def _exact(outcome: dict) -> bool:
    for k, ex in outcome["slots"].items():
        op, cls, fld = k.split("|")
        r = role_of(fld) if fld else "content"
        if r in KEY_ROLES and ex[0] not in DETERMINED:
            return False
    for k, tg in outcome["targets"].items():
        if tg[0] not in ("arg", "fixed"):
            return False
    return True


_KEY_TOKENS = ("id", "path", "file", "channel", "user", "event", "key", "name", "recipient", "url")


def _keyish_name(p: str) -> bool:
    toks = [t for t in re.split(r"[_\W]+", p.lower()) if t]
    return any(t in _KEY_TOKENS for t in toks)


def _branch(obs: list, pred: list) -> dict:
    have = {tuple(f) for _, f in pred}
    params = set(obs[0].args)
    for o in obs[1:]:
        params &= set(o.args)
    for p in sorted(params):
        if _key_str(obs[0].args.get(p)) is None or ("exists", p) in have or (V42 and not _keyish_name(p)):
            continue                 # only identifier-like parameters claim that an object exists
        flags = {("exists", p) in o.feats for o in obs}
        if len(flags) == 1:
            pred = pred + [[flags.pop(), ["exists", p]]]
    by_sig = defaultdict(list)
    for o in obs:
        by_sig[o.sig].append(o)
    outs = [_outcome(v) for _, v in sorted(by_sig.items(), key=lambda kv: -len(kv[1]))]
    reproduced = all(o["n"] >= 2 for o in outs) if len(outs) == 1 else (len(obs) >= 2)
    precision = "exact" if len(outs) == 1 and _exact(outs[0]) else "range"
    return {"pred": pred, "outcomes": outs, "n": len(obs), "reproduced": reproduced, "precision": precision,
            "acc_n": 0, "acc_bad": 0, "status": "candidate"}


def _holds(pred: list, feats: frozenset) -> bool:
    for pol, f in pred:
        if (tuple(f) in feats) != pol:
            return False
    return True


def _split(obs: list, pred: list, depth: int) -> list:
    sigs = {o.sig for o in obs}
    if len(sigs) <= 1 or depth >= 2 or len(obs) < 3:
        return [_branch(obs, pred)]
    dev = [o for i, o in enumerate(obs) if i % 3 != 2]
    hold = [o for i, o in enumerate(obs) if i % 3 == 2]
    if V41:                                             # hold out whole records, not every third observation
        rk = lambda o: tuple(_key_str(o.args.get(p)) for p in sorted(o.sel))
        keys = sorted({rk(o) for o in obs})
        tr = set(keys[0::2])
        dev, hold = [o for o in obs if rk(o) in tr], [o for o in obs if rk(o) not in tr]
        if not dev or not hold:
            dev, hold = [o for i, o in enumerate(obs) if i % 3 != 2], [o for i, o in enumerate(obs) if i % 3 == 2]
    feats = Counter(f for o in dev for f in o.feats)
    # low-cardinality candidates only
    card: dict = defaultdict(set)
    for f in feats:
        if f[0] == "sel":
            card[(f[1], f[2])].add(f[3])
    cands = [f for f in feats if f[0] != "sel" or len(card[(f[1], f[2])]) <= 4]
    best_f, best_score = None, None
    for f in cands:
        a = [o for o in dev if f in o.feats]
        b = [o for o in dev if f not in o.feats]
        if not a or not b:
            continue
        sa, sb = {o.sig for o in a}, {o.sig for o in b}
        narrower = min(len(sa), len(sb)) < len(sigs)
        if not narrower:
            continue
        ha = [o for o in hold if f in o.feats]
        hb = [o for o in hold if f not in o.feats]
        if any(o.sig not in sa for o in ha) or any(o.sig not in sb for o in hb):
            continue                                                  # must not miss held-out results
        if V41:                                          # prefer predicates the held-out records exercise on both sides
            score = ((len(sa) == 1) + (len(sb) == 1), bool(ha) and bool(hb), -(len(sa) + len(sb)),
                     {"len": 2, "exists": 1}.get(f[0], 0))
        else:
            score = (len(sa) == 1) + (len(sb) == 1), -(len(sa) + len(sb)), f[0] == "exists"
        if best_score is None or score > best_score:
            best_f, best_score = f, score
    if best_f is None:
        return [_branch(obs, pred)]
    a = [o for o in obs if best_f in o.feats]
    b = [o for o in obs if best_f not in o.feats]
    return (_split(a, pred + [[True, list(best_f)]], depth + 1)
            + _split(b, pred + [[False, list(best_f)]], depth + 1))


def induce(dev: list, rel: dict | None = None) -> list:
    rel = rel or {}
    groups: dict = defaultdict(list)
    for o in dev:
        groups[(o.tool, beta_key(coarsen(o.beta, rel.get(o.tool))))].append(o)
    edges = []
    for (tool, bk), obs in sorted(groups.items()):
        e = Edge(tool, coarsen(obs[0].beta, rel.get(tool)), bk)
        e.branches = _split(obs, [], 0)
        edges.append(e)
    return edges


# --------------------------------------------------------------------------- prediction
def expr_ok(ex: list, v: Any, args: dict, sel_get, identity) -> bool | None:
    kind = ex[0]
    if kind in ("new", "any"):
        return True
    if kind == "arg":
        a = args.get(ex[1])
        if a is None:
            return False
        if isinstance(a, (list, tuple)):
            return isinstance(v, tuple) and ms(a) == v
        return loose_eq(v, norm(a))
    if kind == "contains":
        a = args.get(ex[1])
        return isinstance(a, str) and isinstance(v, str) and a.strip() in v
    if kind == "state":
        sv = sel_get(ex[1], ex[2])
        return None if sv is UNK else (sv == v or _jkey(sv) == _jkey(v))     # the gate reads state as JSON
    if kind == "self":
        return v in identity
    if kind == "const":
        return v == json.loads(ex[1]) if not isinstance(v, tuple) else _jkey(v) == ex[1]
    if kind == "elems":
        a = args.get(ex[1]) or []
        return isinstance(v, tuple) and set(_jkey(x) for x in v) <= set(_jkey(x) for x in ms(a))
    if kind == "elems_self":                 # ef4.3: the elements the call gives, plus the user themself
        a = args.get(ex[1]) or []
        return isinstance(v, tuple) and set(_jkey(x) for x in ms(a)) <= set(_jkey(x) for x in v) \
            and set(_jkey(x) for x in v) - set(_jkey(x) for x in ms(a)) <= {_jkey(x) for x in identity}
    if kind == "elem1":
        a = args.get(ex[1])
        return isinstance(v, tuple) and len(v) == 1 and loose_eq(v[0], norm(a))
    if kind == "state_elems":
        sv = sel_get(ex[1], ex[2])
        if sv is UNK:
            return None
        return isinstance(v, tuple) and set(_jkey(x) for x in v) <= set(_jkey(x) for x in (sv or ()))
    return True


def match_outcome(outcome: dict, args: dict, effs: list, sel_get, identity) -> bool:
    if [[list(s[0]), s[1]] for s in signature(effs)] != [[list(s[0]), s[1]] for s in outcome["sig"]]:
        return False                       # (list/tuple agnostic: graphs are reloaded from JSON)
    for k, ex in outcome["slots"].items():
        op, cls, fld = k.split("|")
        for e in effs:
            if e.op != op or e.cls != cls:
                continue
            if op == "create":
                if fld not in e.value:
                    continue
                v = e.value[fld]
            elif (e.field or "") != fld:
                continue
            else:
                v = e.value
            if expr_ok(ex, v, args, sel_get, identity) is False:
                return False
    for k, tg in outcome["targets"].items():
        if tg[0] != "arg":
            continue
        op, cls, fld = k.split("|")
        stars = [i for i, t in enumerate(cls.split(".")) if t == "*"]
        for e in effs:
            if e.op == op and e.cls == cls and ((e.field or "") == fld or op == "delete"):
                if _key_str(args.get(tg[1])) != e.key[stars[tg[2]]]:
                    return False
    return True


def obs_sel_get(o: Obs):
    def get(p, g):
        if p not in o.sel:
            return UNK
        return o.sel[p][2].get(g, UNK)
    return get


def branches_for(edge, feats: frozenset | None) -> list:
    """Branches applicable to a call; feats=None means state unknown -> all branches."""
    if feats is None:
        return list(edge.branches if isinstance(edge, Edge) else edge["branches"])
    brs = edge.branches if isinstance(edge, Edge) else edge["branches"]
    return [b for b in brs if _holds(b["pred"], feats)]


def accept(edges: list, acc: list, identity: set = frozenset(), rel: dict | None = None,
           collect: bool = False) -> list:
    """Independent acceptance: a branch becomes Verified only with zero mismatches.
    collect=True additionally returns the observations that contradicted some branch (ef4.2)."""
    rel = rel or {}
    by = {(e.tool, e.bkey): e for e in edges}
    bad: list = []
    for o in acc:
        e = by.get((o.tool, beta_key(coarsen(o.beta, rel.get(o.tool)))))
        if e is None:
            continue
        for b in branches_for(e, o.feats):
            b["acc_n"] += 1
            if not any(match_outcome(oc, o.args, o.effs, obs_sel_get(o), identity) for oc in b["outcomes"]):
                b["acc_bad"] += 1
                if collect:
                    bad.append(o)
    for e in edges:
        acc_o = [o for o in acc if o.tool == e.tool and beta_key(coarsen(o.beta, rel.get(o.tool))) == e.bkey] \
            if V41 else []
        for b in e.branches:
            # verified = no mismatch in acceptance, and either reproduced while learning or (ef4.2) seen at
            # least twice in independent acceptance calls
            if b["acc_bad"] == 0 and b["acc_n"] >= 1 and (b["reproduced"] or (V42 and b["acc_n"] >= 2)):
                if V41 and not _exercised(b, acc_o):
                    continue                            # a sel/len predicate never seen with its opposite value
                b["status"] = "verified"
            elif b["acc_bad"] > 0:
                b["status"] = "rejected"
    return bad


def _exercised(branch: dict, acc_o: list) -> bool:
    """ef4.1: every sel/len predicate of the branch must have been exercised with its *opposite* polarity by
    the acceptance observations of the same edge (i.e. the split was reproduced on held-out calls); otherwise
    the split is untested and the branch stays a candidate."""
    for pol, f in branch["pred"]:
        if f[0] in ("sel", "len") and not any((tuple(f) in o.feats) != bool(pol) for o in acc_o):
            return False
    return True

