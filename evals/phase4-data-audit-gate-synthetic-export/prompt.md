---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Use the israel-home-appraisal skill. I'm appraising a detached house (Category A) in כפר ניסוי as a buyer; valuation date 2026-12-20. Phase 1 is confirmed: primary scope = gush 90001 (all parcels) + gush 90002 parcels 1-50; gush 90002 parcels 51+ belong to the neighbouring settlement מושב דמה. Phase 3 is done; treat these single-residence exemption ceilings as verified: 2016: 4,450,000; 2022: 4,600,000; 2023: 4,850,000; 2024: 5,000,000; 2025: 5,000,000. The attached files are my raw Tax Authority exports (the second 90001 file is an overlapping parcel-range export). Run Phase 4 forensic cleaning only and report the Data Audit Gate. For "recent comps" count valid whole-unit deals dated on or after 2023-12-20. Stop after the gate.
Input files: tax_90001.xls, tax_90001_p10-20.xls, tax_90002.xls
