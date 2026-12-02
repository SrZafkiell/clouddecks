"""Tests for the Conventional Commits gate."""
import unittest

from check_commits import LIMIT, TYPES, check, email_allowed, subject_problems
from gatelib import DEPENDABOT, Event
from testlib import GateTest, pull_request


class SubjectTest(unittest.TestCase):
    def test_every_type_with_and_without_a_scope(self):
        for kind in TYPES:
            self.assertEqual(subject_problems(f"{kind}: do a thing"), [], kind)
            self.assertEqual(subject_problems(f"{kind}(scope-1): do a thing"), [], kind)
        self.assertEqual(subject_problems("feat(api)!: drop the old call"), [])

    def test_what_is_refused(self):
        for subject in ("Update stuff", "style: reformat", "feat:no space", "feat:  two spaces", "feat(App): upper",
                        "feat(): empty scope", "feat(a b): space", "Feat: upper type", "fix!x: junk", "docs:",
                        'Revert "feat: a thing"', "fixup! feat: a thing", " feat: leading space", ""):
            self.assertEqual(len(subject_problems(subject)), 1, subject)

    def test_the_length_limit(self):
        at_limit = "docs: " + "x" * (LIMIT - 6)
        self.assertEqual(subject_problems(at_limit), [])
        self.assertEqual(subject_problems(at_limit + "x"), [f"has {LIMIT + 1} characters, more than {LIMIT}"])
        self.assertEqual(subject_problems(at_limit + "x", any_length=True), [])


class EmailTest(unittest.TestCase):
    def test_a_domain_or_one_address(self):
        allowed = ["@users.noreply.github.com", "noreply@github.com"]
        self.assertTrue(email_allowed("12345+octocat@users.noreply.github.com", allowed))
        self.assertTrue(email_allowed("NoReply@GitHub.com", allowed))
        for email in ("octocat@example.com", "noreply@github.com.example.com", "x@noreply.github.com",
                      "x@evil-users.noreply.github.com", "users.noreply.github.com", ""):
            self.assertFalse(email_allowed(email, allowed), email)
        self.assertFalse(email_allowed("octocat@example.com", []))


class CommitsTest(GateTest):
    def test_the_email_addresses_a_repository_allows(self):
        noreply = "1+octocat@users.noreply.github.com"
        private = "someone@" + "corp.example.com"
        self.repo.add(".github/gates.toml", '[commits]\nemails = ["@users.noreply.github.com"]\n')
        base = self.repo.commit(email=noreply)
        self.repo.commit("docs: fine\n\nWhy.\n", email=noreply)
        bad = self.repo.commit("docs: with another address\n\nWhy.\n", email=private)
        lines = self.problems(check, pull_request(base, bad))
        self.assertEqual(lines, [
            f"commit {bad[:12]}: the author's email address is not one this repository allows",
            f"commit {bad[:12]}: the committer's email address is not one this repository allows",
        ])
        self.assertNotIn("corp", "".join(lines))  # the address itself is not printed

    def test_without_the_setting_every_address_passes(self):
        base = self.repo.commit()
        head = self.repo.commit("docs: fine\n\nWhy.\n", email="someone@" + "corp.example.com")
        self.assertEqual(self.problems(check, pull_request(base, head)), [])

    def test_good_commits_pass(self):
        base = self.repo.commit()
        self.repo.commit("feat(deck): read the new field\n\nThe field carries the port.\n\nRefs #12\n")
        head = self.repo.commit("docs: explain the field\n\nReaders asked.\n")
        report, passed = check(self.repo, pull_request(base, head, title="feat(deck): read the new field"))
        self.assertTrue(report.ok, report.lines())
        self.assertIn("2 commits", passed)

    def test_each_rule_is_reported_with_the_commit(self):
        base = self.repo.commit()
        bad_type = self.repo.commit("Update stuff\n\nWhy.\n")
        long = self.repo.commit("docs: " + "x" * LIMIT + "\n\nWhy.\n")
        no_body = self.repo.commit("docs: no body\n")
        crowded = self.repo.commit("docs: crowded\nThe body starts at once.\n")
        only_blank = self.repo.commit("docs: blank body\n\n   \n")
        lines = self.problems(check, pull_request(base, only_blank))
        self.assertFound(lines, f"commit {bad_type[:12]}", "is not 'type(scope): subject'", "Update stuff")
        self.assertFound(lines, f"commit {long[:12]}", f"has {LIMIT + 6} characters")
        self.assertFound(lines, f"commit {no_body[:12]}", "has no body")
        self.assertFound(lines, f"commit {crowded[:12]}", "second line is not blank")
        self.assertFound(lines, f"commit {crowded[:12]}", "has no body")
        self.assertFound(lines, f"commit {only_blank[:12]}", "has no body")
        self.assertEqual(len(lines), 6)

    def test_the_title_is_checked(self):
        base = self.repo.commit()
        head = self.repo.commit()
        lines = self.problems(check, pull_request(base, head, title="Add the thing"))
        self.assertEqual(len(lines), 1)
        self.assertFound(lines, "pull request title", "Add the thing")

    def test_merge_commits_are_skipped(self):
        base = self.repo.commit()
        self.repo.run("checkout", "-q", "-b", "side")
        self.repo.commit("docs: on the side\n\nWhy.\n")
        self.repo.run("checkout", "-q", "main")
        self.repo.commit("docs: on main\n\nWhy.\n")
        self.repo.run("merge", "-q", "--no-ff", "-m", "Merge branch 'side'", "side")
        head = self.repo.run("rev-parse", "HEAD")
        report, passed = check(self.repo, pull_request(base, head))
        self.assertTrue(report.ok, report.lines())
        self.assertIn("2 commits", passed)

    def test_dependabot_may_write_long_subjects_but_not_other_types(self):
        base = self.repo.commit()
        long = "build(deps): bump " + "x" * LIMIT
        self.repo.commit(long + "\n\nBumps x.\n")
        head = self.repo.commit("Bump y\n\nBumps y.\n")
        lines = self.problems(check, pull_request(base, head, title=long, author=DEPENDABOT))
        self.assertEqual(len(lines), 1)
        self.assertFound(lines, f"commit {head[:12]}", "Bump y")
        self.assertEqual(len(self.problems(check, pull_request(base, head, title=long))), 3)

    def test_nothing_is_checked_outside_a_pull_request(self):
        self.repo.commit("whatever\n")
        report, passed = check(self.repo, Event("push", {}))
        self.assertTrue(report.ok)
        self.assertIn("nothing to check", passed)


if __name__ == "__main__":
    unittest.main()
