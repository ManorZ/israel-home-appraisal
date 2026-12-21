"""Bundled GovMap tool (scripts/govmap/govmap_parcels.py): pure helpers, stdlib only.

The browser part (Playwright) is not exercised here; these tests pin the parsing and the
automatic pool cue so a refactor cannot silently change what the tool reports.
"""
import importlib.util
import os
import unittest

from _common import REPO_ROOT

TOOL = os.path.join(REPO_ROOT, "scripts", "govmap", "govmap_parcels.py")


def load_tool():
    spec = importlib.util.spec_from_file_location("govmap_parcels", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeImage:
    """Minimal stand-in for a PIL RGB image: width, height, load()[x, y] -> (r, g, b)."""

    def __init__(self, w, h, bg=(120, 120, 110)):
        self.width, self.height = w, h
        self.px = {(x, y): bg for x in range(w) for y in range(h)}

    def paint(self, x0, y0, x1, y1, rgb):
        for x in range(x0, x1):
            for y in range(y0, y1):
                self.px[(x, y)] = rgb

    def load(self):
        return self.px


class GovmapToolHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = load_tool()

    def test_imports_without_playwright(self):
        # Importing the module must not require Playwright (it is imported inside main()).
        self.assertTrue(hasattr(self.t, "main"))

    def test_cards_from(self):
        resp = {"data": [{"caption": "חלקות", "entities": [{"fields": [
            {"fieldName": "מספר גוש", "fieldValue": "12345"},
            {"fieldName": "חלקה", "fieldValue": "67"},
            {"fieldName": 'שטח רשום (מ"ר)', "fieldValue": "880"}]}]}]}
        cards = self.t.cards_from(resp)
        self.assertEqual(cards, [{"מספר גוש": "12345", "חלקה": "67", 'שטח רשום (מ"ר)': "880", "_layer": "חלקות"}])
        self.assertEqual(self.t.cards_from({}), [])

    def test_parse_point(self):
        self.assertEqual(self.t.parse_point("POINT(3880000.5 3790000.25)"), (3880000.5, 3790000.25))
        self.assertIsNone(self.t.parse_point("LINESTRING(1 2, 3 4)"))
        self.assertIsNone(self.t.parse_point(None))

    def test_parse_bbox(self):
        wkt = "POLYGON((10 20, 30 20, 30 50, 10 50, 10 20))"
        self.assertEqual(self.t.parse_bbox(wkt), [10.0, 20.0, 30.0, 50.0])
        self.assertIsNone(self.t.parse_bbox(""))

    def test_pool_colour(self):
        self.assertTrue(self.t.is_pool_colour(40, 150, 200))      # pool water
        self.assertFalse(self.t.is_pool_colour(120, 120, 110))    # grey roof
        self.assertFalse(self.t.is_pool_colour(60, 140, 120))     # lawn
        self.assertFalse(self.t.is_pool_colour(20, 120, 250))     # bright-blue parcel line (b >= 235)
        # untinted frames (selection highlight hidden): sampled pool water vs lawn, roof, road, label
        for px in [(178, 211, 204), (131, 159, 170), (133, 177, 180)]:
            self.assertTrue(self.t.is_pool_colour(*px), px)
        for px in [(91, 100, 69), (155, 155, 148), (167, 159, 146), (64, 75, 58), (169, 189, 251)]:
            self.assertFalse(self.t.is_pool_colour(*px), px)

    def test_pool_verdict_thresholds(self):
        v = self.t.pool_verdict
        self.assertEqual((v(8.0), v(7.99), v(3.0), v(2.99)), ("pool", "check", "check", "none"))

    def test_largest_blob_inside_box_only(self):
        im = FakeImage(40, 30)
        im.paint(5, 5, 11, 9, (40, 150, 200))      # 6 x 4 = 24 px pool inside the box
        im.paint(15, 15, 17, 17, (40, 150, 200))   # 2 x 2 = 4 px separate blob inside
        im.paint(32, 2, 38, 8, (40, 150, 200))     # 36 px outside the box
        best, total = self.t.largest_pool_blob(im, (0, 0, 25, 25))
        self.assertEqual((best, total), (24, 28))

    def test_parse_args(self):
        pa = self.t.parse_args
        self.assertEqual(pa([])[0], "help")
        self.assertEqual(pa(["--help"])[0], "help")
        self.assertEqual(pa(["out.json"])[0], "help")                      # no items
        self.assertEqual(pa(["--help", "x"])[0], "help")
        self.assertEqual(pa(["--rescore", "out.json"]), ("rescore", "out.json", [], None))
        self.assertEqual(pa(["out.json", "--visual", "vis", "1/2", "addr:a 3 b"]),
                         ("lookup", "out.json", ["1/2", "addr:a 3 b"], "vis"))
        self.assertEqual(pa(["out.json", "1/2", "--visual"])[0], "help")    # --visual without DIR
        self.assertEqual(pa(["out.json", "--mark", "10/2", "gush:10"]), ("lookup", "out.json", ["gush:10", "mark:10/2"], None))
        self.assertEqual(pa(["out.json", "--mark", "x", "gush:10"])[0], "help")   # --mark needs GUSH/PARCEL

    def test_address_candidates_merge_and_dedupe(self):
        r1 = {"results": [{"type": "street", "text": "s"}], "suggestions": []}
        r2 = {"results": [{"type": "address", "text": "a 3א", "shape": "POINT(1 2)"},
                          {"type": "address", "text": "a 3ב", "shape": "POINT(3 4)"}],
              "suggestions": [{"type": "address", "text": "a 3א", "shape": "POINT(1 2)"}]}
        got = self.t.address_candidates([r1, r2, None])
        self.assertEqual([c["text"] for c in got], ["a 3א", "a 3ב"])

    def test_block_card(self):
        parcel = {"מספר גוש": 1, "חלקה": 2, "_layer": "חלקות"}
        block = {"מספר גוש": 1, "_layer": "גושים"}
        self.assertIs(self.t.block_card([parcel, block], parcel), block)
        self.assertIsNone(self.t.block_card([parcel], parcel))

    def test_grid_points(self):
        pts = self.t.grid_points([0, 0, 10, 20], n=2)
        self.assertEqual(pts, [(2.5, 5.0), (7.5, 5.0), (2.5, 15.0), (7.5, 15.0)])

    def test_gush_boundary_summary_interior_only(self):
        G = lambda n: {"_layer": "גושים", "מספר גוש": n}
        A = lambda name: {"_layer": "רשויות מקומיות", "שם רשות": name}
        N = lambda name, town: {"_layer": "שכונות", "שם שכונה/אזור": name, "שם ישוב": town}
        samples = [
            [G(100), A("Town A"), N("Old", "Town A")],          # interior
            [G(100), A("Town A")],                              # interior
            [G(100), G(101), A("Town A"), A("Council B")],      # edge: neighbour gush + authority
            [G(102), A("Council B")],                           # outside the gush
        ]
        s = self.t.summarize_gush_samples(100, samples)
        self.assertEqual((s["samples_in_gush"], s["interior_samples"]), (3, 2))
        self.assertEqual(s["authorities_interior"], {"Town A": 2})
        self.assertEqual(s["neighbourhoods_interior"], {"Old (Town A)": 1})
        self.assertEqual(s["authorities_at_edges_only"], ["Council B"])
        self.assertFalse(s["crosses_authority"])
        self.assertTrue(s["needs_review"])                      # an edge-only authority goes to the user

    def test_gush_crossing_authority(self):
        G = lambda n: {"_layer": "גושים", "מספר גוש": n}
        A = lambda name: {"_layer": "רשויות מקומיות", "שם רשות": name}
        s = self.t.summarize_gush_samples("100", [[G(100), A("Town A")], [G(100), A("Council B")]])
        self.assertTrue(s["crosses_authority"] and s["needs_review"])
        self.assertFalse(self.t.summarize_gush_samples(100, [[G(100), A("Town A")]])["needs_review"])
        self.assertTrue(self.t.summarize_gush_samples(100, [])["needs_review"])   # no interior sample -> review

    def test_orthophoto_label(self):
        self.assertEqual(self.t.parse_orthophoto_label("... 2026 אופק צילומי אוויר ..."), 2026)
        self.assertIsNone(self.t.parse_orthophoto_label("no label"))

    def test_rescore_skips_gush_entries(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.json")
            with open(path, "w") as fh:
                json.dump([{"query": "gush:100", "visual": {"panel": "x.png", "gush_box_px": [0, 0, 1, 1]}}], fh)
            self.t.rescore(path)          # must not try to open images for gush entries

    def test_ortho_layer_year(self):
        self.assertEqual(self.t.parse_ortho_layer_year(["21", "15", "ortho_2026"]), 2026)
        self.assertIsNone(self.t.parse_ortho_layer_year(["21", "orthophoto", ""]))

    def test_detail_clip_margin_and_bounds(self):
        c = self.t.detail_clip((100, 200), (300, 400), margin=0.1, bounds=(0, 82, 1028, 900))
        self.assertEqual(c, {"x": 72.0, "y": 172.0, "width": 256.0, "height": 256.0})
        edge = self.t.detail_clip((0, 90), (500, 600), margin=0.5, bounds=(0, 82, 1028, 900))
        self.assertEqual((edge["x"], edge["y"]), (0, 82))      # clamped to the visible map area


if __name__ == "__main__":
    unittest.main()
