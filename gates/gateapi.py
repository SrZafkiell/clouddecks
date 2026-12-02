"""What a gate asks GitHub: single, read-only requests to the REST API.

The gates read the event file and the repository, and most need nothing else. The form
gate also needs what only GitHub knows at the moment it runs: the labels and the
milestone a pull request has now, and the issues it names. This module is the one place
of the gates that uses the network, and it does as little as it can:

- it only reads: every request is a GET for one object;
- it talks to one host, the API of the GitHub that runs the workflow (GITHUB_API_URL),
  over HTTPS and without a proxy, and it follows no redirect, so the token is sent
  nowhere else;
- every part of a request's path is checked before it is used: an owner, a repository
  name and a number, never a text taken from a pull request;
- an answer is data. An answer that is too large, or is not the one JSON object that was
  asked for, stops the gate, and nothing of an answer is printed without shown();
- a failure that may pass (no connection, a 5xx answer) is tried again. What remains
  stops the gate: a gate must not pass because GitHub did not answer.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from gatelib import GateError

DEFAULT_API = "https://api.github.com"
JSON = "application/vnd.github+json"
# With this, a pull request also comes with its body as GitHub renders it (body_html).
JSON_WITH_HTML = "application/vnd.github.full+json"
# What GitHub allows in the name of an account and of a repository.
OWNER = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
# A name of one or two dots is no repository: in a path it would lead somewhere else.
NAME = r"(?!\.{1,2}(?![A-Za-z0-9._-]))[A-Za-z0-9._-]+"
REPOSITORY = re.compile(rf"{OWNER}/{NAME}")
SIZE_LIMIT = 4 * 1024 * 1024
LOOPBACK = ("127.0.0.1", "localhost", "::1")
# Answers the caller explains itself: the object moved, is not there, or was deleted.
EXPLAINED = (301, 302, 307, 308, 404, 410)


@dataclass(frozen=True)
class Answer:
    """What GitHub said: the object for a 200, and only the status for an EXPLAINED one."""

    status: int
    data: dict | None = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Follows nothing: a redirect becomes the answer, and the token stays with one host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def repository_path(name: str) -> str:
    """The name of a repository as it may stand in a path, or a GateError."""
    if not isinstance(name, str) or not REPOSITORY.fullmatch(name):
        raise GateError("a repository name is not 'owner/name'")
    return name


def number_path(number: int) -> str:
    """The number of an issue or a pull request as it may stand in a path, or a GateError."""
    if not isinstance(number, int) or isinstance(number, bool) or not 0 < number < 10**10:
        raise GateError("an issue number is not a positive whole number")
    return str(number)


class GitHub:
    """Read-only access to the REST API of one GitHub."""

    def __init__(self, api_url: str = DEFAULT_API, token: str = "", *, attempts: int = 3,
                 pause: float = 2.0, timeout: float = 20.0):
        self._base = _base_address(api_url)
        self._token = token
        self._attempts = max(1, attempts)
        self._pause = pause
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))
        self.requests = 0

    @classmethod
    def from_env(cls, env: dict | None = None) -> GitHub:
        """The API of the GitHub that runs the workflow, with the token the job was given.

        In a GitHub Actions run a missing token stops the gate: without one GitHub answers
        only a few requests an hour, and the gate would fail for reasons no one can see.
        The token is taken out of the environment of this process, so that no program the
        gate starts afterwards, such as git, is handed it.
        """
        env = os.environ if env is None else env
        token = env.get("GITHUB_TOKEN", "")
        if not token and env.get("GITHUB_ACTIONS") == "true":
            raise GateError("the workflow gave the gate no token to read GitHub with")
        if env is os.environ:
            os.environ.pop("GITHUB_TOKEN", None)
        return cls(env.get("GITHUB_API_URL") or DEFAULT_API, token)

    def get(self, path: str, accept: str = JSON) -> Answer:
        """One GET. A 200 gives the object and an EXPLAINED status gives only itself, for
        the caller to explain; anything else stops the gate."""
        headers = {
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "clouddecks-gates",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        request = urllib.request.Request(self._base + path, headers=headers, method="GET")
        failure = "GitHub did not answer"
        for attempt in range(self._attempts):
            if attempt:
                time.sleep(self._pause * attempt)
            self.requests += 1
            try:
                with self._opener.open(request, timeout=self._timeout) as response:
                    status, raw = response.status, response.read(SIZE_LIMIT + 1)
            except urllib.error.HTTPError as error:
                status, sent = error.code, error.headers
                error.close()
                if status in EXPLAINED:
                    return Answer(status)
                if status >= 500:
                    failure = f"GitHub answered {status}"
                    continue
                raise GateError(_refusal(status, sent)) from None
            except (OSError, http.client.HTTPException) as error:
                failure = f"GitHub could not be reached ({type(error).__name__})"
                continue
            if status != 200:
                raise GateError(f"GitHub answered {status} to a read")
            if len(raw) > SIZE_LIMIT:
                raise GateError("GitHub's answer is larger than a gate reads")
            try:
                data = json.loads(raw)
            except ValueError:
                raise GateError("GitHub's answer is not JSON") from None
            if not isinstance(data, dict):
                raise GateError("GitHub's answer is not one object")
            return Answer(200, data)
        raise GateError(f"{failure}, {self._attempts} times in a row: run the check again")

    def pull_request(self, repository: str, number: int) -> dict:
        """The pull request as GitHub has it now, with its body as text (body) and as
        GitHub renders it (body_html). One that cannot be read stops the gate."""
        answer = self.get(f"/repos/{repository_path(repository)}/pulls/{number_path(number)}", JSON_WITH_HTML)
        if answer.data is None:
            raise GateError(f"GitHub does not show pull request {number} (status {answer.status})")
        return answer.data

    def issue(self, repository: str, number: int) -> Answer:
        """An issue, or the status that says why there is none: 404 not there (or not
        public), 410 deleted, a redirect when it was moved to another repository."""
        return self.get(f"/repos/{repository_path(repository)}/issues/{number_path(number)}")


def _base_address(api_url: str) -> str:
    """The address every request starts with: https, or plain http to this computer only
    (the tests), and nothing but a host, a port and a path."""
    try:
        parts = urllib.parse.urlsplit(api_url)
        host, _ = parts.hostname, parts.port  # reading the port checks it
    except ValueError:
        host, parts = None, None
    plain = host and not (parts.query or parts.fragment or parts.username or parts.password)
    if not plain or not (parts.scheme == "https" or (parts.scheme == "http" and host in LOOPBACK)):
        raise GateError("the address of GitHub's API is not a plain https address")
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def _refusal(status: int, headers) -> str:
    """Why GitHub refused a read, in words that say what to do."""
    if status == 401:
        return "GitHub did not accept the token of the job"
    limited = headers is not None and (headers.get("x-ratelimit-remaining") == "0" or headers.get("retry-after"))
    if status in (403, 429) and limited:
        return "GitHub's rate limit is used up: run the check again later"
    if status == 403:
        return "GitHub refused the read: the job needs the permissions issues: read and pull-requests: read"
    return f"GitHub answered {status} to a read"
