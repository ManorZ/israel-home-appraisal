# Israel Home Appraisal Skill (`israel-home-appraisal`)

A reusable, evidence-based residential property appraisal and buyer offer-strategy workflow for Israel. It guides a user (or future MCP/API adapters) from a raw street address or cadastral parcel ID to a forensically cleaned transaction dataset, an adaptive multi-method valuation with **Law-of-Total-Variance** uncertainty bands, a buyer CapEx and legal-risk review, and a self-contained **interactive single-file HTML dashboard**.

Designed with **zero hardcoded geography, tax caps, or market-level assumptions**—works across apartments, duplexes, detached houses, garden apartments, penthouses, and buildable plots in any Israeli city, town, moshav, or village.

**Price backtest:** `python3 -m backtest` measures the skill against real past sales (leave-future-out); see [backtest/README.md](backtest/README.md).

---

## Repository Structure

```text
israel-home-appraisal/
├── .gitignore
├── README.md
├── SKILL.md
├── setup.sh
├── examples/
│   └── prompt_examples_for_israel_home_appraisal.md
├── ein-sarid-shahaf-43-prompt-example.md
├── references/
│   ├── adapters_and_schema.md
│   ├── dashboard_blueprint.md
│   └── govmap_reading.md
├── scripts/
│   ├── validate_subject.py  # checks subject.json (schema: references/adapters_and_schema.md §2A)
│   ├── govmap/            # bundled GovMap headless-browser tool
│   └── nadlan/            # nadlan.gov.il address lookup + Phase 1 cross-check
│       ├── govmap_parcels.py
│       ├── README.md
│       ├── requirements.txt
│       └── setup.sh
├── evals/                 # behavioural eval cases (skill-creator format)
└── tests/                 # stdlib regression harness: bash tests/run_all.sh
```

| File | Role |
| :--- | :--- |
| `SKILL.md` | Core Agent Skill instructions: guardrails, property-type routing, phased interactive workflow (Phases 0–8), forensic cleaning, valuation math, bid strategy, and edge-case handling. |
| `references/adapters_and_schema.md` | Pluggable adapter contracts (`manual`, `web_search`, `mcp`, `api`, `scraper`), canonical `APPRAISAL_BUNDLE` JSON schema, and reference forensic cleaning pseudocode. |
| `references/dashboard_blueprint.md` | Single-file RTL/LTR interactive HTML dashboard spec (3 tabs + print-PDF mode, Gross/Net SVG Forest Plot, 4 separated What-If cards, live JS math engine, and QA checklist). |
| `references/govmap_reading.md` | How to read GovMap parcel cards, house-number labels and aerial photos: dwelling count, pools/storage/parking, dwelling-count conflicts, unverified lot splits. |
| `scripts/validate_subject.py` | Stdlib validator for the Phase 1 / 5A subject record `subject.json` (confirmed / pending / assumed fields, conflicts, Gate 1). |
| `scripts/nadlan/` | nadlan.gov.il address lookup (headless; never bypasses its anti-bot check) and the Phase 1 step 4 cross-check against deal rows (`crosscheck.py`, stdlib). |
| `scripts/govmap/` | Bundled headless-browser GovMap tool (parcel cards, address → parcel, whole-gush boundary check, streets + aerial frames, pool cue, photo year). One-time `bash scripts/govmap/setup.sh` (Playwright + Chromium in a private venv). |

---

## Quick Start

### Option A — Install as a Claude Code Skill (recommended)
Clone the repo and run the setup script. It installs the skill at user scope, so it works from any directory:

```bash
git clone git@github.com:ManorZ/israel-home-appraisal.git
cd israel-home-appraisal
./setup.sh
```

Then restart Claude Code and run `/israel-home-appraisal`, or just ask for a home appraisal in Israel.

| Command | What it does |
| :--- | :--- |
| `./setup.sh` | Links only `SKILL.md`, `references/` and `scripts/` into `~/.claude/skills/israel-home-appraisal/` (a `git pull` updates the skill). `README.md` and the example prompts are not installed. |
| `./setup.sh --copy` | Installs a standalone copy instead (re-run with `--force` to update). |
| `./setup.sh --force` | Replaces an existing install that points elsewhere. |
| `./setup.sh --uninstall` | Removes the installed skill. |

