"""The form gate: a pull request names its step and carries its labels and milestone.

These are the rules of CONTRIBUTING.md for a pull request. The gate checks them against
what GitHub knows at the moment it runs, not against the event that started it: a label
added a second after the pull request was opened is seen, and running the check again
reads the labels, the milestone and the text as they are then.

1. Labels: exactly one type: label and exactly one area: label.
2. Milestone: the pull request has one.
3. Step: the body names at least one issue on a line that holds nothing else, "Closes #N"
   when the pull request finishes it and "Refs #N" when it does not, or
   "Closes owner/repository#N" for an issue of another repository of the same owner.
   GitHub must show that line as a link, and a "Closes" line as words that close: a line
   inside code or a comment names nothing.
4. Nothing else closes an issue. GitHub closes an issue when the body of a merged pull
   request, its title (the merge commit carries it) or one of its commit messages says
   "fixes #N", "resolved #N" and the like. Such words must name an issue that a "Closes"
   line names, so that no issue is closed by a turn of phrase.
5. Branch: "<type>/<issue>-<short-name>" with a commit type, or
   "<type>/<repository>-<issue>-<short-name>" for an issue of another repository. The
   short name holds lower-case letters, digits and single hyphens. The issue is one that
   the body names: it is the step of the pull request.
6. The issues exist: each one the body names is an issue of a repository of the same
   owner, not a pull request, not moved and not deleted, and one named with "Closes" is
   still open.
7. Same area, same milestone: the pull request carries the area: label and the milestone
   of its step.
8. Definition of done: every task-list line of .github/PULL_REQUEST_TEMPLATE.md is in the
   body as a ticked box.

How the body is read. Which words close an issue, which lines are links and which boxes
are ticked depends on how GitHub reads the Markdown, so the gate does not read it
itself: it asks GitHub for its rendering of the body (rendering.py). For rule 4 it also
searches the text of the body with a pattern of its own, code and comments included, and
that pattern is all it has for the title and the commit messages, which GitHub does not
render. So the rule for an author is simple: do not write a closing word in front of an
issue that the pull request does not close, anywhere.

A pull request from a fork is not held to rule 5: its branch cannot be renamed without
opening the pull request again. Its step is the first issue it closes, or else the first
it names. A pull request that Dependabot opened is held to rules 1 and 4 only: it has no
step, and Dependabot writes its text.
"""
from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass

from check_commits import TYPES
from gateapi import NAME, OWNER, GitHub
from gatelib import DEPENDABOT, Event, GateError, Repo, Report
from rendering import Rendering, read

TITLE = "Pull request form"
FIX = ("Edit the labels, the milestone or the text of the pull request: the check runs again by itself. "
       "A commit message is reworded in git, and a branch gets another name by opening the pull request again "
       "from a new branch. After a change to an issue, run the check again by hand. CONTRIBUTING.md has the "
       "rules, under 'Branches, commits and pull requests'.")
TEMPLATE = ".github/PULL_REQUEST_TEMPLATE.md"
ISSUE_LIMIT = 20
_NAME = rf"{OWNER}/{NAME}"
_NUMBER = r"[1-9][0-9]{0,9}"
_SHORT_NAME = r"[a-z0-9]+(?:-[a-z0-9]+)*"
DECLARED = re.compile(rf"(Closes|Refs) ({_NAME})?#({_NUMBER})")
# A line that starts like the name of a step and goes on: the author meant to name one.
ALMOST_DECLARED = re.compile(rf"(?:Closes|Refs):?[ \t]+(?:{_NAME})?#{_NUMBER}(?![0-9]).*", re.IGNORECASE)
# The words GitHub reads as "close this when the pull request is merged", in the forms it
# is known to accept: with or without a colon; before #N, GH-N or owner/repository#N,
# also with zeros in front of the number or a backslash in front of the hash sign; and
# before the address of an issue or a pull request, bare, in angle brackets or as the
# target of a Markdown link. GitHub's rendering is the better witness for a body; this is
# the only one for a title and a commit message.
CLOSING = re.compile(
    rf"(?<![A-Za-z0-9])(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)(?::[ \t]*|[ \t]+)(?:\[[^\]\n]*\]\(|<)?"
    rf"(?:({_NAME})?\\?(?:#|GH-)0*({_NUMBER})|https://github\.com/({_NAME})/(?:issues|pull)/0*({_NUMBER}))"
    rf"(?![0-9])", re.IGNORECASE)
