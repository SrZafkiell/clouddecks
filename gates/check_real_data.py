"""The real-data gate: nothing from a real cloud account reaches a repository.

CONTRIBUTING.md: issues, pull requests, commits, fixtures, test data, screenshots,
recordings and logs never contain a real AWS account ID, access key, instance ID, host
name, IP address or ARN, and it lists the examples to use instead. This gate looks for the
shapes those values have and accepts only the documented examples:

- a 12-digit account ID, bare or in the three groups the console shows. An ARN that
  carries an account ID is caught by it; an ARN without one, such as a bucket's, is not;
- an access key ID or another AWS unique ID (AKIA..., ASIA..., AROA... and so on);
- an instance ID, the other EC2 resource IDs (vpc-, subnet-, sg- and so on) and the IDs
  of an access portal's instance, directory and permission sets;
- an IPv4 address outside loopback, the documentation ranges and the other ranges that
  cannot belong to an account, also in the form AWS writes into a host name
  (ip-192-0-2-10, ec2-...);
- a host name that AWS gives to one account's resource (a database endpoint, a load
  balancer, an access portal and so on).

A line is also read with its percent escapes decoded, as a link would carry it.

In the tree under check it reads every path and every file, binary or not, and the
targets of symbolic links. For a pull request it also reads every file version and every
new path its commits add, even one that a later commit removes again (with a merge
commit, each of those commits stays in the history), and its commit messages, title,
body and branch name. For a pull request that Dependabot opened, its text is not read:
it is made from other projects' package data.

What it finds is printed masked, so the log does not repeat the value.

A value that only looks like one of these (a four-part version number reads like an
address) is allowed by listing it in .github/gates.toml, where a review sees it. An entry
must be in use: a value that no tracked file or path holds any more has to leave the list.

    [real-data]
    allow = ["<the value>"]
"""
from __future__ import annotations

import ipaddress
import re
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass

from gatelib import CONFIG_PATH, Event, Repo, Report, count, shown

TITLE = "Real data"
FIX = ("Replace each value with the documented example (CONTRIBUTING.md, 'Never put real account "
       "data anywhere'), or list a value that only looks real in [real-data] allow of "
       ".github/gates.toml. A finding in a commit means the commit must be rewritten (git rebase): "
       "it would stay in the history. A real value that was pushed is public: tell the maintainer.")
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


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern
    harmless: Callable[[re.Match], bool]


def _only(*examples: str) -> Callable[[re.Match], bool]:
    lowered = {example.lower() for example in examples}
    return lambda match: match.group(0).lower() in lowered


def _example_account(match: re.Match) -> bool:
    return match.group(0).replace("-", "") == EXAMPLE_ACCOUNT


def _harmless_address(match: re.Match) -> bool:
    """True for four numbers that are not an address, or an address no account can have."""
    octets = [int(part) for part in match.group(1, 2, 3, 4)]
    if any(octet > 255 for octet in octets):
        return True  # a version number with a part above 255
    if octets[1:] == [0, 0, 0]:
        return True  # 6.0.0.0 is a version or the number of a network, never a host
    address = ipaddress.IPv4Address(".".join(str(octet) for octet in octets))
    return any(address in network for network in NOT_AN_ACCOUNT)


