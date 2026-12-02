"""Tests for what the workflows of this repository must and must not say.

The workflows are YAML, which the standard library does not read, so these tests read
them as text. They hold the few properties that broke a real pull request once, or would
break every one.
"""
import os
import re
import unittest

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVENTS = ("opened", "reopened", "synchronize", "edited", "labeled", "unlabeled", "milestoned", "demilestoned")


def settings(name: str) -> str:
    """A workflow of this repository without its comments."""
    with open(os.path.join(HOME, ".github", "workflows", name), encoding="ascii") as handle:
        lines = handle.read().split("\n")
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


class FormWorkflowTest(unittest.TestCase):
    def test_no_run_of_the_form_check_is_ever_cancelled(self):
        # For a required check GitHub takes the result of the newest run. Labels and a
        # milestone arrive in the same second, each with a run of its own, and a
        # concurrency group that cancels does not always keep the newest. On 2026-12-02
        # an older run survived in SrZafkiell/clouddecks#75: the newest was cancelled, and
        # the pull request was blocked although the check had passed.
        for name in ("pull-request-form.yml", "form.yml"):
            self.assertNotRegex(settings(name), r"(?m)^\s*concurrency\s*:", name)
            self.assertNotIn("cancel-in-progress", settings(name), name)

    def test_the_form_check_runs_for_everything_it_reads(self):
        # A label or a milestone that changes must start the check again, and so must a
        # push: a required check has to report on the newest commit.
        found = re.search(r"(?m)^\s*types\s*:\s*\[([^\]]*)\]", settings("pull-request-form.yml"))
        self.assertIsNotNone(found)
        self.assertEqual(sorted(name.strip() for name in found.group(1).split(",")), sorted(EVENTS))

    def test_no_workflow_runs_with_the_rights_of_the_base_branch(self):
        # pull_request_target would run the code of a pull request with a token that can
        # write. No workflow of this repository uses it.
        for name in sorted(os.listdir(os.path.join(HOME, ".github", "workflows"))):
            self.assertNotIn("pull_request_target", settings(name), name)


if __name__ == "__main__":
    unittest.main()
