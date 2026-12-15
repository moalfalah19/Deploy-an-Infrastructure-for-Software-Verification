#!/usr/bin/env bash
# Downloads Apalache, the symbolic model checker for TLA+, into tools/apalache/.
# The package includes the Z3 solver for Linux, macOS and Windows.
set -euo pipefail
APALACHE_VERSION="${APALACHE_VERSION:-v0.62.4}"
# Checksum of that version's apalache.tgz. Set APALACHE_SHA256="" to skip the check for another version.
APALACHE_SHA256="${APALACHE_SHA256-8ac8488422c30d552735bae11b92a2d014d8e02e8608702acc08f9a2d8a9abb2}"

cd "$(dirname "$0")/.."
mkdir -p tools
archive="$(mktemp)"
trap 'rm -f "$archive"' EXIT

curl -fL -o "$archive" \
  "https://github.com/apalache-mc/apalache/releases/download/${APALACHE_VERSION}/apalache.tgz"

if [ -n "$APALACHE_SHA256" ]; then
  if command -v sha256sum >/dev/null; then
    actual="$(sha256sum "$archive" | cut -d' ' -f1)"
  else
    actual="$(shasum -a 256 "$archive" | cut -d' ' -f1)"   # macOS
  fi
  if [ "$actual" != "$APALACHE_SHA256" ]; then
    echo "Checksum mismatch for apalache.tgz: expected $APALACHE_SHA256, got $actual" >&2
    exit 1
  fi
fi

rm -rf tools/apalache
tar -xzf "$archive" -C tools
echo "Saved Apalache ${APALACHE_VERSION} in tools/apalache/"
