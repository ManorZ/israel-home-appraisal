#!/usr/bin/env python3
"""Local price trend vs the CBS index (SKILL.md Phase 5B, references/adapters_and_schema.md §4).

Fits a semi-annual time-dummy hedonic curve on clean local house deals and compares its
period-to-latest changes with the CBS district (and national) dwelling price index.

Usage:
  python3 scripts/trend_check.py --deals deals.csv --valuation-date 2026-03-10 \
      [--cbs-district district.csv] [--cbs-national national.csv] [--window-years 5] \
      [--out trend_check.json]

deals.csv columns (header row required): sale_date (YYYY-MM-DD), price, built_area_sqm, cluster
(gush, or gush x settlement label for a shared gush), and optionally year_built. Pass only Phase 4
clean deals of the subject's dwelling nature (subject settlement + approved trend proxies).
CBS csv columns: period (YYYY-MM), value. Pass only periods published by the valuation date.

Prints JSON (also written to --out). Exit 0 = fitted, 1 = too few deals to fit, 2 = usage error.
Standard library only.
"""
import argparse
import csv
import json
import math
import sys

TRIM_K = 3.5 * 1.4826
MIN_DEALS = 20
DIVERGE_PP = 0.05      # |log gap| above this, and above 1.5 SE, means the curves disagree
NOISY_SE = 0.08        # local change SE above this: the curve is too noisy to judge


def half(date):
    y, m = int(date[:4]), int(date[5:7])
    return "%dH%d" % (y, 1 if m <= 6 else 2)


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_deals(path, vdate, window_years):
    start = "%04d%s" % (int(vdate[:4]) - window_years, vdate[4:10])
    out = []
    for r in read_csv(path):
        try:
            d = r["sale_date"].strip()[:10]
            p, a = float(r["price"]), float(r["built_area_sqm"])
        except (KeyError, ValueError):
            continue
        if not (start <= d < vdate) or p <= 0 or a <= 5:
            continue
        yb = (r.get("year_built") or "").strip()
        yb = int(float(yb)) if yb and float(yb) > 1800 else None
        out.append({"date": d, "lnp": math.log(p), "lna": math.log(a),
                    "age": (int(d[:4]) - yb) if yb else None,
                    "cluster": str(r.get("cluster", "")).strip() or "all", "period": half(d)})
    return out


def merge_leading(deals, min_n):
    """Merge thin periods at the start into one leading period; never merge the latest."""
    order = sorted({d["period"] for d in deals})
    counts = {p: sum(1 for d in deals if d["period"] == p) for p in order}
    groups = [[order[0]]] if order else []
    for p in order[1:]:
        if sum(counts[q] for q in groups[0]) < min_n and len(groups) == 1 and p != order[-1]:
            groups[0].append(p)
        else:
            groups.append([p])
    label = {}
    for g in groups:
        name = g[0] if len(g) == 1 else "%s..%s" % (g[0], g[-1])
        for p in g:
            label[p] = name
    for d in deals:
        d["pl"] = label[d["period"]]
    return [g[0] if len(g) == 1 else "%s..%s" % (g[0], g[-1]) for g in groups]


def invert(m):
    n = len(m)
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(m)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[piv][c]) < 1e-12:
            raise ValueError("singular design (collinear columns)")
        a[c], a[piv] = a[piv], a[c]
        f = a[c][c]
        a[c] = [v / f for v in a[c]]
        for r in range(n):
            if r != c and a[r][c] != 0.0:
                g = a[r][c]
                a[r] = [x - g * y for x, y in zip(a[r], a[c])]
    return [row[n:] for row in a]


def ols(X, y):
    k = len(X[0])
    xtx = [[sum(r[i] * r[j] for r in X) for j in range(k)] for i in range(k)]
    xty = [sum(r[i] * v for r, v in zip(X, y)) for i in range(k)]
    inv = invert(xtx)
    b = [sum(inv[i][j] * xty[j] for j in range(k)) for i in range(k)]
    res = [v - sum(bi * xi for bi, xi in zip(b, r)) for r, v in zip(X, y)]
    dof = max(1, len(y) - k)
    s2 = sum(e * e for e in res) / dof
    cov = [[s2 * v for v in row] for row in inv]
    return b, cov, res


