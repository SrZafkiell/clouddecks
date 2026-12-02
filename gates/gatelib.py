"""Shared code of the Clouddecks gates: the event, the repository and the report.

A gate reads three things and trusts none of them:

- the GitHub event, from the file GitHub writes for every run (GITHUB_EVENT_PATH), so no
  value from a pull request is ever expanded into a script;
- the repository, from git's index and object store rather than the working tree, so the
  checkout's line-ending conversion cannot hide anything and a path that the runner's
  file system cannot hold is still seen;
- the per-repository settings in .github/gates.toml.

Everything a gate prints that comes from the repository or the pull request goes through
shown(), which leaves printable ASCII and escapes the rest, and is listed between
stop-commands markers, so no content can issue a workflow command.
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
ANNOTATION_LIMIT = 10
LISTING_LIMIT = 200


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
    def by_dependabot(self) -> bool:
        """True for a pull request that Dependabot opened. GitHub sets the author."""
        return self.author == DEPENDABOT


def load_event(env: dict | None = None) -> Event:
    """The event of this run, from the file GitHub writes; empty outside GitHub Actions."""
    env = os.environ if env is None else env
    name, path = env.get("GITHUB_EVENT_NAME", ""), env.get("GITHUB_EVENT_PATH", "")
    if not name or not path:
        return Event()
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError) as error:
        raise GateError(f"the event file cannot be read: {error}") from error
    if not isinstance(payload, dict):
        raise GateError("the event file does not hold an object")
    return Event(name, payload)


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


class Repo:
    """The repository a gate checks, read through git and cached."""

    def __init__(self, path: str = "."):
        self.path = path
        self._tracked: list[Tracked] | None = None
        self._blobs: dict[str, bytes] = {}
        self._binary: set[str] | None = None

    def git(self, *args: str, stdin: bytes | None = None) -> bytes:
        return git(*args, cwd=self.path, stdin=stdin)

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

    def blob(self, entry: Tracked) -> bytes:
        """The content git stores for the entry, before any checkout conversion."""
        if not self._blobs:
            self._load_blobs()
        return self._blobs[entry.oid]

    def _load_blobs(self) -> None:
        wanted = sorted({entry.oid for entry in self.tracked() if entry.mode != "160000"})
        if not wanted:
            return
        out = self.git("cat-file", "--batch", stdin=("\n".join(wanted) + "\n").encode())
        position = 0
        for oid in wanted:
            end = out.index(b"\n", position)
            header = out[position:end].split()
            if len(header) != 3 or header[0].decode() != oid or header[1] != b"blob":
                raise GateError(f"git cat-file gave an unexpected answer for {oid}")
            size = int(header[2])
            self._blobs[oid] = out[end + 1 : end + 1 + size]
            position = end + 1 + size + 1

    def declared_binary(self) -> set[str]:
        """The paths that .gitattributes marks as binary (binary, or -text)."""
        if self._binary is None:
            paths = [entry.path for entry in self.tracked()]
            marked: set[str] = set()
            if paths:
                stdin = b"\0".join(path.encode("utf-8", "surrogateescape") for path in paths) + b"\0"
                out = self.git("check-attr", "--cached", "-z", "--stdin", "binary", "text", stdin=stdin)
                parts = out.split(b"\0")
                for i in range(0, len(parts) - 2, 3):
                    path, name, value = parts[i].decode("utf-8", "surrogateescape"), parts[i + 1], parts[i + 2]
                    if (name == b"binary" and value == b"set") or (name == b"text" and value == b"unset"):
                        marked.add(path)
            self._binary = marked
        return self._binary

    def text_files(self) -> list[tuple[Tracked, bytes]]:
        """The regular files that are not declared binary, each with its content."""
        binary = self.declared_binary()
        return [(entry, self.blob(entry)) for entry in self.files() if entry.path not in binary]

    def commits(self, base: str, head: str) -> list[Commit]:
        """The commits of head that base does not have, oldest first."""
        for sha in (base, head):
            if not sha or any(c not in "0123456789abcdef" for c in sha):
                raise GateError("the commit range of the pull request is missing or malformed")
        try:
            listed = self.git("rev-list", "--reverse", "--parents", f"{base}..{head}").decode().splitlines()
        except GateError as error:
            raise GateError(f"{error} (the checkout needs the full history: fetch-depth 0)") from error
        found = []
        for line in listed:
            sha, *parents = line.split()
            raw = self.git("show", "--no-patch", "--format=%ae%x00%ce%x00%B", sha)
            author, committer, message = raw.split(b"\0", 2)
            found.append(Commit(sha, message.rstrip(b"\n"), len(parents),
                                author.decode("utf-8", "replace"), committer.decode("utf-8", "replace")))
        return found

    def pull_request_commits(self, event: Event) -> list[Commit]:
        """The commits of the pull request; none when the run is not for one."""
        if event.pull_request is None:
            return []
        return self.commits(event.base_sha, event.head_sha)

    def config(self, section: str, known: dict[str, type]) -> dict:
        """One section of .github/gates.toml, as tracked; unknown keys are an error."""
        entry = next((e for e in self.files() if e.path == CONFIG_PATH), None)
        if entry is None:
            return {}
        try:
            parsed = tomllib.loads(self.blob(entry).decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise GateError(f"{CONFIG_PATH} cannot be read: {error}") from error
        values = parsed.get(section, {})
        if not isinstance(values, dict):
            raise GateError(f"{CONFIG_PATH}: [{section}] is not a table")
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
    where: str  # already safe to print
    problem: str  # written by the gate
    excerpt: str  # already safe to print; may be empty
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
        """Records a finding. Give a path (and a line) for a file, or where for the rest."""
        if where is None:
            where = shown(path or "?", 300) + (f":{line}" if line else "")
        self.findings.append(Finding(where, problem, shown(excerpt) if excerpt else "", path, line))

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
            with open(path, "a", encoding="ascii") as handle:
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
