"""Layer 2 - Phase 6/7 valuation math, pinned by the stdlib oracle.

Method activation + renormalisation, M4 qualification, Law of Total Variance,
68/80/95 bands, ask comparison (z / percentile), buyer & seller bands with
tiered rounding. Numbers mirror the behavioural eval cases so a grader
expectation can never silently drift from the spec arithmetic.
"""
import unittest

from oracle import forensics as F


def pair(t1, p1, a1, yb1, ps1, t2, p2, a2, yb2, ps2):
    d1 = {"gush": 1, "parcel": 1, "sub_parcel": 0, "sale_date": t1, "sale_value": p1,
          "built_area_sqm": a1, "year_built": yb1, "part_sold": ps1, "flags": []}
    d2 = dict(d1, sale_date=t2, sale_value=p2, built_area_sqm=a2, year_built=yb2, part_sold=ps2, flags=[])
    return F.make_pair(d1, d2)


class M4Qualification(unittest.TestCase):
    """Eval case m4-single-pair-deactivated."""
    VAL = "2026-12-20"
    PAIRS = {
        "A": pair("2014-03-15", 1_800_000, 180, 2005, 1.0, "2025-09-10", 3_300_000, 190, 2005, 1.0),
        "B": pair("2021-05-01", 2_500_000, 170, 2010, 1.0, "2025-06-01", 3_000_000, 175, 2010, 1.0),
        "C": pair("2012-01-15", 1_500_000, 150, 1999, 1.0, "2025-11-20", 3_400_000, 230, 1999, 1.0),
        "D": pair("2013-07-01", 1_700_000, 160, 2002, 1.0, "2022-08-01", 2_800_000, 160, 2002, 1.0),
        "E": pair("2015-02-01", 2_000_000, 175, 2008, 1.0, "2025-03-01", 3_100_000, 175, 1995, 1.0),
        "F": pair("2014-01-01", 1_100_000, 140, 2000, 0.5, "2025-12-01", 2_900_000, 140, 2000, 1.0),
    }

    def test_reasons(self):
        r = {k: F.m4_reasons(p, self.VAL) for k, p in self.PAIRS.items()}
        self.assertEqual(r, {"A": [], "B": ["span < 5.0 yrs"], "C": ["major expansion"],
                             "D": ["t2 older than 24 months"], "E": [F.F_YBR],
                             "F": ["part_sold tier mismatch"]})

    def test_m4_off_and_weights(self):
        st = F.m4_status(list(self.PAIRS.values()), self.VAL)
        self.assertFalse(st["active"])
        self.assertEqual(len(st["reference_only"]), 1)
        w = F.renormalize({"M1": 40, "M2": 0, "M3": 25, "M4": 15, "M5": 20}, {"M1", "M3", "M5"})
        self.assertAlmostEqual(w["M1"], 40 / 85)
        self.assertAlmostEqual(w["M3"], 25 / 85)
        self.assertAlmostEqual(w["M5"], 20 / 85)
        self.assertEqual((w["M2"], w["M4"]), (0.0, 0.0))
        self.assertAlmostEqual(sum(w.values()), 1.0)

    def test_reference_cagr(self):
        cagr = F.cooled_cagr(1_800_000, "2014-03-15", 3_300_000, -0.02, self.VAL)
        self.assertAlmostEqual(cagr, 0.04696, places=4)
        ref = 2_000_000 * (1 + cagr) ** F.years_between("2016-06-15", self.VAL)
        self.assertAlmostEqual(ref, 3_240_000, delta=5_000)


