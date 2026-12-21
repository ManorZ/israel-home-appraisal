"""Spec locks: whole-line / whole-section / occurrence-count checks on the skill text.

The verbatim anchors in spec_invariants.tsv only prove that a rule's text is still
present. They cannot see an added sentence that contradicts a rule, a rule that is
reworded somewhere they do not cover, or a repeated term that is renamed in one place.
The locks in spec_locks.json close those gaps:

  kind "lines"   - every line of the file that matches `pattern` (a Python regex) must
                   equal, in order, the stored `expected` list. Adding, deleting or
                   editing any matching line fails (e.g. every line that says
                   never / do not, every line that mentions CapEx together with sigma).
  kind "section" - the lines from the first line containing `start` up to (not
                   including) the next line containing `end` (or EOF when `end` is
                   null) must equal `expected` (blank lines / trailing spaces ignored).
  kind "count"   - `needle` must occur exactly `expected` times in the file.

`expected` values are generated from the frozen baseline by `python3 tests/lock_tool.py
--write` and must only be regenerated after a spec change has been reviewed and accepted
(and the oracle / eval expectations that depend on it updated in the same commit).
"""
import json
import os
import re

from _common import FILE_CODES, TESTS_DIR, read_skill_file

LOCKS_JSON = os.path.join(TESTS_DIR, "spec_locks.json")


def load_locks():
    with open(LOCKS_JSON, encoding="utf-8") as fh:
        return json.load(fh)["locks"]


def actual(lock, text=None):
    if text is None:
        text = read_skill_file(FILE_CODES[lock["file"]])
    lines = text.split("\n")
    kind = lock["kind"]
    if kind == "lines":
        rx = re.compile(lock["pattern"])
        return [l for l in lines if rx.search(l)]
    if kind == "section":
        start = next((i for i, l in enumerate(lines) if lock["start"] in l), None)
        if start is None:
            return None
        end = len(lines)
        if lock.get("end") is not None:
            end = next((i for i in range(start + 1, len(lines)) if lock["end"] in lines[i]), None)
            if end is None:
                return None
        # blank lines and trailing whitespace are not behaviour: ignore them
        return [l.rstrip() for l in lines[start:end] if l.strip()]
    if kind == "count":
        return text.count(lock["needle"])
    raise ValueError("unknown lock kind %r" % kind)
