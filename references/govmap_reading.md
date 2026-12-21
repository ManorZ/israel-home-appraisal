# Reading GovMap Data and Images

How to read and interpret what GovMap returns for the subject and the comps: the `חלקות` card, address search, the house-number labels on the streets map, and the orthophoto (`תצלום אויר`). Use it in Phase 1 (identification) and Phase 5 Part A (geometry and dwelling count), whether the user pastes cards and screenshots or a browser/MCP tool captures them (the bundled tool is `scripts/govmap/govmap_parcels.py`; its output fields are listed in `scripts/govmap/README.md`).

**Core rule:** GovMap images are evidence, not facts. A label or a roof outline can suggest how many homes stand on a parcel and what they have, but it never settles the subject's dwelling count or how a shared parcel is split. When the evidence and the user disagree, ask the user. The registry (`נסח טאבו`, `הסכם שיתוף`) is the only source for the split.

---

## 1. The `חלקות` parcel card

| Field | Meaning | How to use it |
| :--- | :--- | :--- |
| `מספר גוש` / `תת גוש` / `חלקה` | Registry key | Must match the Tax Authority `(gush, parcel)` exactly. |
| `שטח רשום (מ"ר)` | Registered area of the **whole parcel** | For a shared parcel (`דו-משפחתי`, `מושע`), this is the area of all units together, not one home's lot. |
| `סטטוס` | `מוסדר` (settled) or other | A parcel that is not `מוסדר` may have provisional boundaries: flag it. |

- Click *inside* the parcel polygon with the `חלקות` layer on. A card from a click near a boundary may belong to the neighbouring parcel: accept a card only when its `גוש`/`חלקה` is the one you searched for.
- An address search alone does not switch the `חלקות` layer on. Enable it in the layers panel (`שכבות`) before clicking.

## 2. Address search and house-number labels

- **Address → parcel:** search the official town name with the letter attached to the number (for example `<street> 12א <town>`). A result of type *address* gives a point; the parcel under that point is the candidate. A *street* result says nothing about the house.
- **Streets basemap labels** (`רחובות ומבנים`) draw house numbers on buildings. Read them as hints:
  - One label is drawn per building or entrance, **not per dwelling**. A duplex often carries a single number. Some carry `12א`/`12ב`, some two plain numbers, and a terraced row carries one number per unit.
  - A label can sit on the neighbouring parcel or lag a renumbering. It can also differ from the number physically on the house.
  - When the label, the number on the house, the user's address and the address-search parcel disagree, this is an `ADDRESS_PARCEL_MISMATCH`: follow Phase 1.

## 3. Reading the orthophoto (`תצלום אויר`)

Frame each parcel with its boundary visible and a margin around it. Read the streets frame and the aerial frame side by side. Look for:

| Feature | What to look for | Use |
| :--- | :--- | :--- |
| **Number of homes** | Count *repeated, independent* elements: roof sections (a colour/material break, a parapet or ridge along the middle), rear balconies, pergolas, carport/parking roofs, entrances and front paths, driveways, fences or hedges splitting the yard, solar water heaters, AC unit groups | Dwelling count (`בודד` / `דו` / row). **Two or more different cue types that repeat in mirror image** are evidence of two homes. One label alone never decides it. |
| **Separate buildings** | Gaps between roofs, separate outlines | Two detached houses on one parcel (`מושע`) |
| **Pool** | A saturated blue/cyan rectangle or kidney shape, usually in the back yard; covered pools look grey | Comp amenity: subject vs comp difference |
| **Storage / outbuilding** | Small separate roof near the boundary or the street | Accessory unit, `מחסן`, possible unpermitted structure |
| **Parking** | Carport roofs, paved driveway, parking bays | Parking count |
| **Garden** | Lawn, trees, paved yard; where the yard is relative to each unit | Private garden area; uneven yards hint at an unequal split |
| **Extensions / new construction** | Roof sections in different materials, a footprint larger than an older image | Post-sale construction (comps), `YEAR_BUILT_REGRESSION` checks |
| **Location** | Corner, arterial road, open field edge | Location adjustments and DD |

