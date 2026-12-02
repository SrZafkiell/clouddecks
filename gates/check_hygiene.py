"""The file hygiene gate: what the commit hooks check, and what a Windows clone needs.

The hooks run only where they are installed; this gate runs for everyone. It reads git's
own copy of every file, so a checkout's line-ending conversion cannot hide anything.

For every tracked path: it is valid on Windows (the repositories are developed there), no
other path differs from it only in letter case, it is not a symbolic link or a submodule,
and it is not larger than the limit. A file that .gitattributes declares binary is binary:
the other gates do not read such a file, so text must not hide behind the word.

For every file that .gitattributes does not declare binary: it is not binary, it uses LF
line endings, it ends with exactly one newline, no line ends in white space, it has no
other control characters and no merge conflict markers, and a YAML file has no tabs.

Settings, in .github/gates.toml:

    [hygiene]
    large-file-kib = 500          # the size limit, in KiB
    large-files = ["a/big.bin"]   # paths allowed above the limit
    symbolic-links = ["a/link"]   # symbolic links allowed
"""
from __future__ import annotations

import re

from gatelib import Event, Repo, Report, count, looks_binary

TITLE = "File hygiene"
FIX = ("Fix the files listed above; `python -m pre_commit run --all-files` fixes most of them "
       "where the hooks are installed. See docs/ci/README.md in the clouddecks repository.")
SETTINGS = {"large-file-kib": int, "large-files": list, "symbolic-links": list}
DEFAULT_LIMIT_KIB = 500
PATH_LIMIT = 200
PER_FILE = 3

RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.IGNORECASE)
FORBIDDEN = set('<>:"|?*\\')
CONTROL = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Written without the markers themselves, so this file passes its own gate.
CONFLICT = re.compile(rb"^(?:<{7}|>{7}) ", re.MULTILINE)


def path_problems(path: str) -> list[str]:
    """Why a path cannot be checked out on Windows; an empty list when it can."""
    problems = []
    for part in path.split("/"):
        if any(c in FORBIDDEN or ord(c) < 32 for c in part):
            problems.append(f"the name {part!r} has a character Windows does not allow")
        elif part != part.rstrip(" ."):
            problems.append(f"the name {part!r} ends with a space or a dot, which Windows drops")
        elif RESERVED.match(part):
            problems.append(f"the name {part!r} is reserved on Windows")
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

    tracked = repo.tracked()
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
                report.add(f"{len(data) // 1024} KiB, more than the limit of {limit // 1024} KiB", path=entry.path)
            if entry.mode == "100755" and not data.startswith(b"#!"):
                report.add("marked executable, but it does not start with a #! line", path=entry.path)
    for group in case_collisions([entry.path for entry in tracked]):
        report.add("paths that differ only in letter case: " + ", ".join(repr(p) for p in group[1:]), path=group[0])
    for unused in sorted((large_allowed | links_allowed) - {entry.path for entry in tracked}):
        report.add("listed in [hygiene] but not in the repository", path=".github/gates.toml",
                   where=f".github/gates.toml: {unused!r}")

    declared = repo.declared_binary()
    for entry in repo.files():
        if entry.path in declared and repo.blob(entry) and not looks_binary(repo.blob(entry)):
            report.add("declared binary in .gitattributes, but its content is text", path=entry.path)
    files = repo.text_files()
    for entry, data in files:
        content_problems(report, entry.path, data)
    return report, f"{len(tracked)} paths and {len(files)} text files are clean."
