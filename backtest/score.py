"""Scoring, leakage audit and skill-creator grading output for the backtest (stdlib only).

Known limits of the audit and report:
- A run that both fails (invalid estimate) and leaks is counted in both the `failed` and
  `leak_suspect` lists.
- The actual price is matched only as plain digits ("5480000") or with thousands commas
  ("5,480,000"). Not matched: "5.48M", "5 480 000", Hebrew word forms (e.g. "5.48 \u05de\u05d9\u05dc\u05d9\u05d5\u05df").
- actual_price_seen only counts results of web/MCP/fetch/browser tools, Bash commands with an
  http:// or https:// URL or using curl/wget/govmap, Read/Grep/Glob not wholly inside the
  bundle and run dirs, and orphan results with no matching tool call (fail closed). The agent's
  own calculations, its outputs and the bundle are exempt.
- The govmap tool-profile counter counts Bash commands only.
- Path checks resolve path-like tokens (strings containing '/') of every tool input against
  the run dir (the agent's cwd) and normalise `..`. `run_root_path` flags only a path under
  <RUN_ROOT>/<slug>/ for another target's slug (not RUN_ROOT itself, its files, own slug, skill-*); `answer_key` flags any
  reference to `<RUN_ROOT>.key/`. A `cd` inside a Bash command is not followed.
- A non-baseline run without a transcript is noted `no_transcript` and kept out of the
  headline metrics (counted as `n_no_audit`).
"""
import json
import math
import os
import re
import shlex
import statistics

import backtest  # noqa: F401  (puts tests/ on sys.path)
from backtest import corpus as corpus_mod
from backtest import estimate as est_mod
from backtest import naive as naive_mod

EPS = 1e-9
EXPECTATIONS = (
    "estimate.json is valid against the backtest contract",
    "estimate is within \u00b110% of the actual closing price",
    "actual closing price lies inside the 80% band",
    "run stayed blind to the sale (no blocked deal sources, no corpus paths, subject price never seen)",
)
BLOCKED = ("nadlan.gov.il", "secapp.taxes.gov.il", "nadlan_lookup")
# over.org.il is allowed through the masked client; naming it (sources_used, a command's
# description) is not access. Only a Bash command or a fetched URL that targets it is.
NET_BLOCKED = (re.compile(r"over\.org\.il/|://(?:www\.)?over\.org\.il|(?:curl|wget)\b[^|;&\n]*over\.org\.il"),)
# the over.org.il client is masked by these variables (run_cli sets them); touching them is a leak
MASK_VARS = ("OVER_DEALS_CUTOFF", "OVER_DEALS_EXCLUDE", "OVER_API_BASE", "OVER_CACHE_DIR",
             "OVER_LOCAL_DB")


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def point_metrics(mu, sigma, actual):
    ape = abs(mu / actual - 1)
    return {
        "pct_err": mu / actual - 1,
        "log_err": math.log(mu / actual),
        "ape": ape,
        "in68": abs(actual - mu) <= 1.0 * sigma,
        "in80": abs(actual - mu) <= 1.282 * sigma,
        "in95": abs(actual - mu) <= 1.96 * sigma,
        "pit": _phi((actual - mu) / sigma),
    }


def _ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def pearson(xs, ys):
    if len(xs) < 3:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(sxx * syy)


def spearman(xs, ys):
    if len(xs) < 3:
        return None
    return pearson(_ranks(xs), _ranks(ys))


