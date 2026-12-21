#!/usr/bin/env python3
"""Show or regenerate the `expected` values in tests/spec_locks.json.

  python3 tests/lock_tool.py            # diff every lock against SKILL_ROOT (default: repo)
  python3 tests/lock_tool.py --write    # store the current SKILL_ROOT text as `expected`

Only use --write after the spec change it records has been reviewed and accepted.
The lock definitions (id, file, kind, pattern / start / end / needle, meaning) are
edited by hand in spec_locks.json; --write only fills in `expected`.
"""
import difflib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import SKILL_ROOT  # noqa: E402
from _speclocks import LOCKS_JSON, actual  # noqa: E402


def main(argv):
    with open(LOCKS_JSON, encoding="utf-8") as fh:
        data = json.load(fh)
    changed = 0
    for lock in data["locks"]:
        got = actual(lock)
        if got is None:
            print("[%s] section markers not found in %s" % (lock["id"], SKILL_ROOT))
            changed += 1
            continue
        if got != lock.get("expected"):
            changed += 1
            print("[%s] differs from stored expectation" % lock["id"])
            if isinstance(got, list) and isinstance(lock.get("expected"), list):
                sys.stdout.writelines(l + "\n" for l in difflib.unified_diff(
                    lock["expected"], got, "expected", "actual", lineterm="", n=0))
            else:
                print("  expected %r, actual %r" % (lock.get("expected"), got))
            if "--write" in argv:
                lock["expected"] = got
    if "--write" in argv:
        with open(LOCKS_JSON, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        print("wrote %s from SKILL_ROOT=%s" % (LOCKS_JSON, SKILL_ROOT))
    print("%d lock(s) differ (SKILL_ROOT=%s)" % (changed, SKILL_ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
