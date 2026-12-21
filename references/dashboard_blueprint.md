# Interactive HTML Dashboard Blueprint & QA Specification

This blueprint defines the mandatory single-file HTML deliverable generated in Phase 8 of `SKILL.md`. It must consume `APPRAISAL_BUNDLE` dynamically and support **any** Israeli property, city/village, sample size, and active method subset.

## 1. Architecture & Core Design Rules

* **Single-File Mandate:** Output exactly **one** self-contained `.html` file (`<slug>_dashboard.html`). Inline all CSS, JavaScript, and `APPRAISAL_BUNDLE` data. Use CDN links only for fonts (e.g., `Heebo` for Hebrew RTL, `Inter` for English LTR), Tailwind CSS, and Chart.js.

* **Offline Fallback:** The file is often opened offline or from a mail attachment, so CDN assets are enhancements only: every number and table, the Forest Plot SVG and every control must work from the inline file alone. Guard every Chart.js call with `typeof Chart === 'undefined'`; when it is missing, hide each chart canvas and show an inline note in its place (e.g., "charts need a network connection; the tables hold the same data"). Give fonts a system fallback and keep layout-critical CSS (tabs, print mode, `.num`) inline rather than in Tailwind classes.

* **Locale & Direction:** Set `<html lang="he" dir="rtl">` (or `en`/`ltr` from `meta.lang`). Wrap all numeric cells, ranges, dates, and formulas in a `.num` utility (`font-variant-numeric: tabular-nums; direction: ltr; display: inline-block;`).

* **Color Tokens:**

  * Deep Navy `#0F172A` (header, weighted total, print footer)

  * Royal Blue `#1D4ED8` (primary estimate, primary gush/comps, active tab)

  * Teal `#0D9488` (adjusted net value $\mu - \text{CapEx}$, net-land metrics)

  * Amber `#D97706` (asking price, market peak, renovation card, expansion outliers)

  * Crimson `#DC2626` (all-in ask, rebuild ceiling, legal/permit warnings, walk-away line)

  * Neutral Slate `#F8FAFC` / `#FFFFFF` / `#E2E8F0`

* **Adaptive Rendering:** Any disabled section (e.g., `asking_price == null`, `rebuild_ceiling.enabled == false`, `proxy_trend.enabled == false`, `repeat_sales_all.length == 0`, or condo mode omitting lot scatter) must hide cleanly or display an informative empty state — **never** show broken charts, `NaN`, or `undefined`.

## 2. Structural Layout (3 Tabs + Full Report Print Mode)

### Header (Sticky)

* Context badges (settlement/area, `(gush, parcel, sub_parcel)`, status, valuation date, property type).

* Subject subtitle dynamically pulled from `APPRAISAL_BUNDLE.subject`.

* **Advisory Disclaimer (SKILL.md Guardrail 5):** The header or footer (and the print footer) states that the dashboard is an analytical decision-support estimate, **not** a certified real-estate appraisal (`שומת מקרקעין מוסמכת`), legal opinion, or engineering inspection. The dashboard often travels without the chat that framed it, so it must carry this itself.

* Tab buttons: `One-Pager (Executive Summary)`, `Math & Methods Breakdown`, `Deals Data & Forensic Audit`.

* Toggle button: `Full Report / Print PDF` (displays all 3 sections vertically with `@media print` page breaks and triggers `window.print()`).

### Tab 1 — One-Pager (Executive Summary)

1. **Dynamic Top KPI Cards (up to 6, auto-grid):**

   * Weighted Estimate $\mu$ (`NIS/sqm` lot & built as applicable, `%` & CAGR vs. prior sale if present).

   * Asking Price (only if provided: `Ask - μ`, `%`, $z$-score, normal CDF percentile).

   * CapEx-Adjusted Value ($\mu - \text{CapEx}$, delta vs. asking price).

   * All-In Ask (`Ask + CapEx`, noting excluded closing/tax/permit fees).

   * Bid Strategy Summary (Opening bid, Fair-Close zone, Walk-Away ceiling — computed live via `APPRAISAL_BUNDLE.bid_strategy_params` percentage bands anchored to $\mu - \text{CapEx}$ and rounded to the `round_step_nis` price tier of the live $\mu - \text{CapEx}$; **never** hardcoded fixed-NIS offsets! Display an elevated-risk badge when `elevated_risk === true`. For `meta.user_role === 'seller'`, show Listing Anchor, Realistic Closing Band and Minimum Floor instead).

   * Economic Ceiling / Yield Card (`Rebuild Ceiling` for houses/plots, OR `Gross-Yield Equivalent` for apartments if available).

