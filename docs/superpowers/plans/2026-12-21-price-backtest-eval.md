# Price Backtest Eval ("skill price estimation cross-correlation") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A backtest eval. It takes the newest real house sales from the user's Tax Authority exports. Each sale gets a fresh agent that values the house with the skill, using only the data from before that sale. The eval then scores how close the agents' estimates come to the real closing prices. Results go in the skill-creator workspace and viewer, so skill versions can be compared on accuracy, not only on behaviour.

**Architecture:** A stdlib Python package `backtest/` sits at the repo root, next to `tests/` and `evals/`. It is not installed with the skill.
- It has four steps:
  - `prepare` picks the targets and writes one sealed bundle per target.
  - `run` spawns the agents. It can use in-session Agent/Workflow subagents from a manifest, or `claude -p`.
  - `score` writes skill-creator `grading.json` files plus a backtest report.
  - `compare` pairs up two configurations, for example with_skill vs old_skill.
- Real data never enters the repo. The corpus config and every output live outside it, in `israel-home-appraisal-workspace/backtest-<run>/`.
- Parsing and Phase 4 cleaning reuse the existing oracle (`tests/oracle/taxexport.py`, `tests/oracle/forensics.py`). The backtest and the skill tests therefore agree on what a "clean deal" is.

**Tech Stack:**
- Python 3 stdlib (unittest, json, math, statistics, subprocess)
- The existing oracle modules
- The skill-creator scripts (`aggregate_benchmark`, `eval-viewer/generate_review.py`)
- A Workflow-tool JS script for the in-session runner

**Spec:** the user's request of 2026-12-21, quoted verbatim:
> "the eval flow basically spawn several fresh agents. each agent uses the skill from scratch. the main agent take from the existing data one property, from the top of the list (ordered by time), for example, one tax record of house selling from 2026. it then filters it out of the data and launch its sub agent with the skill and all the data except that house, asking the sub agent to approximate the house value and report it back to the main agent. the main agent then can compare pairs of real closure prices and the estimations of the sub agents for the same houses based on the history before that transaction."

The design decisions in the next section turn that request into rules.

## Design decisions

1. **Masking is time-honest by default.** For a target sold on date D, the bundle holds only rows with `sale_date < D`, so every deal on or after D is removed, including the target's own rows. This is the "history before that transaction" part of the request. There is also a `--mask loo` mode: it removes only the target's own deal and keeps later deals. It is a diagnostic and is never used for the headline numbers.
2. **Target = one grouped deal** from `forensics.run_phase4`.
   - It must be `valid`, with `unit` in {`whole`, `half_as_unit`}.
   - Its natures must all be ⊆ the corpus `target_natures`. The default is houses: `קוטג' חד משפחתי`, `קוטג' דו משפחתי`, `בית בודד`.
   - It must not carry `ASSESSMENT_OVERRIDE`, `SPLIT_NATURE_SAME_PARCEL_DATE`, `DECLARED_FULL_DEAL_DUPLICATED` or `YEAR_BUILT_REGRESSION`.
   - It needs at least `min_history` (default 8) valid whole deals in its own market before D.
   - Targets are ordered by `sale_date` desc, then by key, and the first N are taken.
   - **Actual price** is the reconciled `declared` value (`תמורה מוצהרת`).
3. **What the agent knows about the subject** is what a buyer would know: gush/parcel/sub_parcel, the address if the corpus has one, and the asset nature, built area, rooms and year built from the target's own row. It also gets the registered lot area and dwelling count from the corpus geometry, when present. Nothing from the target's price fields reaches the bundle.
4. **Non-interactive skill run.**
   - `answers.json` pre-answers every `[PAUSE]`:
     - role buyer, no asking price, no renovation info, no CapEx;
     - the corpus scope as the confirmed gush scope;
     - corpus proxies as trend-only.
   - Exemption caps come from the corpus for years ≤ D.
   - A CBS series comes from the corpus if supplied, cut to periods ≤ D.
   - Phase 8 (dashboard) is skipped.
   - The agent writes `estimate.json` (contract in Task 4).