BRANCH = re.compile(rf"(?:{'|'.join(TYPES)})/(.+)")
NAMES_AN_ISSUE = re.compile(rf"(?:[a-z0-9._]+(?:-[a-z0-9._]+)*-)?{_NUMBER}-{_SHORT_NAME}")
# A task-list line of the template: an item of a list that starts with a box.
TASK = re.compile(r"(?:[-*+]|[0-9]{1,9}[.)])[ \t]+\[[ xX]\][ \t]+(\S.*)")
BRANCH_FORM = ("'<type>/<issue>-<short-name>', with a type from " + ", ".join(TYPES)
               + " and a short name of lower-case letters, digits and single hyphens")


@dataclass(frozen=True)
class Ref:
    """An issue as a text names it."""

    repository: str  # owner/name, as written; the pull request's own when none is written
    number: int

    @property
    def key(self) -> tuple[str, int]:
        """What makes two names the same issue: GitHub ignores the case of a name."""
        return (self.repository.lower(), self.number)

    @property
    def owner(self) -> str:
        return self.repository.split("/")[0].lower()

    @property
    def name(self) -> str:
        return self.repository.split("/")[1].lower()

    def within(self, home: str) -> str:
        """The issue as someone reading the pull request of the home repository would write it."""
        return f"#{self.number}" if self.repository.lower() == home.lower() else f"{self.repository}#{self.number}"


def declared(body: str, home: str) -> list[tuple[str, Ref]]:
    """The issues the body names on lines of their own, in order, each with its word:
    "Closes" or "Refs". Every line of the text is read; whether GitHub shows a line is
    asked of its rendering."""
    found = []
    for line in body.splitlines():
        named = DECLARED.fullmatch(line.strip())
        if named:
            found.append((named.group(1), Ref(named.group(2) or home, int(named.group(3)))))
    return found


def closing(text: str, home: str) -> list[tuple[Ref, str]]:
    """The issues that the words of a text would close, each with those words."""
    return [(Ref(match.group(1) or match.group(3) or home, int(match.group(2) or match.group(4))), match.group(0))
            for match in CLOSING.finditer(text)]


def template_tasks(text: str) -> list[str]:
    """The words of each task-list line of the pull request template, in order."""
    found = []
    for line in text.splitlines():
        task = TASK.fullmatch(line.strip())
        if task:
            found.append(" ".join(task.group(1).split()))
    return found


def _text(value, *keys: str) -> str:
    """A text deep inside an answer of GitHub; "" when it is not there or is no text."""
    for key in keys:
        if not isinstance(value, dict):
            return ""
        value = value.get(key)
    return value if isinstance(value, str) else ""


def _labels(thing: dict) -> list[str]:
    labels = thing.get("labels")
    if not isinstance(labels, list):
        return []
    return [label["name"] for label in labels if isinstance(label, dict) and isinstance(label.get("name"), str)]


def _rendering(pull: dict) -> Rendering:
    """The body of the pull request as GitHub shows it."""
    body, html = pull.get("body"), pull.get("body_html")
    if not body and not html:
        return Rendering()
    if not isinstance(html, str):
        raise GateError("GitHub's answer does not hold the body of the pull request as it shows it")
    address = urllib.parse.urlsplit(_text(pull, "html_url"))
    return read(html, f"{address.scheme}://{address.netloc}")


def _one_label(report: Report, labels: list[str], kind: str) -> str:
    """The one label of the kind; a finding and "" when there is none, or more than one."""
    found = sorted(label for label in labels if label.startswith(kind + ":"))
    if len(found) == 1:
        return found[0]
    if not found:
        report.add(f"the pull request has no {kind}: label: add the one that fits", where="labels")
    else:
        report.add(f"the pull request has {len(found)} {kind}: labels: keep one", ", ".join(found), where="labels")
    return ""


