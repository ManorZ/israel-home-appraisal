"""Time-honest masking of corpus rows for a backtest target, plus a leak guard."""


class LeakError(ValueError):
    """Raised when rows handed to an agent contain data the mask should have removed."""


def _key(r):
    return (r["gush"], r["parcel"], r.get("sub_parcel", 0), r["sale_date"])


def _check_mode(mode):
    if mode not in ("past", "loo"):
        raise ValueError("unknown mask mode %r (expected 'past' or 'loo')" % (mode,))


def mask_rows(rows, target, mode="past"):
    """past: keep rows with sale_date < target date (drops same-day deals and the future).
    loo: drop only the target's own grouped deal (gush, parcel, sub_parcel, sale_date)."""
    _check_mode(mode)
    if mode == "past":
        d = target["sale_date"]
        return [r for r in rows if r["sale_date"] < d]
    tk = _key(target)
    return [r for r in rows if _key(r) != tk]


def assert_no_leak(rows, target, mode="past"):
    _check_mode(mode)
    tk = _key(target)
    for r in rows:
        if _key(r) == tk:
            raise LeakError("target deal %s present in masked rows" % (tk,))
        if mode == "past" and r["sale_date"] >= target["sale_date"]:
            raise LeakError("row %s dated on/after target date %s"
                            % (r.get("row_id", _key(r)), target["sale_date"]))
