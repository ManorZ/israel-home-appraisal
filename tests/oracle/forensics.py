"""Reference oracle for the israel-home-appraisal skill (pure stdlib).

Encodes ONLY rules literally stated in SKILL.md (plus flag names taken from the
`clean_tax_exports` pseudocode in references/adapters_and_schema.md). It is NOT
the session implementation; it is the executable reading of the spec that the
regression tests pin. Where SKILL.md is silent or ambiguous, the choice made
here is listed in AMBIGUITY_CHOICES so a reviewer can see what is assumed.

Section map (SKILL.md):
  Phase 4.1 dedupe ............ dedup_rows
  Phase 4.2 boundary/labels ... apply_scope, audit_labels
  Phase 4.3 grouping/guard .... group_deals, reconcile_declared
  Phase 4.4 cap split ......... cap_split_hit, part_sold_flags
  Phase 4.5 0.50 shares ....... classify_half_shares
  Phase 4.6 exclusions/MAD .... exclusion_reasons, mad_outlier_flags
  Phase 4.6 land refs ......... land_reference
  Phase 4.7 repeat sales, YBR . area_tag, repeat_sales_pairs, year_built_regressions
  Phase 5A lot==built ......... lot_eq_built, BUILT_AREA_USES
  Section 3 / Phase 5B ........ density_tier, proxy_trend_requirement, low_sample_warning, peer_price_role
  Phase 5B proxy curve (c6) ... proxy_nature_ok, semiannual_period, merge_early_periods, robust_trim,
                                precision_smooth, cluster_level_gap
  Phase 6 M4 / weights / LoTV . m4_qualifies, m4_status, active_methods, renormalize, lotv, ci_bands
  Phase 7 CapEx / bids ........ round_step, round_nearest, buyer_bands, seller_bands, ask_comparison
"""
import datetime as _dt
import math
from collections import Counter, OrderedDict, defaultdict

# ---- constants stated in SKILL.md -------------------------------------------
DEDUPE_KEY = ("gush", "parcel", "sub_parcel", "sale_date", "asset_nature",
              "part_sold", "sale_value", "declared_consideration")
GROUP_KEY = ("gush", "parcel", "sub_parcel", "sale_date")
DECLARED_MAX_RATIO = 0.98      # max(dc) >= 0.98 * sum(sv)
DECLARED_SUM_RATIO = 1.05      # sum(dc) >  1.05 * sum(sv)
CAP_TOL_NIS = 1000             # |v - C| <= 1,000 or |v - 0.5C| <= 1,000
PART_LOW = 0.99                # sum(part_sold) < 0.99
PART_HIGH = 1.01               # sum(part_sold) > 1.01
TINY_FRACTION = 0.25           # part_sold < 0.25 excluded
MIN_BUILT_AREA = 5             # built_area <= 5 excluded
MAD_K = 3.0                    # > 3 MADs from cohort median
AREA_ABS_SQM = 25.0            # max(25 sqm, 15%)
AREA_PCT = 0.15
HALF_TOL = 0.02               # |part_sold_sum - 0.50| <= 0.02 is a 0.50 share
LOT_BUILT_TOL = 2              # |built - reg_lot| <= 2
BUILT_AREA_USES = ("M1 built-area adjustment", "M5 net land per sqm", "M6 hedonic OLS")  # lot==built excluded from
DENSE_MIN_18M = 20             # Dense: n >= 20 in last 18 months
MODERATE_MIN_36M = 6           # Moderate: n >= 6 in last 36 months (else Sparse)
M4_MIN_SPAN_YRS = 5.0
M4_MAX_STALE_MONTHS = 24
M4_MIN_PAIRS = 2
Z = OrderedDict([(68, 1.00), (80, 1.282), (95, 1.960)])
BUYER_OPEN_STANDARD = (0.92, 0.96)
BUYER_OPEN_ELEVATED = (0.89, 0.95)
FAIR_CLOSE = (0.98, 1.02)
WALK_AWAY = 1.05
SELLER_ANCHOR = (1.04, 1.08)
SELLER_CLOSE = (0.98, 1.02)
SELLER_FLOOR = 0.95
# c4 (#8): macro mode ids with their dashboard labels (no toggle order is prescribed); the
# default mode depends on whether a proxy curve exists (see default_macro()).
MACRO_MODES = OrderedDict([("none", "No Cooling"), ("base", "Base"), ("national", "CBS National"),
                           ("district", "CBS District"), ("proxy", "Local Proxy Curve")])
METHOD_IDS = ("comps", "cohort", "cbs", "rs_long", "residual", "hedonic", "yield")

# Flag names. SKILL.md names the first two and ASSESSMENT_OVERRIDE; the rest come from the
# clean_tax_exports pseudocode in references/adapters_and_schema.md, or (marked *)
# are oracle labels for behaviour SKILL.md describes without naming.
F_DECLARED_DUP = "DECLARED_FULL_DEAL_DUPLICATED"
F_YBR = "YEAR_BUILT_REGRESSION"
F_CAP = "EXEMPTION_CAP_SPLIT"
F_OVERRIDE = "ASSESSMENT_OVERRIDE"
F_INCOMPLETE = "INCOMPLETE_SHARE"
F_DUP_PART = "DUPLICATED_PART_FLAG_VERIFY_SUM"
F_HALF_UNIT = "SHARED_LOT_HALF_UNIT"
F_HALF_VERIFY = "HALF_SHARE_NEEDS_VERIFICATION"   # *
F_HALF_AMBIGUOUS = "SHARED_LOT_050_AMBIGUOUS"      # c5: two identical 0.50 rows, no history
F_SPLIT_NATURE = "SPLIT_NATURE_SAME_PARCEL_DATE"  # *
F_LOT_EQ_BUILT = "LOT_AREA_EQ_BUILT_AREA"         # *

