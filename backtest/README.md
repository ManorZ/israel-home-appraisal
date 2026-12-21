# Price backtest (leave-future-out)

Measures how close the `israel-home-appraisal` skill gets to the price actually paid. For a
target sale on date D, a fresh agent gets only deals dated before D (a sealed bundle), values
the property with the skill, and writes `estimate.json`. The scorer compares it with the real
declared price. Stdlib only; the installed skill is unchanged (`backtest/` is not in `setup.sh`).

**Real data never enters this repo.** The corpus config, the Tax Authority exports, the bundles
and all outputs live outside the repo tree (for example
`../israel-home-appraisal-workspace/backtest-<run_id>/`). Only synthetic fixtures are tracked.

## The loop

1. **Corpus config** (JSON next to your exports; see `corpus.example.json`).
2. **Prepare**
   `python3 -m backtest prepare --corpus PATH --out RUN_ROOT [--n 6] [--since DATE] [--market ID] [--mask past|loo] [--tools full|offline] [--configs with_skill[,old_skill,without_skill]] [--baseline-ref REF] [--reps 1] [--parallel 3] [--run-id ID] [--yes]`
   `with_skill` is the committed HEAD (`git archive`); prepare refuses uncommitted changes in
   SKILL.md/references/scripts unless `--allow-dirty`. A non-empty RUN_ROOT is refused unless `--force`.
   Without `--yes` it prints `agents = N x configs x reps = K` and the token estimate, writes
   nothing and exits 3. With `--yes` it writes, under RUN_ROOT: skill snapshots
   (`skill-with_skill/` from `git archive HEAD`, `skill-old_skill/` from `--baseline-ref`),
   `<slug>/bundle/`, `<slug>/eval_metadata.json`, `<slug>/<config>/run-<r>/{prompt.md,outputs/}`,
   `manifest.json` and `workflow_args.json`.
3. **Run**, either way:
   - Headless: `python3 -m backtest run --manifest RUN_ROOT/manifest.json --runner claude-cli [--parallel 3] [--timeout 1800]`.
     Runs `claude -p` per run (binary from `$BACKTEST_CLAUDE_BIN`), cwd = run dir, transcript to
     `transcript.jsonl`, `timing.json` written; a failed or timed-out run is recorded and the batch continues.
   - In-session: pass `RUN_ROOT/workflow_args.json` as the `args` of the Workflow tool running
     `backtest/workflow.js` (one agent per run, batches of `parallel`). Afterwards the main agent
     writes each run's `timing.json` from the task notification and copies each agent's transcript
     (`agent-<id>.jsonl` in the workflow transcript directory, with any sidechain/subagent
     transcripts concatenated) to `<run_dir>/transcript.jsonl`. Without a transcript the leak
     audit is skipped for that run (grading says so).
4. **Score** `python3 -m backtest score --run-root RUN_ROOT [--skill-creator DIR]` writes
   `backtest_report.json`/`.md`, `grading.json` per run, and a deterministic `naive` baseline.
   With `--skill-creator` it also runs `scripts.aggregate_benchmark` there and appends per-config
   summary lines to `benchmark.json` `notes`.
5. **Viewer** `python3 -m scripts.generate_review RUN_ROOT --benchmark RUN_ROOT/benchmark.json --static RUN_ROOT/review.html`
   (from the skill-creator directory).
6. **Compare** `python3 -m backtest compare --run-root RUN_ROOT --a with_skill --b old_skill`
   pairs targets on mean |log_err| over scored runs and prints wins/losses/ties, the median
   delta, and a verdict: `regressed` (median > 0.02 and losses > wins), `improved` (median < -0.02
   and wins > losses), else `no clear change`.

## Corpus config

See `corpus.example.json`. Paths resolve relative to the config's directory.
`exports` (globs of `.xls` Tax Authority exports), `markets[]` (`id`, `settlement`,
`expected_label`, `scope` {gush: "all" | [[lo, hi]]}, `proxies` trend-only gushim), `caps`
{year: exemption cap}, `cbs` (optional index series, cut to periods before D's month),
`geometry` (lot area, dwellings), `target_natures` (default: detached/semi-detached houses),
`addresses`.

## Leakage caveats

- In-session subagents cannot be domain-blocked: the blocked-source rule there is instruction plus
  audit. `claude -p` also blocks by permission rule (`--disallowedTools`).
- Orthophotos and live web pages may post-date the sale; the report flags `orthophoto_after_sale`
  and `future_index` as notes, not leaks.
- The price-in-tool-result scan is heuristic: it matches the actual price as plain digits or with
  thousands commas only. Not matched: `5.48M`, `5 480 000`, Hebrew word forms such as "אלף".
- `--mask loo` (removes only the target's own deal, keeps later deals) is diagnostic only; never
  a headline number.
- Runs flagged `leak_suspect` are excluded from the headline metrics and listed by name.

## Operational notes

- GovMap is a shared Playwright venv: keep `--parallel` at 3 or less.
- Cost: about 250k tokens per agent with `--tools full`, about 150k with `--tools offline`. Default
  is 6 targets x `with_skill` x 1 rep = 6 agents.
- Fits writing-skills RED/GREEN: before a skill change, note the commit; after it, `prepare` with
  `--configs with_skill,old_skill --baseline-ref <commit before the change>` and run `compare`.
  Treat `regressed` as a failing test.
