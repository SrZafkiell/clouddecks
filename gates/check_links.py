"""The links gate: a link inside a repository leads somewhere.

For every tracked Markdown file it reads the inline links and images (also one inside the
text of another, and one whose text runs over several lines), the reference definitions
and the href and src of HTML tags. Code is not read: fenced blocks, blocks indented by
four spaces outside a list, and code spans. Comments are not read either.

A link with a scheme (https:, mailto: and so on) leaves the repository and is not
followed: a gate that depends on other sites fails for reasons no pull request can fix.
Every other link must name a tracked file or folder, and its #fragment, when the target
is Markdown, must be a heading of that file, as GitHub names it.
"""
from __future__ import annotations

import posixpath
import re
import urllib.parse

from gatelib import Event, Repo, Report, count, looks_binary

TITLE = "Links"
FIX = "Correct the links listed above, or the file and heading names they point to."

FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|[0-9]{1,9}[.)])[ \t]")
BLANK_LINE = re.compile(r"\n[ \t]*\n")
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
# The text of a link: no blank line, and one level of brackets inside, as an image has.
_PLAIN = r"[^\[\]\\\n]|\\.|\n(?![ \t]*\n)"
_TEXT = rf"(?:{_PLAIN}|\[(?:{_PLAIN})*\])*"
_TARGET = r"(<[^<>\n]*>|[^\s()<>]*(?:\([^\s()]*\)[^\s()<>]*)*)"
_TITLE = r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^()]*\)))?"
# Not right after a letter or a digit: that is an index and a call in code, not a link.
INLINE = re.compile(rf"(?<![A-Za-z0-9])\[({_TEXT})\]\(\s*{_TARGET}{_TITLE}\s*\)")
DEFINITION = re.compile(r"^[ \t]{0,3}\[(?!\^)[^\]\n]+\]:[ \t]*(<[^<>\n]*>|\S+)", re.MULTILINE)
TAG = re.compile(r"<(?:a|img)\b[^>]*?\b(?:href|src)\s*=\s*[\"']([^\"'\n]*)[\"']", re.IGNORECASE)
ANCHOR = re.compile(r"<[a-z][^>]*?\b(?:id|name)\s*=\s*[\"']([^\"'\n]+)[\"']", re.IGNORECASE)
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
UNDERLINE = re.compile(r" {0,3}(=+|-+)[ \t]*")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _spaces(text: str) -> str:
    """The text with everything but its line breaks turned into spaces."""
    return re.sub(r"[^\n]", " ", text)


def _without_blocks(text: str) -> str:
    """The text with fenced and indented code blanked; lengths and lines are kept."""
    out, fence, in_list, after_blank, in_code = [], "", False, True, False
    for line in text.split("\n"):
        opened = FENCE.match(line)
        if fence:
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence) \
                    and not opened.group(2).strip():
                fence = ""
            out.append(" " * len(line))
            after_blank = False
            continue
        if opened and not (opened.group(1)[0] == "`" and "`" in opened.group(2)):
            fence, in_code, after_blank = opened.group(1), False, False
            out.append(" " * len(line))
            continue
        if not line.strip():
            out.append(line)
            after_blank = True
            continue
        indented = line.startswith(("    ", "\t"))
        if indented and not in_list and (after_blank or in_code):
            in_code, after_blank = True, False
            out.append(" " * len(line))
            continue
        in_code, after_blank = False, False
        if LIST_ITEM.match(line):
            in_list = True
        elif not indented:
            in_list = False
        out.append(line)
    return "\n".join(out)


def _code_spans(text: str) -> list[tuple[int, int]]:
    """Where the code spans are: a run of backticks up to the next run of the same length
    in the same paragraph."""
    spans, i, size = [], 0, len(text)
    while i < size:
        if text[i] != "`":
            i += 1
            continue
        j = i
        while j < size and text[j] == "`":
            j += 1
        ticks, k, close = j - i, j, -1
        while k < size:
            k = text.find("`", k)
            if k < 0:
                break
            end = k
            while end < size and text[end] == "`":
                end += 1
            if end - k == ticks:
                close = k
                break
            k = end
        if close >= 0 and not BLANK_LINE.search(text, j, close):
            spans.append((i, close + ticks))
            i = close + ticks
        else:
            i = j
    return spans


