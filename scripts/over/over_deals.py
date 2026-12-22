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
  import --db deals.sqlite FILE.csv [FILE.csv ...]
      Load over.org.il SQL-screen exports (/data, "ייצוא מלא מהשרת") into a local SQLite copy.
      With OVER_LOCAL_DB=deals.sqlite, `deals`, `parcel` and `natures` read that copy instead of
      the API (no rate limits; same mask). `nearby-gushim` always uses the API (parcel
      locations only, never deal amounts).

Environment: OVER_LOCAL_DB (local SQLite copy, see `import`), OVER_API_KEY (Bearer key from the over.org.il team: higher quota than anonymous
use, which the server throttles with HTTP 429), OVER_MIN_INTERVAL (seconds between requests,
default 1.0), OVER_CACHE_DIR (cache raw responses on disk; for bulk jobs).
Backtests: when OVER_DEALS_CUTOFF=YYYY-MM-DD is set, every query ends the day before it and
rows on or after it are dropped; OVER_DEALS_EXCLUDE="G-P-S@YYYY-MM-DD,..." drops those deals.
Exit 0 = ok, 1 = no data, 2 = usage or network error.
"""
import argparse
import csv
import hashlib
import json
import math
import os
import sqlite3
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


LOCAL_COLS = ["gush", "helka", "sub_parcel", "date", "amount", "declared_amount", "nature",
              "portion_fraction", "year_built", "area_sqm", "rooms", "settlement", "settlement_code",
              "row_hash"]
SCHEMA = ("CREATE TABLE IF NOT EXISTS deals (gush INTEGER, helka INTEGER, sub_parcel INTEGER, "
          "date TEXT, amount INTEGER, declared_amount INTEGER, nature TEXT, portion_fraction REAL, "
          "year_built INTEGER, area_sqm INTEGER, rooms REAL, settlement TEXT, settlement_code TEXT, "
          "row_hash TEXT PRIMARY KEY)")
INDEXES = ["CREATE INDEX IF NOT EXISTS deals_gush ON deals (gush, date)",
           "CREATE INDEX IF NOT EXISTS deals_nature ON deals (nature, date)"]


def local_db():
    """OVER_LOCAL_DB: one SQLite copy, or several joined with os.pathsep (read as one table)."""
    v = os.environ.get("OVER_LOCAL_DB") or ""
    return [x for x in v.split(os.pathsep) if x] or None


def write_masked(src, dst, date_from=None, before=None):
    """Copy the deals of `src` with date_from <= date < before into a new file `dst` (lean:
    one gush index). Backtests give agents such copies, never the full table. Returns the
    row count and the latest date copied."""
    if os.path.exists(dst):
        os.remove(dst)
    con = sqlite3.connect(dst)
    con.execute(SCHEMA.replace(" PRIMARY KEY", ""))
    con.execute("ATTACH DATABASE ? AS src", (os.path.abspath(src),))
    where, args = [], []
    if date_from:
        where.append("date >= ?")
        args.append(date_from)
    if before:
        where.append("date < ?")
        args.append(before)
    con.execute("INSERT INTO deals SELECT %s FROM src.deals%s" % (
        ",".join(LOCAL_COLS), " WHERE " + " AND ".join(where) if where else ""), args)
    con.commit()
    con.execute("DETACH DATABASE src")
    con.execute(INDEXES[0])
    n, last = con.execute("SELECT COUNT(*), MAX(date) FROM deals").fetchone()
    con.commit()
    con.close()
    return n, last


def _iso_date(x):
    """dd/mm/yyyy (SQL-screen export) or yyyy-mm-dd -> yyyy-mm-dd."""
    x = (x or "").strip()
    if len(x) >= 10 and x[2] == "/" and x[5] == "/":
        return "%s-%s-%s" % (x[6:10], x[3:5], x[:2])
    return x[:10]


def _num(x, cast=float):
    try:
        return cast(float(x))
    except (TypeError, ValueError):
        return cast(0)


def import_exports(paths, db):
    """Load SQL-screen CSV exports into `db` (rows deduplicated by row_hash). Returns
    {file: rows read} and the table's total row count."""
    con = sqlite3.connect(db)
    con.execute(SCHEMA)
    seen = {}
    for path in paths:
        n = 0
        batch = []
        with open(path, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                key = r.get("row_hash") or hashlib.sha256(
                    "|".join(str(r.get(k, "")) for k in sorted(r)).encode("utf-8")).hexdigest()
                batch.append((_num(r.get("gush"), int), _num(r.get("chelka"), int),
                              _num(r.get("sub_chelka"), int), _iso_date(r.get("deal_date")),
                              _num(r.get("deal_amount"), int), _num(r.get("declared_amount"), int),
                              (r.get("deal_nature") or "").strip(), _num(r.get("portion")),
                              _num(r.get("year_built"), int), _num(r.get("asset_area"), int),
                              _num(r.get("room_num")), (r.get("settlement") or "").strip(),
                              (r.get("settlement_code") or "").strip(), key))
                n += 1
        con.executemany("INSERT OR IGNORE INTO deals VALUES (%s)" % ",".join("?" * len(LOCAL_COLS)),
                        batch)
        seen[path] = n
    for ix in INDEXES:
        con.execute(ix)
    con.commit()
    total = con.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
    con.close()
    return seen, total


def _connect_ro(db):
    if not os.path.exists(db):
        raise OSError("OVER_LOCAL_DB not found: %s" % db)
    return sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(os.path.abspath(db)), uri=True)


