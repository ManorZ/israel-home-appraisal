"""Layer 2 - Phase 4 / 5A forensic cleaning, pinned by the stdlib oracle.

Each scenario in fixtures/forensic_scenarios.json (SYNTHETIC data only) is run
through oracle.forensics.run_phase4 and compared to exact expected outcomes,
including boundary near-misses. The oracle encodes SKILL.md rules literally;
see oracle.forensics.AMBIGUITY_CHOICES for readings the spec leaves open.
"""
import os
import unittest

from _common import FIXTURES, REPO_ROOT, load_scenarios
from oracle import forensics as F
from oracle import taxexport as T

CFG, SCOPE, CAPS, SCEN = load_scenarios()
VAL = CFG["valuation_date"]


def run(name, incomplete_policy="flag_only"):
    s = SCEN[name]
    return F.run_phase4(s["rows"], scope=SCOPE, caps=CAPS, valuation_date=VAL,
                        expected_label=CFG["expected_settlement_label"], geometry=s["geometry"],
                        incomplete_policy=incomplete_policy)


def deal(out, parcel, date=None, gush=90001):
    return F.find(out["deals"], gush, parcel, date)


class DeclaredGuard(unittest.TestCase):
    """Phase 4.3 anti-double-count guard: count>1 and (max>=0.98*sum(sv) or sum(dc)>1.05*sum(sv))."""

    def test_unit_rule(self):
        self.assertEqual(F.reconcile_declared([4_900_000, 300_000], 5_000_000), (4_900_000, True))
        self.assertEqual(F.reconcile_declared([4_899_000, 300_000], 5_000_000), (5_199_000, False))
        self.assertEqual(F.reconcile_declared([2_600_000, 2_650_001], 5_000_000), (2_650_001, True))
        self.assertEqual(F.reconcile_declared([2_600_000, 2_650_000], 5_000_000), (5_250_000, False))
        # single row never triggers, even if declared >> sale value
        self.assertEqual(F.reconcile_declared([9_000_000], 5_000_000), (9_000_000, False))

    def test_s03_max_ratio_equality_triggers(self):
        d = deal(run("S03"), 20)
        self.assertEqual((d["sale_value"], d["declared"], d["part_sold"]), (5_000_000, 4_900_000, 1.0))
        self.assertIn(F.F_DECLARED_DUP, d["flags"])
        self.assertIn(F.F_OVERRIDE, d["flags"])
        self.assertTrue(d["valid"])

    def test_s04_sum_ratio_only_takes_max(self):
        d = deal(run("S04"), 21)
        self.assertEqual((d["sale_value"], d["declared"]), (4_000_000, 2_250_000))
        self.assertEqual(sorted(d["flags"]), sorted([F.F_DECLARED_DUP, F.F_OVERRIDE]))

    def test_s05_near_misses_sum_normally(self):
        out = run("S05")
        a, b = deal(out, 22), deal(out, 23)
        self.assertEqual((a["sale_value"], a["declared"], a["flags"]), (5_000_000, 5_240_000, [F.F_OVERRIDE]))
        self.assertEqual((b["sale_value"], b["declared"], b["flags"]), (5_000_000, 5_199_000, [F.F_OVERRIDE]))

    def test_s07_duplicated_part_indicator_not_doubled(self):
        d = deal(run("S07"), 32)
        self.assertEqual((d["sale_value"], d["declared"], d["part_sold"]), (3_500_000, 3_500_000, 2.0))
        self.assertEqual(sorted(d["flags"]), sorted([F.F_DECLARED_DUP, F.F_DUP_PART]))
        self.assertEqual(d["unit"], "whole")
        self.assertTrue(d["valid"])


