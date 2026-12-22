# Normalized Data Contracts & Pluggable MCP Adapters

This specification decouples **data acquisition** (manual user upload/prompts today, MCP servers or scrapers tomorrow) from **forensic cleaning, valuation math, and dashboard rendering** in `SKILL.md`.

Every external call implements a uniform envelope:
- `mode`: `"manual"` | `"web_search"` | `"mcp"` | `"api"` | `"scraper"`
- `fetched_at`: ISO-8601 timestamp
- `source_label`: Human-readable attribution (e.g., `"secapp.taxes.gov.il export"`, `"govmap.gov.il"`, `"cbs.gov.il API"`)
- `confidence`: `"official"` | `"user_entered"` | `"visual_estimate"` | `"heuristic"`
- `provenance` *(for subject qualitative claims, renovations, defects, permits, and CapEx quotes)*: `"verified_doc"` | `"user_observed"` | `"broker_verbal"` | `"user_estimate"`

---

## 1. Adapter Interface Contracts

### 1.1 `resolve_parcel`
- **Input:** `{ address?: string, gush?: number, parcel?: number, sub_parcel?: number }`
- **Output:**
  ```json
  {
    "gush": 0,
    "parcel": 0,
    "sub_parcel": 0,
    "settlement_name": "",
    "district": "jerusalem|north|haifa|central|tel_aviv|south",
    "local_committee": "",
    "primary_gush_scopes": [
      { "gush": 0, "include_parcels": "all | range[]", "exclude_parcels": "range[]", "zone_label": "" }
    ],
    "excluded_neighbor_scopes": [
      { "gush": 0, "exclude_label": "", "reason": "cross_settlement_boundary" }
    ],
    "boundary_check": [
      { "gush": 0, "authorities_interior": { "<authority>": 0 }, "neighbourhoods_interior": {}, "authorities_at_edges_only": [], "crosses_authority": false, "needs_review": false, "frame": "path/to/gush_<g>_panel.png" }
    ]
  }
  ```
- **Manual fallback:** Guided prompt on `https://www.govmap.gov.il` (`חלקות` layer) + cross-check on `https://www.nadlan.gov.il`.
- **Bundled tool:** `scripts/govmap/govmap_parcels.py`: `addr:` items resolve address → parcel; `gush:` items sample the local-authority (`רשויות מקומיות`) and neighbourhood (`שכונות`) layers inside each gush to fill `boundary_check`. Interior samples only; the authority layer is not fully statutory, so `crosses_authority` or `needs_review` goes to the user, who sets the include/exclude scopes.
- **Future MCP/API hook:** GovMap search/parcel API (`api.govmap.gov.il`) + spatial polygon intersection against CBS municipal-boundary shapefile.

### 1.2 `fetch_tax_deals`
- **Input:** `{ gush_list: number[], date_from: "YYYY-MM-DD", date_to: "YYYY-MM-DD", property_filter: "residential_all|all_types", source_role: "primary|trend_proxy" }`
- **Output:** Array of raw normalized rows matching exact Tax Authority fields:
  ```json
  {
    "source_file": "",
    "source_role": "primary|trend_proxy",
    "gush_raw": "",
    "gush": 0,
    "parcel": 0,
    "sub_parcel": 0,
    "sale_date": "YYYY-MM-DD",
    "declared_consideration": 0,
    "sale_value": 0,
    "asset_nature": "",
    "part_sold": 1.0,
    "settlement_label_raw": "",
    "year_built": 0,
    "built_area_sqm": 0,
    "rooms": 0
  }
  ```
