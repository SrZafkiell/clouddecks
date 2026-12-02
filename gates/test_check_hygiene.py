"""Tests for the file hygiene gate."""
import sys
import unittest

from check_hygiene import DEFAULT_LIMIT_KIB, PATH_LIMIT, PER_FILE, case_collisions, check, path_problems
from testlib import GateTest

CR = "\r"
SPACE = " "
TAB = "\t"
OURS = "<" * 7 + " HEAD"
THEIRS = ">" * 7 + " branch"


class PathTest(unittest.TestCase):
    def test_ordinary_paths_are_fine(self):
        for path in ("README.md", ".github/workflows/gates.yml", "docs/a b.md", "internal/aux2/x.go",
                     "build/con-figure/y", "x/.hidden", "a-b_c.d/e"):
            self.assertEqual(path_problems(path), [], path)

    def test_what_windows_cannot_hold(self):
        for path in ("docs/aux.md", "CON", "x/nul.txt", "x/COM1/y", "lpt9", "x/what?.md", 'x/"q".md',
                     "x/a:b", "x/a|b", "x/a<b>", "x/star*", "x/back\\slash", "x/dot./y", "x/space /y",
                     "trailing.", "x/bell\x07"):
            self.assertEqual(len(path_problems(path)), 1, path)

    def test_a_path_that_is_too_long(self):
        self.assertEqual(path_problems("d/" * 60 + "x" * (PATH_LIMIT - 120)), [])
        self.assertEqual(len(path_problems("d/" * 60 + "x" * (PATH_LIMIT - 119))), 1)

    def test_paths_and_folders_that_differ_only_in_case(self):
        self.assertEqual(case_collisions(["a/b.md", "a/c.md", "B.md"]), [])
        self.assertEqual(case_collisions(["README.md", "docs/x", "Readme.md"]), [["README.md", "Readme.md"]])
        self.assertEqual(case_collisions(["Docs/a.md", "docs/b.md"]), [["Docs", "docs"]])


