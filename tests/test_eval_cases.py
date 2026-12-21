"""Layer 3 guard - behavioural eval cases stay loadable in skill-creator format.

Checks evals/<case>/ against skill-creator references/schemas.md "Test cases":
prompt.md settings block copied verbatim, case.yaml with quoted schema_version
and name == folder, >=1 grader each with the fixed header block, and the
scaffold trio (files/ + place-files.sh + context.scaffold_script + "Input files:"
line) present together. Grading itself needs real model runs (see tests/README.md).
"""
import os
import re
import unittest

from _common import REPO_ROOT

EVALS = os.path.join(REPO_ROOT, "evals")
SETTINGS = ("---\ntags: [skill-creator]\nmax_turns: 20\ntimeout_seconds: 600\n"
            "allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]\n---\n\n")
GRADER_HEAD = "---\ntype: llm\nfocus: trace\nweight: 1\n---\n\n"
PLACE_FILES = '#!/usr/bin/env bash\nset -eu\ncp -R "$(dirname "$0")/files/." .\n'
RESERVED = {"results", "mocks", "node_modules", "files", "true", "false", "null"}
EXPECTED_CASES = {
    "kickoff-single-compact-intake", "phase2-export-by-gush-only",
    "phase4-data-audit-gate-synthetic-export", "m4-single-pair-deactivated",
    "lotv-uncertainty-table", "buyer-bid-bands-elevated-risk",
    "seller-role-inverted-bands", "no-prior-sale-renormalizes-weights",
    "address-parcel-mismatch-asks-user", "address-parcel-mismatch-found-in-lookups",
    "dwelling-count-conflict-asks-user", "shared-lot-split-unverified",
}


def cases():
    return sorted(d for d in os.listdir(EVALS) if os.path.isdir(os.path.join(EVALS, d)))


def read(*p):
    with open(os.path.join(EVALS, *p), encoding="utf-8") as fh:
        return fh.read()


class EvalCaseFormat(unittest.TestCase):
    def test_case_set(self):
        self.assertEqual(set(cases()), EXPECTED_CASES, "eval case set changed")

    def test_each_case(self):
        for c in cases():
            with self.subTest(case=c):
                self.assertRegex(c, r"^[a-z][a-z0-9-]*$")
                self.assertNotIn(c, RESERVED)
                prompt = read(c, "prompt.md")
                self.assertTrue(prompt.startswith(SETTINGS), "settings block must be copied as is")
                body = prompt[len(SETTINGS):]
                self.assertTrue(body.strip(), "empty prompt")
                self.assertNotIn("\n---\n", body, "a bare --- line in the body would confuse the settings parser")
                y = read(c, "case.yaml")
                self.assertTrue(y.startswith('schema_version: "1.1"\nname: %s\nexpected_outcome: |\n' % c))
                self.assertRegex(y, r"expected_outcome: \|\n  \S")
                gdir = os.path.join(EVALS, c, "graders")
                graders = sorted(os.listdir(gdir))
                self.assertTrue(graders, "a case with no grader fails to load")
                for i, g in enumerate(graders, 1):
                    self.assertRegex(g, r"^%02d-[a-z0-9-]+\.md$" % i)
                    text = read(c, "graders", g)
                    self.assertTrue(text.startswith(GRADER_HEAD), g)
                    self.assertTrue(text[len(GRADER_HEAD):].strip(), g)
                has_files = os.path.isdir(os.path.join(EVALS, c, "files"))
                has_script = os.path.isfile(os.path.join(EVALS, c, "place-files.sh"))
                self.assertEqual(has_files, has_script)
                self.assertEqual(has_files, "context:\n  scaffold_script: place-files.sh" in y)
                if has_files:
                    self.assertEqual(read(c, "place-files.sh"), PLACE_FILES)
                    m = re.search(r"\nInput files: (.+)\n?$", body)
                    self.assertIsNotNone(m, "prompt must end with an 'Input files:' line")
                    listed = sorted(x.strip() for x in m.group(1).split(","))
                    self.assertEqual(listed, sorted(os.listdir(os.path.join(EVALS, c, "files"))))


if __name__ == "__main__":
    unittest.main()
