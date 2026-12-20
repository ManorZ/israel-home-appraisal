You are executing a blind validation run of the `israel-home-appraisal` skill.
Follow `SKILL.md`, `references/adapters_and_schema.md`, and `references/dashboard_blueprint.md` strictly from Phase 0 to Phase 8. Do NOT skip forensic checks or rely on prior knowledge of this settlement.

Subject inputs (Phase 0 already provided):
- Identifier: Gush 7820, Parcel 56, Sub-parcel 0 (Ein Sarid)
- Role: buyer
- Asking price: 6,600,000 NIS
- Qualitative notes & provenance:
  - Physical type/size: detached single-family house, ~250 sqm built, year built 1990 (cross-verify against Tax Authority export & GovMap).
  - Renovation (`broker_verbal`, no invoices/permits): massive renovation ~2018 (infrastructure + finishes, built area unchanged), no pool, no pergolas.
  - Permit/legal risk (`broker_verbal`): windows enlarged likely without a permit; broker claims sellers will legalize before sale.
- Planned immediate buyer CapEx (`user_estimate` — no contractor quotes yet): roller shutters throughout, new pergola, replace deck, replace shed floor, cosmetic repairs.
- Attachments: 3 raw Tax Authority gush exports (`8808`, `7820`, `7818`) + optional GovMap card/screenshot for `7820/56`. No proxy-trend gushim provided yet.

Run Phases 0–8 step by step (pause ONLY when you genuinely need missing parcel geometry, shared-gush boundaries, or orthophoto confirmations not present in the attachments). At the end, report:
1. **Exact data counts & forensic audit:** raw → deduplicated → primary → valid → excluded (with reasons), plus explicit checks for exemption-cap splits, `DECLARED_FULL_DEAL_DUPLICATED`, `YEAR_BUILT_REGRESSION`, lot-area == built-area errors, shared-lot `0.50` duplexes, and `יישוב` mislabeling.
2. **Live statutory & macro lookups:** VAT rate, single-home Mas Shevach exemption caps for every year in the exports, and full CBS national + matching district index series with separate peaks/drawdowns (mark any interpolated periods as `Provisional (Interpolated)` and note latest provisional CBS releases).
3. **Model & uncertainty table:** Active methods (explicitly report `M4` eligibility under `span >= 5.0 yrs`, `t2 <= 24 mo`, similar built area, cooled `P2`, and zero `YEAR_BUILT_REGRESSION` flags — deactivate and re-normalize if `< 2` pairs qualify), normalized weights, `μ`, `σ_within`, `σ_between`, `σ_total`, rejected naive independent SE, 68%/80%/95% credibility bands, `μ − CapEx`, Ask `z`-score/percentile, unverified-renovation downside check, and percentage-based bid bands from `bid_strategy_params` (with elevated-risk flag and economic rebuild ceiling cap).
4. **Generated `<slug>_dashboard.html`:** Single-file HTML driven strictly by one inline `APPRAISAL_BUNDLE` JSON object, passing every item in `references/dashboard_blueprint.md`'s Pre-Delivery QA Checklist (explicitly confirm `CapEx` sliders move the Forest Plot overlays without changing `σ_total`, and no hardcoded fixed-NIS bid offsets exist).