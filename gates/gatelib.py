"""Shared code of the Clouddecks gates: the event, the repository and the report.

A gate reads three things and trusts none of them:

- the GitHub event, from the file GitHub writes for every run (GITHUB_EVENT_PATH), so no
  value from a pull request is ever expanded into a script;
- the repository, from git's index and object store rather than the working tree, so the
  checkout's line-ending conversion cannot hide anything and a path that the runner's
  file system cannot hold is still seen;
- the per-repository settings in .github/gates.toml.

A pull request is merged with a merge commit, so every one of its commits stays in the
history. A gate therefore reads two things for a pull request: the tree it would leave on
main, and every file version its commits add on the way there, even one that a later
commit of the same pull request removes again.

Everything a gate prints goes through shown(), which leaves printable ASCII and escapes
the rest, and the findings are listed between stop-commands markers, so no content can
issue a workflow command. A gate that cannot do its work stops with an error instead of
passing.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field

DEPENDABOT = "dependabot[bot]"
CONFIG_PATH = ".github/gates.toml"
SECTIONS = ("commits", "hygiene", "real-data")
ANNOTATION_LIMIT = 10
LISTING_LIMIT = 200
HEX = set("0123456789abcdef")


class GateError(Exception):
    """The gate could not do its work: a usage or environment problem, not a finding."""


def git(*args: str, cwd: str | None = None, stdin: bytes | None = None) -> bytes:
    """Runs git and returns its output; a failure is a GateError with git's own words."""
    done = subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True, check=False)
    if done.returncode != 0:
        words = done.stderr.decode("utf-8", "replace").strip() or f"exit code {done.returncode}"
        raise GateError(f"git {' '.join(args[:2])} failed: {words}")
    return done.stdout


def shown(value: str | bytes, limit: int = 160) -> str:
    """The value as printable ASCII: everything else is written as an escape."""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    text = value.encode("ascii", "backslashreplace").decode("ascii")
    text = "".join(c if 32 <= ord(c) < 127 else f"\\x{ord(c):02x}" for c in text)
    return text if len(text) <= limit else text[:limit] + "..."


def around(data: bytes, index: int, width: int = 120) -> bytes:
    """The part of data around index, so an excerpt shows what a finding is about."""
    start = max(0, index - width // 2)
    end = min(len(data), start + width)
    return (b"..." if start else b"") + data[start:end] + (b"..." if end < len(data) else b"")


def count(number: int, noun: str) -> str:
    """A number with its noun, in the singular or the plural: 1 line, 2 lines."""
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def as_bytes(text: str) -> bytes:
    """The bytes of a text from the event, whatever it holds (even a lone surrogate)."""
    return text.encode("utf-8", "surrogatepass")


# ---------------------------------------------------------------------------------------
# The event


@dataclass(frozen=True)
class Event:
    """What triggered the run. Empty when a gate is run by hand."""

    name: str = ""
    payload: dict = field(default_factory=dict)

    @property
    def pull_request(self) -> dict | None:
        if self.name.startswith("pull_request"):
            found = self.payload.get("pull_request")
            if isinstance(found, dict):
                return found
        return None

    def _pr(self, *keys: str) -> str:
        value = self.pull_request
        for key in keys:
            if not isinstance(value, dict):
                return ""
            value = value.get(key)
        return value if isinstance(value, str) else ""

    @property
    def title(self) -> str:
        return self._pr("title")

    @property
    def body(self) -> str:
        return self._pr("body")

    @property
    def author(self) -> str:
        return self._pr("user", "login")

    @property
    def base_sha(self) -> str:
        return self._pr("base", "sha")

    @property
    def head_sha(self) -> str:
        return self._pr("head", "sha")

    @property
    def branch(self) -> str:
        return self._pr("head", "ref")

    @property
    def number(self) -> int:
        """The number of the pull request; 0 when the event names none."""
        value = (self.pull_request or {}).get("number")
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0

    @property
    def repository(self) -> str:
        """The repository the pull request would be merged into, as owner/name."""
        return self._pr("base", "repo", "full_name")

    @property
    def by_dependabot(self) -> bool:
        """True for a pull request that Dependabot opened. GitHub sets the author."""
        return self.author == DEPENDABOT


def load_event(env: dict | None = None) -> Event:
    """The event of this run, from the file GitHub writes; empty outside GitHub Actions.

    In a GitHub Actions run an event that is missing, unreadable or a pull request without
    its data stops the gate: a gate must not pass because it was told nothing.
    """
    env = os.environ if env is None else env
    name, path = env.get("GITHUB_EVENT_NAME", ""), env.get("GITHUB_EVENT_PATH", "")
    if not name or not path:
        if env.get("GITHUB_ACTIONS") == "true":
            raise GateError("GitHub Actions gave the run no event")
        return Event()
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError) as error:
        raise GateError(f"the event file cannot be read: {error}") from error
    if not isinstance(payload, dict):
        raise GateError("the event file does not hold an object")
    event = Event(name, payload)
    if name.startswith("pull_request") and event.pull_request is None:
        raise GateError("the event is a pull request without its data")
    return event


