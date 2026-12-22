#!/usr/bin/env python3
"""Tax Authority deals and neighbouring gushim from the public over.org.il API ("גרסאות לעם").

over.org.il mirrors the Tax Authority real-estate deal database (about 3.8 million rows since
1998; it stops in mid-September 2026, when the Tax Authority site added a login) and links each
parcel to a point, settlement and address. This is the live `fetch_tax_deals` adapter of
SKILL.md (references/adapters_and_schema.md §1.2): rows come back in that canonical shape, so
Phase 4 cleaning runs on them unchanged.

Subcommands (standard library only; network access to https://www.over.org.il):

  nearby-gushim --gush G --parcel P [--radius-km 3] [--step-km 1] [--out gushim.json]
      Gushim around the subject parcel: samples parcel points on a grid within the radius and
      returns each gush with its settlement(s), parcel count and distance from the subject.
  deals --gush G [--gush G2 ...] | --gushim-file gushim.json  [--nature N ...]
        [--date-from YYYY-MM-DD] [--date-to YYYY-MM-DD] [--out deals.csv]
      All deal rows of those gushim (one query per gush and nature, paged), in the canonical
      fetch_tax_deals row shape (CSV, or JSON when --out ends with .json).
  natures
      The deal natures (מהות) with counts, to pick the exact names for --nature.
  parcel --gush G --parcel P
      Deal rows of one parcel.

Environment: OVER_API_KEY (Bearer key from the over.org.il team: higher quota than anonymous
use, which the server throttles with HTTP 429), OVER_MIN_INTERVAL (seconds between requests,
default 1.0), OVER_CACHE_DIR (cache raw responses on disk; for bulk jobs).
Backtests: when OVER_DEALS_CUTOFF=YYYY-MM-DD is set, every query ends the day before it and
rows on or after it are dropped; OVER_DEALS_EXCLUDE="G-P-S@YYYY-MM-DD,..." drops those deals.
Exit 0 = ok, 1 = no data, 2 = usage or network error.
"""
import argparse
import csv
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("OVER_API_BASE", "https://www.over.org.il")
UA = "israel-home-appraisal-skill/1.0"
PAGE = 200
DATA_END_NOTE = ("over.org.il deal data ends in mid-September 2026; for a later valuation date "
                 "move the latest comps forward with the time index (SKILL.md Phase 6).")
FIELDS = ["source_file", "source_role", "gush_raw", "gush", "parcel", "sub_parcel", "sale_date",
          "declared_consideration", "sale_value", "asset_nature", "part_sold",
          "settlement_label_raw", "year_built", "built_area_sqm", "rooms"]
HOUSE_NATURES = ["קוטג' חד משפחתי", "קוטג' דו משפחתי", "קוטג' טורי", "בית בודד"]


MIN_INTERVAL = float(os.environ.get("OVER_MIN_INTERVAL", "1.0"))  # seconds between requests
_last_call = [0.0]


def _throttle():
    wait = _last_call[0] + MIN_INTERVAL - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_call[0] = time.monotonic()


def _cache_path(url):
    """OVER_CACHE_DIR: keep raw responses on disk so an interrupted bulk job resumes."""
    d = os.environ.get("OVER_CACHE_DIR")
    if not d:
        return None
    import hashlib
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, hashlib.sha256(url.encode("utf-8")).hexdigest() + ".json")


def _get(path, params, fetch=None, retries=6):
    """GET with a polite pace (one request per OVER_MIN_INTERVAL seconds) and backoff on
    429/5xx (Retry-After when the server sends it, else 5, 10, 20, 40, 60 s)."""
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
    url = "%s%s?%s" % (BASE, path, q)
    if fetch is not None:
        return fetch(url)
    cache = _cache_path(url)
    if cache and os.path.exists(cache):
        with open(cache, encoding="utf-8") as fh:
            return json.load(fh)
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if os.environ.get("OVER_API_KEY"):
        headers["Authorization"] = "Bearer " + os.environ["OVER_API_KEY"]
    last = None
    for i in range(retries):
        _throttle()
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode("utf-8"))
            if cache:
                tmp = cache + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, ensure_ascii=False)
                os.replace(tmp, cache)
            return data
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 502, 503, 504) and i < retries - 1:
                ra = e.headers.get("Retry-After") if e.headers else None
                try:
                    delay = float(ra)
                except (TypeError, ValueError):
                    delay = min(60, 5 * 2 ** i)
                print("over.org.il: HTTP %d, retrying in %ds" % (e.code, delay), file=sys.stderr)
                time.sleep(delay)
                continue
            raise
        except urllib.error.URLError as e:
            last = e
            time.sleep(min(60, 5 * 2 ** i))
    raise last