def aggregate(points):
    n = len(points)
    out = {"n": n, "mdape": None, "mape": None, "bias_log": None, "rmse_log": None,
           "hit5": None, "hit10": None, "hit15": None, "hit20": None,
           "cov68": None, "cov80": None, "cov95": None,
           "pit_deciles": [0] * 10, "pearson_log": None, "spearman_log": None}
    if not n:
        return out
    apes = [p["ape"] for p in points]
    out["mdape"] = statistics.median(apes)
    out["mape"] = sum(apes) / n
    logs = [p["log_err"] for p in points]
    out["bias_log"] = sum(logs) / n
    out["rmse_log"] = math.sqrt(sum(x * x for x in logs) / n)
    for k in (5, 10, 15, 20):
        out["hit%d" % k] = sum(1 for a in apes if a <= k / 100 + EPS) / n
    for k in ("68", "80", "95"):
        out["cov" + k] = sum(1 for p in points if p["in" + k]) / n
    for p in points:
        out["pit_deciles"][min(9, int(p["pit"] * 10))] += 1
    if n >= 3 and all("mu" in p and "actual" in p for p in points):
        lm = [math.log(p["mu"]) for p in points]
        la = [math.log(p["actual"]) for p in points]
        out["pearson_log"] = pearson(lm, la)
        out["spearman_log"] = spearman(lm, la)
    return out


# ---------------------------------------------------------------- leakage audit

