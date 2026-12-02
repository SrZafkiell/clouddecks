"""The file hygiene gate: what commit hooks usually check, and what a Windows clone needs.

Hooks run only where someone installed them; this gate runs for everyone. It reads git's
own copy of every file, so a checkout's line-ending conversion cannot hide anything.

For every tracked path:

- it is valid on Windows, where the repositories are developed: no reserved name, no
  forbidden character, no name ending in a dot or a space, at most 200 characters;
- no other path, and no folder on the way to it, differs from it only in letter case;
- it is not a symbolic link or a submodule;
- it is not larger than the limit;
- if it is marked executable, it starts with a #! line;
- if .gitattributes declares it binary, it is binary: it starts the way a file of its
  kind starts, and it is not mostly text. The other gates read a binary file less
  closely, so text must not hide behind the word.

For every file that .gitattributes does not declare binary: it is not binary, it uses LF
line endings, it ends with exactly one newline, no line ends in white space, it has no
other control characters and no merge conflict markers, and a YAML file has no tabs.

For a pull request, the size limit and the path rules also hold for every file version
and every new path its commits add, even one that a later commit removes again: with a
merge commit, each of those commits stays in the history.

Settings, in .github/gates.toml:

    [hygiene]
    large-file-kib = 500          # the size limit, in KiB
    large-files = ["a/big.bin"]   # paths allowed above the limit
    symbolic-links = ["a/link"]   # symbolic links allowed
"""
from __future__ import annotations

import re

from gatelib import Event, Repo, Report, count, looks_binary, shown

TITLE = "File hygiene"
FIX = ("Fix the files listed above. A finding in a commit means the commit must be rewritten (git "
       "rebase): it would stay in the history. See docs/ci/README.md in the clouddecks repository.")
SETTINGS = {"large-file-kib": int, "large-files": list, "symbolic-links": list}
DEFAULT_LIMIT_KIB = 500
PATH_LIMIT = 200
PER_FILE = 3
TEXT_SHARE = 0.9

RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9]|conin\$|conout\$) *(\..*)?$", re.IGNORECASE)
FORBIDDEN = set('<>:"|?*\\')
CONTROL = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Written without the markers themselves, so this file passes its own gate.
CONFLICT = re.compile(rb"^(?:<{7}|>{7}) ", re.MULTILINE)
PRINTABLE = bytes(range(0x20, 0x7F)) + b"\t\n\r"
# How a file of each kind starts. A kind that is not listed is held to the text share only.
SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".webp": (b"RIFF",),
    ".ico": (b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"),
    ".icns": (b"icns",),
    ".woff": (b"wOFF",),
    ".woff2": (b"wOF2",),
    ".ttf": (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf"),
    ".exe": (b"MZ",),
    ".dll": (b"MZ",),
    ".msi": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    ".zip": (b"PK\x03\x04", b"PK\x05\x06"),
    ".gz": (b"\x1f\x8b",),
    ".pdf": (b"%PDF-",),
    ".car": (b"BOMStore",),
}


def path_problems(path: str) -> list[str]:
    """Why a path cannot be checked out on Windows; an empty list when it can."""
    problems = []
    for part in path.split("/"):
        name = shown(part, 80)
        if any(c in FORBIDDEN or ord(c) < 32 for c in part):
            problems.append(f"the name '{name}' has a character Windows does not allow")
        elif part != part.rstrip(" ."):
            problems.append(f"the name '{name}' ends with a space or a dot, which Windows drops")
        elif RESERVED.match(part):
            problems.append(f"the name '{name}' is reserved on Windows")
    if len(path) > PATH_LIMIT:
        problems.append(f"the path has {len(path)} characters, more than {PATH_LIMIT}")
    return problems


def case_collisions(paths: list[str]) -> list[list[str]]:
    """Groups of paths, or of their folders, that differ only in letter case."""
    spellings: dict[str, set[str]] = {}
    for path in paths:
        parts = path.split("/")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            spellings.setdefault(prefix.lower(), set()).add(prefix)
    return [sorted(found) for _, found in sorted(spellings.items()) if len(found) > 1]


def binary_problem(path: str, data: bytes) -> str | None:
    """Why a file that is declared binary does not look like one; None when it does."""
    if not data:
        return None
    dot = path.rfind(".")
    kind = path[dot:].lower() if dot > path.rfind("/") else ""
    starts = SIGNATURES.get(kind)
    if starts and not data.startswith(starts):
        return f"declared binary in .gitattributes, but it does not start like a {kind} file"
    sample = data[:65536]
    if len(sample.translate(None, PRINTABLE)) <= len(sample) * (1 - TEXT_SHARE):
        return "declared binary in .gitattributes, but its content is text"
    return None


def _numbered(lines: list[bytes], test) -> list[int]:
    return [number for number, line in enumerate(lines, 1) if test(line)]


def _add_lines(report: Report, path: str, numbers: list[int], problem: str) -> None:
    for number in numbers[:PER_FILE]:
        report.add(problem, path=path, line=number)
    if len(numbers) > PER_FILE:
        report.add(f"{problem}: {count(len(numbers) - PER_FILE, 'more line')}", path=path)


def content_problems(report: Report, path: str, data: bytes) -> None:
    """Adds what is wrong with the content of one text file."""
    if looks_binary(data):
        report.add("binary content that .gitattributes does not declare as binary", path=path)
        return
    lines = data.split(b"\n")
    _add_lines(report, path, _numbered(lines, lambda line: b"\r" in line),
               "carriage return: the repository copy uses LF line endings")
    if data and not data.endswith(b"\n"):
        report.add("no newline at the end of the file", path=path, line=len(lines))
    elif data.endswith(b"\n\n"):
        report.add("blank lines at the end of the file", path=path, line=len(lines) - 1)
    _add_lines(report, path, _numbered(lines, lambda line: line.rstrip(b"\r").endswith((b" ", b"\t"))),
               "white space at the end of the line")
    _add_lines(report, path, _numbered(lines, CONTROL.search), "a control character")
    for found in list(CONFLICT.finditer(data))[:PER_FILE]:
        report.add("a merge conflict marker", path=path, line=data.count(b"\n", 0, found.start()) + 1)
    if path.lower().endswith((".yml", ".yaml")):
        _add_lines(report, path, _numbered(lines, lambda line: b"\t" in line), "a tab in a YAML file")


def check(repo: Repo, event: Event) -> tuple[Report, str]:
    report = Report(TITLE, FIX)
    settings = repo.config("hygiene", SETTINGS)
    limit = settings.get("large-file-kib", DEFAULT_LIMIT_KIB) * 1024
    large_allowed = set(settings.get("large-files", []))
    links_allowed = set(settings.get("symbolic-links", []))

    def too_large(data: bytes) -> str:
        return f"{len(data) // 1024} KiB, more than the limit of {limit // 1024} KiB"

    tracked = repo.tracked()
    declared = repo.declared_binary()
    for entry in tracked:
        for problem in path_problems(entry.path):
            report.add(problem, path=entry.path)
        if entry.mode == "120000" and entry.path not in links_allowed:
            report.add("a symbolic link, which a Windows clone may not be able to create", path=entry.path)
        elif entry.mode == "160000":
            report.add("a submodule", path=entry.path)
        elif entry.is_file:
            data = repo.blob(entry)
            if len(data) > limit and entry.path not in large_allowed:
                report.add(too_large(data), path=entry.path)
            if entry.mode == "100755" and not data.startswith(b"#!"):
                report.add("marked executable, but it does not start with a #! line", path=entry.path)
            if entry.path in declared:
                problem = binary_problem(entry.path, data)
                if problem:
                    report.add(problem, path=entry.path)
    for group in case_collisions([entry.path for entry in tracked]):
        others = ", ".join(f"'{shown(path, 120)}'" for path in group[1:])
        report.add(f"paths that differ only in letter case: {others}", path=group[0])
    for unused in sorted((large_allowed | links_allowed) - {entry.path for entry in tracked}):
        report.add("listed in [hygiene] but not in the repository",
                   where=f".github/gates.toml: '{shown(unused, 120)}'")

    files = repo.text_files()
    for entry, data in files:
        content_problems(report, entry.path, data)

    checked = f"{count(len(tracked), 'path')} and {count(len(files), 'text file')}"
    if event is not None and event.pull_request is not None:
        added = [item for item in repo.pull_request_introduced(event) if not item.in_tree]
        for item in added:
            where = f"commit {item.commit[:12]}, {shown(item.path, 300)}"
            if item.new_path:
                for problem in path_problems(item.path):
                    report.add(problem, where=where)
            if item.new_content and item.mode != "120000" and item.path not in large_allowed:
                data = repo.content(item.oid)
                if len(data) > limit:
                    report.add(too_large(data), where=where)
        checked += f" and {count(len(added), 'earlier file version')}"
    return report, f"{checked} are clean."
