"""The real-data gate: nothing from a real cloud account reaches a repository.

CONTRIBUTING.md: issues, pull requests, commits, fixtures, test data, screenshots,
recordings and logs never contain a real AWS account ID, access key, instance ID, host
name, IP address or ARN, and it lists the examples to use instead. This gate looks for the
shapes those values have and accepts only the documented examples:

- a 12-digit account ID (which also covers an ARN, since an ARN carries one);
- an access key ID or another AWS unique ID (AKIA..., ASIA..., AROA... and so on);
- an EC2 instance ID and the other EC2 resource IDs (vpc-, subnet-, sg- and so on);
- an IPv4 address outside loopback, the documentation ranges and the other ranges that
  cannot belong to an account;
- a host name that AWS gives to one account's resource (an RDS endpoint, a load
  balancer, an EC2 public or internal name, an access portal and so on).

It reads the tracked paths, the files that are not declared binary and, for a pull request,
its commit messages, title, body and branch name. For a pull request that Dependabot opened
only the files are read: its text is made from other projects' package data.

What it finds is printed masked, so the log does not repeat the value.

A value that only looks like one of these (a four-part version number reads like an
address) is allowed by listing it in .github/gates.toml, where a review sees it:

    [real-data]
    allow = ["<the value>"]
"""
from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass

from gatelib import CONFIG_PATH, Event, Repo, Report, count, looks_binary, shown

TITLE = "Real data"
FIX = ("Replace each value with the documented example (CONTRIBUTING.md, 'Never put real account "
       "data anywhere'), or list a value that only looks real in [real-data] allow of "
       ".github/gates.toml. A real value that was pushed stays in the history: tell the maintainer.")
SETTINGS = {"allow": list}
PER_SOURCE = 3

# The documented examples of CONTRIBUTING.md. A test keeps the two in step.
EXAMPLE_ACCOUNT = "123456789012"
EXAMPLE_KEY = "AKIAIOSFODNN7" + "EXAMPLE"
EXAMPLE_INSTANCE = "i-1234567890abcdef0"
EXAMPLE_PORTAL = "example.awsapps.com"

# Ranges an address of a real account cannot be in: "this network", loopback, link-local,
# the three documentation ranges, and multicast with everything above it (which holds the
# netmasks and the broadcast address).
NOT_AN_ACCOUNT = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "192.0.2.0/24", "198.51.100.0/24",
    "203.0.113.0/24", "224.0.0.0/3")]


def _harmless_address(text: str) -> bool:
    try:
        address = ipaddress.IPv4Address(text)
    except ValueError:
        return True  # not an address at all: a version number with a part above 255
    return any(address in network for network in NOT_AN_ACCOUNT)


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern
    harmless: Callable[[str], bool]


def _only(*examples: str) -> Callable[[str], bool]:
    lowered = {example.lower() for example in examples}
    return lambda found: found.lower() in lowered


_LABELS = r"(?:[a-z0-9-]+\.)+"
_OCTETS = r"[0-9]{1,3}(?:-[0-9]{1,3}){3}"
RULES = [
    # Twelve digits standing alone. The commit part of a Go pseudo-version is twelve hex
    # digits after a 14-digit time stamp and a hyphen, and is left alone.
    Rule("an AWS account ID",
         re.compile(r"(?<![0-9A-Za-z])(?<![0-9]{14}-)[0-9]{12}(?![0-9A-Za-z])"),
         _only(EXAMPLE_ACCOUNT)),
    Rule("an AWS access key ID or unique ID",
         re.compile(r"(?<![0-9A-Za-z])(?:AKIA|ASIA|AIDA|AROA|AGPA|ANPA|ANVA|AIPA|ABIA|ACCA|APKA)"
                    r"[A-Z0-9]{16}(?![0-9A-Za-z])"),
         _only(EXAMPLE_KEY)),
    Rule("an EC2 instance ID",
         re.compile(r"(?<![0-9A-Za-z])i-(?:[0-9a-f]{17}|[0-9a-f]{8})(?![0-9A-Za-z])"),
         _only(EXAMPLE_INSTANCE)),
    Rule("an EC2 resource ID",
         re.compile(r"(?<![0-9A-Za-z])(?:vpc|subnet|sg|eni|vol|ami|snap|igw|rtb|nat|eipalloc|eipassoc"
                    r"|vpce|acl|tgw|pcx|lt|cgw|vgw|dopt)-(?:[0-9a-f]{17}|[0-9a-f]{8})(?![0-9A-Za-z])"),
         _only()),
    Rule("an IPv4 address",
         re.compile(r"(?<![0-9vV])(?<![0-9]\.)(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9])(?!\.[0-9])"),
         _harmless_address),
    Rule("a host name of one AWS account's resource",
         re.compile(r"(?<![a-z0-9.-])(?:"
                    + _LABELS + r"(?:rds|cache|elb|es|elasticbeanstalk)\.amazonaws\.com"
                    + "|" + _LABELS + r"execute-api\.[a-z0-9-]+\.amazonaws\.com"
                    + "|" + _LABELS + r"s3[.-]?[a-z0-9-]*\.amazonaws\.com"
                    + "|ec2-" + _OCTETS + r"\.[a-z0-9.-]*amazonaws\.com"
                    + "|ip-" + _OCTETS + r"\.[a-z0-9.-]*internal"
                    + r"|[a-z0-9-]+\.awsapps\.com"
                    + r"|[a-z0-9-]+\.cloudfront\.net"
                    + r")(?![a-z0-9-])", re.IGNORECASE),
         _only(EXAMPLE_PORTAL)),
]