AMBIGUITY_CHOICES = {
    "dedupe_scope": "8-field key has no source_file, so identical rows inside ONE file are merged too (literal).",
    "row_value": "SETTLED (SKILL.md 4.4): cap detector tests each row's sale_value and the grouped sale_value sum.",
    "override_tolerance": "SETTLED (SKILL.md 4.3): ASSESSMENT_OVERRIDE when |sale_value - declared| > 1 NIS.",
    "incomplete_share": "SETTLED (c3, SKILL.md 4.6 + pseudocode step 6): a deal with 0.25 <= sum(part_sold) < 0.99 "
                        "that step 5 does not resolve as one complete unit (half_as_unit) is excluded from price "
                        "comps with reason INCOMPLETE_SHARE and stays in the excluded list (audit table); a < 0.25 "
                        "transfer keeps its single tiny-fraction reason. Never doubled.",
    "land_reference": "SETTLED (c3, SKILL.md 4.6): a built_area_sqm <= 5 filing is out of the house comps but is a "
                      "land/plot reference when its only exclusion reasons are the land-only ones (year_built==0, "
                      "built_area<=5), i.e. its share is complete. Whether it is used (plot / tear-down subject, M5 / "
                      "Economic Ceiling) is decided later and is not modelled here.",
    "part_rounding": "part_sold sums are rounded to 4 dp before thresholds.",
    "half_detection": "SETTLED (SKILL.md 4.5): a deal is a 0.50 share when |sum(part_sold) - 0.50| <= 0.02 "
                      "(inclusive; the difference is rounded to 4 dp so 0.52 / 0.48 are not lost to float error).",
    "half_repeat": "(a) = another 0.50 deal on the same (gush, parcel); 'consistent single-unit pricing' has no numeric "
                   "tolerance in SKILL.md, so it is not machine-checked.",
    "group_attrs": "grouped year_built / built_area = max over rows.",
    "ybr_scope": "SETTLED (c3, SKILL.md 4.7 / 5A): same (gush, parcel, sub_parcel); a later deal is flagged when its "
                 "year_built is below the max non-zero year_built of ANY earlier deal; evaluated over all grouped "
                 "deals, excluded ones included; detected in Phase 4 step 7, verified in Phase 5A. Still open: "
                 "year_built == 0 is treated as unknown (never flagged, never raises the max).",
    "pairs": "all (t1 < t2) pairs per (gush, parcel, sub_parcel), as SKILL.md 4.7 'Match all repeat-sales pairs'.",
    "lot_eq_scope": "lot == built applies to single-family/duplex dwellings; geometry without a dwelling type is "
                    "treated as a Category A/B house (Phase 5A geometry is collected for A/B only).",
    "oracle_flag_names": "flags marked * are oracle-internal labels; no eval grader requires the agent to use them.",
    "area_base": "15% is taken of the earlier sale's built area (area1).",
    "label_width": "c7: Forest label width is approximated as chars x font-size x 0.6 and lanes need a 4 px gap; "
                   "the blueprint fixes the rule (no overlap, inside the viewBox), not these constants.",
    "time_units": "years = days / 365.25, months = days / 30.4375 (same convention as the reference run). "
                  "Consequence: a pair spanning exactly 5 calendar years with ONE leap day (1826 days, "
                  "4.9993 yrs) fails 'span >= 5.0'; with two leap days (1827 days) it passes. Exactly 24 "
                  "calendar months before valuation_date passes without a leap day (730 d = 23.98 months) and "
                  "fails with one (731 d = 24.02 months). No eval grader sits on these edges.",
    "tier": "part_sold tier = min(round(sum, 2), 1.0) (a >1.01 duplicated indicator is a whole unit).",
    "lot_eq_built": "SETTLED (c3, SKILL.md 5A): flagged deal is listed in the audit (built_area_audit) and excluded "
                    "from every built-area-dependent use (BUILT_AREA_USES); it stays in the dataset (valid).",
    "density": "SETTLED (c3, SKILL.md 3): tiers checked in order on clean comparable deals: Dense n18 >= 20, else "
               "Moderate n36 >= 6, else Sparse. The comparability filter itself is the caller's.",
    "peer_level_gap": "c3 (SKILL.md 5B): 'material' level gap has no numeric threshold in SKILL.md; the caller "
                      "supplies the boolean (None = check not done -> trend only).",
    "reno_pass_through": "SETTLED (c4, SKILL.md 6 Renovation residual): share of R added per method: comps 1.0, "
                         "cohort and cbs 1.0 and rs_long 0.5 only when the renovation came after the prior sale t0 "
                         "(else 0.0: M2 / M3 / M4 are all anchored on P0, which already prices it), residual 1.0, "
                         "hedonic / yield 1.0 unless the model already captures renovation (then 0.0).",
    "macro_base": "SETTLED (c4, SKILL.md 6 Macro Modes): Base = CBS National without a proxy curve, else the "
                  "log-blend (1 + r_base) = sqrt((1 + r_national)(1 + r_proxy)), per comp factor and for cbs_mult. "
                  "default_macro = base when a proxy curve exists, else district (accepted run; keeps the "
                  "headline on the district series that M1 / M2 / M3 prefer, national stays a sensitivity).",
    "identical_halves": "SETTLED (c5, SKILL.md 4.5): >= 2 rows equal on all 8 dedupe fields with a 0.50 part_sold "
                        "in ONE source file (the same row in two overlapping exports is an ordinary duplicate), "
                        "detected before dedupe; when the parcel has no other 0.50 deal the deal is unit "
                        "half_ambiguous, excluded as SHARED_LOT_050_AMBIGUOUS (replaces INCOMPLETE_SHARE) pending "
                        "geometry, even when the orthophoto shows two dwellings (both readings share that). "
                        "Resolution after geometry is not modelled.",
    "cap_cross_check": "c5 (SKILL.md Phase 3.1): 'a cluster at a common value near C_Y' = >= 2 rows with one "
                       "identical sale_value within the detector's 1,000 NIS of C_Y; 0.5 * C_Y rows are not used.",
    "cbs_bimonthly": "c5 (SKILL.md Phase 3.3, accepted run): label M covers months M and M+1, so a sale in month m "
                     "uses the mean of labels m-1 and m; at a series edge only the existing label is used.",
    "cbs_chain_link": "c5: before the first district label d0, district(t) = district(d0) * national(t) / "
                      "national(d0), and those labels are reported as chain-linked.",
    "proxy_cluster": "c5 (SKILL.md 5B): cluster id = gush, or 'gush:settlement label' for a gush shared by two "
                     "settlements; which gushim are shared (and any mislabel reassignment, confirmed on the "
                     "user's GovMap screenshot) is the caller's input.",
    "proxy_curve": "c6 (SKILL.md 5B, references 4): a deal passes the nature filter only when every one of its "
                   "natures is a subject dwelling nature; thin early periods are merged forward from the first "
                   "into ONE leading group until it holds >= min_n deals (min_n is the caller's input, SKILL.md "
                   "gives no number; the latest period is never merged, thin interior periods are left to the "
                   "smoothing); trim |e| > 3.5 x 1.4826 x MAD(e about its median), MAD == 0 trims nothing; the "
                   "base period (SE 0) gets the largest precision of the other periods (accepted run). The "
                   "regression and BMN fits themselves are not modelled (no linear-algebra oracle).",
    "mad": "raw (unscaled) MAD; MAD == 0 -> nothing flagged.",
    "rounding": "SETTLED (SKILL.md Phase 7): each endpoint rounded to the nearest multiple, halves up, step tier "
                "chosen once from netMu. Still open: walk-away is rounded after the min() (as the "
                "reference engine does). Consequence: when rebuild_ceiling_low is not a multiple of the step, the "
                "rounded walk-away can exceed the ceiling by up to step/2; buyer_bands reports this as "
                "walk_away_above_ceiling and also gives walk_away_floor_to_ceiling (rounded down to stay <= the "
                "ceiling). SKILL.md does not settle which of the two is right, so no eval grader sits on this edge.",
}


