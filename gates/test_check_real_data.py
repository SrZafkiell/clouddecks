"""Tests for the real-data gate.

Every value that looks real is put together when the test runs, so this file passes the
gate it tests.
"""
import os
import unittest

from check_real_data import (
    EXAMPLE_ACCOUNT,
    EXAMPLE_INSTANCE,
    EXAMPLE_KEY,
    EXAMPLE_PORTAL,
    PER_SOURCE,
    check,
    findings,
    masked,
)
from gatelib import DEPENDABOT
from testlib import GateTest, pull_request

ACCOUNT = "4" * 4 + "5" * 4 + "6" * 4
KEY = "AKIA" + "Q7" * 8
ROLE = "AROA" + "Z" * 16
INSTANCE = "i-" + "0a" * 8 + "f"
OLD_INSTANCE = "i-" + "1b" * 4
GROUP = "sg-" + "9c" * 8 + "d"
PRIVATE = ".".join(["10", "20", "30", "40"])
PUBLIC = ".".join(["52", "95", "110", "1"])
AWS = "amazon" + "aws.com"
DATABASE = "orders.c9akciq32." + "us-east-1.rds." + AWS
BALANCER = "web-1234567890." + "eu-west-1.elb." + AWS
BUCKET = "my-bucket." + "s3.eu-west-1." + AWS
PUBLIC_NAME = "ec2-" + "-".join(["52", "95", "110", "1"]) + ".compute-1." + AWS
INTERNAL_NAME = "ip-" + "-".join(["10", "20", "30", "40"]) + ".ec2" + ".internal"
PORTAL = "my-company" + ".awsapps.com"
DISTRIBUTION = "d111111abcdef8" + ".cloudfront.net"


def kinds(text, allowed=()):
    return [(line, rule.name, value) for line, rule, value in findings(text, set(allowed))]


class FindingsTest(unittest.TestCase):
    def test_the_documented_examples_are_accepted(self):
        text = (f"account {EXAMPLE_ACCOUNT}, key {EXAMPLE_KEY}, instance {EXAMPLE_INSTANCE},\n"
                f"arn:aws:iam::{EXAMPLE_ACCOUNT}:role/Admin, https://{EXAMPLE_PORTAL}/start, db.example.internal")
        self.assertEqual(kinds(text), [])

    def test_the_examples_match_contributing(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "CONTRIBUTING.md"), encoding="utf-8") as handle:
            contributing = handle.read()
        for example in (EXAMPLE_ACCOUNT, EXAMPLE_KEY, EXAMPLE_INSTANCE, EXAMPLE_PORTAL):
            self.assertIn(f"`{example}`", contributing)

    def test_an_account_id(self):
        self.assertEqual(kinds(f"id {ACCOUNT}."), [(1, "an AWS account ID", ACCOUNT)])
        self.assertEqual(kinds(f"arn:aws:iam::{ACCOUNT}:role/x")[0][1], "an AWS account ID")
        self.assertEqual(kinds(f"logs-{ACCOUNT}-eu")[0][2], ACCOUNT)
        self.assertEqual(kinds(f'"{ACCOUNT}"')[0][2], ACCOUNT)

    def test_twelve_digits_inside_something_else_are_not_an_account_id(self):
        for text in (ACCOUNT + "7", "7" + ACCOUNT, "x" + ACCOUNT, ACCOUNT + "x", f"sha {ACCOUNT}abcdef",
                     f"v0.0.0-20240701034025-{ACCOUNT}", f"v1.5.4-0.20240701034025-{ACCOUNT}/go.mod"):
            self.assertEqual(kinds(text), [], text)

    def test_key_and_unique_ids(self):
        self.assertEqual(kinds(f"key={KEY}"), [(1, "an AWS access key ID or unique ID", KEY)])
        self.assertEqual(kinds(f"{ROLE}:session")[0][2], ROLE)
        for text in (KEY + "Q", "X" + KEY, KEY.lower(), KEY[:-1]):
            self.assertEqual(kinds(text), [], text)

    def test_instance_and_resource_ids(self):
        self.assertEqual(kinds(f"target {INSTANCE}"), [(1, "an EC2 instance ID", INSTANCE)])
        self.assertEqual(kinds(OLD_INSTANCE)[0][1], "an EC2 instance ID")
        self.assertEqual(kinds(f"in {GROUP}."), [(1, "an EC2 resource ID", GROUP)])
        for text in ("multi-" + "0a" * 8 + "f", INSTANCE + "0", "i-" + "0g" * 8 + "f", "resu" + "lt-" + "1b" * 4,
                     "i-" + "0a" * 5):
            self.assertEqual(kinds(text), [], text)

    def test_addresses(self):
        self.assertEqual(kinds(f"host {PRIVATE}:3306"), [(1, "an IPv4 address", PRIVATE)])
        self.assertEqual(kinds(f"({PUBLIC})")[0][2], PUBLIC)
        harmless = ("127.0.0.1", "0.0.0.0", "0.1.0.0", "192.0.2.10", "198.51.100.7", "203.0.113.25",
                    "169.254.169.254", "255.255.255.0", "224.0.0.251",
                    "1.2.896.0", "1.2.814.0", "v" + PRIVATE, PRIVATE + ".5", "1." + PRIVATE, "release 1.84.3")
        for text in harmless:
            self.assertEqual(kinds(text), [], text)

    def test_host_names(self):
        name = "a host name of one AWS account's resource"
        for host in (DATABASE, BALANCER, BUCKET, PUBLIC_NAME, INTERNAL_NAME, PORTAL, DISTRIBUTION):
            found = [kind for _, kind, _ in kinds(f"see {host}/path")]
            self.assertIn(name, found, host)
        self.assertEqual(kinds(DATABASE.upper())[0][1], name)
        for host in ("ssm.us-east-1." + AWS, "s3.eu-west-1." + AWS, "sts." + AWS, "docs.aws.amazon.com",
                     "db.example.internal", "orders.db.example.internal", "example.com", EXAMPLE_PORTAL.upper()):
            self.assertEqual(kinds(host), [], host)

    def test_line_numbers_and_the_allow_list(self):
        text = f"first\nsecond {ACCOUNT}\nthird {PRIVATE} and {KEY}\n"
        self.assertEqual([(line, value) for line, _, value in kinds(text)], [(2, ACCOUNT), (3, KEY), (3, PRIVATE)])
        self.assertEqual([value for _, _, value in kinds(text, allowed=[PRIVATE])], [ACCOUNT, KEY])

    def test_a_value_is_masked(self):
        self.assertEqual(masked(ACCOUNT), "44********66")
        self.assertEqual(masked("abcd"), "****")
        self.assertNotIn(ACCOUNT[2:-2], masked(ACCOUNT))


