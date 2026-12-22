"""backtest/over_source.py with a fake over.org.il (no network)."""
import json
import os
import tempfile
import unittest
import urllib.parse
from unittest import mock

from backtest import corpus as C, over_source as O
from oracle import taxexport


def d(g, p, date, amount, nature="קוטג' דו משפחתי", portion=1.0, settlement="*כפר א*", area=180, declared=None):
    return {"date": date, "amount": amount, "declared_amount": amount if declared is None else declared,
            "nature": nature, "area_sqm": area, "rooms": 5, "year_built": 2000,
            "portion": "%.3f" % portion, "portion_fraction": portion, "sub_parcel": "000",
            "settlement": settlement, "gush": str(g), "helka": str(p)}


RECENT = [d(9001, 1, "2026-03-01", 4_000_000), d(9001, 2, "2026-04-01", 4_100_000),
          d(9002, 7, "2026-05-01", 3_000_000, portion=0.5),           # partial: not a candidate
          d(9003, 3, "2026-02-01", 5_000_000, settlement="*כפר ב*"),
          d(9004, 9, "2026-02-02", 5_000_000, declared=4_000_000)]     # override: not a candidate
HIST = {9001: [d(9001, 20 + i, "20%02d-06-01" % (15 + i), 3_000_000) for i in range(9)],
        9003: [d(9003, 30 + i, "20%02d-06-01" % (15 + i), 3_500_000, settlement="*כפר ב*") for i in range(9)],
        9005: [d(9005, 40, "2020-01-01", 2_000_000, settlement="*כפר ג*")]}
REGION = {9001: "המרכז", 9003: "יהודה ושומרון"}


def fake(url):
    u = urllib.parse.urlparse(url)
    q = dict(urllib.parse.parse_qsl(u.query))
    if u.path == "/api/deals/search":
        if "gush" in q:
            rows = HIST.get(int(q["gush"]), []) + [x for x in RECENT if x["gush"] == q["gush"]]
        else:
            rows = [x for x in RECENT if x["nature"] == q.get("nature")]
        rows = [x for x in rows if (not q.get("nature") or x["nature"] == q["nature"])
                and (not q.get("date_from") or x["date"] >= q["date_from"])]
        off, lim = int(q.get("offset", 0)), int(q.get("limit", 50))
        return {"total": len(rows), "data": rows[off:off + lim]}
    if u.path == "/api/nadlan/lookup":
        if "gush" in q:
            g = int(q["gush"])
            return {"data": [{"identity": {"gush": g, "helka": int(q["helka"]),
                                           "settlement": {"name": "כפר א" if g == 9001 else "כפר ב"},
                                           "region": {"region": REGION.get(g, "")},
                                           "point": {"lat": 32.0, "lon": 34.9}}}]}
        return {"data": [{"identity": {"gush": 9001, "helka": 1, "settlement": {"name": "כפר א"},
                                       "point": {"lat": 32.0, "lon": 34.9}}},
                         {"identity": {"gush": 9005, "helka": 40, "settlement": {"name": "כפר ג"},
                                       "point": {"lat": 32.01, "lon": 34.9}}}]}
    raise AssertionError(url)


class OverSource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if not k.startswith("OVER_")}, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_candidates_filter(self):
        od = O.client()
        with mock.patch.object(od.time, "sleep", lambda s: None):
            c = O.candidates(od, "2026-01-01", fetch=fake)
        keys = {(x["gush"], x["helka"]) for x in c}
        self.assertEqual(keys, {("9001", "1"), ("9001", "2"), ("9003", "3")})

    def test_build_corpus_loads_and_skips_unknown_district(self):
        od = O.client()
        base = os.path.join(self.tmp.name, "base.json")
        with open(base, "w", encoding="utf-8") as fh:
            json.dump({"caps": {"2026": 5_000_000}, "cbs": [{"series": "60300", "period": "2025-01", "value": 1.0}],
                       "cbs_publication_lag_months": 3}, fh)
        out = os.path.join(self.tmp.name, "c")
        with mock.patch.object(O, "client", lambda: od), mock.patch.object(od.time, "sleep", lambda s: None):
            path = O.build_over_corpus(out, "2026-01-01", n_markets=5, seed=1, base_corpus=base,
                                       fetch=fake, log=lambda *a: None)
        c = C.load_corpus(path)
        self.assertEqual([m["id"] for m in c["markets"]], ["m9001-1"] if c["markets"][0]["id"] == "m9001-1"
                         else ["m9001-2"])
        m = c["markets"][0]
        self.assertEqual(m["cbs_district"], "60300")
        self.assertEqual(m["proxies"], [9005])
        self.assertIn("9001", m["scope"])
        self.assertEqual(c["cbs_lag"], 3)
        with open(path, encoding="utf-8") as fh:
            src = json.load(fh)["source"]
        self.assertTrue(any("district" in s["why"] for s in src["skipped"]))
        rows = taxexport.parse_file(os.path.join(out, "exports", "9001.xls"))
        self.assertEqual(len(rows), 11)

    def test_refuses_out_inside_repo(self):
        from backtest import __main__ as M
        repo = os.path.dirname(os.path.dirname(os.path.abspath(O.__file__)))
        with mock.patch("sys.stderr"):
            self.assertEqual(M.main(["build-over-corpus", "--out", os.path.join(repo, "x"),
                                     "--since", "2026-01-01"]), 2)


if __name__ == "__main__":
    unittest.main()