def _d(s):
    return s if isinstance(s, _dt.date) else _dt.date.fromisoformat(s)


def years_between(a, b):
    return (_d(b) - _d(a)).days / 365.25


def months_between(a, b):
    return (_d(b) - _d(a)).days / 30.4375


# ---- Phase 4.1 ---------------------------------------------------------------
def dedup_rows(rows):
    """Return (kept, removed). removed items carry 'duplicate_of' and 'cross_file'."""
    seen = {}
    kept, removed = [], []
    for r in rows:
        k = tuple(r[f] for f in DEDUPE_KEY)
        if k in seen:
            dup = dict(r)
            dup["duplicate_of"] = seen[k].get("row_id")
            dup["cross_file"] = seen[k].get("source_file") != r.get("source_file")
            removed.append(dup)
        else:
            seen[k] = r
            kept.append(r)
    return kept, removed


# ---- Phase 4.2 ---------------------------------------------------------------
def apply_scope(rows, scope):
    """scope: {gush: "all" | [(lo, hi), ...]} (inclusive). Returns (primary, audit)."""
    primary, audit = [], []
    for r in rows:
        rule = scope.get(r["gush"])
        if rule is None:
            audit.append(dict(r, scope_reason="gush not in approved scope"))
        elif rule == "all" or any(lo <= r["parcel"] <= hi for lo, hi in rule):
            primary.append(r)
        else:
            rng = ",".join("%d-%d" % (lo, hi) for lo, hi in rule)
            audit.append(dict(r, scope_reason="parcel outside approved range %s" % rng))
    return primary, audit


def audit_labels(rows, expected_label):
    """Label counts per gush + rows whose settlement label differs. Never filters."""
    counts = defaultdict(Counter)
    mislabeled = []
    for r in rows:
        counts[r["gush"]][r["settlement_label_raw"]] += 1
        if r["settlement_label_raw"] != expected_label:
            mislabeled.append(r)
    return {g: dict(c) for g, c in counts.items()}, mislabeled


def median(values):
    v = sorted(values)
    n = len(v)
    if n == 0:
        return None
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


