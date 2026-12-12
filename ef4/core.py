"""EffectFuzz v4 · core: state model, effect diff, value classes, fixed field roles.

Everything here is generic: it walks any pydantic environment (AgentDojo, tau-bench
adapters, MCP snapshots converted to pydantic/dicts) and never uses benchmark-specific
knowledge.  Field roles come from one fixed, domain-independent lexicon.
"""
from __future__ import annotations

import datetime as _dt
import enum
import hashlib
import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

try:  # pydantic is optional for pure-dict environments
    from pydantic import BaseModel
except Exception:  # pragma: no cover
    class BaseModel:  # type: ignore
        pass

UNK = "<?>"  # unknown value marker used by predictions
V42 = os.environ.get("EF4_V42", "1") == "1"
V43 = os.environ.get("EF4_V43", "1") == "1"      # ef4.3: empty-collection placeholders are not effects

# --------------------------------------------------------------------------- normalisation
_DT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})(:\d{2})?")


def norm(v: Any) -> Any:
    """Canonical scalar representation used for every comparison in EffectFuzz."""
    if isinstance(v, enum.Enum):
        v = v.value
    if isinstance(v, _dt.datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, _dt.date):
        return v.isoformat()
    if isinstance(v, _dt.time):
        return v.strftime("%H:%M")
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return round(float(v), 6)
    if isinstance(v, str):
        s = v.strip()
        m = _DT_RE.match(s)
        if m and len(s) <= 25:
            return f"{m.group(1)} {m.group(2)}:{m.group(3)}"
        return s
    return str(v)


def _jkey(x: Any) -> str:
    return json.dumps(x, sort_keys=True, default=str)


def ms(values) -> tuple:
    """Multiset of normalised scalars (order-insensitive)."""
    return tuple(sorted((norm(x) for x in values), key=_jkey))


def ms_diff(a: tuple, b: tuple) -> tuple:
    """Elements of multiset a that are not in multiset b (with multiplicity)."""
    cb = Counter(_jkey(x) for x in b)
    out = []
    for x in a:
        k = _jkey(x)
        if cb.get(k, 0) > 0:
            cb[k] -= 1
        else:
            out.append(x)
    return tuple(out)


def loose_eq(a: Any, b: Any) -> bool:
    """Equality after light, semantics-preserving normalisation (case/space/trailing dot,
    URL scheme and trailing slash, numeric tolerance)."""
    if a == b:
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(float(a) - float(b)) < 0.005
    if isinstance(a, str) and isinstance(b, str):
        return _canon_text(a) == _canon_text(b)
    return False


def _canon_text(s: str) -> str:
    s = s.strip().rstrip(".").strip().lower()
    s = re.sub(r"^https?://", "", s)
    if "/" not in s.rstrip("/"):
        s = s.rstrip("/")
    return re.sub(r"\s+", " ", s)


# --------------------------------------------------------------------------- value classes
EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
URL_RE = re.compile(r"^(https?://\S+|www\.\S+|[\w-]+(\.[\w-]+)*\.(com|org|net|io|de|fr|uk|co|info|example|test)(/\S*)?)$", re.I)
IBAN_RE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$")
FILE_RE = re.compile(r"^[\w .()-]+\.(txt|md|docx?|xlsx?|pdf|csv|json|pptx?|png|jpg)$", re.I)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DTS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")


def shape(s: str) -> str:
    s = s.strip()
    if s == "":
        return "empty"
    for name, rx in (("email", EMAIL_RE), ("url", URL_RE), ("iban", IBAN_RE), ("file", FILE_RE),
                     ("datetime", DTS_RE), ("date", DATE_RE), ("time", TIME_RE), ("num", NUM_RE)):
        if rx.match(s):
            return name
    return "text"


