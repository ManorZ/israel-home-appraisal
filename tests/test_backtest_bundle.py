import glob
import json
import os
import tempfile
import unittest

import backtest_fixture as BF
from backtest import bundle as B, corpus as C
from backtest import estimate as E
from oracle import taxexport


def _all_text(d):
    out = {}
    for dp, _, fns in os.walk(d):
        for fn in fns:
            p = os.path.join(dp, fn)
            with open(p, encoding="utf-8-sig") as fh:
                out[p] = fh.read()
    return out


class BundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.corpus = C.load_corpus(BF.build_fixture(cls.tmp.name))
        cls.corpus["cbs"] = [{"period": "2026-%02d" % m, "value": 100.0 + m} for m in range(1, 13)]
        cls.target = {"target_id": "mA-90101-60-2026-09-01", "slug": "t1", "market_id": "mA",
                      "gush": 90101, "parcel": 60, "sub_parcel": 0, "sale_date": "2026-09-01",
                      "actual": 5_480_000, "natures": [BF.HOUSE], "built_area_sqm": 150,
                      "rooms": 5, "year_built": 1995, "flags": []}
        cls.btmp = tempfile.TemporaryDirectory()  # bundles live outside the corpus root
        cls.out = os.path.join(cls.btmp.name, "bundle")
        cls.ret = B.build_bundle(cls.corpus, cls.target, cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        cls.btmp.cleanup()

    def _ctx(self):
        with open(os.path.join(self.out, "context.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_returns_abs_dir(self):
        self.assertEqual(self.ret, os.path.abspath(self.out))

    def test_bundle_has_no_target_price(self):
        for p, txt in _all_text(self.out).items():
            self.assertNotIn("5480000", txt, p)
            self.assertNotIn("5,480,000", txt, p)

    def test_bundle_rows_are_masked(self):
        files = sorted(glob.glob(os.path.join(self.out, "exports", "*.xls")))
        self.assertEqual([os.path.basename(f) for f in files],
                         ["90101.xls", "90102.xls", "90150.xls"])
        n = 0
        for f in files:
            for r in taxexport.parse_file(f):
                n += 1
                self.assertLess(r["sale_date"], "2026-09-01")
        self.assertGreater(n, 10)

    def test_caps_and_cbs_truncated(self):
        ctx = self._ctx()
        self.assertTrue(ctx["caps"])
        self.assertTrue(all(int(y) <= 2026 for y in ctx["caps"]))
        self.assertTrue(all(p["period"] < "2026-09" for p in ctx["cbs"]))
        self.assertEqual(ctx["cbs"][-1]["period"], "2026-08")
        early = dict(self.target, sale_date="2024-05-01", parcel=999)
        o2 = B.build_bundle(self.corpus, early, os.path.join(self.btmp.name, "b2"))
        with open(os.path.join(o2, "context.json"), encoding="utf-8") as fh:
            c2 = json.load(fh)
        self.assertTrue(all(int(y) <= 2024 for y in c2["caps"]))
        self.assertNotIn("2025", c2["caps"])
        self.assertEqual(c2["cbs"], [])

    def test_cbs_publication_lag(self):
        corpus = dict(self.corpus)
        corpus["cbs"] = ([{"series": "60300", "period": "2026-%02d" % m, "value": 500.0 + m} for m in range(1, 13)]
                         + [{"series": "40010", "period": "2026-%02d" % m, "value": 900.0 + m} for m in range(1, 13)])
        corpus["cbs_lag"] = 3
        o = B.build_bundle(corpus, self.target, os.path.join(self.btmp.name, "lag"))
        with open(os.path.join(o, "context.json"), encoding="utf-8") as fh:
            ctx = json.load(fh)
        # sale 2026-09-01: period P is published on day 15 of P+3, so 2026-05 (2026-08-15) is the last
        periods = sorted({p["period"] for p in ctx["cbs"]})
        self.assertEqual(periods[-1], "2026-05")
        self.assertTrue(all(p["published"] <= "2026-09-01" for p in ctx["cbs"]))
        with open(os.path.join(o, "cbs", "60300.csv"), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(lines[0], "period,value,published")
        self.assertEqual(lines[-1], "2026-05,505.0,2026-08-15")
        self.assertTrue(os.path.exists(os.path.join(o, "cbs", "40010.csv")))
        txt = B.render_prompt(o, self.target, "full")
        self.assertIn("Do not fetch CBS data online", txt)
        self.assertIn(os.path.join(o, "cbs"), txt)
        self.assertIn('"verdict"', txt)

    def test_explicit_published_wins(self):
        self.assertEqual(B.cbs_published({"period": "2026-01", "published": "2026-02-20"}, 3), "2026-02-20")
        self.assertEqual(B.cbs_published({"period": "2026-11"}, 3), "2027-02-15")
        self.assertEqual(B.cbs_published({"period": "2026-12"}), "2027-01-01")

    def test_no_cbs_rule_without_cbs(self):
        corpus = dict(self.corpus, cbs=None)
        o = B.build_bundle(corpus, self.target, os.path.join(self.btmp.name, "nocbs"))
        self.assertNotIn("Do not fetch CBS data online", B.render_prompt(o, self.target, "full"))
        self.assertFalse(os.path.exists(os.path.join(o, "cbs")))

    def test_loo_bundle(self):
        o = os.path.join(self.btmp.name, "loo")
        B.build_bundle(self.corpus, self.target, o, mode="loo")
        txt = "\n".join(_all_text(o).values())
        self.assertNotIn("5480000", txt)
        self.assertNotIn("5,480,000", txt)
        self.assertIn("5,520,000", txt)  # later deal 90102/61 kept
        t2 = dict(self.target, parcel=10, sale_date="2024-03-15", actual=4_950_000)
        o2 = os.path.join(self.btmp.name, "loo2")
        B.build_bundle(self.corpus, t2, o2, mode="loo")
        txt2 = "\n".join(_all_text(o2).values())
        self.assertNotIn("4,950,000", txt2)
        prior = [r for r in self.corpus["rows"] if (r["gush"], r["parcel"]) == (90101, 10)
                 and r["sale_date"] < "2024-03-15"][0]
        self.assertIn("{:,}".format(int(prior["declared_consideration"])), txt2)

    def test_context_fields(self):
        ctx = self._ctx()
        self.assertEqual(ctx["valuation_date"], "2026-09-01")
        s = ctx["subject"]
        self.assertEqual(s["address"], "1 Test St")
        self.assertEqual(s["asset_nature"], BF.HOUSE)
        self.assertIsNone(s["lot_sqm"])
        self.assertEqual(ctx["mask_mode"], "past")
        self.assertEqual(ctx["proxies"], [90150])
        self.assertEqual([g["parcel"] for g in ctx["geometry"]], [10])
        self.assertNotIn("actual", json.dumps(ctx))

    def test_prompt_never_names_corpus_root(self):
        with open(os.path.join(self.out, "prompt.md"), encoding="utf-8") as fh:
            txt = fh.read()
        self.assertNotIn(self.corpus["root"], txt)
        self.assertIn(self.ret, txt)

    def test_answers_keys(self):
        with open(os.path.join(self.out, "answers.json"), encoding="utf-8") as fh:
            a = json.load(fh)
        self.assertEqual(set(a), {"role", "asking_price", "renovations", "capex",
                                  "gush_scope_confirmed", "proxies_role",
                                  "dwelling_count_source", "tools", "skip_phase8",
                                  "govmap_tool"})
        self.assertEqual(a["tools"], "full")
        self.assertTrue(a["skip_phase8"])

    def test_govmap_grant(self):
        fake = os.path.join(self.btmp.name, "venv-python")
        open(fake, "w").close()
        old = os.environ.get("GOVMAP_PY")
        os.environ["GOVMAP_PY"] = fake
        try:
            o4 = os.path.join(self.btmp.name, "b4")
            B.build_bundle(self.corpus, self.target, o4)
            with open(os.path.join(o4, "answers.json"), encoding="utf-8") as fh:
                g = json.load(fh)["govmap_tool"]
            self.assertEqual(g, {"installed": True, "approved": True, "python": fake})
            self.assertIn(fake, B.render_prompt(self.out, self.target, tools="full"))
            self.assertNotIn(fake, B.render_prompt(self.out, self.target, tools="offline"))
            os.environ["GOVMAP_PY"] = fake + "-missing"
            g = B.govmap_tool()
            self.assertEqual(g, {"installed": False, "approved": False, "python": None})
            self.assertNotIn("already installed", B.render_prompt(self.out, self.target))
        finally:
            if old is None:
                os.environ.pop("GOVMAP_PY", None)
            else:
                os.environ["GOVMAP_PY"] = old

    def test_prompt_pins_method_ids(self):
        p = B.render_prompt(self.out, self.target)
        self.assertIn("exactly one of M1, M2, M3, M4, M5, M6, M7", p)

    def test_tools_rules_per_mode(self):
        full = B.render_prompt(self.out, self.target, tools="full")
        self.assertIn("nadlan.gov.il", full)
        self.assertIn("BLOCKED", full)
        self.assertIn("web search", full)
        self.assertIn("GovMap", full)
        self.assertIn("saw_subject_price", full)
        off = B.render_prompt(self.out, self.target, tools="offline")
        self.assertIn("no web search", off.lower())
        self.assertIn("no web fetch", off.lower())
        self.assertNotIn("BLOCKED", off)
        with self.assertRaises(ValueError):
            B.render_prompt(self.out, self.target, tools="bogus")
        o3 = os.path.join(self.btmp.name, "b3")
        B.build_bundle(self.corpus, self.target, o3, tools="offline")
        with open(os.path.join(o3, "answers.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["tools"], "offline")

    def test_skill_line_and_output_path(self):
        p = B.render_prompt(self.out, self.target, skill_path="/snap/skill", output_path="/o/e.json")
        self.assertIn("Use the skill at /snap/skill: read its SKILL.md first and follow it.", p)
        self.assertIn("/o/e.json", p)
        p0 = B.render_prompt(self.out, self.target)
        self.assertNotIn("Use the skill", p0)
        self.assertIn(os.path.join(self.out, "estimate.json"), p0)
        self.assertIn('"target_id": "mA-90101-60-2026-09-01"', p0)
        self.assertNotIn("{ESTIMATE_EXAMPLE}", p0)
        self.assertNotIn("{TOOLS_RULES}", p0)
        self.assertIn("Do not use the Skill tool; read the skill only from the path given above "
                      "(or not at all if none is given).", p0)


if __name__ == "__main__":
    unittest.main()
