# GovMap browser tool (bundled)

Headless-browser lookups on govmap.gov.il, driving the public web UI the way a person does
(the REST endpoints refuse direct calls). It implements the `resolve_parcel` and
`fetch_parcel_geometry` adapters of the skill. How to *interpret* what it returns is in
`references/govmap_reading.md`.

## Setup (once)

```bash
bash scripts/govmap/setup.sh            # prints GOVMAP_PY=/path/to/venv/bin/python
export GOVMAP_PY=...                    # the printed path
```

Needs Python 3.9+ and network access to govmap.gov.il. Chromium is downloaded by Playwright.
If setup is not possible (no network, no permission to install), fall back to the manual
GovMap prompts in SKILL.md Phase 1 / Phase 5A.

## Usage

Run from the working folder of the appraisal (outputs land there):

```bash
"$GOVMAP_PY" <skill>/scripts/govmap/govmap_parcels.py out.json [--visual DIR] ITEM [ITEM ...]
"$GOVMAP_PY" <skill>/scripts/govmap/govmap_parcels.py --rescore out.json     # recompute pool cues, no browser
```

| ITEM | What it does |
|---|---|
| `12345/67` | Parcel search → click the parcel's own search point → `parcel_card` (`שטח רשום`, `סטטוס`) + `block_card` (the גוש card; every card read is also in `all_cards`). Fallback clicks; a card is accepted only if גוש and חלקה match. |
| `--mark 12345/67` | Option (repeatable): draw that parcel as a red marker on its gush frame. Parcels resolved by other items in the same run are marked on their gush's frame automatically (gush items always run last), so `out.json 12345/67 gush:12345` marks the subject without `--mark`. Markers are listed in `visual.marks` (`frame_px`, `in_frame`). |
| `gush:12345` | Phase 1 boundary check. Switches on `רשויות מקומיות` + `שכונות`, searches the gush, fits the map to it, samples a 5 × 5 grid inside it and returns `block_card` and `boundary_check`: `authorities_interior` / `neighbourhoods_interior` (counts over interior points only), `authorities_at_edges_only`, `crosses_authority` and `needs_review`. With `--visual`, writes `DIR/gush_<g>_panel.png` (streets with boundaries + aerial of the whole gush). About a minute per gush. An authority that only touches the gush edge also sets `needs_review`, on purpose: the user decides the scope, so a flagged gush blocks Gate 1 until they do. |
| `addr:<street> 12א <town>` | Address search → exact address point → switches the `חלקות` layer on → click that point → the parcel card the address sits on (**address → parcel**). Also lists all `address_candidates` returned. `block_card` is `null` here (only the `חלקות` layer is on); the גוש number is on the parcel card. |

Address phrasing: use GovMap's official town name (the municipal name, often hyphenated) and attach
the letter to the number (`12א`). If only a street comes back, the tool retries town-first
(`<town> <street> 12`), which lists every letter variant (`12א`, `12ב`) with its point. The retry is
recorded in `town_first_retry` (query, result type, whether it was used); `address_candidates` merges
the address results of both searches. An empty list means GovMap has no address point for that
number: check the label on the streets frame and ask the user.

One item at a time, with pauses; the page is reloaded between items. Results are saved to `out.json`
after every item; a screenshot per item goes to `shots/`.

Run with no arguments or `--help` for the usage line.

## `--visual DIR`

For each parcel found: fit the map to the parcel's bounding box (GovMap's own `layers/extent`
answer), then capture the same frame twice: the **`רחובות ומבנים`** basemap (house numbers, building
footprints, parcel numbers) and the **`תצלום אויר`** basemap (aerial photo). Outputs:

- `DIR/<g>_<p>_panel.png`: both frames side by side, yellow = parcel bounding box (the parcel itself is
  the blue-outlined polygon inside it; rotated parcels fill only part of the box).
- `DIR/<g>_<p>_streets.png`, `DIR/<g>_<p>_aerial.png`: the raw frames. The aerial frame is captured with
  GovMap's blue selection highlight hidden, so colours are true (parcel boundary lines stay).
- `DIR/<g>_<p>_aerial_detail.png`: a tight crop of the parcel at GovMap's maximum aerial zoom (20, about
  0.15 m/px), enlarged to at least 1100 px wide. **Read small cues here** (pergolas, carports, balconies,
  rooftop units, pools). Zooming past 20 or a high-DPI render adds no detail: the enlargement only makes the
  native pixels easier to read.
- In `out.json` → `visual`: scale (`m_per_px`), box pixels, `pool_like_m2` and `pool_cue`
  (`pool` ≥ 8 m², `check` ≥ 3 m², else `none`) from the largest blue-water blob inside the box.
  This is a cue only: shade, tarps and blue roofs give false hits, covered pools give misses.
- `orthophoto_year`: the aerial photo's vintage, from the basemap layer name (`ortho_<year>`) or GovMap's
  `<year> אופק צילומי אוויר` label, or `null`.

The tool does **not** interpret the imagery. Read the panels (house numbers, dwelling count, pool,
storage, garden, parking, pergolas, extensions) as described in `references/govmap_reading.md`, and
raise any dwelling-count or address conflict with the user as SKILL.md requires.

Basemaps are raster PNG tiles, so house numbers exist only as drawn labels; there is no queryable
address layer in the public catalogue (checked 2026-12). GovMap's UI can change: if searches or
clicks stop matching, the selectors at the top of `govmap_parcels.py` are the first thing to check.
