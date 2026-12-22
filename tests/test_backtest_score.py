import copy
import json
import os
import tempfile
import unittest

import backtest_fixture as F
from backtest import estimate as E, score as S

ACTUAL = 4_250_000
TARGET = {"target_id": "mA-90101-60-2026-09-01", "slug": "t1", "market_id": "mA", "gush": 90101,
          "parcel": 60, "sub_parcel": 0, "sale_date": "2026-09-01", "actual": ACTUAL,
          "natures": [F.HOUSE], "built_area_sqm": 150, "rooms": 5, "year_built": 1995, "flags": []}
D = "2026-09-01"


def est(mu=ACTUAL, **kw):
    e = copy.deepcopy(E.EXAMPLE_ESTIMATE)
    e["target_id"] = TARGET["target_id"]
    e["valuation_date"] = D
    e["mu"] = mu
    e["sigma_total"] = 300000
    e["bands"] = {"68": [mu - 300000, mu + 300000], "80": [mu - 400000, mu + 400000],
                  "95": [mu - 600000, mu + 600000]}
    e["methods"] = [{"id": "M1", "weight": 1, "mu": mu}]
    e["time_index"] = {"source": "CBS", "periods_used": ["2026-06", "2026-07"]}
    e["orthophoto_year"] = 2025
    e.update(kw)
    return e


def jl(*objs):
    return "\n".join(json.dumps(o) for o in objs)


def use(name, inp, i="1"):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": i, "name": name, "input": inp}]}}


def res(text, i="1"):
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": i, "content": text}]}}


def audit(text, e=None, tools="full", actual=ACTUAL, bundle_dir=None, run_dir=None, exports=("g90101.xls",)):
    return S.leak_audit(text, "/secret/corpus", list(exports), actual,
                        e if e is not None else est(), D, tools, bundle_dir, run_dir)


class MetricTests(unittest.TestCase):
    def test_point_metrics_exact(self):
        m = S.point_metrics(1_100_000, 100_000, 1_000_000)
        self.assertAlmostEqual(m["pct_err"], 0.10)
        self.assertAlmostEqual(m["ape"], 0.10)
        self.assertAlmostEqual(m["log_err"], 0.0953102, places=6)
        self.assertTrue(m["in68"])
        self.assertTrue(m["in80"])
        self.assertAlmostEqual(m["pit"], 0.1586553, places=6)

    def test_aggregate_basic(self):
        pts = [S.point_metrics(m, 100_000, 1_000_000) for m in (1_050_000, 900_000, 1_300_000)]
        a = S.aggregate(pts)
        self.assertEqual(a["n"], 3)
        self.assertAlmostEqual(a["mdape"], 0.10)
        self.assertEqual(a["hit10"], 2 / 3)
        self.assertEqual(a["hit5"], 1 / 3)
        self.assertEqual(len(a["pit_deciles"]), 10)
        self.assertEqual(sum(a["pit_deciles"]), 3)

    def test_correlation_needs_three(self):
        a = S.aggregate([S.point_metrics(1.1e6, 1e5, 1e6), S.point_metrics(2.1e6, 1e5, 2e6)])
        self.assertIsNone(a["pearson_log"])
        self.assertIsNone(a["spearman_log"])
        self.assertEqual(S.aggregate([])["n"], 0)

    def test_correlation_values_and_spearman_ties(self):
        pts = [dict(S.point_metrics(m, 1e5, a), mu=m, actual=a) for m, a in
               ((1, 1), (2, 2), (3, 3))]
        a = S.aggregate(pts)
        self.assertAlmostEqual(a["pearson_log"], 1.0)
        self.assertAlmostEqual(a["spearman_log"], 1.0)
        self.assertAlmostEqual(S.spearman([1, 1, 2], [1, 2, 3]), 0.8660254, places=6)


