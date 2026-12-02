"""What GitHub shows of the body of a pull request: its own reading of the Markdown.

The form gate asks questions whose answers depend on how GitHub reads a body: which words
will close an issue at the merge, which issues the text links, which boxes of a task list
are ticked. A reader of its own would always be a step behind GitHub's, so the gate reads
GitHub's rendering instead: the HTML that the API returns next to the text (body_html).
There GitHub has already decided what is code, what is a comment and what is a link:

- a word that closes an issue is wrapped in a span of the class issue-keyword, and the
  link right after it names the issue or the pull request;
- a link to an issue or a pull request is an anchor whose address ends in /issues/N or
  /pull/N, whatever its text;
- a task-list line is a list item of the class task-list-item that holds a checkbox.

This markup is GitHub's own and is documented nowhere. The reader therefore never
guesses: a closing word whose link it cannot read stops the gate. The gate also holds
every line that names a step against what was read here, so markup that changed shows up
as findings on every pull request, not as a silent pass.
"""
from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser

from gateapi import REPOSITORY
from gatelib import GateError

# Elements that may stand between a closing word and its link: they only style it.
INLINE = {"strong", "em", "b", "i", "del", "s", "code", "span", "sup", "sub"}
LISTS = {"ul", "ol"}
Key = tuple[str, int]  # a repository as owner/name in lower case, and a number


@dataclass(frozen=True)
class Rendering:
    """What a rendered body shows."""

    links: frozenset[Key] = frozenset()  # every issue or pull request the text links
    closing: tuple[Key, ...] = ()  # those behind a word GitHub marks as closing, in order
    tasks: dict[str, bool] = field(default_factory=dict)  # each task-list line, and whether it is ticked


class _Reader(HTMLParser):
    def __init__(self, web: str):
        super().__init__(convert_charrefs=True)
        parts = urllib.parse.urlsplit(web)
        if parts.scheme != "https" or not parts.netloc:
            raise GateError("the address of the pull request is not an https address")
        self.scheme, self.host = parts.scheme, parts.netloc.lower()
        self.links: set[Key] = set()
        self.closing: list[Key] = []
        self.tasks: dict[str, bool] = {}
        self._in_keyword = 0  # how deep inside the span of a closing word
        self._wanted = False  # a closing word waits for its link
        # The open list items and lists, innermost last. A task-list item is a list of its
        # words and the state of its box; anything else is None, and takes no words.
        self._open: list[list | None] = []

    def issue(self, address: str) -> Key | None:
        """The issue or pull request an address of this GitHub names, or None."""
        try:
            parts = urllib.parse.urlsplit(address)
        except ValueError:
            return None
        if parts.scheme != self.scheme or parts.netloc.lower() != self.host:
            return None
        segments = parts.path.strip("/").split("/")
        if len(segments) != 4 or segments[2] not in ("issues", "pull"):
            return None
        name, number = f"{segments[0]}/{segments[1]}", segments[3]
        if not REPOSITORY.fullmatch(name) or not (number.isascii() and number.isdigit()) or len(number) > 10:
            return None
        return (name.lower(), int(number)) if int(number) > 0 else None

    def handle_starttag(self, tag: str, attrs: list) -> None:
        values = {key: value or "" for key, value in attrs}
        classes = values.get("class", "").split()
        if tag == "a":
            named = self.issue(values.get("href", ""))
            if named:
                self.links.add(named)
            if self._wanted:
                if named is None:
                    raise GateError("GitHub marks a closing word whose link names no issue: the gate cannot read it")
                self.closing.append(named)
                self._wanted = False
            return
        if tag == "span" and "issue-keyword" in classes:
            self._unanswered()
            self._in_keyword = 1
            return
        if self._in_keyword and tag == "span":
            self._in_keyword += 1
        if self._wanted and tag not in INLINE:
            self._unanswered()
        if tag == "li":
            self._open.append([[], False] if "task-list-item" in classes else None)
        elif tag in LISTS:
            self._open.append(None)
        elif tag == "input" and "task-list-item-checkbox" in classes and self._open and self._open[-1] is not None:
            self._open[-1][1] = "checked" in values

    def handle_endtag(self, tag: str) -> None:
        if tag == "span" and self._in_keyword:
            self._in_keyword -= 1
            if not self._in_keyword:
                self._wanted = True
        elif tag == "li" or tag in LISTS:
            if not self._open:
                return
            item = self._open.pop()
            if tag == "li" and item is not None:
                words = " ".join("".join(item[0]).split())
                if words:
                    self.tasks[words] = self.tasks.get(words, True) and item[1]

    def handle_data(self, data: str) -> None:
        if self._wanted and data.strip(" \t\r\n:"):
            self._unanswered()
        if self._open and self._open[-1] is not None:
            self._open[-1][0].append(data)

    def _unanswered(self) -> None:
        """A closing word that no link followed: markup this reader does not know."""
        if self._wanted:
            raise GateError("GitHub marks a closing word without a link right after it: the gate cannot read it")

    def close(self) -> None:
        super().close()
        self._unanswered()


def read(html: str, web: str) -> Rendering:
    """Reads the rendering of a body. web is the address of the GitHub that rendered it,
    such as https://github.com: only its own issues and pull requests count as links."""
    reader = _Reader(web)
    reader.feed(html)
    reader.close()
    return Rendering(frozenset(reader.links), tuple(reader.closing), dict(reader.tasks))