Honors `CLAUDE_CONFIG_DIR` if you keep your Claude config outside `~/.claude`.

### Option B — Start Manually in Any Chat
Attach or reference `SKILL.md`, `references/adapters_and_schema.md`, and `references/dashboard_blueprint.md`, then kick off with a prompt like:

```markdown
Use the israel-home-appraisal skill to appraise a property I am considering buying:
- Address (or gush/parcel/sub-parcel): <enter here>
- Role: buyer
- Asking price (optional): <enter here>
- Known notes (optional): detached/duplex/apartment, renovation year/scope, known defects or CapEx items
Guide me step by step from Phase 0.
```

---

## Workflow Overview

1. **Phase 0 — Kickoff & Intake:** Address or parcel ID, role (`buyer` / `seller` / `market_check`), optional asking price, renovation info, known CapEx, and unpermitted changes.
2. **Phase 1 — Canonical ID & Boundaries (`resolve_parcel`):** Confirm `(gush, parcel, sub_parcel)` on GovMap and cross-check `nadlan.gov.il`; document shared-gush settlement boundaries.
3. **Phase 2 — Tax Authority Exports (`fetch_tax_deals`):** Export residential transactions by **gush number only** (never by settlement name filter) over 10–15 years.
4. **Phase 3 — Statutory & Macro Lookups (`fetch_statutory_params`, `fetch_cbs_index`):** Fetch active VAT rate, Mas Shevach exemption caps for every year in the export, CBS national + district indices, and construction/renovation cost starting ranges.
5. **Phase 4 — Forensic Cleaning:** Deduplicate, filter strictly by parcel boundaries, aggregate split-tax filings, flag exemption-cap splits and `0.50` shared-plot duplex units, exclude invalid fractional/zero-area rows, and build repeat-sales pairs.
6. **Phase 5 — Geometry & Proxy Trend (`fetch_parcel_geometry`):** Collect GovMap registered lot areas and orthophoto cues (detached/duplex/plots); run proxy-gush slope modeling (semi-annual hedonic curve, BMN as a diagnostic) — mandatory when density is Sparse, recommended when Moderate, optional when Dense.
7. **Phase 6 — Adaptive Multi-Method Valuation:** Run only data-supported methods (Direct Comps, Peer Cohort, CBS Macro, Repeat-Sales CAGR, Cost/Residual Floor, Hedonic OLS when well-conditioned, and Gross-Yield Check) and combine with Law-of-Total-Variance intervals (68% / 80% / 95%).
8. **Phase 7 — CapEx, Legal Risk & Offer Strategy:** Deduct itemized buyer CapEx separately from $\mu$ (never folded into $\sigma_{\text{total}}$), evaluate asking price (`z`-score / percentile), and build bid bands and contract protections.
9. **Phase 8 — Deliverable Dashboard:** Output a concise executive summary plus a single-file interactive HTML dashboard validated against `references/dashboard_blueprint.md`.

---

## Modular Automation Roadmap (MCP / Scrapers)

Every external data step uses an abstract Adapter ID (`resolve_parcel`, `fetch_tax_deals`, `fetch_parcel_geometry`, `fetch_statutory_params`, `fetch_cbs_index`, `fetch_planning_zoning`, `fetch_tabu_extract`). You can replace any single manual prompt with an MCP server, API client, or scraper returning the normalized contract in `references/adapters_and_schema.md` without modifying the valuation rules or dashboard blueprint.

---

## Privacy & Git Hygiene

- Keep client/property-specific raw Excel exports (`.xls`, `.xlsx`, `.csv`), Tabu PDFs, screenshots, and generated `<slug>_dashboard.html` reports **out of this repository** (pre-configured in `.gitignore`).
- If you want to store a sanitized demo dashboard later, place it inside an `examples/` folder using anonymized data.

---

## Disclaimer

This skill produces **analytical decision-support estimates only**. It does **not** constitute a certified real-estate appraisal (`שומת מקרקעין מוסמכת`), legal opinion, tax advice, or structural/engineering inspection. Always verify ownership, permits, levies (`היטל השבחה`), and contractor quotes with licensed professionals prior to signing a binding agreement.
