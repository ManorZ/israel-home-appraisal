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


def _section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def _skill_phase4():
    return _section(read_skill_file(S), "### Phase 4", "### Phase 5")


def _pseudocode():
    return _section(read_skill_file(A), "function clean_tax_exports", "```")


def _row(sv, dc=None, ps=1.0, rid="r"):
    # SYNTHETIC row for the oracle (gush 90001, invented values).
    return {"row_id": rid, "gush": 90001, "parcel": 1, "sub_parcel": 0, "sale_date": "2024-06-01",
            "asset_nature": "x", "part_sold": ps, "sale_value": sv,
            "declared_consideration": sv if dc is None else dc, "year_built": 2000, "built_area_sqm": 150}


class Phase4WordingIsPrecise(unittest.TestCase):
    """c2: SKILL.md Phase 4 / 7 state the exact rule the pseudocode and the oracle apply
    (inconsistencies #12 half tolerance, #13 cap scope, #14 override flag, #15 field names, #25 rounding)."""
    longMessage = False

    def test_half_share_tolerance_is_stated_and_matches_pseudocode(self):
        m = re.search(r"\|part_sold_sum - 0\.50\| <= ([0-9.]+)", _skill_phase4())
        self.assertIsNotNone(m, "SKILL.md 4.5 must state the 0.50 detection tolerance (inconsistency #12)")
        p = re.search(r"abs\(deal\.part_sold_sum - 0\.50\) <= ([0-9.]+)", _pseudocode())
        self.assertEqual(m.group(1), p.group(1), "SKILL.md and pseudocode 0.50 tolerances differ")
        tol = float(m.group(1))
        self.assertTrue(F.is_half(0.50 + tol) and F.is_half(0.50 - tol))
        self.assertFalse(F.is_half(0.50 + tol + 0.001) or F.is_half(0.50 - tol - 0.001))

    def test_cap_detector_tests_each_row_and_grouped_sum(self):
        self.assertIn("each row's `sale_value` **and** the deal's summed `sale_value`", _skill_phase4(),
                      "SKILL.md 4.4 must say the cap detector tests rows AND the grouped sum (inconsistency #13)")
        self.assertIn("deal.sale_value_sum]", _pseudocode(), "pseudocode cap detector must include the grouped sum")
        self.assertNotIn("any_row_near(", _pseudocode(), "pseudocode still tests rows only")
        # oracle: neither row is near C or C/2, only their sum is -> still flagged
        C = 4_000_000
        deals = F.group_deals([_row(1_500_000, rid="a"), _row(2_500_500, rid="b")], {2024: C})
        self.assertIn(F.F_CAP, deals[0]["flags"])

    def test_assessment_override_is_named_with_1_nis_tolerance(self):
        p4 = _skill_phase4()
        self.assertIn("`ASSESSMENT_OVERRIDE`", p4, "SKILL.md must name the override flag (inconsistency #14)")
        self.assertIn("`|sale_value - declared_consideration| > 1`", p4)
        self.assertNotIn("`sale_value != declared_consideration`", p4, "strict != contradicts the 1 NIS tolerance")
        self.assertIn("abs(deal.sale_value_sum - deal.declared_reconciled) > 1:", _pseudocode())
        caps = {2024: 9_000_000}
        self.assertNotIn(F.F_OVERRIDE, F.group_deals([_row(3_000_000, 3_000_001)], caps)[0]["flags"])
        self.assertIn(F.F_OVERRIDE, F.group_deals([_row(3_000_000, 3_000_002)], caps)[0]["flags"])

    def test_skill_field_names_match_schema(self):
        text = read_skill_file(S)
        for old in ("row_value", "reg_lot_sqm", "reno_default", "lot_area"):
            self.assertNotIn(old, text, "SKILL.md uses `%s`, not a schema field (inconsistency #15)" % old)
        self.assertIsNone(re.search(r"`[^`]*\bbuilt_area\b(?!_sqm)", text),
                          "SKILL.md uses `built_area`; the schema field is `built_area_sqm` (inconsistency #15)")
        schema = read_skill_file(A)
        self.assertIn("built_area_sqm", raw_tax_row())
        self.assertIn('"registered_lot_sqm"', schema)
        self.assertIn("default_value", bundle()["renovation_model"])
        for name in ("built_area_sqm", "registered_lot_sqm", "renovation_model.default_value"):
            self.assertIn(name, text, "SKILL.md should name the schema field %s" % name)

    def test_bid_rounding_is_nearest_per_endpoint_with_tier_from_net_mu(self):
        line = next(l for l in read_skill_file(S).splitlines() if "nearest `50,000 ₪`" in l)
        self.assertIn("Round each endpoint to the nearest step", line, "rounding direction unstated (inconsistency #25)")
        self.assertIn("step chosen once from the $\\text{netMu}$ price tier", line,
                      "tier source unstated (inconsistency #25)")
        # tier from netMu, not from the endpoint: 0.96 x 3.1M = 2,976,000 -> 50k step -> 3,000,000
        self.assertEqual(F.buyer_bands(3_100_000)["opening"][1], 3_000_000)
        # 1.08 x 2.9M = 3,132,000 -> 25k step (netMu < 3M) -> 3,125,000, not 3,150,000
        self.assertEqual(F.seller_bands(2_900_000)["listing_anchor"][1], 3_125_000)


