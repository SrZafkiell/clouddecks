"""The Conventional Commits gate: the commit rules of CONTRIBUTING.md.

For every commit of a pull request:

- the subject is "type(scope): subject" with one of the listed types and a lowercase
  scope, and has at most 72 characters;
- a blank line follows it, and then a body that says why. A line that only names an
  issue or carries a trailer (Refs #12, Signed-off-by: ...) is not a body;
- the message does not hold a marker that makes GitHub skip workflow runs.

A commit with more than one parent may instead have the subject git or GitHub gives a
merge ("Merge branch ...", "Merge pull request ..."), and then needs no body. Any other
subject is held to the rules above, so a commit cannot dodge them by naming two parents.

The pull request's title follows the same subject rule, because the merge commit carries
it. A pull request that Dependabot opened may have longer subjects: it writes them
itself, from the names and versions of the packages.

A repository can also name the email addresses its commits may carry, so that a private or
work address never lands in a public history. The gate does not print an address it
refuses. In .github/gates.toml, where an entry that starts with @ allows every address of
that domain:

    [commits]
    emails = ["@users.noreply.github.com", "noreply@github.com"]
"""
from __future__ import annotations

import re

from gatelib import Event, Repo, Report, count

TITLE = "Conventional Commits"
FIX = ("Reword the commits (git rebase) or the title. CONTRIBUTING.md: type(scope): subject, "
       "at most 72 characters, then a blank line and a body that explains why. For a refused email "
       "address, set your GitHub noreply address and rewrite the commits.")
SETTINGS = {"emails": list}
TYPES = ("feat", "fix", "docs", "chore", "ci", "test", "refactor", "perf", "build", "revert")
SUBJECT = re.compile(rf"(?:{'|'.join(TYPES)})(?:\([a-z0-9][a-z0-9-]*\))?!?: \S.*")
LIMIT = 72
MERGE = re.compile(r"Merge (?:branch|branches|remote-tracking branch|pull request|tag|commit) \S.*")
# A line that names an issue, or a trailer: a hyphenated key (Signed-off-by, Reviewed-by),
# a colon and a value. "Note: ..." is a sentence, not a trailer.
NOT_A_BODY = re.compile(r"(?:Refs|Closes|Fixes|Resolves) \S+"
                        r"|(?:[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+|cc|bug): \S.*", re.IGNORECASE)
SKIP = re.compile(r"\[(?:skip ci|ci skip|no ci|skip actions|actions skip)\]|^skip-checks:",
                  re.IGNORECASE | re.MULTILINE)
ADDRESS = re.compile(r"[^@\s,<>]+@[^@\s,<>]+")


def subject_problems(subject: str, any_length: bool = False) -> list[str]:
    """What is wrong with a subject line; an empty list when nothing is."""
    problems = []
    if not SUBJECT.fullmatch(subject):
        problems.append("is not 'type(scope): subject' with a type from: " + ", ".join(TYPES))
    if len(subject) > LIMIT and not any_length:
        problems.append(f"has {len(subject)} characters, more than {LIMIT}")
    if SKIP.search(subject):
        problems.append("holds a marker that makes GitHub skip workflow runs")
    return problems


def has_body(lines: list[str]) -> bool:
    """True when the lines after the subject say something besides issues and trailers."""
    return any(line.strip() and not NOT_A_BODY.fullmatch(line.strip()) for line in lines[1:])


def email_allowed(email: str, allowed: list[str]) -> bool:
    """True when the address is one address and on the list: an entry that starts with @
    names a domain."""
    email = email.lower()
    if not ADDRESS.fullmatch(email):
        return False
    return any(email.endswith(entry.lower()) if entry.startswith("@") else email == entry.lower()
               for entry in allowed)


def check(repo: Repo, event: Event) -> tuple[Report, str]:
    report = Report(TITLE, FIX)
    if event.pull_request is None:
        return report, "nothing to check outside a pull request."
    relaxed = event.by_dependabot
    emails = repo.config("commits", SETTINGS).get("emails")
    commits = repo.pull_request_commits(event)
    for commit in commits:
        where = f"commit {commit.sha[:12]}"
        if emails is not None:
            for who, email in (("author", commit.author_email), ("committer", commit.committer_email)):
                if not email_allowed(email, emails):
                    report.add(f"the {who}'s email address is not one this repository allows", where=where)
        message = commit.message.decode("utf-8", "replace")
        lines = message.split("\n")
        if commit.parents > 1 and MERGE.fullmatch(lines[0]):
            if SKIP.search(message):
                report.add("the message holds a marker that makes GitHub skip workflow runs", where=where)
            continue
        for problem in subject_problems(lines[0], relaxed):
            report.add(f"the subject {problem}", lines[0], where=where)
        if len(lines) > 1 and lines[1].strip():
            report.add("the second line is not blank: a blank line separates the subject from the body", where=where)
        if not has_body(lines):
            report.add("the message has no body: the body explains why", where=where)
        if SKIP.search("\n".join(lines[1:])):
            report.add("the message holds a marker that makes GitHub skip workflow runs", where=where)
    for problem in subject_problems(event.title, relaxed):
        report.add(problem, event.title, where="pull request title")
    return report, f"{count(len(commits), 'commit')} and the pull request title follow the convention."
