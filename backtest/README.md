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
   `python3 -m backtest prepare --corpus PATH --out RUN_ROOT [--n 6] [--since DATE] [--market ID] [--strategy newest|spread|random] [--max-per-gush 2] [--seed 0] [--min-history 8] [--exclude-from MANIFEST] [--mask past|loo] [--tools full|offline] [--configs with_skill[,old_skill,without_skill]] [--baseline-ref REF] [--reps 1] [--parallel 3] [--run-id ID] [--yes]`
   Target selection: `--strategy spread` (default) round-robins across markets (newest eligible
   deal first) and, inside a market, across gushim, never takes two targets on one (gush, parcel)
   and caps picks per gush with `--max-per-gush` (default 2, both strategies); `newest` is plain
   newest-first; `random` is a seeded shuffle (`--seed`) with the same per-gush cap and one target
   per (gush, parcel). `--exclude-from` (repeatable) skips the targets of an earlier run's
   manifest.json, so a new round is out of sample. If fewer than `--n` targets qualify, it takes what exists. In full mode the bundle's
   `answers.json` carries `govmap_tool` (`installed`, `approved`, `python`: `$GOVMAP_PY` or
   `~/.cache/israel-home-appraisal/govmap-venv/bin/python` when that file exists) and the prompt
   grants the installed GovMap tool; the runner then also allows that python via `Bash(...)`.
   `with_skill` is the committed HEAD (`git archive`); prepare refuses uncommitted changes in
   SKILL.md/references/scripts unless `--allow-dirty`.
   Guards (all exit 2):
   - RUN_ROOT inside the corpus root or any export file's directory, or the corpus inside
     RUN_ROOT, is refused (dry run included).
   - A non-empty RUN_ROOT is refused unless `--force`, and `--force` deletes its contents only
     if `RUN_ROOT/manifest.json` exists (a previous run root); otherwise it refuses too.
   Without `--yes` it prints `agents = N x configs x reps = K` and the token estimate (plus a
   warning if RUN_ROOT is not empty), writes nothing and exits 3. With `--yes` it writes, under
   RUN_ROOT: skill snapshots (`skill-with_skill/` from `git archive HEAD`, `skill-old_skill/`
   from `--baseline-ref`; `scripts/nadlan/` is removed from both), `<slug>/bundle/` (no
   `prompt.md`: the per-run prompts are authoritative), `<slug>/eval_metadata.json`,
   `<slug>/<config>/run-<r>/{prompt.md,outputs/}`, `manifest.json` and `workflow_args.json`.
   **The answer key is written outside RUN_ROOT**, to the sibling `RUN_ROOT.key/key.json`
   (`{run_id, targets: [{slug, target_id, actual}]}`); the manifest's targets carry no
   `actual`, only `key_path`. Agents are only given paths under RUN_ROOT, and any reference
   to the key directory is the leak reason `answer_key`. Keep `RUN_ROOT.key/` next to RUN_ROOT
   for scoring.
3. **Run**, either way:
   - Headless: `python3 -m backtest run --manifest RUN_ROOT/manifest.json --runner claude-cli [--parallel 3] [--timeout 1800] [--allow-tool TOOL ...] [--model MODEL]`.
     Runs `claude -p` per run (binary from `$BACKTEST_CLAUDE_BIN`), cwd = run dir, transcript to
     `transcript.jsonl`, `timing.json` written; a failed or timed-out run is recorded and the batch continues.
     Paths (run dir, prompt, bundle, skill snapshot) all come from the manifest (relative ones
     resolve against the manifest's directory). If the batch exits for any reason (Ctrl-C
     included) every still-running agent's process group is killed.
     Permissions: `--permission-mode acceptEdits` and an explicit `--allowedTools` list,
     by default `Read Write Edit Glob Grep WebSearch WebFetch Bash(python3:*) Bash(bash:*)
     Bash(ls:*) Bash(cat:*)`; repeated `--allow-tool X` replaces that list. The runner never
     bypasses permission checks (no `bypassPermissions`, no `--dangerously-skip-permissions`),
     so a tool outside the list is denied, not prompted. `--model MODEL` is passed through as
     `claude --model MODEL` (for example `opus`). If headless WebFetch is denied, grant `curl`
     with `--allow-tool "Bash(curl:*)"` (repeat the other tools too, the flag replaces the list);
     the leak audit flags curl to blocked deal sources as `blocked_source`. `--disallowedTools` always holds
     `Skill`, so the installed `israel-home-appraisal` skill cannot be loaded; the prompt also
     says not to use the Skill tool and to read the skill only from the snapshot path it names
     (or not at all for `without_skill`).
   - In-session: pass `RUN_ROOT/workflow_args.json` as the `args` of the Workflow tool running
     `backtest/workflow.js` (one agent per run, batches of `parallel`). Afterwards the main agent
     writes each run's `timing.json` from the task notification and copies each agent's transcript
     (`agent-<id>.jsonl` in the workflow transcript directory, with any sidechain/subagent
     transcripts concatenated) to `<run_dir>/transcript.jsonl`. A run without a transcript
     cannot be audited: it gets the note `no_transcript`, fails the "stayed blind" expectation,
     is left out of the headline metrics and `compare`, and is counted as `n_no_audit` and
     listed under "No-transcript runs" in the report. In-session agents are not blocked from
     the Skill tool; a `Skill` tool call is reported as the note `skill_tool` (count
     `n_skill_tool` per config).
