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

## A pull request is read twice

A pull request is merged with a merge commit, so each of its commits stays in the
history. A file that one commit adds and the next removes is gone from the files, but not
from the repository. The gates that guard what a repository holds (ASCII, Real data and
the size limit of File hygiene) therefore read two things:

- the tree the pull request would leave on `main`;
- every file version and every new path that its commits add on the way there.

A finding in a commit cannot be fixed by another commit. The commit has to be rewritten
(`git rebase`), and when the value was real it is already public: tell the maintainer.

## The gates

| Gate | What it refuses |
|---|---|
| actionlint | A workflow with an error: wrong syntax, an unknown key or input, a script that shellcheck or pyflakes faults. |
| zizmor | A workflow or action with a security problem, at zizmor's strictest setting: an unpinned action, a pin that is not a tagged release, a value from a pull request expanded into a script, a token that is kept or too wide, and what GitHub knows about the actions in use. |
| gitleaks | A secret anywhere in the history. See [gitleaks](#gitleaks). |
| ASCII | A character outside ASCII in a tracked file, its path or the target of a symbolic link; in a file version or a path that a commit of the pull request adds; in a commit message, the title, the body or the branch name. In those last four, a control character too. |
| Conventional Commits | See [Conventional Commits](#conventional-commits). |
| File hygiene | See [File hygiene](#file-hygiene). |
| Links | A link in a Markdown file that names no tracked file or folder, or a `#fragment` that is not a heading of the Markdown file it points to. Code and comments are not read, and links to other sites are not followed. |
| Real data | See [Real data](#real-data). |
| Dependency review | A dependency added by the pull request that has a known vulnerability, whatever its severity and whether it ships or only builds and tests. |

ASCII, Conventional Commits, File hygiene, Links and Real data are scripts of this
repository. Each one's file in [gates](../../gates) starts with its exact rules.

### gitleaks

gitleaks scans the whole history with its own default rules. A repository cannot change
that from the inside:

- the rules are passed to gitleaks explicitly, from
  [gitleaks.toml](../../.github/actions/gitleaks/gitleaks.toml) next to the action;
- a `gitleaks:allow` comment in a file silences nothing;
- a repository that holds a `.gitleaksignore` or a `.gitleaks.toml` of its own is
  refused, because gitleaks would obey the first whatever it is told.

An exception that a repository needs is added to the shared file, where every
repository's review sees it.

### Conventional Commits

For every commit of a pull request:

- the subject is `type(scope): subject` with a listed type and a lowercase scope, and has
  at most 72 characters;
- a blank line follows, and then a body that says why. A line that only names an issue or
  carries a trailer (`Refs #12`, `Signed-off-by: ...`) is not a body;
- the message holds no marker that makes GitHub skip workflow runs.

A commit with more than one parent may instead carry the subject git or GitHub gives a
merge (`Merge branch ...`), and then needs no body. Any other subject is held to the
rules, so a commit cannot dodge them by naming two parents. The title of the pull request
follows the subject rule too, because the merge commit carries it.

Where the repository names the email addresses its commits may carry, a commit with
another author or committer address is refused, merges included. The address is not
printed.

### File hygiene

For every tracked path:

- it is valid on Windows: no reserved name, no forbidden character, no name ending in a
  dot or a space, at most 200 characters;
- no other path, and no folder on the way to it, differs from it only in letter case;
- it is not a symbolic link or a submodule;
- it is not larger than 500 KiB;
- if it is marked executable, it starts with a `#!` line;
- if `.gitattributes` declares it binary, it is binary: it starts the way a file of its
  kind starts, and it is not mostly text. The other gates read a binary file less
  closely, so text must not hide behind the word.

For every file that `.gitattributes` does not declare binary:

- its content is not binary;
- it uses LF line endings and ends with exactly one newline;
- no line ends in white space;
- it has no control characters besides the tab and the newline;
- it has no merge conflict markers;
- a YAML file has no tabs.

The size limit and the path rules also hold for what the commits of a pull request add.
White space in a version that a later commit corrects is not held against it.

The gate reads git's own copy of each file, so the line endings a checkout produces
cannot hide anything. It repeats what commit hooks usually check, because hooks run only
where someone installed them.

### Real data

CONTRIBUTING.md forbids data of a real cloud account and lists the examples to use. The
gate looks for the shapes such data has and accepts only those examples:

- a 12-digit AWS account ID, bare or in the three groups the console shows. An ARN that
  carries an account ID is caught by it;
- an access key ID or another AWS unique ID;
- an instance ID, the other EC2 resource IDs, and the IDs of an access portal's instance,
  directory and permission sets;
- an IPv4 address outside loopback, the documentation ranges and the other ranges that
  cannot belong to an account, also in the form AWS writes into a host name
  (`ip-192-0-2-10`);
- a host name that AWS gives to one account's resource: a database or load balancer
  endpoint, an access portal and so on.

A line is also read with its percent escapes decoded. Four numbers of which the last three
are zero are a version or the number of a network, not a host, and are let through.

In the tree it reads every path and every file, binary or not, and the targets of
symbolic links. For a pull request it also reads what its commits add, and its commit
messages, title, body and branch name. What it finds is printed masked, the path
included, so the log does not repeat it.

It does not read issues or comments, and it does not know IPv6 addresses, the names of
buckets, or what a picture shows. A real value that reaches a public repository stays in
its history. The gate is the last line, not the first: the rule in CONTRIBUTING.md comes
before it.

## Settings of a repository

A repository can adjust three gates in `.github/gates.toml`. The file is part of the
repository, so a change to it is reviewed like any other. A section or a setting that the
gates do not know stops them: a misspelled name must not switch a rule off without a
word.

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
shape of real data that is not, such as a number of twelve digits that is a size. An
entry must be in use: when no tracked file or path holds the value any more, it has to
leave the list, and so does a path on a list that is gone.

## What Dependabot's pull requests are spared

Dependabot writes its pull requests from the names, versions and release notes of other
projects. For a pull request that GitHub says Dependabot opened:

- the ASCII gate does not read the body;
- the Conventional Commits gate accepts a subject longer than 72 characters, but still
  requires the form and a listed type;
- the Real data gate does not read the commit messages, the title, the body or the
  branch name.

Everything else applies to it as to any pull request, the files it changes included.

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
staged, so stage a change before checking it. By hand a gate reads the tree only; the
commits and the text of a pull request are read in a workflow run. They need Python 3.11
or later and git, and nothing else.

## Pins

| What | How it is pinned | Where |
|---|---|---|
| An action | by commit SHA | the workflow or action that uses it |
| actionlint, zizmor, gitleaks, gosec, ruff | by image digest | the `Dockerfile` next to its action; the file is a pin and is never built |
| govulncheck | by version, with the checksums of everything it is built from | the `go.mod` and `go.sum` next to its action |
| The shared workflows, in another repository | by the commit SHA of a tagged version of this repository | that repository's workflow |

The pins are written in files that an update tool can read. After a change here, this
repository gets a new version tag, the other repositories move their pin to it in a pull
request of their own, and that pull request runs the changed checks.

## Versions

A version of this repository is a signed tag on `main`, `vMAJOR.MINOR.PATCH`, and it
versions what the other repositories call: the shared workflows with their gates, actions
and pins.

- MAJOR: a pull request that passed could now fail (a new gate or a stricter rule), or a
  workflow changed what its callers must pass.
- MINOR: something was added that no caller has to react to.
- PATCH: a fix, or a tool moved to a newer pin.

The other repositories pin the commit a tag names, with the tag in a comment, so the pin
is a release that a reader can look up and an update tool can follow. Only the owner can
create or delete a version tag.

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
- A gate fails after a push. What a pull request held is public by then; the gates keep
  it out of `main`, not out of sight.
- Links to other sites are not followed: a gate that depends on other sites fails for
  reasons no pull request can fix.
- The gates read repositories and pull requests. Issues, comments and release notes are
  covered by the rules in CONTRIBUTING.md only.

## Adding a gate

1. Write the check in [gates](../../gates), with a test for every rule that plants what
   the rule must find, and add it to `run.py`.
2. Add a job to [gates.yml](../../.github/workflows/gates.yml), with its own name.
3. Describe it on this page.
4. After the merge, tag a new version, move the other repositories' pins, then add the
   job's name to the required checks of every ruleset.