class _Closers:
    """Rule 4: collects what would close an issue that no "Closes" line names."""

    def __init__(self, report: Report, home: str, closes: set):
        self.report, self.home, self.closes = report, home, closes
        self.told: set = set()

    def found(self, where: str, ref: Ref, words: str) -> None:
        if ref.key in self.closes or (where, ref.key) in self.told:
            return
        self.told.add((where, ref.key))
        name = ref.within(self.home)
        self.report.add(f"these words would close {name} at the merge, and no line of the body says Closes {name}",
                        words, where=where)

    def text(self, where: str, text: str) -> None:
        for ref, words in closing(text, self.home):
            self.found(where, ref, words)

    def rendering(self, shown: Rendering) -> None:
        for repository, number in shown.closing:
            ref = Ref(repository, number)
            self.found("body", ref, f"GitHub marks a closing word in front of {ref.within(self.home)}")


def _branch_step(report: Report, branch: str, steps: list[tuple[str, Ref]], home: str) -> Ref | None:
    """Rule 5: the issue the branch names, when the body names it too."""
    typed = BRANCH.fullmatch(branch)
    if not typed:
        report.add(f"the branch is not {BRANCH_FORM}", branch, where="branch")
        return None
    rest = typed.group(1)
    for _, ref in steps:
        prefix = f"{ref.number}-" if ref.repository.lower() == home.lower() else f"{ref.name}-{ref.number}-"
        if rest.startswith(prefix) and re.fullmatch(_SHORT_NAME, rest[len(prefix):]):
            return ref
    if not NAMES_AN_ISSUE.fullmatch(rest):
        report.add(f"the branch is not {BRANCH_FORM}", branch, where="branch")
    elif steps:
        report.add("the branch names an issue that the body does not name with Closes or Refs "
                   "(for an issue of another repository: <type>/<repository>-<issue>-<short-name>)",
                   branch, where="branch")
    return None


def _issues(report: Report, hub: GitHub, steps: list[tuple[str, Ref]], home: str) -> dict[tuple[str, int], dict]:
    """Rule 6: reads every issue the body names, and returns those that are issues."""
    owner = home.split("/")[0]
    closes = {ref.key for word, ref in steps if word == "Closes"}
    found: dict[tuple[str, int], dict] = {}
    seen: set[tuple[str, int]] = set()
    for _, ref in steps:
        if ref.key in seen:
            continue
        if len(seen) == ISSUE_LIMIT:
            report.add(f"the body names more than {ISSUE_LIMIT} issues: the gate reads no more", where="body")
            break
        seen.add(ref.key)
        name = ref.within(home)
        if ref.owner != owner.lower():
            report.add(f"{name} is not an issue of a repository of {owner}", where="body")
            continue
        answer = hub.issue(ref.repository, ref.number)
        if answer.data is None:
            reason = {404: "does not exist, or is not public", 410: "was deleted"}.get(
                answer.status, "was moved to another repository: name it where it is now")
            report.add(f"{name} {reason}", where="body")
        elif "pull_request" in answer.data:
            report.add(f"{name} is a pull request, not an issue", where="body")
        else:
            found[ref.key] = answer.data
            if ref.key in closes and answer.data.get("state") != "open":
                report.add(f"{name} is closed already: say Refs {name}", where="body")
    return found


def _shown(report: Report, steps: list[tuple[str, Ref]], issues: dict, shown: Rendering, home: str) -> None:
    """Rule 3, its second half: GitHub shows each line that names a step. An issue that
    rule 6 already refused is not held against the line again."""
    told = set()
    for word, ref in steps:
        if ref.key not in issues or (word, ref.key) in told:
            continue
        told.add((word, ref.key))
        name = ref.within(home)
        if ref.key not in shown.links:
            report.add(f"GitHub does not show the line '{word} {name}' as a link to the issue: a step is named "
                       "in the text itself, outside code and comments", where="body")
        elif word == "Closes" and ref.key not in shown.closing:
            report.add(f"GitHub does not read the line 'Closes {name}' as closing the issue: write the line "
                       "in the text itself, outside code and comments", where="body")


