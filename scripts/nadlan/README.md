# nadlan.gov.il cross-check (bundled)

SKILL.md Phase 1 step 4: confirm the subject on nadlan.gov.il. The address must resolve to the same house, and
a deal on the subject's `(gush, parcel, sub_parcel)` must match at least two physical traits. Uses the GovMap
tool's environment (`bash scripts/govmap/setup.sh`, then `$GOVMAP_PY`).

## 1. Resolve the address: `nadlan_lookup.py`

```bash
"$GOVMAP_PY" <skill>/scripts/nadlan/nadlan_lookup.py nadlan.json --shots shots "<street> <number> <town>"
```

Per address, `nadlan.json` holds:
- `nadlan_address`: the record nadlan's API returns (`addr_id`, `house_num`, `entry_letr`, `street_name`,
  `setl_id` / `setl_name`, `polygon_id` = the building).
- `url`: the address's deals page.
- `map_png`: nadlan's map with the building outline and its house number.
- `deals_status`:
  - `visible`: the deals list rendered; its page text is in `deals_text`.
  - `needs_browser`: nadlan's anti-bot check (reCAPTCHA) kept the deals hidden from the headless browser.
    **The tool does not try to get past it.** Ask the user to open `url` in their own browser and paste
    the deal rows, or to say there are none. Or use the subject's rows from the Tax Authority export
    (Phase 2), which carries the same deals.
- `letter_variants`: when the plain number has no entry but `12א` / `12ב` exist. These go to the user as an
  address question; the tool never picks one.

About 30 seconds per address.

## 2. Compare: `crosscheck.py` (standard library)

```bash
python3 <skill>/scripts/nadlan/crosscheck.py subject.json --nadlan nadlan.json --deals deals.json --write
```

`deals.json` is a list of rows: `{"date", "gush", "parcel", "sub_parcel", "built_sqm", "rooms",
"year_built", "price", "source"}` (nulls allowed). The script:
- checks the address: house number, entry letter and settlement against `nadlan_address`;
- compares each deal on the subject's parcel: built area within max(10 m², 10 %), rooms within 0.5, year
  built within 2 years (or inside the subject's year `range` ± 1);
- writes `cross_checks.nadlan` (`status`, `verdict` = `pass` / `fail` / `insufficient`, `best_match`) into
  `subject.json`. `scripts/validate_subject.py` then enforces it at Gate 1.

When the subject has no deals at all (common for a house that has not sold), set `status: "no_deals"` with
the `source` of that finding, for example "user: the nadlan page lists no sale deals" or "Tax Authority
export 2011–2026: no rows for the parcel".