_LABELS = r"(?:[a-z0-9-]+\.)+"
_OCTET = r"([0-9]{1,3})"
RULES = [
    # Twelve digits standing alone. The commit part of a Go pseudo-version is twelve hex
    # digits after a 14-digit time stamp and a hyphen, and is left alone.
    Rule("an AWS account ID",
         re.compile(r"(?<![0-9A-Za-z])(?<![0-9]{14}-)[0-9]{12}(?![0-9A-Za-z])"),
         _example_account),
    Rule("an AWS account ID",
         re.compile(r"(?<![0-9A-Za-z-])[0-9]{4}-[0-9]{4}-[0-9]{4}(?![0-9A-Za-z-])"),
         _example_account),
    Rule("an AWS access key ID or unique ID",
         re.compile(r"(?<![0-9A-Za-z])(?:AKIA|ASIA|AIDA|AROA|AGPA|ANPA|ANVA|AIPA|ABIA|ACCA|APKA)"
                    r"[A-Z0-9]{16}(?![0-9A-Za-z])"),
         _only(EXAMPLE_KEY)),
    Rule("an instance ID",
         re.compile(r"(?<![0-9A-Za-z])m?i-(?:[0-9a-f]{17}|[0-9a-f]{8})(?![0-9A-Za-z])"),
         _only(EXAMPLE_INSTANCE)),
    Rule("an AWS resource ID",
         re.compile(r"(?<![0-9A-Za-z])(?:(?:vpc|subnet|sg|eni|vol|ami|snap|igw|rtb|nat|eipalloc|eipassoc"
                    r"|vpce|acl|tgw|pcx|lt|cgw|vgw|dopt)-(?:[0-9a-f]{17}|[0-9a-f]{8})"
                    r"|ssoins-[0-9a-f]{16}|ps-[0-9a-f]{16}|d-[0-9a-f]{10})(?![0-9A-Za-z])"),
         _only()),
    # Not after "v", and not as the tail or the head of a longer run of numbers.
    Rule("an IPv4 address",
         re.compile(r"(?<![0-9vV])(?<![0-9]\.)" + r"\.".join([_OCTET] * 4)
                    + r"(?![0-9])(?!\.[0-9])"),
         _harmless_address),
    Rule("an IPv4 address in a host name",
         re.compile(r"(?<![0-9A-Za-z])(?:ip|ec2)-" + "-".join([_OCTET] * 4) + r"(?![0-9])"),
         _harmless_address),
    Rule("a host name of one AWS account's resource",
         re.compile(r"(?<![a-z0-9.-])(?:"
                    + _LABELS + r"(?:rds|cache|elb|es)\.amazonaws\.com"
                    + "|" + _LABELS + r"execute-api\.[a-z0-9-]+\.amazonaws\.com"
                    + "|" + _LABELS + r"s3[.-]?[a-z0-9-]*\.amazonaws\.com"
                    + "|" + _LABELS + r"elasticbeanstalk\.com"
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
    for number, line in enumerate(text.split("\n"), 1):
        readings = [line]
        if "%" in line:
            decoded = urllib.parse.unquote(line, errors="replace")
            if decoded != line:
                readings.append(decoded)
        seen: set[str] = set()
        for reading in readings:
            for rule in RULES:
                for match in rule.pattern.finditer(reading):
                    value = match.group(0)
                    if value in allowed or value in seen or rule.harmless(match):
                        continue
                    seen.add(value)
                    found.append((number, rule, value))
    return found


def hidden(path: str, allowed: set[str]) -> tuple[str, bool]:
    """The path with every value that looks real masked, and whether it held one."""
    values = [value for _, _, value in findings(path, allowed)]
    for value in values:
        path = path.replace(value, masked(value))
    return shown(path, 300), bool(values)


def _report(report: Report, text: str, allowed: set[str], *, path: str | None = None,
            where: str | None = None, lines: bool = True) -> None:
    """Adds what looks real in text. Give path for a file of the tree whose path is clean,
    or where for anything else."""
    found = findings(text, allowed)
    for line, rule, value in found[:PER_SOURCE]:
        problem = f"{rule.name} that is not a documented example ({masked(value)})"
        if path is not None:
            report.add(problem, path=path, line=line if lines else None)
        else:
            report.add(problem, where=f"{where}, line {line}" if lines else where)
    if len(found) > PER_SOURCE:
        more = f"{count(len(found) - PER_SOURCE, 'more value')} like these"
        if path is not None:
            report.add(more, path=path)
        else:
            report.add(more, where=where)


def check(repo: Repo, event: Event) -> tuple[Report, str]:
    report = Report(TITLE, FIX)
    allowed = set(repo.config("real-data", SETTINGS).get("allow", []))

    tracked = repo.tracked()
    contents = []
    for entry in tracked:
        place, dirty = hidden(entry.path, allowed)
        for _, rule, value in findings(entry.path, allowed):
            report.add(f"the path holds {rule.name} that is not a documented example ({masked(value)})", where=place)
        if entry.mode == "160000":
            continue
        data = repo.blob(entry).decode("latin-1")
        contents.append((entry.path, data))
        # A file is read whatever .gitattributes says of it. Lines mean nothing in a binary
        # file, and a path that holds a value is never printed in the clear.
        text_like = "\0" not in data[:8000]
        if dirty:
            _report(report, data, allowed, where=place, lines=text_like)
        else:
            _report(report, data, allowed, path=entry.path, lines=text_like)

    checked = count(len(contents), "file")
    if event is not None and event.pull_request is not None:
        added = [item for item in repo.pull_request_introduced(event) if not item.in_tree]
        for item in added:
            place, _ = hidden(item.path, allowed)
            where = f"commit {item.commit[:12]}, {place}"
            if item.new_path:
                for _, rule, value in findings(item.path, allowed):
                    report.add(f"the path holds {rule.name} that is not a documented example ({masked(value)})",
                               where=where)
            if item.new_content:
                data = repo.content(item.oid).decode("latin-1")
                _report(report, data, allowed, where=where, lines="\0" not in data[:8000])
        checked += f", {count(len(added), 'earlier file version')}"
        if not event.by_dependabot:
            commits = repo.pull_request_commits(event)
            for commit in commits:
                _report(report, commit.message.decode("latin-1"), allowed, where=f"commit {commit.sha[:12]}")
            _report(report, event.title, allowed, where="pull request title")
            _report(report, event.body, allowed, where="pull request body")
            _report(report, event.branch, allowed, where="branch name")
            checked += f", {count(len(commits), 'commit message')} and the pull request's own text"

    # An allowed value must be in use: in a tracked file other than the settings, or a path.
    for value in sorted(allowed):
        if not any(value in path or (path != CONFIG_PATH and value in data) for path, data in contents):
            report.add("allowed in [real-data] but no tracked file or path holds it: remove it from the list",
                       where=f"{CONFIG_PATH}: {masked(value)}")
    return report, f"{checked} hold nothing that looks like real account data."
