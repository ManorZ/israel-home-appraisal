"""Layer 2 - Phase 4 / 5A forensic cleaning, pinned by the stdlib oracle.

Each scenario in fixtures/forensic_scenarios.json (SYNTHETIC data only) is run
through oracle.forensics.run_phase4 and compared to exact expected outcomes,
including boundary near-misses. The oracle encodes SKILL.md rules literally;
see oracle.forensics.AMBIGUITY_CHOICES for readings the spec leaves open.
"""
import math
import os
import unittest

from _common import FIXTURES, REPO_ROOT, load_scenarios
from oracle import forensics as F
from oracle import taxexport as T

CFG, SCOPE, CAPS, SCEN = load_scenarios()
VAL = CFG["valuation_date"]


def run(name):
    s = SCEN[name]
    return F.run_phase4(s["rows"], scope=SCOPE, caps=CAPS, valuation_date=VAL,
                        expected_label=CFG["expected_settlement_label"], geometry=s["geometry"])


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
        # c3 (#2): a 0.75 share is flagged AND excluded from price comps as INCOMPLETE_SHARE
        # (kept in the excluded-deals audit table, never doubled); 0.6 + 0.39 = 0.99 is whole.
        out = run("S06")
        a, b = deal(out, 30), deal(out, 31)
        self.assertEqual((a["part_sold"], a["sale_value"], a["flags"]), (0.75, 3_000_000, [F.F_INCOMPLETE]))
        self.assertEqual((a["valid"], a["exclusions"]), (False, [F.F_INCOMPLETE]))
        self.assertIn(a, out["excluded"], "excluded deals stay listed for the audit table")
        self.assertEqual((b["part_sold"], b["sale_value"], b["flags"], b["unit"], b["valid"]),
                         (0.99, 4_450_000, [], "whole", True))

    def test_incomplete_share_exclusion_boundaries(self):
        # c3 (#2): one threshold, 0.99 (= the 4.4 flag), for every share that step 5 does not
        # resolve as one complete unit. A < 0.25 transfer keeps its single tiny-fraction reason.
        mk = lambda ps, unit="partial": {"part_sold": ps, "year_built": 2000, "built_area_sqm": 150, "unit": unit}
        for ps, unit, want in [(0.989, "partial", [F.F_INCOMPLETE]),
                               (0.98, "partial", [F.F_INCOMPLETE]),   # [0.98, 0.99) no longer kept
                               (0.50, "half_unverified", [F.F_INCOMPLETE]),
                               (0.50, "half_as_unit", []),            # resolved by the 0.50 rule
                               (0.25, "partial", [F.F_INCOMPLETE]),
                               (0.99, "whole", []),
                               (1.00, "whole", []),
                               (2.00, "whole", []),                   # duplicated indicator, flag only
                               (0.20, "partial", ["fractional transfer part_sold<0.25"])]:
            with self.subTest(ps=ps, unit=unit):
                self.assertEqual(F.exclusion_reasons(mk(ps, unit)), want)
        self.assertEqual(F.exclusion_reasons(mk(0.10), verified_condo=True), [])
        self.assertFalse(hasattr(F, "INCOMPLETE_POLICIES"), "the split reading is resolved (c3 #2)")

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
        # c3 (#2): the lone unverified 0.50 is excluded from price comps (INCOMPLETE_SHARE), never x2
        self.assertEqual((c["valid"], c["exclusions"]), (False, [F.F_INCOMPLETE]))
        self.assertTrue(all(deal(out, 40, d)["valid"] for d in ("2016-05-01", "2024-09-01")))
        (pair,) = out["pairs"]
        self.assertEqual(pair["key"][1], 40)
        self.assertEqual(pair["area_tag"], "Similar Built Area")
        self.assertEqual(F.m4_reasons(pair, VAL), ["t2 older than 24 months"])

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
        # 0.25 is not < 0.25 (no tiny-fraction reason), but c3 (#2) excludes it as INCOMPLETE_SHARE
        self.assertEqual(deal(out, 51)["exclusions"], [F.F_INCOMPLETE], "0.25 is not < 0.25")
        self.assertFalse(deal(out, 51)["valid"])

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
        # c3 (#3): the <= 5 sqm filing leaves the house comps but is kept as a land/plot reference
        self.assertEqual([(d["parcel"], d["land_reference"]) for d in out["deals"]],
                         [(60, False), (61, True), (62, False)])
        self.assertEqual([d["parcel"] for d in out["land_refs"]], [61])

    def test_land_reference_eligibility(self):
        # c3 (#3): built_area_sqm <= 5 is a land-only filing; it is a land/plot reference when its
        # only exclusion reasons are the land-only ones (a tiny or incomplete share is not a plot price).
        mk = lambda a, yb=0, ps=1.0, unit="whole": {"part_sold": ps, "year_built": yb, "built_area_sqm": a, "unit": unit}
        for d, want in [(mk(0), True), (mk(5, 2000), True), (mk(6), False), (mk(0, ps=0.20, unit="partial"), False),
                        (mk(0, ps=0.75, unit="partial"), False), (mk(0, ps=0.5, unit="half_as_unit"), True),
                        (mk(0, ps=0.5, unit="half_unverified"), False)]:
            with self.subTest(d=d):
                d["exclusions"] = F.exclusion_reasons(d)
                self.assertEqual(F.land_reference(d), want)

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
        # Literal key merges these (never x2). c5 (#f): two identical 0.50 rows in ONE export with no
        # other 0.50 history on the parcel are ambiguous (one unit filed per co-owner vs both halves),
        # detected on the rows as exported, so the deal is excluded as SHARED_LOT_050_AMBIGUOUS
        # pending geometry instead of as a plain INCOMPLETE_SHARE.
        out = run("S15b")
        self.assertEqual(len(out["duplicates_removed"]), 1)
        self.assertFalse(out["duplicates_removed"][0]["cross_file"])
        d = deal(out, 96)
        self.assertEqual((d["sale_value"], d["part_sold"], d["unit"]), (2_700_000, 0.5, "half_ambiguous"))
        self.assertIn(F.F_HALF_AMBIGUOUS, d["flags"])
        self.assertEqual((d["valid"], d["exclusions"]), (False, [F.F_HALF_AMBIGUOUS]))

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
        # c3 (#23): excluded from every built-area-dependent use and listed in the audit
        self.assertEqual(deal(out, 70)["excluded_uses"], list(F.BUILT_AREA_USES))
        self.assertEqual(F.BUILT_AREA_USES, ("M1 built-area adjustment", "M5 net land per sqm", "M6 hedonic OLS"))
        self.assertNotIn("excluded_uses", deal(out, 71))
        self.assertEqual(sorted(d["parcel"] for d in out["built_area_audit"]), [70, 72])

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

    def test_ybr_key_includes_sub_parcel(self):
        # c3 (#11): the key is (gush, parcel, sub_parcel); another unit on the parcel is not "earlier".
        mk = lambda s, d, yb: {"gush": 1, "parcel": 1, "sub_parcel": s, "sale_date": d, "year_built": yb, "flags": []}
        ds = [mk(1, "2010-01-01", 2010), mk(2, "2015-01-01", 1990), mk(2, "2020-01-01", 1985)]
        F.year_built_regressions(ds)
        self.assertEqual([F.F_YBR in d["flags"] for d in ds], [False, False, True])

    def test_ybr_counts_excluded_earlier_deals(self):
        # c3 (#11): evaluated over ALL grouped deals, excluded ones included (here a tiny-fraction
        # 2012 deal reporting year_built 2010 makes the later valid 1995 deal a regression).
        rows = [dict(SCEN["S12"]["rows"][2], row_id="x1", parcel=82, sale_date="2012-01-01", part_sold=0.2,
                     year_built=2010),
                dict(SCEN["S12"]["rows"][2], row_id="x2", parcel=82, sale_date="2020-01-01", year_built=1995)]
        out = F.run_phase4(rows, scope=SCOPE, caps=CAPS, valuation_date=VAL,
                           expected_label=CFG["expected_settlement_label"])
        self.assertFalse(deal(out, 82, "2012-01-01")["valid"])
        self.assertIn(F.F_YBR, deal(out, 82, "2020-01-01")["flags"])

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
    def _run(cls):
        xls = os.path.join(FIXTURES, "xls")
        rows = []
        for name in ["tax_90001.xls", "tax_90001_p10-20.xls", "tax_90002.xls"]:
            rows += T.parse_file(os.path.join(xls, name))
        return F.run_phase4(
            rows, scope={90001: "all", 90002: [(1, 50)]},
            caps={2016: 4_450_000, 2022: 4_600_000, 2023: 4_850_000, 2024: 5_000_000, 2025: 5_000_000},
            valuation_date="2026-12-20", expected_label="כפר ניסוי", recent_since="2023-12-20")

    @classmethod
    def setUpClass(cls):
        cls.out = cls._run()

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
        # c3 (#2): the lone unverified 0.50 (90001/13) is excluded as INCOMPLETE_SHARE (grader 03)
        self.assertEqual(ex, {(90001, 13): [F.F_INCOMPLETE],
                              (90001, 14): ["fractional transfer part_sold<0.25"],
                              (90001, 15): ["year_built==0", "built_area<=5"]})
        self.assertEqual(sorted(d["unit"] for d in self.out["valid"]), ["whole"] * 9)
        self.assertEqual(F.find(self.out["deals"], 90001, 13)["sale_value"], 1_600_000, "never doubled")

    def test_land_reference_on_synthetic_exports(self):
        # c3 (#3): 90001/15 (year_built 0, built area 0, whole share) is out of the house comps but
        # stays available as a land/plot reference; 90001/14 (0.20 share) is not one.
        self.assertEqual([(d["gush"], d["parcel"]) for d in self.out["land_refs"]], [(90001, 15)])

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


