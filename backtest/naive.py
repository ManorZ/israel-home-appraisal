"""Naive deterministic baseline: median price per built sqm of recent same-nature deals."""
import datetime as dt
import statistics

import backtest  # noqa: F401  (puts tests/ on sys.path)
from oracle import forensics

_BANDS = (("68", 1.0), ("80", 1.282), ("95", 1.96))


def _months_before(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    last = (dt.date(y + (m + 1) // 12, (m + 1) % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(y, m + 1, min(d.day, last))


def naive_estimate(deals, target):
    """Return an estimate.json-shaped dict from deals before the target's sale date, or None."""
    d = dt.date.fromisoformat(target["sale_date"])
    natures = set(target.get("natures") or [])
    pool = [x for x in deals
            if x.get("valid") and x.get("unit") in ("whole", "half_as_unit")
            and dt.date.fromisoformat(x["sale_date"]) < d
            and natures & set(x.get("natures") or [])]
    lo24, lo18, lo36 = (_months_before(d, n) for n in (24, 18, 36))
    comps = [x for x in pool if dt.date.fromisoformat(x["sale_date"]) >= lo24
             and (x.get("built_area_sqm") or 0) > 5 and x.get("declared")]
    if not comps:
        return None
    n18 = sum(1 for x in pool if dt.date.fromisoformat(x["sale_date"]) >= lo18)
    n36 = sum(1 for x in pool if dt.date.fromisoformat(x["sale_date"]) >= lo36)
    pp = [x["declared"] / x["built_area_sqm"] for x in comps]
    med = statistics.median(pp)
    mu = med * target["built_area_sqm"]
    sigma = 0.0
    if len(pp) >= 3:
        mad = statistics.median(abs(p - med) for p in pp)
        sigma = mu * 1.4826 * mad / med
    if sigma <= 0:  # <3 comps, or zero MAD (a zero band would break the contract)
        sigma = mu * 0.15
    return {
        "target_id": target["target_id"],
        "valuation_date": target["sale_date"],
        "mu": mu,
        "sigma_total": sigma,
        "bands": {k: [mu - z * sigma, mu + z * sigma] for k, z in _BANDS},
        "methods": [{"id": "NAIVE", "weight": 1, "mu": mu}],
        "n_recent_comps": len(comps),
        "density_tier": forensics.density_tier(n18, n36),
        "assumptions": [],
        "flags": [],
        "time_index": {"source": "none", "periods_used": []},
        "orthophoto_year": None,
        "sources_used": ["naive"],
        "exposure": {"saw_subject_price": False, "note": ""},
    }
