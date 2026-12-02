# How the checks work

Every repository of Clouddecks runs the same checks, from this repository. This page says
what each check reads, when it runs, how to run it yourself, and what it cannot do.

## Where everything is

| What | Where |
|---|---|
| The gates every repository runs | [.github/workflows/gates.yml](../../.github/workflows/gates.yml) |
| Code scanning for the Go repositories | [.github/workflows/go-code-scanning.yml](../../.github/workflows/go-code-scanning.yml) |
| This repository's own tests | [.github/workflows/self-test.yml](../../.github/workflows/self-test.yml) |
| The scripted gates and their tests | [gates](../../gates) |
| One small action per tool, with the tool's pin | [.github/actions](../../.github/actions) |

A repository calls a workflow pinned by commit SHA. The workflow loads the scripts and the
actions with GitHub's self-repository form (`uses: $/...`), which resolves to this
repository at that same commit. One SHA therefore fixes the workflow, the scripts and the
version of every tool.

## When they run

- On every pull request, and again when its title or body is edited.
- On `main` after every merge, once a week and by hand. The weekly run catches what
  changes without a commit, such as a vulnerability published for an action in use.

## The gates

| Gate | What it refuses |
|---|---|
| actionlint | A workflow with an error: wrong syntax, an unknown key or input, a script that shellcheck or pyflakes faults. |
| zizmor | A workflow or action with a security problem, at zizmor's strictest setting: an unpinned action, a value from a pull request expanded into a script, a token that is kept or too wide, and what GitHub knows about the actions in use. |
| gitleaks | A secret anywhere in the history. A secret stays in a public history after a later commit removes it. |
| ASCII | A character outside ASCII in a tracked file or its path, in a commit message of the pull request, in its title, body or branch name. |
| Conventional Commits | A commit whose subject is not `type(scope): subject` with a listed type, has more than 72 characters, is not followed by a blank line, or has no body. The title follows the same subject rule. Merge commits are skipped. Where the repository names the email addresses its commits may carry, a commit with another author or committer address is refused too, and the address is not printed. |
| File hygiene | See [File hygiene](#file-hygiene). |
| Links | A link in a Markdown file that names no tracked file or folder, or a `#fragment` that is not a heading of the Markdown file it points to. |
| Real data | See [Real data](#real-data). |
| Dependency review | A dependency added by the pull request that has a known vulnerability, whatever its severity and whether it ships or only builds and tests. |

ASCII, Conventional Commits, File hygiene, Links and Real data are scripts of this
repository. Each one's file in [gates](../../gates) starts with its exact rules.

### File hygiene

For every tracked path:

- it is valid on Windows: no reserved name, no forbidden character, no name ending in a
  dot or a space, at most 200 characters;
- no other path, and no folder on the way to it, differs from it only in letter case;
- it is not a symbolic link or a submodule;
- it is not larger than 500 KiB;
- if it is marked executable, it starts with a `#!` line;
- if `.gitattributes` declares it binary, its content is binary. The other gates do not
  read a binary file, so text must not hide behind the word.

For every file that `.gitattributes` does not declare binary:

- its content is not binary;
- it uses LF line endings and ends with exactly one newline;
- no line ends in white space;
- it has no control characters besides the tab and the newline;
- it has no merge conflict markers;
- a YAML file has no tabs.

The gate reads git's own copy of each file, so the line endings a checkout produces
cannot hide anything. It repeats what the commit hooks check, because the hooks run only
where someone installed them.

### Real data

CONTRIBUTING.md forbids data of a real cloud account and lists the examples to use. The
gate looks for the shapes such data has and accepts only those examples:

- a 12-digit AWS account ID, which also covers an ARN;
- an access key ID or another AWS unique ID;
- an EC2 instance ID and the other EC2 resource IDs;
- an IPv4 address outside loopback, the documentation ranges and the other ranges that
  cannot belong to an account;
- a host name that AWS gives to one account's resource: a database or load balancer
  endpoint, an EC2 public or internal name, an access portal and so on.

It reads the tracked paths and files and the commit messages, title, body and branch name
of a pull request. What it finds is printed masked, so the log does not repeat it. It does not
read issues or comments, and it does not know IPv6 addresses.

A real value that reaches a public repository stays in its history. The gate is the last
line, not the first: the rule in CONTRIBUTING.md comes before it.

## Settings of a repository

A repository can adjust three gates in `.github/gates.toml`. The file is part of the
repository, so a change to it is reviewed like any other.

```toml
[commits]
# The email addresses a commit may carry; an entry that starts with @ names a domain.
emails = ["@users.noreply.github.com", "noreply@github.com"]

[hygiene]
large-file-kib = 500               # the size limit
large-files = ["build/icon.icns"]  # paths allowed above the limit
symbolic-links = ["docs/latest"]   # symbolic links allowed

[real-data]
allow = ["<a value that only looks real>"]
```

`emails` keeps a private or work address out of a public history: with it, every commit
of a pull request must carry one of the listed addresses. `allow` is for a value with the
shape of real data that is not: a four-part version
number reads like an address. An entry that no file uses any more must be removed, and so
must a path on a list that is gone.

## What Dependabot's pull requests are spared

Dependabot writes its pull requests from the names, versions and release notes of other
projects. For a pull request that GitHub says Dependabot opened:

- the ASCII gate does not read the body;
- the Conventional Commits gate accepts a subject longer than 72 characters, but still
  requires the form and a listed type;
- the Real data gate reads the files only.

Everything else applies to it as to any pull request.

## Code scanning

[go-code-scanning.yml](../../.github/workflows/go-code-scanning.yml) runs on every pull
request, on `main` after every merge and once a week:

| Job | What it does |
|---|---|
| CodeQL | The security-extended queries for Go and for the other languages the repository names. On a pull request CodeQL reports what the changed lines add; on `main` it reads everything. A ruleset blocks a pull request that adds an alert. |
| gosec | Fails on any finding. A finding that is not a defect gets a `#nosec` note with its rule and its reason, on the line above. |
| govulncheck | Fails when the code calls a function with a known vulnerability, in a module it needs or in the Go standard library of its toolchain. |

The Go code is analyzed for the operating system the caller names. Hopdeck is analyzed
for Windows: its window framework needs cgo and GUI libraries to build for Linux, and
neither to build for Windows.

## This repository's own tests

A gate that is wrong lets through what it should stop, so the gates are tested like any
other code. Every rule has a test that plants what it must find, and the tests are
checked by the gates too: a test puts together what it plants when it runs, so its source
holds nothing a gate would refuse.

```
python -m unittest discover -s gates -p "test_*.py"
python -m unittest discover -s scripts -p "test_*.py"
```

The Python code is linted with ruff, by the rules of [ruff.toml](../../ruff.toml).

## Running a gate by hand

From the root of any repository, with a checkout of this one next to it:

```
python ../clouddecks/gates/run.py hygiene
```

The gates are `ascii`, `commits`, `hygiene`, `links` and `real-data`. They read what is
staged, so stage a change before checking it. By hand a gate reads the repository only;
the commits and the text of a pull request are read in a workflow run. They need Python
3.11 or later and git, and nothing else.

## Pins

| What | How it is pinned | Where |
|---|---|---|
| An action | by commit SHA | the workflow or action that uses it |
| actionlint, zizmor, gitleaks, gosec, ruff | by image digest | the `Dockerfile` next to its action; the file is a pin and is never built |
| govulncheck | by version, with the checksums of everything it is built from | the `go.mod` and `go.sum` next to its action |
| The shared workflows, in another repository | by commit SHA | that repository's workflow |

The pins are written in files that an update tool can read. After a change here, the
other repositories move their pin to the new commit in a pull request of their own, and
that pull request runs the changed checks.

## What merging requires

The `main` branch of each repository has a ruleset: a pull request, signed commits, a
merge commit, the branch up to date with `main`, and every gate passed. Each required
check is tied to GitHub Actions, so nothing else can report it. Nobody can bypass the
ruleset, the owner included. In addition, GitHub refuses to run a workflow that uses an
action not pinned to a full commit SHA.

## What the checks cannot do

- A pull request can change the workflows that check it, and required checks cannot
  prevent that on a personal account. The maintainer reviews every change under
  `.github`, and a workflow of an outside contributor does not run before the maintainer
  approves it.
- Links to other sites are not followed: a gate that depends on other sites fails for
  reasons no pull request can fix.
- The gates read repositories and pull requests. Issues, comments and release notes are
  covered by the rules in CONTRIBUTING.md only.

## Adding a gate

1. Write the check in [gates](../../gates), with a test for every rule that plants what
   the rule must find, and add it to `run.py`.
2. Add a job to [gates.yml](../../.github/workflows/gates.yml), with its own name.
3. Describe it on this page.
4. After the merge, move the other repositories' pins, then add the job's name to the
   required checks of every ruleset.