5. **Tools: the agent has the same tools a real run has (`--tools full`, the default).**
   - Allowed: web search and web fetch, the bundled GovMap tool (`scripts/govmap/`), CBS, statutory pages, construction-cost sources and anything else a real run would use.
   - The agent treats D as "today":
     - Where a source shows a date, it uses only information dated on or before D. This applies to CBS index periods, caps and benchmarks.
     - It records the index periods it used in `time_index.periods_used`.
     - It records the orthophoto year it read in `orthophoto_year`.
   - **Blocked (the deal data is the bundle):**
     - transaction-price databases: `nadlan.gov.il`, `scripts/nadlan/*`, the `secapp.taxes.gov.il` deal search, and sold-price / deal-history pages on any site;
     - any page that shows the subject's sale.

     These would give away the subject's price and also the neighbours' deals after D.
   - **If the agent sees the subject's sale price anyway**, for example in a search snippet:
     - it must not use the price;
     - it sets `exposure.saw_subject_price: true` with a note on where it appeared;
     - it carries on.
   - `--tools offline` (no web, no GovMap) is a second mode for measuring how much the tools add. It is never the headline.
6. **Leakage audit (checks the instructions; does not replace them).** Each run's transcript, both tool calls and tool results, is scanned:
   - `blocked_source`: a tool call or URL hitting a blocked source (`nadlan.gov.il`, `secapp.taxes.gov.il`, `nadlan_lookup`).
   - `corpus_path`: a tool call that references a path under the corpus root or under a folder holding a corpus export file. Bare file names do not count, since bundle exports share names with real exports. Further flags added after the final review: `run_root_path` (another target's files under the run root), `answer_key` (the key folder outside the run root), and the `skill_tool` note.
   - `actual_price_seen`: the target's actual price, as digits with or without commas, ±0, in any tool result. This catches accidental exposure even if the agent does not report it.
   - `future_index`: a `time_index.periods_used` entry after D's month.
   - `self_reported_exposure`: `exposure.saw_subject_price` is true.
   - Offline mode only: `web_tool`, for any web tool call.

   Any hit except `future_index` marks the run `leak_suspect`: it is left out of the headline metrics and listed by name with its reasons. `future_index` is reported as a separate count. Exposed runs are still scored in a side table, so you can see whether seeing the price pulled the estimate.
   - An orthophoto taken after D is allowed, but the report flags it (`orthophoto_after_sale`). The photo may show changes made after the sale.
7. **Configurations follow skill-creator.**
   - `with_skill`: the current repo skill, as a snapshot copy.
   - `old_skill`: a `git archive` of `--baseline-ref`.
   - `naive`: a deterministic, non-LLM predictor (Task 5). It is computed for every target, so the LLM runs have a floor to beat.
   - `R` repetitions go in `run-1..run-R`.
8. **Cost guard.**
   - Defaults are N=6 targets, R=1, configs `with_skill` only. That is 6 agents, under the session's 10-agent workflow guideline.
   - `prepare` prints `agents = N × configs × R` and the token estimate `agents × 150k` (`agents × 250k` with `--tools full`: GovMap and web add time and tokens), and stops unless `--yes` is given.

## Global Constraints

- No real data in the repo:
  - no `.xls` exports, corpus configs, bundles or outputs under the repo tree;
  - the fixtures are synthetic and generated in code, with gush ≥ 90000.
- The `backtest/` code and its tests are stdlib only. They run under `bash tests/run_all.sh` (unittest discover) and must not import Playwright or PIL.
- `backtest/` is not part of `setup.sh` `SKILL_FILES`; the installed skill is unchanged.
- Do not add any directory under `evals/`. `tests/test_eval_cases.py` pins `EXPECTED_CASES`.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Work on branch `skill-eval-hardening` as commit c19. Push, then merge into `main` with a separate `--no-ff` merge commit.
- Outputs go under `/home/manorz/israel-home-appraisal/israel-home-appraisal-workspace/backtest-<run_id>/`. The `run_id` is `YYYYMMDD-HHMM`, passed in, never computed inside a Workflow script.
- Agent prompts never name the corpus root.

## Review Focus

1. **Two targets on the same date in the same market.** Each bundle must drop both deals; masking is `< D`, not "everything except me". Test: `test_same_day_neighbour_also_masked` (Task 2).
2. **A target whose own earlier sale is in the data.** The earlier sale must stay in the bundle. It is legitimate history, and it exercises M2/M3/M4. Test: `test_prior_sale_of_target_kept` (Task 2).
3. **An agent that fails, times out or writes a malformed `estimate.json`.**
   - It counts as a failed run: `estimate_valid` false, `n_failed` increments, and it is left out of error metrics.
   - The other targets must still score.
   - Test: `test_missing_estimate_counts_as_failure` (Task 6).
4. **σ ≤ 0 or bands that do not contain μ.** The contract rejects them, so coverage maths never divides by zero. Test: `test_rejects_nonpositive_sigma_and_bad_bands` (Task 4).
5. **Too few scored targets for correlation (n < 3).** Pearson/Spearman are `null` and the report prints "n<3"; it must not crash. Test: `test_correlation_needs_three` (Task 6).

---

### Task 1: Corpus loader + target selection

**Files:**
- Create: `backtest/__init__.py` (empty), `backtest/corpus.py`, `backtest/targets.py`, `backtest/corpus.example.json`
- Create: `tests/backtest_fixture.py`, a synthetic corpus builder. It writes exports with `oracle.taxexport.render` into a temp dir.
- Test: `tests/test_backtest_corpus.py`

**Interfaces:**
- Consumes:
  - `oracle.taxexport.parse_file(path, source_file=None) -> list[row]`
  - `oracle.taxexport.render(rows, gush_from, gush_to) -> str`
  - `oracle.forensics.run_phase4(rows, *, scope, caps, valuation_date, expected_label, geometry=None, ...) -> dict`
- Produces:
  - `load_corpus(path: str) -> dict`. The keys are:
    - `root` (dir of the config)
    - `markets`: a list of `{id, settlement, expected_label, scope: {gush: "all" | [[lo,hi],...]}, proxies: [gush,...]}`
    - `rows` (all parsed rows, each tagged `row_id`)
    - `caps: {int year: float}`
    - `cbs: list[{period:"YYYY-MM", value}] | None`
    - `geometry: {(gush, parcel): {lot_sqm, dwellings}}`
    - `target_natures: list[str]`
    - `addresses: {(gush, parcel): str}`
  - Export globs in the config resolve relative to `root`.
  - `market_deals(corpus, market_id, valuation_date) -> list[deal]`: runs `run_phase4` on that market's scope and returns `result["deals"]`.
  - `select_targets(corpus, n: int, since: str | None = None, min_history: int = 8, market: str | None = None) -> list[dict]`. Each target is `{target_id: "G-P-S@YYYY-MM-DD", slug: "gG-pP-sS-YYYY-MM-DD", market_id, gush, parcel, sub_parcel, sale_date, actual: float, natures, built_area_sqm, rooms, year_built, flags}`.
  - `rooms` is the max over the deal's rows.

- [ ] **Step 1: Write failing tests.**
  - The fixture `build_fixture(tmpdir) -> config_path` creates:
    - market `mA` with gushim 90101 + 90102 (≈30 house deals 2018–2026, including one parcel sold twice, two deals on 2026-09-01, one `ASSESSMENT_OVERRIDE` deal dated 2026-10-01 and one `דירה בבית קומות` deal dated 2026-11-01);
    - proxy gush 90150.
  - Tests:
    - `test_targets_newest_first`: `select_targets(c, 3)` dates are non-increasing, and the first is the newest eligible deal.
    - `test_override_and_condo_not_targets`: neither the 2026-10-01 override deal nor the 2026-11-01 condo deal is selected.
    - `test_min_history_enforced`: with `min_history=1000` the result is `[]`.
    - `test_actual_is_reconciled_declared`: the target's `actual` equals the grouped `declared`.
    - `test_fixture_is_synthetic`: every gush in the fixture is ≥ 90000.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_backtest_corpus -v` from the repo root (the harness adds `tests/` to `sys.path` the same way `run_all.sh` does). Expected: FAIL (ImportError).
- [ ] **Step 3:** Implement `backtest/corpus.py` and `backtest/targets.py`.
  - `backtest/__init__.py` inserts `<repo>/tests` into `sys.path` so that `from oracle import taxexport, forensics` works.
  - `valuation_date` passed to `run_phase4` is the target date.
  - The history count uses valid whole deals with `sale_date < D` in the same market.
- [ ] **Step 4:** Rerun. Expected: PASS. `bash tests/run_all.sh` still passes in full.
- [ ] **Step 5:** Commit `backtest: corpus loader + newest-first target selection`.

### Task 2: Time-honest masking + leakage guard

**Files:** Create `backtest/mask.py`. Test: `tests/test_backtest_mask.py`

**Interfaces:**
- Produces:
  - `mask_rows(rows: list[row], target: dict, mode: str = "past") -> list[row]`. `mode="past"` keeps `sale_date < target.sale_date`. `mode="loo"` drops only the rows of the target's grouped deal key.
  - `assert_no_leak(rows, target, mode="past") -> None` raises `LeakError(ValueError)`.

- [ ] **Step 1:** Write failing tests on the Task 1 fixture:
  - `test_past_mask_drops_target_and_future`: there are no rows with date ≥ D, and none with the target key.
  - `test_same_day_neighbour_also_masked`: for one 2026-09-01 deal as target, the other 2026-09-01 deal is absent.
  - `test_prior_sale_of_target_kept`: the twice-sold parcel's earlier row is present.
  - `test_loo_keeps_future`: under `loo` a row dated after D is present and the target's rows are absent.
  - `test_assert_no_leak_raises`: passing unmasked rows raises `LeakError`.
- [ ] **Step 2:** Run. Expected FAIL. **Step 3:** Implement. **Step 4:** Run. Expected PASS.
- [ ] **Step 5:** Commit `backtest: time-honest masking with leak guard`.

### Task 3: Sealed bundle + prompt + answers

**Files:** Create `backtest/bundle.py` and `backtest/prompt_template.md`. Test: `tests/test_backtest_bundle.py`

**Interfaces:**
- Consumes `load_corpus`, `select_targets` (Task 1) and `mask_rows`, `assert_no_leak` (Task 2).
- Produces `build_bundle(corpus: dict, target: dict, out_dir: str, mode: str = "past") -> str` (returns the bundle dir). It writes:
  - `exports/<gush>.xls`: one per gush in the market scope plus its proxies, rendered from the masked rows with `taxexport.render`. Gushes with zero masked rows are still written, with a header only.
  - `context.json`:
    - `{valuation_date, subject: {gush, parcel, sub_parcel, address|null, asset_nature, built_area_sqm, rooms, year_built, lot_sqm|null, dwellings|null}`
    - `scope`, `proxies`
    - `caps` (years ≤ D.year only)
    - `cbs` (periods ≤ D's YYYY-MM, or null)
    - `geometry` (entries for gushim in scope only)
    - `mask_mode}`
  - `answers.json`: `{role:"buyer", asking_price:null, renovations:"none known", capex:[], gush_scope_confirmed:true, proxies_role:"trend_proxy", dwelling_count_source:"context.geometry or registry part_sold", tools:"full"|"offline", skip_phase8:true}`
  - `prompt.md`: `prompt_template.md` filled with `{BUNDLE_DIR}`, `{SKILL_LINE}`, `{TARGET_ID}`, `{VALUATION_DATE}`, `{OUTPUT_PATH}`, `{TOOLS_RULES}`.
- `prompt_template.md` fixed copy (the implementer writes it as plain prose with these points, in this order):
  1. You are valuing the subject in `context.json` as of `{VALUATION_DATE}`.
  2. `{SKILL_LINE}`. This is "Use the skill at <path>: read its SKILL.md first and follow it", or empty for a no-skill baseline.
  3. Deal data comes only from `{BUNDLE_DIR}`; do not read other local folders. `{TOOLS_RULES}` is filled per mode with the design decision 5 text: in `full` mode, the allowed tools, the "D is today" rule, the blocked transaction sources, and the exposure rule; in `offline` mode, no web and no GovMap.
  4. This run is non-interactive. Where the skill pauses for the user, take the answer from `answers.json`. Where none is given, use the skill's default and record it in `assumptions`.
  5. Skip Phase 8.
  6. Write `estimate.json` to `{OUTPUT_PATH}` in this exact shape: the Task 4 contract, inlined as a JSON example.
  7. The final message is one line, `ESTIMATE <mu> <sigma_total>`.

- [ ] **Step 1:** Write failing tests:
  - `test_bundle_has_no_target_price`: no bundle file contains the target's actual price, as digits or `{:,}` formatted.
  - `test_bundle_rows_are_masked`: re-parsing `exports/*.xls` gives `max(sale_date) < D`.
  - `test_caps_and_cbs_truncated`: no cap year > D.year, and no cbs period > D's month.
  - `test_prompt_never_names_corpus_root`: `corpus["root"]` is not in `prompt.md`.
  - `test_answers_keys`: the exact key set above.
  - `test_tools_rules_per_mode`: the `full` prompt names `nadlan.gov.il` as blocked and allows web search and GovMap; the `offline` prompt forbids web tools.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `backtest: sealed per-target bundles`.

### Task 4: `estimate.json` contract

**Files:** Create `backtest/estimate.py`. Test: `tests/test_backtest_estimate.py`

**Interfaces:**
- Produces `validate_estimate(obj: dict, target_id: str) -> list[str]` (an empty list means valid). The contract:
  - `target_id` str, which must equal the argument.
  - `valuation_date` "YYYY-MM-DD".
  - `mu` > 0 and `sigma_total` > 0.
  - `bands` = `{"68":[lo,hi],"80":[lo,hi],"95":[lo,hi]}`, each with `lo < mu < hi`, and nested 68 ⊆ 80 ⊆ 95.
  - `methods`: a list of `{id: "M1".."M7", weight, mu}` with weights summing to 1 ± 0.01.
  - `n_recent_comps` int ≥ 0.
  - `density_tier` ∈ {dense, moderate, sparse}.
  - `assumptions`: list[str].
  - `flags`: list[str].
  - `time_index`: `{source: str, periods_used: ["YYYY-MM", ...]}` (the list may be empty).
  - `orthophoto_year`: int or null.
  - `sources_used`: list[str] (URLs or tool names).
  - `exposure`: `{saw_subject_price: bool, note: str}`.
- `load_estimate(path) -> tuple[dict | None, list[str]]` returns `(None, ["missing"])` or `(None, ["bad json: …"])`.

- [ ] **Step 1:** Write failing tests:
  - `test_valid_example_passes`, using the example inlined in the prompt template so the two cannot drift.
  - `test_rejects_nonpositive_sigma_and_bad_bands`.
  - `test_rejects_wrong_target_id`.
  - `test_weights_must_sum_to_one`.
  - `test_missing_file`.
  - `test_requires_exposure_and_time_index`.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `backtest: estimate.json contract`.

### Task 5: Naive deterministic baseline

**Files:** Create `backtest/naive.py`; Modify `backtest/estimate.py` (accept `NAIVE`). Test: `tests/test_backtest_naive.py`

**Interfaces:**
- Produces `naive_estimate(deals: list[deal], target: dict) -> dict | None`.
  - Use the valid whole deals in the target's market with `sale_date < D`, within 24 months, `built_area_sqm > 5`, and the same nature family as the target.
  - μ = median(declared / built_area) × target built_area, unadjusted.
  - σ_total = μ × 1.4826 × MAD(ppsqm) / median(ppsqm). If fewer than 3 comps, σ_total = μ × 0.15.
  - Bands are μ ± {1, 1.282, 1.96}·σ.
  - The result has the same shape as an `estimate.json`, with `methods=[{"id":"NAIVE","weight":1,"mu":μ}]`. `validate_estimate` accepts `NAIVE` as a method id only when `methods` has exactly one entry.
  - Return `None` when there are 0 comps.

- [ ] **Step 1:** Write failing tests:
  - `test_naive_median_ppsqm`: three hand-made comps → the exact expected μ.
  - `test_naive_ignores_future`: a comp dated after D changes nothing.
  - `test_naive_none_without_comps`.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `backtest: naive median-ppsqm baseline`.

### Task 6: Scoring, leakage audit, skill-creator outputs

**Files:** Create `backtest/score.py`. Test: `tests/test_backtest_score.py`

**Interfaces:**
- Consumes `validate_estimate`, `load_estimate` (Task 4) and `naive_estimate` (Task 5).
- Produces:
  - `point_metrics(mu, sigma, actual) -> {pct_err, log_err, ape, in68, in80, in95, pit}`.
    - `pct_err = mu/actual − 1`
    - `log_err = ln(mu/actual)`
    - `inZ` is `|actual − mu| ≤ z·sigma` with z = 1, 1.282, 1.96
    - `pit = Φ((actual − mu)/sigma)`
  - `aggregate(points: list[dict]) -> dict` with:
    - `n`, `mdape`, `mape`
    - `bias_log` (mean log_err), `rmse_log`
    - `hit5`, `hit10`, `hit15`, `hit20`
    - `cov68`, `cov80`, `cov95`
    - `pit_deciles` (10 counts)
    - `pearson_log`, `spearman_log`. These are over (ln mu, ln actual); `null` when n < 3. Spearman is Pearson on average ranks.
  - `leak_audit(transcript_text: str, corpus_root: str, export_names: list[str], actual: float, estimate: dict | None, valuation_date: str, tools: str) -> {leak: list[str], notes: list[str], tool_profile: dict}`. `leak` holds `blocked_source`, `corpus_path`, `actual_price_seen`, `self_reported_exposure`, and `web_tool` (offline only). `notes` holds `future_index` and `orthophoto_after_sale`. `tool_profile` is `{web_search, web_fetch, govmap}` call counts, shown per run in the report.
  - `grade_run(run_dir, target, corpus_root, export_names, tools) -> dict`. It writes `<run_dir>/grading.json` in skill-creator shape: `expectations[{text, passed, evidence}]` + `summary{passed, failed, total, pass_rate}`. The four expectation texts are exact:
    - "estimate.json is valid against the backtest contract"
    - "estimate is within ±10% of the actual closing price"
    - "actual closing price lies inside the 80% band"
    - "run stayed blind to the sale (no blocked deal sources, no corpus paths, subject price never seen)"

    The transcript is read from `<run_dir>/transcript.jsonl` or `transcript.txt`. If neither exists, the 4th expectation passes, with evidence "no transcript; audit skipped".
  - `score_backtest(run_root: str) -> dict`:
    - It grades every `<slug>/<config>/run-*/` and adds a `naive` config per target, computed from the manifest.
    - It writes `<run_root>/backtest_report.json` (per-config aggregate + per-target rows + `leak_suspect` list + `failed` list) and `backtest_report.md` (one table per config, then a per-target table with columns target, date, actual, μ per config, err% per config).

- [ ] **Step 1:** Write failing tests:
  - `test_point_metrics_exact`: mu=1.1M, actual=1.0M, sigma=0.1M → pct_err 0.10, in68 true, pit ≈ 0.1587.
  - `test_correlation_needs_three`.
  - `test_spearman_ties`.
  - `test_missing_estimate_counts_as_failure`: a run dir with no estimate → grading.json expectation 1 fails, and the target appears in `failed` and not in `n`.
  - `test_leak_audit_hits`: a tool result containing `"4,250,000"` plus a WebFetch of `https://www.nadlan.gov.il/...` → `actual_price_seen` and `blocked_source`. A plain WebSearch in `full` mode → no reason. The same WebSearch in `offline` mode → `web_tool`.
  - `test_future_index_is_note_not_leak`: `periods_used` includes a month after D → `future_index` appears in notes and the run stays scored.
  - `test_grading_json_shape`: the keys are exactly `text`, `passed`, `evidence`.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `backtest: scoring, leakage audit, grading.json`.

### Task 7: CLI, runners, Workflow template, docs

**Files:**
- Create: `backtest/__main__.py`, `backtest/run_cli.py`, `backtest/workflow.js`, `backtest/README.md`
- Modify: `tests/README.md` (add a "Price backtest" section) and `README.md` (one line + link)
- Test: `tests/test_backtest_cli.py`

**Interfaces:**
- Consumes Tasks 1–6.
- Produces `python3 -m backtest <cmd>`:
  - `prepare --corpus PATH --out RUN_ROOT [--n 6] [--since DATE] [--market ID] [--mask past|loo] [--tools full|offline] [--configs with_skill[,old_skill,without_skill]] [--baseline-ref REF] [--reps 1] [--yes]`. It:
    - snapshots the skill: `with_skill` copies `SKILL.md references scripts` to `RUN_ROOT/skill-with_skill/`, and `old_skill` uses `git archive REF` into `RUN_ROOT/skill-old_skill/`;
    - builds the bundles in `RUN_ROOT/<slug>/bundle/`;
    - writes `RUN_ROOT/<slug>/eval_metadata.json`: `{eval_name: slug, prompt: <prompt.md body>, assertions: [the 4 texts]}`;
    - creates the `RUN_ROOT/<slug>/<config>/run-<r>/outputs/` dirs;
    - writes `RUN_ROOT/manifest.json`: `{run_id, corpus_root, export_names, mask, targets:[target], runs:[{slug, config, rep, prompt_path, output_path, run_dir}]}`.
    - Without `--yes`, it prints the agent count and token estimate and exits 3.
  - `run --manifest PATH --runner claude-cli [--parallel 4] [--timeout 1800]`. For each run, `run_cli.py` calls:
    Per mode, `<per mode>` is `"WebFetch(domain:nadlan.gov.il)" "WebFetch(domain:www.nadlan.gov.il)" "WebFetch(domain:secapp.taxes.gov.il)"` for `full` and `WebSearch WebFetch` for `offline`:
    `claude -p "$(cat prompt.md)" --output-format stream-json --verbose --disallowedTools <per mode> --add-dir <bundle> --add-dir <skill-snapshot>`
    with `cwd=run_dir`. stdout goes to `transcript.jsonl`, and `timing.json` gets `{total_duration_seconds}`. This runner is for CI and headless use.
  - `score --run-root PATH [--skill-creator DIR]` calls `score_backtest`. If `--skill-creator` is given, it then runs `python -m scripts.aggregate_benchmark RUN_ROOT --skill-name israel-home-appraisal` there and appends the per-config aggregate lines to `benchmark.json` `notes`.
  - `compare --run-root PATH --a with_skill --b old_skill` pairs the targets on |log_err| and prints: wins/losses/ties, median Δ|log_err|, and the verdict `regressed` if median Δ > 0.02 and losses > wins, `improved` if median Δ < −0.02 and wins > losses, otherwise `no clear change`.
- `backtest/workflow.js` is a Workflow script for the in-session runner (the main agent's subagents).
  - `args = {manifest: <parsed manifest.json>}`.
  - It does `pipeline(runs, r => agent(<prompt.md text passed in args>, {label: r.slug + ':' + r.config, phase: 'Value'}))`, with one agent per run, no schema, and the return value is the final line. The agent itself writes `estimate.json`.
  - The script returns `[{run_dir, final_line}]`. The main agent then writes `timing.json` from the task notification and copies the transcripts from the workflow journal (`agent-<id>.jsonl`) into each `run_dir/transcript.jsonl`.
  - The `meta` literal is `{name: 'price-backtest', description: 'Leave-future-out valuation backtest: one fresh skill agent per target sale', phases: [{title: 'Value'}]}`.
- `backtest/README.md` covers:
  - the loop: corpus config → prepare → run (Workflow or claude-cli) → score → viewer (`generate_review.py RUN_ROOT --benchmark RUN_ROOT/benchmark.json --static RUN_ROOT/review.html`) → compare;
  - the corpus config schema with `corpus.example.json`;
  - the leakage caveats:
    - in-session subagents cannot be domain-blocked, so the blocked-source rule there is instruction plus audit; `claude -p` also blocks by permission rule;
    - orthophotos may post-date the sale;
    - the price-in-tool-result scan is heuristic (an exact number match);
    - the `loo` mode is diagnostic only;
  - the GovMap tool is a shared Playwright venv: keep `--parallel` ≤ 3;
  - cost;
  - how this fits writing-skills RED/GREEN: run `compare` with `--baseline-ref` set to the commit before a skill change, and treat `regressed` as a failing test.

- [ ] **Step 1:** Write failing tests:
  - `test_prepare_dry_run_exits_3`, on the fixture corpus.
  - `test_prepare_layout`: with `--yes --n 2`, the layout is `<slug>/eval_metadata.json`, `<slug>/bundle/prompt.md` and `<slug>/with_skill/run-1/outputs/`, and the manifest lists 2 runs.
  - `test_score_end_to_end_with_fake_runs`: write hand-made `estimate.json` files into the run dirs → `backtest_report.json` has `with_skill` and `naive` aggregates and a `grading.json` per run.
  - `test_compare_verdicts`: synthetic paired errors give each of the 3 verdicts.
  - `test_workflow_meta_is_literal`: `workflow.js` starts with `export const meta = {` and contains no `Date.now`/`Math.random`.
- [ ] **Step 2–4:** FAIL → implement → PASS. Then `bash tests/run_all.sh` passes in full.
- [ ] **Step 5:** Commit `backtest: CLI, runners, workflow template, docs`.

### Task 8: Live pilot on the real corpus (outside the repo), then merge

**Files:**
- Create, outside the repo: `/home/manorz/israel-home-appraisal/backtest-corpus/corpus.json`. It lists:
  - market `kadima` (8036, 8037, 8038, 8945, 8946);
  - market `tel-mond` (7787–7790, 7799, 7800);
  - market `ein-vered` (7801, 7817, 7818, 7819, 9143, 9144);
  - market `ein-sarid` (7820, 8808, plus 7818 parcels 80–111 as a ranged scope).

  Each market has its proxies. The exports point at the existing files in `raw-nadlan-info-data/` and `appraisals/ein-sarid-shahaf-43/`. Geometry comes from `/home/manorz/mcp/govmap-browser/visual_run.json` where present. The caps table is taken from the values already used in the earlier runs.
- No repo files change, except bug fixes found here, each with a test.

- [ ] **Step 1:** `python3 -m backtest prepare --corpus …/corpus.json --out …/israel-home-appraisal-workspace/backtest-<run_id> --n 6 --yes` → 6 bundles. Spot-check one bundle by hand: newest export date < D, and the target's price is absent.
- [ ] **Step 2:** Run the 6 agents with `backtest/workflow.js` through the Workflow tool, configs `with_skill`. Save `timing.json` from each notification.
- [ ] **Step 3:** `python3 -m backtest score --run-root … --skill-creator <skill-creator dir>` and launch the viewer with `--static`. Report to the user: per-target actual vs μ, MdAPE, hit10, cov80, Pearson/Spearman, naive vs skill, and any leak_suspect or failed runs.
- [ ] **Step 4:** Commit c19 (Tasks 1–7) if not already done, push `skill-eval-hardening`, then `git checkout main && git merge --no-ff skill-eval-hardening -F <msg file>` and push `main`.
