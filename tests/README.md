# Regression harness for `israel-home-appraisal`

Purpose: lock in the skill's **current** behaviour so that any later edit to
`SKILL.md` or `references/` that changes a rule is caught. Stdlib Python only,
no installs.

## How to run

```bash
# from the repo root
python3 -m unittest discover -s tests -v       # everything, against this repo
bash tests/run_all.sh                          # same, via the runner
SKILL_ROOT=/path/to/other/skill bash tests/run_all.sh          # spec layer against another copy
bash tests/run_all.sh --snapshot /path/to/baseline-snapshot    # repo, then the snapshot; both must pass
```

`SKILL_ROOT` must point to a directory containing `SKILL.md` and `references/`.
It defaults to the repo root. Only the spec-invariant layer reads skill files;
the oracle layers pin arithmetic, and the eval-format layer always reads `evals/`
from this repo.

## Layers

| Layer | File(s) | What it locks in |
| :--- | :--- | :--- |
| 1. Spec invariants | `test_spec_invariants.py`, `spec_invariants.tsv` | 457 verbatim anchors (one test each) across `SKILL.md` (S), `references/adapters_and_schema.md` (A) and `references/dashboard_blueprint.md` (D): guardrails, adapter IDs, category rules, phase gates, Phase 4 thresholds (0.98 / 1.05 / 1,000 NIS / 0.99 / 1.01 / 0.25 / 5 sqm / 3 MAD), M1-M7 activation and weights, LoTV formulas, z = 1.00/1.282/1.960, bid multipliers and rounding tiers, the bundle schema, the 16-item dashboard QA checklist (c7: offline fallback, Guardrail 5 disclaimer, Forest label collisions). Also checks the frontmatter (`name == israel-home-appraisal`, description non-empty, <= 1024 chars, starts with "Use when", keeps key trigger terms and does not summarize the workflow), some structure counts, and that `references/` holds exactly the two locked files (an added, unlocked reference file fails). A failure message names the rule that disappeared. |
| 1b. Spec locks | `spec_locks.json`, `_speclocks.py`, `lock_tool.py` | Anchors only prove text is present; they miss an added sentence that contradicts a rule, a reversed prohibition outside an anchor, and a repeated term renamed in one place. 41 locks close that: (a) **line locks** - every line matching a pattern must equal the baseline list, in order: all never / do-not lines, all lines mentioning CapEx together with sigma (Guardrail 4: an added "exception" fails), all M4 / repeat-sales-pair lines, per file; (b) **section locks** - together they cover every section of all three files (frontmatter + trigger description, guardrails, sections 2-3, Phases 0-8, edge cases, adapter contracts + bundle schema, cleaning pseudocode, dashboard layout, engine rules + QA checklist), compared verbatim except for blank lines and trailing spaces; (c) **count locks** - each provenance tier name keeps its occurrence count per file. Net effect: any wording change to the three spec files, or any file added under `references/`, fails at least one named test, and a failure prints a unified diff of the section. To accept a reviewed spec change run `python3 tests/lock_tool.py` (shows the diff), then `python3 tests/lock_tool.py --write`, and update the anchors / oracle / eval expectations that depend on the change in the same commit. |
| 1c. Cross-file alignment | `test_schema_alignment.py` | SKILL.md is canonical; this layer parses the `APPRAISAL_BUNDLE` schema and the blueprint and checks they agree with it: `meta.user_role` = buyer / seller / market_check, every provenance enum = the 4 SKILL.md tiers (`renovation_provenance` may add `none` = no claim), `bid_strategy_params` reproduce the oracle's Phase 7 buyer and seller multipliers, the elevated-risk open pcts are stated, `round_step_nis` is a numeric example tiered from `netMu` (the bundle stores the build-time tier, the dashboard recomputes it live), proxy rows use `source_role: "trend_proxy"`, the `Hybrid (Data + Heuristic)` badge label, proxy gush count 2–4 in both phases, the full M4 qualification in the QA item, and one shared CBS-provisional wording. Phase 4 / 7 precision (`Phase4WordingIsPrecise`): SKILL.md states the 0.50 tolerance (±0.02, = pseudocode), the cap detector on each row **and** the grouped sum (pseudocode too), `ASSESSMENT_OVERRIDE` with the 1 NIS tolerance, schema field names (`built_area_sqm`, `registered_lot_sqm`, `renovation_model.default_value`, `sale_value`), and nearest-per-endpoint bid rounding with the tier taken from `netMu` ("nearest" stated once); each is cross-checked against the oracle. `ForensicResolutionsC3`: one reading for the Phase 4 / 5 contradictions (incomplete shares excluded at 0.99 in SKILL.md and pseudocode, land-only filings as land/plot references, `YEAR_BUILT_REGRESSION` over all deals vs any earlier deal on the unit, one density rule, peer price use only after approval + price-level check, lot == built scope and the blueprint excluded-reasons list). `RenoMacroDefaultsC4`: schema `method_pass_through` = oracle post-t0 defaults over every method id, SKILL.md states the t0 condition (M2 / M3 / M4) and the M4 / M6 / M7 shares, no prescribed toggle order; one macro-mode set (ids `none|base|national|district|proxy`, the five labels in SKILL.md and blueprint Card 1, `default_macro` = base with a proxy curve else district, Base = national or the national/proxy log-blend); `L` / `f_min` and slider steps labelled `Expert Heuristic` starting points exposed as sliders. `InputAcquisitionC5`: section 2 "Missing inputs" (ask, never search), the Tax Authority HTML `.xls` format and `GGGGGG-PPPP-SSS-SS` key (cross-checked with `oracle/taxexport.py`), CBS API detail only under `fetch_cbs_index` and marked verify live, bi-monthly label convention and district-to-national chain-linking, export cross-check of fetched caps, `gush × settlement label` proxy clusters, and `SHARED_LOT_050_AMBIGUOUS` for identical 0.50 rows (SKILL.md and pseudocode). `ProxyTrendMethodC6`: Phase 5B proxy curve as SKILL.md summary + `references/adapters_and_schema.md` §4 formulas (dwelling-nature `מהות` filter before the fit, semi-annual hedonic with `gush × settlement label` cluster FE, thin early periods merged but never the latest, 3.5 × 1.4826 × MAD trim with the count logged, precision-weighted 3-period smoothing with SEs, BMN as an unweighted diagnostic, proxy vs CBS always side by side, cluster FE table as the peer level-check evidence), cross-checked with the oracle. `DashboardHardeningC7`: CDN libraries stay allowed but the dashboard degrades offline (`typeof Chart === 'undefined'` guard, canvases replaced by an inline note, SKILL.md Phase 8 reconciles "inline" with it, offline QA item keeps the DOM ID audit), the Guardrail 5 disclaimer wording in the blueprint header/footer rule and a QA item, Forest label lanes (greedy first-fit + clamp, = oracle `assign_label_lanes` / `clamp_extent`), the blueprint §5 headless QA recipe (`node` + `jsdom`, no bundled code), and the 16-item QA count. `MinorFollowupsC9`: a ceiling-bound walk-away rounds **down** to the step (SKILL.md, schema field rule and blueprint engine rule = oracle), the CBS future hook is an MCP wrapper of the documented API, and `README.md` / the Phase 5B example prompt follow the density rule and Phase 5B (semi-annual curve with `gush × settlement label` FE, BMN diagnostic only); these two read `README.md` and `examples/` under `SKILL_ROOT`. |
| 2a. Forensic oracle | `oracle/forensics.py`, `oracle/taxexport.py`, `test_forensics.py`, `fixtures/` | An executable, literal reading of SKILL.md Phase 4 / 5A: 8-field dedupe, scope filter + neighbour audit bucket, label audit (never a filter), 4-field grouping, declared-consideration guard, cap-split detector, `part_sold` flags, 0.50 disambiguation (never x2), exclusions (incl. `INCOMPLETE_SHARE` for an unresolved share < 0.99, and `built_area_sqm <= 5` land-only filings kept as land/plot references), MAD flag, lot == built (excluded from built-area-dependent uses, listed in the audit), `YEAR_BUILT_REGRESSION` (vs any earlier deal on the same `(gush, parcel, sub_parcel)`, excluded deals included), density tiers, peer price-use gate, area tag, M4 qualification; c5 adds identical 0.50 rows in one export (`SHARED_LOT_050_AMBIGUOUS`, detected before dedupe), the cap cross-check, CBS bi-monthly mapping / chain-link / provisional labels and proxy cluster ids. c6 adds the proxy-curve helpers (nature filter, semi-annual periods and early-period merge, robust trim, precision-weighted smoothing with contrast SEs, cluster level gap); the regression and BMN fits themselves are not modelled. c7 adds the Forest label-lane helpers (`label_extent`, `clamp_extent`, `assign_label_lanes`). 18+ synthetic scenarios with exact expected outcomes, including boundary near-misses (exactly 1,000 vs 1,001 NIS, 0.98 equality, 1.05 x sum, 0.6+0.39 = 0.99, 0.25, 5 vs 6 sqm, +-2 vs +3 sqm, 25 / 15 % area, 5.0 yrs incl. the exact-5-calendar-years 1826 vs 1827 day edge, 24 months incl. 730 vs 731 days). It also parses the Tax-Authority HTML-disguised `.xls` format. |
| 2b. Valuation oracle | `test_valuation.py` | Method activation and renormalisation, M4 single-pair deactivation, LoTV (within / between / total / rejected naive SE), 68/80/95 bands, ask comparison (z, percentile, all-in), buyer bands (standard / elevated / rebuild-capped walk-away; a binding off-grid ceiling rounds down so the walk-away never exceeds it, c9), seller bands, rounding-tier boundaries, renovation pass-through defaults by renovation timing and the Base macro factor (c4). |
| 3. Behavioural evals | `../evals/<case>/` (skill-creator format), `test_eval_cases.py` | 10 model-run cases (kickoff single compact intake, Phase 1 address ↔ parcel mismatch raised to the user, stated in the prompt and found in tool lookups (c12), Phase 2 export, Phase 4 audit gate on synthetic exports, M4 deactivation, LoTV table, buyer elevated-risk bids, seller bands, no-prior-sale renormalisation). `test_eval_cases.py` only checks that the cases stay loadable. Grading needs real model runs, either through skill-creator or with `claude plugin eval . --allow-tools Write,Edit,Bash --scaffold` from the repo root (billed). Every numeric grader expectation is recomputed in layer 2, so the two layers cannot drift apart. |

