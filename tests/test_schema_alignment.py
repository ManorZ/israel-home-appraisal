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
        # c9: the bundle holds a number (a "a|b|c" placeholder would be NaN if copied into JS); the
        # tiering lives in the field rule, and the dashboard recomputes it live (inconsistency #6).
        step = bundle()["bid_strategy_params"]["round_step_nis"]
        self.assertIsInstance(step, int, "round_step_nis example must be numeric, not a placeholder string (c9)")
        self.assertIn(step, {F.round_step(3_000_000), F.round_step(1_500_000), F.round_step(1_499_999)})
        self.assertIn("follows the price tier of the live `netMu`", read_skill_file(A))
        self.assertIn("The bundle stores the step for the build-time `netMu`; the dashboard recomputes the tier "
                      "live from `netMu`.", _line(A, "`round_step_nis` follows the price tier"), "(c9)")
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
        line = _line(S, "Round each endpoint to the nearest step")
        self.assertEqual(line.count("nearest"), 1, "Phase 7 rounding sentence repeats 'nearest' (c9)")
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


def _file_section(code, start, end):
    return _section(read_skill_file(code), start, end)


class InputAcquisitionC5(unittest.TestCase):
    """c5: input-acquisition lessons from the accepted real run (generic, no geography): ask, never
    search, for missing inputs; Tax Authority HTML-xls; CBS API conventions; cap cross-validation;
    shared-gush proxy clusters; identical 0.50 rows. Cross-checked against the oracle."""
    longMessage = False

    def test_missing_inputs_are_asked_for_never_searched(self):
        sec2 = _file_section(S, "## 2. Pluggable Execution Modes", "## 3.")
        line = next((l for l in sec2.splitlines() if l.startswith("**Missing inputs:**")), "")
        for part in ("ask the user to place it at a named path", "and wait",
                     "Never search the user's home, personal, or Windows folders for it"):
            self.assertIn(part, line, "section 2 missing-inputs rule omits %r (c5a)" % part)

    def test_tax_export_format_matches_parser(self):
        from oracle import taxexport as T
        import html as _html
        fmt = "GGGGGG-PPPP-SSS-SS"
        self.assertIn("`%s`" % fmt, _line(S, "secapp `.xls` downloads"), "Phase 2 format note (c5b)")
        rule = _line(A, "**Export format:**")
        self.assertIn("`%s`" % fmt, rule, "fetch_tax_deals format note (c5b)")
        sample = "-".join("1".zfill(len(seg)) for seg in fmt.split("-"))
        self.assertEqual(T.parse_gush_key(sample), (1, 1, 1), "stated key format must parse (c5b)")
        for cell in T.HEADER:
            self.assertIn("`%s`" % _html.unescape(cell), rule, "column order omits %s (c5b)" % cell)
        sec = _file_section(A, "### 1.2 `fetch_tax_deals`", "### 1.3")
        self.assertIn(rule, sec, "export format note belongs under fetch_tax_deals (c5b)")

    def test_cbs_api_detail_lives_in_references_marked_verify_live(self):
        sec = _file_section(A, "### 1.5 `fetch_cbs_index`", "### 1.6")
        api = next((l for l in sec.splitlines() if "**CBS API" in l), "")
        for part in ("verify live", "index/data/price?id=<code>", "index/catalog/chapter?id=aa",
                     "one national housing price series and six district series"):
            self.assertIn(part, api, "fetch_cbs_index API note omits %r (c5c)" % part)
        skill = read_skill_file(S)
        self.assertNotIn("index/data/price", skill, "API detail belongs in references/, not SKILL.md (c5c)")
        self.assertIn("`fetch_cbs_index`", _line(S, "Prefer the CBS API"), "SKILL.md points to the adapter (c5c)")

    def test_cbs_conventions_match_oracle(self):
        for code in (S, A):
            self.assertIn("a value labeled month M covers months M and M+1", read_skill_file(code), code)
        self.assertIn("m−1 and m", _line(S, "a value labeled month M covers"), "SKILL.md sale mapping (c5c)")
        self.assertIn("chain-link earlier periods to the national series", _line(S, "Prefer the CBS API"))
        self.assertIn('"chain_linked": false', _file_section(A, "### 1.5 `fetch_cbs_index`", "### 1.6"),
                      "series_district entries carry chain_linked (c5c)")
        self.assertEqual(F.cbs_labels_for_month(2025, 1), ["2024-12", "2025-01"])
        self.assertAlmostEqual(F.cbs_sale_index({"2024-12": 100.0, "2025-01": 102.0}, "2025-01-15"), 101.0)

    def test_cap_cross_validation(self):
        line = _line(S, "Cross-validate each fetched $C_Y$")
        self.assertIn("1,000 NIS", line, "cross-check uses the detector tolerance (c5d)")
        caps = next(b for b in json_blocks(read_skill_file(A)) if "mas_shevach_single_home_caps" in b)
        self.assertIn("export_confirmed", caps["mas_shevach_single_home_caps"]["YYYY"], "(c5d)")
        self.assertTrue(F.cap_cross_check([4_000_000, 4_000_000, 1_000_000], 4_000_500)["confirmed"])

    def test_shared_gush_proxy_clusters(self):
        sec = _file_section(S, "**Part B", "### Phase 6")
        line = next((l for l in sec.splitlines() if "cluster by `gush × settlement label`" in l), "")
        self.assertIn("GovMap screenshot", line, "mislabel confirmation (c5e)")
        self.assertEqual(F.proxy_cluster_id(90001, "כפר דוגמה", shared_gushes={90001}), "90001:כפר דוגמה")
        self.assertEqual(F.proxy_cluster_id(90002, "כפר דוגמה", shared_gushes={90001}), "90002")

    def test_identical_halves_rule(self):
        line = _line(S, "Two identical `0.50` rows")
        for part in ("no other `0.50` history", "before step 1 merges them", "`SHARED_LOT_050_AMBIGUOUS`"):
            self.assertIn(part, line, "SKILL.md 4.5 identical-halves rule omits %r (c5f)" % part)
        self.assertEqual(F.F_HALF_AMBIGUOUS, "SHARED_LOT_050_AMBIGUOUS")
        self.assertIn(F.F_HALF_AMBIGUOUS, _file_section(A, "## 3. Forensic Cleaning Pseudocode", "return valid"),
                      "pseudocode flags ambiguous identical halves (c5f)")


