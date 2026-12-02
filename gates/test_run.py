"""Tests for run.py: each gate from the command line, as the workflows call it."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import check_shared
from run import GATES
from test_gateapi import FakeApi
from testlib import GateTest

RUN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run.py")
DASH = chr(0x2014)


class RunTest(GateTest):
    def run_gate(self, *args, env=None):
        clean = {key: value for key, value in os.environ.items() if not key.startswith("GITHUB_")}
        clean.update(env or {})
        # -I: the interpreter takes nothing from the folder it runs in or from the environment.
        return subprocess.run([sys.executable, "-I", RUN, *args], cwd=self.repo.path, env=clean,
                              capture_output=True, text=True, encoding="utf-8", check=False)

    def event_file(self, payload) -> str:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
            json.dump(payload, handle)
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_usage(self):
        for args in ((), ("no-such-gate",), ("ascii", "extra")):
            done = self.run_gate(*args)
            self.assertEqual(done.returncode, 2, args)
            self.assertIn("usage:", done.stderr)

    def test_every_gate_passes_on_a_clean_repository(self):
        self.repo.add("README.md", "# Title\n\nSee [the notes](docs/notes.md).\n")
        self.repo.add("docs/notes.md", "# Notes\n")
        # The files every repository shares, as this repository has them: in another
        # repository they must pass every gate too, so they cannot lean on a file of this one.
        for path, data in check_shared.originals().items():
            self.repo.add(path, data)
        self.repo.commit()
        for gate in GATES:
            done = self.run_gate(gate)
            self.assertEqual((done.returncode, done.stderr), (0, ""), (gate, done.stdout))
            self.assertEqual(len(done.stdout.splitlines()), 1, gate)

    def test_a_finding_gives_exit_code_1(self):
        self.repo.add("README.md", f"An em dash {DASH} here.\n")
        done = self.run_gate("ascii")
        self.assertEqual(done.returncode, 1)
        self.assertIn("README.md:1: characters outside ASCII", done.stdout)
        self.assertTrue(done.stdout.isascii())

    def test_the_pull_request_comes_from_the_event_file(self):
        base = self.repo.commit()
        head = self.repo.commit("Update stuff\n")
        payload = {"pull_request": {"title": "docs: fine", "body": "", "user": {"login": "octocat"},
                                    "base": {"sha": base}, "head": {"sha": head, "ref": "docs/1-x"}}}
        env = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request",
               "GITHUB_EVENT_PATH": self.event_file(payload)}
        done = self.run_gate("commits", env=env)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("::stop-commands::", done.stdout)
        self.assertIn(f"commit {head[:12]}: the subject is not", done.stdout)
        self.assertIn("::error title=Conventional Commits::Conventional Commits: 2 problems.", done.stdout)

    def test_a_gate_that_cannot_run_gives_exit_code_2(self):
        payload = {"pull_request": {"title": "docs: fine", "base": {"sha": "f" * 40}, "head": {"sha": "e" * 40}}}
        env = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request",
               "GITHUB_EVENT_PATH": self.event_file(payload)}
        done = self.run_gate("commits", env=env)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("::error::The gate could not run:", done.stdout)
        self.assertIn("fetch-depth 0", done.stdout)

    def test_an_event_that_cannot_be_trusted_gives_exit_code_2(self):
        for env in ({"GITHUB_ACTIONS": "true"},
                    {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request",
                     "GITHUB_EVENT_PATH": self.event_file({"action": "opened"})}):
            for gate in GATES:
                done = self.run_gate(gate, env=env)
                self.assertEqual(done.returncode, 2, (gate, done.stdout + done.stderr))
                self.assertIn("::error::The gate could not run:", done.stdout)

    def form_run(self, api: FakeApi, pull: dict, **env):
        """Runs the form gate for pull request 5 of octo/tool, which the API shows as pull."""
        base = self.repo.commit()
        payload = {"pull_request": {"number": 5, "base": {"sha": base, "repo": {"full_name": "octo/tool"}},
                                    "head": {"sha": base}}}
        api.give("/repos/octo/tool/pulls/5", body={
            "number": 5, "title": "feat: read a deck file", "html_url": "https://github.com/octo/tool/pull/5",
            "base": {"repo": {"full_name": "octo/tool"}}, **pull})
        settings = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request", "GITHUB_API_URL": api.url,
                    "GITHUB_EVENT_PATH": self.event_file(payload), "GITHUB_TOKEN": "made-up-token"}
        settings.update(env)
        return self.run_gate("form", env=settings)

    def test_the_form_gate_asks_github_for_the_pull_request_and_its_issues(self):
        api = FakeApi()
        self.addCleanup(api.close)
        api.give("/repos/octo/tool/issues/12", body={
            "number": 12, "state": "open", "labels": [{"name": "area:deck-files"}], "milestone": {"title": "M02"}})
        # The body as GitHub shows it: the word that closes is marked, the issue is a link.
        shown = ('<p dir="auto">Why.</p><p dir="auto"><span class="issue-keyword tooltipped tooltipped-se" '
                 'aria-label="This pull request closes issue #12.">Closes</span> <a class="issue-link js-issue-link" '
                 'data-url="https://github.com/octo/tool/issues/12" data-hovercard-type="issue" '
                 'href="https://github.com/octo/tool/issues/12">#12</a></p>')
        pull = {"body": "Why.\r\n\r\nCloses #12\r\n", "body_html": shown, "user": {"login": "octocat"},
                "milestone": {"title": "M02"}, "labels": [{"name": "type:feature"}, {"name": "area:deck-files"}],
                "head": {"ref": "feat/12-deck-parser", "repo": {"full_name": "octo/tool"}}}
        done = self.form_run(api, pull)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertIn("pull request #5 names its step", done.stdout)
        self.assertEqual(api.paths(), ["/repos/octo/tool/pulls/5", "/repos/octo/tool/issues/12"])
        self.assertEqual({headers["authorization"] for _, _, headers in api.asked}, {"Bearer made-up-token"})
        # The pull request is asked for together with its body as GitHub renders it.
        self.assertEqual([headers["accept"] for _, _, headers in api.asked],
                         ["application/vnd.github.full+json", "application/vnd.github+json"])

    def test_the_form_gate_lists_what_is_wrong(self):
        api = FakeApi()
        self.addCleanup(api.close)
        pull = {"body": "Closes #13\n", "body_html": '<p dir="auto">Closes #13</p>', "user": {"login": "octocat"},
                "labels": [{"name": "type:feature"}],
                "head": {"ref": "feat/13-deck-parser", "repo": {"full_name": "octo/tool"}}}
        done = self.form_run(api, pull)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        for fragment in ("no area: label", "no milestone", "#13 does not exist, or is not public",
                         "::error title=Pull request form::Pull request form: 3 problems."):
            self.assertIn(fragment, done.stdout)
        self.assertNotIn("made-up-token", done.stdout + done.stderr)

    def test_the_form_gate_cannot_pass_without_github(self):
        api = FakeApi()
        self.addCleanup(api.close)
        done = self.form_run(api, {}, GITHUB_TOKEN="")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("no token", done.stdout)
        self.assertEqual(api.asked, [])
        done = self.form_run(api, {}, GITHUB_API_URL="http://api.example.com")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("not a plain https address", done.stdout)
        self.assertEqual(api.asked, [])

    def test_wrong_settings_give_exit_code_2(self):
        self.repo.add(".github/gates.toml", "[commit]\nemails = []\n")
        base = self.repo.commit()
        payload = {"pull_request": {"title": "docs: fine", "body": "", "user": {"login": "octocat"},
                                    "base": {"sha": base}, "head": {"sha": base, "ref": "docs/1-x"}}}
        env = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request",
               "GITHUB_EVENT_PATH": self.event_file(payload)}
        for gate in ("commits", "hygiene", "real-data"):
            done = self.run_gate(gate, env=env)
            self.assertEqual(done.returncode, 2, (gate, done.stdout + done.stderr))

    def test_modules_of_the_checked_repository_are_never_imported(self):
        # A repository under check may hold a file named like a module the gates use, and
        # the environment may point Python at it: -I ignores both.
        with open(os.path.join(self.repo.path, "gatelib.py"), "w", encoding="ascii") as handle:
            handle.write("raise SystemExit(99)\n")
        with open(os.path.join(self.repo.path, "json.py"), "w", encoding="ascii") as handle:
            handle.write("raise SystemExit(98)\n")
        done = self.run_gate("hygiene", env={"PYTHONPATH": self.repo.path})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # Without -I the planted module would be loaded: the test can fail.
        clean = {key: value for key, value in os.environ.items() if not key.startswith("GITHUB_")}
        unsafe = subprocess.run([sys.executable, RUN, "hygiene"], cwd=self.repo.path, capture_output=True,
                                env=dict(clean, PYTHONPATH=self.repo.path), check=False)
        self.assertEqual(unsafe.returncode, 98)


if __name__ == "__main__":
    unittest.main()
