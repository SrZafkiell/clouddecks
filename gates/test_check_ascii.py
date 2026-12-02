"""Tests for the ASCII gate."""
import unittest

from check_ascii import PER_SOURCE, check
from gatelib import DEPENDABOT
from testlib import GateTest, pull_request

DASH = chr(0x2014)
QUOTE = chr(0x2019)
ESCAPE = chr(0x1B)
CR = chr(0x0D)


class AsciiTest(GateTest):
    def test_a_clean_repository_passes(self):
        self.repo.add("README.md", "# Title\n\nPlain text.\n")
        self.repo.add("main.go", "package main\n")
        report, passed = check(self.repo, pull_request(self.repo.commit(), self.repo.commit()))
        self.assertTrue(report.ok, report.lines())
        self.assertIn("2 files", passed)

    def test_content_is_reported_by_line_with_the_character_escaped(self):
        self.repo.add("docs/a.md", f"fine\nan em dash {DASH} here\n")
        lines = self.problems(check)
        self.assertEqual(lines, ["docs/a.md:2: characters outside ASCII: an em dash \\u2014 here"])

    def test_the_excerpt_shows_the_character_in_a_long_line(self):
        self.repo.add("a.txt", "x" * 500 + QUOTE + "y" * 500 + "\n")
        lines = self.problems(check)
        self.assertEqual(len(lines), 1)
        self.assertIn("\\u2019", lines[0])

    def test_a_byte_order_mark_counts(self):
        self.repo.add("a.txt", b"\xef\xbb\xbfplain\n")
        self.assertFound(self.problems(check), "a.txt:1", "characters outside ASCII")

    def test_many_lines_are_summed_up(self):
        self.repo.add("a.txt", (QUOTE + "\n") * (PER_SOURCE + 4))
        lines = self.problems(check)
        self.assertEqual(len(lines), PER_SOURCE + 1)
        self.assertFound(lines, "a.txt: 4 more lines")

    def test_a_path_is_checked_too(self):
        self.repo.add("caf" + chr(0xE9) + ".txt", "plain\n")
        self.assertFound(self.problems(check), "caf\\xe9.txt", "the path has characters outside ASCII")

    def test_declared_binary_files_are_not_read(self):
        self.repo.add(".gitattributes", "*.png binary\n")
        self.repo.add("a.png", b"\x89PNG\r\n\x1a\n\x00\xff")
        self.assertEqual(self.problems(check), [])

    def test_binary_content_must_be_declared(self):
        self.repo.add("a.car", b"BOM\x00\xff\xfe")
        self.assertEqual(self.problems(check),
                         ["a.car: binary content that .gitattributes does not declare as binary"])

    def test_the_target_of_a_symbolic_link_is_read(self):
        self.repo.add("link", ("docs/" + DASH + ".md").encode("utf-8"), mode="120000")
        lines = self.problems(check)
        self.assertEqual(len(lines), 1)
        self.assertFound(lines, "link (the target of the symbolic link), line 1", "\\u2014")

    def test_the_pull_request_is_checked(self):
        self.repo.add("a.txt", "plain\n")
        base = self.repo.commit()
        head = self.repo.commit(f"docs: a subject\n\nA body with a quote{QUOTE}s mark.\n")
        event = pull_request(base, head, title=f"docs: a{DASH}b", body=f"fine\nnot{QUOTE}fine",
                             branch=f"docs/1-{DASH}")
        lines = self.problems(check, event)
        self.assertFound(lines, f"commit {head[:12]}, line 3", "\\u2019")
        self.assertFound(lines, "pull request title, line 1", "\\u2014")
        self.assertFound(lines, "pull request body, line 2")
        self.assertFound(lines, "branch name, line 1")
        self.assertEqual(len(lines), 4)

    def test_a_version_that_a_later_commit_removes_is_still_in_the_history(self):
        self.repo.add("kept.txt", "plain\n")
        base = self.repo.commit()
        self.repo.add("gone.txt", f"line one\nwith a dash {DASH}\n")
        self.repo.add("kept.txt", f"a quote{QUOTE}\n")
        first = self.repo.commit("docs: add\n\nWhy.\n")
        self.repo.remove("gone.txt")
        self.repo.add("kept.txt", "plain again\n")
        head = self.repo.commit("docs: clean up\n\nWhy.\n")
        self.assertEqual(self.problems(check), [])  # the tree alone is clean
        lines = self.problems(check, pull_request(base, head))
        self.assertEqual(sorted(lines), [
            f"commit {first[:12]}, gone.txt, line 2: characters outside ASCII: with a dash \\u2014",
            f"commit {first[:12]}, kept.txt, line 1: characters outside ASCII: a quote\\u2019",
        ])

    def test_a_path_that_a_later_commit_removes_is_still_in_the_history(self):
        base = self.repo.commit()
        name = "caf" + chr(0xE9) + ".txt"
        self.repo.add(name, "plain\n")
        first = self.repo.commit("docs: add\n\nWhy.\n")
        self.repo.remove(name)
        head = self.repo.commit("docs: remove\n\nWhy.\n")
        lines = self.problems(check, pull_request(base, head))
        self.assertEqual(lines, [f"commit {first[:12]}, caf\\xe9.txt: the path has characters outside ASCII"])

    def test_a_control_character_in_written_text(self):
        base = self.repo.commit()
        head = self.repo.commit(f"docs: a subject\n\nA body with an escape {ESCAPE}[31m.\n")
        event = pull_request(base, head, title=f"docs: a{CR}b", body=f"line one{CR}\nline two\n\tindented\n",
                             branch="docs/1-fine")
        lines = self.problems(check, event)
        self.assertFound(lines, f"commit {head[:12]}, line 3", "a control character", "\\x1b")
        self.assertFound(lines, "pull request title, line 1", "a control character", "\\x0d")
        self.assertEqual(len(lines), 2)  # the body's CRLF line end and its tab are fine

    def test_the_body_dependabot_writes_is_not_read(self):
        base = self.repo.commit()
        head = self.repo.commit()
        event = pull_request(base, head, title=f"build(deps): bump a{DASH}b", body=f"Release notes {QUOTE}",
                             author=DEPENDABOT)
        lines = self.problems(check, event)
        self.assertEqual(len(lines), 1)
        self.assertFound(lines, "pull request title")

    def test_outside_a_pull_request_only_the_tree_is_read(self):
        self.repo.add("a.txt", "plain\n")
        self.repo.commit(f"docs: old{DASH}history\n\nWhy.\n")
        self.assertEqual(self.problems(check), [])


if __name__ == "__main__":
    unittest.main()