class RealDataTest(GateTest):
    def test_a_clean_repository_passes(self):
        self.repo.add("README.md", f"Use {EXAMPLE_ACCOUNT} and {EXAMPLE_INSTANCE}; listen on 127.0.0.1.\n")
        report, passed = check(self.repo, pull_request(self.repo.commit(), self.repo.commit()))
        self.assertTrue(report.ok, report.lines())
        self.assertIn("1 files", passed)

    def test_a_finding_names_the_line_and_hides_the_value(self):
        self.repo.add("docs/setup.md", f"# Setup\n\nThe account is {ACCOUNT}.\n")
        lines = self.problems(check)
        self.assertEqual(lines, ["docs/setup.md:3: an AWS account ID that is not a documented example (44********66)"])
        self.assertNotIn(ACCOUNT, lines[0])

    def test_a_path_is_read_and_printed_masked(self):
        self.repo.add(f"logs/{ACCOUNT}/run.txt", "fine\n")
        self.repo.add(f"hosts/{PRIVATE}.md", "fine\n")
        lines = self.problems(check)
        self.assertEqual(sorted(lines), [
            "hosts/10*******40.md: the path holds an IPv4 address that is not a documented example (10*******40)",
            "logs/44********66/run.txt: the path holds an AWS account ID that is not a documented example "
            "(44********66)",
        ])
        self.assertNotIn(ACCOUNT, "".join(lines))

    def test_many_values_are_summed_up(self):
        self.repo.add("a.txt", "".join(f"10.0.0.{n}\n" for n in range(1, PER_SOURCE + 3)))
        lines = self.problems(check)
        self.assertEqual(len(lines), PER_SOURCE + 1)
        self.assertFound(lines, "a.txt: 2 more values like these")

    def test_binary_files_are_not_read(self):
        self.repo.add(".gitattributes", "*.png binary\n")
        self.repo.add("a.png", ACCOUNT.encode() + b"\x00")
        self.repo.add("b.dat", b"\x00 " + ACCOUNT.encode())
        self.assertEqual(self.problems(check), [])

    def test_the_allow_list(self):
        self.repo.add("app.manifest", f'<assemblyIdentity version="{PUBLIC}"/>\n')
        self.assertEqual(len(self.problems(check)), 1)
        self.repo.add(".github/gates.toml", f'[real-data]\nallow = ["{PUBLIC}"]\n')
        self.assertEqual(self.problems(check), [])

    def test_an_allowed_value_that_is_gone_must_leave_the_list(self):
        gone = ".".join(["9", "9", "9", "9"])
        self.repo.add(".github/gates.toml", f'[real-data]\nallow = ["{gone}"]\n')
        lines = self.problems(check)
        self.assertEqual(len(lines), 1)
        self.assertFound(lines, ".github/gates.toml", "allowed in [real-data] but found nowhere")

    def test_the_pull_request_is_checked(self):
        base = self.repo.commit()
        head = self.repo.commit(f"fix: point at the host\n\nIt moved to {PRIVATE}.\n")
        event = pull_request(base, head, title=f"fix: use {INSTANCE}", body=f"fine\n\nIn account {ACCOUNT}.",
                             branch="fix/1-" + GROUP)
        lines = self.problems(check, event)
        self.assertFound(lines, f"commit {head[:12]}, line 3", "an IPv4 address")
        self.assertFound(lines, "pull request title, line 1", "an EC2 instance ID")
        self.assertFound(lines, "pull request body, line 3", "an AWS account ID")
        self.assertFound(lines, "branch name, line 1", "an EC2 resource ID")
        self.assertEqual(len(lines), 4)

    def test_for_dependabot_only_the_files_are_read(self):
        self.repo.add("go.sum", f"example.com/x v1.0.0 h1:abc=\nhost {PRIVATE}\n")
        base = self.repo.commit()
        head = self.repo.commit(f"build(deps): bump x\n\nBumps x to {PUBLIC}.\n")
        event = pull_request(base, head, title=f"build(deps): bump x to {PUBLIC}", body=f"Notes: {ACCOUNT}",
                             author=DEPENDABOT)
        lines = self.problems(check, event)
        self.assertEqual(len(lines), 1)
        self.assertFound(lines, "go.sum:2", "an IPv4 address")


if __name__ == "__main__":
    unittest.main()