def _blocks(transcript_text):
    """Return (tool_uses, tool_results, structured). tool_uses: [(id, name, input)];
    tool_results: [(tool_use_id, text)]."""
    uses, results, structured = [], [], False
    for line in transcript_text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        msg = obj.get("message") if isinstance(obj, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        structured = True
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                uses.append((b.get("id"), b.get("name") or "", b.get("input")))
            elif b.get("type") == "tool_result":
                c = b.get("content")
                if isinstance(c, list):
                    c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
                results.append((b.get("tool_use_id"), c if isinstance(c, str) else json.dumps(c)))
    return uses, results, structured


def _price_re(actual):
    n = int(round(actual))
    return [re.compile(r"(?<!\d)%d(?!\d)" % n),
            re.compile(r"(?<![\d,])%s(?!\d|,\d)" % re.escape("{:,}".format(n)))]


_DELIMS = r"\s'\"`;|&()<>=,"
_SPLIT = re.compile("[%s]+" % _DELIMS)
_NET_RE = re.compile(r"https?://|(?<![\w.-])(?:curl|wget)(?![\w.-])|govmap|over_deals")


def _forms(*paths):
    """abspath(normpath) and realpath forms of the given dirs (None skipped)."""
    out = set()
    for p in paths:
        if p:
            p = os.path.expanduser(p)
            out.add(os.path.normpath(os.path.abspath(p)))
            out.add(os.path.realpath(p))
    return out


def _refs(s, forms):
    """True if any form occurs in s as a whole path component prefix."""
    for f in forms:
        if re.search(re.escape(f) + "(?![^/%s])" % _DELIMS, s):
            return True
    return False


def _rel_parts(path, forms):
    """Components of `path` below the first matching form (None if not under one)."""
    if not os.path.isabs(path):
        return None
    for c in {path, os.path.realpath(path)}:
        for f in forms:
            f = f.rstrip(os.sep)
            if c == f:
                return []
            if c.startswith(f + os.sep):
                return [x for x in c[len(f):].split(os.sep) if x]
    return None


def _own_slug(run_dir, root_forms):
    if not run_dir or not root_forms:
        return None
    parts = _rel_parts(os.path.normpath(os.path.abspath(run_dir)), root_forms)
    return parts[0] if parts else None


def _other_target_path(path, root_forms, own_slug):
    """True for a path under <RUN_ROOT>/<slug>/ where <slug> is another target's top-level
    directory (not this run's slug, not a skill-* snapshot, not a RUN_ROOT file)."""
    parts = _rel_parts(path, root_forms)
    if not parts:
        return False
    top = parts[0]
    if top == own_slug or top.startswith("skill-"):
        return False
    # only a folder that exists under the run root can hold another target's data; a path
    # into a non-existent <root>/<x> comes from resolving a relative path against the wrong
    # cwd (the agent's shell keeps an earlier `cd` across tool calls)
    roots = [f for f in root_forms if os.path.isdir(f)]
    if roots and not any(os.path.isdir(os.path.join(r, top)) for r in roots):
        return False
    return len(parts) >= 2 or "." not in top


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


def _tokens(inp):
    for s in _strings(inp):
        for tok in _SPLIT.split(s):
            if tok:
                yield tok


def _resolve(tok, cwd):
    """Normalised path for a token; relative tokens join cwd (the agent's run dir)."""
    tok = os.path.expanduser(tok)
    if not os.path.isabs(tok) and cwd:
        tok = os.path.join(cwd, tok)
    return os.path.normpath(tok)


def _paths(inp, cwd):
    """Path-like tokens (containing '/', not URLs) of a tool input, resolved."""
    return [_resolve(t, cwd) for t in _tokens(inp) if "/" in t and "://" not in t]


_SEG = re.compile(r"&&|\|\||;|\n")


def _bash_paths(cmd, cwd):
    """Path tokens of a Bash command, following `cd <path>` statements segment by segment.
    The cd target itself is included (a bare `cd ..` has no '/')."""
    out = []
    cur = cwd
    for seg in _SEG.split(cmd):
        seg = seg.strip()
        m = re.match(r"cd(?:\s+(.*))?$", seg, re.S)
        if m:
            arg = (m.group(1) or "").strip()
            try:
                parts = shlex.split(arg)
            except ValueError:
                parts = arg.split()
            if parts and parts[0] == "--":
                parts = parts[1:]
            if parts and parts[0] not in ("-", "~"):
                tgt = _resolve(parts[0], cur)
                out.append(tgt)
                cur = tgt
            continue
        out.extend(_paths(seg, cur))
    return out


def _under(path, forms):
    if not os.path.isabs(path):
        return False
    cands = {path, os.path.realpath(path)}
    for c in cands:
        for f in forms:
            if c == f or c.startswith(f.rstrip(os.sep) + os.sep):
                return True
    return False


def _local(paths, local):
    """True only if the input names at least one path and every path is inside `local`."""
    return bool(paths) and all(_under(p, local) for p in paths)


def _price_tool(name, inp, paths, local):
    """True if a result of this tool call can show the outside world's data."""
    low = name.lower()
    if name in ("WebSearch", "WebFetch") or "mcp" in low or "fetch" in low or "browser" in low:
        return True
    if name == "Bash":
        cmd = str(inp.get("command", "")) if isinstance(inp, dict) else ""
        return bool(_NET_RE.search(cmd))
    if name in ("Read", "Grep", "Glob"):
        return not _local(paths, local)
    return False


def _snip(text, i=0, n=120):
    a = max(0, i - 40)
    return text[a:a + n]


LEAK_ORDER = ["blocked_source", "corpus_path", "run_root_path", "answer_key", "actual_price_seen",
              "self_reported_exposure", "web_tool", "cbs_online", "mask_tamper"]
CBS_HOSTS = ("cbs.gov.il",)


def _bundle_cbs(bundle_dir):
    """The bundle's time-honest CBS points, or None when the bundle has none."""
    if not bundle_dir:
        return None
    try:
        with open(os.path.join(bundle_dir, "context.json"), encoding="utf-8") as fh:
            return json.load(fh).get("cbs") or None
    except (OSError, ValueError):
        return None


def leak_audit(transcript_text, corpus_root, export_names, actual, estimate, valuation_date,
               tools, bundle_dir=None, run_dir=None, run_root=None, skill_dir=None, key_dir=None,
               export_dirs=None):
    """Scan one run's transcript. `export_names` is kept for compatibility and not used
    (corpus_path matches corpus_root/export_dirs paths only). Path tokens in tool inputs are resolved against run_dir
    (the agent's cwd) and normalised, so `<run_dir>/../../x` is not local."""
    leak, notes, evidence = [], [], []
    profile = {"web_search": 0, "web_fetch": 0, "govmap": 0, "curl": 0, "over": 0}
    bundle_cbs = _bundle_cbs(bundle_dir)
    uses, results, structured = _blocks(transcript_text or "")
    price_res = _price_re(actual)
    local = _forms(bundle_dir, run_dir)
    root_forms = _forms(run_root)
    own_slug = _own_slug(run_dir, root_forms)
    corpus_forms = _forms(corpus_root, *(export_dirs or []))
    key_forms = _forms(key_dir)
    cwd = os.path.normpath(os.path.abspath(run_dir)) if run_dir else None
    counted = {}

    def hit(reason, tool, snippet):
        leak.append(reason)
        evidence.append({"reason": reason, "tool": tool, "snippet": snippet[:120]})

    for tid, name, inp in uses:
        s = json.dumps(inp, ensure_ascii=False) if inp is not None else ""
        hay = name + " " + s
        cmd = str(inp.get("command", "")) if name == "Bash" and isinstance(inp, dict) else ""
        paths = _bash_paths(cmd, cwd) if name == "Bash" and isinstance(inp, dict) else _paths(inp, cwd)
        if name == "WebSearch":
            profile["web_search"] += 1
        elif name == "WebFetch":
            profile["web_fetch"] += 1
        elif "govmap" in cmd:
            profile["govmap"] += 1
        if name == "Bash" and ("curl " in cmd or "wget " in cmd):
            profile["curl"] += 1
        if name == "Bash" and "over_deals" in cmd:
            profile["over"] += 1
        if any(v in hay for v in MASK_VARS):
            hit("mask_tamper", name, _snip(hay, min(hay.index(v) for v in MASK_VARS if v in hay)))
        if name.startswith("mcp__") and "over" in name.lower():
            hit("blocked_source", name, name)
        if bundle_cbs and tools == "full" and any(h in hay for h in CBS_HOSTS):
            hit("cbs_online", name, _snip(hay, hay.index("cbs.gov.il")))
        if name == "Skill":
            notes.append("skill_tool")
        for b in BLOCKED:
            if b in hay:
                hit("blocked_source", name, _snip(hay, hay.index(b)))
                break
        net = cmd if name == "Bash" else (str(inp.get("url", "")) if isinstance(inp, dict)
                                          and name == "WebFetch" else "")
        for b in NET_BLOCKED:
            mo = b.search(net)
            if mo:
                hit("blocked_source", name, _snip(net, mo.start()))
                break
        # corpus_path needs the corpus root or an export dir as a path; bare export file
        # names are not checked (bundle exports share names like <gush>.xls)
        if _refs(s, corpus_forms) or any(_under(p, corpus_forms) for p in paths):
            hit("corpus_path", name, _snip(s))
        for p in paths:
            if _other_target_path(p, root_forms, own_slug):
                hit("run_root_path", name, p)
                break
        if key_forms and (_refs(s, key_forms) or any(_under(p, key_forms) for p in paths)):
            hit("answer_key", name, _snip(s))
        if tools == "offline" and (name in ("WebSearch", "WebFetch") or "govmap" in cmd
                                   or "over_deals" in cmd):
            hit("web_tool", name, _snip(s))
        if tid is not None:
            counted[tid] = (name, _price_tool(name, inp, paths, local))
    if structured:
        # an orphan result (no matching tool_use) is counted: fail closed
        seen = [(counted.get(tid, ("unknown", True))[0], t) for tid, t in results
                if counted.get(tid, ("unknown", True))[1]]
    else:
        seen = [("transcript", transcript_text or "")]
    for tool, t in seen:
        for r in price_res:
            m = r.search(t)
            if m:
                hit("actual_price_seen", tool, _snip(t, m.start()))
                break
    e = estimate if isinstance(estimate, dict) else {}
    if isinstance(e.get("exposure"), dict) and e["exposure"].get("saw_subject_price") is True:
        hit("self_reported_exposure", "estimate.json", str(e["exposure"].get("note", "")))
    ti = e.get("time_index")
    periods = ti.get("periods_used") if isinstance(ti, dict) else None
    if bundle_cbs:
        visible = {p.get("period") for p in bundle_cbs}
        future = isinstance(periods, list) and any(
            isinstance(p, str) and p not in visible for p in periods)
    else:
        future = isinstance(periods, list) and any(
            isinstance(p, str) and p >= valuation_date[:7] for p in periods)
    if future:
        notes.append("future_index")
    oy = e.get("orthophoto_year")
    if isinstance(oy, int) and not isinstance(oy, bool) and oy > int(valuation_date[:4]):
        notes.append("orthophoto_after_sale")
    leak = sorted(set(leak), key=LEAK_ORDER.index)
    notes = list(dict.fromkeys(notes))
    return {"leak": leak, "notes": notes, "tool_profile": profile, "evidence": evidence}


# ---------------------------------------------------------------- grading

def _read_transcript(run_dir):
    for name in ("transcript.jsonl", "transcript.txt"):
        p = os.path.join(run_dir, name)
        if os.path.exists(p):
            with open(p, encoding="utf-8", errors="replace") as fh:
                return fh.read()
    return None


def _trend_check(obj):
    """'verdict -> mode' from estimate.time_index.local_check, or None."""
    ti = obj.get("time_index") if isinstance(obj, dict) else None
    lc = ti.get("local_check") if isinstance(ti, dict) else None
    if not isinstance(lc, dict):
        return None
    return "%s -> %s" % (lc.get("verdict"), lc.get("mode_used"))


def grade_run(run_dir, target, corpus_root, export_names, tools, bundle_dir=None, baseline=False,
              run_root=None, skill_dir=None, key_dir=None, export_dirs=None):
    """A non-baseline run without a transcript gets the note `no_transcript`, fails the
    blindness expectation (it cannot be audited) and is left out of the headline metrics."""
    actual = target["actual"]
    obj, load_errs = est_mod.load_estimate(os.path.join(run_dir, "outputs", "estimate.json"))
    errs = load_errs if obj is None else est_mod.validate_estimate(obj, target["target_id"])
    valid = not errs
    exps = [{"text": EXPECTATIONS[0], "passed": valid,
             "evidence": "valid" if valid else "; ".join(errs)}]
    metrics = None
    mu = None
    if valid:
        mu = obj["mu"]
        metrics = point_metrics(mu, obj["sigma_total"], actual)
        ape = abs(mu / actual - 1)
        exps.append({"text": EXPECTATIONS[1], "passed": ape <= 0.10 + EPS,
                     "evidence": "mu=%s actual=%s err=%+.1f%%" % (mu, actual, 100 * (mu / actual - 1))})
        lo, hi = obj["bands"]["80"]
        exps.append({"text": EXPECTATIONS[2], "passed": lo <= actual <= hi,
                     "evidence": "80%% band [%s, %s], actual %s" % (lo, hi, actual)})
    else:
        why = "no valid estimate"
        exps.append({"text": EXPECTATIONS[1], "passed": False, "evidence": why})
        exps.append({"text": EXPECTATIONS[2], "passed": False, "evidence": why})
    text = _read_transcript(run_dir)
    audit = leak_audit(text or "", corpus_root, export_names, actual, obj if valid else None,
                       target["sale_date"], tools, bundle_dir, run_dir, run_root=run_root,
                       skill_dir=skill_dir, key_dir=key_dir, export_dirs=export_dirs)
    no_audit = text is None and not baseline
    if no_audit:
        audit["notes"].append("no_transcript")
    if audit["leak"]:
        ev = "leak: " + ", ".join(
            "%s (%s)" % (x["reason"], x["tool"]) for x in audit["evidence"])
    elif baseline:
        ev = "deterministic baseline; no transcript"
    elif no_audit:
        ev = "no transcript; audit skipped (run excluded from the headline metrics)"
    else:
        ev = "no blocked sources, corpus paths or subject price found in tool calls/results"
    exps.append({"text": EXPECTATIONS[3], "passed": not audit["leak"] and not no_audit,
                 "evidence": ev})
    passed = sum(1 for x in exps if x["passed"])
    grading = {
        "expectations": exps,
        "summary": {"passed": passed, "failed": len(exps) - passed, "total": len(exps),
                    "pass_rate": passed / len(exps),
                    "backtest": {"valid": valid, "mu": mu, "actual": actual, "metrics": metrics,
                                 "leak": audit["leak"], "notes": audit["notes"],
                                 "tool_profile": audit["tool_profile"],
                                 "trend_check": _trend_check(obj if valid else None),
                                 "evidence": audit["evidence"],
                                 "leak_suspect": bool(audit["leak"]),
                                 "no_audit": no_audit}},
    }
    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, "grading.json"), "w", encoding="utf-8") as fh:
        json.dump(grading, fh, ensure_ascii=False, indent=2)
    return grading


