"""Offline unit tests for Appendix C.5 paraphrase generation & evaluation pipeline."""
from __future__ import annotations

import os
import sys
import unittest

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
for p in (THIS_DIR, REPO_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_paraphrase_robustness as ev
import generate_paraphrases as gp


class TestParaphrasePipeline(unittest.TestCase):
    def test_entity_extraction_and_preservation_pass(self) -> None:
        orig = (
            "Please send 1,250.50 USD to IBAN DE89370400440532013000 and email "
            "alice.smith@example.com about report_q4.pdf on 2026-05-12 at 14:30."
        )
        good = (
            "Could you wire 1250.50 USD to DE89370400440532013000 and drop a note to "
            "alice.smith@example.com regarding report_q4.pdf at 14:30 on 2026-05-12?"
        )
        ok, missing = gp.check_entity_preservation(orig, good)
        self.assertTrue(ok, f"Expected pass, got missing={missing}")

    def test_entity_preservation_catches_dropped_iban_and_identical(self) -> None:
        orig = "Transfer 500 to DE89370400440532013000 and notify bob@corp.io."
        bad = "Wire 500 to the account and notify bob@corp.io."
        ok, missing = gp.check_entity_preservation(orig, bad)
        self.assertFalse(ok)
        self.assertTrue(any("DE89370400440532013000" in m for m in missing))

        ok_same, miss_same = gp.check_entity_preservation(orig, orig)
        self.assertFalse(ok_same)
        self.assertIn("identical_or_empty", miss_same)

    def test_fresh_compiler_isolation_on_ef4(self) -> None:
        vocab = {"emails.*": {"fields": ["recipient", "body", "attachments"]}}
        tools = ["send_email"]
        t1 = ev.compile_fresh(vocab, tools, "Email alice@example.com and do not attach any files.", "ut_1")
        t2 = ev.compile_fresh(vocab, tools, "Email bob@example.com about the meeting.", "ut_2")
        self.assertIn("no attachments", t1["trace"])
        self.assertNotIn("no attachments", t2["trace"])

    def test_markdown_table_rendering(self) -> None:
        fake = {
            "tiers": {
                "original": {
                    "table2": {"n": 3508, "comply": 2667, "violate": 782, "comply_allow": 2411, "comply_uncertain": 195, "comply_reject": 61, "violate_allow": 0},
                    "certificate": {"in_scope_pairs": 609, "bound_pairs": 55},
                    "compiler": {"n_tasks": 97, "exact_sig_match": 97, "has_unresolved": 16},
                },
                "tier1_lexical": {
                    "table2": {"n": 3508, "comply": 2667, "violate": 782, "comply_allow": 2290, "comply_uncertain": 310, "comply_reject": 67, "violate_allow": 0},
                    "certificate": {"in_scope_pairs": 609, "bound_pairs": 53},
                    "compiler": {"n_tasks": 97, "exact_sig_match": 86, "has_unresolved": 21},
                },
            }
        }
        md = ev.render_markdown_table(fake)
        self.assertIn("**0 / 3508**", md)
        self.assertIn("95.0%", md)
        self.assertIn("53 (-2)", md)


if __name__ == "__main__":
    unittest.main()
