import unittest
from unittest import mock

from backtest import targets as T

CORPUS = {"target_natures": ["N"], "rows": [{"sale_date": "2026-12-01"}],
          "markets": [{"id": "mA"}, {"id": "mB"}]}


def deal(g, p, date, s=0):
    return {"gush": g, "parcel": p, "sub_parcel": s, "sale_date": date, "valid": True,
            "unit": "whole", "natures": ["N"], "flags": [], "key": (g, p, s, date),
            "declared": 1.0, "built_area_sqm": 100, "rows": [{"rooms": 4}], "year_built": 2000}


def fake_deals():
    a = [deal(1, i, "2026-%02d-01" % (12 - i)) for i in range(1, 6)]       # gush 1: newest
    a += [deal(1, 3, "2020-01-01", s=2)]                                   # same parcel, other sub
    a += [deal(2, 10 + i, "2025-%02d-01" % (12 - i)) for i in range(3)]
    b = [deal(7, 50 + i, "2026-%02d-15" % (6 - i)) for i in range(3)]
    b += [deal(8, 60 + i, "2024-%02d-15" % (6 - i)) for i in range(3)]
    hist = [deal(1, 900 + i, "2010-%02d-01" % (i + 1)) for i in range(9)]
    hist7 = [deal(7, 950 + i, "2010-%02d-01" % (i + 1)) for i in range(9)]
    return {"mA": a + hist, "mB": b + hist7}


def sel(n, **kw):
    with mock.patch.object(T, "market_deals", lambda c, mid, vd: fake_deals()[mid]):
        return T.select_targets(CORPUS, n, **kw)


class SpreadTests(unittest.TestCase):
    def test_newest_unchanged(self):
        ts = sel(4)
        self.assertEqual([t["gush"] for t in ts], [1, 1, 1, 1])
        self.assertEqual([t["sale_date"] for t in ts],
                         sorted([t["sale_date"] for t in ts], reverse=True))

    def test_spread_covers_both_markets_and_gushim(self):
        ts = sel(4, strategy="spread")
        self.assertEqual({t["market_id"] for t in ts}, {"mA", "mB"})
        self.assertEqual(len({t["gush"] for t in ts}), 4)
        dates = [t["sale_date"] for t in ts]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_spread_alternates_markets_before_repeat(self):
        ts = sel(2, strategy="spread")
        self.assertEqual({t["market_id"] for t in ts}, {"mA", "mB"})

    def test_no_repeated_gush_parcel(self):
        ts = sel(100, strategy="spread")
        keys = [(t["gush"], t["parcel"]) for t in ts]
        self.assertEqual(len(keys), len(set(keys)))
        ts = sel(100, strategy="spread", max_per_gush=100)
        keys = [(t["gush"], t["parcel"]) for t in ts]
        self.assertEqual(len(keys), len(set(keys)))

    def test_max_per_gush(self):
        for strat in ("newest", "spread"):
            ts = sel(100, strategy=strat, max_per_gush=2)
            for g in (1, 2, 7, 8):
                self.assertLessEqual(sum(1 for t in ts if t["gush"] == g), 2, strat)
        self.assertEqual(len(sel(100, strategy="newest", max_per_gush=1)), 4)

    def test_fewer_than_n_returns_what_exists(self):
        ts = sel(100, strategy="spread", max_per_gush=1)
        self.assertEqual(len(ts), 4)

    def test_bad_strategy(self):
        with self.assertRaises(ValueError):
            sel(1, strategy="x")



class RandomTests(unittest.TestCase):
    def test_random_is_seeded_and_capped(self):
        a = sel(5, strategy="random", seed=3, since="2024-01-01", max_per_gush=2)
        b = sel(5, strategy="random", seed=3, since="2024-01-01", max_per_gush=2)
        self.assertEqual([t["target_id"] for t in a], [t["target_id"] for t in b])
        per = {}
        for t in a:
            per[t["gush"]] = per.get(t["gush"], 0) + 1
        self.assertTrue(all(v <= 2 for v in per.values()))
        self.assertEqual(len({(t["gush"], t["parcel"]) for t in a}), len(a))

    def test_random_takes_one_per_market_first(self):
        for seed in range(5):
            a = sel(4, strategy="random", seed=seed, since="2024-01-01")
            mids = [t["market_id"] for t in a]
            n_markets = len({t["market_id"] for t in sel(50, strategy="random", seed=seed,
                                                         since="2024-01-01")})
            self.assertEqual(len(set(mids)), min(len(mids), n_markets))

    def test_random_seed_changes_pick(self):
        picks = {tuple(t["target_id"] for t in sel(3, strategy="random", seed=s, since="2024-01-01"))
                 for s in range(6)}
        self.assertGreater(len(picks), 1)

    def test_exclude(self):
        first = sel(2)
        rest = sel(20, exclude={t["target_id"] for t in first})
        self.assertFalse({t["target_id"] for t in first} & {t["target_id"] for t in rest})

    def test_unknown_strategy(self):
        with self.assertRaises(ValueError):
            sel(2, strategy="bogus")

if __name__ == "__main__":
    unittest.main()