def _same_place(report: Report, name: str, issue: dict, area: str, milestone: str) -> None:
    """Rule 7: the pull request carries the area: label and the milestone of its step."""
    areas = sorted(label for label in _labels(issue) if label.startswith("area:"))
    if len(areas) != 1:
        report.add(f"the step {name} does not have exactly one area: label, so the pull request cannot carry it: "
                   "label the issue first", where="labels")
    elif area and area != areas[0]:
        report.add(f"the pull request has another area: label than its step {name}",
                   f"{area}, and the step has {areas[0]}", where="labels")
    wanted = _text(issue, "milestone", "title")
    if not wanted:
        report.add(f"the step {name} has no milestone, so the pull request cannot carry it: "
                   "set the milestone of the issue first", where="milestone")
    elif milestone and milestone != wanted:
        report.add(f"the pull request has another milestone than its step {name}",
                   f"{milestone}, and the step has {wanted}", where="milestone")


def _definition_of_done(report: Report, repo: Repo, shown: Rendering) -> None:
    """Rule 8: every task-list line of the pull request template is a ticked box of the body."""
    template = next((entry for entry in repo.files() if entry.path == TEMPLATE), None)
    if template is None:
        return
    for words in template_tasks(repo.blob(template).decode("utf-8", "replace")):
        if words not in shown.tasks:
            report.add("the body does not show a line of the definition of done as a box (the pull request "
                       "template has it)", words, where="body")
        elif not shown.tasks[words]:
            report.add("a line of the definition of done is not ticked", words, where="body")


def check(repo: Repo, event: Event, hub: GitHub | None = None) -> tuple[Report, str]:
    report = Report(TITLE, FIX)
    if event.pull_request is None:
        return report, "nothing to check outside a pull request."
    home, number = event.repository, event.number
    if not home or not number:
        raise GateError("the event does not say which pull request it is about")
    hub = GitHub.from_env() if hub is None else hub
    pull = hub.pull_request(home, number)
    if pull.get("number") != number or _text(pull, "base", "repo", "full_name").lower() != home.lower():
        raise GateError("GitHub answered with another pull request than the one of the event")
    labels = _labels(pull)
    body = _text(pull, "body")
    shown = _rendering(pull)
    by_dependabot = _text(pull, "user", "login") == DEPENDABOT
    fork = _text(pull, "head", "repo", "full_name").lower() != home.lower()
    milestone = _text(pull, "milestone", "title")

    _one_label(report, labels, "type")
    area = _one_label(report, labels, "area")

    steps = [] if by_dependabot else declared(body, home)
    closers = _Closers(report, home, {ref.key for word, ref in steps if word == "Closes"})
    # The text first: its finding quotes the words. The rendering adds what the pattern
    # of this gate does not know.
    closers.text("body", body)
    closers.rendering(shown)
    closers.text("title", _text(pull, "title"))
    for commit in repo.pull_request_commits(event):
        closers.text(f"commit {commit.sha[:12]}", commit.message.decode("utf-8", "replace"))
    if by_dependabot:
        return report, f"pull request #{number} of Dependabot has its labels, and its words close no issue."

    if not milestone:
        report.add("the pull request has no milestone: set the milestone of its step", where="milestone")
    if not steps:
        almost = next((line.strip() for line in body.splitlines() if ALMOST_DECLARED.fullmatch(line.strip())), None)
        if almost is None:
            report.add("the body names no step: add a line 'Closes #N' when the pull request finishes its step, "
                       "or 'Refs #N' when it does not", where="body")
        else:
            report.add("the body names no step on a line of its own: the line holds 'Closes #N' or 'Refs #N' "
                       "and nothing else, one issue to a line", almost, where="body")
    if fork:
        step = next((ref for word, ref in steps if word == "Closes"), steps[0][1] if steps else None)
    else:
        step = _branch_step(report, _text(pull, "head", "ref"), steps, home)
    issues = _issues(report, hub, steps, home)
    _shown(report, steps, issues, shown, home)
    if step is not None and step.key in issues:
        _same_place(report, step.within(home), issues[step.key], area, milestone)
    _definition_of_done(report, repo, shown)
    return report, f"pull request #{number} names its step and carries its labels and its milestone."
