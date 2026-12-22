"""Build a backtest corpus from the public over.org.il deal mirror (stdlib only).

Samples recent house sales across Israel (at most one per settlement), and for each one makes a
market: the gushim of the subject's settlement within `radius_km` are its scope (price comps),
other settlements' gushim nearby are its trend proxies. Their deal rows are fetched from
over.org.il and written as Tax Authority-format exports, so the usual loader, Phase 4 forensics,
target selection, masking and scoring run unchanged. Real data: write the corpus outside the
repo.
"""
import importlib.util
import json
import os
import random
import re

import backtest  # noqa: F401
from oracle import taxexport

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CLIENT = os.path.join(_REPO, "scripts", "over", "over_deals.py")

DISTRICT = {"ירושלים": "60000", "הצפון": "60100", "צפון": "60100", "חיפה": "60200",
            "המרכז": "60300", "מרכז": "60300", "תל אביב": "60400", "הדרום": "60500",
            "דרום": "60500"}
HOUSES = ["קוטג' חד משפחתי", "קוטג' דו משפחתי", "בית בודד"]


def client():
    spec = importlib.util.spec_from_file_location("over_deals", _CLIENT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _norm(name):
    return re.sub(r"[\s*\"'׳״-]", "", name or "")


def candidates(od, since, until=None, natures=HOUSES, fetch=None, pause=0.2):
    """Clean single-row whole-unit house sales in [since, until]."""
    rows = []
    for n in natures:
        off = 0
        while True:
            res = od._get("/api/deals/search", {"nature": n, "date_from": since, "date_to": until,
                                                 "limit": od.PAGE, "offset": off}, fetch)
            data = res.get("data") or []
            rows += data
            off += len(data)
            if len(data) < od.PAGE or off >= int(res.get("total") or 0):
                break
            od.time.sleep(pause)
    keyc = {}
    for d in rows:
        k = (d.get("gush"), d.get("helka"), d.get("sub_parcel"), d.get("date"))
        keyc[k] = keyc.get(k, 0) + 1
    out = []
    for d in rows:
        k = (d.get("gush"), d.get("helka"), d.get("sub_parcel"), d.get("date"))
        try:
            ok = (keyc[k] == 1 and float(d.get("portion_fraction") or 0) == 1.0
                  and int(d.get("amount") or 0) == int(d.get("declared_amount") or -1)
                  and int(d.get("amount") or 0) >= 800_000
                  and int(d.get("area_sqm") or 0) >= 60 and int(d.get("year_built") or 0) > 1900
                  and _norm(d.get("settlement")))
        except (TypeError, ValueError):
            ok = False
        if ok:
            out.append(d)
    return out


def subject_identity(od, gush, parcel, fetch=None):
    res = od._get("/api/nadlan/lookup", {"gush": gush, "helka": parcel, "fields": "identity,point"}, fetch)
    for d in res.get("data") or []:
        idt = d.get("identity") or {}
        return {"settlement": (idt.get("settlement") or {}).get("name"),
                "region": (idt.get("region") or {}).get("region"),
                "point": idt.get("point")}
    return None


def build_market(od, cand, radius_km=1.5, step_km=0.75, max_proxies=6, years=12, fetch=None):
    g, p = int(cand["gush"]), int(cand["helka"])
    ident = subject_identity(od, g, p, fetch)
    if not ident or not ident.get("settlement"):
        return None, "no parcel identity"
    district = DISTRICT.get((ident.get("region") or "").strip())
    if district is None:
        return None, "no CBS district for region %r" % ident.get("region")
    _, near = od.nearby_gushim(g, p, radius_km, step_km, fetch)
    home = _norm(ident["settlement"])
    scope, proxies = [], []
    for x in near:
        sets = {_norm(s) for s in x["settlements"]}
        if x["gush"] == g or (sets and sets == {home}):
            scope.append(x["gush"])
        elif sets and home not in sets:
            proxies.append(x["gush"])
    if g not in scope:
        scope.insert(0, g)
    proxies = proxies[:max_proxies]
    y0 = int(cand["date"][:4]) - years
    rows = od.fetch_deals(scope, None, "%d-01-01" % y0, None, "primary", fetch)
    prow = od.fetch_deals(proxies, HOUSES, "%d-01-01" % y0, None, "trend_proxy", fetch) if proxies else []
    market = {"id": "m%d-%d" % (g, p), "settlement": ident["settlement"],
              "expected_label": (cand.get("settlement") or "").strip("*"),
              "scope": {str(x): "all" for x in scope}, "proxies": proxies,
              "cbs_district": district, "region": ident.get("region")}
    return {"market": market, "rows": rows + prow}, None


def write_exports(rows, out_dir):
    os.makedirs(os.path.join(out_dir, "exports"), exist_ok=True)
    by = {}
    seen = set()
    for r in rows:
        k = (r["gush"], r["parcel"], r["sub_parcel"], r["sale_date"], r["asset_nature"], r["part_sold"],
             r["sale_value"], r["declared_consideration"])
        if k in seen:
            continue
        seen.add(k)
        by.setdefault(r["gush"], []).append(r)
    for g, rs in by.items():
        rs.sort(key=lambda r: (r["sale_date"], r["parcel"], r["sub_parcel"]))
        with open(os.path.join(out_dir, "exports", "%d.xls" % g), "w", encoding="utf-8", newline="") as fh:
            fh.write(taxexport.render(rs, g, g))
    return len(seen), len(by)


def build_over_corpus(out_dir, since, until=None, n_markets=30, seed=0, base_corpus=None,
                      radius_km=1.5, max_proxies=6, fetch=None, log=print):
    od = client()
    cands = candidates(od, since, until, fetch=fetch)
    rnd = random.Random(seed)
    rnd.shuffle(cands)
    markets, rows, used, skipped = [], [], set(), []
    gushim_taken = set()
    for c in cands:
        if len(markets) >= n_markets:
            break
        s = _norm(c.get("settlement"))
        if s in used or int(c["gush"]) in gushim_taken:
            continue
        mk, why = build_market(od, c, radius_km, max_proxies=max_proxies, fetch=fetch)
        if mk is None:
            skipped.append({"gush": c["gush"], "helka": c["helka"], "why": why})
            continue
        used.add(s)
        gushim_taken |= {int(x) for x in mk["market"]["scope"]}
        markets.append(mk["market"])
        rows += mk["rows"]
        log("market %d/%d: %s (%d scope gushim, %d proxies, %d rows)" % (
            len(markets), n_markets, mk["market"]["settlement"], len(mk["market"]["scope"]),
            len(mk["market"]["proxies"]), len(mk["rows"])))
    n_rows, n_files = write_exports(rows, out_dir)
    base = {}
    if base_corpus:
        with open(base_corpus, encoding="utf-8") as fh:
            base = json.load(fh)
    cfg = {"exports": ["exports/*.xls"], "markets": markets, "caps": base.get("caps", {}),
           "cbs": base.get("cbs"), "cbs_publication_lag_months": base.get("cbs_publication_lag_months"),
           "geometry": [], "target_natures": HOUSES, "addresses": [],
           "source": {"kind": "over.org.il", "since": since, "until": until, "seed": seed,
                      "radius_km": radius_km, "candidates": len(cands), "skipped": skipped}}
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "corpus.json"), "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=1)
    log("corpus: %d markets, %d rows in %d exports -> %s" % (len(markets), n_rows, n_files,
                                                           os.path.join(out_dir, "corpus.json")))
    return os.path.join(out_dir, "corpus.json")