def mask():
    cutoff = os.environ.get("OVER_DEALS_CUTOFF") or None
    excl = {x.strip() for x in os.environ.get("OVER_DEALS_EXCLUDE", "").split(",") if x.strip()}
    return cutoff, excl


def _day_before(d):
    import datetime
    return (datetime.date.fromisoformat(d) - datetime.timedelta(days=1)).isoformat()


def _to_int(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def row_of(d, role="primary"):
    """One over.org.il deal -> the canonical fetch_tax_deals row."""
    g, p = _to_int(d.get("gush")), _to_int(d.get("helka"))
    s = _to_int(d.get("sub_parcel"))
    return {
        "source_file": "over.org.il", "source_role": role,
        "gush_raw": str(d.get("gush", "")), "gush": g, "parcel": p, "sub_parcel": s,
        "sale_date": str(d.get("date", ""))[:10],
        "declared_consideration": _to_int(d.get("declared_amount")),
        "sale_value": _to_int(d.get("amount")),
        "asset_nature": d.get("nature") or "",
        "part_sold": float(d.get("portion_fraction") if d.get("portion_fraction") is not None
                           else d.get("portion") or 0),
        "settlement_label_raw": (d.get("settlement") or "").strip("*"),
        "year_built": _to_int(d.get("year_built")),
        "built_area_sqm": _to_int(d.get("area_sqm")),
        "rooms": float(d.get("rooms") or 0),
    }


def _keep(row, cutoff, excl):
    if cutoff and row["sale_date"] >= cutoff:
        return False
    key = "%d-%d-%d@%s" % (row["gush"], row["parcel"], row["sub_parcel"], row["sale_date"])
    return key not in excl


def fetch_deals(gushim, natures=None, date_from=None, date_to=None, role="primary", fetch=None,
                pause=0.2):
    cutoff, excl = mask()
    if cutoff:
        last = _day_before(cutoff)
        date_to = min(date_to, last) if date_to else last
    rows = []
    for g in gushim:
        for n in (natures or [None]):
            off = 0
            while True:
                res = _get("/api/deals/search", {"gush": g, "nature": n, "date_from": date_from,
                                                  "date_to": date_to, "limit": PAGE, "offset": off,
                                                  "sort": "date_desc"}, fetch)
                data = res.get("data") or []
                rows += [r for r in (row_of(d, role) for d in data) if _keep(r, cutoff, excl)]
                off += len(data)
                if len(data) < PAGE or off >= int(res.get("total") or 0):
                    break
                time.sleep(pause)
            time.sleep(pause)
    return rows


def parcel_point(gush, parcel, fetch=None):
    res = _get("/api/nadlan/lookup", {"gush": gush, "helka": parcel, "fields": "identity,point"}, fetch)
    for d in res.get("data") or []:
        pt = (d.get("identity") or {}).get("point") or d.get("point")
        if pt and pt.get("lat") is not None:
            return float(pt["lat"]), float(pt["lon"])
    return None


def _dist_km(a, b):
    dy = (a[0] - b[0]) * 111.2
    dx = (a[1] - b[1]) * 111.2 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy)


