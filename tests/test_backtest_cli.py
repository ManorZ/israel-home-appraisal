import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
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
        # the run root must live outside the corpus root (prepare refuses otherwise)
        self.otmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.otmp.cleanup)
        self.out = os.path.join(self.otmp.name, "run-x")
        self._d = mock.patch.object(CLI, "is_dirty", return_value=False)
        self._d.start()
        self.addCleanup(self._d.stop)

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
            self.assertFalse(os.path.exists(os.path.join(base, "bundle", "prompt.md")))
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


class KeyTests(Base):
    def test_manifest_has_no_actual_and_key_is_outside_root(self):
        rc, _ = self.prepare("--yes")
        self.assertEqual(rc, 0)
        m = self.manifest()
        for t in m["targets"]:
            self.assertNotIn("actual", t)
        kp = m["key_path"]
        self.assertTrue(os.path.isabs(kp))
        self.assertEqual(kp, self.out + ".key" + os.sep + "key.json")
        self.assertFalse(kp.startswith(self.out + os.sep))
        with open(kp) as fh:
            key = json.load(fh)
        self.assertEqual(key["run_id"], "run-x")
        self.assertEqual([k["slug"] for k in key["targets"]], [t["slug"] for t in m["targets"]])
        self.assertEqual({k["target_id"] for k in key["targets"]},
                         {t["target_id"] for t in m["targets"]})
        for k in key["targets"]:
            self.assertIsInstance(k["actual"], float)
            self.assertGreater(k["actual"], 0)
        for name in ("manifest.json", "workflow_args.json"):
            with open(os.path.join(self.out, name)) as fh:
                self.assertNotIn('"actual"', fh.read())
        self.assertEqual(m["export_dirs"], [os.path.join(self.tmp.name, "exports")])
        for r in m["runs"]:
            self.assertEqual(r["bundle_dir"], os.path.join(self.out, r["slug"], "bundle"))
            self.assertEqual(r["skill_dir"], os.path.join(self.out, "skill-with_skill"))

    def test_without_skill_run_has_no_skill_dir(self):
        self.prepare("--yes", "--configs", "without_skill")
        for r in self.manifest()["runs"]:
            self.assertIsNone(r["skill_dir"])

    def test_snapshot_excludes_nadlan(self):
        self.prepare("--yes")
        snap = os.path.join(self.out, "skill-with_skill")
        self.assertTrue(os.path.isdir(os.path.join(snap, "scripts", "govmap")))
        self.assertFalse(os.path.exists(os.path.join(snap, "scripts", "nadlan")))


class GuardTests(Base):
    def test_dirty_skill_refused_unless_allowed(self):
        with mock.patch.object(CLI, "is_dirty", return_value=True):
            rc, _ = self.prepare("--yes")
            self.assertEqual(rc, 2)
            self.assertFalse(os.path.exists(self.out))
            rc, _ = self.prepare("--yes", "--allow-dirty")
            self.assertEqual(rc, 0)

    def test_nonempty_root_refused_unless_force(self):
        os.makedirs(self.out)
        stale = os.path.join(self.out, "stale.txt")
        open(stale, "w").close()
        rc, _ = self.prepare("--yes")
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.exists(stale))
        open(os.path.join(self.out, "manifest.json"), "w").close()
        rc, _ = self.prepare("--yes", "--force")
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(stale))

    def test_force_refuses_without_manifest(self):
        os.makedirs(self.out)
        keep = os.path.join(self.out, "precious.txt")
        open(keep, "w").close()
        rc, _ = self.prepare("--yes", "--force")
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.exists(keep))

    def test_out_inside_corpus_root_or_export_dir_refused(self):
        for out in (os.path.join(self.tmp.name, "runs", "r1"),
                    os.path.join(self.tmp.name, "exports", "r2")):
            rc, _ = cli("prepare", "--corpus", self.cfg, "--out", out, "--n", "2", "--yes")
            self.assertEqual(rc, 2, out)
            self.assertFalse(os.path.exists(out))
            rc, _ = cli("prepare", "--corpus", self.cfg, "--out", out, "--n", "2")
            self.assertEqual(rc, 2, out)

    def test_corpus_inside_out_refused(self):
        # dry run only (no --yes): nothing is ever written or deleted
        inner = os.path.join(self.otmp.name, "c")
        os.makedirs(inner)
        cfg = F.build_fixture(inner)
        rc, _ = cli("prepare", "--corpus", cfg, "--out", self.otmp.name, "--n", "2")
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.isfile(cfg))

    def test_dry_run_warns_when_out_nonempty(self):
        os.makedirs(self.out)
        open(os.path.join(self.out, "x"), "w").close()
        rc, out = self.prepare()
        self.assertEqual(rc, 3)
        self.assertIn("not empty", out)


class ScoreTests(Base):
    def test_score_end_to_end_with_fake_runs(self):
        self.prepare("--yes")
        m = self.manifest()
        with open(m["key_path"]) as fh:
            actual = {k["slug"]: k["actual"] for k in json.load(fh)["targets"]}
        for r in m["runs"]:
            t = [x for x in m["targets"] if x["slug"] == r["slug"]][0]
            from test_backtest_score import est
            e = est(mu=actual[t["slug"]])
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


