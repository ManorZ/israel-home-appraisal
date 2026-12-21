import copy
import json
import os
import tempfile
import unittest

import backtest_fixture  # noqa: F401  (puts repo on sys.path)
from backtest import estimate as E


def good():
    return copy.deepcopy(E.EXAMPLE_ESTIMATE)


class BacktestEstimateTests(unittest.TestCase):
    def v(self, obj, tid=None):
        return E.validate_estimate(obj, tid or E.EXAMPLE_ESTIMATE["target_id"])

    def test_valid_example_passes(self):
        self.assertEqual(self.v(good()), [])

    def test_rejects_nonpositive_sigma_and_bad_bands(self):
        o = good(); o["sigma_total"] = 0
        self.assertTrue(any("sigma_total" in m for m in self.v(o)))
        o = good(); o["mu"] = -5
        self.assertTrue(any("mu" in m for m in self.v(o)))
        o = good(); o["bands"]["68"] = [4600000, 4880000]  # lo > mu
        self.assertTrue(any("bands" in m for m in self.v(o)))
        o = good(); o["bands"]["80"] = [4200000, 4800000]  # 68 not inside 80
        self.assertTrue(any("nest" in m for m in self.v(o)))
        o = good(); del o["bands"]["95"]
        self.assertTrue(any("bands" in m for m in self.v(o)))

    def test_rejects_wrong_target_id(self):
        self.assertTrue(any("target_id" in m for m in self.v(good(), "other")))

    def test_weights_must_sum_to_one(self):
        o = good(); o["methods"][0]["weight"] = 0.9
        self.assertTrue(any("weight" in m for m in self.v(o)))
        o = good(); o["methods"][0]["id"] = "M9"
        self.assertTrue(any("methods" in m for m in self.v(o)))
        o = good(); o["methods"][0]["weight"] = True
        self.assertTrue(self.v(o))

    def test_rejects_nonfinite_negative_and_nonascii(self):
        o = good(); o["methods"][0]["weight"] = float("nan")
        self.assertTrue(self.v(o))
        o = good(); o["sigma_total"] = float("inf")
        self.assertTrue(self.v(o))
        o = good(); o["bands"]["95"][1] = float("inf")
        self.assertTrue(self.v(o))
        o = good(); o["methods"][0]["weight"] = 1.5; o["methods"][1]["weight"] = -0.5
        o["methods"][2]["weight"] = 0.0
        self.assertTrue(any("weight" in m for m in self.v(o)))
        o = good(); o["methods"][0]["mu"] = 0
        self.assertTrue(self.v(o))
        o = good(); o["valuation_date"] = "\u0662\u0660\u0662\u0666-01-01"
        self.assertTrue(any("valuation_date" in m for m in self.v(o)))
        o = good(); o["time_index"]["periods_used"] = ["\u0662\u0660\u0662\u0665-11"]
        self.assertTrue(any("time_index" in m for m in self.v(o)))

    def test_huge_int_is_an_error_not_a_crash(self):
        o = good(); o["mu"] = int("9" * 400)
        self.assertTrue(self.v(o))

    def test_naive_only_as_sole_method(self):
        o = good(); o["methods"] = [{"id": "NAIVE", "weight": 1, "mu": 4500000}]
        self.assertEqual(self.v(o), [])
        o = good(); o["methods"][0]["id"] = "NAIVE"
        self.assertTrue(self.v(o))

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(E.load_estimate(os.path.join(d, "nope.json")), (None, ["missing"]))
            p = os.path.join(d, "bad.json")
            with open(p, "w") as fh:
                fh.write("{oops")
            obj, errs = E.load_estimate(p)
            self.assertIsNone(obj)
            self.assertTrue(errs[0].startswith("bad json: "))
            p2 = os.path.join(d, "ok.json")
            with open(p2, "w") as fh:
                json.dump(good(), fh)
            obj, errs = E.load_estimate(p2)
            self.assertEqual(obj, good())
            self.assertEqual(errs, [])

    def test_requires_exposure_and_time_index(self):
        for key in ("exposure", "time_index"):
            o = good(); del o[key]
            self.assertTrue(any(key in m for m in self.v(o)))
        o = good(); o["exposure"] = {"saw_subject_price": "no", "note": ""}
        self.assertTrue(any("exposure" in m for m in self.v(o)))
        o = good(); o["time_index"]["periods_used"] = ["2025-13x"]
        self.assertTrue(any("time_index" in m for m in self.v(o)))
        o = good(); o["time_index"]["periods_used"] = []
        self.assertEqual(self.v(o), [])

    def test_misc_types(self):
        self.assertTrue(self.v([]))
        o = good(); o["valuation_date"] = "2026-1-1"
        self.assertTrue(any("valuation_date" in m for m in self.v(o)))
        o = good(); o["density_tier"] = "huge"
        self.assertTrue(any("density_tier" in m for m in self.v(o)))
        o = good(); o["orthophoto_year"] = None
        self.assertEqual(self.v(o), [])
        o = good(); o["n_recent_comps"] = -1
        self.assertTrue(any("n_recent_comps" in m for m in self.v(o)))
        o = good(); o["mu"] = True
        self.assertTrue(any("mu" in m for m in self.v(o)))


if __name__ == "__main__":
    unittest.main()
