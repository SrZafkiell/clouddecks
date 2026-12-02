"""Helpers for the tests of the gates: a throwaway repository built in git's index.

Files are written straight into the index and the object store, never into a working
tree. That is how the gates read a repository, and it lets a test hold what a file system
may refuse: a name that Windows reserves, two paths that differ only in case, a symbolic
link.

The tests of the gates are checked by the gates like any other file, so a test never
spells out what it plants: a value that looks real, a character outside ASCII or a line
that ends in white space is put together when the test runs.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest

from gatelib import Event, Repo

SETTINGS = (
    ("user.name", "Gate Test"),
    ("user.email", "gate-test@example.com"),
    ("commit.gpgsign", "false"),
    ("core.autocrlf", "false"),
    ("core.protectNTFS", "false"),
    ("core.protectHFS", "false"),
)


class TempRepo(Repo):
    """A repository in a temporary folder, filled through the index."""

    def __init__(self) -> None:
        super().__init__(tempfile.mkdtemp(prefix="clouddecks-gates-"))
        self.run("init", "-q", "-b", "main")
        for key, value in SETTINGS:
            self.run("config", key, value)

    def run(self, *args: str, stdin: bytes | None = None) -> str:
        done = subprocess.run(["git", *args], cwd=self.path, input=stdin, capture_output=True, check=False)
        if done.returncode != 0:
            raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode('utf-8', 'replace')}")
        return done.stdout.decode("utf-8", "replace").strip()

    def add(self, path: str, data: bytes | str = b"content\n", mode: str = "100644") -> None:
        """Puts a file into the index with exactly these bytes."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        oid = "1" * 40 if mode == "160000" else self.run("hash-object", "-w", "--stdin", stdin=data)
        self.run("update-index", "--add", "--cacheinfo", f"{mode},{oid},{path}")
        self._tracked, self._blobs, self._binary = None, {}, None

    def commit(self, message: bytes | str = "chore: a commit\n\nIt says why.\n", email: str | None = None) -> str:
        """Commits the index with exactly this message and returns the commit's SHA."""
        if isinstance(message, str):
            message = message.encode("utf-8")
        identity = ["-c", f"user.email={email}"] if email else []
        self.run(*identity, "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-F", "-", stdin=message)
        return self.run("rev-parse", "HEAD")

    def close(self) -> None:
        def writable(function, path, _):
            os.chmod(path, stat.S_IWRITE)
            function(path)

        shutil.rmtree(self.path, onerror=writable)


def pull_request(base: str, head: str, *, title: str = "docs: a title", body: str = "It says why.",
                 author: str = "octocat", branch: str = "docs/1-a-branch") -> Event:
    """The event of a pull request from base to head."""
    return Event("pull_request", {"pull_request": {
        "title": title, "body": body, "user": {"login": author},
        "base": {"sha": base}, "head": {"sha": head, "ref": branch}}})


class GateTest(unittest.TestCase):
    """A test with a fresh repository in self.repo."""

    def setUp(self) -> None:
        self.repo = TempRepo()
        self.addCleanup(self.repo.close)

    def problems(self, check, event: Event | None = None) -> list[str]:
        """The findings of a gate on self.repo, as the lines it would print."""
        report, _ = check(self.repo, event or Event())
        return report.lines()

    def assertFound(self, lines: list[str], *fragments: str) -> None:
        """Asserts that one line holds every fragment."""
        if not any(all(fragment in line for fragment in fragments) for line in lines):
            self.fail(f"no finding with {fragments!r} in:\n  " + "\n  ".join(lines or ["(no findings)"]))
