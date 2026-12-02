"""Tests for run.py: each gate from the command line, as the workflows call it."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from run import GATES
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
