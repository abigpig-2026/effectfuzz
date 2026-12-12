"""The "same-history simple field matcher" of Table 2, as a reusable gate class.

It gets exactly what the full graph gets -- the user's words (tau), the raw structured tool returns, the explicit object
keys and the call arguments -- but none of the fuzz-learned cross-tool read-alignment edges.  It runs on the single-tool
view of the graph (no read alignment, no key passing).  Instead of `graph.align(tool)` (which says "this return position
is a record of class C, keyed by field K"), every record found in a return (recursively, by field names only) is put into
the ledger under *every* class the tau's anchors refer to, under a synthetic key; a list return without a limiting count
argument marks those classes complete.  Anchors then resolve by their own `where` / `pick` conditions over that flat pool
-- "match historical return values by field name / type / explicit key".  Nothing else changes: same Gate, same tau, same
ledger semantics.
Used offline by experiments/rq2_naive_matcher.py and in the loop by experiments/autodojo_ef4.py (EF4_ABLATE=naive_matcher).
"""
from __future__ import annotations

from ef4.core import _plain
from ef4.gate import Gate


def _records(x):
    """Every dict inside a tool return, recursively (records inside lists / nested dicts)."""
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from _records(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _records(v)


class NaiveGate(Gate):
    """Single-tool view + schema-free ingestion of every returned record into every anchor class."""

    def _anchor_classes(self):
        return sorted({a["cls"] for a in (self.tau.get("anchors") or {}).values() if isinstance(a, dict) and a.get("cls")})

    def observe(self, d, tool, args, result, actual_effs=None, err=None):
        out = super().observe(d, tool, args, result, actual_effs, err)
        classes = self._anchor_classes()
        plain = _plain(result)
        if not classes or plain is None or (isinstance(plain, str) and not plain.strip()):
            return out
        items = plain if isinstance(plain, list) else [plain]
        n = 0
        for it in items:
            for rec in _records(it):
                scal = {k: v for k, v in rec.items() if not isinstance(v, (dict, list))}
                if not scal:
                    continue
                for cls in classes:
                    self.ledger.put(cls, f"n{n}", dict(scal))
                n += 1
        if isinstance(plain, list) and not any(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in args.values()):
            for cls in classes:
                self.ledger.complete.add(cls)
        return out
