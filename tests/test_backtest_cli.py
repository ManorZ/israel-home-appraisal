import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

import backtest_fixture as F
from _common import REPO_ROOT
from backtest import __main__ as CLI
from backtest import run_cli, score as S

WORKFLOW = os.path.join(REPO_ROOT, "backtest", "workflow.js")


def cli(*argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            rc = CLI.main(list(argv))
        except SystemExit as e:
            rc = e.code
    return rc, buf.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = F.build_fixture(self.tmp.name)
        self.out = os.path.join(self.tmp.name, "run-x")

    def prepare(self, *extra):
        return cli("prepare", "--corpus", self.cfg, "--out", self.out, "--n", "2", *extra)

    def manifest(self):
        with open(os.path.join(self.out, "manifest.json")) as fh:
            return json.load(fh)


class PrepareTests(Base):
    def test_prepare_dry_run_exits_3(self):
        rc, out = self.prepare()
        self.assertEqual(rc, 3)
        self.assertIn("agents = 2 \u00d7 1 \u00d7 1 = 2", out)
        self.assertIn("estimated tokens \u2248 2 \u00d7 250k", out)
        self.assertFalse(os.path.exists(self.out))
        rc, out = self.prepare("--tools", "offline")
        self.assertIn("150k", out)

    def test_prepare_layout(self):
        rc, _ = self.prepare("--yes")
        self.assertEqual(rc, 0)
        m = self.manifest()
        self.assertEqual(m["run_id"], "run-x")
        self.assertEqual(len(m["runs"]), 2)
        self.assertEqual(len(m["targets"]), 2)
        for k in ("corpus_config", "corpus_root", "export_names", "mask", "tools"):
            self.assertIn(k, m)
        self.assertTrue(os.path.isabs(m["corpus_config"]))
        self.assertTrue(m["export_names"])
        for r in m["runs"]:
            s = r["slug"]
            base = os.path.join(self.out, s)
            self.assertTrue(os.path.isfile(os.path.join(base, "eval_metadata.json")))
            self.assertTrue(os.path.isfile(os.path.join(base, "bundle", "prompt.md")))
            self.assertTrue(os.path.isdir(os.path.join(base, "with_skill", "run-1", "outputs")))
            self.assertEqual(r["run_dir"], os.path.join(base, "with_skill", "run-1"))
            self.assertTrue(os.path.isfile(r["prompt_path"]))
            with open(r["prompt_path"]) as fh:
                p = fh.read()
            self.assertIn(r["output_path"], p)
            self.assertIn(os.path.join(self.out, "skill-with_skill"), p)
            with open(os.path.join(base, "eval_metadata.json")) as fh:
                em = json.load(fh)
            self.assertEqual(em["eval_name"], s)
            self.assertEqual(em["assertions"], list(S.EXPECTATIONS))
        self.assertTrue(os.path.isfile(os.path.join(self.out, "skill-with_skill", "SKILL.md")))
        self.assertTrue(os.path.isdir(os.path.join(self.out, "skill-with_skill", "scripts")))
        with open(os.path.join(self.out, "workflow_args.json")) as fh:
            wa = json.load(fh)
        self.assertEqual(wa["parallel"], 3)
        self.assertEqual(len(wa["runs"]), 2)
        self.assertIn("prompt", wa["runs"][0])

    def test_configs_reps_and_without_skill(self):
        rc, _ = self.prepare("--yes", "--configs", "with_skill,without_skill", "--reps", "2")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.manifest()["runs"]), 8)
        self.assertFalse(os.path.exists(os.path.join(self.out, "skill-without_skill")))
        wo = [r for r in self.manifest()["runs"] if r["config"] == "without_skill"][0]
        with open(wo["prompt_path"]) as fh:
            self.assertNotIn("skill-", fh.read())

    def test_old_skill_needs_baseline_and_archives(self):
        rc, out = self.prepare("--yes", "--configs", "old_skill")
        self.assertNotEqual(rc, 0)
        self.assertFalse(os.path.exists(self.out))
        rc, _ = self.prepare("--yes", "--configs", "old_skill", "--baseline-ref", "HEAD")
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "skill-old_skill", "SKILL.md")))


class ScoreTests(Base):
    def test_score_end_to_end_with_fake_runs(self):
        self.prepare("--yes")
        m = self.manifest()
        for r in m["runs"]:
            t = [x for x in m["targets"] if x["slug"] == r["slug"]][0]
            from test_backtest_score import est
            e = est(mu=t["actual"])
            e["target_id"] = t["target_id"]
            e["valuation_date"] = t["sale_date"]
            with open(r["output_path"], "w") as fh:
                json.dump(e, fh)
        rc, _ = cli("score", "--run-root", self.out)
        self.assertEqual(rc, 0)
        with open(os.path.join(self.out, "backtest_report.json")) as fh:
            rep = json.load(fh)
        self.assertIn("with_skill", rep["configs"])
        self.assertIn("naive", rep["configs"])
        for r in m["runs"]:
            self.assertTrue(os.path.isfile(os.path.join(r["run_dir"], "grading.json")))

    def test_skill_creator_hook(self):
        self.prepare("--yes")
        sc = os.path.join(self.tmp.name, "sc")
        os.makedirs(os.path.join(sc, "scripts"))
        open(os.path.join(sc, "scripts", "__init__.py"), "w").close()
        with open(os.path.join(sc, "scripts", "aggregate_benchmark.py"), "w") as fh:
            fh.write("import sys, json, os\n"
                     "json.dump({'metadata': {}, 'args': sys.argv[1:]}, open(os.path.join(sys.argv[1], 'benchmark.json'), 'w'))\n")
        rc, _ = cli("score", "--run-root", self.out, "--skill-creator", sc)
        self.assertEqual(rc, 0)
        with open(os.path.join(self.out, "benchmark.json")) as fh:
            b = json.load(fh)
        self.assertTrue(any("with_skill" in n for n in b["notes"]))


