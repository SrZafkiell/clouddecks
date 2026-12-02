"""The Conventional Commits gate: the commit rules of CONTRIBUTING.md.

For every commit of a pull request that is not a merge: the subject is
"type(scope): subject" with one of the listed types and a lowercase scope, it has at most
72 characters, a blank line follows it, and a body says why. The pull request's title
follows the same subject rule, because the merge commit carries it.

A pull request that Dependabot opened may have longer subjects: it writes them itself,
from the names and versions of the packages.

A repository can also name the email addresses its commits may carry, so that a private or
work address never lands in a public history. The gate does not print an address it
refuses. In .github/gates.toml, where an entry that starts with @ allows every address of
that domain:

    [commits]
    emails = ["@users.noreply.github.com", "noreply@github.com"]
"""
from __future__ import annotations

import re

from gatelib import Event, Repo, Report

TITLE = "Conventional Commits"
FIX = ("Reword the commits (git rebase) or the title. CONTRIBUTING.md: type(scope): subject, "
       "at most 72 characters, then a blank line and a body that explains why. For a refused email "
       "address, set your GitHub noreply address and rewrite the commits.")
SETTINGS = {"emails": list}
TYPES = ("feat", "fix", "docs", "chore", "ci", "test", "refactor", "perf", "build", "revert")
SUBJECT = re.compile(rf"(?:{'|'.join(TYPES)})(?:\([a-z0-9][a-z0-9-]*\))?!?: \S.*")
LIMIT = 72


def subject_problems(subject: str, any_length: bool = False) -> list[str]:
    """What is wrong with a subject line; an empty list when nothing is."""
    problems = []
    if not SUBJECT.fullmatch(subject):
        problems.append("is not 'type(scope): subject' with a type from: " + ", ".join(TYPES))
    if len(subject) > LIMIT and not any_length:
        problems.append(f"has {len(subject)} characters, more than {LIMIT}")
    return problems


def email_allowed(email: str, allowed: list[str]) -> bool:
    """True when the address is on the list: an entry that starts with @ names a domain."""
    email = email.lower()
    return any(email.endswith(entry.lower()) if entry.startswith("@") else email == entry.lower()
               for entry in allowed)


def check(repo: Repo, event: Event) -> tuple[Report, str]:
    report = Report(TITLE, FIX)
    if event.pull_request is None:
        return report, "nothing to check outside a pull request."
    relaxed = event.by_dependabot
    emails = repo.config("commits", SETTINGS).get("emails")
    everything = repo.pull_request_commits(event)
    if emails is not None:
        for commit in everything:  # merge commits too: they carry an address like any other
            for who, email in (("author", commit.author_email), ("committer", commit.committer_email)):
                if not email_allowed(email, emails):
                    report.add(f"the {who}'s email address is not one this repository allows",
                               where=f"commit {commit.sha[:12]}")
    commits = [commit for commit in everything if commit.parents < 2]
    for commit in commits:
        where = f"commit {commit.sha[:12]}"
        lines = commit.message.decode("utf-8", "replace").split("\n")
        for problem in subject_problems(lines[0], relaxed):
            report.add(f"the subject {problem}", lines[0], where=where)
        if len(lines) > 1 and lines[1].strip():
            report.add("the second line is not blank: a blank line separates the subject from the body", where=where)
        if not any(line.strip() for line in lines[2:]):
            report.add("the message has no body: the body explains why", where=where)
    for problem in subject_problems(event.title, relaxed):
        report.add(problem, event.title, where="pull request title")
    return report, f"{len(commits)} commits and the pull request title follow the convention."