def layers(text: str) -> tuple[str, str]:
    """Two readings of a Markdown text, each as long as the text and with its line breaks.

    The first has code blocks and comments blanked, for the headings. The second has code
    spans blanked as well, for the links. A comment mark inside code is code.
    """
    plain = _without_blocks(text)
    prose = plain
    for start, end in _code_spans(plain):
        prose = prose[:start] + _spaces(prose[start:end]) + prose[end:]
    for comment in COMMENT.finditer(prose):
        start, end = comment.span()
        plain = plain[:start] + _spaces(plain[start:end]) + plain[end:]
        prose = prose[:start] + _spaces(prose[start:end]) + prose[end:]
    return plain, prose


def slug(heading: str) -> str:
    """The fragment GitHub gives a heading: its text in lower case, joined by hyphens."""
    text = re.sub(r"!?\[((?:[^\]\\]|\\.)*)\]\([^)]*\)", r"\1", heading)  # a link counts as its text
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])", "", text)  # emphasis, not snake_case
    text = text.strip().lower()
    return re.sub(r"[^a-z0-9 _-]", "", text).replace(" ", "-")


def anchors(text: str) -> set[str]:
    """Every fragment a Markdown text answers to."""
    found: set[str] = set()
    seen: dict[str, int] = {}
    lines = layers(text)[0].split("\n")
    for number, line in enumerate(lines):
        title = None
        heading = HEADING.match(line)
        if heading:
            title = heading.group(1)
        elif number + 1 < len(lines) and line.strip() and UNDERLINE.fullmatch(lines[number + 1]) \
                and (number == 0 or not lines[number - 1].strip()):
            title = line.strip()  # a heading underlined with = or -
        if title is not None:
            base = slug(title)
            repeats = seen.get(base, 0)
            seen[base] = repeats + 1
            found.add(base if repeats == 0 else f"{base}-{repeats}")
        found.update(name.lower() for name in ANCHOR.findall(line))
    return found


def _inline(prose: str, offset: int, found: list[tuple[int, str]]) -> None:
    for match in INLINE.finditer(prose):
        found.append((offset + match.start(2), match.group(2)))
        _inline(match.group(1), offset + match.start(1), found)  # an image inside the text


def links(text: str) -> list[tuple[int, str]]:
    """The link targets of a Markdown text, each with its line number, in reading order."""
    prose = layers(text)[1]
    found: list[tuple[int, str]] = []
    _inline(prose, 0, found)
    found.extend((match.start(1), match.group(1)) for match in DEFINITION.finditer(prose))
    found.extend((match.start(1), match.group(1)) for match in TAG.finditer(prose))
    return [(text.count("\n", 0, position) + 1, target.strip("<>").strip()) for position, target in sorted(found)]


def check(repo: Repo, event: Event) -> tuple[Report, str]:
    report = Report(TITLE, FIX)
    tracked = {entry.path for entry in repo.tracked()}
    folders = {""}
    for path in tracked:
        parts = path.split("/")
        folders.update("/".join(parts[:i]) for i in range(1, len(parts)))
    documents = {entry.path: data.decode("utf-8", "replace") for entry, data in repo.text_files()
                 if entry.path.lower().endswith(".md") and not looks_binary(data)}
    known: dict[str, set[str]] = {}
    total = 0
    for path, text in sorted(documents.items()):
        for line, target in links(text):
            if SCHEME.match(target) or target.startswith("//"):
                continue
            total += 1
            if not target:
                report.add("the link is empty", path=path, line=line)
                continue
            where, _, fragment = target.partition("#")
            where = urllib.parse.unquote(where.partition("?")[0])
            if not where:
                resolved = path
            elif where.startswith("/"):
                resolved = posixpath.normpath(where.lstrip("/"))
            else:
                resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), where))
            if resolved == ".":
                resolved = ""
            if resolved == ".." or resolved.startswith("../"):
                report.add("the link leaves the repository", target, path=path, line=line)
                continue
            if resolved not in tracked and resolved not in folders:
                report.add("the link names no tracked file or folder", target, path=path, line=line)
                continue
            if fragment and resolved in documents:
                if resolved not in known:
                    known[resolved] = anchors(documents[resolved])
                if urllib.parse.unquote(fragment).lower() not in known[resolved]:
                    report.add(f"no heading of {resolved} has the fragment", "#" + fragment, path=path, line=line)
    return report, f"{count(total, 'link')} in {count(len(documents), 'Markdown file')} lead somewhere."