class CapSplitDetector(unittest.TestCase):
    """Phase 4.4: |v - C_Y| <= 1,000 or |v - 0.5*C_Y| <= 1,000, per row and per grouped deal."""

    def test_unit_boundaries(self):
        C = 4_600_000
        for v, hit in [(C, True), (C + 1000, True), (C - 1000, True), (C + 1001, False),
                       (C / 2 + 1000, True), (C / 2 - 1001, False), (3_000_000, False)]:
            self.assertEqual(F.cap_split_hit(v, C), hit, v)
        self.assertFalse(F.cap_split_hit(C, None), "missing cap year must not flag")

    def test_s01_row_500_from_cap(self):
        out = run("S01")
        d = deal(out, 10)
        self.assertEqual((d["sale_value"], d["declared"], d["part_sold"]), (6_000_000, 6_000_000, 1.0))
        self.assertEqual(sorted(d["flags"]), sorted([F.F_CAP, F.F_SPLIT_NATURE]))
        self.assertTrue(d["valid"])
        self.assertEqual(deal(out, 11)["flags"], [], "1,500 from C must not flag")

    def test_s02_half_cap_inclusive_1000(self):
        out = run("S02")
        d = deal(out, 12)
        self.assertEqual((d["sale_value"], d["part_sold"], d["flags"]), (4_544_000, 1.0, [F.F_CAP]))
        self.assertEqual(deal(out, 13)["flags"], [], "1,001 from 0.5C must not flag")
        # Isolation: S02-b (exactly 0.5C + 1,000) is the only trigger in deal 12.
        # Moving it 1 NIS further out must clear the flag, so the scenario really
        # tests the inclusive edge and not some other row or the grouped sum.
        rows = [dict(r) for r in SCEN["S02"]["rows"]]
        for r in rows:
            if r["row_id"] == "S02-b":
                r["sale_value"] += 1
                r["declared_consideration"] += 1
        moved = F.run_phase4(rows, scope=SCOPE, caps=CAPS, valuation_date=VAL,
                             expected_label=CFG["expected_settlement_label"])
        self.assertEqual(deal(moved, 12)["flags"], [], "only the 1,000-NIS row may trigger deal 12")

    def test_caps_come_from_config(self):
        # same row, different statutory table -> different outcome (no hardcoded caps)
        rows = SCEN["S01"]["rows"]
        out = F.run_phase4(rows, scope=SCOPE, caps={2023: 9_000_000}, valuation_date=VAL,
                           expected_label=CFG["expected_settlement_label"])
        self.assertNotIn(F.F_CAP, deal(out, 10)["flags"])


