"""Headless `claude -p` runner for the backtest (stdlib only).

The binary comes from $BACKTEST_CLAUDE_BIN (default "claude"). One run = one fresh agent
with cwd=run_dir; stdout goes to transcript.jsonl, timing.json records the duration (and an
"error" on failure/timeout). A failing run never stops the batch.

Permissions: `--permission-mode acceptEdits` plus an explicit `--allowedTools` list
(DEFAULT_ALLOWED, or the `run --allow-tool` values). The runner never bypasses permission
checks. `--disallowedTools` always includes `Skill` (the installed skill must not be loaded;
the agent reads the snapshot path from its prompt) and, per tools mode, the nadlan/secapp
WebFetch domains (`full`) or all web tools (`offline`).

Every live process group is tracked; if the batch exits for any reason (KeyboardInterrupt
included) the remaining groups are killed.
"""
import json
import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from backtest.bundle import _bundle_has_cbs

DISALLOWED = {
    "full": ["WebFetch(domain:nadlan.gov.il)", "WebFetch(domain:www.nadlan.gov.il)",
             "WebFetch(domain:secapp.taxes.gov.il)"],
    "offline": ["WebSearch", "WebFetch"],
}
DEFAULT_ALLOWED = ["Read", "Write", "Edit", "Glob", "Grep", "WebSearch", "WebFetch",
                   "Bash(python3:*)", "Bash(bash:*)", "Bash(ls:*)", "Bash(cat:*)"]

def default_allowed():
    """DEFAULT_ALLOWED plus the installed GovMap venv python (the prompt grants its use)."""
    py = os.environ.get("GOVMAP_PY") or os.path.expanduser(
        "~/.cache/israel-home-appraisal/govmap-venv/bin/python")
    return DEFAULT_ALLOWED + (["Bash(%s:*)" % py] if os.path.isfile(py) else [])


_LIVE = set()
_LIVE_LOCK = threading.Lock()


CBS_DENY = ["WebFetch(domain:cbs.gov.il)", "WebFetch(domain:www.cbs.gov.il)",
            "WebFetch(domain:api.cbs.gov.il)"]


def disallowed(tools, cbs_in_bundle=False):
    """cbs_in_bundle: the bundle carries the time-honest CBS series, so live CBS is denied
    (curl to it is caught by the leak audit as `cbs_online`)."""
    extra = CBS_DENY if cbs_in_bundle and tools == "full" else []
    return list(DISALLOWED[tools]) + extra + ["Skill"]


def live_count():
    with _LIVE_LOCK:
        return len(_LIVE)


def kill_live():
    """SIGKILL every still-running process group started by run_one."""
    with _LIVE_LOCK:
        procs = list(_LIVE)
    for proc in procs:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass


def build_argv(binary, prompt_text, tools, bundle_dir, skill_dir, allowed=None, model=None):
    argv = [binary, "-p", prompt_text, "--output-format", "stream-json", "--verbose",
            "--permission-mode", "acceptEdits", "--strict-mcp-config",
            "--allowedTools", *(allowed if allowed else default_allowed()),
            "--disallowedTools", *disallowed(tools, _bundle_has_cbs(bundle_dir)),
            "--add-dir", bundle_dir]
    if skill_dir:
        argv += ["--add-dir", skill_dir]
    if model:
        argv += ["--model", model]
    return argv


def over_env(bundle_dir):
    """Mask for the skill's over.org.il client: no deal on or after the valuation date, and
    never the subject's own sale (scripts/over/over_deals.py reads these)."""
    try:
        with open(os.path.join(bundle_dir, "context.json"), encoding="utf-8") as fh:
            ctx = json.load(fh)
    except (OSError, ValueError):
        return {}
    d = ctx.get("valuation_date")
    s = ctx.get("subject") or {}
    if not d:
        return {}
    env = {"OVER_DEALS_CUTOFF": d}
    from backtest.bundle import over_dbs
    dbs = over_dbs(bundle_dir)
    if dbs:
        env["OVER_LOCAL_DB"] = os.pathsep.join(dbs)
    if s.get("gush") is not None and s.get("parcel") is not None:
        env["OVER_DEALS_EXCLUDE"] = "%d-%d-%d@%s" % (s["gush"], s["parcel"], s.get("sub_parcel") or 0, d)
    return env


def run_one(run, bundle_dir, skill_dir, tools, timeout, allowed=None, model=None):
    """run: {run_dir, prompt_text, ...}. Returns the timing dict (also written to timing.json)."""
    run_dir = run["run_dir"]
    os.makedirs(run_dir, exist_ok=True)
    binary = os.environ.get("BACKTEST_CLAUDE_BIN", "claude")
    argv = build_argv(binary, run["prompt_text"], tools, bundle_dir, skill_dir, allowed, model)
    env = dict(os.environ)
    env.update(over_env(bundle_dir))
    timing = {}
    t0 = time.monotonic()
    try:
        with open(os.path.join(run_dir, "transcript.jsonl"), "wb") as out:
            proc = subprocess.Popen(argv, cwd=run_dir, stdout=out, stderr=subprocess.PIPE,
                                    start_new_session=True, env=env)
            with _LIVE_LOCK:
                _LIVE.add(proc)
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
            finally:
                with _LIVE_LOCK:
                    _LIVE.discard(proc)
    except OSError as exc:
        timing["error"] = "cannot start %s: %s" % (binary, exc)
    timing["total_duration_seconds"] = round(time.monotonic() - t0, 3)
    with open(os.path.join(run_dir, "timing.json"), "w", encoding="utf-8") as fh:
        json.dump(timing, fh, indent=2)
    return timing


def _abs(base, p):
    """Manifest paths are absolute; a relative one resolves against the manifest's dir."""
    if p is None:
        return None
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))


def run_manifest(manifest_path, parallel=3, timeout=1800, allowed=None, model=None):
    manifest_path = os.path.abspath(manifest_path)
    root = os.path.dirname(manifest_path)
    with open(manifest_path, encoding="utf-8") as fh:
        man = json.load(fh)
    jobs = []
    for r in man["runs"]:
        r = dict(r, run_dir=_abs(root, r["run_dir"]), prompt_path=_abs(root, r["prompt_path"]))
        with open(r["prompt_path"], encoding="utf-8") as fh:
            text = fh.read()
        bundle = _abs(root, r.get("bundle_dir") or os.path.join(r["slug"], "bundle"))
        if "skill_dir" in r:
            skill = _abs(root, r["skill_dir"])
        else:  # manifests written before skill_dir existed
            skill = os.path.join(root, "skill-" + r["config"])
            skill = skill if os.path.isdir(skill) else None
        jobs.append((dict(r, prompt_text=text), bundle, skill))
    ex = ThreadPoolExecutor(max_workers=max(1, parallel))
    try:
        results = list(ex.map(
            lambda j: run_one(j[0], j[1], j[2], man["tools"], timeout, allowed, model), jobs))
    finally:
        kill_live()
        ex.shutdown(wait=True, cancel_futures=True)
    for (r, _, _), t in zip(jobs, results):
        print("%s %s run-%s: %s (%.1fs)" % (r["slug"], r["config"], r["rep"],
                                            t.get("error", "ok"), t["total_duration_seconds"]))
    return results