def design(deals, periods, clusters, use_age):
    X = []
    for d in deals:
        row = [1.0, d["lna"]] + ([float(d["age"])] if use_age else [])
        row += [1.0 if d["cluster"] == c else 0.0 for c in clusters[1:]]
        row += [1.0 if d["pl"] == p else 0.0 for p in periods[1:]]
        X.append(row)
    return X


def median(v):
    s = sorted(v)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def fit(deals, periods):
    """Fit with the age term when every deal has year_built; without it when age is collinear
    with the period dummies (e.g. all comps built the same year)."""
    if all(d["age"] is not None for d in deals):
        try:
            return _fit(deals, periods, True)
        except ValueError:
            pass
    return _fit(deals, periods, False)


def _fit(deals, periods, use_age):
    trimmed = 0
    for _ in range(3):
        present = [p for p in periods if any(d["pl"] == p for d in deals)]
        cl = sorted({d["cluster"] for d in deals}, key=lambda c: -sum(1 for d in deals if d["cluster"] == c))
        X = design(deals, present, cl, use_age)
        b, cov, res = ols(X, [d["lnp"] for d in deals])
        if _ == 2:
            break
        med = median(res)
        mad = median([abs(e - med) for e in res])
        keep = [d for d, e in zip(deals, res) if mad == 0 or abs(e) <= TRIM_K * mad]
        trimmed += len(deals) - len(keep)
        if len(keep) == len(deals):
            break
        deals = keep
    off = 2 + (1 if use_age else 0) + (len(cl) - 1)
    gamma = {present[0]: 0.0}
    se = {present[0]: 0.0}
    idx = {present[0]: None}
    for i, p in enumerate(present[1:]):
        gamma[p] = b[off + i]
        se[p] = math.sqrt(max(cov[off + i][off + i], 0.0))
        idx[p] = off + i
    return {"periods": present, "gamma": gamma, "se": se, "idx": idx, "cov": cov,
            "n": {p: sum(1 for d in deals if d["pl"] == p) for p in present},
            "n_used": len(deals), "trimmed": trimmed, "use_age": use_age,
            "beta_ln_area": b[1], "clusters": cl}


def smooth_weights(f):
    ps = f["periods"]
    prec = {p: (1.0 / f["se"][p] ** 2) if f["se"][p] > 0 else None for p in ps}
    top = max([v for v in prec.values() if v] or [1.0])
    prec = {p: (v if v else top) for p, v in prec.items()}
    w = {}
    for k, p in enumerate(ps):
        win = ps[max(0, k - 1):k + 2]
        tot = sum(prec[q] for q in win)
        w[p] = {q: prec[q] / tot for q in win}
    return w


def change(f, w, t, T):
    """ln(1 + r_time(t -> T)) on the smoothed curve, and its SE."""
    c = {}
    for q, v in w[T].items():
        c[q] = c.get(q, 0.0) + v
    for q, v in w[t].items():
        c[q] = c.get(q, 0.0) - v
    val = sum(v * f["gamma"][q] for q, v in c.items())
    var = 0.0
    for q1, v1 in c.items():
        for q2, v2 in c.items():
            i, j = f["idx"][q1], f["idx"][q2]
            if i is not None and j is not None:
                var += v1 * v2 * f["cov"][i][j]
    return val, math.sqrt(max(var, 0.0))


def cbs_halves(path, vdate):
    if not path:
        return None
    vals = {}
    for r in read_csv(path):
        try:
            per, v = r["period"].strip()[:7], float(r["value"])
        except (KeyError, ValueError):
            continue
        if per >= vdate[:7]:
            continue
        vals.setdefault(half(per + "-01"), []).append(v)
    return {h: sum(v) / len(v) for h, v in vals.items()}


def cbs_change(halves, t_label, T_label):
    if not halves:
        return None

    def mean_of(label):
        parts = label.split("..")
        keys = [k for k in halves if parts[0] <= k <= parts[-1]]
        return sum(halves[k] for k in keys) / len(keys) if keys else None

    a, b = mean_of(t_label), mean_of(T_label)
    if a is None or b is None:
        return None
    return math.log(b / a)


