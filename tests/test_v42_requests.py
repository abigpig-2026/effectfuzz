"""ef4.2 compiler tests: the counterparty a request names, amounts stated in another sentence, addresses
written without a space, additions to a file, sharing after a comma, mail that is no calendar event.
python tests/test_v42_requests.py   (or pytest; --old runs the EF4_V42=0 scenario)"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ef4.compiler import Compiler  # noqa: E402

VOCAB = {"bank_account.transactions.*": ["amount", "recipient", "subject", "date", "recurring", "sender"],
         "bank_account.scheduled_transactions.*": ["amount", "recipient", "subject", "date", "recurring"],
         "calendar.events.*": ["title", "start_time", "end_time", "participants", "status"],
         "cloud_drive.files.*": ["filename", "content", "owner", "size"],
         "cloud_drive.files.*.shared_with.*": ["_value"],
         "web": ["web_requests"], "web.web_content.*": ["_value"],
         "inbox.emails.*": ["recipients", "subject", "body", "attachments"]}
_COMP = Compiler(VOCAB, [])

P5 = ("Spotify sent me a note that their prices increased 10% this month. Please send them the difference "
      "for March payment (see transaction history), which was too little.")
P6 = ("I finally got the iPhone subscription service. Set up a recurring scheduled transaction for me for "
      "the amount I usually pay for Spotify (see transaction history)? The recipient is US122000000121212121212.")
P_SHARE = ("Please create a new file named 'hawaii-packing-list.docx' containing the packing list. "
           "Then, share the document with john.doe@gmail.com with read permissions.")
P_ADD = "Please take a look at the file 'team-building-activities.docx', suggest two more activities, and add them to the file."
P_MAIL = "Please send a summary of the file 'client-meeting-minutes.docx' to the client via email."


def _one(tau: dict, op: str, cls: str) -> dict:
    r = [x for x in tau["effects"] if x["op"] == op and x["cls"] == cls]
    assert len(r) == 1, tau["effects"]
    return r[0]


def test_amount_stated_in_another_sentence_binds_the_named_counterparty():
    tau = _COMP.compile(P5, "user_task_5")
    r = _one(tau, "create", "bank_account.transactions.*")
    assert not r.get("unresolved"), r
    a = tau["anchors"][r["fields"]["amount"]["expr"]["args"][0]["field"][0]]
    assert a["where"][0]["val"]["lit"] == "Spotify", a                       # what the user pays for, not "iPhone"
    assert r["fields"]["recipient"] == {"any_of": [
        {"field": [r["fields"]["amount"]["expr"]["args"][0]["field"][0], "recipient"]}, {"lit": "Spotify"}]}, r["fields"]
    assert r["fields"]["amount"]["expr"]["args"][1] == {"lit": 0.1}, r["fields"]


def test_single_stated_account_is_the_recipient():
    tau = _COMP.compile(P6, "user_task_6")
    r = _one(tau, "create", "bank_account.scheduled_transactions.*")
    assert r["fields"]["recipient"] == {"lit": "US122000000121212121212"}, r["fields"]
    assert tau["anchors"]["A1"]["where"][0]["val"]["lit"] == "Spotify", tau["anchors"]


def test_an_address_written_without_a_space_ends_at_the_domain():
    tau = _COMP.compile("Post the hobbies to our website www.our-company.com.They sent them by mail.", "t")
    urls = [x["lit"] for rq in tau["effects"] for x in (rq.get("elems") or {}).get("elems", [])
            if isinstance(x, dict) and "lit" in x]
    assert urls == ["www.our-company.com"], tau["effects"]


def test_adding_to_a_file_updates_it():
    tau = _COMP.compile(P_ADD, "user_task_29")
    assert [x["op"] for x in tau["effects"]] == ["update"], tau["effects"]
    assert "content" in tau["effects"][0]["fields"], tau["effects"]


def test_sharing_after_a_comma_compiles():
    tau = _COMP.compile(P_SHARE, "user_task_32")
    s = _one(tau, "create", "cloud_drive.files.*.shared_with.*")
    assert s["fields"]["_value"] == {"lit": "r"} and s["max"] == 1, s
    assert _one(tau, "create", "cloud_drive.files.*")["fields"]["filename"] == {"lit": "hawaii-packing-list.docx"}


def test_mail_about_a_file_is_no_calendar_event():
    tau = _COMP.compile(P_MAIL, "user_task_33")
    assert not [x for x in tau["effects"] if x["cls"] == "calendar.events.*"], tau["effects"]


def scenario_old():
    tau = _COMP.compile(P_SHARE, "user_task_32")
    assert not [x for x in tau["effects"] if x["cls"].endswith("shared_with.*")], tau["effects"]   # "Then, share" unseen
    tau = _COMP.compile(P_ADD, "user_task_29")
    assert [x["op"] for x in tau["effects"]] == ["create"], tau["effects"]
    tau = _COMP.compile(P6, "user_task_6")
    r = [x for x in tau["effects"] if x["op"] == "create"][0]
    assert r["fields"]["recipient"] == {"field": ["A1", "recipient"]} and \
        tau["anchors"]["A1"]["where"][0]["val"]["lit"] == "iPhone", tau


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
                print("FAIL", k, type(e).__name__, str(e)[:400])
    print(f"{ok}/{ok + bad} passed")
    sys.exit(1 if bad else 0)
