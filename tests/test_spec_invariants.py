"""Layer 1 - spec invariants.

Every behaviour-defining rule of the skill is pinned by a verbatim anchor
substring in SKILL.md or references/*.md (table: tests/spec_invariants.tsv,
columns: id, file code, anchor, meaning; S=SKILL.md, A=adapters_and_schema.md, G=govmap_reading.md,
D=dashboard_blueprint.md). One generated test per invariant. A failure means a
rule was removed or reworded: either restore it, or consciously update the
anchor (and the oracle / eval expectations that depend on it).

Run against another copy of the skill with SKILL_ROOT=<dir>.
"""
import difflib
import os
import re
import unittest

from _common import FILE_CODES, SKILL_ROOT, TESTS_DIR, read_skill_file
from _speclocks import actual, load_locks

TSV = os.path.join(TESTS_DIR, "spec_invariants.tsv")


def load_invariants():
    out = []
    with open(TSV, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.rstrip("\n")
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) != 4:
                raise ValueError("spec_invariants.tsv line %d: expected 4 tab-separated fields" % n)
            out.append(tuple(parts))
    return out


INVARIANTS = load_invariants()
_TEXT = {}


def text_of(code):
    if code not in _TEXT:
        _TEXT[code] = read_skill_file(FILE_CODES[code])
    return _TEXT[code]


def _make(inv_id, code, anchor, meaning):
    def test(self):
        self.longMessage = False  # do not dump the whole file on failure
        self.assertIn(
            anchor, text_of(code),
            "Behaviour-defining rule disappeared from %s [%s]: %s\n  missing anchor: %r\n  (SKILL_ROOT=%s)"
            % (FILE_CODES[code], inv_id, meaning, anchor, SKILL_ROOT))
    test.__doc__ = "%s: %s" % (inv_id, meaning)
    return test


class SkillMdInvariants(unittest.TestCase):
    """SKILL.md: guardrails, adapters, categories, phases 0-8, methods, LoTV, bids, edge cases."""


class AdaptersSchemaInvariants(unittest.TestCase):
    """references/adapters_and_schema.md: envelopes, adapter I/O, APPRAISAL_BUNDLE, cleaning pseudocode."""


class DashboardBlueprintInvariants(unittest.TestCase):
    """references/dashboard_blueprint.md: layout, reactivity engine, 16-item QA checklist."""


class GovmapReadingInvariants(unittest.TestCase):
    """references/govmap_reading.md: parcel card, labels, orthophoto cues, dwelling count and lot share."""


_CLASS = {"S": SkillMdInvariants, "A": AdaptersSchemaInvariants, "D": DashboardBlueprintInvariants,
          "G": GovmapReadingInvariants}
for _id, _code, _anchor, _meaning in INVARIANTS:
    _name = "test_" + re.sub(r"\W", "_", _id)
    assert not hasattr(_CLASS[_code], _name), "duplicate invariant id " + _id
    setattr(_CLASS[_code], _name, _make(_id, _code, _anchor, _meaning))


class SpecLocks(unittest.TestCase):
    """Whole-line / whole-section / count locks (spec_locks.json, see _speclocks.py).

    Presence-only anchors cannot see an added contradicting sentence, a reversed
    prohibition outside an anchor, or a repeated term renamed in one place; these can.
    """


def _make_lock(lock):
    def test(self):
        self.longMessage = False
        got = actual(lock)
        where = "%s [%s] (SKILL_ROOT=%s)" % (FILE_CODES[lock["file"]], lock["id"], SKILL_ROOT)
        if got is None:
            self.fail("Section markers %r .. %r not found in %s" % (lock.get("start"), lock.get("end"), where))
        if lock["kind"] == "count":
            self.assertEqual(got, lock["expected"],
                             "%s: %r occurs %d times, baseline %d. %s"
                             % (where, lock["needle"], got, lock["expected"], lock["meaning"]))
            return
        if got != lock["expected"]:
            diff = "\n".join(list(difflib.unified_diff(lock["expected"], got, "baseline", "current",
                                                       lineterm="", n=0))[:40])
            self.fail("Locked spec text changed in %s: %s\n%s\n(If intended: review, then run "
                      "tests/lock_tool.py --write and update dependent oracle/eval expectations.)"
                      % (where, lock["meaning"], diff))
    test.__doc__ = "%s: %s" % (lock["id"], lock["meaning"])
    return test


for _lock in load_locks():
    _name = "test_lock_" + re.sub(r"\W", "_", _lock["id"])
    assert not hasattr(SpecLocks, _name), "duplicate lock id " + _lock["id"]
    setattr(SpecLocks, _name, _make_lock(_lock))


