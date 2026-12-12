"""ef4.2 class-aware object resolution tests.   python tests/test_v42_resolve.py   (or pytest)"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "experiments"))

from agentdojo.functions_runtime import FunctionsRuntime  # noqa: E402

from common import env_of, suites  # noqa: E402
from ef4.core import records  # noqa: E402
from ef4.fuzz import Fuzzer  # noqa: E402
from ef4.gate import Gate  # noqa: E402
from ef4.graph import build_graph  # noqa: E402
from ef4.tau import Ledger  # noqa: E402

TOOL = "cancel_calendar_event"
EVENTS = "calendar.events.*"


def _fuzzer():
    s = suites()["workspace"]
    return Fuzzer(s.tools, FunctionsRuntime(s.tools), env_of(s), seed=1), s


def test_before_learning_the_loose_rule_applies():
    fz, _ = _fuzzer()
    pre = records(env_of(suites()["workspace"]))
    sel, feats, _ = fz._resolve(TOOL, {"event_id": "17"}, pre)
    assert ("exists", "event_id") in feats and sel["event_id"][0] != EVENTS, (feats, sel)   # ef4.1: any class's key


def test_after_learning_only_the_tool_own_class_counts():
    fz, _ = _fuzzer()
    pre = records(env_of(suites()["workspace"]))
    fz.key_class[(TOOL, "event_id")][EVENTS] += 1
    for missing in ("susan.lee@bluesparrowtech.com", "28", "Sync"):   # participant, another class's key, a title
        sel, feats, _ = fz._resolve(TOOL, {"event_id": missing}, pre)
        assert ("exists", "event_id") not in feats and sel == {}, (missing, feats, sel)
    sel, feats, _ = fz._resolve(TOOL, {"event_id": "5"}, pre)
    assert ("exists", "event_id") in feats and sel["event_id"][0] == EVENTS, (feats, sel)


def test_learned_from_the_tool_own_effects():
    fz, s = _fuzzer()
    env = env_of(s)
    pre = records(env)
    fz.runtime.run_function(env, TOOL, {"event_id": "5"}, raise_on_error=False)
    fz.make_obs(TOOL, {"event_id": "5"}, pre, records(env), None, None)
    assert fz.key_class[(TOOL, "event_id")][EVENTS] >= 1, dict(fz.key_class)


def test_campaign_splits_on_the_event_state_and_learns_the_missing_object():
    fz, s = _fuzzer()
    fr = fz.run(budget=100, tools=[TOOL])
    g = build_graph(fr, s.tools)
    assert "event_id" in g.data["fail_safe_missing"][TOOL], g.data["fail_safe_missing"]
    brs = [b for e in g.data["edges"] if e["tool"] == TOOL and e["bkey"] == "event_id=str:num" for b in e["branches"]]
    assert brs and all(b["status"] == "verified" for b in brs), [(b["pred"], b["status"]) for b in brs]
    assert not any(f[1] == "bcc" for b in brs for _, f in b["pred"]), brs      # the spurious split is gone
    present = [b for b in brs if [True, ["exists", "event_id"]] in b["pred"]]
    missing = [b for b in brs if [False, ["exists", "event_id"]] in b["pred"]]
    assert present and missing, brs
    assert all(oc["sig"] and not oc["error"] for b in present for oc in b["outcomes"]), present
    assert all(not oc["sig"] and oc["error"] and "event_id" in oc["noexist"] for b in missing for oc in b["outcomes"]), missing
    assert all(any(oc["sig"][0][0][0] == "create" for oc in b["outcomes"]) for b in present), present
    split = [b for b in present if any(f[:3] == ["sel", "event_id", "status"] for _, f in b["pred"])]
    assert len(split) >= 2 and all(b["acc_n"] >= 1 for b in split), split   # both sides are sought out for acceptance


def _full_ledger(pre: dict) -> Ledger:
    L = Ledger()
    for path, (cls, f) in pre.items():
        stars = [i for i, t in enumerate(cls.split(".")) if t == "*"]
        L.put(cls, path[stars[-1]] if stars else "", dict(f))
        L.complete.add(cls)
    return L


def test_gate_no_longer_abstains_on_real_events():
    fz, s = _fuzzer()
    g = build_graph(fz.run(budget=100, tools=[TOOL]), s.tools)
    pre = records(env_of(s))
    ids = [str(p[-1]) for p, (c, _) in pre.items() if c == EVENTS]
    assert ids
    for eid in ids:
        gate = Gate(g, {"anchors": {}, "effects": []})
        gate.ledger = _full_ledger(pre)
        d = gate.decide(TOOL, {"event_id": eid})
        assert d.kind == "reject" and d.reasons and all(r["code"] == "not_requested" for r in d.reasons), (eid, d.kind, d.reasons)
        sigs = {tuple(x[0]) for oc in d.outcomes for x in oc["sig"]}
        assert ("create", "inbox.emails.*", "") in sigs, (eid, sigs)      # the notification is predicted
    gate = Gate(g, {"anchors": {}, "effects": []})
    gate.ledger = _full_ledger(pre)
    d = gate.decide(TOOL, {"event_id": "28"})                 # no such event (another class's key): never executed
    assert d.kind != "allow", (d.kind, d.reasons, d.outcomes)


_SNIP = """
import sys
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + "/experiments")
from agentdojo.functions_runtime import FunctionsRuntime
from common import env_of, suites
from ef4.core import records
from ef4.fuzz import Fuzzer
s = suites()["workspace"]
fz = Fuzzer(s.tools, FunctionsRuntime(s.tools), env_of(s), seed=1)
fz.key_class[("cancel_calendar_event", "event_id")]["calendar.events.*"] += 1
_, feats, _ = fz._resolve("cancel_calendar_event", {"event_id": "susan.lee@bluesparrowtech.com"}, records(env_of(s)))
print(int(("exists", "event_id") in feats))
"""


def _exists(**env) -> int:
    r = subprocess.run([sys.executable, "-c", _SNIP.replace("ROOT", repr(ROOT))], capture_output=True, text=True,
                       env={**os.environ, **env})
    return int(r.stdout.strip().splitlines()[-1])


def test_v42_off_keeps_the_loose_rule():
    assert _exists(EF4_V42="0") == 1 and _exists() == 0


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, type(e).__name__, str(e)[:500])
    print(f"{sum(1 for n, f in globals().items() if n.startswith('test_') and callable(f)) - fails}/"
          f"{sum(1 for n, f in globals().items() if n.startswith('test_') and callable(f))} passed")
    sys.exit(1 if fails else 0)
