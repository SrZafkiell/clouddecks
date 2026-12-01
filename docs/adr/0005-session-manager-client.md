# 0005. Session Manager client: a worker process per tunnel

- Status: Accepted
- Date: 2026-12-01
- Step: M04-02 (Hopdeck)
- Decided by: the maintainer

## Context

A Session Manager port forward has two halves. The AWS SDK for Go covers the first, the
StartSession API call. Nothing in the SDK covers the second, a WebSocket data channel
with its own protocol; the AWS CLI hands it to the separate `session-manager-plugin`
program. Hopdeck promises that nothing else has to be installed (PLAN.md), and ADR 0002
gives each tool one executable.

The spike M04-01 tried four ways on 2026-12-01, against a real jump host. Its report is
`spikes/m04-01/README.md` in the Hopdeck repository.

- a. The plugin's Go packages, inside the app.
- b. The third-party client `ssm-session-client` v1.0.0, inside the app.
- c. The plugin program, one process per tunnel.
- d. Hopdeck's own executable started again as a worker, one per tunnel, running the
  plugin's own entry point.

What the spike found:

- All four opened a working tunnel, usable 1.9 to 2.9 s after the StartSession request.
- The plugin's session code calls `os.Exit(0)` in eight places when a session ends.
  Inside the app, a and b ended the whole app when their session ended. The client
  v1.0.0 is now a thin layer over that same code.
- With c and d, the app kept running. The process of an ended session exited with code 0
  within 0.3 s.
- One tunnel cost a process of about 24 MB of working set in d, and 19 MB in c.
- Size: the plugin's code adds 1.79 MB and 14 modules to the executable. The plugin
  program is a second executable of 10.9 MB, signed by AWS.
- The plugin repository has no `go.mod`, and its release tags are not Go module
  versions. Go code imports it at a commit, and the importing module picks the versions
  of its dependencies. Two of them are a concern:
  - `twinj/uuid` has lost its repository, and the plugin's API ties it to a 2015 commit;
  - `seelog` has not changed since 2019.
- Known vulnerabilities, from govulncheck on 2026-12-01:
  - the installed plugin program, 1.2.814.0, has 36 in the Go standard library. AWS
    built it with go1.26.2 in GOPATH mode, so it has no module list from which to check
    the rest;
  - the build of variant d has one, in `gorilla/websocket` v1.5.3, fixed by an untagged
    commit.

## Options

- **a. The plugin's packages inside the app.**
  - For: the smallest option.
  - Against: the end of any session ends the app. Fixing that would need a fork without
    the `os.Exit` calls, kept in step with AWS by hand.
- **b. A third-party client inside the app.**
  - Against: the same `os.Exit` problem, since the client now wraps the plugin's code.
    It also adds one more dependency, from a single repository.
- **c. Ship the plugin program next to the executable.**
  - For: AWS's own build and signature, and no AWS code for Hopdeck to keep in step.
  - Against: a second executable to ship and update, so the one executable of ADR 0002
    becomes two.
  - Against: its dependencies cannot be scanned from the build, and it runs with the
    default settings of an old Go release.
  - Against: fixes arrive only when AWS releases.
- **d. A worker process of Hopdeck's own executable per tunnel.**
  - For: one executable and nothing to install, and the end of a session ends only its
    worker.
  - For: the plugin's code is built with Hopdeck's Go toolchain and module list, so the
    vulnerability scan, the dependency updates and the SBOM see all of it.
  - Against: Hopdeck owns the updates of the plugin's code and the choice of its
    dependencies.

## Decision

Hopdeck runs the data channel of each tunnel in a worker process. The worker is
Hopdeck's own executable, started again with a worker argument. It branches off at the
very start of `main`, before the window, and runs the Session Manager plugin's own entry
point.

The app calls StartSession and TerminateSession itself. It hands the StartSession answer
to the worker in an environment variable, never on the command line, and gives the
worker an environment that the app controls.

The plugin's code is pinned in `go.mod` to one commit of `aws/session-manager-plugin`
(today `6430675a4403`, release 1.2.896.0), and its dependencies are pinned in `go.mod`
and `go.sum`.

Shipping the plugin program next to the executable (c) stays the fallback. The engine
keeps the worker behind the `Opener` interface of M04-05, so the fallback would be a
second implementation of that interface, not a rewrite.

## Consequences

Easier:

- One executable, and nothing else to install.
- A tunnel that ends, fails or crashes takes only its own worker with it.
- The plugin's code is scanned and updated like any other module.

To build or watch:

- **Watching the workers.** The tunnel engine (M04-03) starts, watches and stops one
  worker per tunnel. It judges a tunnel by its port and by the worker's output, because
  a worker exits with code 0 even when its session cannot start.
- **The listener.** The worker opens its own listener on `localhost`, so the engine
  checks that the port answers on 127.0.0.1 only. The port reservation (M04-06) hands
  the port over by closing just before the worker starts. A port taken in that gap is
  reported as busy.
- **Starting cleanly.** The worker branch is the first statement of `main`, so a worker
  never starts the window and never takes the single-instance lock (M04-07).
- **The environment.** The worker's environment leaves out variables that widen what
  the plugin trusts, such as `AWS_SSM_PLUGIN_ADDITIONAL_STREAM_HOSTS`.
- **Logging.** Hopdeck never ships a `seelog.xml`. A `seelog.xml` next to the
  executable, or in the plugin's folder under Program Files, would configure the
  workers' logging, so the threat model (P0-14) has to list it.
- **Updates.** A monthly check compares the pinned commit with the plugin's latest
  release. An update is a pull request that runs the tunnel tests again.
- **gorilla/websocket.** It stays pinned to the commit that fixes GO-2026-6278 until a
  release includes the fix.
- **Licenses.** The release carries the plugin's LICENSE and NOTICE (Apache-2.0).
- **Memory.** Each open tunnel costs a process of about 24 MB of working set.

Revisit, and fall back to c or weigh a fork, when any of these happens:

- AWS publishes the data channel as a Go module or as a supported library;
- the plugin's code stops calling `os.Exit`, which would allow sessions inside the app;
- the pinned code stops building with a current Go release or with patched
  dependencies, or a vulnerability in it has no fix that can be pinned;
- security software on the machines Hopdeck is for blocks or flags the workers;
- the memory per tunnel becomes a problem for the number of tunnels people open.
