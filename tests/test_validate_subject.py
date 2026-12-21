"""scripts/validate_subject.py against the §2A example in references/adapters_and_schema.md (stdlib only).

The example in the reference doc must stay valid, and each Phase 1 / 5A rule must reject the record that
breaks it, so the doc, the validator and SKILL.md cannot drift apart.
"""
import copy
import importlib.util
import json
import os
import re
import unittest

from _common import REPO_ROOT, SKILL_ROOT, read_skill_file

VALIDATOR = os.path.join(REPO_ROOT, "scripts", "validate_subject.py")


def load_validator():
    spec = importlib.util.spec_from_file_location("validate_subject", VALIDATOR)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def example():
    text = read_skill_file("references/adapters_and_schema.md")
    sec = text[text.index("## 2A. Subject Record"):]
    return json.loads(re.search(r"```json\n(.*?)\n```", sec, re.S).group(1))


class SubjectRecordValidator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = load_validator()
        cls.base = example()

    def errs(self, rec):
        return " | ".join(self.v.validate(rec)[0])

    def mutate(self, fn):
        rec = copy.deepcopy(self.base)
        fn(rec)
        return self.errs(rec)

    def test_doc_example_is_valid(self):
        self.assertEqual(self.v.validate(self.base)[0], [])

    def test_pending_must_be_null(self):
        def f(r): r["identity"]["sub_parcel"]["value"] = 3
        self.assertIn("pending must have value null", self.mutate(f))

    def test_assumed_needs_user_estimate(self):
        def f(r): r["physical"]["built_sqm"]["provenance"] = "user_observed"
        self.assertIn("assumed values are tagged user_estimate", self.mutate(f))

    def test_equal_split_never_confirmed(self):
        def f(r): r["lot_share_sqm"].update(status="confirmed", provenance="user_observed")
        self.assertIn("is assumed, not confirmed", self.mutate(f))

    def test_equal_split_never_verified_doc(self):
        def f(r): r["lot_share_sqm"].update(status="confirmed", provenance="verified_doc")
        self.assertIn("not a registry fact", self.mutate(f))

    def test_assumed_split_needs_two_sided_sensitivity(self):
        def f(r): r["lot_share_sqm"]["sensitivity"] = [{"share_pct": 60, "lot_sqm": 552}]
        self.assertIn("one smaller and one larger share", self.mutate(f))

    def test_assumed_split_needs_dd_item(self):
        def f(r): r["dd_items"] = []
        self.assertIn("dd_items entry to confirm the split", self.mutate(f))

    def test_open_dwelling_conflict_keeps_lot_pending(self):
        def f(r):
            r["conflicts"][0].update(status="open")
            r["open_questions"] = ["How many homes are on 90031/8?"]
        self.assertIn("must stay pending while a DWELLING_COUNT_CONFLICT is open", self.mutate(f))

    def test_open_conflict_needs_question(self):
        def f(r):
            r["conflicts"][0].update(status="open")
            r["lot_share_sqm"].update(value=None, status="pending", provenance=None)
        self.assertIn("open conflicts need the question", self.mutate(f))

    def test_conflict_resolved_only_by_user_or_document(self):
        def f(r): r["conflicts"][0]["resolved_by"] = "analyst"
        self.assertIn("never by inference", self.mutate(f))

    def test_lot_share_not_above_registered(self):
        def f(r):
            r["lot_share_sqm"]["value"] = 950
            r["lot_share_sqm"]["sensitivity"] = [{"lot_sqm": 900}, {"lot_sqm": 1000}]
        self.assertIn("exceeds the registered parcel area", self.mutate(f))

    def test_gate1_blocked_by_open_address_mismatch(self):
        def f(r):
            r["conflicts"].append({"code": "ADDRESS_PARCEL_MISMATCH", "status": "open",
                                   "evidence": [{"source": "user", "says": "22"}, {"source": "govmap", "says": "20"}]})
            r["open_questions"] = ["Which parcel is the subject?"]
        self.assertIn("gate1_passed with an open ADDRESS_PARCEL_MISMATCH", self.mutate(f))

    def test_gate1_blocked_by_unreviewed_boundary(self):
        def f(r): r["boundary_check"]["gushim"][0]["needs_review"] = True
        self.assertIn("boundary_check.gushim[0] unreviewed", self.mutate(f))

    def test_cli_exit_codes(self):
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.v.main([]), 2)
            self.assertEqual(self.v.main(["--help"]), 0)

    def test_gate1_blockers(self):
        def f(r): r["gate1_blockers"] = ["user decision on gush scope"]
        self.assertIn("gate1_passed with gate1_blockers still listed", self.mutate(f))

    def test_gate1_needs_nadlan_crosscheck(self):
        def f(r): r["cross_checks"]["nadlan"].update(status="address_only")
        self.assertIn("without a completed nadlan cross-check", self.mutate(f))
        def g(r): r.pop("cross_checks")
        self.assertIn("without a completed nadlan cross-check", self.mutate(g))

    def test_nadlan_address_disagreement_needs_mismatch(self):
        def f(r): r["cross_checks"]["nadlan"]["address"]["letter_ok"] = False
        self.assertIn("record an ADDRESS_PARCEL_MISMATCH", self.mutate(f))

    def test_nadlan_done_pass_is_enough(self):
        def f(r): r["cross_checks"]["nadlan"].update(status="done", verdict="pass")
        self.assertEqual(self.mutate(f), "")

    def test_nadlan_no_deals_needs_source(self):
        def f(r): r["cross_checks"]["nadlan"].pop("source")
        self.assertIn("say who established no_deals", self.mutate(f))


if __name__ == "__main__":
    unittest.main()