class CompareRunsTests(Base):
    def test_runs_path_exclusions_mean_and_fallback(self):
        def run(slug, cfg, mu, valid=True, leak=()):
            return {"slug": slug, "config": cfg, "rep": 1, "valid": valid, "mu": mu,
                    "leak": list(leak), "notes": [], "tool_profile": {}}
        targets = [{"target_id": s, "slug": s, "sale_date": "2026-01-01", "actual": 100.0,
                    "configs": {"A": {}, "naive": {"mu": 150.0, "err_pct": 0.5, "n_runs": 1}}}
                   for s in ("t1", "t2")]
        noaudit = run("t1", "A", 900.0)
        noaudit["notes"] = ["no_transcript"]
        runs = [run("t1", "A", 110.0), run("t1", "A", 130.0), noaudit,
                run("t1", "A", 500.0, valid=False), run("t1", "A", 900.0, leak=["blocked_source"]),
                run("t2", "A", 100.0)]
        os.makedirs(self.out)
        with open(os.path.join(self.out, "backtest_report.json"), "w") as fh:
            json.dump({"targets": targets, "runs": runs, "configs": {}}, fh)
        import argparse
        ns = argparse.Namespace(run_root=self.out, a="A", b="naive")
        ea = CLI._config_errors(json.load(open(os.path.join(self.out, "backtest_report.json"))), "A")
        import math
        self.assertAlmostEqual(ea["t1"], (math.log(1.1) + math.log(1.3)) / 2)
        self.assertAlmostEqual(ea["t2"], 0.0)
        eb = CLI._config_errors(json.load(open(os.path.join(self.out, "backtest_report.json"))), "naive")
        self.assertAlmostEqual(eb["t1"], math.log(1.5))
        rc, out = cli("compare", "--run-root", self.out, "--a", "A", "--b", "naive")
        self.assertIn("wins 2", out)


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
            i = argv.index("--add-dir")
            self.assertEqual(argv[i + 1], r["bundle_dir"])
            self.assertEqual(argv[i + 3], r["skill_dir"])
            self.check_permissions(argv, run_cli.default_allowed())

    def check_permissions(self, argv, allowed):
        i = argv.index("--permission-mode")
        self.assertEqual(argv[i + 1], "acceptEdits")
        a = argv.index("--allowedTools")
        d = argv.index("--disallowedTools")
        self.assertEqual(argv[a + 1:a + 1 + len(allowed)], list(allowed))
        self.assertTrue(argv[a + 1 + len(allowed)].startswith("--"))
        self.assertIn("Skill", argv[d + 1:argv.index("--add-dir")])
        joined = " ".join(argv[:2] + argv[3:])
        self.assertNotIn("bypassPermissions", joined)
        self.assertNotIn("dangerously", joined)

    def fake_argv_binary(self):
        fake = os.path.join(self.tmp.name, "fakeargv.py")
        with open(fake, "w") as fh:
            fh.write("#!%s\nimport sys, json\njson.dump(sys.argv, open('argv.json', 'w'))\n"
                     % sys.executable)
        os.chmod(fake, 0o755)
        os.environ["BACKTEST_CLAUDE_BIN"] = fake
        self.addCleanup(os.environ.pop, "BACKTEST_CLAUDE_BIN", None)

    def test_model_flag_in_argv(self):
        self.prepare("--yes", "--configs", "without_skill")
        self.fake_argv_binary()
        rc, _ = cli("run", "--manifest", os.path.join(self.out, "manifest.json"),
                    "--model", "opus")
        self.assertEqual(rc, 0)
        for r in self.manifest()["runs"]:
            with open(os.path.join(r["run_dir"], "argv.json")) as fh:
                argv = json.load(fh)
            self.assertEqual(argv[argv.index("--model") + 1], "opus")
        rc, _ = cli("run", "--manifest", os.path.join(self.out, "manifest.json"))
        with open(os.path.join(self.manifest()["runs"][0]["run_dir"], "argv.json")) as fh:
            self.assertNotIn("--model", json.load(fh))

    def test_prepare_strategy_flags(self):
        rc, out = self.prepare("--strategy", "newest", "--max-per-gush", "1")
        self.assertEqual(rc, 3)

    def test_allow_tool_override_and_no_bypass_in_source(self):
        self.prepare("--yes", "--configs", "without_skill")
        self.fake_argv_binary()
        rc, _ = cli("run", "--manifest", os.path.join(self.out, "manifest.json"),
                    "--allow-tool", "Read", "--allow-tool", "Bash(python3:*)")
        self.assertEqual(rc, 0)
        for r in self.manifest()["runs"]:
            with open(os.path.join(r["run_dir"], "argv.json")) as fh:
                argv = json.load(fh)
            self.check_permissions(argv, ["Read", "Bash(python3:*)"])
            self.assertEqual(argv.count("--add-dir"), 1)
        for name in ("run_cli.py", "__main__.py", "workflow.js"):
            with open(os.path.join(REPO_ROOT, "backtest", name), encoding="utf-8") as fh:
                src = fh.read()
            self.assertNotIn("bypassPermissions", src, name)
            self.assertNotIn("dangerously-skip-permissions", src, name)

    def test_skill_disallowed_in_every_mode(self):
        for mode in ("full", "offline"):
            self.assertIn("Skill", run_cli.disallowed(mode))

    def test_relative_manifest_paths_resolve_against_manifest_dir(self):
        self.prepare("--yes")
        mp = os.path.join(self.out, "manifest.json")
        m = self.manifest()
        for r in m["runs"]:
            for k in ("run_dir", "prompt_path", "bundle_dir", "skill_dir", "output_path"):
                r[k] = os.path.relpath(r[k], self.out)
        with open(mp, "w") as fh:
            json.dump(m, fh)
        self.fake_argv_binary()
        cwd = os.getcwd()
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir, cwd)
        rc, _ = cli("run", "--manifest", os.path.relpath(mp))
        self.assertEqual(rc, 0)
        for r in m["runs"]:
            rd = os.path.join(self.out, r["run_dir"])
            with open(os.path.join(rd, "argv.json")) as fh:
                argv = json.load(fh)
            i = argv.index("--add-dir")
            self.assertEqual(argv[i + 1], os.path.join(self.out, r["bundle_dir"]))
            self.assertEqual(argv[i + 3], os.path.join(self.out, r["skill_dir"]))

    def test_batch_exit_kills_live_process_groups(self):
        self.prepare("--yes")
        pidf = os.path.join(self.tmp.name, "child.pid")
        fake = os.path.join(self.tmp.name, "f4.py")
        with open(fake, "w") as fh:
            fh.write("#!%s\nimport subprocess, sys, time\n"
                     "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                     "open(%r, 'w').write(str(c.pid))\ntime.sleep(60)\n" % (sys.executable, pidf))
        os.chmod(fake, 0o755)
        os.environ["BACKTEST_CLAUDE_BIN"] = fake
        self.addCleanup(os.environ.pop, "BACKTEST_CLAUDE_BIN", None)
        import threading
        import time
        real = run_cli.run_one
        calls = []

        def interrupted(*a, **k):
            if calls:
                raise KeyboardInterrupt
            calls.append(1)
            threading.Thread(target=real, args=a, kwargs=k, daemon=True).start()
            for _ in range(100):
                if os.path.exists(pidf) and run_cli.live_count():
                    break
                time.sleep(0.05)
            raise RuntimeError("batch aborted")

        with mock.patch.object(run_cli, "run_one", interrupted):
            with self.assertRaises(RuntimeError):
                run_cli.run_manifest(os.path.join(self.out, "manifest.json"), parallel=1,
                                     timeout=60)
        pid = int(open(pidf).read())
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.1)
        else:
            self.fail("grandchild survived the aborted batch")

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

    def test_timeout_kills_process_group(self):
        d = os.path.join(self.tmp.name, "pgrun")
        os.makedirs(d)
        pidf = os.path.join(self.tmp.name, "child.pid")
        fake = os.path.join(self.tmp.name, "f3.py")
        with open(fake, "w") as fh:
            fh.write("#!%s\nimport subprocess, sys, time\n"
                     "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                     "open(%r, 'w').write(str(c.pid))\ntime.sleep(30)\n" % (sys.executable, pidf))
        os.chmod(fake, 0o755)
        os.environ["BACKTEST_CLAUDE_BIN"] = fake
        self.addCleanup(os.environ.pop, "BACKTEST_CLAUDE_BIN", None)
        run_cli.run_one({"run_dir": d, "prompt_text": "x"}, "/b", None, "full", 2)
        import time
        pid = int(open(pidf).read())
        for _ in range(20):
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.1)
        else:
            self.fail("grandchild survived")

    def test_disallowed_lists(self):
        self.assertIn("WebSearch", run_cli.disallowed("offline"))
        self.assertEqual(len(run_cli.disallowed("full")), 4)
        import tempfile as _t
        with _t.TemporaryDirectory() as d:
            self.assertEqual(run_cli.over_env(d), {})
            with open(os.path.join(d, "context.json"), "w", encoding="utf-8") as fh:
                json.dump({"valuation_date": "2026-05-10",
                           "subject": {"gush": 7790, "parcel": 235, "sub_parcel": 1}}, fh)
            self.assertEqual(run_cli.over_env(d), {"OVER_DEALS_CUTOFF": "2026-05-10",
                                                   "OVER_DEALS_EXCLUDE": "7790-235-1@2026-05-10"})
            argv = run_cli.build_argv("claude", "p", "full", d, None)
            self.assertIn("--strict-mcp-config", argv)
        withcbs = run_cli.disallowed("full", cbs_in_bundle=True)
        self.assertIn("WebFetch(domain:api.cbs.gov.il)", withcbs)
        self.assertIn("Skill", withcbs)
        self.assertNotIn("WebFetch(domain:api.cbs.gov.il)", run_cli.disallowed("offline", True))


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
