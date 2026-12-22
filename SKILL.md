---
name: israel-home-appraisal
description: >-
  Use when someone wants to value, appraise, price-check, or bid on a home or plot in
  Israel: an apartment, garden unit, penthouse, duplex, detached house, or buildable lot
  in any city, town, moshav, or settlement. Triggers include "is the asking price fair?",
  "how much should I offer?", "what is this house worth?", a seller pricing a listing,
  gush/chelka (גוש/חלקה) parcel numbers, a Tax Authority real-estate transactions
  export (מידע נדל"ן), GovMap parcel lookups or screenshots, the CBS dwelling price
  index (מדד מחירי דירות), a Tabu extract (נסח טאבו), or Hebrew requests such as
  "שומה לדירה", "הערכת שווי" or "כמה להציע על הבית". Use it even when the user only
  pastes a listing, an address, or a table of nearby sales and wants a fair price or an
  offer, even without the words "appraisal" or "valuation".
---

# Israel Home Appraisal Skill

## 1. Mission & Non-Negotiable Principles

This skill transforms a raw Israeli residential property lead (address or parcel ID) into a transparent, auditable valuation report, buyer bid strategy, due-diligence checklist, and interactive single-file HTML dashboard.

**Strict Guardrails (Zero Baked-In Assumptions):**
1. **No hardcoded geography or market levels:** Never assume settlement names, gush numbers, parcel sizes, built areas, lot-price curves, duplex premiums, renovation costs, or price-level anchors from prior analyses. Derive every number strictly from the current subject's verified records, active statutory lookups, or explicitly labeled user/expert inputs.
2. **Dynamic statutory & macro lookups:** Never hardcode tax exemption ceilings, VAT rates, purchase-tax brackets, or CBS price index levels. Fetch or ask the user to verify the active values for the valuation date *and* for every historical transaction year appearing in the dataset.
3. **Label every source honestly:** Every coefficient, adjustment, and uncertainty term ($\sigma_i$) must be tagged as one of:
   - `Empirical` — computed directly from current dataset records or official index series.
   - `Hybrid (Data + Heuristic)` — combines dataset values with judgment-based adjustments.
   - `Expert Heuristic` — analyst rule-of-thumb; must expose a live sensitivity slider in the dashboard.
4. **Separate market value from known buyer CapEx:** Statistical uncertainty intervals apply to **gross market value** ($\mu$). Known immediate buyer expenses (repairs, completions, missing fixtures) are deducted separately ($\mu - \text{CapEx}$) and are **never** folded into $\sigma_{\text{total}}$.
5. **Advisory disclaimer:** Always state clearly that the output is an analytical decision-support estimate, **not** a certified real-estate appraisal (`שומת מקרקעין מוסמכת`), legal opinion, or engineering inspection.
6. **Language alignment:** Match the user's conversation language for coaching and explanations. Keep official Israeli portal terms and column headers quoted verbatim (e.g., `גוש`, `חלקה`, `תת-חלקה`, `חלק נמכר`, `שווי מכירה`, `תמורה מוצהרת`, `מהות`) so portal instructions remain unambiguous.
7. **Claim provenance tagging:** Tag every qualitative subject claim (renovation scope/year, permit status, defects, legal promises, and CapEx quotes) with a provenance tier: `verified_doc` (invoices, permits, building file, Tabu extract), `user_observed` (physical visit, orthophoto, contractor quote), `broker_verbal` (unverified verbal statement from agent or seller), or `user_estimate` (placeholder range). Never treat `broker_verbal` claims as confirmed—expose downside sensitivity, flag them in Phase 7, and require contractual protection.

---

## 2. Pluggable Execution Modes (Manual Today, MCP/Scraper Tomorrow)

Every external data request uses an abstract **Adapter ID** defined in `references/adapters_and_schema.md`:

| Adapter ID | Purpose | Current Default | Future Drop-In |
| :--- | :--- | :--- | :--- |
| `resolve_parcel` | Address $\leftrightarrow$ `(gush, parcel, sub_parcel)` + boundary map | User prompt (GovMap / `nadlan.gov.il`) | GovMap MCP / API |
| `fetch_tax_deals` | Raw transaction exports by gush (no settlement filter!) | Bundled over.org.il client (`scripts/over/over_deals.py`, deals to mid-September 2026) when network access is available; else user uploads `.xls` / `.xlsx` / `.csv` from `secapp.taxes.gov.il` | over.org.il MCP (`/deals/mcp`) |
| `fetch_parcel_geometry` | Registered lot area, status, unit count, orthophoto cues (how to read them: `references/govmap_reading.md`) | User pastes GovMap `חלקות` card + optional screenshot | GovMap `PARCEL_ALL` API / Parquet |
| `fetch_statutory_params` | Current VAT rate, Mas Shevach exemption caps per year | Web search / official gov lookup (ask user if offline) | Statutory rates MCP / JSON feed |
| `fetch_cbs_index` | Official CBS Housing Price Index (national + district) | CBS API (`api.cbs.gov.il`); web search fallback | CBS API MCP |
| `fetch_planning_zoning` | Building file, permitted area, `תב"ע`, open-lot zoning | User prompt (local committee GIS / `mavat.iplan.gov.il`) | Mavat / local GIS MCP |
| `fetch_tabu_extract` | Official ownership, area, easements, warnings | User optional upload (`נסח טאבו` PDF) | Land Registry API / parser |

**Routing rule:** Before asking the user for any input, check if a live tool/MCP/web-search matching that Adapter ID is available in the current session. If available, call it automatically and present a concise verification summary. If not, issue the exact guided manual prompt from the phase below.

**Bundled deal-data tool (`fetch_tax_deals`, neighbouring gushim):** `scripts/over/over_deals.py` reads the public over.org.il API ("גרסאות לעם"), a mirror of the Tax Authority deal database (about 3.8 million rows since 1998, ending in mid-September 2026, when the Tax Authority site added a login). Standard library only, no install and no key. `nearby-gushim --gush G --parcel P --radius-km R` lists the gushim around the subject parcel with their settlements and distance; `deals --gushim-file gushim.json [--nature houses] --out deals.csv` returns their deal rows in the canonical `fetch_tax_deals` shape (`references/adapters_and_schema.md` §1.2), so Phase 4 runs on them unchanged; `natures` lists the exact `מהות` names. Its rows are the same Tax Authority rows a manual export holds (split-cap rows, `part_sold`, `שווי מכירה` vs `תמורה מוצהרת`), so every Phase 4 rule still applies. When network access is available, use it instead of asking for exports; when a user supplies exports too, union and deduplicate them (Phase 4 step 1). When `OVER_LOCAL_DB` is set (a local SQLite copy of the table, built with `import` from the site's SQL-screen exports), `deals`, `parcel` and `natures` read that copy with no rate limit; `nearby-gushim` still calls the API. If the API answers HTTP 429 (anonymous quota), the tool waits and retries; tell the user rather than switching to another source.

**Bundled GovMap tool (`resolve_parcel`, `fetch_parcel_geometry`):** the skill ships `scripts/govmap/govmap_parcels.py`, a headless-browser tool that returns `חלקות` cards for parcels, resolves addresses to parcels, and captures streets + aerial frames per parcel (`--visual`). Setup and usage: `scripts/govmap/README.md` (one-time `bash scripts/govmap/setup.sh`). Use it when Python and network access are available (ask before the one-time install); otherwise use the manual GovMap prompts. When it is already installed (`setup.sh` was run before and its venv python exists) no question is needed: use it. For Category A/B it is the default way to get the subject's and comps' registered lot area and dwelling count when network access is available. Interpret its output per `references/govmap_reading.md`: the tool prepares evidence, it does not decide the dwelling count or the subject parcel.

**Missing inputs:** If an expected file or attachment (export, screenshot, extract) is not in the session, ask the user to place it at a named path (e.g., `./inputs/gush-<N>.xls`) and wait. Never search the user's home, personal, or Windows folders for it: they hold private files, and a stray file from another property would leak into this valuation (Guardrail 1).

---

## 3. Adaptive Routing Matrix (Property Type & Market Context)

Classify the subject early (Phase 1) because **different property types require different physical fields, cleaning rules, and valuation methods**:

| Dimension | Category A: Detached / Plot (`בית בודד` / `מגרש`) | Category B: Semi-Detached / Duplex (`דו-משפחתי` / `קוטג'`) | Category C: Condo / Apartment (`דירה` / `דירת גן` / `פנטהאוז`) |
| :--- | :--- | :--- | :--- |
| **Primary unit of comparison** | Whole property + marginal lot & built value | Whole unit + half/measured share of parcel | Price per sqm built (normalized for floor, balcony, garden, parking) |
| **Parcel-area lookup needed?** | **Mandatory** for recent comps + subject | **Mandatory** (check the dwelling count on the orthophoto; the split comes from the registry, see `references/govmap_reading.md`) | **Skip** for standard towers; verify building parcel only for urban renewal (`תמ"א 38` / `פינוי-בינוי`) |
| **Must collect extra attributes** | Corner lot, view/open land, pool, accessory units, unutilized building rights | Shared walls, `מושע` vs. condo registration (`תת-חלקה`), private garden area | Floor/total floors, elevator, registered parking spots, storage (`מחסן`), balcony/roof/garden sqm, `ממ"ד`, exposure, building age, renewal stage |
| **Key data trap to watch** | `built_area_sqm == registered_lot_sqm` entry errors; exemption-cap splits across `מהות` | `part_sold = 0.50` representing 100% of one duplex unit! | Unregistered renovations; balcony/garden counted inconsistently in Tax Authority area; `תת-חלקה` mismatch |
| **Method M5 (Residual Land / Cost)** | Active (primary floor or main model for tear-downs/plots) | Active as secondary floor only if land split is reliable | **Disabled** (replace with Gross-Yield Check M7 if rent data exists) |

Also classify **data density** after cleaning (Phase 4). Tiers are checked in order (Dense, then Moderate, then Sparse), so every dataset gets exactly one tier:
- **Dense** ($n \ge 20$ comparable clean deals in last 18 months): Tighten recency window to 6–18 months; enable Hedonic OLS (M6) only if $n \ge 25$ and collinearity passes; prioritize Direct Comps (M1). Proxy time-trend is optional.
- **Moderate** (not Dense, and $n \ge 6$ clean deals in last 36 months): Use 24–48 month window with explicit time adjustments; combine M1 with available anchoring/index/cost methods. Proxy time-trend is recommended.
- **Sparse** ($n < 6$ clean deals in last 36 months): The **Proxy-Gush Time-Trend Protocol** (Phase 5B, with proxy gushim) is mandatory, strictly for estimating regional slope; widen uncertainty bands; emit an explicit Low-Sample Confidence Warning.

---

## 4. Phased Interactive Workflow

Execute phases **sequentially**. Wait for required user inputs at pause points (`[PAUSE]`), and never skip forensic verification.

### Phase 0 — Session Kickoff & Context Intake
Ask the user in **one compact message** for:
1. **Property identifier:** Full address **or** `(gush, parcel, sub_parcel)` (if already known).
2. **Goal & role:** Buyer preparing a bid (default), seller pricing a listing, or general market check.
3. **Optional known context** (all optional — handle missing gracefully):
   - Asking price (`מחיר מבוקש`)
   - Property type (`בית בודד`, `דו-משפחתי`, `דירה`, `דירת גן`, `פנטהאוז`, `מגרש`)
   - Physical details not in public records (renovations + approximate year & scope: cosmetic vs. full infrastructure/shell; known defects; pool/pergola/shutters/parking/storage/`ממ"ד`) — plus **provenance** for each claim (`verified_doc` invoices/permits, `user_observed`, or `broker_verbal` unverified statement)
   - Known unpermitted changes (`חריגות בנייה` / facade changes / enclosed balcony) and whether seller legalization promises are documented (`verified_doc`) or `broker_verbal`
   - Desired buyer immediate CapEx list (items the user already plans to fix/add, tagged `user_observed` contractor quote vs. `user_estimate` placeholder)

### Phase 1 — Canonical Identification & Boundary Scoping (`resolve_parcel`)
**Goal:** Lock the exact `(gush, parcel, sub_parcel)` key and define which gushim and parcel ranges belong to the subject's *true* micro-market.

- **If tool available:** Resolve address $\rightarrow$ `(gush, parcel, sub_parcel)`, district (for CBS index), and nearby gush boundaries.
- **If manual `[PAUSE]`:** Instruct the user:
  1. Go to `https://www.govmap.gov.il`, enable layer `חלקות` (and `שמות רחובות` / `כתובות` if needed).
  2. Search the address. Click *inside* the highlighted blue polygon and paste the `חלקות` card (`מספר גוש`, `תת גוש`, `חלקה`, `שטח רשום (מ"ר)`, `סטטוס`).
  3. **Critical Boundary Check:** Zoom out slightly to check whether the gush(im) cover *only* the target city/village/neighborhood or **cross into a neighboring settlement**. Ask the user to list:
     - All **primary gushim** (plus exact parcel-number ranges if a gush is shared with another town).
     - Optional **excluded parcel ranges** (e.g., neighboring village expansion inside the same gush number, agricultural fields, commercial zones).
     - **With the bundled GovMap tool:** run one `gush:<number>` item per candidate gush. It frames the whole gush (streets + aerial, with the subject marked when it is in the same run) and reports the local authorities and neighbourhoods its interior falls in. A gush flagged `crosses_authority` or `needs_review` (another authority inside or at its edge) goes to the user with the frame, to set the parcel ranges; record their decision in `boundary_check`.
  4. Cross-check `(gush, parcel, sub_parcel)` against `https://www.nadlan.gov.il` to verify unit metadata (never trust street address alone—always match parcel ID + at least two physical traits such as built area, year built, or room count).
     - **Bundled tools:** `scripts/nadlan/nadlan_lookup.py` resolves the address on nadlan (house number, entry letter, settlement, building) and gives the page URL. `scripts/nadlan/crosscheck.py` compares the subject with the deal rows and writes `cross_checks.nadlan` into `subject.json`.
     - **When nadlan's anti-bot check hides the deals (`deals_status: needs_browser`):** do not try to get past it. Either ask the user to open the URL in their own browser and paste the deal rows (or say there are none), or use the subject's rows from the Tax Authority export once Phase 2 has it.
     - A nadlan address that disagrees with the subject (number, letter, settlement) is an `ADDRESS_PARCEL_MISMATCH`. A plain number that nadlan lists only with letters (`12א`, `12ב`) goes to the user; never pick a letter yourself.

- **Address ↔ parcel consistency check (`ADDRESS_PARCEL_MISMATCH`):** Compare every identifier you have for the subject: the address the user gives, the number physically on the house (with its letter suffix, e.g. `12` vs `12א`), any `(gush, parcel)` or GovMap card the user pasted, listing/broker details, and what GovMap or the registry returns for each (address → parcel, and the house-number label drawn on the parcel). When any two disagree (the address resolves to another parcel, the parcel carries another house number, a pasted card belongs to a neighbouring parcel, or several parcels are candidates), **stop and raise it explicitly**: list each identifier side by side with its source, say what differs, and ask the user which `(gush, parcel, sub_parcel)` is the subject (`[PAUSE]`). Do not settle it yourself by picking the parcel the address search returns, the GovMap label or the most plausible reading: signs on site, municipal numbering and the registry often disagree, and the wrong parcel changes the lot area, the comps and every number downstream. Record the user's answer with its provenance (`user_observed` for a site visit, `verified_doc` for a Tabu extract), and keep the mismatch as a forensic finding plus a due-diligence item (confirm the registered address against the `נסח טאבו` and the contract).

- **Neighbouring gushim (when `scripts/over/over_deals.py` is available):** after the subject parcel is confirmed, run `nearby-gushim` (default radius 3 km; 5 km when the settlement is small or Sparse) and save `gushim.json`. Classify every gush it returns: gushim of the subject settlement are **primary** (subject to the shared-gush parcel ranges of step 3); gushim of other settlements are **trend proxies** (Phase 5B), never price comps unless the user approves them as peers and the Phase 5B price-level check shows no gap. Record the classification with the settlement labels in the boundary notes, and confirm it with the user (`[PAUSE]`) when a gush straddles two settlements.

**Gate 1:** Never proceed until `(gush, parcel, sub_parcel)` is confirmed uniquely and shared-gush boundaries are documented. Any `ADDRESS_PARCEL_MISMATCH` must be resolved by the user, not by inference, before Gate 1 passes.

**Subject record:** write `subject.json` per `references/adapters_and_schema.md` §2A at Gate 1, and complete it after Phase 5A. Every field carries `status` (`confirmed` / `pending` / `assumed`), provenance and source. Run `python3 scripts/validate_subject.py subject.json` both times, and fix every error before moving on.

### Phase 2 — Raw Tax Authority Export (`fetch_tax_deals`)
**Goal:** Capture **complete, unbiased** transaction histories with zero dropped split-tax rows.

- **If `scripts/over/over_deals.py` is available:** fetch the primary gushim with **no** `--nature` filter (split rows often carry another `מהות`; filter after Phase 4 grouping), and the trend-proxy gushim with the subject's property-type natures (`--nature houses` for Category A/B; the apartment natures from `natures` for Category C), over the last 10–15 years. Tag the proxy rows `--role trend_proxy`. Then continue at Phase 3.
  - **Data end:** the database stops in mid-September 2026. When the valuation date is later than the latest deal, the comps are older than usual: time-adjust them to the valuation date with the published CBS periods and the Phase 5B local trend, flag `DATA_END_EXTRAPOLATION` with the gap in months, and add its uncertainty term (Phase 6). Ask the user for a fresh Tax Authority export of the primary gushim when the gap exceeds 6 months.

- **If manual `[PAUSE]`:** Instruct the user to open `https://secapp.taxes.gov.il/` (מידע נדל"ן) and export **one `.xls`/`.xlsx`/`.csv` file per primary gush**:
  - **Filter by `גוש` number ONLY** (e.g., `מגוש X עד גוש X`). **Do NOT filter by settlement name (`יישוב`)** — Tax Authority settlement tags are frequently misassigned across adjacent towns and will silently drop half of split-cap transactions!
  - **Select property type:** `דירת מגורים` (all residential sub-types — **never** restrict solely to `קוטג' חד משפחתי` or `דירה בבית קומות`, as valid homes and split rows frequently carry inconsistent `מהות` labels).
  - **Date window:** Recommend last **10–15 years** (or full available range) to capture repeat-sales pairs and the subject's prior sale.
  - **File format:** secapp `.xls` downloads are usually HTML tables (UTF-8 with BOM), not spreadsheets: parse them as HTML. The `גוש חלקה` cell is keyed `GGGGGG-PPPP-SSS-SS` (gush-parcel-sub_parcel-suffix); see `fetch_tax_deals`.
  - **Special case — suspected missing halves:** If a transaction still shows `sum(part_sold) < 1.0` after gush-level export, ask for a targeted parcel export *without* restricting property type (to catch rows classified as land/building rights).
  - **Sparse market note:** If the target neighborhood has very few transactions (or the user suspects a macro turning point isn't visible locally), proactively offer to accept **2–4 adjacent proxy gushim** of similar property type strictly for **time-slope estimation** (Phase 5).

### Phase 3 — Statutory Parameters & Macro Index Lookup (`fetch_statutory_params`, `fetch_cbs_index`)
Perform automatically via web search / API (or ask user if offline):
1. **Capital Gains Tax Exemption Ceilings (`תקרת פטור מס שבח דירה יחידה`):** Retrieve the official statutory ceiling for every transaction year in the dataset (including the current valuation year) so the forensic cap-split detector runs dynamically with zero stale numbers. Cross-validate each fetched $C_Y$ against the export: two or more rows of year $Y$ at one common `sale_value` within the detector's 1,000 NIS of $C_Y$ confirm it; if none appear, or rows cluster at a different nearby value, re-check the source before trusting the detector.
2. **VAT Rate (`מע"מ`):** Retrieve the active Israeli VAT rate for construction/CapEx gross-up calculations.
3. **CBS Housing Price Index (`מדד מחירי דירות`):** Retrieve the official **national** index **and the full period-by-period series for the matching administrative district** (`ירושלים`, `צפון`, `חיפה`, `מרכז`, `תל אביב`, `דרום`) covering:
   - The subject's prior-sale period (if applicable),
   - Every recent comparable transaction period (bi-monthly/monthly series table or CSV — **do not** substitute flat per-year haircuts across different months in the same calendar year),
   - Exact peak period **separately for national and district** (peaks and drawdowns frequently differ between national and district series),
   - Latest published bi-monthly period. Flag as provisional the last 3 published values (approximately; follow CBS's own provisional marking).
   - **Published by the valuation date:** an index period is released about 2–3 months after it ends. For a valuation as of a past date, use only the periods that were already published on that date; never move comps with index values released later.
   - Prefer the CBS API (endpoints and catalog in `fetch_cbs_index`; verify series codes live, they can change). District series start later than national: chain-link earlier periods to the national series and label them chain-linked.
   - Bi-monthly convention: a value labeled month M covers months M and M+1, so a sale in month m uses the mean of the labels covering it (m−1 and m).
4. **Construction / Renovation Benchmarks:** Retrieve current market ranges (before VAT) relevant to the subject's region and build tier, strictly as **documented starting defaults** exposed to live sliders.

### Phase 4 — Forensic Cleaning & Transaction Reconciliation
Run this exact pipeline on the raw Tax Authority exports **before** computing any statistic:

1. **Deduplicate & union:** Merge overlapping exports across `(gush, parcel, sub_parcel, sale_date, asset_nature, part_sold, sale_value, declared_consideration)`.
2. **Apply geographic boundary filter:** Retain strictly rows inside the approved primary gushim and parcel ranges from Phase 1. Log excluded neighboring-settlement rows in a separate **Audit / Neighbor Reference** bucket (do *not* delete silently; report median price comparison if informative!).
   - Also audit `יישוב` label consistency per gush and report any mislabeling anomalies detected.
3. **Group multi-row filings:** Aggregate by `(gush, parcel, sub_parcel, sale_date)`.
   - Also scan for same `(gush, parcel, sale_date)` with differing `sub_parcel` or `מהות` (split tax assessments frequently reclassify the excess row above the exemption ceiling under a different `מהות` or settlement tag!).
   - Sum `שווי מכירה` (`sale_value`) and `חלק נמכר` (`part_sold`).
   - **Anti-double-counting guard for `תמורה מוצהרת` (`declared_consideration`):** On split-cap filings, one row occasionally records the *full* deal consideration instead of just that row's share. Before summing `declared_consideration`, check whether `count(rows) > 1` **and** (`max(row.declared_consideration) >= 0.98 * sum(row.sale_value)` **or** `sum(row.declared_consideration) > 1.05 * sum(row.sale_value)`). If triggered, **do not sum** `declared_consideration` — take the single deduplicated deal consideration (`max(row.declared_consideration)`) and flag `DECLARED_FULL_DEAL_DUPLICATED`. Otherwise, sum `declared_consideration` across rows normally.
   - Flag `ASSESSMENT_OVERRIDE` where the reconciled `sale_value` and `declared_consideration` differ by more than 1 NIS (`|sale_value - declared_consideration| > 1`, tax assessment override) for sensitivity checking.
4. **Run the Dynamic Exemption-Cap Split Detector:**
   - For every grouped deal in year $Y$ with statutory ceiling $C_Y$, test each row's `sale_value` **and** the deal's summed `sale_value` (a split can sit in either):
     - Flag if `|sale_value - C_Y| <= 1,000` or `|sale_value - 0.5 * C_Y| <= 1,000` for any tested value (classic single-residence cap split or 50/50 co-owner split).
     - Flag if `sum(part_sold) < 0.99` (potentially missing partner row) OR `sum(part_sold) > 1.01` (likely duplicated `1.00 + 1.00` indicator on split rows — verify total value is the *sum*, not doubled!).
5. **Disambiguate `part_sold = 0.50` (Critical for Category B / Shared Plots):**
   - A deal counts as a `0.50` share when its grouped `part_sold` sum is within ±0.02 of 0.50 (`|part_sold_sum - 0.50| <= 0.02`), so rounded portal fractions are not missed.
   - **Never** naively multiply a `0.50` sale by 2!
   - Two identical `0.50` rows (all eight step-1 fields equal) in one export on the same parcel and date, with no other `0.50` history on the parcel, are ambiguous: one whole unit filed once per co-owner (count one row) or both halves of the parcel (sum both). Detect this on the rows as exported, before step 1 merges them, and exclude the deal as `SHARED_LOT_050_AMBIGUOUS` pending geometry (dwelling count and lot split).
   - Check: (a) Are there two historical transactions at `0.50` on the same parcel showing consistent single-unit pricing? (b) Does the orthophoto show two dwellings on an undivided parcel (`מושע`)? If yes, classify `0.50` as **one complete residential unit**. Otherwise, mark as **incomplete / needs verification**.
6. **Filter invalid / non-market records (log every exclusion with reason; excluded deals stay in the audit table):**
   - Exclude tiny fractional transfers (`part_sold < 0.25`, unless verified condo unit) — e.g., intra-family buyouts or inheritance adjustments.
   - Exclude from price comps every other deal with `sum(part_sold) < 0.99` that step 5 does not resolve as one complete unit (reason `INCOMPLETE_SHARE`): its price covers only part of a unit.
   - Exclude `year_built == 0` or `built_area_sqm <= 5` sqm from house comps (typically land/rights-only filings). Keep a `built_area_sqm <= 5` filing with a complete share as a **land/plot reference** when the subject is a plot/tear-down or M5 / the Economic Ceiling needs a land reference.
   - Flag `non-arm's-length` / extreme statistical outliers (verify context before removing; e.g., check if price falls $>3$ MADs from cohort median).
7. **Build Subject History & Repeat-Sales Pairs:**
   - Extract the subject's own prior sale(s) if present in the cleaned data.
   - Match all repeat-sales pairs `(t1, t2)` on the same `(gush, parcel, sub_parcel)` (matching `part_sold` tier). Tag each pair as **Similar Built Area** ($|\Delta \text{area}| \le \max(25\text{ sqm}, 15\%)$) or **Major Expansion** (excluded from pure time-trend CAGR!).
   - **Flag `YEAR_BUILT_REGRESSION`** over all grouped deals, excluded ones included: when a transaction's `year_built` is older than the maximum `year_built` of **any** earlier transaction on the same `(gush, parcel, sub_parcel)` (for some earlier `t1`: `t2.year_built < t1.year_built`, regardless of whether built area changed; `year_built == 0` is unknown and skipped), tag it `YEAR_BUILT_REGRESSION`. Pair qualification needs the flag before geometry arrives; Phase 5A verifies it.
8. **Report a concise Data Audit Gate** to the user: raw rows $\rightarrow$ cleaned full/unit deals, count of recent comps, excluded rows & reasons, cap-split anomalies resolved, and unresolved flags requiring verification.

### Phase 5 — Comps Geometry & Optional Proxy Time-Trend (`fetch_parcel_geometry`, Proxy Gushim)
**Part A — Physical Geometry (Categories A & B only):**
- Select the recent comparable pool (e.g., last 2–5 years depending on density, plus the subject if not already captured).
- For **Category A/B**, prompt the user `[PAUSE]` (if no GovMap API/MCP is active) with a numbered table of exact `גוש X חלקה Y` queries to copy-paste back `שטח רשום (מ"ר)` and visual dwelling count (`בודד` / `דו` / unequal split measured via GovMap measure tool + notable features such as pool, corner, open view, post-sale construction).
- **Read GovMap cards, house-number labels and orthophotos per `references/govmap_reading.md`.** **Dwelling-count check (`DWELLING_COUNT_CONFLICT`):** when the house-number labels, the aerial cues, the user's description or the `part_sold` history disagree on how many homes stand on the subject parcel, **stop and ask the user** (`[PAUSE]`): list the evidence with its source and name the cues to check (balconies, pergolas, carport roofs, entrances, roof breaks). Do not settle it from the label count, and do not halve the lot only because the user said duplex. Record the answer as `user_observed` (with the cues) or `verified_doc`, and keep the conflict as a forensic finding. If the user already gave the dwelling count with its cues before you asked, record the conflict as resolved by the user and do not pause again. **An equal split of a shared parcel without a `נסח טאבו` / `הסכם שיתוף` is `user_estimate`**, even when the user says to assume it: add a due-diligence item to confirm the split and report a lot-share sensitivity (the equal share plus at least one smaller and one larger share).
- **Mandatory Post-Geometry Sanity Check:**
  - Flag **Lot-Area == Built-Area errors** (`|built_area_sqm - registered_lot_sqm| <= 2`) on single-family/duplex homes (common Tax Authority clerical error). Exclude those from every built-area-dependent use (M1 built-area adjustments, M5 net-land-per-sqm, M6 / built-area regressions) and list them in the excluded-deals audit as `LOT_AREA_EQ_BUILT_AREA`.
  - Flag suspicious `built_area_sqm` jumps relative to dwelling type or implausible $\text{NIS/m}^2$ lot values (e.g., undivided `0.50 + 0.50` duplex plot vs. half-plot).
  - Verify `year_built` against historical repeat-sales area jumps (e.g., original build year retained after a tear-down/major extension).
  - **Verify `YEAR_BUILT_REGRESSION` flags** from Phase 4 step 7 against geometry and area history (typically a reset to original construction year or registry override during expansion/re-filing). Exclude flagged records from unadjusted age/renovation comparisons, M4 repeat-sales CAGR, and M5 depreciation until manually verified.

**Part B — Local Trend vs CBS Check and Proxy-Gush Time-Trend Protocol:**
- **Local trend check (mandatory for Category A/B, with or without proxy gushim):** the CBS index is driven mostly by apartments and by the whole district, so a house segment can move differently. Whenever the subject settlement's own clean deals of the subject's dwelling nature (plus approved trend proxies, when supplied) number at least 20 over the last 5 years, run `python3 scripts/trend_check.py --deals <deals.csv> --valuation-date <D> --cbs-district <district.csv> --cbs-national <national.csv> --out trend_check.json` (columns in the script header; pass only CBS periods published by the valuation date). It fits the time-dummy curve below on the local deals and compares it with CBS over the same half-years. Act on `headline.verdict`:
  - `agree`: time-adjust with CBS District.
  - `diverge`: time-adjust with `Base` (the log-blend of national and the local curve; Phase 6 Macro Modes) and report CBS District and the local curve as sensitivities.
  - `inconclusive` (local curve too noisy) or `too_few_deals`: time-adjust with CBS District.
  - In every case add the time-trend term to the uncertainty (Phase 6 uncertainty terms) and report the local change, the CBS change and the gap side by side. CBS alone as the trend source, without this check, is acceptable only when the check cannot run (fewer than 20 deals), and the report must say so.
- **Proxy-Gush protocol (mandatory when density is Sparse, recommended when Moderate, optional when Dense or when the user supplies proxy gushim):**
- Ask for (or ingest) exports from 2–4 nearby/comparable gushim (strictly matching property category — do **not** mix high-rise condo gushim with detached village homes).
- Run Phase 4 cleaning independently on each proxy gush, tagging `source_role = "trend_proxy"` and `cluster_id = gush`.
- **Dwelling-nature filter:** before fitting, keep only proxy deals whose `מהות` matches the subject's dwelling nature (e.g., houses only for a house subject; drop apartments, garden/roof units, and farm estates). A mixed-nature curve tracks the deal mix, not the segment's prices.
- When a gush is shared by two settlements, cluster by `gush × settlement label` (one fixed effect each, so one town's price level does not bend the other's trend), and confirm a suspected mislabel against the user's GovMap screenshot before reassigning a row.
- **STRICT SEPARATION RULE:** Proxy-gush records may **NEVER** enter the subject's absolute price comps (M1/M2/M5) unless the user explicitly approves them as micro-market peers **and** a settlement-level price-level check (settlement fixed effect vs. the subject settlement) shows no material level gap. Otherwise use them **solely** to estimate the time slope ($r_{\text{time}}$):
  1. **Curve — Time-Dummy Hedonic:** Fit log-price time fixed effects on **semi-annual** periods across all deals, with cluster fixed effects ($\alpha_c$, one per `gush × settlement label` cluster above) controlling for town-level price differences:
     $$\ln(P_{i,t}) = \alpha_{c(i)} + \beta_1 \ln(\text{area}_i) + \beta_2 \text{age}_{i,t} + \sum_{k} \gamma_k D_{t,k} + \varepsilon_{i,t}$$
     - **Periods:** merge thin early periods (e.g., the first year into one annual period); never merge the latest period, which defines $T$.
     - **Robust trim:** drop deals with $|\text{residual}| > 3.5 \times 1.4826 \times \text{MAD}$, refit (two passes), and log the trimmed count in the forensic findings.
     - **Endpoint smoothing:** replace each $\gamma_k$ by its precision-weighted (inverse-variance, $\text{SE}^{-2}$) mean over a centred 3-period window (2 at the ends), so $\gamma_T$ blends the last 2 periods and a final period with few deals cannot drive $r_{\text{time}}$ alone; propagate SEs through the same weights.
     - **Time factor:** Extract the percentage change from each comp's sale period to the latest period on the smoothed curve: $r_{\text{time}}(t \rightarrow T) = \exp(\gamma_T - \gamma_t) - 1$, reported with its SE. Formulas: `references/adapters_and_schema.md` §4.
     - **Diagnostic — Pooled Log Repeat-Sales (Bailey-Muth-Nourse / BMN)** on same-size pairs: cross-check the curve's shape; report it, do not weight it.
  2. **Compare** the local proxy slope against the **CBS district index** slope: always report both (and CBS National) side by side per period. If they diverge significantly, add a **Time-Trend Mode** toggle (`Local Proxy Curve` vs. `CBS District` vs. `CBS National` vs. `Base` vs. `No Cooling`; see Phase 6 Macro Modes) to the dashboard!
  3. **Cluster fixed-effect table:** report each cluster's $\alpha_c$ (SE, n) relative to the subject settlement, whose clean deals enter the fit as their own cluster and stay primary. This table is the evidence for the Strict Separation Rule's price-level check; without it a neighbour stays trend-only.

### Phase 6 — Adaptive Multi-Method Valuation & Uncertainty Quantification
Activate **only** methods supported by verified data. Re-normalize weights of active methods so $\sum w_i = 100\%$.

#### Method Catalog
| Method | Activation Rule | Core Formula | Default Base Weight Guidance (Adjust to Density & Type) |
| :--- | :--- | :--- | :--- |
| **M1. Adjusted Direct Comps** | $\ge 2$ clean recent peer deals | $P_{\text{adj},j} = P_j (1 + r_{\text{time},j}) + \sum_k \Delta X_{k,j} c_k + R_{\text{reno},j}$ (exact period-to-latest $r_{\text{time},j}(t_j \rightarrow t_T)$; $\sigma$ = sample SD with $n-1$ dof) | Dense: **45–60%** · Moderate: **30–40%** · Sparse: **20–30%** |
| **M2. Peer Cohort Multiplier** | Subject has prior sale **and** $\ge 2$ same-cohort sales near $t_0$ & $t_T$ | $P_0 \times \frac{\text{AvgCooled}(t_T)}{\text{Median}(t_0)} + \Delta R_{\text{post-}t_0}$ (also report additive-spread sensitivity!) | **15–20%** (0% if no prior sale or small cohort) |
| **M3. CBS Macro Index Anchor** | Subject has prior sale **and** CBS index fetched | $P_0 \times \frac{\text{CBS}(t_T)}{\text{CBS}(t_0)} + \Delta R_{\text{post-}t_0}$ (prefer matching administrative district index; report national sensitivity) | **15–25%** (0% if no prior sale) |
| **M4. Repeat-Sales Anchor (CAGR / BMN)** | $\ge 2$ qualifying long-span pairs (`span >= 5.0 yrs`, `t2 <= 24 mo`, similar built area, no `YEAR_BUILT_REGRESSION`) | $P_0 \times (1 + \overline{\text{CAGR}}_{\text{cooled}})^{\Delta t} + \Delta R_{\text{partial}}$ (cool $P_2$ to $t_T$; exclude major expansions & discount $\Delta R$ to avoid double-counting maintenance) | **10–15%** (0% if $<2$ qualifying pairs or no prior sale) |
| **M5. Cost / Residual Land Floor** | Category A/B only, with verified lot areas | $\text{Lot} \times r_{\text{land,net}} + \text{Built} \times C_{\text{new}} \times \max(f_{\text{min}}, 1 - \frac{\text{age}_{\text{eff}}}{L})$ (where $r_{\text{land,net}}$ is extracted from older/smaller-house comps!) | **10–20%** (higher for tear-downs/plots; **0%** for condos) |
| **M6. Hedonic OLS Regression** | $n \ge 25$ clean comps **and** no severe collinearity (`VIF < 5`, `|r| < 0.70`) | $\hat{P} = \exp(\hat{\alpha} + \hat{\beta}^\top X)$ with prediction interval | **15–25%** in dense urban markets (**0%** in sparse/collinear datasets!) |
| **M7. Income / Gross-Yield Check** | Reliable local monthly rent comps supplied (common for condos/investments) | $\frac{\text{MonthlyRent} \times 12}{\text{MarketGrossYield}}$ | **0–15%** (sanity check / active for investor goals) |

#### Exact Rules for Key Adjustments
- **Exact period-to-latest time adjustment (M1 & M2):** Compute $r_{\text{time},j}(t_j \rightarrow t_T) = \frac{\text{Index}(t_T)}{\text{Index}(t_j)} - 1$ directly from the matching CBS **district** monthly/bi-monthly series (or the mode the Phase 5B local trend check selects), using only index periods published by the valuation date. **Never** apply a flat haircut across heterogeneous months in the same calendar year (e.g., an early-year sale vs. a late-year peak). If only summary/annual district figures are available in a draft run, label interpolated factors explicitly as `Provisional (Interpolated)` and replace with exact series CSV values before finalizing.
- **Subject-specific anchoring in M1 (do not regress to the pool median):** before averaging adjusted comps, place the subject in the pool's distribution of lot area, built area and price per built m². When the subject lies outside the pool's 20th–80th percentile on lot or built area, or is a distinct type (homestead / `נחלה`, an unequal or unverified duplex share, a flag lot, a house much newer or older than the pool), then: (a) weight comps by similarity on that trait (the nearest 3–5 on lot and built area carry most of the weight) instead of equally; (b) derive the lot and built-area adjustments from the pool's own data (lot value per m² from deals that differ mainly in lot; area elasticity from `trend_check.json` `beta_ln_area` or a local fit) instead of a flat heuristic; (c) flag `SUBJECT_OUTSIDE_COMP_RANGE` and add its uncertainty term. Equal-weight medians pull expensive houses down and cheap ones up: in backtests on Israeli house sales this was the largest error pattern.
- **M4 Long-Span Qualification & Cooling Rules:** A repeat-sales pair qualifies as an M4 anchor **only** if it shares `(gush, parcel, sub_parcel)` and matching `part_sold` tier, satisfies $|\Delta \text{area}| \le \max(25\text{ sqm}, 15\%)$, carries no `YEAR_BUILT_REGRESSION` flag, spans at least **5.0 years** ($t_2 - t_1 \ge 5.0$), and has its end sale $t_2$ within **24 months** of `valuation_date`. Time-cool each pair's end price from $t_2$ to $t_T$ ($P_2^{\text{cooled}} = P_2 \cdot [1 + r_{\text{time}}(t_2 \rightarrow t_T)]$) and compute $\text{CAGR}_{\text{cooled}} = (P_2^{\text{cooled}} / P_1)^{1/(t_T - t_1)} - 1$. If fewer than **2** pairs qualify, **deactivate M4 (`0%`)**, re-normalize remaining active weights, and show any single surviving pair strictly as a non-weighted sensitivity reference.
- **Renovation residual ($\Delta R$):** Compute strictly as a **depreciated remaining value** — *not* raw contractor invoice cost. If the renovation occurred $a_R$ years ago, apply physical/functional decay (e.g., expose as an explicit live slider in the dashboard from zero to full upper estimate). Maintain proportional transparency across methods via `renovation_model.method_pass_through` (share of $\Delta R$ each method adds): **1.0** for M1 and M5; **1.0** for M2/M3 and **0.5** for M4 when the renovation came after the subject's prior sale $t_0$ (it is not in $P_0$), else **0.0** for M2/M3/M4 (all three are anchored on $P_0$, which already prices it; lower weight in M4 to avoid double-counting normal upkeep embedded in repeat-sales CAGR); **1.0** for M6/M7 unless the model already captures renovation.
- **M5 depreciation inputs:** Useful life $L$ and floor $f_{\text{min}}$ are `Expert Heuristic` starting points (schema `residual_params` defaults), never baked-in constants: expose both as live dashboard sliders, because the depreciated building value moves directly with them.
- **Macro Modes:** Five time-trend modes: `No Cooling` (0%), `Base`, `CBS National`, `CBS District`, and `Local Proxy Curve` (only when Phase 5B ran); bundle ids `none|base|national|district|proxy`, default `base` when a proxy curve exists, else `district` (without a proxy `Base` is national, which M1–M3 use only as a sensitivity). `Base` is CBS National when no proxy curve exists, otherwise the ½ national + ½ proxy log-blend $(1 + r_{\text{base}}) = \sqrt{(1 + r_{\text{nat}})(1 + r_{\text{proxy}})}$: a few-gush proxy curve drifts with its deal mix, while the apartment-dominated national index under-reacts to the local segment, so the blend hedges both. When market movement is debated, always compute at least three presets: `No Cooling`, `Base`, and `CBS District` (or `Local Proxy Curve` when it exists).
- **Law of Total Variance (Mandatory Uncertainty Model):**
  Because methods share underlying market records, **never** report naive independent standard error ($\sqrt{\sum w_i^2 \sigma_i^2}$) as the confidence interval. Compute:
  $$\mu = \sum_i w_i \mu_i, \qquad \sigma^2_{\text{within}} = \sum_i w_i \sigma_i^2, \qquad \sigma^2_{\text{between}} = \sum_i w_i (\mu_i - \mu)^2$$
  $$\sigma_{\text{total}} = \sqrt{\sigma^2_{\text{within}} + \sigma^2_{\text{between}}}$$
  Report three intervals around gross $\mu$:
  - **68% ($\pm 1.00 \sigma_{\text{total}}$)**
  - **80% ($\pm 1.282 \sigma_{\text{total}}$)**
  - **95% ($\pm 1.960 \sigma_{\text{total}}$)**
  *(Explicitly note that when any $\sigma_i$ is an expert heuristic rather than sampling variance, these are **approximate credibility bands**, not textbook parametric confidence intervals. Always display naive independent SE in the audit table solely to explain why it is rejected.)*
- **Uncertainty terms and floors (after the Law of Total Variance):** method spread alone understates the error of a comparable-sales estimate. Add these terms in quadrature, $\sigma_{\text{total}}^2 \mathrel{+}= \sum_j \sigma_{\text{extra},j}^2$, each listed in the uncertainty table with its source:
  - **Time trend:** $\mu \times$ `headline.sigma_trend_share` from `trend_check.json`; when the check could not run, $\mu \times \tfrac12|\ln(1+r_{\text{district}}) - \ln(1+r_{\text{national}})|$ over the comps' typical span.
  - **Unverified lot share** (shared parcel without `נסח טאבו` / `הסכם שיתוף`): half the range of the lot-share sensitivity (Phase 5A), at least 6% of $\mu$.
  - **Comps' lot areas unknown** (Category A/B pool without registered lot areas): 5% of $\mu$.
  - **`SUBJECT_OUTSIDE_COMP_RANGE`:** 8% of $\mu$.
  - **`DATA_END_EXTRAPOLATION`:** 1% of $\mu$ per month between the latest comp in the data and the valuation date (`Expert Heuristic`, slider).
  - **Floor:** after the terms, $\sigma_{\text{total}}$ is at least 8% of $\mu$ (Dense), 12% (Moderate) or 15% (Sparse). These are `Expert Heuristic` values calibrated on backtests of this skill against real closing prices (log RMSE about 0.16, while method-spread-only bands covered about half their nominal rate); show them as live dashboard sliders.
- **Economic Ceiling Check (Category A/B):** Where a tear-down/plot comp exists, compute `Rebuild Ceiling = Land_Acquisition + Built_Area * C_new * (1 + VAT)` (noting exclusions: demolition, permits, design, yard landscaping, financing, time/risk, and contingency).
- **Repeat-Sale Diagnostics:** Check correlation between built area, lot area, and price ($r$); detect collinearity before trusting OLS; check whether price is driven primarily by land floor vs. built area.

### Phase 7 — CapEx, Legal/Permit Risk & Buyer Offer Strategy
1. **Immediate Buyer CapEx (`CapEx`):** Enumerate every known post-closing repair/completion item with realistic Israeli market ranges (itemized, checkbox-toggleable, **never** conflated with seller renovation credit or unpermitted-work legal risk).
   - Compute **Adjusted Fair Value** = $\mu - \text{CapEx}$.
   - If an asking price is provided, compute: Ask vs. $\mu$ (`NIS`, `%`, $z$-score, normal percentile), Ask vs. $\mu - \text{CapEx}$, and **All-In Ask** = $\text{Ask} + \text{CapEx}$ (explicitly noting exclusions: purchase tax `מס רכישה`, lawyer, brokerage, mortgage appraisal/fees, permit legalization).
2. **Offer Discipline Bands** (canonical percentage formula anchored strictly on $\text{netMu} = \mu - \text{CapEx}$ — never on the upper CI bound, and **never** using hardcoded fixed-NIS offsets across different price tiers):
   - Round each endpoint to the nearest step (halves round up), with the step chosen once from the $\text{netMu}$ price tier (`50,000 ₪` for $\ge 3\text{M ₪}$, `25,000 ₪` for `1.5M–3M ₪`, or `10,000 ₪` below `1.5M ₪`).
   - **Opening Bid Range:** Standard risk: **`netMu × [0.92, 0.96]`** (`4%–8%` below `netMu`). Elevated risk (unpermitted work, `broker_verbal` renovation/permit claims, sparse local sample, or active district cooling): widen to **`netMu × [0.89, 0.95]`** (`5%–11%` below `netMu`).
   - **Disciplined Fair-Close Zone:** **`netMu × [0.98, 1.02]`** (`±2%` around `netMu`, conditional on resolving title/permit issues and documenting any `broker_verbal` claims).
   - **Rational Walk-Away Ceiling:** **`min(netMu × 1.05, rebuild_ceiling_low)`** when an economic replacement ceiling is active (otherwise **`netMu × 1.05`**, i.e., `+5%` above `netMu`). If the rounded walk-away would exceed an active `rebuild_ceiling_low`, round it **down** to the step instead, so it never exceeds `rebuild_ceiling_low` (this always applies when the ceiling binds and is off the step grid).
   - **Provenance sensitivity rule:** When renovation credits rely solely on `broker_verbal` claims without invoices/permits, report the unverified downside case (e.g., `-25%` haircut or `R = 0`) and condition closing on inspection/documentation. Never discount legal/permit risk based on verbal broker assurances—protect via `AS-IS` exclusion and escrow holdback.
   - *(If user role is **Seller**, invert framing symmetrically to Listing Anchor `netMu × [1.04, 1.08]`, Realistic Closing Band `netMu × [0.98, 1.02]`, and Minimum Floor `netMu × 0.95`.)*
3. **Contextual Due-Diligence Checklist** (dynamically tailored to property type & discovered flags):
   - Always check: `נסח טאבו` / rights registry (`רמ"י` / `חברה משכנת` / lease expiration), local building file (`תיק בניין`) vs. actual built area, betterment levy (`היטל השבחה`), `ממ"ד` integrity, contractor quotes for all CapEx items.
   - Conditional flags: **Unpermitted alterations / facade changes** (warn against verbal broker promises; recommend `AS-IS` exclusion, escrow holdback, deadline, and lender-appraisal impact check!), **shared parcel / `מושע` agreements** (`הסכם שיתוף`), **condo bylaws & building reserve** (`תקנון בית משותף`), **corner/arterial noise & open-field zoning (`תב"ע`)**, **urban renewal status**.

### Phase 8 — Deliverable Generation (Summary + Interactive HTML Dashboard)
1. **Generate the single-file interactive HTML dashboard** following every requirement and QA assertion in `references/dashboard_blueprint.md` (saved as `<slug>_dashboard.html` — all CSS/JS inline in one file; CDN libraries (fonts, Tailwind, Chart.js) are optional enhancements, so every number and table must still render offline). Show the Guardrail 5 disclaimer in the dashboard header or footer, and run its QA checklist headlessly when Node is available (blueprint §4–5).
2. **Provide a concise executive response** referencing the dashboard, highlighting:
   - Headline weighted estimate, uncertainty bands, adjusted value after CapEx, and comparison to asking price (if supplied).
   - Key forensic findings (cap splits, settlement mislabels, data-entry errors, proxy time-slope results).
   - Recommended bid strategy & top 3–4 highest-impact due-diligence actions.
   - Any missing inputs (e.g., asking price, Tabu extract, renovation invoices, proxy gushim) that would tighten the estimate if provided.

---

## 5. Graceful Handling of Edge Cases

- **No asking price provided:** Hide/neutralize asking-price KPI card & Forest Plot markers; anchor bid strategy purely on $\mu - \text{CapEx}$.
- **No prior sale found for subject:** Automatically deactivate M2, M3, and M4; re-normalize weights across M1, M5 (if Category A/B), M6 (if dense), and/or M7 (if rental data exists). Inform the user explicitly.
- **No renovations reported:** Set `renovation_model.default_value = 0` (slider stays available for What-If exploration).
- **Zero local recent deals ($n = 0$):** Require user to provide adjacent peer gushim before outputting any market price; use them for absolute price only after user approval and the price-level check of the Phase 5B Strict Separation Rule (otherwise trend-only); never fabricate comps.
- **One local recent deal ($n = 1$):** M1 needs $\ge 2$ deals, so deactivate M1, show the deal as a non-weighted reference, and emit the Low-Sample Confidence Warning.
- **High collinearity in dataset:** Disable M6 (OLS), explain the correlation quantitatively, and keep M1 + M2/M3/M4/M5.
- **Multiple property units in one filing (`חלקה` split into apartments):** Treat by `sub_parcel` and verify condo registry area vs. Tax Authority reported sqm.
