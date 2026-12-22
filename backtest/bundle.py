"""Sealed per-target bundles: masked exports, context, pre-answers and the agent prompt.

CBS points in context.json are those published by the valuation date: a point's own
`published` date, else day 15 of period + `cbs_publication_lag_months`, else day 1 of the next
month (so, without a lag, periods strictly before D's month). Each point carries `published`.
"""
import copy
import json
import os
import shutil
import sqlite3

import backtest  # noqa: F401  (puts tests/ on sys.path)
from backtest import corpus as C, estimate as E, mask as M
from oracle import taxexport

_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompt_template.md")

TOOLS_FULL = """Tools: you have the same tools a real valuation run has. Allowed: web search, web fetch, the bundled GovMap tool scripts (`scripts/govmap/`), CBS (Central Bureau of Statistics) price indices, statutory and planning pages, construction-cost sources, and any other public source.
Treat the valuation date ({VALUATION_DATE}) as today: use only information dated on or before it (CBS index periods, exemption caps, benchmarks). Record the CBS index periods you used in `time_index.periods_used` and the year of the aerial photo (orthophoto) you read in `orthophoto_year`.
Deal client: the skill's `scripts/over/over_deals.py` (over.org.il Tax Authority mirror) is allowed: use `nearby-gushim` and `deals` as the skill says. This harness masks it to deals before the valuation date and hides the subject's sale (when `context.json` has `over_deals_local`, `deals` reads a masked local copy of the table in `{BUNDLE_DIR}/over/`; `nearby-gushim` still calls over.org.il for parcel locations). Call over.org.il only through that script (no curl, browser or MCP to it) and do not set or unset `OVER_*` environment variables.
BLOCKED sources of transaction prices: nadlan.gov.il, `scripts/nadlan/*`, the secapp.taxes.gov.il deal search, sold-price or deal-history pages on any site, and any page that shows the subject's sale. These would reveal the subject's price and neighbours' later deals.
If you see the subject's sale price anyway (for example in a search snippet): do not use it, set `exposure.saw_subject_price` to true with a note on where it appeared, and carry on."""

TOOLS_OFFLINE = """Tools: offline mode. Use no web search, no web fetch, and no GovMap or nadlan tools. Use only the bundle and your own knowledge."""


CBS_RULE = """CBS index: use the series in `{BUNDLE_DIR}/context.json` `cbs` (also as CSV files in `{BUNDLE_DIR}/cbs/`, one per series: 40010 = national; districts 60000 Jerusalem, 60100 North, 60200 Haifa, 60300 Center, 60400 Tel Aviv, 60500 South; the subject's district is `cbs_district_series` when given). They hold only the periods published by the valuation date. Do not fetch CBS data online (cbs.gov.il, api.cbs.gov.il): the live service shows periods published after the valuation date. Record the series and periods you used in `time_index`, and the Phase 5B local trend check result in `time_index.local_check` as {{"verdict": "agree|diverge|inconclusive|too_few_deals|not_run", "local_change": number or null, "cbs_district_change": number or null, "mode_used": "district|base|national|proxy|none"}}."""


def cbs_published(point, lag=None):
    if point.get("published"):
        return str(point["published"])[:10]
    y, m = int(point["period"][:4]), int(point["period"][5:7])
    add = lag if lag is not None else 1
    m += add
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return "%04d-%02d-%02d" % (y, m, 15 if lag is not None else 1)


def cbs_visible(corpus, vdate):
    cbs = corpus.get("cbs")
    if cbs is None:
        return None
    lag = corpus.get("cbs_lag")
    out = []
    for p in cbs:
        pub = cbs_published(p, lag)
        if pub <= vdate:
            q = dict(p)
            q["published"] = pub
            out.append(q)
    return out


GOVMAP_DEFAULT_PY = "~/.cache/israel-home-appraisal/govmap-venv/bin/python"

GOVMAP_GRANT = """GovMap: the bundled GovMap tool is already installed and its use is approved, so there is no install question to ask. Run it with `{GOVMAP_PY}` (for example `{GOVMAP_PY} <skill>/scripts/govmap/govmap_parcels.py ...`). For a Category A/B subject the skill's Phase 1 and 5A GovMap steps apply: read the subject's parcel card, its lot area, the dwelling count and the aerial cues, and get the registered lot areas of the recent comps you rely on. Interpret them per `references/govmap_reading.md`."""