class HygieneTest(GateTest):
    def test_a_clean_repository_passes(self):
        self.repo.add("README.md", "# Title\n\nText.\n")
        self.repo.add("empty.txt", b"")
        self.repo.add("main.go", "package main\n\nfunc main() {\n\tprintln(1)\n}\n")
        self.repo.add("run.sh", "#!/bin/sh\necho hi\n", mode="100755")
        report, passed = check(self.repo, None)
        self.assertTrue(report.ok, report.lines())
        self.assertIn("4 paths and 4 text files", passed)

    def test_line_endings(self):
        self.repo.add("crlf.txt", f"one{CR}\ntwo{CR}\n")
        self.repo.add("old-mac.txt", f"one{CR}two\n")
        lines = self.problems(check)
        self.assertFound(lines, "crlf.txt:1", "carriage return")
        self.assertFound(lines, "crlf.txt:2", "carriage return")
        self.assertFound(lines, "old-mac.txt:1", "carriage return")
        self.assertEqual(len(lines), 3)

    def test_the_end_of_the_file(self):
        self.repo.add("cut.txt", "one\ntwo")
        self.repo.add("padded.txt", "one\n\n\n")
        self.repo.add("only-newline.txt", "\n")
        self.assertEqual(sorted(self.problems(check)), [
            "cut.txt:2: no newline at the end of the file",
            "padded.txt:3: blank lines at the end of the file",
        ])

    def test_white_space_at_the_end_of_a_line(self):
        self.repo.add("a.md", f"fine\nspace{SPACE}\ntab{TAB}\n{SPACE}\n")
        lines = self.problems(check)
        self.assertEqual(lines, [f"a.md:{n}: white space at the end of the line" for n in (2, 3, 4)])

    def test_many_lines_are_summed_up(self):
        self.repo.add("a.md", f"x{SPACE}\n" * (PER_FILE + 2))
        lines = self.problems(check)
        self.assertEqual(len(lines), PER_FILE + 1)
        self.assertFound(lines, "a.md: white space at the end of the line: 2 more lines")

    def test_control_characters(self):
        self.repo.add("a.txt", "bell\x07\nescape\x1b[0m\nform\x0cfeed\ndelete\x7f\n")
        lines = self.problems(check)
        self.assertFound(lines, "a.txt:1: a control character")
        self.assertFound(lines, "a.txt: a control character: 1 more line")

    def test_merge_conflict_markers(self):
        self.repo.add("a.go", f"package a\n{OURS}\nx\n=======\ny\n{THEIRS}\n")
        self.repo.add("b.md", "A heading\n=======\n\nNot a conflict.\n")
        lines = self.problems(check)
        self.assertEqual(lines, ["a.go:2: a merge conflict marker", "a.go:6: a merge conflict marker"])

    def test_yaml_has_no_tabs(self):
        self.repo.add("a.yml", f"key:\n{TAB}value: 1\n")
        self.repo.add("Makefile", f"all:\n{TAB}true\n")
        self.assertEqual(self.problems(check), ["a.yml:2: a tab in a YAML file"])

    def test_binary_files(self):
        self.repo.add(".gitattributes", "*.png binary\n")
        self.repo.add("a.png", b"\x89PNG\r\n\x1a\n\x00  \n\n")
        self.repo.add("b.car", b"\x00\x01 \n\n")
        self.assertEqual(self.problems(check),
                         ["b.car: binary content that .gitattributes does not declare as binary"])

    def test_what_is_declared_binary_must_be_binary(self):
        self.repo.add(".gitattributes", "*.png binary\nnotes.md -text\n")
        self.repo.add("fake.png", "Text that no other gate would read.\n")
        self.repo.add("notes.md", "# Notes\n")
        self.repo.add("empty.png", b"")
        self.repo.add("real.png", b"\x89PNG\r\n\x1a\n\x00")
        self.assertEqual(sorted(self.problems(check)), [
            "fake.png: declared binary in .gitattributes, but its content is text",
            "notes.md: declared binary in .gitattributes, but its content is text",
        ])

    def test_large_files_need_a_place_on_the_list(self):
        big = b"x" * (DEFAULT_LIMIT_KIB * 1024) + b"y\n"
        self.repo.add("big.txt", big)
        self.repo.add("ok.txt", b"x" * (DEFAULT_LIMIT_KIB * 1024 - 1) + b"\n")
        self.assertEqual(self.problems(check),
                         [f"big.txt: {DEFAULT_LIMIT_KIB} KiB, more than the limit of {DEFAULT_LIMIT_KIB} KiB"])
        self.repo.add(".github/gates.toml", '[hygiene]\nlarge-files = ["big.txt"]\n')
        self.assertEqual(self.problems(check), [])
        self.repo.add(".github/gates.toml", "[hygiene]\nlarge-file-kib = 1\n")
        self.assertEqual(len(self.problems(check)), 2)

    def test_a_list_entry_for_a_file_that_is_gone(self):
        self.repo.add(".github/gates.toml", '[hygiene]\nlarge-files = ["gone.bin"]\nsymbolic-links = ["old-link"]\n')
        lines = self.problems(check)
        self.assertFound(lines, "'gone.bin'", "listed in [hygiene] but not in the repository")
        self.assertFound(lines, "'old-link'", "listed in [hygiene] but not in the repository")

    def test_symbolic_links_and_submodules(self):
        self.repo.add("link", b"README.md", mode="120000")
        self.repo.add("vendor/x", mode="160000")
        lines = self.problems(check)
        self.assertFound(lines, "link: a symbolic link")
        self.assertFound(lines, "vendor/x: a submodule")
        self.repo.add(".github/gates.toml", '[hygiene]\nsymbolic-links = ["link"]\n')
        self.assertEqual(self.problems(check), ["vendor/x: a submodule"])

    def test_the_executable_bit(self):
        self.repo.add("notes.md", "# Notes\n", mode="100755")
        self.repo.add("ok.sh", "#!/bin/sh\n", mode="100755")
        self.assertEqual(self.problems(check), ["notes.md: marked executable, but it does not start with a #! line"])

    def test_paths(self):
        self.repo.add("docs/aux.md", "x\n")
        self.repo.add("docs/A.md", "x\n")
        self.repo.add("docs/a.md", "x\n")
        lines = self.problems(check)
        self.assertFound(lines, "docs/aux.md", "reserved on Windows")
        self.assertFound(lines, "docs/A.md", "differ only in letter case", "'docs/a.md'")
        self.assertEqual(len(lines), 2)

    @unittest.skipIf(sys.platform == "win32", "git for Windows turns the name into another path")
    def test_a_name_with_a_character_windows_refuses(self):
        self.repo.add("docs/what?.md", "x\n")
        self.assertFound(self.problems(check), "docs/what?.md", "a character Windows does not allow")


if __name__ == "__main__":
    unittest.main()