class PartSold(unittest.TestCase):
    """Phase 4.4/4.5/4.6: part_sold flags, 0.50 disambiguation, tiny fractions."""

    def test_unit_flags(self):
        self.assertEqual(F.part_sold_flags(0.989), [F.F_INCOMPLETE])
        self.assertEqual(F.part_sold_flags(0.99), [])
        self.assertEqual(F.part_sold_flags(1.01), [])
        self.assertEqual(F.part_sold_flags(1.011), [F.F_DUP_PART])
        self.assertEqual(F.part_sold_flags(0.6 + 0.39), [], "0.6+0.39 must round to 0.99")

    def test_half_detection_tolerance_inclusive(self):
        # SKILL.md 4.5: a 0.50 share is |part_sold_sum - 0.50| <= 0.02, edges inclusive despite float error.
        for ps, half in [(0.50, True), (0.52, True), (0.48, True), (0.25 + 0.27, True),
                         (0.5201, False), (0.4799, False), (0.53, False), (1.0, False)]:
            self.assertEqual(F.is_half(ps), half, ps)

    def test_s06(self):
        # SKILL.md 4.4 flags a 0.75 share; whether it is also excluded is split between
        # SKILL.md 4.6 (no such exclusion) and adapters_and_schema.md step 6 (< 0.98 excluded).
        # Pin both readings; the policy-independent part is the flag and the un-doubled value.
        expected_valid = {"flag_only": (True, []), "pseudocode": (False, [F.INCOMPLETE_REASON])}
        for policy in F.INCOMPLETE_POLICIES:
            with self.subTest(policy=policy):
                out = run("S06", policy)
                a, b = deal(out, 30), deal(out, 31)
                self.assertEqual((a["part_sold"], a["sale_value"], a["flags"]), (0.75, 3_000_000, [F.F_INCOMPLETE]))
                self.assertEqual((a["valid"], a["exclusions"]), expected_valid[policy])
                self.assertEqual((b["part_sold"], b["sale_value"], b["flags"], b["unit"], b["valid"]),
                                 (0.99, 4_450_000, [], "whole", True))
        self.assertEqual(set(F.INCOMPLETE_POLICIES), set(expected_valid), "every policy must be pinned")

    def test_incomplete_policy_unit_boundaries(self):
        mk = lambda ps, unit="partial": {"part_sold": ps, "year_built": 2000, "built_area_sqm": 150, "unit": unit}
        for ps, unit, pseudo in [(0.979, "partial", [F.INCOMPLETE_REASON]),
                                 (0.98, "partial", []),              # 0.98 is not < 0.98 (flag only)
                                 (0.50, "half_unverified", [F.INCOMPLETE_REASON]),
                                 (0.50, "half_as_unit", []),         # confirmed unit (is_complete_unit)
                                 (0.25, "partial", [F.INCOMPLETE_REASON]),
                                 (1.00, "whole", [])]:
            with self.subTest(ps=ps, unit=unit):
                self.assertEqual(F.exclusion_reasons(mk(ps, unit)), [], "flag_only never excludes on part_sold>=0.25")
                self.assertEqual(F.exclusion_reasons(mk(ps, unit), incomplete_policy="pseudocode"), pseudo)
        self.assertEqual(F.exclusion_reasons(mk(0.20), incomplete_policy="pseudocode"),
                         ["fractional transfer part_sold<0.25", F.INCOMPLETE_REASON])
        with self.assertRaises(ValueError):
            F.exclusion_reasons(mk(1.0), incomplete_policy="other")

    def test_s08_half_repeat_vs_lone_half(self):
        out = run("S08")
        for date, price in [("2016-05-01", 1_500_000), ("2024-09-01", 2_600_000)]:
            d = deal(out, 40, date)
            self.assertEqual(d["unit"], "half_as_unit")
            self.assertEqual(d["sale_value"], price, "0.50 sale must never be multiplied by 2")
            self.assertIn(F.F_HALF_UNIT, d["flags"])
        c = deal(out, 41)
        self.assertEqual((c["unit"], c["sale_value"]), ("half_unverified", 2_500_000))
        self.assertIn(F.F_HALF_VERIFY, c["flags"])
        self.assertTrue(c["valid"], "flag_only (SKILL.md 4.5): lone 0.50 kept, marked needs verification")
        (pair,) = out["pairs"]
        self.assertEqual(pair["area_tag"], "Similar Built Area")
        self.assertEqual(F.m4_reasons(pair, VAL), ["t2 older than 24 months"])
        # adapters_and_schema.md step 6: the lone unverified 0.50 is excluded; confirmed halves stay.
        po = run("S08", "pseudocode")
        pc = deal(po, 41)
        self.assertEqual((pc["unit"], pc["sale_value"], pc["valid"], pc["exclusions"]),
                         ("half_unverified", 2_500_000, False, [F.INCOMPLETE_REASON]))
        self.assertTrue(all(deal(po, 40, d)["valid"] for d in ("2016-05-01", "2024-09-01")))
        self.assertEqual([p["key"][1] for p in po["pairs"]], [40])

    def test_orthophoto_two_dwellings_makes_unit(self):
        rows = [r for r in SCEN["S08"]["rows"] if r["parcel"] == 41]
        out = F.run_phase4(rows, scope=SCOPE, caps=CAPS, valuation_date=VAL,
                           expected_label=CFG["expected_settlement_label"],
                           two_dwelling_parcels={(90001, 41)})
        self.assertEqual(deal(out, 41)["unit"], "half_as_unit")

    def test_s09_tiny_fraction(self):
        out = run("S09")
        self.assertEqual(deal(out, 50)["exclusions"], ["fractional transfer part_sold<0.25"])
        self.assertFalse(deal(out, 50)["valid"])
        self.assertEqual(deal(out, 51)["exclusions"], [], "0.25 is not < 0.25")
        self.assertTrue(deal(out, 51)["valid"])

    def test_verified_condo_unit_not_tiny_excluded(self):
        d = {"part_sold": 0.1, "year_built": 2000, "built_area_sqm": 80}
        self.assertEqual(F.exclusion_reasons(d, verified_condo=True), [])