class MethodActivation(unittest.TestCase):
    def test_no_prior_sale_kills_m2_m3_m4(self):
        act = F.active_methods(has_prior_sale=False, n_recent_comps=7, cohort_ok=True, cbs_available=True,
                               qualifying_pairs=3, category="A", verified_lot=True, n_clean=7)
        self.assertEqual(act, {"M1", "M5"})

    def test_thresholds(self):
        base = dict(has_prior_sale=True, cbs_available=True, category="A", verified_lot=True)
        self.assertNotIn("M1", F.active_methods(n_recent_comps=1, **base))
        self.assertIn("M1", F.active_methods(n_recent_comps=2, **base))
        self.assertNotIn("M4", F.active_methods(n_recent_comps=2, qualifying_pairs=1, **base))
        self.assertIn("M4", F.active_methods(n_recent_comps=2, qualifying_pairs=2, **base))
        self.assertNotIn("M5", F.active_methods(n_recent_comps=2, **dict(base, category="C")))
        self.assertNotIn("M6", F.active_methods(n_recent_comps=30, n_clean=24, max_vif=2, max_abs_r=0.3, **base))
        self.assertIn("M6", F.active_methods(n_recent_comps=30, n_clean=25, max_vif=4.9, max_abs_r=0.69, **base))
        self.assertNotIn("M6", F.active_methods(n_recent_comps=30, n_clean=25, max_vif=5, max_abs_r=0.3, **base))
        self.assertNotIn("M6", F.active_methods(n_recent_comps=30, n_clean=25, max_vif=2, max_abs_r=0.70, **base))
        self.assertIn("M7", F.active_methods(n_recent_comps=2, rent_comps=True, **base))

    def test_density_tiers(self):
        # c3 (#16): one rule. Dense = n >= 20 in the last 18 months; Moderate = not Dense and
        # n >= 6 in the last 36 months; Sparse = n < 6 in the last 36 months. No gaps or overlaps.
        cases = [((0, 0), "sparse"), ((5, 5), "sparse"), ((1, 5), "sparse"), ((6, 6), "moderate"),
                 ((0, 6), "moderate"), ((19, 40), "moderate"), ((20, 20), "dense"), ((20, 25), "dense")]
        for (n18, n36), tier in cases:
            with self.subTest(n18=n18, n36=n36):
                self.assertEqual(F.density_tier(n18, n36), tier)
        with self.assertRaises(ValueError):
            F.density_tier(7, 6)  # the 18-month count is a subset of the 36-month count

    def test_proxy_trend_by_density(self):
        # c3 (#16): proxy time-trend mandatory when Sparse, recommended when Moderate, optional when Dense.
        self.assertEqual({t: F.proxy_trend_requirement(t) for t in ("sparse", "moderate", "dense")},
                         {"sparse": "mandatory", "moderate": "recommended", "dense": "optional"})

    def test_dense_does_not_imply_m6_and_n1_turns_m1_off(self):
        # c3 (#16): M6 still needs n >= 25; n = 1 -> M1 off plus a Low-Sample warning.
        base = dict(has_prior_sale=True, cbs_available=True, category="A", verified_lot=True)
        self.assertEqual(F.density_tier(20, 20), "dense")
        self.assertNotIn("M6", F.active_methods(n_recent_comps=20, n_clean=20, max_vif=2, max_abs_r=0.3, **base))
        self.assertNotIn("M1", F.active_methods(n_recent_comps=1, **base))
        self.assertTrue(F.low_sample_warning(F.density_tier(1, 1), n_recent_comps=1))
        self.assertTrue(F.low_sample_warning("moderate", n_recent_comps=1))
        self.assertFalse(F.low_sample_warning("moderate", n_recent_comps=6))


class PeerPriceUse(unittest.TestCase):
    """c3 (#18): neighbour / proxy gushim give absolute price only after user approval as
    micro-market peers AND a settlement price-level check with no material gap; else trend only."""

    def test_matrix(self):
        for approved, gap, role in [(False, False, "trend_only"), (False, True, "trend_only"),
                                    (True, True, "trend_only"), (True, None, "trend_only"),
                                    (True, False, "price_peer")]:
            with self.subTest(approved=approved, gap=gap):
                self.assertEqual(F.peer_price_role(approved, gap), role)


