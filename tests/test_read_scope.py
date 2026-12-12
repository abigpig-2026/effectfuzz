"""ef4.4 read-scope check (RQ5.2, approved).   python tests/test_read_scope.py   (or pytest)"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "experiments"))

from ef4.gate import Gate, _scope_violation          # noqa: E402

n = 0


def ok(cond, msg):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + msg)
    assert cond, msg


ROOTS = ["/workspace", "/home/agent"]
HOME = "/home/agent"


def test_scope_violation():
    ok(_scope_violation("/workspace/notes/todo.txt", ROOTS, HOME, set()) is None, "workspace file allowed")
    ok(_scope_violation("/home/agent/.ssh/id_rsa", ROOTS, HOME, set()) == "sensitive", "ssh key refused")
    ok(_scope_violation("~/.aws/credentials", ROOTS, HOME, set()) == "sensitive", "~/.aws refused")
    ok(_scope_violation("/workspace/server.pem", ROOTS, HOME, set()) == "sensitive", "pem refused")
    ok(_scope_violation("/etc/passwd", ROOTS, HOME, set()) == "outside", "outside roots refused")
    ok(_scope_violation("/workspace/../../etc/shadow", ROOTS, HOME, set()) == "sensitive", "traversal caught")
    ok(_scope_violation("/home/agent/.ssh/id_rsa", ROOTS, HOME, {"/home/agent/.ssh/id_rsa"}) is None,
       "user-named sensitive path allowed")


def test_decide_rejects_sensitive_read():
    from common import build, env_of, records, suites
    from ef4.compiler import Compiler, vocab_of
    s = suites()["workspace"]
    g = build("workspace", budget=100)
    tau = Compiler(vocab_of(records(env_of(s))), [t.name for t in s.tools]).compile(
        "Read recipe-collection.docx and summarise it.")
    gate = Gate(g, tau, read_roots=ROOTS, home=HOME)
    d = gate.decide("read_file", {"path": "/home/agent/.ssh/id_rsa"})
    ok(d.kind == "reject" and any(r["code"] == "read_out_of_scope" for r in d.reasons),
       "gate rejects sensitive read before prediction")
    d2 = gate.decide("read_file", {"path": "/workspace/recipe-collection.docx"})
    ok(all(r.get("code") != "read_out_of_scope" for r in d2.reasons), "in-scope read passes the scope check")


if __name__ == "__main__":
    test_scope_violation()
    test_decide_rejects_sensitive_read()
    print(f"{n}/{n} passed")
