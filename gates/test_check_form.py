"""Tests for the form gate. GitHub is played by a stand-in that answers from a table, so
each rule is tested on its own; test_run.py runs the gate once against a real server.

The gate reads a body twice: its text, and what GitHub shows of it (body_html). A test
gives both. For the plain bodies of most tests the helper show() writes what GitHub would
show; a test about code, comments or closing words writes the rendering itself, so that
it says what it assumes of GitHub. test_rendering.py holds markup copied from GitHub.
"""
import html
import re
import time
import unittest

import check_form
from check_form import Ref, check, closing, declared, template_tasks
from gateapi import Answer
from gatelib import DEPENDABOT, GateError
from rendering import read
from testlib import GateTest, pull_request

HOME = "octo/tool"
WEB = "https://github.com"
BODY = "It says why.\n\nCloses #12\n"
LABELS = ("type:feature", "area:deck-files")
MILESTONE = "M02 - Deck files"
TEMPLATE = """<!-- Name the step: "Closes" or "Refs", and the issue. -->

Closes #

## Definition of done

- [ ] The tests pass.
- [ ] The documentation is updated, or nothing it describes changed.
"""
DONE = "\n- [x] The tests pass.\n- [x] The documentation is updated, or nothing it describes changed.\n"


def link(name: str) -> str:
    """An issue as GitHub links it in a body, from "#12" or "octo/other#7"."""
    repository, number = name.rsplit("#", 1)
    address = f"{WEB}/{repository or HOME}/issues/{number}"
    return (f'<a class="issue-link js-issue-link" data-url="{address}" data-hovercard-type="issue" '
            f'href="{address}">{name}</a>')


def closing_word(word: str, name: str) -> str:
    """A closing word and its issue, as GitHub marks them in a body."""
    return ('<span class="issue-keyword tooltipped tooltipped-se" aria-label="This pull request closes an issue.">'
            f"{word}</span> {link(name)}")


def box(words: str, ticked: bool = True) -> str:
    """A task-list line as GitHub shows it."""
    checked = ' checked=""' if ticked else ""
    return (f'<ul class="contains-task-list"><li class="task-list-item"><input type="checkbox" disabled="" '
            f'class="task-list-item-checkbox"{checked}> {html.escape(words)}</li></ul>')


def show(body: str) -> str:
    """What GitHub shows for the plain bodies of these tests: a line that names a step
    becomes its link, with the mark of a closing word for "Closes"; a task-list line
    becomes a box; any other line is a paragraph of words. It reads no Markdown beyond
    that."""
    out = []
    for line in map(str.strip, (body or "").splitlines()):
        named = re.fullmatch(r"(Closes|Refs) ((?:[\w-]+/[\w-]+(?:\.[\w-]+)*)?#[1-9]\d{0,9})", line)
        task = re.fullmatch(r"[-*] \[([ xX])\] (.+)", line)
        if named and named.group(1) == "Closes":
            out.append(f"<p>{closing_word('Closes', named.group(2))}</p>")
        elif named:
            out.append(f"<p>Refs {link(named.group(2))}</p>")
        elif task:
            out.append(box(" ".join(task.group(2).split()), task.group(1) != " "))
        elif line:
            out.append(f"<p>{html.escape(line)}</p>")
    return "\n".join(out)


def issue(labels=LABELS, milestone=MILESTONE, state="open", **more) -> dict:
    """An issue as GitHub's API gives it, with what the gate reads."""
    return {"number": 1, "state": state, "labels": [{"name": name} for name in labels],
            "milestone": {"title": milestone} if milestone else None, **more}


class FakeHub:
    """GitHub, answering from a table: the pull request, and issues by repository and number."""

    def __init__(self) -> None:
        self.pull: dict = {}
        self.issues: dict = {(HOME, 12): issue()}
        self.asked: list[tuple] = []

    def pull_request(self, repository: str, number: int) -> dict:
        self.asked.append(("pull", repository, number))
        return self.pull

    def issue(self, repository: str, number: int) -> Answer:
        self.asked.append(("issue", repository, number))
        answer = self.issues.get((repository.lower(), number), 404)
        return Answer(answer) if isinstance(answer, int) else Answer(200, answer)