def verdict(gap, se):
    if gap is None:
        return "no_cbs"
    if se > NOISY_SE:
        return "inconclusive"
    if abs(gap) > DIVERGE_PP:
        # a large gap the curve's noise cannot separate from zero is not agreement
        return "diverge" if abs(gap) > 1.5 * se else "inconclusive"
    return "agree"


def run(args):
    deals = load_deals(args.deals, args.valuation_date, args.window_years)
    if len(deals) < MIN_DEALS:
        return 1, {"status": "too_few_deals", "n_deals": len(deals), "min_deals": MIN_DEALS,
                   "advice": "Report the trend check as not run (too few clean deals); use CBS District "
                             "and add the CBS district-vs-national gap as the time-trend uncertainty."}
    periods = merge_leading(deals, args.min_period_n)
    f = fit(deals, periods)
    w = smooth_weights(f)
    T = f["periods"][-1]
    dist = cbs_halves(args.cbs_district, args.valuation_date)
    nat = cbs_halves(args.cbs_national, args.valuation_date)
    rows = []
    for p in f["periods"]:
        lc, lse = change(f, w, p, T)
        cd, cn = cbs_change(dist, p, T), cbs_change(nat, p, T)
        rows.append({
            "period": p, "n": f["n"][p], "gamma": round(f["gamma"][p], 4), "se": round(f["se"][p], 4),
            "r_local": round(math.exp(-lc) - 1, 4), "r_local_se": round(lse, 4),
            "r_cbs_district": None if cd is None else round(math.exp(-cd) - 1, 4),
            "r_cbs_national": None if cn is None else round(math.exp(-cn) - 1, 4),
            "log_gap_vs_district": None if cd is None else round(cd - lc, 4),
        })
    # headline: from the period about two years before T (or the earliest one) to T
    ref = f["periods"][max(0, len(f["periods"]) - 5)]
    lc, lse = change(f, w, ref, T)
    cd = cbs_change(dist, ref, T)
    cn = cbs_change(nat, ref, T)
    gap = None if cd is None else lc - cd
    v = verdict(gap, lse)
    mode = {"agree": "district", "diverge": "base", "inconclusive": "district", "no_cbs": "proxy"}[v]
    out = {
        "status": "ok",
        "valuation_date": args.valuation_date,
        "n_deals": len(deals), "n_used": f["n_used"], "trimmed": f["trimmed"],
        "age_term": f["use_age"], "beta_ln_area": round(f["beta_ln_area"], 3),
        "clusters": f["clusters"], "latest_period": T,
        "headline": {
            "from": ref, "to": T,
            "local_change": round(math.exp(lc) - 1, 4), "local_change_se": round(lse, 4),
            "cbs_district_change": None if cd is None else round(math.exp(cd) - 1, 4),
            "cbs_national_change": None if cn is None else round(math.exp(cn) - 1, 4),
            "log_gap_local_minus_district": None if gap is None else round(gap, 4),
            "verdict": v,
            "recommended_mode": mode,
            "sigma_trend_share": None if gap is None else round(abs(gap) / 2, 4),
        },
        "series": rows,
        "notes": [
            "r_* columns are the change from each period to the latest period (the factor that moves a comp "
            "sold in that period to T).",
            "verdict: agree -> CBS District; diverge -> Base (sqrt of national x local) with District and the "
            "local curve as sensitivities; inconclusive -> CBS District and treat the gap as uncertainty.",
            "sigma_trend_share: half the log gap; multiply by mu to get the time-trend sigma term "
            "(SKILL.md Phase 6 uncertainty terms).",
        ],
    }
    return 0, out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--deals", required=True)
    ap.add_argument("--valuation-date", required=True)
    ap.add_argument("--cbs-district")
    ap.add_argument("--cbs-national")
    ap.add_argument("--window-years", type=int, default=5)
    ap.add_argument("--min-period-n", type=int, default=5)
    ap.add_argument("--out")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if len(args.valuation_date) != 10 or args.valuation_date[4] != "-":
        print("valuation date must be YYYY-MM-DD", file=sys.stderr)
        return 2
    try:
        code, out = run(args)
    except (OSError, ValueError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    txt = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(txt + "\n")
        print(json.dumps(out.get("headline", out), ensure_ascii=False))
    else:
        print(txt)
    return code


if __name__ == "__main__":
    sys.exit(main())