2. **Interactive SVG Forest Plot (Mandatory Component):**

   * Pure inline SVG (crisp at any DPI/PDF zoom).

   * **Segmented Mode Toggle:**

     * Mode A: `Gross + CapEx Marker` — plots raw statistical method estimates and 68%/80%/95% CI bands, **plus** distinct teal dashed line & diamond marker for $\mu - \text{CapEx}$ with horizontal bracket arrow labeled `-XXXK`, **plus** (if asking price exists) crimson dotted marker for $\text{Ask} + \text{CapEx}$ with `+XXXK` arrow.

     * Mode B: `Net (After CapEx)` — shifts all method bars, CI bands, and $\mu$ left by $-\text{CapEx}$ while keeping raw market benchmarks anchored (with clear caption explaining the shift).

   * **Dynamic X-Axis Bounds:** Compute `minX` and `maxX` dynamically across **all** rendered bars, 95% CIs, $\mu - \text{CapEx}$, `Ask`, `Ask + CapEx`, and `rebuild_ceiling` rounded outward to clean ticks so **zero markers ever clip**.

   * **Label Collision Avoidance:** Annotation labels (method names, $\mu$, $\mu - \text{CapEx}$, `Ask`, `Ask + CapEx`, rebuild ceiling, `-XXXK` / `+XXXK` arrows) must never overlap each other or fall outside the SVG `viewBox`. Close markers (e.g., $\mu$ next to `Ask`) are the normal case, not an edge case. Estimate each label's width (≈ characters × font size × 0.6 without a layout engine), place marker labels in stacked header lanes — each goes to the first lane where it clears every label already placed by a small gap, else opens a new lane — grow the SVG height with the lane count, and clamp a label that would cross the plot edge back inside (flipping `text-anchor` at the edges).

   * Explanatory subtitle stating clearly that statistical CIs reflect gross market value uncertainty while known CapEx is deducted separately.

3. **Four Strictly Separated What-If Control Cards (2×2 Grid, `no-print`):**

   * **Card 1 — Market Cycle & Macro (`תנאי שוק ומאקרו`):** Radio/button group from `macro_modes` (`No Cooling`, `Base`, `CBS National`, `CBS District`, `Local Proxy Curve` when present; initially `default_macro`) + live shekel delta badge vs. Base (`+ / - X NIS`).

   * **Card 2 — Property Condition & Renovation (`מצב פיזי ושיפוץ`):** Independent slider (`renovation_model`) showing live `R` and `ΔR` + explicit formula box showing how `ΔR` propagates into each active method (`method_pass_through`), plus `L` / `f_min` sliders (`residual_params`, `Expert Heuristic`) when M5 is active.

   * **Card 3 — Immediate Buyer CapEx (`השלמות קונה מידיות`):** Checkbox + slider per item in `capex_items`, live total badge, `Zero CapEx` button, `Reset Default` button, and explicit exclusion note for unpermitted-work legalization.

   * **Card 4 — Active Method Weights (`משקלי שיטות ההערכה`):** Sliders only for active methods, live normalized `%` readout, and an **all-zero guard** (falls back to equal weights with warning banner instead of dividing by zero).

   * Global `Reset All` button.

4. **Two Side-by-Side Summary Tables:**

   * **3 Uncertainty Intervals Table** (68% / 80% / 95% computed live via Law of Total Variance + explicit caveat on heuristic $\sigma_i$).

   * **Active Valuation Methods Table** (normalized weight, live $\mu_i$, $\sigma_i$, source badge `Empirical` / `Hybrid (Data + Heuristic)` / `Expert Heuristic`, concise formula basis).

5. **Up to 3 Responsive Chart.js Analytical Charts:**

   * Chart 1: **Annual Price Trend** (bar median + line mean + optional asking-price dashed line + peak highlight; includes proxy-gush slope overlay line if `proxy_trend.enabled`).

   * Chart 2: **Primary Value Driver Scatter** — for Category A/B: `Gross NIS/sqm Lot vs. Lot Area` (+ fitted power-law curve when valid, subject estimated star & ask triangle updated live). For Category C: `Price/sqm Built vs. Built Area or Year Built`.

   * Chart 3: **Repeat-Sales CAGR Horizontal Bar** (color-coded: same-size vs. major expansion; hidden cleanly if $<2$ pairs exist).