def search(gush=None, nature=None, date_from=None, date_to=None, helka=None, fetch=None,
           pause=0.2):
    """Deal rows in the API's shape (gush, helka, sub_parcel, date, amount, declared_amount,
    nature, portion_fraction, ...), from OVER_LOCAL_DB when set, else the API (paged)."""
    dbs = local_db()
    if dbs and fetch is None:
        where, args = [], []
        for col, op, v in (("gush", "=", gush), ("helka", "=", helka), ("nature", "=", nature),
                           ("date", ">=", date_from), ("date", "<=", date_to)):
            if v is not None:
                where.append("%s %s ?" % (col, op))
                args.append(v)
        sql = "SELECT %s FROM deals%s" % (",".join(LOCAL_COLS),
                                          " WHERE " + " AND ".join(where) if where else "")
        out = []
        for db in dbs:
            con = _connect_ro(db)
            try:
                out += [dict(zip(LOCAL_COLS, r)) for r in con.execute(sql, args)]
            finally:
                con.close()
        out.sort(key=lambda d: (d["gush"], d["helka"], d["sub_parcel"], d["row_hash"] or ""))
        out.sort(key=lambda d: d["date"] or "", reverse=True)  # newest first, stable
        return out
    if helka is not None and gush is not None:
        res = _get("/api/deals/parcel/%d/%d" % (gush, helka), {"limit": PAGE}, fetch)
        return res.get("data") or []
    out, off = [], 0
    while True:
        res = _get("/api/deals/search", {"gush": gush, "nature": nature, "date_from": date_from,
                                          "date_to": date_to, "limit": PAGE, "offset": off,
                                          "sort": "date_desc"}, fetch)
        data = res.get("data") or []
        out += data
        off += len(data)
        if len(data) < PAGE or off >= int(res.get("total") or 0):
            return out
        time.sleep(pause)


def list_natures(fetch=None):
    dbs = local_db()
    if dbs and fetch is None:
        counts = {}
        for db in dbs:
            con = _connect_ro(db)
            try:
                for n, c in con.execute("SELECT nature, COUNT(*) FROM deals GROUP BY nature"):
                    counts[n] = counts.get(n, 0) + c
            finally:
                con.close()
        return [{"nature": n, "count": c} for n, c in sorted(counts.items(), key=lambda x: -x[1])]
    return _get("/api/deals/natures", {}, fetch).get("data")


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
            data = search(g, n, date_from, date_to, fetch=fetch, pause=pause)
            rows += [r for r in (row_of(d, role) for d in data) if _keep(r, cutoff, excl)]
            if fetch is not None or not local_db():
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
    im = sub.add_parser("import")
    im.add_argument("--db", required=True)
    im.add_argument("files", nargs="+")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        if a.cmd == "import":
            per, total = import_exports(a.files, a.db)
            for f, n in per.items():
                print("%7d rows  %s" % (n, f))
            print("%d distinct deal rows in %s" % (total, a.db))
            return 0 if total else 1
        if a.cmd == "natures":
            print(json.dumps(list_natures(fetch), ensure_ascii=False, indent=1))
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
            rows = [r for r in (row_of(x) for x in search(a.gush, helka=a.parcel, fetch=fetch))
                    if _keep(r, cutoff, excl)]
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
    except (urllib.error.URLError, OSError, ValueError, sqlite3.Error) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
