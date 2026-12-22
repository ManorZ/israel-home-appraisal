"""scripts/trend_check.py on synthetic deals with a known trend (stdlib only)."""
import csv
import importlib.util
import json
import math
import os
import random
import tempfile
import unittest

from _common import REPO_ROOT

SCRIPT = os.path.join(REPO_ROOT, "scripts", "trend_check.py")


def load():
    spec = importlib.util.spec_from_file_location("trend_check", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


class TrendCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def p(self, name):
        return os.path.join(self.tmp.name, name)

    def make(self, local_growth, cbs_growth, n=120, seed=1, noise=0.03):
        """Deals 2021-01..2025-12; local log price grows `local_growth` per year, CBS `cbs_growth`."""
        rnd = random.Random(seed)
        rows = []
        for i in range(n):
            y = 2021 + i % 5
            mth = 1 + (i * 7) % 12
            t = (y - 2021) + (mth - 1) / 12.0
            area = rnd.uniform(150, 300)
            cl = "A" if i % 3 else "B"
            lnp = 13.0 + 0.6 * math.log(area) + local_growth * t + (0.2 if cl == "B" else 0) + rnd.gauss(0, noise)
            rows.append(["%d-%02d-15" % (y, mth), round(math.exp(lnp)), round(area), cl, 2000])
        write_csv(self.p("deals.csv"), ["sale_date", "price", "built_area_sqm", "cluster", "year_built"], rows)
        cb = []
        for y in range(2020, 2027):
            for mth in range(1, 13):
                t = (y - 2021) + (mth - 1) / 12.0
                cb.append(["%d-%02d" % (y, mth), round(100 * math.exp(cbs_growth * t), 4)])
        write_csv(self.p("cbs.csv"), ["period", "value"], cb)

    def run_it(self, *extra):
        code = self.m.main(["--deals", self.p("deals.csv"), "--valuation-date", "2026-01-10",
                            "--cbs-district", self.p("cbs.csv"), "--cbs-national", self.p("cbs.csv"),
                            "--out", self.p("out.json")] + list(extra))
        with open(self.p("out.json"), encoding="utf-8") as fh:
            return code, json.load(fh)

    def test_recovers_trend_and_agrees_with_matching_cbs(self):
        self.make(0.08, 0.08)
        code, out = self.run_it()
        self.assertEqual(code, 0)
        h = out["headline"]
        years = 2.0  # headline spans about four half-years
        self.assertAlmostEqual(math.log(1 + h["local_change"]), 0.08 * years, delta=0.05)
        self.assertEqual(h["verdict"], "agree")
        self.assertEqual(h["recommended_mode"], "district")
        self.assertAlmostEqual(out["beta_ln_area"], 0.6, delta=0.1)

    def test_flags_divergence(self):
        self.make(0.0, 0.10)
        code, out = self.run_it()
        self.assertEqual(code, 0)
        h = out["headline"]
        self.assertEqual(h["verdict"], "diverge")
        self.assertEqual(h["recommended_mode"], "base")
        self.assertLess(h["log_gap_local_minus_district"], -0.1)
        self.assertGreater(h["sigma_trend_share"], 0.05)

    def test_large_but_noisy_gap_is_inconclusive(self):
        self.assertEqual(self.m.verdict(0.07, 0.05), "inconclusive")
        self.assertEqual(self.m.verdict(0.07, 0.02), "diverge")
        self.assertEqual(self.m.verdict(0.03, 0.02), "agree")
        self.assertEqual(self.m.verdict(0.01, 0.09), "inconclusive")

    def test_cbs_after_valuation_month_ignored(self):
        self.make(0.05, 0.05)
        halves = self.m.cbs_halves(self.p("cbs.csv"), "2026-01-10")
        self.assertNotIn("2026H1", halves)

    def test_too_few_deals(self):
        self.make(0.05, 0.05, n=10)
        code, out = self.run_it()
        self.assertEqual(code, 1)
        self.assertEqual(out["status"], "too_few_deals")

    def test_outlier_trimmed(self):
        self.make(0.05, 0.05)
        with open(self.p("deals.csv"), "a", encoding="utf-8") as fh:
            fh.write("2023-03-01,99000000,200,A,2000\n")
        code, out = self.run_it()
        self.assertEqual(code, 0)
        self.assertGreaterEqual(out["trimmed"], 1)

    def test_usage_error(self):
        self.assertEqual(self.m.main(["--deals", "x.csv", "--valuation-date", "2026/01/10"]), 2)


if __name__ == "__main__":
    unittest.main()
