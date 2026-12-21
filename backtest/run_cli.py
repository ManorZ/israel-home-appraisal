"""Headless `claude -p` runner for the backtest (stdlib only).

The binary comes from $BACKTEST_CLAUDE_BIN (default "claude"). One run = one fresh agent
with cwd=run_dir; stdout goes to transcript.jsonl, timing.json records the duration (and an
"error" on failure/timeout). A failing run never stops the batch.
"""
import json
import os
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

DISALLOWED = {
    "full": ["WebFetch(domain:nadlan.gov.il)", "WebFetch(domain:www.nadlan.gov.il)",
             "WebFetch(domain:secapp.taxes.gov.il)"],
    "offline": ["WebSearch", "WebFetch"],
}


def disallowed(tools):
    return list(DISALLOWED[tools])


def run_one(run, bundle_dir, skill_dir, tools, timeout):
    """run: {run_dir, prompt_text, ...}. Returns the timing dict (also written to timing.json)."""
    run_dir = run["run_dir"]
    os.makedirs(run_dir, exist_ok=True)
    binary = os.environ.get("BACKTEST_CLAUDE_BIN", "claude")
    argv = [binary, "-p", run["prompt_text"], "--output-format", "stream-json", "--verbose",
            "--disallowedTools", *disallowed(tools), "--add-dir", bundle_dir]
    if skill_dir:
        argv += ["--add-dir", skill_dir]
    timing = {}
    t0 = time.monotonic()
    try:
        with open(os.path.join(run_dir, "transcript.jsonl"), "wb") as out:
            proc = subprocess.Popen(argv, cwd=run_dir, stdout=out, stderr=subprocess.PIPE,
                                    start_new_session=True)
            try:
                _, err = proc.communicate(timeout=timeout)
                if proc.returncode != 0:
                    timing["error"] = "exit %d: %s" % (proc.returncode,
                                                       err.decode("utf-8", "replace")[-300:])
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    proc.kill()
                proc.communicate()
                timing["error"] = "timeout after %ss" % timeout
    except OSError as exc:
        timing["error"] = "cannot start %s: %s" % (binary, exc)
    timing["total_duration_seconds"] = round(time.monotonic() - t0, 3)
    with open(os.path.join(run_dir, "timing.json"), "w", encoding="utf-8") as fh:
        json.dump(timing, fh, indent=2)
    return timing


def run_manifest(manifest_path, parallel=3, timeout=1800):
    manifest_path = os.path.abspath(manifest_path)
    root = os.path.dirname(manifest_path)
    with open(manifest_path, encoding="utf-8") as fh:
        man = json.load(fh)
    jobs = []
    for r in man["runs"]:
        with open(r["prompt_path"], encoding="utf-8") as fh:
            text = fh.read()
        skill = os.path.join(root, "skill-" + r["config"])
        jobs.append((dict(r, prompt_text=text), os.path.join(root, r["slug"], "bundle"),
                     skill if os.path.isdir(skill) else None))
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as ex:
        results = list(ex.map(lambda j: run_one(j[0], j[1], j[2], man["tools"], timeout), jobs))
    for (r, _, _), t in zip(jobs, results):
        print("%s %s run-%s: %s (%.1fs)" % (r["slug"], r["config"], r["rep"],
                                            t.get("error", "ok"), t["total_duration_seconds"]))
    return results