class InputAcquisitionC5Oracle(unittest.TestCase):
    """c5: identical 0.50 rows, cap cross-validation, CBS bi-monthly / chain-link / provisional,
    shared-gush proxy clusters (SYNTHETIC values only)."""

    def _rows(self, name, **over):
        return [dict(r, **over) for r in SCEN[name]["rows"]]

    def _run(self, rows, **kw):
        return F.run_phase4(rows, scope=SCOPE, caps=CAPS, valuation_date=VAL,
                            expected_label=CFG["expected_settlement_label"], **kw)

    def test_identical_halves_keys_need_one_export(self):
        rows = self._rows("S15b")
        self.assertEqual(F.identical_half_keys(rows), {(90001, 96, 0, "2023-06-01")})
        # the same row in two overlapping exports is an ordinary cross-file duplicate, not the ambiguity
        rows[1] = dict(rows[1], source_file="gush-90001-b.xls")
        self.assertEqual(F.identical_half_keys(rows), set())
        d = F.find(self._run(rows)["deals"], 90001, 96)
        self.assertEqual((d["unit"], d["exclusions"]), ("half_unverified", [F.F_INCOMPLETE]))

    def test_identical_halves_with_history_use_the_history_rule(self):
        rows = self._rows("S15b") + [dict(self._rows("S15b")[0], row_id="S15b-h", sale_date="2016-05-01",
                                          sale_value=1_500_000, declared_consideration=1_500_000)]
        out = self._run(rows)
        d = F.find(out["deals"], 90001, 96, "2023-06-01")
        self.assertEqual(d["unit"], "half_as_unit", "0.50 history resolves it by step 5(a)")
        self.assertNotIn(F.F_HALF_AMBIGUOUS, d["flags"])

    def test_identical_halves_stay_ambiguous_on_a_two_dwelling_parcel(self):
        # the orthophoto shows two dwellings, which both readings share: still excluded pending geometry
        out = self._run(self._rows("S15b"), two_dwelling_parcels=[(90001, 96)])
        d = F.find(out["deals"], 90001, 96)
        self.assertEqual((d["unit"], d["exclusions"]), ("half_ambiguous", [F.F_HALF_AMBIGUOUS]))
        self.assertEqual(d["sale_value"], 2_700_000, "never x2")

    def test_cap_cross_check(self):
        C = 4_400_000
        self.assertEqual(F.cap_cross_check([4_400_000, 4_400_000, 2_000_000], C),
                         {"confirmed": True, "cluster_value": 4_400_000, "n": 2})
        # a common value inside the 1,000 NIS detector tolerance confirms; one lone row does not
        self.assertTrue(F.cap_cross_check([4_401_000, 4_401_000], C)["confirmed"])
        self.assertFalse(F.cap_cross_check([4_400_000, 3_000_000], C)["confirmed"])
        # rows that cluster just outside the tolerance do not confirm the fetched value: re-check the source
        self.assertFalse(F.cap_cross_check([4_401_001, 4_401_001], C)["confirmed"])
        self.assertFalse(F.cap_cross_check([], C)["confirmed"])

    def test_cbs_bimonthly_mapping(self):
        self.assertEqual(F.cbs_labels_for_month(2024, 6), ["2024-05", "2024-06"])
        self.assertEqual(F.cbs_labels_for_month(2024, 1), ["2023-12", "2024-01"])
        s = {"2024-04": 100.0, "2024-05": 104.0, "2024-06": 106.0}
        self.assertAlmostEqual(F.cbs_sale_index(s, "2024-06-30"), 105.0)
        self.assertAlmostEqual(F.cbs_sale_index(s, "2024-05-01"), 102.0)
        # at the series start only the label that exists is used
        self.assertAlmostEqual(F.cbs_sale_index(s, "2024-04-10"), 100.0)

    def test_cbs_chain_link_to_national(self):
        nat = {"2019-01": 100.0, "2019-02": 105.0, "2019-03": 110.0, "2019-04": 121.0}
        dist = {"2019-03": 200.0, "2019-04": 230.0}
        merged, linked = F.cbs_chain_link(dist, nat)
        self.assertEqual(linked, ["2019-01", "2019-02"])
        self.assertAlmostEqual(merged["2019-01"], 200.0 * 100.0 / 110.0)
        self.assertAlmostEqual(merged["2019-02"], 200.0 * 105.0 / 110.0)
        self.assertEqual((merged["2019-03"], merged["2019-04"]), (200.0, 230.0), "district values kept")

    def test_cbs_provisional_last_three(self):
        s = {"2024-0%d" % m: 100.0 + m for m in range(1, 7)}
        self.assertEqual(F.cbs_provisional(s), ["2024-04", "2024-05", "2024-06"])

    def test_proxy_cluster_id(self):
        self.assertEqual(F.proxy_cluster_id(90003, "מושב שכן", shared_gushes={90003}), "90003:מושב שכן")
        self.assertEqual(F.proxy_cluster_id(90003, "מושב שכן"), "90003")