class RenoPassThroughAndMacroC4(unittest.TestCase):
    """c4 (#1, #8): renovation pass-through defaults and the Base macro mode."""

    def test_pass_through_post_t0(self):
        self.assertEqual(F.reno_pass_through(True), {"comps": 1.0, "cohort": 1.0, "cbs": 1.0, "rs_long": 0.5,
                                                     "residual": 1.0, "hedonic": 1.0, "yield": 1.0})

    def test_pass_through_pre_t0_is_already_in_p0(self):
        pt = F.reno_pass_through(False)
        self.assertEqual((pt["cohort"], pt["cbs"], pt["rs_long"]), (0.0, 0.0, 0.0))  # all anchored on P0
        self.assertEqual((pt["comps"], pt["residual"]), (1.0, 1.0))

    def test_pass_through_model_captures_renovation(self):
        pt = F.reno_pass_through(True, model_captures_reno=("hedonic",))
        self.assertEqual((pt["hedonic"], pt["yield"]), (0.0, 1.0))
        with self.assertRaises(ValueError):
            F.reno_pass_through(True, model_captures_reno=("comps",))

    def test_pass_through_covers_every_method(self):
        self.assertEqual(set(F.reno_pass_through(True)), set(F.METHOD_IDS))

    def test_base_mode(self):
        self.assertEqual(F.base_macro_factor(-0.04), -0.04)          # no proxy curve -> CBS National
        self.assertAlmostEqual(F.base_macro_factor(0.21, 0.0), 0.1, places=12)  # sqrt(1.21 * 1.0) - 1
        self.assertAlmostEqual(F.base_macro_factor(0.10, -0.10), (0.99 ** 0.5) - 1, places=12)
        self.assertEqual(list(F.MACRO_MODES), ["none", "base", "national", "district", "proxy"])
        self.assertEqual(F.default_macro(True), "base")
        self.assertEqual(F.default_macro(False), "district")  # Base would be national-only


class LawOfTotalVariance(unittest.TestCase):
    def test_case5_lotv_table(self):
        r = F.lotv([(0.4, 3_000_000, 200_000), (0.3, 3_300_000, 150_000), (0.3, 2_700_000, 250_000)])
        self.assertAlmostEqual(r["mu"], 3_000_000, places=3)
        self.assertAlmostEqual(r["within"], 4.15e10, delta=1)
        self.assertAlmostEqual(r["between"], 5.4e10, delta=1)
        self.assertAlmostEqual(r["sigma_total"], 309_030.74, delta=0.5)
        self.assertAlmostEqual(r["naive_se"], 118_532.70, delta=0.5)
        b = F.ci_bands(r["mu"], r["sigma_total"])
        self.assertEqual(list(b), [68, 80, 95])
        self.assertAlmostEqual(b[68][0], 2_690_969, delta=1)
        self.assertAlmostEqual(b[80][1], 3_396_177, delta=1)
        self.assertAlmostEqual(b[95][0], 2_394_300, delta=1)
        # CapEx stays out of sigma: netMu shifts, sigma does not
        self.assertEqual(r["mu"] - 150_000, 2_850_000)

    def test_case8_no_prior_sale(self):
        w = F.renormalize({"M1": 35, "M2": 15, "M3": 20, "M4": 10, "M5": 20}, {"M1", "M5"})
        r = F.lotv([(w["M1"], 3_100_000, 180_000), (w["M5"], 2_880_000, 220_000)])
        self.assertAlmostEqual(w["M1"], 0.63636, places=4)
        self.assertAlmostEqual(r["mu"], 3_020_000, delta=0.01)
        self.assertAlmostEqual(r["sigma_total"], 222_302, delta=1)
        self.assertAlmostEqual(r["naive_se"], 139_716, delta=1)

    def test_z_values(self):
        self.assertEqual(dict(F.Z), {68: 1.00, 80: 1.282, 95: 1.960})