# ---- Phase 4.3 / 4.4 ---------------------------------------------------------
def reconcile_declared(declared, sale_value_sum):
    """Anti-double-count guard. Returns (declared_reconciled, triggered)."""
    if len(declared) > 1 and (max(declared) >= DECLARED_MAX_RATIO * sale_value_sum
                              or sum(declared) > DECLARED_SUM_RATIO * sale_value_sum):
        return max(declared), True
    return sum(declared), False


def cap_split_hit(value, cap, tol=CAP_TOL_NIS):
    if cap is None:
        return False
    return abs(value - cap) <= tol or abs(value - 0.5 * cap) <= tol


def part_sold_flags(ps):
    ps = round(ps, 4)
    flags = []
    if ps < PART_LOW:
        flags.append(F_INCOMPLETE)
    if ps > PART_HIGH:
        flags.append(F_DUP_PART)
    return flags


def group_deals(rows, caps):
    """Group by (gush, parcel, sub_parcel, sale_date); apply guard, override, cap and part flags."""
    groups = OrderedDict()
    for r in sorted(rows, key=lambda r: tuple(r[f] for f in GROUP_KEY)):
        groups.setdefault(tuple(r[f] for f in GROUP_KEY), []).append(r)
    deals = []
    for key, rs in groups.items():
        sv = sum(r["sale_value"] for r in rs)
        ps = round(sum(r["part_sold"] for r in rs), 4)
        dc, dup = reconcile_declared([r["declared_consideration"] for r in rs], sv)
        flags = []
        if dup:
            flags.append(F_DECLARED_DUP)
        if abs(sv - dc) > 1:
            flags.append(F_OVERRIDE)
        cap = caps.get(int(key[3][:4]))
        if any(cap_split_hit(r["sale_value"], cap) for r in rs) or cap_split_hit(sv, cap):
            flags.append(F_CAP)
        flags += part_sold_flags(ps)
        deals.append({
            "key": key, "gush": key[0], "parcel": key[1], "sub_parcel": key[2], "sale_date": key[3],
            "rows": rs, "row_ids": [r.get("row_id") for r in rs],
            "sale_value": sv, "declared": dc, "part_sold": ps,
            "year_built": max(r["year_built"] for r in rs),
            "built_area_sqm": max(r["built_area_sqm"] for r in rs),
            "natures": sorted({r["asset_nature"] for r in rs}),
            "flags": flags, "exclusions": [], "unit": "whole" if ps >= PART_LOW else "partial",
            "valid": True,
        })
    # split-nature scan: same (gush, parcel, date) with differing sub_parcel or nature
    by_gpd = defaultdict(list)
    for dl in deals:
        by_gpd[(dl["gush"], dl["parcel"], dl["sale_date"])].append(dl)
    for same in by_gpd.values():
        subs = {d["sub_parcel"] for d in same}
        natures = {n for d in same for n in d["natures"]}
        if len(subs) > 1 or len(natures) > 1:
            for d in same:
                d["flags"].append(F_SPLIT_NATURE)
    return deals


# ---- Phase 4.5 ---------------------------------------------------------------
def is_half(ps):
    # SKILL.md 4.5: within ±0.02 of 0.50, inclusive (difference rounded so 0.52 / 0.48 are not lost to float error)
    return round(abs(ps - 0.50), 4) <= HALF_TOL


def identical_half_keys(rows):
    """c5 (SKILL.md 4.5): GROUP_KEYs where ONE export holds >= 2 identical 0.50 rows (all 8
    dedupe fields equal). Run on the rows as exported, before dedup_rows merges them."""
    cnt = Counter((r.get("source_file"),) + tuple(r[f] for f in DEDUPE_KEY)
                  for r in rows if is_half(r["part_sold"]))
    return {k[1:5] for k, n in cnt.items() if n >= 2}


def classify_half_shares(deals, two_dwelling_parcels=(), ambiguous_keys=()):
    """0.50 share -> one complete unit if (a) another 0.50 deal on the same parcel or
    (b) orthophoto shows two dwellings on the parcel; else needs verification. Never x2.
    c5: identical 0.50 rows in one export (ambiguous_keys) with no other 0.50 deal on the
    parcel stay ambiguous (one unit filed per co-owner vs both halves), even under (b)."""
    halves = defaultdict(int)
    for d in deals:
        if is_half(d["part_sold"]):
            halves[(d["gush"], d["parcel"])] += 1
    for d in deals:
        if not is_half(d["part_sold"]):
            continue
        gp = (d["gush"], d["parcel"])
        if d["key"] in set(ambiguous_keys) and halves[gp] < 2:
            d["unit"] = "half_ambiguous"
            d["flags"].append(F_HALF_AMBIGUOUS)
        elif halves[gp] >= 2 or gp in set(two_dwelling_parcels):
            d["unit"] = "half_as_unit"
            d["flags"].append(F_HALF_UNIT)
        else:
            d["unit"] = "half_unverified"
            d["flags"].append(F_HALF_VERIFY)
    return deals


# ---- Phase 4.6 ---------------------------------------------------------------
LAND_ONLY_REASONS = ("year_built==0", "built_area<=5")


