"""Tests for rendering: what GitHub's rendering of a body shows.

The markup in these tests was copied from GitHub's own answers on 2026-12-01 (pull
requests read with the media type application/vnd.github.full+json, and the Markdown
endpoint for the task lists), with the names of the repositories replaced. A test that
makes markup up says so.
"""
import unittest

from gatelib import GateError
from rendering import Rendering, read

WEB = "https://github.com"
# "Closes #8", as GitHub renders it in a pull request to the default branch.
CLOSES = ('<p dir="auto"><span class="issue-keyword tooltipped tooltipped-se" aria-label="This pull request closes '
          'issue #8.">Closes</span> <a class="issue-link js-issue-link" data-error-text="Failed to load title" '
          'data-id="6633237328" data-permission-text="Title is private" '
          'data-url="https://github.com/octo/tool/issues/8" data-hovercard-type="issue" '
          'data-hovercard-url="/octo/tool/issues/8/hovercard" '
          'href="https://github.com/octo/tool/issues/8">#8</a></p>')
# "Closes octo/other#11": the label of the word never names the repository, the link does.
CLOSES_ELSEWHERE = ('<p dir="auto"><span class="issue-keyword tooltipped tooltipped-se" aria-label="This pull '
                    'request closes issue #11.">Closes</span> <a class="issue-link js-issue-link" '
                    'data-url="https://github.com/octo/other/issues/11" data-hovercard-type="issue" '
                    'data-hovercard-url="/octo/other/issues/11/hovercard" '
                    'href="https://github.com/octo/other/issues/11">octo/other#11</a></p>')
# "Refs #22" and a mention of a pull request of another repository: links, no closing word.
REFS = ('<p dir="auto">Refs <a class="issue-link js-issue-link" data-url="https://github.com/octo/tool/issues/22" '
        'data-hovercard-type="issue" data-hovercard-url="/octo/tool/issues/22/hovercard" '
        'href="https://github.com/octo/tool/issues/22">#22</a>, see <a class="issue-link js-issue-link" '
        'data-url="https://github.com/octo/other/issues/68" data-hovercard-type="pull_request" '
        'data-hovercard-url="/octo/other/pull/68/hovercard" '
        'href="https://github.com/octo/other/pull/68">octo/other#68</a></p>')
# "Fixes GH-25957."
GH_FORM = ('<p dir="auto"><span class="issue-keyword tooltipped tooltipped-se" aria-label="This pull request closes '
           'issue #25957.">Fixes</span> <a class="issue-link js-issue-link" '
           'data-url="https://github.com/octo/tool/issues/25957" data-hovercard-type="issue" '
           'href="https://github.com/octo/tool/issues/25957">GH-25957</a>.</p>')
# "Closes [#9428](https://github.com/octo/proposals/issues/9428)": a Markdown link, no issue-link class.
MARKDOWN_LINK = ('<li><span class="issue-keyword tooltipped tooltipped-se" aria-label="This pull request closes '
                 'issue #9428.">Closes</span> <a href="https://github.com/octo/proposals/issues/9428" '
                 'data-hovercard-type="issue" data-hovercard-url="/octo/proposals/issues/9428/hovercard">#9428</a>'
                 '<br>\n(and related: <a href="https://github.com/octo/proposals/issues/6337" '
                 'data-hovercard-type="issue">#6337</a>)</li>')
# "Fixes https://github.com/octo/backlog/issues/11012": a bare address.
BARE_ADDRESS = ('<p dir="auto"><span class="issue-keyword tooltipped tooltipped-se" aria-label="This pull request '
                'closes issue #11012.">Fixes</span> <a href="https://github.com/octo/backlog/issues/11012">'
                'https://github.com/octo/backlog/issues/11012</a></p>')
# "Fixes #67112 conflict", where 67112 is a pull request.
CLOSES_A_PULL_REQUEST = ('<p dir="auto"><span class="issue-keyword tooltipped tooltipped-se" aria-label="This pull '
                         'request closes pull request #67112.">Fixes</span> <a class="issue-link js-issue-link" '
                         'data-url="https://github.com/octo/tool/issues/67112" data-hovercard-type="pull_request" '
                         'data-hovercard-url="/octo/tool/pull/67112/hovercard" '
                         'href="https://github.com/octo/tool/pull/67112">#67112</a> conflict</p>')
