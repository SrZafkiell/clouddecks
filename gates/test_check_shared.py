"""Tests for the shared files gate. The home repository is played by a folder of files, as
a workflow run loads it, and once by a git checkout, as someone has it on a computer."""
import os
import shutil
import tempfile
import unittest

import check_form
import check_shared
from check_shared import check, originals
from gatelib import Event, GateError, git
from testlib import GateTest, TempRepo

SHARED = ("LICENSE", "forms/")
FILES = {"LICENSE": b"The license.\n", "forms/bug.yml": b"name: Bug\n", "forms/deep/more.yml": b"name: More\n"}


class SharedTest(GateTest):
    def setUp(self) -> None:
        super().setUp()
        self.home = tempfile.mkdtemp(prefix="clouddecks-home-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        for path, data in FILES.items():
            self.write(path, data)
            self.repo.add(path, data)
        self.write("README.md", b"Not shared.\n")
        self.write("formsets/other.yml", b"Not in the folder.\n")

    def write(self, path: str, data: bytes) -> None:
        full = os.path.join(self.home, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as handle:
            handle.write(data)

    def shared(self) -> list[str]:
        return self.problems(lambda repo, event: check(repo, event, self.home, SHARED))

    def test_the_same_files_pass(self):
        self.repo.add("README.md", "This repository's own.\n")
        report, passed = check(self.repo, Event(), self.home, SHARED)
        self.assertEqual(report.lines(), [])
        self.assertEqual(passed, "3 shared files compared with the home repository: no difference.")

    def test_only_the_listed_files_are_read(self):
        self.assertEqual(sorted(originals(self.home, SHARED)), sorted(FILES))

    def test_a_missing_file(self):
        self.repo.remove("LICENSE")
        self.repo.remove("forms/deep/more.yml")
        self.assertEqual(self.shared(), ["LICENSE: is missing: every repository carries this file",
                                         "forms/deep/more.yml: is missing: every repository carries this file"])

    def test_a_changed_file(self):
        self.repo.add("LICENSE", "The license, a little different.\n")
        self.repo.add("forms/bug.yml", b"name: Bug\r\n")
        self.assertEqual(self.shared(), ["LICENSE: differs from the home repository's copy",
                                         "forms/bug.yml: differs from the home repository's copy"])

    def test_a_file_added_to_a_shared_folder(self):
        self.repo.add("forms/extra.yml", "name: Extra\n")
        self.repo.add("formsets/own.yml", "Not in the folder.\n")
        self.assertEqual(self.shared(), ["forms/extra.yml: is not in the home repository: "
                                         "a shared folder holds the same files everywhere"])

    def test_a_link_is_not_the_file(self):
        self.repo.add("LICENSE", "docs/LICENSE", mode="120000")
        self.assertEqual(self.shared(), ["LICENSE: is not a regular file"])

    def test_another_spelling_is_another_file(self):
        self.repo.remove("LICENSE")
        self.repo.add("License", FILES["LICENSE"])
        self.assertEqual(self.shared(), ["LICENSE: is missing: every repository carries this file"])

    def test_the_executable_bit_is_not_compared(self):
        self.repo.add("LICENSE", FILES["LICENSE"], mode="100755")
        self.assertEqual(self.shared(), [])

    def test_a_home_repository_without_a_listed_file_is_a_finding(self):
        os.remove(os.path.join(self.home, "LICENSE"))
        shutil.rmtree(os.path.join(self.home, "forms"))
        self.repo.remove("LICENSE")
        lines = self.shared()
        self.assertFound(lines, "LICENSE: the home repository does not hold this shared file or folder")
        self.assertFound(lines, "forms/: the home repository does not hold this shared file or folder")
        self.assertFound(lines, "forms/bug.yml: is not in the home repository")

    def test_a_checkout_of_the_home_repository_is_read_through_git(self):
        # The files of a checkout may have other line endings than git's own copy, or be
        # edited: what counts is what git holds.
        home = TempRepo()
        self.addCleanup(home.close)
        for path, data in FILES.items():
            home.add(path, data)
        home.add("README.md", "Not shared.\n")
        with open(os.path.join(home.path, "LICENSE"), "wb") as handle:
            handle.write(b"The license.\r\n")
        self.assertEqual(self.problems(lambda repo, event: check(repo, event, home.path, SHARED)), [])
        self.assertEqual(originals(home.path, SHARED), FILES)

    def test_a_file_that_cannot_be_read_stops_the_gate(self):
        names = iter([self.home])

        def walk(_start):
            yield next(names), [], ["gone.yml"]

        real = check_shared.os.walk
        check_shared.os.walk = walk
        self.addCleanup(setattr, check_shared.os, "walk", real)
        with self.assertRaises(GateError) as caught:
            originals(self.home, SHARED)
        self.assertIn("cannot be read", str(caught.exception))


class HomeTest(unittest.TestCase):
    def test_this_repository_holds_every_shared_file(self):
        # The home repository is this one: every name of the list must lead to a file.
        found = originals()
        for item in check_shared.SHARED:
            self.assertTrue(any(path == item or (item.endswith("/") and path.startswith(item)) for path in found),
                            item)
        self.assertTrue(os.path.isfile(os.path.join(check_shared.HOME, "gates", "check_shared.py")))

    def test_no_attribute_changes_a_shared_file_on_its_way_out(self):
        # A workflow run reads the home repository from an export of it, not from git. An
        # attribute that changes exports would make that copy differ from git's own, and
        # every other repository would fail without a way to fix it.
        paths = sorted(originals())
        out = git("check-attr", "-z", "export-ignore", "export-subst", "eol", "--", *paths, cwd=check_shared.HOME)
        fields = out.decode("utf-8").split(chr(0))
        found = {(fields[i], fields[i + 1]): fields[i + 2] for i in range(0, len(fields) - 2, 3)}
        self.assertEqual(len(found), 3 * len(paths))
        for path in paths:
            self.assertEqual(found[(path, "export-ignore")], "unspecified", path)
            self.assertEqual(found[(path, "export-subst")], "unspecified", path)
            self.assertIn(found[(path, "eol")], ("lf", "unspecified"), path)

    def test_the_lines_of_the_definition_of_done_are_plain_words(self):
        # The form gate looks for each line among the boxes GitHub shows. Only plain words
        # are shown exactly as they are written: no Markdown, no address, no issue number.
        template = originals()[check_form.TEMPLATE].decode("ascii")
        lines = check_form.template_tasks(template)
        self.assertGreaterEqual(len(lines), 5)
        self.assertEqual(len(set(lines)), len(lines))
        for line in lines:
            self.assertRegex(line, r"^[A-Za-z][A-Za-z ,.:;()'-]+[.]$")
        # Nothing in the template names an issue or holds a closing word with a number.
        self.assertEqual(check_form.closing(template, "octo/tool"), [])
        self.assertEqual(check_form.declared(template, "octo/tool"), [])


if __name__ == "__main__":
    unittest.main()
