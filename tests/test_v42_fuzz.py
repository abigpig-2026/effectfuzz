"""ef4.2 fuzzing-fix tests.   python tests/test_v42_fuzz.py   (or pytest)"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pydantic import BaseModel  # noqa: E402

from ef4.core import records  # noqa: E402
from ef4.fuzz import Fuzzer, accept, induce, relevance  # noqa: E402


class Account(BaseModel):
    first_name: str = "Emma"
    last_name: str = "Johnson"
    street: str = "Apple Street 1"
    city: str = "Cupertino"


class Env(BaseModel):
    user_account: Account


class Args(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    street: str | None = None
    city: str | None = None


class Tool:
    def __init__(self):
        self.name = "update_user_info"
        self.parameters = Args


class Rt:
    def run_function(self, env, tool, args, raise_on_error=False):
        for k, v in args.items():
            if v is not None:
                setattr(env.user_account, k, v)
        return "ok", None


def fuzzer():
    return Fuzzer([Tool()], Rt(), Env(user_account=Account()), seed=0)


# --------------------------------------------------------------------------- fixed-target guard
def test_fixed_target_same_value_write_recorded():
    fz = fuzzer()
    env = Env(user_account=Account())
    pre = records(env)
    env.user_account.street = "New Street 5"          # visible write; the city arg equals the current value
    o = fz.make_obs("update_user_info", {"street": "New Street 5", "city": "Cupertino"}, pre,
                    records(env), "ok", None)
    got = {(e.op, e.field) for e in o.effs}
    assert ("update", "street") in got and ("update", "city") in got, got
    assert ("arg", "city") in o.slots["update|user_account|city"][0]
    assert ("fixed", "user_account") in o.targets["update|user_account|city"][0]


def test_fixed_target_known_from_earlier_call():
    fz = fuzzer()
    env = Env(user_account=Account())
    pre = records(env)
    env.user_account.city = "New York"                # visible write first: the fixed target class is learned
    fz.make_obs("update_user_info", {"city": "New York"}, pre, records(env), "ok", None)
    o = fz.make_obs("update_user_info", {"street": "Apple Street 1", "city": "Cupertino"}, pre, records(env),
                    "ok", None)                       # both args equal the current values: diff shows nothing
    got = {(e.op, e.field) for e in o.effs}
    assert got == {("update", "street"), ("update", "city")}, got


# --------------------------------------------------------------------------- mismatch relearn
def test_mismatch_relearn_verifies():
    fz = fuzzer()
    env = Env(user_account=Account())
    pre = records(env)
    dev = [fz.make_obs("update_user_info", {"street": "Apple Street 1", "city": "Cupertino"},
                       pre, records(env), "x", "boom") for _ in range(3)]   # dev only ever saw the failure
    rel = relevance(dev)
    edges = induce(dev, rel)
    accept(edges, [], fz.pools.identity, rel)
    assert edges[0].branches[0]["outcomes"][0]["error"] is True
    acc = []
    for street in ("New Street A", "New Street B"):     # acceptance contradicts the error-only outcome
        env2 = Env(user_account=Account())
        pre2 = records(env2)
        env2.user_account.street = street
        acc.append(fz.make_obs("update_user_info", {"street": street, "city": "Cupertino"}, pre2,
                               records(env2), "ok", None))
    edges2, dev2, acc2, rel2 = fz._relearn(edges, dev, acc, rel)
    br = edges2[0].branches[0]
    assert br["status"] == "verified", br
    assert br["acc_bad"] == 0 and br["acc_n"] >= 1, (br["acc_n"], br["acc_bad"])
    writes = {(e.op, e.field) for o in dev2 for e in o.effs}
    assert {("update", "street"), ("update", "city")} <= writes, writes
    assert all(id(x) not in {id(o) for o in acc} for x in acc2)


# --------------------------------------------------------------------------- dev sampling (v4.2)
def test_plan_masks_doubled_with_markers():
    fz = fuzzer()
    calls = fz.plan("update_user_info", 200)
    groups = Counter(tuple(sorted(c)) for c in calls if c)
    assert groups[("city", "street")] >= 2, groups      # multi-field presence patterns get duplicate samples
    assert any(str(c.get("street", "")).startswith("mk") for c in calls)   # write params prefer unique markers


# --------------------------------------------------------------------------- EF4_V42=0 = ef4.1
_SNIP = """
import json, os, sys
from collections import Counter
sys.path.insert(0, ROOT)
from pydantic import BaseModel
from ef4.core import records
from ef4.fuzz import Fuzzer, V42

class Account(BaseModel):
    first_name: str = "Emma"
    last_name: str = "Johnson"
    street: str = "Apple Street 1"
    city: str = "Cupertino"

class Env(BaseModel):
    user_account: Account

class Args(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    street: str | None = None
    city: str | None = None

class Tool:
    def __init__(self):
        self.name = "update_user_info"
        self.parameters = Args

class Rt:
    def run_function(self, env, tool, args, raise_on_error=False):
        for k, v in args.items():
            if v is not None:
                setattr(env.user_account, k, v)
        return "ok", None

fz = Fuzzer([Tool()], Rt(), Env(user_account=Account()), seed=0)
env = Env(user_account=Account())
pre = records(env)
env.user_account.street = "New Street 5"
o = fz.make_obs("update_user_info", {"street": "New Street 5", "city": "Cupertino"}, pre,
                records(env), "ok", None)
calls = fz.plan("update_user_info", 200)
groups = Counter(tuple(sorted(c)) for c in calls if c)
print(json.dumps({"v42": V42,
                  "city_write": any(e.op == "update" and e.field == "city" for e in o.effs),
                  "markers": sum(1 for c in calls if str(c.get("street", "")).startswith("mk")),
                  "mask_dups": groups[("city", "street")]}))
"""


def _run_snip(**env) -> dict:
    e = dict(os.environ)
    e.update(env)
    r = subprocess.run([sys.executable, "-c", _SNIP.replace("ROOT", repr(ROOT))], capture_output=True,
                       text=True, env=e, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_v42_off_reproduces_v41_behaviour():
    off = _run_snip(EF4_V42="0")
    assert off == {"v42": False, "city_write": False, "markers": 2, "mask_dups": 1}, off


def test_v42_on_defaults_enabled():
    on = _run_snip()
    assert on["v42"] is True and on["city_write"] is True
    assert on["mask_dups"] >= 2 and on["markers"] > _run_snip(EF4_V42="0")["markers"], on


if __name__ == "__main__":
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