def _part_b():
    return _file_section(S, "**Part B", "### Phase 6")


class ProxyTrendMethodC6(unittest.TestCase):
    """c6: Phase 5B proxy curve as the accepted run fitted it (generic): nature filter, semi-annual
    hedonic with cluster FE, thin early periods merged, 3.5-MAD trim, precision-weighted endpoint
    smoothing with SEs, BMN diagnostic, proxy vs CBS side by side, cluster FE table as the peer
    level-check evidence. Short rule in SKILL.md, formulas in references §4, both = the oracle."""
    longMessage = False

    def ref(self):
        text = read_skill_file(A)
        self.assertIn("## 4. Proxy Time-Trend Method", text, "references §4 missing (c6)")
        return text[text.index("## 4. Proxy Time-Trend Method"):]

    def test_nature_filter_before_fit(self):
        b = _part_b()
        self.assertIn("**Dwelling-nature filter:** before fitting", b, "SKILL.md 5B nature filter (c6)")
        self.assertIn("`מהות`", _line(S, "**Dwelling-nature filter:**"), "filter keys on the official term (c6)")
        self.assertIn("dwelling nature (`מהות`) before any fit", self.ref(), "references §4 inputs (c6)")
        self.assertFalse(F.proxy_nature_ok(["בית בודד", "דירה"], ["בית בודד"]))

    def test_semiannual_hedonic_with_cluster_fe(self):
        b = _part_b()
        self.assertIn("**semi-annual** periods", b)
        self.assertIn("\\alpha_{c(i)}", b, "cluster FE in the 5B equation (c6)")
        self.assertNotIn("\\alpha_{g(i)}", b, "gush-only FE replaced by cluster FE (c6)")
        self.assertIn("`gush × settlement label`", _line(S, "cluster fixed effects ($\\alpha_c$"))
        self.assertEqual(F.semiannual_period("2024-07-01"), "2024H2")

    def test_period_merge_rule(self):
        line = _line(S, "merge thin early periods")
        self.assertIn("never merge the latest period", line, "(c6)")
        self.assertIn("never merge the latest period", self.ref(), "(c6)")
        m = F.merge_early_periods({"p1": 1, "p2": 1}, min_n=5)
        self.assertEqual(m["p2"], "p2")

    def test_trim_threshold_matches_oracle(self):
        k, sd = F.PROXY_TRIM_K, F.MAD_TO_SD
        self.assertIn("%s \\times %s \\times \\text{MAD}" % (k, sd), _part_b(), "SKILL.md trim (c6)")
        self.assertIn("`|e_i| > %s × %s × MAD`" % (k, sd), self.ref(), "references trim (c6)")
        self.assertIn("log the trimmed count", _part_b(), "trim count logged (c6)")

    def test_precision_weighted_smoothing(self):
        line = _line(S, "precision-weighted (inverse-variance, $\\text{SE}^{-2}$)")
        for part in ("centred 3-period window (2 at the ends)", "propagate SEs"):
            self.assertIn(part, line, "SKILL.md smoothing omits %r (c6)" % part)
        self.assertIn("on the smoothed curve", _part_b())
        ref = self.ref()
        for part in ("`w_kq = (1/SE_q²) / Σ_{q∈W_k} (1/SE_q²)`", "`c = w_T − w_t`",
                     "`SE(ln(1 + r_time)) = sqrt(cᵀ Σ_γ c)`", "largest precision of the other periods"):
            self.assertIn(part, ref, "references §4 omits %r (c6)" % part)

    def test_bmn_is_a_diagnostic(self):
        line = _line(S, "Bailey-Muth-Nourse")
        self.assertIn("do not weight it", line, "(c6)")
        self.assertNotIn("Preferred", line, "BMN is no longer a preferred curve option (c6)")
        self.assertIn("**Curve — Time-Dummy Hedonic:**", _part_b())

    def test_proxy_vs_cbs_side_by_side(self):
        line = _line(S, "**Compare** the local proxy slope")
        self.assertIn("always report both", line, "(c6)")
        self.assertIn("`proxy_trend.series`", self.ref(), "side-by-side table has a bundle home (c6)")

    def test_cluster_fe_table_is_peer_evidence(self):
        line = _line(S, "**Cluster fixed-effect table:**")
        self.assertIn("Strict Separation Rule's price-level check", line, "ties to c3 peer rule (c6)")
        self.assertIn("stay primary", line, "subject deals never become proxies (c6)")
        self.assertIn("user approval **and** no material gap", self.ref(), "(c6)")
        self.assertEqual(F.peer_price_role(True, F.cluster_level_gap(0.0, 0.0) != 0.0), "price_peer")
        self.assertEqual(F.peer_price_role(False, False), "trend_only", "no approval -> trend-only")

    def test_formulas_live_in_references(self):
        self.assertIn("`references/adapters_and_schema.md` §4", _part_b())
        self.assertNotIn("w_kq", read_skill_file(S), "weight formula belongs in references (c6)")