- **Critical rule:** Never filter by `settlement_label_raw` during extraction. Query strictly by `gush` number.
- **Export format:** the secapp `.xls` download is usually an HTML table (UTF-8 with BOM), not a spreadsheet: parse it as HTML (one header row, then 10 cells per row in the order `גוש חלקה`, `יום מכירה`, `תמורה מוצהרת בש"ח`, `שווי מכירה בש"ח`, `מהות`, `חלק נמכר`, `ישוב`, `שנת בניה`, `שטח`, `חדרים`). The key cell reads `GGGGGG-PPPP-SSS-SS` → `gush`, `parcel`, `sub_parcel` (zero-padded; the 2-digit suffix stays only in `gush_raw`); dates are `dd/mm/yyyy`, money has thousands commas, empty numeric cells read as 0. Use a spreadsheet reader only when the file really is `.xls`/`.xlsx`.
- **Live source:** `scripts/over/over_deals.py deals` (public over.org.il API, a Tax Authority mirror through mid-September 2026) returns exactly these rows (`source_file: "over.org.il"`); `nearby-gushim` gives the `gush_list` around the subject. The same data is available interactively through the over.org.il MCP servers (`https://www.over.org.il/deals/mcp`, `https://www.over.org.il/nadlan/mcp`, OAuth or an API key).
- **Future MCP/API hook:** Automated scraper/MCP wrapper for `secapp.taxes.gov.il` (respecting rate limits & terms) or pre-downloaded local Parquet/CSV archive.

### 1.3 `fetch_parcel_geometry` (Required for Houses/Duplexes/Plots)
- **Input:** `{ parcels: Array<{ gush: number, parcel: number }> }`
- **Output:**
  ```json
  {
    "gush": 0,
    "parcel": 0,
    "sub_gush": 0,
    "registered_lot_sqm": 0,
    "cadastre_status": "settled|unsettled|in_process",
    "orthophoto_year": 0,
    "observed_dwellings": 1,
    "unit_lot_sqm_est": 0,
    "lot_split_method": "whole|equal_half|measured|unknown",
    "visual_flags": ["corner", "pool", "open_view", "accessory_structure", "post_sale_construction"]
  }
  ```
- **Manual fallback:** User clicks polygon inside GovMap `חלקות` layer, copies card text, and checks aerial imagery (`תצ"א`).
- **Future MCP/API hook:** Official Survey of Israel (`מפ"י`) `PARCEL_ALL` / Parquet layer lookup via GeoPandas, returning exact `registered_lot_sqm` + polygon geometry automatically (with optional imagery inspection for dwelling count).

### 1.4 `fetch_statutory_params`
- **Input:** `{ valuation_date: "YYYY-MM-DD", transaction_years: number[] }`
- **Output:**
  ```json
  {
    "vat_rate": 0.0,
    "vat_effective_date": "YYYY-MM-DD",
    "mas_shevach_single_home_caps": {
      "YYYY": { "ceiling_nis": 0, "source_url": "", "export_confirmed": false }
    }
  }
  ```
- **Manual / Web hook:** Search official Israeli Tax Authority / Kol Zchut publications for the relevant years; store exact citation URLs.
- **Export cross-check:** set `export_confirmed` to true when two or more export rows of that year share one `sale_value` within 1,000 NIS of `ceiling_nis` (SKILL.md Phase 3); otherwise re-check the source before the cap-split detector relies on it.

### 1.5 `fetch_cbs_index`
- **Input:** `{ district: string, start_month: "YYYY-MM", end_month: "YYYY-MM" }`
- **Output:**
  ```json
  {
    "series_national": [{ "period": "YYYY-MM", "index": 0.0, "provisional": false }],
    "series_district": [{ "period": "YYYY-MM", "index": 0.0, "provisional": false, "chain_linked": false }],
    "peak_period_national": "YYYY-MM",
    "peak_period_district": "YYYY-MM",
    "pct_from_peak_national": 0.0,
    "pct_from_peak_district": 0.0,
    "yoy_national": 0.0,
    "yoy_district": 0.0
  }
  ```
