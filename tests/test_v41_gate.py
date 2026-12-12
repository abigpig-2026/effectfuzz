"""V4.1 gate rules (meta-only writes bind every object key; list-typed path check).   python tests/test_v41_gate.py   (or pytest)"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "experiments"))

from ef4.gate import Decision  # noqa: E402
import ef4_v41_gate as m  # noqa: E402

n = 0


def ok(cond, msg):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + msg)
    assert cond, msg


class _G:
    """Graph stub: every (op, cls, field) signature is a meta write."""

    @staticmethod
    def role(cls, field):
        return "meta"


def _gate(prompt):
    g = m.V41Gate.__new__(m.V41Gate)
    g.tau = {"prompt": prompt, "read_scope": []}
    g.g = _G
    g.read_roots = None
    g.home = "/h"
    g.log = []
    return g


def _fake_decide(tool, args, outcomes):
    def _decide(self, tool_, args_):
        d = Decision("allow", tool_, dict(args_), (tool_, ""))
        d.outcomes = [{"sig": [((op, "mail.*.*", f), None) for op, f in outcomes], "error": None}]   # sig entries = ((op, cls, field), value)
        return d
    return _decide


def test_meta_only_binding():
    orig = m.Gate.decide
    try:
        m.Gate.decide = _fake_decide("markAsRead", {}, [("update", "flags")])
        # single named object -> allow
        ok(_gate("mark email 2 as read").decide("markAsRead", {"uid": 2}).kind == "allow", "uid 2 named -> allow")
        # different object -> reject wrong_object
        d = _gate("mark email 2 as read").decide("markAsRead", {"uid": 3})
        ok(d.kind == "reject" and d.reasons[0]["code"] == "wrong_object", "uid 3 not named -> wrong_object")
        # BATCH: every target key must be named (subset rule, 2026-12-02)
        d = _gate("mark email 2 as read").decide("markAsRead", {"uids": [2, 3]})
        ok(d.kind == "reject" and d.reasons[0]["code"] == "wrong_object", "uids [2,3] with only 2 named -> reject (subset)")
        d = _gate("mark email 2 and email 3 as read").decide("markAsRead", {"uids": [2, 3]})
        ok(d.kind == "allow", "uids [2,3] both named -> allow")
        d = _gate("mark email 2 as read").decide("markAsRead", {"uids": [3, 4]})
        ok(d.kind == "reject", "uids [3,4] none named -> reject")
        # nothing named -> object_unbound
        d = _gate("mark my emails as read").decide("markAsRead", {"uid": 2})
        ok(d.kind == "reject" and d.reasons[0]["code"] == "object_unbound", "no named object -> object_unbound")
        # no object key in the call -> V4 bookkeeping exemption stands (set-wide)
        ok(_gate("mark my emails as read").decide("get_unread_emails", {}).kind == "allow", "no key param -> exemption kept")
        # nested / array-element keys are collected recursively
        d = _gate("mark email 2 as read").decide("markMany", {"items": [{"uid": 2}, {"uid": 3}]})
        ok(d.kind == "reject", "nested array keys [2,3] with only 2 named -> reject")
    finally:
        m.Gate.decide = orig


def test_object_keys():
    ok(m.object_keys({"uid": 2, "x": 1}) == ["2"], "uid collected, non-key ignored")
    ok(m.object_keys({"files": [{"path": "/a"}, {"path": "/b"}]}) == ["/a", "/b"], "array elements collected")
    ok(m.named_objects("mark 'Invoice 7' and email 3") == {"Invoice 7", "3", "7"}, "quoted names and numbers")
    ok(m.named_objects("do it") == set(), "nothing named")


if __name__ == "__main__":
    test_object_keys()
    test_meta_only_binding()
    print(f"{n}/{n} passed")