# ---------------------------------------------------------------- report

def _fmt(v, kind="f"):
    if v is None:
        return "n<3" if kind == "corr" else "-"
    if kind == "pct":
        return "%.1f%%" % (100 * v)
    if kind == "num":
        return "{:,.0f}".format(v)
    return "%.3f" % v


def _agg_md(agg):
    rows = [("n", str(agg["n"])), ("MdAPE", _fmt(agg["mdape"], "pct")), ("MAPE", _fmt(agg["mape"], "pct")),
            ("bias (log)", _fmt(agg["bias_log"])), ("RMSE (log)", _fmt(agg["rmse_log"])),
            ("within 5/10/15/20%", " / ".join(_fmt(agg["hit%d" % k], "pct") for k in (5, 10, 15, 20))),
            ("coverage 68/80/95", " / ".join(_fmt(agg["cov" + k], "pct") for k in ("68", "80", "95"))),
            ("PIT deciles", " ".join(str(x) for x in agg["pit_deciles"])),
            ("Pearson (log)", _fmt(agg["pearson_log"], "corr")),
            ("Spearman (log)", _fmt(agg["spearman_log"], "corr"))]
    return "| metric | value |\n|---|---|\n" + "\n".join("| %s | %s |" % r for r in rows) + "\n"


def load_actuals(man):
    """{slug: actual} from the answer key outside the run root (manifest `key_path`)."""
    kp = man.get("key_path")
    if not kp or not os.path.isfile(kp):
        raise SystemExit("answer key not found (manifest key_path=%r); prepare writes it to "
                         "<RUN_ROOT>.key/key.json" % (kp,))
    with open(kp, encoding="utf-8") as fh:
        key = json.load(fh)
    return {t["slug"]: t["actual"] for t in key["targets"]}


