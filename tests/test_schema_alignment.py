"""Layer 1c - cross-file alignment: references/ must say what SKILL.md says.

SKILL.md is canonical. These tests parse the bundle schema in
references/adapters_and_schema.md and the dashboard blueprint and check that
enums, bid parameters and repeated wording agree with SKILL.md and with the
oracle's Phase 7 constants (tests/oracle/forensics.py), so the two cannot drift.

Run against another copy of the skill with SKILL_ROOT=<dir>.
"""
import json
import re
import unittest

from _common import read_skill_file
from oracle import forensics as F

S = "SKILL.md"
A = "references/adapters_and_schema.md"
D = "references/dashboard_blueprint.md"

CBS_PROVISIONAL = "last 3 published values (approximately; follow CBS's own provisional marking)"


def json_blocks(text):
    return [json.loads(b) for b in re.findall(r"```json\n(.*?)```", text, re.S)]


def bundle():
    return next(b for b in json_blocks(read_skill_file(A)) if "meta" in b and "bid_strategy_params" in b)


def raw_tax_row():
    return next(b for b in json_blocks(read_skill_file(A)) if "source_file" in b)


def skill_tiers():
    line = next(l for l in read_skill_file(S).splitlines() if "**Claim provenance tagging:**" in l)
    found = re.findall(r"`(verified_doc|user_observed|broker_verbal|user_estimate)`", line)
    return list(dict.fromkeys(found))  # first-mention order, duplicates dropped


class SchemaAlignsWithSkill(unittest.TestCase):
    longMessage = False

    def test_user_role_enum_matches_phase0_roles(self):
        # SKILL.md Phase 0: buyer (default), seller, general market check.
        self.assertEqual(bundle()["meta"]["user_role"].split("|"), ["buyer", "seller", "market_check"],
                         "meta.user_role must be buyer|seller|market_check (inconsistency #4)")

    def test_provenance_enums_use_the_four_skill_tiers(self):
        tiers = skill_tiers()
        self.assertEqual(tiers, ["verified_doc", "user_observed", "broker_verbal", "user_estimate"])
        b = bundle()
        enums = {
            "subject.renovation_provenance": b["subject"]["renovation_provenance"],
            "subject.legal_risk_flags[].provenance": b["subject"]["legal_risk_flags"][0]["provenance"],
            "capex_items[].provenance": b["capex_items"][0]["provenance"],
        }
        for where, enum in enums.items():
            got = enum.split("|")
            extra = ["none"] if where == "subject.renovation_provenance" else []
            self.assertEqual(got, tiers + extra, "%s = %r, expected the 4 SKILL.md tiers%s (inconsistency #9)"
                             % (where, enum, " + none" if extra else ""))
        self.assertIn("`none`, meaning no renovation claim was made", read_skill_file(A),
                      "schema must say what renovation_provenance = none means")

    def test_bid_params_encode_every_phase7_band(self):
        bp = bundle()["bid_strategy_params"]
        r = lambda x: round(x, 6)
        self.assertEqual((r(1 - bp["open_low_pct"]), r(1 - bp["open_high_pct"])), F.BUYER_OPEN_STANDARD)
        self.assertEqual((r(1 - bp["close_low_pct"]), r(1 + bp["close_high_pct"])), F.FAIR_CLOSE)
        self.assertEqual(r(1 + bp["walk_away_pct"]), F.WALK_AWAY)
        for k in ("listing_low_pct", "listing_high_pct", "seller_floor_pct"):
            self.assertIn(k, bp, "bid_strategy_params lacks seller field %s (inconsistency #4)" % k)
        self.assertEqual((r(1 + bp["listing_low_pct"]), r(1 + bp["listing_high_pct"])), F.SELLER_ANCHOR)
        self.assertEqual((r(1 - bp["close_low_pct"]), r(1 + bp["close_high_pct"])), F.SELLER_CLOSE)
        self.assertEqual(r(1 - bp["seller_floor_pct"]), F.SELLER_FLOOR)

    def test_elevated_risk_band_is_specified(self):
        lo, hi = F.BUYER_OPEN_ELEVATED
        rule = "when `elevated_risk` is true set `%.2f / %.2f`" % (round(1 - lo, 2), round(1 - hi, 2))
        self.assertIn(rule, read_skill_file(A), "schema must give the elevated-risk open pcts (inconsistency #5)")

    def test_round_step_is_tiered_from_net_mu(self):
        step = bundle()["bid_strategy_params"]["round_step_nis"]
        self.assertIsInstance(step, str, "round_step_nis must not be a single hardcoded value (inconsistency #6)")
        steps = [int(s) for s in step.split("|")]
        self.assertEqual(steps, [F.round_step(3_000_000), F.round_step(1_500_000), F.round_step(1_499_999)])
        self.assertIn("follows the price tier of the live `netMu`", read_skill_file(A))
        self.assertIn("`round_step_nis` price tier of the live $\\mu - \\text{CapEx}$", read_skill_file(D))

    def test_proxy_role_field_and_value_match_skill(self):
        self.assertIn('`source_role = "trend_proxy"`', read_skill_file(S))
        row = raw_tax_row()
        self.assertNotIn("role", row, "raw row uses field `role`; SKILL.md uses `source_role` (inconsistency #7)")
        self.assertEqual(row.get("source_role"), "primary|trend_proxy")
        self.assertIsNone(re.search(r"role\W+\"?[^\"\n]*proxy_trend", read_skill_file(A)),
                          "a role enum still uses the token proxy_trend instead of trend_proxy")

    def test_hybrid_source_label(self):
        self.assertIn("`Hybrid (Data + Heuristic)`", read_skill_file(S))
        self.assertIn("`Hybrid (Data + Heuristic)`", read_skill_file(A))
        self.assertIn("`Empirical` / `Hybrid (Data + Heuristic)` / `Expert Heuristic`", read_skill_file(D),
                      "dashboard source badge must show SKILL.md's label (inconsistency #10)")

    def test_proxy_gush_count_is_2_to_4_everywhere(self):
        counts = re.findall(r"(\d+)\s*[–-]\s*(\d+) (?:adjacent proxy |nearby/comparable )gushim", read_skill_file(S))
        self.assertGreaterEqual(len(counts), 2)
        self.assertEqual(set(counts), {("2", "4")}, "proxy gush counts differ: %r (inconsistency #17)" % counts)

    def test_m4_qa_item_matches_m4_qualification(self):
        qa = next(l for l in read_skill_file(D).splitlines() if "**M4 eligibility" in l)
        for needle in ("`(gush, parcel, sub_parcel)`", "`part_sold` tier"):
            self.assertIn(needle, qa, "QA M4 item omits %s (inconsistency #22)" % needle)

    def test_cbs_provisional_wording_is_shared(self):
        for rel in (S, A):
            text = read_skill_file(rel)
            self.assertIn(CBS_PROVISIONAL, text, "%s: CBS provisional wording differs (inconsistency #24)" % rel)
            self.assertNotIn("~3 published", text)
            self.assertNotIn("latest 3 bi-monthly index publications", text)


if __name__ == "__main__":
    unittest.main()