# "Fixes: <address of a comment>", in a pull request to another branch than the default
# one: the word is marked, without the label that says it closes.
OTHER_BRANCH = ('<p dir="auto"><span class="issue-keyword">Fixes</span>: <a class="issue-link js-issue-link" '
                'data-url="https://github.com/octo/tool/issues/590584" data-hovercard-type="pull_request" '
                'data-hovercard-url="/octo/tool/pull/590584/hovercard?comment_id=7280888188&amp;'
                'comment_type=issue_comment" href="https://github.com/octo/tool/pull/590584#issuecomment-7280888188">'
                '#590584 (comment)</a></p>')
# A body with a comment, a code block and task lists, as the Markdown endpoint renders it.
# The comment is gone, and what the code block holds is neither a link nor a box. TICKED
# and OPEN are the start of a task-list line, exactly as GitHub writes it.
TICKED = ('<li class="task-list-item"><input type="checkbox" id="" disabled="" class="task-list-item-checkbox" '
          'aria-label="Completed task" checked=""> ')
OPEN = ('<li class="task-list-item"><input type="checkbox" id="" disabled="" class="task-list-item-checkbox" '
        'aria-label="Incomplete task"> ')
LINK = '<a href="https://example.com" rel="nofollow">link</a>'
TASKS = f"""<p dir="auto">It says why, with <code class="notranslate">code</code> and <strong>bold</strong>.</p>

<pre class="notranslate"><code class="notranslate">Closes #25
- [x] In a code block.
</code></pre>
<h2 dir="auto">Definition of done</h2>
<ul class="contains-task-list">
{TICKED}The tests pass, and what handles a credential has tests of what it must refuse.</li>
{OPEN}The documentation is updated, or nothing it describes changed.</li>
</ul>
<ul class="contains-task-list">
{TICKED}A decision record is written, or no decision was made.</li>
</ul>
<ol class="contains-task-list">
{TICKED}Numbered, with <code class="notranslate">code</code> and a {LINK}.
<ul class="contains-task-list">
{OPEN}nested box</li>
</ul>
</li>
</ol>
<ul dir="auto">
<li>plain item</li>
<li>[x]no space</li>
</ul>
"""


