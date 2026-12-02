"""Tests for gateapi: the read-only client of GitHub's API.

The client is tested against a small server on this computer, so every request really
goes through HTTP: the headers, the statuses, a redirect, an answer that is too large.
"""
import json
import os
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gateapi
from gateapi import Answer, GitHub
from gatelib import GateError

TOKEN = "token-" + "0" * 20  # made up; the tests check that no message repeats it


class FakeApi:
    """A server on this computer that answers by path and keeps what it was asked."""

    def __init__(self) -> None:
        self.routes: dict[str, list[tuple[int, dict, bytes]]] = {}
        self.asked: list[tuple[str, str, dict]] = []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                api.asked.append((self.command, self.path, {key.lower(): value for key, value in self.headers.items()}))
                planned = api.routes.get(self.path)
                if not planned:
                    status, headers, body = 404, {}, b"{}"
                else:
                    status, headers, body = planned[0] if len(planned) == 1 else planned.pop(0)
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = answer

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def give(self, path: str, status: int = 200, body=None, headers: dict | None = None) -> None:
        """Plans one more answer for the path; the last planned answer repeats."""
        raw = body if isinstance(body, bytes) else json.dumps({} if body is None else body).encode()
        self.routes.setdefault(path, []).append((status, headers or {}, raw))

    def paths(self) -> list[str]:
        return [path for _, path, _ in self.asked]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class GitHubTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeApi()
        self.addCleanup(self.api.close)
        self.hub = GitHub(self.api.url, TOKEN, pause=0, timeout=5)

    def refused(self, call, *args) -> str:
        with self.assertRaises(GateError) as caught:
            call(*args)
        message = str(caught.exception)
        self.assertNotIn(TOKEN, message)
        return message

    def test_an_object_is_read_with_the_token_and_the_api_version(self):
        self.api.give("/repos/octo/tool/issues/7", body={"number": 7, "state": "open"})
        answer = self.hub.issue("octo/tool", 7)
        self.assertEqual(answer, Answer(200, {"number": 7, "state": "open"}))
        method, path, headers = self.api.asked[0]
        self.assertEqual((method, path), ("GET", "/repos/octo/tool/issues/7"))
        self.assertEqual(headers["authorization"], f"Bearer {TOKEN}")
        self.assertEqual(headers["x-github-api-version"], "2022-11-28")
        self.assertEqual(headers["accept"], "application/vnd.github+json")

    def test_without_a_token_no_authorization_is_sent(self):
        self.api.give("/repos/octo/tool/issues/7", body={"number": 7})
        GitHub(self.api.url, pause=0).issue("octo/tool", 7)
        self.assertNotIn("authorization", self.api.asked[0][2])

    def test_a_pull_request_is_asked_for_with_its_rendered_body(self):
        self.api.give("/repos/octo/tool/pulls/5", body={"number": 5, "body": "x", "body_html": "<p>x</p>"})
        self.assertEqual(self.hub.pull_request("octo/tool", 5)["body_html"], "<p>x</p>")
        self.assertEqual(self.api.asked[0][2]["accept"], "application/vnd.github.full+json")

    def test_no_proxy_is_used(self):
        # A proxy would see the token. The environment names one that nothing listens on:
        # the request arrives anyway, because the client never looks there.
        saved = {name: os.environ.get(name) for name in ("HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy")}
        self.addCleanup(lambda: [os.environ.pop(name, None) if value is None else os.environ.__setitem__(name, value)
                                 for name, value in saved.items()])
        for name in ("NO_PROXY", "no_proxy"):
            os.environ.pop(name, None)
        os.environ["HTTP_PROXY"] = os.environ["http_proxy"] = "http://127.0.0.1:9"
        self.api.give("/repos/octo/tool/issues/7", body={"number": 7})
        self.assertEqual(GitHub(self.api.url, TOKEN, pause=0, attempts=1, timeout=5).issue("octo/tool", 7).status, 200)
        # The standard opener does look there, so this test can fail.
        with self.assertRaises(OSError):
            urllib.request.urlopen(self.api.url + "/repos/octo/tool/issues/7", timeout=5)

    def test_a_missing_a_deleted_and_a_moved_issue_are_statuses(self):
        self.api.give("/repos/octo/tool/issues/2", status=410)
        self.api.give("/repos/octo/tool/issues/3", status=301, headers={"Location": self.api.url + "/moved"})
        self.api.give("/moved", body={"number": 99})
        self.assertEqual(self.hub.issue("octo/tool", 1), Answer(404))
        self.assertEqual(self.hub.issue("octo/tool", 2), Answer(410))
        self.assertEqual(self.hub.issue("octo/tool", 3), Answer(301))

    def test_a_redirect_is_never_followed(self):
        for status in (301, 302, 307, 308):
            self.api.give(f"/repos/octo/tool/issues/{status}", status=status,
                          headers={"Location": self.api.url + "/elsewhere"})
            self.assertEqual(self.hub.issue("octo/tool", status), Answer(status))
        self.assertNotIn("/elsewhere", self.api.paths())

    def test_a_pull_request_that_cannot_be_read_stops_the_gate(self):
        self.api.give("/repos/octo/tool/pulls/5", body={"number": 5})
        self.assertEqual(self.hub.pull_request("octo/tool", 5), {"number": 5})
        self.assertIn("status 404", self.refused(self.hub.pull_request, "octo/tool", 6))

    def test_a_failure_that_may_pass_is_tried_again(self):
        self.api.give("/repos/octo/tool/issues/7", status=502)
        self.api.give("/repos/octo/tool/issues/7", status=500)
        self.api.give("/repos/octo/tool/issues/7", body={"number": 7})
        self.assertEqual(self.hub.issue("octo/tool", 7).data, {"number": 7})
        self.assertEqual(self.hub.requests, 3)

    def test_a_failure_that_stays_stops_the_gate(self):
        self.api.give("/repos/octo/tool/issues/7", status=503)
        message = self.refused(self.hub.issue, "octo/tool", 7)
        self.assertIn("GitHub answered 503, 3 times in a row", message)
        self.assertEqual(len(self.api.asked), 3)

    def test_no_connection_stops_the_gate(self):
        self.api.close()
        message = self.refused(GitHub(self.api.url, TOKEN, pause=0, attempts=2, timeout=2).issue, "octo/tool", 7)
        self.assertIn("could not be reached", message)
        self.assertIn("2 times in a row", message)

    def test_a_refusal_says_what_to_do(self):
        self.api.give("/repos/octo/tool/issues/1", status=401)
        self.api.give("/repos/octo/tool/issues/2", status=403, headers={"X-RateLimit-Remaining": "0"})
        self.api.give("/repos/octo/tool/issues/3", status=429, headers={"Retry-After": "60"})
        self.api.give("/repos/octo/tool/issues/4", status=403)
        self.api.give("/repos/octo/tool/issues/5", status=422)
        self.assertIn("did not accept the token", self.refused(self.hub.issue, "octo/tool", 1))
        self.assertIn("rate limit", self.refused(self.hub.issue, "octo/tool", 2))
        self.assertIn("rate limit", self.refused(self.hub.issue, "octo/tool", 3))
        self.assertIn("issues: read", self.refused(self.hub.issue, "octo/tool", 4))
        self.assertIn("answered 422", self.refused(self.hub.issue, "octo/tool", 5))
        self.assertEqual(len(self.api.asked), 5)  # a refusal is not tried again

    def test_an_answer_that_is_not_one_json_object_stops_the_gate(self):
        self.api.give("/repos/octo/tool/issues/1", body=b"<html>not json</html>")
        self.api.give("/repos/octo/tool/issues/2", body=b"[1, 2]")
        self.api.give("/repos/octo/tool/issues/3", body=b"\xff\xfe\x00")
        self.api.give("/repos/octo/tool/issues/4", status=204, body=b"")
        self.assertIn("not JSON", self.refused(self.hub.issue, "octo/tool", 1))
        self.assertIn("not one object", self.refused(self.hub.issue, "octo/tool", 2))
        self.assertIn("not JSON", self.refused(self.hub.issue, "octo/tool", 3))
        self.assertIn("answered 204", self.refused(self.hub.issue, "octo/tool", 4))

    def test_an_answer_that_is_too_large_stops_the_gate(self):
        limit = gateapi.SIZE_LIMIT
        gateapi.SIZE_LIMIT = 100
        self.addCleanup(setattr, gateapi, "SIZE_LIMIT", limit)
        self.api.give("/repos/octo/tool/issues/1", body={"text": "x" * 200})
        self.assertIn("larger than a gate reads", self.refused(self.hub.issue, "octo/tool", 1))

    def test_only_a_checked_name_and_number_reach_the_path(self):
        for name in ("octo", "octo/tool/extra", "octo/..", "octo/.", "../tool", "octo/tool?x=1", "octo/to ol",
                     "octo/tool#1", "-octo/tool", "octo-/tool", "octo/", "/tool", "", None, 7):
            self.assertIn("not 'owner/name'", self.refused(self.hub.issue, name, 1))
        for number in (0, -1, "1", 1.0, True, None, 10**10):
            self.assertIn("not a positive whole number", self.refused(self.hub.issue, "octo/tool", number))
        self.assertEqual(self.api.asked, [])
        self.assertEqual(self.hub.issue("Octo-Cat/tool.name_2", 12), Answer(404))

    def test_the_address_must_be_https_or_this_computer(self):
        for address in ("http://api.github.com", "ftp://api.github.com", "api.github.com", "",
                        "https://user:secret@api.github.com", "https://api.github.com/?x=1",
                        "https://api.github.com/#part", "https://api.github.com:port", "http://127.0.0.1.example.com"):
            self.assertIn("not a plain https address", self.refused(GitHub, address))
        for address in ("https://api.github.com", "https://github.example.com/api/v3/", "http://localhost:8080"):
            GitHub(address)

    def test_the_token_comes_from_the_environment(self):
        self.api.give("/repos/octo/tool/issues/7", body={"number": 7})
        hub = GitHub.from_env({"GITHUB_API_URL": self.api.url, "GITHUB_TOKEN": TOKEN, "GITHUB_ACTIONS": "true"})
        hub.issue("octo/tool", 7)
        self.assertEqual(self.api.asked[0][2]["authorization"], f"Bearer {TOKEN}")
        self.assertIn("no token", self.refused(GitHub.from_env, {"GITHUB_ACTIONS": "true"}))
        GitHub.from_env({})  # by hand, without a token, GitHub answers a few requests an hour

    def test_the_token_leaves_the_environment_once_it_is_read(self):
        # What the gate starts afterwards, such as git, is not handed the token.
        names = ("GITHUB_TOKEN", "GITHUB_API_URL", "GITHUB_ACTIONS")
        saved = {name: os.environ.get(name) for name in names}
        self.addCleanup(lambda: [os.environ.pop(name, None) if value is None else os.environ.__setitem__(name, value)
                                 for name, value in saved.items()])
        os.environ.update({"GITHUB_TOKEN": TOKEN, "GITHUB_API_URL": self.api.url, "GITHUB_ACTIONS": "true"})
        self.api.give("/repos/octo/tool/issues/7", body={"number": 7})
        hub = GitHub.from_env()
        self.assertNotIn("GITHUB_TOKEN", os.environ)
        hub.issue("octo/tool", 7)
        self.assertEqual(self.api.asked[0][2]["authorization"], f"Bearer {TOKEN}")
        # A table that is not the environment itself is left as it is.
        table = {"GITHUB_TOKEN": TOKEN}
        GitHub.from_env(table)
        self.assertEqual(table, {"GITHUB_TOKEN": TOKEN})


if __name__ == "__main__":
    unittest.main()
