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
    # the nadlan deal-lookup tools are a blocked source: keep them out of the snapshot
    nadlan = os.path.join(dest, "scripts", "nadlan")
    if os.path.isdir(nadlan):
        shutil.rmtree(nadlan)


def is_dirty():
    p = subprocess.run(["git", "-C", REPO_ROOT, "status", "--porcelain", "--", *SKILL_PATHS],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return bool(p.stdout.strip())


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)


def _forms(p):
    return {os.path.normpath(os.path.abspath(p)), os.path.realpath(p)}


def _inside(p, d):
    """True if path p is d or lies under it (abspath and realpath forms)."""
    return any(a == b or a.startswith(b.rstrip(os.sep) + os.sep)
               for a in _forms(p) for b in _forms(d))


def _out_conflict(root, corpus, export_dirs):
    for d in [corpus["root"]] + export_dirs:
        if _inside(root, d):
            return "--out %s is inside the corpus (%s); put the run root outside it" % (root, d)
        if _inside(d, root):
            return "the corpus (%s) is inside --out %s; put the run root elsewhere" % (d, root)
    return None


def cmd_prepare(a):
    configs = [c.strip() for c in a.configs.split(",") if c.strip()]
    for c in configs:
        if c not in CONFIGS:
            raise SystemExit("unknown config %r (expected %s)" % (c, ", ".join(CONFIGS)))
    if "old_skill" in configs and not a.baseline_ref:
        raise SystemExit("config old_skill needs --baseline-ref REF")
    root = os.path.abspath(a.out)
    corpus = C.load_corpus(a.corpus)
    export_dirs = sorted({os.path.dirname(f) for f in corpus["export_files"]})
    why = _out_conflict(root, corpus, export_dirs)
    if why:
        print("error: " + why, file=sys.stderr)
        return 2
    if "with_skill" in configs and is_dirty():
        if not a.allow_dirty:
            print("error: SKILL.md/references/scripts have uncommitted changes; with_skill snapshots "
                  "committed HEAD. Commit them or pass --allow-dirty.", file=sys.stderr)
            return 2
        print("warning: uncommitted skill changes are NOT in the with_skill snapshot (HEAD)")
    nonempty = os.path.isdir(root) and bool(os.listdir(root))
    has_manifest = os.path.isfile(os.path.join(root, "manifest.json"))
    if nonempty and a.yes:
        if not a.force:
            print("error: %s is not empty; pass --force to delete its contents" % root,
                  file=sys.stderr)
            return 2
        if not has_manifest:
            print("error: %s is not empty and has no manifest.json; --force only clears a "
                  "previous run root" % root, file=sys.stderr)
            return 2
    elif nonempty:
        print("warning: %s is not empty; --yes will need --force%s" % (
            root, "" if has_manifest else " and refuse anyway (no manifest.json: not a run root)"))
    exclude = set()
    for path in a.exclude_from or []:
        with open(path, encoding="utf-8") as fh:
            exclude |= {t["target_id"] for t in json.load(fh).get("targets", [])}
    targets = T.select_targets(corpus, a.n, since=a.since, market=a.market,
                               strategy=a.strategy, max_per_gush=a.max_per_gush,
                               seed=a.seed, exclude=exclude, min_history=a.min_history)
    if exclude:
        print("excluded %d earlier target(s)" % len(exclude))
    k = len(targets) * len(configs) * a.reps
    per = 150 if a.tools == "offline" else 250
    print("agents = %d \u00d7 %d \u00d7 %d = %d" % (len(targets), len(configs), a.reps, k))
    print("estimated tokens \u2248 %d \u00d7 %dk = %s" % (k, per, "{:,}k".format(k * per)))
    if not a.yes:
        print("dry run: nothing written; pass --yes to proceed")
        return 3
    if not targets:
        raise SystemExit("no targets selected")
    if nonempty and a.force and has_manifest:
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
    export_names = sorted({r["row_id"].split("#")[0] for r in corpus["rows"]}
                          | {os.path.basename(f) for f in corpus["export_files"]})
    runs, wf_runs = [], []
    over_base = None
    if corpus.get("over_db"):
        # one copy of the deals before the earliest target date, hard-linked into each bundle
        # (outside the run root, like the answer key)
        export_dirs = sorted(set(export_dirs) | {os.path.dirname(corpus["over_db"])})
        d_min = min(t["sale_date"] for t in targets)
        over_dir = root.rstrip(os.sep) + ".over"
        os.makedirs(over_dir, exist_ok=True)
        bpath = os.path.join(over_dir, "base-before-%s.sqlite" % d_min)
        n, last = B._over_client().write_masked(corpus["over_db"], bpath, None, d_min)
        print("over.org.il base copy: %d deals before %s (latest %s)" % (n, d_min, last))
        over_base = (bpath, d_min)
    for t in targets:
        base = os.path.join(root, t["slug"])
        bdir = B.build_bundle(corpus, t, os.path.join(base, "bundle"), mode=a.mask,
                              tools=a.tools, skill_path=None, write_prompt=False,
                              over_base=over_base)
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
                             "output_path": out_path, "run_dir": rd, "bundle_dir": bdir,
                             "skill_dir": snaps.get(c)})
                wf_runs.append({"slug": t["slug"], "config": c, "rep": rep, "run_dir": rd,
                                "output_path": out_path, "prompt": text})
        _write_json(os.path.join(base, "eval_metadata.json"),
                    {"eval_name": t["slug"], "prompt": first_prompt,
                     "assertions": list(S.EXPECTATIONS)})
    run_id = a.run_id or os.path.basename(root.rstrip(os.sep))
    # the answer key lives OUTSIDE the run root: agents are given paths under RUN_ROOT only
    key_dir = root.rstrip(os.sep) + ".key"
    os.makedirs(key_dir, exist_ok=True)
    key_path = os.path.join(key_dir, "key.json")
    _write_json(key_path, {"run_id": run_id, "targets": [
        {"slug": t["slug"], "target_id": t["target_id"], "actual": t["actual"]} for t in targets]})
    _write_json(os.path.join(root, "manifest.json"), {
        "run_id": run_id,
        "corpus_config": corpus["config_path"], "corpus_root": corpus["root"],
        "export_names": export_names, "export_dirs": export_dirs, "key_path": key_path,
        "mask": a.mask, "tools": a.tools,
        "targets": [{k: v for k, v in t.items() if k != "actual"} for t in targets],
        "runs": runs})
    _write_json(os.path.join(root, "workflow_args.json"),
                {"parallel": a.parallel, "runs": wf_runs})
    print("prepared %d runs under %s (answer key: %s)" % (len(runs), root, key_path))
    return 0


