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
    hidden,
    masked,
)
from gatelib import DEPENDABOT
from testlib import GateTest, pull_request

ACCOUNT = "4" * 4 + "5" * 4 + "6" * 4
GROUPED = "-".join(["4" * 4, "5" * 4, "6" * 4])
KEY = "AKIA" + "Q7" * 8
ROLE = "AROA" + "Z" * 16
INSTANCE = "i-" + "0a" * 8 + "f"
MANAGED = "mi-" + "0a" * 8 + "f"
OLD_INSTANCE = "i-" + "1b" * 4
GROUP = "sg-" + "9c" * 8 + "d"
PORTAL_INSTANCE = "ssoins-" + "7a" * 8
DIRECTORY = "d-" + "90" * 5
PRIVATE = ".".join(["10", "20", "30", "40"])
PUBLIC = ".".join(["52", "95", "110", "1"])
PRIVATE_NAME = "ip-" + "-".join(["172", "31", "5", "9"])
AWS = "amazon" + "aws.com"
DATABASE = "orders.c9akciq32." + "us-east-1.rds." + AWS
BALANCER = "web-1234567890." + "eu-west-1.elb." + AWS
BUCKET = "my-bucket." + "s3.eu-west-1." + AWS
CACHE = "sessions.abc123." + "0001.use1.cache." + AWS
SEARCH = "search-logs-abc123." + "us-east-1.es." + AWS
GATEWAY = "a1b2c3d4e5." + "execute-api.us-east-1." + AWS
BEANSTALK = "my-env.eba-abcd1234." + "us-east-1.elastic" + "beanstalk.com"
PORTAL = "my-company" + ".awsapps.com"
DISTRIBUTION = "d111111abcdef8" + ".cloudfront.net"
ACCOUNT_RULE = "an AWS account ID"
HOST_RULE = "a host name of one AWS account's resource"


def kinds(text, allowed=()):
    return [(line, rule.name, value) for line, rule, value in findings(text, set(allowed))]