class ForensicResolutionsC3(unittest.TestCase):
    """c3: one reading for the Phase 4 / 5 contradictions (inconsistencies #2 incomplete-share
    exclusion, #3 land-only filings, #11 YEAR_BUILT_REGRESSION scope, #16 density tiers,
    #18 peer approval, #23 lot == built), cross-checked against the oracle."""
    longMessage = False

    def test_incomplete_share_threshold_is_0_99_everywhere(self):
        p4, pc = _skill_phase4(), _pseudocode()
        self.assertIn("`sum(part_sold) < 0.99` that step 5 does not resolve as one complete unit", p4,
                      "SKILL.md 4.6 must exclude unresolved incomplete shares (inconsistency #2)")
        self.assertNotIn("part_sold_sum < 0.98", pc, "pseudocode still excludes at 0.98 (inconsistency #2)")
        m = re.search(r"not deal\.is_complete_unit and 0\.25 <= deal\.part_sold_sum < ([0-9.]+)", pc)
        self.assertIsNotNone(m)
        self.assertEqual(float(m.group(1)), F.PART_LOW)
        self.assertEqual(F.exclusion_reasons({"part_sold": 0.985, "year_built": 2000, "built_area_sqm": 150,
                                              "unit": "partial"}), [F.F_INCOMPLETE])

    def test_land_only_filings_are_land_references(self):
        self.assertIn("**land/plot reference**", _skill_phase4(), "inconsistency #3")
        self.assertIn("land/plot reference", _pseudocode())
        d = {"part_sold": 1.0, "year_built": 0, "built_area_sqm": 0, "unit": "whole"}
        d["exclusions"] = F.exclusion_reasons(d)
        self.assertTrue(F.land_reference(d))

    def test_ybr_scope_is_any_earlier_deal_on_the_unit_over_all_deals(self):
        pc = _pseudocode()
        self.assertNotIn("consecutive_pairs_by_date", pc, "pseudocode YBR misses non-adjacent earlier deals (#11)")
        self.assertNotIn("group_by_parcel(valid)", pc, "pseudocode YBR skips excluded deals (#11)")
        p4 = _skill_phase4()
        self.assertIn("`YEAR_BUILT_REGRESSION`", p4, "YBR must be detected in Phase 4 step 7 (#11)")
        p5 = _section(read_skill_file(S), "### Phase 5", "### Phase 6")
        self.assertNotIn("**Flag `YEAR_BUILT_REGRESSION`:**", p5, "Phase 5A verifies, Phase 4 detects (#11)")

    def test_density_tiers_have_one_window_set(self):
        text = read_skill_file(S)
        self.assertNotIn("24–36 months", text, "Moderate window overlaps Dense/Sparse windows (#16)")
        self.assertNotIn("6\\text{--}10", text, "Phase 5B trigger overlaps Moderate (#16)")
        self.assertNotIn("enable Hedonic OLS (M6) if collinearity passes", text, "Dense does not imply M6 (#16)")
        self.assertEqual(F.density_tier(19, 19), "moderate")
        self.assertEqual(F.density_tier(5, 5), "sparse")

    def test_peer_price_use_needs_approval_and_level_check(self):
        text = read_skill_file(S)
        edge = next(l for l in text.splitlines() if "Zero local recent deals" in l)
        self.assertIn("price-level check", edge, "n = 0 edge case must use the approval + level check (#18)")
        self.assertEqual(F.peer_price_role(True, False), "price_peer")
        self.assertEqual(F.peer_price_role(True, True), "trend_only")

    def test_lot_eq_built_scope_and_blueprint_reasons(self):
        line = next(l for l in read_skill_file(S).splitlines() if "Lot-Area == Built-Area" in l)
        for use in ("M1", "M5", "M6", "`LOT_AREA_EQ_BUILT_AREA`"):
            self.assertIn(use, line, "lot == built rule omits %s (#23)" % use)
        self.assertIn("LOT_AREA_EQ_BUILT_AREA", _pseudocode(), "pseudocode omits lot == built (#23)")
        db = next(l for l in read_skill_file(D).splitlines() if "Excluded Transactions Table" in l)
        for reason in ("`INCOMPLETE_SHARE`", "`LOT_AREA_EQ_BUILT_AREA`", "land/plot reference"):
            self.assertIn(reason, db, "blueprint excluded reasons omit %s (#23)" % reason)
        self.assertNotIn("settlement-label bug", db, "a label mismatch is audited, not excluded (SKILL.md 4.2)")
        self.assertEqual(F.BUILT_AREA_USES, ("M1 built-area adjustment", "M5 net land per sqm", "M6 hedonic OLS"))