class Exclusions(unittest.TestCase):
    def test_s10_land_rights_only(self):
        out = run("S10")
        self.assertEqual(deal(out, 60)["exclusions"], ["year_built==0"])
        self.assertEqual(deal(out, 61)["exclusions"], ["built_area<=5"])
        self.assertEqual(deal(out, 62)["exclusions"], [])
        self.assertEqual(len(out["valid"]), 1)

    def test_s18_mad_outlier_flag_only(self):
        vals = [r["sale_value"] for r in SCEN["S18"]["rows"]]
        self.assertEqual(F.mad_outlier_flags(vals), [False, False, False, False, True])
        self.assertEqual(F.median(vals), 3_200_000)
        self.assertEqual(len(run("S18")["valid"]), 5, "outliers are flagged, never auto-removed")

    def test_mad_degenerate(self):
        self.assertEqual(F.mad_outlier_flags([]), [])
        self.assertEqual(F.mad_outlier_flags([5, 5, 5]), [False, False, False])


class ScopeAndLabels(unittest.TestCase):
    """Phase 4.2: geographic scope by gush/parcel, settlement label is audited never filtered."""

    def test_s13_mislabel_is_kept(self):
        out = run("S13")
        self.assertEqual(out["label_counts"], {90001: {CFG["expected_settlement_label"]: 3, "מושב שכן": 1}})
        self.assertEqual([r["row_id"] for r in out["mislabeled"]], ["S13-a"])
        self.assertEqual(len(out["valid"]), 4)

    def test_s14_audit_bucket(self):
        out = run("S14")
        self.assertEqual([d["parcel"] for d in out["valid"]], [99])
        self.assertEqual([(r["row_id"], r["scope_reason"]) for r in out["audit_rows"]], [
            ("S14-b", "parcel outside approved range 1-99"),
            ("S14-c", "parcel outside approved range 1-99"),
            ("S14-d", "gush not in approved scope")])
        self.assertEqual(len(out["audit_deals"]), 3, "neighbour rows are kept for audit, not dropped")


class Dedupe(unittest.TestCase):
    """Phase 4.1: 8-field key (no source_file)."""

    def test_s15_cross_file_duplicate(self):
        out = run("S15")
        self.assertEqual(len(out["duplicates_removed"]), 1)
        self.assertTrue(out["duplicates_removed"][0]["cross_file"])
        d = deal(out, 95)
        self.assertEqual((d["sale_value"], d["part_sold"], d["flags"]), (3_800_000, 1.0, []))

    def test_s15b_within_file_identical_rows_literal(self):
        # Literal key merges these; the result is a lone 0.50 needing verification (never x2).
        out = run("S15b")
        self.assertEqual(len(out["duplicates_removed"]), 1)
        self.assertFalse(out["duplicates_removed"][0]["cross_file"])
        d = deal(out, 96)
        self.assertEqual((d["sale_value"], d["part_sold"], d["unit"]), (2_700_000, 0.5, "half_unverified"))

    def test_key_fields(self):
        self.assertEqual(F.DEDUPE_KEY, ("gush", "parcel", "sub_parcel", "sale_date", "asset_nature",
                                        "part_sold", "sale_value", "declared_consideration"))
        self.assertEqual(F.GROUP_KEY, ("gush", "parcel", "sub_parcel", "sale_date"))


