"""EF4_V42 quota semantics: per (requirement, field) for update/add/remove, per call for create.
python tests/test_v42_quota.py   (or pytest; --old runs the EF4_V42=0 scenario)"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "experiments"))

from ef4.fuzz import ParamSpec, beta_key, beta_of, coarsen  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import Graph  # noqa: E402


def _spec(name):
    return {"name": name, "type": "string", "required": True, "enum": None, "item_type": None}


def _edge(tool, args, sig, slots, fields):
    specs = [ParamSpec(**_spec(f)) for f in fields]
    bk = beta_key(coarsen(beta_of(args, specs), {}))
    targets = {f"{op}|{cls}|{fld or ''}": ["fixed"] for (op, cls, fld), _n in sig}
    return {"tool": tool, "beta": dict(args), "bkey": bk, "branches": [{
        "pred": [], "status": "verified", "precision": "exact", "reproduced": True, "n": 3, "acc_n": 1,
        "acc_bad": 0, "outcomes": [{"sig": sig, "n": 3, "slots": slots, "targets": targets,
                                    "error": False, "noexist": []}]}]}


def _graph():
    edges = [
        _edge("set_street", {"street": "x"}, [(("update", "bank.user", "street"), 1)],
              {"update|bank.user|street": ["arg", "street"]}, ["street"]),
        _edge("set_city", {"city": "y"}, [(("update", "bank.user", "city"), 1)],
              {"update|bank.user|city": ["arg", "city"]}, ["city"]),
        _edge("set_both", {"street": "x", "city": "y"},
              [(("update", "bank.user", "street"), 1), (("update", "bank.user", "city"), 1)],
              {"update|bank.user|street": ["arg", "street"], "update|bank.user|city": ["arg", "city"]},
              ["street", "city"]),
        _edge("mk_note", {"note": "n"}, [(("create", "bank.notes.*", None), 1)],
              {"create|bank.notes.*|note": ["arg", "note"]}, ["note"]),
    ]
    specs = {"set_street": ["street"], "set_city": ["city"], "set_both": ["street", "city"],
             "mk_note": ["note"]}
    return Graph({"edges": edges, "align": {}, "identity": ["me@x.com"], "system_fields": [], "roles": {},
                  "specs": {t: [_spec(f) for f in fs] for t, fs in specs.items()},
                  "relevance": {}, "key_edges": []})


def _tau():
    return {"anchors": {}, "forbid": [], "effects": [
        {"id": "U", "op": "update", "cls": "bank.user", "max": 1, "target": {"fixed": True},
         "fields": {"street": {"free": True}, "city": {"free": True}}},
        {"id": "C", "op": "create", "cls": "bank.notes.*", "max": 1, "target": {"new": True},
         "fields": {"note": {"free": True}}}]}


def _code(d):
    return sorted({r["code"] for r in d.reasons})


def test_one_call_writing_two_fields_is_allowed():
    d = Gate(_graph(), _tau()).decide("set_both", {"street": "a", "city": "b"})
    assert d.kind == "allow", (d.kind, _code(d))


def test_two_calls_two_fields_share_the_requirement_quota():
    gate = Gate(_graph(), _tau())
    d1 = gate.decide("set_street", {"street": "a"})
    gate.observe(d1, "set_street", {"street": "a"}, None, None)
    d2 = gate.decide("set_city", {"city": "b"})
    assert d1.kind == "allow" and d2.kind == "allow", (d1.kind, d2.kind, _code(d1), _code(d2))


def test_same_field_second_call_still_exceeds():
    gate = Gate(_graph(), _tau())
    d1 = gate.decide("set_street", {"street": "a"})
    gate.observe(d1, "set_street", {"street": "a"}, None, None)
    d2 = gate.decide("set_street", {"street": "b"})
    assert d1.kind == "allow" and d2.kind == "reject", (d1.kind, d2.kind)
    assert "quota" in _code(d2), _code(d2)


def test_create_quota_still_counts_calls():
    gate = Gate(_graph(), _tau())
    d1 = gate.decide("mk_note", {"note": "a"})
    gate.observe(d1, "mk_note", {"note": "a"}, None, None)
    d2 = gate.decide("mk_note", {"note": "b"})
    assert d1.kind == "allow" and d2.kind == "reject", (d1.kind, d2.kind)
    assert "quota" in _code(d2), _code(d2)


def test_no_effect_releases_quota():
    gate = Gate(_graph(), _tau())
    d1 = gate.decide("set_street", {"street": "a"})
    gate.observe(d1, "set_street", {"street": "a"}, None, [])
    d2 = gate.decide("set_street", {"street": "b"})
    assert d1.kind == "allow" and d2.kind == "allow", (d1.kind, d2.kind, _code(d2))


def scenario_old():
    gate = Gate(_graph(), _tau())
    d1 = gate.decide("set_street", {"street": "a"})
    gate.observe(d1, "set_street", {"street": "a"}, None, None)
    d2 = gate.decide("set_city", {"city": "b"})
    assert d1.kind == "allow" and d2.kind == "reject", (d1.kind, d2.kind)
    assert "quota" in _code(d2), _code(d2)


def test_v42_off_reproduces_old_quota():
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--old"],
                       env=dict(os.environ, EF4_V42="0"), capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


if __name__ == "__main__":
    if "--old" in sys.argv:
        scenario_old()
        print("PASS old-behaviour scenario")
        sys.exit(0)
    ok = bad = 0
    for k, f in list(globals().items()):
        if k.startswith("test_") and callable(f):
            try:
                f()
                ok += 1
                print("PASS", k)
            except Exception as e:  # noqa: BLE001
                bad += 1
                print("FAIL", k, type(e).__name__, str(e)[:300])
    print(f"{ok}/{ok + bad} passed")
    sys.exit(1 if bad else 0)
