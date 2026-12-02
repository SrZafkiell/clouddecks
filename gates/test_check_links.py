"""Tests for the links gate."""
import unittest

from check_links import anchors, check, layers, links, slug
from testlib import GateTest

FENCE = "`" * 3
TICK = "`"


def text_of(*lines):
    return "\n".join(lines)


class SlugTest(unittest.TestCase):
    def test_headings_as_github_names_them(self):
        cases = {
            "Two more runs of variant d": "two-more-runs-of-variant-d",
            "The fallback, tried once": "the-fallback-tried-once",
            "Other findings for the tunnel engine (M04-03)": "other-findings-for-the-tunnel-engine-m04-03",
            TICK + "self-repository" + TICK: "self-repository",
            "Signing your commits": "signing-your-commits",
            "What's new in v1.2?": "whats-new-in-v12",
            "A [link](https://example.com) inside": "a-link-inside",
            "snake_case stays, _emphasis_ goes": "snake_case-stays-emphasis-goes",
            "Trailing spaces   ": "trailing-spaces",
            "P0 - Foundation": "p0---foundation",
        }
        for heading, expected in cases.items():
            self.assertEqual(slug(heading), expected, heading)


class LayersTest(unittest.TestCase):
    def test_both_readings_keep_the_length_and_the_lines(self):
        text = text_of("# Title", FENCE, "code [x](y.md)", FENCE, "a " + TICK + "span" + TICK + " <!-- c -->", "end")
        plain, prose = layers(text)
        for reading in (plain, prose):
            self.assertEqual(len(reading), len(text))
            self.assertEqual(reading.count("\n"), text.count("\n"))
        self.assertIn(TICK + "span" + TICK, plain)  # a heading may hold a code span
        self.assertNotIn("span", prose)
        self.assertNotIn("code", plain)


class AnchorsTest(unittest.TestCase):
    def test_every_kind_of_heading(self):
        text = text_of(
            "# Title", "", "## Setup ##", "", "Underlined", "==========", "", "Second level", "---", "",
            "## Setup", "## Setup", "", '<a name="Custom"></a>', '<h3 id="by-id">x</h3>', "",
            "### The " + TICK + "gates.toml" + TICK + " file", "",
            FENCE, "# not a heading", FENCE, "", "<!--", "## hidden", "-->", "",
            "A paragraph", "that goes on", "---",
        )
        self.assertEqual(anchors(text), {"title", "setup", "setup-1", "setup-2", "underlined", "second-level",
                                         "custom", "by-id", "the-gatestoml-file"})

    def test_a_comment_mark_inside_code_hides_nothing(self):
        text = text_of("Write " + TICK + "<!--" + TICK + " to start a comment.", "", "## Still a heading", "",
                       "And [a link](gone.md).")
        self.assertEqual(anchors(text), {"still-a-heading"})
        self.assertEqual(links(text), [(5, "gone.md")])


class LinksTest(unittest.TestCase):
    def test_what_counts_as_a_link(self):
        text = text_of(
            "See [the plan](docs/PLAN.md) and [a part](docs/PLAN.md#goal \"Title\").",
            "![shot](img/a.png) and <https://example.com> and [empty]().",
            "[ref]: ../other.md",
            '<a href="x.md">x</a> <img src="y.png">',
            "Inline " + TICK + "[not](a-link.md)" + TICK + " code and [angle](<docs/with space.md>).",
            FENCE + "sh",
            "[also not](in-a-fence.md)",
            FENCE,
            "<!-- [nor](in-a-comment.md) -->",
            "[brackets \\] inside](z.md)",
        )
        self.assertEqual(links(text), [
            (1, "docs/PLAN.md"), (1, "docs/PLAN.md#goal"), (2, "img/a.png"), (2, ""), (3, "../other.md"),
            (4, "x.md"), (4, "y.png"), (5, "docs/with space.md"), (10, "z.md"),
        ])

    def test_links_that_are_easy_to_miss(self):
        text = text_of(
            "A [link whose text",
            "runs on](wrapped.md) and [![shot](img/a.png)](outer.md).",
            "[a [b] c](nested.md) [x](titled.md (a title)) [y](with_(parens).md)",
            FENCE + "inline, not a fence" + FENCE + " then [after](after.md)",
        )
        self.assertEqual(links(text), [
            (2, "wrapped.md"), (2, "img/a.png"), (2, "outer.md"), (3, "nested.md"), (3, "titled.md"),
            (3, "with_(parens).md"), (4, "after.md"),
        ])

    def test_what_only_looks_like_a_link(self):
        text = text_of(
            "A note.[^1] And code: fns[i](x) or " + TICK + "m[k](v)" + TICK + ".",
            "",
            "[^1]: Some note.",
            "",
            "- a list item",
            "",
            "    " + FENCE + "go",
            "    fns[i](x)",
            "    [in a fence](a.md)",
            "    " + FENCE,
            "",
            "Text.",
            "",
            "    [in an indented block](b.md)",
            "",
            "A [paragraph",
            "",
            "break](c.md) ends the text of a link.",
        )
        self.assertEqual(links(text), [])