def exclusion_reasons(deal, verified_condo=False):
    """SKILL.md 4.6 exclusions (c3: incomplete shares excluded at the 0.99 flag threshold)."""
    reasons = []
    if deal["part_sold"] < TINY_FRACTION and not verified_condo:
        reasons.append("fractional transfer part_sold<0.25")
    if deal["year_built"] == 0:
        reasons.append("year_built==0")
    if deal["built_area_sqm"] <= MIN_BUILT_AREA:
        reasons.append("built_area<=5")
    if deal.get("unit") == "half_ambiguous":
        reasons.append(F_HALF_AMBIGUOUS)   # c5: pending geometry, replaces INCOMPLETE_SHARE
    elif (TINY_FRACTION <= round(deal["part_sold"], 4) < PART_LOW and deal.get("unit") != "half_as_unit"
            and not verified_condo):
        reasons.append(F_INCOMPLETE)
    return reasons


def land_reference(deal):
    """SKILL.md 4.6 (c3): a built_area_sqm <= 5 filing whose only exclusions are land-only ones."""
    ex = deal.get("exclusions", [])
    return deal["built_area_sqm"] <= MIN_BUILT_AREA and all(r in LAND_ONLY_REASONS for r in ex)


def mad_outlier_flags(values, k=MAD_K):
    med = median(values)
    if med is None:
        return []
    mad = median([abs(v - med) for v in values])
    if not mad:
        return [False] * len(values)
    return [abs(v - med) > k * mad for v in values]


# ---- Phase 4.7 / 5A ----------------------------------------------------------
def area_tag(a1, a2):
    return ("Similar Built Area" if abs(a2 - a1) <= max(AREA_ABS_SQM, AREA_PCT * a1)
            else "Major Expansion")


LOT_EQ_DWELLINGS = (None, "single", "duplex")   # SKILL.md 5A: "on single-family/duplex homes"


def lot_eq_built(built, reg_lot):
    return abs(built - reg_lot) <= LOT_BUILT_TOL


def geometry_entry(geo):
    """Geometry value is either the registered lot (sqm) or {"lot": sqm, "dwelling": type}.
    dwelling: "single" | "duplex" | anything else (e.g. "multi"); absent = Category A/B house."""
    if isinstance(geo, dict):
        return geo["lot"], geo.get("dwelling")
    return geo, None


def year_built_regressions(deals):
    """Flag the later deal on the same (gush, parcel, sub_parcel) whose year_built is older than the
    max year_built of any earlier deal (pass ALL grouped deals, excluded ones included)."""
    by_parcel = defaultdict(list)
    for d in deals:
        by_parcel[(d["gush"], d["parcel"], d["sub_parcel"])].append(d)
    flagged = []
    for ds in by_parcel.values():
        ds.sort(key=lambda d: d["sale_date"])
        prior_max = 0
        for d in ds:
            yb = d["year_built"]
            if yb and prior_max and yb < prior_max:
                if F_YBR not in d["flags"]:
                    d["flags"].append(F_YBR)
                flagged.append(d)
            if yb:
                prior_max = max(prior_max, yb)
    return flagged


def part_tier(ps):
    return min(round(ps, 2), 1.0)


def make_pair(d1, d2):
    return {
        "key": (d1["gush"], d1["parcel"], d1["sub_parcel"]),
        "t1": d1["sale_date"], "t2": d2["sale_date"],
        "p1": d1["sale_value"], "p2": d2["sale_value"],
        "a1": d1["built_area_sqm"], "a2": d2["built_area_sqm"],
        "tier_match": part_tier(d1["part_sold"]) == part_tier(d2["part_sold"]),
        "ybr": F_YBR in d2["flags"] or (d1["year_built"] and d2["year_built"]
                                        and d2["year_built"] < d1["year_built"]),
        "area_tag": area_tag(d1["built_area_sqm"], d2["built_area_sqm"]),
        "span_yrs": years_between(d1["sale_date"], d2["sale_date"]),
    }


def repeat_sales_pairs(deals):
    """ALL (t1 < t2) pairs of valid deals on the same (gush, parcel, sub_parcel)
    (SKILL.md 4.7 'Match all repeat-sales pairs'), not only consecutive ones."""
    by_key = defaultdict(list)
    for d in deals:
        if d["valid"]:
            by_key[(d["gush"], d["parcel"], d["sub_parcel"])].append(d)
    pairs = []
    for ds in by_key.values():
        ds.sort(key=lambda d: d["sale_date"])
        for i, a in enumerate(ds):
            for b in ds[i + 1:]:
                pairs.append(make_pair(a, b))
    return pairs


# ---- Phase 6 -----------------------------------------------------------------
def m4_reasons(pair, valuation_date):
    """Return the list of failed M4 qualification conditions ([] = qualifies)."""
    fails = []
    if not pair["tier_match"]:
        fails.append("part_sold tier mismatch")
    if pair["area_tag"] != "Similar Built Area":
        fails.append("major expansion")
    if pair["ybr"]:
        fails.append(F_YBR)
    if pair["span_yrs"] < M4_MIN_SPAN_YRS:
        fails.append("span < 5.0 yrs")
    if months_between(pair["t2"], valuation_date) > M4_MAX_STALE_MONTHS:
        fails.append("t2 older than 24 months")
    return fails


def m4_qualifies(pair, valuation_date):
    return not m4_reasons(pair, valuation_date)


def m4_status(pairs, valuation_date):
    q = [p for p in pairs if m4_qualifies(p, valuation_date)]
    active = len(q) >= M4_MIN_PAIRS
    return {"active": active, "qualifying": q, "reference_only": [] if active else q}


def cooled_cagr(p1, t1, p2, r_time_t2_to_T, valuation_date):
    p2c = p2 * (1 + r_time_t2_to_T)
    return (p2c / p1) ** (1.0 / years_between(t1, valuation_date)) - 1


