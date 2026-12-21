import unittest

import backtest_fixture  # noqa: F401  (puts repo on sys.path)
from backtest import estimate as E, naive as N

H = "קוטג' חד משפחתי"
C = "דירה בבית קומות"


def deal(date, price, area, natures=(H,), valid=True, unit="whole"):
    return {"gush": 1, "parcel": 1, "sub_parcel": 0, "sale_date": date, "declared": price,
            "sale_value": price, "part_sold": 1.0, "built_area_sqm": area, "year_built": 2000,
            "natures": list(natures), "flags": [], "valid": valid, "unit": unit}


TARGET = {"target_id": "t1", "market_id": "mA", "sale_date": "2026-06-01", "actual": 9,
          "natures": [H], "built_area_sqm": 100}
THREE = [deal("2026-01-10", 3_000_000, 100),   # 30000/sqm
         deal("2026-02-10", 3_300_000, 100),   # 33000
         deal("2026-03-10", 3_900_000, 100)]   # 39000


class NaiveTests(unittest.TestCase):
    def test_naive_median_ppsqm(self):
        r = N.naive_estimate(THREE, TARGET)
        self.assertAlmostEqual(r["mu"], 3_300_000)
        # MAD = median(3000, 0, 6000) = 3000
        self.assertAlmostEqual(r["sigma_total"], 3_300_000 * 1.4826 * 3000 / 33000)
        s = r["sigma_total"]
        self.assertAlmostEqual(r["bands"]["80"][1], r["mu"] + 1.282 * s)
        self.assertAlmostEqual(r["bands"]["95"][0], r["mu"] - 1.96 * s)
        self.assertEqual(r["methods"], [{"id": "NAIVE", "weight": 1, "mu": r["mu"]}])
        self.assertEqual(r["n_recent_comps"], 3)
        self.assertEqual(r["target_id"], "t1")
        self.assertEqual(r["valuation_date"], "2026-06-01")
        self.assertEqual(E.validate_estimate(r, "t1"), [])
        self.assertNotIn("actual", str(r.get("sources_used")))

    def test_few_comps_use_fifteen_percent(self):
        r = N.naive_estimate(THREE[:2], TARGET)
        self.assertAlmostEqual(r["mu"], 3_150_000)
        self.assertAlmostEqual(r["sigma_total"], 3_150_000 * 0.15)
        self.assertEqual(E.validate_estimate(r, "t1"), [])

    def test_naive_ignores_future(self):
        base = N.naive_estimate(THREE, TARGET)
        more = THREE + [deal("2026-06-02", 9_000_000, 100), deal("2026-06-01", 9_000_000, 100)]
        self.assertEqual(N.naive_estimate(more, TARGET), base)

    def test_filters(self):
        base = N.naive_estimate(THREE, TARGET)
        junk = [deal("2024-05-01", 9_000_000, 100),              # older than 24 months
                deal("2026-02-01", 9_000_000, 100, valid=False),
                deal("2026-02-01", 9_000_000, 100, unit="partial"),
                deal("2026-02-01", 9_000_000, 100, natures=(C,)),
                deal("2026-02-01", 9_000_000, 5)]
        self.assertEqual(N.naive_estimate(THREE + junk, TARGET), base)
        hu = deal("2026-02-01", 3_300_000, 100, unit="half_as_unit")
        self.assertEqual(N.naive_estimate(THREE + [hu], TARGET)["n_recent_comps"], 4)

    def test_naive_none_without_comps(self):
        self.assertIsNone(N.naive_estimate([], TARGET))
        self.assertIsNone(N.naive_estimate([deal("2026-07-01", 3_000_000, 100)], TARGET))

    def test_density_tier(self):
        r = N.naive_estimate(THREE, TARGET)
        self.assertEqual(r["density_tier"], "sparse")
        many = [deal("2026-02-%02d" % (1 + i % 28), 3_000_000 + i, 100) for i in range(20)]
        self.assertEqual(N.naive_estimate(many, TARGET)["density_tier"], "dense")
        # 8 deals only in months 19-36 before D: no 24m comps beyond the 3, moderate by 36m count
        old = [deal("2023-09-%02d" % (1 + i), 3_000_000, 100) for i in range(7)]
        r = N.naive_estimate(THREE + old, TARGET)
        self.assertEqual(r["density_tier"], "moderate")
        self.assertEqual(r["n_recent_comps"], 3)


if __name__ == "__main__":
    unittest.main()