- **Critical rule:** Store the **full period-by-period series** covering every comparable transaction date so M1/M2 compute exact `r_time(t_comp -> t_latest) = index(t_latest) / index(t_comp) - 1` (never flat per-year haircuts). Track national and district peaks separately.
- **CBS API (preferred; verify live, endpoints and series codes can change):** `https://api.cbs.gov.il/index/data/price?id=<code>&format=json&download=false&startPeriod=MM-YYYY&endPeriod=MM-YYYY&PageSize=1000`. Find the codes in the catalog (`https://api.cbs.gov.il/index/catalog/chapter?id=aa`, then its subject ids): one national housing price series and six district series (`ירושלים`, `צפון`, `חיפה`, `מרכז`, `תל אביב`, `דרום`). Check the response shape before parsing (when last checked, values sat under `month[0].date[]` as `year`, `month`, `currBase.value`). Fall back to web search or a user-downloaded series file when the API is unreachable.
- **Chain-linking:** district series start later than national. For a period `t` before the first district value `d0`, use `district(d0) × national(t) / national(d0)` and set `"chain_linked": true` on that entry, so the dashboard can label it.
- **Bi-monthly convention:** a value labeled month M covers months M and M+1. A sale in month m maps to the mean of the labels covering it (m−1 and m; only the existing one at a series edge), and that mean is `index(t_comp)`.
- **Future MCP/API hook:** MCP wrapper around the CBS price-index API above (`api.cbs.gov.il`). Flag as provisional the last 3 published values (approximately; follow CBS's own provisional marking).

### 1.6 `fetch_planning_zoning` & `fetch_tabu_extract` (Due Diligence & Rights)
- **Output:**
  ```json
  {
    "permitted_built_sqm": null,
    "mamad_present": null,
    "open_zoning_changes": [],
    "building_violations_noted": [],
    "ownership_type": "tabu_private|ila_lease|housing_company|unknown",
    "shared_parcel_agreement": null,
    "liens_or_warnings": []
  }
  ```
- **Future MCP/API hook:** Mavat (`mavat.iplan.gov.il`) / local committee GIS MCP + PDF parser for user-uploaded `נסח טאבו`.

---

## 2. Canonical `appraisal_bundle.json` Schema (Input to Dashboard Generator)

The Phase 8 HTML dashboard generator consumes **one single normalized JSON object** (`APPRAISAL_BUNDLE`) embedded inline inside `<script>`. No domain-specific numbers may live outside this object:

```json
{
  "meta": {
    "title": "",
    "lang": "he",
    "dir": "rtl",
    "valuation_date": "YYYY-MM-DD",
    "user_role": "buyer|seller|market_check",
    "currency": "ILS",
    "property_category": "detached|duplex|condo|garden_apt|penthouse|plot",
    "density_tier": "dense|moderate|sparse",
    "cbs_latest_period_label": "",
    "cbs_provisional_warning": true,
    "sources": []
  },
  "subject": {
    "id_label": "gush/parcel/sub",
    "address_label": "",
    "location_badge": "",
    "settlement": "",
    "district_label": "",
    "lot_sqm": null,
    "built_sqm": 0,
    "rooms": 0,
    "floor_info": null,
    "year_built": 0,
    "effective_age_yrs": 0,
    "renovation_year": null,
    "renovation_desc": "",
    "renovation_provenance": "verified_doc|user_observed|broker_verbal|user_estimate|none",
    "asking_price": null,
    "prior_sale": {
      "date": "YYYY-MM-DD",
      "value": 0,
      "years_elapsed": 0.0
    },
    "visual_notes": [],
    "legal_risk_flags": [
      { "issue": "", "provenance": "verified_doc|user_observed|broker_verbal|user_estimate", "mitigation": "" }
    ]
  },
  "macro_modes": [
    {
      "id": "none|base|national|district|proxy",
      "label": "",
      "short_desc": "",
      "cbs_mult": 1.0,
      "comp_cool_factors": { "<comp_id>": 0.0 },
      "interpolated_periods": false
    }
  ],
  "default_macro": "base|district",
  "renovation_model": {
    "default_value": 0,
    "min": 0,
    "max": 0,
    "step": 25000,
    "decay_note": "",
    "method_pass_through": {
      "comps": 1.0,
      "cohort": 1.0,
      "cbs": 1.0,
      "rs_long": 0.5,
      "residual": 1.0,
      "hedonic": 1.0,
      "yield": 1.0
    }
  },
  "capex_items": [
    { "id": "", "label": "", "val": 0, "min": 0, "max": 0, "step": 1000, "checked": true, "ref_range": "", "provenance": "verified_doc|user_observed|broker_verbal|user_estimate" }
  ],
  "bid_strategy_params": {
    "round_step_nis": 50000,
    "elevated_risk": false,
    "open_low_pct": 0.08,
    "open_high_pct": 0.04,
    "close_low_pct": 0.02,
    "close_high_pct": 0.02,
    "walk_away_pct": 0.05,
    "cap_walk_away_at_rebuild": true,
    "listing_low_pct": 0.04,
    "listing_high_pct": 0.08,
    "seller_floor_pct": 0.05
  },
  "rebuild_ceiling": {
    "enabled": true,
    "land_ref_id": "",
    "land_ref_price": 0,
    "low_nis": 0,
    "high_nis": 0,
    "vat_rate": 0.0,
    "c_new_low": 0,
    "c_new_high": 0,
    "exclusions_note": ""
  },
  "methods": [
    {
      "id": "comps|cohort|cbs|rs_long|residual|hedonic|yield",
      "active": true,
      "name": "",
      "default_weight": 0,
      "source_kind": "Empirical|Hybrid|Expert Heuristic",
      "formula_text": "",
      "explanation": "",
      "sigma_source": "sample_dof1|expert_judgment|ols_prediction",
      "base_sigma": 0
    }
  ],
  "direct_comps_raw": [],
  "cohort_params": { "enabled": false, "base_median": 0, "recent_deals": [] },
  "repeat_sales_anchors": { "enabled": false, "min_span_yrs": 5.0, "max_end_staleness_months": 24, "pairs": [] },
  "residual_params": { "enabled": false, "c_new_default": 0, "useful_life_yrs": 50, "floor_pct": 0.10, "land_ref_deal_id": "", "base_building_value": 0 },
  "non_weighted_refs": [],
  "deals_table": [],
  "annual_summary": [],
  "period_summary": [],
  "sub_area_summary": [],
  "repeat_sales_all": [],
  "excluded_deals": [],
  "forensic_findings": [],
  "proxy_trend": { "enabled": false, "proxy_gushim": [], "series": [] },
  "narrative": {
    "bid_strategy_bullets": [],
    "due_diligence_items": []
  }
}
```

**Field rules (they restate `SKILL.md`; if the two ever differ, `SKILL.md` wins):**
- `meta.user_role`: `buyer` (default), `seller`, or `market_check` (SKILL.md Phase 0 "general market check").
- Provenance fields (`subject.renovation_provenance`, `legal_risk_flags[].provenance`, `capex_items[].provenance`) use the four SKILL.md tiers, so an invoice-backed CapEx quote can be `verified_doc`. `renovation_provenance` may also be `none`, meaning no renovation claim was made (not a fifth evidence tier).
- `macro_modes`: ids `none|base|national|district|proxy` with labels `No Cooling` / `Base` / `CBS National` / `CBS District` / `Local Proxy Curve` (SKILL.md Phase 6 Macro Modes); `proxy` only when Phase 5B ran. `base` is `national` without a proxy curve, else the log-blend `r_base = sqrt((1 + r_national)(1 + r_proxy)) - 1`, per comp factor and for `cbs_mult`. `default_macro` is the mode selected on load: `base` when a proxy curve exists, else `district`.
- `renovation_model.method_pass_through`: share of `R` each method adds (SKILL.md Phase 6 Renovation residual). The values shown assume the renovation came after the prior sale `t0`; set `cohort`, `cbs` and `rs_long` to `0.0` when it came before (`P0` already prices it), and `hedonic` / `yield` to `0.0` when that model already captures renovation.
- `residual_params.useful_life_yrs` (`50`), `residual_params.floor_pct` (`0.10`), `renovation_model.step` and `capex_items[].step` are `Expert Heuristic` starting points, not baked-in assumptions (SKILL.md Guardrail 3): expose `L` and `f_min` as live sliders, and scale each step to its slider's range.
- `methods[].source_kind`: `Hybrid` is the token for SKILL.md's `Hybrid (Data + Heuristic)`; display it with the full label.
- `bid_strategy_params` percentages are offsets from `netMu = μ - CapEx` (SKILL.md Phase 7):
  - Buyer opening bid `netMu × [1 - open_low_pct, 1 - open_high_pct]`: `0.08 / 0.04` for standard risk; when `elevated_risk` is true set `0.11 / 0.05` (`[0.89, 0.95]`).
  - Fair-close `netMu × [1 - close_low_pct, 1 + close_high_pct]`; walk-away `netMu × (1 + walk_away_pct)`, capped at `rebuild_ceiling.low_nis` when `cap_walk_away_at_rebuild` is true, and rounded to the nearest step unless that would exceed `rebuild_ceiling.low_nis`, in which case it is rounded **down** (never above `rebuild_ceiling.low_nis`); every other endpoint rounds to the nearest step.
  - Seller (`user_role = seller`): Listing Anchor `netMu × [1 + listing_low_pct, 1 + listing_high_pct]` = `[1.04, 1.08]`, Realistic Closing Band reuses `close_*_pct` = `[0.98, 1.02]`, Minimum Floor `netMu × (1 - seller_floor_pct)` = `0.95`.
  - `round_step_nis` follows the price tier of the live `netMu`: `50000` if `netMu >= 3M ₪`, `25000` for `1.5M–3M ₪`, `10000` below `1.5M ₪`. The bundle stores the step for the build-time `netMu`; the dashboard recomputes the tier live from `netMu`. Pick it again whenever `netMu` changes, because a CapEx edit can move the value into another tier.

---

## 2A. Subject Record `subject.json` (Phase 1 + Phase 5A)

The subject record is written in Phase 1 and completed in Phase 5A. It feeds `APPRAISAL_BUNDLE.subject` (`lot_sqm` = `lot_share_sqm.value`, `built_sqm`, `rooms`, `year_built`). It holds what is known, what is assumed and what is still waiting for the user, so that nothing pending is mistaken for a fact.

**Field object.** Every identity, category, dwelling, lot and physical field is `{ "value", "status", "provenance", "source" }`:
- `status`:
  - `confirmed`: needs a `value` and a `provenance`.
  - `pending`: `value` is `null`; the question goes in `open_questions`.
  - `assumed`: a placeholder the valuation may use; `provenance` must be `user_estimate`.
- `provenance`: one of the four SKILL.md tiers, or `null` while pending.
- `source`: where the value came from (`govmap_card`, `govmap_tool`, `user`, `tabu`, `tax_export`, `building_file`, ...).

**Example** (synthetic; valid):
```json
{
  "schema_version": "subject_record/1",
  "gate1_passed": true,
  "gate1_blockers": [],
  "district": "<CBS district, e.g. מרכז>",
  "identity": {
    "gush": { "value": 90031, "status": "confirmed", "provenance": "verified_doc", "source": "govmap_card" },
    "sub_gush": { "value": 0, "status": "confirmed", "provenance": "verified_doc", "source": "govmap_card" },
    "parcel": { "value": 8, "status": "confirmed", "provenance": "verified_doc", "source": "govmap_card" },
    "sub_parcel": { "value": null, "status": "pending", "provenance": null, "source": "not on the GovMap card; from tax export or tabu" },
    "registered_lot_sqm": { "value": 920, "status": "confirmed", "provenance": "verified_doc", "source": "govmap_card" },
    "cadastre_status": { "value": "settled", "status": "confirmed", "provenance": "verified_doc", "source": "govmap_card" }
  },
  "address": {
    "given_by_user": "<street> 22, <town>",
    "number_on_site": "22",
    "govmap_labels_on_parcel": ["22"],
    "address_search_parcel": "90031/8"
  },
  "property_category": { "value": "duplex", "status": "confirmed", "provenance": "user_observed", "source": "user" },
  "dwellings_on_parcel": {
    "value": 2, "status": "confirmed", "provenance": "user_observed", "source": "user (aerial photo)",
    "cues": ["two rear balconies", "two pergolas", "two carport roofs"]
  },
  "lot_share_sqm": {
    "value": 460, "status": "assumed", "provenance": "user_estimate", "source": "user: assume equal split",
    "method": "equal_split",
    "sensitivity": [ { "share_pct": 40, "lot_sqm": 368 }, { "share_pct": 50, "lot_sqm": 460 }, { "share_pct": 60, "lot_sqm": 552 } ]
  },
  "physical": {
    "built_sqm": { "value": 230, "status": "assumed", "provenance": "user_estimate", "source": "user" },
    "rooms": { "value": null, "status": "pending", "provenance": null, "source": "ask user / tax export" },
    "year_built": { "value": 1993, "status": "assumed", "provenance": "user_estimate", "source": "user", "range": [1991, 1995] },
    "features": { "pool": false, "parking": "carport", "mamad": true, "basement": null, "storage": null }
  },
  "boundary_check": {
    "gushim": [
      { "gush": 90031, "authorities_interior": { "<town>": 12 }, "authorities_at_edges_only": [], "crosses_authority": false, "needs_review": false, "user_decision": "" }
    ]
  },
  "conflicts": [
    {
      "code": "DWELLING_COUNT_CONFLICT", "status": "resolved", "resolved_by": "user",
      "evidence": [ { "source": "govmap streets labels", "says": "one label (22), one building" },
                    { "source": "user (aerial photo)", "says": "two homes: two balconies, two pergolas, two carport roofs" } ],
      "resolution": "two dwellings (user_observed)"
    }
  ],
  "cross_checks": {
    "nadlan": {
      "status": "no_deals", "source": "user: the nadlan page for the address lists no sale deals",
      "url": "https://www.nadlan.gov.il/?view=address&id=<addr_id>&page=deals",
      "address": { "house_num_ok": true, "letter_ok": true, "settlement_ok": true },
      "verdict": "insufficient"
    }
  },
  "open_questions": [],
  "dd_items": [ "Confirm how the 920 m² is split in the נסח טאבו / הסכם שיתוף (equal split assumed)." ]
}
```

**Rules** (`scripts/validate_subject.py` checks them; they restate SKILL.md, which wins if they ever differ):
- `lot_share_sqm.method` is one of:
  - `whole`: one dwelling;
  - `equal_split`: registered area ÷ dwellings;
  - `measured`: fence line or plan measured on GovMap;
  - `registry`: from the `נסח טאבו` / `הסכם שיתוף`.

  `equal_split` and `measured` are never `confirmed` or `verified_doc`. When used for valuation they are `assumed` / `user_estimate`. They then need a `sensitivity` with at least one smaller and one larger share, plus a `dd_items` entry to confirm the split.
- While a `DWELLING_COUNT_CONFLICT` is `open`, or `dwellings_on_parcel` is `pending`, `lot_share_sqm` stays `pending` (unless the method is `whole`).
- `lot_share_sqm.value` never exceeds `registered_lot_sqm`.
- Every conflict (`ADDRESS_PARCEL_MISMATCH`, `DWELLING_COUNT_CONFLICT`):
  - lists at least two pieces of evidence, each with its source;
  - is `resolved` only by the `user` or a `document`, never by inference;
  - while `open`, has its question in `open_questions`.
- `gate1_passed: true` requires all of:
  - `gush` and `parcel` `confirmed`;
  - no open `ADDRESS_PARCEL_MISMATCH`;
  - a `user_decision` on every `boundary_check` gush that `needs_review`.
- `boundary_check.gushim[]` comes from the bundled tool's `gush:` items (`scripts/govmap/README.md`) or from the user's manual boundary check.
- `cross_checks.nadlan` (SKILL.md Phase 1 step 4) is written by `scripts/nadlan/crosscheck.py`.
  - `status`: `pending`, `address_only` (address resolved, deals not compared yet), `done`, `no_deals` (the address or parcel has no deals) or `waived_by_user`. `no_deals` and `waived_by_user` say who established them in `source`.
  - `verdict` (with `done`): `pass` when a deal on the subject's parcel matches at least two traits (built area within max(10 m², 10 %), rooms within 0.5, year built within 2 years), `fail` when the parcel's deals disagree, `insufficient` when there is too little to compare.
  - Any `address` flag that is `false` needs an `ADDRESS_PARCEL_MISMATCH` in `conflicts`.
  - Gate 1 needs `done` + `pass`, `no_deals` or `waived_by_user`, with the address matching.
- `gate1_blockers` lists what still stops Gate 1, such as a scope decision, `sub_parcel` or the nadlan cross-check. It must be empty when `gate1_passed` is `true`.
- `district` is the CBS district used for the index (Phase 3).
- A field may carry a `range` (`[low, high]`) when the answer is approximate ("early 1990s"); `value` is then the point used.
- Extra keys are allowed for detail, for example `geometry_5a` with the per-parcel fields of `references/govmap_reading.md` §7. The keys above are required.

---

## 3. Forensic Cleaning Pseudocode (Reference Implementation)

```text
function clean_tax_exports(raw_rows, scopes, statutory_caps):
    # 1. Exact deduplication (first note identical 0.50 rows inside ONE export: dedupe would merge them; SKILL.md 4.5)
    ambiguous_halves = keys_with_identical_half_rows_in_one_file(raw_rows)
    rows = dedupe(raw_rows, key=(gush, parcel, sub_parcel, sale_date, asset_nature, part_sold, sale_value, declared_consideration))

    # 2. Geographic scope filter (NEVER rely on settlement_label_raw)
    primary, neighbor_audit = split_by_scope(rows, scopes)

    # 3. Multi-row aggregation (group by parcel+sub_parcel+date; cross-check split-nature across same parcel+date)
    grouped = aggregate_by_key(primary, key=(gush, parcel, sub_parcel, sale_date))
    for deal in grouped:
        deal.sale_value_sum = sum(r.sale_value for r in deal.rows)
        deal.part_sold_sum = sum(r.part_sold for r in deal.rows)
        # Anti-double-counting guard for declared_consideration on split-cap rows
        max_decl = max(r.declared_consideration for r in deal.rows)
        sum_decl = sum(r.declared_consideration for r in deal.rows)
        if len(deal.rows) > 1 and (max_decl >= 0.98 * deal.sale_value_sum or sum_decl > 1.05 * deal.sale_value_sum):
            deal.declared_reconciled = max_decl
            deal.flags.add("DECLARED_FULL_DEAL_DUPLICATED")
        else:
            deal.declared_reconciled = sum_decl
        if abs(deal.sale_value_sum - deal.declared_reconciled) > 1:
            deal.flags.add("ASSESSMENT_OVERRIDE")
    flag_split_nature_same_parcel_date(grouped)

    # 4. Dynamic exemption-cap detector
    for deal in grouped:
        cap = statutory_caps[deal.sale_year]
        values = [r.sale_value for r in deal.rows] + [deal.sale_value_sum]   # each row AND the grouped sum
        if any(abs(v - cap) <= 1000 or abs(v - 0.5 * cap) <= 1000 for v in values):
            deal.flags.add("EXEMPTION_CAP_SPLIT")
        if deal.part_sold_sum > 1.01:
            deal.flags.add("DUPLICATED_PART_FLAG_VERIFY_SUM")
        if deal.part_sold_sum < 0.99:
            deal.flags.add("INCOMPLETE_SHARE")

    # 5. Disambiguate shared-parcel 0.50 units (requires history or orthophoto)
    for deal in grouped where abs(deal.part_sold_sum - 0.50) <= 0.02:
        if deal.key in ambiguous_halves and not has_other_half_sales_on_parcel(deal):
            deal.flags.add("SHARED_LOT_050_AMBIGUOUS")   # one unit filed per co-owner vs both halves
        elif has_consistent_repeat_half_sales(deal) or orthophoto_confirms_two_units(deal):
            deal.is_complete_unit = True
            deal.flags.add("SHARED_LOT_HALF_UNIT")

    # 6. Exclude non-comparable / incomplete filings from price comps (log every exclusion; excluded stays in the audit table)
    valid, excluded = partition(grouped, rules=[
        "year_built == 0",
        "built_area_sqm <= 5",   # land-only filing: kept as a land/plot reference when its share is complete
        "part_sold_sum < 0.25 and not verified_condo",
        "SHARED_LOT_050_AMBIGUOUS in deal.flags",   # reason SHARED_LOT_050_AMBIGUOUS, pending geometry
        "not deal.is_complete_unit and 0.25 <= deal.part_sold_sum < 0.99"   # reason INCOMPLETE_SHARE (otherwise)
    ])

    # 7. Year-built regression vs the max year_built of ANY earlier deal, over ALL grouped deals (excluded too)
    for unit_history in group_by(grouped, key=(gush, parcel, sub_parcel)):
        max_earlier = 0
        for deal in sorted_by_date(unit_history):
            if deal.year_built and deal.year_built < max_earlier:
                deal.flags.add("YEAR_BUILT_REGRESSION")
                # Exclude from M4 anchor qualification and M5 depreciation until verified
            max_earlier = max(max_earlier, deal.year_built)

    # Phase 5A (after geometry): |built_area_sqm - registered_lot_sqm| <= 2 on a single-family/duplex home ->
    # flag "LOT_AREA_EQ_BUILT_AREA", list it in the excluded-deals audit, and
    # drop it from every built-area-dependent use (M1 built-area adjustments, M5 net land per sqm, M6 hedonic OLS).

    return valid, excluded, neighbor_audit
```

---

## 4. Proxy Time-Trend Method (SKILL.md Phase 5B)

`scripts/trend_check.py` implements steps 1–5 and the CBS columns of step 7 (period merge, fit, trim, smoothing, time factors with SE, CBS District/National over the same half-year means) and returns the local-vs-CBS verdict used by SKILL.md Phase 5B; the BMN diagnostic (step 6) and the cluster table (step 8) are still computed by hand when proxies are in play.

Inputs: Phase 4-clean proxy deals (`source_role = "trend_proxy"`) plus the subject settlement's clean deals as their own cluster (they stay primary), filtered to the subject's dwelling nature (`מהות`) before any fit. A grouped deal passes only when every one of its natures matches.

1. **Periods.** `period(d)` = `YYYYH1` (months 1–6) or `YYYYH2`. Merge thin periods at the start of the window into one leading period (e.g., the first year as one annual period) until it holds enough deals; never merge the latest period, which is `T`. Thin interior periods are left to the smoothing in step 4.
2. **Fit.** OLS of `ln P_i = α_c(i) + β1 ln(area_i) + β2 age_i + Σ_k γ_k D_k(i) + ε_i`: one dummy per period except the first (`γ_base = 0`), one fixed effect per cluster `c` (gush, or `gush × settlement label` for a shared gush) except a reference cluster. Keep the covariance `Σ = s² (XᵀX)⁻¹`, `s² = RSS / (n − k)`.
3. **Robust trim.** With residuals `e` and `MAD = median(|e − median(e)|)`, drop deals with `|e_i| > 3.5 × 1.4826 × MAD` and refit; do this twice, then fit the kept deals. Log the trimmed count in `forensic_findings`.
4. **Precision-weighted smoothing.** For period `k`, window `W_k` = {k−1, k, k+1} ∩ periods (2 periods at either end), `w_kq = (1/SE_q²) / Σ_{q∈W_k} (1/SE_q²)` and `γ̃_k = Σ_q w_kq γ_q`. The base period's SE is 0 by construction: give it the largest precision of the other periods. `γ̃_T` thus blends the last 2 periods, and an endpoint period with few deals (large SE) barely moves it.
5. **Time factor and SE.** With the contrast `c = w_T − w_t` over the time effects: `r_time(t → T) = exp(cᵀγ) − 1` and `SE(ln(1 + r_time)) = sqrt(cᵀ Σ_γ c)`, where `Σ_γ` is the time-effect block of `Σ` (base row and column zero). Report the SE with each factor.
6. **BMN diagnostic.** Consecutive sales of one `(gush, parcel, sub_parcel)` in different periods, same share, `Similar Built Area` (SKILL.md Phase 4) and no `YEAR_BUILT_REGRESSION`: least squares of `ln(P_b / P_a) = γ_{t_b} − γ_{t_a} + u`. Plot it next to the hedonic curve; it checks the shape and is not weighted.
7. **Side by side.** Per period, in `proxy_trend.series`: `n`, `γ`, `SE`, `γ̃`, `r_time` ± SE, BMN `r`, and CBS District and CBS National `r = Index(T) / Index(t) − 1` over the same half-year index means.
8. **Cluster fixed-effect table.** `α_c`, SE and `n` per cluster, with the price-level gap vs the subject settlement `exp(α_c − α_subject) − 1`. This is the evidence for the SKILL.md 5B price-level check: a neighbour becomes a price peer only after user approval **and** no material gap; otherwise it stays trend-only.
