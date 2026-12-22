"""The estimate.json contract: the example inlined in agent prompts, plus the validator."""
import datetime as dt
import json
import math
import os
import re

EXAMPLE_ESTIMATE = {
    "target_id": "mkt-0000-00-2026-01-01",
    "valuation_date": "2026-01-01",
    "mu": 4500000,
    "sigma_total": 380000,
    "bands": {"68": [4120000, 4880000], "80": [4010000, 4990000], "95": [3760000, 5240000]},
    "methods": [
        {"id": "M1", "weight": 0.5, "mu": 4450000},
        {"id": "M2", "weight": 0.3, "mu": 4550000},
        {"id": "M3", "weight": 0.2, "mu": 4560000},
    ],
    "n_recent_comps": 7,
    "density_tier": "moderate",
    "assumptions": ["Interior condition assumed average."],
    "flags": [],
    "time_index": {"source": "CBS", "periods_used": ["2025-11", "2025-12"]},
    "orthophoto_year": 2025,
    "sources_used": ["bundle exports", "CBS index", "GovMap"],
    "exposure": {"saw_subject_price": False, "note": ""},
}

_METHOD_IDS = {"M%d" % i for i in range(1, 8)}
_TIERS = {"dense", "moderate", "sparse"}
_BAND_KEYS = ("68", "80", "95")


def _num(x):
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return False
    try:
        return math.isfinite(x)
    except OverflowError:  # int too large for a float
        return False


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _date(s, fmt):
    if not isinstance(s, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}" + (r"-[0-9]{2}" if fmt == "d" else ""), s):
        return False
    try:
        dt.date(int(s[:4]), int(s[5:7]), int(s[8:10]) if fmt == "d" else 1)
    except ValueError:
        return False
    return True


def _str_list(x):
    return isinstance(x, list) and all(isinstance(i, str) for i in x)


def validate_estimate(obj, target_id):
    """Return a list of problems with an estimate.json object; empty means valid."""
    if not isinstance(obj, dict):
        return ["estimate is not a JSON object"]
    errs = []
    for k in EXAMPLE_ESTIMATE:
        if k not in obj:
            errs.append("missing key: %s" % k)
    if "target_id" in obj and obj["target_id"] != target_id:
        errs.append("target_id mismatch: %r != %r" % (obj["target_id"], target_id))
    if "valuation_date" in obj and not _date(obj["valuation_date"], "d"):
        errs.append("valuation_date must be YYYY-MM-DD")
    mu, sigma = obj.get("mu"), obj.get("sigma_total")
    mu_ok = _num(mu) and mu > 0
    if "mu" in obj and not mu_ok:
        errs.append("mu must be a number > 0")
    if "sigma_total" in obj and not (_num(sigma) and sigma > 0):
        errs.append("sigma_total must be a number > 0")
    if "bands" in obj:
        b = obj["bands"]
        parsed = {}
        if not isinstance(b, dict) or set(b) != set(_BAND_KEYS):
            errs.append("bands must have exactly keys 68, 80, 95")
        else:
            for k in _BAND_KEYS:
                v = b[k]
                if not (isinstance(v, list) and len(v) == 2 and all(_num(x) for x in v)):
                    errs.append("bands.%s must be [lo, hi] numbers" % k)
                elif mu_ok and not v[0] < mu < v[1]:
                    errs.append("bands.%s must satisfy lo < mu < hi" % k)
                else:
                    parsed[k] = v
            if len(parsed) == 3 and not (parsed["95"][0] <= parsed["80"][0] <= parsed["68"][0]
                                         and parsed["68"][1] <= parsed["80"][1] <= parsed["95"][1]):
                errs.append("bands must nest: 68 within 80 within 95")
    if "methods" in obj:
        m = obj["methods"]
        if not isinstance(m, list) or not m:
            errs.append("methods must be a non-empty list")
        else:
            ok = True
            for i, e in enumerate(m):
                if not (isinstance(e, dict) and _num(e.get("weight")) and _num(e.get("mu"))
                        and isinstance(e.get("id"), str)):
                    errs.append("methods[%d] must be {id, weight, mu}" % i)
                    ok = False
                elif e["id"] not in _METHOD_IDS and not (e["id"] == "NAIVE" and len(m) == 1):
                    errs.append("methods[%d].id invalid: %r" % (i, e["id"]))
                    ok = False
            if ok and any(e["weight"] < 0 or e["mu"] <= 0 for e in m):
                errs.append("methods weight must be >= 0 and mu > 0")
                ok = False
            if ok and abs(sum(e["weight"] for e in m) - 1) > 0.01:
                errs.append("methods weights must sum to 1 +/- 0.01")
    if "n_recent_comps" in obj and not (_int(obj["n_recent_comps"]) and obj["n_recent_comps"] >= 0):
        errs.append("n_recent_comps must be an int >= 0")
    if "density_tier" in obj and obj["density_tier"] not in _TIERS:
        errs.append("density_tier must be one of dense, moderate, sparse")
    for k in ("assumptions", "flags", "sources_used"):
        if k in obj and not _str_list(obj[k]):
            errs.append("%s must be a list of strings" % k)
    if "time_index" in obj:
        t = obj["time_index"]
        if not (isinstance(t, dict) and isinstance(t.get("source"), str)
                and isinstance(t.get("periods_used"), list)
                and all(_date(p, "m") for p in t["periods_used"])):
            errs.append("time_index must be {source: str, periods_used: [YYYY-MM, ...]}")
        elif "local_check" in t and t["local_check"] is not None and not (
                isinstance(t["local_check"], dict) and isinstance(t["local_check"].get("verdict"), str)):
            errs.append("time_index.local_check must be an object with a string verdict")
    if "orthophoto_year" in obj and obj["orthophoto_year"] is not None and not _int(obj["orthophoto_year"]):
        errs.append("orthophoto_year must be an int or null")
    if "exposure" in obj:
        x = obj["exposure"]
        if not (isinstance(x, dict) and isinstance(x.get("saw_subject_price"), bool)
                and isinstance(x.get("note"), str)):
            errs.append("exposure must be {saw_subject_price: bool, note: str}")
    return errs


def load_estimate(path):
    """Read an estimate.json; return (obj, []) or (None, [reason])."""
    if not os.path.exists(path):
        return None, ["missing"]
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh), []
    except (ValueError, OSError) as exc:
        return None, ["bad json: %s" % exc]
