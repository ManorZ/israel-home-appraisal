You are valuing the subject property described in `{BUNDLE_DIR}/context.json` as of {VALUATION_DATE} (target {TARGET_ID}). Produce a market-value estimate with an uncertainty range.

{SKILL_LINE}
Do not use the Skill tool; read the skill only from the path given above (or not at all if none is given).

Local deal data comes only from `{BUNDLE_DIR}` (the Tax Authority exports in `exports/`, and `context.json`); in full-tools mode the tools rules below may add the skill's masked deal client. Besides the bundle, you may read only the skill folder named above (when there is one, including its scripts such as `scripts/govmap/`) and write only to the output path below. Do not read any other local folder.

{TOOLS_RULES}

This run is non-interactive. Wherever the skill pauses for the user, take the answer from `{BUNDLE_DIR}/answers.json`. Where no answer is given there, use the skill's default and record that choice in `assumptions`.

Skip Phase 8 (the dashboard).

Write `estimate.json` to `{OUTPUT_PATH}` in exactly this shape (replace the example values with yours; `bands` must contain mu, sigma_total must be positive, method weights sum to 1). Each method `id` must be exactly one of M1, M2, M3, M4, M5, M6, M7 (the skill's method catalog); merge sub-variants of a method into one entry (no `M1b`):

```json
{ESTIMATE_EXAMPLE}
```

Your final message must be one line: `ESTIMATE <mu> <sigma_total>`