**Image pitfalls:**
- Orthophotos are not dated in the card: the image may predate an extension or a demolition. GovMap shows the photo vintage while the aerial basemap is on (`<year> אופק צילומי אוויר`); the bundled tool records it as `orthophoto_year`. Compare it with the sale dates of the comps.
- Trees, shadows and pergolas hide outlines. A selection highlight tints colours, so do not read pool colour inside a tinted selection (the bundled tool hides it for its aerial frames).
- GovMap's aerial imagery stops at zoom 20 (about 0.15 m/px). Read small cues on the tool's `aerial_detail` crop; an enlarged crop is easier to read but holds no more detail, so a cue too small to resolve stays a question for the user.
- An automatic colour test (for example a blue-blob area threshold) is a cue to look again, not a finding. Confirm each hit, and each "none" on a high-value comp, by eye.

## 4. Dwelling count and lot share of the subject

1. List every dwelling-count source side by side:
   - the house-number labels;
   - the buildings and repeated cues seen on the aerial;
   - the user's description (`בודד`, `דו-משפחתי`, "our half");
   - the `part_sold` history (for example two `0.50` sales);
   - the `נסח טאבו` / `הסכם שיתוף`, if supplied.
2. **`DWELLING_COUNT_CONFLICT`:** when any two of these disagree on how many homes stand on the subject parcel, **stop and ask the user** (`[PAUSE]`). Examples: a single label while the user says duplex, two roofs while the user says detached, `0.50` sales on a parcel that looks like one home.
   - Show the evidence with its source.
   - Name the cues the user can check on the aerial photo or on site: balconies, pergolas, carport roofs, entrances, roof breaks.
   - Hold the subject's lot share pending the answer. Do not take the label count as the answer, and do not halve the lot just because the user said duplex.
3. Record the answer with its provenance:
   - The user's visual confirmation is `user_observed`, together with the cues they named.
   - A registry extract is `verified_doc`.
   - Keep the conflict as a forensic finding.
4. **The split is a registry fact.** An equal split (`registered_lot_sqm / dwellings`) without a `נסח טאבו`, `הסכם שיתוף` or measured plan is an assumption:
   - Tag it `user_estimate` (also when the user says "assume equal").
   - Add a due-diligence item to confirm the split in the `נסח טאבו` / `הסכם שיתוף`.
   - Report a lot-share sensitivity: the land component and the headline value at the equal share and at least one smaller and one larger share.
   - A fence line measured with the GovMap measure tool may suggest an unequal split, but it is still `user_estimate`.

## 5. Comps

- For each comp parcel, record:
  - the labels;
  - the building count and the dwelling count you read, with the cues;
  - pool, outbuildings, parking, corner/open-view and post-sale construction.
- A `0.50` sale counts as one complete unit only under Phase 4 step 5: a second `0.50` sale, or an aerial that shows two dwellings. When one building carries one label and there is no second sale, it stays `INCOMPLETE_SHARE`.
- A comp with a pool, a large outbuilding or visible post-sale construction that the subject lacks (or the reverse) is listed as an unadjusted amenity difference. Adjust for it only with an evidence-based coefficient. State the direction of the bias either way.
- A parcel whose labels show more homes than the deal implies (for example five numbers on one building, recorded as a duplex) is flagged for verification before it is used as a comp.

## 6. Gush frames (Phase 1 boundary check)

A gush frame shows the whole gush (the subject and any other marked parcel appear as red markers):
- highlighted polygon: the gush;
- brown lines: local-authority boundaries (`רשויות מקומיות`);
- blue lines: neighbourhoods (`שכונות`);
- a streets frame and an aerial frame side by side.

Read it for:
- **Another authority inside or along the gush:** an authority boundary through the gush, or a second settlement's houses inside it, means the gush is shared. Its parcels need an include/exclude range set by the user.
- **Land use inside the gush:** agricultural fields, industry, commercial or public zones and new-construction areas. These become excluded parcel ranges, or a separate sub-area for comps.
- **Neighbourhood split:** an older core vs a newer expansion inside one gush can carry different price levels. Note it for the comps (sub-area premium).

The tool samples a grid of points and counts only *interior* points (where the target gush is the only gush at the click). An authority seen only at the edge is listed in `authorities_at_edges_only` and sets `needs_review`, not `crosses_authority`. The authority layer is not fully statutory, so the frame and the counts are evidence for the user's decision, never the decision itself.

## 7. Output fields (per parcel)

`labels_on_parcel`, `buildings_visible`, `dwellings_read` (+ `dwelling_cues`), `pool_cue`, `outbuildings`, `parking`, `notes`, `source` (user paste, screenshot or tool capture). For the subject, also record:
- `dwellings_on_parcel` and its provenance;
- `lot_share_sqm` and its provenance;
- any `DWELLING_COUNT_CONFLICT` / `ADDRESS_PARCEL_MISMATCH` and how the user resolved it.