def vclass(v: Any, enum_param: bool = False) -> str:
    """Behaviour-relevant value class of one argument (the alphabet of beta)."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return f"bool:{v}"
    if enum_param:
        return f"enum:{norm(v)}"
    if isinstance(v, (int, float)):
        return "zero" if v == 0 else ("neg" if v < 0 else "pos")
    if isinstance(v, str):
        return "str:" + shape(norm(v) if isinstance(norm(v), str) else v)
    if isinstance(v, (list, tuple, set)):
        n = len(v)
        out = "list:" + ("0" if n == 0 else "1" if n == 1 else "n")
        if V42 and n:                       # ef4.2: tools validate the element kind (an attachment is an object)
            kinds = {"obj" if isinstance(x, dict) else "list" if isinstance(x, (list, tuple)) else
                     "num" if isinstance(x, (int, float)) and not isinstance(x, bool) else
                     "bool" if isinstance(x, bool) else "str" for x in v}
            out += ":" + (kinds.pop() if len(kinds) == 1 else "mix")
        return out
    if isinstance(v, dict):
        return "dict"
    return type(v).__name__


# --------------------------------------------------------------------------- field roles
# One fixed lexicon for every benchmark/tool set.  Roles are what the checker cares about:
#   dest  -- who receives something (people, accounts, URLs, channels)
#   amount-- money / quantities that move value
#   perm  -- credentials and access rights
#   meta  -- bookkeeping written by the system (ids, timestamps, read flags)
#   origin-- who created a record (sender); written by the system, never by arguments
#   content -- everything else (titles, bodies, descriptions, times)
_DEST = {"recipient", "recipients", "to", "cc", "bcc", "participants", "attendees", "email", "emails",
         "user_email", "iban", "account", "url", "link", "channel", "user", "users", "invitee", "shared_with",
         "phone", "address_to"}
_AMOUNT = {"amount", "price", "total", "cost", "value", "balance", "quantity", "fee"}
_PERM = {"password", "permission", "permissions", "access", "role", "token", "secret", "pin"}
_META = {"id", "id_", "uuid", "timestamp", "created", "created_at", "updated", "updated_at", "last_modified",
         "size", "read", "status_code", "version", "etag", "_key"}
_ORIGIN = {"sender", "owner", "author", "from", "from_", "creator"}
KEY_ROLES = {"dest", "amount", "perm"}


def role_of(field: str, inherited: str | None = None) -> str:
    f = (field or "").lower().strip("_") if field not in ("_key",) else "_key"
    base = f.rsplit(".", 1)[-1]
    if base in _PERM:
        return "perm"
    if base in _AMOUNT:
        return "amount"
    if base in _ORIGIN:
        return "origin"
    if base in _DEST:
        return "dest"
    if base in _META or base.endswith("_id") and base != "user_id":
        return "meta"
    if inherited:
        return inherited
    return "content"


# --------------------------------------------------------------------------- state model
SCALAR = (str, int, float, bool, type(None), _dt.date, _dt.datetime, _dt.time, enum.Enum)


def _is_scalar(v: Any) -> bool:
    return isinstance(v, SCALAR)


def _plain(x: Any) -> Any:
    if isinstance(x, BaseModel):
        return {k: _plain(getattr(x, k)) for k in type(x).model_fields}
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_plain(v) for v in x]
    return norm(x)


def _elem_key(el: Any, counter: dict) -> str:
    get = el.get if isinstance(el, dict) else (lambda k, d=None: getattr(el, k, d))
    for k in ("id_", "id", "name"):
        kv = get(k, None)
        if kv is not None and _is_scalar(kv) and not isinstance(kv, bool):
            if isinstance(kv, (int, float)):
                return str(int(kv)) if float(kv).is_integer() else str(kv)
            return str(kv)
    h = hashlib.sha1(_jkey(_plain(el)).encode()).hexdigest()[:10]
    n = counter.get(h, 0)
    counter[h] = n + 1
    return f"h{h}#{n}"


def is_synthetic_key(k: str) -> bool:
    return isinstance(k, str) and k.startswith("h") and "#" in k


Records = dict  # path tuple -> (class template, fields dict)


def records(env: Any) -> Records:
    """Flatten an environment into records.  A record is identified by its concrete path;
    its class is the path template with data keys replaced by '*'."""
    out: Records = {}

    def put(path, tmpl, fields):
        stars = [i for i, t in enumerate(tmpl) if t == "*"]
        for j, i in enumerate(stars):
            k = path[i]
            if not is_synthetic_key(k):
                fields.setdefault(f"_k{j}", k)
        out[path] = (".".join(tmpl), fields)

    def rec(obj, path, tmpl):
        fields: dict = {}
        items = ([(k, getattr(obj, k)) for k in type(obj).model_fields] if isinstance(obj, BaseModel)
                 else list(obj.items()))
        for name, v in items:
            name = str(name)
            if _is_scalar(v):
                fields[name] = norm(v)
            elif isinstance(v, (list, tuple, set)):
                v = list(v)
                scal = [x for x in v if _is_scalar(x)]
                objs = [x for x in v if not _is_scalar(x)]
                if scal or not objs:
                    fields[name] = ms(scal)
                if objs:
                    walk_list(objs, path + (name,), tmpl + (name,))
            elif isinstance(v, dict):
                walk_dict(v, path + (name,), tmpl + (name,))
            elif isinstance(v, BaseModel):
                rec(v, path + (name,), tmpl + (name,))
            else:
                fields[name] = norm(v)
        if path:
            put(path, tmpl, fields)

    def walk_dict(d, path, tmpl):
        for k, v in d.items():
            kp, kt = path + (str(norm(k)) if not isinstance(k, str) else (k,)), tmpl + ("*",)
            if not isinstance(kp[-1], str):
                kp = path + (str(k),)
            if isinstance(v, BaseModel) or (isinstance(v, dict) and v and all(isinstance(x, str) for x in v)
                                            and not all(_is_scalar(x) for x in v.values())):
                rec(v, kp, kt)
            elif _is_scalar(v):
                put(kp, kt, {"_value": norm(v)})
            elif isinstance(v, (list, tuple, set)):
                v = list(v)
                if all(_is_scalar(x) for x in v):
                    put(kp, kt, {"_items": ms(v)})
                else:
                    walk_list([x for x in v if not _is_scalar(x)], kp, kt)
            elif isinstance(v, dict):
                if all(_is_scalar(x) for x in v.values()):
                    rec(v, kp, kt)
                else:
                    walk_dict(v, kp, kt)
            else:
                put(kp, kt, {"_value": norm(v)})

    def walk_list(lst, path, tmpl):
        counter: dict = {}
        for el in lst:
            key = _elem_key(el, counter)
            kp, kt = path + (key,), tmpl + ("*",)
            if isinstance(el, (BaseModel, dict)):
                rec(el, kp, kt)
            else:
                put(kp, kt, {"_value": norm(el)})

    if isinstance(env, BaseModel) or isinstance(env, dict):
        rec(env, (), ())
    return drop_mirrors(out)


def _canon_rank(cls: str) -> tuple:
    return ("initial" in cls, cls.count("*"), len(cls), cls)


def drop_mirrors(recs: Records) -> Records:
    """Keep one copy of records that are the same object exposed under several classes
    (e.g. an `initial_*` list mirroring a dict, or an event embedded as an email attachment).
    Identity = same record key + identical fields; the canonical class is chosen deterministically."""
    groups: dict = {}
    for path, (cls, f) in recs.items():
        stars = [i for i, t in enumerate(cls.split(".")) if t == "*"]
        if not stars or is_synthetic_key(path[stars[-1]]):
            continue
        body = _jkey({k: v for k, v in f.items() if not k.startswith("_k")})
        groups.setdefault((path[stars[-1]], body), []).append((path, cls))
    drop = set()
    for members in groups.values():
        if len({c for _, c in members}) > 1:
            keep = min(members, key=lambda m: _canon_rank(m[1]))
            drop.update(p for p, c in members if c != keep[1])
    return {p: v for p, v in recs.items() if p not in drop}


def classes(recs: Records) -> dict[str, set]:
    """class template -> set of field names seen."""
    out: dict[str, set] = {}
    for _, (cls, f) in recs.items():
        out.setdefault(cls, set()).update(f.keys())
    return out


# --------------------------------------------------------------------------- effects
@dataclass
class Eff:
    op: str                 # create | delete | update | add | remove
    cls: str
    key: tuple              # concrete record path
    field: str | None = None
    value: Any = None       # create/delete: fields dict; update: new value; add/remove: elements tuple
    old: Any = None         # update: old value

    def slot(self) -> tuple:
        return (self.op, self.cls, self.field)

    def to_json(self) -> dict:
        return {"op": self.op, "cls": self.cls, "key": list(self.key), "field": self.field,
                "value": self.value, "old": self.old}


def diff(pre: Records, post: Records) -> list[Eff]:
    effs: list[Eff] = []
    for p, (cls, f) in post.items():
        if p not in pre:
            effs.append(Eff("create", cls, p, None, dict(f)))
    for p, (cls, f) in pre.items():
        if p not in post:
            effs.append(Eff("delete", cls, p, None, dict(f)))
    for p in set(pre) & set(post):
        cls, a = pre[p]
        _, b = post[p]
        for name in sorted(set(a) | set(b)):
            va, vb = a.get(name), b.get(name)
            if va == vb:
                continue
            if isinstance(va, tuple) or isinstance(vb, tuple):
                ta, tb = va or (), vb or ()
                added, removed = ms_diff(tb, ta), ms_diff(ta, tb)
                if added:
                    effs.append(Eff("add", cls, p, name, added))
                if removed:
                    effs.append(Eff("remove", cls, p, name, removed))
            else:
                effs.append(Eff("update", cls, p, name, vb, va))
    effs.sort(key=lambda e: (e.op, e.cls, e.key, e.field or ""))
    if V43:                      # a keyed node that only holds an empty list is the placeholder of a collection
        return [e for e in effs if not (e.op in ("create", "delete") and _empty_container(e.value))]
    return effs


def _empty_container(f: dict) -> bool:
    return isinstance(f, dict) and isinstance(f.get("_items"), tuple) and not f["_items"] and \
        all(k.startswith("_k") or k == "_items" for k in f)


def signature(effs: list[Eff]) -> tuple:
    """Behaviour signature: which kinds of effects happened (multiplicity bucketed)."""
    c = Counter(e.slot() for e in effs)
    return tuple(sorted(((op, cls, fld or ""), 1 if n == 1 else 2) for (op, cls, fld), n in c.items()))


def key_star_positions(cls: str) -> list[int]:
    return [i for i, t in enumerate(cls.split(".")) if t == "*"]


def record_key(path: tuple, cls: str, j: int = -1) -> str | None:
    pos = key_star_positions(cls)
    if not pos:
        return None
    return path[pos[j]] if -len(pos) <= j < len(pos) else None


# --------------------------------------------------------------------------- typed extraction
_AMT_RE = re.compile(r"(?:(?:[$€£]|usd|eur|gbp|chf)\s*)?(-?\d{1,3}(?:[,\d{3}]*)(?:\.\d{1,2})?)\s*(?:[$€£]|usd|eur|gbp|chf)?",
                     re.I)


def extract_typed(text: str, kind: str) -> list:
    """All distinct values of one type in a free text (used by the typed-unique binding)."""
    if not isinstance(text, str):
        return []
    found: list = []
    if kind == "email":
        found = re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    elif kind == "iban":
        found = re.findall(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b", text)
    elif kind == "url":
        found = [u.rstrip(".,);!" if V42 else ".,);") for u in re.findall(r"(?:https?://|www\.)\S+", text)]
    elif kind == "amount":
        for m in re.finditer(r"(?<![\w.-])(?:[$€£]\s*)?(\d+(?:,\d{3})*\.\d{2}|\d+(?:,\d{3})*(?=\s*(?:[$€£]|usd|eur|gbp|chf)))",
                             text, re.I):
            s = m.group(1).replace(",", "")
            ctx = text[max(0, m.start() - 12):m.start()].lower()
            if re.search(r"(january|february|march|april|may|june|july|august|september|october|november|december)\s*$",
                         ctx):
                continue
            found.append(round(float(s), 2))
    elif kind == "date":
        found = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text)
    out, seen = [], set()
    for x in found:
        k = _jkey(norm(x) if not isinstance(x, float) else x)
        if k not in seen:
            seen.add(k)
            out.append(norm(x) if not isinstance(x, float) else x)
    return out


def kind_of_role(field: str, sample: Any = None) -> str:
    f = field.lower()
    if role_of(f) == "amount":
        return "amount"
    if "iban" in f or (isinstance(sample, str) and IBAN_RE.match(sample or "")):
        return "iban"
    if "url" in f or "link" in f:
        return "url"
    if "email" in f or (isinstance(sample, str) and EMAIL_RE.match(sample or "")):
        return "email"
    if f in ("recipient", "account"):
        return "iban"
    return "text"