class FindingsTest(unittest.TestCase):
    def test_the_documented_examples_are_accepted(self):
        grouped = "-".join([EXAMPLE_ACCOUNT[:4], EXAMPLE_ACCOUNT[4:8], EXAMPLE_ACCOUNT[8:]])
        text = (f"account {EXAMPLE_ACCOUNT} ({grouped}), key {EXAMPLE_KEY}, instance {EXAMPLE_INSTANCE},\n"
                f"arn:aws:iam::{EXAMPLE_ACCOUNT}:role/Admin, arn%3Aaws%3Aiam%3A%3A{EXAMPLE_ACCOUNT}%3Arole,\n"
                f"https://{EXAMPLE_PORTAL}/start, db.example.internal, 192.0.2.10")
        self.assertEqual(kinds(text), [])

    def test_the_examples_match_contributing(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "CONTRIBUTING.md"), encoding="utf-8") as handle:
            contributing = handle.read()
        for example in (EXAMPLE_ACCOUNT, EXAMPLE_KEY, EXAMPLE_INSTANCE, EXAMPLE_PORTAL):
            self.assertIn(f"`{example}`", contributing)

    def test_an_account_id(self):
        self.assertEqual(kinds(f"id {ACCOUNT}."), [(1, ACCOUNT_RULE, ACCOUNT)])
        self.assertEqual(kinds(f"arn:aws:iam::{ACCOUNT}:role/x")[0][1], ACCOUNT_RULE)
        self.assertEqual(kinds(f"logs-{ACCOUNT}-eu")[0][2], ACCOUNT)
        self.assertEqual(kinds(f'"{ACCOUNT}"')[0][2], ACCOUNT)

    def test_an_account_id_as_the_console_shows_it(self):
        self.assertEqual(kinds(f"Account: {GROUPED}"), [(1, ACCOUNT_RULE, GROUPED)])
        for text in (GROUPED + "-7777", "7777-" + GROUPED, GROUPED.replace("-", " "), "2024-2025"):
            self.assertEqual(kinds(text), [], text)

    def test_an_account_id_behind_percent_escapes(self):
        self.assertEqual(kinds(f"see ?arn=arn%3Aaws%3Aiam%3A%3A{ACCOUNT}%3Arole%2Fx"), [(1, ACCOUNT_RULE, ACCOUNT)])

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
        self.assertEqual(kinds(f"target {INSTANCE}"), [(1, "an instance ID", INSTANCE)])
        self.assertEqual(kinds(f"node-{INSTANCE}.log")[0][2], INSTANCE)
        self.assertEqual(kinds(MANAGED), [(1, "an instance ID", MANAGED)])
        self.assertEqual(kinds(OLD_INSTANCE)[0][1], "an instance ID")
        for value in (GROUP, PORTAL_INSTANCE, DIRECTORY):
            self.assertEqual(kinds(f"in my-{value}."), [(1, "an AWS resource ID", value)], value)
        for text in ("multi-" + "0a" * 8 + "f", INSTANCE + "0", "i-" + "0g" * 8 + "f", "resu" + "lt-" + "1b" * 4,
                     "i-" + "0a" * 5, "ad-" + "90" * 5):
            self.assertEqual(kinds(text), [], text)

    def test_addresses(self):
        self.assertEqual(kinds(f"host {PRIVATE}:3306"), [(1, "an IPv4 address", PRIVATE)])
        self.assertEqual(kinds(f"({PUBLIC})")[0][2], PUBLIC)
        self.assertEqual(kinds(f"It moved to {PRIVATE}.")[0][2], PRIVATE)
        self.assertEqual(kinds(f"http://{PRIVATE}/health")[0][2], PRIVATE)
        padded = ".".join(["10", "020", "030", "040"])
        self.assertEqual(kinds(padded), [(1, "an IPv4 address", padded)])
        harmless = ("127.0.0.1", "0.0.0.0", "0.1.0.0", "192.0.2.10", "198.51.100.7", "203.0.113.25",
                    "169.254.169.254", "255.255.255.0", "224.0.0.251",
                    "1.2.896.0", "1.2.814.0", "v" + PRIVATE, PRIVATE + ".5", "1." + PRIVATE, "release 1.84.3",
                    "Chrome/" + ".".join(["120", "0", "0", "0"]), 'version="' + ".".join(["6", "0", "0", "0"]) + '"',
                    ".".join(["10", "0", "0", "0"]) + "/8")
        for text in harmless:
            self.assertEqual(kinds(text), [], text)

    def test_addresses_in_the_names_aws_gives(self):
        rule = "an IPv4 address in a host name"
        self.assertEqual(kinds(f"[ec2-user@{PRIVATE_NAME} ~]$"), [(1, rule, PRIVATE_NAME)])
        public = "ec2-" + "-".join(["52", "95", "110", "1"])
        self.assertEqual(kinds(f"{public}.compute-1.{AWS}")[0][2], public)
        for text in ("ip-127-0-0-1", "ec2-203-0-113-25.compute-1." + AWS, "zip-" + PRIVATE.replace(".", "-"),
                     "ip-1-2-3"):
            self.assertEqual(kinds(text), [], text)

    def test_host_names(self):
        for host in (DATABASE, BALANCER, BUCKET, CACHE, SEARCH, GATEWAY, BEANSTALK, PORTAL, DISTRIBUTION):
            self.assertEqual([kind for _, kind, _ in kinds(f"see {host}/path")], [HOST_RULE], host)
        self.assertEqual(kinds(DATABASE.upper())[0][1], HOST_RULE)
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
        self.assertEqual(hidden(f"logs/{ACCOUNT}/{PRIVATE}.txt", set()),
                         ("logs/44********66/10*******40.txt", True))
        self.assertEqual(hidden("docs/plain.md", set()), ("docs/plain.md", False))