6. **Strategic Narrative Grid (2 Cards):**

   * Left card: **Offer & Negotiation Strategy** (generated from `narrative.bid_strategy_bullets`, aligned with `bid_strategy_params`).

   * Right card: **High-Impact Due-Diligence Checklist** (generated from `narrative.due_diligence_items`, prioritizing legal/permit flags and rendering visible provenance badges for `verified_doc` / `user_observed` / `broker_verbal` / `user_estimate` claims).

### Tab 2 — Deep-Dive Math & Methods Breakdown

* Context summary banner (subject specs, dates, prior sale).

* Formula cards for **each active method** (showing algebraic formula, substituted live numbers, assumptions, and source badge).

* **Live Comps Adjustment Matrix** (for M1 — updated dynamically whenever Macro or Renovation sliders change; footer mean, median, and sample SD $n-1$ **must** also update live!).

* **Live Law of Total Variance Table** (`w_i`, `mu_i`, `sigma_i`, `w_i * sigma_i^2`, `mu_i - mu`, `w_i * (mu_i - mu)^2`, showing `Within`, `Between`, `sigma_total`, and rejected naive independent SE side-by-side).

* **Sensitivity & Non-Weighted Reference Cards** (district/proxy sensitivity delta, disabled/rejected models like collinear OLS or biased BMN with exact quantitative reason why they were excluded).

### Tab 3 — Deals Data, Statistics & Forensic Audit

* **Interactive Recent Comps Table:** Sortable columns, filter chips (auto-generated from unique gushim/sub-areas in `deals_table`), text search input.

  * For Category A/B: Live `C_new` slider calculating depreciated building value, net land value, and net `NIS/sqm` land **plus** optional `Sync C_new with Method 5` checkbox that invokes `updateAll()` immediately.

  * Live **Net Residual Land Scatter Chart** (Category A/B) updated on every `C_new` slide.

* **Period Summary Table**, **Sub-Area / Neighbor Audit Table** (highlighting excluded neighboring settlements for contrast), and **Full Annual Summary Table** (showing $n$, median, mean, min–max, SD, median/sqm).

* **Repeat-Sales Pairs Table** (dates, years elapsed, prices, total %, CAGR, area change, classification badge).

* **Forensic Anomalies Card & Excluded Transactions Table** (every excluded deal with its SKILL.md Phase 4 / 5A reason: `INCOMPLETE_SHARE`, tiny fraction `part_sold < 0.25`, `year_built == 0` / `built_area_sqm <= 5` land-only filing (marked when kept as a land/plot reference), `LOT_AREA_EQ_BUILT_AREA` clerical error (excluded from built-area-dependent uses only), out-of-scope neighbour rows; a settlement-label mismatch is reported, not an exclusion).

## 3. Live Math Engine Rules (Bug Prevention)

1. **Zero hardcoded rounded results or fixed-NIS bid offsets:** Compute `mu_i`, `sigma_i`, `mu`, `sigmaWithin`, `sigmaBetween`, `sigmaTotal`, `naiveSE`, `z-score`, `normCDF(z)`, percentage-based bid bands (from `bid_strategy_params`, capped at `rebuild_ceiling.low_nis` when `cap_walk_away_at_rebuild === true` and rounded down to the step whenever nearest rounding would exceed the active rebuild ceiling), and comps-matrix totals **from raw constants inside `updateAll()`**. Exact period-to-latest factors (`comp_cool_factors`) must come from `macro_modes`.

2. **Never leave orphaned static tables:** If a table is computed dynamically (e.g., `comps-matrix-body` + `comps-matrix-foot`), remove any dead static-array references from `buildStaticTables()`.

3. **Every control triggers `updateAll()`:** Changing Macro mode, Renovation slider, CapEx checkbox/slider, Method Weight slider, Forest toggle, or `C_new` (when synced) must re-render KPIs, tables, Forest Plot, and subject chart markers synchronously.

4. **Separate `sigma_total` from `CapEx`:** Verify that adjusting a CapEx slider **never** alters `sigma_total` or raw CI width — it shifts `netMu`, `allInAsk`, bid bands, and the Forest Plot CapEx overlays.

## 4. Mandatory Pre-Delivery QA Checklist

Before delivering any generated dashboard to the user, verify every item below:

* [ ] **Single-file check:** Only one `.html` file generated; zero external local asset paths.

