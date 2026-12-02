"""The shared files gate: every Clouddecks repository carries the same files.

Some files must say the same thing in every repository: the license, the code of conduct,
the owners, and the forms that open an issue or a pull request. The home repository holds
the originals. This gate compares the repository under check with the home repository at
the commit whose gates are running. A repository that pins a version of the gates is
therefore held to the files of that version, and moving the pin and copying the files
happen in one pull request.

- A listed file is there, is a regular file, and has the same bytes.
- A listed folder holds the same files: none missing, none changed, none added.

In the home repository the two sides are the same commit, so there the gate only says
that every listed file exists.
"""
from __future__ import annotations

import os

from gatelib import Event, GateError, Repo, Report, count

TITLE = "Shared files"
FIX = ("Copy the listed files from the home repository, SrZafkiell/clouddecks, at the version whose gates "
       "this repository runs. A shared file is changed there first.")
# A name that ends in a slash is a folder: everything in it is shared.
SHARED = (
    ".github/CODEOWNERS",
    ".github/ISSUE_TEMPLATE/",
    ".github/PULL_REQUEST_TEMPLATE.md",
    "CODE_OF_CONDUCT.md",
    "LICENSE",
)
# The gates run from a copy of the home repository: this file's folder is in its root.
HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _listed(path: str, shared: tuple[str, ...]) -> bool:
    return any(path.startswith(item) if item.endswith("/") else path == item for item in shared)


def originals(home: str = HOME, shared: tuple[str, ...] = SHARED) -> dict[str, bytes]:
    """The shared files of the home repository, by path.

    A checkout is read through git: its files on disk may have the line endings of the
    computer. The copy a workflow run loads has no git folder and is read as it is.
    """
    if os.path.exists(os.path.join(home, ".git")):
        source = Repo(home)
        return {entry.path: source.blob(entry) for entry in source.files() if _listed(entry.path, shared)}
    found: dict[str, bytes] = {}
    for item in shared:
        start = os.path.join(home, *item.rstrip("/").split("/"))
        if item.endswith("/"):
            paths = [os.path.join(folder, name) for folder, _, names in os.walk(start) for name in names]
        else:
            paths = [start] if os.path.isfile(start) else []
        for path in paths:
            try:
                with open(path, "rb") as handle:
                    found[os.path.relpath(path, home).replace(os.sep, "/")] = handle.read()
            except OSError as error:
                raise GateError(f"a shared file of the home repository cannot be read: {error}") from error
    return found


def check(repo: Repo, event: Event, home: str = HOME, shared: tuple[str, ...] = SHARED) -> tuple[Report, str]:
    report = Report(TITLE, FIX)
    wanted = originals(home, shared)
    for item in shared:
        if not any(path == item or (item.endswith("/") and path.startswith(item)) for path in wanted):
            report.add("the home repository does not hold this shared file or folder", where=item)
    mine = {entry.path: entry for entry in repo.tracked() if _listed(entry.path, shared)}
    for path, data in sorted(wanted.items()):
        entry = mine.get(path)
        if entry is None:
            report.add("is missing: every repository carries this file", where=path)
        elif not entry.is_file:
            report.add("is not a regular file", path=path)
        elif repo.blob(entry) != data:
            report.add("differs from the home repository's copy", path=path)
    for path in sorted(set(mine) - set(wanted)):
        report.add("is not in the home repository: a shared folder holds the same files everywhere", path=path)
    return report, f"{count(len(wanted), 'shared file')} compared with the home repository: no difference."