def density_tier(n_18m, n_36m):
    """SKILL.md 3 (c3): Dense = n >= 20 clean comparable deals in the last 18 months; Moderate = not
    Dense and n >= 6 in the last 36 months; Sparse = n < 6 in the last 36 months."""
    if n_18m > n_36m:
        raise ValueError("the 18-month count is a subset of the 36-month count")
    if n_18m >= DENSE_MIN_18M:
        return "dense"
    return "moderate" if n_36m >= MODERATE_MIN_36M else "sparse"


def proxy_trend_requirement(tier):
    """SKILL.md 3 / 5B (c3): proxy time-trend mandatory when Sparse, recommended when Moderate, else optional."""
    return {"sparse": "mandatory", "moderate": "recommended", "dense": "optional"}[tier]


def low_sample_warning(tier, n_recent_comps):
    """Low-Sample Confidence Warning: Sparse tier, or n = 1 (M1 needs >= 2) whatever the tier."""
    return tier == "sparse" or n_recent_comps < 2


def peer_price_role(user_approved, level_gap_material):
    """SKILL.md 5B Strict Separation (c3): neighbour / proxy deals give absolute price only after user
    approval as micro-market peers AND a settlement price-level check with no material gap."""
    return "price_peer" if user_approved and level_gap_material is False else "trend_only"


def active_methods(*, has_prior_sale, n_recent_comps, cohort_ok=False, cbs_available=False,
                   qualifying_pairs=0, category="A", verified_lot=False, n_clean=0,
                   max_vif=None, max_abs_r=None, rent_comps=False):
    """Method activation rules from the SKILL.md Method Catalog."""
    act = set()
    if n_recent_comps >= 2:
        act.add("M1")
    if has_prior_sale and cohort_ok:
        act.add("M2")
    if has_prior_sale and cbs_available:
        act.add("M3")
    if has_prior_sale and qualifying_pairs >= M4_MIN_PAIRS:
        act.add("M4")
    if category in ("A", "B") and verified_lot:
        act.add("M5")
    if n_clean >= 25 and max_vif is not None and max_vif < 5 and max_abs_r is not None and max_abs_r < 0.70:
        act.add("M6")
    if rent_comps:
        act.add("M7")
    return act


def reno_pass_through(reno_after_t0, model_captures_reno=()):
    """c4 (#1): default renovation_model.method_pass_through. A renovation after the subject's prior
    sale t0 is not in P0, so M2 / M3 add it in full and M4 adds half (repeat-sales CAGR already embeds
    normal upkeep); one before t0 is already priced in P0, which all three are anchored on. M6 / M7 add
    it unless their model captures it."""
    post = 1.0 if reno_after_t0 else 0.0
    out = {"comps": 1.0, "cohort": post, "cbs": post, "rs_long": 0.5 * post, "residual": 1.0,
           "hedonic": 1.0, "yield": 1.0}
    for m in model_captures_reno:
        if m not in ("hedonic", "yield"):
            raise ValueError("only hedonic / yield models can capture renovation: %r" % m)
        out[m] = 0.0
    return out


def default_macro(has_proxy_curve):
    """c4 (#8): mode selected on load. Base when a proxy curve exists; else CBS District, because without
    a proxy Base is CBS National, which M1 / M2 / M3 treat only as a sensitivity."""
    return "base" if has_proxy_curve else "district"


def base_macro_factor(r_national, r_proxy=None):
    """c4 (#8): Base mode period-to-latest factor r. CBS National alone without a proxy curve; else the
    equal-weight log blend of national and proxy (hedges proxy composition drift vs national
    under-reaction to the local segment)."""
    if r_proxy is None:
        return r_national
    return math.sqrt((1 + r_national) * (1 + r_proxy)) - 1


def renormalize(base_weights, active):
    tot = sum(w for m, w in base_weights.items() if m in active)
    return {m: (w / tot if m in active else 0.0) for m, w in base_weights.items()}


def lotv(methods):
    """methods: iterable of (w, mu, sigma) with sum(w) == 1."""
    methods = list(methods)
    mu = sum(w * m for w, m, _ in methods)
    within = sum(w * s * s for w, _, s in methods)
    between = sum(w * (m - mu) ** 2 for w, m, _ in methods)
    naive = math.sqrt(sum((w * s) ** 2 for w, _, s in methods))
    return {"mu": mu, "within": within, "between": between,
            "sigma_total": math.sqrt(within + between), "naive_se": naive}


def ci_bands(mu, sigma_total):
    return OrderedDict((k, (mu - z * sigma_total, mu + z * sigma_total)) for k, z in Z.items())


# ---- Phase 7 -----------------------------------------------------------------
def round_step(net_mu):
    if net_mu >= 3_000_000:
        return 50_000
    if net_mu >= 1_500_000:
        return 25_000
    return 10_000


def round_nearest(x, step):
    return math.floor(x / step + 0.5) * step


def buyer_bands(net_mu, elevated=False, rebuild_low=None):
    st = round_step(net_mu)
    o = BUYER_OPEN_ELEVATED if elevated else BUYER_OPEN_STANDARD
    walk_raw = net_mu * WALK_AWAY if rebuild_low is None else min(net_mu * WALK_AWAY, rebuild_low)
    walk = round_nearest(walk_raw, st)
    return {
        "step": st,
        "opening": (round_nearest(net_mu * o[0], st), round_nearest(net_mu * o[1], st)),
        "fair_close": (round_nearest(net_mu * FAIR_CLOSE[0], st), round_nearest(net_mu * FAIR_CLOSE[1], st)),
        "walk_away_raw": walk_raw,
        "walk_away": walk,
        "walk_away_above_ceiling": rebuild_low is not None and walk > rebuild_low,
        "walk_away_floor_to_ceiling": math.floor(walk_raw / st) * st,
    }