class LinksGateTest(GateTest):
    def setUp(self):
        super().setUp()
        self.repo.add("README.md", "# Project\n\n## How to run\n\nText.\n")
        self.repo.add("docs/PLAN.md", "# Plan\n\n## Goal\n\nText.\n")
        self.repo.add("docs/adr/0001-first.md", "# First\n")
        self.repo.add("img/a.png", "not really\n")

    def test_links_that_lead_somewhere(self):
        self.repo.add("docs/..notes.md", "# Notes\n")
        self.repo.add("docs/index.md", text_of(
            "[plan](PLAN.md) [goal](PLAN.md#goal) [GOAL](PLAN.md#Goal) [up](../README.md#how-to-run)",
            "[folder](adr) [folder too](adr/) [root](/README.md) [root folder](/docs) [top](..)",
            "[self](#index) ![image](../img/a.png) [code](../img/a.png#L3) [dots](..notes.md)",
            "[encoded](PLAN%2Emd) [query](PLAN.md?plain=1#goal)",
            "[out](https://example.com/x.md#nothing) [mail](mailto:a@example.com) [other](//example.com/y)",
            "",
            "# Index",
        ) + "\n")
        report, passed = check(self.repo, None)
        self.assertTrue(report.ok, report.lines())
        self.assertIn("15 links in 5 Markdown files", passed)

    def test_links_that_lead_nowhere(self):
        self.repo.add("docs/index.md", text_of(
            "[gone](missing.md)",
            "[wrong case](plan.md)",
            "[no heading](PLAN.md#nothing)",
            "[outside](../../elsewhere.md)",
            "[self](#nowhere)",
            "[empty]()",
            "[ref]: adr/0002-second.md",
            "[![shot](img/gone.png)](gone-too.md)",
        ) + "\n")
        lines = self.problems(check)
        self.assertEqual(lines, [
            "docs/index.md:1: the link names no tracked file or folder: missing.md",
            "docs/index.md:2: the link names no tracked file or folder: plan.md",
            "docs/index.md:3: no heading of docs/PLAN.md has the fragment: #nothing",
            "docs/index.md:4: the link leaves the repository: ../../elsewhere.md",
            "docs/index.md:5: no heading of docs/index.md has the fragment: #nowhere",
            "docs/index.md:6: the link is empty",
            "docs/index.md:7: the link names no tracked file or folder: adr/0002-second.md",
            "docs/index.md:8: the link names no tracked file or folder: img/gone.png",
            "docs/index.md:8: the link names no tracked file or folder: gone-too.md",
        ])

    def test_only_markdown_that_git_holds_as_text_is_read(self):
        self.repo.add("notes.txt", "[gone](missing.md)\n")
        self.repo.add(".gitattributes", "docs/frozen.md binary\n")
        self.repo.add("docs/frozen.md", "[gone](missing.md)\n")
        self.assertEqual(self.problems(check), [])
        self.repo.add(".gitattributes", "# nothing declared\n")
        self.assertEqual(len(self.problems(check)), 1)


if __name__ == "__main__":
    unittest.main()
