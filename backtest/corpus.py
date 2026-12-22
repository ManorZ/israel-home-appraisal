"""Corpus loader for the leave-future-out price backtest (stdlib only).

Config JSON (paths resolve relative to the config's directory, the corpus ``root``):

    {"exports": ["exports/*.xls"],
     "markets": [{"id": "mA", "settlement": "...", "expected_label": "...",
                  "scope": {"<gush>": "all" | [[lo, hi], ...]}, "proxies": [gush, ...]}],
     "caps": {"2024": 5000000},
     "cbs": [{"period": "2026-01", "value": 123.4, "series": "60300"}] | null,
     "cbs_publication_lag_months": 3 | null,   # period P counts as published on day 15 of P+lag;
                                               # without it: published on day 1 of P+1 (a point's own
                                               # "published": "YYYY-MM-DD" wins over both)
     "geometry": [{"gush": 1, "parcel": 2, "lot_sqm": 500, "dwellings": 1}],
     "target_natures": ["..."],
     "addresses": [{"gush": 1, "parcel": 2, "address": "..."}]}
"""
import glob
import json
import os

import backtest  # noqa: F401  (puts tests/ on sys.path)
from oracle import forensics, taxexport

DEFAULT_TARGET_NATURES = ["קוטג' חד משפחתי", "קוטג' דו משפחתי", "בית בודד"]


def _scope_map(scope):
    """Normalise a market scope into forensics' {gush: "all" | [(lo, hi), ...]}."""
    return {int(k): ("all" if v == "all" else [tuple(x) for x in v]) for k, v in scope.items()}


def load_corpus(path):
    path = os.path.abspath(path)
    root = os.path.dirname(path)
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    files = []
    for pat in cfg.get("exports", []):
        files.extend(sorted(glob.glob(os.path.join(root, pat))))
    rows = []
    for f in sorted(set(files)):
        for i, r in enumerate(taxexport.parse_file(f)):
            r["row_id"] = "%s#%d" % (os.path.basename(f), i)
            rows.append(r)
    markets = []
    for m in cfg["markets"]:
        markets.append({
            "id": m["id"], "settlement": m.get("settlement", ""),
            "expected_label": m.get("expected_label", ""),
            "scope": m["scope"], "proxies": list(m.get("proxies", [])),
            "cbs_district": m.get("cbs_district"),
        })
    cbs = cfg.get("cbs")
    over_db = cfg.get("over_db")
    if over_db and not os.path.isabs(over_db):
        over_db = os.path.join(root, over_db)
    return {
        "over_db": os.path.abspath(over_db) if over_db else None,
        "root": root,
        "config_path": path,
        "export_files": sorted(set(os.path.abspath(f) for f in files)),
        "markets": markets,
        "rows": rows,
        "caps": {int(y): float(v) for y, v in cfg.get("caps", {}).items()},
        "cbs": [dict(p) for p in cbs] if cbs else None,
        "cbs_lag": cfg.get("cbs_publication_lag_months"),
        "geometry": {(int(g["gush"]), int(g["parcel"])):
                     {"lot_sqm": g["lot_sqm"], "dwellings": g.get("dwellings")}
                     for g in cfg.get("geometry", [])},
        "target_natures": list(cfg.get("target_natures") or DEFAULT_TARGET_NATURES),
        "addresses": {(int(a["gush"]), int(a["parcel"])): a["address"]
                      for a in cfg.get("addresses", [])},
    }


def get_market(corpus, market_id):
    for m in corpus["markets"]:
        if m["id"] == market_id:
            return m
    raise KeyError("unknown market %r" % market_id)


def market_deals(corpus, market_id, valuation_date):
    """Run oracle Phase 4 on one market's scope; return the grouped deals."""
    m = get_market(corpus, market_id)
    geometry = {k: {"lot": v["lot_sqm"]} for k, v in corpus["geometry"].items()} or None
    result = forensics.run_phase4(
        corpus["rows"], scope=_scope_map(m["scope"]), caps=corpus["caps"],
        valuation_date=valuation_date, expected_label=m["expected_label"],
        geometry=geometry)
    return result["deals"]