def _qa_items():
    return [l for l in read_skill_file(D).splitlines() if l.startswith("* [ ]")]


class DashboardHardeningC7(unittest.TestCase):
    """c7 (#20, #21 + run lessons): CDN libraries stay allowed but the file degrades gracefully
    offline; the Guardrail 5 disclaimer is a dashboard requirement and a QA item; Forest labels
    use lane / collision avoidance (oracle assign_label_lanes); QA runs headlessly when possible."""
    longMessage = False

    def test_cdn_allowed_with_offline_fallback(self):
        bp = read_skill_file(D)
        self.assertIn("Use CDN links only for fonts", bp, "CDN allowlist kept (accepted run used CDN Chart.js)")
        off = _line(D, "* **Offline Fallback:**")
        for part in ("`typeof Chart === 'undefined'`", "hide each chart canvas and show an inline note",
                     "every number and table"):
            self.assertIn(part, off, "blueprint offline fallback omits %r (#20)" % part)
        p8 = _line(S, "**Generate the single-file interactive HTML dashboard**")
        self.assertIn("all CSS/JS inline in one file", p8)
        self.assertIn("every number and table must still render offline", p8,
                      "SKILL.md Phase 8 must reconcile 'inline' with the CDN allowlist (#20)")
        qa = next((l for l in _qa_items() if "**Offline fallback:**" in l), "")
        self.assertIn("DOM ID audit still passes", qa, "offline QA item keeps the DOM ID audit (#20)")

    def test_disclaimer_is_a_dashboard_requirement(self):
        g5 = _line(S, "**Advisory disclaimer:**")
        phrase = re.search(r"\*\*not\*\* a certified real-estate appraisal \(`[^`]+`\)", g5).group(0)
        layout = _file_section(D, "## 2. Structural Layout", "## 3. Live Math Engine Rules")
        self.assertIn(phrase, layout, "blueprint layout must carry the Guardrail 5 wording (#21)")
        self.assertIn("header or footer", _line(D, "* **Advisory Disclaimer"), "(#21)")
        qa = next((l for l in _qa_items() if "**Advisory disclaimer:**" in l), "")
        self.assertIn("Guardrail 5", qa, "disclaimer QA item (#21)")
        self.assertIn("Guardrail 5 disclaimer", _line(S, "**Generate the single-file interactive HTML dashboard**"))

    def test_forest_label_lanes_rule_matches_oracle(self):
        rule = _line(D, "* **Label Collision Avoidance:**")
        for part in ("never overlap each other or fall outside the SVG `viewBox`",
                     "first lane where it clears every label already placed", "clamp"):
            self.assertIn(part, rule, "blueprint label rule omits %r" % part)
        self.assertTrue(any("**Forest label collisions:**" in l for l in _qa_items()), "label QA item")
        # two labels whose markers nearly coincide (mu vs Ask) -> different lanes; a far one reuses lane 0
        ext = [F.label_extent("μ 2.90M", 300, 12, "middle"), F.label_extent("Ask 2.95M", 310, 12, "middle"),
               F.label_extent("Rebuild 4.1M", 600, 12, "middle")]
        self.assertEqual(F.assign_label_lanes(ext), [0, 1, 0])
        self.assertEqual(F.clamp_extent(-10, 40, 700), (0.0, 50))
        self.assertEqual(F.clamp_extent(680, 720, 700), (660, 700.0))

    def test_headless_qa_recipe(self):
        bp = read_skill_file(D)
        self.assertIn("## 5. Headless QA Recipe", bp, "blueprint headless QA recipe missing (c7)")
        rec = bp[bp.index("## 5. Headless QA Recipe"):]
        for part in ("`node` + `jsdom`", "no `Chart` global", "no `NaN`, `undefined` or `Infinity`",
                     "changes net value (`μ − CapEx`) but leaves `σ_total`", "switching macro mode changes `μ`",
                     "If Node is not available"):
            self.assertIn(part, rec, "headless QA recipe omits %r" % part)
        self.assertNotIn("```", rec, "recipe, not bundled run code (Guardrail 1)")
        self.assertIn("run its QA checklist headlessly when Node is available",
                      _line(S, "**Generate the single-file interactive HTML dashboard**"))

    def test_qa_checklist_count(self):
        self.assertEqual(len(_qa_items()), 16, "13 items + offline fallback, disclaimer, label collisions (c7)")