4. **Score** `python3 -m backtest score --run-root RUN_ROOT [--skill-creator DIR]` reads the
   actual prices from the manifest's `key_path` (error if the key is missing) and writes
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

See `corpus.example.json`. Paths resolve relative to the config's directory; `exports` globs may
also be absolute. Every export file's directory is recorded in the manifest (`export_dirs`) and
counts as corpus for the leak audit, like the corpus root.
`exports` (globs of `.xls` Tax Authority exports), `markets[]` (`id`, `settlement`,
`expected_label`, `scope` {gush: "all" | [[lo, hi]]}, `proxies` trend-only gushim), `caps`
{year: exemption cap}, `cbs` (optional index points `{series, period, value[, published]}`; a
bundle gets only the points published by D: a point's own `published` date, else day 15 of
period + `cbs_publication_lag_months` (CBS releases the dwelling index about 3 months after the
period label), else day 1 of the next month; they are written to `context.json` and
`cbs/<series>.csv`, live CBS is then denied (`WebFetch` rules) and a tool call to cbs.gov.il
is the leak `cbs_online`), `cbs_publication_lag_months`,
`geometry` (lot area, dwellings), `target_natures` (default: detached/semi-detached houses),
`addresses`.

## Leakage caveats

- In-session subagents cannot be domain-blocked: the blocked-source rule there is instruction plus
  audit. `claude -p` also blocks by permission rule (`--disallowedTools`), but only WebFetch to
  the nadlan.gov.il / www.nadlan.gov.il / secapp.taxes.gov.il domains (and all web tools with
  `--tools offline`). WebSearch results, and `curl`/`wget` or scripts run through Bash, are not
  blocked: they rely on the prompt's instruction plus the audit.
- Leak reasons: `blocked_source`, `corpus_path` (a path under the corpus root or any export dir,
  normalised and matched by whole path component; a bare export file name is not flagged,
  because bundle exports share names like `<gush>.xls`), `run_root_path` (a path under
  `RUN_ROOT/<slug>/` for another target's top-level slug directory, e.g. its bundle, whose
  deals post-date this target's sale; RUN_ROOT itself, its files such as `manifest.json`, the
  run's own slug and `skill-*` snapshots do not flag), `answer_key` (any reference to
  `RUN_ROOT.key/`), `actual_price_seen`, `self_reported_exposure`, and in offline mode
  `web_tool` (WebSearch, WebFetch, or a Bash command mentioning `govmap`).
- Path checks resolve path-like tokens (strings containing `/`) in every tool input against
  the run dir (the agent's cwd) and normalise `..`, so `<run_dir>/../../x` is not "local". A
  In a Bash command, `cd <path>` statements (split on `;`, `&&`, `||`, newlines) are followed, so relative paths after a `cd` resolve against the new directory; a path built at run time (for example by
  string concatenation in a script) is not seen.
- The price scan counts results of web/MCP/fetch/browser tools, Bash commands containing an
  `http://`/`https://` URL or `curl`/`wget`/`govmap` (a bare word "http" in a comment does
  not count), Read/Grep/Glob not wholly inside the bundle and run dir, and tool results with
  no matching tool call (fail closed).
- Orthophotos and live web pages may post-date the sale; the report flags `orthophoto_after_sale`
  and `future_index` as notes, not leaks.
- The price-in-tool-result scan is heuristic: it matches the actual price as plain digits or with
  thousands commas only. Not matched: `5.48M`, `5 480 000`, Hebrew word forms such as "אלף".
- `--mask loo` (removes only the target's own deal, keeps later deals) is diagnostic only; never
  a headline number.
- The `naive` baseline groups deals with oracle Phase 4 over the whole (unmasked) corpus and
  then uses only deals before D. The grouping flags (for example a later resale) can therefore
  reflect deals after D: a minor hindsight that does not affect any agent run.
- Runs flagged `leak_suspect` are excluded from the headline metrics and listed by name.

## Operational notes

- GovMap is a shared Playwright venv: keep `--parallel` at 3 or less.
- Cost: about 250k tokens per agent with `--tools full`, about 150k with `--tools offline`. Default
  is 6 targets x `with_skill` x 1 rep = 6 agents.
- Fits writing-skills RED/GREEN: before a skill change, note the commit; after it, `prepare` with
  `--configs with_skill,old_skill --baseline-ref <commit before the change>` and run `compare`.
  Treat `regressed` as a failing test.
