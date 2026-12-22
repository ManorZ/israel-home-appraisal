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


def _pick_newest(found, n, max_per_gush):
    picked, per_gush = [], {}
    for d, mid in found:
        if max_per_gush is not None and per_gush.get(d["gush"], 0) >= max_per_gush:
            continue
        picked.append((d, mid))
        per_gush[d["gush"]] = per_gush.get(d["gush"], 0) + 1
        if len(picked) >= n:
            break
    return picked


def _pick_random(found, n, max_per_gush, seed=0):
    """Seeded shuffle of the eligible deals; one target per market first (the widest mix of
    settlements), then more per market only if n is not reached yet. `max_per_gush` caps
    picks per gush and no two targets share a (gush, parcel)."""
    import random
    pool = list(found)
    random.Random(seed).shuffle(pool)
    picked, per_gush, used, markets = [], {}, set(), set()
    for first_pass in (True, False):
        for d, mid in pool:
            if len(picked) >= n:
                return picked
            if (d["gush"], d["parcel"]) in used or (first_pass and mid in markets):
                continue
            if max_per_gush is not None and per_gush.get(d["gush"], 0) >= max_per_gush:
                continue
            picked.append((d, mid))
            used.add((d["gush"], d["parcel"]))
            markets.add(mid)
            per_gush[d["gush"]] = per_gush.get(d["gush"], 0) + 1
    return picked


def _pick_spread(found, n, max_per_gush):
    """Round-robin across markets (newest eligible deal first), then across gushim inside a
    market; never two targets on one (gush, parcel); `max_per_gush` caps picks per gush."""
    markets = {}
    for d, mid in found:  # found is newest-first
        markets.setdefault(mid, {}).setdefault(d["gush"], []).append(d)
    # dicts keep insertion order = order of each market's / gush's newest deal
    queues = [{"gushim": list(g.values()), "cursor": 0, "mid": mid} for mid, g in markets.items()]
    picked, per_gush, used = [], {}, set()

    def take(q):
        gl = q["gushim"]
        for off in range(len(gl)):
            i = (q["cursor"] + off) % len(gl)
            lst = gl[i]
            if lst and max_per_gush is not None and per_gush.get(lst[0]["gush"], 0) >= max_per_gush:
                continue
            while lst and (lst[0]["gush"], lst[0]["parcel"]) in used:
                lst.pop(0)
            if lst:
                q["cursor"] = (i + 1) % len(gl)
                return lst.pop(0)
        return None

    progress = True
    while len(picked) < n and progress:
        progress = False
        for q in queues:
            if len(picked) >= n:
                break
            d = take(q)
            if d is not None:
                picked.append((d, q["mid"]))
                used.add((d["gush"], d["parcel"]))
                per_gush[d["gush"]] = per_gush.get(d["gush"], 0) + 1
                progress = True
    return picked


def select_targets(corpus, n, since=None, min_history=8, market=None, strategy="newest",
                   max_per_gush=None, seed=0, exclude=()):
    """exclude: target ids ("G-P-S@date") never to pick (e.g. an earlier run's targets)."""
    if strategy not in ("newest", "spread", "random"):
        raise ValueError("unknown strategy %r (expected 'newest', 'spread' or 'random')" % (strategy,))
    exclude = set(exclude or ())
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
            if "%d-%d-%d@%s" % (d["gush"], d["parcel"], d["sub_parcel"], d["sale_date"]) in exclude:
                continue
            if sum(1 for x in whole_dates if x < d["sale_date"]) < min_history:
                continue
            found.append((d, m["id"]))
    found.sort(key=lambda t: t[0]["key"])
    found.sort(key=lambda t: t[0]["sale_date"], reverse=True)
    if strategy == "random":
        chosen = _pick_random(found, n, max_per_gush, seed)
    else:
        pick = _pick_spread if strategy == "spread" else _pick_newest
        chosen = pick(found, n, max_per_gush)
    chosen.sort(key=lambda t: t[0]["key"])
    chosen.sort(key=lambda t: t[0]["sale_date"], reverse=True)
    return [_target(d, mid) for d, mid in chosen]