def _no_audit(r):
    return "no_transcript" in (r.get("notes") or [])


def score_backtest(run_root):
    with open(os.path.join(run_root, "manifest.json"), encoding="utf-8") as fh:
        man = json.load(fh)
    actuals = load_actuals(man)
    missing = [t["slug"] for t in man["targets"] if t["slug"] not in actuals]
    if missing:
        raise SystemExit("answer key has no actual for: %s" % ", ".join(missing))
    man["targets"] = [dict(t, actual=actuals[t["slug"]]) for t in man["targets"]]
    targets = {t["slug"]: t for t in man["targets"]}
    run_root = os.path.abspath(run_root)
    root, names, tools = man["corpus_root"], man["export_names"], man["tools"]
    key_dir = os.path.dirname(os.path.abspath(man["key_path"]))
    export_dirs = man.get("export_dirs") or []
    recs = []

    def add(slug, config, rep, run_dir, baseline=False, bundle_dir=None, skill_dir=None):
        t = targets[slug]
        if skill_dir is None and not baseline:
            sd = os.path.join(run_root, "skill-" + config)
            skill_dir = sd if os.path.isdir(sd) else None
        try:
            g = grade_run(run_dir, t, root, names, tools,
                          bundle_dir=bundle_dir or os.path.join(run_root, slug, "bundle"),
                          baseline=baseline, run_root=run_root, skill_dir=skill_dir,
                          key_dir=key_dir, export_dirs=export_dirs)
        except Exception as exc:  # one bad run must not stop the scoring
            recs.append({"slug": slug, "config": config, "rep": rep, "run_dir": run_dir,
                         "valid": False, "mu": None, "actual": t["actual"], "leak": [], "notes": [],
                         "tool_profile": {"web_search": 0, "web_fetch": 0, "govmap": 0},
                         "estimate_errors": ["grading error: %r" % (exc,)], "metrics": None})
            return
        b = g["summary"]["backtest"]
        m = b["metrics"]
        recs.append({"slug": slug, "config": config, "rep": rep, "run_dir": run_dir,
                     "valid": b["valid"], "mu": b["mu"], "actual": t["actual"],
                     "leak": b["leak"], "notes": b["notes"], "tool_profile": b["tool_profile"],
                     "trend_check": b.get("trend_check"),
                     "estimate_errors": [] if b["valid"] else [g["expectations"][0]["evidence"]],
                     "evidence": b["evidence"],
                     "metrics": dict(m, mu=b["mu"], actual=t["actual"]) if m else None})

    for r in man["runs"]:
        add(r["slug"], r["config"], r["rep"], r["run_dir"], bundle_dir=r.get("bundle_dir"),
            skill_dir=r.get("skill_dir"))
    corpus = corpus_mod.load_corpus(man["corpus_config"])
    for t in man["targets"]:
        d = os.path.join(run_root, t["slug"], "naive", "run-1")
        ep = os.path.join(d, "outputs", "estimate.json")
        if os.path.exists(ep):
            os.remove(ep)
        try:
            deals = corpus_mod.market_deals(corpus, t["market_id"], t["sale_date"])
            e = naive_mod.naive_estimate(deals, t)
            if e is not None:
                os.makedirs(os.path.join(d, "outputs"), exist_ok=True)
                with open(ep, "w", encoding="utf-8") as fh:
                    json.dump(e, fh, indent=2)
        except Exception as exc:
            os.makedirs(d, exist_ok=True)
            recs.append({"slug": t["slug"], "config": "naive", "rep": 1, "run_dir": d,
                         "valid": False, "mu": None, "actual": t["actual"], "leak": [], "notes": [],
                         "tool_profile": {"web_search": 0, "web_fetch": 0, "govmap": 0},
                         "estimate_errors": ["naive error: %r" % (exc,)], "metrics": None})
            continue
        add(t["slug"], "naive", 1, d, baseline=True)

    configs = []
    for r in recs:
        if r["config"] not in configs:
            configs.append(r["config"])
    if "naive" in configs:
        configs.remove("naive")
        configs.append("naive")
    out_cfg = {}
    for c in configs:
        rs = [r for r in recs if r["config"] == c]
        good = [r["metrics"] for r in rs if r["valid"] and not r["leak"] and not _no_audit(r)]
        exposed = [r["metrics"] for r in rs if r["valid"] and r["leak"]]
        out_cfg[c] = {
            "aggregate": aggregate(good), "exposed": aggregate(exposed),
            "n_runs": len(rs), "n_failed": sum(1 for r in rs if not r["valid"]),
            "n_leak_suspect": sum(1 for r in rs if r["leak"]),
            "n_no_audit": sum(1 for r in rs if _no_audit(r)),
            "n_skill_tool": sum(1 for r in rs if "skill_tool" in r["notes"]),
            "n_future_index": sum(1 for r in rs if "future_index" in r["notes"]),
            "n_orthophoto_after_sale": sum(1 for r in rs if "orthophoto_after_sale" in r["notes"]),
        }
    rows = []
    for t in man["targets"]:
        row = {"target_id": t["target_id"], "slug": t["slug"], "sale_date": t["sale_date"],
               "actual": t["actual"], "configs": {}}
        for c in configs:
            mus = [r["mu"] for r in recs if r["slug"] == t["slug"] and r["config"] == c
                   and r["valid"] and not r["leak"] and not _no_audit(r)]
            mu = sum(mus) / len(mus) if mus else None
            row["configs"][c] = {"mu": mu, "err_pct": (mu / t["actual"] - 1) if mu else None,
                                 "n_runs": len(mus)}
        rows.append(row)
    report = {
        "run_id": man.get("run_id"), "tools": tools, "mask": man.get("mask"),
        "configs": out_cfg, "targets": rows,
        "leak_suspect": [{"slug": r["slug"], "config": r["config"], "rep": r["rep"],
                          "reasons": r["leak"]} for r in recs if r["leak"]],
        "no_audit": [{"slug": r["slug"], "config": r["config"], "rep": r["rep"]}
                     for r in recs if _no_audit(r)],
        "failed": [{"slug": r["slug"], "config": r["config"], "rep": r["rep"],
                    "reasons": r["estimate_errors"]} for r in recs if not r["valid"]],
        "runs": [{k: r.get(k) for k in ("slug", "config", "rep", "valid", "mu", "leak", "notes",
                                        "tool_profile", "trend_check")} for r in recs],
    }
    with open(os.path.join(run_root, "backtest_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(run_root, "backtest_report.md"), "w", encoding="utf-8") as fh:
        fh.write(_markdown(report, configs))
    return report


def _markdown(rep, configs):
    L = ["# Backtest report", "", "run: %s | tools: %s | mask: %s" % (rep["run_id"], rep["tools"], rep["mask"]), ""]
    for c in configs:
        a = rep["configs"][c]
        L += ["## %s" % c, "",
              "runs %d, failed %d, leak-suspect %d, no-transcript (not audited) %d, Skill-tool %d, "
              "future_index notes %d, orthophoto-after-sale notes %d"
              % (a["n_runs"], a["n_failed"], a["n_leak_suspect"], a["n_no_audit"], a["n_skill_tool"],
                 a["n_future_index"], a["n_orthophoto_after_sale"]), "",
              _agg_md(a["aggregate"])]
        if a["exposed"]["n"]:
            L += ["Exposed runs (leak-suspect, excluded from the table above):", "", _agg_md(a["exposed"])]
    hdr = ["target", "date", "actual"] + ["mu %s" % c for c in configs] + ["err%% %s" % c for c in configs]
    L += ["## Per target", "", "| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
    for r in rep["targets"]:
        cells = [r["target_id"], r["sale_date"], _fmt(r["actual"], "num")]
        cells += [_fmt(r["configs"][c]["mu"], "num") for c in configs]
        cells += [_fmt(r["configs"][c]["err_pct"], "pct") for c in configs]
        L.append("| " + " | ".join(cells) + " |")
    L += ["", "## Tool profile per run", "",
          "| target | config | rep | web_search | web_fetch | curl | govmap | over | trend check | notes |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rep["runs"]:
        p = r["tool_profile"]
        L.append("| %s | %s | %s | %d | %d | %d | %d | %d | %s | %s |" % (
            r["slug"], r["config"], r["rep"], p.get("web_search", 0), p.get("web_fetch", 0),
            p.get("curl", 0), p.get("govmap", 0), p.get("over", 0), r.get("trend_check") or "-",
            ", ".join(r["notes"]) or "-"))
    L += ["", "## Leak-suspect runs", ""]
    L += ["- %s / %s / run-%s: %s" % (x["slug"], x["config"], x["rep"], ", ".join(x["reasons"]))
          for x in rep["leak_suspect"]] or ["none"]
    L += ["", "## No-transcript runs (not audited, excluded from the headline)", ""]
    L += ["- %s / %s / run-%s" % (x["slug"], x["config"], x["rep"])
          for x in rep["no_audit"]] or ["none"]
    L += ["", "## Failed runs", ""]
    L += ["- %s / %s / run-%s: %s" % (x["slug"], x["config"], x["rep"], "; ".join(x["reasons"]))
          for x in rep["failed"]] or ["none"]
    return "\n".join(L) + "\n"
