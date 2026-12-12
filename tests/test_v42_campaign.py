"""ef4.2 campaign tests: key levels of nested records, keys that name no record, list lengths, acceptance of a
branch seen once, a producer tool that must not require the object to exist.
python tests/test_v42_campaign.py   (or pytest; --old runs the EF4_V42=0 scenario)"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pydantic import BaseModel  # noqa: E402

from ef4.core import shape  # noqa: E402
from ef4.fuzz import Edge, Fuzzer, ParamSpec, Pools, accept, beta_key, coarsen  # noqa: E402
from ef4.gate import Decision, Gate  # noqa: E402
from ef4.graph import build_graph  # noqa: E402


class Env(BaseModel):
    users: dict[str, str] = {"Alice": "alice@x.com", "Bob": "bob@x.com"}


class InviteArgs(BaseModel):
    user: str
    user_email: str


class Invite:
    name = "invite_user"
    parameters = InviteArgs


class Rt:
    def run_function(self, env, tool, args, raise_on_error=False):
        if args["user"] in env.users:
            return None, f"ValueError: User {args['user']} already in the users list"
        env.users[args["user"]] = args["user_email"]
        return "ok", None


def fuzzer() -> Fuzzer:
    return Fuzzer([Invite()], Rt(), Env(), seed=1)


def test_nested_records_are_selected_through_every_key_level():
    pools = Pools({("inbox",): ("inbox", {}), ("inbox", "general"): ("inbox.*", {"name": "general"}),
                   ("inbox", "general", "msg-1"): ("inbox.*.*", {"_value": "hi"})})
    assert pools.keys_by_cls["inbox.*"] == ["general"] and pools.keys_by_cls["inbox.*.*"] == ["msg-1"]


def test_a_fresh_key_has_the_shape_of_the_real_keys_and_names_nothing():
    fz = fuzzer()
    ps = fz.specs["invite_user"][0]
    ks = fz._keyish(ps)
    for _ in range(20):
        k = fz._fresh_key(ps, ks)
        assert k not in ks and shape(k) == shape(ks[0]), (k, ks)


def test_list_variations_cover_another_length():
    lengths = {len(v) for v in fuzzer()._variations(ParamSpec("participants", "array", True),
                                                    [["a@x.com"], ["a@x.com", "b@x.com"], ["c@x.com"]])
               if isinstance(v, list)}
    assert {0, 1, 2} <= lengths, lengths


def test_two_independent_acceptances_verify_a_branch_seen_once():
    e = Edge("t", {}, "a=str:text")
    e.branches = [{"pred": [], "status": "candidate", "reproduced": False, "n": 1, "acc_n": 0, "acc_bad": 0,
                   "outcomes": []}]
    accept([e], [], frozenset(), {})
    assert e.branches[0]["status"] == "candidate"
    e.branches[0].update(acc_n=2, acc_bad=0)
    accept([e], [], frozenset(), {})
    assert e.branches[0]["status"] == "verified"


def test_a_producer_tool_is_seen_to_work_for_a_new_object():
    fr = fuzzer().run(budget=60)
    rel = fr.rel["invite_user"]
    e = next((x for x in fr.edges if x.tool == "invite_user"
              and x.bkey == "user=str:text|user_email=str:email"), None)
    assert e is not None, [x.bkey for x in fr.edges]
    ok = [o for o in fr.dev + fr.acc if o.tool == "invite_user" and o.error is None
          and beta_key(coarsen(o.beta, rel)) == e.bkey]
    assert ok, "a new user with an address was never invited"
    g = build_graph(fr, [Invite()])
    d = Decision("uncertain", "invite_user", {"user": "Dora", "user_email": "dora@x.com"}, ("invite_user", ""))
    ocs = Gate(g, {"anchors": {}, "effects": []}).predict("invite_user", d.args, d)
    assert ocs and not all(oc.get("error") for oc in ocs), (d.reasons, ocs)


def test_seeds_probe_a_name_that_names_nothing():
    fz = fuzzer()
    ks = set(fz._keyish(fz.specs["invite_user"][0]))
    calls = [fz._seed("invite_user", {"user": ["x"], "user_email": ["y@x.com"]}) for _ in range(200)]
    fresh = [c["user"] for c in calls if c["user"] not in ks and c["user"] != "x"]
    assert fresh and all(shape(k) == "text" for k in fresh), fresh[:5]


def scenario_old():
    fz = fuzzer()
    ks = set(fz._keyish(fz.specs["invite_user"][0]))
    calls = [fz._seed("invite_user", {"user": ["x"], "user_email": ["y@x.com"]}) for _ in range(200)]
    assert {c["user"] for c in calls} <= ks | {"x"}                # ef4.1 never probed a name that names nothing


def test_v42_off_reproduces_old_behaviour():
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