def _bundle_has_cbs(bundle_dir):
    try:
        with open(os.path.join(bundle_dir, "context.json"), encoding="utf-8") as fh:
            return bool(json.load(fh).get("cbs"))
    except (OSError, ValueError):
        return False


def govmap_tool():
    py = os.environ.get("GOVMAP_PY") or os.path.expanduser(GOVMAP_DEFAULT_PY)
    ok = os.path.isfile(py)
    return {"installed": ok, "approved": ok, "python": py if ok else None}


def _tools_rules(tools, vdate, govmap=None):
    if tools == "full":
        txt = TOOLS_FULL.replace("{VALUATION_DATE}", vdate)
        if govmap and govmap.get("python"):
            txt += "\n" + GOVMAP_GRANT.replace("{GOVMAP_PY}", govmap["python"])
        return txt
    if tools == "offline":
        return TOOLS_OFFLINE
    raise ValueError("unknown tools mode %r (expected 'full' or 'offline')" % (tools,))


def render_prompt(bundle_dir, target, tools="full", skill_path=None, output_path=None):
    bundle_dir = os.path.abspath(bundle_dir)
    vdate = target["sale_date"]
    rules = _tools_rules(tools, vdate, govmap_tool() if tools == "full" else None)
    if _bundle_has_cbs(bundle_dir):
        rules += "\n" + CBS_RULE.replace("{BUNDLE_DIR}", bundle_dir).replace("{{", "{").replace("}}", "}")
    if output_path is None:
        output_path = os.path.join(bundle_dir, "estimate.json")
    skill_line = ("Use the skill at %s: read its SKILL.md first and follow it." % skill_path
                  if skill_path else "")
    ex = copy.deepcopy(E.EXAMPLE_ESTIMATE)
    ex["target_id"] = target["target_id"]
    ex["valuation_date"] = vdate
    example = json.dumps(ex, ensure_ascii=False, indent=2)
    with open(_TEMPLATE, encoding="utf-8") as fh:
        txt = fh.read()
    # protect the big blocks (they contain braces/tokens) from later replaces
    for k, v in (("{TOOLS_RULES}", rules), ("{ESTIMATE_EXAMPLE}", example)):
        txt = txt.replace(k, "\x00" + k[1:-1] + "\x00")
    for k, v in (("{BUNDLE_DIR}", bundle_dir), ("{SKILL_LINE}", skill_line),
                 ("{TARGET_ID}", target["target_id"]), ("{VALUATION_DATE}", vdate),
                 ("{OUTPUT_PATH}", output_path)):
        txt = txt.replace(k, v)
    txt = txt.replace("\x00TOOLS_RULES\x00", rules).replace("\x00ESTIMATE_EXAMPLE\x00", example)
    return txt


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)


def over_dbs(bundle_dir):
    """The bundle's masked over.org.il copies (base, delta), in reading order."""
    d = os.path.join(bundle_dir, "over")
    return [os.path.join(d, n) for n in ("base.sqlite", "delta.sqlite")
            if os.path.isfile(os.path.join(d, n))]


def write_over(corpus, target, out_dir, mode="past", shared_base=None):
    """Masked local copy of the over.org.il deal table for one target: deals strictly before
    its sale date. shared_base=(path, d_min): a copy of all deals before d_min (<= every
    target's date), hard-linked here so a run stores it once; this bundle then gets only the
    deals in [d_min, sale date) as delta.sqlite."""
    if not corpus.get("over_db"):
        return []
    if mode != "past":
        raise ValueError("an over.org.il deal table (corpus over_db) needs mask mode 'past'")
    od = _over_client()
    vdate = target["sale_date"]
    d = os.path.join(out_dir, "over")
    os.makedirs(d, exist_ok=True)
    base = os.path.join(d, "base.sqlite")
    if shared_base:
        src, d_min = shared_base
        if d_min > vdate:
            raise ValueError("shared over base %s is after target date %s" % (d_min, vdate))
        if os.path.exists(base):
            os.remove(base)
        try:
            os.link(src, base)
        except OSError:
            shutil.copyfile(src, base)
        od.write_masked(corpus["over_db"], os.path.join(d, "delta.sqlite"), d_min, vdate)
    else:
        od.write_masked(corpus["over_db"], base, None, vdate)
    for f in over_dbs(out_dir):
        con = sqlite3.connect("file:%s?mode=ro" % f, uri=True)
        last = con.execute("SELECT MAX(date) FROM deals").fetchone()[0]
        con.close()
        if last and last >= vdate:
            raise M.LeakError("over copy %s has deals dated %s >= %s" % (f, last, vdate))
    return over_dbs(out_dir)