class RealDataTest(GateTest):
    def test_a_clean_repository_passes(self):
        self.repo.add("README.md", f"Use {EXAMPLE_ACCOUNT} and {EXAMPLE_INSTANCE}; listen on 127.0.0.1.\n")
        report, passed = check(self.repo, pull_request(self.repo.commit(), self.repo.commit()))
        self.assertTrue(report.ok, report.lines())
        self.assertIn("1 file,", passed)

    def test_a_finding_names_the_line_and_hides_the_value(self):
        self.repo.add("docs/setup.md", f"# Setup\n\nThe account is {ACCOUNT}.\n")
        lines = self.problems(check)
        self.assertEqual(lines, ["docs/setup.md:3: an AWS account ID that is not a documented example (44********66)"])
        self.assertNotIn(ACCOUNT, lines[0])

    def test_many_values_are_summed_up(self):
        self.repo.add("a.txt", "".join(f"10.0.0.{n}\n" for n in range(1, PER_SOURCE + 3)))
        lines = self.problems(check)
        self.assertEqual(len(lines), PER_SOURCE + 1)
        self.assertFound(lines, "a.txt: 2 more values like these")

    def test_a_binary_file_is_read_too(self):
        self.repo.add(".gitattributes", "*.png binary\n")
        self.repo.add("shot.png", b"\x89PNG\r\n\x1a\n\x00\xff" + ACCOUNT.encode() + b"\x00\xfe")
        self.repo.add("blob.dat", b"\x00\x01 " + PRIVATE.encode() + b" \x02")
        lines = self.problems(check)
        self.assertEqual(sorted(lines), [
            "blob.dat: an IPv4 address that is not a documented example (10*******40)",
            "shot.png: an AWS account ID that is not a documented example (44********66)",
        ])

    def test_the_target_of_a_symbolic_link_is_read(self):
        self.repo.add("latest", f"/var/log/{ACCOUNT}/run.log".encode(), mode="120000")
        self.assertEqual(self.problems(check),
                         ["latest:1: an AWS account ID that is not a documented example (44********66)"])

    def test_a_path_is_read_and_never_printed_in_the_clear(self):
        self.repo.add(f"logs/{ACCOUNT}/run.txt", f"connect to {PRIVATE}\n")
        lines = self.problems(check)
        self.assertEqual(lines, [
            "logs/44********66/run.txt: the path holds an AWS account ID that is not a documented example "
            "(44********66)",
            "logs/44********66/run.txt, line 1: an IPv4 address that is not a documented example (10*******40)",
        ])
        self.assertNotIn(ACCOUNT, "".join(lines))

    def test_the_allow_list(self):
        self.repo.add("app.manifest", f'<assemblyIdentity version="{PUBLIC}"/>\n')
        self.assertEqual(len(self.problems(check)), 1)
        self.repo.add(".github/gates.toml", f'[real-data]\nallow = ["{PUBLIC}"]\n')
        self.assertEqual(self.problems(check), [])

    def test_an_allowed_value_may_be_in_a_path(self):
        self.repo.add(f"fixtures/{PUBLIC}.json", "{}\n")
        self.assertEqual(len(self.problems(check)), 1)
        self.repo.add(".github/gates.toml", f'[real-data]\nallow = ["{PUBLIC}"]\n')
        self.assertEqual(self.problems(check), [])

    def test_an_allowed_value_must_be_in_the_repository(self):
        self.repo.add(".github/gates.toml", f'[real-data]\nallow = ["{PUBLIC}"]\n')
        base = self.repo.commit()
        head = self.repo.commit(f"docs: mention it\n\nIt is {PUBLIC}.\n")
        # The pull request's own text does not count: the same tree would fail on main.
        for event in (None, pull_request(base, head, body=f"About {PUBLIC}.")):
            lines = self.problems(check, event)
            self.assertEqual(lines, [".github/gates.toml: 52*******.1: allowed in [real-data] but no tracked file "
                                     "or path holds it: remove it from the list"])

    def test_the_pull_request_is_checked(self):
        base = self.repo.commit()
        head = self.repo.commit(f"fix: point at the host\n\nIt moved to {PRIVATE}.\n")
        event = pull_request(base, head, title=f"fix: use {INSTANCE}", body=f"fine\n\nIn account {ACCOUNT}.",
                             branch="fix/1-" + GROUP)
        lines = self.problems(check, event)
        self.assertFound(lines, f"commit {head[:12]}, line 3", "an IPv4 address")
        self.assertFound(lines, "pull request title, line 1", "an instance ID")
        self.assertFound(lines, "pull request body, line 3", ACCOUNT_RULE)
        self.assertFound(lines, "branch name, line 1", "an AWS resource ID")
        self.assertEqual(len(lines), 4)

    def test_a_version_that_a_later_commit_removes_is_still_in_the_history(self):
        base = self.repo.commit()
        self.repo.add("fixture.txt", f"line one\naccount {ACCOUNT}\n")
        self.repo.add(f"dumps/{PRIVATE}.txt", "fine\n")
        first = self.repo.commit("test: add a fixture\n\nWhy.\n")
        self.repo.remove("fixture.txt")
        self.repo.remove(f"dumps/{PRIVATE}.txt")
        head = self.repo.commit("test: remove the fixture\n\nWhy.\n")
        self.assertEqual(self.problems(check), [])  # the tree alone is clean
        lines = self.problems(check, pull_request(base, head))
        self.assertEqual(sorted(lines), [
            f"commit {first[:12]}, dumps/10*******40.txt: the path holds an IPv4 address that is not a documented "
            "example (10*******40)",
            f"commit {first[:12]}, fixture.txt, line 2: an AWS account ID that is not a documented example "
            "(44********66)",
        ])
        self.assertNotIn(ACCOUNT, "".join(lines))

    def test_for_dependabot_the_text_is_not_read_but_the_files_are(self):
        base = self.repo.commit()
        self.repo.add("go.sum", f"example.com/x v1.0.0 h1:abc=\nhost {PRIVATE}\n")
        self.repo.add("old.lock", f"host {PUBLIC}\n")
        first = self.repo.commit(f"build(deps): bump x\n\nBumps x to {PUBLIC}.\n")
        self.repo.remove("old.lock")
        head = self.repo.commit("build(deps): bump y\n\nBumps y.\n")
        event = pull_request(base, head, title=f"build(deps): bump x to {PUBLIC}", body=f"Notes: {ACCOUNT}",
                             author=DEPENDABOT)
        lines = self.problems(check, event)
        self.assertEqual(sorted(lines), [
            f"commit {first[:12]}, old.lock, line 1: an IPv4 address that is not a documented example (52*******.1)",
            "go.sum:2: an IPv4 address that is not a documented example (10*******40)",
        ])


if __name__ == "__main__":
    unittest.main()