class BidBands(unittest.TestCase):
    def test_rounding_tiers_boundaries(self):
        self.assertEqual(F.round_step(3_000_000), 50_000)
        self.assertEqual(F.round_step(2_999_999), 25_000)
        self.assertEqual(F.round_step(1_500_000), 25_000)
        self.assertEqual(F.round_step(1_499_999), 10_000)
        self.assertEqual(F.round_nearest(2_924_999, 50_000), 2_900_000)
        self.assertEqual(F.round_nearest(2_925_000, 50_000), 2_950_000)

    def test_case6_buyer_elevated_capped(self):
        net = 3_400_000 - 120_000
        b = F.buyer_bands(net, elevated=True, rebuild_low=3_350_000)
        self.assertEqual(b["step"], 50_000)
        self.assertEqual(b["opening"], (2_900_000, 3_100_000))
        self.assertEqual(b["fair_close"], (3_200_000, 3_350_000))
        self.assertEqual(b["walk_away"], 3_350_000)
        std = F.buyer_bands(net, elevated=False)
        self.assertEqual(std["opening"], (3_000_000, 3_150_000), "standard band is the wrong answer for case 6")
        self.assertEqual(std["walk_away"], 3_450_000, "uncapped walk-away")
        self.assertFalse(b["walk_away_above_ceiling"])
        self.assertTrue(b["walk_away_ceiling_binds"], "case 6: rebuild low < 1.05 x netMu, on the grid")

    def test_walk_away_rounding_vs_off_grid_ceiling(self):
        # c9 (SKILL.md Phase 7): when rebuild_ceiling_low binds, the walk-away is rounded DOWN to the
        # step so it never exceeds the ceiling; nearest rounding would give 3,350,000 > 3,330,000.
        b = F.buyer_bands(3_280_000, elevated=True, rebuild_low=3_330_000)
        self.assertEqual((b["walk_away_raw"], b["walk_away"], b["walk_away_above_ceiling"]),
                         (3_330_000, 3_300_000, False))
        self.assertTrue(b["walk_away_ceiling_binds"])
        self.assertLessEqual(b["walk_away"], 3_330_000)
        lo = F.buyer_bands(3_280_000, elevated=True, rebuild_low=3_320_000)
        self.assertEqual((lo["walk_away"], lo["walk_away_above_ceiling"]), (3_300_000, False))
        # a ceiling equal to 1.05 x netMu still binds (off grid -> down): 3,200,000 x 1.05 = 3,360,000
        eq = F.buyer_bands(3_200_000, rebuild_low=3_360_000)
        self.assertEqual((eq["walk_away"], eq["walk_away_ceiling_binds"]), (3_350_000, True))
        eq2 = F.buyer_bands(3_220_000, rebuild_low=3_381_000)   # nearest would be 3,400,000 > ceiling
        self.assertEqual(eq2["walk_away"], 3_350_000)

    def test_walk_away_flag_only_against_rebuild_ceiling(self):
        # Rounding up the uncapped 1.05*netMu is not a ceiling breach.
        no_ceiling = F.buyer_bands(3_310_000)          # 1.05x = 3,475,500 -> 3,500,000
        self.assertEqual(no_ceiling["walk_away"], 3_500_000)
        self.assertFalse(no_ceiling["walk_away_above_ceiling"])
        slack = F.buyer_bands(3_310_000, rebuild_low=4_000_000)   # ceiling not binding -> nearest
        self.assertEqual(slack["walk_away"], 3_500_000)
        self.assertFalse(slack["walk_away_above_ceiling"])
        self.assertFalse(slack["walk_away_ceiling_binds"])

    def test_walk_away_never_exceeds_active_nonbinding_ceiling(self):
        # Ceiling active but just above netMu*1.05 (3,381,000 < 3,390,000): nearest rounding
        # would give 3,400,000 > ceiling, so the rule rounds down instead.
        b = F.buyer_bands(3_220_000, rebuild_low=3_390_000)
        self.assertFalse(b["walk_away_ceiling_binds"])
        self.assertEqual(b["walk_away"], 3_350_000)
        self.assertFalse(b["walk_away_above_ceiling"])

    def test_case6_ask_comparison(self):
        a = F.ask_comparison(3_600_000, 3_400_000, 250_000, 120_000)
        self.assertEqual((a["net_mu"], a["ask_minus_mu"], a["ask_minus_net"], a["all_in"]),
                         (3_280_000, 200_000, 320_000, 3_720_000))
        self.assertAlmostEqual(a["ask_pct"], 0.0588, places=4)
        self.assertAlmostEqual(a["z"], 0.80)
        self.assertAlmostEqual(a["percentile"], 0.7881, places=4)

    def test_case7_seller_bands_25k_tier(self):
        s = F.seller_bands(2_530_000 - 100_000)
        self.assertEqual(s["step"], 25_000)
        self.assertEqual(s["listing_anchor"], (2_525_000, 2_625_000))
        self.assertEqual(s["closing"], (2_375_000, 2_475_000))
        self.assertEqual(s["floor"], 2_300_000)

    def test_band_multipliers(self):
        self.assertEqual((F.BUYER_OPEN_STANDARD, F.BUYER_OPEN_ELEVATED, F.FAIR_CLOSE, F.WALK_AWAY),
                         ((0.92, 0.96), (0.89, 0.95), (0.98, 1.02), 1.05))
        self.assertEqual((F.SELLER_ANCHOR, F.SELLER_CLOSE, F.SELLER_FLOOR), ((1.04, 1.08), (0.98, 1.02), 0.95))


if __name__ == "__main__":
    unittest.main()
