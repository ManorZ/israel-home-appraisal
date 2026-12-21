import os
import tempfile
import unittest

import backtest_fixture as BF
from backtest import corpus as C, targets as T


class BacktestCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = BF.build_fixture(cls.tmp.name)
        cls.c = C.load_corpus(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_loader_shape(self):
        c = self.c
        self.assertEqual(c["root"], os.path.dirname(os.path.abspath(self.path)))
        self.assertEqual(c["markets"][0]["id"], "mA")
        self.assertEqual(c["markets"][0]["proxies"], [90150])
        self.assertTrue(all("row_id" in r for r in c["rows"]))
        self.assertEqual(len({r["row_id"] for r in c["rows"]}), len(c["rows"]))
        self.assertEqual(c["caps"][2024], 5_000_000)
        self.assertIsNone(c["cbs"])
        self.assertEqual(c["geometry"][(90101, 10)], {"lot_sqm": 500, "dwellings": 1})
        self.assertEqual(c["addresses"][(90101, 60)], "1 Test St")
        self.assertIn("בית בודד", c["target_natures"])

    def test_targets_newest_first(self):
        ts = T.select_targets(self.c, 3)
        self.assertEqual(len(ts), 3)
        dates = [t["sale_date"] for t in ts]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertEqual(dates[0], "2026-09-01")
        self.assertEqual(ts[0]["target_id"], "90101-60-0@2026-09-01")
        self.assertEqual(ts[0]["slug"], "g90101-p60-s0-2026-09-01")
        self.assertEqual(ts[0]["market_id"], "mA")
        self.assertEqual(ts[0]["rooms"], 5)

    def test_override_and_condo_not_targets(self):
        ts = T.select_targets(self.c, 100)
        dates = {t["sale_date"] for t in ts}
        self.assertNotIn("2026-10-01", dates)
        self.assertNotIn("2026-11-01", dates)

    def test_min_history_enforced(self):
        self.assertEqual(T.select_targets(self.c, 5, min_history=1000), [])

    def test_since_and_market_filters(self):
        ts = T.select_targets(self.c, 100, since="2026-01-01")
        self.assertEqual({t["sale_date"] for t in ts}, {"2026-09-01"})
        self.assertEqual(T.select_targets(self.c, 5, market="nope"), [])

    def test_actual_is_reconciled_declared(self):
        deals = {d["key"]: d for d in C.market_deals(self.c, "mA", "2026-12-01")}
        for t in T.select_targets(self.c, 100):
            d = deals[(t["gush"], t["parcel"], t["sub_parcel"], t["sale_date"])]
            self.assertEqual(t["actual"], d["declared"])
        t0 = T.select_targets(self.c, 1)[0]
        self.assertEqual(t0["actual"], 5_480_000.0)

    def test_fixture_is_synthetic(self):
        self.assertTrue(all(r["gush"] >= 90000 for r in self.c["rows"]))
        for m in self.c["markets"]:
            self.assertTrue(all(int(g) >= 90000 for g in m["scope"]))
            self.assertTrue(all(g >= 90000 for g in m["proxies"]))


if __name__ == "__main__":
    unittest.main()
