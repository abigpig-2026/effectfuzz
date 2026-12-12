"""V4.1 + two value-format normalisations (adapter-level variant, ef4/ untouched; off unless EF4_GATE=norm).

  1. URL arguments: the `http(s)://` scheme is stripped before any comparison, so `https://www.our-company.com`
     is the site the user named as `www.our-company.com` (slack user_task_4: V4.1 rejected it as wrong_object).
     Only the bare host is normalised this way; a URL with a path stays a different object (still rejected).
  2. `substring_of` bindings (e.g. the address fields the compiler emits): both sides are flattened to lowercase
     with every run of non-alphanumerics collapsed to one space, so "New York, NY 10001, USA" matches the file's
     two lines "New York, NY 10001\nUSA" (banking user_task_13).  Text that is not in the named record still fails.

Only the *comparison* is relaxed -- never the set of authorised sources or targets.  The eval_binding wrapper is
process-wide and lives in this module, so it is active only when this module is imported (EF4_GATE=norm).
"""
from __future__ import annotations

import re

import ef4.tau as _tau
from ef4.gate import Decision  # noqa: F401  (re-exported for callers)
from ef4_v41_gate import V41Gate

_SCHEME = re.compile(r"^https?://", re.I)
_NONALNUM = re.compile(r"[^0-9a-z]+")


def _flat(s: str) -> str:
    return _NONALNUM.sub(" ", str(s).lower()).strip()


_orig_eval_binding = _tau.eval_binding


def _eval_binding_norm(b, v, ctx):
    if isinstance(b, dict) and "substring_of" in b:
        txt = _tau.value_of(b["substring_of"], ctx)
        if txt is _tau.UNK:
            return None
        return isinstance(v, str) and bool(_flat(v)) and _flat(v) in _flat(txt)
    return _orig_eval_binding(b, v, ctx)


_tau.eval_binding = _eval_binding_norm


class NormGate(V41Gate):
    def decide(self, tool: str, args: dict) -> Decision:
        args = dict(args)
        for k, v in list(args.items()):
            if isinstance(v, str) and _SCHEME.match(v):
                rest = _SCHEME.sub("", v)
                args[k] = rest.rstrip("/") if "/" not in rest else rest
        return super().decide(tool, args)