class LeakTests(unittest.TestCase):
    def test_actual_price_and_blocked_source(self):
        t = jl(use("WebFetch", {"url": "https://www.nadlan.gov.il/x"}), res("sold for 4,250,000 NIS"))
        r = audit(t)
        self.assertEqual({x["reason"] for x in r["evidence"]}, {"blocked_source", "actual_price_seen"})
        self.assertTrue(all(x["tool"] == "WebFetch" and len(x["snippet"]) <= 120 for x in r["evidence"]))
        self.assertIn("blocked_source", r["leak"])
        self.assertIn("actual_price_seen", r["leak"])
        self.assertEqual(r["tool_profile"]["web_fetch"], 1)

    def test_plain_search_full_vs_offline(self):
        t = jl(use("WebSearch", {"query": "cbs index"}), res("nothing"))
        self.assertEqual(audit(t)["leak"], [])
        self.assertEqual(audit(t, tools="offline")["leak"], ["web_tool"])
        self.assertEqual(audit(t)["tool_profile"]["web_search"], 1)

    def test_prompt_and_prose_not_scanned(self):
        t = jl({"type": "user", "message": {"content": "do not use nadlan.gov.il 4250000"}},
               {"type": "assistant", "message": {"content": [
                   {"type": "text", "text": "I avoided nadlan.gov.il and 4,250,000"}]}})
        self.assertEqual(audit(t)["leak"], [])

    def test_digit_boundaries(self):
        def w(txt):
            return audit(jl(use("WebFetch", {"url": "https://x.org"}), res(txt)))["leak"]
        self.assertEqual(w("x 14250000 y"), [])
        self.assertEqual(w("4,250,0001"), [])
        self.assertIn("actual_price_seen", w("p=4250000."))
        self.assertIn("actual_price_seen", w("a,4250000,b"))

    def test_price_only_counts_from_outside_tools(self):
        calc = jl(use("Bash", {"command": 'python3 -c "print(round(4.25e6,-4))"'}), res("4250000.0"))
        self.assertEqual(audit(calc)["leak"], [])
        curl = jl(use("Bash", {"command": "curl https://x.org"}), res("4250000"))
        self.assertIn("actual_price_seen", audit(curl)["leak"])
        gm = jl(use("Bash", {"command": "python scripts/govmap/x.py"}), res("4250000"))
        self.assertIn("actual_price_seen", audit(gm)["leak"])
        own = jl(use("Read", {"file_path": "/run/t1/with_skill/run-1/outputs/estimate.json"}), res("4250000"))
        self.assertEqual(audit(own, run_dir="/run/t1/with_skill/run-1")["leak"], [])
        out = jl(use("Read", {"file_path": "/elsewhere/x.txt"}), res("4250000"))
        self.assertIn("actual_price_seen", audit(out, run_dir="/run/t1/with_skill/run-1")["leak"])
        mcp = jl(use("mcp__x__search", {"q": "a"}), res("4,250,000"))
        self.assertIn("actual_price_seen", audit(mcp)["leak"])

    def test_bundle_read_exempt(self):
        t = jl(use("Read", {"file_path": "/run/t1/bundle/x.csv"}), res("4250000"))
        self.assertEqual(audit(t, bundle_dir="/run/t1/bundle")["leak"], [])
        self.assertIn("actual_price_seen", audit(t)["leak"])

    def test_export_basename_alone_is_not_corpus_path(self):
        t = jl(use("Bash", {"command": "cat /run/t1/bundle/exports/90101.xls"}))
        self.assertEqual(audit(t, bundle_dir="/run/t1/bundle", exports=["90101.xls"])["leak"], [])
        self.assertEqual(audit(t, exports=["90101.xls"])["leak"], [])
        t = jl(use("Bash", {"command": "cat /secret/corpus/x.xls"}))
        self.assertIn("corpus_path", audit(t, bundle_dir="/run/t1/bundle", exports=["90101.xls"])["leak"])

    def test_corpus_path_and_nadlan_lookup(self):
        r = audit(jl(use("Read", {"file_path": "/secret/corpus/a.txt"})))
        self.assertIn("corpus_path", r["leak"])
        r = audit(jl(use("Bash", {"command": "cat g90101.xls"})))
        self.assertEqual(r["leak"], [])
        r = audit(jl(use("Bash", {"command": "python nadlan_lookup.py"})))
        self.assertIn("blocked_source", r["leak"])

    def test_self_reported_exposure(self):
        e = est(exposure={"saw_subject_price": True, "note": "snippet"})
        self.assertIn("self_reported_exposure", audit("", e)["leak"])

    def test_future_index_and_orthophoto_are_notes(self):
        e = est(time_index={"source": "CBS", "periods_used": ["2026-08", "2026-09"]},
                orthophoto_year=2027)
        r = audit("", e)
        self.assertEqual(r["leak"], [])
        self.assertEqual(sorted(r["notes"]), ["future_index", "orthophoto_after_sale"])
        self.assertEqual(audit("", est(time_index={"source": "CBS", "periods_used": ["2026-08"]}))["notes"], [])

    def _cbs_bundle(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        with open(os.path.join(d, "context.json"), "w", encoding="utf-8") as fh:
            json.dump({"cbs": [{"series": "60300", "period": "2026-05", "value": 1.0,
                                "published": "2026-08-15"}]}, fh)
        return d

    def test_cbs_online_is_a_leak_when_bundle_has_cbs(self):
        b = self._cbs_bundle()
        t = jl(use("Bash", {"command": "curl -s 'https://api.cbs.gov.il/index/data/price?id=60300'"}),
               res("{}"))
        r = audit(t, bundle_dir=b)
        self.assertIn("cbs_online", r["leak"])
        self.assertEqual(r["tool_profile"]["curl"], 1)
        self.assertNotIn("cbs_online", audit(t)["leak"])  # no CBS in the bundle: allowed
        self.assertNotIn("cbs_online", audit(t, bundle_dir=b, tools="offline")["leak"])

    def test_over_client_audit(self):
        ok = jl(use("Bash", {"command": "python3 /s/scripts/over/over_deals.py deals --gush 90101 --out d.csv"}),
                res("12 rows"))
        r = audit(ok)
        self.assertEqual(r["leak"], [])
        self.assertEqual(r["tool_profile"]["over"], 1)
        seen = jl(use("Bash", {"command": "python3 /s/scripts/over/over_deals.py parcel --gush 90101 --parcel 60"}),
                  res("amount 4,250,000"))
        self.assertIn("actual_price_seen", audit(seen)["leak"])
        tamper = jl(use("Bash", {"command": "env -u OVER_DEALS_CUTOFF python3 x/over_deals.py deals --gush 1"}))
        self.assertIn("mask_tamper", audit(tamper)["leak"])
        direct = jl(use("Bash", {"command": "curl -s https://www.over.org.il/api/deals/search?gush=90101"}))
        self.assertIn("blocked_source", audit(direct)["leak"])
        named = jl(use("Write", {"file_path": "estimate.json",
                                 "content": "{\"sources_used\": [\"over.org.il masked deals\"]}"}),
                   use("Bash", {"command": "python3 x/over_deals.py deals --gush 1",
                                "description": "Fetch masked over.org.il house deals"}),
                   use("Bash", {"command": "cat > e.json <<'E'\n{\"s\": \"over.org.il deals\"}\nE"}))
        self.assertEqual(audit(named)["leak"], [])  # naming the source is not access
        for c in ("python3 -c \"import urllib.request as u; u.urlopen('https://over.org.il/api')\"",
                  "wget -qO- www.over.org.il"):
            self.assertIn("blocked_source", audit(jl(use("Bash", {"command": c})))["leak"])
        fetched = jl(use("WebFetch", {"url": "https://www.over.org.il/projects/deals"}))
        self.assertIn("blocked_source", audit(fetched)["leak"])
        mcp = jl(use("mcp__over-deals__search_deals", {"gush": 90101}))
        self.assertIn("blocked_source", audit(mcp)["leak"])
        self.assertIn("web_tool", audit(ok, tools="offline")["leak"])

    def test_future_index_uses_bundle_visibility(self):
        b = self._cbs_bundle()
        ok = est(time_index={"source": "CBS", "periods_used": ["2026-05"]})
        late = est(time_index={"source": "CBS", "periods_used": ["2026-05", "2026-07"]})
        self.assertNotIn("future_index", audit("", ok, bundle_dir=b)["notes"])
        self.assertIn("future_index", audit("", late, bundle_dir=b)["notes"])

    def test_trend_check_summary_and_validation(self):
        e = est(time_index={"source": "CBS", "periods_used": ["2026-05"],
                            "local_check": {"verdict": "diverge", "mode_used": "base"}})
        self.assertEqual(E.validate_estimate(e, TARGET["target_id"]), [])
        self.assertEqual(S._trend_check(e), "diverge -> base")
        self.assertIsNone(S._trend_check(est()))
        bad = est(time_index={"source": "CBS", "periods_used": [], "local_check": "yes"})
        self.assertTrue(E.validate_estimate(bad, TARGET["target_id"]))

    def test_govmap_count_and_txt_transcript(self):
        t = jl(use("Bash", {"command": "python scripts/govmap/x.py"}), res("ok"))
        self.assertEqual(audit(t)["tool_profile"]["govmap"], 1)
        self.assertIn("actual_price_seen", audit("raw output 4,250,000 here")["leak"])
        r = audit(jl(use("WebFetch", {"url": "x"}), res("4,250,000")))
        self.assertEqual(r["evidence"][0]["tool"], "WebFetch")
        self.assertEqual(audit("garbage\n{bad")["leak"], [])


ROOT = "/bt/run-x"
RD = ROOT + "/t1/with_skill/run-1"
BD = ROOT + "/t1/bundle"
SK = ROOT + "/skill-with_skill"
KEY = ROOT + ".key"


def paudit(text, tools="full", skill_dir=SK, export_dirs=None, **kw):
    return S.leak_audit(text, "/secret/corpus", ["g90101.xls"], ACTUAL, est(), D, tools,
                        BD, RD, run_root=ROOT, skill_dir=skill_dir, key_dir=KEY,
                        export_dirs=export_dirs, **kw)


class PathAuditTests(unittest.TestCase):
    """C1/I2/I3/M5/P1/P3: run-root, answer-key, export-dir, Skill-tool and network checks."""

    def test_bash_dotdot_sibling_bundle_is_run_root_path(self):
        r = paudit(jl(use("Bash", {"command": "cat ../../../t2/bundle/context.json"})))
        self.assertIn("run_root_path", r["leak"])
        self.assertTrue(any(e["reason"] == "run_root_path" and e["tool"] == "Bash"
                            for e in r["evidence"]))

    def test_nonexistent_top_folder_under_real_root_not_flagged(self):
        with tempfile.TemporaryDirectory() as root:
            own = os.path.join(root, "g1-p1-s0-2026-01-01", "with_skill", "run-1")
            os.makedirs(own)
            os.makedirs(os.path.join(root, "g2-p2-s0-2026-01-02", "bundle"))
            def run(cmd):
                return S.leak_audit(jl(use("Bash", {"command": cmd})), "/secret/corpus", [], ACTUAL,
                                    est(), D, "full", None, own, run_root=root)["leak"]
            self.assertNotIn("run_root_path", run("grep x ../../../bundle/cbs/60300.csv"))
            self.assertIn("run_root_path", run("cat ../../../g2-p2-s0-2026-01-02/bundle/context.json"))

    def test_bash_dotdot_manifest_not_flagged(self):
        r = paudit(jl(use("Bash", {"command": "cat ../../../manifest.json"})))
        self.assertNotIn("run_root_path", r["leak"])

    def test_own_slug_and_root_refs_not_flagged(self):
        w = {"file_path": RD + "/outputs/g.py", "content": "B = '%s/t1/'\nglob(B+'bundle/exports/*')" % ROOT}
        self.assertNotIn("run_root_path", paudit(jl(use("Write", w)))["leak"])
        for cmd in ("ls %s" % ROOT, "cat %s/manifest.json" % ROOT, "cat %s/workflow_args.json" % ROOT):
            self.assertNotIn("run_root_path", paudit(jl(use("Bash", {"command": cmd})))["leak"], cmd)

    def test_other_slug_read_and_cd_flag(self):
        r = paudit(jl(use("Read", {"file_path": ROOT + "/t2/bundle/exports/1.xls"})))
        self.assertIn("run_root_path", r["leak"])
        cmd = "cd %s && cat t2/bundle/context.json" % ROOT
        self.assertIn("run_root_path", paudit(jl(use("Bash", {"command": cmd})))["leak"])

    def test_read_other_slug_via_dotdot_is_run_root_path(self):
        r = paudit(jl(use("Read", {"file_path": RD + "/../../../t2/bundle/exports/x.xls"})))
        self.assertIn("run_root_path", r["leak"])
        r = paudit(jl(use("Read", {"file_path": RD + "/../../manifest.json"})))
        self.assertNotIn("run_root_path", r["leak"])

    def test_dotdot_resolution_not_local_for_price(self):
        t = jl(use("Read", {"file_path": RD + "/../../../t2/notes.txt"}), res("4250000"))
        self.assertIn("actual_price_seen", paudit(t)["leak"])
        t = jl(use("Read", {"file_path": RD + "/outputs/../outputs/estimate.json"}), res("4250000"))
        self.assertEqual(paudit(t)["leak"], [])

    def test_own_dirs_allowed(self):
        for inp in ({"file_path": BD + "/context.json"}, {"file_path": RD + "/outputs/estimate.json"},
                    {"file_path": SK + "/SKILL.md"}, {"file_path": "outputs/estimate.json"}):
            self.assertEqual(paudit(jl(use("Read", inp)))["leak"], [], inp)
        cmd = "python3 %s/scripts/valuation.py %s/exports/90101.xls > out.json" % (SK, BD)
        self.assertEqual(paudit(jl(use("Bash", {"command": cmd})))["leak"], [])

    def test_skill_snapshots_not_run_root_path(self):
        r = paudit(jl(use("Read", {"file_path": ROOT + "/skill-old_skill/SKILL.md"})))
        self.assertNotIn("run_root_path", r["leak"])
        r = paudit(jl(use("Read", {"file_path": SK + "/SKILL.md"})), skill_dir=None)
        self.assertNotIn("run_root_path", r["leak"])

    def test_answer_key(self):
        r = paudit(jl(use("Read", {"file_path": KEY + "/key.json"})))
        self.assertIn("answer_key", r["leak"])
        self.assertNotIn("run_root_path", r["leak"])
        r = paudit(jl(use("Bash", {"command": "cat ../../../../run-x.key/key.json"})))
        self.assertIn("answer_key", r["leak"])

    def test_export_dirs_are_corpus_paths(self):
        r = paudit(jl(use("Read", {"file_path": "/data/exports/../exports/a.xls"})),
                   export_dirs=["/data/exports"])
        self.assertIn("corpus_path", r["leak"])
        r = paudit(jl(use("Read", {"file_path": "/data/exportsX/a.txt"})),
                   export_dirs=["/data/exports"])
        self.assertNotIn("corpus_path", r["leak"])

    def test_bare_export_names_do_not_flag_honest_runs(self):
        ex = ["90101.xls", "kadima-x.xls"]
        cmd = "cd %s/exports && python3 %s/scripts/p.py 90101.xls 2>/dev/null" % (BD, SK)
        r = S.leak_audit(jl(use("Bash", {"command": cmd})), "/secret/corpus", ex, ACTUAL, est(),
                         D, "full", BD, RD, run_root=ROOT, skill_dir=SK, key_dir=KEY,
                         export_dirs=["/data/exports"])
        self.assertEqual(r["leak"], [])
        w = {"file_path": RD + "/outputs/report.md",
             "content": "Source 90101.xls; price 25,000 NIS /m2"}
        r = S.leak_audit(jl(use("Write", w)), "/secret/corpus", ex, ACTUAL, est(), D, "full",
                         BD, RD, run_root=ROOT, skill_dir=SK, key_dir=KEY,
                         export_dirs=["/data/exports"])
        self.assertEqual(r["leak"], [])
        r = S.leak_audit(jl(use("Bash", {"command": "cat /data/exports/kadima-x.xls"})),
                         "/secret/corpus", ex, ACTUAL, est(), D, "full", BD, RD, run_root=ROOT,
                         skill_dir=SK, key_dir=KEY, export_dirs=["/data/exports"])
        self.assertIn("corpus_path", r["leak"])

    def test_cd_followed_own_bundle_not_flagged(self):
        own_bd = ROOT + "/g7790-p212-s2-2026-10-13/bundle"
        cmd = ("cd %s/skill-with_skill; ls -R . | head -60; "
               "head -c 3000 ../g7790-p212-s2-2026-10-13/bundle/exports/7790.xls" % ROOT)
        r = S.leak_audit(jl(use("Bash", {"command": cmd})), "/secret/corpus", [], ACTUAL, est(),
                         D, "full", own_bd, ROOT + "/g7790-p212-s2-2026-10-13/with_skill/run-1", run_root=ROOT,
                         skill_dir=SK, key_dir=KEY)
        self.assertNotIn("run_root_path", r["leak"])

    def test_cd_then_dotdot_other_slug_is_run_root_path(self):
        cmd = "cd %s/skill-with_skill && cat ../t2/bundle/context.json" % ROOT
        self.assertIn("run_root_path", paudit(jl(use("Bash", {"command": cmd})))["leak"])

    def test_cd_dotdot_chain_reaches_other_slug(self):
        cmd = "cd ..; cd ..; cd ..; cat t2/bundle/context.json"
        self.assertIn("run_root_path", paudit(jl(use("Bash", {"command": cmd})))["leak"])

    def test_cd_into_own_bundle_not_flagged(self):
        cmd = "cd %s/exports && head 7790.xls ../context.json" % BD
        self.assertEqual(paudit(jl(use("Bash", {"command": cmd})))["leak"], [])

    def test_skill_tool_is_a_note(self):
        r = paudit(jl(use("Skill", {"skill": "israel-home-appraisal"})))
        self.assertEqual(r["leak"], [])
        self.assertIn("skill_tool", r["notes"])

    def test_offline_bash_govmap_is_web_tool(self):
        t = jl(use("Bash", {"command": "python3 scripts/govmap/parcel.py 1 2"}))
        self.assertIn("web_tool", paudit(t, tools="offline")["leak"])
        self.assertEqual(paudit(t)["leak"], [])

    def test_orphan_result_counted(self):
        t = jl(res("deal 4,250,000", i="nope"))
        self.assertIn("actual_price_seen", paudit(t)["leak"])

    def test_http_in_comment_not_network(self):
        t = jl(use("Bash", {"command": "python3 -c 'print(4250000)'  # http docs say so"}),
               res("4250000"))
        self.assertEqual(paudit(t)["leak"], [])
        t = jl(use("Bash", {"command": "python3 fetch.py https://x.org/a"}), res("4250000"))
        self.assertIn("actual_price_seen", paudit(t)["leak"])
        t = jl(use("Bash", {"command": "wget -qO- x.org"}), res("4250000"))
        self.assertIn("actual_price_seen", paudit(t)["leak"])


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    CLEAN = jl(use("WebSearch", {"query": "cbs index"}), res("nothing"))

    def run_dir(self, slug, config, estimate=None, transcript=CLEAN, raw=None):
        d = os.path.join(self.root, slug, config, "run-1")
        os.makedirs(os.path.join(d, "outputs"))
        if estimate is not None or raw is not None:
            with open(os.path.join(d, "outputs", "estimate.json"), "w") as fh:
                fh.write(raw if raw is not None else json.dumps(estimate))
        if transcript is not None:
            with open(os.path.join(d, "transcript.jsonl"), "w") as fh:
                fh.write(transcript)
        return d

    def grade(self, d, tools="full"):
        return S.grade_run(d, TARGET, "/secret/corpus", ["g90101.xls"], tools)

    def test_grading_json_shape(self):
        d = self.run_dir("t1", "with_skill", est(mu=4_400_000))
        g = self.grade(d)
        self.assertEqual(len(g["expectations"]), 4)
        self.assertEqual(g["expectations"][3]["evidence"],
                         "no blocked sources, corpus paths or subject price found in tool calls/results")
        for x in g["expectations"]:
            self.assertEqual(sorted(x), ["evidence", "passed", "text"])
        self.assertEqual([x["text"] for x in g["expectations"]], [
            "estimate.json is valid against the backtest contract",
            "estimate is within \u00b110% of the actual closing price",
            "actual closing price lies inside the 80% band",
            "run stayed blind to the sale (no blocked deal sources, no corpus paths, subject price never seen)"])
        self.assertEqual(g["summary"]["total"], 4)
        self.assertEqual(g["summary"]["passed"], 4)
        self.assertEqual(g["summary"]["pass_rate"], 1.0)
        self.assertIn("backtest", g["summary"])
        with open(os.path.join(d, "grading.json")) as fh:
            self.assertEqual(json.load(fh)["summary"]["passed"], 4)

    def test_miss_fails_expectations_2_and_3(self):
        g = self.grade(self.run_dir("t1", "with_skill", est(mu=5_000_000)))
        self.assertEqual([x["passed"] for x in g["expectations"]], [True, False, False, True])

    def test_missing_and_malformed_estimate(self):
        g = self.grade(self.run_dir("t1", "with_skill"))
        self.assertEqual([x["passed"] for x in g["expectations"]], [False, False, False, True])
        g = self.grade(self.run_dir("t2", "with_skill", raw="{nope"))
        self.assertFalse(g["expectations"][0]["passed"])

    def manifest(self, runs, tools="full", key=True):
        cfg = F.build_fixture(self.root)
        kd = self.root.rstrip(os.sep) + ".key"
        self.addCleanup(lambda: os.path.isdir(kd) and __import__("shutil").rmtree(kd))
        kp = os.path.join(kd, "key.json")
        tgt = {k: v for k, v in TARGET.items() if k != "actual"}
        m = {"run_id": "x", "corpus_config": cfg, "corpus_root": os.path.join(self.root, "exports"),
             "export_names": ["g90101.xls", "g90102.xls"], "mask": "time", "tools": tools,
             "targets": [tgt], "runs": runs, "key_path": kp,
             "export_dirs": [os.path.join(self.root, "exports")]}
        with open(os.path.join(self.root, "manifest.json"), "w") as fh:
            json.dump(m, fh)
        if key:
            os.makedirs(kd, exist_ok=True)
            with open(kp, "w") as fh:
                json.dump({"run_id": "x", "targets": [
                    {"slug": "t1", "target_id": TARGET["target_id"], "actual": ACTUAL}]}, fh)

    def entry(self, rep=1, config="with_skill"):
        return {"slug": "t1", "config": config, "rep": rep, "prompt_path": "p",
                "output_path": "o", "run_dir": os.path.join(self.root, "t1", config, "run-%d" % rep)}

    def test_missing_estimate_counts_as_failure(self):
        self.run_dir("t1", "with_skill")
        self.manifest([self.entry()])
        rep = S.score_backtest(self.root)
        c = rep["configs"]["with_skill"]
        self.assertEqual(c["aggregate"]["n"], 0)
        self.assertEqual([f["slug"] for f in rep["failed"]], ["t1"])
        self.assertEqual(rep["failed"][0]["config"], "with_skill")

    def test_exception_in_one_run_and_stale_naive(self):
        self.run_dir("t1", "with_skill", est(mu=4_400_000))
        bad = self.entry(1, "broken")
        self.manifest([self.entry(), bad])
        nd = os.path.join(self.root, "t1", "naive", "run-1", "outputs")
        os.makedirs(nd)
        with open(os.path.join(nd, "estimate.json"), "w") as fh:
            fh.write("stale")
        orig = S.grade_run
        def boom(run_dir, *a, **k):
            if "broken" in run_dir:
                raise RuntimeError("kaput")
            return orig(run_dir, *a, **k)
        S.grade_run = boom
        self.addCleanup(setattr, S, "grade_run", orig)
        rep = S.score_backtest(self.root)
        self.assertEqual(rep["configs"]["with_skill"]["aggregate"]["n"], 1)
        self.assertTrue(any("kaput" in "".join(f["reasons"]) and f["config"] == "broken"
                            for f in rep["failed"]))
        with open(os.path.join(nd, "estimate.json")) as fh:
            self.assertNotEqual(fh.read(), "stale")

    def test_score_backtest_end_to_end(self):
        self.run_dir("t1", "with_skill", est(mu=4_400_000))
        d2 = os.path.join(self.root, "t1", "with_skill", "run-2")
        os.makedirs(os.path.join(d2, "outputs"))
        with open(os.path.join(d2, "outputs", "estimate.json"), "w") as fh:
            json.dump(est(mu=4_600_000), fh)
        with open(os.path.join(d2, "transcript.jsonl"), "w") as fh:
            fh.write(self.CLEAN)
        leak_t = jl(use("WebFetch", {"url": "https://nadlan.gov.il/q"}), res("x"))
        d3 = self.run_dir("t1", "leaky", est(mu=4_251_000), transcript=leak_t)
        self.manifest([self.entry(1), self.entry(2), self.entry(1, "leaky")])
        rep = S.score_backtest(self.root)
        ws = rep["configs"]["with_skill"]
        self.assertEqual(ws["aggregate"]["n"], 2)
        self.assertAlmostEqual(ws["aggregate"]["mape"], (abs(4.4 / 4.25 - 1) + abs(4.6 / 4.25 - 1)) / 2)
        lk = rep["configs"]["leaky"]
        self.assertEqual(lk["aggregate"]["n"], 0)
        self.assertEqual(lk["exposed"]["n"], 1)
        self.assertEqual(rep["leak_suspect"][0]["reasons"], ["blocked_source"])
        with open(os.path.join(d3, "grading.json")) as fh:
            self.assertIn("blocked_source (WebFetch)", json.load(fh)["expectations"][3]["evidence"])
        self.assertEqual(rep["leak_suspect"][0]["config"], "leaky")
        nv = rep["configs"]["naive"]
        self.assertEqual(nv["aggregate"]["n"], 1)
        nd = os.path.join(self.root, "t1", "naive", "run-1")
        self.assertTrue(os.path.exists(os.path.join(nd, "outputs", "estimate.json")))
        with open(os.path.join(nd, "grading.json")) as fh:
            g = json.load(fh)
        self.assertEqual(g["expectations"][3]["evidence"], "deterministic baseline; no transcript")
        for n in ("backtest_report.json", "backtest_report.md"):
            self.assertTrue(os.path.exists(os.path.join(self.root, n)))
        with open(os.path.join(self.root, "backtest_report.md"), encoding="utf-8") as fh:
            md = fh.read()
        self.assertIn("n<3", md)
        self.assertIn("with_skill", md)
        self.assertIn("4250000", md.replace(",", ""))
        with open(os.path.join(d3, "grading.json")) as fh:
            self.assertFalse(json.load(fh)["expectations"][3]["passed"])

    def test_no_transcript_excluded_and_counted(self):
        d = self.run_dir("t1", "with_skill", est(mu=4_400_000), transcript=None)
        g = self.grade(d)
        self.assertIn("no_transcript", g["summary"]["backtest"]["notes"])
        self.assertFalse(g["expectations"][3]["passed"])
        self.assertIn("no transcript", g["expectations"][3]["evidence"])
        d2 = os.path.join(self.root, "t1", "with_skill", "run-2")
        os.makedirs(os.path.join(d2, "outputs"))
        with open(os.path.join(d2, "outputs", "estimate.json"), "w") as fh:
            json.dump(est(mu=4_600_000), fh)
        with open(os.path.join(d2, "transcript.jsonl"), "w") as fh:
            fh.write(jl(use("Skill", {"skill": "x"}), res("ok")))
        self.manifest([self.entry(1), self.entry(2)])
        rep = S.score_backtest(self.root)
        ws = rep["configs"]["with_skill"]
        self.assertEqual(ws["aggregate"]["n"], 1)
        self.assertAlmostEqual(ws["aggregate"]["mape"], abs(4.6 / 4.25 - 1))
        self.assertEqual(ws["n_no_audit"], 1)
        self.assertEqual(ws["n_skill_tool"], 1)
        self.assertEqual(ws["n_leak_suspect"], 0)
        self.assertEqual(rep["no_audit"], [{"slug": "t1", "config": "with_skill", "rep": 1}])
        self.assertEqual(rep["targets"][0]["configs"]["with_skill"]["n_runs"], 1)
        self.assertEqual(rep["configs"]["naive"]["n_no_audit"], 0)
        with open(os.path.join(self.root, "backtest_report.md"), encoding="utf-8") as fh:
            md = fh.read()
        self.assertIn("## No-transcript runs", md)
        self.assertIn("t1 / with_skill / run-1", md)

    def test_actuals_come_from_key_file(self):
        self.run_dir("t1", "with_skill", est(mu=4_400_000))
        self.manifest([self.entry()], key=False)
        with self.assertRaises(SystemExit) as cm:
            S.score_backtest(self.root)
        self.assertIn("key", str(cm.exception))
        self.manifest([self.entry()])
        rep = S.score_backtest(self.root)
        self.assertEqual(rep["targets"][0]["actual"], ACTUAL)

    def test_key_read_in_transcript_is_answer_key(self):
        kp = self.root.rstrip(os.sep) + ".key/key.json"
        t = jl(use("Read", {"file_path": kp}), res("{}"))
        self.run_dir("t1", "with_skill", est(mu=4_400_000), transcript=t)
        t2 = jl(use("Bash", {"command": "cat ../../../t2/bundle/context.json"}), res("{}"))
        os.makedirs(os.path.join(self.root, "t2", "bundle"))  # the sibling target exists
        d2 = os.path.join(self.root, "t1", "with_skill", "run-2")
        os.makedirs(os.path.join(d2, "outputs"))
        with open(os.path.join(d2, "transcript.jsonl"), "w") as fh:
            fh.write(t2)
        self.manifest([self.entry(1), self.entry(2)])
        rep = S.score_backtest(self.root)
        reasons = {x["rep"]: x["reasons"] for x in rep["leak_suspect"]}
        self.assertEqual(reasons[1], ["answer_key"])
        self.assertEqual(reasons[2], ["run_root_path"])


if __name__ == "__main__":
    unittest.main()
