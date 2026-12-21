import tempfile
import unittest

import backtest_fixture as BF
from backtest import corpus as C, mask as M


def key(r):
    return (r["gush"], r["parcel"], r.get("sub_parcel", 0), r["sale_date"])


def tgt(gush, parcel, date, sub=0):
    return {"gush": gush, "parcel": parcel, "sub_parcel": sub, "sale_date": date}


class BacktestMaskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.rows = C.load_corpus(BF.build_fixture(cls.tmp.name))["rows"]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_past_mask_drops_target_and_future(self):
        t = tgt(90101, 60, "2026-09-01")
        out = M.mask_rows(self.rows, t)
        self.assertTrue(out)
        self.assertTrue(all(r["sale_date"] < "2026-09-01" for r in out))
        self.assertFalse([r for r in out if key(r) == key(t)])
        M.assert_no_leak(out, t)

    def test_same_day_neighbour_also_masked(self):
        t = tgt(90101, 60, "2026-09-01")
        out = M.mask_rows(self.rows, t)
        self.assertFalse([r for r in out if (r["gush"], r["parcel"]) == (90102, 61)])
        self.assertTrue([r for r in self.rows if (r["gush"], r["parcel"]) == (90102, 61)])

    def test_prior_sale_of_target_kept(self):
        t = tgt(90101, 10, "2024-03-15")
        out = M.mask_rows(self.rows, t)
        mine = [r["sale_date"] for r in out if (r["gush"], r["parcel"]) == (90101, 10)]
        self.assertEqual(mine, ["2018-02-01"])

    def test_loo_keeps_future(self):
        t = tgt(90101, 60, "2026-09-01")
        out = M.mask_rows(self.rows, t, mode="loo")
        self.assertTrue([r for r in out if r["sale_date"] > "2026-09-01"])
        self.assertFalse([r for r in out if key(r) == key(t)])
        self.assertTrue([r for r in out if (r["gush"], r["parcel"]) == (90102, 61)])
        M.assert_no_leak(out, t, mode="loo")

    def test_assert_no_leak_raises(self):
        t = tgt(90101, 60, "2026-09-01")
        with self.assertRaises(M.LeakError):
            M.assert_no_leak(self.rows, t)
        with self.assertRaises(M.LeakError):
            M.assert_no_leak(self.rows, t, mode="loo")
        self.assertTrue(issubclass(M.LeakError, ValueError))

    def test_bad_mode(self):
        with self.assertRaises(ValueError):
            M.mask_rows(self.rows, tgt(90101, 60, "2026-09-01"), mode="x")


if __name__ == "__main__":
    unittest.main()