def _over_client():
    from backtest import over_source
    return over_source.client()


def build_bundle(corpus, target, out_dir, mode="past", tools="full", skill_path=None,
                 output_path=None, write_prompt=True, over_base=None):
    """write_prompt=False (used by `prepare`) leaves no prompt.md in the bundle: the per-run
    prompts are authoritative. over_base: see write_over."""
    _tools_rules(tools, "")  # validate early
    out_dir = os.path.abspath(out_dir)
    os.makedirs(os.path.join(out_dir, "exports"), exist_ok=True)
    market = C.get_market(corpus, target["market_id"])
    vdate = target["sale_date"]
    masked = M.mask_rows(corpus["rows"], target, mode)
    M.assert_no_leak(masked, target, mode)
    scope_gushim = [int(g) for g in market["scope"]]
    proxies = [int(g) for g in market["proxies"]]
    for g in scope_gushim + [p for p in proxies if p not in scope_gushim]:
        rows = [r for r in masked if r["gush"] == g]
        with open(os.path.join(out_dir, "exports", "%d.xls" % g), "w", encoding="utf-8",
                  newline="") as fh:
            fh.write(taxexport.render(rows, g, g))

    gp = (target["gush"], target["parcel"])
    geo = corpus["geometry"].get(gp) or {}
    natures = target.get("natures") or []
    year = int(vdate[:4])
    cbs = cbs_visible(corpus, vdate)
    context = {
        "valuation_date": vdate,
        "subject": {
            "gush": target["gush"], "parcel": target["parcel"],
            "sub_parcel": target.get("sub_parcel", 0),
            "address": corpus["addresses"].get(gp),
            "asset_nature": " + ".join(natures),
            "built_area_sqm": target.get("built_area_sqm"),
            "rooms": target.get("rooms"), "year_built": target.get("year_built"),
            "lot_sqm": geo.get("lot_sqm"), "dwellings": geo.get("dwellings"),
        },
        "scope": market["scope"],
        "proxies": proxies,
        "caps": {str(y): v for y, v in sorted(corpus["caps"].items()) if y <= year},
        "cbs": cbs,
        "cbs_district_series": market.get("cbs_district"),
        "geometry": [{"gush": g, "parcel": p, "lot_sqm": v["lot_sqm"], "dwellings": v["dwellings"]}
                     for (g, p), v in sorted(corpus["geometry"].items()) if g in scope_gushim],
        "mask_mode": mode,
    }
    if write_over(corpus, target, out_dir, mode, over_base):
        context["over_deals_local"] = True
    _write_json(os.path.join(out_dir, "context.json"), context)
    if cbs:
        os.makedirs(os.path.join(out_dir, "cbs"), exist_ok=True)
        series = {}
        for p in cbs:
            series.setdefault(str(p.get("series") or "cbs"), []).append(p)
        for name, pts in series.items():
            with open(os.path.join(out_dir, "cbs", "%s.csv" % name), "w", encoding="utf-8",
                      newline="") as fh:
                fh.write("period,value,published\n")
                for p in sorted(pts, key=lambda x: x["period"]):
                    fh.write("%s,%s,%s\n" % (p["period"], p["value"], p["published"]))
    _write_json(os.path.join(out_dir, "answers.json"), {
        "role": "buyer", "asking_price": None, "renovations": "none known", "capex": [],
        "gush_scope_confirmed": True, "proxies_role": "trend_proxy",
        "dwelling_count_source": "context.geometry or registry part_sold",
        "tools": tools, "skip_phase8": True,
        "govmap_tool": govmap_tool()})
    if write_prompt:
        with open(os.path.join(out_dir, "prompt.md"), "w", encoding="utf-8") as fh:
            fh.write(render_prompt(out_dir, target, tools, skill_path, output_path))
    return out_dir