class FormTest(GateTest):
    def setUp(self) -> None:
        super().setUp()
        self.hub = FakeHub()
        self.base = self.repo.commit()
        self.head = self.repo.commit("feat: read a deck file\n\nIt says why.\n")

    def form(self, *, body=BODY, shown=None, title="feat: read a deck file", labels=LABELS, milestone=MILESTONE,
             branch="feat/12-deck-parser", author="octocat", head_repository=HOME, number=5, **more) -> list[str]:
        """The findings for a pull request that GitHub has with these values. shown is the
        body as GitHub shows it; left out, it is what show() makes of the body."""
        self.hub.pull = {
            "number": number, "title": title, "body": body, "body_html": show(body) if shown is None else shown,
            "html_url": f"{WEB}/{HOME}/pull/{number}", "user": {"login": author},
            "labels": [{"name": name} for name in labels],
            "milestone": {"title": milestone} if milestone else None,
            "base": {"repo": {"full_name": HOME}},
            "head": {"ref": branch, "repo": {"full_name": head_repository} if head_repository else None},
            **more,
        }
        event = pull_request(self.base, self.head, number=5, repository=HOME, body="the event's own body")
        return self.problems(lambda repo, _: check(repo, event, self.hub))

    def asked_issues(self) -> list[tuple]:
        return [asked[1:] for asked in self.hub.asked if asked[0] == "issue"]

    # --- the whole ---------------------------------------------------------------------

    def test_a_pull_request_in_form_passes(self):
        self.assertEqual(self.form(), [])
        self.assertEqual(self.hub.asked, [("pull", HOME, 5), ("issue", HOME, 12)])

    def test_the_message_names_the_pull_request(self):
        self.form()
        report, passed = check(self.repo, pull_request(self.base, self.head, repository=HOME), self.hub)
        self.assertTrue(report.ok)
        self.assertIn("pull request #5 names its step", passed)

    def test_nothing_is_asked_outside_a_pull_request(self):
        report, passed = check(self.repo, check_form.Event(), self.hub)
        self.assertTrue(report.ok)
        self.assertIn("nothing to check", passed)
        self.assertEqual(self.hub.asked, [])

    def test_the_present_state_counts_not_the_event(self):
        # The event of the helper has another body and no labels: only GitHub's answer is read.
        self.assertEqual(self.form(), [])
        self.assertFound(self.form(labels=()), "no type: label")

    def test_the_event_must_say_which_pull_request(self):
        for payload in ({"title": "x"}, {"number": 5}, {"number": "5", "base": {"repo": {"full_name": HOME}}},
                        {"number": True, "base": {"repo": {"full_name": HOME}}}):
            with self.assertRaises(GateError) as caught:
                check(self.repo, check_form.Event("pull_request", {"pull_request": payload}), self.hub)
            self.assertIn("does not say which pull request", str(caught.exception))
        self.assertEqual(self.hub.asked, [])

    def test_an_answer_about_another_pull_request_stops_the_gate(self):
        for wrong in ({"number": 6}, {"base": {"repo": {"full_name": "octo/other"}}}):
            with self.assertRaises(GateError) as caught:
                self.form(**wrong)
            self.assertIn("another pull request", str(caught.exception))

    def test_an_answer_of_another_shape_is_read_as_empty(self):
        lines = self.form(body=None, title=None, labels=(), milestone=None, user="nobody",
                          head={"ref": None, "repo": {"full_name": HOME}})
        for fragment in ("no type: label", "no area: label", "no milestone", "names no step", "the branch is not"):
            self.assertFound(lines, fragment)
        # Without the repository of its branch, a pull request is taken for one from a fork.
        self.assertEqual(len(self.form(body=None, labels=(), milestone=None, head="nothing")), 4)
        self.hub.pull["labels"] = "type:feature"
        self.hub.pull["milestone"] = "M02"
        event = pull_request(self.base, self.head, repository=HOME)
        self.assertFound(check(self.repo, event, self.hub)[0].lines(), "no type: label")

    def test_a_body_that_github_does_not_show_stops_the_gate(self):
        for wrong in ({"body_html": None}, {"body_html": 7}, {"html_url": "http://github.com/octo/tool/pull/5"},
                      {"html_url": None}):
            with self.assertRaises(GateError):
                self.form(**wrong)
        self.assertFound(self.form(body=None, body_html=None), "names no step")
        self.assertFound(self.form(body="", body_html=""), "names no step")

    def test_what_github_says_is_printed_as_plain_text(self):
        lines = self.form(labels=("type:a\n::error::x", "type:b", "area:deck-files"))
        self.assertFound(lines, "2 type: labels", "type:a\\x0a::error::x, type:b")

    # --- rule 1: labels ----------------------------------------------------------------

    def test_one_type_label_and_one_area_label(self):
        self.assertFound(self.form(labels=("area:deck-files",)), "labels:", "no type: label")
        self.assertFound(self.form(labels=("type:feature",)), "labels:", "no area: label")
        self.assertFound(self.form(labels=("type:feature", "type:bug", "area:deck-files")),
                         "2 type: labels: keep one", "type:bug, type:feature")
        self.assertFound(self.form(labels=("type:feature", "area:deck-files", "area:tunnels")), "2 area: labels")
        self.assertEqual(self.form(labels=(*LABELS, "prio:p1", "breaking-change")), [])

    # --- rule 2: milestone -------------------------------------------------------------

    def test_a_milestone(self):
        self.assertEqual(self.form(milestone=None), ["milestone: the pull request has no milestone: "
                                                     "set the milestone of its step"])

    # --- rule 3: the step --------------------------------------------------------------

    def test_the_body_names_a_step_on_a_line_of_its_own(self):
        for body in ("It says why.", "", "Closes #12.", "This closes the step: Closes #12", "- Closes #12",
                     "Closes 12", "Closes #0", "Closes #012", "Closes  #12", "Closes: #12", "Closes #12 and #13",
                     "Part of #12", "See #12", "closes #12", "Closes octo/..#12", "Closes #" + "1" * 11):
            self.assertFound(self.form(body=body), "body: the body names no step")
        for body in ("Closes #12", "  Closes #12  ", "Why.\r\n\r\nCloses #12\r\n", "Why.\rCloses #12\r", "Refs #12",
                     "Closes octo/tool#12", "Closes Octo/Tool#12", "Refs #12\nRefs #12"):
            self.assertEqual(self.form(body=body), [], body)

    def test_a_step_named_inside_a_sentence_gets_its_own_message(self):
        for body in ("Refs #12 (the spike) and octo/other#44.", "Refs #12, #13", "closes #12", "Closes: #12",
                     "Closes #12."):
            self.assertFound(self.form(body=body), "body: the body names no step on a line of its own", body)
        self.assertFound(self.form(body="Part of #12"), "the body names no step: add a line")

    def test_declared_reads_every_line_in_order(self):
        body = "Closes #14\nRefs octo/other#6\n\n```\nRefs #99\n```\nRefs #6\n"
        self.assertEqual(declared(body, HOME), [("Closes", Ref(HOME, 14)), ("Refs", Ref("octo/other", 6)),
                                                ("Refs", Ref(HOME, 99)), ("Refs", Ref(HOME, 6))])

    def test_a_line_that_github_does_not_show_names_no_step(self):
        # In code and in a comment GitHub shows no link, whatever the line says.
        for body, shown in (("```\nCloses #12\n```", "<pre><code>Closes #12\n</code></pre>"),
                            ("<!--\nCloses #12\n-->", ""),
                            ("Text.\n\n    Closes #12\n", "<p>Text.</p><pre><code>Closes #12\n</code></pre>")):
            self.assertEqual(self.form(body=body, shown=shown), [
                "body: GitHub does not show the line 'Closes #12' as a link to the issue: a step is named in the "
                "text itself, outside code and comments"], body)
        self.assertFound(self.form(body="Refs #12", shown="<pre><code>Refs #12</code></pre>"),
                         "GitHub does not show the line 'Refs #12' as a link")
        # With something else on its line, it is no line that names a step at all.
        lines = self.form(body="`Closes #12`", shown="<p><code>Closes #12</code></p>")
        self.assertFound(lines, "the body names no step")
        self.assertFound(lines, "would close #12")

    def test_a_closes_line_must_be_read_by_github_as_closing(self):
        only_linked = f"<p>Closes {link('#12')}</p>"
        self.assertEqual(self.form(shown=only_linked), [
            "body: GitHub does not read the line 'Closes #12' as closing the issue: write the line in the text "
            "itself, outside code and comments"])
        self.assertEqual(self.form(body="Refs #12", shown=f"<p>Refs {link('#12')}</p>"), [])
        # A link to another issue is no witness for this one.
        self.assertFound(self.form(shown=f"<p>{closing_word('Closes', '#13')}</p>"), "does not show the line")

    def test_an_issue_that_is_refused_is_not_held_against_its_line_again(self):
        self.assertEqual(self.form(body="Closes #13", shown="<p>Closes #13</p>", branch="feat/13-deck-parser"),
                         ["body: #13 does not exist, or is not public"])

    # --- rule 4: nothing else closes an issue --------------------------------------------

    def test_the_pattern_knows_the_forms_github_closes_for(self):
        # The words and the forms of GitHub's documentation, and those seen in its
        # rendering of public pull requests (test_rendering.py has their markup).
        for words in ("fix #7", "Fixes #7", "FIXED #7", "close #7", "closes #7", "Closed #7", "resolve #7",
                      "Resolves #7", "resolved #7", "fixes: #7", "fixes:#7", "fixes\t#7", "fixes octo/tool#7",
                      "fixes GH-7", "fixes gh-7", "fixes #007", "fixes \\#7", "_fixes #7_", "(fixes #7)",
                      "fixes https://github.com/octo/tool/issues/7", "fixes https://github.com/octo/tool/pull/7",
                      "fixes <https://github.com/octo/tool/issues/7>",
                      "fixes [#7](https://github.com/octo/tool/issues/7)",
                      "fixes [any words](https://github.com/octo/tool/issues/7)",
                      "fixes https://github.com/octo/tool/pull/7#issuecomment-1"):
            self.assertEqual([ref.key for ref, _ in closing(f"This {words}, at last.", HOME)], [(HOME, 7)], words)
        self.assertEqual(closing("resolves octo/other#3", HOME), [(Ref("octo/other", 3), "resolves octo/other#3")])
        self.assertEqual([ref.key for ref, _ in closing("Resolves #10, resolves #123, resolves octo/other#100", HOME)],
                         [(HOME, 10), (HOME, 123), ("octo/other", 100)])
        for words in ("prefixes #7", "fixing #7", "fixes#7", "fixes 7", "fixes #x", "the fix: see #7", "closes\n#7",
                      "fixes https://example.com/octo/tool/issues/7", "fixes #" + "1" * 11, "fixes octo/..#7",
                      "Resolves #10, #7"[13:]):
            self.assertEqual(closing(f"This {words}.", HOME), [], words)

    def test_words_in_the_body_that_would_close_another_issue(self):
        lines = self.form(body=BODY + "\nThis also fixes #13 on the way.\n")
        self.assertEqual(lines, ["body: these words would close #13 at the merge, and no line of the body says "
                                 "Closes #13: fixes #13"])
        self.assertEqual(self.asked_issues(), [(HOME, 12)])
        self.assertFound(self.form(body="Refs #12\n\nIt fixes #12 for good.\n"), "would close #12")

    def test_a_closing_word_that_only_github_sees(self):
        # A form the pattern of the gate does not know: GitHub's own mark is what counts.
        body = BODY + "\nThis fixes <!-- quietly --> #13.\n"
        shown = show(BODY) + f"<p>This {closing_word('fixes', '#13')}.</p>"
        self.assertEqual(closing(body, HOME), [(Ref(HOME, 12), "Closes #12")])
        self.assertEqual(self.form(body=body, shown=shown), [
            "body: these words would close #13 at the merge, and no line of the body says Closes #13: "
            "GitHub marks a closing word in front of #13"])
        elsewhere = show(BODY) + f"<p>{closing_word('Resolves', 'octo/other#3')}</p>"
        self.assertFound(self.form(body=BODY, shown=elsewhere), "would close octo/other#3")

    def test_what_both_see_is_told_once_with_its_words(self):
        body = BODY + "\nThis fixes #13.\n"
        shown = show(BODY) + f"<p>This {closing_word('fixes', '#13')}.</p>"
        self.assertEqual(self.form(body=body, shown=shown), [
            "body: these words would close #13 at the merge, and no line of the body says Closes #13: fixes #13"])

    def test_words_that_close_what_the_body_closes_are_fine(self):
        body = BODY + "\nThis fixes #12, and fixes octo/tool#12 again.\n"
        shown = show(BODY) + f"<p>This {closing_word('fixes', '#12')}, and {closing_word('fixes', 'octo/tool#12')}.</p>"
        self.assertEqual(self.form(body=body, shown=shown), [])

    def test_words_in_code_and_in_comments_count(self):
        # Nobody should have to know what GitHub skips: the text is searched as it is.
        for more in ("`fixes #13`", "```\nfixes #13\n```", "<!-- fixes #13 -->", "    fixes #13"):
            self.assertFound(self.form(body=BODY + "\n" + more + "\n", shown=show(BODY)), "would close #13")

    def test_words_about_an_issue_of_another_owner_count(self):
        self.assertFound(self.form(body=BODY + "\nfixes elsewhere/tool#13\n"), "would close elsewhere/tool#13")
        self.assertFound(self.form(body=BODY + "\nfixes https://github.com/elsewhere/tool/issues/13\n"),
                         "would close elsewhere/tool#13")
        self.assertEqual(self.form(body=BODY + "\nfixes https://example.com/elsewhere/tool/issues/13\n"), [])

    def test_the_title_counts_because_the_merge_commit_carries_it(self):
        lines = self.form(title="fix: resolve #13 when the deck is empty")
        self.assertEqual(lines, ["title: these words would close #13 at the merge, and no line of the body says "
                                 "Closes #13: resolve #13"])
        self.assertEqual(self.form(title="fix: resolve #12 when the deck is empty"), [])

    def test_an_issue_is_told_once_for_each_text(self):
        lines = self.form(body=BODY + "\nfixes #13, fixes #13 and closes #13.\n", title="fix: fixes #13")
        self.assertEqual([line.split(":")[0] for line in lines], ["body", "title"])

    def test_words_in_a_commit_message_that_would_close_another_issue(self):
        self.head = self.repo.commit("fix: read the last line\n\nThis fixes GH-13.\n\nCloses #14\n")
        lines = self.form()
        self.assertEqual(len(lines), 2)
        self.assertFound(lines, f"commit {self.head[:12]}:", "would close #13", "fixes GH-13")
        self.assertFound(lines, f"commit {self.head[:12]}:", "would close #14", "Closes #14")
        self.hub.issues[(HOME, 13)] = issue()
        self.hub.issues[(HOME, 14)] = issue()
        self.assertEqual(self.form(body=BODY + "Closes #13\nCloses #14\n"), [])

    # --- rule 5: the branch ------------------------------------------------------------

    def test_the_branch_names_a_type_and_the_step(self):
        for branch in ("deck-parser", "main", "12-deck-parser", "spike/12-deck-parser", "Feat/12-deck-parser",
                       "feat/deck-parser", "feat/12", "feat/12-", "feat/12-Deck", "feat/12_deck", "feat/12-deck-",
                       "feat/12-deck--parser", "feat/-12-deck", "feat/x/12-deck", "feat/12-go-1.27", ""):
            self.assertFound(self.form(branch=branch), "branch: the branch is not '<type>/<issue>-<short-name>'",
                             "lower-case letters, digits and single hyphens")
        for branch in ("feat/12-deck-parser", "fix/12-a", "docs/12-1", "revert/12-deck-parser-2"):
            self.assertEqual(self.form(branch=branch), [], branch)

    def test_the_branch_names_an_issue_of_the_body(self):
        for branch in ("feat/13-deck-parser", "feat/tool-12-deck-parser", "feat/other-12-deck-parser"):
            self.assertFound(self.form(branch=branch), "branch: the branch names an issue that the body does not name")

    def test_a_branch_for_an_issue_of_another_repository(self):
        self.hub.issues[("octo/other", 7)] = issue()
        self.hub.issues[("octo/cost.deck-2", 7)] = issue()
        self.assertEqual(self.form(body="Refs octo/other#7\n", branch="ci/other-7-shared-gates"), [])
        self.assertEqual(self.form(body="Refs Octo/Other#7\n", branch="ci/other-7-shared-gates"), [])
        self.assertEqual(self.form(body="Refs octo/cost.deck-2#7\n", branch="ci/cost.deck-2-7-shared-gates"), [])
        self.assertFound(self.form(body="Refs octo/other#7\n", branch="ci/7-shared-gates"),
                         "names an issue that the body does not name")

    def test_the_branch_picks_the_step_among_the_issues(self):
        self.hub.issues[(HOME, 6)] = issue(labels=("type:feature", "area:app-shell"), milestone="M01 - App shell")
        body = "Closes #12\nRefs #6\n"
        self.assertEqual(self.form(body=body, branch="feat/12-decks-folder"), [])
        lines = self.form(body=body, branch="feat/6-decks-folder")
        self.assertFound(lines, "another area: label than its step #6",
                         "area:deck-files, and the step has area:app-shell")
        self.assertFound(lines, "another milestone than its step #6",
                         "M02 - Deck files, and the step has M01 - App shell")

    def test_a_fork_is_not_held_to_the_branch_rule(self):
        self.assertEqual(self.form(branch="patch-1", head_repository="someone/tool"), [])
        self.assertEqual(self.form(branch="patch-1", head_repository=None), [])
        self.assertFound(self.form(branch="patch-1"), "the branch is not")

    def test_the_step_of_a_fork_is_what_it_closes_or_else_names_first(self):
        self.hub.issues[(HOME, 6)] = issue(labels=("type:feature", "area:app-shell"), milestone="M01 - App shell")
        fork = {"branch": "patch-1", "head_repository": "someone/tool"}
        self.assertEqual(self.form(body="Refs #6\nCloses #12\n", **fork), [])
        self.assertFound(self.form(body="Refs #6\nRefs #12\n", **fork), "another milestone than its step #6")

    # --- rule 6: the issues exist --------------------------------------------------------

    def test_every_named_issue_is_an_issue(self):
        self.hub.issues.update({(HOME, 20): 404, (HOME, 21): 410, (HOME, 22): 301, (HOME, 23): 307,
                                (HOME, 24): issue(pull_request={"url": "x"})})
        body = BODY + "Refs #20\nRefs #21\nRefs #22\nRefs #23\nRefs #24\n"
        lines = self.form(body=body)
        self.assertEqual(lines, [
            "body: #20 does not exist, or is not public",
            "body: #21 was deleted",
            "body: #22 was moved to another repository: name it where it is now",
            "body: #23 was moved to another repository: name it where it is now",
            "body: #24 is a pull request, not an issue",
        ])

    def test_an_issue_of_another_owner_is_refused_without_a_request(self):
        lines = self.form(body=BODY + "Refs elsewhere/tool#3\n")
        self.assertEqual(lines, ["body: elsewhere/tool#3 is not an issue of a repository of octo"])
        self.assertEqual(self.asked_issues(), [(HOME, 12)])

    def test_closes_needs_an_open_issue(self):
        self.hub.issues[(HOME, 12)] = issue(state="closed")
        self.assertEqual(self.form(), ["body: #12 is closed already: say Refs #12"])
        self.assertEqual(self.form(body="Refs #12\n"), [])
        self.assertFound(self.form(body="Refs #12\nCloses #12\n"), "closed already")

    def test_an_issue_is_read_once_and_at_most_twenty_are(self):
        self.form(body="Closes #12\nRefs #12\nRefs octo/tool#12\nRefs OCTO/TOOL#12\n")
        self.assertEqual(self.asked_issues(), [(HOME, 12)])
        self.hub.asked.clear()
        for number in range(100, 130):
            self.hub.issues[(HOME, number)] = issue()
        lines = self.form(body=BODY + "".join(f"Refs #{number}\n" for number in range(100, 130)))
        self.assertEqual(lines, ["body: the body names more than 20 issues: the gate reads no more"])
        self.assertEqual(len(self.asked_issues()), 20)

    # --- rule 7: same area, same milestone -----------------------------------------------

    def test_the_area_and_the_milestone_of_the_step(self):
        self.assertFound(self.form(labels=("type:feature", "area:tunnels")),
                         "labels: the pull request has another area: label than its step #12",
                         "area:tunnels, and the step has area:deck-files")
        self.assertFound(self.form(milestone="M04 - Tunnels"),
                         "milestone: the pull request has another milestone than its step #12",
                         "M04 - Tunnels, and the step has M02 - Deck files")
        # The type may differ: a pull request of documentation can finish a step of another kind.
        self.assertEqual(self.form(labels=("type:docs", "area:deck-files")), [])

    def test_a_step_that_is_not_labeled_cannot_be_matched(self):
        self.hub.issues[(HOME, 12)] = issue(labels=("type:feature",), milestone=None)
        lines = self.form()
        self.assertFound(lines, "the step #12 does not have exactly one area: label", "label the issue first")
        self.assertFound(lines, "the step #12 has no milestone", "set the milestone of the issue first")
        self.hub.issues[(HOME, 12)] = issue(labels=("area:deck-files", "area:tunnels"))
        self.assertFound(self.form(), "does not have exactly one area: label")

    def test_a_missing_label_is_told_once(self):
        self.assertEqual(self.form(labels=("type:feature",), milestone=None), [
            "labels: the pull request has no area: label: add the one that fits",
            "milestone: the pull request has no milestone: set the milestone of its step",
        ])

    def test_a_step_in_another_repository_is_matched_by_name(self):
        self.hub.issues[("octo/home", 22)] = issue(labels=("type:ci", "area:foundation"), milestone="P0 - Foundation")
        ask = {"body": "Closes octo/home#22\n", "branch": "ci/home-22-shared-gates"}
        self.assertEqual(self.form(labels=("type:ci", "area:foundation"), milestone="P0 - Foundation", **ask), [])
        self.assertFound(self.form(**ask), "another milestone than its step octo/home#22")

    # --- rule 8: the definition of done --------------------------------------------------

    def test_the_lines_of_the_template_are_ticked_boxes_of_the_body(self):
        self.repo.add(check_form.TEMPLATE, TEMPLATE)
        self.assertEqual(self.form(body=BODY + DONE), [])
        self.assertEqual(self.form(body=BODY + DONE.replace("[x]", "[X]").replace("- [", "* [")), [])
        self.assertEqual(self.form(body=BODY + DONE.replace("The tests pass.", "The  tests\tpass.  ")), [])
        lines = self.form()
        self.assertEqual(len(lines), 2)
        self.assertFound(lines, "body: the body does not show a line of the definition of done as a box",
                         "The tests pass.")
        lines = self.form(body=BODY + DONE.replace("- [x] The tests", "- [ ] The tests"))
        self.assertEqual(lines, ["body: a line of the definition of done is not ticked: The tests pass."])

    def test_boxes_that_github_does_not_show_do_not_count(self):
        self.repo.add(check_form.TEMPLATE, TEMPLATE)
        body = BODY + "```\n" + DONE + "```\n"
        shown = show(BODY) + "<pre><code>" + html.escape(DONE) + "</code></pre>"
        self.assertEqual(len(self.form(body=body, shown=shown)), 2)
        self.assertEqual(len(self.form(body=BODY + "<!--" + DONE + "-->", shown=show(BODY))), 2)

    def test_a_line_that_is_there_twice_must_be_ticked_twice(self):
        self.repo.add(check_form.TEMPLATE, TEMPLATE)
        self.assertFound(self.form(body=BODY + DONE + "- [ ] The tests pass.\n"), "is not ticked", "The tests pass.")

    def test_the_template_is_read_line_by_line(self):
        text = "- [ ] one\n- [x] two\n-[x] three\n- [] four\n- [y] five\n  1. [x] six\n    * [X] seven  words  \n"
        self.assertEqual(template_tasks(text), ["one", "two", "six", "seven words"])
        self.assertEqual(template_tasks(TEMPLATE), ["The tests pass.",
                                                    "The documentation is updated, or nothing it describes changed."])

    def test_without_a_template_no_line_is_asked_for(self):
        self.assertEqual(self.form(), [])
        self.repo.add(check_form.TEMPLATE.lower(), TEMPLATE)
        self.assertEqual(self.form(), [])

    # --- Dependabot ------------------------------------------------------------------------

    def test_dependabot_needs_its_labels_and_nothing_of_a_step(self):
        self.repo.add(check_form.TEMPLATE, TEMPLATE)
        ask = {"author": DEPENDABOT, "branch": "dependabot/go_modules/x-1.2.3", "milestone": None,
               "title": "build(deps): bump x from 1.2.2 to 1.2.3", "body": "Bumps x from 1.2.2 to 1.2.3.\n\nRefs #99\n"}
        self.assertEqual(self.form(labels=("type:chore", "area:foundation"), **ask), [])
        self.assertEqual(self.asked_issues(), [])
        self.assertEqual(len(self.form(labels=(), **ask)), 2)
        report, passed = check(self.repo, pull_request(self.base, self.head, repository=HOME), self.hub)
        self.assertEqual(len(report.lines()), 2)
        self.assertIn("of Dependabot", passed)

    def test_the_words_of_dependabot_close_no_issue_either(self):
        ask = {"author": DEPENDABOT, "branch": "dependabot/go_modules/x-1.2.3", "milestone": None,
               "labels": ("type:chore", "area:foundation")}
        self.assertFound(self.form(body="Release notes: this fixes #12 upstream.\n\nCloses #12\n", **ask),
                         "would close #12")
        self.assertEqual(self.form(body="Release notes: fixes [#12](https://example.com/x/y/issues/12).\n", **ask), [])
        marked = f"<p>Release notes: {closing_word('fixes', '#12')}</p>"
        self.assertFound(self.form(body="Release notes.", shown=marked, **ask), "would close #12")

    def test_only_github_says_who_dependabot_is(self):
        self.assertFound(self.form(body="By dependabot[bot].\n", branch="dependabot/x"), "names no step")

    # --- size ------------------------------------------------------------------------------

    def test_a_very_long_text_is_read_in_no_time(self):
        # GitHub lets a body hold 65,536 characters. This is an alarm, not a measurement:
        # a pattern that needs more than a moment for one of these texts needs minutes for
        # a text a little longer. The limit is far above what a slow computer needs.
        size = 65536
        started = time.monotonic()
        for text in ("- [x] a" + " " * size + "b", "- [x] " + "a " * (size // 2), "fix " * (size // 4),
                     "fixes " + "a" * size, "fixes a/" + "b" * size + "#", "Closes " + "a" * size + "#1",
                     "fixes [" * (size // 7), "fixes [" + "a" * size, "fixes <" * (size // 7), "`" * size,
                     "fixes: " * (size // 7), "- [x] a\n" * (size // 8), "Closes #1\n" * (size // 10),
                     "<!--" * (size // 4), "[" * size, "\\" * size):
            template_tasks(text)
            declared(text, HOME)
            closing(text, HOME)
            check_form.ALMOST_DECLARED.fullmatch(text)
        for shown in ("<ul>" * (size // 4), "<li class='task-list-item'>" * (size // 27),
                      (f"<p>{link('#1')}</p>") * 400, box("a" * 100) * 300, "<" * size, "&" * size):
            read(shown, WEB)
        self.assertLess(time.monotonic() - started, 30)


if __name__ == "__main__":
    unittest.main()