def cmd_build_over(a):
    root = os.path.abspath(a.out)
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root == repo or root.startswith(repo + os.sep):
        print("error: --out is inside the skill repo; real deal data must stay outside it", file=sys.stderr)
        return 2
    if os.path.exists(os.path.join(root, "corpus.json")):
        print("error: %s already holds a corpus" % root, file=sys.stderr)
        return 2
    from backtest import over_source
    os.environ.setdefault("OVER_CACHE_DIR", root + ".over-cache")  # resume after 429s
    over_db = None
    if a.over_db:
        over_db = os.path.abspath(a.over_db)
        if over_db.startswith(repo + os.sep) or not os.path.isfile(over_db):
            print("error: --over-db must be an existing file outside the skill repo", file=sys.stderr)
            return 2
        os.environ["OVER_LOCAL_DB"] = over_db  # deals from the local copy, not the API
    over_source.build_over_corpus(root, a.since, a.until, a.markets, a.seed, a.base_corpus,
                                  a.radius_km, a.max_proxies, over_db=over_db)
    return 0


def cmd_run(a):
    if a.runner != "claude-cli":
        raise SystemExit("only --runner claude-cli is supported here; for the in-session "
                         "runner pass workflow_args.json to backtest/workflow.js")
    run_cli.run_manifest(a.manifest, a.parallel, a.timeout, allowed=a.allow_tool, model=a.model)
    return 0


def cmd_score(a):
    root = os.path.abspath(a.run_root)
    rep = S.score_backtest(root)
    for c, v in rep["configs"].items():
        g = v["aggregate"]
        print("%s: n=%d failed=%d leak=%d no_audit=%d mdape=%s" % (
            c, g["n"], v["n_failed"], v["n_leak_suspect"], v["n_no_audit"],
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
            notes.append("backtest %s: n=%d, MdAPE %s, within10 %s, cov80 %s, failed %d, "
                         "leak-suspect %d, no-transcript %d" % (
                             c, g["n"], _pct(g["mdape"]), _pct(g["hit10"]), _pct(g["cov80"]),
                             v["n_failed"], v["n_leak_suspect"], v["n_no_audit"]))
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
            if (r["valid"] and not r["leak"] and r.get("mu")
                    and "no_transcript" not in (r.get("notes") or [])):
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
    o = sub.add_parser("build-over-corpus", help="corpus of random recent house sales from over.org.il")
    o.add_argument("--out", required=True, help="new corpus folder (outside the repo: real data)")
    o.add_argument("--since", required=True)
    o.add_argument("--until")
    o.add_argument("--markets", type=int, default=30)
    o.add_argument("--seed", type=int, default=0)
    o.add_argument("--radius-km", type=float, default=1.5)
    o.add_argument("--max-proxies", type=int, default=6)
    o.add_argument("--base-corpus", help="corpus.json to copy caps and CBS series from")
    o.add_argument("--over-db", help="local SQLite copy of the deal table (over_deals.py import): "
                   "read deals from it, and give each bundle a masked copy")
    o.set_defaults(fn=cmd_build_over)
    s = sub.add_parser("prepare")
    s.add_argument("--corpus", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--run-id")
    s.add_argument("--n", type=int, default=6)
    s.add_argument("--since")
    s.add_argument("--market")
    s.add_argument("--strategy", choices=["newest", "spread", "random"], default="spread")
    s.add_argument("--max-per-gush", type=int, default=2)
    s.add_argument("--seed", type=int, default=0, help="seed for --strategy random")
    s.add_argument("--min-history", type=int, default=8,
                   help="whole-unit market deals required before a target's sale date")
    s.add_argument("--exclude-from", action="append",
                   help="manifest.json of an earlier run whose targets are not picked again")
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
    s.add_argument("--allow-tool", action="append", metavar="TOOL",
                   help="replaces the default --allowedTools list; repeat per tool")
    s.add_argument("--model", help="passed to claude as --model MODEL (e.g. opus)")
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
