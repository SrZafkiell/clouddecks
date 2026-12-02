#!/usr/bin/env bash
# Prints the image a gate runs: the FROM line of the Dockerfile next to its action.
#
# That line is the pin, with the name, the tag and the digest. It is written as a
# Dockerfile because that is the form Dependabot keeps up to date; the file is never
# built. A line without a tag and a sha256 digest is refused.
#
# Usage: bash pinned-image.sh <Dockerfile>
set -euo pipefail

file="$1"
image="$(awk '$1 == "FROM" { print $2; exit }' "$file")"
if [[ ! "$image" =~ ^[a-z0-9./_-]+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$ ]]; then
  echo "::error::The Dockerfile of this gate does not pin an image by tag and digest."
  exit 1
fi
printf '%s\n' "$image"
