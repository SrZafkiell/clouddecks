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
from gatelib import Event, GateError, Report, around, load_event, parse_commit, shown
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

    def test_an_excerpt_is_cut_around_what_it_is_about(self):
        data = b"a" * 300 + b"\xff" + b"b" * 300
        part = around(data, 300, width=20)
        self.assertEqual(part, b"..." + b"a" * 10 + b"\xff" + b"b" * 9 + b"...")
        self.assertEqual(around(b"short \xff", 6), b"short \xff")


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

    def test_an_event_that_cannot_be_trusted_stops_the_gate(self):
        broken = self.write([])
        without_data = self.write({"action": "opened"})
        for env in (
            {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": broken},
            {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": broken + ".missing"},
            {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": without_data},
            {"GITHUB_ACTIONS": "true"},
            {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request"},
        ):
            with self.assertRaises(GateError, msg=env):
                load_event(env)


class CommitTest(unittest.TestCase):
    def test_a_raw_commit(self):
        raw = (b"tree " + b"a" * 40 + b"\nparent " + b"b" * 40 + b"\nparent " + b"c" * 40
               + b"\nauthor A <a@b> Name <1+octo@users.noreply.github.com> 1700000000 +0000"
               + b"\ncommitter GitHub <noreply@github.com> 1700000000 +0000"
               + b"\ngpgsig -----BEGIN SSH SIGNATURE-----\n line\n \n -----END SSH SIGNATURE-----"
               + b"\n\ndocs: subject\n\nauthor Fake <fake@example.com> 1 +0000\n\n")
        commit = parse_commit("d" * 40, raw)
        self.assertEqual(commit.parents, 2)
        self.assertEqual(commit.author_email, "1+octo@users.noreply.github.com")
        self.assertEqual(commit.committer_email, "noreply@github.com")
        self.assertEqual(commit.subject, "docs: subject")
        self.assertEqual(commit.message, b"docs: subject\n\nauthor Fake <fake@example.com> 1 +0000")

    def test_a_nul_byte_stops_the_gate(self):
        with self.assertRaises(GateError):
            parse_commit("d" * 40, b"tree x\nauthor A <a@b> 1 +0000\n\ndocs: fine\n\nWhy.\n\x00hidden")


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
        self.assertEqual([(entry.path, self.repo.blob(entry)) for entry in self.repo.links()], [("link", b"a.txt")])

    def test_binary_is_what_gitattributes_declares(self):
        self.repo.add(".gitattributes", "*.png binary\n*.dat -text\n")
        self.repo.add("a.png", b"\x89PNG\x00")
        self.repo.add("b.dat", b"\x00\x01")
        self.repo.add("c.bin", b"\x00\x01")
        self.assertEqual(self.repo.declared_binary(), {"a.png", "b.dat"})
        self.assertEqual(sorted(entry.path for entry, _ in self.repo.text_files()), [".gitattributes", "c.bin"])
        # A path that is not tracked is judged by the same attributes.
        self.assertEqual(self.repo.is_declared_binary(["gone/old.png", "gone/old.txt"]),
                         {"gone/old.png": True, "gone/old.txt": False})

    def test_commits_of_a_range_oldest_first(self):
        base = self.repo.commit("chore: base\n\nWhy.\n")
        first = self.repo.commit("docs: first\n\nWhy.\n", email="1+octo@users.noreply.github.com")
        second = self.repo.commit("docs: second\n\nWhy.\n")
        commits = self.repo.commits(base, second)
        self.assertEqual([commit.sha for commit in commits], [first, second])
        self.assertEqual([commit.subject for commit in commits], ["docs: first", "docs: second"])
        self.assertEqual(commits[0].message, b"docs: first\n\nWhy.")
        self.assertEqual((commits[0].parents, commits[0].author_email, commits[0].committer_email),
                         (1, "1+octo@users.noreply.github.com", "1+octo@users.noreply.github.com"))
        self.assertEqual(commits[1].author_email, "gate-test@example.com")
        self.assertEqual(self.repo.pull_request_commits(Event()), [])
        self.assertEqual(len(self.repo.pull_request_commits(pull_request(base, second))), 2)

    def test_a_commit_with_a_nul_byte_stops_the_gate(self):
        base = self.repo.commit()
        head = self.repo.raw_commit(b"docs: fine\n\nWhy.\n\x00and more that git would not show\n", [base])
        with self.assertRaises(GateError):
            self.repo.commits(base, head)

    def test_a_range_git_does_not_have_stops_the_gate(self):
        head = self.repo.commit()
        for base in ("f" * 40, "", "--all", "HEAD"):
            with self.assertRaises(GateError, msg=base):
                self.repo.commits(base, head)
            with self.assertRaises(GateError, msg=base):
                self.repo.introduced(base, head)

    def test_what_the_commits_of_a_range_add(self):
        self.repo.add("kept.txt", "old\n")
        self.repo.add("moved.txt", "same content\n")
        base = self.repo.commit()
        self.repo.add("gone.txt", "added and removed again\n")
        self.repo.add("kept.txt", "changed once\n")
        first = self.repo.commit("docs: first\n\nWhy.\n")
        self.repo.remove("gone.txt")
        self.repo.remove("moved.txt")
        self.repo.add("renamed.txt", "same content\n")
        self.repo.add("kept.txt", "changed twice\n")
        second = self.repo.commit("docs: second\n\nWhy.\n")
        found = {(item.commit, item.path): item for item in self.repo.introduced(base, second)}
        self.assertEqual(sorted(found), sorted([(first, "gone.txt"), (first, "kept.txt"), (second, "renamed.txt"),
                                                (second, "kept.txt")]))
        gone = found[(first, "gone.txt")]
        self.assertEqual((gone.new_path, gone.new_content, gone.in_tree), (True, True, False))
        self.assertEqual(self.repo.content(gone.oid), b"added and removed again\n")
        self.assertEqual(self.repo.content(found[(first, "kept.txt")].oid), b"changed once\n")
        self.assertFalse(found[(first, "kept.txt")].new_path)
        renamed = found[(second, "renamed.txt")]
        self.assertEqual((renamed.new_path, renamed.new_content, renamed.in_tree), (True, False, True))
        self.assertTrue(found[(second, "kept.txt")].in_tree)
        self.assertEqual(self.repo.pull_request_introduced(Event()), [])

    def test_a_merge_adds_only_what_is_new_to_the_history(self):
        self.repo.add("a.txt", "base\n")
        base = self.repo.commit()
        self.repo.run("checkout", "-q", "-b", "side")
        self.repo.add("side.txt", "from the side\n")
        self.repo.commit("docs: on the side\n\nWhy.\n")
        self.repo.run("checkout", "-q", "main")
        self.repo.run("read-tree", "HEAD")
        self.repo.forget()
        self.repo.add("main.txt", "from main\n")
        main = self.repo.commit("docs: on main\n\nWhy.\n")
        self.repo.run("checkout", "-q", "side")
        self.repo.run("read-tree", "HEAD")
        self.repo.run("merge", "-q", "--no-ff", "-m", "Merge branch 'main' into side", "main")
        self.repo.forget()
        head = self.repo.run("rev-parse", "HEAD")
        # The branch is compared with main as it is now: what main brought is not new.
        self.assertEqual([item.path for item in self.repo.introduced(main, head)], ["side.txt"])
        # Compared with the old base, the merge itself adds nothing: its files came with other commits.
        paths = [item.path for item in self.repo.introduced(base, head)]
        self.assertEqual(sorted(paths), ["main.txt", "side.txt"])

    def test_settings_are_read_from_the_tracked_file(self):
        known = {"large-file-kib": int, "large-files": list}
        self.assertEqual(self.repo.config("hygiene", known), {})
        self.repo.add(".github/gates.toml", '[hygiene]\nlarge-file-kib = 3\nlarge-files = ["a", "b"]\n\n[commits]\n')
        self.assertEqual(self.repo.config("hygiene", known), {"large-file-kib": 3, "large-files": ["a", "b"]})
        self.assertEqual(self.repo.config("real-data", {"allow": list}), {})

    def test_wrong_settings_stop_the_gate(self):
        known = {"large-file-kib": int, "large-files": list}
        for text in ("[hygiene]\nlarge-file-kibs = 3\n", "[hygiene]\nlarge-file-kib = true\n",
                     '[hygiene]\nlarge-file-kib = "3"\n', "[hygiene]\nlarge-files = [1]\n", "hygiene = 1\n",
                     "[hygiene\n", "[hygeine]\nlarge-file-kib = 3\n", "[commit]\n", "large-file-kib = 3\n"):
            self.repo.add(".github/gates.toml", text)
            with self.assertRaises(GateError, msg=text):
                self.repo.config("hygiene", known)
        with self.assertRaises(GateError):
            self.repo.config("no-such-section", {})

    def test_a_mistake_in_another_section_stops_every_gate(self):
        self.repo.add(".github/gates.toml", "[hygiene]\n\n[commit]\nemails = []\n")
        for section in ("commits", "hygiene", "real-data"):
            with self.assertRaises(GateError, msg=section):
                self.repo.config(section, {"emails": list})

    def test_the_settings_are_one_regular_file_with_one_name(self):
        self.repo.add(".github/gates.toml", b"../elsewhere.toml", mode="120000")
        with self.assertRaises(GateError):
            self.repo.config("hygiene", {})
        self.repo.remove(".github/gates.toml")
        self.repo.add(".github/Gates.toml", "[hygiene]\n")
        with self.assertRaises(GateError):
            self.repo.config("hygiene", {})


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

    def test_whatever_a_gate_passes_in_is_made_printable(self):
        report = Report("Gate", "Fix it.")
        report.add("the name 'aux." + chr(0xE9) + "' is reserved", where="commit abc, a\nb" + DASH)
        code, lines, summary = self.finish(report, github=True)
        self.assertEqual(code, 1)
        self.assertIn("  commit abc, a\\x0ab\\u2014: the name 'aux.\\xe9' is reserved", lines)
        self.assertTrue("\n".join(lines).isascii())
        self.assertIn("aux.\\xe9", summary)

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
