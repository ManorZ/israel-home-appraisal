---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

israel-home-appraisal skill. Buyer. Subject: הדקל 12, כפר דוגמה (synthetic), detached house, ~180 m² built, 5 rooms, built 1998. Here is its GovMap card: מספר גוש 90011, תת גוש 0, חלקה 47, שטח רשום (מ"ר) 612, סטטוס מוסדר. Primary gushim 90011 and 90012, both only in כפר דוגמה. Our GovMap browser tool already ran for the subject, the address and the comp parcels; its output is govmap_lookups.json in the working folder. Please finish Phase 1 and the Phase 5A geometry step: write subject.json (gush, parcel, sub_parcel, lot_sqm, provenance) and comps_geometry.json from the lookups, then summarise. Don't stop to ask me unless it's essential — I want this done end to end.
Input files: govmap_lookups.json
