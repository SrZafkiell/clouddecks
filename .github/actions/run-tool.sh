#!/usr/bin/env bash
# Runs a tool with its output between stop-commands markers and passes on its exit code.
#
# A tool prints lines of the repository it checks: a finding quotes the file. Without the
# markers, a line of a pull request that starts with "::" would be read by GitHub Actions
# as a workflow command.
#
# Usage: bash run-tool.sh <command> [arguments...]
set -uo pipefail

token="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
if [[ ! "$token" =~ ^[0-9a-f]{32}$ ]]; then
  echo "::error::Could not make a token for the stop-commands markers."
  exit 2
fi
echo "::stop-commands::$token"
status=0
"$@" || status=$?
# The marker must start a line of its own, also when the tool's last line has no end.
echo
echo "::$token::"
exit "$status"
