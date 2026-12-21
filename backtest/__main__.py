"""python3 -m backtest prepare|run|score|compare  (stdlib only). See backtest/README.md."""
import argparse
import io
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import tarfile

import backtest  # noqa: F401  (puts tests/ on sys.path)
from backtest import bundle as B, corpus as C, run_cli, score as S, targets as T

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_PATHS = ["SKILL.md", "references", "scripts"]
CONFIGS = ("with_skill", "old_skill", "without_skill")


def snapshot_skill(ref, dest):
    p = subprocess.run(["git", "-C", REPO_ROOT, "archive", ref, *SKILL_PATHS],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        raise SystemExit("git archive %s failed: %s" % (ref, p.stderr.decode("utf-8", "replace")))
    os.makedirs(dest, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as tf:
        try:
            tf.extractall(dest, filter="data")
        except TypeError:  # Python < 3.12
            tf.extractall(dest)


def is_dirty():
    p = subprocess.run(["git", "-C", REPO_ROOT, "status", "--porcelain", "--", *SKILL_PATHS],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return bool(p.stdout.strip())


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)


def cmd_prepare(a):
    configs = [c.strip() for c in a.configs.split(",") if c.strip()]
    for c in configs:
        if c not in CONFIGS:
            raise SystemExit("unknown config %r (expected %s)" % (c, ", ".join(CONFIGS)))
    if "old_skill" in configs and not a.baseline_ref:
        raise SystemExit("config old_skill needs --baseline-ref REF")
    root = os.path.abspath(a.out)
    if "with_skill" in configs and is_dirty():
        if not a.allow_dirty:
            print("error: SKILL.md/references/scripts have uncommitted changes; with_skill snapshots "
                  "committed HEAD. Commit them or pass --allow-dirty.", file=sys.stderr)
            return 2
        print("warning: uncommitted skill changes are NOT in the with_skill snapshot (HEAD)")
    if os.path.isdir(root) and os.listdir(root) and not a.force and a.yes:
        print("error: %s is not empty; pass --force to delete its contents" % root, file=sys.stderr)
        return 2
    corpus = C.load_corpus(a.corpus)
    targets = T.select_targets(corpus, a.n, since=a.since, market=a.market)
    k = len(targets) * len(configs) * a.reps
    per = 150 if a.tools == "offline" else 250
    print("agents = %d \u00d7 %d \u00d7 %d = %d" % (len(targets), len(configs), a.reps, k))
    print("estimated tokens \u2248 %d \u00d7 %dk = %s" % (k, per, "{:,}k".format(k * per)))
    if not a.yes:
        print("dry run: nothing written; pass --yes to proceed")
        return 3
    if not targets:
        raise SystemExit("no targets selected")
    if os.path.isdir(root) and a.force:
        for name in os.listdir(root):
            q = os.path.join(root, name)
            shutil.rmtree(q) if os.path.isdir(q) and not os.path.islink(q) else os.remove(q)
    os.makedirs(root, exist_ok=True)
    snaps = {}
    if "with_skill" in configs:
        snaps["with_skill"] = os.path.join(root, "skill-with_skill")
        snapshot_skill("HEAD", snaps["with_skill"])
    if "old_skill" in configs:
        snaps["old_skill"] = os.path.join(root, "skill-old_skill")
        snapshot_skill(a.baseline_ref, snaps["old_skill"])
    export_names = sorted({r["row_id"].split("#")[0] for r in corpus["rows"]})
    runs, wf_runs = [], []
    for t in targets:
        base = os.path.join(root, t["slug"])
        bdir = B.build_bundle(corpus, t, os.path.join(base, "bundle"), mode=a.mask,
                              tools=a.tools, skill_path=None)
        first_prompt = None
        for c in configs:
            for rep in range(1, a.reps + 1):
                rd = os.path.join(base, c, "run-%d" % rep)
                out_path = os.path.join(rd, "outputs", "estimate.json")
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                text = B.render_prompt(bdir, t, tools=a.tools, skill_path=snaps.get(c),
                                       output_path=out_path)
                pp = os.path.join(rd, "prompt.md")
                with open(pp, "w", encoding="utf-8") as fh:
                    fh.write(text)
                first_prompt = first_prompt or text
                runs.append({"slug": t["slug"], "config": c, "rep": rep, "prompt_path": pp,
                             "output_path": out_path, "run_dir": rd})
                wf_runs.append({"slug": t["slug"], "config": c, "rep": rep, "run_dir": rd,
                                "output_path": out_path, "prompt": text})
        _write_json(os.path.join(base, "eval_metadata.json"),
                    {"eval_name": t["slug"], "prompt": first_prompt,
                     "assertions": list(S.EXPECTATIONS)})
    _write_json(os.path.join(root, "manifest.json"), {
        "run_id": a.run_id or os.path.basename(root.rstrip(os.sep)),
        "corpus_config": corpus["config_path"], "corpus_root": corpus["root"],
        "export_names": export_names, "mask": a.mask, "tools": a.tools,
        "targets": targets, "runs": runs})
    _write_json(os.path.join(root, "workflow_args.json"),
                {"parallel": a.parallel, "runs": wf_runs})
    print("prepared %d runs under %s" % (len(runs), root))
    return 0


def cmd_run(a):
    if a.runner != "claude-cli":
        raise SystemExit("only --runner claude-cli is supported here; for the in-session "
                         "runner pass workflow_args.json to backtest/workflow.js")
    run_cli.run_manifest(a.manifest, a.parallel, a.timeout)
    return 0


def cmd_score(a):
    root = os.path.abspath(a.run_root)
    rep = S.score_backtest(root)
    for c, v in rep["configs"].items():
        g = v["aggregate"]
        print("%s: n=%d failed=%d leak=%d mdape=%s" % (
            c, g["n"], v["n_failed"], v["n_leak_suspect"],
            "-" if g["mdape"] is None else "%.1f%%" % (100 * g["mdape"])))
    if a.skill_creator:
        p = subprocess.run([sys.executable, "-m", "scripts.aggregate_benchmark", root,
                            "--skill-name", "israel-home-appraisal"], cwd=a.skill_creator,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode != 0:
            print("aggregate_benchmark failed: " + p.stderr.decode("utf-8", "replace")[-500:])
            return 1
        bp = os.path.join(root, "benchmark.json")
        with open(bp, encoding="utf-8") as fh:
            bench = json.load(fh)
        notes = bench.setdefault("notes", [])
        for c, v in rep["configs"].items():
            g = v["aggregate"]
            notes.append("backtest %s: n=%d, MdAPE %s, within10 %s, cov80 %s, failed %d, leak-suspect %d" % (
                c, g["n"], _pct(g["mdape"]), _pct(g["hit10"]), _pct(g["cov80"]),
                v["n_failed"], v["n_leak_suspect"]))
        _write_json(bp, bench)
    return 0


def _pct(x):
    return "-" if x is None else "%.1f%%" % (100 * x)


def _config_errors(rep, config):
    """{slug: mean |log_err|} over the config's scored (valid, non-leak) runs."""
    actual = {t["slug"]: t["actual"] for t in rep["targets"]}
    per = {}
    runs = [r for r in rep.get("runs") or [] if r["config"] == config]
    if runs:
        for r in runs:
            if r["valid"] and not r["leak"] and r.get("mu"):
                per.setdefault(r["slug"], []).append(abs(math.log(r["mu"] / actual[r["slug"]])))
    else:
        for t in rep["targets"]:
            e = t["configs"].get(config, {}).get("err_pct")
            if e is not None:
                per[t["slug"]] = [abs(math.log1p(e))]
    return {s: sum(v) / len(v) for s, v in per.items()}


def cmd_compare(a):
    with open(os.path.join(a.run_root, "backtest_report.json"), encoding="utf-8") as fh:
        rep = json.load(fh)
    ea, eb = _config_errors(rep, a.a), _config_errors(rep, a.b)
    common = sorted(set(ea) & set(eb))
    if not common:
        print("no targets scored in both %s and %s" % (a.a, a.b))
        return 0
    deltas = [ea[s] - eb[s] for s in common]
    wins = sum(1 for d in deltas if d < -1e-12)
    losses = sum(1 for d in deltas if d > 1e-12)
    ties = len(deltas) - wins - losses
    med = statistics.median(deltas)
    if med > 0.02 and losses > wins:
        verdict = "regressed"
    elif med < -0.02 and wins > losses:
        verdict = "improved"
    else:
        verdict = "no clear change"
    print("%s vs %s on %d paired targets (mean |log_err|)" % (a.a, a.b, len(common)))
    print("wins %d, losses %d, ties %d" % (wins, losses, ties))
    print("median delta |log_err| (a - b) = %+.4f" % med)
    print("verdict: %s" % verdict)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m backtest")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("prepare")
    s.add_argument("--corpus", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--run-id")
    s.add_argument("--n", type=int, default=6)
    s.add_argument("--since")
    s.add_argument("--market")
    s.add_argument("--mask", choices=["past", "loo"], default="past")
    s.add_argument("--tools", choices=["full", "offline"], default="full")
    s.add_argument("--configs", default="with_skill")
    s.add_argument("--baseline-ref")
    s.add_argument("--reps", type=int, default=1)
    s.add_argument("--parallel", type=int, default=3)
    s.add_argument("--yes", action="store_true")
    s.add_argument("--allow-dirty", action="store_true")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_prepare)
    s = sub.add_parser("run")
    s.add_argument("--manifest", required=True)
    s.add_argument("--runner", default="claude-cli")
    s.add_argument("--parallel", type=int, default=3)
    s.add_argument("--timeout", type=int, default=1800)
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("score")
    s.add_argument("--run-root", required=True)
    s.add_argument("--skill-creator")
    s.set_defaults(fn=cmd_score)
    s = sub.add_parser("compare")
    s.add_argument("--run-root", required=True)
    s.add_argument("--a", default="with_skill")
    s.add_argument("--b", default="old_skill")
    s.set_defaults(fn=cmd_compare)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