class ReadTest(unittest.TestCase):
    def refused(self, html: str, web: str = WEB) -> str:
        with self.assertRaises(GateError) as caught:
            read(html, web)
        return str(caught.exception)

    def test_nothing_shows_nothing(self):
        self.assertEqual(read("", WEB), Rendering())
        self.assertEqual(read("<p>Only words.</p>", WEB), Rendering())

    def test_a_closing_word_and_its_issue(self):
        shown = read(CLOSES, WEB)
        self.assertEqual(shown.closing, (("octo/tool", 8),))
        self.assertEqual(shown.links, frozenset({("octo/tool", 8)}))

    def test_the_link_names_the_repository_of_a_closed_issue(self):
        self.assertEqual(read(CLOSES_ELSEWHERE, WEB).closing, (("octo/other", 11),))

    def test_links_without_a_closing_word(self):
        shown = read(REFS, WEB)
        self.assertEqual(shown.closing, ())
        self.assertEqual(shown.links, frozenset({("octo/tool", 22), ("octo/other", 68)}))

    def test_every_form_github_closes_for(self):
        for html, closed in ((GH_FORM, ("octo/tool", 25957)), (MARKDOWN_LINK, ("octo/proposals", 9428)),
                             (BARE_ADDRESS, ("octo/backlog", 11012)), (CLOSES_A_PULL_REQUEST, ("octo/tool", 67112)),
                             (OTHER_BRANCH, ("octo/tool", 590584))):
            self.assertEqual(read(html, WEB).closing, (closed,), html[:60])
        self.assertEqual(read(MARKDOWN_LINK, WEB).links,
                         frozenset({("octo/proposals", 9428), ("octo/proposals", 6337)}))

    def test_closing_words_are_kept_in_order(self):
        shown = read(CLOSES + REFS + CLOSES_ELSEWHERE + CLOSES, WEB)
        self.assertEqual(shown.closing, (("octo/tool", 8), ("octo/other", 11), ("octo/tool", 8)))

    def test_names_are_compared_without_their_case(self):
        html = CLOSES.replace("octo/tool", "Octo/Tool")
        self.assertEqual(read(html, WEB).closing, (("octo/tool", 8),))
        self.assertEqual(read(html, "https://GitHub.com").closing, (("octo/tool", 8),))

    def test_task_lists(self):
        shown = read(TASKS, WEB)
        self.assertEqual(shown.tasks, {
            "The tests pass, and what handles a credential has tests of what it must refuse.": True,
            "The documentation is updated, or nothing it describes changed.": False,
            "A decision record is written, or no decision was made.": True,
            "Numbered, with code and a link.": True,
            "nested box": False,
        })
        self.assertEqual((shown.links, shown.closing), (frozenset(), ()))

    def test_a_line_that_is_there_twice_is_ticked_only_when_every_copy_is(self):
        item = ('<li class="task-list-item"><input type="checkbox" class="task-list-item-checkbox"{}> '
                "The tests  pass.</li>")
        ticked, open_box = item.format(' checked=""'), item.format("")
        self.assertEqual(read(f"<ul>{ticked}{ticked}</ul>", WEB).tasks, {"The tests pass.": True})
        self.assertEqual(read(f"<ul>{ticked}{open_box}</ul>", WEB).tasks, {"The tests pass.": False})
        self.assertEqual(read(f"<ul>{open_box}{ticked}</ul>", WEB).tasks, {"The tests pass.": False})

    def test_a_task_item_needs_its_checkbox(self):
        # Made up: an item of the class without a box, and a box outside an item.
        html = ('<ul><li class="task-list-item">No box here.</li></ul>'
                '<p><input type="checkbox" class="task-list-item-checkbox" checked=""> Not in a list.</p>')
        self.assertEqual(read(html, WEB).tasks, {"No box here.": False})

    def test_only_issues_of_this_github_are_links(self):
        for address in ("https://example.com/octo/tool/issues/8", "http://github.com/octo/tool/issues/8",
                        "https://github.com/octo/tool/issues/8/extra", "https://github.com/octo/tool/issues/",
                        "https://github.com/octo/tool/issues/eight", "https://github.com/octo/tool/issues/0",
                        "https://github.com/octo/tool/milestone/8", "https://github.com/octo/issues/8",
                        "https://github.com/octo/../issues/8", "https://github.com/octo/tool/issues/" + "1" * 11,
                        "/octo/tool/issues/8", "#8", "", "https://[octo/tool/issues/8"):
            self.assertEqual(read(f'<p><a href="{address}">x</a></p>', WEB).links, frozenset(), address)
        for address in ("https://github.com/octo/tool/issues/8", "https://github.com/octo/tool/pull/8",
                        "https://github.com/octo/tool/issues/8#issuecomment-1", "https://github.com/octo/tool/pull/8?x=1",
                        "https://GITHUB.com/Octo/Tool/issues/008"):
            self.assertEqual(read(f'<p><a href="{address}">x</a></p>', WEB).links, frozenset({("octo/tool", 8)}))
        other = "https://github.example.com"
        self.assertEqual(read(CLOSES.replace(WEB, other), other).closing, (("octo/tool", 8),))
        self.assertIn("names no issue", self.refused(CLOSES, other))

    def test_a_closing_word_the_reader_cannot_follow_stops_the_gate(self):
        word = '<span class="issue-keyword">Fixes</span>'
        link = '<a href="https://github.com/octo/tool/issues/8">#8</a>'
        # Made up: shapes GitHub was not seen to produce. The reader must not guess.
        for html in (f"<p>{word} the thing {link}</p>", f"<p>{word}<br>{link}</p>", f"<p>{word}</p><p>{link}</p>",
                     f"<p>{word}</p>", f"<p>{word} {word} {link}</p>", f"<ul><li>{word}</li><li>{link}</li></ul>"):
            self.assertIn("without a link right after it", self.refused(html), html)
        self.assertIn("names no issue", self.refused(f'<p>{word} <a href="https://example.com/x">x</a></p>'))
        for html in (f"<p>{word} {link}</p>", f"<p>{word}: {link}</p>", f"<p>{word}:\n  {link}</p>",
                     f"<p>{word} <strong>{link}</strong></p>", f"<p><em>{word} {link}</em></p>"):
            self.assertEqual(read(html, WEB).closing, (("octo/tool", 8),), html)

    def test_the_address_of_github_must_be_https(self):
        for web in ("http://github.com", "github.com", "", "://"):
            self.assertIn("not an https address", self.refused(CLOSES, web))


if __name__ == "__main__":
    unittest.main()