def masked(value: str) -> str:
    """The value with its middle hidden, so a log does not repeat it."""
    if len(value) <= 4:
        return "*" * len(value)
    return value[:2] + "*" * (len(value) - 4) + value[-2:]


def findings(text: str, allowed: set[str]) -> list[tuple[int, Rule, str]]:
    """The values in text that look real: (line number, rule, value), in reading order."""
    found = []
    for rule in RULES:
        for match in rule.pattern.finditer(text):
            value = match.group(0)
            if value in allowed or rule.harmless(value):
                continue
            found.append((text.count("\n", 0, match.start()) + 1, rule, value))
    return sorted(found, key=lambda item: item[0])


def _report(report: Report, text: str, allowed: set[str], used: set[str], *,
            path: str | None = None, where: str | None = None) -> None:
    if path != CONFIG_PATH:  # the settings file names every allowed value: that is not a use
        for rule in RULES:
            used.update(match.group(0) for match in rule.pattern.finditer(text) if match.group(0) in allowed)
    found = findings(text, allowed)
    for line, rule, value in found[:PER_SOURCE]:
        problem = f"{rule.name} that is not a documented example ({masked(value)})"
        if path is not None:
            report.add(problem, path=path, line=line)
        else:
            report.add(problem, where=f"{where}, line {line}")
    if len(found) > PER_SOURCE:
        more = f"{count(len(found) - PER_SOURCE, 'more value')} like these"
        if path is not None:
            report.add(more, path=path)
        else:
            report.add(more, where=where)


def check(repo: Repo, event: Event) -> tuple[Report, str]:
    report = Report(TITLE, FIX)
    allowed = set(repo.config("real-data", SETTINGS).get("allow", []))
    used: set[str] = set()

    for entry in repo.tracked():
        hidden = entry.path
        found = findings(entry.path, allowed)
        for _, _, value in found:
            hidden = hidden.replace(value, masked(value))
        for _, rule, value in found:  # the path is printed with the value masked, like the value
            report.add(f"the path holds {rule.name} that is not a documented example ({masked(value)})",
                       where=shown(hidden, 300))
    files = [(entry, data) for entry, data in repo.text_files() if not looks_binary(data)]
    for entry, data in files:
        _report(report, data.decode("latin-1"), allowed, used, path=entry.path)
    checked = f"{len(files)} files"
    if event.pull_request is not None and not event.by_dependabot:
        commits = repo.pull_request_commits(event)
        for commit in commits:
            _report(report, commit.message.decode("latin-1"), allowed, used, where=f"commit {commit.sha[:12]}")
        _report(report, event.title, allowed, used, where="pull request title")
        _report(report, event.body, allowed, used, where="pull request body")
        _report(report, event.branch, allowed, used, where="branch name")
        checked += f", {len(commits)} commit messages and the pull request's own text"
    for unused in sorted(allowed - used):
        report.add("allowed in [real-data] but found nowhere: remove it from the list",
                   where=f".github/gates.toml: {masked(unused)}")
    return report, f"{checked} hold nothing that looks like real account data."