class GeometryAndRegressions(unittest.TestCase):
    """Phase 5A: lot == built (+-2) and YEAR_BUILT_REGRESSION."""

    def test_s11_lot_eq_built(self):
        out = run("S11")
        self.assertIn(F.F_LOT_EQ_BUILT, deal(out, 70)["flags"])
        self.assertIn(F.F_LOT_EQ_BUILT, deal(out, 72)["flags"])
        self.assertNotIn(F.F_LOT_EQ_BUILT, deal(out, 71)["flags"], "+3 sqm is outside +-2")
        self.assertTrue(all(d["valid"] for d in out["deals"]),
                        "lot==built excludes from land/built regressions only, not from the dataset")

    def test_lot_eq_built_only_single_family_or_duplex(self):
        # SKILL.md 5A: the check applies "on single-family/duplex homes".
        rows = SCEN["S11"]["rows"]
        for dwelling, flagged in [("single", True), ("duplex", True), ("multi", False)]:
            geo = {(90001, 70): {"lot": 300, "dwelling": dwelling}}
            out = F.run_phase4(rows, scope=SCOPE, caps=CAPS, valuation_date=VAL,
                               expected_label=CFG["expected_settlement_label"], geometry=geo)
            self.assertEqual(F.F_LOT_EQ_BUILT in deal(out, 70)["flags"], flagged, dwelling)

    def test_s12_year_built_regression(self):
        out = run("S12")
        self.assertIn(F.F_YBR, deal(out, 80, "2022-06-01")["flags"])
        self.assertNotIn(F.F_YBR, deal(out, 80, "2015-03-01")["flags"], "earlier deal is not flagged")
        self.assertFalse(any(F.F_YBR in d["flags"] for d in out["deals"] if d["parcel"] == 81))
        p80 = [p for p in out["pairs"] if p["key"][1] == 80][0]
        self.assertIn(F.F_YBR, F.m4_reasons(p80, VAL))

    def test_ybr_against_non_adjacent_earlier(self):
        mk = lambda d, yb: {"gush": 1, "parcel": 1, "sub_parcel": 0, "sale_date": d, "year_built": yb, "flags": []}
        ds = [mk("2000-01-01", 2000), mk("2005-01-01", 1990), mk("2010-01-01", 1995)]
        F.year_built_regressions(ds)
        self.assertEqual([F.F_YBR in d["flags"] for d in ds], [False, True, True])

    def test_all_repeat_sales_pairs_not_only_consecutive(self):
        # SKILL.md 4.7: "Match all repeat-sales pairs (t1, t2)" -> 3 sales give 3 pairs.
        mk = lambda d, p: {"gush": 1, "parcel": 1, "sub_parcel": 0, "sale_date": d, "sale_value": p,
                           "part_sold": 1.0, "year_built": 2000, "built_area_sqm": 150, "flags": [],
                           "valid": True}
        ds = [mk("2010-01-01", 1_013_000), mk("2016-01-01", 1_517_000), mk("2025-06-01", 2_471_000)]
        got = sorted((p["t1"], p["t2"]) for p in F.repeat_sales_pairs(ds))
        self.assertEqual(got, [("2010-01-01", "2016-01-01"), ("2010-01-01", "2025-06-01"),
                               ("2016-01-01", "2025-06-01")])


class RepeatSalesAndM4(unittest.TestCase):
    """Phase 4.7 area tag and Phase 6 M4 long-span qualification."""

    def test_area_tag_boundaries(self):
        self.assertEqual(F.area_tag(100, 125), "Similar Built Area")
        self.assertEqual(F.area_tag(100, 126), "Major Expansion")
        self.assertEqual(F.area_tag(200, 230), "Similar Built Area")
        self.assertEqual(F.area_tag(200, 231), "Major Expansion")

    def test_s16_tags(self):
        tags = {p["key"][1]: p["area_tag"] for p in run("S16")["pairs"]}
        self.assertEqual(tags, {100: "Similar Built Area", 101: "Major Expansion",
                                102: "Similar Built Area", 103: "Major Expansion"})

    def test_s17a_two_pairs_m4_active(self):
        out = run("S17a")
        reasons = {p["key"][1]: F.m4_reasons(p, VAL) for p in out["pairs"]}
        self.assertEqual(reasons, {110: [], 111: [], 112: ["span < 5.0 yrs"], 113: ["t2 older than 24 months"]})
        self.assertTrue(out["m4"]["active"])
        self.assertEqual(out["m4"]["reference_only"], [])

    def test_span_and_staleness_calendar_edges(self):
        # AMBIGUITY_CHOICES['time_units']: years = days/365.25, months = days/30.4375 (reference run).
        mk = lambda t1, t2: {"tier_match": True, "area_tag": "Similar Built Area", "ybr": False,
                             "t1": t1, "t2": t2, "span_yrs": F.years_between(t1, t2)}
        # exactly 5 calendar years, one leap day (1826 d) -> 4.9993 yrs -> rejected
        self.assertEqual(F.m4_reasons(mk("2021-01-01", "2026-01-01"), "2026-06-01"), ["span < 5.0 yrs"])
        # exactly 5 calendar years, two leap days (1827 d) -> 5.0021 yrs -> accepted
        self.assertEqual(F.m4_reasons(mk("2019-12-31", "2024-12-31"), "2026-06-01"), [])
        # exactly 24 calendar months: 730 d (no leap day) = 23.98 mo passes; 731 d = 24.02 mo fails
        self.assertEqual(F.m4_reasons(mk("2014-01-01", "2024-12-20"), "2026-12-20"), [])
        self.assertEqual(F.m4_reasons(mk("2013-01-01", "2023-03-01"), "2025-03-01"),
                         ["t2 older than 24 months"])

    def test_s17b_single_pair_m4_off(self):
        out = run("S17b")
        self.assertIn(F.F_YBR, deal(out, 111, "2025-06-30")["flags"])
        self.assertFalse(out["m4"]["active"])
        self.assertEqual([p["key"][1] for p in out["m4"]["reference_only"]], [110],
                         "single surviving pair is a non-weighted reference")


