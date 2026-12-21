"""Synthetic corpus builder for the backtest tests (stdlib only; gush >= 90000)."""
import json
import os
import datetime as dt

from _common import REPO_ROOT  # noqa: F401  (tests/ is on sys.path)
import sys
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
import backtest  # noqa: F401,E402
from oracle import taxexport  # noqa: E402

LABEL = "TESTVILLE"
HOUSE = "קוטג' חד משפחתי"
CONDO = "דירה בבית קומות"
GUSHIM = (90101, 90102)
PROXY_GUSH = 90150


def _row(gush, parcel, date, price, nature=HOUSE, sale_value=None, year=1995, area=130, rooms=5,
         part=1.0, sub=0):
    return {"gush": gush, "parcel": parcel, "sub_parcel": sub, "sale_date": date,
            "declared_consideration": price,
            "sale_value": price if sale_value is None else sale_value,
            "asset_nature": nature, "part_sold": part, "settlement_label_raw": LABEL,
            "year_built": year, "built_area_sqm": area, "rooms": rooms}


def fixture_rows():
    rows = []
    d0 = dt.date(2018, 2, 1)
    for i in range(28):
        d = (d0 + dt.timedelta(days=100 * i)).isoformat()
        gush = GUSHIM[i % 2]
        price = 3_100_000 + 87_300 * i
        rows.append(_row(gush, 10 + i, d, price, area=120 + 3 * i, rooms=4 + (i % 3)))
    # one parcel sold twice (earlier sale of 90101/10)
    rows.append(_row(90101, 10, "2024-03-15", 4_950_000, area=123))
    # two deals on the same day
    rows.append(_row(90101, 60, "2026-09-01", 5_480_000, area=150))
    rows.append(_row(90102, 61, "2026-09-01", 5_520_000, area=155))
    # assessment override (sale_value != declared) and a condo, both newer
    rows.append(_row(90101, 62, "2026-10-01", 5_600_000, sale_value=6_100_000, area=140))
    rows.append(_row(90102, 63, "2026-11-01", 2_900_000, nature=CONDO, area=80, rooms=3))
    return rows


def _write(path, rows):
    gs = [r["gush"] for r in rows]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(taxexport.render(rows, min(gs), max(gs)))


def build_fixture(tmpdir):
    """Write exports + corpus.json under tmpdir; return the config path."""
    exp = os.path.join(tmpdir, "exports")
    os.makedirs(exp, exist_ok=True)
    rows = fixture_rows()
    for g in GUSHIM:
        _write(os.path.join(exp, "g%d.xls" % g), [r for r in rows if r["gush"] == g])
    proxy = [_row(PROXY_GUSH, 5 + i, "2025-%02d-10" % (i + 1), 2_000_000 + 50_000 * i,
                  nature=CONDO, area=90, rooms=4) for i in range(6)]
    _write(os.path.join(exp, "g%d.xls" % PROXY_GUSH), proxy)
    cfg = {
        "exports": ["exports/*.xls"],
        "markets": [{"id": "mA", "settlement": LABEL, "expected_label": LABEL,
                     "scope": {str(g): "all" for g in GUSHIM}, "proxies": [PROXY_GUSH]}],
        "caps": {"2018": 4_400_000, "2024": 5_000_000, "2025": 5_000_000, "2026": 5_000_000},
        "cbs": None,
        "geometry": [{"gush": 90101, "parcel": 10, "lot_sqm": 500, "dwellings": 1}],
        "addresses": [{"gush": 90101, "parcel": 60, "address": "1 Test St"}],
    }
    path = os.path.join(tmpdir, "corpus.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=1)
    return path