class CompareTests(Base):
    def report(self, a_errs, b_errs):
        targets = []
        for i, (a, b) in enumerate(zip(a_errs, b_errs)):
            targets.append({"target_id": "t%d" % i, "slug": "t%d" % i, "sale_date": "2026-01-01",
                            "actual": 1.0, "configs": {
                                "A": {"mu": 1.0, "err_pct": a, "n_runs": 1},
                                "B": {"mu": 1.0, "err_pct": b, "n_runs": 1}}})
        os.makedirs(self.out)
        with open(os.path.join(self.out, "backtest_report.json"), "w") as fh:
            json.dump({"targets": targets, "configs": {}}, fh)

    def verdict(self, a, b):
        self.report(a, b)
        rc, out = cli("compare", "--run-root", self.out, "--a", "A", "--b", "B")
        self.assertEqual(rc, 0)
        return out

    def test_compare_verdicts(self):
        self.assertIn("regressed", self.verdict([0.2, 0.2, 0.2], [0.05, 0.05, 0.05]))
        self.tmp2 = None
        import shutil
        shutil.rmtree(self.out)
        self.assertIn("improved", self.verdict([0.05, 0.05, 0.05], [0.2, 0.2, 0.2]))
        shutil.rmtree(self.out)
        out = self.verdict([0.1, 0.1, 0.1], [0.1, 0.1, 0.1])
        self.assertIn("no clear change", out)
        self.assertIn("ties", out)


class RunnerTests(Base):
    def test_claude_cli_runner_with_fake_binary(self):
        self.prepare("--yes")
        fake = os.path.join(self.tmp.name, "fakeclaude.py")
        with open(fake, "w") as fh:
            fh.write("#!%s\nimport sys, json, os\n"
                     "json.dump(sys.argv, open('argv.json', 'w'))\n"
                     "if 'FAIL' in os.getcwd(): sys.exit(2)\n"
                     "print(json.dumps({'type': 'result'}))\n" % sys.executable)
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        m = self.manifest()
        os.environ["BACKTEST_CLAUDE_BIN"] = fake
        self.addCleanup(os.environ.pop, "BACKTEST_CLAUDE_BIN", None)
        rc, _ = cli("run", "--manifest", os.path.join(self.out, "manifest.json"),
                    "--runner", "claude-cli", "--parallel", "2", "--timeout", "30")
        self.assertEqual(rc, 0)
        for r in m["runs"]:
            d = r["run_dir"]
            self.assertTrue(os.path.isfile(os.path.join(d, "transcript.jsonl")))
            with open(os.path.join(d, "timing.json")) as fh:
                self.assertIn("total_duration_seconds", json.load(fh))
            with open(os.path.join(d, "argv.json")) as fh:
                argv = json.load(fh)
            self.assertEqual(argv[1], "-p")
            self.assertIn("WebFetch(domain:nadlan.gov.il)", argv)
            self.assertEqual(argv.count("--add-dir"), 2)

    def test_failure_and_timeout_recorded(self):
        d = os.path.join(self.tmp.name, "FAILrun")
        os.makedirs(d)
        fake = os.path.join(self.tmp.name, "f2.py")
        with open(fake, "w") as fh:
            fh.write("#!%s\nimport sys, time\nif sys.argv[2] == 'slow': time.sleep(10)\nsys.exit(2)\n" % sys.executable)
        os.chmod(fake, 0o755)
        os.environ["BACKTEST_CLAUDE_BIN"] = fake
        self.addCleanup(os.environ.pop, "BACKTEST_CLAUDE_BIN", None)
        for prompt, to in (("x", 30), ("slow", 1)):
            run = {"slug": "s", "config": "c", "rep": 1, "run_dir": d, "prompt_text": prompt}
            run_cli.run_one(run, "/bundle", None, "full", to)
            with open(os.path.join(d, "timing.json")) as fh:
                self.assertIn("error", json.load(fh))

    def test_disallowed_lists(self):
        self.assertIn("WebSearch", run_cli.disallowed("offline"))
        self.assertEqual(len(run_cli.disallowed("full")), 3)


class WorkflowTests(unittest.TestCase):
    def test_workflow_meta_is_literal(self):
        with open(WORKFLOW, encoding="utf-8") as fh:
            src = fh.read()
        self.assertTrue(src.startswith("export const meta = {"))
        for bad in ("Date.now", "Math.random", "new Date"):
            self.assertNotIn(bad, src)
        self.assertIn("price-backtest", src)
        self.assertIn("args.parallel", src)


if __name__ == "__main__":
    unittest.main()
