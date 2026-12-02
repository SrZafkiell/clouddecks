"""The links gate: a link inside a repository leads somewhere.

For every tracked Markdown file it reads the inline links and images, the reference
definitions and the href and src of HTML tags, outside code. A link with a scheme
(https:, mailto: and so on) leaves the repository and is not followed: a gate that
depends on other sites fails for reasons no pull request can fix. Every other link must
name a tracked file or folder, and its #fragment, when the target is Markdown, must be a
heading of that file, as GitHub names it.
"""
from __future__ import annotations

import posixpath
import re
import urllib.parse

from gatelib import Event, Repo, Report, looks_binary

TITLE = "Links"
FIX = "Correct the links listed above, or the file and heading names they point to."

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
CODE_SPAN = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)")
INLINE = re.compile(r"\[(?:[^\]\\]|\\.)*\]\(\s*(<[^>\n]*>|[^)\s]*)(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'))?\s*\)")
DEFINITION = re.compile(r"^ {0,3}\[[^\]\n]+\]:\s*(<[^>\n]*>|\S+)")
TAG = re.compile(r"<(?:a|img)\b[^>]*?\b(?:href|src)\s*=\s*[\"']([^\"'\n]*)[\"']", re.IGNORECASE)
ANCHOR = re.compile(r"<[a-z][^>]*?\b(?:id|name)\s*=\s*[\"']([^\"'\n]+)[\"']", re.IGNORECASE)
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def prose_lines(text: str) -> list[str]:
    """The lines of a Markdown text with comments and fenced code blanked, numbering kept."""
    text = COMMENT.sub(lambda found: "\n" * found.group(0).count("\n"), text)
    lines, fence = [], ""
    for line in text.split("\n"):
        opened = FENCE.match(line)
        if fence:
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence) \
                    and not line.strip().strip(fence[0]):
                fence = ""
            lines.append("")
        elif opened:
            fence = opened.group(1)
            lines.append("")
        else:
            lines.append(line)
    return lines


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
    lines = prose_lines(text)
    for number, line in enumerate(lines):
        title = None
        heading = HEADING.match(line)
        if heading:
            title = heading.group(1)
        elif number + 1 < len(lines) and line.strip() and re.fullmatch(r" {0,3}(=+|-+)[ \t]*", lines[number + 1]) \
                and (number == 0 or not lines[number - 1].strip()):
            title = line.strip()  # a heading underlined with = or -
        if title is not None:
            base = slug(title)
            count = seen.get(base, 0)
            seen[base] = count + 1
            found.add(base if count == 0 else f"{base}-{count}")
        found.update(name.lower() for name in ANCHOR.findall(line))
    return found


def links(text: str) -> list[tuple[int, str]]:
    """The link targets of a Markdown text, each with its line number."""
    found = []
    for number, raw in enumerate(prose_lines(text), 1):
        line = CODE_SPAN.sub(lambda span: " " * len(span.group(0)), raw)
        targets = INLINE.findall(line) + TAG.findall(line)
        definition = DEFINITION.match(line)
        if definition:
            targets.append(definition.group(1))
        found.extend((number, target.strip("<>").strip()) for target in targets)
    return found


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
    count = 0
    for path, text in sorted(documents.items()):
        for line, target in links(text):
            if SCHEME.match(target) or target.startswith("//"):
                continue
            count += 1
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
            if resolved.startswith(".."):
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
    return report, f"{count} links in {len(documents)} Markdown files lead somewhere."
