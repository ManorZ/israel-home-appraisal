"""The estimate.json contract. Validators are added in a later task."""

EXAMPLE_ESTIMATE = {
    "target_id": "mkt-0000-00-2026-01-01",
    "valuation_date": "2026-01-01",
    "mu": 4500000,
    "sigma_total": 380000,
    "bands": {"68": [4120000, 4880000], "80": [4010000, 4990000], "95": [3760000, 5240000]},
    "methods": [
        {"id": "M1", "weight": 0.5, "mu": 4450000},
        {"id": "M2", "weight": 0.3, "mu": 4550000},
        {"id": "M3", "weight": 0.2, "mu": 4560000},
    ],
    "n_recent_comps": 7,
    "density_tier": "moderate",
    "assumptions": ["Interior condition assumed average."],
    "flags": [],
    "time_index": {"source": "CBS", "periods_used": ["2025-11", "2025-12"]},
    "orthophoto_year": 2025,
    "sources_used": ["bundle exports", "CBS index", "GovMap"],
    "exposure": {"saw_subject_price": False, "note": ""},
}
