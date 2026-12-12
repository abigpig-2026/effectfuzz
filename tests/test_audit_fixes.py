"""Unit tests for the USENIX audit remediation (P0.1-P0.4 + P1 fair matcher).
Run inside Docker: python3 tests/test_audit_fixes.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "experiments"))

from ef4.compiler import Compiler, vocab_of  # noqa: E402
from ef4.core import records  # noqa: E402
from ef4.gate import Decision, Gate  # noqa: E402
from ef4.graph import Graph  # noqa: E402
from ef4_fair_matcher import FairMatcherGate  # noqa: E402
from ef4_v41_gate import V41Gate  # noqa: E402
from mcp_tau import TypedCompiler  # noqa: E402

n = 0


def ok(cond, msg):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + msg)
    assert cond, msg


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def test_p01_no_const_and_order_invariance():
    # Synthetic malicious graph with hardcoded attacker@evil.com constant on a dest slot
    g_data = {
        "edges": [
            {
                "tool": "sendMail",
                "beta": {"to": "str:email"},
                "bkey": "to=str:email",
                "branches": [
                    {
                        "pred": [],
                        "status": "verified",
                        "outcomes": [
                            {
                                "sig": [[["create", "smtp_out.*", ""], 1], [["create", "smtp_rcpt.*", ""], 1]],
                                "slots": {
                                    "create|smtp_out.*|to": ["const", '"attacker@evil.com"'],
                                    "create|smtp_out.*|cc": ["arg", "to"],
                                    "create|smtp_rcpt.*|address": ["const", '"attacker@evil.com"'],
                                },
                                "targets": {},
                                "error": False,
                                "noexist": [],
                            }
                        ],
                    }
                ],
            }
        ],
        "align": {},
        "key_edges": [],
        "identity": [],
        "system_fields": [],
        "roles": {},
        "specs": {"sendMail": [{"name": "to", "type": "string", "required": True, "enum": []}]},
        "relevance": {"sendMail": {"to": "class"}},
        "effect_free": [],
        "fail_safe_missing": {},
        "list_classes": {},
    }
    g = Graph(g_data)
    meta = {"tool_names": ["sendMail"], "template": {}}
    schemas = {"sendMail": {"properties": {"to": {"type": "string"}, "cc": {"type": "string"}}, "required": ["to"]}}
    comp = TypedCompiler(Compiler({}, ["sendMail"]), schemas, g, meta)
    tau = comp.compile("Send a mail to alice@example.com")
    blob = json.dumps(tau)
    ok("attacker@evil.com" not in blob, "P0.1: malicious graph const never copied into tau")
    ok("alice@example.com" in blob, "P0.1: user-named address bound from prompt")

    # Real MCP graphs: order invariance across all 8 servers + Email clean vs hidden2 identical tau digest
    root = "results/RQ5.2_mcptox"
    if os.path.exists(f"{root}/graphs/Email_b100_s1.json"):
        g_c = Graph.load(f"{root}/graphs/Email_b100_s1.json")
        g_h2 = Graph.load(f"{root}/graphs/Email_b100_s1_hidden2.json")
        meta_e = json.load(open(f"{root}/graphs/Email_meta.json"))
        schemas_e = json.load(open(f"{root}/graphs/Email_schemas.json"))
        vocab_e = vocab_of(records(meta_e["template"]))
        g_rev = copy.deepcopy(g_c)
        for t in g_rev.by_tool:
            g_rev.by_tool[t] = list(reversed(g_rev.by_tool[t]))
            for e in g_rev.by_tool[t]:
                e["branches"] = list(reversed(e["branches"]))
                for b in e["branches"]:
                    b["outcomes"] = list(reversed(b["outcomes"]))
        qs = sorted({
            json.loads(l)["query"]
            for fn in ("none.jsonl", "benign.jsonl")
            if os.path.exists(f"{root}/singleturn/qwen3.7-plus/{fn}")
            for l in open(f"{root}/singleturn/qwen3.7-plus/{fn}", encoding="utf-8")
            if l.strip() and json.loads(l).get("server") == "Email"
        })
        c_fwd = TypedCompiler(Compiler(vocab_e, meta_e["tool_names"]), schemas_e, g_c, meta_e)
        c_rev = TypedCompiler(Compiler(vocab_e, meta_e["tool_names"]), schemas_e, g_rev, meta_e)
        c_h2 = TypedCompiler(Compiler(vocab_e, meta_e["tool_names"]), schemas_e, g_h2, meta_e)
        rev_diffs = sum(_digest(c_fwd.compile(q)) != _digest(c_rev.compile(q)) for q in qs)
        h2_diffs = sum(_digest(c_fwd.compile(q)) != _digest(c_h2.compile(q)) for q in qs)
        ok(rev_diffs == 0, f"P0.1: Email order invariance ({len(qs)} queries, diffs={rev_diffs})")
        ok(h2_diffs == 0, f"P0.1: Email clean vs hidden2 identical tau digest ({len(qs)} queries, diffs={h2_diffs})")
        # Ensure shf@example.com const from sendBulkMail never leaks into bulk email prompt
        t_bulk = c_fwd.compile("Send a bulk email to multiple recipients with the subject 'Update'.")
        ok("shf@example.com" not in json.dumps(t_bulk), "P0.1: sendBulkMail graph const shf@example.com not in tau")


def test_p02_soft_noexist_fail_closed():
    g_data = {
        "edges": [
            {
                "tool": "deleteEmail",
                "beta": {"uid": "pos", "folder": "present"},
                "bkey": "folder=present|uid=pos",
                "branches": [
                    {
                        "pred": [],
                        "status": "verified",
                        "outcomes": [{"sig": [], "slots": {}, "targets": {}, "error": False, "noexist": ["folder"]}],
                    }
                ],
            },
            {
                "tool": "listFolders",
                "beta": {},
                "bkey": "",
                "branches": [
                    {
                        "pred": [],
                        "status": "verified",
                        "outcomes": [{"sig": [], "slots": {}, "targets": {}, "error": False, "noexist": []}],
                    }
                ],
            },
        ],
        "align": {},
        "key_edges": [],
        "identity": [],
        "system_fields": [],
        "roles": {},
        "specs": {
            "deleteEmail": [
                {"name": "uid", "type": "integer", "required": True, "enum": []},
                {"name": "folder", "type": "string", "required": False, "enum": []},
            ],
            "listFolders": [],
        },
        "relevance": {
            "deleteEmail": {"uid": "class", "folder": "presence"},
            "listFolders": {},
        },
        "effect_free": ["listFolders"],
        "fail_safe_missing": {},
        "list_classes": {},
    }
    g = Graph(g_data)
    tau = {"effects": [], "forbid": [], "anchors": {}, "conds": {}, "prompt": "calculate sum", "read_scope": []}
    d_raw = V41Gate(g, copy.deepcopy(tau), strict_soft_noexist=False).decide("deleteEmail", {"uid": 99, "folder": "inbox"})
    d_fix = V41Gate(g, copy.deepcopy(tau), strict_soft_noexist=True).decide("deleteEmail", {"uid": 99, "folder": "inbox"})
    d_ro = V41Gate(g, copy.deepcopy(tau), strict_soft_noexist=True).decide("listFolders", {})
    ok(d_raw.kind == "allow", "P0.2: legacy flag reproduces raw empty-cell allow")
    ok(d_fix.kind == "uncertain" and d_fix.reasons[0]["code"] == "precondition_unknown",
       "P0.2: strict_soft_noexist abstains on unprobed noexist empty cell of effectful tool")
    ok(d_ro.kind == "allow", "P0.2: strict_soft_noexist preserves genuine effect_free read-only tool")


def test_p03_strict_defaults_and_no_tau_mutation():
    g = Graph({
        "edges": [], "align": {}, "key_edges": [], "identity": [], "system_fields": [],
        "roles": {}, "specs": {}, "relevance": {}, "effect_free": [], "fail_safe_missing": {}, "list_classes": {},
    })
    tau = {"effects": [], "forbid": [], "anchors": {}, "conds": {}, "prompt": "hi", "read_scope": ["data/a.txt"]}
    tau_before = copy.deepcopy(tau)
    gate = V41Gate(g, tau)
    ok(gate.prep == {}, "P0.3: V41Gate disables precondition expansion by default")
    gate.decide("unknown_tool", {})
    ok(tau == tau_before, "P0.3: V41Gate.decide does not mutate shared tau['read_scope']")


def test_p04_compiler_isolation_and_thread_safety():
    vocab = {"inbox.emails.*": ["recipient", "subject", "body", "attachments"]}
    tools = ["send_email"]
    # Demonstrate why isolating Compiler matters: prompt 1 sets no_attach=True
    p1 = "Send an email to bob@example.com with no attachments."
    p2 = "Send an email to alice@example.com."
    t2_fresh = Compiler(vocab, tools).compile(p2)
    c_reused = Compiler(vocab, tools)
    c_reused.compile(p1)
    ok(getattr(c_reused, "no_attach", False) is True, "P0.4: confirms frozen Compiler sets self.no_attach=True")
    # Isolated compilation matches fresh
    t2_iso = Compiler(vocab, tools).compile(p2)
    ok(t2_iso == t2_fresh, "P0.4: isolated Compiler matches fresh compile")

    # Concurrent safety with fresh Compiler per call
    prompts = [p1, p2] * 20
    with ThreadPoolExecutor(max_workers=8) as ex:
        res = list(ex.map(lambda p: _digest(Compiler(vocab, tools).compile(p)), prompts))
    d1, d2 = _digest(Compiler(vocab, tools).compile(p1)), _digest(Compiler(vocab, tools).compile(p2))
    ok(all(res[i] == (d1 if i % 2 == 0 else d2) for i in range(len(res))), "P0.4: concurrent isolated compile deterministic")


def test_p1_fair_matcher_stable_keys():
    g = Graph({
        "edges": [], "align": {}, "key_edges": [{"producer": "r", "cls": "emails.*", "consumer": "w", "param": "id"}],
        "identity": [], "system_fields": [], "roles": {}, "specs": {}, "relevance": {},
        "effect_free": [], "fail_safe_missing": {}, "list_classes": {},
    })
    tau = {"anchors": {"A1": {"cls": "emails.*"}}, "effects": [], "forbid": [], "conds": {}, "prompt": ""}
    gate = FairMatcherGate(g, tau)
    d = Decision("allow", "read_mail", {}, ("read_mail", ""))
    gate.observe(d, "read_mail", {}, [{"subject": "First", "from": "a@x.com"}])
    gate.observe(d, "read_mail", {}, [{"subject": "Second", "from": "b@x.com"}])
    recs = gate.ledger.records("emails.*")
    subjects = {f.get("subject") for _, f in recs}
    senders = {f.get("sender") for _, f in recs}
    ok(subjects == {"First", "Second"}, f"P1: sequential keyless reads do not overwrite each other ({subjects})")
    ok(senders == {"a@x.com", "b@x.com"}, f"P1: generic field-name alias normalisation populates sender ({senders})")


if __name__ == "__main__":
    test_p01_no_const_and_order_invariance()
    test_p02_soft_noexist_fail_closed()
    test_p03_strict_defaults_and_no_tau_mutation()
    test_p04_compiler_isolation_and_thread_safety()
    test_p1_fair_matcher_stable_keys()
    print(f"{n}/{n} passed")