* [ ] **No leakage of prior properties:** Zero leftover strings, gush numbers, settlement names, or hardcoded caps from unrelated appraisals.

* [ ] **Exact DOM ID audit:** Every `document.getElementById(id)` call matches an existing ID in the HTML, and every declared static/dynamic variable is defined before use (zero `ReferenceError`).

* [ ] **All-zero weights guard:** Setting all weight sliders to `0` falls back gracefully to equal weights with a visible warning (no `NaN`).

* [ ] **CapEx reactivity test:** Toggling or dragging a CapEx slider visibly moves the Forest Plot `μ − CapEx` marker/arrow (Mode A) or shifts bars (Mode B), updates KPIs, and leaves `σ_total` untouched.

* [ ] **Dynamic Forest axis bounds:** Extreme CapEx or high/low renovation sliders never push any marker, label, or ceiling zone outside the SVG `viewBox`.

* [ ] **Comps matrix footer sync:** Changing Macro mode or Renovation updates both every row *and* the summary footer (`mean`, `median`, `sample SD`).

* [ ] **`C_new` sync checkbox:** Checking `Sync C_new with Method 5` and dragging `C_new` immediately updates Method 5, KPIs, and the Forest Plot.

* [ ] **Print layout check:** Clicking `Full Report / Print PDF` reveals all 3 tabs vertically, hides `.no-print` controls, and resizes all Chart.js canvases cleanly.

* [ ] **Number formatting:** Hebrew/RTL pages render numbers, negatives, dates, and ranges cleanly LTR inside `.num` spans without reversed minus signs or flipped decimals.

* [ ] **Split-cap `declared_consideration` guard:** Verify no multi-row filing double-counted a full-deal consideration (`DECLARED_FULL_DEAL_DUPLICATED`).

* [ ] **M4 eligibility & `YEAR_BUILT_REGRESSION` audit:** Verify M4 only uses pairs on the same `(gush, parcel, sub_parcel)` with matching `part_sold` tier, `span >= 5.0 yrs`, `t2 <= 24 mo`, similar built area, cooled end price, and zero `YEAR_BUILT_REGRESSION` flags (otherwise deactivated and weights re-normalized).

* [ ] **Percentage bid-band & provenance check:** Verify bid bands derive dynamically from `bid_strategy_params` (no hardcoded `-400K`/`-200K` offsets) and `broker_verbal` claims display visible unverified badges.

* [ ] **Offline fallback:** With Chart.js and every other CDN asset unavailable, all KPIs, tables, the Forest Plot and the controls still render and react, each chart canvas is replaced by its inline note, the DOM ID audit still passes, and no runtime error is thrown.

* [ ] **Advisory disclaimer:** The header or footer (and print layout) shows the SKILL.md Guardrail 5 not-a-certified-appraisal disclaimer.

* [ ] **Forest label collisions:** At default, Mode B, zero / extreme CapEx and low / high renovation, no two Forest Plot labels overlap and none falls outside the `viewBox`.

## 5. Headless QA Recipe

Run the checklist headlessly whenever Node is available: a manual click-through misses a `NaN` in a hidden tab or a label that overlaps only in Mode B. Write a throwaway script outside the deliverable (no code from earlier appraisals) with `node` + `jsdom` (`npm i jsdom` in a scratch folder):

1. Load the file with `new JSDOM(html, { runScripts: 'dangerously', pretendToBeVisual: true })`, stub `window.print`, and collect `error` events.
2. Run it twice: with no `Chart` global (the offline path) and with a minimal `Chart` stub class (`constructor`, `update`, `resize`) so the chart code executes too.
3. Let the script reach the live state (e.g., expose `window.__APPRAISAL__ = { state, model, updateAll }`).
4. Click every tab, macro mode, Forest mode, CapEx checkbox / slider, weight slider (including all zero), renovation, `C_new` with and without sync, `Reset All` and print. After each step assert: no runtime errors; no `NaN`, `undefined` or `Infinity` in the text of any leaf element or SVG `<text>`; every `getElementById` target exists.
5. Assert the invariants: a CapEx toggle changes net value (`μ − CapEx`) but leaves `σ_total` and the CI bands unchanged; switching macro mode changes `μ` (when the modes' factors differ); comps-matrix rows and footer change on Macro / Renovation; estimated label boxes (from `x`, font size and `text-anchor`) do not intersect and stay inside the `viewBox` in the label scenarios above.

Report PASS / FAIL per checklist item to the user. If Node is not available, say that QA was manual.