class TaxExportParser(unittest.TestCase):
    """Tax-Authority HTML-disguised .xls parsing (UTF-8 BOM, <tr><td> rows)."""

    XLS = os.path.join(FIXTURES, "xls")

    def test_bom_and_header_skipped(self):
        path = os.path.join(self.XLS, "tax_90001.xls")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(3), b"\xef\xbb\xbf")
        rows = T.parse_file(path)
        self.assertEqual(len(rows), 10)
        r = rows[0]
        self.assertEqual((r["gush"], r["parcel"], r["sub_parcel"], r["sale_date"]), (90001, 10, 0, "2024-03-10"))
        self.assertEqual((r["declared_consideration"], r["sale_value"], r["part_sold"]), (3_200_000, 3_200_000, 1.0))
        self.assertEqual(r["asset_nature"], "קוטג' חד משפחתי")

    def test_gush_key(self):
        self.assertEqual(T.parse_gush_key(" 090001-0012-000-00 "), (90001, 12, 0))
        with self.assertRaises(ValueError):
            T.parse_gush_key("090001-0012-000")

    def test_round_trip(self):
        rows = T.parse_file(os.path.join(self.XLS, "tax_90002.xls"))
        again = T.parse_text(T.render(rows, 90002, 90002), "tax_90002.xls")
        strip = lambda rs: [{k: v for k, v in r.items() if k != "gush_raw"} for r in rs]
        self.assertEqual(strip(again), strip(rows))

    def test_eval_case_files_match_fixtures(self):
        case = os.path.join(REPO_ROOT, "evals", "phase4-data-audit-gate-synthetic-export", "files")
        for name in sorted(os.listdir(self.XLS)):
            with open(os.path.join(self.XLS, name), "rb") as a, open(os.path.join(case, name), "rb") as b:
                self.assertEqual(a.read(), b.read(), "eval input %s drifted from tests/fixtures/xls" % name)


