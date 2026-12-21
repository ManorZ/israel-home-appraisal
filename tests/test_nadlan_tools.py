"""Bundled nadlan tools: lookup helpers (no browser) and the cross-check logic, standard library only."""
import importlib.util
import os
import unittest

from _common import REPO_ROOT


def load(rel, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO_ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def subject(num="22", town="עיירה", built=230, rooms=5, year=1993, rng=None, gush=90031, parcel=8):
    f = lambda v, **k: dict(value=v, status="confirmed", provenance="user_observed", source="test", **k)
    return {"identity": {"gush": f(gush), "parcel": f(parcel), "sub_parcel": dict(value=None, status="pending")},
            "address": {"given_by_user": f"שדרה {num}, {town}", "number_on_site": num},
            "physical": {"built_sqm": f(built), "rooms": f(rooms), "year_built": f(year, **({"range": rng} if rng else {}))}}


NAD = [{"query": "x", "url": "https://www.nadlan.gov.il/?view=address&id=1&page=deals", "deals_status": "needs_browser",
        "nadlan_address": {"house_num": "22", "entry_letr": None, "setl_name": "עיירה"}}]


class NadlanLookupHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = load("scripts/nadlan/nadlan_lookup.py", "nadlan_lookup")

    def test_imports_without_playwright(self):
        self.assertTrue(hasattr(self.t, "main"))

    def test_pick_option_prefers_address_entries(self):
        opts = ["יצירת קשר", "שדרה 22 עיירה\nכתובת", "שדרה 22 עיר אחרת\nכתובת"]
        self.assertEqual(self.t.pick_option(opts, "שדרה 22 עיירה"), 1)
        self.assertIsNone(self.t.pick_option(["יצירת קשר", "אודות"], "שדרה 22 עיירה"))

    def test_variant_queries(self):
        self.assertEqual(self.t.variant_queries("שדרה 38 עיירה"), ["שדרה 38א עיירה", "שדרה 38ב עיירה", "שדרה 38ג עיירה"])
        self.assertEqual(self.t.variant_queries("שדרה עיירה"), [])

    def test_deals_status(self):
        self.assertEqual(self.t.deals_status("גוש 1 חלקה 2 מחיר עסקה"), "visible")
        self.assertEqual(self.t.deals_status("מגמות המחירים בישוב"), "needs_browser")

    def test_parse_args(self):
        pa = self.t.parse_args
        self.assertEqual(pa([])[0], "help")
        self.assertEqual(pa(["o.json", "--shots", "s", "a 1 b"]), ("lookup", "o.json", ["a 1 b"], "s"))


class CrossCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = load("scripts/nadlan/crosscheck.py", "crosscheck")

    def test_pass_two_traits_on_parcel(self):
        deals = [{"gush": 90031, "parcel": 8, "built_sqm": 238, "rooms": 6, "year_built": 1994}]
        r = self.c.crosscheck(subject(), NAD, deals)
        self.assertEqual((r["status"], r["verdict"]), ("done", "pass"))
        self.assertEqual(sorted(r["best_match"]["traits_matched"]), ["built_sqm", "year_built"])
        self.assertEqual(r["address"]["house_num_ok"] and r["address"]["settlement_ok"] and r["address"]["letter_ok"], True)

    def test_fail_when_parcel_deals_disagree(self):
        deals = [{"gush": 90031, "parcel": 8, "built_sqm": 120, "rooms": 3, "year_built": 2015}]
        self.assertEqual(self.c.crosscheck(subject(), NAD, deals)["verdict"], "fail")

    def test_insufficient_when_no_deal_on_parcel(self):
        deals = [{"gush": 90031, "parcel": 9, "built_sqm": 230, "rooms": 5, "year_built": 1993}]
        r = self.c.crosscheck(subject(), NAD, deals)
        self.assertEqual((r["deals_on_subject_parcel"], r["verdict"]), (0, "insufficient"))

    def test_tolerances(self):
        tm = self.c.trait_match
        self.assertTrue(tm("built_sqm", 230, None, 253))     # 10 % of 230 = 23
        self.assertFalse(tm("built_sqm", 230, None, 254))
        self.assertTrue(tm("built_sqm", 60, None, 70))       # floor of 10 m2
        self.assertTrue(tm("rooms", 5, None, 5.5)); self.assertFalse(tm("rooms", 5, None, 6))
        self.assertTrue(tm("year_built", 1992, [1990, 1993], 1994)); self.assertFalse(tm("year_built", 1992, [1990, 1993], 1995))

    def test_address_letter_and_town(self):
        nad = [dict(NAD[0], nadlan_address={"house_num": "38", "entry_letr": "א", "setl_name": "עיירה"})]
        r = self.c.crosscheck(subject(num="38"), nad, None)
        self.assertEqual((r["status"], r["address"]["house_num_ok"], r["address"]["letter_ok"]), ("address_only", True, False))
        nad2 = [dict(NAD[0], nadlan_address={"house_num": "22", "entry_letr": None, "setl_name": "עיר-אחרת"})]
        self.assertFalse(self.c.crosscheck(subject(), nad2, None)["address"]["settlement_ok"])


if __name__ == "__main__":
    unittest.main()