def nearby_gushim(gush, parcel, radius_km=3.0, step_km=1.0, fetch=None, pause=0.2):
    """Grid of points within radius_km around the subject; each point returns its nearest
    parcels (identity only: no deal amounts); union by gush."""
    origin = parcel_point(gush, parcel, fetch)
    if origin is None:
        return None, []
    lat0, lon0 = origin
    dlat = step_km / 111.2
    dlon = step_km / (111.2 * math.cos(math.radians(lat0)))
    k = int(radius_km // step_km)
    pts = [(lat0 + i * dlat, lon0 + j * dlon) for i in range(-k, k + 1) for j in range(-k, k + 1)
           if math.hypot(i, j) * step_km <= radius_km + 1e-9]
    found = {}
    for lat, lon in pts:
        res = _get("/api/nadlan/lookup", {"lat": round(lat, 6), "lon": round(lon, 6),
                                           "radius_m": min(2000, int(step_km * 1000)),
                                           "limit": 200, "fields": "identity,point"}, fetch)
        for d in res.get("data") or []:
            idt = d.get("identity") or {}
            g = idt.get("gush")
            if g is None:
                continue
            pt = idt.get("point") or {}
            dist = _dist_km(origin, (pt["lat"], pt["lon"])) if pt.get("lat") is not None else None
            e = found.setdefault(int(g), {"gush": int(g), "settlements": set(), "parcels": set(),
                                          "min_km": None})
            name = (idt.get("settlement") or {}).get("name")
            if name:
                e["settlements"].add(name)
            if idt.get("helka") is not None:
                e["parcels"].add(int(idt["helka"]))
            if dist is not None and (e["min_km"] is None or dist < e["min_km"]):
                e["min_km"] = dist
        time.sleep(pause)
    out = [{"gush": e["gush"], "settlements": sorted(e["settlements"]),
            "parcels_seen": len(e["parcels"]),
            "min_km": None if e["min_km"] is None else round(e["min_km"], 2),
            "is_subject_gush": e["gush"] == int(gush)}
           for e in found.values()]
    out.sort(key=lambda x: (x["min_km"] is None, x["min_km"] or 0, x["gush"]))
    return {"lat": lat0, "lon": lon0}, out


def write_rows(rows, path):
    if path.endswith(".json"):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=1)
        return
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def _gushim_from_file(path):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    items = d.get("gushim", d) if isinstance(d, dict) else d
    return [int(x["gush"] if isinstance(x, dict) else x) for x in items]


def main(argv=None, fetch=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("nearby-gushim")
    n.add_argument("--gush", type=int, required=True)
    n.add_argument("--parcel", type=int, required=True)
    n.add_argument("--radius-km", type=float, default=3.0)
    n.add_argument("--step-km", type=float, default=1.0)
    n.add_argument("--out")
    d = sub.add_parser("deals")
    d.add_argument("--gush", type=int, action="append")
    d.add_argument("--gushim-file")
    d.add_argument("--nature", action="append", help="exact מהות name; repeat; 'houses' = all house natures")
    d.add_argument("--date-from")
    d.add_argument("--date-to")
    d.add_argument("--role", default="primary", choices=["primary", "trend_proxy"])
    d.add_argument("--out")
    sub.add_parser("natures")
    p = sub.add_parser("parcel")
    p.add_argument("--gush", type=int, required=True)
    p.add_argument("--parcel", type=int, required=True)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        if a.cmd == "natures":
            print(json.dumps(_get("/api/deals/natures", {}, fetch).get("data"), ensure_ascii=False, indent=1))
            return 0
        if a.cmd == "nearby-gushim":
            origin, gl = nearby_gushim(a.gush, a.parcel, a.radius_km, a.step_km, fetch)
            if origin is None:
                print("parcel %d/%d not found" % (a.gush, a.parcel), file=sys.stderr)
                return 1
            out = {"subject": {"gush": a.gush, "parcel": a.parcel, **origin},
                   "radius_km": a.radius_km, "gushim": gl}
            txt = json.dumps(out, ensure_ascii=False, indent=1)
            if a.out:
                with open(a.out, "w", encoding="utf-8") as fh:
                    fh.write(txt + "\n")
                print("%d gushim within %.1f km -> %s" % (len(gl), a.radius_km, a.out))
            else:
                print(txt)
            return 0 if gl else 1
        if a.cmd == "parcel":
            cutoff, excl = mask()
            res = _get("/api/deals/parcel/%d/%d" % (a.gush, a.parcel), {"limit": PAGE}, fetch)
            rows = [r for r in (row_of(x) for x in res.get("data") or []) if _keep(r, cutoff, excl)]
            print(json.dumps(rows, ensure_ascii=False, indent=1))
            return 0 if rows else 1
        gushim = list(a.gush or []) + (_gushim_from_file(a.gushim_file) if a.gushim_file else [])
        if not gushim:
            print("give --gush or --gushim-file", file=sys.stderr)
            return 2
        natures = None
        if a.nature:
            natures = []
            for x in a.nature:
                natures += HOUSE_NATURES if x == "houses" else [x]
        rows = fetch_deals(gushim, natures, a.date_from, a.date_to, a.role, fetch)
        if a.out:
            write_rows(rows, a.out)
            last = max((r["sale_date"] for r in rows), default=None)
            print("%d rows from %d gushim (latest %s) -> %s" % (len(rows), len(gushim), last, a.out))
            print(DATA_END_NOTE)
        else:
            print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0 if rows else 1
    except (urllib.error.URLError, OSError, ValueError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