class MinorFollowupsC9(unittest.TestCase):
    """c9: iteration-2 minor notes: ceiling-bound walk-away rounds down (SKILL.md, schema, blueprint =
    oracle), stale CBS hook wording, README / example wording aligned with the Phase 5 density rule
    and Phase 5B (semi-annual curve, BMN diagnostic only)."""
    longMessage = False

    def test_walk_away_rounds_down_when_ceiling_binds(self):
        rule = _line(S, "**Rational Walk-Away Ceiling:**")
        self.assertIn("round it **down** to the step instead", rule, "SKILL.md walk-away rounding (c9)")
        self.assertIn("so it never exceeds `rebuild_ceiling_low`", rule)
        self.assertIn("in which case it is rounded **down** (never above `rebuild_ceiling.low_nis`)",
                      _line(A, "walk-away `netMu × (1 + walk_away_pct)`"), "schema field rule (c9)")
        self.assertIn("rounded down to the step whenever nearest rounding would exceed the active rebuild ceiling",
                      _line(D, "1. **Zero hardcoded rounded results"), "blueprint engine rule (c9)")
        # off-grid ceiling: nearest would give 3,350,000 > 3,330,000; the rule gives 3,300,000
        b = F.buyer_bands(3_280_000, elevated=True, rebuild_low=3_330_000)
        self.assertEqual(b["walk_away"], 3_300_000)
        self.assertFalse(b["walk_away_above_ceiling"])
        self.assertNotIn("walk-away is rounded after the min()", F.AMBIGUITY_CHOICES["rounding"],
                         "the walk-away rounding ambiguity is settled (c9)")

    def test_cbs_hook_is_mcp_wrapper_of_documented_api(self):
        a = read_skill_file(A)
        self.assertNotIn("Direct query against CBS public price-index API", a, "stale hook (c9)")
        self.assertIn("MCP wrapper around the CBS price-index API above", a)

    def test_readme_proxy_trend_follows_density_rule(self):
        line = _line("README.md", "**Phase 5 — Geometry")
        self.assertNotIn("optional proxy-gush slope modeling", line, "README contradicts SKILL density rule (c9)")
        self.assertIn("mandatory when density is Sparse, recommended when Moderate", line)
        self.assertIn("Proxy time-trend is optional.", read_skill_file(S), "SKILL.md density rule unchanged")

    def test_example_proxy_prompt_matches_phase_5b(self):
        line = _line("examples/prompt_examples_for_israel_home_appraisal.md", "`r_time`, ")
        for stale in ("חצי-שנתי או שנתי", "ו/או אינדקס מכירות חוזרות", "אפקט קבוע פר גוש"):
            self.assertNotIn(stale, line, "example still describes the old proxy method: %r (c9)" % stale)
        for part in ("חצי-שנתי", "`gush × settlement label`", "BMN", "לא משוקלל"):
            self.assertIn(part, line, "example omits %r (c9)" % part)


if __name__ == "__main__":
    unittest.main()