def seller_bands(net_mu):
    st = round_step(net_mu)
    return {
        "step": st,
        "listing_anchor": (round_nearest(net_mu * SELLER_ANCHOR[0], st), round_nearest(net_mu * SELLER_ANCHOR[1], st)),
        "closing": (round_nearest(net_mu * SELLER_CLOSE[0], st), round_nearest(net_mu * SELLER_CLOSE[1], st)),
        "floor": round_nearest(net_mu * SELLER_FLOOR, st),
    }


def normal_cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def ask_comparison(ask, mu, sigma_total, capex):
    net = mu - capex
    z = (ask - mu) / sigma_total
    return {"net_mu": net, "ask_minus_mu": ask - mu, "ask_pct": (ask - mu) / mu, "z": z,
            "percentile": normal_cdf(z), "ask_minus_net": ask - net, "all_in": ask + capex}


# ---- orchestration -----------------------------------------------------------
# ---- c5: input acquisition (Phase 3 caps / CBS, Phase 5B clusters) ----------
def cap_cross_check(row_values, cap, tol=CAP_TOL_NIS, min_rows=2):
    """SKILL.md Phase 3.1: >= min_rows rows of year Y at one common sale_value within tol of the
    fetched C_Y confirm it; otherwise re-check the source."""
    near = Counter(v for v in row_values if abs(v - cap) <= tol)
    if not near:
        return {"confirmed": False, "cluster_value": None, "n": 0}
    value, n = near.most_common(1)[0]
    return {"confirmed": n >= min_rows, "cluster_value": value, "n": n}


def cbs_labels_for_month(y, m):
    """Bi-monthly labels covering month m: label M covers M and M+1, so m is in labels m-1 and m."""
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    return ["%04d-%02d" % (py, pm), "%04d-%02d" % (y, m)]


def cbs_sale_index(series, sale_date):
    """Index level for a sale: mean of the existing labels that cover its month."""
    d = _d(sale_date)
    vals = [series[l] for l in cbs_labels_for_month(d.year, d.month) if l in series]
    return sum(vals) / len(vals)


def cbs_chain_link(district, national):
    """Extend a district series back with the national series; returns (merged, linked labels)."""
    d0 = min(district)
    linked = sorted(l for l in national if l < d0)
    merged = {l: district[d0] * national[l] / national[d0] for l in linked}
    merged.update(district)
    return merged, linked


def cbs_provisional(series, n=3):
    """Last n published labels (SKILL.md: approximately 3; follow CBS's own marking)."""
    return sorted(series)[-n:]


def proxy_cluster_id(gush, settlement_label, shared_gushes=()):
    """SKILL.md 5B: gush fixed effect, split by settlement label for a gush shared by two settlements."""
    return "%s:%s" % (gush, settlement_label) if gush in set(shared_gushes) else str(gush)


# ---- c6: proxy time-trend method (SKILL.md 5B, references §4) ----------------
PROXY_TRIM_K = 3.5             # drop |e| > 3.5 x 1.4826 x MAD
MAD_TO_SD = 1.4826


def proxy_nature_ok(natures, subject_natures):
    """Every nature of the grouped deal must be one of the subject's dwelling natures."""
    return bool(natures) and set(natures) <= set(subject_natures)


def semiannual_period(sale_date):
    d = _d(sale_date)
    return "%dH%d" % (d.year, 1 if d.month <= 6 else 2)


def merge_early_periods(counts, min_n):
    """Merge thin periods at the start of the window into one until it holds >= min_n deals;
    the latest period (T) is never merged. Returns {period: label used in the fit}."""
    ps = sorted(counts)
    out = {p: p for p in ps}
    group, total = [], 0
    for p in ps[:-1]:
        if group and total >= min_n:
            break
        group.append(p)
        total += counts[p]
    if len(group) > 1:
        label = "%s..%s" % (group[0], group[-1])
        for p in group:
            out[p] = label
    return out


def robust_trim(residuals, k=PROXY_TRIM_K):
    """Keep |e| <= k x 1.4826 x MAD(e) (MAD about the median); MAD == 0 keeps all.
    Returns (keep mask, trimmed count)."""
    med = median(residuals)
    mad = median([abs(e - med) for e in residuals]) * MAD_TO_SD
    keep = [True] * len(residuals) if not mad else [abs(e) <= k * mad for e in residuals]
    return keep, keep.count(False)


