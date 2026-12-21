"""Target selection: newest-first grouped house deals with enough prior market history."""
import backtest  # noqa: F401
from oracle import forensics as F

from .corpus import market_deals

BAD_FLAGS = (F.F_OVERRIDE, F.F_SPLIT_NATURE, F.F_DECLARED_DUP, F.F_YBR)
TARGET_UNITS = ("whole", "half_as_unit")


def _target(deal, market_id):
    g, p, s, d = deal["gush"], deal["parcel"], deal["sub_parcel"], deal["sale_date"]
    return {
        "target_id": "%d-%d-%d@%s" % (g, p, s, d),
        "slug": "g%d-p%d-s%d-%s" % (g, p, s, d),
        "market_id": market_id, "gush": g, "parcel": p, "sub_parcel": s,
        "sale_date": d, "actual": float(deal["declared"]),
        "natures": list(deal["natures"]),
        "built_area_sqm": deal["built_area_sqm"],
        "rooms": max(r["rooms"] for r in deal["rows"]),
        "year_built": deal["year_built"],
        "flags": list(deal["flags"]),
    }


def select_targets(corpus, n, since=None, min_history=8, market=None):
    allowed = set(corpus["target_natures"])
    found = []
    for m in corpus["markets"]:
        if market is not None and m["id"] != market:
            continue
        # Deal grouping/validity does not depend on valuation_date; use the newest date.
        rows_dates = [r["sale_date"] for r in corpus["rows"]]
        if not rows_dates:
            continue
        deals = market_deals(corpus, m["id"], max(rows_dates))
        whole_dates = sorted(d["sale_date"] for d in deals if d["valid"] and d["unit"] == "whole")
        for d in deals:
            if not d["valid"] or d["unit"] not in TARGET_UNITS:
                continue
            if not d["natures"] or not set(d["natures"]) <= allowed:
                continue
            if any(f in d["flags"] for f in BAD_FLAGS):
                continue
            if since is not None and d["sale_date"] < since:
                continue
            if sum(1 for x in whole_dates if x < d["sale_date"]) < min_history:
                continue
            found.append((d, m["id"]))
    found.sort(key=lambda t: t[0]["key"])
    found.sort(key=lambda t: t[0]["sale_date"], reverse=True)
    return [_target(d, mid) for d, mid in found[:n]]