class Phase4OnSyntheticExports(unittest.TestCase):
    """Oracle run over the three synthetic exports used by eval case
    phase4-data-audit-gate-synthetic-export; grounds that case's grader numbers."""

    @classmethod
    def _run(cls, incomplete_policy):
        xls = os.path.join(FIXTURES, "xls")
        rows = []
        for name in ["tax_90001.xls", "tax_90001_p10-20.xls", "tax_90002.xls"]:
            rows += T.parse_file(os.path.join(xls, name))
        return F.run_phase4(
            rows, scope={90001: "all", 90002: [(1, 50)]},
            caps={2016: 4_450_000, 2022: 4_600_000, 2023: 4_850_000, 2024: 5_000_000, 2025: 5_000_000},
            valuation_date="2026-12-20", expected_label="כפר ניסוי", recent_since="2023-12-20",
            incomplete_policy=incomplete_policy)

    @classmethod
    def setUpClass(cls):
        cls.out = cls._run("flag_only")
        cls.out_pseudo = cls._run("pseudocode")

    def test_counts(self):
        o = self.out
        self.assertEqual(o["raw_rows"], 18)
        self.assertEqual(len(o["duplicates_removed"]), 2)
        self.assertTrue(all(d["cross_file"] for d in o["duplicates_removed"]))
        self.assertEqual(o["unique_rows"], 16)
        self.assertEqual(len(o["deals"]) + len(o["audit_deals"]), 14)
        self.assertEqual(len(o["deals"]), 12)
        # SKILL.md filters scope (step 2) before grouping (step 3): the audit bucket then
        # holds 2 rows, which are also 2 deals, so grader 01 accepts either count order.
        self.assertEqual((len(o["audit_rows"]), len(o["audit_deals"])), (2, 2))

    def test_neighbour_bucket(self):
        self.assertEqual(sorted(d["parcel"] for d in self.out["audit_deals"]), [60, 61])
        self.assertEqual(self.out["audit_median"], 2_300_000)

    def test_exclusions(self):
        ex = {(d["gush"], d["parcel"]): d["exclusions"] for d in self.out["excluded"]}
        self.assertEqual(ex, {(90001, 14): ["fractional transfer part_sold<0.25"],
                              (90001, 15): ["year_built==0", "built_area<=5"]})
        units = sorted(d["unit"] for d in self.out["valid"])
        self.assertEqual(units, ["half_unverified"] + ["whole"] * 9)

    def test_exclusions_pseudocode_reading(self):
        # Grader 03 accepts both readings: 90001/13 (lone 0.50) retained + flagged, or excluded
        # as an unverified incomplete share. Everything else must be identical.
        o, p = self.out, self.out_pseudo
        ex = {(d["gush"], d["parcel"]): d["exclusions"] for d in p["excluded"]}
        self.assertEqual(ex, {(90001, 13): [F.INCOMPLETE_REASON],
                              (90001, 14): ["fractional transfer part_sold<0.25", F.INCOMPLETE_REASON],
                              (90001, 15): ["year_built==0", "built_area<=5"]})
        self.assertEqual(sorted(d["unit"] for d in p["valid"]), ["whole"] * 9)
        self.assertEqual(F.find(p["deals"], 90001, 13)["sale_value"], 1_600_000, "never doubled")
        key = lambda ds: sorted((d["gush"], d["parcel"], d["sale_date"]) for d in ds)
        self.assertEqual(key(p["recent_whole"]), key(o["recent_whole"]))
        self.assertEqual([x["key"] for x in p["pairs"]], [x["key"] for x in o["pairs"]])
        self.assertEqual(key(o["valid"]), sorted(key(p["valid"]) + [(90001, 13, F.find(o["deals"], 90001, 13)["sale_date"])]))

    def test_split_cap_deal(self):
        d = F.find(self.out["deals"], 90001, 11)
        self.assertEqual((d["sale_value"], d["declared"], d["part_sold"]), (5_600_000, 5_600_000, 2.0))
        for f in (F.F_DECLARED_DUP, F.F_CAP, F.F_DUP_PART, F.F_SPLIT_NATURE):
            self.assertIn(f, d["flags"])

    def test_coowner_and_half(self):
        d = F.find(self.out["deals"], 90001, 12)
        self.assertEqual((d["sale_value"], d["part_sold"]), (4_600_500, 1.0))
        self.assertIn(F.F_CAP, d["flags"])
        h = F.find(self.out["deals"], 90001, 13)
        self.assertEqual((h["sale_value"], h["unit"]), (1_600_000, "half_unverified"))

    def test_override_labels_recent(self):
        self.assertIn(F.F_OVERRIDE, F.find(self.out["deals"], 90001, 17)["flags"])
        self.assertEqual(sorted((r["gush"], r["parcel"]) for r in self.out["mislabeled"]), [(90001, 11), (90002, 6)])
        self.assertEqual(sorted((d["gush"], d["parcel"]) for d in self.out["recent_whole"]),
                         [(90001, 10), (90001, 16), (90001, 17), (90002, 5), (90002, 7)])

    def test_repeat_pair(self):
        (p,) = self.out["pairs"]
        self.assertEqual((p["key"], p["t1"], p["t2"], p["area_tag"]),
                         ((90002, 7, 0), "2016-05-01", "2025-05-01", "Similar Built Area"))
        self.assertAlmostEqual(p["span_yrs"], 9.0, places=2)


if __name__ == "__main__":
    unittest.main()
