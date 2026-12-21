"""Shared helpers for the regression harness (stdlib only)."""
import json
import os

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TESTS_DIR)
# SKILL_ROOT lets the same spec tests run against another copy of the skill
# (e.g. the frozen baseline snapshot or a candidate revision).
SKILL_ROOT = os.path.abspath(os.environ.get("SKILL_ROOT", REPO_ROOT))
FIXTURES = os.path.join(TESTS_DIR, "fixtures")

FILE_CODES = {
    "S": "SKILL.md",
    "A": "references/adapters_and_schema.md",
    "D": "references/dashboard_blueprint.md",
    "G": "references/govmap_reading.md",
}


def read_skill_file(rel):
    with open(os.path.join(SKILL_ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def load_scenarios():
    with open(os.path.join(FIXTURES, "forensic_scenarios.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    cfg = data["config"]
    keymap = cfg["short_keys"]
    defaults = cfg["row_defaults"]
    scenarios = {}
    for name, sc in data["scenarios"].items():
        rows = []
        for short in sc["rows"]:
            row = dict(defaults)
            for k, v in short.items():
                row[keymap[k]] = v
            if row["declared_consideration"] == "=sale_value":
                row["declared_consideration"] = row["sale_value"]
            rows.append(row)
        geometry = {tuple(int(x) for x in k.split("/")): v
                    for k, v in sc.get("geometry", {}).items()}
        scenarios[name] = {"rows": rows, "geometry": geometry, "description": sc["description"]}
    scope = {int(g): ("all" if r == "all" else [tuple(x) for x in r]) for g, r in cfg["scope"].items()}
    caps = {int(y): v for y, v in cfg["caps"].items()}
    return cfg, scope, caps, scenarios