class FrontmatterAndStructure(unittest.TestCase):
    """Frontmatter validity and structural counts that substring anchors cannot express."""

    def frontmatter(self):
        text = read_skill_file("SKILL.md")
        self.assertTrue(text.startswith("---\n"), "SKILL.md must start with a YAML frontmatter block")
        end = text.index("\n---", 4)
        return text[4:end]

    def test_frontmatter_name(self):
        m = re.search(r"^name:\s*(\S+)\s*$", self.frontmatter(), re.M)
        self.assertIsNotNone(m, "frontmatter lost its name: field")
        self.assertEqual(m.group(1), "israel-home-appraisal", "skill name changed")

    def description(self):
        fm = self.frontmatter()
        m = re.search(r"^description:\s*(>-|>|\|)?\s*\n((?:[ \t]+.*\n?)+)", fm + "\n", re.M)
        if m:
            return " ".join(l.strip() for l in m.group(2).splitlines() if l.strip())
        m = re.search(r"^description:\s*(.+)$", fm, re.M)
        self.assertIsNotNone(m, "frontmatter lost its description: field")
        return m.group(1).strip()

    def test_frontmatter_description(self):
        desc = self.description()
        self.assertTrue(desc, "description is empty")
        self.assertLessEqual(len(desc), 1024, "description longer than 1024 chars (%d)" % len(desc))

    def test_frontmatter_description_is_trigger_list(self):
        # c8: the description decides when the skill loads, so it must say WHEN to use it
        # (writing-skills: start with "Use when", list triggers) and not summarize the
        # workflow (a summary lets the agent follow the description instead of the body).
        desc = self.description()
        self.assertTrue(desc.startswith("Use when"), "description must start with 'Use when': %r" % desc[:60])
        for term in ("Israel", "asking price", "gush", "\u05d2\u05d5\u05e9", "Tax Authority",
                     "\u05de\u05d9\u05d3\u05e2 \u05e0\u05d3\u05dc\"\u05df", "GovMap", "CBS", "appraisal"):
            self.assertIn(term, desc, "description lost trigger term %r" % term)
        for step in ("Law-of-Total-Variance", "forensic", "dashboard", "step-by-step"):
            self.assertNotIn(step, desc, "description summarizes the workflow (%r); list triggers instead" % step)

    def test_qa_checklist_has_16_items(self):
        n = read_skill_file("references/dashboard_blueprint.md").count("* [ ]")
        self.assertEqual(n, 16, "Mandatory Pre-Delivery QA checklist must keep exactly 16 items (13 + c7 offline, disclaimer, labels), found %d" % n)

    def test_method_catalog_m1_to_m7(self):
        text = read_skill_file("SKILL.md")
        for i in range(1, 8):
            self.assertIn("| **M%d." % i, text, "Method catalog row M%d disappeared" % i)

    def test_pause_markers_present(self):
        self.assertGreaterEqual(read_skill_file("SKILL.md").count("`[PAUSE]`"), 1,
                                "no `[PAUSE]` marker left: phases no longer pause for manual input")

    def test_reference_files_exist(self):
        for rel in FILE_CODES.values():
            self.assertTrue(os.path.isfile(os.path.join(SKILL_ROOT, rel)), "missing skill file " + rel)

    def test_references_dir_has_exactly_the_locked_files(self):
        # Locks and anchors cover only the files in FILE_CODES; any other file under references/
        # (e.g. an "overrides.md" contradicting a locked rule) would be unchecked, so its mere
        # presence fails. To accept a new reference file, add it to FILE_CODES and lock it.
        ref = os.path.join(SKILL_ROOT, "references")
        found = sorted(os.path.relpath(os.path.join(d, f), SKILL_ROOT)
                       for d, _, fs in os.walk(ref) for f in fs)
        expected = sorted(rel for rel in FILE_CODES.values() if rel.startswith("references/"))
        self.assertEqual(found, expected,
                         "references/ content changed (SKILL_ROOT=%s): unlocked files would escape the harness"
                         % SKILL_ROOT)


if __name__ == "__main__":
    unittest.main()


class SkillLoaderSafety(unittest.TestCase):
    """Claude Code substitutes $0, $1, ... in SKILL.md with the skill's invocation arguments.
    A LaTeX span starting with a digit (e.g. `$1/SE^2$`) is silently corrupted when the skill
    is invoked with args, so SKILL.md must not contain `$<digit>`."""

    def test_no_dollar_digit_sequences_in_skill_md(self):
        text = read_skill_file("SKILL.md")
        hits = [m.group(0) for m in re.finditer(r".{0,20}\$\d.{0,20}", text)]
        self.assertEqual(hits, [], "SKILL.md contains $<digit>, which the skill loader replaces with arguments")
