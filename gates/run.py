"""Runs one of the Clouddecks gates on the repository in the current folder.

Usage: python gates/run.py <gate>

The gates: ascii, commits, form, hygiene, links, real-data, shared. Each one is described
at the top of its check_*.py file and in docs/ci/README.md. In a GitHub Actions run the
gate also reads the pull request from the event file; run by hand it reads the repository
only. The form gate has nothing to read outside a pull request.

Exit code 0: nothing found. 1: findings. 2: the gate could not run.
"""
import os
import sys

# The gate's own folder comes first, whatever the current folder holds.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_ascii
import check_commits
import check_form
import check_hygiene
import check_links
import check_real_data
import check_shared
from gatelib import run_gate

GATES = {
    "ascii": check_ascii.check,
    "commits": check_commits.check,
    "form": check_form.check,
    "hygiene": check_hygiene.check,
    "links": check_links.check,
    "real-data": check_real_data.check,
    "shared": check_shared.check,
}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in GATES:
        print(f"usage: python {argv[0]} <{'|'.join(GATES)}>", file=sys.stderr)
        return 2
    return run_gate(GATES[argv[1]])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
