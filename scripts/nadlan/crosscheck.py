#!/usr/bin/env python3
"""Phase 1 step 4: cross-check the subject against nadlan.gov.il / Tax Authority deal rows (standard library only).

Usage:
  python3 scripts/nadlan/crosscheck.py subject.json [--nadlan nadlan.json] [--deals deals.json] [--write]

--nadlan  output of scripts/nadlan/nadlan_lookup.py (the subject's address entry is matched by house number)
--deals   JSON list of deal rows for the subject's address or parcel, from the nadlan page (pasted by the user)
          or the Tax Authority export: {"date", "gush", "parcel", "sub_parcel", "built_sqm", "rooms",
          "year_built", "price", "source"}; missing fields may be null
--write   store the result in subject.json under cross_checks.nadlan (otherwise print it)

Verdict (SKILL.md Phase 1 step 4: parcel ID plus at least two physical traits):
  pass          a deal on the subject's (gush, parcel[, sub_parcel]) matches >= 2 traits
  fail          deals on the subject's parcel exist but none matches >= 2 traits -> raise it with the user
  insufficient  no deal on the parcel, or too few traits on either side to compare
Trait tolerances: built area within max(10 m2, 10 %); rooms within 0.5; year built within 2 years (or inside the
subject's year range widened by 1). The address part compares house number, entry letter and settlement.
"""
import json
import re
import sys

TRAITS = ("built_sqm", "rooms", "year_built")


def norm_town(s):
    return re.sub(r"[\s\-–־]+", "", s or "")


def split_number(s):
    """'36' -> ('36', ''), '38א' -> ('38', 'א'), None -> (None, '')."""
    m = re.match(r"\s*(\d+)\s*([א-ת]?)", str(s or ""))
    return (m.group(1), m.group(2)) if m else (None, "")


def fval(subject, *path):
    cur = subject
    for k in path:
        cur = (cur or {}).get(k)
    if isinstance(cur, dict):
        return cur.get("value"), cur.get("range")
    return cur, None


def trait_match(name, subj, subj_range, deal):
    if subj is None or deal is None:
        return None
    if name == "built_sqm":
        return abs(float(deal) - float(subj)) <= max(10.0, 0.10 * float(subj))
    if name == "rooms":
        return abs(float(deal) - float(subj)) <= 0.5
    if name == "year_built":
        if subj_range:
            return subj_range[0] - 1 <= int(deal) <= subj_range[1] + 1
        return abs(int(deal) - int(subj)) <= 2
    return None


def subject_house_number(subject):
    """House number + letter: the number on site if recorded, else the last number in the given address."""
    a = subject.get("address") or {}
    if a.get("number_on_site"):
        return split_number(a["number_on_site"])
    nums = re.findall(r"\d+\s*[א-ת]?(?![א-ת])", a.get("given_by_user") or "")
    return split_number(nums[-1]) if nums else (None, "")


def address_check(subject, nadlan_rec):
    if not nadlan_rec:
        return None
    num, letter = subject_house_number(subject)
    given = (subject.get("address") or {}).get("given_by_user") or ""
    town = norm_town(given.split(",")[-1]) if "," in given else norm_town(given)
    setl = norm_town(nadlan_rec.get("setl_name"))
    return {
        "nadlan": nadlan_rec,
        "house_num_ok": num is not None and num == str(nadlan_rec.get("house_num")),
        "letter_ok": (letter or "") == (nadlan_rec.get("entry_letr") or ""),
        "settlement_ok": bool(setl) and bool(town) and (setl in town or town in setl),
    }


def crosscheck(subject, nadlan=None, deals=None):
    g, _ = fval(subject, "identity", "gush"); p, _ = fval(subject, "identity", "parcel")
    sp, _ = fval(subject, "identity", "sub_parcel")
    subj = {t: fval(subject, "physical", t) for t in TRAITS}
    rec = None
    for r in nadlan or []:
        if r.get("nadlan_address"):
            rec = r; break
    out = {"address": address_check(subject, rec and rec["nadlan_address"]),
           "url": rec and rec.get("url"), "deals_status": rec and rec.get("deals_status")}
    on_parcel = [d for d in deals or [] if str(d.get("gush")) == str(g) and str(d.get("parcel")) == str(p)
                 and (sp is None or d.get("sub_parcel") in (None, sp) or str(d.get("sub_parcel")) == str(sp))]
    best = None
    for d in on_parcel:
        res = {t: trait_match(t, subj[t][0], subj[t][1], d.get(t)) for t in TRAITS}
        m = [t for t, v in res.items() if v is True]
        x = [t for t, v in res.items() if v is False]
        cand = {"deal": d, "traits_matched": m, "traits_mismatched": x}
        if best is None or len(m) > len(best["traits_matched"]):
            best = cand
    out["deals_considered"] = len(deals or [])
    out["deals_on_subject_parcel"] = len(on_parcel)
    out["best_match"] = best
    compared = len(best["traits_matched"]) + len(best["traits_mismatched"]) if best else 0
    if best and len(best["traits_matched"]) >= 2:
        verdict = "pass"
    elif best and best["traits_mismatched"] and compared >= 2:
        verdict = "fail"
    else:
        verdict = "insufficient"
    out["verdict"] = verdict
    if deals is None:
        out["status"] = "address_only" if out["address"] else "pending"
    else:
        out["status"] = "done"
    return out


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip()); return 0 if argv else 2
    a = list(argv); write = "--write" in a
    if write: a.remove("--write")
    opts = {}
    for flag in ("--nadlan", "--deals"):
        if flag in a:
            i = a.index(flag)
            if i + 1 >= len(a): print(__doc__.strip()); return 2
            opts[flag] = a[i + 1]; del a[i:i + 2]
    if len(a) != 1:
        print(__doc__.strip()); return 2
    path = a[0]
    subject = json.load(open(path, encoding="utf-8"))
    nad = json.load(open(opts["--nadlan"], encoding="utf-8")) if "--nadlan" in opts else None
    deals = json.load(open(opts["--deals"], encoding="utf-8")) if "--deals" in opts else None
    res = crosscheck(subject, nad, deals)
    if write:
        subject.setdefault("cross_checks", {})["nadlan"] = res
        json.dump(subject, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
