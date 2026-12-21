#!/usr/bin/env python3
"""Validate a Phase 1 / 5A subject record (subject.json) against references/adapters_and_schema.md §2A.

Usage: python3 scripts/validate_subject.py subject.json
Exit 0 = valid (warnings may still print), 1 = errors, 2 = usage / unreadable file. Standard library only.

The rules restate SKILL.md (Phase 1 address/parcel check and Gate 1, Phase 5A dwelling-count check and
unverified lot split); if they ever differ, SKILL.md wins.
"""
import json
import sys

TIERS = {"verified_doc", "user_observed", "broker_verbal", "user_estimate"}
STATUSES = {"confirmed", "pending", "assumed"}
CATEGORIES = {"detached", "duplex", "condo", "garden_apt", "penthouse", "plot"}
LOT_METHODS = {"whole", "equal_split", "measured", "registry"}
CONFLICT_CODES = {"ADDRESS_PARCEL_MISMATCH", "DWELLING_COUNT_CONFLICT"}
NADLAN_STATUSES = {"pending", "address_only", "done", "no_deals", "waived_by_user"}
NADLAN_VERDICTS = {"pass", "fail", "insufficient"}
SPLIT_DOC_WORDS = ("נסח טאבו", "הסכם שיתוף", "tabu", "co-ownership")

IDENTITY_FIELDS = ("gush", "sub_gush", "parcel", "sub_parcel", "registered_lot_sqm", "cadastre_status")
PHYSICAL_FIELDS = ("built_sqm", "rooms", "year_built")


def check_field(path, f, errors):
    """A field object: {value, status, provenance, source}."""
    if not isinstance(f, dict):
        errors.append(f"{path}: must be an object with value/status/provenance/source")
        return
    st, prov, val = f.get("status"), f.get("provenance"), f.get("value")
    if st not in STATUSES:
        errors.append(f"{path}.status: {st!r} not in {sorted(STATUSES)}")
    if prov is not None and prov not in TIERS:
        errors.append(f"{path}.provenance: {prov!r} not a provenance tier {sorted(TIERS)}")
    if st == "confirmed" and (val is None or prov is None):
        errors.append(f"{path}: confirmed needs a value and a provenance")
    if st == "pending" and val is not None:
        errors.append(f"{path}: pending must have value null (put candidates in open_questions / conflicts)")
    if st == "assumed" and prov != "user_estimate":
        errors.append(f"{path}: assumed values are tagged user_estimate (got {prov!r})")
    if not f.get("source"):
        errors.append(f"{path}.source: say where the value came from (e.g. govmap_card, user, tabu)")