class ProxyTrendC6Oracle(unittest.TestCase):
    """c6: Phase 5B proxy curve details (references §4): nature filter, semi-annual periods with thin
    early periods merged, 3.5-MAD trim, precision-weighted smoothing with exact SEs, level gap.
    SYNTHETIC values only."""

    HOUSES = ("בית בודד", "קוטג' דו משפחתי")

    def test_nature_filter(self):
        self.assertTrue(F.proxy_nature_ok(["בית בודד"], self.HOUSES))
        self.assertFalse(F.proxy_nature_ok(["דירה בבית קומות"], self.HOUSES))
        self.assertFalse(F.proxy_nature_ok(["בית בודד", "דירת גן"], self.HOUSES), "a mixed filing is not a house deal")
        self.assertFalse(F.proxy_nature_ok([], self.HOUSES))

    def test_semiannual_periods(self):
        self.assertEqual(F.semiannual_period("2020-06-30"), "2020H1")
        self.assertEqual(F.semiannual_period("2020-07-01"), "2020H2")

    def test_thin_early_periods_merge_latest_never(self):
        m = F.merge_early_periods({"2015H1": 4, "2015H2": 5, "2016H1": 30, "2016H2": 2}, min_n=8)
        self.assertEqual(m["2015H1"], m["2015H2"])
        self.assertEqual(m["2015H1"], "2015H1..2015H2")
        self.assertEqual((m["2016H1"], m["2016H2"]), ("2016H1", "2016H2"), "interior / latest period untouched")
        m = F.merge_early_periods({"2015H1": 9, "2015H2": 1, "2016H1": 1}, min_n=8)
        self.assertEqual(m, {"2015H1": "2015H1", "2015H2": "2015H2", "2016H1": "2016H1"}, "first period not thin")
        m = F.merge_early_periods({"2015H1": 1, "2015H2": 1}, min_n=8)
        self.assertEqual(m["2015H2"], "2015H2", "the latest period (T) is never merged")

    def test_robust_trim(self):
        e = [0.0, 0.1, -0.1, 0.1, -0.1, 0.0, 1.0]
        keep, n = F.robust_trim(e)
        # MAD about the median 0.0 = 0.1 -> threshold 3.5 x 1.4826 x 0.1 = 0.519
        self.assertEqual((keep, n), ([True] * 6 + [False], 1))
        keep, n = F.robust_trim([0.0, 0.0, 0.0, 0.5])
        self.assertEqual(n, 0, "MAD == 0 trims nothing")
        self.assertFalse(F.robust_trim([0.0, 0.1, -0.1, 0.52])[0][3])
        self.assertTrue(F.robust_trim([0.0, 0.1, -0.1, 0.51])[0][3])

    def _cov(self, se):
        return {p: {q: (se[p] ** 2 if p == q else 0.0) for q in se} for p in se}

    def test_precision_smoothing_endpoint_blends_last_two(self):
        P = ["2020H1", "2020H2", "2021H1", "2021H2"]
        gamma = {"2020H1": 0.0, "2020H2": 0.04, "2021H1": 0.10, "2021H2": 0.30}
        se = {"2020H1": 0.0, "2020H2": 0.02, "2021H1": 0.02, "2021H2": 0.06}   # thin last period
        out = F.precision_smooth(P, gamma, self._cov(se))
        wT = out["2021H2"]["weights"]
        self.assertEqual(sorted(wT), ["2021H1", "2021H2"], "endpoint window = last 2 periods")
        self.assertAlmostEqual(wT["2021H1"], 0.9)          # precisions 2500 vs 277.8
        self.assertAlmostEqual(out["2021H2"]["gamma_s"], 0.9 * 0.10 + 0.1 * 0.30)
        self.assertLess(out["2021H2"]["gamma_s"], 0.15, "a thin final period cannot drive the endpoint")
        # interior window is centred; the base period borrows the largest other precision
        self.assertEqual(sorted(out["2020H2"]["weights"]), ["2020H1", "2020H2", "2021H1"])
        self.assertAlmostEqual(out["2020H1"]["weights"]["2020H1"], 0.5)
        # r_time(t -> T) and SE through the contrast c = w_T - w_t
        c = {"2021H1": 0.9, "2021H2": 0.1}
        for q, x in out["2020H1"]["weights"].items():
            c[q] = c.get(q, 0.0) - x
        g = sum(x * gamma[q] for q, x in c.items())
        self.assertAlmostEqual(out["2020H1"]["r"], math.exp(g) - 1)
        self.assertAlmostEqual(out["2020H1"]["se"], math.sqrt(sum((x * se[q]) ** 2 for q, x in c.items())))
        self.assertEqual((out["2021H2"]["r"], out["2021H2"]["se"]), (0.0, 0.0))

    def test_precision_smoothing_uses_covariances(self):
        P = ["a", "b", "c"]
        cov = {"a": {"a": 0.0, "b": 0.0, "c": 0.0}, "b": {"a": 0.0, "b": 0.0004, "c": 0.0002},
               "c": {"a": 0.0, "b": 0.0002, "c": 0.0004}}
        out = F.precision_smooth(P, {"a": 0.0, "b": 0.1, "c": 0.2}, cov)
        # T window {b, c} equal weights; t = a window {a, b} equal weights -> c = (-.5, 0, .5)
        self.assertAlmostEqual(out["a"]["se"], math.sqrt(0.25 * 0.0004))

    def test_cluster_level_gap(self):
        self.assertAlmostEqual(F.cluster_level_gap(0.0, 0.0), 0.0)
        self.assertAlmostEqual(F.cluster_level_gap(0.2, 0.1), math.exp(0.1) - 1)


if __name__ == "__main__":
    unittest.main()
