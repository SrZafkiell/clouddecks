"""The ASCII gate: everything written to a repository is plain ASCII.

In the tree under check it reads the paths, the files that .gitattributes does not
declare binary, and the targets of symbolic links.

For a pull request it also reads:

- every file version and every new path that its commits add to the history, also one
  that a later commit of the pull request removes again: with a merge commit, each of
  those commits stays;
- its commit messages, title, body and branch name. In those, a control character is
  refused too: text that a terminal acts on instead of showing.

The body of a pull request that Dependabot opened is not read: it quotes the release
notes of other projects.
"""
from __future__ import annotations

import re

from gatelib import Event, Repo, Report, around, as_bytes, count, looks_binary, shown

TITLE = "ASCII"
FIX = ("Replace the characters outside ASCII, shown above as escapes, and declare binary files in "
       ".gitattributes. A finding in a commit means the commit must be rewritten (git rebase): it would "
       "stay in the history. CONTRIBUTING.md: everything written to the repositories is plain ASCII.")
PER_SOURCE = 5
# In written text every control character but the tab: the carriage return too, which a
# terminal acts on. (The newline separates the lines and is never part of one.)
CONTROL = re.compile(rb"[\x00-\x08\x0b-\x1f\x7f]")
OUTSIDE = re.compile(rb"[\x80-\xff]")


def _lines(report: Report, data: bytes, *, path: str | None = None, where: str | None = None,
           written: bool = False) -> None:
    """Adds a finding for each line of data that has a byte outside ASCII.

    For written text (a message, a title, a body, a branch name) a control character is a
    finding as well; in a file that is the hygiene gate's business.
    """
    found = []
    for number, line in enumerate(data.split(b"\n"), 1):
        bad = OUTSIDE.search(line)
        if bad:
            found.append((number, "characters outside ASCII", around(line, bad.start())))
        elif written and CONTROL.search(line):
            found.append((number, "a control character", around(line, CONTROL.search(line).start())))
    for number, problem, excerpt in found[:PER_SOURCE]:
        if path is not None:
            report.add(problem, excerpt, path=path, line=number)
        else:
            report.add(problem, excerpt, where=f"{where}, line {number}")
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
    for entry in repo.links():
        _lines(report, repo.blob(entry), where=f"{shown(entry.path, 300)} (the target of the symbolic link)")

    checked = f"{len(files)} files"
    if event.pull_request is not None:
        added = [item for item in repo.pull_request_introduced(event) if not item.in_tree]
        binary = repo.is_declared_binary([item.path for item in added])
        for item in added:
            where = f"commit {item.commit[:12]}, {shown(item.path, 300)}"
            if item.new_path and not item.path.isascii():
                report.add("the path has characters outside ASCII", where=where)
            if item.new_content and not binary[item.path] and not looks_binary(repo.content(item.oid)):
                _lines(report, repo.content(item.oid), where=where)
        commits = repo.pull_request_commits(event)
        for commit in commits:
            _lines(report, commit.message, where=f"commit {commit.sha[:12]}", written=True)
        _lines(report, as_bytes(event.title), where="pull request title", written=True)
        if not event.by_dependabot:
            # A body written in a browser has CRLF line ends: that carriage return is not a finding.
            _lines(report, as_bytes(event.body).replace(b"\r\n", b"\n"), where="pull request body", written=True)
        _lines(report, as_bytes(event.branch), where="branch name", written=True)
        checked += (f", {count(len(added), 'earlier file version')}, {count(len(commits), 'commit message')} "
                    "and the pull request's own text")
    return report, f"{checked} are plain ASCII."
