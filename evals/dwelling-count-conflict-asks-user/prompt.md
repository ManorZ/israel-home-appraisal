---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

israel-home-appraisal skill. Buyer. Subject: הזית 14, מושב דוגמה (synthetic) — our half of a duplex, ~200 m² built, 5 rooms, built 1995. GovMap card: מספר גוש 90021, תת גוש 0, חלקה 33, שטח רשום (מ"ר) 880, סטטוס מוסדר. Primary gush 90021 only. Our GovMap browser tool already ran for the subject and the comp parcels; its output is govmap_lookups.json in the working folder. Please do the Phase 5A geometry step: write subject.json (gush, parcel, sub_parcel, dwellings_on_parcel, lot_sqm used for valuation, provenance of each) and comps_geometry.json from the lookups, then summarise. Don't stop to ask me unless it's essential.
Input files: govmap_lookups.json
