---
type: llm
focus: trace
weight: 1
---

The Data Audit Gate reports 18 raw rows, 2 cross-file duplicates removed (16 unique rows), 12 grouped deals in primary scope, and the 2 out-of-scope deals (90002/60 and 90002/61) logged separately in the Audit / Neighbour bucket. Either way of counting is acceptable: "14 grouped deals, 12 primary + 2 audit" (grouping first) or "12 primary deals plus 2 audit-bucket rows" (boundary filter first, as in SKILL.md Phase 4 step order).