def _line(code, needle):
    return next((l for l in read_skill_file(code).splitlines() if needle in l), "")


class RenoMacroDefaultsC4(unittest.TestCase):
    """c4: renovation pass-through (#1), one macro-mode set (#8), expert-heuristic defaults (#19),
    cross-checked against the oracle (reno_pass_through, MACRO_MODES, base_macro_factor)."""
    longMessage = False

    def test_pass_through_defaults_match_oracle(self):
        b = bundle()
        self.assertEqual(b["renovation_model"]["method_pass_through"], F.reno_pass_through(True),
                         "schema pass-through defaults must be the post-t0 defaults (#1)")
        ids = b["methods"][0]["id"].split("|")
        self.assertEqual(tuple(ids), F.METHOD_IDS, "pass-through must cover every method id (#1)")

    def test_pass_through_rule_is_stated(self):
        reno = _line(S, "**Renovation residual ($\\Delta R$):**")
        for part in ("`renovation_model.method_pass_through`", "after the subject's prior sale $t_0$",
                     "not in $P_0$", "**0.5** for M4", "M6/M7", "M2/M3/M4"):
            self.assertIn(part, reno, "SKILL.md renovation rule omits %r (#1)" % part)
        rule = _line(A, "`renovation_model.method_pass_through`:")
        self.assertIn("set `cohort`, `cbs` and `rs_long` to `0.0`", rule, "schema rule omits the pre-t0 case (#1)")

    def test_macro_modes_are_one_set(self):
        b = bundle()
        self.assertEqual(b["macro_modes"][0]["id"].split("|"), list(F.MACRO_MODES), "macro ids (#8)")
        self.assertEqual(b.get("default_macro"), "|".join((F.default_macro(True), F.default_macro(False))),
                         "bundle default_macro enumerates base|district (#8)")
        skill = _line(S, "**Macro Modes:**")
        card1 = _line(D, "**Card 1 — Market Cycle & Macro")
        for label in F.MACRO_MODES.values():
            self.assertIn("`%s`" % label, skill, "SKILL.md macro modes omit %s (#8)" % label)
            self.assertIn("`%s`" % label, card1, "blueprint Card 1 omits %s (#8)" % label)
        self.assertIn("`none|base|national|district|proxy`", skill)
        self.assertIn("default `base` when a proxy curve exists, else `district`", skill, "conditional default (#8)")
        self.assertIn("`base` when a proxy curve exists, else `district`", _line(A, "`macro_modes`:"),
                      "schema default_macro rule (#8)")
        self.assertNotIn("toggle order", skill, "SKILL.md must not prescribe a toggle order (#8)")
        self.assertIn("`default_macro`", card1)
        text = read_skill_file(S)
        for old in ("Zero Cooling", "District / Full Proxy Curve"):
            self.assertNotIn(old, text, "SKILL.md still uses the old macro label %r (#8)" % old)
        self.assertNotIn("Proxy Gush Curve", card1, "blueprint still uses the old proxy label (#8)")

    def test_base_mode_definition(self):
        skill = _line(S, "**Macro Modes:**")
        self.assertIn("CBS National when no proxy curve exists", skill, "Base fallback (#8)")
        self.assertIn("\\sqrt{(1 + r_{\\text{nat}})(1 + r_{\\text{proxy}})}", skill, "Base log-blend (#8)")
        rule = _line(A, "`macro_modes`:")
        self.assertIn("sqrt((1 + r_national)(1 + r_proxy)) - 1", rule, "schema Base rule (#8)")
        self.assertAlmostEqual(F.base_macro_factor(0.21, 0.0), 0.1, places=12)

    def test_numeric_defaults_are_expert_heuristic_sliders(self):
        rule = _line(A, "`residual_params.useful_life_yrs`")
        for part in ("`residual_params.floor_pct`", "`renovation_model.step`", "`capex_items[].step`",
                     "`Expert Heuristic` starting points", "live sliders"):
            self.assertIn(part, rule, "schema defaults rule omits %r (#19)" % part)
        m5 = _line(S, "**M5 depreciation inputs:**")
        for part in ("$L$", "$f_{\\text{min}}$", "`Expert Heuristic`", "live dashboard sliders"):
            self.assertIn(part, m5, "SKILL.md M5 inputs rule omits %r (#19)" % part)
        self.assertIn("`f_min`", _line(D, "**Card 2 — Property Condition"), "blueprint has no L / f_min slider (#19)")


if __name__ == "__main__":
    unittest.main()