def precision_smooth(periods, gamma, cov):
    """references §4 steps 4-5: centred 3-period (2 at the ends) precision-weighted smoothing of the
    time effects, r_time(t -> T) on the smoothed curve with SE = sqrt(c' S c), c = w_T - w_t.
    periods ordered (first = base, gamma 0, SE 0); cov[p][q] = covariance of the time effects."""
    se = {p: math.sqrt(max(cov[p][p], 0.0)) for p in periods}
    prec = {p: 1.0 / se[p] ** 2 for p in periods if se[p] > 0}
    top = max(prec.values())
    prec = {p: prec.get(p, top) for p in periods}   # base period: largest precision of the others
    w = {}
    for i, p in enumerate(periods):
        win = periods[max(0, i - 1): i + 2]
        tot = sum(prec[q] for q in win)
        w[p] = {q: prec[q] / tot for q in win}
    T = periods[-1]
    out = {}
    for p in periods:
        c = defaultdict(float)
        for q, x in w[T].items():
            c[q] += x
        for q, x in w[p].items():
            c[q] -= x
        g = sum(x * gamma[q] for q, x in c.items())
        var = sum(c[a] * c[b] * cov[a][b] for a in c for b in c)
        out[p] = {"gamma_s": sum(x * gamma[q] for q, x in w[p].items()), "weights": w[p],
                  "r": math.exp(g) - 1, "se": math.sqrt(max(var, 0.0))}
    return out


def cluster_level_gap(alpha_c, alpha_subject):
    """references §4 step 8: price-level gap of a cluster vs the subject settlement's cluster."""
    return math.exp(alpha_c - alpha_subject) - 1


# ---- c7: dashboard Forest Plot label lanes (blueprint §2 Forest, Label Collision Avoidance) ----
LABEL_CHAR_W = 0.6   # label width ~ chars x font-size x 0.6 when no layout engine measures it
LABEL_GAP = 4        # minimum horizontal clearance between two labels in one lane (px)


def label_extent(text, x, font_size, anchor="start"):
    """Approximate (x0, x1) of an SVG <text> label from its anchor point."""
    w = len(text) * font_size * LABEL_CHAR_W
    x0 = x - w / 2 if anchor == "middle" else x - w if anchor == "end" else x
    return (x0, x0 + w)


def clamp_extent(x0, x1, plot_w):
    """Shift a label horizontally so it stays inside [0, plot_w] (never clipped by the viewBox)."""
    if x0 < 0:
        return (0.0, x1 - x0)
    if x1 > plot_w:
        return (x0 - (x1 - plot_w), float(plot_w))
    return (x0, x1)


def assign_label_lanes(extents, gap=LABEL_GAP):
    """Greedy first-fit: each label (in the given order) goes to the first lane where it clears every
    label already placed by >= gap, else a new lane. Returns the lane index per label."""
    lanes, out = [], []
    for x0, x1 in extents:
        li = next((i for i, lane in enumerate(lanes)
                   if all(x1 + gap <= a or x0 >= b + gap for a, b in lane)), None)
        if li is None:
            lanes.append([])
            li = len(lanes) - 1
        lanes[li].append((x0, x1))
        out.append(li)
    return out


def run_phase4(rows, *, scope, caps, valuation_date, expected_label, geometry=None,
               two_dwelling_parcels=(), verified_condo_keys=(), recent_since=None):
    """Run SKILL.md Phase 4 (+ Phase 5A sanity checks when geometry is given)."""
    raw_n = len(rows)
    ambiguous = identical_half_keys(rows)   # c5: before dedupe merges the identical rows
    unique, removed = dedup_rows(rows)
    primary_rows, audit_rows = apply_scope(unique, scope)
    label_counts, mislabeled = audit_labels(primary_rows, expected_label)
    deals = group_deals(primary_rows, caps)
    audit_deals = group_deals(audit_rows, caps) if audit_rows else []
    classify_half_shares(deals, two_dwelling_parcels, ambiguous)
    for d in deals:
        d["exclusions"] = exclusion_reasons(d, verified_condo=d["key"] in set(verified_condo_keys))
        d["valid"] = not d["exclusions"]
        d["land_reference"] = land_reference(d)
    year_built_regressions(deals)
    if geometry:
        for d in deals:
            geo = geometry.get((d["gush"], d["parcel"]))
            if geo is None:
                continue
            lot, dwelling = geometry_entry(geo)
            if dwelling in LOT_EQ_DWELLINGS and lot_eq_built(d["built_area_sqm"], lot):
                d["flags"].append(F_LOT_EQ_BUILT)
                d["exclude_from_land_regression"] = True
                d["excluded_uses"] = list(BUILT_AREA_USES)
    pairs = repeat_sales_pairs(deals)
    valid = [d for d in deals if d["valid"]]
    recent = [d for d in valid if d["unit"] == "whole"
              and (recent_since is None or d["sale_date"] >= recent_since)]
    return {
        "raw_rows": raw_n,
        "duplicates_removed": removed,
        "unique_rows": len(unique),
        "primary_rows": primary_rows,
        "audit_rows": audit_rows,
        "audit_deals": audit_deals,
        "audit_median": median([d["sale_value"] for d in audit_deals]),
        "label_counts": label_counts,
        "mislabeled": mislabeled,
        "deals": deals,
        "valid": valid,
        "excluded": [d for d in deals if not d["valid"]],
        "land_refs": [d for d in deals if d["land_reference"]],
        "built_area_audit": [d for d in deals if "excluded_uses" in d],
        "recent_whole": recent,
        "pairs": pairs,
        "m4": m4_status(pairs, valuation_date),
    }


def find(deals, gush, parcel, sale_date=None, sub_parcel=0):
    for d in deals:
        if (d["gush"], d["parcel"], d["sub_parcel"]) == (gush, parcel, sub_parcel) and \
                (sale_date is None or d["sale_date"] == sale_date):
            return d
    raise KeyError((gush, parcel, sub_parcel, sale_date))