def validate(rec):
    errors, warnings = [], []
    if rec.get("schema_version") != "subject_record/1":
        errors.append("schema_version must be 'subject_record/1'")
    ident = rec.get("identity") or {}
    for k in IDENTITY_FIELDS:
        check_field(f"identity.{k}", ident.get(k), errors)
    cat = rec.get("property_category")
    check_field("property_category", cat, errors)
    if isinstance(cat, dict) and cat.get("value") is not None and cat.get("value") not in CATEGORIES:
        errors.append(f"property_category.value: {cat.get('value')!r} not in {sorted(CATEGORIES)}")
    dw = rec.get("dwellings_on_parcel")
    check_field("dwellings_on_parcel", dw, errors)
    lot = rec.get("lot_share_sqm")
    check_field("lot_share_sqm", lot, errors)
    phys = rec.get("physical") or {}
    for k in PHYSICAL_FIELDS:
        check_field(f"physical.{k}", phys.get(k), errors)

    dd = " ".join(rec.get("dd_items") or [])
    conflicts = rec.get("conflicts") or []
    for i, c in enumerate(conflicts):
        if c.get("code") not in CONFLICT_CODES:
            errors.append(f"conflicts[{i}].code: {c.get('code')!r} not in {sorted(CONFLICT_CODES)}")
        if c.get("status") not in ("open", "resolved"):
            errors.append(f"conflicts[{i}].status must be open or resolved")
        if len(c.get("evidence") or []) < 2:
            errors.append(f"conflicts[{i}]: list at least two pieces of evidence, each with its source")
        if c.get("status") == "resolved" and c.get("resolved_by") not in ("user", "document"):
            errors.append(f"conflicts[{i}]: a conflict is resolved by the user or a document, never by inference")
    open_codes = {c.get("code") for c in conflicts if c.get("status") == "open"}
    if open_codes and not rec.get("open_questions"):
        errors.append("open conflicts need the question to the user in open_questions")

    # Lot share rules (SKILL.md Phase 5A; references/govmap_reading.md §4)
    if isinstance(lot, dict) and isinstance(dw, dict):
        lv, method = lot.get("value"), lot.get("method")
        if method is not None and method not in LOT_METHODS:
            errors.append(f"lot_share_sqm.method: {method!r} not in {sorted(LOT_METHODS)}")
        if "DWELLING_COUNT_CONFLICT" in open_codes and lot.get("status") != "pending":
            errors.append("lot_share_sqm must stay pending while a DWELLING_COUNT_CONFLICT is open")
        if dw.get("status") == "pending" and lot.get("status") != "pending" and method != "whole":
            errors.append("lot_share_sqm cannot be set before dwellings_on_parcel is known")
        if method in ("equal_split", "measured") and lot.get("provenance") == "verified_doc":
            errors.append("an equal or measured split is not a registry fact: use method 'registry' with verified_doc, "
                          "or tag it user_estimate")
        if method in ("equal_split", "measured") and lot.get("status") == "confirmed":
            errors.append("an equal or measured split without נסח טאבו / הסכם שיתוף is assumed, not confirmed")
        if lot.get("status") == "assumed" and lv is not None:
            sens = [s.get("lot_sqm") for s in (lot.get("sensitivity") or []) if isinstance(s, dict)]
            if not (any(x is not None and x < lv for x in sens) and any(x is not None and x > lv for x in sens)):
                errors.append("assumed lot share needs a sensitivity with at least one smaller and one larger share")
            if not any(w in dd for w in SPLIT_DOC_WORDS):
                errors.append("assumed lot share needs a dd_items entry to confirm the split (נסח טאבו / הסכם שיתוף)")
        reg = (ident.get("registered_lot_sqm") or {}).get("value")
        if reg is not None and lv is not None and lv > reg + 0.5:
            errors.append(f"lot_share_sqm {lv} exceeds the registered parcel area {reg}")
        if dw.get("value") == 1 and method == "equal_split":
            errors.append("equal_split with a single dwelling: use method 'whole'")

    # Boundary check (SKILL.md Phase 1 critical boundary check)
    for i, b in enumerate((rec.get("boundary_check") or {}).get("gushim") or []):
        if b.get("needs_review") and not b.get("user_decision"):
            warnings.append(f"boundary_check.gushim[{i}] (gush {b.get('gush')}) needs review: record the user's "
                            "decision on included / excluded parcel ranges")

    # nadlan.gov.il cross-check (SKILL.md Phase 1 step 4)
    nad = (rec.get("cross_checks") or {}).get("nadlan")
    nad_ok = False
    if nad is not None:
        st = nad.get("status")
        if st not in NADLAN_STATUSES:
            errors.append(f"cross_checks.nadlan.status: {st!r} not in {sorted(NADLAN_STATUSES)}")
        if st == "done" and nad.get("verdict") not in NADLAN_VERDICTS:
            errors.append(f"cross_checks.nadlan.verdict: {nad.get('verdict')!r} not in {sorted(NADLAN_VERDICTS)}")
        if st in ("no_deals", "waived_by_user") and not nad.get("source"):
            errors.append("cross_checks.nadlan: say who established no_deals / the waiver in 'source'")
        addr = nad.get("address") or {}
        bad = [k for k in ("house_num_ok", "letter_ok", "settlement_ok") if addr.get(k) is False]
        if bad and "ADDRESS_PARCEL_MISMATCH" not in {c.get("code") for c in conflicts}:
            errors.append(f"cross_checks.nadlan address disagrees ({', '.join(bad)}): record an ADDRESS_PARCEL_MISMATCH")
        if st == "done" and nad.get("verdict") == "fail":
            warnings.append("cross_checks.nadlan verdict fail: the subject's traits do not match its parcel's deals; "
                            "raise it with the user")
        nad_ok = (st in ("no_deals", "waived_by_user") or (st == "done" and nad.get("verdict") == "pass")) and not bad

    # Gate 1
    blockers = rec.get("gate1_blockers")
    if blockers is not None and not isinstance(blockers, list):
        errors.append("gate1_blockers must be a list of strings")
    if rec.get("gate1_passed") and blockers:
        errors.append("gate1_passed with gate1_blockers still listed")
    if not rec.get("gate1_passed") and not blockers and not rec.get("open_questions"):
        warnings.append("gate1_passed is false but neither gate1_blockers nor open_questions says why")
    if rec.get("gate1_passed"):
        for k in ("gush", "parcel"):
            if (ident.get(k) or {}).get("status") != "confirmed":
                errors.append(f"gate1_passed with identity.{k} not confirmed")
        if "ADDRESS_PARCEL_MISMATCH" in open_codes:
            errors.append("gate1_passed with an open ADDRESS_PARCEL_MISMATCH: the user must resolve it first")
        if not nad_ok:
            errors.append("gate1_passed without a completed nadlan cross-check (cross_checks.nadlan: done + pass, "
                          "no_deals, or waived_by_user, with the address matching)")
        for i, b in enumerate((rec.get("boundary_check") or {}).get("gushim") or []):
            if b.get("needs_review") and not b.get("user_decision"):
                errors.append(f"gate1_passed with boundary_check.gushim[{i}] unreviewed")
    return errors, warnings


def main(argv):
    if argv in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[2])
        return 2
    try:
        with open(argv[0], encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, ValueError) as ex:
        print(f"cannot read {argv[0]}: {ex}")
        return 2
    errors, warnings = validate(rec)
    for w in warnings:
        print("WARN ", w)
    for e in errors:
        print("ERROR", e)
    print("OK" if not errors else f"{len(errors)} error(s)")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