# ---------------------------------------------------------------------------------------
# The repository


@dataclass(frozen=True)
class Tracked:
    """One entry of git's index."""

    path: str  # as git stores it; bytes that are not UTF-8 are kept as surrogates
    mode: str  # 100644 file, 100755 executable, 120000 symbolic link, 160000 submodule
    oid: str

    @property
    def is_file(self) -> bool:
        return self.mode in ("100644", "100755")


@dataclass(frozen=True)
class Commit:
    sha: str
    message: bytes
    parents: int
    author_email: str = ""
    committer_email: str = ""

    @property
    def subject(self) -> str:
        return self.message.split(b"\n", 1)[0].decode("utf-8", "replace")


@dataclass(frozen=True)
class Introduced:
    """A file version that a commit of a pull request adds to the history."""

    commit: str
    path: str
    mode: str
    oid: str
    new_path: bool  # the commit creates the path
    new_content: bool  # the history before the pull request does not hold this content
    in_tree: bool  # the tree the pull request leaves holds this path with this content


def _email(line: bytes) -> str:
    """The address of an author or committer line: what its last angle brackets hold."""
    start, end = line.rfind(b"<"), line.rfind(b">")
    return line[start + 1 : end].decode("utf-8", "replace") if 0 <= start < end else ""


def parse_commit(sha: str, raw: bytes) -> Commit:
    """A commit from its raw object. A NUL byte stops the gate: git's own commands would
    show the message only up to it, and a gate must read what a history holds."""
    if b"\0" in raw:
        raise GateError(f"commit {sha[:12]} holds a NUL byte")
    head, _, message = raw.partition(b"\n\n")
    parents, author, committer = 0, "", ""
    for line in head.split(b"\n"):
        if line.startswith(b"parent "):
            parents += 1
        elif line.startswith(b"author "):
            author = _email(line)
        elif line.startswith(b"committer "):
            committer = _email(line)
    return Commit(sha, message.rstrip(b"\n"), parents, author, committer)


