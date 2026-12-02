"""Tests for gatelib: the event, the repository and the report.

Run from the repository root:
    python -m unittest discover -s gates -p "test_*.py"
"""
import io
import json
import os
import tempfile
import unittest

import gatelib
from gatelib import Event, GateError, Report, load_event, shown
from testlib import GateTest, pull_request

DASH = chr(0x2014)


class ShownTest(unittest.TestCase):
    def test_ascii_passes_through(self):
        self.assertEqual(shown("plain text: 1, 2"), "plain text: 1, 2")

    def test_everything_else_is_escaped(self):
        self.assertEqual(shown("a" + DASH + "b"), "a\\u2014b")
        self.assertEqual(shown(b"a\xff"), "a\\ufffd")
        self.assertEqual(shown("tab\there\x1b[0m"), "tab\\x09here\\x1b[0m")
        self.assertEqual(shown("one\ntwo"), "one\\x0atwo")

    def test_long_values_are_cut(self):
        self.assertEqual(shown("x" * 20, limit=5), "xxxxx...")


class EventTest(unittest.TestCase):
    def write(self, payload) -> str:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
            json.dump(payload, handle)
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_no_event_outside_github(self):
        event = load_event({})
        self.assertIsNone(event.pull_request)
        self.assertEqual((event.title, event.base_sha, event.by_dependabot), ("", "", False))

    def test_pull_request_fields(self):
        payload = {"pull_request": {"title": "docs: t", "body": None, "user": {"login": "octocat"},
                                    "base": {"sha": "a" * 40}, "head": {"sha": "b" * 40, "ref": "docs/1-x"}}}
        event = load_event({"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": self.write(payload)})
        self.assertEqual(event.title, "docs: t")
        self.assertEqual(event.body, "")  # a pull request without a body
        self.assertEqual((event.base_sha, event.head_sha, event.branch), ("a" * 40, "b" * 40, "docs/1-x"))
        self.assertFalse(event.by_dependabot)

    def test_dependabot_is_known_by_the_author_github_sets(self):
        event = Event("pull_request", {"pull_request": {"user": {"login": "dependabot[bot]"}}})
        self.assertTrue(event.by_dependabot)
        self.assertFalse(Event("push", {"pull_request": {"user": {"login": "dependabot[bot]"}}}).by_dependabot)

    def test_a_push_is_not_a_pull_request(self):
        event = load_event({"GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_PATH": self.write({"after": "c" * 40})})
        self.assertIsNone(event.pull_request)

    def test_a_broken_event_file_stops_the_gate(self):
        path = self.write([])
        with self.assertRaises(GateError):
            load_event({"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": path})
        with self.assertRaises(GateError):
            load_event({"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": path + ".missing"})


class RepoTest(GateTest):
    def test_tracked_blob_and_modes(self):
        self.repo.add("a.txt", b"one\r\ntwo")
        self.repo.add("tool.sh", b"#!/bin/sh\n", mode="100755")
        self.repo.add("link", b"a.txt", mode="120000")
        self.repo.add("vendor/module", mode="160000")
        entries = {entry.path: entry for entry in self.repo.tracked()}
        self.assertEqual(sorted(entries), ["a.txt", "link", "tool.sh", "vendor/module"])
        self.assertEqual(self.repo.blob(entries["a.txt"]), b"one\r\ntwo")  # no line-ending conversion
        self.assertEqual([entry.path for entry in self.repo.files()], ["a.txt", "tool.sh"])

    def test_binary_is_what_gitattributes_declares(self):
        self.repo.add(".gitattributes", "*.png binary\n*.dat -text\n")
        self.repo.add("a.png", b"\x89PNG\x00")
        self.repo.add("b.dat", b"\x00\x01")
        self.repo.add("c.bin", b"\x00\x01")
        self.assertEqual(self.repo.declared_binary(), {"a.png", "b.dat"})
        self.assertEqual(sorted(entry.path for entry, _ in self.repo.text_files()), [".gitattributes", "c.bin"])

    def test_commits_of_a_range_oldest_first(self):
        base = self.repo.commit("chore: base\n\nWhy.\n")
        first = self.repo.commit("docs: first\n\nWhy.\n")
        second = self.repo.commit("docs: second\n\nWhy.\n")
        commits = self.repo.commits(base, second)
        self.assertEqual([commit.sha for commit in commits], [first, second])
        self.assertEqual([commit.subject for commit in commits], ["docs: first", "docs: second"])
        self.assertEqual(commits[0].message, b"docs: first\n\nWhy.")
        self.assertEqual(commits[0].parents, 1)
        self.assertEqual(self.repo.pull_request_commits(Event()), [])
        self.assertEqual(len(self.repo.pull_request_commits(pull_request(base, second))), 2)

    def test_a_range_git_does_not_have_stops_the_gate(self):
        head = self.repo.commit()
        with self.assertRaises(GateError):
            self.repo.commits("f" * 40, head)
        with self.assertRaises(GateError):
            self.repo.commits("", head)
        with self.assertRaises(GateError):
            self.repo.commits("--all", head)

    def test_settings_are_read_from_the_tracked_file(self):
        known = {"limit": int, "names": list, "on": bool}
        self.assertEqual(self.repo.config("section", known), {})
        self.repo.add(".github/gates.toml", '[section]\nlimit = 3\nnames = ["a", "b"]\non = true\n')
        self.assertEqual(self.repo.config("section", known), {"limit": 3, "names": ["a", "b"], "on": True})
        self.assertEqual(self.repo.config("other", known), {})

    def test_wrong_settings_stop_the_gate(self):
        known = {"limit": int, "names": list}
        for text in ("[section]\nlimits = 3\n", "[section]\nlimit = true\n", '[section]\nlimit = "3"\n',
                     "[section]\nnames = [1]\n", "section = 1\n", "[section\n"):
            self.repo.add(".github/gates.toml", text)
            with self.assertRaises(GateError, msg=text):
                self.repo.config("section", known)


