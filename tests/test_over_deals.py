"""scripts/over/over_deals.py with a fake HTTP layer (no network)."""
import csv
import importlib.util
import json
import os
import tempfile
import unittest
import urllib.parse
from unittest import mock

from _common import REPO_ROOT

SCRIPT = os.path.join(REPO_ROOT, "scripts", "over", "over_deals.py")


def load():
    spec = importlib.util.spec_from_file_location("over_deals", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def deal(g, p, s, date, amount, nature="קוטג' דו משפחתי", portion=1.0):
    return {"date": date, "amount": amount, "declared_amount": amount, "nature": nature,
            "area_sqm": 180, "rooms": 5, "year_built": 2005, "portion": "%.3f" % portion,
            "portion_fraction": portion, "sub_parcel": "%03d" % s, "settlement": "*עיירה*",
            "gush": str(g), "helka": str(p)}


DEALS = {7001: [deal(7001, 10, 0, "2026-08-01", 5_000_000), deal(7001, 11, 1, "2026-03-01", 4_000_000),
                deal(7001, 12, 0, "2025-01-01", 3_500_000)],
         7002: [deal(7002, 5, 0, "2026-02-01", 6_000_000)]}


class Fake:
    def __init__(self):
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path == "/api/deals/search":
            rows = [d for d in DEALS.get(int(q["gush"]), [])
                    if (not q.get("date_to") or d["date"] <= q["date_to"])
                    and (not q.get("date_from") or d["date"] >= q["date_from"])
                    and (not q.get("nature") or d["nature"] == q["nature"])]
            off, lim = int(q.get("offset", 0)), int(q.get("limit", 50))
            return {"total": len(rows), "data": rows[off:off + lim]}
        if u.path == "/api/nadlan/lookup":
            if "gush" in q:
                return {"data": [{"identity": {"gush": int(q["gush"]), "helka": int(q["helka"]),
                                               "point": {"lat": 32.0, "lon": 34.9}}}]}
            lat = float(q["lat"])
            g = 7001 if lat <= 32.0 else 7002
            return {"data": [{"identity": {"gush": g, "helka": 1, "settlement": {"name": "עיירה"},
                                           "point": {"lat": lat, "lon": float(q["lon"])}}}]}
        if u.path.startswith("/api/deals/parcel/"):
            g, p = u.path.split("/")[-2:]
            return {"data": [d for d in DEALS.get(int(g), []) if d["helka"] == p]}
        raise AssertionError(url)


class OverDeals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake = Fake()
        env = {k: v for k, v in os.environ.items() if not k.startswith("OVER_DEALS_")}
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(self.m.time, "sleep", lambda s: None)
        q.start()
        self.addCleanup(q.stop)

    def out(self, name):
        return os.path.join(self.tmp.name, name)

    def read_csv(self, path):
        with open(path, encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def test_deals_canonical_rows(self):
        code = self.m.main(["deals", "--gush", "7001", "--gush", "7002", "--out", self.out("d.csv")], fetch=self.fake)
        self.assertEqual(code, 0)
        rows = self.read_csv(self.out("d.csv"))
        self.assertEqual(len(rows), 4)
        self.assertEqual(list(rows[0].keys()), self.m.FIELDS)
        r = [x for x in rows if x["parcel"] == "11"][0]
        self.assertEqual((r["gush"], r["sub_parcel"], r["sale_date"], r["declared_consideration"]),
                         ("7001", "1", "2026-03-01", "4000000"))
        self.assertEqual(r["settlement_label_raw"], "עיירה")

    def test_cutoff_and_exclude(self):
        os.environ["OVER_DEALS_CUTOFF"] = "2026-03-01"
        os.environ["OVER_DEALS_EXCLUDE"] = "7002-5-0@2026-02-01"
        self.m.main(["deals", "--gush", "7001", "--gush", "7002", "--out", self.out("d.csv")], fetch=self.fake)
        rows = self.read_csv(self.out("d.csv"))
        self.assertEqual([(r["parcel"], r["sale_date"]) for r in rows], [("12", "2025-01-01")])
        self.assertTrue(all("date_to=2026-02-28" in u for u in self.fake.urls))

    def test_cutoff_tightens_a_later_date_to(self):
        os.environ["OVER_DEALS_CUTOFF"] = "2026-03-01"
        self.m.main(["deals", "--gush", "7001", "--date-to", "2026-12-31", "--out", self.out("d.json")], fetch=self.fake)
        with open(self.out("d.json"), encoding="utf-8") as fh:
            rows = json.load(fh)
        self.assertTrue(all(r["sale_date"] < "2026-03-01" for r in rows))

    def test_parcel_respects_cutoff(self):
        os.environ["OVER_DEALS_CUTOFF"] = "2026-08-01"
        with mock.patch("sys.stdout") as so:
            code = self.m.main(["parcel", "--gush", "7001", "--parcel", "10"], fetch=self.fake)
        self.assertEqual(code, 1)  # the only deal on that parcel is on the cutoff day

    def test_houses_shortcut_queries_each_house_nature(self):
        self.m.main(["deals", "--gush", "7001", "--nature", "houses", "--out", self.out("d.csv")], fetch=self.fake)
        natures = {dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query)).get("nature") for u in self.fake.urls}
        self.assertEqual(natures, set(self.m.HOUSE_NATURES))

    def test_nearby_gushim(self):
        code = self.m.main(["nearby-gushim", "--gush", "7001", "--parcel", "10", "--radius-km", "2",
                            "--out", self.out("g.json")], fetch=self.fake)
        self.assertEqual(code, 0)
        with open(self.out("g.json"), encoding="utf-8") as fh:
            g = json.load(fh)
        self.assertEqual([x["gush"] for x in g["gushim"]], [7001, 7002])
        self.assertTrue(g["gushim"][0]["is_subject_gush"])
        self.assertTrue(all("fields=identity%2Cpoint" in u for u in self.fake.urls if "lookup" in u))

    def test_disk_cache_and_key_header(self):
        os.environ["OVER_CACHE_DIR"] = os.path.join(self.tmp.name, "cache")
        os.environ["OVER_API_KEY"] = "k123"
        seen = []

        class R:
            def __init__(self, body):
                self.body = body
            def read(self):
                return self.body
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def fake_open(req, timeout=60):
            seen.append(req.get_header("Authorization"))
            return R(b'{"data": [], "total": 0}')
        with mock.patch.object(self.m.urllib.request, "urlopen", fake_open):
            self.m._get("/api/deals/search", {"gush": 1})
            self.m._get("/api/deals/search", {"gush": 1})
        self.assertEqual(seen, ["Bearer k123"])  # second call served from the cache

    def test_usage(self):
        with mock.patch("sys.stderr"):
            self.assertEqual(self.m.main(["deals"], fetch=self.fake), 2)


if __name__ == "__main__":
    unittest.main()