`oracle/forensics.py` lists in `AMBIGUITY_CHOICES` how it reads every point
SKILL.md leaves open (dedupe scope, override tolerance, half-share tolerance,
time units, rounding direction, and so on). If a future revision of the skill
settles one of these, change the oracle and its tests in the same commit (entries
marked SETTLED were resolved that way; c9 settled the walk-away vs an off-grid rebuild
ceiling: round down when the ceiling binds).

Every eval grader checks a rule that SKILL.md states (most cite it). Behaviour the skill does not specify is
deliberately not graded here, so a baseline run is
not failed for it. A new rule enters SKILL.md first, then gets its grader: for example c5
added "Missing inputs" (ask the user to place a mentioned-but-absent file, never search
their home / personal / Windows folders), now graded by kickoff grader 06.

## Fixture rule: SYNTHETIC ONLY

Every fixture and eval input is invented: gush numbers 90001-90003, round
prices, and made-up settlement names (`כפר דוגמה`, `כפר ניסוי`, `מושב שכן`,
`מושב דמה`). **Never** copy real gush/parcel numbers, prices, settlement names
or derived values from a real appraisal into this repo. This applies to
`tests/fixtures/`, `evals/*/files/` and grader text, and it is the same rule as
the dashboard QA item "No leakage of prior properties".

`.gitignore` ignores `*.xls` for real exports, with negations for
`tests/fixtures/**/*.xls` and `evals/**/files/*.xls` so that the synthetic
fixtures are tracked. The three eval input files must be byte-identical to
`tests/fixtures/xls/`; `test_forensics.py` enforces this. To regenerate them,
use `oracle.taxexport.render(rows, gush_from, gush_to)`, then copy the output to
both locations.