class ReportTest(unittest.TestCase):
    def finish(self, report, github=False):
        out = io.StringIO()
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as summary:
            pass
        self.addCleanup(os.unlink, summary.name)
        env = {"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": summary.name} if github else {}
        code = report.finish("all good.", out=out, env=env)
        with open(summary.name, encoding="ascii") as handle:
            return code, out.getvalue().splitlines(), handle.read()

    def test_nothing_found(self):
        code, lines, _ = self.finish(Report("Gate", "Fix it."))
        self.assertEqual((code, lines), (0, ["Gate: all good."]))

    def test_findings_by_hand(self):
        report = Report("Gate", "Fix it.")
        report.add("a problem", b"caf\xc3\xa9", path="docs/a.md", line=3)
        report.add("another", where="pull request title")
        code, lines, _ = self.finish(report)
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["Gate: 2 problems", "  docs/a.md:3: a problem: caf\\xe9",
                                 "  pull request title: another", "Fix it."])

    def test_content_cannot_issue_a_workflow_command(self):
        report = Report("Gate", "Fix it.")
        report.add("a problem", "::error::forged\n::set-output name=x::y", path="::warning::a,b:c.md", line=7)
        code, lines, summary = self.finish(report, github=True)
        self.assertEqual(code, 1)
        stop = next(i for i, line in enumerate(lines) if line.startswith("::stop-commands::"))
        token = lines[stop][len("::stop-commands::"):]
        resume = lines.index(f"::{token}::")
        self.assertEqual(len(token), 32)
        self.assertEqual(lines[stop - 1], "::group::Gate: 1 problem")
        # Everything that came from the content is between the markers, on one line.
        self.assertEqual(lines[stop + 1:resume],
                         ["  ::warning::a,b:c.md:7: a problem: ::error::forged\\x0a::set-output name=x::y"])
        commands = [line for line in lines[resume + 1:] if line.startswith("::")]
        self.assertEqual(commands, [
            "::endgroup::",
            "::error file=%3A%3Awarning%3A%3Aa%2Cb%3Ac.md,line=7,title=Gate::a problem",
            "::error title=Gate::Gate: 1 problem. Fix it.",
        ])
        self.assertEqual(len(commands), len(lines[resume + 1:]))
        self.assertIn("### Gate: 1 problem", summary)

    def test_the_summary_keeps_its_code_block(self):
        report = Report("Gate", "Fix it.")
        report.add("a problem", "```\n# heading", where="pull request body")
        _, _, summary = self.finish(report, github=True)
        self.assertEqual(summary.count("```"), 2)

    def test_annotations_and_listing_are_limited(self):
        report = Report("Gate", "Fix it.")
        for number in range(gatelib.LISTING_LIMIT + 5):
            report.add("a problem", path="a.md", line=number + 1)
        _, lines, _ = self.finish(report, github=True)
        self.assertEqual(sum(line.startswith("::error file=") for line in lines), gatelib.ANNOTATION_LIMIT)
        self.assertIn("  ... and 5 more", lines)


if __name__ == "__main__":
    unittest.main()