class Repo:
    """The repository a gate checks, read through git and cached."""

    def __init__(self, path: str = "."):
        self.path = path
        self._tracked: list[Tracked] | None = None
        self._blobs: dict[str, bytes] = {}
        self._binary: dict[str, bool] = {}
        self._commits: dict[tuple[str, str], list[Commit]] = {}
        self._introduced: dict[tuple[str, str], list[Introduced]] = {}

    def git(self, *args: str, stdin: bytes | None = None) -> bytes:
        return git(*args, cwd=self.path, stdin=stdin)

    def forget(self) -> None:
        """Drops what was read, after the repository changed."""
        self._tracked, self._blobs, self._binary, self._commits, self._introduced = None, {}, {}, {}, {}

    # --- the tree --------------------------------------------------------------------

    def tracked(self) -> list[Tracked]:
        """Every entry of the index, in git's order."""
        if self._tracked is None:
            found = []
            for entry in self.git("ls-files", "-s", "-z").split(b"\0"):
                if not entry:
                    continue
                meta, _, path = entry.partition(b"\t")
                mode, oid, stage = meta.split()
                if stage != b"0":
                    raise GateError("the index holds an unfinished merge")
                found.append(Tracked(path.decode("utf-8", "surrogateescape"), mode.decode(), oid.decode()))
            self._tracked = found
        return self._tracked

    def files(self) -> list[Tracked]:
        """The regular files of the index: no symbolic links, no submodules."""
        return [entry for entry in self.tracked() if entry.is_file]

    def links(self) -> list[Tracked]:
        """The symbolic links of the index. The content of one is the path it points to."""
        return [entry for entry in self.tracked() if entry.mode == "120000"]

    def _objects(self, oids: list[str], kind: str) -> dict[str, bytes]:
        """The raw content of the objects, each of which must be of the kind."""
        if not oids:
            return {}
        out = self.git("cat-file", "--batch", stdin=("\n".join(oids) + "\n").encode())
        found, position = {}, 0
        for oid in oids:
            end = out.find(b"\n", position)
            header = out[position:end].split() if end >= 0 else []
            if len(header) != 3 or header[0].decode() != oid or header[1].decode() != kind:
                raise GateError(f"git does not hold the {kind} {oid[:12]}")
            size = int(header[2])
            found[oid] = out[end + 1 : end + 1 + size]
            position = end + 1 + size + 1
        return found

    def content(self, oid: str) -> bytes:
        """The content of a blob, exactly as git stores it."""
        if oid not in self._blobs:
            wanted = {entry.oid for entry in self.tracked() if entry.mode != "160000"} | {oid}
            self._blobs.update(self._objects(sorted(wanted - self._blobs.keys()), "blob"))
        return self._blobs[oid]

    def load(self, oids: list[str]) -> None:
        """Reads several blobs at once, ahead of content()."""
        self._blobs.update(self._objects(sorted(set(oids) - self._blobs.keys()), "blob"))

    def blob(self, entry: Tracked) -> bytes:
        """The content git stores for the entry, before any checkout conversion."""
        return self.content(entry.oid)

    def is_declared_binary(self, paths: list[str]) -> dict[str, bool]:
        """For each path, whether .gitattributes marks it as binary (binary, or -text).

        The attributes are those of the tree under check, also for a path that only an
        earlier commit of the pull request held.
        """
        unknown = sorted(set(paths) - self._binary.keys())
        if unknown:
            stdin = b"\0".join(path.encode("utf-8", "surrogateescape") for path in unknown) + b"\0"
            out = self.git("check-attr", "--cached", "-z", "--stdin", "binary", "text", stdin=stdin)
            for path in unknown:
                self._binary[path] = False
            parts = out.split(b"\0")
            for i in range(0, len(parts) - 2, 3):
                path, name, value = parts[i].decode("utf-8", "surrogateescape"), parts[i + 1], parts[i + 2]
                if (name == b"binary" and value == b"set") or (name == b"text" and value == b"unset"):
                    self._binary[path] = True
        return {path: self._binary[path] for path in paths}

    def declared_binary(self) -> set[str]:
        """The tracked paths that .gitattributes marks as binary."""
        marked = self.is_declared_binary([entry.path for entry in self.tracked()])
        return {path for path, binary in marked.items() if binary}

    def text_files(self) -> list[tuple[Tracked, bytes]]:
        """The regular files that are not declared binary, each with its content."""
        binary = self.declared_binary()
        return [(entry, self.blob(entry)) for entry in self.files() if entry.path not in binary]

    # --- the history of a pull request ------------------------------------------------

    @staticmethod
    def _range(base: str, head: str) -> str:
        for sha in (base, head):
            if not sha or not set(sha) <= HEX:
                raise GateError("the commit range of the pull request is missing or malformed")
        return f"{base}..{head}"

    def _listed(self, base: str, head: str) -> list[list[str]]:
        """The commits of the range, oldest first, each followed by its parents."""
        try:
            out = self.git("rev-list", "--reverse", "--parents", self._range(base, head))
        except GateError as error:
            raise GateError(f"{error} (the checkout needs the full history: fetch-depth 0)") from error
        return [line.split() for line in out.decode().splitlines()]

    def commits(self, base: str, head: str) -> list[Commit]:
        """The commits of head that base does not have, oldest first."""
        key = (base, head)
        if key not in self._commits:
            shas = [line[0] for line in self._listed(base, head)]
            raw = self._objects(shas, "commit")
            self._commits[key] = [parse_commit(sha, raw[sha]) for sha in shas]
        return self._commits[key]

    def pull_request_commits(self, event: Event) -> list[Commit]:
        """The commits of the pull request; none when the run is not for one."""
        if event.pull_request is None:
            return []
        return self.commits(event.base_sha, event.head_sha)

    def introduced(self, base: str, head: str) -> list[Introduced]:
        """Every file version the commits of the range add, oldest commit first.

        A version counts when its content is new to the history or its path is new in a
        commit that is not a merge. Symbolic links count too: their content is a path.
        """
        key = (base, head)
        if key in self._introduced:
            return self._introduced[key]
        listed = self._listed(base, head)
        objects = self.git("rev-list", "--objects", self._range(base, head)).decode("utf-8", "surrogateescape")
        new_to_history = {line.split(" ", 1)[0] for line in objects.splitlines()}
        tree = {(entry.path, entry.oid) for entry in self.tracked()}
        seen: set[tuple[str, str]] = set()
        found = []
        for sha, *parents in listed:
            args = ["diff-tree", "-r", "-z", "--no-renames", "--no-commit-id"]
            if not parents:
                args.append("--root")
            elif len(parents) > 1:
                args.append("-m")
            fields = self.git(*args, sha).split(b"\0")
            for meta, raw_path in zip(fields[0::2], fields[1::2], strict=False):
                parts = meta.decode().split()
                if len(parts) != 5 or not parts[0].startswith(":"):
                    raise GateError(f"git diff-tree gave an unexpected answer for {sha[:12]}")
                mode, oid, status = parts[1], parts[3], parts[4]
                if status[0] not in "AMT" or mode not in ("100644", "100755", "120000"):
                    continue
                path = raw_path.decode("utf-8", "surrogateescape")
                new_path = status[0] == "A" and len(parents) < 2
                new_content = oid in new_to_history
                if not (new_path or new_content) or (path, oid) in seen:
                    continue
                seen.add((path, oid))
                found.append(Introduced(sha, path, mode, oid, new_path, new_content, (path, oid) in tree))
        self.load([item.oid for item in found if item.new_content])
        self._introduced[key] = found
        return found

    def pull_request_introduced(self, event: Event) -> list[Introduced]:
        """What the commits of the pull request add; nothing when the run is not for one."""
        if event.pull_request is None:
            return []
        return self.introduced(event.base_sha, event.head_sha)

    # --- the settings -----------------------------------------------------------------

    def config(self, section: str, known: dict[str, type]) -> dict:
        """One section of .github/gates.toml, as tracked.

        Anything the gates do not know stops the gate: a section or a setting with a
        misspelled name would otherwise switch a rule off without a word.
        """
        if section not in SECTIONS:
            raise GateError(f"the gates have no settings section named {section}")
        named = [entry for entry in self.tracked() if entry.path.lower() == CONFIG_PATH.lower()]
        if not named:
            return {}
        entry = named[0]
        if len(named) > 1 or entry.path != CONFIG_PATH or not entry.is_file:
            raise GateError(f"the settings must be one regular file named exactly {CONFIG_PATH}")
        try:
            parsed = tomllib.loads(self.blob(entry).decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise GateError(f"{CONFIG_PATH} cannot be read: {error}") from error
        for name, value in parsed.items():
            if name not in SECTIONS or not isinstance(value, dict):
                raise GateError(f"{CONFIG_PATH}: {shown(name)} is not one of the sections "
                                + ", ".join(f"[{known_name}]" for known_name in SECTIONS))
        values = parsed.get(section, {})
        for key, value in values.items():
            if key not in known:
                raise GateError(f"{CONFIG_PATH}: [{section}] has no setting named {shown(key)}")
            kind = known[key]
            wrong = not isinstance(value, kind) or isinstance(value, bool) != (kind is bool)
            if kind is list and not wrong:
                wrong = not all(isinstance(item, str) for item in value)
            if wrong:
                raise GateError(f"{CONFIG_PATH}: [{section}] {key} has the wrong type")
        return values


def looks_binary(data: bytes) -> bool:
    """Git's own test for binary content: a NUL byte near the start."""
    return b"\0" in data[:8000]


# ---------------------------------------------------------------------------------------
# The report


@dataclass(frozen=True)
class Finding:
    where: str
    problem: str
    excerpt: str
    path: str | None
    line: int | None


class Report:
    """The findings of one gate, and how they are printed."""

    def __init__(self, title: str, fix: str):
        self.title = title
        self.fix = fix
        self.findings: list[Finding] = []

    def add(self, problem: str, excerpt: str | bytes = "", *, path: str | None = None,
            line: int | None = None, where: str | None = None) -> None:
        """Records a finding. Give a path (and a line) for a file of the tree under check,
        which also marks the line in the pull request, or where for anything else.

        Whatever the gate passes in is made printable here, so a gate cannot print a
        character of the repository by mistake.
        """
        if where is None:
            where = shown(path or "?", 300) + (f":{line}" if line else "")
        self.findings.append(Finding(shown(where, 400), shown(problem, 400), shown(excerpt) if excerpt else "",
                                     path, line))

    @property
    def ok(self) -> bool:
        return not self.findings

    def lines(self) -> list[str]:
        return [f"{f.where}: {f.problem}" + (f": {f.excerpt}" if f.excerpt else "") for f in self.findings]

    def finish(self, passed: str, out=None, env: dict | None = None) -> int:
        """Prints the result and returns the exit code: 0 when nothing was found."""
        out = sys.stdout if out is None else out
        env = os.environ if env is None else env
        if self.ok:
            print(f"{self.title}: {passed}", file=out)
            return 0
        headline = f"{self.title}: {count(len(self.findings), 'problem')}"
        lines = self.lines()
        listed = lines[:LISTING_LIMIT]
        if len(lines) > LISTING_LIMIT:
            listed.append(f"... and {len(lines) - LISTING_LIMIT} more")
        on_github = env.get("GITHUB_ACTIONS") == "true"
        if on_github:
            token = secrets.token_hex(16)
            print(f"::group::{headline}", file=out)
            print(f"::stop-commands::{token}", file=out)
        else:
            print(headline, file=out)
        for line in listed:
            print("  " + line, file=out)
        if on_github:
            print(f"::{token}::", file=out)
            print("::endgroup::", file=out)
            for finding in [f for f in self.findings if f.path][:ANNOTATION_LIMIT]:
                properties = f"file={_property(shown(finding.path, 300))}"
                if finding.line:
                    properties += f",line={finding.line}"
                properties += f",title={_property(self.title)}"
                print(f"::error {properties}::{_data(finding.problem)}", file=out)
            print(f"::error title={_property(self.title)}::{_data(headline + '. ' + self.fix)}", file=out)
            self._summarize(headline, listed, env)
        else:
            print(self.fix, file=out)
        return 1

    def _summarize(self, headline: str, listed: list[str], env: dict) -> None:
        path = env.get("GITHUB_STEP_SUMMARY")
        if not path:
            return
        body = "\n".join(line.replace("`", "'") for line in listed[:100])
        try:
            with open(path, "a", encoding="ascii", errors="backslashreplace") as handle:
                handle.write(f"### {headline}\n\n{self.fix}\n\n```text\n{body}\n```\n")
        except OSError:
            pass  # the summary is a convenience; the log already has everything


def _data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _property(text: str) -> str:
    return _data(text).replace(":", "%3A").replace(",", "%2C")


def run_gate(check) -> int:
    """Runs one gate in the current folder and turns its outcome into an exit code.

    check(repo, event) returns a (report, passed-message) pair. Exit code 0 means nothing
    was found, 1 means findings, 2 means the gate itself could not run.
    """
    try:
        report, passed = check(Repo("."), load_event())
        return report.finish(passed)
    except GateError as error:
        message = f"The gate could not run: {shown(str(error), 400)}"
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::error::{_data(message)}")
        else:
            print(message, file=sys.stderr)
        return 2
