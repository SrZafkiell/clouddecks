"""The ASCII gate: everything written to a repository is plain ASCII.

It reads the tracked files (their paths and, unless .gitattributes declares them binary,
their content) and, for a pull request, its commit messages, title, body and branch name.
The body of a pull request that Dependabot opened is not read: it quotes the release
notes of other projects.
"""
from __future__ import annotations

from gatelib import Event, Repo, Report, as_bytes, count, looks_binary

TITLE = "ASCII"
FIX = ("Replace the characters outside ASCII, shown above as escapes. "
       "CONTRIBUTING.md: everything written to the repositories is plain ASCII.")
PER_SOURCE = 5


def _lines(report: Report, data: bytes, *, path: str | None = None, where: str | None = None) -> None:
    """Adds a finding for each line of data that has a byte outside ASCII."""
    found = [(number, line) for number, line in enumerate(data.split(b"\n"), 1) if not line.isascii()]
    for number, line in found[:PER_SOURCE]:
        if path is not None:
            report.add("characters outside ASCII", line, path=path, line=number)
        else:
            report.add("characters outside ASCII", line, where=f"{where}, line {number}")
    if len(found) > PER_SOURCE:
        more = f"{count(len(found) - PER_SOURCE, 'more line')} with characters outside ASCII"
        if path is not None:
            report.add(more, path=path)
        else:
            report.add(more, where=where)


def check(repo: Repo, event: Event) -> tuple[Report, str]:
    report = Report(TITLE, FIX)
    for entry in repo.tracked():
        if not entry.path.isascii():
            report.add("the path has characters outside ASCII", path=entry.path)
    files = repo.text_files()
    for entry, data in files:
        if looks_binary(data):
            report.add("binary content that .gitattributes does not declare as binary", path=entry.path)
        else:
            _lines(report, data, path=entry.path)

    checked = f"{len(files)} files"
    if event.pull_request is not None:
        commits = repo.pull_request_commits(event)
        for commit in commits:
            _lines(report, commit.message, where=f"commit {commit.sha[:12]}")
        _lines(report, as_bytes(event.title), where="pull request title")
        if not event.by_dependabot:
            _lines(report, as_bytes(event.body), where="pull request body")
        _lines(report, as_bytes(event.branch), where="branch name")
        checked += f", {len(commits)} commit messages and the pull request's own text"
    return report, f"{checked} are plain ASCII."
