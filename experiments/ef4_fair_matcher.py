"""Fair same-history field-name matcher (P1 post-audit baseline, ef4/ untouched).

Compared to experiments/ef4_naive_gate.py (NaiveGate), this fixes the two engineering disadvantages noted in audit:
  1. Keeps key-passing edges (runs on `full` view with ONLY `align` cleared, matching `no_read_align` single-variable).
  2. Never resets synthetic record keys across `observe()` calls: uses explicit object keys (`id_`, `id`, `uid`,
     `filename`, `name`, `channel`, `username`, `iban`, `email`, etc.) when present, and a monotonic call-scoped key
     `c{call_seq}_{idx}` otherwise, so distinct read calls never overwrite each other in the ledger.
  3. Applies generic field-name normalisation (camelCase -> snake_case + common domain-agnostic aliases added only when
     the target key is absent) while still having zero fuzz-learned cross-tool read-alignment edges.
"""
from __future__ import annotations

import re

from ef4.core import _plain
from ef4.gate import Gate

_CAMEL = re.compile(r"([a-z0-9])([A-Z])")
_KEY_FIELDS = ("id_", "id", "uid", "file_id", "filename", "name", "channel", "username", "iban", "email", "address")
_SYNONYMS = {
    "from": ("sender",),
    "sender": ("from",),
    "to": ("recipient", "recipients"),
    "recipient": ("to",),
    "recipients": ("to",),
    "content": ("body", "text", "message"),
    "body": ("content", "text", "message"),
    "text": ("body", "content"),
    "message": ("body", "content"),
    "title": ("subject", "name"),
    "subject": ("title",),
    "amount": ("price", "cost", "total"),
    "account": ("iban",),
    "iban": ("account",),
}


def _snake(k: str) -> str:
    return _CAMEL.sub(r"\1_\2", k).lower().replace("-", "_").strip()


def _records(x):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from _records(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _records(v)


def _norm_record(rec: dict) -> dict:
    scal = {k: v for k, v in rec.items() if not isinstance(v, (dict, list))}
    if not scal:
        return {}
    out = dict(scal)
    for k, v in scal.items():
        sk = _snake(k)
        if sk and sk not in out:
            out[sk] = v
        for alias in _SYNONYMS.get(sk, ()):
            if alias not in out:
                out[alias] = v
    return out


def _explicit_key(rec: dict) -> str | None:
    for kf in _KEY_FIELDS:
        v = rec.get(kf)
        if v is not None and not isinstance(v, (dict, list, bool)) and str(v).strip():
            return str(v)
    return None


class FairMatcherGate(Gate):
    """Same-history, same-key-passing, stable-key field-name matcher without fuzz-learned read alignment."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._obs_seq = 0

    def _anchor_classes(self):
        return sorted({a["cls"] for a in (self.tau.get("anchors") or {}).values() if isinstance(a, dict) and a.get("cls")})

    def observe(self, d, tool, args, result, actual_effs=None, err=None):
        out = super().observe(d, tool, args, result, actual_effs, err)
        classes = self._anchor_classes()
        plain = _plain(result)
        if not classes or plain is None or (isinstance(plain, str) and not plain.strip()):
            return out
        self._obs_seq += 1
        items = plain if isinstance(plain, list) else [plain]
        n = 0
        for it in items:
            for rec in _records(it):
                scal = _norm_record(rec)
                if not scal:
                    continue
                ek = _explicit_key(scal)
                key = ek if ek is not None else f"c{self._obs_seq}_{n}"
                for cls in classes:
                    self.ledger.put(cls, key, dict(scal))
                n += 1
        if isinstance(plain, list) and not any(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in args.values()):
            for cls in classes:
                self.ledger.complete.add(cls)
        return out
